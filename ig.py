"""Instagram dyal Layo (API officielle) → l'agent ychouf ay post/reel/carrousel (kol tsawer + caption).

Variables (Railway):
  IG_TOKEN    = token dyal compte Instagram professionnel (Instagram API with Instagram Login, wla token Facebook)
  IG_USER_ID  = (ikhtiyari) id dyal compte IG ila kan token Facebook (graph.facebook.com)
"""
import hashlib
import os
import time

import httpx

import links

_INDEX: dict[str, str] = {}   # shortcode → media id
_last_sync = 0.0
_last_refresh = [0.0]
FIELDS = "id,shortcode,caption,media_type,media_url,thumbnail_url,permalink"
CHILD = "children{media_type,media_url,thumbnail_url}"


TOKEN_FILE = os.path.join(os.path.dirname(os.getenv("DB_PATH", "/data/data.db")) or ".", "ig_token.txt")


def _env_id() -> str:
    return hashlib.sha256(os.getenv("IG_TOKEN", "").strip().encode()).hexdigest()[:16]


def _token() -> str:
    try:
        env_id, saved = open(TOKEN_FILE).read().split("\n", 1)
        if env_id == _env_id() and saved.strip():  # token mjedded dyal nafs IG_TOKEN
            return saved.strip()
    except Exception:
        pass
    return os.getenv("IG_TOKEN", "").strip()


async def refresh_token() -> None:
    """Token dyal Instagram Login kaysali f 60 youm → kanjeddoh kol nhar (bla ma t9is chi 7aja)."""
    tok = _token()
    if not tok or os.getenv("IG_USER_ID"):
        return
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get("https://graph.instagram.com/refresh_access_token",
                        params={"grant_type": "ig_refresh_token", "access_token": tok})
    if r.status_code < 400 and r.json().get("access_token"):
        os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
        open(TOKEN_FILE, "w").write(_env_id() + "\n" + r.json()["access_token"])
        print("Instagram token tjedded ✅")
    else:
        print(f"Instagram token refresh error ({r.status_code}): {r.text[:150]}")


def _base() -> tuple[str, str] | None:
    tok = _token()
    if not tok:
        return None
    uid = os.getenv("IG_USER_ID", "").strip()
    return (f"https://graph.facebook.com/v21.0/{uid}", tok) if uid else ("https://graph.instagram.com/v21.0/me", tok)


async def sync(max_pages: int = 20) -> int:
    """Kanjibo liste dyal posts kamlin (shortcode → id)."""
    global _last_sync
    b = _base()
    if not b:
        return 0
    url, params = f"{b[0]}/media", {"fields": "id,shortcode,permalink", "limit": 100, "access_token": b[1]}
    n = 0
    async with httpx.AsyncClient(timeout=30) as c:
        for _ in range(max_pages):
            r = await c.get(url, params=params)
            if r.status_code >= 400:
                print(f"Instagram sync error ({r.status_code}): {r.text[:200]}")
                break
            j = r.json()
            for m in j.get("data", []):
                code = m.get("shortcode") or links.pub_key(m.get("permalink", "")).replace("ig:", "")
                if code:
                    _INDEX[code] = m["id"]; n += 1
            nxt = j.get("paging", {}).get("next")
            if not nxt:
                break
            url, params = nxt, None
    _last_sync = time.time()
    if time.time() - _last_refresh[0] > 86400:
        _last_refresh[0] = time.time()
        await refresh_token()
    print(f"Instagram: {len(_INDEX)} posts f index")
    return n


async def post(url: str) -> dict | None:
    """Lien Instagram dyalna → {caption, images: [(bytes, mime)], n}. None ila machi post dyalna."""
    b = _base()
    key = links.pub_key(url)
    if not b or not key.startswith("ig:"):
        return None
    code = key[3:]
    if code not in _INDEX and time.time() - _last_sync > 60:
        await sync(max_pages=3)  # post jdid?
    mid = _INDEX.get(code)
    if not mid:
        return None
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"https://graph.{'facebook' if 'facebook' in b[0] else 'instagram'}.com/v21.0/{mid}",
                        params={"fields": f"{FIELDS},{CHILD}", "access_token": b[1]})
    if r.status_code >= 400:
        print(f"Instagram media error ({r.status_code}): {r.text[:200]}")
        return None
    m = r.json()
    items = m.get("children", {}).get("data") or [m]
    urls = [(i.get("thumbnail_url") if i.get("media_type") == "VIDEO" else i.get("media_url")) for i in items]
    images = []
    for u in [u for u in urls if u][:8]:
        got = await links.fetch_image(u)
        if got:
            images.append(got)
    print(f"Instagram post {code}: {len(items)} items, {len(images)} tsawer")
    return {"caption": (m.get("caption") or "")[:500], "images": images, "n": len(items),
            "urls": [u for u in urls if u][:8],
            "type": m.get("media_type")}
