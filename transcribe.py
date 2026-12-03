"""Vocal → ktaba (bach l'agent yfhem les vocaux dyal lclients).

Kaysta3mel OpenAI transcription (kayfhem l3arbiya / drija mzyan nisbiyan).
.env:  OPENAI_API_KEY=sk-...    TRANSCRIBE_MODEL=gpt-4o-transcribe
Ila ma kaynch OPENAI_API_KEY, kayrje3 None w l'agent kaytleb men lclient ykteb.
"""
import os

import httpx

PROMPT = ("Message vocal WhatsApp b drija mghribiya, mkhallat m3a lfrançais, "
          "3la montres (Layo Accessoires): taman, livraison, couleur, modèle, commande, adresse.")


async def transcribe(audio: bytes, mime: str = "audio/ogg") -> str | None:
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        return None
    ext = "ogg" if "ogg" in mime else mime.split("/")[-1].split(";")[0]
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            data={"model": os.getenv("TRANSCRIBE_MODEL", "gpt-4o-transcribe"), "prompt": PROMPT},
            files={"file": (f"vocal.{ext}", audio, mime.split(";")[0])},
        )
    if r.status_code >= 400:
        print("transcription error:", r.status_code, r.text[:300])
        return None
    text = (r.json().get("text") or "").strip()
    return text or None
