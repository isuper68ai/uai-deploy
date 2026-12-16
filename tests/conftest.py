import sys
from pathlib import Path
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from restaurant import create_app
from restaurant.db import get_db
from restaurant.domain import password_hash, local_now
from datetime import timedelta


@pytest.fixture
def app(tmp_path):
    application=create_app({'TESTING':True,'DATABASE':str(tmp_path/'test.sqlite3'),'SECRET_KEY':'test-secret','DISABLE_CSRF':True})
    with application.app_context():
        db=get_db()
        for role in ('admin','manager','client','kitchen'):
            db.execute('INSERT INTO users(name,login,password_hash,email,role) VALUES (?,?,?,?,?)',(role,role,password_hash('Test123!'),role+'@test.local',role))
        db.execute('INSERT INTO users(name,login,password_hash,email,role) VALUES (?,?,?,?,?)',('Other','other',password_hash('Test123!'),'other@test.local','client'))
        db.execute("INSERT INTO dishes(name,ingredients,weight,price) VALUES ('Салат','Томаты','200 г',50000)")
        db.execute("INSERT INTO dishes(name,ingredients,weight,price,available) VALUES ('Секретное недоступное блюдо','Лобстер','100 г',90000,0)")
    return application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login(app):
    def authenticate(client,role='client'):
        with app.app_context():
            uid=get_db().execute('SELECT id FROM users WHERE login=?',(role,)).fetchone()['id']
        with client.session_transaction() as session:
            session['user_id']=uid
        return uid
    return authenticate


@pytest.fixture
def future(app):
    with app.app_context():
        dt=(local_now()+timedelta(days=5)).replace(hour=19,minute=0,second=0,microsecond=0)
        return dt


@pytest.fixture
def order_data(future):
    return {'items':[{'dish_id':1,'quantity':2}],'fulfillment':'takeaway','planned_at':future.isoformat(),'comment':'Без соли'}


@pytest.fixture
def booking_data(future):
    return {'whole':False,'table_id':1,'guests':4,'start_at':future.isoformat(),'end_at':(future+timedelta(hours=2)).isoformat(),'comment':''}
