"""What is in the picture: the whole frame is the game, or the recording also holds the webcam (half / half side by
side or top / bottom). Found automatically: a border between camera and game is a
straight edge that stays in the same place for the whole recording, while game and face move. Then the vision
model says which part is the real-life camera and whether the game is Fortnite. Cached per recording."""
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from . import ai, media

FULL = {"type": "full", "game": [0.0, 0.0, 1.0, 1.0], "cam": None}
W, H = 320, 180


def _frames(path, dur, n=40):
    out = []
    for t in np.linspace(dur * 0.05, dur * 0.95, n):
        p = subprocess.run([media.ffmpeg_exe(), "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                            "-vf", f"scale={W}:{H},format=gray", "-f", "rawvideo", "-"],
                           capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
        if len(p.stdout) == W * H:
            out.append(np.frombuffer(p.stdout, np.uint8).reshape(H, W).astype(np.float32))
    return np.array(out)


def _boundaries(f):
    """Boundary strength between neighbour pixels: pixels on the same side of a camera/game border change
    together over time, across the border they don't (1 - temporal correlation). Works even where both sides
    have the same colour, unlike edges."""
    z = f - f.mean(0)
    s = z.std(0)
    z = z / np.maximum(s, 1e-3)
    still = s < 3                                   # static pixels (HUD, black bars) say nothing
    bx = 1 - (z[:, :, 1:] * z[:, :, :-1]).mean(0)
    bx[still[:, 1:] | still[:, :-1]] = 0
    by = 1 - (z[:, 1:, :] * z[:, :-1, :]).mean(0)
    by[still[1:, :] | still[:-1, :]] = 0
    return bx, by


def _run(v, thr=0.6):
    """Longest run of pixels along a line above thr: (length share, start, end)."""
    best, cur, start, bs = 0, 0, 0, 0
    for i, x in enumerate(v):
        if x >= thr:
            if cur == 0:
                start = i
            cur += 1
            if cur > best:
                best, bs = cur, start
        else:
            cur = 0
    return best / len(v), bs / len(v), (bs + best) / len(v)


def _step(f, axis):
    """Split where activity / brightness jumps along one straight line (a dark, almost still webcam next to the
    game has no motion to correlate, but the jump is sharp). Position share or None. Measured: dual screen ≥ 0.8
    in all row bands at the same column, full game ≤ 0.15."""
    act = f.std(0) + 0.15 * f.mean(0)
    if axis:
        act = act.T
    n = act.shape[1]
    hits = []
    for b in np.array_split(act, 6, axis=0):
        c = b.mean(0)
        s = np.zeros(n)
        for x in range(int(n * 0.2), int(n * 0.8)):
            lo, hi = c[x - 8:x].mean(), c[x:x + 8].mean()
            s[x] = abs(lo - hi) / (max(lo, hi) + 1)
        hits.append((s.max(), int(s.argmax())))
    xs = sorted(x for v, x in hits if v > 0.5)
    for x in xs:
        if sum(abs(x - y) <= 3 for y in xs) >= 4:
            return round(x / n, 3)
    return None


def split(f):
    """Half / half split (side by side or top / bottom) from the boundary map, or None."""
    bx, by = _boundaries(f)
    m = int(W * 0.25)
    cl, cx = max((_run(bx[:, x])[0], x) for x in range(m, W - 1 - m))
    m = int(H * 0.25)
    rl, ry = max((_run(by[y, :])[0], y) for y in range(m, H - 1 - m))
    # measured: a real split ≥ 0.35 of its length, plain gameplay ≤ 0.1
    if cl >= 0.25 and cl >= rl:
        X = (cx + 1) / W
        return {"type": "split_v", "parts": [[0, 0, X, 1], [X, 0, 1, 1]]}
    if rl >= 0.25:
        Y = (ry + 1) / H
        return {"type": "split_h", "parts": [[0, 0, 1, Y], [0, Y, 1, 1]]}
    X = _step(f, 0)
    if X:
        return {"type": "split_v", "parts": [[0, 0, X, 1], [X, 0, 1, 1]]}
    Y = _step(f, 1)
    if Y:
        return {"type": "split_h", "parts": [[0, 0, 1, Y], [0, Y, 1, 1]]}
    return None


FACE_MODEL = Path(__file__).resolve().parent.parent / "data" / "models" / "face_detection_yunet_2023mar.onnx"


def _faces(path, dur, n=24):
    """Face centres and widths (shares of the frame) in n frames. YuNet: measured 24/24 frames on a dark, green-lit
    corner webcam where the classic Haar detector found 4/24."""
    import cv2
    det = cv2.FaceDetectorYN.create(str(FACE_MODEL), "", (960, 540), 0.6)
    out = []
    for t in np.linspace(dur * 0.05, dur * 0.95, n):
        p = subprocess.run([media.ffmpeg_exe(), "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                            "-vf", "scale=960:540", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"],
                           capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
        if len(p.stdout) != 960 * 540 * 3:
            continue
        _, fs = det.detect(np.frombuffer(p.stdout, np.uint8).reshape(540, 960, 3))
        out.append([((x[0] + x[2] / 2) / 960, (x[1] + x[3] / 2) / 540, x[2] / 960) for x in (fs if fs is not None else [])])
    return out


def _edge(profile, lo, hi):
    """Strongest jump of a 1-D activity profile between lo and hi: (strength 0–1, index)."""
    best = (0.0, None)
    for x in range(max(6, lo), min(len(profile) - 6, hi)):
        a, b = profile[x - 6:x].mean(), profile[x:x + 6].mean()
        best = max(best, (abs(a - b) / (max(a, b) + 1), x))
    return best


def corner(path, dur, f):
    """A small webcam window in a corner: a face that stays in one corner in most frames (game characters move
    around, a minimap has no face); its inner edges are where activity / brightness jumps next to the face.
    Box (shares) or None."""
    if not FACE_MODEL.exists():
        return None
    try:
        faces = _faces(path, dur)
    except (ImportError, AttributeError):
        return None
    if len(faces) < 8:
        return None
    best = None
    for cx, cy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        inside = [[p for p in fr if abs(p[0] - cx) < 0.45 and abs(p[1] - cy) < 0.45 and p[2] < 0.2] for fr in faces]
        share = sum(1 for fr in inside if fr) / len(faces)
        if share >= 0.5 and (best is None or share > best[0]):
            pts = [p for fr in inside for p in fr]
            best = (share, cx, cy, *(float(np.median([p[k] for p in pts])) for k in range(3)))
    if not best:
        return None
    _, cx, cy, fx, fy, fw = best
    act = f.std(0) + 0.15 * f.mean(0)
    rows = slice(max(0, int((fy - fw) * H)), int((fy + fw) * H) + 1)        # a band through the face: inside the window
    cols = slice(max(0, int((fx - fw) * W)), int((fx + fw) * W) + 1)
    px, py = act[rows].mean(0), act[:, cols].mean(1)
    fx0, fx1, fy0, fy1 = int((fx - fw) * W), int((fx + fw) * W), int((fy - 0.8 * fw * 16 / 9) * H), int((fy + 0.8 * fw * 16 / 9) * H)
    sx, X = _edge(px, fx1, int(W * 0.6)) if cx == 0 else _edge(px, int(W * 0.4), fx0)
    sy, Y = _edge(py, fy1, int(H * 0.65)) if cy == 0 else _edge(py, int(H * 0.35), fy0)
    if X is None or Y is None or min(sx, sy) < 0.2:           # measured on test windows: ≥ 0.3; no clear edge → not sure
        return None
    x0, x1 = (0.0, X / W) if cx == 0 else (X / W, 1.0)
    y0, y1 = (0.0, Y / H) if cy == 0 else (Y / H, 1.0)
    return [round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)]


MANUAL = {"cam_left": ("split_v", [0, 0, 0.5, 1], [0.5, 0, 1, 1]), "cam_right": ("split_v", [0.5, 0, 1, 1], [0, 0, 0.5, 1]),
          "cam_top": ("split_h", [0, 0, 1, 0.5], [0, 0.5, 1, 1]), "cam_bottom": ("split_h", [0, 0.5, 1, 1], [0, 0, 1, 0.5]),
          "full": ("full", None, [0, 0, 1, 1])}


def apply(auto, choice):
    """The user's choice from the setup screen wins over the automatic detection (game name stays detected)."""
    if choice not in MANUAL:
        return auto
    typ, cam, game = MANUAL[choice]
    return dict(auto, type=typ, cam=cam, game=game)


FN_WORDS = re.compile(r"fortnite|forťák|\bstorm|bouř|búrk|\bzón|shield|štít|slurp|chug|battle ?bus|victory|royale|"
                      r"\bskin|lobby|reboot|\bkruh|medkit|bandáž|v-?bucks|battle ?pass|emote|tanečk", re.I)


def game_from_words(lay, words):
    """The small vision model mixes games up (7 Days to Die → "Fortnite", Fortnite → "other"); what the player
    says is more reliable: Fortnite talk has ~6 Fortnite words per 1000, other games < 1. Too little talk → keep."""
    if len(words) < 300:
        return lay
    hits = sum(1 for w in words if FN_WORDS.search(w["w"]))
    return dict(lay, game_name="fortnite" if hits * 1000 / len(words) >= 2.5 else "other")


def cached(path):
    old = media.cache_path(path, "layout2.json")
    return media.cache_path(path, "layout3.json").exists() or \
        (old.exists() and json.loads(old.read_text()).get("type") != "full")


def detect(path, log=print, use_ai=True):
    cp = media.cache_path(path, "layout3.json")        # v3: + webcam window in a corner
    if cp.exists():
        return json.loads(cp.read_text())
    old = media.cache_path(path, "layout2.json")      # earlier detection: a found split stays, "full" gets the corner check
    if old.exists():
        d = json.loads(old.read_text())
        if d.get("type") != "full":
            cp.write_text(json.dumps(d))
            return d
    dur = float(media.probe(path)["duration"])
    f = _frames(path, dur)
    if len(f) < 8:
        return dict(FULL, game_name="unknown")
    g = split(f)
    out = dict(FULL)
    shot = cp.with_name(cp.stem + "_frame.jpg")
    media.thumbnail(path, dur * 0.5, str(shot), 640)
    if g:
        a, b = g["parts"]
        cam, game = (a, b) if (_is_cam(shot, a, use_ai) or 0) > (_is_cam(shot, b, use_ai) or 0) else (b, a)
        out = {"type": g["type"], "game": game, "cam": cam}
    else:
        box = corner(path, dur, f)
        if box:
            out = {"type": "corner", "game": [0.0, 0.0, 1.0, 1.0], "cam": box}
    out["game_name"] = "fortnite" if use_ai and ai.mmproj() and ai.sig(_ask(shot, out["game"],
        "Is this a screenshot of the video game Fortnite (cartoon style, Fortnite HUD)? Answer no for any other game.")
        or 0, 1) > 0.7 else "other"
    shot.unlink(missing_ok=True)
    cp.write_text(json.dumps(out))
    log(f"Obraz: {dict(full='celá hra', split_v='kamera + hra vedle sebe', split_h='kamera + hra nad sebou', corner='kamera v rohu')[out['type']]}"
        f" · hra: {'Fortnite' if out['game_name'] == 'fortnite' else 'jiná'}")
    return out


def _ask(shot, box, q):
    from PIL import Image
    im = Image.open(shot)
    w, h = im.size
    part = shot.with_name(shot.stem + "_q.jpg")
    im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))).save(part, quality=90)
    lo = ai.see_en(part, q)
    part.unlink(missing_ok=True)
    return lo


def _is_cam(shot, box, use_ai):
    """Log-odds that this part of the frame is a real-life webcam."""
    if not (use_ai and ai.mmproj()):
        return None
    from PIL import Image
    im = Image.open(shot)
    w, h = im.size
    crop = shot.with_name(shot.stem + "_part.jpg")
    im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))).save(crop, quality=90)
    lo = ai.see_en(crop, "Is this a real-life webcam video of a person (not a video game)?")
    crop.unlink(missing_ok=True)
    return lo
