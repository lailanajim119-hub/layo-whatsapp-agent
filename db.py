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
        CREATE TABLE IF NOT EXISTS archive (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT, role TEXT, content TEXT, ts REAL, name TEXT);
        CREATE INDEX IF NOT EXISTS archive_phone ON archive(phone, id);
        """)
        try:
            c.execute("ALTER TABLE clients ADD COLUMN followup_done INTEGER DEFAULT 0")
        except sqlite3.OperationalError:
            pass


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


def confirm_last_site_order(phone: str) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT id, data FROM orders WHERE phone=? AND source='site' AND status='en_attente_confirmation' "
                      "ORDER BY id DESC LIMIT 1", (phone,)).fetchone()
        if not r:
            return None
        c.execute("UPDATE orders SET status='confirmee' WHERE id=?", (r["id"],))
        return {"id": r["id"], **json.loads(r["data"] or "{}")}


def cancel_last_site_order(phone: str) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT id, data FROM orders WHERE phone=? AND source='site' AND status IN "
                      "('en_attente_confirmation','confirmee') ORDER BY id DESC LIMIT 1", (phone,)).fetchone()
        if not r:
            return None
        c.execute("UPDATE orders SET status='annulee' WHERE id=?", (r["id"],))
        return {"id": r["id"], **json.loads(r["data"] or "{}")}


def save_order(phone: str, source: str, data: dict, status: str = "confirmee") -> int:
    with conn() as c:
        cur = c.execute("INSERT INTO orders(phone, source, data, status, ts) VALUES (?,?,?,?,?)",
                        (phone, source, json.dumps(data, ensure_ascii=False), status, time.time()))
        return cur.lastrowid


def reset_human_pauses():
    with conn() as c:
        c.execute("UPDATE clients SET human_until=0 WHERE human_until>0")


def followup_candidates(min_wait: float, max_age: float = 20 * 3600) -> list[str]:
    """Clients li l'agent jawbhom w homa sktou (ma tsjlat 7ta commande, ma tsiftat lihom relance)."""
    now = time.time()
    with conn() as c:
        rows = c.execute("""
            SELECT m.phone, m.role, m.ts FROM messages m
            JOIN (SELECT phone, MAX(id) mid FROM messages GROUP BY phone) last ON last.mid = m.id
            JOIN clients cl ON cl.phone = m.phone
            WHERE m.role='assistant' AND m.ts < ? AND m.ts > ?
              AND COALESCE(cl.followup_done,0)=0 AND COALESCE(cl.human_until,0) < ?
              AND m.phone NOT IN (SELECT phone FROM orders)
              AND m.phone IN (SELECT phone FROM messages WHERE role='user' AND ts > ?)
        """, (now - min_wait, now - max_age, now, now - 23 * 3600)).fetchall()
    return [r["phone"] for r in rows]


def mark_followup(phone: str):
    update_client(phone, followup_done=1)


def list_orders(source: str = "whatsapp", limit: int = 200) -> list[dict]:
    with conn() as c:
        c.row_factory = sqlite3.Row
        rows = c.execute("SELECT * FROM orders WHERE source=? ORDER BY ts DESC LIMIT ?", (source, limit)).fetchall()
    return [dict(r) | {"data": json.loads(r["data"] or "{}")} for r in rows]


def set_order_status(oid: int, status: str) -> None:
    with conn() as c:
        c.execute("UPDATE orders SET status=? WHERE id=?", (status, oid))


def paused_clients() -> list[str]:
    with conn() as c:
        rows = c.execute("SELECT phone FROM clients WHERE human_mode=1 OR human_until>?", (time.time(),)).fetchall()
    return [r["phone"] for r in rows]


def all_clients() -> list[str]:
    with conn() as c:
        return [r["phone"] for r in c.execute("SELECT phone FROM clients").fetchall()]


def archive(phone: str, role: str, content: str, ts: float | None = None, name: str = "") -> None:
    """Kol lmo7adatat (client / équipe / agent) — bach nt3allmo menhom men b3d."""
    if not phone or not content:
        return
    with conn() as c:
        c.execute("INSERT INTO archive(phone, role, content, ts, name) VALUES (?,?,?,?,?)",
                  (phone, role, content[:4000], ts or time.time(), name or ""))


def archive_dump(since: float = 0) -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT phone, role, content, ts, name FROM archive WHERE ts>=? ORDER BY phone, id",
                         (since,)).fetchall()
    return [dict(r) for r in rows]


def archive_stats() -> dict:
    with conn() as c:
        r = c.execute("SELECT COUNT(DISTINCT phone) AS convs, COUNT(*) AS msgs FROM archive").fetchone()
    return dict(r)


def reset_client(phone: str) -> int:
    """Kanms7o lmo7adata dyal had lclient (l'historique + ma3loumat) — bach nbdaw men zero f test."""
    with conn() as c:
        n = c.execute("DELETE FROM messages WHERE phone=?", (phone,)).rowcount
        c.execute("DELETE FROM clients WHERE phone=?", (phone,))
    return n
