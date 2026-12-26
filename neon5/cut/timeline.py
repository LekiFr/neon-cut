"""The cut as data: clips in a row and items over them (memes, pictures, looks, text, sounds, music). See STAVBA.md.
Everything that changes the cut goes through here, so the video is always whole: no gap, nothing outside, nothing orphaned."""
import bisect
import copy
from pathlib import Path

from ..settings import FPS

TALK = ("talk", "hook")
PICTURES = ("meme", "vmeme", "photo")
SPEED = (0.1, 20.0)


def new_id(tl, prefix):
    tl["n"] = tl.get("n", 0) + 1
    return f"{prefix}{tl['n']}"


def empty():
    return {"v": 5, "n": 0, "clips": [], "items": [], "frames": 0, "chapters": [], "credits": [], "skipped": [], "mix": {}}


def clip(tl, take, a, b, scene, kind="talk", speed=1.0, at=None, **more):
    c = {"id": new_id(tl, "c"), "kind": kind, "take": take, "src_in": round(a, 3), "src_out": round(b, 3), "speed": round(speed, 3),
         "scene": scene, "motion": {"base": 1.0, "push": 0.0, "punch": [], "focus": [], "shake": [], "trans": None}, "fx": [], **more}
    c["frames"] = more.get("frames") or length(c)
    tl["clips"].insert(len(tl["clips"]) if at is None else at, c)
    return c


def length(c):
    return max(2, round((c["src_out"] - c["src_in"]) / c["speed"] * FPS))


def part(c, a, b):
    """The part a–b (seconds from its start) of a clip."""
    k = copy.deepcopy(c)
    k["frames"] = max(2, round((b - a) * FPS))
    if c["kind"] != "freeze":
        k["src_in"], k["src_out"] = round(c["src_in"] + a * c["speed"], 3), round(c["src_in"] + b * c["speed"], 3)
    m = k["motion"]
    for name in ("punch", "focus", "shake"):
        m[name] = [{**p, "t": round(p["t"] - a, 3), **({"until": round(p["until"] - a, 3)} if "until" in p else {})} for p in m[name] if a <= p["t"] < b]
    done = sum(p["z"] - m["base"] for p in c["motion"]["punch"] if p.get("step") and p["t"] < a)        # closer with each word: the next shot goes on from there
    if done:
        m.update(base=round(m["base"] + done, 4), punch=[{**p, "z": round(p["z"] + done, 4)} for p in m["punch"]])
    if m.get("fright"):                                             # it lasts, so a cut in the middle of it leaves some on both sides
        ends = [(max(a, p["t"]), min(b, p["t"] + p["d"]), p) for p in m["fright"]]
        m["fright"] = [{**p, "t": round(x - a, 3), "d": round(y - x, 3)} for x, y, p in ends if y - x > 0.05]
    k["fx"] = [{**f, "t": round(f["t"] - a, 3)} for f in k["fx"] if a <= f["t"] < b]
    if a > 0:
        m["trans"], k["first"], k["jump"] = None, False, True
    return k


def item(tl, what, t0, t1, why, **more):
    x = {"id": new_id(tl, "i"), "type": what, "t0": round(t0, 3), "t1": round(t1, 3), "why": why, **more}
    tl["items"].append(x)
    return x


def items(tl, *kinds):
    return [x for x in tl["items"] if x["type"] in kinds]


def place(tl):
    """Starts of the clips after any change of their lengths or order."""
    f = 0
    for c in tl["clips"]:
        c["start"] = f
        f += c["frames"]
    tl["frames"] = f
    return tl


def t0(c):
    return c["start"] / FPS


def t1(c):
    return (c["start"] + c["frames"]) / FPS


def seconds(tl):
    return tl["frames"] / FPS


def at_source(c, src):
    """Video time of a moment of the recording inside clip c."""
    return t0(c) + (src - c["src_in"]) / c["speed"]


def clip_at(tl, t):
    cs = tl["clips"]
    i = bisect.bisect_right([c["start"] for c in cs], t * FPS + 1e-6) - 1
    return cs[i] if cs and 0 <= i and t < seconds(tl) else None


def remove_items(tl, ids):
    """Items and what belongs to them (the sound of a meme, the grey look of WASTED)."""
    ids = set(ids)
    gone = [x for x in tl["items"] if x["id"] in ids or x.get("owner") in ids]
    tl["items"] = [x for x in tl["items"] if x not in gone]
    return gone


def anchors(tl):
    """Where every item holds on to its clip, so a change of the clips carries the items with it."""
    out = {}
    for x in tl["items"]:
        c = clip_at(tl, x["t0"])
        if c and x["type"] != "music":
            out[x["id"]] = (c["id"], x["t0"] - t0(c))
    return out


def follow(tl, held):
    """After a change of clips: items move with their clip; those whose clip or moment is gone are removed. Music keeps its place
    and is only shortened with the video."""
    by, gone, total = {c["id"]: c for c in tl["clips"]}, [], seconds(tl)
    for x in tl["items"]:
        if x["id"] in held:
            cid, rel = held[x["id"]]
            c = by.get(cid)
            if c is None or rel >= c["frames"] / FPS:
                gone.append(x["id"])
                continue
            d = round(t0(c) + rel - x["t0"], 3)
            x["t0"], x["t1"] = round(x["t0"] + d, 3), round(x["t1"] + d, 3)
        elif x["type"] == "music":
            x["t1"] = round(min(x["t1"], total), 3)
            if x["t1"] - x["t0"] < 2:
                gone.append(x["id"])
    return remove_items(tl, gone)


def check(tl, takes):
    """Makes the cut renderable whatever was done to it; returns what had to be fixed (in Czech, for the log)."""
    fixed, dur = [], {t["id"]: t["duration"] for t in takes}
    keep = []
    for c in tl["clips"]:
        end = c.get("path_dur") if c["kind"] == "card" else dur.get(c["take"])
        if end is None or c.get("path") and not Path(c["path"]).is_file():
            fixed.append(f"záběr {c['id']}: jeho záznam nebo soubor chybí – vypuštěn")
            continue
        a, b = max(0.0, c["src_in"]), min(end, c["src_out"])
        if c["kind"] != "freeze":
            if b - a < 0.06:
                fixed.append(f"záběr {c['id']}: prázdný – vypuštěn")
                continue
            c["speed"] = min(SPEED[1], max(SPEED[0], c.get("speed") or 1.0))
            c["src_in"], c["src_out"] = round(a, 3), round(b, 3)
            if abs(c["frames"] - length(c)) > 1:
                c["frames"] = length(c)
        keep.append(c)
    if len(keep) != len(tl["clips"]):
        held = anchors(place(tl))
        tl["clips"] = keep
        follow(place(tl), held)
    place(tl)
    total, bad, last = seconds(tl), [], None
    for x in sorted(tl["items"], key=lambda x: x["t0"]):
        name = x.get("title") or x.get("text") or x["type"]
        if x.get("path") and not Path(x["path"]).is_file():
            bad.append(x["id"])
            fixed.append(f"{name}: soubor chybí ({x['path']}) – vypuštěno")
        elif x["t0"] >= total or x["t1"] <= 0 or x["t1"] - x["t0"] < 0.05:
            bad.append(x["id"])
            fixed.append(f"{name}: mimo video – vypuštěno")
        else:
            x["t0"], x["t1"] = round(max(0.0, x["t0"]), 3), round(min(total, x["t1"]) if x["type"] != "sfx" else x["t1"], 3)
            if x["type"] in PICTURES and not x.get("user"):          # two pictures over each other: the later one starts after
                if last and x["t0"] < last["t1"] and last["id"] not in bad:
                    last["t1"] = x["t0"]
                    if last["t1"] - last["t0"] < 0.6:
                        bad.append(last["id"])
                        fixed.append(f"{last.get('title')}: nezbylo místo – vypuštěno")
                last = x
    remove_items(tl, bad)
    tl["items"].sort(key=lambda x: (x["t0"], x["id"]))
    return fixed
