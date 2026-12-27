"""YouTube thumbnails 1280×720 the way the owner makes them for his client: the let's player big at one side, no outline, a clear picture of the
game with nothing written over it, and 2–4 big words, the last line yellow."""
import io
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from .. import ff
from ..brain import llm, picture
from ..paths import MODELS
from . import shorts

W, H, MAX_BYTES = 1280, 720, 1_900_000
FONTS = ["impact.ttf", "ariblk.ttf", "arialbd.ttf"]
SIDES = ("left", "right", "left")     # where the let's player stands
HUD_ZOOM = 1.2                       # the game is zoomed in, so its corner elements leave the picture
CLOSER = 1.6                         # … and so do the map, the messages and the weapons of Fortnite: without a let's player nothing covers them
LENGTH = 1100, 620                   # right of and under this YouTube writes how long the video is
ONE_LINE = 120                       # px: words that are this big in one line leave more of the picture to be seen than two lines
WRITING = 4
SKIN = np.array([0.62, 0.36, 0.24], np.float32)      # the hue of skin is nearly the same in all people; how light it is stays as it is
WORDS = ("Napiš text na náhledový obrázek YouTube k tomuto úseku: 2 až 4 slova, velkými písmeny, {}, chytlavé a pravdivé, bez emoji a bez uvozovek. "
         "Přepis má chyby rozpoznání řeči: piš spisovně a gramaticky správně, zkomolená slova oprav.")
_cutter = None


def _picture(path, t):
    raw = ff.run(["-v", "error", "-ss", f"{max(0, t):.2f}", "-i", path, "-frames:v", 1, "-vf", "scale='min(3840,iw)':-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", 2, "-"], check=False).stdout
    return Image.open(io.BytesIO(raw)).convert("RGB") if raw else None


def _pictures(path, times):
    """[(time, picture)]"""
    with ThreadPoolExecutor(3) as ex:
        return [(t, im) for t, im in zip(times, ex.map(lambda t: _picture(path, t), times)) if im]


def _still(a, b):
    """The same picture a second later: a loading screen. In a game something always moves."""
    a, b = (np.asarray(im.convert("L").resize((160, 90))).astype(np.float32) for im in (a, b))
    return float(np.abs(a - b).mean()) < 0.7


def _writing(im):
    """How many things are written in the picture: a menu over the game is no view of the game (7 and more; the game itself 0 to 3)."""
    try:
        return len(picture._boxes(np.asarray(im.resize((800, 450)))[..., ::-1].copy(), 448))
    except Exception:                                               # no reader: the picture is judged without it
        return 0


def _eye(im):
    """How much there is to see: contrast, colour and detail near the middle; a black or washed-out frame gets little."""
    a = np.asarray(im.resize((320, 180))).astype(np.float32)[20:160, 40:280]
    grey = a.mean(2)
    lo, hi = np.percentile(grey, [10, 95])
    detail = np.abs(np.diff(grey, axis=0)).mean() + np.abs(np.diff(grey, axis=1)).mean()
    return float((hi - lo) + 0.8 * (a.max(2) - a.min(2)).mean() + 4 * detail - 1.5 * max(0.0, 45 - grey.mean()) - max(0.0, grey.mean() - 200))


def _calm(im, x0, x1):
    """Where the words cover the least: "top" or "bottom" of the columns x0–x1 (0–1). The middle, where the player stands, stays free.
    shortcut: compares detail only, a big plain figure at the edge can still be covered; upgrade to a person detector if it happens."""
    a = np.asarray(im.resize((320, 180)).filter(ImageFilter.GaussianBlur(1.5)).convert("L")).astype(np.float32)[:, int(320 * x0):max(int(320 * x0) + 8, int(320 * x1))]
    detail = lambda b: np.abs(np.diff(b, axis=0)).mean() + np.abs(np.diff(b, axis=1)).mean()
    return "top" if detail(a[:75]) <= 1.15 * detail(a[105:]) else "bottom"


def _light(im):
    """A dark game is brightened: a thumbnail is seen small and next to bright ones."""
    a = np.asarray(im).astype(np.float32) / 255
    m = float(np.clip(np.median(a.mean(2)), 0.02, 0.95))
    return im if m >= 0.3 else Image.fromarray((a ** max(0.5, np.log(0.33) / np.log(m)) * 255).astype(np.uint8))


def _box(im, b):
    return im.crop((int(b[0] * im.width), int(b[1] * im.height), int(b[2] * im.width), int(b[3] * im.height)))


def _face(im):
    """(sharpness, size, where [x, y, w, h] in shares of the picture) of the biggest face."""
    import cv2
    a = cv2.cvtColor(np.array(im.resize((640, int(640 * im.height / im.width)))), cv2.COLOR_RGB2BGR)
    if not picture.FACES.exists():
        return 0.0, 0.0, None
    _, f = picture.faces(a.shape[1], a.shape[0]).detect(a)
    if f is None:
        return 0.0, 0.0, None
    x, y, w, h = (max(0, int(v)) for v in max(f, key=lambda r: r[2])[:4])
    roi = cv2.cvtColor(a[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(roi, cv2.CV_64F).var()) if roi.size else 0.0, w / a.shape[1], [x / a.shape[1], y / a.shape[0], w / a.shape[1], h / a.shape[0]]


def _lit(im, face):
    """A webcam in a dark room as if somebody turned the light on: brighter by the light of the room (a bright one stays), half of the colour
    of the lamps away, the noise that comes up with it cleaned. Stretching each colour to its ends made a yellow mask of the face."""
    import cv2
    a = (np.asarray(im).astype(np.float32) / 255) ** 2.2
    more = float(np.clip(0.2 / max(1e-4, np.percentile(a.mean(2), 90)), 1, 20))
    if more == 1:
        return im
    x, y, w, h = (int(v * n) for v, n in zip(face, (im.width, im.height) * 2))
    skin = a[y + h // 6:y + h * 5 // 6, x + w // 6:x + w * 5 // 6].reshape(-1, 3)
    if len(skin):
        order = np.argsort(skin.mean(1))
        tint = SKIN / np.maximum(skin[order[len(order) * 45 // 100:len(order) * 95 // 100 + 1]].mean(0), 1e-5)
        tint = np.sqrt(tint / np.exp(np.log(tint).mean()))
    else:
        tint = 1.0
    g = np.maximum(1, more * tint)
    a = (a * g / (1 + a * (g - 1))) ** (1 / 2.2)                       # the brightest places bend instead of being cut off
    out = cv2.fastNlMeansDenoisingColored(cv2.cvtColor((a * 255).astype(np.uint8), cv2.COLOR_RGB2BGR), None, 6, 9, 5, 15)
    return Image.fromarray(cv2.cvtColor(cv2.addWeighted(out, 1.4, cv2.GaussianBlur(out, (0, 0), 2), -0.4, 0), cv2.COLOR_BGR2RGB))


def _scissors():
    """The model that cuts a person out; the first time it may come from the internet (176 MB)."""
    global _cutter
    os.environ.setdefault("U2NET_HOME", str(MODELS / "rembg"))
    import rembg
    _cutter = _cutter or rembg.new_session("u2net_human_seg")
    return _cutter


def _person(cam):
    """The let's player without the room: (picture, x of the middle of his head in it)."""
    import cv2
    import rembg
    face = _face(cam)[2]
    a = np.clip((np.asarray(rembg.remove(cam, session=_scissors(), only_mask=True)).astype(np.float32) / 255 - 0.7) / 0.25, 0, 1)
    n, parts, stats, _ = cv2.connectedComponentsWithStats((a > 0.5).astype(np.uint8))
    if not face or n < 2 or stats[1:, 4].max() < 500:
        return None
    a *= cv2.dilate((parts == 1 + int(stats[1:, 4].argmax())).astype(np.uint8), np.ones((9, 9), np.uint8))          # only him
    alpha = Image.fromarray((a * 255).astype(np.uint8))
    box = alpha.getbbox()
    who = _lit(cam, face).convert("RGBA")
    who.putalpha(alpha)
    return who.crop(box), (face[0] + face[2] / 2) * cam.width - box[0]


def _font(size):
    for f in FONTS:
        try:
            return ImageFont.truetype(f"C:/Windows/Fonts/{f}", size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _write(img, words, x0, x1, at="top"):
    """One or two lines in the middle of x0–x1, the last one yellow and bigger; over the whole picture one line with its end yellow."""
    ws, room, sizes = words.upper().split(), x1 - x0, []
    lines = min(([" ".join(ws[:i]), " ".join(ws[i:])] for i in range(1, len(ws))), key=lambda x: max(map(len, x)), default=ws)

    def fits(x):
        return next((size for size in range(190, 50, -4) if _font(size).getbbox(x)[2] <= room), 50)
    one = fits(" ".join(ws)) if room > W * 0.8 else 0
    if one >= ONE_LINE:
        sizes = [one] * len(lines)
    else:
        one, sizes = 0, [fits(x) for x in lines]
        sizes = [min(s, 150, int(sizes[-1] * 1.05)) for s in sizes[:-1]] + sizes[-1:]
    tall = int(1.02 * (one or sum(sizes)))
    top = y = int(H * 0.05) if at == "top" else int(H * (0.87 if x1 > LENGTH[0] else 0.94)) - tall
    layer, x = Image.new("RGBA", (W, H), (0, 0, 0, 0)), x0 + (room - _font(one).getbbox(" ".join(ws))[2]) // 2 if one else None
    for k, (line, size) in enumerate(zip(lines, sizes)):
        f = _font(size)
        ImageDraw.Draw(layer).text((x if one else x0 + (room - f.getbbox(line)[2]) // 2, y), line, font=f, fill="#FFE600" if k == len(lines) - 1 else "white",
                                   stroke_width=max(6, size // 11), stroke_fill="black")
        if one:
            x += int(f.getlength(line + " "))
        else:
            y += int(1.02 * size)
    layer = layer.rotate(3, resample=Image.BICUBIC, center=((x0 + x1) / 2, top + tall / 2))
    _shadow(img, layer.getchannel("A"), 8, (6, 8))
    img.alpha_composite(layer)


def _shadow(img, alpha, soft, by=(0, 0)):
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dark.putalpha(alpha.filter(ImageFilter.GaussianBlur(soft)).point(lambda v: int(v * 0.75)))
    img.alpha_composite(dark, by)


def _players(take, times):
    """The pictures of a camera that is a file of its own at these times of the recording."""
    at = [c for t in times if (c := picture.camera(take, t))]
    return [im for f in dict.fromkeys(c[0] for c in at) for _, im in _pictures(f, [c[2] for c in at if c[0] == f])]


def make_one(take, t, words, out, side, views=()):
    """views: other times of the same moment the picture of the game may come from. side: where the let's player stands."""
    lay = take.get("layout") or {}
    cam, g = lay.get("cam"), lay.get("game") or [0, 0, 1, 1]
    shots = _pictures(take["path"], [t + dt for dt in (-1.5, -0.6, 0.0, 0.6, 1.5, 2.4)])
    if not shots:
        return False
    beside = cam and lay.get("type") not in picture.NOT_HALVES        # the game has its own half: nothing but its own numbers at the edges
    zoom = HUD_ZOOM if beside else CLOSER

    def near(im):
        w, h = (g[2] - g[0]) / zoom, (g[3] - g[1]) / zoom
        x, y = (g[0] + g[2] - w) / 2, (g[1] + g[3] - h) / 2
        if cam and not beside:                                      # away from his window in the corner: he would be there twice
            x = min(max(x, cam[2]), g[2] - w) if cam[0] + cam[2] < 1 else max(min(x, cam[0] - w), g[0])
        return _light(_box(im, [x, y, x + w, y + h]))

    def worth(im):
        n = _writing(im)
        return n <= WRITING, 0 if beside else -max(1, n), _eye(im)
    games = sorted(((x, near(im)) for x, im in [shots[len(shots) // 2]] + _pictures(take["path"], views)), key=lambda x: worth(x[1]), reverse=True)
    moves = (im for x, im in games if not ((after := _picture(take["path"], x + 1)) and _still(im, near(after))))
    game = ImageOps.fit(games[0][1] if beside else next(moves, games[0][1]), (W, H), Image.LANCZOS)
    canvas = ImageEnhance.Contrast(ImageEnhance.Color(game).enhance(1.35)).enhance(1.12).convert("RGBA")
    who = None
    if cam:
        try:
            who = _person(max(_players(take, [x for x, _ in shots]) if lay["type"] == "own" else (_box(im, cam) for _, im in shots), key=lambda im: _face(im)[:2]))
        except Exception:                                           # the picture works without the face too
            who = None
    x0, x1 = 48, W - 48
    if who:
        who, head = who
        if abs(2 * head / who.width - 1) > 0.1:                     # a raised arm or a piece of the couch: that side leaves the picture
            side = "left" if 2 * head > who.width else "right"
        k = H * 0.97 / who.height
        who, x = who.resize((int(who.width * k), int(who.height * k)), Image.LANCZOS), int(W * (0.27 if side == "left" else 0.73) - head * k)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        layer.paste(who, (x, H - who.height))
        _shadow(canvas, layer.getchannel("A"), 16)
        canvas.alpha_composite(layer)
        x0, x1 = (int(W * 0.44), W - 40) if side == "left" else (40, int(W * 0.56))
    _write(canvas, words, x0, x1, _calm(canvas.convert("RGB"), x0 / W, x1 / W))
    for q in range(92, 50, -8):                                     # YouTube takes at most 2 MB
        canvas.convert("RGB").save(out, "JPEG", quality=q, optimize=True)
        if Path(out).stat().st_size < MAX_BYTES:
            break
    return True


def make(p, progress, n=3, other=False):
    """Of moments that are in the video. other: he did not like these, the next best ones follow."""
    st, o = p.state, p.options()
    by, takes = {u["id"]: u for u in st["units"]}, {t["id"]: t for t in st["takes"]}
    used, seen = [s for s in st["scenes"] if s["selected"]], (st.get("thumbs_seen") or []) if other else []
    if not shorts.candidates(used, st["units"], n, seen):            # he has seen them all: from the start
        seen = []
    moments, out = shorts.best(p, n, lambda f, m: progress(0.4 * f, m), used, seen), []
    if len(moments) < n:                                            # the last ones he has not seen, and then from the start
        seen, moments = [], moments + shorts.candidates(used, st["units"], n - len(moments), moments)
    for k, c in enumerate(moments):
        progress(0.4 + 0.15 * k / len(moments), "Vymýšlím nápisy")
        text = " ".join(by[i]["text"] for i in c["units"])[:900]
        said = ""
        if o["local_ai"] and llm.start(p.log):
            said = shorts.quote([by[i] for i in c["units"]], 4, shorts.QUOTE.format("text na náhledovém obrázku"), shorts.speller(st["units"], shorts.language(o))) or llm.ask("Úsek videa:\n" + text, WORDS.format(shorts.language(o)), shorts.TITLE_SHAPE, 30).get("t")
        c["words"] = " ".join((said or c["title"] or "TOHLE SE STALO").replace('"', "").split()[:4])
    llm.stop()
    if any((takes[c["take"]].get("layout") or {}).get("cam") for c in moments):
        progress(0.55, "Připravuju vyříznutí postavy")
        try:
            _scissors()
        except Exception:
            p.warn("Náhledovky jsou bez postavy z kamery: chybí model, který ji vyřízne, a nejde stáhnout (176 MB, jen poprvé). Připoj se k internetu a dej „Udělat jiné“.")
    for k, c in enumerate(moments, 1):
        progress(0.55 + 0.45 * (k - 1) / len(moments), f"Náhledovka {k} z {len(moments)}: {c['words']}")
        u = by.get(c["punch"]) or by[c["units"][len(c["units"]) // 2]]
        near = [x for x in st["units"] if x["take"] == c["take"] and by[c["units"][0]]["s"] - 15 <= x["s"] <= by[c["units"][-1]]["s"] and not x.get("menu")]
        views = [(x["s"] + x["e"]) / 2 for x in near[::max(1, len(near) // 10 + (len(near) % 10 > 0))]]
        if make_one(takes[c["take"]], (u["s"] + u["e"]) / 2, c["words"], p.dir / f"thumbnail_{k}.jpg", SIDES[(k - 1) % 3], views):
            out.append({"file": f"thumbnail_{k}.jpg", "words": c["words"], "made": int(time.time())})
    p.set(thumbs=out, thumbs_seen=seen + [{x: c[x] for x in ("take", "a", "b")} for c in moments])
    p.log("Náhledovky: " + ", ".join(x["words"] for x in out))
