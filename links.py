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


IG_RE = re.compile(r"instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/([\w-]+)")
UAS = [UA, "facebookexternalhit/1.1", "Mozilla/5.0 (compatible; Googlebot/2.0; +http://www.google.com/bot.html)",
       "WhatsApp/2.24.1 A"]


def pub_key(url: str) -> str:
    """Instagram → shortcode; ay lien akhor → bla ?params."""
    m = IG_RE.search(url)
    return f"ig:{m.group(1)}" if m else url.split("?")[0].rstrip("/").lower().replace("http://", "https://")


async def _get(url: str, ua: str) -> str:
    async with httpx.AsyncClient(timeout=12, follow_redirects=True, headers={
            "User-Agent": ua, "Accept-Language": "fr-FR,fr;q=0.9"}) as c:
        r = await c.get(url)
    return r.text[:600_000] if r.status_code < 400 else ""


async def _instagram(code: str, out: dict) -> None:
    """Instagram kaybloki serveurs → njarbo page 'embed' (ma kat7tajch login) w og:."""
    try:
        page = await _get(f"https://www.instagram.com/p/{code}/embed/captioned/", UAS[2].replace("Googlebot", "Mozilla"))
        m = re.search(r'class="EmbeddedMediaImage"[^>]+src="([^"]+)"', page) or \
            re.search(r'"display_url"\s*:\s*"([^"]+)"', page)
        if m:
            out["image"] = await fetch_image(html.unescape(m.group(1).replace("\\u0026", "&").replace("\\/", "/")))
        cap = re.search(r'class="Caption"[^>]*>(.*?)</div>', page, re.S)
        if cap:
            txt = re.sub(r"<[^>]+>", " ", cap.group(1))
            out["description"] = re.sub(r"\s+", " ", html.unescape(txt)).strip()[:300] or out["description"]
    except Exception as e:
        print("instagram embed error:", repr(e)[:120])


async def preview(url: str) -> dict:
    """Kayrje3 {title, description, image: (bytes, mime) | None}."""
    out: dict = {"title": None, "description": None, "image": None}
    clean = url.split("?")[0]
    ig = IG_RE.search(clean)
    if ig:
        await _instagram(ig.group(1), out)
    for ua in UAS:
        if out["image"] and (out["title"] or out["description"]):
            break
        try:
            page = await _get(clean if ig else url, ua)
            out["title"] = out["title"] or _meta(page, "og:title")
            out["description"] = out["description"] or (_meta(page, "og:description") or "")[:300] or None
            img = _meta(page, "og:image")
            if img and not out["image"]:
                out["image"] = await fetch_image(img)
        except Exception as e:
            print("link preview error:", repr(e)[:120])
    print(f"lien {clean[:60]} → titre={'oui' if out['title'] else 'non'} desc={'oui' if out['description'] else 'non'} "
          f"tswira={'oui' if out['image'] else 'non'}")
    return out
