"""Stories Instagram automatiques.

L'équipe (OWNER) katsift tsawer/videos l numero dyal l'agent b caption '#story' → kaydkhlo l "pool" (kaybqaw dima).
Kol nhar kaytlaw7o NAFS stories, w kol nhar kaydouro: li tlaw7o sbe7 lyoum kaytlaw7o l3chiya ghedda, w hakka.
'#plan 15-16=20 19-20=30' → kol nhar: 20 story bin 15h w 16h, 30 bin 19h w 20h (f w9at random).
'#stories' → l7ala (queue, plan, lyoum).
"""
import asyncio
import json
import os
import random
import time
from datetime import datetime, timedelta

import httpx

import ig

DATA = os.path.dirname(os.getenv("DB_PATH", "/data/data.db")) or "."
QUEUE_FILE = os.path.join(DATA, "stories_queue.json")
PLAN_FILE = os.path.join(DATA, "stories_plan.json")
STATE_FILE = os.path.join(DATA, "stories_state.json")
LOG_FILE = os.path.join(DATA, "stories_log.json")
MAX = 100  # Instagram: max 100 publication b l'API f 24h

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Africa/Casablanca")
except Exception:  # bla tzdata
    from datetime import timezone
    TZ = timezone(timedelta(hours=1))


def _load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def _save(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    json.dump(data, open(path, "w"), ensure_ascii=False)


# ---------- queue ----------
def queue() -> list[dict]:
    return _load(QUEUE_FILE, [])


def add(fname: str, kind: str) -> int:
    q = queue()
    q.append({"file": fname, "kind": kind, "added": time.time()})
    _save(QUEUE_FILE, q)
    return len(q)


def reserve(mid: str, kind: str) -> bool:
    """Kan7jzo blassa f lliste DIREKT mnin kaywsal lmessage (9bel telechargement) → tartib kaytb9a b7al f tilifon."""
    q = queue()
    if len(q) >= MAX:
        return False
    q.append({"id": mid, "file": None, "kind": kind, "added": time.time()})
    _save(QUEUE_FILE, q)
    return True


def fill(mid: str, fname: str | None) -> None:
    q = queue()
    if fname:
        for x in q:
            if x.get("id") == mid:
                x["file"] = fname
    else:
        q = [x for x in q if x.get("id") != mid]
    _save(QUEUE_FILE, q)


def set_order(files: list[str]) -> int:
    """Tartib jdid men la page (files b tartib). Li ma kaynch f lliste kaytmse7."""
    by = {x["file"]: x for x in queue() if x.get("file")}
    pending = [x for x in queue() if not x.get("file")]
    q = [by[f] for f in files if f in by] + pending
    _save(QUEUE_FILE, q)
    return len(q)


def today_map() -> dict:
    """file → label dyal lwe9t li ghatlaw7 fih lyoum."""
    st = _today_state()
    wins = plan()
    out = {}
    for x in st.get("slots", []):
        if x.get("file") and x["w"] < len(wins):
            w = wins[x["w"]]
            out[x["file"]] = (f"{w['start']}→{w['end']}", x["done"])
    return out


def clear_queue() -> int:
    n = len(queue())
    _save(QUEUE_FILE, [])
    return n


# ---------- plan ----------
def plan() -> list[dict]:
    return _load(PLAN_FILE, {}).get("windows", [])


def rotation() -> bool:
    return _load(PLAN_FILE, {}).get("rotate", True)


def set_rotation(on: bool) -> None:
    p = _load(PLAN_FILE, {})
    p["rotate"] = on
    _save(PLAN_FILE, p)


def set_plan(text: str) -> list[dict] | None:
    """'15-16=20 19:30-20=30' → windows. 'off' → khawi."""
    text = text.strip().lower()
    if text in ("off", "stop", "0"):
        _save(PLAN_FILE, {"windows": []})
        _save(STATE_FILE, {})
        return []
    wins = []
    import re
    for a, b, n in re.findall(r"(\d{1,2}(?::\d{2})?)h?\s*-\s*(\d{1,2}(?::\d{2})?)h?\s*=\s*(\d{1,3})", text):
        fix = lambda s: s if ":" in s else s + ":00"
        wins.append({"start": fix(a), "end": fix(b), "n": int(n)})
    if not wins:
        return None
    if sum(w["n"] for w in wins) > MAX:
        return [{"too_many": sum(w["n"] for w in wins)}]
    _save(PLAN_FILE, {"windows": wins})
    _save(STATE_FILE, {})  # n3awdo njbdo lw9at dyal lyoum
    return wins


def plan_text(wins=None) -> str:
    wins = plan() if wins is None else wins
    return " · ".join(f"{w['n']} bin {w['start']} w {w['end']}" for w in wins) or "ma kayn ta plan"


# ---------- schedule dyal lyoum ----------
def _today_state() -> dict:
    now = datetime.now(TZ)
    day = now.strftime("%Y-%m-%d")
    st = _load(STATE_FILE, {})
    if st.get("date") == day:
        return st
    slots = []
    for i, w in enumerate(plan()):
        h1, m1 = map(int, w["start"].split(":"))
        h2, m2 = map(int, w["end"].split(":"))
        s = now.replace(hour=h1, minute=m1, second=0, microsecond=0)
        e = now.replace(hour=h2, minute=m2, second=0, microsecond=0)
        if e <= s:  # "20-00" → 7tta l nos lil (23:59)
            e = now.replace(hour=23, minute=59, second=0, microsecond=0)
        if e <= s:
            continue
        span = (e - s).total_seconds()
        for k in range(w["n"]):  # mwzz3in 3la lwe9t b chwiya d random (machi ga3 f nafs d9i9a)
            t = s.timestamp() + span * (k + random.uniform(0.1, 0.9)) / w["n"]
            slots.append({"t": t, "w": i, "done": False})
    slots = sorted(slots, key=lambda x: x["t"])
    pool = [x["file"] for x in queue() if x.get("file")]
    if pool:  # dawarân: kol nhar kanzi7o b 3adad dyal lwindow lowla → sbe7 ⇄ 3chiya
        k = int(now.timestamp() // 86400)
        shift = (k * (plan()[0]["n"] if plan() else 0)) % len(pool) if rotation() else 0
        order = pool[shift:] + pool[:shift]
        for j, x in enumerate(slots):
            x["file"] = order[j] if j < len(order) else None  # ma n3awdouch nafs story f nafs nhar
    slots = [x for x in slots if x["t"] > time.time() - 60]  # ma nlo7ouch dakchi li fat (restart)
    st = {"date": day, "slots": slots, "posted": {}, "summ": [], "empty_warned": False}
    _save(STATE_FILE, st)
    return st


def status() -> str:
    st = _today_state()
    left = sum(1 for x in st["slots"] if not x["done"])
    posted = sum(st.get("posted", {}).values())
    q = queue()
    nv = sum(1 for x in q if x["kind"] == "videos")
    return (f"📸 *Stories* (kayt3awdo kol nhar · dawarân: {'ON' if rotation() else 'OFF'})\n• Plan: {plan_text()}\n• F lliste: {len(q)}/{MAX} ({len(q) - nv} tsawer, {nv} videos)\n"
            f"• Lyoum: tlaw7o {posted}, ba9yin {left} f lplan")


# ---------- publish ----------
def _url(fname: str) -> str:
    return f"https://{os.getenv('RAILWAY_PUBLIC_DOMAIN', '')}/media/{fname}"


def posted_24h() -> int:
    return len([t for t in _load(LOG_FILE, []) if time.time() - t < 86400])


def _log_post() -> None:
    _save(LOG_FILE, [t for t in _load(LOG_FILE, []) if time.time() - t < 86400] + [time.time()])


async def publish(item: dict) -> str:
    """Katrje3 id dyal story, wla katlo7 exception."""
    if posted_24h() >= MAX:
        raise RuntimeError(f"wselna l limite dyal Instagram ({MAX} f 24h) — had story ghatfout lyoum")
    b = ig._base()
    if not b:
        raise RuntimeError("IG_TOKEN ma kaynch")
    base, tok = b
    params = {"media_type": "STORIES", "access_token": tok}
    params["video_url" if item["kind"] == "videos" else "image_url"] = _url(item["file"])
    host = base.rsplit("/", 1)[0]
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{base}/media", data=params)
        if r.status_code >= 400:
            raise RuntimeError(r.text[:300])
        cid = r.json()["id"]
        for _ in range(60):  # video katkhess wa9t bach tt-traita
            s = (await c.get(f"{host}/{cid}", params={"fields": "status_code", "access_token": tok})).json()
            code = s.get("status_code")
            if code in (None, "FINISHED"):
                break
            if code == "ERROR":
                raise RuntimeError(f"media ERROR: {s}")
            await asyncio.sleep(5)
        r = await c.post(f"{base}/media_publish", data={"creation_id": cid, "access_token": tok})
        if r.status_code >= 400:
            raise RuntimeError(r.text[:300])
        _log_post()
        return r.json().get("id", "")


async def loop(notify):
    """notify(text) → message l l'équipe."""
    await asyncio.sleep(20)
    last_err = 0.0
    while True:
        try:
            if plan():
                st = _today_state()
                now = time.time()
                due = next((x for x in st["slots"] if not x["done"] and x["t"] <= now), None)
                if due:
                    pool = {x["file"]: x for x in queue() if x.get("file")}
                    item = pool.get(due.get("file") or "")
                    used = set(st.setdefault("used", []))
                    if not item or item["file"] in used:  # story tmse7at / lliste tbeddlat → nakhdo li jaya
                        planned = [x.get("file") for x in st["slots"]]
                        rest = [f for f in pool if f not in used]
                        rest.sort(key=lambda f: planned.index(f) if f in planned else 10**6)
                        item = pool[rest[0]] if rest else None
                    if not pool and not st.get("empty_warned"):
                        st["empty_warned"] = True
                        await notify("⚠️ *Stories:* ma kayn ta story f lliste. Sift tsawer/videos b caption *#story*.")
                    if not item:
                        due["done"] = True
                    else:
                        try:
                            await publish(item)
                            due["done"] = True
                            st["used"].append(item["file"])
                            k = str(due["w"])
                            st["posted"][k] = st["posted"].get(k, 0) + 1
                            print(f"story tlaw7at ✅ ({item['file']})")
                        except Exception as e:
                            msg = str(e)
                            print("story error:", msg[:300])
                            if "limite" in msg:
                                due["done"] = True
                            if "media ERROR" in msg or "2207" in msg:  # tswira/video ma9boulach → n7eydoha
                                _save(QUEUE_FILE, [x for x in queue() if x["file"] != item["file"]])
                                due["done"] = True
                            if time.time() - last_err > 3600:
                                last_err = time.time()
                                await notify(f"⚠️ *Story ma tlaw7atch:* {msg[:300]}")
                    _save(STATE_FILE, st)
                # résumé mnin tsala kol window
                for i, w in enumerate(plan()):
                    ws = [x for x in st["slots"] if x["w"] == i]
                    if ws and all(x["done"] for x in ws) and i not in st.get("summ", []):
                        st.setdefault("summ", []).append(i)
                        _save(STATE_FILE, st)
                        await notify(f"✅ *Stories {w['start']}→{w['end']}:* tlaw7o {st['posted'].get(str(i), 0)}/{w['n']}. " +
                                     (f"(Stories f lliste: {len(queue())} — ghedda nafs tartib dyalek, walakin kol w9t kaybda men blassa jdida)"
                                      if rotation() else f"(Stories f lliste: {len(queue())} — ghedda nafs tartib w nafs lw9at)"))
        except Exception as e:
            print("stories loop error:", repr(e)[:300])
        await asyncio.sleep(20)
