import hashlib
import json
import re
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from flask import g
from .db import get_db, settings

ROLES = {'admin': 'Администратор', 'manager': 'Менеджер', 'client': 'Клиент', 'kitchen': 'Кухня'}
ORDER_STATUSES = {'new': 'Новый', 'accepted': 'Принят', 'cooking': 'Готовится', 'ready': 'Готов', 'issued': 'Выдан', 'completed': 'Завершён', 'cancelled': 'Отменён'}
BOOKING_STATUSES = {'confirmed': 'Подтверждена', 'cancelled': 'Отменена', 'completed': 'Завершена'}
QUESTION_STATUSES = {'new': 'Новый', 'working': 'В работе', 'waiting': 'Ожидает ответа клиента', 'done': 'Исполнен'}


class ValidationError(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def stamp():
    return now().isoformat()


def restaurant_zone():
    try:
        return ZoneInfo(settings().get('timezone', 'Europe/Samara'))
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=4))


def local_now():
    return now().astimezone(restaurant_zone())


def parse_time(value):
    try:
        dt = datetime.fromisoformat(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=restaurant_zone())
        return dt.astimezone(timezone.utc).replace(microsecond=0)
    except (ValueError, TypeError):
        raise ValidationError('Укажите корректные дату и время.')


def in_hours(start, end=None):
    start = start.astimezone(restaurant_zone())
    end = (end or start).astimezone(restaurant_zone())
    hours = json.loads(settings()['hours']).get(str(start.weekday()))
    if not hours or start.date() != end.date():
        raise ValidationError('Выберите время в пределах рабочего дня ресторана.')
    opening = datetime.combine(start.date(), datetime.strptime(hours[0], '%H:%M').time(), tzinfo=start.tzinfo)
    closing = datetime.combine(start.date(), datetime.strptime(hours[1], '%H:%M').time(), tzinfo=start.tzinfo)
    if not opening <= start < closing or end > closing:
        raise ValidationError(f'Ресторан работает с {hours[0]} до {hours[1]}.')


def positive_int(value, label, maximum=100):
    try:
        if isinstance(value, bool) or str(value) != str(int(value)):
            raise ValueError()
        number = int(value)
        if not 1 <= number <= maximum:
            raise ValueError()
        return number
    except (TypeError, ValueError):
        raise ValidationError(f'{label}: укажите целое число от 1 до {maximum}.')


def price_to_cents(value):
    try:
        number = Decimal(str(value).replace(',', '.'))
        if not number.is_finite() or number < 0 or number > 1000000 or number != number.quantize(Decimal('0.01')):
            raise ValueError()
        return int(number * 100)
    except (ValueError, InvalidOperation):
        raise ValidationError('Цена: от 0 до 1 000 000 рублей, не более двух знаков после запятой.')


def password_hash(password):
    return hashlib.md5(password.encode('utf-8')).hexdigest()


def normalize_phone(value):
    if not value or not value.strip():
        return None
    raw = value.strip()
    if not re.fullmatch(r'[+\d\s()\-]+', raw):
        raise ValidationError('Некорректный телефон.')
    digits = re.sub(r'\D', '', raw)
    if len(digits) == 11 and digits.startswith('8'):
        digits = '7' + digits[1:]
    elif len(digits) == 10:
        digits = '7' + digits
    if not 10 <= len(digits) <= 15:
        raise ValidationError('Укажите телефон с кодом страны, например +7 999 123-45-67.')
    return '+' + digits


def user_values(data, role='client'):
    name = str(data.get('name', '')).strip()
    login = str(data.get('login', '')).strip()
    password = str(data.get('password', ''))
    email = str(data.get('email', '')).strip().lower() or None
    phone = normalize_phone(data.get('phone', ''))
    if not name or len(name) > 100 or not re.fullmatch(r'[\w.\-]{3,50}', login):
        raise ValidationError('Укажите имя и логин из 3–50 букв, цифр, точек, дефисов или подчёркиваний.')
    if len(password) < 6 or len(password) > 200:
        raise ValidationError('Пароль должен содержать от 6 до 200 символов.')
    if not phone and not email:
        raise ValidationError('Укажите телефон или e-mail.')
    if email and (len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)):
        raise ValidationError('Некорректный e-mail.')
    if role not in ROLES:
        raise ValidationError('Неизвестная роль.')
    return name, login, password_hash(password), phone, email, role


def add_message(conversation_id, role, content, author_id=None, metadata=None):
    return get_db().execute('INSERT INTO messages(conversation_id,role,content,created_at,author_id,metadata) VALUES (?,?,?,?,?,?)',
        (conversation_id, role, content, stamp(), author_id, json.dumps(metadata, ensure_ascii=False) if metadata else None)).lastrowid


def history(entity, entity_id, action):
    user = getattr(g, 'user', None)
    get_db().execute('INSERT INTO history(entity,entity_id,action,author_id,created_at) VALUES (?,?,?,?,?)',
        (entity, entity_id, action, user['id'] if user else None, stamp()))


def prepare_order(data):
    db = get_db()
    fulfillment = data.get('fulfillment')
    if fulfillment not in ('hall', 'takeaway'):
        raise ValidationError('Выберите: в зале или навынос.')
    table_id = None
    if fulfillment == 'hall':
        table_id = positive_int(data.get('table_id'), 'Номер стола', 10)
        if not db.execute('SELECT 1 FROM dining_tables WHERE id=?', (table_id,)).fetchone():
            raise ValidationError('Столик не найден.')
    planned = parse_time(data.get('planned_at'))
    if planned <= now():
        raise ValidationError('Время исполнения должно быть в будущем.')
    in_hours(planned)
    requested = data.get('items', [])
    if not isinstance(requested, list) or not requested or len(requested) > 50:
        raise ValidationError('Добавьте от 1 до 50 позиций.')
    merged = {}
    for item in requested:
        if not isinstance(item, dict):
            raise ValidationError('Некорректная позиция заказа.')
        dish_id = positive_int(item.get('dish_id'), 'Блюдо', 10000000)
        merged[dish_id] = merged.get(dish_id, 0) + positive_int(item.get('quantity'), 'Количество', 99)
        if merged[dish_id] > 99:
            raise ValidationError('Не более 99 порций одного блюда.')
    items = []
    for dish_id, quantity in merged.items():
        dish = db.execute('SELECT * FROM dishes WHERE id=? AND available=1 AND deleted=0', (dish_id,)).fetchone()
        if not dish:
            raise ValidationError('Одно из блюд больше недоступно. Обновите состав заказа.')
        items.append({'dish_id': dish_id, 'name': dish['name'], 'quantity': quantity, 'price': dish['price']})
    return {'fulfillment': fulfillment, 'table_id': table_id, 'planned_at': planned.isoformat(),
            'items': items, 'total': sum(i['price'] * i['quantity'] for i in items), 'comment': str(data.get('comment', ''))[:2000]}


def prepare_booking(data, exclude=None):
    db = get_db()
    start, end = parse_time(data.get('start_at')), parse_time(data.get('end_at'))
    if start <= now() or end <= start:
        raise ValidationError('Выберите будущий интервал: окончание позже начала.')
    for dt in (start, end):
        local = dt.astimezone(restaurant_zone())
        if local.minute not in (0, 30) or local.second != 0:
            raise ValidationError('Время бронирования выбирается с шагом 30 минут.')
    in_hours(start, end)
    whole = data.get('whole') in (True, 1, '1', 'true', 'on')
    guests = positive_int(data.get('guests'), 'Число гостей', 50 if whole else 6)
    table_id = None
    if not whole:
        table_id = positive_int(data.get('table_id'), 'Номер стола', 10)
        table = db.execute('SELECT * FROM dining_tables WHERE id=?', (table_id,)).fetchone()
        if not table or guests > table['capacity']:
            raise ValidationError('Число гостей превышает вместимость столика.')
    conflict = db.execute('''SELECT id FROM bookings WHERE status='confirmed' AND start_at < ? AND end_at > ?
        AND (?=1 OR whole=1 OR table_id=?) AND (? IS NULL OR id<>?) LIMIT 1''',
        (end.isoformat(), start.isoformat(), int(whole), table_id, exclude, exclude)).fetchone()
    if conflict:
        raise ValidationError('Это время уже занято. Выберите другой столик или интервал.')
    return {'start_at': start.isoformat(), 'end_at': end.isoformat(), 'whole': int(whole), 'table_id': table_id,
            'guests': guests, 'comment': str(data.get('comment', ''))[:2000]}


def create_order(data, user_id=None, customer_name='', contact='', channel='online', conversation_id=None, token=None):
    db = get_db()
    existing = db.execute('SELECT id FROM orders WHERE token=?', (token,)).fetchone() if token else None
    if existing:
        return existing['id']
    prepared = prepare_order(data)
    user = getattr(g, 'user', None)
    cur = db.execute('''INSERT INTO orders(user_id,customer_name,contact,created_by,conversation_id,channel,fulfillment,table_id,created_at,planned_at,total,comment,token)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''', (user_id, customer_name, contact, user['id'] if user else None, conversation_id,
        channel, prepared['fulfillment'], prepared['table_id'], stamp(), prepared['planned_at'], prepared['total'], prepared['comment'], token))
    order_id = cur.lastrowid
    db.executemany('INSERT INTO order_items(order_id,dish_id,name,quantity,price) VALUES (?,?,?,?,?)',
        [(order_id, i['dish_id'], i['name'], i['quantity'], i['price']) for i in prepared['items']])
    history('order', order_id, 'Заказ создан')
    return order_id


def create_booking(data, user_id=None, customer_name='', contact='', conversation_id=None, token=None):
    db = get_db()
    existing = db.execute('SELECT id FROM bookings WHERE token=?', (token,)).fetchone() if token else None
    if existing:
        return existing['id']
    prepared = prepare_booking(data)
    user = getattr(g, 'user', None)
    booking_id = db.execute('''INSERT INTO bookings(user_id,customer_name,contact,created_by,conversation_id,table_id,whole,guests,start_at,end_at,created_at,comment,token)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''', (user_id, customer_name, contact, user['id'] if user else None, conversation_id,
        prepared['table_id'], prepared['whole'], prepared['guests'], prepared['start_at'], prepared['end_at'], stamp(), prepared['comment'], token)).lastrowid
    history('booking', booking_id, 'Бронь подтверждена')
    return booking_id
