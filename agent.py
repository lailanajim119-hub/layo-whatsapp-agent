"""Le cerveau: Claude + tools (9elleb f catalogue, chouf tsawer, sift media, sjjel commande, dewwez l bnadem).

Lcatalogue fih ~1300 montouj → ma kan7ettouhch kaml f prompt. Claude kay9elleb fih b `search_products`.
"""
import base64
import json
import os
import re
import time
import unicodedata
from pathlib import Path

from anthropic import AsyncAnthropic

import db
import whatsapp as wa

MODEL = os.getenv("CLAUDE_MODEL", "claude-fable-5-2")
OWNER = os.getenv("OWNER_PHONE", "")
client = AsyncAnthropic(timeout=60, max_retries=1)

BASE_DIR = Path(__file__).parent
# PROMPT_VERSION=rules → l'version l9dima (b ga3 les règles) | sinon → l'version jdida (smart)
PROMPT_FILE = "system_prompt_rules.md" if os.getenv("PROMPT_VERSION", "smart") == "rules" else "system_prompt.md"
SYSTEM_TEMPLATE = (BASE_DIR / PROMPT_FILE).read_text(encoding="utf-8")
CATALOG: dict = {}
PRODUCTS: dict = {}
_INDEX: dict = {}
_catalog_mtime = 0.0


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s)


def load_catalog():
    """Kay3awd y9ra catalog.json ila tbeddel (bla ma n3awdo nlanciw serveur)."""
    global CATALOG, PRODUCTS, _INDEX, _catalog_mtime
    path = BASE_DIR / "catalog.json"
    m = path.stat().st_mtime
    if m != _catalog_mtime:
        CATALOG = json.loads(path.read_text(encoding="utf-8"))
        PRODUCTS = {p["id"]: p for p in CATALOG["products"]}
        _INDEX = {pid: _norm(" ".join([p["name"], " ".join(p.get("categories", [])),
                                        " ".join(p.get("options", [])), p.get("description", "")]))
                  for pid, p in PRODUCTS.items()}
        _catalog_mtime = m


load_catalog()


def _price_num(p: dict) -> float:
    m = re.search(r"[\d.]+", p.get("price", "") or "")
    return float(m.group()) if m else 0.0


def product_line(p: dict) -> str:
    parts = [f"id={p['id']}", p["name"], f"Prix promo: {p.get('price', '')}"]
    if p.get("regular_price") and p["regular_price"] != p.get("price"):
        parts.append(f"(avant {p['regular_price']})")
    if p.get("bracelet_gratuit") or re.search(r"daniel\s*wellington|\bdw\b", p["name"], re.I):
        parts.append("BRACELET GRATUIT ✅")
    if p.get("options"):
        parts.append("Couleurs: " + ", ".join(p["options"]))
    parts.append("DISPONIBLE" if p.get("in_stock", True) else "RUPTURE")
    parts.append(f"{len(p.get('images', []))} tsawer, {len(p.get('videos', []))} videos")
    if p.get("categories"):
        parts.append("Cat: " + ", ".join(p["categories"]))
    return " | ".join(parts)


def search(query: str = "", max_price: float | None = None, min_price: float | None = None,
           include_out_of_stock: bool = False, limit: int = 8) -> list[dict]:
    words = [w for w in _norm(query).split() if len(w) > 1]
    scored = []
    for pid, p in PRODUCTS.items():
        if not include_out_of_stock and not p.get("in_stock", True):
            continue
        price = _price_num(p)
        if max_price and price and price > max_price:
            continue
        if min_price and price and price < min_price:
            continue
        text = _INDEX[pid]
        name = _norm(p["name"])
        score = sum((3 if w in name else 0) + (1 if w in text else 0) for w in words) if words else 1
        if score:
            scored.append((score, pid))
    scored.sort(key=lambda x: -x[0])
    return [PRODUCTS[pid] for _, pid in scored[:limit]]


def categories_summary() -> str:
    counts: dict[str, int] = {}
    for p in CATALOG.get("products", []):
        if p.get("in_stock", True):
            for c in p.get("categories", []):
                counts[c] = counts.get(c, 0) + 1
    top = sorted(counts.items(), key=lambda x: -x[1])[:40]
    n = sum(1 for p in CATALOG.get("products", []) if p.get("in_stock", True))
    d = CATALOG.get("delivery", {})
    return (f"{n} montouj disponible. Catégories: " + ", ".join(f"{c} ({k})" for c, k in top)
            + "\nLIVRAISON: " + " | ".join(str(v) for v in d.values()))


VIDEO_DIR = os.path.join(os.path.dirname(os.getenv("DB_PATH", "/data/data.db")) or ".", "videos")
VIDEO_LIB = os.path.join(VIDEO_DIR, "videos.json")


def video_lib() -> dict:
    try:
        return json.load(open(VIDEO_LIB))
    except Exception:
        return {}


def product_videos(p: dict) -> list[str]:
    """Videos dyal lmontouj: men catalogue + li sifthom l'équipe (#video)."""
    dom = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
    own = [f"https://{dom}/media/{f}" for f in video_lib().get(p["id"], [])] if dom else []
    lib = [f"https://{dom}/media/{f}" for f in media_lib().get(p["id"], {}).get("videos", [])] if dom else []
    return lib + own + list(p.get("videos", []))


MEDIA_LIB = os.path.join(VIDEO_DIR, "media.json")  # {modèle wla "tag:marque": {"images": [...], "videos": [...]}}


def tag_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _norm(s)).strip()


def media_lib() -> dict:
    try:
        return json.load(open(MEDIA_LIB))
    except Exception:
        return {}


def add_media(key: str, data: bytes, kind: str) -> str:
    os.makedirs(VIDEO_DIR, exist_ok=True)
    lib = media_lib()
    ext = "mp4" if kind == "videos" else "jpg"
    fname = f"a_{re.sub(r'[^a-zA-Z0-9]', '', key)[:30]}_{int(time.time() * 1000)}.{ext}"
    open(os.path.join(VIDEO_DIR, fname), "wb").write(data)
    lib.setdefault(key, {"images": [], "videos": []}).setdefault(kind, []).append(fname)
    json.dump(lib, open(MEDIA_LIB, "w"))
    return fname


def _urls(fnames: list[str]) -> list[str]:
    dom = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
    return [f"https://{dom}/media/{f}" for f in fnames] if dom else []


def own_images(key: str) -> list[str]:
    return _urls(media_lib().get(key, {}).get("images", []))


def media_count(key: str) -> dict:
    e = media_lib().get(key, {})
    vids = len(e.get("videos", [])) + (len(video_lib().get(key, [])) if not key.startswith("tag:") else 0)
    return {"images": len(e.get("images", [])), "videos": vids}


def albums() -> list[tuple[str, int, int]]:
    """Albums dyal marques/collections: [(smiya, n tsawer, n videos)]"""
    return [(k[4:] if k.startswith("tag:") else k, len(v.get("images", [])), len(v.get("videos", [])))
            for k, v in media_lib().items() if k.startswith(("tag:", "ig:", "http"))]


def find_album(q: str) -> str | None:
    if q in media_lib():
        return q
    qk = tag_key(q)
    keys = [k for k in media_lib() if k.startswith("tag:")]
    for k in keys:
        if k[4:] == qk:
            return k
    for k in keys:
        if k[4:] in qk or qk in k[4:]:
            return k
    return None


POST_IMAGES: dict[str, tuple[float, list[str]]] = {}  # phone → tsawer dyal akhir post/pub li sift (alwan)


def remember_post(phone: str, urls: list[str]) -> None:
    if urls:
        POST_IMAGES[phone] = (time.time(), urls[:8])


async def classify_media(img: bytes, mime: str, kind: str) -> dict:
    """Tswira/video li siftat l'équipe bla caption → n3erfo ina modèle (b catalogue) + wasf (couleur...).
    Kayrje3 {"product_id": str|None, "desc": str}."""
    import base64 as _b64
    tools = [t for t in TOOLS if t["name"] in ("search_products", "view_product_images")]
    msgs = [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": _b64.b64encode(img).decode()}},
        {"type": "text", "text": f"Hadi {'tswira men video' if kind == 'videos' else 'tswira'} sawratha l'équipe dyal Layo "
                                 "l wa7ed men lmontres dyalna. 3REF ina montouj f catalogue: wsef lmontre (marque, couleur "
                                 "dyal cadran w bracelet, forme), 9elleb b search_products, chouf candidats b view_product_images. "
                                 "F lekher jawb GHIR b JSON: {\"product_id\": \"...\" wla null, \"desc\": \"marque modèle couleur (9sir)\"}"}]}]
    for _ in range(5):
        r = await client.messages.create(model=MODEL, max_tokens=800, tools=tools, messages=msgs)
        if r.stop_reason != "tool_use":
            txt = " ".join(b.text for b in r.content if b.type == "text")
            m = re.search(r"\{.*\}", txt, re.S)
            try:
                d = json.loads(m.group(0)) if m else {}
            except Exception:
                d = {}
            pid = d.get("product_id")
            return {"product_id": pid if pid in PRODUCTS else None, "desc": str(d.get("desc") or "")[:120]}
        msgs.append({"role": "assistant", "content": [b.model_dump() for b in r.content]})
        res = []
        for b in r.content:
            if b.type == "tool_use":
                res.append({"type": "tool_result", "tool_use_id": b.id, "content": await run_tool("", b.name, b.input)})
        msgs.append({"role": "user", "content": res})
    return {"product_id": None, "desc": ""}


def set_desc(key: str, fname: str, desc: str) -> None:
    lib = media_lib()
    lib.setdefault(key, {"images": [], "videos": []}).setdefault("desc", {})[fname] = desc
    json.dump(lib, open(MEDIA_LIB, "w"))


def own_videos(key: str) -> list[str]:
    return _urls(media_lib().get(key, {}).get("videos", []))


PENDING = os.path.join(VIDEO_DIR, "pending.json")


def pending_videos() -> list[dict]:
    try:
        return [x for x in json.load(open(PENDING)) if time.time() - x["ts"] < 48 * 3600]
    except Exception:
        return []


def add_pending(pid: str, phone: str) -> None:
    os.makedirs(VIDEO_DIR, exist_ok=True)
    lst = [x for x in pending_videos() if not (x["pid"] == pid and x["phone"] == phone)]
    lst.append({"pid": pid, "phone": phone, "ts": time.time()})
    json.dump(lst, open(PENDING, "w"))


def pop_pending(pid: str) -> list[str]:
    """Kayred lclients li kaytsnaw video dyal had lmodèle (w kaymes7hom)."""
    lst = pending_videos()
    phones = [x["phone"] for x in lst if x["pid"] == pid]
    json.dump([x for x in lst if x["pid"] != pid], open(PENDING, "w"))
    return phones


PUBS = os.path.join(VIDEO_DIR, "pubs.json")


def pubs() -> dict:
    try:
        return json.load(open(PUBS))
    except Exception:
        return {}


def add_pub(key: str, pid: str) -> None:
    os.makedirs(VIDEO_DIR, exist_ok=True)
    d = pubs()
    d[key] = pid
    json.dump(d, open(PUBS, "w"))


def add_video(pid: str, data: bytes) -> str:
    os.makedirs(VIDEO_DIR, exist_ok=True)
    lib = video_lib()
    fname = f"{re.sub(r'[^a-zA-Z0-9_-]', '', pid)}_{int(time.time())}.mp4"
    open(os.path.join(VIDEO_DIR, fname), "wb").write(data)
    lib.setdefault(pid, []).append(fname)
    json.dump(lib, open(VIDEO_LIB, "w"))
    return fname


def product_from_url(url: str) -> dict | None:
    """Lien dyal site (layoaccessoires.ma/produit/xxx) → lmontouj."""
    if "layoaccessoires" not in url:
        return None
    u = url.split("?")[0].rstrip("/")
    for p in PRODUCTS.values():
        if p.get("url") and p["url"].split("?")[0].rstrip("/") == u:
            return p
    slug = u.rsplit("/", 1)[-1]
    return PRODUCTS.get(slug)


def product_from_retailer(rid: str) -> dict | None:
    """Produit men catalogue WhatsApp/Meta (retailer_id) → lmontouj f site.
    Meta for WooCommerce kaydir retailer_id b7al 'SKU_123' wla 'wc_post_id_123' (123 = id f WooCommerce)."""
    rid = str(rid or "").strip()
    if not rid:
        return None
    for p in PRODUCTS.values():
        if p.get("sku") and str(p["sku"]).lower() == rid.lower():
            return p
    m = re.search(r"(\d+)$", rid)
    if m:
        wid = int(m.group(1))
        for p in PRODUCTS.values():
            if p.get("woo_id") == wid:
                return p
    for p in PRODUCTS.values():
        if p.get("sku") and str(p["sku"]).lower() in rid.lower():
            return p
    return None


def find_product_from_ad(referral: dict) -> str | None:
    """Kanl9aw lmontouj men l'pub li jat menha lclient (Click-to-WhatsApp)."""
    if not referral:
        return None
    ad_id = str(referral.get("source_id", ""))
    text = " ".join(str(referral.get(k, "")) for k in ("headline", "body", "source_url")).lower()
    for p in CATALOG["products"]:
        if ad_id and ad_id in [str(x) for x in p.get("ad_ids", [])]:
            return p["id"]
    for p in CATALOG["products"]:
        if any(k.lower() in text for k in p.get("ad_keywords", []) if k):
            return p["id"]
    hits = search(text, limit=1) if text.strip() else []
    return hits[0]["id"] if hits else None


TOOLS = [
    {
        "name": "search_products",
        "description": "9elleb f catalogue (marque, modèle, couleur, rjal/3yalat, matériau...). Kayrje3 7ta 8 montoujat "
                       "b id, taman, couleurs, stock. Sta3melha DIMA 9bel ma t3ti taman wla tgoul wach chi 7aja kayna. "
                       "Ila lclient sift tswira, wsef lmontre (marque/couleur/forme) w 9elleb biha.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "mital: 'armani doré femme', 'tissot homme cuir marron'"},
                "max_price": {"type": "number"},
                "min_price": {"type": "number"},
                "include_out_of_stock": {"type": "boolean", "default": False},
            },
            "required": ["query"],
        },
    },
    {
        "name": "view_product_images",
        "description": "Chouf b 3inik tsawer dyal 1-4 montoujat men catalogue (bach t9arenhom m3a tswira/video "
                       "dyal lclient w t2ked ina modèle). Had tsawer ma kaytsiftouch l lclient.",
        "input_schema": {
            "type": "object",
            "properties": {"product_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 4}},
            "required": ["product_ids"],
        },
    },
    {
        "name": "send_product_media",
        "description": "Sift tsawer wla videos dyal montouj l lclient f WhatsApp. Ila lclient bgha video → kind='videos'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string", "description": "Montouj wa7ed (kol tsawer dyalo f tswira wa7da)"},
                "product_ids": {"type": "array", "items": {"type": "string"},
                                "description": "2-8 dyal lmodèles/alwan → kaytsiftou mjem3in f album wa7ed"},
                "kind": {"type": "string", "enum": ["images", "videos", "both"]},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "send_album",
        "description": "Sift tsawer/videos l7a9i9iyin dyal marque wla collection (album li sawratou l'équipe). "
                       "Chouf 'ALBUMS JAHZIN' f ma3loumat. Ila lclient sowl 3la had lmarque/collection → sifto.",
        "input_schema": {"type": "object", "properties": {"album": {"type": "string"}}, "required": ["album"]},
    },
    {
        "name": "send_post_colors",
        "description": "Lclient sift post/pub (carrousel) w bgha ychouf lalwan/lmodèles li fih → kaysift ga3 tsawer "
                       "dyal dak lpost f tswira wa7da b numéros.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "view_albums",
        "description": "Chouf b 3inik tswira lwla dyal kol album (bach t3ref ina album dyal tswira li sift lclient).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "send_video_for_photo",
        "description": "Lclient dar REPLY 3la tswira li sifti (f message kayban '[Lclient dar reply 3la tswira...]') w bgha "
                       "video dyalha → kaysift video dyal had lmodèle ila kayn, sinon kay3lem l'équipe b had tswira. "
                       "MA TSOWLOUCH 'ina numéro'.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "view_last_shown",
        "description": "Chouf b 3inik tsawer li 3ad sifti l had lclient (b numéros n°1, n°2...). Sta3mlha MLLI lclient "
                       "kaytkellem 3la wa7da menhom ('noir', 'lkhdra', 'n°2', 'hadi', 'lwla') bach t3ref ina wa7da — "
                       "MA T9ELLEBCH f catalogue f had l7ala.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "send_shown",
        "description": "3awd sift l lclient tswira (wla tsawer) men li 3ad sifti, b numéros (mital [1] wla [2,3]). "
                       "with_video=true ila bgha video dyalha.",
        "input_schema": {"type": "object", "properties": {
            "numbers": {"type": "array", "items": {"type": "integer"}},
            "with_video": {"type": "boolean", "default": False}}, "required": ["numbers"]},
    },
    {
        "name": "send_sticker",
        "description": "Sift sticker sghir (bhal bnadem) — mor commande wla mnin lclient ychokrek. Mra wa7da f lmo7adata.",
        "input_schema": {
            "type": "object",
            "properties": {"mood": {"type": "string", "enum": ["merci", "love", "ok", "hello"]}},
            "required": ["mood"],
        },
    },
    {
        "name": "save_order",
        "description": "Sjjel commande MOR ma lclient y2ked kolchi: smiya, tel, mdina, adresse, montouj, quantité, option.",
        "input_schema": {
            "type": "object",
            "properties": {
                "full_name": {"type": "string"},
                "phone": {"type": "string"},
                "city": {"type": "string"},
                "address": {"type": "string"},
                "items": {"type": "array", "items": {"type": "object", "properties": {
                    "product_id": {"type": "string"}, "quantity": {"type": "integer"},
                    "option": {"type": "string"}}, "required": ["product_id", "quantity"]}},
                "total": {"type": "string"},
                "notes": {"type": "string"},
            },
            "required": ["full_name", "phone", "city", "address", "items"],
        },
    },
    {
        "name": "handoff_to_human",
        "description": "Dewwez lmo7adata l l'équipe: négociation dyal taman, client m3asseb, mochkil f commande, "
                       "retour/remboursement, su2al ma3andekch jwab dyalo, wla client tleb yhder m3a bnadem.",
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
        "cache_control": {"type": "ephemeral"},
    },
]


CLIENT_ALBUM = os.path.join(VIDEO_DIR, "client_album.json")


def set_client_album(phone: str, key: str) -> None:
    os.makedirs(VIDEO_DIR, exist_ok=True)
    try:
        d = json.load(open(CLIENT_ALBUM))
    except Exception:
        d = {}
    d[phone] = {"key": key, "ts": time.time()}
    json.dump(d, open(CLIENT_ALBUM, "w"))


def client_album(phone: str) -> str | None:
    """L'album dyal l'équipe li 3la 7sabo ja had lclient (post/pub li sift) — 48 sa3a."""
    try:
        e = json.load(open(CLIENT_ALBUM)).get(phone) or {}
    except Exception:
        return None
    k = e.get("key")
    return k if k and time.time() - e.get("ts", 0) < 48 * 3600 and k in media_lib() else None


SHOWN = os.path.join(VIDEO_DIR, "shown.json")


def _shown_all() -> dict:
    try:
        return json.load(open(SHOWN))
    except Exception:
        return {}


def remember_shown(phone: str, urls: list[str], source: str = "") -> None:
    if not phone or not urls:
        return
    os.makedirs(VIDEO_DIR, exist_ok=True)
    d = _shown_all()
    d[phone] = {"ts": time.time(), "urls": urls, "source": source}
    json.dump(d, open(SHOWN, "w"))


def last_shown(phone: str) -> dict:
    s = _shown_all().get(phone) or {}
    return s if s and time.time() - s.get("ts", 0) < 48 * 3600 else {}


CLIENT_MEDIA: dict[str, dict] = {}  # wamid dyal tsawer/videos li sift lclient → media id (bach n3erfo reply)


def remember_client_media(wamid: str, kind: str, media_id: str) -> None:
    if len(CLIENT_MEDIA) > 5000:
        CLIENT_MEDIA.clear()
    CLIENT_MEDIA[wamid] = {"type": kind, "media_id": media_id}


def forget_client(phone: str) -> None:
    """Reset: nms7o ga3 dakchi li 3a9el 3lih l'agent 3la had lclient."""
    for path in (SHOWN, CLIENT_ALBUM):
        try:
            d = json.load(open(path))
            if d.pop(phone, None) is not None:
                json.dump(d, open(path, "w"))
        except Exception:
            pass
    POST_IMAGES.pop(phone, None)
    REPLY_CTX.pop(phone, None)


def client_media(wamid: str | None) -> dict | None:
    return CLIENT_MEDIA.get(wamid) if wamid else None


REPLY_CTX: dict[str, dict] = {}  # phone → tswira li dar 3liha lclient reply (f had message)
SENT_MEDIA = os.path.join(VIDEO_DIR, "sent_media.json")  # wamid dyal kol tswira tsiftat → {url, source}


def _sent_all() -> dict:
    try:
        return json.load(open(SENT_MEDIA))
    except Exception:
        return {}


def remember_sent(wamid: str, phone: str, url: str, source: str) -> None:
    if not wamid:
        return
    d = {k: v for k, v in _sent_all().items() if time.time() - v.get("ts", 0) < 7 * 86400}
    d[wamid] = {"phone": phone, "url": url, "source": source, "ts": time.time()}
    os.makedirs(VIDEO_DIR, exist_ok=True)
    json.dump(d, open(SENT_MEDIA, "w"))


def sent_media(wamid: str) -> dict | None:
    return _sent_all().get(wamid) if wamid else None


async def send_tracked_image(phone: str, url: str, source: str = "") -> None:
    res = await wa.send_image(phone, url)
    try:
        wamid = (res.get("messages") or [{}])[0].get("id")
    except Exception:
        wamid = None
    remember_sent(wamid, phone, url, source)


async def _send_grid(phone: str, urls: list[str], numbers: bool = False, source: str = "", remember: bool = True) -> int:
    """Kaysift tsawer wa7da wra lokhra (4+ → WhatsApp kayjem3hom album). Kol tswira kanfakrou fiha (reply)."""
    urls = [u for u in urls if u][:8]
    if remember:
        remember_shown(phone, urls, source)
    for u in urls:
        await send_tracked_image(phone, u, source)
    return len(urls)


async def run_tool(phone: str, name: str, args: dict):
    if name == "search_products":
        hits = search(args.get("query", ""), args.get("max_price"), args.get("min_price"),
                      bool(args.get("include_out_of_stock")))
        if not hits:
            return "Walo. Jereb kelmat okhrin (marque wa7da, couleur, homme/femme) wla 9elleb bla max_price."
        return "\n".join(product_line(p) for p in hits)
    if name == "view_product_images":
        blocks = []
        for pid in args.get("product_ids", [])[:4]:
            p = PRODUCTS.get(pid)
            if p and p.get("images"):
                blocks.append({"type": "text", "text": f"id={pid} — {p['name']}:"})
                blocks.append(await url_image_block(p["images"][0]))
        return blocks or "Ma l9itch tsawer l had les ids."
    if name == "send_product_media":
        ids = [i for i in (args.get("product_ids") or []) if i in PRODUCTS][:8]
        if args.get("product_id") in PRODUCTS and args["product_id"] not in ids:
            ids.insert(0, args["product_id"])
        if not ids:
            return "Had lmontouj ma kaynch f catalogue."
        p = PRODUCTS[ids[0]]
        sent = 0
        alb = client_album(phone)
        if alb and len(ids) == 1:  # lclient ja men post/pub 3ndo album dyalna → tsawer/videos DYALNA machi dyal site
            if args["kind"] in ("images", "both"):
                return await run_tool(phone, "send_album", {"album": alb})
            if args["kind"] == "videos" and media_lib()[alb].get("videos"):
                v = own_videos(alb)[0]
                await wa.send_video(phone, v)
                db.add_message(phone, "assistant", "[Tsifat video dyal lmodèle (album dyalna)]")
                return "Tsifat lvideo dyalna. Goul ghir jumla 9sira."
        if args["kind"] in ("images", "both"):
            # Kol tsawer f tswira wa7da (grille) — machi wa7da wra lokhra
            if len(ids) > 1:
                urls = [(own_images(i) + PRODUCTS[i].get("images", []))[0] for i in ids
                        if own_images(i) or PRODUCTS[i].get("images")][:8]
                label = "lmodèles: " + " | ".join(f"{k + 1}) {PRODUCTS[i]['name']}" for k, i in enumerate(ids))
            else:
                urls = (own_images(p["id"]) + p.get("images", []))[:6]  # tsawer dyalna l7a9i9iyin 9bel dyal site
                label = p["name"]
            sent = await _send_grid(phone, urls, numbers=len(ids) > 1, source=ids[0] if len(ids) == 1 else "")
            if sent:
                db.update_client(phone, product_id=p["id"])
                db.add_message(phone, "assistant", f"[Tsiftou tsawer dyal {label} (n°1..) — ila 3la wa7da menhom: view_last_shown + send_shown]")
                if args["kind"] == "images":
                    return (f"Tsiftou tsawer mjem3in (album) dyal {label}. "
                            f"Goul lih ghir 'Ina wa7da 3jbatek ? 😊' (wla 'Hadi yak ? 😊' ila wa7d).")
        if args["kind"] in ("videos", "both"):
            vids = product_videos(p)
            for url in vids[:1]:
                await wa.send_video(phone, url); sent += 1
            if not vids:
                # Ma kaynach video f system → nsifto tsawer + l'équipe tsift video men tilifon
                if args["kind"] == "videos":
                    for url in p.get("images", [])[:2]:
                        await wa.send_image(phone, url); sent += 1
                add_pending(p["id"], phone)
                if OWNER:
                    await wa.notify_owner(OWNER, f"🎥 Ma 3ndich video dyal: *{p['name']}*\n"
                                                 f"Client +{phone} kaytsnaha.\n\n"
                                                 f"👉 Sift lia lvideo HNA b caption *#video* w ana nsiftha lih "
                                                 f"(w n7fedha l clients jayin) ✅")
                db.update_client(phone, product_id=p["id"])
                return ("Video ma kaynach f system daba, tsiftou lih tsawer, w l'équipe tnotifyat bach tsift lih video. "
                        "Goul lih ghir: 'Daba nsiftlek video ❤️' — 3OMREK MA TGOUL 'ma 3ndnach video'.")
        db.update_client(phone, product_id=p["id"])
        if sent:
            db.add_message(phone, "assistant", f"[Tsiftou {sent} tsawer/videos dyal: {p['name']}]")
        return f"Tsiftou {sent} media dyal {p['name']}." if sent else "Ma kayninch media l had lmontouj."
    if name == "send_post_colors":
        ts, urls = POST_IMAGES.get(phone, (0, []))
        if not urls or time.time() - ts > 48 * 3600:
            return "Ma kayninch tsawer dyal post 3la had lclient. Jarreb send_album wla send_product_media."
        sent = 0
        sent += await _send_grid(phone, urls[:8], numbers=True)
        db.add_message(phone, "assistant", f"[Tsifat ga3 lalwan dyal lpost: {len(urls)} tsawer (n°1..{len(urls)}) — "
                                           f"ila 3la wa7da menhom: view_last_shown + send_shown]")
        return f"Tsifat {len(urls)} tsawer dyal lpost b numéros. Goul ghir 'Ina couleur 3jbatek ? 😊'."
    if name == "view_albums":
        blocks = []
        for k, v in list(media_lib().items()):
            imgs = _urls(v.get("images", []))
            if k.startswith(("tag:", "ig:", "http")) and imgs:
                blocks.append({"type": "text", "text": f"album='{k}':"})
                blocks.append(await url_image_block(imgs[0]))
            if len(blocks) >= 16:
                break
        return blocks or "Ma kayn 7ta album."
    if name == "send_video_for_photo":
        r = REPLY_CTX.get(phone)
        if not r:
            return "Ma kaynach tswira li dar 3liha reply. Sta3mel view_last_shown."
        src = r.get("source", "")
        vids = own_videos(src) if src else []
        if not vids and src in PRODUCTS:
            vids = product_videos(PRODUCTS[src])
        if vids:
            await wa.send_video(phone, vids[0])
            db.add_message(phone, "assistant", "[Tsifat video dyal lmodèle li dar 3lih reply]")
            return "Tsifat lvideo. Kteb ghir jumla 9sira (mital 'Hahia ❤️')."
        if OWNER:
            await wa.notify_owner(OWNER, f"🎥 Client +{phone} bgha VIDEO dyal had lmodèle (tswira lteht) — sift lih video men tilifon")
            await wa.notify_image(OWNER, r["url"], phone)
        add_pending(src or "?", phone)
        db.add_message(phone, "assistant", "[Video ma kaynach — l'équipe tnotifyat b tswira]")
        return "Ma kaynach video f system — l'équipe tnotifyat b had tswira. Goul GHIR: 'Daba nsiftlek video ❤️'."
    if name == "view_last_shown":
        s = last_shown(phone)
        if not s:
            return "Ma sifti 7ta tsawer l had lclient f 48 sa3a lekhrin."
        blocks = []
        for i, u in enumerate(s["urls"], 1):
            blocks.append({"type": "text", "text": f"n°{i}:"})
            blocks.append(await url_image_block(u))
        return blocks
    if name == "send_shown":
        s = last_shown(phone)
        urls = s.get("urls", [])
        pick = [urls[n - 1] for n in args.get("numbers", []) if 1 <= n <= len(urls)]
        if not pick:
            return "Had numéros ma kaynin. Sta3mel view_last_shown."
        if len(pick) == 1:
            await send_tracked_image(phone, pick[0], s.get("source", ""))
        else:
            await _send_grid(phone, pick, remember=False, source=s.get("source", ""))
        sent_v = 0
        if args.get("with_video"):
            src = s.get("source", "")
            vids = own_videos(src) if src else []
            if not vids and src in PRODUCTS:
                vids = product_videos(PRODUCTS[src])
            for v in vids[:1]:
                await wa.send_video(phone, v); sent_v += 1
        if args.get("with_video") and not sent_v and OWNER:
            await wa.notify_owner(OWNER, f"🎥 Client +{phone} bgha VIDEO dyal had lmodèle (tswira lteht) — sift lih video men tilifon")
            await wa.notify_image(OWNER, pick[0], phone)
        db.add_message(phone, "assistant", f"[3awd sift n°{args.get('numbers')}{' + video' if sent_v else ''}]")
        extra = "" if not args.get("with_video") or sent_v else " (ma kaynach video dyalha f system — l'équipe tnotifyat. Goul GHIR 'Daba nsiftlek video ❤️')"
        return f"Tsiftat n°{args.get('numbers')}{' + video' if sent_v else ''}.{extra} Kteb ghir jumla 9sira (mital M2 ila ma3tach taman)."
    if name == "send_album":
        k = find_album(args.get("album", ""))
        if not k:
            return "Had l'album ma kaynch. Albums li kaynin: " + ", ".join(x[0] for x in albums())
        e = media_lib()[k]
        imgs = _urls(e.get("images", []))
        sent = 0
        sent += await _send_grid(phone, imgs[:8], numbers=True, source=k)  # album (max 8)
        for v in _urls(e.get("videos", []))[:1 if imgs else 3]:  # album ghir videos → 7ta 3 videos
            await wa.send_video(phone, v); sent += 1
        nm = k[4:] if k.startswith("tag:") else k
        db.add_message(phone, "assistant", f"[Tsifat album dyal {nm}: {min(len(imgs), 8)} tsawer (n°1..{min(len(imgs), 8)}), "
                                           f"{len(e.get('videos', []))} videos — ila 3la wa7da menhom: view_last_shown + send_shown]")
        return f"Tsifat album '{nm}' ({sent} messages). Goul ghir 'Ina wa7da 3jbatek ? 😊' (wla 'Ina couleur 3jbatek ? 😊')."
    if name == "send_sticker":
        import random
        stickers = CATALOG.get("stickers", {})
        urls = stickers.get(args.get("mood", "")) or [u for v in stickers.values() for u in v]
        if not urls:
            return "Ma kaynin stickers daba — ghir zid emoji."
        await wa.send_sticker(phone, random.choice(urls))
        return "Tsift sticker."
    if name == "save_order":
        oid = db.save_order(phone, "whatsapp", args)
        if OWNER:
            items = ", ".join(f"{i.get('quantity', 1)}x {PRODUCTS.get(i['product_id'], {}).get('name', i['product_id'])}"
                              f"{' (' + i['option'] + ')' if i.get('option') else ''}" for i in args["items"])
            await wa.notify_owner(OWNER, f"✅ Commande #{oid} | {args['full_name']} - {args['phone']} | "
                                         f"{args['city']} - {args['address']} | {items} | Total: {args.get('total', '')}")
        return f"Commande #{oid} tsjlat."
    if name == "handoff_to_human":
        # Ma nskto-ch l'agent: kan3lmo l'équipe bark. L'agent kaysket ghir ila l'équipe ktbat l lclient men tilifon.
        if OWNER:
            await wa.notify_owner(OWNER, f"🙋 Client +{phone} y7taj l'équipe: {args['reason']}\n"
                                         f"(L'agent ba9i m3ah — ila jawbtih nta, kaysket bo7do)")
        db.add_message(phone, "assistant", f"[L'équipe tnotifyat: {args['reason']}]")
        return ("L'équipe tnotifyat f lkhfa (lclient ma khassouch y3ref). Jawbo b tari9a tbi3iya w KEMMEL m3ah 3adi "
                "f ay 7aja okhra (ma tsketch).")
    return "Tool ma ma3roufch."


TEAM_NOTES_FILE = os.path.join(os.path.dirname(os.getenv("DB_PATH", "/data/data.db")) or ".", "team_notes.json")


def team_notes() -> list[dict]:
    try:
        return json.load(open(TEAM_NOTES_FILE))
    except Exception:
        return []


def add_team_note(info: str) -> None:
    """Kol ma3louma 3tatha l'équipe f jwab 3la chi client → kat7fad bach l'agent y3refha m3a ga3 lclients."""
    info = (info or "").strip()
    if len(info) < 8:
        return
    notes = [n for n in team_notes() if n.get("text") != info] + [{"text": info[:600], "date": time.strftime("%Y-%m-%d")}]
    json.dump(notes[-40:], open(TEAM_NOTES_FILE, "w"), ensure_ascii=False)


def build_system(phone: str) -> list[dict]:
    c = db.get_client(phone)
    ctx = []
    ca = client_album(phone)
    if ca:
        n = media_count(ca)
        ctx.append(f"⚠️ Had lclient ja men post/pub li 3ndo ALBUM DYALNA '{ca}' ({n['images']} tsawer, {n['videos']} videos) "
                   f"→ ay tsawer/couleurs/video dyal had lmodèle: send_album('{ca}') — machi tsawer dyal site.")
    al = albums()
    if al:
        ctx.append("ALBUMS JAHZIN (tsawer l7a9i9iyin dyal l'équipe → send_album): "
                   + ", ".join(f"{n} ({i} tsawer, {v} videos)" for n, i, v in al))
    if c.get("name"):
        ctx.append(f"Smiya dyal lclient f WhatsApp: {c['name']!r} → khmmen wach rajel wla mra (smiya maghribiya/3arabiya/française) "
                   f"bach tkhtar M1 (sidi / ma belle).")
    else:
        ctx.append("Smiya dyal lclient ma kaynach.")
    if c.get("ad_info"):
        ctx.append(f"Had lclient ja men pub: {c['ad_info']}")
    if c.get("product_id") and c["product_id"] in PRODUCTS:
        ctx.append("Lmontouj li mhtam bih: " + product_line(PRODUCTS[c["product_id"]]))
    notes = team_notes()
    if notes:
        ctx.insert(0, "MA3LOUMAT LI 3TATEK L'ÉQUIPE (f jwab 3la clients 9bel — dima s7i7a w jdida, kat9eddem 3la ay 7aja khra; "
                      "ila chi wa7da khassa b client wa7d (b7al stock dyal modèle mo3ayyan f nhar mo3ayyan) ma t3mmemhach):\n"
                      + "\n".join(f"- ({n['date']}) {n['text']}" for n in notes))
    static = (SYSTEM_TEMPLATE
              .replace("{{STORE_NAME}}", CATALOG.get("store_name", ""))
              .replace("{{CATALOG}}", categories_summary())
              .replace("{{CLIENT_CONTEXT}}", "(chouf l'bloc 'MA3LOUMAT 3LA HAD LCLIENT' lteht)"))
    return [
        {"type": "text", "text": static, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "MA3LOUMAT 3LA HAD LCLIENT:\n" + ("\n".join(ctx) or "Ma kayn walo.")},
    ]


def shrink(data: bytes, max_side: int = 768) -> tuple[bytes, str]:
    """Kansghro tswira 9bel ma ychoufha Claude (tsawer kbar = ghaliyin, w ma kayzidouch f lfahm)."""
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((max_side, max_side))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=80)
        return out.getvalue(), "image/jpeg"
    except Exception:
        return data, "image/jpeg"


async def url_image_block(url: str, max_side: int = 512) -> dict:
    """Tswira men URL → bloc base64 sghir (rkhis). Ila ma tchargatch → URL 3adi."""
    import links
    got = await links.fetch_image(url)
    if not got:
        return {"type": "image", "source": {"type": "url", "url": url}}
    data, mime = shrink(got[0], max_side)
    return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()}}


def _unmark_cache(msg: dict) -> None:
    c = msg.get("content")
    if isinstance(c, list) and c and "cache_control" in c[-1]:
        last = dict(c[-1])
        last.pop("cache_control", None)
        msg["content"] = list(c[:-1]) + [last]


def _mark_cache(msg: dict) -> None:
    """Kanzido cache_control l akhir bloc f message (bach l'historique ytkhzen f cache — 20x rkhes)."""
    c = msg["content"]
    if isinstance(c, str):
        msg["content"] = [{"type": "text", "text": c or ".", "cache_control": {"type": "ephemeral"}}]
    elif c:
        last = dict(c[-1])
        if last.get("type") in ("text", "image", "tool_result", "tool_use"):
            last["cache_control"] = {"type": "ephemeral"}
            msg["content"] = list(c[:-1]) + [last]


LIGHT_MODEL = os.getenv("CLAUDE_MODEL_LIGHT", "claude-haiku-5-5")
_TRIVIAL = re.compile(r"^\W*(ok+|okay|oki|d'?accord|merci|mrc|chokran|choukran|shukran|thanks?|thx|safi|wakha|"
                      r"mzyan|top|parfait|bien|tbarkallah|lah ykhlik|allah ykhlik|👍|🙏|❤️|😊|🥰|♥️)[\s\W]*$", re.I)


async def reply(phone: str, user_text: str, images: list[tuple[bytes, str]] | None = None) -> str | None:
    """Kayjawb 3la message dyal lclient (w tsawer/frames dyal video ila sifthom)."""
    load_catalog()
    db.add_message(phone, "user", user_text)
    msgs = [{"role": m["role"], "content": m["content"]} for m in db.history(phone, limit=30)]
    merged = []
    for m in msgs:
        if merged and merged[-1]["role"] == m["role"]:
            merged[-1]["content"] += "\n" + m["content"]
        else:
            merged.append(dict(m))
    if merged and merged[0]["role"] == "assistant":
        merged.insert(0, {"role": "user", "content": "(bdat lmo7adata)"})

    if images:
        blocks = [{"type": "text", "text": merged[-1]["content"]}]
        for data, mime in images[:4]:
            data, mime = shrink(data, 1024)
            blocks.append({"type": "image", "source": {
                "type": "base64", "media_type": mime,
                "data": base64.b64encode(data).decode()}})
        merged[-1] = {"role": "user", "content": blocks}

    system = build_system(phone)
    # Message sahel ("ok", "merci", "👍") bla tsawer → Haiku (rkhis bzzaf). Sinon → l'modèle lkbir.
    model = LIGHT_MODEL if (not images and _TRIVIAL.match(user_text.strip() or "x")) else MODEL
    if len(merged) >= 2:
        _mark_cache(merged[-2])  # l'historique 9bel had message → cache (nafs lprefix f kol jawab)
    pieces: list[str] = []
    retried = False
    marked = None
    for _ in range(8):  # max tool rounds
        if len(merged) >= 3 and merged[-1]["role"] == "user" and isinstance(merged[-1]["content"], list) \
                and merged[-1]["content"] and merged[-1]["content"][0].get("type") == "tool_result":
            if marked is not None:
                _unmark_cache(marked)  # max 4 cache breakpoints → nkhalliw ghir lekhrani
            _mark_cache(merged[-1])  # tool rounds f nafs jawab → cache
            marked = merged[-1]
        resp = await client.messages.create(
            model=model, max_tokens=1200, system=system, tools=TOOLS, messages=merged)
        texts = [b.text.strip() for b in resp.content if b.type == "text" and b.text.strip()]
        if resp.stop_reason != "tool_use":
            pieces = texts  # ghir ljawab lekhrani (l'kalam li 9bel tools = tafkir, ma kaytsiftch)
            if not pieces and not retried:  # Claude ma kteb walo → nTalbo mno ljawab mra wa7da
                retried = True
                note = "[Système: ma ktebti 7ta jawab l lclient. Kteb ljawab dyalek daba (b les messages jahzin), bla tools.]"
                kept = [b.model_dump() for b in resp.content if b.type == "text" and b.text.strip()]
                if kept:  # (ma ndkhlouch tool_use bla tool_result — API kayrfedha)
                    merged.append({"role": "assistant", "content": kept})
                    merged.append({"role": "user", "content": note})
                else:  # assistant khawi → nzido note l akhir message dyal user
                    last = merged[-1]
                    if isinstance(last["content"], str):
                        last["content"] += "\n" + note
                    else:
                        last["content"] = list(last["content"]) + [{"type": "text", "text": note}]
                continue
            break
        merged.append({"role": "assistant", "content": [b.model_dump() for b in resp.content]})
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                out = await run_tool(phone, b.name, b.input)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
        merged.append({"role": "user", "content": results})

    final_text = "\n".join(dict.fromkeys(pieces)).strip()
    # Ghir dakchi li f <client>...</client> kaywsel l lclient (notes / tafkir dyal l'agent kayt7ayed)
    tagged = re.findall(r"<client>(.*?)</client>", final_text, re.S)
    if tagged:
        final_text = "\n---\n".join(t.strip() for t in tagged if t.strip())
    elif "<client>" in final_text:  # tag ma tsedch
        final_text = final_text.split("<client>", 1)[1].strip()
    if os.getenv("AGENT_MODE", "test") != "live":  # f test: nchoufo f logs chno dar
        print(f"[TEST] client: {user_text[:200]!r} | tsawer: {len(images or [])} | jawab: {final_text[:300]!r}")
    if final_text:
        # "---" f star bo7do = message jdid (max 2 messages, bhal l'équipe)
        parts = [p.strip() for p in re.split(r"\n\s*-{3,}\s*\n", "\n" + final_text + "\n") if p.strip()]
        if len(parts) > 2:
            parts = [parts[0], "\n\n".join(parts[1:])]
        # Ma n3awdouch nafs lmessage li tsift deja f akhir lmo7adata
        norm = lambda s: re.sub(r"\W+", "", s.lower())
        recent = {norm(x) for m in db.history(phone, limit=6) if m["role"] == "assistant"
                  for x in m["content"].split("\n---\n")}
        fresh = [p for p in parts if norm(p) not in recent]
        if parts and not fresh:
            print(f"...{phone[-4:]}: jawab m3awed — tbeddel")
            merged.append({"role": "assistant", "content": final_text})
            merged.append({"role": "user", "content": "[Système: had ljawab rah deja tsift l lclient. Ma t3awdouch. "
                           "Chouf akhir message dyal lclient w jawb 3lih b 7aja jdida w 9sira (wla goul ghir 'Ok ❤️' ila ma kayn ma yzad).]"})
            r2 = await client.messages.create(model=MODEL, max_tokens=300, system=system, messages=merged,
                                              tools=TOOLS, tool_choice={"type": "none"})
            alt = " ".join(b.text.strip() for b in r2.content if b.type == "text").strip()
            fresh = [p.strip() for p in re.split(r"\n\s*-{3,}\s*\n", "\n" + alt + "\n") if p.strip()][:2]
            fresh = [p for p in fresh if norm(p) not in recent]
        parts = fresh
        for p in parts:
            await wa.send_text(phone, p)
            db.archive(phone, "agent", p)
        final_text = "\n---\n".join(parts)
        if final_text:
            db.add_message(phone, "assistant", final_text)
    return final_text or None


FOLLOWUPS = [
    "Ina modele 3jbek svp ? 😊",
    "Wach 3jbatek chi wa7da ? Ila bghiti nsift lik tsawer okhrin goul lia 😊",
]


async def follow_up(phone: str) -> None:
    """Relance wa7da mor ma lclient ysket (bla Claude → rkhisa w dghya)."""
    import random
    text = random.choice(FOLLOWUPS)
    await wa.send_text(phone, text)
    db.add_message(phone, "assistant", text)
