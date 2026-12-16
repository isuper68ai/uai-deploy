PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, login TEXT NOT NULL UNIQUE COLLATE NOCASE,
 password_hash TEXT NOT NULL, phone TEXT UNIQUE, email TEXT UNIQUE COLLATE NOCASE,
 role TEXT NOT NULL CHECK(role IN ('admin','manager','client','kitchen')), deleted_at TEXT, blocked INTEGER NOT NULL DEFAULT 0,
 CHECK(phone IS NOT NULL OR email IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS services (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
 price TEXT NOT NULL DEFAULT '', system INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS dishes (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, ingredients TEXT NOT NULL,
 weight TEXT NOT NULL, price INTEGER NOT NULL CHECK(price>=0),
 available INTEGER NOT NULL DEFAULT 1, deleted INTEGER NOT NULL DEFAULT 0,
 category TEXT NOT NULL DEFAULT 'Другое'
);
CREATE TABLE IF NOT EXISTS dining_tables (id INTEGER PRIMARY KEY, capacity INTEGER NOT NULL, row_no INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS conversations (
 id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id), guest_token TEXT,
 title TEXT NOT NULL DEFAULT 'Новый диалог', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
 id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
 role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL,
 author_id INTEGER REFERENCES users(id), metadata TEXT
);
CREATE TABLE IF NOT EXISTS orders (
 id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id), customer_name TEXT NOT NULL,
 contact TEXT NOT NULL DEFAULT '', created_by INTEGER REFERENCES users(id), conversation_id INTEGER REFERENCES conversations(id),
 channel TEXT NOT NULL CHECK(channel IN ('online','offline')),
 fulfillment TEXT NOT NULL CHECK(fulfillment IN ('hall','takeaway')),
 table_id INTEGER REFERENCES dining_tables(id), created_at TEXT NOT NULL, planned_at TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'new', paid INTEGER NOT NULL DEFAULT 0,
 total INTEGER NOT NULL CHECK(total>=0), comment TEXT NOT NULL DEFAULT '',
 token TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS order_items (
 id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id), dish_id INTEGER REFERENCES dishes(id),
 name TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity>0), price INTEGER NOT NULL CHECK(price>=0)
);
CREATE TABLE IF NOT EXISTS bookings (
 id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id), customer_name TEXT NOT NULL,
 contact TEXT NOT NULL DEFAULT '', created_by INTEGER REFERENCES users(id), conversation_id INTEGER REFERENCES conversations(id),
 table_id INTEGER REFERENCES dining_tables(id), whole INTEGER NOT NULL DEFAULT 0,
 guests INTEGER NOT NULL CHECK(guests>0), start_at TEXT NOT NULL, end_at TEXT NOT NULL,
 created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'confirmed', comment TEXT NOT NULL DEFAULT '', token TEXT UNIQUE,
 CHECK((whole=1 AND table_id IS NULL) OR (whole=0 AND table_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS booking_intervals ON bookings(status,start_at,end_at);
CREATE TABLE IF NOT EXISTS questions (
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), conversation_id INTEGER NOT NULL REFERENCES conversations(id),
 message_id INTEGER REFERENCES messages(id), question TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'new', manager_id INTEGER REFERENCES users(id), created_at TEXT NOT NULL, completed_at TEXT
);
CREATE TABLE IF NOT EXISTS history (
 id INTEGER PRIMARY KEY, entity TEXT NOT NULL, entity_id INTEGER NOT NULL,
 action TEXT NOT NULL, author_id INTEGER REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drafts (
 token TEXT PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
 kind TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, confirmed_id INTEGER
);
