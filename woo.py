"""Kanbeddlo statut dyal commande f WooCommerce (khass mfta7 REST b 'Lecture/Écriture')."""
import os

import httpx


async def set_status(woo_id, status: str, note: str = "") -> bool:
    url = os.getenv("WC_URL", "").rstrip("/")
    if not (url and woo_id and os.getenv("WC_KEY")):
        return False
    keys = {"consumer_key": os.environ["WC_KEY"].strip(), "consumer_secret": os.environ["WC_SECRET"].strip()}
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        r = await c.put(f"{url}/wp-json/wc/v3/orders/{woo_id}", params=keys, json={"status": status})
        if r.status_code >= 400:
            print(f"WooCommerce statut error ({r.status_code}): {r.text[:200]}")
            return False
        if note:
            await c.post(f"{url}/wp-json/wc/v3/orders/{woo_id}/notes", params=keys, json={"note": note})
    print(f"WooCommerce commande #{woo_id} → {status}")
    return True


async def list_orders(status: str = "confirmee", per_page: int = 50) -> list[dict]:
    url = os.getenv("WC_URL", "").rstrip("/")
    if not (url and os.getenv("WC_KEY")):
        return []
    keys = {"consumer_key": os.environ["WC_KEY"].strip(), "consumer_secret": os.environ["WC_SECRET"].strip()}
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        r = await c.get(f"{url}/wp-json/wc/v3/orders", params={**keys, "status": status, "per_page": per_page})
        if r.status_code >= 400:
            print(f"WooCommerce list error ({r.status_code})")
            return []
        return r.json()


async def get_order(woo_id) -> dict | None:
    url = os.getenv("WC_URL", "").rstrip("/")
    if not (url and os.getenv("WC_KEY")):
        return None
    keys = {"consumer_key": os.environ["WC_KEY"].strip(), "consumer_secret": os.environ["WC_SECRET"].strip()}
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
        r = await c.get(f"{url}/wp-json/wc/v3/orders/{woo_id}", params=keys)
        if r.status_code >= 400:
            print(f"WooCommerce get error ({r.status_code})")
            return None
        return r.json()
