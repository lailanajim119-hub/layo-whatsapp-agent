"""SQLite storage: conversations history, ad source per client, orders, handoff state."""
import json
import os
import sqlite3
import time

DB_PATH = os.getenv("DB_PATH", "data.db")


def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init():
    with conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT, role TEXT, content TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS clients (
            phone TEXT PRIMARY KEY, name TEXT,
            ad_info TEXT, product_id TEXT,
            human_mode INTEGER DEFAULT 0, human_until REAL DEFAULT 0, updated REAL);
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT, source TEXT, data TEXT, status TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS seen (msg_id TEXT PRIMARY KEY);
        """)


def already_seen(msg_id: str) -> bool:
    with conn() as c:
        try:
            c.execute("INSERT INTO seen(msg_id) VALUES (?)", (msg_id,))
            return False
        except sqlite3.IntegrityError:
            return True


def add_message(phone: str, role: str, content: str):
    with conn() as c:
        c.execute("INSERT INTO messages(phone, role, content, ts) VALUES (?,?,?,?)",
                  (phone, role, content, time.time()))


def history(phone: str, limit: int = 40) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT role, content FROM messages WHERE phone=? ORDER BY id DESC LIMIT ?",
            (phone, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def get_client(phone: str) -> dict:
    with conn() as c:
        r = c.execute("SELECT * FROM clients WHERE phone=?", (phone,)).fetchone()
        if not r:
            c.execute("INSERT INTO clients(phone, updated) VALUES (?,?)", (phone, time.time()))
            return {"phone": phone, "name": None, "ad_info": None, "product_id": None, "human_mode": 0}
        return dict(r)


def is_human_mode(phone: str) -> bool:
    """True ila mol lma7al (wla l'agent dewwez) khda lmo7adata. Kayrje3 l bot automatiquement mor lwe9t."""
    c = get_client(phone)
    if c.get("human_mode"):
        return True
    return (c.get("human_until") or 0) > time.time()


def update_client(phone: str, **fields):
    get_client(phone)
    sets = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE clients SET {sets}, updated=? WHERE phone=?",
                  (*fields.values(), time.time(), phone))


def confirm_last_site_order(phone: str) -> int | None:
    with conn() as c:
        r = c.execute("SELECT id FROM orders WHERE phone=? AND source='site' AND status='en_attente_confirmation' "
                      "ORDER BY id DESC LIMIT 1", (phone,)).fetchone()
        if not r:
            return None
        c.execute("UPDATE orders SET status='confirmee' WHERE id=?", (r["id"],))
        return r["id"]


def save_order(phone: str, source: str, data: dict, status: str = "confirmee") -> int:
    with conn() as c:
        cur = c.execute("INSERT INTO orders(phone, source, data, status, ts) VALUES (?,?,?,?,?)",
                        (phone, source, json.dumps(data, ensure_ascii=False), status, time.time()))
        return cur.lastrowid


def reset_human_pauses():
    with conn() as c:
        c.execute("UPDATE clients SET human_until=0 WHERE human_until>0")
