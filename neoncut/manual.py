"""Střižna: the user's own changes to the finished timeline (remove a meme / sound / track / text, cut out a span).
Works on the stored timeline; the next automatic edit replaces it (the app warns), "reset" brings the automatic
cut back."""
import copy
import hashlib
from pathlib import Path

from .config import AUDIO_EXT, FPS, IMAGE_EXT, VIDEO_EXT


def _t(c):
    return c["start"] / FPS, (c["start"] + c["frames"]) / FPS


def delete(tl, track, i):
    """Remove one item; a meme takes its own sounds along (pop / video-meme sound), a WASTED-type look its text."""
    xs = tl[track]
    if not 0 <= i < len(xs):
        raise ValueError("Položka už neexistuje – obnov stránku.")
    x = xs.pop(i)
    if track == "overlays":
        tl["sfx"] = [e for e in tl["sfx"] if not (abs(e["t"] - x["t0"]) < 0.05 and e["kind"] in ("pop", "vmeme"))]
    elif track == "looks":
        tl["text"] = [s for s in tl["text"] if not (x["t0"] - 0.1 <= s["s"] <= x["t1"] and s["style"] in ("wasted",))]
        tl["sfx"] = [e for e in tl["sfx"] if not (abs(e["t"] - x["t0"]) < 0.05 and e["kind"] == "fxmeme")]
    elif track == "text" and x["style"] in ("passed", "respect"):        # MISSION PASSED goes as one piece
        tl["text"] = [s for s in tl["text"] if not (s["style"] in ("passed", "respect") and abs(s["s"] - x["s"]) < 1)]
        tl["sfx"] = [e for e in tl["sfx"] if not (abs(e["t"] - x["s"] + 0.1) < 0.2 and e["kind"] == "fxmeme")]
    return tl


def _shift_motion(m, d):
    """Clip lost its first d output seconds: its zooms / shakes move with it (ones that were cut are dropped)."""
    m = copy.deepcopy(m)
    for k in ("punch", "focus", "shake"):
        m[k] = [dict(p, t=round(p["t"] - d, 3)) for p in m.get(k, []) if p["t"] - d >= 0]
    m.pop("trans", None)                            # a whip-in at a cut that no longer starts the clip
    return m


def cut(tl, a, b):
    """Cut out output time [a, b): clips are trimmed or split, everything after moves up by (b - a)."""
    a, b = max(0.0, float(a)), float(b)
    if b - a < 0.1:
        raise ValueError("Úsek k vystřižení je moc krátký.")
    out = []
    for c in tl["clips"]:
        s, e = _t(c)
        if e <= a or s >= b:
            out.append(c)
            continue
        sp = c["speed"]
        if s < a:                                   # piece before the cut
            k = dict(c, frames=max(2, int(round((a - s) * FPS))))
            if c["kind"] != "freeze":
                k["src_out"] = round(c["src_in"] + (a - s) * sp, 3)
            out.append(k)
        if e > b:                                   # piece after the cut
            k = dict(c, id=c["id"] + "b" if s < a else c["id"], frames=max(2, int(round((e - b) * FPS))),
                     motion=_shift_motion(c["motion"], b - s), fx=[f for f in c.get("fx", []) if f["t"] >= c["src_in"] + (b - s) * sp])
            if c["kind"] != "freeze":
                k["src_in"] = round(c["src_in"] + (b - s) * sp, 3)
            out.append(k)
    f = 0
    for c in out:
        c["start"] = f
        f += c["frames"]
    tl["clips"], tl["frames"] = out, f
    d = b - a

    def mv(t):
        return t if t < a else t - d if t >= b else None
    tl["overlays"] = [dict(o, t0=round(mv(o["t0"]), 3), t1=round(mv(o["t0"]) + o["t1"] - o["t0"], 3))
                      for o in tl["overlays"] if mv(o["t0"]) is not None]
    tl["looks"] = [dict(o, t0=round(mv(o["t0"]), 3), t1=round(mv(o["t0"]) + o["t1"] - o["t0"], 3))
                   for o in tl.get("looks", []) if mv(o["t0"]) is not None]
    tl["text"] = [dict(x, s=round(mv(x["s"]), 3), e=round(mv(x["s"]) + x["e"] - x["s"], 3))
                  for x in tl["text"] if mv(x["s"]) is not None]
    tl["sfx"] = [dict(e, t=round(mv(e["t"]), 3)) for e in tl["sfx"] if mv(e["t"]) is not None]
    music = []
    for m in tl["music"]:
        s, e = m["start"], m["end"]
        if e <= a:
            music.append(m)
        elif s >= b:
            music.append(dict(m, start=round(s - d, 3), end=round(e - d, 3)))
        elif s < a or e > b:                        # the track runs through the cut: it simply goes on
            ns = s if s < a else a
            off = m["offset"] + (b - s if s >= a else 0)
            music.append(dict(m, start=round(ns, 3), end=round(max(ns + 0.5, e - min(d, e - max(s, a))), 3), offset=round(off, 3)))
    tl["music"] = music
    return tl


def add(tl, kind, path, t, folder):
    """The user's own sound / meme picture / video meme / music track at output time t."""
    from . import assets, media
    p = Path(path)
    if not p.is_file():
        raise ValueError("Soubor neexistuje.")
    ext, t = p.suffix.lower(), max(0.0, min(float(t), tl["frames"] / FPS - 0.5))
    T = tl["frames"] / FPS
    if kind == "sfx" and ext in AUDIO_EXT | VIDEO_EXT:
        d = min(8.0, float(media.probe(str(p))["duration"]))
        tl["sfx"].append({"kind": "user", "t": round(t, 3), "gain": -9, "why": "ručně", "prio": 9, "path": str(p),
                          "name": p.name, "dur": round(d, 2)})
    elif kind == "meme" and ext in IMAGE_EXT:
        out = Path(folder) / ("user_" + hashlib.sha1(str(p).encode()).hexdigest()[:12] + ".png")
        if not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            assets.sticker(p.read_bytes(), out, 720, border=0)
        tl["overlays"].append({"kind": "meme", "path": str(out), "t0": round(t, 3), "t1": round(min(T, t + 2.0), 3),
                               "title": p.stem, "user": True})
    elif kind == "meme" and ext in VIDEO_EXT:
        d = min(6.0, float(media.probe(str(p))["duration"]), T - t)
        tl["overlays"].append({"kind": "vmeme", "path": str(p), "t0": round(t, 3), "t1": round(t + d, 3), "title": p.stem,
                               "dur": round(d, 2), "off": 0.0, "user": True})
        tl["sfx"].append({"kind": "vmeme", "t": round(t, 3), "gain": -6, "why": p.stem, "prio": 9, "path": str(p),
                          "name": p.name, "dur": round(d, 2), "off": 0.0})
    elif kind == "music" and ext in AUDIO_EXT:
        # the track takes over from t to the end of the block that plays there (or 2 min of silence)
        cur = next((m for m in tl["music"] if m["start"] <= t < m["end"]), None)
        nxt = min([m["start"] for m in tl["music"] if m["start"] > t] + [T])
        end = cur["end"] if cur else min(nxt, t + 120)
        if cur:
            if t - cur["start"] < 1:
                tl["music"].remove(cur)
            else:
                cur["end"] = round(t, 3)
        tl["music"].append({"path": str(p), "name": p.name, "start": round(t, 3), "end": round(end, 3), "offset": 0.0,
                            "mood": "vlastní", "risk": "vlastní"})
        tl["music"].sort(key=lambda m: m["start"])
    else:
        raise ValueError("Tenhle soubor sem nejde (zvuk: mp3/wav…, meme: obrázek nebo video, hudba: mp3/wav…).")
    return tl


def _parts(tl, track, x):
    """Pieces that belong to one effect meme: WASTED = grey look + its text; MISSION PASSED = two texts."""
    if track == "looks":
        return [s for s in tl["text"] if s["style"] == "wasted" and x["t0"] - 0.1 <= s["s"] <= x["t1"]]
    if track == "text" and x["style"] in ("passed", "respect"):
        return [s for s in tl["text"] if s is not x and s["style"] in ("passed", "respect") and abs(s["s"] - x["s"]) < 1]
    return []


def move(tl, track, i, t):
    """Drag on the timeline: the item (with its own sounds) to output time t."""
    xs = tl[track]
    if not 0 <= i < len(xs):
        raise ValueError("Položka už neexistuje – obnov stránku.")
    x, T = xs[i], tl["frames"] / FPS
    shift = float(t) - (x["t0"] if "t0" in x else x["s"] if "s" in x else x.get("t", x.get("start", 0)))
    parts = _parts(tl, track, x)
    for s in parts:                                 # the rest of an effect meme goes along
        s["s"], s["e"] = round(s["s"] + shift, 3), round(s["e"] + shift, 3)
    if track == "text" and parts:
        for e in tl["sfx"]:
            if e["kind"] == "fxmeme" and abs(e["t"] - x["s"] + 0.1) < 0.6:
                e["t"] = round(e["t"] + shift, 3)
    if track in ("overlays", "looks"):
        d = x["t1"] - x["t0"]
        t = max(0.0, min(float(t), T - d))
        for e in tl["sfx"]:
            if abs(e["t"] - x["t0"]) < 0.05 and e["kind"] in ("pop", "vmeme", "fxmeme"):
                e["t"] = round(t, 3)
        x["t0"], x["t1"] = round(t, 3), round(t + d, 3)
    elif track == "sfx":
        x["t"] = round(max(0.0, min(float(t), T - 0.1)), 3)
    elif track == "text":
        d = x["e"] - x["s"]
        t = max(0.0, min(float(t), T - d))
        x["s"], x["e"] = round(t, 3), round(t + d, 3)
    elif track == "music":
        d = x["end"] - x["start"]
        t = max(0.0, min(float(t), T - 1))
        x["start"], x["end"] = round(t, 3), round(min(T, t + d), 3)
        tl["music"].sort(key=lambda m: m["start"])
    else:
        raise ValueError("Tohle se posouvat nedá (záběry se upravují výřezem).")
    return tl


def trim(tl, track, i, off=None, dur=None):
    """Which part of a meme video / sound / song is used (off = start inside the file) and how long it stays."""
    from . import media as m
    xs = tl[track]
    if not 0 <= i < len(xs):
        raise ValueError("Položka už neexistuje – obnov stránku.")
    x, T = xs[i], tl["frames"] / FPS
    src = x.get("path")
    full = float(m.probe(src)["duration"]) if src and track in ("sfx", "music") or x.get("kind") == "vmeme" else 999.0
    if off is not None:
        off = max(0.0, min(float(off), full - 0.2))
    if track == "overlays":
        d = max(0.3, min(float(dur if dur is not None else x["t1"] - x["t0"]), T - x["t0"]))
        if x["kind"] == "vmeme":
            o = x.get("off", 0.0) if off is None else off
            d = min(d, full - o)
            x["off"], x["dur"] = round(o, 2), round(d, 2)
            for e in tl["sfx"]:                      # its sound follows
                if e["kind"] == "vmeme" and abs(e["t"] - x["t0"]) < 0.05:
                    e["off"], e["dur"] = round(o, 2), round(d, 2)
        x["t1"] = round(x["t0"] + d, 3)
    elif track == "sfx":
        o = x.get("off", 0.0) if off is None else off
        x["off"] = round(o, 2)
        x["dur"] = round(max(0.1, min(float(dur if dur is not None else x.get("dur", 4)), full - o)), 2)
    elif track == "music":
        if off is not None:
            x["offset"] = round(off, 2)
        if dur is not None:
            x["end"] = round(min(T, x["start"] + max(1.0, float(dur))), 3)
    elif track in ("text", "looks"):
        a, b = ("s", "e") if track == "text" else ("t0", "t1")
        parts = _parts(tl, track, x)
        x[b] = round(min(T, x[a] + max(0.3, float(dur if dur is not None else x[b] - x[a]))), 3)
        for s in parts:                              # WASTED / MISSION PASSED text ends with its effect
            s["e"] = round(max(s["s"] + 0.3, x[b]), 3)
    return tl


def span(tl, track, i, t0, t1):
    """Trim handles: the item now runs t0–t1; moving the left edge also moves where its video / sound starts."""
    xs = tl[track]
    if not 0 <= i < len(xs):
        raise ValueError("Položka už neexistuje – obnov stránku.")
    x = xs[i]
    t0, t1 = max(0.0, float(t0)), float(t1)
    if t1 - t0 < 0.3:
        raise ValueError("Moc krátké.")
    a, b = {"overlays": ("t0", "t1"), "looks": ("t0", "t1"), "text": ("s", "e"), "music": ("start", "end")}.get(track, ("t", None))
    shift = t0 - x[a]
    if track == "sfx":
        off = max(0.0, x.get("off", 0.0) + shift)
        x["t"], x["off"], x["dur"] = round(t0, 3), round(off, 2), round(t1 - t0, 2)
        return trim(tl, track, i, off, t1 - t0)
    if track == "music":
        x["offset"] = round(max(0.0, x.get("offset", 0.0) + shift), 2)
    old = x[a]
    if track == "overlays":
        for e in tl["sfx"]:                          # the meme's own sounds go with its start
            if abs(e["t"] - old) < 0.05 and e["kind"] in ("pop", "vmeme"):
                e["t"] = round(t0, 3)
        if x["kind"] == "vmeme":
            x["off"] = round(max(0.0, x.get("off", 0.0) + shift), 2)
    x[a] = round(t0, 3)
    if b:
        x[b] = round(t0 + 0.3, 3)                    # trim() sets the real length (clamped to the file)
    if track in ("overlays", "text", "looks"):
        return trim(tl, track, i, x.get("off") if x.get("kind") == "vmeme" else None, t1 - t0)
    return trim(tl, track, i, None, t1 - t0)


def media_kind(path):
    ext = Path(path).suffix.lower()
    return "image" if ext in IMAGE_EXT else "video" if ext in VIDEO_EXT else "audio" if ext in AUDIO_EXT else None


def media(state, op, folder):
    """The project's media bin: the user's own files, placed on the timeline by drag & drop."""
    from . import media as m
    bin_ = state.setdefault("media", [])
    if op["op"] == "media_add":
        for path in op.get("paths", []):
            p, kind = Path(path), media_kind(path)
            if not p.is_file() or not kind or any(x["path"] == str(p) for x in bin_):
                continue
            item = {"path": str(p), "name": p.name, "type": kind}
            if kind != "image":
                item["dur"] = round(float(m.probe(str(p))["duration"]), 2)
            if kind == "video":                     # a small picture for the bin
                th = "mthumb_" + hashlib.sha1(str(p).encode()).hexdigest()[:12] + ".jpg"
                m.thumbnail(str(p), min(1.0, item["dur"] / 2), str(Path(folder).parent / th), 240)
                item["thumb"] = th
            bin_.append(item)
    elif op["op"] == "media_del":
        i = int(op["i"])
        if 0 <= i < len(bin_):
            bin_.pop(i)
    return state


UNDO = 30


def apply(state, op, undo):
    """One change from the Střižna; `undo` is the project's stack of earlier timelines (Ctrl+Z, in memory),
    the automatic cut is kept aside for "reset"."""
    tl = state.get("timeline")
    if not tl:
        raise ValueError("Nejdřív nech video sestříhat.")
    if op.get("op") in ("media_add", "media_del"):        # the bin is not part of the cut: no undo step
        return media(state, op, op["folder"])
    if op.get("op") == "undo":
        if not undo:
            raise ValueError("Není co vrátit.")
        state["timeline"] = undo.pop()
        state["manual"] = max(0, state.get("manual", 0) - 1)
        return state
    undo.append(copy.deepcopy(tl))
    del undo[:-UNDO]
    if op.get("op") == "reset":
        if state.get("timeline_auto"):
            state["timeline"] = copy.deepcopy(state["timeline_auto"])
        state["manual"] = 0
        return state
    state.setdefault("timeline_auto", copy.deepcopy(tl))
    track, i = op.get("track"), op.get("i")
    before = copy.deepcopy(tl[track][int(i)]) if track in tl and isinstance(i, int) and 0 <= i < len(tl[track]) else None
    _do(tl, op)
    if op.get("op") in ("del", "trim", "span", "move"):
        from . import learn                         # the program learns from what the user changes
        after = None
        if op["op"] != "del":
            after = next((x for x in tl[track] if before and x.get("path") == before.get("path")
                          and x.get("title") == before.get("title")), None) if track == "overlays" else None
        learn.record(op, before, after)
    state["manual"] = state.get("manual", 0) + 1
    return state


def _do(tl, op):
    if op.get("op") == "add":
        add(tl, op.get("kind"), op.get("path", ""), op.get("t", 0), op["folder"])
    elif op.get("op") == "span":
        span(tl, op.get("track"), int(op["i"]), op["t0"], op["t1"])
    elif op.get("op") == "trim":
        trim(tl, op.get("track"), int(op["i"]), op.get("off"), op.get("dur"))
    elif op.get("op") == "move":
        move(tl, op.get("track"), int(op["i"]), op["t"])
    elif op.get("op") == "del":
        if op.get("track") not in ("overlays", "sfx", "music", "text", "looks"):
            raise ValueError("Neznámá stopa.")
        delete(tl, op["track"], int(op["i"]))
    elif op.get("op") == "cut":
        cut(tl, op["a"], op["b"])
    else:
        raise ValueError("Neznámá úprava.")


if __name__ == "__main__":                          # self-check: cut through the middle of a clip
    tl = {"clips": [{"id": "c0", "start": 0, "frames": 300, "src_in": 10.0, "src_out": 20.0, "speed": 1.0, "kind": "talk",
                     "motion": {"punch": [{"t": 6.0, "z": 1.3, "d": 0.1}]}, "fx": []},
                    {"id": "c1", "start": 300, "frames": 150, "src_in": 50.0, "src_out": 55.0, "speed": 1.0, "kind": "talk",
                     "motion": {}, "fx": []}],
          "frames": 450, "overlays": [{"t0": 12.0, "t1": 14.0, "kind": "meme"}, {"t0": 5.0, "t1": 6.0, "kind": "meme"}],
          "looks": [], "text": [], "sfx": [{"t": 12.0, "kind": "pop"}, {"t": 3.5, "kind": "whoosh"}],
          "music": [{"start": 0.0, "end": 15.0, "offset": 0.0}]}
    cut(tl, 4.0, 8.0)
    assert [c["id"] for c in tl["clips"]] == ["c0", "c0b", "c1"] and tl["frames"] == 330
    assert tl["clips"][1]["src_in"] == 18.0 and tl["clips"][1]["start"] == 120
    assert tl["clips"][1]["motion"]["punch"] == []                 # punch at 6 s was inside the cut
    assert [o["t0"] for o in tl["overlays"]] == [8.0] and [e["t"] for e in tl["sfx"]] == [8.0, 3.5]
    assert tl["music"][0]["end"] == 11.0
    delete(tl, "overlays", 0)
    assert tl["overlays"] == [] and [e["kind"] for e in tl["sfx"]] == ["whoosh"]
    print("manual ok")
