import sqlite3
import time
import threading

import config

_local = threading.local()


def conn():
    c = getattr(_local, "c", None)
    if c is None:
        c = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        _local.c = c
    return c


def init():
    c = conn()
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS products(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price INTEGER NOT NULL,
            description TEXT DEFAULT '',
            active INTEGER DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS keys(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            key TEXT NOT NULL UNIQUE,
            status TEXT DEFAULT 'available',
            order_id INTEGER,
            created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            qty INTEGER NOT NULL,
            amount INTEGER NOT NULL,
            status TEXT DEFAULT 'pending',
            utr TEXT DEFAULT '',
            screenshot TEXT DEFAULT '',
            created_at INTEGER,
            decided_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            name TEXT,
            joined INTEGER
        );
        """
    )
    c.commit()


def seed_demo():
    """First-run only: put a small demo catalog + keys so the shop is never empty."""
    c = conn()
    if c.execute("SELECT COUNT(*) FROM products").fetchone()[0]:
        return
    p1 = add_product("VIP Pass (1 Day)", 49, "1 din ka premium access. Instant delivery.")
    p2 = add_product("VIP Pass (7 Days)", 249, "7 din ka premium access. Best value.")
    p3 = add_product("Lifetime Key", 799, "Lifetime premium access, ek hi device.")
    add_keys(p1, ["DEMO-KEY-1DAY-0001", "DEMO-KEY-1DAY-0002", "DEMO-KEY-1DAY-0003"])
    add_keys(p2, ["DEMO-KEY-7DAY-0001", "DEMO-KEY-7DAY-0002"])
    add_keys(p3, ["DEMO-KEY-LIFE-0001"])


# ---------- users ----------
def save_user(uid, username, name):
    c = conn()
    c.execute(
        "INSERT INTO users(user_id,username,name,joined) VALUES(?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, name=excluded.name",
        (uid, username or "", name or "", int(time.time())),
    )
    c.commit()


def all_user_ids():
    return [r[0] for r in conn().execute("SELECT user_id FROM users")]


def user_count():
    return conn().execute("SELECT COUNT(*) FROM users").fetchone()[0]


# ---------- products ----------
def add_product(name, price, description=""):
    c = conn()
    cur = c.execute(
        "INSERT INTO products(name,price,description) VALUES(?,?,?)",
        (name, price, description),
    )
    c.commit()
    return cur.lastrowid


def set_product(pid, **fields):
    c = conn()
    for k, v in fields.items():
        c.execute(f"UPDATE products SET {k}=? WHERE id=?", (v, pid))
    c.commit()


def get_product(pid):
    return conn().execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()


def find_product(name):
    return conn().execute(
        "SELECT * FROM products WHERE lower(name)=lower(?)", (name,)
    ).fetchone()


def list_products(active_only=True):
    q = "SELECT * FROM products"
    if active_only:
        q += " WHERE active=1"
    q += " ORDER BY id"
    return conn().execute(q).fetchall()


# ---------- keys ----------
def add_keys(product_id, keys):
    c = conn()
    n = 0
    for k in keys:
        k = k.strip()
        if not k:
            continue
        try:
            c.execute(
                "INSERT INTO keys(product_id,key,created_at) VALUES(?,?,?)",
                (product_id, k, int(time.time())),
            )
            n += 1
        except sqlite3.IntegrityError:
            pass
    c.commit()
    return n


def stock_count(pid):
    return conn().execute(
        "SELECT COUNT(*) FROM keys WHERE product_id=? AND status='available'", (pid,)
    ).fetchone()[0]


def take_keys(pid, order_id, qty):
    """Reserve qty keys for an order. Returns list of keys or None if not enough."""
    c = conn()
    rows = c.execute(
        "SELECT id,key FROM keys WHERE product_id=? AND status='available' LIMIT ?",
        (pid, qty),
    ).fetchall()
    if len(rows) < qty:
        return None
    for r in rows:
        c.execute(
            "UPDATE keys SET status='sold', order_id=? WHERE id=?", (order_id, r["id"])
        )
    c.commit()
    return [r["key"] for r in rows]


def release_keys(order_id):
    c = conn()
    c.execute("UPDATE keys SET status='available', order_id=NULL WHERE order_id=?", (order_id,))
    c.commit()


# ---------- orders ----------
def create_order(uid, pid, qty, amount):
    c = conn()
    cur = c.execute(
        "INSERT INTO orders(user_id,product_id,qty,amount,status,created_at) VALUES(?,?,?,?, 'pending', ?)",
        (uid, pid, qty, amount, int(time.time())),
    )
    c.commit()
    return cur.lastrowid


def get_order(oid):
    return conn().execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()


def set_order(oid, **fields):
    c = conn()
    for k, v in fields.items():
        c.execute(f"UPDATE orders SET {k}=? WHERE id=?", (v, oid))
    c.commit()


def pending_orders():
    return conn().execute(
        "SELECT * FROM orders WHERE status='pending' ORDER BY id"
    ).fetchall()


def user_orders(uid):
    return conn().execute(
        "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,)
    ).fetchall()


def latest_pending(uid):
    return conn().execute(
        "SELECT * FROM orders WHERE user_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
        (uid,),
    ).fetchone()


def stats():
    c = conn()
    return {
        "users": c.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "products": c.execute("SELECT COUNT(*) FROM products WHERE active=1").fetchone()[0],
        "keys": c.execute("SELECT COUNT(*) FROM keys WHERE status='available'").fetchone()[0],
        "pending": c.execute("SELECT COUNT(*) FROM orders WHERE status='pending'").fetchone()[0],
        "done": c.execute("SELECT COUNT(*) FROM orders WHERE status='completed'").fetchone()[0],
        "revenue": c.execute(
            "SELECT COALESCE(SUM(amount),0) FROM orders WHERE status='completed'"
        ).fetchone()[0],
    }
