import hmac
import json
import secrets
import sqlite3
from datetime import timedelta
from functools import wraps
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from openai import APIError
from .db import get_db, settings, public_settings
from .domain import (ROLES, ORDER_STATUSES, BOOKING_STATUSES, QUESTION_STATUSES, ValidationError,
    now, stamp, local_now, parse_time, user_values, normalize_phone, password_hash, add_message,
    history, price_to_cents, prepare_order, prepare_booking, create_order, create_booking)
from .ai import respond, make_draft, available_tables
from .catalog import CATEGORIES, infer_category, group_dishes

bp = Blueprint('web', __name__)


def roles(*allowed):
    def decorator(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            if not g.user:
                if request.path.startswith('/api/') or request.is_json:
                    return jsonify(error='Для оформления войдите или зарегистрируйтесь.', login_required=True), 401
                return redirect(url_for('web.login', next=request.path))
            if allowed and g.user['role'] not in allowed:
                abort(403)
            return function(*args, **kwargs)
        return wrapped
    return decorator


def data():
    value = request.get_json(silent=True) if request.is_json else request.form.to_dict()
    if not isinstance(value, dict):
        raise ValidationError('Некорректные данные запроса.')
    return value


def row_or_404(table, item_id):
    if table not in ('orders','bookings','questions','dishes','services','conversations','drafts'):
        raise ValueError('Unsupported table')
    row = get_db().execute(f'SELECT * FROM {table} WHERE id=?', (item_id,)).fetchone()
    if not row:
        abort(404)
    return row


def guest_token():
    if 'guest_token' not in session:
        session['guest_token'] = secrets.token_urlsafe(24)
    return session['guest_token']


def conversation(item_id=None, allow_staff=False):
    if g.user and g.user['role'] == 'kitchen':
        abort(403)
    db = get_db()
    explicit = item_id is not None
    if explicit:
        try:
            if isinstance(item_id,bool) or not str(item_id).isdigit() or int(item_id)<1:
                raise ValueError()
            item_id=int(item_id)
        except (ValueError,TypeError):
            raise ValidationError('Некорректный идентификатор диалога.')
    else:
        item_id=session.get('conversation_id')
    if item_id:
        row = db.execute('SELECT * FROM conversations WHERE id=?', (item_id,)).fetchone()
        if row:
            owner = g.user and row['user_id'] == g.user['id']
            guest = row['user_id'] is None and row['guest_token'] and row['guest_token'] == guest_token()
            staff = allow_staff and g.user and g.user['role'] in ('admin','manager')
            if owner or guest or staff:
                return row
        if explicit:
            abort(404)
    cur = db.execute('INSERT INTO conversations(user_id,guest_token,created_at) VALUES (?,?,?)',
        (g.user['id'] if g.user else None, None if g.user else guest_token(), stamp()))
    session['conversation_id'] = cur.lastrowid
    name=settings().get('assistant_name','Анастасия')
    add_message(cur.lastrowid, 'assistant', f'Здравствуйте! Меня зовут {name}, я администратор ресторана. Рада вам помочь! Подберём что-нибудь вкусное или найдём уютный столик на вечер?', metadata={'greeting':True})
    return db.execute('SELECT * FROM conversations WHERE id=?', (cur.lastrowid,)).fetchone()


def claim_guest(user_id):
    token = session.get('guest_token')
    if token:
        get_db().execute('UPDATE conversations SET user_id=?,guest_token=NULL WHERE user_id IS NULL AND guest_token=?', (user_id,token))


def discard_empty_conversation(item_id):
    if not item_id:
        return
    db=get_db()
    row=db.execute('''SELECT id FROM conversations c WHERE c.id=?
        AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=c.id AND m.role='user')
        AND NOT EXISTS (SELECT 1 FROM drafts d WHERE d.conversation_id=c.id)
        AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.conversation_id=c.id)
        AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.conversation_id=c.id)
        AND NOT EXISTS (SELECT 1 FROM questions q WHERE q.conversation_id=c.id)''',(item_id,)).fetchone()
    if row:
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('DELETE FROM messages WHERE conversation_id=?',(item_id,))
            db.execute('DELETE FROM conversations WHERE id=?',(item_id,))
            db.commit()
        except Exception:
            db.rollback(); raise


def safe_next(value):
    return value if value and value.startswith('/') and not value.startswith('//') and '\\' not in value else url_for('web.home')


def form_failure(error, endpoint, **kwargs):
    flash(str(error), 'error')
    return redirect(url_for(endpoint, **kwargs))


@bp.route('/')
def home():
    if g.user and g.user['role'] == 'kitchen':
        return redirect(url_for('web.workspace', section='orders'))
    conv = conversation(request.args.get('conversation_id', type=int))
    session['conversation_id'] = conv['id']
    dishes = get_db().execute('SELECT * FROM dishes WHERE available=1 AND deleted=0 ORDER BY id').fetchall()
    return render_template('home.html', conversation_id=conv['id'], dishes=dishes,
        menu_groups=group_dishes(dishes),
        services=get_db().execute('SELECT * FROM services ORDER BY system,id').fetchall(),
        tables=get_db().execute('SELECT * FROM dining_tables ORDER BY id').fetchall(),
        default_time=(local_now()+timedelta(days=1)).replace(hour=19,minute=0,second=0).strftime('%Y-%m-%dT%H:%M'))


@bp.route('/login', methods=['GET','POST'])
def login():
    error = None
    if request.method == 'POST':
        identifier = request.form.get('identifier','').strip()
        try:
            phone_identifier = normalize_phone(identifier) if '@' not in identifier else None
        except ValidationError:
            phone_identifier = None
        normalized=identifier.casefold()
        user = get_db().execute('''SELECT * FROM users WHERE deleted_at IS NULL AND blocked=0
            AND (casefold(login)=? OR casefold(email)=? OR phone=?)
            ORDER BY CASE WHEN casefold(login)=? THEN 0 ELSE 1 END LIMIT 1''',
            (normalized,normalized,phone_identifier,normalized)).fetchone() if identifier else None
        if user and hmac.compare_digest(user['password_hash'], password_hash(request.form.get('password',''))):
            previous = get_db().execute("SELECT c.id FROM conversations c WHERE c.user_id=? AND EXISTS (SELECT 1 FROM messages u WHERE u.conversation_id=c.id AND u.role='user') ORDER BY COALESCE((SELECT MAX(m.id) FROM messages m WHERE m.conversation_id=c.id),0) DESC,c.id DESC LIMIT 1",(user['id'],)).fetchone()
            current_conv = session.get('conversation_id')
            guest_has_content = current_conv and get_db().execute("SELECT 1 FROM conversations c JOIN messages m ON m.conversation_id=c.id WHERE c.id=? AND c.user_id IS NULL AND c.guest_token=? AND (m.role<>'assistant' OR m.metadata IS NULL OR json_extract(m.metadata,'$.greeting') IS NOT 1) LIMIT 1",(current_conv,session.get('guest_token'))).fetchone()
            claim_guest(user['id'])
            if previous and not guest_has_content:
                discard_empty_conversation(current_conv)
                current_conv=previous['id']
            session.clear()
            session['user_id'] = user['id']
            session['csrf'] = secrets.token_hex(24)
            if current_conv and get_db().execute('SELECT 1 FROM conversations WHERE id=? AND user_id=?', (current_conv,user['id'])).fetchone():
                session['conversation_id'] = current_conv
            return redirect(url_for('web.workspace', section='orders') if user['role']=='kitchen' else safe_next(request.args.get('next')))
        error = 'Неверный логин, телефон, e-mail или пароль.'
    return render_template('auth.html', mode='login', error=error)


@bp.route('/register', methods=['GET','POST'])
def register():
    error = None
    if request.method == 'POST':
        try:
            values = user_values(request.form)
            cur = get_db().execute('INSERT INTO users(name,login,password_hash,phone,email,role) VALUES (?,?,?,?,?,?)', values)
            claim_guest(cur.lastrowid)
            current_conv = session.get('conversation_id')
            session.clear()
            session.update(user_id=cur.lastrowid, csrf=secrets.token_hex(24))
            if current_conv:
                session['conversation_id'] = current_conv
            return redirect(url_for('web.home'))
        except ValidationError as exc:
            error = str(exc)
        except sqlite3.IntegrityError:
            error = 'Этот логин, телефон или e-mail уже используется.'
    return render_template('auth.html', mode='register', error=error)


@bp.post('/logout')
def logout():
    discard_empty_conversation(session.get('conversation_id'))
    session.clear()
    return redirect(url_for('web.home'))


def message_payload(conv_id):
    db = get_db()
    rows = db.execute('SELECT m.*,u.name AS author_name FROM messages m LEFT JOIN users u ON m.author_id=u.id WHERE conversation_id=? ORDER BY m.id', (conv_id,)).fetchall()
    messages = []
    for row in rows:
        item = dict(row)
        item['metadata'] = json.loads(item['metadata']) if item['metadata'] else {}
        if item['content']=='Добро пожаловать! Помогу выбрать блюда, забронировать столик или спланировать особенный вечер. С чего начнём?':
            item['content']=f"Здравствуйте! Меня зовут {settings().get('assistant_name','Анастасия')}, я администратор ресторана. Помогу выбрать блюда или найти уютный столик. Что планируете?"
        token = item['metadata'].get('draft_token')
        if token:
            draft = db.execute('SELECT * FROM drafts WHERE token=? AND conversation_id=?', (token,conv_id)).fetchone()
            if draft:
                item['draft'] = {'token':token,'kind':draft['kind'],'payload':json.loads(draft['payload']), 'confirmed_id':draft['confirmed_id']}
                if draft['kind']=='booking' and not draft['confirmed_id'] and not item['draft']['payload'].get('whole'):
                    try:
                        item['draft']['payload']['tables']=available_tables(item['draft']['payload'])['tables']
                    except ValidationError as error:
                        item['draft']['payload']['tables']=[dict(table,available=False) for table in item['draft']['payload'].get('tables',[])]
                        item['draft']['availability_error']=str(error)
        messages.append(item)
    return messages


@bp.get('/api/chat')
def chat_state():
    conv = conversation(request.args.get('conversation_id', type=int))
    session['conversation_id'] = conv['id']
    return jsonify(conversation_id=conv['id'], messages=message_payload(conv['id']), authenticated=bool(g.user))


@bp.post('/api/chat/new')
def new_chat():
    discard_empty_conversation(session.get('conversation_id'))
    session.pop('conversation_id', None)
    conv = conversation()
    return jsonify(conversation_id=conv['id'])


@bp.post('/api/chat/service')
def service_message():
    payload = data()
    conv = conversation(payload.get('conversation_id'))
    service = row_or_404('services', payload.get('service_id'))
    add_message(conv['id'], 'assistant', f"{service['name']}\n\n{service['description']}\n\nСтоимость: {service['price']}")
    return jsonify(ok=True)


@bp.post('/api/chat/send')
def chat_send():
    payload = data()
    conv = conversation(payload.get('conversation_id'))
    db = get_db()
    retry_id = payload.get('retry_id')
    if retry_id:
        previous = db.execute("SELECT * FROM messages WHERE id=? AND conversation_id=? AND role='user'", (retry_id,conv['id'])).fetchone()
        if not previous:
            abort(404)
        meta = json.loads(previous['metadata'] or '{}')
        if meta.get('state') != 'failed':
            raise ValidationError('Это сообщение уже обрабатывается или получило ответ.')
        message_id = previous['id']
    else:
        text = str(payload.get('message','')).strip()
        if not text or len(text)>6000:
            raise ValidationError('Введите сообщение от 1 до 6000 символов.')
        message_id = None
    # A database-backed lease prevents overlapping sends and repeated retries.
    db.execute('BEGIN IMMEDIATE')
    try:
        pending = db.execute("SELECT id,created_at,metadata FROM messages WHERE conversation_id=? AND role='user' AND json_extract(metadata,'$.state')='pending' ORDER BY id DESC LIMIT 1", (conv['id'],)).fetchone()
        if pending and parse_time(json.loads(pending['metadata']).get('started_at',pending['created_at'])) > now()-timedelta(minutes=7):
            raise ValidationError('Дождитесь ответа на предыдущее сообщение.')
        if pending:
            db.execute('UPDATE messages SET metadata=? WHERE id=?', (json.dumps({'state':'failed','error':'Предыдущий запрос прервался. Повторите попытку.'}),pending['id']))
        if retry_id:
            current = db.execute('SELECT metadata FROM messages WHERE id=?', (message_id,)).fetchone()
            if json.loads(current['metadata'] or '{}').get('state') != 'failed':
                raise ValidationError('Сообщение уже обрабатывается.')
            db.execute('UPDATE messages SET metadata=? WHERE id=?', (json.dumps({'state':'pending','started_at':stamp()}),message_id))
        else:
            message_id = add_message(conv['id'], 'user', text, g.user['id'] if g.user else None, {'state':'pending','started_at':stamp()})
            db.execute("UPDATE conversations SET title=? WHERE id=? AND title='Новый диалог'", (text[:70],conv['id']))
        db.commit()
    except Exception:
        db.rollback()
        raise
    # Human handoff remains in this same chat until the manager closes the question.
    active_question = db.execute("SELECT * FROM questions WHERE conversation_id=? AND status<>'done' ORDER BY id DESC LIMIT 1", (conv['id'],)).fetchone()
    if active_question and not retry_id:
        db.execute('BEGIN IMMEDIATE')
        try:
            if active_question['status']=='waiting':
                db.execute("UPDATE questions SET status='working',completed_at=NULL WHERE id=?", (active_question['id'],))
                history('question',active_question['id'],'Клиент ответил в чате; обращение в работе')
            db.execute('UPDATE messages SET metadata=? WHERE id=?',(json.dumps({'state':'done','question_id':active_question['id']}),message_id))
            add_message(conv['id'],'system',f"Сообщение добавлено к обращению № {active_question['id']}. Ответ менеджера появится здесь.")
            db.commit()
            return jsonify(ok=True)
        except Exception:
            db.rollback()
            raise
    try:
        respond(conv['id'], message_id)
        db.execute('UPDATE messages SET metadata=? WHERE id=?', ('{"state":"done"}',message_id))
        return jsonify(ok=True)
    except (ValidationError, APIError, OSError, ValueError) as error:
        public_error = str(error) if isinstance(error, ValidationError) else 'Не удалось получить ответ от OpenAI. Проверьте подключение и API-ключ, затем повторите попытку.'
        db.execute('UPDATE messages SET metadata=? WHERE id=?', (json.dumps({'state':'failed','error':public_error},ensure_ascii=False),message_id))
        return jsonify(error=public_error, retry_id=message_id), 503


@bp.post('/api/drafts')
def prepare_draft():
    payload = data()
    conv = conversation(payload.get('conversation_id'))
    return jsonify(make_draft(conv['id'], payload.get('kind'), payload.get('payload',{})))


@bp.post('/api/drafts/<token>/confirm')
@roles('client','admin','manager')
def confirm_draft(token):
    db = get_db()
    draft = db.execute('SELECT * FROM drafts WHERE token=?', (token,)).fetchone()
    if not draft:
        abort(404)
    conv = conversation(draft['conversation_id'])
    if conv['user_id'] != g.user['id']:
        abort(403)
    db.execute('BEGIN IMMEDIATE')
    try:
        draft = db.execute('SELECT * FROM drafts WHERE token=?', (token,)).fetchone()
        if draft['confirmed_id']:
            db.commit()
            return jsonify(ok=True, id=draft['confirmed_id'], kind=draft['kind'])
        if parse_time(draft['created_at']) < now()-timedelta(hours=24):
            raise ValidationError('Карточка устарела. Подготовьте новую.')
        prepared = json.loads(draft['payload'])
        kind = draft['kind']
        if kind == 'order':
            fresh = prepare_order(prepared)
            if fresh['items'] != prepared['items'] or fresh['total'] != prepared['total']:
                db.execute('UPDATE drafts SET payload=? WHERE token=?', (json.dumps(fresh,ensure_ascii=False),token))
                db.commit()
                return jsonify(error='Стоимость или состав изменились. Проверьте обновлённую карточку и подтвердите ещё раз.', refreshed=True), 409
            item_id = create_order(fresh, g.user['id'], g.user['name'], g.user['phone'] or g.user['email'], conversation_id=conv['id'], token=token)
            text = f'Заказ № {item_id} оформлен. Статус: Новый.'
        elif kind == 'booking':
            item_id = create_booking(prepared, g.user['id'], g.user['name'], g.user['phone'] or g.user['email'], conv['id'],token)
            text = f'Бронирование № {item_id} подтверждено.'
        else:
            item_id = db.execute('INSERT INTO questions(user_id,conversation_id,question,created_at) VALUES (?,?,?,?)',
                (g.user['id'],conv['id'],prepared['question'],stamp())).lastrowid
            history('question',item_id,'Обращение создано')
            text = f'Обращение № {item_id} передано менеджеру. Ответ появится в этом диалоге.'
        db.execute('UPDATE drafts SET confirmed_id=? WHERE token=?', (item_id,token))
        add_message(conv['id'],'system',text)
        db.commit()
        return jsonify(ok=True,id=item_id,kind=kind)
    except Exception:
        db.rollback()
        raise


@bp.post('/api/drafts/<token>/table')
def choose_draft_table(token):
    payload=data(); db=get_db()
    draft=db.execute('SELECT * FROM drafts WHERE token=?',(token,)).fetchone()
    if not draft:
        abort(404)
    conversation(draft['conversation_id'])
    db.execute('BEGIN IMMEDIATE')
    try:
        draft=db.execute('SELECT * FROM drafts WHERE token=?',(token,)).fetchone()
        if draft['kind']!='booking' or draft['confirmed_id']:
            raise ValidationError('Изменить столик можно только в неподтверждённой карточке бронирования.')
        prepared=json.loads(draft['payload'])
        if prepared.get('whole'):
            raise ValidationError('Для брони всего ресторана столики не выбираются.')
        prepared=prepare_booking(prepared|{'table_id':payload.get('table_id')})
        prepared['tables']=available_tables(prepared)['tables']
        db.execute('UPDATE drafts SET payload=? WHERE token=?',(json.dumps(prepared,ensure_ascii=False),token))
        db.commit()
    except Exception:
        db.rollback(); raise
    return jsonify(ok=True,table_id=prepared['table_id'])


@bp.post('/api/availability')
def availability():
    if g.user and g.user['role']=='kitchen':
        abort(403)
    payload=data()
    exclude=payload.get('exclude') if g.user and g.user['role'] in ('admin','manager') else None
    return jsonify(available_tables(payload,exclude))


@bp.get('/my/<section>')
@roles('client','manager','admin')
def my_records(section):
    if section not in ('dialogs','orders','bookings','questions'):
        abort(404)
    table = 'conversations' if section=='dialogs' else section
    where = " AND EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=conversations.id AND m.role='user')" if section=='dialogs' else ''
    rows = get_db().execute(f'SELECT * FROM {table} WHERE user_id=?{where} ORDER BY id DESC', (g.user['id'],)).fetchall()
    return render_template('my.html', section=section, rows=rows)


def notify(row, text):
    if row['conversation_id']:
        add_message(row['conversation_id'], 'system', text)


@bp.post('/api/orders/<int:item_id>/cancel')
@roles('client','manager','admin')
def client_cancel_order(item_id):
    db = get_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        row = row_or_404('orders',item_id)
        if row['user_id'] != g.user['id']:
            abort(403)
        if row['status']!='new':
            raise ValidationError('Отмена клиентом доступна только для нового заказа.')
        db.execute("UPDATE orders SET status='cancelled' WHERE id=?",(item_id,))
        history('order',item_id,'Клиент отменил заказ')
        notify(row,f'Заказ № {item_id} отменён клиентом.')
        db.commit()
    except Exception:
        db.rollback()
        raise
    return jsonify(ok=True)


@bp.post('/api/bookings/<int:item_id>/cancel')
@roles('client','manager','admin')
def client_cancel_booking(item_id):
    db = get_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        row = row_or_404('bookings',item_id)
        if row['user_id']!=g.user['id']:
            abort(403)
        if row['status']!='confirmed' or parse_time(row['start_at'])<=now():
            raise ValidationError('Отмена доступна только до начала действующей брони.')
        db.execute("UPDATE bookings SET status='cancelled' WHERE id=?",(item_id,))
        history('booking',item_id,'Клиент отменил бронь')
        notify(row,f'Бронирование № {item_id} отменено клиентом.')
        db.commit()
    except Exception:
        db.rollback()
        raise
    return jsonify(ok=True)


@bp.get('/settings/<section>')
@roles('admin','manager','kitchen')
def workspace(section):
    if section not in ('ai','menu','orders','bookings','questions'):
        abort(404)
    if g.user['role']=='kitchen' and section!='orders':
        abort(403)
    db = get_db()
    context = {'section':section, 'hours':json.loads(settings()['hours'])}
    if section=='ai':
        context['services']=db.execute('SELECT * FROM services ORDER BY system,id').fetchall()
    if section=='menu':
        query = '%'+request.args.get('q','')+'%'
        sql = 'SELECT * FROM dishes WHERE deleted=0 AND (casefold(name) LIKE ? OR casefold(ingredients) LIKE ?)'
        params = [query.casefold(),query.casefold()]
        if request.args.get('availability') in ('0','1'):
            sql+=' AND available=?'
            params.append(int(request.args['availability']))
        context['dishes']=db.execute(sql+' ORDER BY id',params).fetchall()
    if section in ('orders','bookings','questions'):
        clauses, params = [], []
        statuses = ORDER_STATUSES if section=='orders' else BOOKING_STATUSES if section=='bookings' else QUESTION_STATUSES
        if request.args.get('status') in statuses:
            clauses.append('x.status=?'); params.append(request.args['status'])
        if request.args.get('date'):
            try:
                start = parse_time(request.args['date']+'T00:00')
                end = parse_time((start.astimezone(local_now().tzinfo)+timedelta(days=1)).replace(hour=0,minute=0).isoformat())
                field = 'start_at' if section=='bookings' else 'created_at'
                clauses.extend([f'x.{field}>=?',f'x.{field}<?']); params.extend([start.isoformat(),end.isoformat()])
            except ValidationError:
                flash('Некорректная дата фильтра.','error')
        if section=='orders':
            for field, allowed in [('paid',('0','1')),('channel',('online','offline')),('fulfillment',('hall','takeaway'))]:
                if request.args.get(field) in allowed:
                    clauses.append(f'x.{field}=?'); params.append(request.args[field])
        if section=='questions':
            if request.args.get('processed') in ('0','1'):
                clauses.append("x.status='done'" if request.args['processed']=='1' else "x.status<>'done'")
            if request.args.get('manager_id',type=int):
                clauses.append('x.manager_id=?'); params.append(request.args.get('manager_id',type=int))
            context['managers']=db.execute("SELECT id,name,login FROM users WHERE role IN ('admin','manager') AND deleted_at IS NULL").fetchall()
        joins = ' LEFT JOIN users m ON x.manager_id=m.id LEFT JOIN users customer ON x.user_id=customer.id' if section=='questions' else ''
        fields = 'x.*,m.login AS manager_login,customer.name AS customer_name,customer.login AS customer_login,customer.phone AS customer_phone,customer.email AS customer_email' if section=='questions' else 'x.*'
        context['rows']=db.execute(f'SELECT {fields} FROM {section} x{joins}'+(' WHERE '+' AND '.join(clauses) if clauses else '')+' ORDER BY x.id DESC',params).fetchall()
    return render_template('workspace.html', **context)


@bp.post('/settings/ai/save')
@roles('admin','manager')
def save_ai():
    try:
        payload = data()
        title = payload.get('title','').strip()
        prompt = payload.get('system_prompt','').strip()
        if not title or not prompt or len(title)>100 or len(prompt)>16000:
            raise ValidationError('Укажите заголовок до 100 символов и системный промпт до 16 000 символов.')
        try:
            ZoneInfo(payload.get('timezone',''))
        except (ZoneInfoNotFoundError,ValueError):
            raise ValidationError('Укажите корректный часовой пояс, например Europe/Samara.')
        hours = {}
        for i in range(7):
            if payload.get(f'closed_{i}'):
                hours[str(i)] = None
            else:
                a,b = payload.get(f'open_{i}',''),payload.get(f'close_{i}','')
                from datetime import datetime
                try:
                    datetime.strptime(a,'%H:%M'); datetime.strptime(b,'%H:%M')
                except ValueError:
                    raise ValidationError('Укажите время открытия и закрытия для каждого рабочего дня.')
                if a>=b:
                    raise ValidationError('Закрытие должно быть позже открытия в тот же день.')
                hours[str(i)]=[a,b]
        values = {k:str(payload.get(k,'')).strip() for k in ('title','address','phone','timezone','system_prompt')}
        assistant_name=payload.get('assistant_name',settings().get('assistant_name','Анастасия')).strip()
        if not assistant_name or len(assistant_name)>60:
            raise ValidationError('Укажите имя администратора до 60 символов.')
        values['assistant_name']=assistant_name
        values['hours']=json.dumps(hours)
        db=get_db(); db.execute('BEGIN IMMEDIATE')
        try:
            db.executemany('UPDATE settings SET value=? WHERE key=?',[(v,k) for k,v in values.items()]); db.commit()
        except Exception:
            db.rollback(); raise
        flash('Настройки сохранены.','success')
    except ValidationError as error:
        return form_failure(error,'web.workspace',section='ai')
    return redirect(url_for('web.workspace',section='ai'))


@bp.post('/settings/services/save')
@roles('admin','manager')
def save_service():
    try:
        payload=data(); item_id=payload.get('id')
        name,description,price=(payload.get(k,'').strip() for k in ('name','description','price'))
        if not name or not description or len(name)>100 or len(description)>6000 or len(price)>300:
            raise ValidationError('Укажите название до 100 символов, описание до 6000 и стоимость до 300.')
        if item_id:
            existing=row_or_404('services',item_id)
            if existing['system']:
                name=existing['name']
            get_db().execute('UPDATE services SET name=?,description=?,price=? WHERE id=?',(name,description,price,item_id))
        else:
            get_db().execute('INSERT INTO services(name,description,price) VALUES (?,?,?)',(name,description,price))
        flash('Услуга сохранена.','success')
    except ValidationError as error:
        return form_failure(error,'web.workspace',section='ai')
    return redirect(url_for('web.workspace',section='ai'))


@bp.post('/settings/services/<int:item_id>/delete')
@roles('admin','manager')
def delete_service(item_id):
    row=row_or_404('services',item_id)
    if row['system']:
        return form_failure('Системную услугу удалить нельзя.','web.workspace',section='ai')
    get_db().execute('DELETE FROM services WHERE id=?',(item_id,))
    flash('Услуга удалена.','success')
    return redirect(url_for('web.workspace',section='ai'))


@bp.post('/settings/menu/save')
@roles('admin','manager')
def save_dish():
    try:
        payload=data(); item_id=payload.get('id')
        name=payload.get('name','').strip()
        if not name or len(name)>150:
            raise ValidationError('Укажите название блюда до 150 символов.')
        category=payload.get('category') or infer_category(name)
        if category not in CATEGORIES:
            raise ValidationError('Выберите вид блюда из списка.')
        values=(name,payload.get('ingredients','')[:2000],payload.get('weight','')[:100],price_to_cents(payload.get('price')),int(bool(payload.get('available'))),category)
        if item_id:
            row_or_404('dishes',item_id)
            get_db().execute('UPDATE dishes SET name=?,ingredients=?,weight=?,price=?,available=?,category=? WHERE id=?',values+(item_id,))
        else:
            get_db().execute('INSERT INTO dishes(name,ingredients,weight,price,available,category) VALUES (?,?,?,?,?,?)',values)
        flash('Блюдо сохранено.','success')
    except ValidationError as error:
        return form_failure(error,'web.workspace',section='menu')
    return redirect(url_for('web.workspace',section='menu'))


@bp.post('/settings/menu/<int:item_id>/delete')
@roles('admin','manager')
def delete_dish(item_id):
    row_or_404('dishes',item_id)
    get_db().execute('UPDATE dishes SET deleted=1,available=0 WHERE id=?',(item_id,))
    flash('Блюдо удалено из меню. История заказов сохранена.','success')
    return redirect(url_for('web.workspace',section='menu'))


@bp.get('/orders/<int:item_id>')
@roles('client','admin','manager','kitchen')
def order_detail(item_id):
    row=row_or_404('orders',item_id)
    if g.user['role']=='client' and row['user_id']!=g.user['id']:
        abort(403)
    return render_template('order.html',order=row,
        items=get_db().execute('SELECT * FROM order_items WHERE order_id=?',(item_id,)).fetchall(),
        events=get_db().execute("SELECT h.*,u.login FROM history h LEFT JOIN users u ON h.author_id=u.id WHERE entity='order' AND entity_id=? ORDER BY h.id",(item_id,)).fetchall())


@bp.post('/orders/<int:item_id>/status')
@roles('admin','manager','kitchen')
def order_status(item_id):
    db=get_db(); db.execute('BEGIN IMMEDIATE')
    try:
        row=row_or_404('orders',item_id)
        payload=data(); status=payload.get('status')
        if status not in ORDER_STATUSES:
            raise ValidationError('Неизвестный статус заказа.')
        transitions={'new':['accepted'],'accepted':['cooking'],'cooking':['ready'],'ready':['issued'] if row['fulfillment']=='takeaway' else ['completed'],'issued':['completed']}
        permitted=transitions.get(row['status'],[])
        if g.user['role']=='kitchen':
            permitted=[s for s in permitted if s not in ('completed','cancelled')]
        elif row['status'] not in ('completed','cancelled'):
            permitted=permitted+['cancelled']
        if status not in permitted:
            raise ValidationError('Такой переход статуса недоступен. Возможно, заказ уже изменён.')
        db.execute('UPDATE orders SET status=? WHERE id=?',(status,item_id))
        history('order',item_id,'Статус: '+ORDER_STATUSES[status])
        notify(row,f'Заказ № {item_id}: {ORDER_STATUSES[status]}.')
        db.commit(); flash('Статус обновлён.','success')
    except ValidationError as error:
        db.rollback(); return form_failure(error,'web.order_detail',item_id=item_id)
    except Exception:
        db.rollback(); raise
    return redirect(url_for('web.order_detail',item_id=item_id))


@bp.post('/orders/<int:item_id>/payment')
@roles('admin','manager')
def payment(item_id):
    row=row_or_404('orders',item_id)
    paid=1 if request.form.get('paid')=='1' else 0
    db=get_db(); db.execute('BEGIN IMMEDIATE')
    try:
        db.execute('UPDATE orders SET paid=? WHERE id=?',(paid,item_id))
        history('order',item_id,'Оплата: '+('Оплачен' if paid else 'Не оплачен'))
        notify(row,f'Заказ № {item_id}: '+('оплачен.' if paid else 'не оплачен.'))
        db.commit()
    except Exception:
        db.rollback(); raise
    return redirect(url_for('web.order_detail',item_id=item_id))


@bp.route('/orders/new',methods=['GET','POST'])
@roles('admin','manager')
def manual_order():
    dishes=get_db().execute('SELECT * FROM dishes WHERE deleted=0 AND available=1').fetchall()
    if request.method=='POST':
        db=get_db()
        try:
            payload=data()
            if not payload.get('customer_name','').strip():
                raise ValidationError('Укажите имя клиента.')
            payload['items']=[{'dish_id':r['id'],'quantity':payload.get(f'quantity_{r["id"]}')} for r in dishes if payload.get(f'quantity_{r["id"]}') not in ('','0',None)]
            db.execute('BEGIN IMMEDIATE')
            item_id=create_order(payload,customer_name=payload['customer_name'].strip()[:100],contact=payload.get('contact','')[:200],channel='offline')
            db.commit()
            return redirect(url_for('web.order_detail',item_id=item_id))
        except ValidationError as error:
            db.rollback(); flash(str(error),'error')
        except Exception:
            db.rollback(); raise
    return render_template('manual_order.html',dishes=dishes,order=None,quantities={})


@bp.route('/orders/<int:item_id>/edit',methods=['GET','POST'])
@roles('admin','manager')
def edit_order(item_id):
    db=get_db(); row=row_or_404('orders',item_id)
    if row['status'] not in ('new','accepted'):
        return form_failure('Редактирование доступно до начала приготовления.','web.order_detail',item_id=item_id)
    dishes=db.execute('SELECT * FROM dishes WHERE deleted=0 AND available=1').fetchall()
    quantities={r['dish_id']:r['quantity'] for r in db.execute('SELECT dish_id,quantity FROM order_items WHERE order_id=?',(item_id,))}
    if request.method=='POST':
        try:
            payload=data()
            payload['items']=[{'dish_id':r['id'],'quantity':payload.get(f'quantity_{r["id"]}')} for r in dishes if payload.get(f'quantity_{r["id"]}') not in ('','0',None)]
            db.execute('BEGIN IMMEDIATE')
            fresh=row_or_404('orders',item_id)
            if fresh['status'] not in ('new','accepted'):
                raise ValidationError('Заказ уже начали готовить.')
            prepared=prepare_order(payload)
            # Retained lines keep the historical unit price; new lines use current menu prices.
            old={r['dish_id']:r['price'] for r in db.execute('SELECT dish_id,price FROM order_items WHERE order_id=?',(item_id,))}
            for i in prepared['items']:
                i['price']=old.get(i['dish_id'],i['price'])
            total=sum(i['quantity']*i['price'] for i in prepared['items'])
            db.execute('UPDATE orders SET fulfillment=?,table_id=?,planned_at=?,comment=?,total=? WHERE id=?',
                (prepared['fulfillment'],prepared['table_id'],prepared['planned_at'],prepared['comment'],total,item_id))
            db.execute('DELETE FROM order_items WHERE order_id=?',(item_id,))
            db.executemany('INSERT INTO order_items(order_id,dish_id,name,quantity,price) VALUES (?,?,?,?,?)',[(item_id,i['dish_id'],i['name'],i['quantity'],i['price']) for i in prepared['items']])
            history('order',item_id,'Состав или время заказа изменены сотрудником')
            notify(fresh,f'Заказ № {item_id} изменён менеджером. Проверьте обновлённые данные в разделе заказов.')
            db.commit(); return redirect(url_for('web.order_detail',item_id=item_id))
        except ValidationError as error:
            db.rollback(); flash(str(error),'error')
        except Exception:
            db.rollback(); raise
    return render_template('manual_order.html',dishes=dishes,order=row,quantities=quantities)


@bp.route('/bookings/new',methods=['GET','POST'])
@bp.route('/bookings/<int:item_id>/edit',methods=['GET','POST'])
@roles('admin','manager')
def booking_form(item_id=None):
    db=get_db(); row=row_or_404('bookings',item_id) if item_id else None
    if row and row['status']!='confirmed':
        return form_failure('Изменять можно только действующую бронь.','web.workspace',section='bookings')
    if request.method=='POST':
        try:
            payload=data()
            if not payload.get('customer_name','').strip():
                raise ValidationError('Укажите имя клиента.')
            db.execute('BEGIN IMMEDIATE')
            if row:
                fresh=row_or_404('bookings',item_id)
                if fresh['status']!='confirmed':
                    raise ValidationError('Бронь уже изменена.')
                prepared=prepare_booking(payload,exclude=item_id)
                db.execute('UPDATE bookings SET customer_name=?,contact=?,table_id=?,whole=?,guests=?,start_at=?,end_at=?,comment=? WHERE id=?',
                    (payload['customer_name'].strip()[:100],payload.get('contact','')[:200],prepared['table_id'],prepared['whole'],prepared['guests'],prepared['start_at'],prepared['end_at'],prepared['comment'],item_id))
                history('booking',item_id,'Бронь изменена сотрудником')
                notify(row,f'Бронирование № {item_id} изменено менеджером. Проверьте новые данные в разделе бронирований.')
            else:
                create_booking(payload,customer_name=payload['customer_name'].strip()[:100],contact=payload.get('contact','')[:200])
            db.commit(); flash('Бронирование сохранено.','success')
            return redirect(url_for('web.workspace',section='bookings'))
        except ValidationError as error:
            db.rollback(); flash(str(error),'error')
        except Exception:
            db.rollback(); raise
    return render_template('booking_form.html',booking=row)


@bp.post('/bookings/<int:item_id>/status')
@roles('admin','manager')
def booking_status(item_id):
    db=get_db(); db.execute('BEGIN IMMEDIATE')
    try:
        row=row_or_404('bookings',item_id); status=request.form.get('status')
        if row['status']!='confirmed' or status not in ('cancelled','completed'):
            raise ValidationError('Недопустимое изменение статуса бронирования.')
        if status=='completed' and parse_time(row['end_at'])>now():
            raise ValidationError('Завершить бронь можно после окончания её интервала.')
        db.execute('UPDATE bookings SET status=? WHERE id=?',(status,item_id))
        history('booking',item_id,'Статус: '+BOOKING_STATUSES[status])
        notify(row,f'Бронирование № {item_id}: {BOOKING_STATUSES[status]}.')
        db.commit()
    except ValidationError as error:
        db.rollback(); return form_failure(error,'web.workspace',section='bookings')
    except Exception:
        db.rollback(); raise
    return redirect(url_for('web.workspace',section='bookings'))


@bp.get('/questions/<int:item_id>')
@roles('client','admin','manager')
def question_detail(item_id):
    row=row_or_404('questions',item_id)
    if g.user['role']=='client' and row['user_id']!=g.user['id']:
        abort(403)
    manager=get_db().execute('SELECT login,name FROM users WHERE id=?',(row['manager_id'],)).fetchone()
    return render_template('question.html',question=row,manager=manager,messages=message_payload(row['conversation_id']))


@bp.get('/api/questions/<int:item_id>/messages')
@roles('client','admin','manager')
def question_messages(item_id):
    row=row_or_404('questions',item_id)
    if g.user['role']=='client' and row['user_id']!=g.user['id']:
        abort(403)
    return jsonify(html=render_template('_question_messages.html',messages=message_payload(row['conversation_id'])), status=row['status'])


@bp.post('/questions/<int:item_id>/update')
@roles('client','admin','manager')
def question_update(item_id):
    db=get_db(); db.execute('BEGIN IMMEDIATE')
    try:
        row=row_or_404('questions',item_id); payload=data()
        staff=g.user['role'] in ('admin','manager')
        if not staff and row['user_id']!=g.user['id']:
            abort(403)
        reply=payload.get('reply','').strip()
        if len(reply)>6000:
            raise ValidationError('Ответ должен быть не длиннее 6000 символов.')
        status=payload.get('status',row['status']) if staff else ('working' if row['status'] in ('waiting','done') else row['status'])
        if status not in QUESTION_STATUSES:
            raise ValidationError('Неизвестный статус обращения.')
        if not staff and not reply:
            raise ValidationError('Введите ответ.')
        manager_id=row['manager_id']
        if staff and (status!='new' or reply):
            if manager_id and manager_id!=g.user['id']:
                raise ValidationError('Обращение уже взял другой сотрудник.')
            manager_id=g.user['id']
        if reply:
            add_message(row['conversation_id'],'manager' if staff else 'user',reply,g.user['id'],{'question_id':item_id})
        db.execute('UPDATE questions SET status=?,manager_id=?,completed_at=? WHERE id=?',
            (status,manager_id,(row['completed_at'] or stamp()) if status=='done' else None,item_id))
        history('question',item_id,'Статус: '+QUESTION_STATUSES[status])
        if status!=row['status']:
            add_message(row['conversation_id'],'system',f'Обращение № {item_id}: {QUESTION_STATUSES[status]}.')
        db.commit(); flash('Обращение обновлено.','success')
    except ValidationError as error:
        db.rollback(); return form_failure(error,'web.question_detail',item_id=item_id)
    except Exception:
        db.rollback(); raise
    return redirect(url_for('web.question_detail',item_id=item_id))


@bp.get('/admin')
@roles('admin')
def administration():
    db=get_db()
    query=request.args.get('q','').strip()[:200]
    role=request.args.get('role','')
    user_id=request.args.get('user_id',type=int)
    conditions=['deleted_at IS NULL']; parameters=[]
    if role in ROLES:
        conditions.append('role=?'); parameters.append(role)
    if user_id:
        conditions.append('id=?'); parameters.append(user_id)
    if query:
        conditions.append('(casefold(name) LIKE ? OR casefold(login) LIKE ? OR casefold(email) LIKE ?)')
        parameters.extend(['%'+query.casefold()+'%']*3)
    users=db.execute('SELECT id,name,login,phone,email,role,blocked FROM users WHERE '+' AND '.join(conditions)+' ORDER BY id',parameters).fetchall()
    choices=db.execute('SELECT id,name,login FROM users WHERE deleted_at IS NULL ORDER BY casefold(name),id').fetchall()
    return render_template('administration.html',users=users,user_choices=choices,key_present=bool(settings()['api_key']))


@bp.post('/admin/users/<int:item_id>/delete')
@roles('admin')
def delete_user(item_id):
    db=get_db(); db.execute('BEGIN IMMEDIATE')
    try:
        row=db.execute('SELECT id,role FROM users WHERE id=? AND deleted_at IS NULL',(item_id,)).fetchone()
        if not row:
            abort(404)
        if item_id==g.user['id']:
            raise ValidationError('Нельзя удалить пользователя, под которым вы сейчас вошли.')
        if row['role']=='admin' and db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND deleted_at IS NULL AND blocked=0").fetchone()[0]<=1:
            raise ValidationError('Нельзя удалить последнего администратора.')
        # Keep order/chat authorship intact, while revoking every existing session.
        db.execute('UPDATE users SET deleted_at=? WHERE id=?',(stamp(),item_id))
        db.execute("UPDATE questions SET manager_id=NULL,status=CASE WHEN status='working' THEN 'new' ELSE status END WHERE manager_id=? AND status<>'done'",(item_id,))
        history('user',item_id,'Пользователь удалён; вход закрыт, история сохранена')
        db.commit(); flash('Пользователь удалён. История заказов и диалогов сохранена.','success')
    except ValidationError as error:
        db.rollback(); return form_failure(error,'web.administration')
    except Exception:
        db.rollback(); raise
    return redirect(url_for('web.administration'))


@bp.post('/admin/users')
@roles('admin')
def create_user():
    try:
        values=user_values(request.form,request.form.get('role'))
        get_db().execute('INSERT INTO users(name,login,password_hash,phone,email,role) VALUES (?,?,?,?,?,?)',values)
        flash('Пользователь создан.','success')
    except ValidationError as error:
        return form_failure(error,'web.administration')
    except sqlite3.IntegrityError:
        return form_failure('Логин, телефон или e-mail уже используется.','web.administration')
    return redirect(url_for('web.administration'))


@bp.post('/admin/users/<int:item_id>/edit')
@roles('admin')
def edit_user(item_id):
    db=get_db(); db.execute('BEGIN IMMEDIATE')
    try:
        existing=db.execute('SELECT * FROM users WHERE id=? AND deleted_at IS NULL',(item_id,)).fetchone()
        if not existing:
            abort(404)
        fields=request.form.to_dict()
        new_password=fields.get('password','')
        fields['password']=new_password or 'temporary-validation-password'
        name,login,hashed,phone,email,role=user_values(fields,fields.get('role'))
        blocked=1 if fields.get('blocked')=='1' else 0
        if item_id==g.user['id'] and (blocked or role!='admin'):
            raise ValidationError('Нельзя заблокировать себя или снять с себя роль администратора.')
        if existing['role']=='admin' and not existing['blocked'] and (blocked or role!='admin'):
            if db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND deleted_at IS NULL AND blocked=0").fetchone()[0]<=1:
                raise ValidationError('Должен оставаться хотя бы один активный администратор.')
        db.execute('UPDATE users SET name=?,login=?,password_hash=?,phone=?,email=?,role=?,blocked=? WHERE id=?',
            (name,login,hashed if new_password else existing['password_hash'],phone,email,role,blocked,item_id))
        history('user',item_id,'Учётная запись изменена' + ('; заблокирована' if blocked else '; активна'))
        db.commit(); flash('Пользователь сохранён.','success')
    except ValidationError as error:
        db.rollback(); return form_failure(error,'web.administration')
    except sqlite3.IntegrityError:
        db.rollback(); return form_failure('Логин, телефон или e-mail уже используется.','web.administration')
    except Exception:
        db.rollback(); raise
    return redirect(url_for('web.administration'))


@bp.post('/admin/key')
@roles('admin')
def save_key():
    payload=data(); key=payload.get('api_key','').strip()
    if not key or len(key)>1000:
        raise ValidationError('Введите API-ключ длиной до 1000 символов.')
    get_db().execute("UPDATE settings SET value=? WHERE key='api_key'",(key,))
    return jsonify(ok=True,message='Ключ сохранён. Его значение больше не отображается.')


@bp.post('/admin/key/check')
@roles('admin')
def check_key():
    from flask import current_app
    from openai import OpenAI
    key=data().get('api_key','').strip() or settings()['api_key']
    if not key:
        raise ValidationError('Сначала введите или сохраните API-ключ.')
    try:
        client=current_app.config.get('LLM_CLIENT') or OpenAI(api_key=key,timeout=60,max_retries=0)
        client.responses.create(model=current_app.config['LLM_MODEL'], input='Ответь одним словом: готово.', max_output_tokens=64,store=False)
        return jsonify(ok=True,message='Подключение к gpt-6.1-terra работает.')
    except (APIError,OSError,ValueError):
        return jsonify(error='Проверка не прошла. Проверьте ключ, доступ к модели, баланс API и подключение к интернету.'), 502
