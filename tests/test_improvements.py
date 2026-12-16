from types import SimpleNamespace
import json
from restaurant.db import get_db, init_db
from restaurant.domain import create_booking, password_hash


def make_booking_card(client, booking_data):
    response=client.post('/api/drafts',json={'kind':'booking','payload':booking_data|{'table_id':None}})
    assert response.status_code==200,response.get_json()
    return response.get_json()['draft_token']


def test_login_accepts_login_phone_and_email(client,app):
    with app.app_context():
        get_db().execute("UPDATE users SET phone='+79991234567' WHERE login='client'")
    for identifier in ('CLIENT','client@test.local','8 (999) 123-45-67'):
        client.post('/logout')
        response=client.post('/login',data={'identifier':identifier,'password':'Test123!'})
        assert response.status_code==302
        with client.session_transaction() as session:
            assert session.get('user_id')


def test_delete_user_revokes_existing_sessions_preserves_history(client,login,app,order_data):
    uid=login(client,'client')
    token=client.post('/api/drafts',json={'kind':'order','payload':order_data}).get_json()['draft_token']
    assert client.post(f'/api/drafts/{token}/confirm',json={}).status_code==200
    admin=app.test_client(); login(admin,'admin')
    assert admin.post(f'/admin/users/{uid}/delete').status_code==302
    assert client.get('/my/orders').status_code==302
    with app.app_context():
        db=get_db()
        assert db.execute('SELECT deleted_at FROM users WHERE id=?',(uid,)).fetchone()[0]
        assert db.execute('SELECT user_id FROM orders').fetchone()[0]==uid
        assert db.execute('SELECT COUNT(*) FROM conversations WHERE user_id=?',(uid,)).fetchone()[0]>0
    assert client.post('/login',data={'identifier':'client','password':'Test123!'}).status_code==200
    with client.session_transaction() as session:
        assert not session.get('user_id')


def test_only_admin_can_delete_and_cannot_delete_self(client,login,app):
    uid=login(client,'client')
    assert client.post('/admin/users/2/delete').status_code==403
    aid=login(client,'admin')
    client.post(f'/admin/users/{aid}/delete')
    with app.app_context():
        assert get_db().execute('SELECT deleted_at FROM users WHERE id=?',(aid,)).fetchone()[0] is None


def test_edit_block_unblock_and_password(client,login,app):
    uid=login(client,'client'); admin=app.test_client(); login(admin,'admin')
    fields={'name':'Новое имя','login':'client','phone':'','email':'client@test.local','role':'client','password':'','blocked':'1'}
    assert admin.post(f'/admin/users/{uid}/edit',data=fields).status_code==302
    assert client.get('/my/orders').status_code==302
    with app.app_context():
        row=get_db().execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
        assert row['blocked']==1 and row['name']=='Новое имя' and row['password_hash']==password_hash('Test123!')
    assert client.post('/login',data={'identifier':'client','password':'Test123!'}).status_code==200
    fields.pop('blocked'); fields['password']='Newpass123!'
    admin.post(f'/admin/users/{uid}/edit',data=fields)
    assert client.post('/login',data={'identifier':'client','password':'Newpass123!'}).status_code==302


def test_edit_rejects_duplicate_and_self_block(client,login,app):
    aid=login(client,'admin')
    fields={'name':'Админ','login':'admin','phone':'','email':'admin@test.local','role':'admin','blocked':'1'}
    client.post(f'/admin/users/{aid}/edit',data=fields)
    fields.update(login='client',email='client@test.local'); fields.pop('blocked')
    client.post(f'/admin/users/{aid}/edit',data=fields)
    with app.app_context():
        row=get_db().execute('SELECT * FROM users WHERE id=?',(aid,)).fetchone()
        assert row['login']=='admin' and row['blocked']==0


def test_admin_combined_filters_casefold_names(client,login,app):
    login(client,'admin')
    with app.app_context():
        uid=get_db().execute('INSERT INTO users(name,login,password_hash,email,role) VALUES (?,?,?,?,?)',
            ('Екатерина','katya',password_hash('Test123!'),'katya@example.com','manager')).lastrowid
    for query in ('ЕКАТЕРИНА','KATYA','KATYA@EXAMPLE.COM'):
        response=client.get('/admin',query_string={'q':query,'role':'manager','user_id':uid})
        body=response.get_data(as_text=True).split('<tbody>')[1].split('</tbody>')[0]
        assert 'katya@example.com' in body and 'admin@test.local' not in body
    body=client.get('/admin?role=kitchen').get_data(as_text=True).split('<tbody>')[1].split('</tbody>')[0]
    assert 'kitchen@test.local' in body and 'katya@example.com' not in body


def test_admin_dialogs_are_inside_body_and_unique(client,login):
    from html.parser import HTMLParser
    class Structure(HTMLParser):
        def __init__(self):
            super().__init__(); self.in_body=False; self.dialog_ids=[]; self.before_body=[]
        def handle_starttag(self,tag,attrs):
            if tag=='body': self.in_body=True
            if tag=='dialog':
                ident=dict(attrs).get('id'); self.dialog_ids.append(ident)
                if not self.in_body: self.before_body.append(ident)
    login(client,'admin'); parser=Structure(); parser.feed(client.get('/admin').get_data(as_text=True))
    assert not parser.before_body
    assert len(parser.dialog_ids)==len(set(parser.dialog_ids))
    assert any(ident.startswith('edit-user-') for ident in parser.dialog_ids)


def test_settings_and_order_navigation_by_role(client,login):
    login(client,'manager')
    settings=client.get('/settings/ai').get_data(as_text=True)
    assert 'Настройки сайта' in settings and 'Обработка заказов' in settings
    assert 'aria-label="Обработка заказов"' not in settings
    orders=client.get('/settings/orders').get_data(as_text=True)
    assert 'aria-label="Обработка заказов"' in orders
    assert 'Настройки AI-администратора' not in orders
    login(client,'kitchen')
    kitchen=client.get('/settings/orders').get_data(as_text=True)
    assert 'Администрирование</a>' not in kitchen and 'Вопросы клиентов</a>' not in kitchen


def test_question_list_shows_customer(client,login):
    login(client,'client')
    token=client.post('/api/drafts',json={'kind':'question','payload':{'question':'Вопрос клиента'}}).get_json()['draft_token']
    client.post(f'/api/drafts/{token}/confirm',json={})
    login(client,'manager')
    html=client.get('/settings/questions').get_data(as_text=True)
    assert '<th>Клиент</th>' in html and 'client@test.local' in html and 'Вопрос клиента' in html


def test_login_restores_latest_dialog_and_history_access(client,login,app):
    from restaurant.domain import add_message
    login(client,'client')
    old=client.get('/api/chat').get_json()['conversation_id']
    with app.app_context():
        add_message(old,'user','Предыдущая переписка')
    client.post('/logout')
    client.get('/')
    assert client.post('/login',data={'identifier':'client','password':'Test123!'}).status_code==302
    state=client.get('/api/chat').get_json()
    assert state['conversation_id']==old
    assert any(m['content']=='Предыдущая переписка' for m in state['messages'])
    assert 'Все диалоги' in client.get('/').get_data(as_text=True)


def test_login_retains_meaningful_guest_dialog(client,login,app):
    from restaurant.domain import add_message
    login(client,'client'); previous=client.get('/api/chat').get_json()['conversation_id']
    client.post('/logout'); guest=client.get('/api/chat').get_json()['conversation_id']
    with app.app_context():
        add_message(guest,'user','Гостевой вопрос')
    client.post('/login',data={'identifier':'client','password':'Test123!'})
    assert client.get('/api/chat').get_json()['conversation_id']==guest
    assert client.get(f'/api/chat?conversation_id={previous}').status_code==200


def test_empty_conversations_not_in_history_and_removed_on_new_chat(client,login,app):
    login(client,'client')
    first=client.get('/api/chat').get_json()['conversation_id']
    assert f'ДИАЛОГ № {first}' not in client.get('/my/dialogs').get_data(as_text=True)
    second=client.post('/api/chat/new',json={}).get_json()['conversation_id']
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM conversations').fetchone()[0] == 1
    assert f'ДИАЛОГ № {second}' not in client.get('/my/dialogs').get_data(as_text=True)
    client.post('/logout')
    with app.app_context():
        assert get_db().execute('SELECT 1 FROM conversations WHERE id=?',(second,)).fetchone() is None


def test_migration_keeps_user_settings_and_removes_only_old_service(app):
    with app.app_context():
        db=get_db()
        db.execute('ALTER TABLE users DROP COLUMN deleted_at')
        db.execute('ALTER TABLE dishes DROP COLUMN category')
        db.execute("DELETE FROM settings WHERE key='migration_service_whole_removed'")
        db.execute("UPDATE settings SET value='Мой промпт: ты Анастасия' WHERE key='system_prompt'")
        db.execute("UPDATE settings SET value='private-test-key' WHERE key='api_key'")
        db.execute("INSERT INTO services(name,description,price,system) VALUES ('Забронировать весь ресторан','Старое описание','По договорённости',1)")
        db.execute("INSERT INTO services(name,description,price) VALUES ('Юбилеи, корпоративы, праздники...','Моё описание','10 000 ₽')")
        init_db(); init_db()
        assert db.execute("SELECT value FROM settings WHERE key='system_prompt'").fetchone()[0]=='Мой промпт: ты Анастасия'
        assert db.execute("SELECT value FROM settings WHERE key='api_key'").fetchone()[0]=='private-test-key'
        assert db.execute("SELECT COUNT(*) FROM services WHERE name='Забронировать весь ресторан'").fetchone()[0]==0
        assert db.execute("SELECT description FROM services WHERE name='Юбилеи, корпоративы, праздники...'").fetchone()[0]=='Моё описание'
        assert db.execute('SELECT category FROM dishes WHERE id=1').fetchone()[0]=='Салаты'
        assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0]==5


def test_category_edit_and_grouped_public_menu(client,login,app):
    login(client,'manager')
    assert client.post('/settings/menu/save',data={'id':1,'name':'Салат','ingredients':'Томаты','weight':'200 г','price':'500','available':1,'category':'Салаты'}).status_code==302
    html=client.get('/').get_data(as_text=True)
    assert 'menu-group-title">Салаты' in html
    assert 'Секретное недоступное блюдо' not in html
    html=client.get('/settings/menu?availability=1').get_data(as_text=True)
    assert 'Секретное недоступное блюдо' not in html
    assert '>Доступно</option>' in html


def test_greeting_has_name_and_no_prototype_footer(client):
    state=client.get('/api/chat').get_json()
    assert 'Меня зовут Анастасия' in state['messages'][0]['content']
    html=client.get('/').get_data(as_text=True)
    assert 'Учебный прототип' not in html
    assert 'data-picker-selected' in html and 'data-picker-search' in html


def test_ai_booking_without_table_shows_plan_and_requires_selection(client,login,booking_data,app):
    login(client)
    token=make_booking_card(client,booking_data)
    state=client.get('/api/chat').get_json()
    card=next(m['draft'] for m in state['messages'] if m.get('draft'))
    assert card['payload']['table_id'] is None
    assert len(card['payload']['tables'])==10
    assert [t['capacity'] for t in card['payload']['tables']]==[4]*5+[6]*5
    assert client.post(f'/api/drafts/{token}/confirm',json={}).status_code==400
    assert client.post(f'/api/drafts/{token}/table',json={'table_id':3}).status_code==200
    assert client.post(f'/api/drafts/{token}/confirm',json={}).status_code==200
    with app.app_context():
        assert get_db().execute('SELECT table_id FROM bookings').fetchone()[0]==3


def test_booking_table_selection_checks_owner_capacity_and_conflicts(client,login,booking_data,app):
    login(client,'client')
    token=make_booking_card(client,booking_data|{'guests':6})
    assert client.post(f'/api/drafts/{token}/table',json={'table_id':1}).status_code==400
    login(client,'other')
    assert client.post(f'/api/drafts/{token}/table',json={'table_id':7}).status_code==404
    login(client,'client')
    assert client.post(f'/api/drafts/{token}/table',json={'table_id':7}).status_code==200
    with app.app_context():
        db=get_db(); db.execute('BEGIN IMMEDIATE')
        create_booking(booking_data|{'table_id':7,'guests':6},customer_name='Другой гость')
        db.commit()
    assert client.post(f'/api/drafts/{token}/confirm',json={}).status_code==400


def test_whole_booking_needs_no_table(client,login,booking_data):
    login(client)
    response=client.post('/api/drafts',json={'kind':'booking','payload':booking_data|{'whole':True,'table_id':None,'guests':40}})
    assert response.status_code==200
    token=response.get_json()['draft_token']
    assert client.post(f'/api/drafts/{token}/table',json={'table_id':3}).status_code==400
    assert client.post(f'/api/drafts/{token}/confirm',json={}).status_code==200


def test_whole_availability_checked_before_guest_count(client,login,booking_data,app):
    from restaurant.ai import available_tables
    from datetime import datetime, timedelta
    login(client)
    with app.app_context():
        db=get_db(); db.execute('BEGIN IMMEDIATE')
        create_booking(booking_data,customer_name='Гость'); db.commit()
        whole=booking_data|{'whole':True,'guests':None,'table_id':None}
        assert available_tables(whole)['whole_available'] is False
        start=datetime.fromisoformat(booking_data['end_at'])
        adjacent=whole|{'start_at':start.isoformat(),'end_at':(start+timedelta(hours=1)).isoformat()}
        assert available_tables(adjacent)['whole_available'] is True
    response=client.post('/api/availability',json=whole)
    assert response.status_code==200 and response.get_json()['whole_available'] is False
    assert client.post('/api/availability',json=whole|{'whole':False}).status_code==400
    assert client.post('/api/drafts',json={'kind':'booking','payload':whole}).status_code==400


def test_day_table_availability_without_time_or_guests(app,future,booking_data):
    from restaurant.ai import day_tables
    with app.app_context():
        db=get_db(); db.execute('BEGIN IMMEDIATE')
        create_booking(booking_data,customer_name='Гость'); db.commit()
        result=day_tables({'date':future.date().isoformat(),'guests':None})
        overlapping=next(slot for slot in result['slots'] if slot['start_at']==future.isoformat())
        assert 1 not in [table['id'] for table in overlapping['tables']]
        assert len(overlapping['tables'])==9
        filtered=day_tables({'date':future.date().isoformat(),'guests':6})
        assert all(table['capacity']==6 for slot in filtered['slots'] for table in slot['tables'])


def test_day_table_availability_when_restaurant_closed(app,future):
    from restaurant.ai import day_tables
    with app.app_context():
        hours=json.loads(get_db().execute("SELECT value FROM settings WHERE key='hours'").fetchone()[0])
        hours[str(future.weekday())]=None
        get_db().execute("UPDATE settings SET value=? WHERE key='hours'",(json.dumps(hours),))
        assert day_tables({'date':future.date().isoformat(),'guests':None})['closed'] is True


def test_ai_function_call_creates_interactive_booking(client,login,app,booking_data):
    login(client); calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        if len(calls)==1:
            return SimpleNamespace(output=[SimpleNamespace(type='function_call',name='prepare_booking',call_id='booking1',arguments=json.dumps(booking_data|{'table_id':None}))],output_text='')
        return SimpleNamespace(output=[],output_text='Выберите понравившийся столик на плане.')
    app.config['LLM_CLIENT']=SimpleNamespace(responses=SimpleNamespace(create=create))
    with app.app_context():
        get_db().execute("UPDATE settings SET value='test-key' WHERE key='api_key'")
    assert client.post('/api/chat/send',json={'message':'Столик на четверых на вечер'}).status_code==200
    assert 'Твоё имя — Анастасия' in calls[0]['instructions']
    assert 'уже вошёл в аккаунт' in calls[0]['instructions']
    assert 'table_id=null' in calls[0]['instructions']
    state=client.get('/api/chat').get_json()
    assert any(m.get('draft',{}).get('kind')=='booking' for m in state['messages'])
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM bookings').fetchone()[0]==0
