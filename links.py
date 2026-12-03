"""Liens li kaysiftohom lclients (Instagram, Facebook, site) → tswira + ma3loumat bach l'agent y3ref lmodèle."""
import html
import re

import httpx

URL_RE = re.compile(r"https?://\S+")
UA = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"


def find_urls(text: str) -> list[str]:
    return [u.rstrip(").,!?") for u in URL_RE.findall(text or "")][:2]


def _meta(page: str, prop: str) -> str | None:
    for pat in (rf'<meta[^>]+property=["\']{prop}["\'][^>]+content=["\']([^"\']+)',
                rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']{prop}["\']',
                rf'<meta[^>]+name=["\']{prop}["\'][^>]+content=["\']([^"\']+)'):
        m = re.search(pat, page, re.I)
        if m:
            return html.unescape(m.group(1))
    return None


async def fetch_image(url: str) -> tuple[bytes, str] | None:
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": UA}) as c:
            r = await c.get(url)
        ctype = r.headers.get("content-type", "image/jpeg").split(";")[0]
        if r.status_code < 400 and ctype.startswith("image/") and len(r.content) < 4_500_000:
            return r.content, ctype
    except Exception as e:
        print("image fetch error:", repr(e)[:120])
    return None


async def preview(url: str) -> dict:
    """Kayrje3 {title, description, image: (bytes, mime) | None}."""
    out: dict = {"title": None, "description": None, "image": None}
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": UA}) as c:
            r = await c.get(url)
        page = r.text[:400_000]
        out["title"] = _meta(page, "og:title")
        out["description"] = (_meta(page, "og:description") or "")[:300] or None
        img = _meta(page, "og:image")
        if img:
            out["image"] = await fetch_image(img)
    except Exception as e:
        print("link preview error:", repr(e)[:120])
    return out
