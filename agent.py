"""Le cerveau: Claude + tools (envoyer photos/vidéos, enregistrer commande, passer au humain)."""
import json
import os
from pathlib import Path

from anthropic import AsyncAnthropic

import db
import whatsapp as wa

MODEL = os.getenv("CLAUDE_MODEL", "claude-fable-5-2")
OWNER = os.getenv("OWNER_PHONE", "")
client = AsyncAnthropic()

BASE_DIR = Path(__file__).parent
SYSTEM_TEMPLATE = (BASE_DIR / "system_prompt.md").read_text(encoding="utf-8")
CATALOG: dict = {}
PRODUCTS: dict = {}
_catalog_mtime = 0.0


def load_catalog():
    """Kay3awd y9ra catalog.json ila tbeddel (bla ma n3awdo nlanciw serveur)."""
    global CATALOG, PRODUCTS, _catalog_mtime
    path = BASE_DIR / "catalog.json"
    m = path.stat().st_mtime
    if m != _catalog_mtime:
        CATALOG = json.loads(path.read_text(encoding="utf-8"))
        PRODUCTS = {p["id"]: p for p in CATALOG["products"]}
        _catalog_mtime = m


load_catalog()


def catalog_text() -> str:
    lines = []
    for p in CATALOG["products"]:
        parts = [f"id={p['id']}", p["name"], f"Prix promo: {p.get('price','')}"]
        if p.get("regular_price") and p["regular_price"] != p.get("price"):
            parts.append(f"(avant {p['regular_price']})")
        if p.get("bracelet_gratuit"):
            parts.append("Avec bracelet gratuit")
        if p.get("dernier_prix"):
            parts.append(f"DERNIER PRIX (ghir ila tfawed bzzaf): {p['dernier_prix']}")
        if p.get("options"):
            parts.append("Couleurs: " + ", ".join(p["options"]))
        parts.append("DISPONIBLE" if p.get("in_stock", True) else "RUPTURE")
        if p.get("authenticite"):
            parts.append(f"Authenticité: {p['authenticite']}")
        parts.append(f"{len(p.get('images', []))} tsawer, {len(p.get('videos', []))} videos")
        lines.append("- " + " | ".join(parts) + (f"\n  {p['description']}" if p.get("description") else ""))
    d = CATALOG.get("delivery", {})
    lines.append("\nLIVRAISON: " + " | ".join(str(v) for v in d.values()))
    return "\n".join(lines)


def catalog_thumbnails(limit: int = 12) -> list[dict]:
    """Tswira wa7da l kol montouj bach Claude y9aren m3a tswira dyal lclient."""
    blocks = []
    for p in CATALOG["products"]:
        if p.get("images") and p.get("in_stock", True):
            blocks.append({"type": "text", "text": f"Catalogue id={p['id']} ({p['name']}):"})
            blocks.append({"type": "image", "source": {"type": "url", "url": p["images"][0]}})
        if len(blocks) >= limit * 2:
            break
    return blocks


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
    return None


TOOLS = [
    {
        "name": "send_product_media",
        "description": "Sift tsawer wla videos dyal montouj l lclient. Sta3melha mnin ytleb tsawer/video, "
                       "wla mnin ykoun ja men pub w ma3rafch lmontouj mzyan.",
        "input_schema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string"},
                "kind": {"type": "string", "enum": ["images", "videos", "both"]},
                "max_items": {"type": "integer", "default": 3},
            },
            "required": ["product_id", "kind"],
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
        "description": "Dewwez lmo7adata l mol lma7al: client m3asseb, chi mochkil f commande, retour/remboursement, "
                       "su2al ma3andekch jwab dyalo, wla client tleb yhder m3a bnadem.",
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
    },
]


async def run_tool(phone: str, name: str, args: dict) -> str:
    if name == "send_product_media":
        p = PRODUCTS.get(args["product_id"])
        if not p:
            return "Had lmontouj ma kaynch f catalogue."
        n = int(args.get("max_items", 3) or 3)
        sent = 0
        if args["kind"] in ("images", "both"):
            for url in p.get("images", [])[:n]:
                await wa.send_image(phone, url); sent += 1
        if args["kind"] in ("videos", "both"):
            for url in p.get("videos", [])[:max(1, n // 2)]:
                await wa.send_video(phone, url); sent += 1
        db.update_client(phone, product_id=p["id"])
        return f"Tsiftou {sent} media dyal {p['name']}." if sent else "Ma kayninch media l had lmontouj."
    if name == "save_order":
        oid = db.save_order(phone, "whatsapp", args)
        if OWNER:
            items = ", ".join(f"{i.get('quantity',1)}x {PRODUCTS.get(i['product_id'], {}).get('name', i['product_id'])}"
                              f"{' ('+i['option']+')' if i.get('option') else ''}" for i in args["items"])
            await wa.send_text(OWNER, f"✅ Commande #{oid}\n{args['full_name']} - {args['phone']}\n"
                                      f"{args['city']} - {args['address']}\n{items}\nTotal: {args.get('total','')}")
        return f"Commande #{oid} tsjlat."
    if name == "handoff_to_human":
        import time
        db.update_client(phone, human_until=time.time() + float(os.getenv("HUMAN_PAUSE_HOURS", "6")) * 3600)
        if OWNER:
            await wa.send_text(OWNER, f"🙋 Client {phone} y7taj bnadem: {args['reason']}")
        return "Tdewwzat l mol lma7al. Goul l client b drija bli chi wa7ed ghadi yjawbo daba."
    return "Tool ma ma3roufch."


def build_system(phone: str) -> list[dict]:
    c = db.get_client(phone)
    ctx = []
    if c.get("ad_info"):
        ctx.append(f"Had lclient ja men pub: {c['ad_info']}")
    if c.get("product_id") and c["product_id"] in PRODUCTS:
        ctx.append(f"Lmontouj li mhtam bih: {PRODUCTS[c['product_id']]['name']} (id={c['product_id']})")
    # Jouj blocs: wa7ed tabet (instructions + catalogue) f cache → 95-97% rkhes,
    # w wa7ed sghir kaytbeddel 3la 7sab lclient.
    static = (SYSTEM_TEMPLATE
              .replace("{{STORE_NAME}}", CATALOG.get("store_name", ""))
              .replace("{{CATALOG}}", catalog_text())
              .replace("{{CLIENT_CONTEXT}}", "(chouf l'bloc 'MA3LOUMAT 3LA HAD LCLIENT' lteht)"))
    return [
        {"type": "text", "text": static, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "MA3LOUMAT 3LA HAD LCLIENT:\n" + ("\n".join(ctx) or "Ma kayn walo.")},
    ]


async def reply(phone: str, user_text: str, images: list[tuple[bytes, str]] | None = None) -> str | None:
    """Kayjawb 3la message dyal lclient (w tsawer ila sifthom). Kayrje3 ljawab (déjà tsift)."""
    load_catalog()
    db.add_message(phone, "user", user_text)
    msgs = [{"role": m["role"], "content": m["content"]} for m in db.history(phone)]
    # Claude kaybghi role ytbadel: njm3o messages mtwaliyin dyal nafs role
    merged = []
    for m in msgs:
        if merged and merged[-1]["role"] == m["role"]:
            merged[-1]["content"] += "\n" + m["content"]
        else:
            merged.append(dict(m))
    if merged and merged[0]["role"] == "assistant":
        merged.insert(0, {"role": "user", "content": "(bdat lmo7adata)"})

    # Tsawer dyal lclient + tsawer dyal catalogue bach y3ref ina modèle
    if images:
        import base64
        blocks = [{"type": "text", "text": merged[-1]["content"]}]
        for data, mime in images[:3]:
            blocks.append({"type": "image", "source": {
                "type": "base64", "media_type": mime.split(";")[0],
                "data": base64.b64encode(data).decode()}})
        blocks.append({"type": "text", "text": "(Tsawer dyal catalogue l lmo9arana — machi men lclient:)"})
        blocks += catalog_thumbnails()
        merged[-1] = {"role": "user", "content": blocks}

    system = build_system(phone)
    final_text = ""
    for _ in range(6):  # max tool rounds
        resp = await client.messages.create(
            model=MODEL, max_tokens=800, system=system, tools=TOOLS, messages=merged)
        texts = [b.text for b in resp.content if b.type == "text" and b.text.strip()]
        if texts:
            final_text = "\n".join(texts).strip()
        if resp.stop_reason != "tool_use":
            break
        merged.append({"role": "assistant", "content": [b.model_dump() for b in resp.content]})
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                out = await run_tool(phone, b.name, b.input)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
        merged.append({"role": "user", "content": results})
        if texts:  # sift text li kteb qbel tools (mital: "hahoma tsawer")
            await wa.send_text(phone, final_text)
            db.add_message(phone, "assistant", final_text)
            final_text = ""

    if final_text:
        await wa.send_text(phone, final_text)
        db.add_message(phone, "assistant", final_text)
    return final_text or None
