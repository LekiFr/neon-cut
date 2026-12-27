"""The cut as a project of Premiere Pro. The recording itself is cut on the timeline, not a finished video, and everything over it is an effect the user
knows and can change there: the camera window is Crop + Transform + two Drop Shadows, a meme comes and goes by the keyframes of his own preset, a whole
picture is moved by an adjustment layer, writing can be written over, music steps back under speech by keyframes of its volume. Premiere builds it itself: it opens the cut as XML of Final Cut Pro 7 and the script
premiere.jsx adds the effects. Without Premiere here only the XML is made, with the shadows as pictures; Premiere elsewhere or DaVinci Resolve opens it."""
import base64
import ctypes
import gzip
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import textwrap
import time
import zipfile
from math import ceil
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

import numpy as np

from .. import ff
from ..cut import timeline as T
from ..cut.presets import REST, halves
from ..paths import NO_WINDOW, PKG
from ..settings import FPS, SR, H, W
from . import mix, publish, render

RATE = f"<rate><timebase>{FPS}</timebase><ntsc>FALSE</ntsc></rate>"
TICKS = 254016000000                              # Premiere's units of time in a second
TRANSFORM, SHADOW = ["AE.ADBE Geometry2", "Transform"], ["AE.ADBE Drop Shadow", "Drop Shadow"]      # shortcut: found by its English name; another language of Premiere needs its own
SOFT = [["", SHADOW, {1: round(255 * o), 2: 135, 3: d, 4: s}] for o, d, s in render.SHADOWS]
POPS = {"cap": ((0, 85), (0.08, 100)), "punch": ((0, 40), (0.11, 118), (0.19, 100)), "freeze": ((0, 30), (0.14, 112), (0.24, 100)), "wasted": ((0, 120), (0.6, 100)),
        "passed": ((0, 60), (0.18, 105), (0.3, 100))}              # how writing grows, %, as in render.STYLES
WRITTEN = 60                                      # more texts than this are subtitles: they go in as pictures, a template for each would take minutes


# ---------------------------------------------------------------- the XML
def _par(name, value, keys=(), low=None, high=None, title=None):
    lim = "" if low is None else f"<valuemin>{low}</valuemin><valuemax>{high}</valuemax>"
    ks = "".join(f"<keyframe><when>{t}</when><value>{v}</value></keyframe>" for t, v in keys)
    return f'<parameter authoringApp="PremierePro"><parameterid>{name}</parameterid><name>{title or name}</name>{lim}<value>{value}</value>{ks}</parameter>'


def _effect(name, eid, kind, media, pars):
    return (f"<filter><effect><name>{name}</name><effectid>{eid}</effectid><effectcategory>{kind}</effectcategory><effecttype>{kind}</effecttype>"
            f"<mediatype>{media}</mediatype>{''.join(pars)}</effect></filter>")


def _xy(x, y):
    return f"<horiz>{x:.6f}</horiz><vert>{y:.6f}</vert>"


def _motion(size, scale, at=(W / 2, H / 2), anchor=None, keys=(), jumps=()):
    """scale: share of the source's own size; at: where in the video its point `anchor` lies, px; keys: [(frame of the clip's source, scale)], jumps: the same
    of how far from its place it is, px.
    Both are written as shares of the source's size from its middle, and Premiere adds the anchor to the place (measured in Premiere 14.3)."""
    sw, sh = size
    ax, ay = (a / full - 0.5 for a, full in zip(anchor or (sw / 2, sh / 2), size))
    place = lambda dx=0, dy=0: _xy((at[0] + dx - W / 2) / sw - ax, (at[1] + dy - H / 2) / sh - ay)
    return _effect("Basic Motion", "basic", "motion", "video", [
        _par("scale", round(100 * scale, 3), [(t, round(100 * v, 3)) for t, v in keys], 0, 1000, "Scale"),
        _par("rotation", 0, (), -8640, 8640, "Rotation"),
        _par("center", place(), [(t, place(*by)) for t, by in jumps], title="Center"),
        _par("centerOffset", _xy(ax, ay), title="Anchor Point")])


def _crop(box):
    x0, y0, x1, y1 = (round(100 * v, 3) for v in box)
    if (x0, y0, x1, y1) == (0, 0, 100, 100):
        return ""
    return _effect("Crop", "crop", "motion", "video", [_par(n, round(v, 3), (), 0, 100) for n, v in (("left", x0), ("right", 100 - x1), ("top", y0), ("bottom", 100 - y1))])


def _speed(v):
    return "" if v == 1 else _effect("Time Remap", "timeremap", "motion", "video", [
        _par("variablespeed", 0, (), 0, 1), _par("speed", round(100 * v, 3), (), -100000, 100000), _par("reverse", "FALSE"), _par("frameblending", "FALSE")])


def _volume(db, first=0, least=0.5):
    """How loud a clip is: dB, one number or one for each of its pictures; first: the picture of its file it begins with."""
    keys = _few(db, least) if np.ndim(db) else [(0, db)]
    keys = [(first + k, round(min(3.98, 10 ** (v / 20)), 5)) for k, v in keys]                  # 12 dB is the most the XML can say
    return _effect("Audio Levels", "audiolevels", "audiolevels", "audio", [_par("level", keys[0][1], keys if len({v for _, v in keys}) > 1 else (), 0, 3.98107, "Level")])


def _url(path):
    return "file://localhost/" + quote(str(Path(path).resolve()).replace("\\", "/"), safe="/")


def _rate(fps):
    whole = round(fps) or FPS
    return f"<rate><timebase>{whole}</timebase><ntsc>{'TRUE' if fps and abs(fps - whole) > 0.005 else 'FALSE'}</ntsc></rate>"


def _channels(path, k=0):
    import av
    try:
        with av.open(str(path)) as f:
            return min(2, f.streams.audio[k].codec_context.channels)
    except (av.error.FFmpegError, IndexError):
        return 0


def _file(path, known):
    """A file is described in full only where it is used for the first time."""
    if path in known:
        return f'<file id="{known[path]}"/>'
    known[path], i = f"file-{len(known) + 1}", ff.probe(path)
    v, n, video, sound = i["video"], "", "", ""
    if v:
        video = (f"<video><samplecharacteristics>{_rate(v.get('fps') or 0)}<width>{v['w']}</width><height>{v['h']}</height><pixelaspectratio>square</pixelaspectratio>"
                 "<fielddominance>none</fielddominance></samplecharacteristics></video>")
    if i["audio_streams"]:
        sound = "".join(f"<audio><samplecharacteristics><depth>16</depth><samplerate>{SR}</samplerate></samplecharacteristics><channelcount>{_channels(path, k)}</channelcount></audio>"
                        for k in range(i["audio_streams"]))
    fps = (v or {}).get("fps") or FPS
    if i["duration"]:
        n = f"<duration>{round(i['duration'] * fps)}</duration>"
    return f'<file id="{known[path]}"><name>{escape(Path(path).name)}</name><pathurl>{_url(path)}</pathurl>{_rate(fps)}{n}<media>{video}{sound}</media></file>'


# ---------------------------------------------------------------- where things are and how they move
def _lanes(xs):
    """What lies over each other in time goes to tracks of its own."""
    out = []
    for x in sorted(xs, key=lambda x: x["start"]):
        lane = next((lane for lane in out if lane[-1]["end"] <= x["start"]), None)
        if lane is None:
            out.append([x])
        else:
            lane.append(x)
    return out


def _fill(size, box, z=1.0, at=(0.5, 0.5)):
    """(scale, point of the source in the middle of the video) when this part of it fills the video, z times closer at the place `at` of it."""
    (sw, sh), (x0, y0, x1, y1) = size, box
    s = max(W / ((x1 - x0) * sw), H / ((y1 - y0) * sh))
    px, py = (min(max(a * full, full / 2 / z), full - full / 2 / z) for a, full in zip(at, (W, H)))
    return s * z, ((x0 + x1) / 2 * sw + (px - W / 2) / s, (y0 + y1) / 2 * sh + (py - H / 2) / s)


def _few(values, least):
    """[(index, value)]: as few of these lists of numbers as straight lines between them stay within `least` of all the others."""
    a, out, i, reach = np.asarray(values, float), [0], 0, 64
    a = a[:, None] if a.ndim == 1 else a
    while i < len(a) - 1:
        k = np.arange(1, min(reach, len(a) - 1 - i) + 1)[:, None]
        slope = (a[i + 1:i + 1 + len(k)] - a[i]) / k
        low, high = np.maximum.accumulate(slope - least / k), np.minimum.accumulate(slope + least / k)      # only between these a line from here stays close to all it passed
        if (low <= high).all() and len(k) < len(a) - 1 - i:
            reach *= 4
            continue
        i, reach = i + 1 + int(np.flatnonzero(((slope >= low) & (slope <= high)).all(1))[-1]), 64
        out.append(i)
    return [(k, values[k]) for k in out]


def _zoom(m, n):
    """[(picture of the shot, how close)]: the zooms of a shot as render.camera draws them."""
    base, t = m.get("base", 1.0), np.arange(n) / FPS
    z = np.full(n, base) + m.get("push", 0) * t
    ease = lambda a, d: 1 - (1 - np.clip((t - a) / max(d, 1e-3), 0, 1)) ** 3
    for p in m.get("punch", []):
        way = np.interp((t - max(0.0, p["t"])) * FPS, np.arange(len(p["way"])), p["way"]) if p.get("way") else ease(max(0.0, p["t"]), p["d"])
        z += (p["z"] - base) * way * (t < p.get("until", 1e9))
    for f in m.get("focus", []):
        z += (f["z"] - base) * ease(f["t"], 0.25) * (1 - ease(f["t"] + 0.25 + f["hold"], 0.25))
    return [] if np.ptp(z) < 1e-3 else [(k, float(v)) for k, v in _few(z.tolist(), 0.004)]


def _transform(rows, at=(0.5, 0.5), size=1.0, start=0.0, step=1 / FPS):
    """The effect Transform that moves a thing standing at the place `at` (shares of its picture) as the rows of a preset say, one row each `step` s."""
    def par(values, least):
        got = _few(values, least)
        return got[0][1] if len(got) == 2 and got[0][1] == got[1][1] else {"k": [[round(start + k * step, 4), v] for k, v in got]}
    return ["", TRANSFORM, {
        0: list(at), 1: par([[round(at[0] + r[0], 4), round(at[1] + r[1], 4)] for r in rows], 0.0015), 2: False, 3: par([round(100 * size * r[3], 2) for r in rows], 0.4),
        4: par([round(100 * size * r[2], 2) for r in rows], 0.4), 5: par([round(r[6], 2) for r in rows], 0.3), 6: round(max((r[7] for r in rows), key=abs), 2), 7: par([round(r[4], 2) for r in rows], 0.15),
        8: par([round(100 * r[5], 1) for r in rows], 1.0), 9: False, 10: 360}]


def _coming(o, n, moves):
    """How a picture lies in each of its n + 1 pictures: it comes, stays and goes (as render.film)."""
    s = render.STEPS
    half = lambda x: x if len(x) <= n * s // 2 else [x[round(i)] for i in np.linspace(0, len(x) - 1, n * s // 2)]
    comes, goes = ([tuple(r) for r in half(moves.get(x) or [])] for x in o.get("move") or (None, None))
    row = lambda k: comes[k * s] if k * s < len(comes) else goes[len(goes) - 1 - (n - k) * s] if goes and (n - k) * s < len(goes) else REST
    return [row(k) for k in range(n + 1)]


def _layers(tl):
    """([{start, end, fx}], the same) of adjustment layers: those that lay mirrored copies around the picture, and over them what moves or colours all of it.
    They are two because Premiere 14.3 does not play the keyframes of an effect that stands behind Mirror in one layer."""
    out, tiles, moves = [], [], tl.get("moves") or {}
    tiled = [["", TRANSFORM, {2: True, 3: 100 / 3}]] + [["", ["AE.ADBE Mirror", "Mirror"], {0: c, 1: a}] for c, a in
                                                        (([2 / 3, 0.5], 0), ([1 / 3, 0.5], 180), ([0.5, 2 / 3], 90), ([0.5, 1 / 3], 270))]
    for c in tl["clips"]:
        m = c["motion"]
        a, b = ([tuple(r) for r in moves.get(x) or []] for x in halves(m.get("move") or ""))
        if m.get("trans") == "whip" and a and b:
            n, k = (len(a) - 1) // render.STEPS, (len(b) - 1) // render.STEPS
            leave, come = _transform(a[::render.STEPS], size=3.0), _transform(b[::render.STEPS], size=3.0, start=n / FPS)
            for i, v in come[2].items():                                        # one move that jumps at the cut
                was = leave[2][i]
                if was != v:
                    x, y = (q["k"] if isinstance(q, dict) else [[t, q]] for q, t in ((was, 0.0), (v, round(n / FPS, 4))))
                    leave[2][i] = {"k": [*(x[:-1] or x), [round(n / FPS - 0.002, 4), x[-1][1]], *y]}
            out.append({"start": c["start"] - n, "end": c["start"] + k, "fx": [leave]})
            tiles.append({**out[-1], "fx": tiled})
        for s in m.get("shake", []):
            rows = [tuple(r) for r in moves.get(s.get("move") or "") or []][::render.STEPS]
            if len(rows) > 1:                                                    # just so much closer that no edge is seen
                rows = [(x, y, max(p, 1 + 2 * max(abs(x), abs(y))), max(q, 1 + 2 * max(abs(x), abs(y))), *r) for x, y, p, q, *r in rows]
                out.append({"start": c["start"] + round(s["t"] * FPS), "end": c["start"] + round(s["t"] * FPS) + len(rows), "fx": [_transform(rows)]})
    for x in T.items(tl, "look"):
        if x["style"] != "none":
            fx = [["", ["AE.ADBE Black & White", "Black & White"], {}]] if x["style"] == "gray" else [["", ["AE.ADBE Brightness & Contrast 2", "Brightness & Contrast"], {1: 25}]]
            out.append({"start": round(x["t0"] * FPS), "end": round(x["t1"] * FPS), "fx": fx})
    return [[{**x, "start": max(0, x["start"]), "end": min(tl["frames"], x["end"])} for x in xs] for xs in (tiles, out)]


# ---------------------------------------------------------------- pictures and writing
def _name(text):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", str(text)).strip()[:50] or "bez názvu"


def _key(*what):
    return hashlib.sha1(repr(what).encode()).hexdigest()[:6]


def _drawn(x, font, folder, shades):
    """Writing as a picture without a background."""
    code = render.subtitles([(0, 4, x)], font[0], shades)
    out = folder / f"Text - {_name(x['text'])} {_key(code)}.png"
    if not out.exists():
        ass = out.with_suffix(".ass")
        ass.write_text(code, encoding="utf-8-sig")
        fonts = f":fontsdir='{render._esc(font[1])}'" if font[1] else ""
        ff.run(["-f", "lavfi", "-i", f"color=black@0.0:s={W}x{H}:r={FPS}:d=4,format=rgba", "-vf", f"ass='{render._esc(ass)}':alpha=1{fonts}", "-ss", 2, "-frames:v", 1, "-y", out])
        ass.unlink()
    return out


def _placed(x, big, at, title, folder):
    """The picture (or the video) of a meme at its place in a see-through one as big as the video: so his presets move it over the whole screen and it
    has room for its shadow. (file, second of it where the meme begins)."""
    left, top = round(at[0] - big[0] / 2), round(at[1] - big[1] / 2)
    if x["type"] != "vmeme":
        from PIL import Image
        out = folder / f"Meme - {title} {_key(ff.key(x['path']), big, at)}.png"
        if not out.exists():
            all_ = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            all_.paste(Image.open(x["path"]).convert("RGBA").resize(big, Image.LANCZOS), (left, top))
            all_.save(out, compress_level=1)
        return out, 0.0
    full, off = ff.duration(x["path"]) or 0, x.get("off", 0.0)
    a = 0.0 if full <= 20 else max(0.0, off - 1)                       # a second more on both sides, so that it can be made longer
    b = min(full, max(a + 1, off + x["t1"] - x["t0"] + 1)) if full > 20 else full
    out = folder / f"Meme - {title} {_key(ff.key(x['path']), big, at, a, b)}.mov"
    if not out.exists():
        part = out.with_suffix(".part.mov")
        ff.run(["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", x["path"], "-an", "-vf", f"fps={FPS},scale={big[0]}:{big[1]},setsar=1,format=yuva444p10le,pad={W}:{H}:{left}:{top}:color=black@0",
                "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-y", part])
        part.replace(out)
    return out, off - a


def _template():
    """The simplest title every Premiere brings with it."""
    for f in (Path(os.environ.get("APPDATA", ""), "Adobe/Common/Motion Graphics Templates/Basic Title.mogrt"), *Path(os.environ.get("ProgramFiles", "C:/Program Files"), "Adobe").glob("Adobe Premiere Pro*/Essential Graphics/**/Basic Title.mogrt")):
        if f.is_file():
            return f
    return None


def _writing(template, text, seconds, font, size, colours, edge, out):
    """A title of Premiere with these words, so that they can be written over there. colours: [(from which letter, #RRGGBB)]; edge: (width, #RRGGBB) or None."""
    number = lambda c: int(c[1:], 16)
    with zipfile.ZipFile(template) as z:
        inner = zipfile.ZipFile(io.BytesIO(z.read("project.prgraphic")))
        name = inner.namelist()[0]
        s, about, pictures = gzip.decompress(inner.read(name)).decode("utf-8"), json.loads(z.read("definition.json")), {n: z.read(n) for n in ("thumb.png", "thumb.mp4") if n in z.namelist()}
    m = re.search(r'(<Name>Source Text</Name>.*?<StartKeyframeValue Encoding="base64"[^>]*>)([^<]+)<', s, re.S)
    raw = json.loads(base64.b64decode(m[2])[8:].decode("utf-16-le"))                          # its length in bytes, then the text as JSON
    look = raw["mTextParam"]["mStyleSheet"]
    look["mText"] = text
    for k, v in (("mFontName", [[0, font]]), ("mFontSize", [[0, size]]), ("mFillColor", [[i, number(c)] for i, c in colours]), ("mStrokeVisible", [[0, bool(edge)]]),
                 ("mStrokeWidth", [[0, edge[0] if edge else 1]]), ("mStrokeColor", [[0, number(edge[1]) if edge else 0]])):
        look[k]["mParamValues"] = v
    code = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-16-le")
    s = s[:m.start(2)] + base64.b64encode(struct.pack("<II", len(code), 0) + code).decode() + s[m.end(2):]
    was = re.search(r"<OriginalDuration>(\d+)</OriginalDuration>", s)[1]
    s = s.replace(was, str(round(seconds * TICKS)))
    for c in about["clientControls"]:
        for x in c["value"]["strDB"] if c.get("type") == 6 else ():
            x["str"] = text
    for x in about["sourceInfoLocalized"].values():
        x["duration"]["value"] = round(seconds * x["duration"]["scale"])
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, gzip.compress(s.encode("utf-8")))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("definition.json", json.dumps(about, ensure_ascii=False))
        z.writestr("project.prgraphic", body.getvalue())
        for n, b in pictures.items():
            z.writestr(n, b)


def _title(x, seconds, font, template, folder):
    """(file, effects) of a text of the cut as a title of Premiere: words, letters, colours and place as render.subtitles draws them."""
    size, fill, edge, _, _, border, line, _, align, (_, _, low), _, upper = render.STYLES.get(x["style"], render.STYLES["cap"])
    rgb = lambda c: "#" + c[6:8] + c[4:6] + c[2:4]                                             # ASS writes blue first
    s = " ".join(x["text"].split())
    s = s.upper() if upper else s
    rows = textwrap.wrap(s, render.LINE) if x["style"] == "say" else [s]
    colours = [(0, rgb(fill))] + ([(s.rindex(" ") + 1, "#FFE500")] if x["style"] == "punch" and " " in s else [])
    face, em = ("Impact", 0.82) if x["style"] == "say" else ("Arial-Black", 0.71)               # a size of ASS is the height of a line, Premiere's that of the letters' square
    out = folder / f"Text - {_name(s)} {_key(x, seconds, font)}.mogrt"
    if not out.exists():
        _writing(template, "\r".join(rows), seconds, face, round(size * em), colours, (2 * line, rgb(edge)) if border == 1 and line else None, out)
    middle = x["y"] * H if "y" in x else H / 2 if align == 5 else 0.12 * H if align > 6 else H - low - 0.35 * size
    first = middle + 0.32 * size - (len(rows) - 1) * 0.5 * size                                # the line the first row stands on
    fx = [["AE.ADBE Text", [], {2: [0.5, round(first / H, 4)]}], ["AE.ADBE Opacity", [], {0: {"k": [[0, 0], [0.07, 100], [round(max(0.08, seconds - 0.1), 3), 100], [round(seconds, 3), 0]]}}]]
    pop = POPS.get(x["style"])
    if pop:
        mid = [0.5, round(middle / H, 4)]
        fx.append(["", TRANSFORM, {0: mid, 1: mid, 2: True, 3: {"k": [[t, v] for t, v in pop]}, 9: False, 10: 180}])
    return out, [*fx, *SOFT]


# ---------------------------------------------------------------- the tracks
def _tracks(tl, takes, lib, folder, native, step, units):
    """({track: [clip]} of the picture, the same of the sound, titles, dB the whole sound gets at the end). A clip: start and end in the video, `src`: the first second of its file, `fx`: its filters
    in the XML, `more`: the effects the script adds."""
    with mix.scratch(folder / "zvuk.f32") as raw:                        # the sound is mixed as for the video: what that did with the volume is written as keyframes
        lifted, under = mix.mix(tl, takes, raw, lambda f, m="": step(0.6 * f), units)
        loud = re.search(r"volume=(-?[\d.]+)dB", render.loudness(["-f", "f32le", "-ar", SR, "-ac", 2, "-i", raw]))
    loud, total = float(loud[1]) if loud else 0.0, tl["frames"]
    clock = np.arange(total + 1) / FPS
    boost = 0.0 if native else loud                                      # in Premiere the limiter on the master does it: what the user adds later is then as loud too
    louder = np.full(total + 1, boost)
    for a, b, up in lifted:
        louder += np.interp(clock, [a, a + mix.EDGE, b - mix.EDGE, b], [0, up, up, 0])
    takes, picture, sound = {t["id"]: t for t in takes}, {k: [] for k in ("game", "under", "camera", "below", "over", "text")}, {k: [] for k in ("voice", "talk", "rest", "memes", "sfx", "music")}
    font, titles, moves = render.font_of(lib), [], tl.get("moves") or {}
    texts = T.items(tl, "text")
    template = _template() if native and len(texts) <= WRITTEN else None

    def put(track, path, start, frames, src=0.0, fx="", **more):
        track.append({"path": str(path), "start": start, "end": start + frames, "src": src, "fx": fx, **more})
    for i, c in enumerate(tl["clips"]):
        step(0.6 + 0.2 * i / len(tl["clips"]))
        heard, n, m = c.get("path") or takes[c["take"]]["path"], c["frames"], c["motion"]
        c, (path, begins, _), cam = render.sources(c, takes)
        info = ff.probe(path)
        size, first, shot = (info["video"]["w"], info["video"]["h"]), round(begins / c["speed"] * FPS), c.get("shot")
        src, group, name, frozen = begins, c["id"], Path(path).name, c["kind"] == "freeze"
        still = lambda f, t, wide: ff.frame(f, t, folder / f"Zmrazený obraz {c['id']} {_key(ff.key(f), t)}.png", wide)
        if frozen:
            path, src, first = still(path, begins, size[0]), 0.0, 0
        box = (c["cam_box"] if shot == "cam" else c["game_box"]) if shot else (0, 0, 1, 1)
        look = next(iter(m.get("focus") or []), None)
        scale, spot = _fill(size, box, m.get("base", 1.0), m.get("at") or (0.5, 0.5))
        at = (W / 2, H / 2)
        if look and not m.get("at"):                                   # it comes closer to a thing that stays where it is in the picture
            one, mid = _fill(size, box)
            at = (look["x"] * W, look["y"] * H)
            spot = (mid[0] + (at[0] - W / 2) / one, mid[1] + (at[1] - H / 2) / one)
        near, zooms, slides = scale / m.get("base", 1.0), _zoom(m, n), []
        if zooms and m.get("at"):                                       # closer to his face word by word: what is in the middle goes over to it
            spot = size[0] / 2, size[1] / 2                              # to a place with keyframes Premiere does not add the anchor: it stays in the middle of the source
            for z in np.interp(np.arange(n), *zip(*zooms)):
                s, mid = _fill(size, box, z, m["at"])
                slides.append([(spot[0] - mid[0]) * s, (spot[1] - mid[1]) * s])
            slides = [(first + k, by) for k, by in _few(slides, 0.5)]
        keys = [(first + k, near * z) for k, z in zooms]
        put(picture["game"], path, c["start"], n, src, _motion(size, keys[0][1] if keys else scale, at, spot, keys, slides) + _crop(box) + _speed(1 if frozen else c["speed"]),
            speed=1 if frozen else c["speed"], group=group, name=name, still=frozen)
        if shot == "pip":
            if cam:                                                     # the camera is a file of its own: from here on this is about it
                path, src, v = cam[0], cam[1], ff.probe(cam[0])["video"]
                size, first = (v["w"], v["h"]), round(src / c["speed"] * FPS)
                if frozen:
                    path, src, first = still(path, src, size[0]), 0.0, 0
            nar = render._narrow(c)
            wide, high = render._fit(size[0] * (nar[2] - nar[0]), size[1] * (nar[3] - nar[1]), w=max(2, int(W * c["pip"]["cam_w"]) // 2 * 2))
            x, y = (min(max(0, int(c["pip"][a] * full)), full - side) for a, full, side in (("cam_x", W, wide), ("cam_y", H, high)))
            where, small = (x + wide / 2, y + high / 2), wide / (size[0] * (nar[2] - nar[0]))
            mid = [(nar[0] + nar[2]) / 2, (nar[1] + nar[3]) / 2]
            more, wild = {"speed": 1 if frozen else c["speed"], "group": group, "name": "Kamera", "still": frozen}, render.jumps(m, n)
            shakes = [(first + k, by) for k, by in wild]
            if native:                                                  # made small inside its own picture: there its shadow has room, and Motion moves both
                put(picture["camera"], path, c["start"], n, src, _motion(size, 1.0, where, jumps=shakes) + _crop(nar) + _speed(more["speed"]),
                    more=[["", TRANSFORM, {0: mid, 1: [0.5, 0.5], 2: True, 3: round(100 * small, 3)}], *SOFT], **more)
            else:
                f, edge = render.shadowed(folder, 1.0, (wide, high), None, (x <= 2, y <= 2, x + wide >= W - 2, y + high >= H - 2))
                put(picture["under"], f, c["start"], n, 0.0, _motion((wide + 2 * edge, high + 2 * edge), 1.0, where, jumps=wild), group=group, name="Stín kamery", still=True)
                put(picture["camera"], path, c["start"], n, src, _motion(size, small, where, (mid[0] * size[0], mid[1] * size[1]), jumps=shakes) + _crop(nar) + _speed(more["speed"]), **more)
        if ff.probe(heard)["audio_streams"] and not frozen:
            db = louder[c["start"]:c["start"] + n] + c.get("gain", 0) if c["speed"] == 1 else boost - 3
            ks, talk = ff.tracks(heard), ff.known(heard, "voices1.json", [])
            for k in ks:                                                # the microphone, the game and the friends lie apart when they were recorded so
                put(sound["voice" if len(ks) < 2 else "talk" if k in talk else "rest"], heard, c["start"], n, c["src_in"], _volume(db, round(c["src_in"] / c["speed"] * FPS)) + _speed(c["speed"]), speed=c["speed"], group=group,
                    name=Path(heard).name, of=k)
    films = [(c["start"], c["start"] + c["frames"]) for c in tl["clips"] if c["kind"] == "film"]
    for i, x in enumerate(tl["items"]):
        step(0.8 + 0.2 * i / max(1, len(tl["items"])))
        a, b, kind = max(0, round(x["t0"] * FPS)), min(total, round(x["t1"] * FPS)), x["type"]
        title = _name(re.sub(r"\.\w{3,4}$", "", x.get("title") or x.get("text") or kind))
        if b - a < 2 or kind not in (*T.PICTURES, "text", "sfx", "music") or x.get("path") and not Path(x["path"]).is_file():
            continue
        if kind == "text" and template and x["style"] != "nick":
            f, fx = _title(x, (b - a) / FPS, font, template, folder)
            titles.append({"start": a, "end": b, "path": str(f), "more": fx})
        elif kind == "text":
            f, n = _drawn(x, font, folder, () if native else render.SHADES), (b - a) / FPS
            slide = [["", TRANSFORM, {1: {"k": [[0, [0.03, 0.5]], [0.24, [0.5, 0.5]]]}, 9: False, 10: 180}]] if x["style"] == "nick" else []
            fade = [["AE.ADBE Opacity", [], {0: {"k": [[round(max(0.01, n - 0.3), 3), 100], [round(n, 3), 0]]}}]]
            put(picture["text"], f, a, b - a, 0.0, _motion((W, H), 1.0), name=title, still=True, more=[*slide, *fade, *SOFT])
        elif kind in T.PICTURES:
            big = render.size(x, 1.0)
            where = render.place(x, 1.0, W, H, big)
            if native:
                f, off = _placed(x, big, where, title, folder)
                spot = [round(where[0] / W, 4), round(where[1] / H, 4)]
                put(picture["over"], f, a, b - a, off, _motion((W, H), 1.0, where, where), name=title, still=kind != "vmeme", group=x["id"], more=[_transform(_coming(x, b - a, moves), spot), *SOFT])
                continue
            f, edge = render.shadowed(folder, 1.0, big, None if kind == "vmeme" else x["path"])
            framed = (big[0] + 2 * edge, big[1] + 2 * edge)
            if kind == "vmeme":
                v = ff.probe(x["path"])["video"]
                put(picture["below"], f, a, b - a, 0.0, _motion(framed, 1.0, where), name=f"Stín - {title}", still=True, group=x["id"])
                put(picture["over"], x["path"], a, b - a, x.get("off", 0.0), _motion((v["w"], v["h"]), big[0] / v["w"], where), name=title, group=x["id"])
            else:
                put(picture["over"], f, a, b - a, 0.0, _motion(framed, 1.0, where), name=title, still=True)
        elif kind == "sfx":
            heard = ff.audio(x["path"], SR, x.get("off", 0.0), min(8.0, x["t1"] - x["t0"]), 2)
            if len(heard):
                early = int(np.argmax(np.abs(heard).mean(1))) / SR if x["kind"] in ("impact", "whoosh", "pop") else 0.0                # its hit falls on the moment, as in mix.py
                a, off = round((x["t0"] - early) * FPS), x.get("off", 0.0)
                if a < 0:
                    off, a = off - a / FPS, 0
                b = min(total, a + ceil(len(heard) / SR * FPS - 1e-6))
                if b - a > 1:
                    own, db = x["kind"] == "meme_sound", np.full(b - a, boost + 20 * np.log10(mix.factor(heard, x["gain"])))
                    if (ff.duration(x["path"]) or 0) > off + (b - a + 1) / FPS:                    # it does not end by itself
                        db[-5:] += np.linspace(0, -60, 5)[-(b - a):]
                    put(sound["memes" if own else "sfx"], x["path"], a, b - a, off, _volume(db, round(off * FPS)), name=title, group=x.get("owner") if own else None)
        else:
            heard = ff.audio(x["path"], 16000, x.get("off", 0.0), x["t1"] - x["t0"], 2)
            full, off = ff.duration(x["path"]) or 0, x.get("off", 0.0)
            if len(heard) < 16000:
                continue
            db = boost + x.get("gain", 0) - 20 * np.log10(float(np.sqrt((heard * heard).mean())) * 10 + 1e-5) + np.interp(clock * 100, np.arange(len(under)), under)
            db += 20 * np.log10(np.clip(np.minimum(clock - x["t0"], x["t1"] - clock) / 0.6, 1e-3, 1))
            while a < b:                                                # a short song goes round; a cutscene has music of its own
                film = next(((s, e) for s, e in films if s < b and e > a), None)
                if film and film[0] <= a:
                    off, a = off + (film[1] - a) / FPS, film[1]
                    continue
                off = off % full
                stop = min(b, a + max(1, int((full - off) * FPS)), film[0] if film else b)
                put(sound["music"], x["path"], a, stop - a, off, _volume(db[a:stop], round(off * FPS), 3.0), name=title)
                off, a = off + (stop - a) / FPS, stop
    return picture, sound, titles, loud


NAMES = {"game": "Hra", "under": "Stín kamery", "camera": "Kamera", "tile": "Okraje přechodů", "layer": "Přechody a otřesy", "below": "Stíny memů", "over": "Memy a obrázky", "text": "Texty",
         "voice": "Záznam", "talk": "Hlas", "rest": "Zvuk hry", "memes": "Zvuky memů", "sfx": "Zvuky", "music": "Hudba"}


def _numbered(names):
    """Premiere does not give one name to two tracks."""
    return [n if names[:i].count(n) == 0 else f"{n} {names[:i].count(n) + 1}" for i, n in enumerate(names)]


def project(tl, takes, lib, name, folder, step=lambda f: None, native=False, units=()):
    """Writes the XML and what it needs to the folder. (its path, what premiere.jsx has to add to it)."""
    folder = Path(folder)
    parts = folder / "obrazky"
    parts.mkdir(parents=True, exist_ok=True)
    picture, sound, titles, loud = _tracks(tl, takes, lib, parts, native, step, units)
    layers = [(k, lane) for k, xs in zip(("tile", "layer"), _layers(tl) if native else ()) for lane in _lanes(xs)]
    video, called = [], []
    for k in picture:
        if k == "below":                                                # what moves the whole picture lies over the camera and under the memes
            base = len(video)
            video += [[] for _ in layers]
            called += [NAMES[k] for k, _ in layers]
        for lane in _lanes(picture[k]):
            video.append(lane)
            called.append(NAMES[k])
    wide = {who: _channels(*who) for who in {(c["path"], c.get("of", 0)) for k in sound for c in sound[k]}}
    # one track of Premiere is two here, a channel each: written as one it came without any clips; a file of one channel is only in the first
    heard = [(NAMES[k], lane) for k in sound for lane in _lanes(sound[k])]
    # and a file with more tracks says which of them it is, not which channel: that is how Premiere writes it itself
    audio = [[{**c, "channel": ch if ff.probe(c["path"])["audio_streams"] < 2 else c.get("of", 0) + 1} for c in lane if ch <= wide[c["path"], c.get("of", 0)]] for _, lane in heard for ch in (1, 2)]
    known, count, groups = {}, 0, {}
    for media, tracks in (("video", video), ("audio", audio)):
        for t, lane in enumerate(tracks, 1):
            for k, c in enumerate(lane, 1):
                count += 1
                c.update(id=f"clipitem-{count}", media=media, group=c.get("group") or f"own-{media}-{c['path']}-{c['start']}")
                pair = "<groupindex>1</groupindex>" if media == "audio" else ""
                groups.setdefault(c["group"], []).append(f'<link><linkclipref>clipitem-{count}</linkclipref><mediatype>{media}</mediatype><trackindex>{t}</trackindex><clipindex>{k}</clipindex>{pair}</link>')

    def item(c):
        n, v = c["end"] - c["start"], c.get("speed", 1)
        first = 0 if c.get("still") else round(c["src"] / v * FPS)
        full = n if c.get("still") else round((ff.duration(c["path"]) or 0) / v * FPS)
        extra = f"<sourcetrack><mediatype>audio</mediatype><trackindex>{c['channel']}</trackindex></sourcetrack>" if c["media"] == "audio" else ""
        linked = groups[c["group"]]
        return (f'<clipitem id="{c["id"]}"' + (f' premiereChannelType="{"stereo" if wide[c["path"], c.get("of", 0)] > 1 else "mono"}"' if extra else "") + f'><name>{escape(c["name"])}</name><enabled>TRUE</enabled><duration>{max(full, first + n)}</duration>'
                f'{RATE}<start>{c["start"]}</start><end>{c["end"]}</end><in>{first}</in><out>{first + n}</out>' + ('<alphatype>straight</alphatype>' if c.get("still") else "") +
                _file(c["path"], known) + c["fx"] + extra + ("".join(linked) if len(linked) > 1 else "") + "</clipitem>")
    marks = "".join(f"<marker><comment></comment><name>{escape(title)}</name><in>{round(t * FPS)}</in><out>-1</out></marker>" for t, title in publish.chapters(tl))
    form = f"<samplecharacteristics>{RATE}<width>{W}</width><height>{H}</height><anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance></samplecharacteristics>"
    row = lambda lane, more="", end="": f"<track{more}>{''.join(map(item, lane))}<enabled>TRUE</enabled><locked>FALSE</locked>{end}</track>"
    stereo = lambda i: f' premiereTrackType="Stereo" currentExplodedTrackIndex="{i % 2}" totalExplodedTrackCount="2"'
    out = folder / f"{_name(name)}.xml"
    out.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">\n<sequence id="sequence-1"><name>{escape(name)}</name><duration>{tl["frames"]}</duration>{RATE}'
                   f'<media><video><format>{form}</format>{"".join(map(row, video))}</video><audio><numOutputChannels>2</numOutputChannels>'
                   f'<format><samplecharacteristics><depth>16</depth><samplerate>{SR}</samplerate></samplecharacteristics></format><outputs>'
                   + "".join(f"<group><index>{k}</index><numchannels>1</numchannels><downmix>0</downmix><channel><index>{k}</index></channel></group>" for k in (1, 2)) + "</outputs>"
                   f'{"".join(row(x, stereo(i), f"<outputchannelindex>{i % 2 + 1}</outputchannelindex>") for i, x in enumerate(audio))}</audio></media>{marks}</sequence>\n</xmeml>\n', encoding="utf-8")
    over = _lanes(titles)
    called += [NAMES["text"]] * len(over)
    return out, {"xml": str(out), "fx": [[t, k, c["more"]] for t, lane in enumerate(video) for k, c in enumerate(lane) if c.get("more")], "tracks": len(video) + len(over),
                 "layer": str(PKG / "out" / "premiere_layer.prproj"), "layers": [[base + i, x["start"] / FPS, (x["end"] - x["start"]) / FPS, x["fx"]] for i, (_, lane) in enumerate(layers) for x in lane],
                 "texts": [[len(video) + i, x["start"] / FPS, x["path"], x["more"]] for i, lane in enumerate(over) for x in lane],
                 "names": _numbered(called), "sounds": _numbered([n for n, _ in heard]), "loud": loud,
                 "fast": [[i, k, c["speed"]] for i, (_, lane) in enumerate(heard) for k, c in enumerate(lane) if c.get("speed", 1) != 1]}


# ---------------------------------------------------------------- Premiere builds it
def program():
    """The newest Premiere Pro on this computer, or None."""
    return max(Path(os.environ.get("ProgramFiles", "C:/Program Files"), "Adobe").glob("Adobe Premiere Pro*/Adobe Premiere Pro.exe"), key=lambda f: re.findall(r"\d+", f.parent.name) or ["0"], default=None)


def running():
    got = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Adobe Premiere Pro.exe", "/NH"], capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
    return "Premiere" in got.stdout


def _short(path):
    """Without spaces and diacritics: the rest of Premiere's command line is one word."""
    buf = ctypes.create_unicode_buffer(600)
    return buf.value if ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 600) else str(path)


def _master(raw, out, loud):
    """Moves the limiter from the first track to the master and sets it as render.loudness does. A script can only add an effect to a track, so it is done in the
    saved project (measured in 14.3: Input Boost goes from -100 to 50 dB, Maximum Amplitude from -100 to 0)."""
    s = gzip.decompress(raw.read_bytes()).decode("utf-8")
    find = lambda kind, what: next((m for m in re.finditer(rf'<{kind} ObjectID="(\d+)".*?</{kind}>', s, re.S) if what in m[0]), None)
    if find("AudioComponentParam", "<Name>Input Boost</Name>"):
        for what, v in (("Maximum Amplitude", 1 + 20 * np.log10(0.84) / 100), ("Input Boost", (100 + loud) / 150)):
            par = find("AudioComponentParam", f"<Name>{what}</Name>")
            s = s.replace(par[0], re.sub(r"(<StartKeyframe>[^,]+,|<CurrentValue>)[^,<]+", rf"\g<1>{v:.9f}", par[0]))
        limiter = find("AudioFilterComponent", f'ObjectRef="{par[1]}"')[1]
        s = re.sub(rf'\s*<Component Index="\d+" ObjectRef="{limiter}"/>', "", s)
        chain = find("AudioComponentChain", 'ObjectID="' + re.search(r'<AudioMixTrack .*?<Components ObjectRef="(\d+)"', s, re.S)[1] + '"')[0]
        s = s.replace(chain, chain.replace("</Components>", f'<Component Index="{chain.count("<Component Index")}" ObjectRef="{limiter}"/></Components>'))
    part = out.with_suffix(".part")
    part.write_bytes(gzip.compress(s.encode("utf-8")))
    part.replace(out)


def build(more, name, folder, progress, warn, patience=240):
    """Premiere opens, builds the project and stays open with it. patience: s without a word from it."""
    folder = Path(folder)
    n, out = 1, folder / f"{_name(name)}.prproj"
    while out.exists():                                                 # the user may have worked on the last one
        n += 1
        out = folder / f"{_name(name)} ({n}).prproj"
    log, script, raw = (folder / f"premiere.{x}" for x in ("log", "jsx", "prproj"))
    log.unlink(missing_ok=True)
    raw.unlink(missing_ok=True)
    script.write_text(f"var P = {json.dumps({**more, 'project': str(out), 'raw': str(raw), 'log': str(log)})};\n" + (PKG / "out" / "premiere.jsx").read_text(encoding="utf-8"), encoding="utf-8")
    p = subprocess.Popen([str(program()), "/C", "es.processFile", _short(script)])
    seen, last = 0, time.time()
    try:
        while True:
            time.sleep(0.5)
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.exists() else []
            for x in lines[seen:]:
                word, _, rest = x.partition(" ")
                if word == "KROK":
                    f, _, what = rest.partition(" ")
                    progress(float(f), what)
                elif word == "ULOZENO":
                    _master(raw, out, more["loud"])
                elif word == "POZOR":
                    warn(f"Projekt pro Premiere: {rest}")
                elif word == "CHYBA":
                    raise RuntimeError(f"Premiere projekt nedostavěl: {rest}")
                elif word == "HOTOVO":
                    raw.unlink(missing_ok=True)
                    return out
            if len(lines) > seen:
                seen, last = len(lines), time.time()
            progress(None)
            if p.poll() is not None:
                raise RuntimeError("Premiere se zavřel dřív, než projekt dostavěl. Zkus to znovu.")
            if time.time() - last > patience:
                raise RuntimeError("Premiere se dlouho neozval. Podívej se, jestli v jeho okně nečeká nějaká zpráva, zavři ho a zkus to znovu.")
    except InterruptedError:
        p.terminate()
        raise
