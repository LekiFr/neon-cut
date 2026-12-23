"""The picture: where the game and the webcam are, which game it is, deaths on screen, what stands where at a word."""
import re
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from .. import ff
from ..paths import MODELS, read_json, write_json
from . import llm, rank
from .scenes import plain, silent

W, H = 320, 180
WHOLE = [0.0, 0.0, 1.0, 1.0]
FACES = MODELS / "face_detection_yunet_2023mar.onnx"
HALVES = {"cam_left": ("split_v", [0, 0, 0.5, 1], [0.5, 0, 1, 1]), "cam_right": ("split_v", [0.5, 0, 1, 1], [0, 0, 0.5, 1]),
          "cam_top": ("split_h", [0, 0, 1, 0.5], [0, 0.5, 1, 1]), "cam_bottom": ("split_h", [0, 0.5, 1, 1], [0, 0, 1, 0.5]),
          "full": ("full", None, WHOLE)}
NOT_HALVES = ("full", "corner")
NAMES = {"full": "celá hra", "split_v": "kamera a hra vedle sebe", "split_h": "kamera a hra nad sebou", "corner": "kamera v rohu"}


# ---------------------------------------------------------------- where the camera is
def _halves(f, whole=False):
    """Two halves side by side or one above the other. Pixels on one side of the border change together, across it they
    don't: works even when both sides have the same colour. A real border holds ≥ 0.35 of its length, plain game ≤ 0.1.
    whole: only a border across the whole picture counts (a camera window in the corner reaches 0.3 at most, a 7DTD video left in halves had 0.64)."""
    z = f - f.mean(0)
    sd = z.std(0)
    z /= np.maximum(sd, 1e-3)
    still = sd < 3
    bx, by = 1 - (z[:, :, 1:] * z[:, :, :-1]).mean(0), 1 - (z[:, 1:] * z[:, :-1]).mean(0)
    bx[still[:, 1:] | still[:, :-1]] = 0
    by[still[1:] | still[:-1]] = 0

    def run(v):
        if whole:                                           # zooms blur it here and there: how much of it, not how long in one piece
            return (v >= 0.6).mean()
        best = cur = 0
        for x in v >= 0.6:
            cur = cur + 1 if x else 0
            best = max(best, cur)
        return best / len(v)
    (cl, cx), (rl, ry) = (max((run(m[:, i]), i) for i in range(n // 4, n - 1 - n // 4)) for m, n in ((bx, W), (by.T, H)))
    if max(cl, rl) >= (0.45 if whole else 0.25):
        return ("split_v", (cx + 1) / W) if cl >= rl else ("split_h", (ry + 1) / H)
    if whole:
        return None
    act = f.std(0) + 0.15 * f.mean(0)                       # a dark, almost still camera: the activity jumps along one line
    for name, a in (("split_v", act), ("split_h", act.T)):
        n, hits = a.shape[1], []
        for band in np.array_split(a, 6):
            c = band.mean(0)
            s = [abs(c[x - 8:x].mean() - c[x:x + 8].mean()) / (max(c[x - 8:x].mean(), c[x:x + 8].mean()) + 1) for x in range(int(n * 0.2), int(n * 0.8))]
            if max(s) > 0.5:
                hits.append(int(np.argmax(s)) + int(n * 0.2))
        x = next((x for x in sorted(hits) if sum(abs(x - y) <= 3 for y in hits) >= 4), None)
        if x:
            return name, x / n
    return None


def faces(w, h):
    """The face detector for pictures of w × h. OpenCV cannot open a file in a folder with diacritics (C:\\Users\\Jiří): it gets the contents."""
    import cv2
    return cv2.FaceDetectorYN.create("onnx", np.fromfile(FACES, np.uint8), np.empty(0, np.uint8), (w, h), 0.6)


def _face_boxes(path, dur, n=24):
    det, out = faces(960, 540), []
    for t in np.linspace(dur * 0.05, dur * 0.95, n):
        p = ff.run(["-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", 1, "-vf", "scale=960:540", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], check=False)
        if len(p.stdout) == 960 * 540 * 3:
            _, fs = det.detect(np.frombuffer(p.stdout, np.uint8).reshape(540, 960, 3))
            out.append([((x[0] + x[2] / 2) / 960, (x[1] + x[3] / 2) / 540, x[2] / 960) for x in (fs if fs is not None else [])])
    return out


def _faces_in(path, dur, box, n=16):
    """Share of the moments with a big face in this part of the frame (cropped first: a 32:9 frame squeezed to 16:9 hides faces)."""
    det, hit, seen = faces(640, 360), 0, 0
    x0, y0, x1, y1 = box
    crop = f"crop=iw*{x1 - x0:.4f}:ih*{y1 - y0:.4f}:iw*{x0:.4f}:ih*{y0:.4f},scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:-1:-1"
    for t in np.linspace(dur * 0.05, dur * 0.95, n):
        p = ff.run(["-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", 1, "-vf", crop, "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], check=False)
        if len(p.stdout) == 640 * 360 * 3:
            seen += 1
            _, fs = det.detect(np.frombuffer(p.stdout, np.uint8).reshape(360, 640, 3))
            hit += any(x[2] > 640 * 0.08 for x in (fs if fs is not None else []))
    return hit / max(1, seen)


def view(path, box, t, w, h):
    """This part of the frame at time t as an array of w × h; None when there is no picture."""
    x0, y0, x1, y1 = box
    p = ff.run(["-v", "error", "-ss", f"{max(0, t):.2f}", "-i", path, "-frames:v", 1, "-vf", f"crop=iw*{x1 - x0:.4f}:ih*{y1 - y0:.4f}:iw*{x0:.4f}:ih*{y0:.4f},scale={w}:{h}",
                "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], check=False)
    return np.frombuffer(p.stdout, np.uint8).reshape(h, w, 3) if len(p.stdout) == w * h * 3 else None


def face(take, t):
    """The middle of his face in the camera picture at time t (shares of it); None when it cannot be seen."""
    cam = (take.get("layout") or {}).get("cam")
    im = view(take["path"], cam, t, 640, 360) if cam and FACES.exists() else None
    if im is None:
        return None
    _, fs = faces(640, 360).detect(im)
    x = max(fs if fs is not None else [], key=lambda x: x[2], default=None)
    return [round(float(x[0] + x[2] / 2) / 640, 3), round(float(x[1] + x[3] / 2) / 360, 3)] if x is not None and x[2] > 640 * 0.08 else None


def _border(path, dur, f):
    """Where the camera and the game meet, as _halves says. A picture exactly twice as wide as a usual one (3840 × 1080) is two of them, so it
    is the middle when anything speaks for two: in ten dark minutes the edge of a cupboard looked more like a border than the real one."""
    found, v = _halves(f), ff.probe(path)["video"] or {"w": 16, "h": 9}
    if abs(v["w"] / v["h"] - 32 / 9) > 0.05:
        return found
    sides = [_faces_in(path, dur, box) if FACES.exists() else 0.0 for box in ([0, 0, 0.5, 1], [0.5, 0, 1, 1])] if not found else []
    return ("split_v", 0.5) if found or abs(sides[0] - sides[1]) >= 0.25 else None


def _which(a, b, ask):
    """Which half is the camera. Faces decide when they clearly can, the AI's guess only when they cannot (it once swapped them)."""
    fa, fb = ask("faces", a), ask("faces", b)
    if abs(fa - fb) >= 0.25:
        return a if fa > fb else b
    return a if ask("ai", a) > ask("ai", b) else b


def swapped(path, lay):
    """Clearly more faces on the half taken for the game. In a dark room or without the detector nobody knows, so no."""
    seen = lambda box: _faces_in(path, ff.probe(path)["duration"], box)
    return FACES.exists() and seen(lay["game"]) - seen(lay["cam"]) >= 0.25


def _corner(path, dur, f):
    """A small camera window: a face that stays in one corner most of the time; the window ends where the activity jumps."""
    if not FACES.exists():
        return None
    faces = _face_boxes(path, dur)
    best = (0.5, None)
    for cx in (0, 1):
        for cy in (0, 1):
            inside = [[p for p in fr if abs(p[0] - cx) < 0.45 and abs(p[1] - cy) < 0.45 and p[2] < 0.2] for fr in faces]
            share = sum(map(bool, inside)) / max(1, len(faces))
            if len(faces) >= 8 and share >= best[0] and (best[1] is None or share > best[0]):
                best = (share, (cx, cy, *np.median([p for fr in inside for p in fr], axis=0)))
    if not best[1]:
        return None
    cx, cy, fx, fy, fw = best[1]
    act = f.std(0) + 0.15 * f.mean(0)
    band = lambda c, r, n: slice(max(0, int((c - r) * n)), int((c + r) * n) + 1)

    def edge(v, lo, hi):
        got = [(abs(v[x - 6:x].mean() - v[x:x + 6].mean()) / (max(v[x - 6:x].mean(), v[x:x + 6].mean()) + 1), x)
               for x in range(max(6, lo), min(len(v) - 6, hi))]
        return max(got, default=(0.0, None))
    fh = 0.8 * fw * 16 / 9
    (sx, x), (sy, y) = (edge(v, int((c + r) * n), int(n * far)) if side == 0 else edge(v, int(n * (1 - far)), int((c - r) * n))
                        for v, c, r, n, far, side in ((act[band(fy, fw, H)].mean(0), fx, fw, W, 0.6, cx),
                                                      (act[:, band(fx, fw, W)].mean(1), fy, fh, H, 0.65, cy)))
    if min(sx, sy) < 0.2:                                   # no clear edge: not sure enough
        return None
    x0, x1 = (0.0, x / W) if cx == 0 else (x / W, 1.0)
    y0, y1 = (0.0, y / H) if cy == 0 else (y / H, 1.0)
    return [round(v, 3) for v in (x0, y0, x1, y1)]


def _part(shot, box, question):
    """The question about one part of the frame (log-odds)."""
    from PIL import Image
    im, out = Image.open(shot).convert("RGB"), Path(shot).with_suffix(".part.jpg")
    w, h = im.size
    im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))).save(out, quality=90)
    try:
        return llm.see(out, question)
    finally:
        out.unlink(missing_ok=True)


def layout(path, use_ai):
    """{type: full | split_v | split_h | corner, game: box, cam: box or None, game_name}. Boxes are shares of the frame."""
    f = ff.cached(path, "layout6.json")                     # not 4.2's layout3: there the halves could be swapped
    got = read_json(f)
    if got:
        return got
    dur = ff.probe(path)["duration"]
    frames = [g for t in np.linspace(dur * 0.05, dur * 0.95, 40) if (g := ff.gray(path, t, W, H)) is not None]
    out = {"type": "full", "game": WHOLE, "cam": None, "game_name": "other"}
    if len(frames) < 8:
        return out
    fr, eyes = np.array(frames, np.float32), bool(use_ai and llm.eyes())
    shot = ff.frame(path, dur * 0.5, f.with_suffix(".jpg"), 640)
    half = _border(path, dur, fr)
    if half:
        kind, x = half
        a, b = ([0, 0, x, 1], [x, 0, 1, 1]) if kind == "split_v" else ([0, 0, 1, x], [0, x, 1, 1])
        q = "Is this a real-life webcam video of a person (not a video game)?"
        ask = lambda how, box: (_faces_in(path, dur, box) if FACES.exists() else 0.0) if how == "faces" else _part(shot, box, q) if eyes else 0.0
        cam = _which(a, b, ask)
        out.update(type=kind, cam=cam, game=b if cam is a else a)
    else:
        box = _corner(path, dur, fr)
        if box:
            out.update(type="corner", cam=box)
    if eyes and _part(shot, out["game"], "Is this a screenshot of the video game Fortnite (cartoon style, Fortnite HUD)? "
                                         "Answer no for any other game.") > 0.85:
        out["game_name"] = "fortnite"
    Path(shot).unlink(missing_ok=True)
    if use_ai or not half:
        write_json(f, out)
    return out


def chosen(lay, choice):
    """The user's choice wins over what was found; the game's name stays."""
    if choice not in HALVES:
        return lay
    kind, cam, game = HALVES[choice]
    return dict(lay, type=kind, cam=cam, game=game)


FORTNITE = re.compile(r"fortnite|\bstorm|\bbour|\bburk|\bzon|shield|\bstit|slurp|chug|battle ?bus|victory|royale|\bskin|lobby|reboot|\bkruh|"
                      r"medkit|bandaz|v-?bucks|battle ?pass|emote|tanec")


def game_from_talk(lay, words):
    """Small vision models mix games up, players don't: Fortnite talk has ~6 of its words in 1000, other games under 1."""
    if len(words) < 300:
        return lay
    n = sum(1 for w in words if FORTNITE.search(plain(w["w"])))
    return dict(lay, game_name="fortnite" if n >= 3 and n * 1000 / len(words) >= 2.5 else "other")       # in a short recording one word is a chance


# ---------------------------------------------------------------- deaths
EVERY, DEAD, ONE_DEATH, HOT = 10.0, 1.5, 60.0, 0.7
ASK = ("Look at this video game screenshot. Answer with ONE letter:\n"
       "W = a victory / win screen (e.g. VICTORY ROYALE, #1, YOU WIN)\n"
       "K = the player just eliminated or knocked down an enemy (e.g. ELIMINATED, KNOCKED, a kill popup)\n"
       "D = the player is dead, eliminated or spectating someone else (e.g. YOU PLACED, ELIMINATED BY, SPECTATING)\n"
       "M = a menu, lobby, locker, loading or waiting screen, not active gameplay\n"
       "P = normal gameplay")
LETTERS = {"W": "win", "K": "kill", "D": "dead", "M": "menu"}


def deaths(path, frames, progress, live=None):
    """Times when the player died. Measured on 68 min of Fortnite: 7 of 7 found, none false. The model mixes up wins, kills
    and menus with the lobby, so only deaths are used. live (rank.live): looks only where somebody reacts – 6 of 7 for half of
    the questions; the seventh passed in silence, so there is nothing to show either."""
    if not llm.eyes():
        return []
    frames = Path(frames)
    frames.mkdir(parents=True, exist_ok=True)
    if not (frames / "done").exists():                       # key frames only: one pass over 1 h takes ~30 s
        for f in frames.glob("f_*.jpg"):
            f.unlink()
        ff.run(["-skip_frame", "nokey", "-i", path, "-vf", f"fps=1/{EVERY:g},scale=512:-2", "-q:v", 5, "-fps_mode", "vfr", frames / "f_%05d.jpg"], check=False)
        (frames / "done").touch()
    fs = sorted(frames.glob("f_*.jpg"))
    odds = sparse(len(fs), lambda i: llm.letters(fs[i], ASK, LETTERS, "scr1")["dead"], lambda i: progress(i / len(fs), f"Co je na obrazovce: snímek {i + 1} z {len(fs)}"),
                  lambda i: rank.top(live, (i - 1) * EVERY, (i + 1) * EVERY) >= HOT)
    out, last = [], -1e9
    for i in sorted(i for i, x in odds.items() if x >= DEAD):
        if i * EVERY - last > ONE_DEATH:
            out.append(i * EVERY)
        last = i * EVERY
    return out


def sparse(n, ask, step=lambda i: None, worth=lambda i: True):
    """{frame: odds}. Every other frame that is worth it, the neighbours of the suspicious ones and the whole last minute (recordings often end with a
    death): the same 8 deaths of 8 as when all frames are asked, for half of the questions (each costs seconds)."""
    odds, tail = {}, n - round(60 / EVERY)
    for i in range(n):
        if i % 2 == 0 and worth(i) or i >= tail or odds.get(i - 1, -99) >= -1:
            step(i)
            odds[i] = ask(i)
            j = i - 1
            while odds[i] >= -1 and j >= 0 and j not in odds:
                odds[j] = ask(j)
                j -= 1
    return odds


def add_deaths(scenes, take, times):
    """A death lifts the scene that leads to it; one nobody talks over becomes a short scene of its own."""
    for k, t in enumerate(times):
        near = [s for s in scenes if s["take"] == take and s["s"] < t + 3 and t - 15 < s["e"]]
        for s in near:
            s["death"] = True
        if not near:
            scenes.append(dict(silent(f"{take}_v{k:03d}", take, max(0.0, t - 12), t + 3, 0.55, "Smrt", "Smrt bez řeči"), death=True))
    scenes.sort(key=lambda s: (s["take"], s["s"]))


# ---------------------------------------------------------------- where to zoom at a word
# (word, where it is in the game picture, what to look for). First match wins.
HUD = [(re.compile(r"^(map[ue]|mapk[uye]|mapce|zon\w*|kruh\w*|storm(u|em|y)?|bour\w*|burk\w*)$"), (0.915, 0.12), "a game minimap (a small top-down map of the island)"),
       (re.compile(r"^(hp|shield\w*|stit\w*|zivot\w*|heal\w*|medkit\w*|bandaz\w*|slurp\w*)$"), (0.14, 0.86), "health or shield bars of a game HUD"),
       (re.compile(r"^(zbran\w*|brokovnic\w*|shotgun\w*|sniper\w*|pusk\w*|samopal\w*|smg|ammo|naboj\w*|inventar\w*|granat\w*)$"), (0.79, 0.9),
        "game weapon or item slots (an inventory bar)")]
_ocr = _line = None


def _at(p, take, u, w, name, width=1280):
    return ff.frame(take["path"], w["s"] + 0.2, p.dir / "frames" / take["id"] / f"{name}_{int(w['s'] * 10):07d}.jpg", width)


def look_at_hud(p, takes, units):
    """'mapa', 'náboje'… → word["hud"] = where to zoom, only when the thing really is on screen (no zoom on an empty corner)."""
    n = 0
    for u in units:
        for w in u["words"]:
            hit = "hud" not in w and next(((xy, q) for rx, xy, q in HUD if rx.search(plain(w["w"]))), None)
            if not hit:
                continue
            (x, y), what = hit
            t = takes[u["take"]]
            g = t["layout"]["game"]
            x, y = g[0] + x * (g[2] - g[0]), g[1] + y * (g[3] - g[1])
            shot = _at(p, t, u, w, "hud") if llm.eyes() else None
            sure = shot and _part(shot, (max(0, x - 0.2), max(0, y - 0.22), min(1, x + 0.2), min(1, y + 0.22)),
                                  f"Is this part of an active video game match screen, showing {what}?") >= 1.0
            w["hud"] = [round(x, 3), round(y, 3)] if sure else False
            n += bool(sure)
    return n


def _reader():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    return _ocr


def _read(image):
    """[(text, x, y)] of the text in a frame, centres as shares of it."""
    from PIL import Image
    _reader()
    w, h = Image.open(image).size
    return [(t, sum(q[0] for q in b) / 4 / w, sum(q[1] for q in b) / 4 / h) for b, t, sure in (_ocr(str(image))[0] or []) if float(sure) > 0.8]


def _tag(t):
    return re.sub(r"[^a-z0-9_]", "", t.lower())


def tag_spot(found, name):
    """The floating name of a player: not the squad list, the arrow at the edge or the kill feed. [x, y, name] or None;
    a bit under the name, so the zoom shows the character too."""
    for t, x, y in found:
        k = _tag(t)
        if k.startswith(name[:6]) and len(k) <= len(name) + 3 and 0.12 < x < 0.88 and y < 0.75:
            return [round(x, 3), round(min(0.8, y + 0.22), 3), t.strip(" +<>")]
    return None


def squad(p, take):
    """Names in the squad list (bottom left), read every 400 s."""
    out = set()
    for i in range(max(1, int(take["duration"] // 400))):
        f = ff.frame(take["path"], 30 + i * 400, p.dir / "frames" / take["id"] / f"squad_{i:03d}.jpg", 1280)
        for t, x, y in _read(f) if f else []:
            if x < 0.2 and y > 0.72 and len(_tag(t)) >= 4 and " " not in t.strip() and not t.isupper():
                out.add(_tag(t))
    return sorted(out)


def look_at_people(p, takes, units):
    """Talking to somebody whose character is on screen ("Dane, čau") → word["look"] = where he stands and his name."""
    n = 0
    for u in units:
        names = takes[u["take"]].get("players") or []
        for w in u["words"]:
            k = plain(w["w"])
            name = "look" not in w and w["w"][:1].isupper() and len(k) >= 3 and next((x for x in names if x.startswith(k[:3])), None)
            if name:
                shot = _at(p, takes[u["take"]], u, w, "who")
                w["look"] = (tag_spot(_read(shot), name) if shot else None) or False
                n += bool(w["look"])
    return n


# ---------------------------------------------------------------- what he talks about is written on the screen
MENU, HUD_SEEN, SEE_MIN, LIKE = 28, 0.25, 1.2, 0.85        # texts on the screen from which a menu is open; how often a place holds text without one
GARBLED = 0.6                                              # how much each word of a longer name must still sound like it
LINE, PROSE, CLOSE, WIDE = 18, 55, (1.5, 2.8), 0.86        # letters of a line and of a whole description; how close it is seen: it fills the picture
OLD = 5.0                                                  # s before the sentence: an older key frame says nothing about it
LATE = 1.0                                                 # s: how much later than its name a text may come up and still be shown for it
SEE_W, SEE_H, BIG = 1280, 720, 0.024                       # BIG: height of a word of a big message, the lists around it have smaller ones


def _game(take, t, w=SEE_W, h=SEE_H):
    return view(take["path"], (take.get("layout") or {}).get("game") or WHOLE, t, w, h)


def _alike(a, b):
    """Correlation of two small pictures; 0 for one without any detail."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.nan_to_num(np.corrcoef(a, b)[0, 1])


def _boxes(im, size=736):
    """Where there is any writing: [(x0, y0, x1, y1)] in pixels. Half a second; a third of it for a picture of 800 × 450 (size 448),
    which is enough to tell a menu from the game."""
    _reader().text_det.limit_side_len = size
    return [tuple(int(f(q[k] for q in b)) for f, k in ((min, 0), (min, 1), (max, 0), (max, 1))) for b in _reader()(im, use_det=True, use_cls=False, use_rec=False)[0] or []]


def _written(im, boxes, known=()):
    """[(text, middle x, middle y, width, height)] of these boxes, in shares of the picture. One line takes 50 ms on all cores, so four are
    read side by side; known (a deque) keeps what was read before: the same writing at the same place is not read again."""
    global _line
    import cv2
    if _line is None:
        from rapidocr_onnxruntime import RapidOCR
        _line = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
    h, w = im.shape[:2]

    def one(b):
        x0, y0, x1, y1 = b
        cut = im[max(0, y0 - 4):y1 + 4, max(0, x0 - 4):x1 + 4]
        small = cv2.resize(cut, (64, 16), interpolation=cv2.INTER_AREA).mean(2).ravel()
        rows = next((r for q, was, r in known if max(abs(i - j) for i, j in zip(b, q)) <= 5 and _alike(small, was) >= 0.97), None)
        if rows is None:
            rows = [(t, (x0 + x1) / 2 / w, (y0 + y1) / 2 / h, (x1 - x0) / w, (y1 - y0) / h)
                    for t, sure in _line(cut, use_det=False, use_cls=False, use_rec=True)[0] or [] if float(sure) > 0.7]
        return b, small, rows
    with ThreadPoolExecutor(4) as ex:
        done = list(ex.map(one, boxes))
    if known != ():
        known.extend(done)
    return [r for _, _, rows in done for r in rows]


def big_text(take, t):
    """The big writing over the game at time t, words joined ("ELIMINATEDBY…"). It is read, not described: the AI's eye saw
    ELIMINATED, KNOCKED or YOU PLACED in 5 of 20 frames of 7 Days to Die, where nothing like that is written, and took 11 s for each.
    The reader found the message in 7 of 7 deaths of 68 min of Fortnite (its Y looks like a V) in 1–2 s each."""
    im = _game(take, t)
    if im is None:
        return ""
    big = [b for b in _boxes(im) if b[3] - b[1] >= BIG * SEE_H and b[2] - b[0] >= 3 * (b[3] - b[1])]
    return " ".join(re.sub(r"\s", "", r[0]) for r in _written(im, big))


def _letters(t):
    return re.sub(r"[^a-z]", "", plain(t))


def _ear(word):
    """A word the way it sounds: he says "bicykel" and "Bicycle" is written."""
    for a, b in (("qu", "kv"), ("ck", "k"), ("ch", "h"), ("ph", "f"), ("ee", "i"), ("oo", "u"), ("w", "v"), ("y", "i"), ("c", "k"), ("q", "k"), ("x", "ks")):
        word = word.replace(a, b)
    return re.sub(r"(.)\1", r"\1", word)


def _in_a_row(said, there):
    """Letters of a name of more words that he says one after another, each perhaps garbled: "lúd bonus" = Loot Bonus, "elekal traps" =
    Electrical Traps. 0 when he does not. (7 Days to Die: 5 more names found in 142 minutes, none of them wrong.)"""
    best = 0
    for i in range(len(said)):
        for j in range(len(there)):
            run = []
            for a, b in zip(said[i:], there[j:]):
                q = SequenceMatcher(None, a, b).ratio() if min(len(a), len(b)) >= 3 else 0
                if q < GARBLED:
                    break
                run.append((q, len(b)))
            if len(run) > 1 and max(run)[0] >= LIKE and sum(n for _, n in run) >= 8:
                best = max(best, sum(n for _, n in run))
    return best


def matches(said, written):
    """The written lines he talks about: the best one, more of them when they are equal. He says it by ear ("mechanikal part"), in his own
    case ("workbenchu")."""
    best, k = [], [_letters(_ear(plain(w))) for w in said]
    for r in written:
        words = re.findall(r"[a-z]{3,}", plain(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", r[0])))
        there = [_ear(w) for w in words if len(w) > 3]
        same = {t for t in there for w in k if len(w) >= 4 and (w == t or min(len(w), len(t)) >= 5 and SequenceMatcher(None, w, t).ratio() >= LIKE)}
        n = max(sum(map(len, same)), _in_a_row(k, [_ear(w) for w in words]))
        if n >= 6:
            best.append((n, r))
    most = max((n for n, _ in best), default=0)
    return [r for n, r in best if n == most]


def match(said, written):
    return next(iter(matches(said, written)), None)


def named(ws, text, most):
    """The words from where he names the text or starts to read it, at most so many seconds of them; the whole sentence when that comes at its
    end. "Bicykel, finulý, ó, konečne…" and the bicycle was seen close seven seconds later."""
    there = [_ear(t) for t in re.findall(r"[a-z]{3,}", plain(text))]
    like = lambda w: any(SequenceMatcher(None, _letters(_ear(plain(w))), t).ratio() >= GARBLED for t in there)
    i = next((i for i in range(len(ws)) if match([w["w"] for w in ws[i:i + 4]], [(text,)])), None)
    if i is None:
        return ws
    while i + 1 < len(ws) and not like(ws[i]["w"]):
        i += 1
    return [w for w in ws[i:] if w["e"] - ws[i]["s"] <= most] or ws[i:i + 1] if ws[-1]["e"] - ws[i]["s"] > most else ws


def mentioned(said, written):
    """[x0, y0, x1, y1] of the lines he has a word from, by ear and in his own case: "tých spajkov" = Wood Spikes Trap, "back pack" = Large
    Backpack. Enough for the camera not to stand on them, too little to come close to one (that is match)."""
    k = [_letters(_ear(plain(w))) for w in said]
    k = [w for w in k + [a + b for a, b in zip(k, k[1:]) if min(len(a), len(b)) >= 3] if len(w) >= 4]
    like = lambda w, t: w.startswith(t[:5]) or min(len(w), len(t)) >= 6 and SequenceMatcher(None, w, t).ratio() >= 0.75
    out = []
    for text, x, y, w, h in (r for r in written if r[0].strip()[:1] != "["):                                # not the help "[LEFT CLICK] to take"
        words = re.findall(r"[a-z]{4,}", plain(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)))
        there = {_ear(v) for t in words for v in (t, re.sub(r"i(?=[^aeiou]e)", "aj", t))}                     # spikes: "spajks"
        if any(len(t) >= 4 and like(a, t) for t in there for a in k):
            out.append([round(v, 3) for v in (x - w / 2, y - h / 2, x + w / 2, y + h / 2)])
    return out


def description(written):
    """The longest text of several lines under one another (what a thing does, a letter, a message): its lines, or []. Not at the edge,
    where games keep the tasks, and not the help "[LEFT CLICK] to inspect"."""
    groups = []
    for r in sorted((r for r in written if len(_letters(r[0])) >= LINE and 0.15 < r[1] < 0.85 and r[0].strip()[:1] != "["), key=lambda r: r[2]):
        g = next((g for g in groups if r[2] - g[-1][2] < 2.6 * r[4] and abs((r[1] - r[3] / 2) - (g[-1][1] - g[-1][3] / 2)) < 0.04), None)
        if g:
            g.append(r)
        else:
            groups.append([r])
    size = lambda g: sum(len(_letters(r[0])) for r in g)
    best = max(groups, key=size, default=[])
    return best if best and size(best) >= PROSE else []


def _spot(said, rows):
    """[x, y, how close, text] of what is worth seeing close: the thing he names or a description, letter or message that is open; or None."""
    hit, text = match(said, rows), description(rows)
    if not hit and not text:
        return None
    g = text if not hit or hit in text else [hit]
    x0, x1, y0, y1 = min(r[1] - r[3] / 2 for r in g), max(r[1] + r[3] / 2 for r in g), min(r[2] - r[4] / 2 for r in g), max(r[2] + r[4] / 2 for r in g)
    near = min(CLOSE[1], WIDE / (x1 - x0), WIDE / (y1 - y0)) if g is text else 2.0
    text = re.sub(r"^[\u2e80-\u9fff]+(?=[A-Za-z])", "", " ".join(r[0].strip() for r in ([hit] if hit else text)))[:80]       # an icon read as a Chinese letter
    return [round((x0 + x1) / 2, 3), round((y0 + y1) / 2, 3), round(near, 2), text] if near >= CLOSE[0] else None      # wider than that it can be read as it is


def _keys(take):
    """at(t, after=False) → (time, the game's picture) of the last key frame before t or the first one after it; None when there is none.
    The file stays open: starting ffmpeg for one frame of a 50 GB recording took 1.3 s, this takes 0.09 s."""
    import av
    import cv2
    c = av.open(take["path"])
    v, (x0, y0, x1, y1) = c.streams.video[0], (take.get("layout") or {}).get("game") or WHOLE
    zero = v.start_time or 0

    def at(t, after=False):
        try:
            c.seek(max(0, int(t / v.time_base)) + zero, stream=v, backward=not after)
            f = next(c.decode(v))
        except (av.error.FFmpegError, StopIteration):
            return None
        im = f.to_ndarray(format="bgr24")
        h, w = im.shape[:2]
        return f.time - float(zero * v.time_base), cv2.resize(im[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)], (SEE_W, SEE_H), interpolation=cv2.INTER_AREA)
    return at


def _rows(boxes):
    """Where the writing stands, as 18 numbers: bit x of number y = some is in that part of the screen (32 × 18 parts)."""
    rows = [0] * 18
    for x0, y0, x1, y1 in boxes:
        for y in range(y0 * 18 // SEE_H, min(17, y1 * 18 // SEE_H) + 1):
            rows[y] |= (2 << min(31, x1 * 32 // SEE_W)) - (1 << x0 * 32 // SEE_W)
    return rows


def look_at_text(takes, units, step=lambda f: None):
    """He talks and it is written on the screen → u["shown"] = [x, y, how close, text, from when it is there, until when at least]; False =
    looked at, nothing;
    u["menu"]: he has a menu open (None: no picture to tell); u["named"] = where the lines of a menu stand that he has a word from
    (mentioned): the camera window must not stand on them; u["taken"] = where there is any writing (_rows).
    Either he names the thing in an open menu, or a description, letter or message is open. In four finished videos of the owner this is
    the commonest effect (0.25–0.9 a minute, 2.6 s): the panel fills the picture and the camera goes away."""
    import cv2
    todo = sorted((u for u in units if "shown" not in u and u["e"] - u["s"] >= SEE_MIN and any(len(plain(w["w"])) >= 5 for w in u["words"])), key=lambda u: (u["take"], u["s"]))
    held, plain_shots, times, keys, known = np.zeros((18, 32)), 0, {}, {}, deque(maxlen=300)
    pages, where, later, sooner, found, menus, every = {}, {}, {}, {}, {}, set(), {}      # (recording, key frame) → its lines; sentence → its key frame, the one after it, those before
    cell = lambda x, y: (min(17, int(y * 18)), min(31, int(x * 32)))

    def read(k, im):
        nonlocal plain_shots
        if k in pages:
            return k
        boxes = [tuple(round(x * SEE_W / 800) for x in b) for b in _boxes(cv2.resize(im, (800, 450), interpolation=cv2.INTER_AREA), 448)]
        menu, every[k] = len(boxes) >= MENU, boxes
        if menu:
            menus.add(k)
            boxes = [b for b in _boxes(im) if b[2] - b[0] >= 1.8 * (b[3] - b[1])]                      # not the numbers and icons
        else:
            plain_shots += 1
            for c in {cell((b[0] + b[2]) / 2 / SEE_W, (b[1] + b[3]) / 2 / SEE_H) for b in boxes}:
                held[c] += 1
            boxes = [b for b in boxes if b[2] - b[0] >= 9 * (b[3] - b[1])]
        pages[k] = _written(im, boxes, known)
        for x in {_letters(r[0])[:16] for r in pages[k] if len(_letters(r[0])) >= LINE}:
            times.setdefault(x, []).append(k)
        return k
    for i, u in enumerate(todo):
        step(i / len(todo))
        if u["take"] not in keys:
            keys[u["take"]] = _keys(takes[u["take"]])
        t, im = keys[u["take"]](u["e"]) or (-1e9, None)
        if t < u["s"] - OLD:
            continue
        where[u["id"]] = read((u["take"], t), im)
        while u["e"] - u["s"] > SEEN + 2 and t > u["s"]:                       # a long sentence: the picture may have changed since he named it
            got = keys[u["take"]](t - 0.5)
            if not got or got[0] >= t:
                break
            t, im = got
            sooner.setdefault(u["id"], []).append(read((u["take"], t), im))
        t, im = where[u["id"]] in menus and keys[u["take"]](u["e"] + 0.01, after=True) or (1e9, None)
        if t < u["e"] + OLD:                                                   # what he opens while he talks: "napíšem door, hej, iron door"
            later[u["id"]] = read((u["take"], t), im)
    always = lambda x, y: held[cell(x, y)] >= max(3, HUD_SEEN * plain_shots)   # bars, tasks: not what he talks about
    again = lambda x: sum(1 for a, b in zip([("", 0.0)] + times.get(x, []), times.get(x, [])) if a[0] != b[0] or b[1] - a[1] > 60)

    def lines(k):
        rows = [r for r in pages.get(k, []) if again(_letters(r[0])[:16]) < 3]
        text = description(rows)                                               # a task or a letter opens where "press E" is all the time
        return [r for r in rows if r in text or not always(r[1], r[2])]
    for u in todo:
        said, k, k2, spot, there = [w["w"] for w in u["words"]], where.get(u["id"]), later.get(u["id"]), None, None
        for q in [k, *sooner.get(u["id"], [])]:
            ws = u["words"] if q == k else [w for w in u["words"] if abs(w["s"] - q[1]) < OLD]                # an older picture only when he names it then
            row = match([w["w"] for w in ws], lines(q))
            spot = _spot([w["w"] for w in ws], lines(q)) if row or q == k else None
            if spot:
                told = named(ws, spot[3], SEEN)
                there = _since(takes[u["take"]], keys[u["take"]], q[1], told[-1]["e"], spot)
                if not there or there[0] > told[-1]["e"]:                                                    # he named it and opened it later: at the end of the sentence
                    there = _since(takes[u["take"]], keys[u["take"]], q[1], u["e"], spot) if q == k else None
                if there and row and there[0] - OLD < told[0]["s"] < there[0]:                               # it came up between two key frames: when exactly?
                    there = _came(takes[u["take"]], keys[u["take"]], max(told[0]["s"] - 0.3, there[0] - OLD), there[0], there[0] + 0.2, row) or there[0], there[1]
            if there:
                break
        if not there and k2:                                                   # of a line in a list and the title that came with a click the one that came first
            came = [(t, *_spot(said, [r])) for r in matches(said, lines(k2)) if (t := _came(takes[u["take"]], keys[u["take"]], k[1], k2[1], u["e"], r)) and _spot(said, [r])]
            there, spot = ((min(came)[0], k2[1]), min(came)[1:]) if came else (None, None)
        if there:
            found[u["id"]] = [*spot, *(round(t, 2) for t in there)]
    for u in todo:                                                             # only when all of it is done: a stopped search starts again
        k = where.get(u["id"])
        u["shown"], u["menu"] = found.get(u["id"], False), k in menus if k else None
        if u["menu"]:
            u["named"] = next(filter(None, (mentioned([w["w"] for w in u["words"]], lines(x)) for x in (k, later.get(u["id"])))), [])
            u["taken"] = _rows(every[k])
    return len(found)


def _around(im, spot):
    """The place with this writing as a small grey picture."""
    x, y = int(min(0.85, max(0.15, spot[0])) * SEE_W), int(min(0.85, max(0.15, spot[1])) * SEE_H)
    return im[max(0, y - 100):y + 100:4, max(0, x - 180):x + 180:4].astype(np.float32).mean(2).ravel()


def _came(take, key, start, seen, end, line):
    """From when this line, read first after the sentence, is there; None when it was not by the end of it. Exact frames, a second each: only for a thing he named."""
    _, x, y, w, h = line
    cut = lambda im: im[int((y - h / 2) * SEE_H):int((y + h / 2) * SEE_H) + 1, int((x - w / 2) * SEE_W):int((x + w / 2) * SEE_W) + 1].astype(np.float32).mean(2).ravel()
    now, lo, hi = cut(key(seen + 0.01)[1]), start, end - 0.2

    def there(t):
        im = view(take["path"], (take.get("layout") or {}).get("game") or WHOLE, t, SEE_W, SEE_H)
        return im is not None and _alike(now, cut(im)) >= 0.6
    if not there(hi):
        return None
    while hi - lo > 0.3:
        t = (lo + hi) / 2
        lo, hi = (lo, t) if there(t) else (t, hi)
    return hi


def _since(take, key, t, end, spot):
    """(from when the writing seen at t is on the screen without a break, until when at least); None when it goes away before the words end.
    Key frames are a few seconds apart: what is the same in two of them is taken as there in between; where the next one is without it, the
    exact picture at the end of the words decides."""
    cut = lambda got: got and _around(got[1], spot)
    now, seen, after = cut(key(t + 0.01)), t, key(end + 0.3, after=True)
    same = lambda b: b is not None and _alike(now, b) >= 0.6
    if not same(cut(after)):
        im = view(take["path"], (take.get("layout") or {}).get("game") or WHOLE, end + 0.3, SEE_W, SEE_H)
        if im is None or not same(_around(im, spot)):
            return None
        after = end + 0.3, im
    while t > end - SEEN:
        before = key(t - 0.5)
        if not before or before[0] >= t or not same(cut(before)):
            break
        t = before[0]
    return t, max(after[0], seen)


SEEN = 3.5            # s: how much of the sentence the text is shown for (director.SHOW)
