import json
import sqlite3
from datetime import timedelta
from pathlib import Path
import click
from .db import get_db, init_db
from .domain import local_now, stamp, password_hash, user_values, add_message
from .catalog import infer_category

DEMO_PASSWORD = 'Demo123!'

DISHES = [
    ('Брускетта с томатами','Чиабатта, томаты, базилик, оливковое масло','180 г',390),
    ('Тёплый салат с грушей','Груша, микс салатов, сыр, грецкий орех, мёд','230 г',620),
    ('Цезарь с цыплёнком','Романо, цыплёнок, пармезан, сухарики, соус цезарь','260 г',590),
    ('Тыквенный крем-суп','Тыква, сливки, семечки, овощной бульон','300 г',420),
    ('Суп с белыми грибами','Белые грибы, картофель, лук, сливки','300 г',490),
    ('Паста с креветками','Паста, креветки, томаты, чеснок, сливки','320 г',790),
    ('Ризотто с грибами','Рис арборио, шампиньоны, пармезан, сливочное масло','300 г',690),
    ('Лосось на гриле','Лосось, овощи, лимон, оливковое масло','280 г',1190),
    ('Стейк из говядины','Говядина, картофель, перечный соус','350 г',1490),
    ('Цыплёнок с травами','Цыплёнок, картофель, розмарин, тимьян','340 г',760),
    ('Овощи на гриле','Кабачок, баклажан, перец, томаты','200 г',350),
    ('Картофель с розмарином','Картофель, розмарин, оливковое масло','180 г',240),
    ('Медовик','Мёд, мука, сметана, яйца','150 г',390),
    ('Шоколадный фондан','Тёмный шоколад, мука, яйца, сливочное масло','160 г',450),
    ('Облепиховый чай','Облепиха, апельсин, мёд, вода','600 мл',360),
    ('Домашний лимонад','Лимон, мята, сахар, газированная вода','400 мл',290),
]


def seed_demo():
    db=get_db()
    init_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        if db.execute("SELECT 1 FROM settings WHERE key='demo_seeded'").fetchone():
            db.rollback()
            return False
        user_ids={}
        for login,name,role in [('admin','Алексей','admin'),('manager','Мария','manager'),('kitchen','Шеф-повар','kitchen'),('client','Анна','client'),('client2','Дмитрий','client')]:
            existing=db.execute('SELECT id FROM users WHERE login=?',(login,)).fetchone()
            if not existing:
                uid=db.execute('INSERT INTO users(name,login,password_hash,email,role) VALUES (?,?,?,?,?)',
                    (name,login,password_hash(DEMO_PASSWORD),login+'@demo.local',role)).lastrowid
            else:
                uid=existing['id']
            user_ids[login]=uid
        for name,description,price in [
            ('Наше меню','Сезонные блюда, знакомые вкусы и немного вдохновения от шефа. Помогу выбрать ужин и учту ваши пожелания.','Блюда от 240 ₽'),
            ('Забронировать столик','Тихий вечер вдвоём или встреча с друзьями. Выберите время и столик на 4 или 6 гостей.','Бесплатно'),
            ('Заказ навынос','Любимые блюда можно забрать с собой. Выберите состав заказа и удобное время получения.','По стоимости блюд'),
            ('Юбилеи, корпоративы, праздники...','Особенный вечер для вашей компании. Поможем организовать праздник; можно забронировать весь ресторан до 50 гостей без выбора отдельных столиков.','По согласованию')]:
            if not db.execute('SELECT 1 FROM services WHERE name=?',(name,)).fetchone():
                db.execute('INSERT INTO services(name,description,price) VALUES (?,?,?)',(name,description,price))
        dish_ids=[]
        for index,(name,ingredients,weight,price) in enumerate(DISHES):
            existing=db.execute('SELECT id FROM dishes WHERE name=?',(name,)).fetchone()
            dish_ids.append(existing['id'] if existing else db.execute('INSERT INTO dishes(name,ingredients,weight,price,available,category) VALUES (?,?,?,?,?,?)',
                (name,ingredients,weight,price*100,0 if index in (8,13) else 1,infer_category(name))).lastrowid)
        tomorrow=(local_now()+timedelta(days=1)).replace(hour=19,minute=0,second=0,microsecond=0)
        def utc(dt):
            from datetime import timezone
            return dt.astimezone(timezone.utc).isoformat()
        for i,status in enumerate(['new','accepted','cooking','ready','issued','completed','cancelled']):
            conv=db.execute('INSERT INTO conversations(user_id,title,created_at) VALUES (?,?,?)',(user_ids['client'],'Заказ к ужину · '+str(i+1),stamp())).lastrowid
            add_message(conv,'user','Хочу заказать ужин к 19:00.',user_ids['client'])
            add_message(conv,'assistant','Подготовила ваш заказ. Проверьте состав и время получения.')
            fulfillment='takeaway' if status=='issued' or i%2 else 'hall'
            order=db.execute('''INSERT INTO orders(user_id,customer_name,created_by,conversation_id,channel,fulfillment,table_id,created_at,planned_at,status,paid,total,comment)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (user_ids['client'],'Анна',user_ids['manager'] if i%2 else user_ids['client'],conv,'offline' if i%2 else 'online',fulfillment,1 if fulfillment=='hall' else None,stamp(),utc(tomorrow),status,1 if i%2 else 0,118000,'Без острых специй')).lastrowid
            db.execute('INSERT INTO order_items(order_id,dish_id,name,quantity,price) VALUES (?,?,?,?,?)',(order,dish_ids[2],DISHES[2][0],2,59000))
            add_message(conv,'system',f'Заказ № {order} сохранён. Это демонстрационная история.')
            db.execute('INSERT INTO history(entity,entity_id,action,author_id,created_at) VALUES (?,?,?,?,?)',('order',order,'Демонстрационный заказ',user_ids['manager'],stamp()))
        for offset,table_id,whole,status in [(1,1,0,'confirmed'),(1,7,0,'confirmed'),(2,None,1,'confirmed'),(-2,3,0,'completed'),(3,5,0,'cancelled')]:
            start=(local_now()+timedelta(days=offset)).replace(hour=19,minute=0,second=0,microsecond=0)
            db.execute('''INSERT INTO bookings(user_id,customer_name,created_by,table_id,whole,guests,start_at,end_at,created_at,status,comment)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)''',(user_ids['client'],'Анна',user_ids['manager'],table_id,whole,30 if whole else 4,utc(start),utc(start+timedelta(hours=2)),stamp(),status,'Семейный праздник' if whole else 'У окна, если возможно'))
        for i,status in enumerate(['new','working','waiting','done']):
            question=['Можно ли прийти с небольшой собакой?','Можно ли заказать торт с надписью?','Нужна помощь с организацией юбилея.','Есть ли детские стульчики?'][i]
            conv=db.execute('INSERT INTO conversations(user_id,title,created_at) VALUES (?,?,?)',(user_ids['client'],question,stamp())).lastrowid
            msg=add_message(conv,'user',question,user_ids['client'])
            add_message(conv,'assistant','У меня нет точной информации. Могу передать вопрос менеджеру.')
            qid=db.execute('INSERT INTO questions(user_id,conversation_id,message_id,question,status,manager_id,created_at,completed_at) VALUES (?,?,?,?,?,?,?,?)',
                (user_ids['client'],conv,msg,question,status,None if status=='new' else user_ids['manager'],stamp(),stamp() if status=='done' else None)).lastrowid
            if status=='waiting':
                add_message(conv,'manager','На какую дату вы планируете праздник и сколько будет гостей?',user_ids['manager'],{'question_id':qid})
            if status=='done':
                add_message(conv,'manager','Да, детские стульчики есть. При бронировании укажите, сколько потребуется.',user_ids['manager'],{'question_id':qid})
        db.execute("INSERT INTO settings VALUES ('demo_seeded',?)",(stamp(),))
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise


def register_commands(app):
    @app.cli.command('init-db')
    def init_command():
        """Create schema without deleting existing data."""
        init_db(); click.echo('База данных подготовлена.')

    @app.cli.command('seed-demo')
    def demo_command():
        """Add reproducible demo data once."""
        created=seed_demo()
        click.echo('Демонстрационные данные созданы. Вход: admin@demo.local / Demo123!' if created else 'Демонстрационные данные уже созданы. Изменений нет.')

    @app.cli.command('create-admin')
    @click.option('--name',prompt='Имя')
    @click.option('--login',prompt='Логин')
    @click.option('--email',prompt='E-mail')
    @click.password_option(prompt='Пароль')
    def admin_command(name,login,email,password):
        """Create the initial administrator."""
        try:
            values=user_values(dict(name=name,login=login,email=email,password=password),'admin')
            get_db().execute('INSERT INTO users(name,login,password_hash,phone,email,role) VALUES (?,?,?,?,?,?)',values)
            click.echo('Администратор создан.')
        except (ValueError,sqlite3.IntegrityError):
            raise click.ClickException('Проверьте поля и уникальность логина/e-mail. Пароль — минимум 6 символов.')

    @app.cli.command('reset-db')
    @click.confirmation_option(prompt='Удалить ВСЕ данные ресторана, включая пользователей и API-ключ?')
    def reset_command():
        """Delete all application records, explicitly confirmed by the operator."""
        db=get_db()
        db.execute('PRAGMA foreign_keys=OFF')
        db.execute('BEGIN IMMEDIATE')
        try:
            names=[r['name'] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for name in names:
                db.execute('DROP TABLE "'+name.replace('"','""')+'"')
            db.commit()
        except Exception:
            db.rollback(); raise
        finally:
            db.execute('PRAGMA foreign_keys=ON')
        init_db(); click.echo('База очищена и подготовлена.')
