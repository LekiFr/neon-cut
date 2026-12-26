"""How pictures come over the game and leave it, how one scene passes into another, how the picture jumps when something hits. The movements are read
from the user's own Premiere presets (.prfpset, plain XML) in his asset pack, the same way as his music and memes: nothing of them is a part of the
program. Without a pack there are two simple ones of ours for pictures, and the zooms, shakes and flashes the renderer draws by itself."""
import math
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from ..settings import FPS
from . import timeline as T

RATE = 4 * FPS                                  # rows a second: a fast move is blurred from what happens within one picture of the video
TICK = 254016000000                             # Premiere's units of time in a second
REST = (0.0, 0.0, 1.0, 1.0, 0.0, 1.0, 0.0, 0.0)  # right, down (shares of the video), width, height, turn (degrees), opacity, skew and its axis (degrees)
SEEN = 0.55                                     # how far (share of the video) a picture is when it begins to be seen
LONGEST = 0.7                                   # s: a longer move would take half of a meme
# the ones that suit a game video, by the names their author gave them; how a picture comes, how it goes, between two scenes, a hit, a zoom
COMES = re.compile(r"^(ultra fast|fast slide|wiggle slide|smooth bounce 2|slide in|big pop-in|nice pop-in)\b(?!.*\bout\b)", re.I)
GOES = re.compile(r"\bout\b", re.I)
SWAPS = re.compile(r"^smooth (slide - (left|right|up|down)|zoom (in|out))$", re.I)
HITS = re.compile(r"^(nudge (up|down|left|right|zoom)|mr beast style)$", re.I)
ZOOMS = re.compile(r"^(smooth zoom|ultra smooth zoom|quick starting zoom|big bounce zoom)$", re.I)
HARD = re.compile(r"beast|bounce", re.I)        # for the strongest hits and lines
SHORT = {"in": 0.45, "out": 0.36}               # s: memes stay for a second or two, so the quick ones come first
SIDES = {"photo": "LEFT", "vmeme": "UP"}        # a picture at the right edge comes from there, one in the lower corner from below
HARD_HIT = 12.0                                 # px of the old shake


# ---------------------------------------------------------------- reading
def _bezier(t, a, b):
    """The value at time t between two keys (time, value, speed in, reach in, speed out, reach out)."""
    (t0, v0, _, _, out, far), (t1, v1, into, near, _, _) = a, b
    d = t1 - t0
    x1, x2, y1, y2 = far, 1 - near, v0 + out * far * d, v1 - into * near * d
    lo, hi, x = 0.0, 1.0, (t - t0) / d
    for _ in range(30):                                                         # when on the curve it is this time
        s = (lo + hi) / 2
        if 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3 < x:
            lo = s
        else:
            hi = s
    return (1 - s) ** 3 * v0 + 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3 * v1


def _keys(p):
    """[(time, [values], speed in, reach in, speed out, reach out)] of a parameter; one that does not move has one key."""
    out = []
    moving = p.findtext("IsTimeVarying") == "true" and p.findtext("Keyframes")
    for k in (p.findtext("Keyframes") if moving else p.findtext("StartKeyframe") or "").split(";"):
        x = k.split(",")
        if len(x) < 8 or not re.match(r"^-?[\d.]+(:-?[\d.]+)?$", x[1]):
            continue
        out.append((int(x[0]) / TICK, [float(v) for v in x[1].split(":")], *(float(v) for v in x[4:8])))
    return out


def _at(keys, t, i=0):
    if t <= keys[0][0]:
        return keys[0][1][i]
    for a, b in zip(keys, keys[1:]):
        if t < b[0]:
            if len(a[1]) == 1:
                return _bezier(t, (a[0], a[1][0], *a[2:]), (b[0], b[1][0], *b[2:]))
            share = _bezier(t, (a[0], 0.0, 0, 0, 0, a[5]), (b[0], 1.0, 0, b[3], 0, 0))      # a point goes straight, its speed is that of the way
            return a[1][i] + (b[1][i] - a[1][i]) * share
    return keys[-1][1][i]


def _move(params):
    """What one effect does, RATE rows a second; None when nothing moves."""
    by = {}
    for p in params:
        name, keys = p.findtext("Name"), _keys(p)
        if name and keys:
            by.setdefault(name, keys)
    times = [k[0] for ks in by.values() if len(ks) > 1 for k in ks]
    if not times:
        return None
    a, b = min(times), max(times)
    get = lambda name, v, *i: [_at(by[name], min(b, a + n / RATE), *i) for n in range(count)] if name in by else [v] * count
    count = max(2, math.ceil((b - a) * RATE - 1e-6) + 1)
    high = "Scale Height" if "Scale Height" in by else "Scale"
    tall = [v / 100 for v in get(high, 100.0)]
    wide = [v / 100 for v in get("Scale Width", 100.0)] if len(by.get("Scale Width", ())) > 1 else tall                       # one that stands still: "uniform scale" is on
    right, down = ([p - q for p, q in zip(get("Position", 0.5, i), get("Anchor Point", 0.5, i))] for i in (0, 1))
    seen = [min(1.0, max(0.0, v / 100)) for v in get("Opacity", 100.0)]
    return list(zip(right, down, wide, tall, get("Rotation", 0.0), seen, get("Skew", 0.0), get("Skew Axis", 0.0)))


@lru_cache(maxsize=8)
def _read(path, _stamp):
    """{name: the rows of its move} of one file of presets."""
    root = ET.parse(path).getroot()
    by = {k: e for e in root.iter() for k in (e.get("ObjectID"), e.get("ObjectUID")) if k}

    def under(e, seen, deep=0):
        if e is None or id(e) in seen or deep > 9:
            return
        seen.add(id(e))
        yield e
        for c in e.iter():
            t = by.get(c.get("ObjectRef") or c.get("ObjectURef") or "") if c is not e else None
            if t is not None and "TreeItem" not in t.tag:
                yield from under(t, seen, deep + 1)
    out = {}
    for e in root.iter():
        if "TreeItem" not in e.tag:
            continue
        name = re.sub(r"\s*\[.*?\]|_\d+$|\s*\((C|LT)\)|Join original.*", "", next((x.text for x in e.iter("Name") if x.text), "")).strip()
        if name in out or not any(x.search(name) for x in (COMES, GOES, SWAPS, HITS, ZOOMS)):
            continue
        for fx in [x for x in under(e, set()) if x.tag == "VideoFilterComponent" and "Geometry" in (x.findtext("MatchName") or "")]:
            try:
                rows = _move(p for p in under(fx, set()) if "ComponentParam" in p.tag)
            except (ArithmeticError, LookupError, ValueError):                  # written in a way we do not know
                continue
            if rows and min(abs(v) for r in (rows[0], rows[-1]) for v in r[2:4]) < 1e-6 and SWAPS.search(name):
                continue                                                        # nothing to measure its size against
            if rows:
                out[name] = rows
                break
    return out


def _same(x, y, least=0.002):
    return all(abs(p - q) < least for p, q in zip(x[:7], y))


def _tidy(rows, coming):
    """The part of a move that is seen: it waits outside for a third of a second, and a rest at the end only holds it up."""
    if not coming:
        rows = rows[::-1]
    while len(rows) > 2 and (max(abs(rows[1][0]), abs(rows[1][1])) > SEEN or min(rows[1][2:4]) < 0.03 or rows[1][5] < 0.02):
        rows = rows[1:]
    while len(rows) > 2 and _same(rows[-2], REST):
        rows = rows[:-1]
    return _round(rows if coming else rows[::-1])


def _round(rows):
    return [tuple(round(v, 4) for v in r) for r in rows]


def _sized(rows, rest):
    """Some moves are drawn on a picture made three times smaller, with its mirrored copies around: the sizes against the one at rest."""
    return [(r[0], r[1], r[2] / rest[2], r[3] / rest[3], *r[4:]) for r in rows]


def _halves(rows):
    """A move over the cut between two scenes → (how the first leaves, how the second comes), each at rest on its side. None: there is no jump in it."""
    far = [max(abs(p - q) * (0.01 if i in (4, 6) else 0 if i == 7 else 1) for i, (p, q) in enumerate(zip(x, y))) for x, y in zip(rows, rows[1:])]
    i = far.index(max(far)) + 1
    if far[i - 1] < 0.5 or not 4 <= i <= len(rows) - 4:
        return None
    on = tuple(2 * p - q for p, q in zip(rows[i - 1], rows[i - 2]))                       # it flies on until the cut; one that waited there stood out of the blur
    return _round(_sized(rows[:i] + [on], rows[0])), _round(_sized(rows[i:], rows[-1]))


# ---------------------------------------------------------------- choosing
def ours():
    """What there is for pictures without a pack of presets: a spring, a way up from below, a small swell before it shrinks away."""
    t = [n / RATE for n in range(round(0.4 * RATE) + 1)]
    like = lambda x=0.0, y=0.0, s=1.0: (x, y, s, s, *REST[4:])
    return ({"Pružina": _tidy([like(s=1 - math.exp(-14 * x) * math.cos(22 * x)) for x in t], True),
             "Zespodu": _tidy([like(y=SEEN * math.exp(-13 * x) * math.cos(9 * x)) for x in t], True)},
            {"Zmenšení": [like(s=max(0.02, 1 + 0.6 * x - 1.6 * x * x)) for x in (n / 24 for n in range(25))]})


class Moves:
    """The moves of the user's presets, and which one is next: always another than the last time."""

    def __init__(self, files):
        self.comes, self.goes, self.swaps, self.hits, self.zooms, self.used = {}, {}, {}, {}, {}, {}
        near = lambda r: _same(r, REST, 0.03)
        for f in files:
            try:
                got = _read(str(f), Path(f).stat().st_mtime)
            except (ET.ParseError, OSError, ValueError):
                continue
            for name, rows in got.items():
                if SWAPS.search(name):
                    if name not in self.swaps and (two := _halves(rows)):
                        self.swaps[name] = two
                elif HITS.search(name):
                    rows = _sized(rows, rows[-1]) if min(rows[-1][2:4]) > 0 else rows
                    if near(rows[-1]):
                        self.hits.setdefault(name, _tidy(rows, True))
                elif ZOOMS.search(name):
                    a, b = rows[0][3], rows[-1][3]
                    if b > a and len(rows) <= LONGEST * RATE:
                        self.zooms.setdefault(name, [round((r[3] - a) / (b - a), 3) for r in rows[::RATE // FPS]] + [1.0])
                else:
                    into = self.comes if near(rows[-1]) and not near(rows[0]) and COMES.search(name) else self.goes if near(rows[0]) and not near(rows[-1]) else None
                    x = _tidy(rows, into is self.comes) if into is not None else ()
                    if 4 <= len(x) <= LONGEST * RATE:
                        into.setdefault(name, x)
        if not (self.comes and self.goes):
            self.comes, self.goes = ours()

    def _turn(self, what, names):
        """One name of each kind after another: a slide, a pop, a wiggle…"""
        kinds, n = {}, self.used.get(what, 0)
        for x in sorted(names):
            kinds.setdefault(re.sub(r"[\s-]*(LEFT|RIGHT|UP|DOWN)$", "", x, flags=re.I), []).append(x)
        self.used[what] = n + 1
        kind = kinds[sorted(kinds)[n % len(kinds)]]
        return kind[n // len(kinds) % len(kind)]

    def picture(self, kind):
        """[name of the move in, name of the move out]"""
        out = []
        for what, all_, side in (("in", self.comes, SIDES.get(kind)), ("out", self.goes, None)):
            names = [n for n, x in all_.items() if len(x) <= SHORT[what] * RATE] or list(all_)
            out.append(self._turn(what, [n for n in names if side and n.upper().endswith(side)] or names))
        return out

    def swap(self):
        return self._turn("swap", self.swaps) if self.swaps else None

    def hit(self, hard):
        names = [n for n in self.hits if bool(HARD.search(n)) == hard] or list(self.hits)
        return self._turn("hit", names) if names else None

    def zoom(self, hard):
        names = [n for n in self.zooms if bool(HARD.search(n)) == hard] or list(self.zooms)
        return self.zooms[self._turn("zoom", names)] if names else None


def give(tl, files):
    """Everything in the cut that moves and has no move yet gets one: x["move"] = names, tl["moves"] = {name: rows}. files: a list, or a function
    that finds them (only when they are needed: a cut that is rendered again keeps its moves)."""
    known, pics = tl.get("moves") or {}, sorted(T.items(tl, *T.PICTURES), key=lambda x: x["t0"])
    pics = [x for x in pics if not set(x.get("move") or ("",)) <= set(known)]
    ms = [c["motion"] for c in tl["clips"]]
    swaps, hits = [m for m in ms if m.get("trans") == "whip" and "move" not in m], [s for m in ms for s in m["shake"] if "move" not in s]
    zooms = [p for m in ms for p in m["punch"] if p["d"] >= 0.1 and "way" not in p and not p.get("gag") and not p.get("step")]        # a channel whose zooms jump keeps its jumps
    if not (pics or swaps or hits or zooms):
        return
    m = Moves(files() if callable(files) else files)
    for x in pics:
        x["move"] = m.picture(x["type"])
        known.update(zip(x["move"], (m.comes[x["move"][0]], m.goes[x["move"][1]])))
    for x in swaps:
        x["move"] = m.swap()
        if x["move"]:
            known.update(zip(halves(x["move"]), m.swaps[x["move"]]))
    for x in hits:
        x["move"] = m.hit(x["a"] >= HARD_HIT)
        if x["move"]:
            known[x["move"]] = m.hits[x["move"]]
    for x in zooms:
        x["way"] = m.zoom(x["z"] > 1.3 and not x.get("soft"))
        if x["way"]:                                                            # half of it is done when the old one had half of it done: on the stressed word
            x["t"] = round(max(0.0, x["t"] + 0.2 * x["d"] - next(i for i, v in enumerate(x["way"]) if v >= 0.5) / FPS), 3)
            x["d"] = round(next(i for i, v in enumerate(x["way"]) if v >= 0.95) / FPS, 3)
    tl["moves"] = known


def halves(name):
    """The names of the two halves of a move between two scenes."""
    return f"{name} 1/2", f"{name} 2/2"


def slides(tl, x):
    """Whether the picture comes from outside (a swish) or grows in its place (a pop)."""
    rows = (tl.get("moves") or {}).get((x.get("move") or ("",))[0])
    return bool(rows) and max(abs(rows[0][0]), abs(rows[0][1])) > 0.3
