"""Serveur principal: webhooks WhatsApp + WooCommerce.

Lancer:  uvicorn app:app --host 0.0.0.0 --port 8000
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import time
from collections import defaultdict

from dotenv import load_dotenv

load_dotenv()

from fastapi import BackgroundTasks, FastAPI, Request, Response  # noqa: E402

import agent  # noqa: E402
import db  # noqa: E402
import whatsapp as wa  # noqa: E402
from transcribe import transcribe  # noqa: E402
import links  # noqa: E402
import woo  # noqa: E402
import ig  # noqa: E402
import wa_catalog  # noqa: E402
import stories  # noqa: E402

app = FastAPI(title="Layo WhatsApp Agent")
import logging  # noqa: E402
logging.getLogger("uvicorn.access").disabled = True  # ma nkhrjouch token f logs
db.init()

VERIFY_TOKEN = os.getenv("WA_VERIFY_TOKEN", "")
APP_SECRET = os.getenv("WA_APP_SECRET", "")
WC_SECRET = os.getenv("WC_WEBHOOK_SECRET", "")
ORDER_TEMPLATE = os.getenv("WA_ORDER_TEMPLATE", "confirmation_commande")
ORDER_TEMPLATE_LANG = os.getenv("WA_ORDER_TEMPLATE_LANG", "fr")
OWNER = os.getenv("OWNER_PHONE", "")
WEBHOOK_TOKEN = os.getenv("WEBHOOK_TOKEN", "")   # 360dialog ma kaysiniyich → token f l'URL
HUMAN_PAUSE_HOURS = float(os.getenv("HUMAN_PAUSE_HOURS", "6"))

# Un verrou par client: les messages d'un même client sont traités dans l'ordre
locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
# Petit délai pour regrouper les messages envoyés à la suite ("salam" / "chhal taman" / "?")
pending: dict[str, list[str]] = defaultdict(list)
pending_images: dict[str, list[str]] = defaultdict(list)
DEBOUNCE_SECONDS = 2


_LAST_TEAM: dict = {}  # akhir album/modèle li l'équipe kat3mmer (bach tsawer bla caption ytzadou m3ah)
TEAM_TAGS = ("#photos", "#photo", "#video", "#album", "#media")


_STORY = {"ts": 0.0, "n": 0, "task": None}


async def team_story(msg: dict, phone: str) -> bool:
    """#story (caption wla text) → tsawer/videos l queue dyal stories. #plan … / #stories / #story clear."""
    if phone != OWNER:
        return False
    t = msg.get("type")
    if t == "text":
        body = msg["text"]["body"].strip()
        low = body.lower()
        if low.startswith("#plan"):
            wins = stories.set_plan(body[5:])
            if wins and wins[0].get("too_many"):
                await wa.send_text(phone, f"⛔ Total {wins[0]['too_many']} — lmaximum {stories.MAX} f nhar (limite dyal Instagram). N9ess chwiya w 3awd.")
                return True
            if wins is None:
                await wa.send_text(phone, "ℹ️ Ktb b7al hakka: *#plan 15-16=20 19-20=30*\n(20 story bin 15h-16h, 30 bin 19h-20h) — *#plan off* bach t7bes")
            else:
                await wa.send_text(phone, f"✅ Plan dyal stories: {stories.plan_text(wins)}\n" + stories.status())
            return True
        if low.startswith("#renvoyer") or low.startswith("#confirmation"):
            ids = re.findall(r"\d{3,}", body)
            if not ids:
                await wa.send_text(phone, "ℹ️ Ktb: *#renvoyer 21223 21224* → nsift message dyal confirmation l had les commandes.")
                return True
            out = []
            for oid in ids:
                o = await woo.get_order(oid)
                if not o:
                    out.append(f"❌ #{oid}: ma l9itch")
                elif o.get("status") not in ("processing", "on-hold", "pending"):
                    out.append(f"⏭️ #{oid}: statut '{o.get('status')}' → ma sifttch")
                else:
                    await handle_woo_order(o)
                    out.append(f"✅ #{oid}: tsift")
            await wa.send_text(phone, "\n".join(out))
            return True
        if low.startswith("#rotation"):
            on = "off" not in low
            stories.set_rotation(on)
            await wa.send_text(phone, "🔄 Dawarân ON: kol nhar nafs tartib, walakin li tlaw7o sbe7 kaymchiw l3chiya ghedda." if on else
                                      "📌 Dawarân OFF: kol nhar NAFS tartib f NAFS lw9at (story 1 dima f lbdya dyal sbe7). Kaybda men ghedda.")
            return True
        if low.startswith("#stories"):
            link = (f"\n🔗 Tartib / mse7: https://{os.getenv('RAILWAY_PUBLIC_DOMAIN', '')}/stories?key={os.getenv('ADMIN_KEY', '')}"
                    if os.getenv("ADMIN_KEY") else "")
            await wa.send_text(phone, stories.status() + link)
            return True
        if low.startswith("#story"):
            if "clear" in low or "vider" in low:
                await wa.send_text(phone, f"🗑️ Tmse7o {stories.clear_queue()} stories men lliste.")
                return True
            _STORY.update(ts=time.time(), n=0)
            _LAST_TEAM.clear()
            await wa.send_text(phone, "📸 Mode stories: sift tsawer/videos daba (30 d9 — w kol tswira katzid 30 d9 khrin) — kolchi ghaydkhol l queue dyal stories.")
            return True
        return False
    if t not in ("image", "video"):
        return False
    cap = (msg[t].get("caption") or "").strip().lower()
    if cap.startswith("#story"):
        _STORY.update(ts=time.time(), n=0)
        _LAST_TEAM.clear()
    elif cap or time.time() - _STORY["ts"] > 1800 or _LAST_TEAM.get("ts", 0) > _STORY["ts"]:
        return False
    kind = "videos" if t == "video" else "images"
    mid = msg.get("id") or str(time.time())
    if not stories.reserve(mid, kind):  # blassa f tartib 9bel ay await
        if not _STORY.get("full_warned"):
            _STORY["full_warned"] = True
            await wa.send_text(phone, f"⛔ Lliste 3amra ({stories.MAX}/{stories.MAX}) — limite dyal Instagram. "
                                      f"Li zayed ma tzadch. Mse7 chi wa7din men la page (#stories) bach tzid.")
        return True
    _STORY["full_warned"] = False
    media = await wa.download_media(msg[t]["id"])
    if not media:
        stories.fill(mid, None)
        await wa.send_text(phone, "⚠️ Wa7da ma tchargatch, 3awd siftha.")
        return True
    stories.fill(mid, agent.add_media("tag:stories", media[0], kind))
    _STORY["ts"] = time.time()
    _STORY["n"] += 1

    async def later():
        await asyncio.sleep(120)  # albums kbar kaytle3o b chwiya → nsbro 2 d9 mor akhir wa7da
        await wa.send_text(phone, f"✅ Zdt {_STORY['n']} l stories — f lliste daba: {len(stories.queue())} (kayt3awdo kol nhar, bdaw men ghedda)\n"
                                  f"Plan: {stories.plan_text()}")
        _STORY["n"] = 0
    if _STORY.get("task"):
        _STORY["task"].cancel()
    _STORY["task"] = asyncio.create_task(later())
    return True


async def save_team_media(msg: dict, phone: str) -> bool:
    """L'équipe (OWNER_PHONE) katsift tsawer/videos l numero Layo:
    - '#photo <lien site>' / '#video <lien site>' → tsawer/video dyal dak lmodèle
    - '#photo Daniel Wellington' / '#album Collection été' → album dyal marque / collection
    - tsawer bla caption f 3 d9ay9 mor wa7da b caption → kaymchiw l nafs l'album
    - '#video' bo7dha → l akhir client li kaytsnna video"""
    t = msg.get("type")
    if t not in ("image", "video") or phone != OWNER:
        return False
    cap = (msg[t].get("caption") or "").strip()
    low = cap.lower()
    tag = next((x for x in TEAM_TAGS if low.startswith(x)), None)
    key, label, pending_mode = None, "", False
    if tag or "layoaccessoires" in low:
        q = cap[len(tag):].strip() if tag else cap
        prod = None
        for url in links.find_urls(q):
            prod = agent.product_from_url(url) or prod
        post_links = [u for u in links.find_urls(q) if "layoaccessoires" not in u]
        if prod:
            key, label = prod["id"], prod["name"]
        elif post_links:  # album dyal pub/post (Instagram/Facebook) → ay client ysift had lien yakhod had tsawer
            key, label = links.pub_key(post_links[0]), "post " + links.pub_key(post_links[0])
        elif q and not links.find_urls(q):
            key, label = "tag:" + agent.tag_key(q), q
        elif t == "video" and tag == "#video":  # "#video" bo7dha → client li kaytsnna
            pend = agent.pending_videos()
            prod = agent.PRODUCTS.get(pend[-1]["pid"]) if pend else None
            if prod:
                key, label, pending_mode = prod["id"], prod["name"], True
        if not key:
            await wa.send_text(phone, "⚠️ Ma fhemtch l'album. Kteb f caption:\n#photo + lien dyal lmodèle f site\n"
                                      "wla #photo + smiya dyal marque/collection (mital: #photo Daniel Wellington)")
            return True
        _LAST_TEAM.update(key=key, label=label, ts=time.time(), acked=False)
    elif not cap and _LAST_TEAM.get("key") == "auto" and time.time() - _LAST_TEAM.get("ts", 0) < 600:
        _LAST_TEAM["ts"] = time.time()
        return await auto_team_media(msg, phone, t)  # mode auto (#photo bo7dha) → l'agent y3ref lmodèle bo7do
    elif not cap and _LAST_TEAM.get("key") and time.time() - _LAST_TEAM.get("ts", 0) < 600:
        key, label = _LAST_TEAM["key"], _LAST_TEAM["label"]  # album: tsawer bla caption
        _LAST_TEAM["ts"] = time.time()
    else:
        return False

    media = await wa.download_media(msg[t]["id"])
    if not media:
        await wa.send_text(phone, "⚠️ Ma tchargatch, 3awd siftha.")
        return True
    kind = "videos" if t == "video" else "images"
    if kind == "videos" and not key.startswith("tag:"):
        fname = agent.add_video(key, media[0])
    else:
        fname = agent.add_media(key, media[0], kind)
    url = f"https://{os.getenv('RAILWAY_PUBLIC_DOMAIN', '')}/media/{fname}"
    clients = agent.pop_pending(key) if kind == "videos" and not key.startswith("tag:") else []
    for c in clients:
        await wa.send_video(c, url, caption="Hahia lvideo ❤️ 3jbatek ?")
        db.add_message(c, "assistant", "[Video dyal lmodèle tsiftat] Hahia lvideo ❤️ 3jbatek ?")
    _schedule_album_summary(phone, key, label, kind)
    if clients or pending_mode:
        n = agent.media_count(key)
        sent = f"\n📤 Tsiftat l {len(clients)} client" if clients else ""
        await wa.send_text(phone, f"✅ *{label}*{sent}")
    return True


_SUMMARY_TASK: dict = {}


def _schedule_album_summary(phone: str, key: str, label: str, kind: str) -> None:
    """Mor ma tsali l'équipe men tsawer (20 s bla walo) → message wa7ed b total."""
    old = _SUMMARY_TASK.get("t")
    if old and not old.done():
        old.cancel()
    if _SUMMARY_TASK.get("key") != key:
        _SUMMARY_TASK.clear()
        _SUMMARY_TASK.update(key=key, images=0, videos=0)
    _SUMMARY_TASK[kind] = _SUMMARY_TASK.get(kind, 0) + 1

    async def later():
        await asyncio.sleep(120)  # albums kbar kaytle3o b chwiya → nsbro 2 d9 mor akhir wa7da
        n = agent.media_count(key)
        ai, av = _SUMMARY_TASK.get("images", 0), _SUMMARY_TASK.get("videos", 0)
        _SUMMARY_TASK.clear()
        await wa.send_text(phone, f"✅ *{label}*\n📥 Tzadou daba: {ai} tsawer, {av} videos\n"
                                  f"📦 Total f had l'album: *{n['images']} tsawer, {n['videos']} videos*")
    _SUMMARY_TASK["t"] = asyncio.create_task(later())


_HELP_TS = [0.0]


async def team_reply(msg: dict, phone: str) -> None:
    """L'équipe dart REPLY 3la notification → l'agent yjawb dak lclient b had lma3louma (wla ysift lih tswira/video)."""
    client = wa.notif_client((msg.get("context") or {}).get("id"))
    if not client and not msg.get("context") and msg.get("type") in ("text", "audio"):
        client = wa.last_notif_client()  # jawb (ktaba/vocal) bla reply → akhir client li tnotifyat 3lih
    if not client:
        if time.time() - _HELP_TS[0] > 300:  # merra wa7da f 5 d9ay9 (machi 3la kol tswira)
            _HELP_TS[0] = time.time()
            await wa.send_text(phone, "ℹ️ Bach njawb chi client, dir *reply* 3la notification dyalo.\n"
                                      "Commandes: #story · #plan · #stories · #photo · #bot · #reset 06XXXXXXXX")
        return
    t = msg.get("type")
    if t in ("image", "video"):  # l'équipe sift tswira/video → nsifto l lclient direct
        media = await wa.download_media(msg[t]["id"])
        if not media:
            await wa.send_text(phone, "⚠️ Ma tchargatch, 3awd siftha.")
            return
        kind = "videos" if t == "video" else "images"
        fname = agent.add_media("tag:equipe", media[0], kind)
        url = f"https://{os.getenv('RAILWAY_PUBLIC_DOMAIN', '')}/media/{fname}"
        cap = (msg[t].get("caption") or "").strip()
        if t == "video":
            await wa.send_video(client, url, caption=cap)
        else:
            await wa.send_image(client, url, caption=cap)
        db.add_message(client, "assistant", f"[Tsifat {'video' if t == 'video' else 'tswira'} l lclient]{' ' + cap if cap else ''}")
        await wa.send_text(phone, f"✅ Tsiftat l +{client}")
        return
    info = message_to_text(msg)
    if t == "audio":
        m = await wa.download_media(msg["audio"]["id"])
        info = (await transcribe(*m) if m else None) or info
    await wa.send_text(phone, f"✅ Wakha, ghadi njawb +{client} — w 7fdt had lma3louma l ga3 lclients jayin 🧠")
    agent.add_team_note(info)
    note = (f"[Ma3louma men 3and l'équipe (lclient ma chafhach had lmessage): {info}]\n"
            f"Kemmel m3a lclient b had lma3louma, b tari9a tbi3iya (b7al nta li verifiti).")
    try:
        await agent.reply(client, note)
    except Exception as e:
        await wa.send_text(phone, f"⚠️ Error: {e!r}"[:500])


async def team_album_cmd(msg: dict, phone: str) -> bool:
    """L'équipe katsift text '#photo <lien post/site wla smiya>' → tsawer/videos li jayin men b3d kaytzadou l dak l'album."""
    if phone != OWNER or msg.get("type") != "text":
        return False
    body = msg["text"]["body"].strip()
    tag = next((x for x in TEAM_TAGS if body.lower().startswith(x)), None)
    if not tag:
        return False
    q = body[len(tag):].strip()
    prod = None
    for url in links.find_urls(q):
        prod = agent.product_from_url(url) or prod
    post_links = [u for u in links.find_urls(q) if "layoaccessoires" not in u]
    if prod:
        key, label = prod["id"], prod["name"]
    elif post_links:
        key, label = links.pub_key(post_links[0]), "post " + links.pub_key(post_links[0])
    elif q:
        key, label = "tag:" + agent.tag_key(q), q
    else:  # "#photo" bo7dha → mode auto: l'agent y3ref kol tswira bo7do (10 d9ay9)
        _LAST_TEAM.update(key="auto", label="auto", ts=time.time())
        await wa.send_text(phone, "🤖 Mode auto: sift tsawer/videos (bla ktaba) w ana n3ref kol wa7da ina modèle hiya (10 d9ay9).")
        return True
    _LAST_TEAM.update(key=key, label=label, ts=time.time(), acked=False)
    await wa.send_text(phone, f"📸 Wakha! Sift daba ga3 tsawer w videos dyal *{label}* (bla ktaba) — ghadi ytzadou kamlin l had l'album.")
    return True


async def auto_team_media(msg: dict, phone: str, t: str) -> bool:
    """L'équipe sift tswira/video bla caption → l'agent kay3ref ina modèle (b catalogue) w kayrtbha m3ah."""
    media = await wa.download_media(msg[t]["id"])
    if not media:
        await wa.send_text(phone, "⚠️ Ma tchargatch, 3awd siftha.")
        return True
    kind = "videos" if t == "video" else "images"
    if kind == "images":
        look = (media[0], media[1].split(";")[0])
    else:
        frames = await asyncio.to_thread(video_frames, media[0], 1)
        look = frames[0] if frames else None
    info = {"product_id": None, "desc": ""}
    if look:
        try:
            info = await agent.classify_media(look[0], look[1], kind)
        except Exception as e:
            print("classify error:", repr(e)[:150])
    key = info["product_id"] or "tag:" + (agent.tag_key(info["desc"]) or "divers")
    fname = agent.add_media(key, media[0], kind)
    agent.set_desc(key, fname, info["desc"])
    name = agent.PRODUCTS[info["product_id"]]["name"] if info["product_id"] else info["desc"] or "?"
    print(f"media équipe ({kind}) → {key} ({name})")
    clients = agent.pop_pending(key) if kind == "videos" and info["product_id"] else []
    url = f"https://{os.getenv('RAILWAY_PUBLIC_DOMAIN', '')}/media/{fname}"
    for c in clients:
        await wa.send_video(c, url, caption="Hahia lvideo ❤️ 3jbatek ?")
        db.add_message(c, "assistant", "[Video dyal lmodèle tsiftat] Hahia lvideo ❤️ 3jbatek ?")
    sent = f" — 📤 tsiftat l {len(clients)} client" if clients else ""
    ok = "✅" if info["product_id"] else "⚠️ (ma l9itouch f site, tsjel b had smiya)"
    await wa.send_text(phone, f"{ok} {'🎥' if kind == 'videos' else '📸'} {name}{sent}")
    return True


async def team_bot_cmd(msg: dict, phone: str) -> bool:
    """L'équipe (men numero perso) katsift: '#bot 06xxxxxxxx' → l'agent yrje3 ykhdem m3a dak lclient daba.
    '#bot' bo7dha → kayrje3 m3a ga3 lclients li kan fihom l'équipe."""
    if phone != OWNER or msg.get("type") != "text":
        return False
    body = msg["text"]["body"].strip()
    if body.lower().startswith("#reset"):  # #reset 06XXXXXXXX → nms7o lmo7adata dyal dak lclient (test)
        digits = re.sub(r"\D", "", body)
        if len(digits) < 9:
            await wa.send_text(phone, "⚠️ Kteb: #reset 06XXXXXXXX")
            return True
        targets = [p for p in db.all_clients() if p.endswith(digits[-9:])] or ["212" + digits[-9:]]
        for t in targets:
            n = db.reset_client(t)
            agent.forget_client(t)
        await wa.send_text(phone, f"🧹 Tms7at lmo7adata dyal +{targets[0]} ({n} messages). L'agent ghadi ybda m3ah men zero.")
        return True
    if not body.lower().startswith("#bot"):
        return False
    digits = re.sub(r"\D", "", body)
    paused = db.paused_clients()
    if digits:
        key = digits[-9:]  # 06xxxxxxxx / 2126xxxxxxxx / +212 6xx → akhir 9 ar9am
        targets = [p for p in paused if p.endswith(key)]
        if not targets and len(digits) >= 9:
            targets = [p for p in db.all_clients() if p.endswith(key)]
    else:
        targets = paused
    for t in targets:
        db.update_client(t, human_mode=0, human_until=0)
    if targets:
        await wa.send_text(phone, "🤖 L'agent rje3 ykhdem m3a: " + ", ".join("+" + t for t in targets))
    else:
        await wa.send_text(phone, "⚠️ Ma l9it 7ta client m7bous b had numero.\nKteb: #bot 06XXXXXXXX (wla #bot bo7dha l ga3 lclients)")
    return True


async def save_team_pub(msg: dict, phone: str) -> bool:
    """L'équipe katsift: '#pub <lien Instagram/Facebook> <lien site>' → l'agent y3ref dima had lpub."""
    if phone != OWNER or msg.get("type") != "text":
        return False
    body = msg["text"]["body"].strip()
    if not body.lower().startswith("#pub"):
        return False
    urls = links.find_urls(body)
    site = next((u for u in urls if "layoaccessoires" in u), None)
    pub = next((u for u in urls if "layoaccessoires" not in u), None)
    prod = agent.product_from_url(site) if site else None
    if not (pub and prod):
        await wa.send_text(phone, "⚠️ Sift b had chkel:\n#pub <lien Instagram/Facebook> <lien dyal lmontouj f site>")
        return True
    agent.add_pub(links.pub_key(pub), prod["id"])
    await wa.send_text(phone, f"✅ Pub tsjlat → {prod['name']} ({prod.get('price', '')} dh)\n"
                              f"Ay client ysift had lien, l'agent ghadi y3ref lmodèle w ttaman direct 💪")
    return True


@app.get("/media/{fname}")
async def media_file(fname: str):
    from fastapi.responses import FileResponse
    path = os.path.join(agent.VIDEO_DIR, os.path.basename(fname))
    if not os.path.exists(path):
        return Response(status_code=404)
    return FileResponse(path, media_type="image/jpeg" if fname.endswith(".jpg") else "video/mp4")


@app.get("/")
def health():
    return {"ok": True}


async def _catalog_loop():
    """Kayjbed lcatalogue men WooCommerce mnin kaybda serveur w kol sa3a."""
    import catalog_sync
    while True:
        if os.getenv("WC_URL") and os.getenv("WC_KEY"):
            try:
                cat = await asyncio.to_thread(catalog_sync.build)
                (agent.BASE_DIR / "catalog.json").write_text(
                    json.dumps(cat, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"catalogue: {len(cat['products'])} montoujat")
            except Exception as e:
                print("catalogue sync error:", repr(e))
        try:
            await ig.sync()
        except Exception as e:
            print("instagram sync error:", repr(e))
        await asyncio.sleep(3600)


FOLLOWUP_MINUTES = float(os.getenv("FOLLOWUP_MINUTES", "12"))


async def _followup_loop():
    """Kol d9i9a: clients li sktou ktar men FOLLOWUP_MINUTES → relance wa7da."""
    while True:
        await asyncio.sleep(60)
        try:
            for phone in db.followup_candidates(FOLLOWUP_MINUTES * 60):
                if AGENT_MODE != "live" and phone not in TEST_NUMBERS:
                    continue
                db.mark_followup(phone)
                await agent.follow_up(phone)
                print(f"relance → ...{phone[-4:]}")
        except Exception as e:
            print("followup error:", repr(e)[:200])


@app.on_event("startup")
async def _startup():
    asyncio.create_task(_catalog_loop())
    asyncio.create_task(_followup_loop())
    asyncio.create_task(stories.loop(lambda t: wa.notify_owner(OWNER, t)))
    db.reset_human_pauses()  # mnin kaybda serveur, l'agent kayrje3 ykhdem m3a ga3 lclients
    # Kanrbtou webhook dyal 360dialog automatiquement (Railway kay3ti RAILWAY_PUBLIC_DOMAIN)
    domain = os.getenv("RAILWAY_PUBLIC_DOMAIN")
    if domain and wa.TOKEN and wa.TOKEN != "A_REMPLIR" and wa.PROVIDER == "360dialog":
        try:
            res = await wa.set_360_webhook(f"https://{domain}/webhook/whatsapp?token={WEBHOOK_TOKEN}")
            print("360dialog webhook:", "OK" if "url" in str(res) else str(res)[:200].replace(WEBHOOK_TOKEN, "***"))
        except Exception as e:
            print("360dialog webhook error:", repr(e)[:200])


@app.post("/admin/setup-webhook")
async def setup_webhook(request: Request):
    """Kat9ad l'URL dyal webhook f 360dialog (dirha mra wa7da mor deploy)."""
    _check_admin(request)
    base = str(request.base_url).rstrip("/").replace("http://", "https://")
    return await wa.set_360_webhook(f"{base}/webhook/whatsapp?token={WEBHOOK_TOKEN}")


# ---------------------------------------------------------------- WhatsApp
@app.get("/webhook/whatsapp")
def verify(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and p.get("hub.verify_token") == VERIFY_TOKEN:
        return Response(content=p.get("hub.challenge", ""), media_type="text/plain")
    return Response(status_code=403)


def _valid_meta_signature(body: bytes, header: str | None) -> bool:
    if not APP_SECRET:
        return True
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


@app.post("/webhook/whatsapp")
async def incoming(request: Request, bg: BackgroundTasks):
    body = await request.body()
    if not _valid_meta_signature(body, request.headers.get("x-hub-signature-256")):
        return Response(status_code=401)
    if WEBHOOK_TOKEN and request.query_params.get("token") != WEBHOOK_TOKEN:
        return Response(status_code=401)
    data = json.loads(body)
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            # Mol lma7al jawb men tilifon (Coexistence) → l'agent kaysket m3a had lclient
            for echo in value.get("message_echoes", []):
                to = echo.get("to")
                ts = int(echo.get("timestamp") or 0)
                db.archive(to, "team", (echo.get("text") or {}).get("body") or f"[{echo.get('type')}]", ts)
                etxt = (echo.get("text") or {}).get("body") or ""
                recent_agent = [m["content"] for m in db.history(to, limit=6) if m["role"] == "assistant"] if to else []
                own = (etxt and any(etxt.strip() in r for r in recent_agent)) or \
                      (not etxt and time.time() - wa._last.get(to, 0) < 30)  # echo dyal message/tswira sifto l'agent rasso
                if to and time.time() - ts < 300 and not own:  # ghir les messages jdad dyal l'équipe
                    print(f"...{to[-4:]}: l'équipe jawbat men tilifon ({echo.get('type')}) → l'agent ysket {HUMAN_PAUSE_HOURS}h")
                    db.update_client(to, human_until=time.time() + HUMAN_PAUSE_HOURS * 3600)
                    body_txt = (echo.get("text") or {}).get("body") or f"[{echo.get('type')}]"
                    db.add_message(to, "assistant", f"[L'équipe jawbat men tilifon]: {body_txt}")
            for h in value.get("history", []):  # sync dyal l'historique (Coexistence) → archive
                for th in h.get("threads", []):
                    for m in th.get("messages", []):
                        frm = m.get("from")
                        role = "client" if frm and frm == th.get("id") else "team"
                        db.archive(th.get("id"), role, message_to_text(m), int(m.get("timestamp") or 0))
            for st in value.get("statuses", []):  # message ma wslch (nmra bla WhatsApp…) → n3elmo l'équipe
                if st.get("status") == "failed":
                    bg.add_task(_order_msg_failed, st)
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts", []) if c.get("wa_id")}
            if change.get("field", "messages") != "messages":
                continue  # history / contacts sync dyal Coexistence → ma nkhdmouch 3lih
            for msg in value.get("messages", []):
                if not msg.get("from") or not msg.get("id"):
                    continue
                if db.already_seen(msg["id"]):
                    continue
                bg.add_task(handle_message, msg, names.get(msg["from"]))
    return {"ok": True}  # Meta kaybghi jwab dghya


def video_frames(data: bytes, n: int = 3) -> list[tuple[bytes, str]]:
    """Kayjbed n tsawer men video (b ffmpeg) → [(jpeg bytes, 'image/jpeg')]."""
    import subprocess
    import tempfile
    try:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:
        print("ffmpeg ma kaynch:", e)
        return []
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "v.mp4")
        with open(src, "wb") as f:
            f.write(data)
        subprocess.run([ffmpeg, "-loglevel", "error", "-i", src, "-vf", "fps=1/2,scale=768:-2",
                        "-frames:v", str(n), os.path.join(d, "f%02d.jpg")], timeout=60)
        out = []
        for name in sorted(os.listdir(d)):
            if name.endswith(".jpg"):
                with open(os.path.join(d, name), "rb") as f:
                    out.append((f.read(), "image/jpeg"))
        return out[:n]


def message_to_text(msg: dict) -> str:
    t = msg.get("type")
    if t == "text":
        return msg["text"]["body"]
    if t == "button":
        return msg["button"].get("text", "")
    if t == "interactive":
        i = msg["interactive"]
        return (i.get("button_reply") or i.get("list_reply") or {}).get("title", "")
    if t == "image":
        return "[Tswira men lclient]" + (f" {msg['image'].get('caption')}" if msg["image"].get("caption") else "")
    if t == "audio":
        return "[Lclient sift vocal - ma t9derch tsme3o. Tleb mno ykteb b lktaba]"
    if t == "video":
        return "[Video men lclient]" + (f" {msg['video'].get('caption')}" if msg["video"].get("caption") else "")
    if t == "location":
        loc = msg["location"]
        return f"[Lclient sift location: {loc.get('name','')} {loc.get('address','')} ({loc.get('latitude')},{loc.get('longitude')})]"
    if t == "sticker":
        return "[sticker]"
    if t == "order":
        return "[COMMANDE men catalogue WhatsApp]"  # kaytbddel f handle_message (async)
    return f"[message type {t}]"


AGENT_MODE = os.getenv("AGENT_MODE", "test")  # "test" = ghir TEST_NUMBERS | "live" = ga3 lclients
TEST_NUMBERS = {n.strip() for n in os.getenv("TEST_NUMBERS", "").split(",") if n.strip()}
ORDERS_MODE = os.getenv("ORDERS_MODE", "live")  # message confirmation dyal commandes site: live l ga3 lclients (bo7do, bla l'agent)


async def site_order_action(phone: str, action: str, text: str) -> bool:
    """Boutton Confirmer / Annuler / Aide dyal message commande site. True = tkhdem."""
    if action == "confirm":
        o = db.confirm_last_site_order(phone)
        if o:
            oid = o.get("woo_id") or o["id"]
            await woo.set_status(o.get("woo_id"), os.getenv("WC_CONFIRMED_STATUS", "confirmee"),
                                 "✅ Confirmée par le client sur WhatsApp (agent Layo)")
            await wa.send_text(phone, "Merci pour votre commande et bienvenue encore une fois chez Layo ❤️\n"
                                      "Twaslk f 24-48h incha1alh 🚚")
            db.add_message(phone, "user", text)
            db.add_message(phone, "assistant", f"[Commande #{oid} t2keddat] Merci… Twaslk f 24-48h")
            return True
    if action == "cancel":
        o = db.cancel_last_site_order(phone)
        if o:
            oid = o.get("woo_id") or o["id"]
            await woo.set_status(o.get("woo_id"), "cancelled", "❌ Annulée par le client sur WhatsApp (agent Layo)")
            await wa.send_text(phone, "Safi, la commande t-annulat 🙏\nIla bghiti chi modèle akhor ana hna ❤️")
            db.add_message(phone, "user", text)
            db.add_message(phone, "assistant", f"[Commande #{oid} t-annulat]")
            if OWNER:
                await wa.notify_owner(OWNER, f"❌ Commande site #{oid} annulée par +{phone}")
            return True
    if action == "help" and AGENT_MODE != "live" and phone not in TEST_NUMBERS and OWNER:
        await wa.notify_owner(OWNER, f"💬 Client +{phone} clicka 'Aide' f message dyal commande site — jawbo men tilifon.")
        return True
    return False


async def handle_message(msg: dict, profile_name: str | None):
    phone = msg["from"]
    if time.time() - int(msg.get("timestamp") or time.time()) > (7200 if phone == OWNER else 600):
        return  # message 9dim (sync dyal l'archive) — l'équipe: 2h (albums kbar kaytle3o b chwiya)
    if phone != OWNER:
        db.archive(phone, "client", message_to_text(msg), int(msg.get("timestamp") or 0), profile_name or "")
    if AGENT_MODE != "live" and phone not in TEST_NUMBERS and phone != OWNER:
        # l'agent mazal f test → ghir bouttonat dyal commande site (Confirmer/Annuler) kaytkhdmo
        act = order_action(msg, message_to_text(msg)) if ORDERS_MODE == "live" else None
        if act and await site_order_action(phone, act, message_to_text(msg)):
            return
        print(f"mode test: ma jawbtch ...{phone[-4:]} (test numbers: {[n[-4:] for n in TEST_NUMBERS]})")
        return  # mode test: l'agent ma kayjawebch lclients l7a9i9iyin (l'équipe katjawb men tilifon)
    print(f"msg men ...{phone[-4:]} type={msg.get('type')}")
    if msg.get("type") == "unsupported":
        return  # "album" dyal WhatsApp kayji b7al message unsupported + tsawer bo7dhom → nkhdmo ghir b tsawer
    if await team_story(msg, phone) or await save_team_media(msg, phone) or await save_team_pub(msg, phone) or await team_album_cmd(msg, phone) or await team_bot_cmd(msg, phone):
        return
    if phone == OWNER:  # numero dyal l'équipe → 3omro ma ytjawb b7al client
        await team_reply(msg, phone)
        return
    client = db.get_client(phone)
    if profile_name and not client.get("name"):
        db.update_client(phone, name=profile_name)

    # Client jay men pub Click-to-WhatsApp?
    ref = msg.get("referral")
    extra_images: list = []
    if ref:
        pid = agent.find_product_from_ad(ref)
        info = f"{ref.get('headline','')} | {ref.get('body','')[:150]} | ad_id={ref.get('source_id','')}"
        db.update_client(phone, ad_info=info, **({"product_id": pid} if pid else {}))
        ad_img = ref.get("image_url") or ref.get("thumbnail_url")
        if ad_img:  # tswira dyal l'pub li clicka 3liha lclient
            got = await links.fetch_image(ad_img)
            if got:
                extra_images.append(got)
        src = ref.get("source_url") or ""
        if src:
            alb = links.pub_key(src)
            if alb in agent.media_lib():
                db.update_client(phone, ad_info=info + f" | album={alb}")
                agent.set_client_album(phone, alb)
            igp = await ig.post(src)
            if igp:
                agent.remember_post(phone, igp.get("urls", []))

    text = message_to_text(msg)
    agent.REPLY_CTX.pop(phone, None)
    if msg.get("type") in ("image", "video"):
        agent.remember_client_media(msg["id"], msg["type"], msg[msg["type"]]["id"])
    ctx_id = (msg.get("context") or {}).get("id")
    cm = agent.client_media(ctx_id)
    if cm:  # lclient dar reply 3la tswira li sift HOWA 9bel
        got = await wa.download_media(cm["media_id"])
        if got:
            if cm["type"] == "image":
                extra_images.append((got[0], got[1].split(";")[0]))
            else:
                extra_images.extend(await asyncio.to_thread(video_frames, got[0], 2))
            text += "\n[Lclient dar REPLY 3la tswira/video li sift howa 9bel (hiya li lteht) — kayhder 3la HAD lmodèle.]"
    rs = agent.sent_media(ctx_id)
    if rs:  # lclient dar reply 3la tswira li sift l'agent
        agent.REPLY_CTX[phone] = rs
        got = await links.fetch_image(rs["url"])
        if got:
            extra_images.append(got)
        text += ("\n[Lclient dar REPLY 3la wa7da men tsawer li sifti (hiya tswira li lteht). Hiya lmodèle li kayhder 3lih. "
                 "Ila bgha video → send_video_for_photo. Ila bgha taman → M2. MA TSOWLOUCH ina wa7da / ina numéro.]")
    rp = (msg.get("context") or {}).get("referred_product")
    if rp:  # lclient kaysowl 3la produit men catalogue WhatsApp (catalogue mfssoul 3la site)
        cp = await wa_catalog.product(rp.get("catalog_id"), rp.get("product_retailer_id"))
        if cp:
            text += (f"\n[Lclient kaysowl 3la had lmontouj men CATALOGUE WHATSAPP: {wa_catalog.line(cp)}. "
                     f"Jawb b taman dyal catalogue WhatsApp (machi site) — M2 --- M5.]")
            img = await wa_catalog.image(cp)
            if img:
                extra_images.append(img)
        else:
            text += ("\n[Lclient sift produit men catalogue WhatsApp walakin ma 9dertch n9rah. "
                     "Ma tgoulch 'ma 3reftch'. Dir handoff_to_human (catalogue) w goul: 'Marhba bik ❤️ daba nsiftlek ttaman 😊']")
    if msg.get("type") == "order":
        o = msg["order"]
        lines = []
        for it in o.get("product_items", []):
            cp = await wa_catalog.product(o.get("catalog_id"), it.get("product_retailer_id"))
            name = cp.get("name") if cp else f"retailer_id={it.get('product_retailer_id')}"
            lines.append(f"{it.get('quantity', 1)}x {name} — {it.get('item_price')} {it.get('currency', '')}")
        print("commande catalogue WhatsApp:", lines)
        text = ("[Lclient sift COMMANDE (panier) men catalogue WhatsApp: " + " | ".join(lines) +
                (f" | message: {o.get('text')}" if o.get("text") else "") +
                ". Lmodèle w taman ma3roufin → jawb GHIR b M5 (Pour confirmer : khli lya numero + adresse de livraison 🙏). "
                "F save_order kteb smiya dyal lmontouj w taman dyal catalogue WhatsApp f notes.]")
    if msg.get("type") == "audio":
        media = await wa.download_media(msg["audio"]["id"])
        heard = await transcribe(*media) if media else None
        print(f"vocal: {'tfhem' if heard else 'ma tfhemch'} (media={'oui' if media else 'non'})")
        text = f"[Vocal]: {heard}" if heard else "[Vocal ma tfhemch]"

    # Liens (Instagram, Facebook, site) → tswira + titre bach y3ref lmodèle
    for url in links.find_urls(text):
        prod = agent.product_from_url(url)
        if prod:
            text += f"\n[Lien dyal site = had lmontouj: {agent.product_line(prod)}]"
            db.update_client(phone, product_id=prod["id"])
            continue
        pid = agent.pubs().get(links.pub_key(url))
        if pid and pid in agent.PRODUCTS:  # pub/post li l'équipe rbtatha b lmodèle (#pub)
            prod = agent.PRODUCTS[pid]
            text += f"\n[Lien dyal pub/post dyalna = had lmontouj: {agent.product_line(prod)}]"
            db.update_client(phone, product_id=pid)
            continue
        alb = links.pub_key(url)
        if alb in agent.media_lib():
            agent.set_client_album(phone, alb)
            n = agent.media_count(alb)
            text += (f"\n[Had lpost/pub 3ndo album dyal l'équipe ({n['images']} tsawer, {n['videos']} videos): "
                     f"ila bgha ychouf lalwan/tsawer → send_album('{alb}')]")
        igp = await ig.post(url)  # post Instagram dyalna → API officielle (kol tsawer dyal carrousel)
        if igp and igp["images"]:
            extra_images.extend(igp["images"])
            agent.remember_post(phone, igp.get("urls", []))
            text += (f"\n[Post Instagram dyalna ({igp['type']}, {igp['n']} élément(s)) — caption: {igp['caption']!r} — "
                     f"{len(igp['images'])} tswira lteht. 9aren kol tswira m3a catalogue (search_products + "
                     f"view_product_images). Ila fih bzaf dyal lmodèles/alwan w lclient ma 7eddedch → "
                     f"'Ina couleur 3jbatek ? 😊' (wla sift tsawer dyal lalwan b send_product_media).]")
            continue
        pv = await links.preview(url)
        bits = [b for b in (pv["title"], pv["description"]) if b]
        if pv["image"]:
            extra_images.append(pv["image"])
        if bits or pv["image"]:
            text += "\n[Lien (pub/post dyalna): " + (" | ".join(bits) or "-") + \
                    (" — tswira dyalo lteht. 9arenha m3a catalogue b search_products + view_product_images]"
                     if pv["image"] else " — l9a lmodèle b search_products (taman/catégorie li f texte)]")
        else:
            text += ("\n[Système: lclient sift lien dyal pub/post walakin ma tchargach. 3OMREK MA TGOUL "
                     "'ma9dertch nchouf lien' wla 'sift capture'. Dir handoff_to_human (reason: lien ma tchargach) "
                     "w goul ghir: 'Marhba bik ❤️ daba nsiftlek ttaman 😊']")

    # Bouttonat dyal message commande site: Confirmer / Annuler / Aide
    action = order_action(msg, text)
    if action in ("confirm", "cancel") and await site_order_action(phone, action, text):
        return
    if action == "help":
        text += "\n[Système: lclient clicka 3la 'Aide' f message dyal commande site — sowlo b drafa chno bgha " \
                "ybeddel (modèle, couleur, adresse…) w 3awno. Ila 7tajiti, handoff_to_human.]"

    # Mol lma7al khda lmo7adata → l'agent kaysket (ghir kaysjjel)
    if db.is_human_mode(phone):
        print(f"...{phone[-4:]}: l'agent m7bous m3a had lclient (l'équipe jawbat men tilifon) — #bot bach yrje3")
        db.add_message(phone, "user", text)
        return

    db.update_client(phone, followup_done=0)
    pending[phone].append(text)
    if msg.get("type") == "image":
        pending_images[phone].append(("image", msg["image"]["id"]))
    if msg.get("type") == "video":
        pending_images[phone].append(("video", msg["video"]["id"]))
    for img in extra_images:
        pending_images[phone].append(("bytes", img))
    await asyncio.sleep(DEBOUNCE_SECONDS)
    async with locks[phone]:
        if not pending[phone]:
            return
        batch = "\n".join(pending.pop(phone))
        media_ids = pending_images.pop(phone, [])
        try:
            await wa.mark_read(msg["id"])
            images = []
            for kind, mid in media_ids[:4]:
                if kind == "bytes":
                    images.append(mid)
                    continue
                m = await wa.download_media(mid)
                if not m:
                    print(f"...{phone[-4:]}: ma 9dertch njbed {kind}")
                    batch += f"\n[Système: {kind} dyal lclient ma tchargach — tleb mno y3awd ysiftha]"
                    continue
                if kind == "image":
                    images.append(m)
                else:  # video → 3 tsawer men lvideo bach Claude ychouf lmodèle
                    images += await asyncio.to_thread(video_frames, m[0])
            if any(k == "video" for k, _ in media_ids):
                batch += "\n(Tsawer li lteht tjebdo men lvideo li sift lclient.)"
            t0 = time.time()
            await agent.reply(phone, batch, images=images)
            print(f"...{phone[-4:]}: jawb f {time.time() - t0:.1f}s")
        except Exception as e:  # ma nkhelliwch lclient bla jwab bla ma n3erfo
            print("agent error:", repr(e))
            if OWNER:
                await wa.notify_owner(OWNER, f"⚠️ Error m3a client {phone}: {e!r}"[:900])


# ------------------------------------------------- Page dyal commandes mconfirmyin
def _key_ok(key: str) -> bool:
    k = os.getenv("ADMIN_KEY", "")
    return bool(k) and hmac.compare_digest(key or "", k)


@app.get("/commandes")
async def commandes_page(key: str = ""):
    from fastapi.responses import HTMLResponse
    import html as h
    if not _key_ok(key):
        return Response(status_code=401)
    rows = []
    for o in db.list_orders("whatsapp"):
        d = o["data"]
        items = ", ".join(f"{i.get('quantity', 1)}x {agent.PRODUCTS.get(i.get('product_id'), {}).get('name', i.get('product_id'))}"
                          f"{' (' + i['option'] + ')' if i.get('option') else ''}" for i in d.get("items", []))
        new = o["status"] == "confirmee"
        btn = (f'<form method="post" action="/commandes/{o["id"]}/done?key={h.escape(key)}">'
               f'<button>✅ Dkhlat Ameex</button></form>') if new else "✔️ Ameex"
        rows.append((new, time.strftime("%d/%m %H:%M", time.localtime(o["ts"])), f"WA-{o['id']}",
                     d.get("full_name", ""), d.get("phone", ""), d.get("city", ""), d.get("address", ""),
                     items, d.get("total", ""), f"+{o['phone']}", btn))
    for w in await woo.list_orders("confirmee"):
        s = w.get("shipping") or {}
        bi = w.get("billing") or {}
        items = ", ".join(f"{i['quantity']}x {i['name']}" for i in w.get("line_items", []))
        rows.append((True, w.get("date_created", "")[5:16].replace("T", " "), f"Site #{w['id']}",
                     f"{bi.get('first_name', '')} {bi.get('last_name', '')}", bi.get("phone", ""),
                     s.get("city") or bi.get("city", ""), s.get("address_1") or bi.get("address_1", ""),
                     items, w.get("total", ""), "", "→ Terminée f site mor Ameex"))
    trs = "".join(
        f'<tr class="{"new" if r[0] else "old"}">' + "".join(
            f"<td>{c if i == 9 else h.escape(str(c))}</td>" for i, c in enumerate(r[1:])) + "</tr>"
        for r in sorted(rows, key=lambda r: not r[0]))
    n = sum(1 for r in rows if r[0])
    return HTMLResponse(f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Commandes Layo</title>
<style>body{{font-family:-apple-system,sans-serif;margin:12px;background:#f6f6f6}}h1{{font-size:20px}}
table{{border-collapse:collapse;width:100%;background:#fff;font-size:13px}}td,th{{border:1px solid #ddd;padding:6px;text-align:left}}
th{{background:#111;color:#fff}}tr.new{{background:#eaf3ff}}tr.old{{color:#888}}button{{background:#2271b1;color:#fff;border:0;
padding:6px 10px;border-radius:6px}}</style></head><body>
<h1>🆕 Nouvelles commandes confirmées : {n}</h1>
<table><tr><th>Date</th><th>Réf</th><th>Nom</th><th>Tél</th><th>Ville</th><th>Adresse</th><th>Produits</th>
<th>Total</th><th>WhatsApp</th><th>Ameex</th></tr>{trs}</table></body></html>""")


@app.get("/admin/archive")
async def archive_export(key: str = "", since: float = 0):
    """Export dyal lmo7adatat (JSON) — bach Claude y9rahom w y7assan l'agent."""
    if not _key_ok(key):
        return Response(status_code=401)
    return {"stats": db.archive_stats(), "messages": db.archive_dump(since)}


@app.post("/commandes/{oid}/done")
async def commande_done(oid: int, key: str = ""):
    from fastapi.responses import RedirectResponse
    if not _key_ok(key):
        return Response(status_code=401)
    db.set_order_status(oid, "ameex")
    return RedirectResponse(f"/commandes?key={key}", status_code=303)


# ------------------------------------------------- Admin (mol lma7al kayt7akkem)
@app.post("/admin/human/{phone}")
def take_over(phone: str, request: Request):
    _check_admin(request)
    db.update_client(phone, human_mode=1)
    return {"phone": phone, "human_mode": 1}


@app.post("/admin/bot/{phone}")
def give_back(phone: str, request: Request):
    _check_admin(request)
    db.update_client(phone, human_mode=0, human_until=0)
    return {"phone": phone, "human_mode": 0}


def _check_admin(request: Request):
    from fastapi import HTTPException
    key = os.getenv("ADMIN_KEY", "")
    if not key or request.headers.get("x-admin-key") != key:
        raise HTTPException(status_code=401)


# ---------------------------------------------------------------- WooCommerce
def _valid_wc_signature(body: bytes, header: str | None) -> bool:
    if not WC_SECRET:
        return True
    if not header:
        return False
    expected = base64.b64encode(hmac.new(WC_SECRET.encode(), body, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(expected, header)


@app.post("/webhook/woocommerce")
async def woo_order(request: Request, bg: BackgroundTasks):
    body = await request.body()
    # WooCommerce kaysift "ping" mnin kat7et webhook jdid
    if not body or body.startswith(b"webhook_id"):
        return {"ok": True}
    if not _valid_wc_signature(body, request.headers.get("x-wc-webhook-signature")):
        return Response(status_code=401)
    order = json.loads(body)
    bg.add_task(handle_woo_order, order)
    return {"ok": True}


ORDER_BUTTONS = [("confirm", "✅ Confirmer | تأكيد"), ("cancel", "❌ Annuler | إلغاء"), ("help", "💬 Aide | مساعدة")]


def order_message(name: str, items: list[str], total: str) -> str:
    lines = "\n".join(f"• {i}" for i in items) or "•"
    return (f"*Bonjour {name}* 👋\n\n"
            f"Merci pour votre commande chez *Layo Accessoires* 🛍️✨\n"
            f"Nous l'avons bien reçue ✅\n\n"
            f"━━━━━━━━━━━━━━\n"
            f"📦 *Votre commande :*\n{lines}\n\n"
            f"💰 *Total :* {total}\n"
            f"━━━━━━━━━━━━━━\n\n"
            f"🚚 Livraison *gratuite* partout au Maroc\n"
            f"⏱️ Délai : 24h - 48h\n"
            f"💵 Paiement à la livraison\n\n"
            f"👇 *Merci de confirmer votre commande :*")


def order_action(msg: dict, text: str) -> str | None:
    """Wach lclient clicka 3la boutton dyal commande? → confirm / cancel / help."""
    if msg.get("type") == "interactive":
        rid = (msg["interactive"].get("button_reply") or {}).get("id")
        if rid in ("confirm", "cancel", "help"):
            return rid
    # GHIR bouttonat (machi ktaba 7orra: "ma bghitch nconfirmi" ma khassahach tconfirmi commande)
    if msg.get("type") not in ("button", "interactive"):
        return None
    t = text.strip().lower()
    print(f"boutton commande: {t!r}")
    if "aide" in t or "مساعدة" in t or "modifier" in t or "help" in t:
        return "help"  # 9bel confirm: "Aide pour confirmer" = aide
    if "annul" in t or "إلغاء" in t:
        return "cancel"
    if "confirm" in t or "تأكيد" in t or "أؤكد" in t:
        return "confirm"
    return None


ORDER_MSG_FILE = os.path.join(os.path.dirname(os.getenv("DB_PATH", "/data/data.db")) or ".", "order_msgs.json")


def _remember_order_msg(res: dict, oid, name: str, tel: str) -> None:
    """wamid dyal message commande → bach ila Meta gal 'failed' (nmra ma fihach WhatsApp) n3elmo l'équipe."""
    try:
        wamid = (res.get("messages") or [{}])[0].get("id")
        if not wamid:
            return
        try:
            d = json.load(open(ORDER_MSG_FILE))
        except Exception:
            d = {}
        d = {k: v for k, v in d.items() if time.time() - v.get("ts", 0) < 3 * 86400}
        d[wamid] = {"oid": oid, "name": name, "tel": tel, "ts": time.time()}
        json.dump(d, open(ORDER_MSG_FILE, "w"))
    except Exception as e:
        print("order msg map error:", e)


async def _order_msg_failed(st: dict) -> None:
    try:
        d = json.load(open(ORDER_MSG_FILE))
    except Exception:
        return
    o = d.pop(st.get("id"), None)
    if not o:
        return
    json.dump(d, open(ORDER_MSG_FILE, "w"))
    err = (st.get("errors") or [{}])[0]
    why = "had nmra ma fihach WhatsApp" if err.get("code") in (131026, 131000) else (err.get("title") or "")
    print(f"commande #{o['oid']}: message failed ({err.get('code')})")
    if OWNER:
        await wa.notify_owner(OWNER, f"⚠️ Commande site #{o['oid']} ({o['name']}): message dyal confirmation MA WSLCH "
                                     f"l {o['tel']} — {why}. 3ayet lih b tilifon 📞")


async def handle_woo_order(order: dict):
    billing = order.get("billing", {})
    phone = wa.normalize_phone(billing.get("phone", ""))
    if not phone:
        print("Commande sans téléphone:", order.get("id"))
        return
    print(f"commande site #{order.get('id')} wslat (tel ...{phone[-4:]})")
    if ORDERS_MODE != "live" and phone not in TEST_NUMBERS:
        print("  → ORDERS_MODE=test: had nmra machi f TEST_NUMBERS, ma tsift walo")
        return
    name = (billing.get("first_name", "") + " " + billing.get("last_name", "")).strip() or "client"
    item_list = [f"{i.get('quantity', 1)}x {i.get('name', '')}" for i in order.get("line_items", [])]
    items = ", ".join(item_list)
    total = f"{order.get('total', '')} {order.get('currency', 'MAD')}".replace("MAD", "dh")

    # TODO: n3ewdo l'ordre dyal params 3la 7sab template li ghadi ndiro
    params = [name, items, total]
    res = await wa.send_template(phone, ORDER_TEMPLATE, ORDER_TEMPLATE_LANG, params)
    if "error" in res:  # template mazal ma t9blch → ila kayna window ma7loula nsifto text 3adi
        print("template error, kanjarbo text:", str(res)[:200])
        res = await wa.send_buttons(phone, order_message(name, item_list, total), ORDER_BUTTONS,
                                    footer="Layo Accessoires - layoaccessoires.ma")
    raw_tel = billing.get("phone", "")
    if "error" in res:
        if OWNER:
            await wa.notify_owner(OWNER, f"⚠️ Commande site #{order.get('id')} ({name}): message dyal confirmation MA TSIFTCH "
                                         f"l {raw_tel} → 3ayet lih. ({str(res.get('error'))[:150]})")
    else:
        _remember_order_msg(res, order.get("id"), name, raw_tel)
    print(f"commande site #{order.get('id')} → message tsift l ...{phone[-4:]}")

    db.save_order(phone, "site", {
        "woo_id": order.get("id"), "name": name, "items": items, "total": total,
        "city": billing.get("city", ""), "address": billing.get("address_1", ""),
    }, status="en_attente_confirmation")
    db.update_client(phone, name=name)
    # L'agent y3ref l'context ila jawb lclient
    db.add_message(phone, "assistant",
                   f"[Template tsift: chokran 3la commande #{order.get('id')} - {items} - {total} - "
                   f"{billing.get('city','')}, {billing.get('address_1','')}. Khass lclient y2ked.]")


# ------------------------------------------------- Page dyal stories (tartib / mse7)
@app.get("/stories")
async def stories_page(key: str = ""):
    from fastapi.responses import HTMLResponse
    import html as h
    if not _key_ok(key):
        return Response(status_code=401)
    tm = stories.today_map()
    items = []
    for i, x in enumerate([x for x in stories.queue() if x.get("file")], 1):
        f = h.escape(x["file"])
        media = (f'<video src="/media/{f}#t=0.5" preload="metadata" muted playsinline></video><span class="v">▶</span>'
                 if x["kind"] == "videos" else f'<img src="/media/{f}" loading="lazy">')
        lab, done = tm.get(x["file"], ("", False))
        items.append(f'<li data-f="{f}"><span class="n">{i}</span>{media}'
                     f'<span class="w">{"✅ " if done else ""}{h.escape(lab) or "—"}</span>'
                     f'<button class="x" onclick="del(this)">✕</button></li>')
    return HTMLResponse(f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Stories Layo</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Sortable/1.15.2/Sortable.min.js"></script>
<style>
body{{font-family:-apple-system,system-ui,sans-serif;margin:0;background:#111;color:#eee}}
header{{position:sticky;top:0;background:#111;padding:12px;z-index:5;border-bottom:1px solid #333}}
h1{{font-size:18px;margin:0 0 4px}} p{{margin:0;font-size:13px;color:#aaa}}
ul{{list-style:none;padding:8px;margin:0;display:grid;grid-template-columns:repeat(3,1fr);gap:8px}}
li{{position:relative;aspect-ratio:9/16;border-radius:10px;overflow:hidden;background:#222;touch-action:none}}
li img,li video{{width:100%;height:100%;object-fit:cover;pointer-events:none}}
.n{{position:absolute;top:4px;left:4px;background:#000c;border-radius:8px;padding:1px 7px;font-weight:700}}
.v{{position:absolute;top:4px;right:34px;background:#000c;border-radius:8px;padding:1px 6px}}
.w{{position:absolute;bottom:0;left:0;right:0;background:#000b;font-size:11px;padding:3px;text-align:center}}
.x{{position:absolute;top:2px;right:2px;border:0;background:#c33;color:#fff;border-radius:50%;width:26px;height:26px}}
.ghost{{opacity:.3}}
#save{{position:fixed;bottom:16px;left:16px;right:16px;padding:14px;border:0;border-radius:12px;background:#25d366;
color:#000;font-size:17px;font-weight:700;display:none}}
</style></head><body>
<header><h1>📸 Stories: {len(items)}/{stories.MAX}</h1>
<p>Plan: {h.escape(stories.plan_text())}</p>
<p>Jerr w 7tt bach tbeddel tartib · ✕ bach tmse7 · tartib jdid kaybda men ghedda</p></header>
<ul id="l">{''.join(items)}</ul>
<button id="save" onclick="save()">💾 Sauvegarder</button>
<script>
const l=document.getElementById('l'),sb=document.getElementById('save');
function nums(){{[...l.children].forEach((e,i)=>e.querySelector('.n').textContent=i+1);sb.style.display='block'}}
new Sortable(l,{{animation:150,delay:150,delayOnTouchOnly:true,ghostClass:'ghost',onEnd:nums}});
function del(b){{if(confirm('Tmse7 had story?')){{b.parentElement.remove();nums()}}}}
async function save(){{
 sb.textContent='...';
 const files=[...l.children].map(e=>e.dataset.f);
 const r=await fetch('/stories/order?key={h.escape(key)}',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(files)}});
 sb.textContent=r.ok?'✅ Tsjjel':'⚠️ Error';setTimeout(()=>{{sb.style.display='none';sb.textContent='💾 Sauvegarder'}},1500)}}
</script></body></html>""")


@app.post("/stories/order")
async def stories_order(request: Request, key: str = ""):
    if not _key_ok(key):
        return Response(status_code=401)
    files = await request.json()
    return {"ok": True, "n": stories.set_order([str(f) for f in files])}
