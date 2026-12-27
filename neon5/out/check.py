"""The program watches its own video, so the user does not have to: length, size, loudness, black holes, whether every meme can
really be seen and every player card read. Problems are reported, nothing is changed."""
import re
from pathlib import Path

import numpy as np

from .. import ff
from ..brain import picture
from ..cut import timeline as T
from ..paths import mmss
from ..settings import LUFS
from . import render

SEEN, SEEN_LOW, SEEN_GAIN = 0.85, 0.7, 0.2      # a picture found in the frame: 0.96–1.0 where it is, up to 0.76 where it is not
SEEN_VIDEO = 0.78                                # a video meme: 0.85–0.98 where it is, up to 0.72 elsewhere


def seen(frame, pic):
    """How well the picture is found in the frame (0–1), at the sizes the render uses."""
    import cv2
    fr, im = (cv2.imdecode(np.fromfile(str(f), np.uint8), m) for f, m in ((frame, cv2.IMREAD_GRAYSCALE), (pic, cv2.IMREAD_UNCHANGED)))
    if fr is None or im is None:
        return 0.0
    solid, share = None, 1.0
    if im.ndim == 3 and im.shape[2] == 4:                       # a sticker: only its opaque part (the rest shows the game)
        ys, xs = np.where(im[..., 3] > 250)
        if len(ys):                                             # a figure in the middle of a big empty picture is smaller than the picture
            share = (xs.max() + 1 - xs.min()) / im.shape[1]
            im = im[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        solid = (im[..., 3] > 250).astype(np.uint8)
        im, solid = im[..., :3], None if solid.mean() > 0.98 else solid
    h, w = im.shape[:2]                                         # without its white frame
    inside = np.s_[int(h * 0.06):h - int(h * 0.06), int(w * 0.06):w - int(w * 0.06)]
    im, solid = im[inside], None if solid is None else solid[inside]
    im = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im

    def found(w):
        size = int(w), int(im.shape[0] * w / im.shape[1])
        if not 12 <= size[1] < fr.shape[0]:
            return 0.0
        small = cv2.resize(im, size, interpolation=cv2.INTER_AREA)
        if solid is None:
            return float(cv2.minMaxLoc(cv2.matchTemplate(fr, small, cv2.TM_CCOEFF_NORMED))[1])
        # a figure without a background was compared with the game shining through around it: "cannot be seen" of one that was
        m = cv2.matchTemplate(fr, small, cv2.TM_CCOEFF_NORMED, mask=cv2.resize(solid, size, interpolation=cv2.INTER_NEAREST))
        return float(np.nan_to_num(m, nan=0.0, posinf=0.0, neginf=0.0).max())
    sizes = {w: found(w) for w in np.linspace(0.12, 0.6, 17) * fr.shape[1] * share}
    step, near = 0.03 * fr.shape[1] * share, sorted(sizes, key=sizes.get)[-3:]           # a drawing two pixels off in size matched only 0.55
    return max([*sizes.values(), *(found(w + k * step / 8) for w in near for k in range(-4, 5) if k)])


def check(out, tl, takes, folder, preview, progress=lambda f, m="": None):
    """{duration, w, h, lufs, problems: [{t, what}]}"""
    folder, problems, by = Path(folder), [], {t["id"]: t for t in takes}
    folder.mkdir(parents=True, exist_ok=True)
    progress(0, "Měřím hlasitost")
    for f in folder.glob("*.jpg"):                              # frames of an older render must never be judged again
        f.unlink()
    info, want = ff.probe(out), T.seconds(tl)
    txt = ff.run(["-i", out, "-vn", "-af", "ebur128=framelog=quiet", "-f", "null", "-"], check=False).stderr.decode("utf-8", "replace")
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", txt)
    lufs = float(m[-1]) if m else None
    if abs(info["duration"] - want) > 0.1:                      # more and the picture leaves the sound
        problems.append((0, f"délka {info['duration']:.2f} s místo {want:.2f} s"))
    if not preview and lufs is not None and lufs > -60 and abs(lufs - LUFS) > 1.5:
        problems.append((0, f"hlasitost {lufs} LUFS místo {LUFS:.0f}"))
    progress(0.1, "Hledám černá místa")
    for a, b in render.black(out):
        c = T.clip_at(tl, (a + b) / 2)
        if a <= 0.5 or not c:
            continue
        src = c["src_in"] + ((a + b) / 2 - T.t0(c)) * c["speed"]
        g = ff.gray(by[c["take"]]["path"], src, picture.W, picture.H) if c["take"] in by else None
        if g is None or g.mean() >= 25:                       # dark in the recording too: that is the game, unless the camera beside it is gone as well
            problems.append((a, f"černý obraz {b - a:.1f} s"))
        elif picture.gone(g, by[c["take"]].get("layout") or {}):
            problems.append((a, f"v záznamu tu na chvíli zmizel obraz ({b - a:.1f} s), vyhoď tu větu na stránce Scény"))
    times = [T.t0(c) + c["frames"] / 60 for c in tl["clips"] if c.get("take") and c.get("shot") != "cam"]
    pics = [g for t in times[::max(1, len(times) // 30)] if (g := ff.gray(out, t, picture.W, picture.H)) is not None]
    if len(pics) >= 8 and picture._halves(np.array(pics, np.float32), whole=True):
        problems.append((0, "obraz je rozdělený na dvě půlky: kamera a hra zůstaly vedle sebe. Nastav, kde je v záznamu kamera, a sestříhej znovu"))
    pics = T.items(tl, "meme", "photo")
    for k, x in enumerate(pics):
        progress(0.4 + 0.3 * k / len(pics), "Kontroluju, že jsou memy vidět")
        t = (x["t0"] + x["t1"]) / 2
        f = ff.frame(out, t, folder / f"{x['id']}.jpg", 640)
        if not f:
            problems.append((t, f"{x['title']}: video tu nemá obraz"))
            continue
        s = seen(f, x["path"])
        if s < SEEN:
            g = ff.frame(out, max(0.0, x["t0"] - 2.5), folder / f"{x['id']}_before.jpg", 640)
            if not (s >= SEEN_LOW and g and s - seen(g, x["path"]) >= SEEN_GAIN):
                problems.append((t, f"{x['title']}: na obraze není vidět"))
    vids = T.items(tl, "vmeme")
    for k, x in enumerate(vids):                                # the same moment of the meme itself is looked for in the video
        progress(0.7 + 0.2 * k / len(vids), "Kontroluju video memy")
        t = (x["t0"] + x["t1"]) / 2
        f, own = ff.frame(out, t, folder / f"{x['id']}.jpg", 640), ff.frame(x["path"], x.get("off", 0) + t - x["t0"], folder / f"{x['id']}_own.jpg", 640)
        if f and own and seen(f, own) < SEEN_VIDEO:
            problems.append((t, f"{x['title']}: na obraze není vidět"))
    for x in [x for x in T.items(tl, "text") if x["style"] == "nick"]:
        t = min(x["t1"] - 0.2, x["t0"] + 1.0)
        f, name = ff.frame(out, t, folder / f"{x['id']}.jpg", 1280), re.sub(r"[^a-z0-9]", "", x["text"].lower())
        if f and name and not any(name[:8] in re.sub(r"[^a-z0-9]", "", s.lower()) for s, *_ in picture._read(f)):
            problems.append((t, f"vizitku {x['text']} nejde přečíst"))
    return {"duration": round(info["duration"], 2), "w": info["video"]["w"], "h": info["video"]["h"], "lufs": lufs,
            "problems": [{"t": round(t, 2), "what": f"{mmss(t)} {w}" if t else w} for t, w in sorted(problems)]}
