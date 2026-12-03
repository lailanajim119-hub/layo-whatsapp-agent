"""Catalogue WhatsApp (li dayrin b yeddikom f Commerce Manager, mfssoul 3la site).

Kayst3mel nafs token dyal Meta (META_TOKEN, wla IG_TOKEN) — khass fih permission 'catalog_management'
w catalogue mrbout b system user 'layo-agent'.
"""
import os
import time

import httpx

import links

_CACHE: dict[tuple[str, str], tuple[float, dict | None]] = {}
FIELDS = "retailer_id,name,description,price,sale_price,availability,image_url,additional_image_urls,url"


def _token() -> str:
    return (os.getenv("META_TOKEN") or os.getenv("IG_TOKEN") or "").strip()


async def product(catalog_id: str, retailer_id: str) -> dict | None:
    """Kayjib lmontouj men catalogue WhatsApp (b cache 1 sa3a)."""
    key = (str(catalog_id), str(retailer_id))
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    tok = _token()
    if not (tok and catalog_id and retailer_id):
        return None
    out = None
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(f"https://graph.facebook.com/v21.0/{catalog_id}/products",
                            params={"fields": FIELDS, "access_token": tok, "limit": 1,
                                    "filter": '{"retailer_id":{"eq":"%s"}}' % str(retailer_id).replace('"', "")})
        if r.status_code >= 400:
            print(f"catalogue WhatsApp error ({r.status_code}): {r.text[:200]}")
        else:
            data = r.json().get("data") or []
            out = data[0] if data else None
    except Exception as e:
        print("catalogue WhatsApp error:", repr(e)[:150])
    _CACHE[key] = (time.time(), out)
    print(f"catalogue WhatsApp {retailer_id}: {'l9ito' if out else 'ma l9itouch'}")
    return out


def line(p: dict) -> str:
    price = p.get("sale_price") or p.get("price") or ""
    old = f" (avant {p['price']})" if p.get("sale_price") and p.get("price") else ""
    desc = (p.get("description") or "").replace("\n", " ")[:200]
    return f"{p.get('name', '')} — Prix catalogue WhatsApp: {price}{old} — {desc}"


async def image(p: dict):
    return await links.fetch_image(p["image_url"]) if p.get("image_url") else None
