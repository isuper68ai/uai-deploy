import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace
import pytest
from restaurant.db import get_db
from restaurant.domain import ValidationError, create_booking, create_order, password_hash, prepare_booking, stamp
from restaurant.seed import seed_demo


def draft(client,kind,payload):
    result=client.post('/api/drafts',json={'kind':kind,'payload':payload})
    assert result.status_code==200,result.get_json()
    return result.get_json()['draft_token']


def confirm(client,token):
    return client.post('/api/drafts/'+token+'/confirm',json={})


@pytest.mark.parametrize('role,allowed',[
    ('admin',{'ai','menu','orders','bookings','questions'}),
    ('manager',{'ai','menu','orders','bookings','questions'}),
    ('kitchen',{'orders'}),('client',set())])
def test_workspace_permissions_and_templates(client,login,role,allowed):
    login(client,role)
    for section in ('ai','menu','orders','bookings','questions'):
        response=client.get('/settings/'+section)
        assert response.status_code==(200 if section in allowed else 403),section
    assert client.get('/admin').status_code==(200 if role=='admin' else 403)


def test_kitchen_cannot_use_chat_or_mutate_menu(client,login):
    login(client,'kitchen')
    assert client.post('/api/chat/send',json={'message':'Привет'}).status_code==403
    assert client.post('/settings/menu/save',data={'name':'Подмена','price':'1'}).status_code==403
    assert client.post('/admin/users',data={}).status_code==403


def test_registration_contact_normalization_and_client_role(client,app):
    response=client.post('/register',data={'name':'Иван','login':'ivan','password':'Test123!','phone':'8 (999) 123-45-67','email':'IVAN@EXAMPLE.COM','role':'admin'})
    assert response.status_code==302
    with app.app_context():
        row=get_db().execute("SELECT * FROM users WHERE login='ivan'").fetchone()
        assert row['role']=='client' and row['phone']=='+79991234567' and row['email']=='ivan@example.com'
        assert row['password_hash']==password_hash('Test123!')
    client.post('/logout')
    assert client.post('/login',data={'identifier':'+7 999 123 45 67','password':'Test123!'}).status_code==302


@pytest.mark.parametrize('contact',[{}, {'email':'bad'}, {'phone':'123'}])
def test_registration_requires_valid_contact(client,contact):
    response=client.post('/register',data={'name':'Иван','login':'ivan','password':'Test123!',**contact})
    assert response.status_code==200
    assert 'notice error' in response.get_data(as_text=True)


def test_duplicate_contact_rejected(client):
    for login_name,phone in [('ivan','8 999 123-45-67'),('petr','+7 999 1234567')]:
        response=client.post('/register',data={'name':'Иван','login':login_name,'password':'Test123!','phone':phone})
    assert 'уже используется' in response.get_data(as_text=True)


def test_guest_conversation_claim_and_privacy(client,login,app):
    cid=client.get('/api/chat').get_json()['conversation_id']
    assert client.post('/login',data={'identifier':'client@test.local','password':'Test123!'}).status_code==302
    with app.app_context():
        row=get_db().execute('SELECT * FROM conversations WHERE id=?',(cid,)).fetchone()
        assert row['user_id'] is not None and row['guest_token'] is None
    client.post('/logout')
    assert client.get('/api/chat?conversation_id='+str(cid)).status_code==404
    login(client,'other')
    assert client.get('/api/chat?conversation_id='+str(cid)).status_code==404


def test_guest_requires_login_to_confirm(client,order_data):
    token=draft(client,'order',order_data)
    assert confirm(client,token).status_code==401


def test_foreign_draft_token_cannot_create_operation(client,login,app,order_data):
    login(client,'client'); token=draft(client,'order',order_data)
    login(client,'other')
    assert confirm(client,token).status_code==404
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0


def test_malformed_draft_payload_is_validation_error(client):
    assert client.post('/api/drafts',json={'kind':'order','payload':[]}).status_code==400


def test_pending_chat_lease_prevents_second_send(client,app,login):
    login(client)
    cid=client.get('/api/chat').get_json()['conversation_id']
    with app.app_context():
        from restaurant.domain import add_message
        add_message(cid,'user','Первый запрос',metadata={'state':'pending','started_at':stamp()})
    assert client.post('/api/chat/send',json={'message':'Второй запрос'}).status_code==400


def test_manual_order_and_booking_edit(client,login,order_data,booking_data,app):
    login(client,'manager')
    response=client.post('/orders/new',data={'customer_name':'Олег','quantity_1':'2','fulfillment':'takeaway','planned_at':order_data['planned_at']})
    assert response.status_code==302 and '/orders/' in response.location
    with app.app_context():
        order=get_db().execute('SELECT * FROM orders').fetchone()
        assert order['channel']=='offline' and order['total']==100000
    response=client.post('/bookings/new',data=booking_data|{'customer_name':'Олег'})
    assert response.status_code==302
    with app.app_context():
        item_id=get_db().execute('SELECT id FROM bookings').fetchone()[0]
    response=client.post(f'/bookings/{item_id}/edit',data=booking_data|{'customer_name':'Олег','table_id':2})
    assert response.status_code==302
    with app.app_context():
        assert get_db().execute('SELECT table_id FROM bookings').fetchone()[0]==2


def test_order_confirmation_idempotency_and_snapshot(client,login,app,order_data):
    login(client)
    token=draft(client,'order',order_data)
    first=confirm(client,token).get_json()
    assert first['id']==confirm(client,token).get_json()['id']
    with app.app_context():
        db=get_db(); assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==1
        db.execute('UPDATE dishes SET price=99900 WHERE id=1')
        assert db.execute('SELECT price FROM order_items').fetchone()[0]==50000


def test_price_change_requires_reconfirmation(client,login,app,order_data):
    login(client); token=draft(client,'order',order_data)
    with app.app_context():
        get_db().execute('UPDATE dishes SET price=60000 WHERE id=1')
    assert confirm(client,token).status_code==409
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0
    assert confirm(client,token).status_code==200
    with app.app_context():
        assert get_db().execute('SELECT total FROM orders').fetchone()[0]==120000


def test_unavailable_dishes_hidden_and_rejected(client,order_data):
    html=client.get('/').get_data(as_text=True)
    assert 'Секретное недоступное блюдо' not in html
    order_data['items']=[{'dish_id':2,'quantity':1}]
    assert client.post('/api/drafts',json={'kind':'order','payload':order_data}).status_code==400


def test_dish_becomes_unavailable_before_confirm(client,login,app,order_data):
    login(client); token=draft(client,'order',order_data)
    with app.app_context():
        get_db().execute('UPDATE dishes SET available=0 WHERE id=1')
    assert confirm(client,token).status_code==400


@pytest.mark.parametrize('quantity',[0,-1,1.5,100,True])
def test_invalid_quantities(client,order_data,quantity):
    order_data['items'][0]['quantity']=quantity
    assert client.post('/api/drafts',json={'kind':'order','payload':order_data}).status_code==400


def test_whole_restaurant_conflicts_and_adjacent_is_allowed(client,login,booking_data,app):
    login(client)
    token=draft(client,'booking',booking_data); assert confirm(client,token).status_code==200
    whole=booking_data|{'whole':True,'table_id':None,'guests':40}
    assert client.post('/api/drafts',json={'kind':'booking','payload':whole}).status_code==400
    adjacent=whole|{'start_at':booking_data['end_at'],'end_at':( __import__('datetime').datetime.fromisoformat(booking_data['end_at'])+timedelta(hours=1)).isoformat()}
    second=draft(client,'booking',adjacent); assert confirm(client,second).status_code==200
    table=adjacent|{'whole':False,'table_id':7,'guests':6}
    assert client.post('/api/drafts',json={'kind':'booking','payload':table}).status_code==400


def test_booking_rechecked_on_confirmation(client,login,booking_data):
    login(client)
    first=draft(client,'booking',booking_data); second=draft(client,'booking',booking_data)
    assert confirm(client,first).status_code==200
    assert confirm(client,second).status_code==400


def test_booking_competing_transactions(app,booking_data):
    def reserve():
        with app.app_context():
            db=get_db(); db.execute('BEGIN IMMEDIATE')
            try:
                create_booking(booking_data,customer_name='Гость'); db.commit(); return 'created'
            except ValidationError:
                db.rollback(); return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:reserve(),range(2)))
    assert sorted(results)==['conflict','created']


@pytest.mark.parametrize('change',[{'guests':5},{'start_at':'2000-01-01T19:00'},{'end_at':'2000-01-01T20:00'}])
def test_invalid_booking(client,booking_data,change):
    assert client.post('/api/drafts',json={'kind':'booking','payload':booking_data|change}).status_code==400


def test_order_lifecycle_kitchen_and_payment(client,login,order_data,app):
    login(client); item_id=confirm(client,draft(client,'order',order_data)).get_json()['id']
    login(client,'kitchen')
    assert client.post(f'/orders/{item_id}/payment',data={'paid':'1'}).status_code==403
    for status in ('accepted','cooking','ready','issued'):
        assert client.post(f'/orders/{item_id}/status',data={'status':status}).status_code==302
        with app.app_context():
            assert get_db().execute('SELECT status FROM orders').fetchone()[0]==status
    client.post(f'/orders/{item_id}/status',data={'status':'completed'})
    with app.app_context():
        assert get_db().execute('SELECT status FROM orders').fetchone()[0]=='issued'
    login(client,'manager'); client.post(f'/orders/{item_id}/payment',data={'paid':'1'})
    client.post(f'/orders/{item_id}/status',data={'status':'completed'})
    with app.app_context():
        row=get_db().execute('SELECT * FROM orders').fetchone(); assert row['paid']==1 and row['status']=='completed'


def test_order_ownership_and_cancellation(client,login,order_data,app):
    login(client); item_id=confirm(client,draft(client,'order',order_data)).get_json()['id']
    login(client,'other')
    assert client.get(f'/orders/{item_id}').status_code==403
    assert client.post(f'/api/orders/{item_id}/cancel',json={}).status_code==403
    login(client,'client'); assert client.post(f'/api/orders/{item_id}/cancel',json={}).status_code==200


def test_booking_cancellation_releases_table(client,login,booking_data):
    login(client); item_id=confirm(client,draft(client,'booking',booking_data)).get_json()['id']
    assert client.post(f'/api/bookings/{item_id}/cancel',json={}).status_code==200
    assert client.post('/api/drafts',json={'kind':'booking','payload':booking_data}).status_code==200


def test_manager_reply_and_client_followup_in_same_chat(client,login,app):
    login(client)
    qid=confirm(client,draft(client,'question',{'question':'Можно с собакой?'})).get_json()['id']
    login(client,'manager')
    response=client.post(f'/questions/{qid}/update',data={'status':'waiting','reply':'Какого размера собака?'})
    assert response.status_code==302
    login(client,'client')
    chat=client.get('/api/chat').get_json()
    assert any(m['content']=='Какого размера собака?' and m['role']=='manager' for m in chat['messages'])
    response=client.post('/api/chat/send',json={'message':'Маленькая.'})
    assert response.status_code==200
    with app.app_context():
        assert get_db().execute('SELECT status FROM questions WHERE id=?',(qid,)).fetchone()[0]=='working'
    login(client,'manager'); client.post(f'/questions/{qid}/update',data={'status':'done','reply':'Можно.'})
    with app.app_context():
        assert get_db().execute('SELECT completed_at FROM questions WHERE id=?',(qid,)).fetchone()[0]


def test_llm_failure_preserves_message_and_retry(client,login,app,monkeypatch):
    login(client)
    response=client.post('/api/chat/send',json={'message':'Помогите с ужином'})
    assert response.status_code==503
    message_id=response.get_json()['retry_id']
    def fake_response(cid,mid):
        from restaurant.domain import add_message
        add_message(cid,'assistant','Конечно, помогу!')
    monkeypatch.setattr('restaurant.views.respond',fake_response)
    assert client.post('/api/chat/send',json={'retry_id':message_id}).status_code==200
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM messages WHERE role='user'").fetchone()[0]==1
        assert get_db().execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0
    assert client.post('/api/chat/send',json={'retry_id':message_id}).status_code==400


def test_function_call_roundtrip_uses_available_menu(client,login,app,order_data):
    login(client)
    calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        if len(calls)==1:
            output=SimpleNamespace(type='function_call',name='prepare_order',arguments=json.dumps(order_data),call_id='call1')
            return SimpleNamespace(output=[output],output_text='')
        return SimpleNamespace(output=[],output_text='Проверьте карточку и подтвердите заказ.')
    app.config['LLM_CLIENT']=SimpleNamespace(responses=SimpleNamespace(create=create))
    with app.app_context():
        get_db().execute("UPDATE settings SET value='test-key' WHERE key='api_key'")
    assert client.post('/api/chat/send',json={'message':'Закажите салат'}).status_code==200
    assert 'Секретное недоступное блюдо' not in calls[0]['instructions']
    assert calls[1]['input'][-1]['type']=='function_call_output'
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0
        assert get_db().execute('SELECT COUNT(*) FROM drafts').fetchone()[0]==1


def test_ai_context_contains_previous_card(client,login,app,order_data):
    login(client); draft(client,'order',order_data)
    calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(output=[],output_text='Уточните новое количество порций.')
    app.config['LLM_CLIENT']=SimpleNamespace(responses=SimpleNamespace(create=create))
    with app.app_context():
        get_db().execute("UPDATE settings SET value='test-key' WHERE key='api_key'")
    assert client.post('/api/chat/send',json={'message':'Измени количество в карточке'}).status_code==200
    assert any('Ранее показанная карточка:' in item['content'] and 'quantity' in item['content'] for item in calls[0]['input'])


def test_secrets_not_rendered_and_key_permissions(client,login,app):
    with app.app_context():
        get_db().execute("UPDATE settings SET value='super-secret-api-key' WHERE key='api_key'")
    login(client,'admin')
    html=client.get('/admin').get_data(as_text=True)
    assert 'super-secret-api-key' not in html and password_hash('Test123!') not in html
    login(client,'manager')
    assert client.post('/admin/key',json={'api_key':'new-key'}).status_code==403


def test_csrf_enforced(client,app):
    app.config['DISABLE_CSRF']=False
    assert client.post('/api/chat/new',json={}).status_code==400
    client.get('/')
    with client.session_transaction() as session:
        token=session['csrf']
    assert client.post('/api/chat/new',json={},headers={'X-CSRF-Token':token}).status_code==200


def test_demo_seed_is_repeatable_and_renders_all_detail_pages(app,client,login):
    with app.app_context():
        assert seed_demo() is True
        db=get_db(); counts={table:db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in ('users','dishes','orders','bookings','questions')}
        db.execute("UPDATE dishes SET name='Изменено пользователем' WHERE id=1")
        assert seed_demo() is False
        assert counts=={table:db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in counts}
    login(client,'admin')
    for path in ('/','/admin','/orders/1','/orders/1/edit','/orders/new','/bookings/new','/bookings/1/edit','/questions/1','/my/dialogs','/my/orders','/my/bookings','/my/questions'):
        assert client.get(path).status_code==200,path
