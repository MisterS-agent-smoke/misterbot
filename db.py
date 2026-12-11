import time
import aiosqlite

DB_PATH = "bot.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  user_id INTEGER PRIMARY KEY,
  username TEXT,
  full_name TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  created_at INTEGER,
  decided_at INTEGER,
  decided_by INTEGER,
  note TEXT
);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  mode TEXT,
  payload TEXT,
  status TEXT DEFAULT 'recue',
  created_at INTEGER
);
"""


async def init():
    async with aiosqlite.connect(DB_PATH) as c:
        await c.executescript(SCHEMA)
        await c.commit()


async def get_user(user_id: int):
    async with aiosqlite.connect(DB_PATH) as c:
        c.row_factory = aiosqlite.Row
        cur = await c.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
        return await cur.fetchone()


async def upsert_user(user_id: int, username: str, full_name: str, status: str = "pending"):
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute(
            """INSERT INTO users(user_id, username, full_name, status, created_at)
               VALUES(?,?,?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET
                 username=excluded.username,
                 full_name=excluded.full_name,
                 status=CASE WHEN users.status='blacklisted' THEN users.status ELSE excluded.status END""",
            (user_id, username, full_name, status, int(time.time())),
        )
        await c.commit()


async def set_status(user_id: int, status: str, admin_id: int | None = None):
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute(
            "UPDATE users SET status=?, decided_at=?, decided_by=? WHERE user_id=?",
            (status, int(time.time()), admin_id, user_id),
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


async def get_setting(k: str):
    async with aiosqlite.connect(DB_PATH) as c:
        cur = await c.execute("SELECT v FROM settings WHERE k=?", (k,))
        row = await cur.fetchone()
        return row[0] if row else None


async def set_setting(k: str, v: str):
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute(
            "INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v)
        )
        await c.commit()
