import sqlite3
from pathlib import Path
from flask import current_app, g


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(current_app.config['DATABASE'], timeout=15, isolation_level=None)
        g.db.row_factory = sqlite3.Row
        g.db.create_function('casefold',1,lambda value:str(value or '').casefold(), deterministic=True)
        g.db.execute('PRAGMA foreign_keys=ON')
        g.db.execute('PRAGMA journal_mode=WAL')
        g.db.execute('PRAGMA busy_timeout=15000')
    return g.db


def close_db(_=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
    # Upgrade existing local databases without replacing user content or credentials.
    if 'deleted_at' not in {row['name'] for row in db.execute('PRAGMA table_info(users)')}:
        db.execute('ALTER TABLE users ADD COLUMN deleted_at TEXT')
    if 'blocked' not in {row['name'] for row in db.execute('PRAGMA table_info(users)')}:
        db.execute('ALTER TABLE users ADD COLUMN blocked INTEGER NOT NULL DEFAULT 0')
    if 'category' not in {row['name'] for row in db.execute('PRAGMA table_info(dishes)')}:
        from .catalog import infer_category
        db.execute("ALTER TABLE dishes ADD COLUMN category TEXT NOT NULL DEFAULT 'Другое'")
        db.executemany('UPDATE dishes SET category=? WHERE id=?',
            [(infer_category(row['name']),row['id']) for row in db.execute('SELECT id,name FROM dishes').fetchall()])
    defaults = {
        'title': 'Тёплый вечер', 'address': 'ул. Садовая, 12', 'phone': '+7 (846) 200-10-20',
        'timezone': 'Europe/Samara', 'assistant_name':'Анастасия',
        'system_prompt': 'Ты — внимательный AI-администратор ресторана. Отвечай по-русски, кратко и доброжелательно. Используй только проверенные данные ресторана. Если не знаешь ответа, прямо скажи об этом и предложи помощь менеджера.',
        'hours': '{"0":["10:00","23:00"],"1":["10:00","23:00"],"2":["10:00","23:00"],"3":["10:00","23:00"],"4":["10:00","23:00"],"5":["10:00","23:00"],"6":["10:00","23:00"]}',
        'api_key': ''
    }
    db.executemany('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)', defaults.items())
    for i in range(1, 11):
        db.execute('INSERT OR IGNORE INTO dining_tables VALUES (?,?,?)', (i, 4 if i <= 5 else 6, 1 if i <= 5 else 2))
    if not db.execute("SELECT 1 FROM settings WHERE key='migration_service_whole_removed'").fetchone():
        db.execute("DELETE FROM services WHERE system=1 AND name='Забронировать весь ресторан'")
        db.execute('UPDATE services SET system=0 WHERE system=1')
        db.execute("INSERT INTO settings VALUES ('migration_service_whole_removed','1')")


def settings():
    return {r['key']: r['value'] for r in get_db().execute('SELECT * FROM settings')}


def public_settings():
    return {k: v for k, v in settings().items() if k != 'api_key'}
