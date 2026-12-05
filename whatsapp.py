"""WhatsApp Cloud API helpers (send text, media, templates)."""
import os
import re
import httpx

PROVIDER = os.getenv("WA_PROVIDER", "360dialog")  # "360dialog" (Coexistence) ola "meta" (direct)
API_VERSION = os.getenv("WA_API_VERSION", "v23.0")
PHONE_ID = os.getenv("WA_PHONE_NUMBER_ID", "")
TOKEN = os.getenv("WA_TOKEN", "")          # meta: access token | 360dialog: D360-API-KEY
D360 = "https://waba-v2.360dialog.io"

if PROVIDER == "360dialog":
    BASE = f"{D360}/messages"
    AUTH = {"D360-API-KEY": TOKEN}
else:
    BASE = f"https://graph.facebook.com/{API_VERSION}/{PHONE_ID}/messages"
    AUTH = {"Authorization": f"Bearer {TOKEN}"}


def normalize_phone(raw: str, country: str = os.getenv("DEFAULT_COUNTRY_CODE", "212")) -> str:
    """'06 12 34 56 78' / '+212612345678' / '00212...' -> '212612345678'."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith(country + "0") and len(digits) == len(country) + 10:  # "+212 06…" → 212 6…
        digits = country + digits[len(country) + 1:]
    if digits.startswith("0") and len(digits) == 10:  # numéro marocain local
        digits = country + digits[1:]
    if len(digits) == 9 and digits[0] in "567":  # 6XXXXXXXX sans 0
        digits = country + digits
    return digits


_locks: dict = {}
_last: dict = {}
MIN_GAP = 1.0  # Meta katsm7 b ~1 message / tanya l nafs lclient → kantsennaw chwiya bin kol message


async def _post(payload: dict) -> dict:
    import asyncio
    import time
    payload = {"messaging_product": "whatsapp", **payload}
    to = payload.get("to", "")
    lock = _locks.setdefault(to, asyncio.Lock())
    async with lock:
        data: dict = {}
        for attempt in range(4):
            wait = MIN_GAP - (time.time() - _last.get(to, 0))
            if wait > 0 and to:
                await asyncio.sleep(wait)
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.post(BASE, json=payload, headers=AUTH)
            _last[to] = time.time()
            try:
                data = r.json()
            except Exception:
                data = {"error": r.text[:200]}
            if r.status_code == 429:
                await asyncio.sleep(2 * (attempt + 1))
                continue
            if r.status_code >= 400:
                print("WhatsApp API error:", r.status_code, str(data)[:300])
            return data
        print("WhatsApp API 429 ba9i mor 4 mrat")
        return data


async def send_text(to: str, text: str) -> dict:
    return await _post({"to": to, "type": "text", "text": {"body": text, "preview_url": False}})


async def send_image(to: str, url: str, caption: str = "") -> dict:
    body = {"link": url}
    if caption:
        body["caption"] = caption
    return await _post({"to": to, "type": "image", "image": body})


async def send_video(to: str, url: str, caption: str = "") -> dict:
    body = {"link": url}
    if caption:
        body["caption"] = caption
    return await _post({"to": to, "type": "video", "video": body})


async def send_buttons(to: str, body: str, buttons: list[tuple[str, str]], footer: str = "") -> dict:
    """Message b bouttonat (max 3, titre ≤ 20 caractères). Kaykhdem ghir f window dyal 24h."""
    inter = {"type": "button", "body": {"text": body[:1024]},
             "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": t[:20]}} for i, t in buttons[:3]]}}
    if footer:
        inter["footer"] = {"text": footer[:60]}
    return await _post({"to": to, "type": "interactive", "interactive": inter})


async def send_sticker(to: str, url: str) -> dict:
    return await _post({"to": to, "type": "sticker", "sticker": {"link": url}})


async def send_template(to: str, name: str, lang: str, params: list[str]) -> dict:
    """Template message (obligatoire pour le 1er message envoyé par le business)."""
    components = []
    if params:
        components.append({
            "type": "body",
            "parameters": [{"type": "text", "text": str(p)} for p in params],
        })
    return await _post({
        "to": to,
        "type": "template",
        "template": {"name": name, "language": {"code": lang}, "components": components},
    })


async def download_media(media_id: str) -> tuple[bytes, str] | None:
    """Kayjib tswira li sift lclient (bach Claude ychoufha). Returns (bytes, mime)."""
    meta_url = f"{D360}/{media_id}" if PROVIDER == "360dialog" else \
        f"https://graph.facebook.com/{API_VERSION}/{media_id}"
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as c:
        meta = await c.get(meta_url, headers=AUTH)
        if meta.status_code >= 400:
            print("media meta error", meta.text)
            return None
        info = meta.json()
        url = info["url"]
        if PROVIDER == "360dialog":  # 360dialog kaybghi ntelchargiw men serveur dyalo
            url = url.replace("https://lookaside.fbsbx.com", D360)
        f = await c.get(url, headers=AUTH)
        if f.status_code >= 400:
            print("media download error", f.status_code, f.text[:150])
            return None
        return f.content, info.get("mime_type", "image/jpeg")


async def mark_read(message_id: str) -> None:
    await _post({"status": "read", "message_id": message_id})


NOTIF_FILE = os.path.join(os.path.dirname(os.getenv("DB_PATH", "/data/data.db")) or ".", "notif_map.json")


def _notif_load() -> dict:
    import json
    try:
        return json.load(open(NOTIF_FILE))
    except Exception:
        return {}


def remember_notif(res: dict, client: str | None) -> None:
    """wamid dyal notification → numero dyal lclient (bach ila l'équipe dart reply, n3erfo 3la ina client)."""
    import json
    import time as _t
    try:
        wamid = (res.get("messages") or [{}])[0].get("id")
    except Exception:
        wamid = None
    if not (wamid and client):
        return
    d = {k: v for k, v in _notif_load().items() if _t.time() - v.get("ts", 0) < 7 * 86400}
    d[wamid] = {"client": client, "ts": _t.time()}
    json.dump(d, open(NOTIF_FILE, "w"))


def notif_client(wamid: str | None) -> str | None:
    return (_notif_load().get(wamid) or {}).get("client") if wamid else None


def last_notif_client(max_age: float = 3 * 3600) -> str | None:
    """Akhir client tnotifyat 3lih l'équipe (ila l'équipe jawbat bla reply)."""
    import time as _t
    d = [v for v in _notif_load().values() if _t.time() - v.get("ts", 0) < max_age]
    return max(d, key=lambda v: v["ts"])["client"] if d else None


async def notify_owner(owner: str, text: str, client: str | None = None) -> dict:
    """Notification l mol lma7al. Ila ma kantch window ma7loula (24h), kanst3emlo template 'notification_equipe'."""
    import re as _re
    if client is None:
        m = _re.search(r"\+?(212\d{9})", text)
        client = m.group(1) if m else None
    res = await send_text(owner, text)
    if "error" in res:
        res = await send_template(owner, os.getenv("WA_NOTIFY_TEMPLATE", "notification_equipe"),
                                  os.getenv("WA_ORDER_TEMPLATE_LANG", "fr"), [text[:900]])
    remember_notif(res, client)
    return res


async def notify_image(owner: str, url: str, client: str) -> dict:
    res = await send_image(owner, url)
    remember_notif(res, client)
    return res


async def set_360_webhook(url: str) -> dict:
    """Kat9ad l'URL dyal webhook f 360dialog (mra wa7da mor ma tdeployi)."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{D360}/v1/configs/webhook", json={"url": url}, headers=AUTH)
        return r.json()
