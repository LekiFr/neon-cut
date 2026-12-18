"""YouTube thumbnail, 1280×720 (YouTube's size, < 2 MB): the best moment's game picture made punchier, the streamer
cut out of the webcam (expressive face, white outline, shadow) and 2–4 big words. Three variants to choose from."""
import os
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from . import media
from .config import MODELS_DIR

TW, TH = 1280, 720
FONTS = ["C:/Windows/Fonts/impact.ttf", "C:/Windows/Fonts/ariblk.ttf", "C:/Windows/Fonts/arialbd.ttf"]


def _frame(path, t, w=1920):
    p = subprocess.run([media.ffmpeg_exe(), "-v", "error", "-ss", f"{max(0, t):.2f}", "-i", path, "-frames:v", "1",
                        "-vf", f"scale={w}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                       capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
    from io import BytesIO
    return Image.open(BytesIO(p.stdout)).convert("RGB") if p.stdout else None


def _crop(im, box):
    w, h = im.size
    return im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))


def _face(im):
    """(face size share, sharpness) – the biggest, sharpest face wins."""
    import cv2
    from .layout import FACE_MODEL
    a = cv2.cvtColor(np.array(im.resize((640, int(640 * im.height / im.width)))), cv2.COLOR_RGB2BGR)
    det = cv2.FaceDetectorYN.create(str(FACE_MODEL), "", (a.shape[1], a.shape[0]), 0.6)
    _, f = det.detect(a)
    if f is None:
        return 0.0, 0.0
    x, y, w, h = [int(v) for v in max(f, key=lambda r: r[2])[:4]]
    roi = cv2.cvtColor(a[max(0, y):y + h, max(0, x):x + w], cv2.COLOR_BGR2GRAY)
    return w / a.shape[1], float(cv2.Laplacian(roi, cv2.CV_64F).var()) if roi.size else 0.0


def _cutout(cam):
    """The streamer without the room behind, brightened (webcams are dark), with a white outline + shadow."""
    os.environ.setdefault("U2NET_HOME", str(MODELS_DIR / "rembg"))
    from rembg import new_session, remove
    global _sess
    if "_sess" not in globals():
        _sess = new_session("u2net_human_seg")
    cut = remove(cam, session=_sess)
    box = cut.getbbox()
    if not box:
        return None
    cut = cut.crop(box)
    if cut.width > cut.height * 0.85:                 # head and shoulders: crop the width around the head
        al = np.asarray(cut.getchannel("A")) > 128
        top = al[: max(1, cut.height // 3)]
        cx = int(np.mean(np.nonzero(top)[1])) if top.any() else cut.width // 2
        half = int(cut.height * 0.85 / 2)
        x0 = max(0, min(cut.width - 2 * half, cx - half))
        cut = cut.crop((x0, 0, x0 + 2 * half, cut.height))
    rgb, alpha = cut.convert("RGB"), cut.getchannel("A")
    a = np.asarray(rgb).astype(np.float32) / 255
    m = np.asarray(alpha) > 128
    if m.sum() > 500:
        # webcams are dark and coloured by RGB lights: stretch each channel on the person only (white balance),
        # then a gamma lift to a normal brightness – no clipped, yellow face
        for c in range(3):
            lo, hi = np.percentile(a[..., c][m], [1, 99.5])
            a[..., c] = np.clip((a[..., c] - lo) / max(0.05, hi - lo), 0, 1)
        med = float(np.median(a[m].mean(1)))
        a = a ** float(np.clip(np.log(0.45) / np.log(max(0.05, med)), 0.4, 1.0))
    rgb = Image.fromarray((a * 255).astype(np.uint8))
    rgb = ImageEnhance.Contrast(ImageEnhance.Color(rgb).enhance(1.1)).enhance(1.08)
    person = rgb.convert("RGBA")
    person.putalpha(alpha)
    k = 14
    big = Image.new("RGBA", (person.width + 2 * k, person.height + 2 * k), (0, 0, 0, 0))
    edge = alpha.filter(ImageFilter.MaxFilter(2 * (k // 2) + 1)).filter(ImageFilter.MaxFilter(2 * (k // 2) + 1))
    white = Image.new("RGBA", person.size, (255, 255, 255, 255))
    white.putalpha(edge)
    big.alpha_composite(white, (k, k))
    big.alpha_composite(person, (k, k))
    return big


def _font(size):
    for f in FONTS:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def _text(img, words, right_free, side="left"):
    """2–4 words, max two lines, as big as fits the free side; yellow + white, thick black outline, slight tilt."""
    words = words.upper().split()
    lines = [" ".join(words[: (len(words) + 1) // 2]), " ".join(words[(len(words) + 1) // 2:])] if len(words) > 2 else [" ".join(words)]
    lines = [l for l in lines if l]
    room = int(TW * (0.52 if right_free and side != "top" else 0.92))
    size = 170
    while size > 60:
        f = _font(size)
        if max(f.getbbox(l)[2] for l in lines) <= room - 40 and size * 1.05 * len(lines) <= TH * 0.62:
            break
        size -= 6
    layer = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    y = int(TH * 0.12)
    for i, l in enumerate(lines):
        w = f.getbbox(l)[2]
        x = TW - w - 48 if side == "right" else (TW - w) // 2 if side == "top" else 48
        d.text((x, y), l, font=f, fill=(255, 230, 0) if i == 0 else (255, 255, 255), stroke_width=max(6, size // 12),
               stroke_fill=(0, 0, 0))
        y += int(size * 1.05)
    layer = layer.rotate(3, resample=Image.BICUBIC, center=(0, 0))
    shadow = layer.getchannel("A").filter(ImageFilter.GaussianBlur(8))
    sh = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
    sh.putalpha(shadow.point(lambda v: int(v * 0.7)))
    img.alpha_composite(sh, (6, 8))
    img.alpha_composite(layer)


SIDES = ["left", "right", "top"]   # three variants, three compositions (18. 12.: all three looked the same)
HUD_ZOOM = 1.2                     # faceless: zoom in so the game's edge HUD (minimap, health) leaves the picture


def make_one(take, t, words, out, side="left"):
    """Thumbnail around recording time t of a take (its layout tells where camera and game are)."""
    lay = take.get("layout") or {}
    cam_box = lay.get("cam")
    best, best_im = None, None
    for dt in (-1.5, -0.6, 0.0, 0.6, 1.5, 2.4):           # the moment's best frame: biggest, sharpest face
        im = _frame(take["path"], t + dt)
        if im is None:
            continue
        sc = _face(_crop(im, cam_box))[::-1] if cam_box else (0, 0)
        if best is None or sc > best:
            best, best_im = sc, im
    if best_im is None:
        return None
    if cam_box and side == "right":                  # the face stands on the right: text never there
        side = "left"
    g = lay.get("game", [0, 0, 1, 1])
    if not cam_box:
        m = (1 - 1 / HUD_ZOOM) / 2
        g = [g[0] + (g[2] - g[0]) * m, g[1] + (g[3] - g[1]) * m, g[2] - (g[2] - g[0]) * m, g[3] - (g[3] - g[1]) * m]
    game = ImageOps.fit(_crop(best_im, g), (TW, TH), Image.LANCZOS)
    game = ImageEnhance.Contrast(ImageEnhance.Color(game).enhance(1.4)).enhance(1.15)
    canvas = game.convert("RGBA")
    shade = Image.linear_gradient("L").rotate(90).resize((TW, TH)).point(lambda v: int(v * 0.55))   # dark where the text is
    shade = ImageOps.mirror(shade) if side == "right" else Image.linear_gradient("L").rotate(180).resize((TW, TH)).point(
        lambda v: int(v * 0.6)) if side == "top" else shade
    canvas.alpha_composite(Image.merge("RGBA", (*[Image.new("L", (TW, TH), 0)] * 3, shade)))
    person = None
    if cam_box:
        try:
            person = _cutout(_crop(best_im, cam_box))
        except Exception:
            person = None
    if person:                                        # bottom right, at most ~half the width: text gets the rest
        k = min(TH * 0.98 / person.height, TW * 0.5 / person.width)
        person = person.resize((int(person.width * k), int(person.height * k)), Image.LANCZOS)
        hgt = person.height
        x = TW - person.width + 10
        shadow = Image.new("RGBA", person.size, (0, 0, 0, 0))
        shadow.putalpha(person.getchannel("A").filter(ImageFilter.GaussianBlur(14)).point(lambda v: int(v * 0.6)))
        canvas.alpha_composite(shadow, (x - 12, TH - hgt + 10))
        canvas.alpha_composite(person, (x, TH - hgt + 4))
    _text(canvas, words, bool(person), side)
    img = canvas.convert("RGB")
    q = 92
    while True:                                       # YouTube: max 2 MB
        img.save(out, "JPEG", quality=q, optimize=True)
        if Path(out).stat().st_size < 1_900_000 or q < 60:
            break
        q -= 8
    return out


def words_for(text, title, use_ai, lang=None):
    """2–4 clickbait words in the video's language (AI), else the story title."""
    if use_ai:
        from . import ai
        from .shorts import LANG
        j = ai.json_ask("Úsek videa:\n" + text[:900],
                        "Napiš text na náhledový obrázek YouTube k tomuto úseku: 2 až 4 slova, velkými písmeny, "
                        f"{LANG.get(lang, 've stejném jazyce jako úsek (česky nebo slovensky)')}, chytlavé a pravdivé, "
                        "bez emoji a bez uvozovek. Přepis má chyby rozpoznání řeči: piš spisovně a gramaticky "
                        "správně, zkomolená slova oprav.",
                        {"type": "object", "properties": {"t": {"type": "string"}}, "required": ["t"]}, 30)
        t = " ".join((j.get("t") or "").replace('"', "").split()[:4])
        if len(t) >= 3:
            return t
    return " ".join((title or "TOHLE SE STALO").split()[:4])


def make(p, n=3):
    """Three thumbnails from the three best moments (the same ranking as the clipper)."""
    from . import ai
    from .shorts import best
    st = p.state
    units = {u["id"]: u for u in st["units"]}
    takes = {t["id"]: t for t in st["takes"]}
    moments = best(p, n)
    use_ai = ai.available() and p.options().get("local_ai", True) and ai.start(p.log, "smart")
    res = []
    try:
        for k, m in enumerate(moments, 1):
            p.progress("thumbs", (k - 1) / len(moments), f"Náhledový obrázek {k}/{len(moments)}")
            s = next(x for x in st["stories"] if x["id"] == m["story"])
            pu = units.get(s.get("punch")) or units[m["units"][len(m["units"]) // 2]]
            text = " ".join(units[u]["text"] for u in m["units"])
            words = words_for(text, m["title"], use_ai, p.options().get("language"))
            p.progress("thumbs", (k - 0.5) / len(moments), f"Náhledový obrázek {k}/{len(moments)}: {words}")
            name = f"thumbnail_{k}.jpg"
            if make_one(takes[m["take"]], (pu["s"] + pu["e"]) / 2, words, str(p.dir / name), SIDES[(k - 1) % 3]):
                res.append({"file": name, "words": words, "t": round(pu["s"], 1)})
    finally:
        if use_ai:
            ai.stop()
    p.set(thumbs=res)
    p.save()
    p.log(f"Náhledové obrázky: {len(res)} ({', '.join(r['words'] for r in res)})")
    return res
