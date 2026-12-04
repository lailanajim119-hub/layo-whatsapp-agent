"""Kanjem3o bzaf dyal tsawer f tswira wa7da (grille) — bach lclient ychouf lmodèles m3a ba3d f message wa7ed."""
import io
import os
import time

from PIL import Image, ImageDraw, ImageFont

TILE = 600
GAP = 8


def _font(size: int):
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _square(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data)).convert("RGB")
    w, h = im.size
    s = min(w, h)
    im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
    return im.resize((TILE, TILE), Image.LANCZOS)


def make(images: list[bytes], numbers: bool = True) -> bytes:
    tiles = []
    for d in images[:4]:
        try:
            tiles.append(_square(d))
        except Exception as e:
            print("collage: tswira ma t9rach", repr(e)[:80])
    if not tiles:
        raise ValueError("no images")
    n = len(tiles)
    cols = 1 if n == 1 else 2
    rows = 1 if n <= 2 else 2
    W, H = cols * TILE + (cols + 1) * GAP, rows * TILE + (rows + 1) * GAP
    canvas = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(canvas)
    font = _font(44)
    for i, t in enumerate(tiles):
        x = GAP + (i % cols) * (TILE + GAP)
        y = GAP + (i // cols) * (TILE + GAP)
        canvas.paste(t, (x, y))
        if numbers and n > 1:
            r = 38
            cx, cy = x + 20 + r, y + 20 + r
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(0, 0, 0))
            draw.text((cx, cy), str(i + 1), fill="white", font=font, anchor="mm")
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=88)
    return out.getvalue()


def save(data: bytes, folder: str) -> str:
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder):  # nmes7o collages 9dam (>1 nhar)
        p = os.path.join(folder, f)
        if f.startswith("c_") and time.time() - os.path.getmtime(p) > 86400:
            os.remove(p)
    name = f"c_{int(time.time() * 1000)}.jpg"
    open(os.path.join(folder, name), "wb").write(data)
    return name
