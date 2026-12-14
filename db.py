import time

import aiosqlite

DB_PATH = "bot.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  user_id INTEGER PRIMARY KEY,
  username TEXT,
  full_name TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at INTEGER,
  decided_at INTEGER,
  decided_by INTEGER
);
CREATE TABLE IF NOT EXISTS orders_v2(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  mode TEXT,
  address TEXT,
  note TEXT,
  items TEXT,
  total REAL,
  status TEXT DEFAULT 'recue',
  created_at INTEGER
);
CREATE TABLE IF NOT EXISTS order_msgs(
  order_id INTEGER NOT NULL,
  admin_id INTEGER NOT NULL,
  msg_id INTEGER NOT NULL,
  PRIMARY KEY(order_id, admin_id)
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders_v2(user_id);
"""


async def init():
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute("PRAGMA journal_mode=WAL")
        await c.execute("PRAGMA busy_timeout=5000")
        await c.executescript(SCHEMA)
        await c.commit()


async def get_user(uid: int):
    async with aiosqlite.connect(DB_PATH) as c:
        c.row_factory = aiosqlite.Row
        cur = await c.execute("SELECT * FROM users WHERE user_id=?", (uid,))
        return await cur.fetchone()


async def upsert_user(uid: int, username: str, full_name: str, status: str = "pending"):
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute(
            """INSERT INTO users(user_id, username, full_name, status, created_at)
               VALUES(?,?,?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET
                 username=excluded.username,
                 full_name=excluded.full_name,
                 status=CASE WHEN users.status IN ('approved','blacklisted')
                             THEN users.status ELSE excluded.status END""",
            (uid, username, full_name, status, int(time.time())),
        )
        await c.commit()


async def set_status(uid: int, status: str, admin_id: int | None = None):
    now = int(time.time())
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute(
            """INSERT INTO users(user_id, status, created_at, decided_at, decided_by)
               VALUES(?,?,?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET
                 status=excluded.status,
                 decided_at=excluded.decided_at,
                 decided_by=excluded.decided_by""",
            (uid, status, now, now, admin_id),
        )
        await c.commit()


async def by_status(status: str):
    async with aiosqlite.connect(DB_PATH) as c:
        c.row_factory = aiosqlite.Row
        cur = await c.execute("SELECT * FROM users WHERE status=? ORDER BY created_at", (status,))
        return await cur.fetchall()


async def stats():
    async with aiosqlite.connect(DB_PATH) as c:
        out = {}
        for st in ("pending", "approved", "refused", "blacklisted"):
            cur = await c.execute("SELECT COUNT(*) FROM users WHERE status=?", (st,))
            out[st] = (await cur.fetchone())[0]
        return out


async def create_order(uid: int, mode: str, address: str, note: str, items: str, total: float):
    async with aiosqlite.connect(DB_PATH) as c:
        cur = await c.execute(
            """INSERT INTO orders_v2(user_id, mode, address, note, items, total, created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (uid, mode, address, note, items, total, int(time.time())),
        )
        await c.commit()
        return cur.lastrowid


async def add_order_msg(order_id: int, admin_id: int, msg_id: int):
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute(
            "INSERT OR REPLACE INTO order_msgs(order_id, admin_id, msg_id) VALUES(?,?,?)",
            (order_id, admin_id, msg_id),
        )
        await c.commit()


async def order_by_msg(msg_id: int, admin_id: int):
    async with aiosqlite.connect(DB_PATH) as c:
        c.row_factory = aiosqlite.Row
        cur = await c.execute(
            "SELECT order_id FROM order_msgs WHERE msg_id=? AND admin_id=?", (msg_id, admin_id)
        )
        row = await cur.fetchone()
        if not row:
            return None
        cur = await c.execute("SELECT * FROM orders_v2 WHERE id=?", (row["order_id"],))
        return await cur.fetchone()


async def set_order_status(order_id: int, status: str):
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute("UPDATE orders_v2 SET status=? WHERE id=?", (status, order_id))
        await c.commit()


async def open_orders():
    async with aiosqlite.connect(DB_PATH) as c:
        c.row_factory = aiosqlite.Row
        cur = await c.execute(
            "SELECT * FROM orders_v2 WHERE status IN ('recue','repondu') ORDER BY id DESC LIMIT 30"
        )
        return await cur.fetchall()
