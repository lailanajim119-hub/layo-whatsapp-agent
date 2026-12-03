"""Kayjbed lmontoujat men WooCommerce w kaybni catalog.json.

Lancer:  python catalog_sync.py            (kol mra tzid / tbeddel chi montouj f site)
Ola khlli serveur ydirha automatiquement kol sa3a (chouf app.py → /admin/sync).

Variables (.env):
  WC_URL=https://layoaccessoires.ma
  WC_KEY=ck_...      (WooCommerce > Réglages > Avancé > REST API > Lecture seule)
  WC_SECRET=cs_...

catalog_extra.json = lma3loumat li ma kaynach f site (videos, ad_ids, dernier prix, livraison...).
"""
import html
import json
import os
import re
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()
BASE = Path(__file__).parent


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def fetch_products() -> list[dict]:
    url = os.environ["WC_URL"].rstrip("/") + "/wp-json/wc/v3/products"
    # Kanst3emlo query params (ba3d les hébergements kay7iydo header Authorization)
    keys = {"consumer_key": os.environ["WC_KEY"].strip(), "consumer_secret": os.environ["WC_SECRET"].strip()}
    out, page = [], 1
    with httpx.Client(timeout=60, follow_redirects=True) as c:
        while True:
            r = c.get(url, params={**keys, "per_page": 100, "page": page, "status": "publish"})
            if r.status_code >= 400:  # ma nkhrjouch l'URL f logs (fiha lmafati7)
                raise RuntimeError(f"WooCommerce {r.status_code}: {r.text[:200]}")
            batch = r.json()
            out += batch
            if len(batch) < 100:
                return out
            page += 1


def build() -> dict:
    extra_path = BASE / "catalog_extra.json"
    extra = json.loads(extra_path.read_text(encoding="utf-8")) if extra_path.exists() else {}
    overrides = extra.get("products", {})
    products = []
    for p in fetch_products():
        pid = p.get("slug") or str(p["id"])
        colors = []
        for a in p.get("attributes", []):
            if re.search(r"coul|color|lawn", a.get("name", ""), re.I):
                colors += a.get("options", [])
        price = p.get("sale_price") or p.get("price")
        item = {
            "id": pid,
            "woo_id": p["id"],
            "sku": p.get("sku", ""),
            "name": p["name"],
            "price": f"{price} dhs" if price else "",
            "regular_price": f"{p['regular_price']} dhs" if p.get("regular_price") else "",
            "in_stock": p.get("stock_status") == "instock",
            "categories": [c["name"] for c in p.get("categories", [])],
            "description": strip_html(p.get("short_description") or p.get("description"))[:400],
            "options": colors,
            "images": [i["src"] for i in p.get("images", [])][:6],
            "videos": [],
            "ad_ids": [],
            "ad_keywords": [],
            "url": p.get("permalink", ""),
        }
        item.update(overrides.get(pid, {}))  # videos, ad_ids, dernier_prix, authenticite...
        products.append(item)
    return {
        "store_name": extra.get("store_name", "Layo Accessoires"),
        "delivery": extra.get("delivery", {}),
        "stickers": extra.get("stickers", {}),
        "products": products,
    }


if __name__ == "__main__":
    cat = build()
    (BASE / "catalog.json").write_text(json.dumps(cat, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(cat['products'])} montoujat tsjlou f catalog.json")
