"""The cut → a video file. It is rendered in small pieces, two at a time; a piece that has not changed since the last render is not
rendered again, so a stopped render goes on and a small change in the cut takes only a moment."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import textwrap
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path

import numpy as np

from .. import ff
from ..brain import picture
from ..cut import timeline as T
from ..cut.presets import RATE, REST, halves
from ..paths import NO_WINDOW, read_json, replace, write_json
from ..settings import AUDIO_BITRATE, FPS, LUFS, SR, W, H

STEPS = RATE // FPS                               # rows of a move in one picture of the video
NEXT = 4.0                                        # s: a pause between two clips up to this long is read through rather than jumped over
ZT, OT = "it", "if(isnan(t),0,t)"                 # time inside zoompan / inside overlay (t is not a number while a filter starts)


def ease(t0, d, var=ZT):
    return f"(1-pow(1-clip(({var}-{t0:.3f})/{d:.3f},0,1),3))"


def _way(p):
    """How far a zoom is: along the curve of a preset (a share for every picture), or fast at first and slower at the end."""
    if not p.get("way"):
        return ease(max(0.0, p["t"]), p["d"])
    steps = [(i, b - a) for i, (a, b) in enumerate(zip(p["way"], p["way"][1:])) if b != a]
    return "(" + "+".join(f"{d:.3f}*clip(({ZT}-{max(0.0, p['t']) + i / FPS:.3f})*{FPS},0,1)" for i, d in steps) + ")"


FRIGHT, WAYS = 13, (((0.7, "sin", 71), (0.3, "sin", 113)), ((0.7, "cos", 53), (0.3, "sin", 97)))      # px at 1080p to every side, in how fast waves


def fright(xs, var, k):
    """(x, y) of how the camera window shakes in its place while he screams, px, 0 otherwise; xs: [{t, d}], s of the clip."""
    on = "+".join(f"between({var},{s['t']:.3f},{s['t'] + s['d']:.3f})" for s in xs)
    return [f"{FRIGHT * k:.1f}*({on})*(" + "+".join(f"{a}*{f}({var}*{v})" for a, f, v in way) + ")" for way in WAYS]


def jumps(m, n):
    """The same shake for a clip of n pictures as [(picture, (x, y) px at 1080p)], still right before and after each scream: keyframes of the Premiere project."""
    out = {}
    for s in m.get("fright", []):
        a, b = max(0, ceil(s["t"] * FPS)), min(n - 1, int((s["t"] + s["d"]) * FPS))
        out |= {k: (0.0, 0.0) for k in (a - 1, b + 1) if 0 <= k < n and k not in out}
        out |= {k: tuple(FRIGHT * sum(c * getattr(np, f)(k / FPS * v) for c, f, v in way) for way in WAYS) for k in range(a, b + 1)}
    return sorted(out.items())


def camera(m, w, h):
    """Zooms, looks at a place, shakes: one zoompan, computed for every frame."""
    base = m.get("base", 1.0)
    (x0, y0) = m.get("at", (0.5, 0.5))
    z, cx, cy, sx, sy = [f"{base:.4f}"], [f"{x0}"], [f"{y0}"], ["0"], ["0"]
    if m.get("push"):
        z.append(f"{m['push']:.5f}*{ZT}")
    z += [f"{p['z'] - base:.4f}*{_way(p)}" + (f"*lt({ZT},{p['until']:.3f})" if "until" in p else "") for p in m.get("punch", [])]
    if m.get("trans") == "whip" and not m.get("move"):
        z.append(f"0.32*pow(1-clip({ZT}/0.22,0,1),2)")
    for f in m.get("focus", []):
        on = f"{ease(f['t'], 0.25)}*(1-{ease(f['t'] + 0.25 + f['hold'], 0.25)})"
        z.append(f"{f['z'] - base:.3f}*{on}")
        cx.append(f"{f['x'] - 0.5:.3f}*{on}")
        cy.append(f"{f['y'] - 0.5:.3f}*{on}")
    for s in [s for s in m.get("shake", []) if not s.get("move")]:
        a, on = s["a"] * w / W, f"gte({ZT},{s['t']:.3f})*exp(-({ZT}-{s['t']:.3f})*9)"
        sx.append(f"{a:.1f}*{on}*sin(({ZT}-{s['t']:.3f})*71)")
        sy.append(f"{a * 0.7:.1f}*{on}*cos(({ZT}-{s['t']:.3f})*53)")
    if len(z) == 1 and len(sx) == 1:                       # nothing moves: a fixed framing is done by the scaling, sharper and much faster
        return ""
    return (f",zoompan=z='max(1,({'+'.join(z)}))':d=1:s={w}x{h}:fps={FPS}:"
            f"x='clip(iw*({'+'.join(cx)})-iw/zoom/2+{'+'.join(sx)},0,iw-iw/zoom)':"
            f"y='clip(ih*({'+'.join(cy)})-ih/zoom/2+{'+'.join(sy)},0,ih-ih/zoom)',unsharp=5:5:0.5")


# The owner's Premiere effect "Drop Shadow" on everything that lies over the game, twice, so that it stands out: (opacity, distance, softness) as in Premiere,
# black, 135°. The first falls to the right and down, the second is soft all around. Both his preset's way (80 %, 30, 40) they were a black stripe on one side,
# and a camera in the right bottom corner had none to be seen.
SHADOWS, ROUND = ((0.65, 20, 40), (0.6, 0, 60)), 80          # at 1080p; px of room for them around the thing


def shade(alpha, k):
    """The shadows of a thing as one black layer; alpha: 0–1 with ROUND * k around the thing."""
    import cv2
    light = np.ones_like(alpha)
    for opacity, distance, softness in SHADOWS:
        d = distance / 2 ** 0.5 * k
        light *= 1 - opacity * cv2.GaussianBlur(cv2.warpAffine(alpha, np.float32([[1, 0, d], [0, 1, d]]), alpha.shape[::-1]), (0, 0), softness / 2.5 * k)
    return 1 - light


def shadowed(folder, k, size, path=None, edges=(False,) * 4):
    """A PNG of the picture made this big (None: only the shadow of a rectangle, for a video) with its shadow around it.
    edges: whether the rectangle touches the left, top, right and bottom end of the video; its shadow goes on there, else it would fade out before the end."""
    from PIL import Image
    (w, h), m = size, round(ROUND * k)
    f = Path(folder) / f"s_{hashlib.sha1(f'{ff.key(path) if path else 0}{w}x{h}@{k:.3f}{edges}{SHADOWS}'.encode()).hexdigest()[:12]}.png"
    if f.exists():
        return f, m
    thing, (x0, y0, x1, y1) = np.zeros((h + 2 * m, w + 2 * m, 4), np.float32), (0 if e else m for e in edges)
    thing[y0:h + 2 * m - y1, x0:w + 2 * m - x1] = np.asarray(Image.open(path).convert("RGBA").resize((w, h), Image.LANCZOS), np.float32) / 255 if path else (0, 0, 0, 1)
    a = thing[..., 3]
    s = shade(a, k)
    if not path:
        a[:] = 0
    all_ = a + s * (1 - a)
    rgb = np.where(all_[..., None] > 0, thing[..., :3] * a[..., None] / np.maximum(all_, 1e-6)[..., None], 0)
    part = f.with_suffix(".part.png")
    Image.fromarray((np.dstack([rgb, all_]) * 255 + 0.5).astype(np.uint8)).save(part, compress_level=1)
    replace(part, f)
    return f, m


def _crop(b):
    return f"crop=iw*{b[2] - b[0]:.4f}:ih*{b[3] - b[1]:.4f}:iw*{b[0]:.4f}:ih*{b[1]:.4f}"


def _narrow(c):
    """The part of the camera that is seen in its window over the game."""
    x0, y0, x1, y1 = c["cam_box"]
    off = c["pip"].get("sides", 0) * (x1 - x0)
    return x0 + off, y0, x1 - off, y1


LOOK = {"slowmo": "eq=contrast=1.08:saturation=1.25", "freeze": "eq=saturation=1.35:contrast=1.1,vignette=PI/5"}


def sources(c, takes):
    """(the clip as it can be shown, (file, from, to) of its picture, the same of the camera over it when that is a file of its own)"""
    take = takes.get(c.get("take")) or {}
    main = c.get("path") or take["path"], c["src_in"], c["src_out"]
    if c.get("shot") not in ("pip", "cam") or not take.get("cams"):
        return c, main, None
    at = picture.camera(take, *main[1:])
    if not at:                                                  # the user made the clip longer than the camera was recorded
        return {**c, "shot": "game"}, main, None
    cam = at[0], at[2], at[2] + main[2] - main[1]
    return (c, cam, None) if c["shot"] == "cam" else (c, main, cam)


def shot(c, i, w, h, src, a=None, shadow=None, since=0.0, cam=None):
    """The filter of one clip: [src] → [v{i}], exactly c["frames"] frames. a: where it starts in an input shared with other clips;
    shadow: (input, margin) of the camera window's shadow; since: only a later part of the clip, its motion has run for so long; cam: (src, a) of a
    camera that is a file of its own."""
    n, kind = c["frames"], c.get("shot")
    begin = lambda src, a: (f"[{src}]" + (f"trim=start={a:.3f}:end={a + c['src_out'] - c['src_in'] + 0.2:.3f}," if a is not None else "") +
                            (f"trim=end_frame=1,loop=loop={n}:size=1,setpts=N/{FPS}/TB" if c["kind"] == "freeze" else f"setpts=(PTS-STARTPTS)/{c['speed']}"))
    f = begin(src, a)
    if kind == "pip":
        f = f"{begin(*cam)}[k{i}];{f}" if cam else f"{f},split[g{i}][k{i}];[g{i}]null"
    if kind:
        f += "," + _crop(c["cam_box"] if kind == "cam" else c["game_box"])
    move, still, (x, y) = camera(c["motion"], w, h), c["motion"].get("base", 1.0), c["motion"].get("at", (0.5, 0.5))
    if since:
        move = re.sub(rf"\b{ZT}\b", f"({ZT}+{since:.3f})", move)
    if not move and still != 1:                                # only the part that is seen is made bigger
        f += f",crop='trunc(iw/{still}/2)*2':'trunc(ih/{still}/2)*2':'clip(iw*{x}-ow/2,0,iw-ow)':'clip(ih*{y}-oh/2,0,ih-oh)'"
    f += f",fps={FPS},scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,format=yuv420p" + move
    if c["kind"] in LOOK:
        f += "," + LOOK[c["kind"]]
    for x in c.get("fx", []):
        if x["type"] == "glitch":
            a, on = x["t"] / c["speed"], int(14 * w / W)
            en = f"enable='between(t,{a:.2f},{a + 0.28:.2f})'"
            f += f",rgbashift=rh=-{on}:bh={on}:{en},noise=alls=45:allf=t:{en}"
    trans = c["motion"].get("trans")
    if not since and (trans == "whip" and not c["motion"].get("move") or c["kind"] == "freeze"):
        f += ",fade=t=in:st=0:d=0.12:color=white"
    elif trans == "rewind":
        f += ",gblur=sigma=18:enable='lt(t,0.12)',fade=t=in:st=0:d=0.15:color=black"
    if kind == "pip":
        p = c["pip"]
        cw, b = max(2, int(w * p["cam_w"]) // 2 * 2), max(2, int(4 * w / W)) if p.get("cam_border") else 0
        edge = f",pad=iw+{2 * b}:ih+{2 * b}:{b}:{b}:white" if b else ""
        x, y, under = f"min(max(0,{int(p['cam_x'] * w)}),W-{{}})", f"min(max(0,{int(p['cam_y'] * h)}),H-{{}})", f"m{i}"
        if c["motion"].get("fright"):                               # the window with its shadow, the game under it stands
            x, y = (f"{at}+{by}" for at, by in zip((x, y), fright(c["motion"]["fright"], f"({OT}+{since:.3f})", w / W)))
        f += f"[m{i}];[k{i}]{_crop(_narrow(c))},fps={FPS},scale={cw}:-2{edge}[s{i}];"
        if shadow:
            n0, m = shadow
            f += f"[m{i}][{n0}:v]overlay='{x.format(f'(w-{2 * m})')}-{m}':'{y.format(f'(h-{2 * m})')}-{m}'[u{i}];"
            under = f"u{i}"
        f += f"[{under}][s{i}]overlay='{x.format('w')}':'{y.format('h')}'"
    return f + f",setsar=1,tpad=stop_mode=clone:stop={n},trim=end_frame={n}[v{i}]"


def _fit(iw, ih, w=0, h=0):
    """Both sides even when one is given, the way ffmpeg rounds them."""
    return (w, max(2, round(w * ih / iw / 2) * 2)) if w else (max(2, round(h * iw / ih / 2) * 2), h)


def size(o, k):
    """How big a picture is over the video, px."""
    if o["type"] == "vmeme":
        v = ff.probe(o["path"])["video"]
        dims = v["w"], v["h"]
    else:
        from PIL import Image
        with Image.open(o["path"]) as im:
            dims = im.size
    if o.get("box"):
        return _fit(*dims, w=max(2, int(o["box"][2] * W * k) // 2 * 2))
    return _fit(*dims, h=int((760 if o.get("middle") else {"vmeme": 420, "photo": 560}.get(o["type"], 620)) * k) // 2 * 2)


def place(o, k, w, h, big):
    """The middle of a picture in the video, px."""
    pw, ph = big
    if o.get("box"):
        return o["box"][0] * w + pw / 2, o["box"][1] * h + ph / 2
    if o["type"] == "vmeme" and not o.get("middle"):
        return w - 50 * k - pw / 2, h - 150 * k - ph / 2
    if o["type"] == "photo" and not o.get("middle"):
        return w - 40 * k - pw / 2, 110 * k + ph / 2
    return w / 2, h / 2 - 30 * k


def _turned(d):
    return np.array([[np.cos(np.radians(d)), -np.sin(np.radians(d))], [np.sin(np.radians(d)), np.cos(np.radians(d))]])


def _ways(rows, base, tw, th, w, h, step=6, most=24):
    """[(matrix, how much)]: a moving thing lies in one picture several times through itself, step px apart: a fast move is blurred the way a camera
    with an open shutter sees it (the presets say 360°). rows: how it lies from the beginning to the end of the picture; base: its middle at rest."""
    r = np.array(rows)
    way = np.ptp(r, 0)
    far = max(way[0] * w, way[1] * h, way[2] * tw / 2, way[3] * th / 2, np.radians(max(way[4], way[6])) * max(tw, th) / 2)
    many = int(np.clip(np.ceil(far / step), 1, most))
    at, out = np.linspace(0, len(r) - 1, many) if many > 1 else [(len(r) - 1) / 2], []
    for dx, dy, sx, sy, turn, there, skew, axis in zip(*(np.interp(at, range(len(r)), r[:, c]) for c in range(8))):
        m = _turned(turn) @ _turned(-axis) @ [[1, -np.tan(np.radians(skew))], [0, 1]] @ _turned(axis) @ np.diag([sx, sy])
        out.append((np.column_stack([m, np.array([base[0] + dx * w, base[1] + dy * h]) - m @ [tw / 2, th / 2]]), there / many))
    return out


def _laid(rows, base, tw, th, w, h):
    """(_ways, (left, top, right, bottom)): where in the picture it is; None when nothing of it is seen."""
    maps = _ways(rows, base, tw, th, w, h)
    ends = np.concatenate([m[:, :2] @ [[0, tw, 0, tw], [0, 0, th, th]] + m[:, 2:] for m, _ in maps], 1)
    x0, y0 = (int(x) for x in np.clip(np.floor(ends.min(1)), 0, [w, h]))
    x1, y1 = (int(x) for x in np.clip(np.ceil(ends.max(1)), 0, [w, h]))
    return (maps, (x0, y0, x1, y1)) if x1 > x0 and y1 > y0 else None


def swing(c, takes, first, rows, w, h, folder, shadow=None, films=None):
    """The file with the pictures of a clip from `first` on, moved as a whole the way rows say; beyond its edges it goes on mirrored, as in the presets.
    shadow: (file, margin) of its camera window's shadow; films: see film()."""
    n, since = min(-(-(len(rows) - 1) // STEPS), c["frames"] - first), first / FPS
    part, *read = sources(T.part(c, since, since + n / FPS), takes)
    part["motion"], read = {**c["motion"], "trans": None}, [x for x in read if x]
    graph = shot(part, 0, w, h, "0:v", None, shadow and (len(read), shadow[1]), since, ("1:v", None) if len(read) > 1 else None) + ";[v0]scale=in_color_matrix=bt709:in_range=tv,format=bgr24[out]"
    what = json.dumps([*([ff.key(f), a, b] for f, a, b in read), graph, rows, w, h, "swing1"])
    out = Path(folder) / f"s_{hashlib.sha1(what.encode()).hexdigest()[:12]}.mp4"

    def make():
        import cv2
        if out.exists():
            return
        raw = ff.run(["-v", "error", *(y for f, a, b in read for y in ("-ss", f"{a:.3f}", "-t", f"{b - a + 0.2:.3f}", "-i", f)), *(["-i", shadow[0]] if shadow else []),
                      "-filter_complex", graph, "-map", "[out]", "-f", "rawvideo", "-"]).stdout

        def draw(i):
            r = [rows[min(i * STEPS + s, len(rows) - 1)] for s in range(STEPS + 1)]
            pic, far = pics[i], len(_ways(r, (w / 2, h / 2), w, h, w, h, 6, 999))
            less = 1 if far < 16 else 2 if far < 48 else 4                      # what flies fast is a smear: drawn small, so that it has no steps in it
            size = w // less, h // less
            small, total = cv2.resize(pic, size, interpolation=cv2.INTER_AREA) if less > 1 else pic, np.zeros((size[1], size[0], 3), np.float32)
            maps = _ways(r, (size[0] / 2, size[1] / 2), *size, *size, 6 / less, 64)
            for m, _ in maps:
                cv2.accumulate(cv2.warpAffine(small, m, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101), total)
            return cv2.resize(np.clip(total / len(maps) + 0.5, 0, 255).astype(np.uint8), (w, h), interpolation=cv2.INTER_LINEAR).tobytes()
        pics, part_file = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3), out.with_suffix(".part.mp4")
        with ThreadPoolExecutor(4) as ex:
            moved = b"".join(ex.map(draw, range(len(pics))))
        p = subprocess.run(ff._cmd(["-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", FPS, "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", 8, "-y", part_file]), input=moved, capture_output=True, creationflags=NO_WINDOW)
        if p.returncode:
            raise RuntimeError(f"Přechod se nepovedlo připravit: {p.stderr.decode('utf-8', 'replace')[-300:]}")
        replace(part_file, out)
    if films is None:
        make()
    else:
        films[str(out)] = make
    return out


def film(o, folder, k, w, h, moves, films=None):
    """(file, left, top): a see-through video of how this picture comes, stays and goes, its shadow with it, as big as the place it needs.
    films: {file: what makes it}; then it is only noted there, for the moment it is needed."""
    big, n = size(o, k), max(2, round((o["t1"] - o["t0"]) * FPS))
    m, moving = round(ROUND * k), o["type"] == "vmeme"
    half = lambda x: x if len(x) <= n * STEPS // 2 else [x[round(i)] for i in np.linspace(0, len(x) - 1, n * STEPS // 2)]        # a very short one moves faster
    comes, goes = ([tuple(r) for r in half(moves.get(x) or [])] for x in o.get("move") or (None, None))              # a saved cut has lists
    base = [round(c - s / 2) + s / 2 for c, s in zip(place(o, k, w, h, big), big)]           # on whole pixels: it stays sharp

    def rows(i):
        """How it lies from the beginning to the end of picture i."""
        at = [(i * STEPS + s, len(goes) - (n - i) * STEPS + s) for s in range(STEPS + 1)]
        return tuple(comes[a] if a < len(comes) else REST if b < 0 else goes[b] for a, b in at if b < len(goes) or not goes)
    laid = {r: _laid(r, base, big[0] + 2 * m, big[1] + 2 * m, w, h) for r in {rows(i) for i in range(n)}}
    boxes = np.array([x[1] for x in laid.values() if x] or [(0, 0, 2, 2)])
    (x0, y0), (x1, y1) = (int(v) // 2 * 2 for v in boxes[:, :2].min(0)), (int(v + 1) // 2 * 2 for v in boxes[:, 2:].max(0))      # even: the colours are half as fine
    what = json.dumps([ff.key(o["path"]), big, base, n, o.get("off", 0) if moving else 0, comes, goes, w, h, "film1", SHADOWS])
    out = Path(folder) / f"s_{hashlib.sha1(what.encode()).hexdigest()[:12]}.mov"

    def make():
        import cv2
        if out.exists():
            return
        still = cv2.imdecode(np.fromfile(shadowed(folder, k, big, None if moving else o["path"])[0], np.uint8), cv2.IMREAD_UNCHANGED).astype(np.float32)
        still[..., :3] *= still[..., 3:] / 255                                   # a sum of see-through things must know how much each of them is there
        still, err, part = (still + 0.5).astype(np.uint8), tempfile.TemporaryFile(), out.with_suffix(".part.mov")

        def draw(r, pic):
            full = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
            if laid[r]:
                thing, (maps, (a, b, c, d)) = still, laid[r]
                if pic is not None:
                    thing = still.copy()
                    thing[m:m + big[1], m:m + big[0], :3], thing[m:m + big[1], m:m + big[0], 3] = pic, 255
                total = np.zeros((d - b, c - a, 4), np.float32)
                for t, there in maps:
                    total += cv2.warpAffine(thing, t - [[0, 0, a], [0, 0, b]], (c - a, d - b), flags=cv2.INTER_LINEAR) * np.float32(there)
                total[..., :3] /= np.maximum(total[..., 3:], 1) / 255
                full[b - y0:d - y0, a - x0:c - x0] = np.clip(total + 0.5, 0, 255)
            return full.tobytes()
        src = moving and subprocess.Popen(ff._cmd(["-v", "error", "-ss", f"{o.get('off', 0):.2f}", "-i", o["path"], "-vf", f"fps={FPS},scale={big[0]}:{big[1]},setsar=1",
                                                   "-frames:v", n, "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]),
                                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        p = subprocess.Popen(ff._cmd(["-v", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{x1 - x0}x{y1 - y0}", "-r", FPS, "-i", "-", "-c:v", "qtrle", "-g", 999, "-pix_fmt", "argb", "-y", part]),
                             stdin=subprocess.PIPE, stdout=err, stderr=err, creationflags=NO_WINDOW)
        pic, last, now = None, None, None
        try:
            with ThreadPoolExecutor(4) as ex:
                for i in range(0, n, 8):                                         # eight pictures in the memory at once
                    todo = []
                    for q in range(i, min(n, i + 8)):
                        raw = src.stdout.read(3 * big[0] * big[1]) if src else b""
                        pic = np.frombuffer(raw, np.uint8).reshape(big[1], big[0], 3) if len(raw) == 3 * big[0] * big[1] else pic
                        r = rows(q)
                        if raw or r != last:
                            now, last = ex.submit(draw, r, pic), r
                        todo.append(now)
                    for x in todo:
                        p.stdin.write(x.result())
            p.stdin.close()
        except OSError:                                                          # the encoder has ended: it says why
            pass
        finally:
            if src:
                src.kill()
                src.stdout.close()
                src.wait()
        if p.wait():
            err.seek(0)
            raise RuntimeError(f"Obrázek {o.get('title')} se nepovedlo připravit: {err.read().decode('utf-8', 'replace')[-300:]}")
        replace(part, out)
    if films is None:
        make()
    else:
        films[str(out)] = make
    return out, x0, y0


# ---------------------------------------------------------------- text (ASS subtitles)
_COLS = "Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, " \
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
# style: (size, colour, outline colour, shadow colour, spacing, border style, outline, shadow, alignment, margins l r v, how it comes in, upper case)
STYLES = {
    "cap": (84, "00FFFFFF", "00000000", "80000000", 1, 1, 6, 2, 2, (80, 80, 140), r"\fscx85\fscy85\t(0,80,\fscx100\fscy100)", False),
    "punch": (132, "00FFFFFF", "00000000", "96000000", 2, 1, 9, 5, 2, (80, 80, 190), r"\frz-3\fscx40\fscy40\t(0,110,\fscx118\fscy118)\t(110,190,\fscx100\fscy100)\fad(0,120)", True),
    "tag": (64, "00FFFFFF", "000000E0", "00000000", 6, 3, 14, 0, 7, (60, 60, 50), r"\fad(80,80)", True),
    "freeze": (120, "0000E5FF", "00000000", "96000000", 3, 1, 10, 6, 5, (80, 80, 80), r"\fscx30\fscy30\frz6\t(0,140,\fscx112\fscy112\frz-2)\t(140,240,\fscx100\fscy100\frz0)", True),
    "title": (76, "00FFFFFF", "00FF2D8B", "00000000", 3, 3, 18, 0, 1, (70, 70, 90), r"\fad(120,200)\move(-500,990,70,990,0,260)", True),
    "wasted": (190, "002020C8", "00000000", "64000000", 6, 1, 8, 6, 5, (80, 80, 80), r"\fad(250,200)\fscx120\fscy120\t(0,600,\fscx100\fscy100)", True),
    "passed": (120, "0000B4F0", "00000000", "64000000", 4, 1, 7, 5, 5, (80, 80, 120), r"\fad(150,250)\fscx60\fscy60\t(0,180,\fscx105\fscy105)\t(180,300,\fscx100\fscy100)", True),
    "respect": (70, "00FFFFFF", "00000000", "64000000", 3, 1, 5, 4, 5, (80, 80, 0), r"\fad(200,250)\pos(960,640)", True),
    "say": (126, "00FFFFFF", "00000000", "00000000", 1, 1, 2, 0, 5, (80, 80, 0), r"\fnImpact\b0\fad(60,80)", True),               # his own text, as in his finished videos
    "nick": (70, "00FFFFFF", "00FFD200", "00000000", 4, 1, 0, 0, 7, (0, 0, 0), "", True),
}


LINE = 26                         # letters of the user's own text in one line
# the same two shadows for writing: px to the right and down (one of no distance would not be drawn at all), blur, transparency. The letters above them are
# seen by 1/255: of quite invisible ones only the outlines cast a shadow, and it could be read as a second text
SHADES = [(max(0.1, round(d / 2 ** 0.5, 1)), s / 2.5, f"{round(255 * (1 - o)):02X}") for o, d, s in SHADOWS]


def _bgr(c):
    return f"&H{c[5:7]}{c[3:5]}{c[1:3]}&"


def _card(x, shades):
    """A co-player's card in the colours of his channel; slides in at the bottom left."""
    w, h = 720, 150
    mv = lambda dx, dy: rf"\an7\move({dx - 820},{800 + dy},{80 + dx},{800 + dy},0,240)\fad(0,300)\bord0\shad0"
    name, sub = _safe(x["text"]).upper(), _safe(x.get("sub") or "")
    return [*(rf"{{{mv(d, d)}\p1\blur{blur}\1c&H000000&\1a&H{a}&}}m 0 0 l {w} 0 {w} {h} 0 {h}" for d, blur, a in shades),
            rf"{{{mv(0, 0)}\p1\1c{_bgr(x['panel'])}\1a&H08&}}m 0 0 l {w} 0 {w} {h} 0 {h}",
            rf"{{{mv(0, 0)}\p1\blur40\1c{_bgr(x.get('blend') or x['panel'])}\1a&H30&}}m {w // 2} 20 l {w - 20} 20 {w - 20} {h - 20} {w // 2} {h - 20}",
            rf"{{{mv(0, 0)}\p1\1c{_bgr(x['bar'])}}}m 0 0 l 14 0 14 {h} 0 {h}",
            rf"{{{mv(34, 20)}\p1\blur1\1c{_bgr(x['bar'])}}}m 22 0 l 58 0 38 44 64 44 10 108 26 58 0 58",
            rf"{{{mv(130, 18)}\fs70\bord9\blur12\3c{_bgr(x['glow'])}\1a&HFF&}}{name}",
            rf"{{{mv(130, 18)}\fs70\bord2\blur1\3c{_bgr(x['glow'])}\1c&HFFF4F8&}}{name}",
            rf"{{{mv(132, 96)}\fs34\1c{_bgr(x['bar'])}}}{sub}"]


def _safe(s):
    return s.replace("{", "(").replace("}", ")").replace("\\", "/").replace("\n", " ")


def _paint(m):
    """ffmpeg paints writing as if every video had the colours of old television (BT.601), so red came out orange: the colour that ends up right in ours."""
    b, g, r = (int(m[2][i:i + 2], 16) for i in (0, 2, 4))
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    r, b = y + 1.402 / 1.5748 * (r - y), y + 1.772 / 1.8556 * (b - y)
    return m[1] + "".join(f"{round(min(255, max(0, x))):02X}" for x in (b, (y - 0.299 * r - 0.114 * b) / 0.587, r))


def subtitles(texts, font, shades=SHADES):
    """ASS file of [(from, to, item)] in seconds."""
    stamp = lambda t: f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
    out = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]", "Format: " + _COLS]
    for name, (size, col, edge, back, space, border, line, shadow, align, (ml, mr, mv), _, _) in STYLES.items():
        out.append(f"Style: {name},{font},{size},&H{col},&H00FFFFFF,&H{edge},&H{back},-1,0,0,0,100,100,{space},0,{border},{line},{shadow},{align},{ml},{mr},{mv},1")
    out += ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for a, b, x in texts:
        st = STYLES.get(x["style"], STYLES["cap"])
        if x["style"] == "nick":
            lines = _card(x, shades)
        else:
            s = _safe(x["text"])
            s = s.upper() if st[11] else s
            tags = st[10] + (rf"\pos({W // 2},{round(x['y'] * H)})" if "y" in x else "")
            if x["style"] == "say":
                s = r"\N".join(textwrap.wrap(s, LINE))
            if x["style"] == "punch" and " " in s:                                       # the last word in yellow
                head, _, tail = s.rpartition(" ")
                s = head + r" {\c&H0000E5FF&}" + tail
            lines = [*("{" + tags + rf"\1a&HFE&\3a&HFF&\4c&H000000&\4a&H{a}&\xshad{d}\yshad{d}\blur{blur}" + "}" + s for d, blur, a in shades), "{" + tags + "}" + s]
        out += [f"Dialogue: {i},{stamp(max(0, a))},{stamp(max(0, b))},{x['style'] if x['style'] in STYLES else 'cap'},,0,0,0,,{ln}" for i, ln in enumerate(lines)]
    return re.sub(r"(&H(?:[0-9A-Fa-f]{2})?)([0-9A-Fa-f]{6})(?![0-9A-Fa-f])", _paint, "\n".join(out) + "\n")


def font_of(lib):
    """(name, folder) of the first heavy font of the pack; a thin one cannot be read over the game: then the one of Windows."""
    fonts = [f for f in (lib or {}).get("fonts", []) if re.search(r"black|heavy|bold", Path(f).name, re.I) and Path(f).is_file()]
    if not fonts:
        return "Arial Black", None
    try:
        from PIL import ImageFont
        return ImageFont.truetype(fonts[0]).getname()[0], str(Path(fonts[0]).parent)       # the real family name, not the file's
    except OSError:
        return "Arial Black", None


# ---------------------------------------------------------------- pieces
def pieces(clips):
    """Up to 10 clips / 25 s each. The borders depend on the clips themselves, so a change early in the video
    does not move all the later borders (and the finished pieces can be used again)."""
    out = [[]]
    for c in clips:
        if out[-1] and (len(out[-1]) >= 10 or sum(x["frames"] for x in out[-1]) > 25 * FPS or
                        len(out[-1]) >= 4 and zlib.crc32(f"{c['take']}{c['src_in']}".encode()) % 5 == 0):
            out.append([])
        out[-1].append(c)
    return out


def _esc(p):
    return str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"\'\''")       # an apostrophe leaves the quotes, goes in escaped and comes back


def piece(cs, tl, takes, w, h, font, fonts, folder, films=None):
    """(ffmpeg inputs, filter graph) of one piece; the text goes to a file named by its content. films: see film()."""
    inputs, g, runs = [], [], []
    off, end = T.t0(cs[0]), T.t1(cs[-1])
    k = h / H
    seen = [sources(c, takes) for c in cs]
    cs, last = [c for c, *_ in seen], {}
    for i, c in enumerate(cs):                              # clips that go on in the recording are read once: each opening and way to the place costs seconds
        for name, what in zip((f"r{i}", f"c{i}"), seen[i][1:]):
            if not what:
                continue
            (path, a, b), still, r = what, c["kind"] == "freeze", last.get(what[0])
            if r and not still and 0 <= round(a - r[2], 3) < NEXT:
                r[2] = b
                r[3].append((name, a))
            else:
                last[path] = [path, a, -1e9 if still else b, [(name, a)]]
                runs.append(last[path])
    shades, under = [], {}                                                               # under the camera windows, each size once
    for i, c in enumerate(cs):
        if c.get("shot") == "pip":
            v, (x0, y0, x1, y1) = ff.probe((seen[i][2] or seen[i][1])[0])["video"], _narrow(c)
            b = 2 * max(2, int(4 * w / W)) if c["pip"].get("cam_border") else 0
            wide, high = _fit(v["w"] * (x1 - x0), v["h"] * (y1 - y0), w=max(2, int(w * c["pip"]["cam_w"]) // 2 * 2))
            wide, high = wide + b, high + b
            x, y = (min(max(0, int(c["pip"][a] * full)), full - side) for a, full, side in (("cam_x", w, wide), ("cam_y", h, high)))          # as in shot()
            f, m = shadowed(folder, k, (wide, high), None, (x <= 2, y <= 2, x + wide >= w - 2, y + high >= h - 2))
            shades += [f] * (f not in shades)
            under[i] = len(runs) + shades.index(f), m
    src = {}
    for r, (path, a, b, who) in enumerate(runs):
        inputs += ["-ss", f"{a:.3f}", "-t", f"{max(0.0, b - a) + 0.2:.3f}", "-i", path]             # no Quick Sync decoding: it hung with ~10 inputs
        if len(who) > 1:
            g.append(f"[{r}:v]split={len(who)}" + "".join(f"[{name}]" for name, _ in who))
        src.update({name: (name, at - a) if len(who) > 1 else (f"{r}:v", None) for name, at in who})
    g += [shot(c, i, w, h, *src[f"r{i}"], under.get(i), cam=src.get(f"c{i}")) for i, c in enumerate(cs)]
    inputs += [y for f in shades for y in ("-i", f)]
    # whole pictures, not seconds: a third of a second was a millionth shorter here than in a move, which then came one picture late (a flash in the middle of a cut)
    whole = f"settb=1/{FPS},setpts"
    g.append("".join(f"[v{i}]" for i in range(len(cs))) + f"concat=n={len(cs)}:v=1:a=0,{whole}=N[cat]")
    cur, n = "cat", len(runs) + len(shades)
    moves, after = tl.get("moves") or {}, {a["id"]: b for a, b in zip(tl.get("clips") or cs, (tl.get("clips") or cs)[1:])}
    for i, c in enumerate(cs):                              # the whole picture moves: a hit, the way out to the next scene, the way in from the last one
        ways = [(round(s["t"] * FPS), s["move"]) for s in c["motion"].get("shake", []) if s.get("move")]
        for x, half in ((after.get(c["id"]), 0), (c, 1)):
            if x and x["motion"].get("trans") == "whip" and x["motion"].get("move"):
                name = halves(x["motion"]["move"])[half]
                ways.append((0 if half else c["frames"] - (len(moves.get(name) or []) - 1) // STEPS, name))
        for first, name in ways:
            if name in moves and 0 <= first < c["frames"] - 1:
                f = swing(c, takes, first, moves[name], w, h, folder, (shades[under[i][0] - len(runs)], under[i][1]) if i in under else None, films)
                inputs += ["-threads", 1, "-i", f]                                      # a few pictures: a decoder with eight threads would only take memory
                g.append(f"[{n}:v]{whole}=N+{c['start'] - cs[0]['start'] + first}[p{n}];[{cur}][p{n}]overlay=eof_action=pass[o{n}]")
                cur, n = f"o{n}", n + 1
    here = [(x["t0"] - off, x["t1"] - off, x) for x in tl["items"] if x["t1"] > off and x["t0"] < end]
    for j, (a, b, x) in enumerate(x for x in here if x[2]["type"] == "look" and x[2]["style"] != "none"):
        on = f"enable='between(t,{max(0, a):.3f},{b:.3f})'"
        g.append(f"[{cur}]" + (f"hue=s=0:{on},eq=brightness=-0.04:contrast=1.12:{on}" if x["style"] == "gray" else f"eq=contrast=1.25:saturation=1.5:{on}") + f"[l{j}]")
        cur = f"l{j}"
    for a, b, x in here:
        if x["type"] in T.PICTURES:
            (f, left, top), at = film(x, folder, k, w, h, moves, films), round(a * FPS)
            inputs += (["-ss", f"{(-at - 0.5) / FPS:.4f}"] if at < 0 else []) + ["-i", f]                # half a picture earlier: exactly the one that follows
            g.append(f"[{n}:v]scale=out_color_matrix=bt709:out_range=tv,format=yuva420p,{whole}=N+{max(0, at)}[p{n}];[{cur}][p{n}]overlay={left}:{top}:eof_action=pass[o{n}]")
            cur, n = f"o{n}", n + 1
    texts = [x for x in here if x[2]["type"] == "text"]
    if texts:
        body = subtitles([(round(a, 2), round(b, 2), x) for a, b, x in texts], font)
        f = folder / f"t_{hashlib.sha1(body.encode()).hexdigest()[:12]}.ass"
        f.write_text(body, encoding="utf-8-sig")
        g.append(f"[{cur}]ass='{_esc(f)}'" + (f":fontsdir='{_esc(fonts)}'" if fonts else "") + "[out]")
    else:
        g.append(f"[{cur}]null[out]")
    return [str(x) for x in inputs], ";".join(g)


BLACK = "blackdetect=d=0.4:pix_th=0.06,metadata=print:file=-"        # costs nothing here; reading the finished 6 GB again for it took 3 minutes


def _dark(txt, frames):
    """[[from, to], …] in seconds of the piece. Black that lasts to its end has no end written."""
    out = []
    for what, t in re.findall(r"lavfi\.black_(start|end)=([\d.]+)", txt):
        if what == "start":
            out.append([float(t), frames / FPS])
        elif out:
            out[-1][1] = float(t)
    return out


def black(video):
    """[(from, to), …]: black places of a finished video at least 0.4 s long, as the pieces saw them while they were made."""
    d, out = read_json(_parts(video)) or {}, []
    for name, at in sorted(d.get("parts", {}).items(), key=lambda x: x[1]):
        for a, b in d.get("black", {}).get(name, []):
            a, b = a + at / FPS, b + at / FPS
            if out and a - out[-1][1] < 1.5 / FPS:                                      # goes on from the piece before
                out[-1][1] = b
            else:
                out.append([a, b])
    return [(a, b) for a, b in out if b - a >= 0.4]


def _encode(jobs, progress, log, films):
    """Runs the missing pieces, two at once. One that fails is tried again alone (memory, a busy graphics card)."""
    todo, live, done, tried = [j for j in jobs if not j[0].exists()], [], 0, set()
    total, at_once, every = len(todo), 2, sum(j[2] for j in jobs)
    ready, per = every - sum(j[2] for j in todo), []                                         # frames; bytes of one in the finished pieces
    if total < len(jobs):
        log(f"Z minulého renderu použiju {len(jobs) - total} z {len(jobs)} hotových částí.")
    progress(ready / every, "Vyrábím obraz")                                                 # the time left counts only the rest
    try:
        while todo or live:
            while todo and len(live) < at_once:
                f, args, frames = todo.pop(0)
                for a in args:                                                          # its memes, while the other piece is being encoded
                    films.get(str(a), lambda: None)()
                err = tempfile.TemporaryFile()
                part = f.with_suffix(".part.mp4")
                live.append((ff.start(args + ["-frames:v", frames, "-y", part], err), (f, args, frames), part, err))
            time.sleep(0.15)
            for x in list(live):
                p, job, part, err = x
                if p.poll() is None:
                    continue
                live.remove(x)
                whole = p.returncode == 0 and part.exists() and part.stat().st_size > 1000 and ff.pictures(part) == job[2]        # once in a long while one picture was missing
                if whole:
                    err.seek(0)
                    write_json(job[0].with_suffix(".json"), _dark(err.read().decode("utf-8", "replace"), job[2]))
                    replace(part, job[0])
                    done, ready = done + 1, ready + job[2]
                    per.append(job[0].stat().st_size / job[2])
                elif job[0] not in tried:
                    tried.add(job[0])
                    todo.insert(0, job)
                    at_once = 1
                    log(f"Část {jobs.index(job) + 1} se nepovedla, zkouším ji znovu samostatně.", "warn")
                else:
                    err.seek(0)
                    raise RuntimeError(f"Render části {jobs.index(job) + 1} selhal: {err.read().decode('utf-8', 'replace')[-800:].strip() or ('nemá všechny snímky' if p.returncode == 0 else 'bez hlášení')}")
                err.close()
            begun = sum(min(n, part.stat().st_size / per[-1]) for _, (_, _, n), part, _ in live if part.exists()) if per else 0
            progress((ready + begun) / every, f"Část {len(jobs) - total + done} z {len(jobs)}")
    finally:
        for p, *_ in live:                                                              # stopped or failed: nothing stays running
            p.kill()
            p.wait()


def _parts(video):
    return Path(video).with_suffix(".parts.json")


def _us(n):
    """The microsecond picture n starts in, rounded up: a seek never lands before it, and pieces joined at such times never drift."""
    return -(-n * 10 ** 6 // FPS)


def _again(jobs, video):
    """A finished video is its pieces one after another, each starting with a whole picture. The pieces themselves are deleted (they are
    as big as the video), so those that have not changed are copied back out of it: seconds instead of minutes of encoding."""
    d = read_json(_parts(video)) or {}
    if not Path(video).is_file() or d.get("key") != ff.key(video):
        return
    for f, _, frames in jobs:
        if f.name in d["parts"] and not f.exists():
            part = f.with_suffix(".part.mp4")
            ff.run(["-ss", f"{_us(d['parts'][f.name]) / 1e6:.6f}", "-i", video, "-map", "0:v", "-frames:v", frames, "-c", "copy", "-y", part], check=False)
            at = ff.times(part) if part.exists() and part.stat().st_size > 1000 else []
            if len(at) == frames and at[0] == 0 and abs(at[-1] - (frames - 1) / FPS) < 1e-3:   # 0.01 s off in every piece made the picture 0.9 s shorter than the sound
                write_json(f.with_suffix(".json"), d.get("black", {}).get(f.name, []))
                replace(part, f)
            else:                                                    # not exactly the piece: it is encoded again
                part.unlink(missing_ok=True)


def loudness(pcm):
    """One even gain to the wanted loudness and a limiter for the few peaks that do not fit under the ceiling (0.08 % of the samples).
    loudnorm quietly turns to another mode when they do not: its gain moved between 7.8 and 12.8 dB in one video, 30 times slower."""
    gain, f = 0.0, "anull"
    for _ in range(2):                                                                  # the limiter takes a little away: measured again with it
        txt = ff.run(pcm + ["-af", f + ",ebur128=framelog=quiet", "-f", "null", "-"]).stderr.decode("utf-8", "replace")
        now = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", txt)[-1])
        if now <= -69:                                                                  # silence: nothing to measure
            return "anull"
        gain += LUFS - now
        f = f"volume={gain:.2f}dB,alimiter=limit=0.84:attack=5:release=50:level=disabled:latency=1"
    return f


def render(tl, takes, opts, lib, folder, sound, out, progress, log, preview=False, last=None):
    """folder keeps the finished pieces. The file `out` appears only when it is whole. last: a finished video to take unchanged pieces from
    (else the one `out` replaces)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    takes = {t["id"]: t for t in takes}
    h = 720 if preview else opts["res"]
    w = h * 16 // 9
    need, free = T.seconds(tl) / 60 * (0.08 if preview else 0.23 * (h / 1080) ** 2) * 2.2 + 0.5, shutil.disk_usage(folder).free / 1e9
    if free < need:
        raise RuntimeError(f"Málo místa na disku: render potřebuje asi {need:.0f} GB, volných je {free:.0f} GB.")
    enc = ff.encoder(opts["encoder"])
    (font, fonts), quality = font_of(lib), ff.encode_args(enc, not preview, opts["bitrate"])
    jobs, films = [], {}
    for cs in pieces(tl["clips"]):
        inputs, graph = piece(cs, tl, takes, w, h, font, fonts, folder, films)
        frames = sum(c["frames"] for c in cs)
        name = hashlib.sha1(json.dumps([inputs, graph, quality, frames, [Path(p).name if Path(p).parent == folder else ff.key(p) for i, p in zip(inputs, inputs[1:]) if i == "-i"]], default=str).encode()).hexdigest()[:16]
        script = folder / f"g_{name}.txt"
        script.write_text(f"{graph.removesuffix('[out]')},{BLACK}[out]", encoding="utf-8")
        jobs.append((folder / f"p_{name}.mp4", inputs + ["-/filter_complex", script, "-map", "[out]", "-an", *quality], frames))
    used = {j[0].name for j in jobs}
    for f in folder.glob("p_*.mp4"):                                                    # pieces of older versions of the cut
        if f.name not in used:
            f.unlink(missing_ok=True)
            f.with_suffix(".json").unlink(missing_ok=True)
    pcm, track, err = ["-f", "f32le", "-ar", SR, "-ac", 2, "-i", sound], folder / "sound.m4a", tempfile.TemporaryFile()
    aac = ff.start([*pcm, "-af", loudness(pcm), "-c:a", "aac", "-b:a", "160k" if preview else AUDIO_BITRATE, "-y", track], err)
    try:                                                                                # one core for minutes: the picture is made meanwhile
        _again(jobs, last or out)
        _encode(jobs, lambda f, m: progress(0.95 * f, m), log, films)
        while aac.poll() is None:
            progress(0.95, "Dokončuju zvuk")
            time.sleep(0.15)
        if aac.returncode:
            err.seek(0)
            raise RuntimeError(f"Zvuk videa se nepovedlo uložit: {err.read().decode('utf-8', 'replace')[-800:].strip()}")
    finally:
        aac.kill()
        aac.wait()
        err.close()
    progress(0.96, "Skládám výsledný soubor")
    starts, at, parts = {}, 0, folder / "list.txt"
    for f, _, frames in jobs:
        starts[f.name], at = at, at + frames
    parts.write_text("".join(f"file '{f.as_posix().replace("'", r"'\''")}'\nduration {(_us(starts[f.name] + n) - _us(starts[f.name])) / 1e6:.6f}\n" for f, _, n in jobs), encoding="utf-8")
    out = Path(out)
    tmp = out.with_suffix(".part.mp4")
    for _ in range(2):
        ff.run(["-f", "concat", "-safe", 0, "-i", parts, "-i", track, "-map", "0:v", "-map", "1:a", "-c", "copy", "-shortest", "-movflags", "+faststart", "-y", tmp])
        if ff.pictures(tmp) == at:
            break
    else:
        log(f"Ve videu je {ff.pictures(tmp)} snímků místo {at}, na okamžik se v něm může zastavit obraz.", "warn")
    track.unlink()
    replace(tmp, out, lambda: progress(0.98, f"Nové video je hotové, ale {out.name} má otevřené jiný program. Zavři přehrávač, ať ho můžu vyměnit."))
    write_json(_parts(out), {"key": ff.key(out), "parts": starts, "black": {j[0].name: d for j in jobs if (d := read_json(j[0].with_suffix(".json")))}})
    for f in [x for what in ("g_*.txt", "t_*.ass", "s_*.png", "s_*.mov", "s_*.mp4") for x in folder.glob(what)] + ([] if preview else [x for j in jobs for x in (j[0], j[0].with_suffix(".json"))]):
        f.unlink(missing_ok=True)
    return str(out)
