"""The user's own changes of the finished cut. Everything is addressed by id; what belongs to an item (the sound of a meme,
the text of a WASTED) goes with it. Every change can be undone; "reset" brings the automatic cut back."""
import copy
import hashlib
from pathlib import Path

from .. import ff
from ..brain import picture
from ..paths import AUDIO_EXT, CACHE, IMAGE_EXT, VIDEO_EXT
from ..settings import FPS
from . import catalog
from . import timeline as T
from .director import DETAIL

UNDO = 40
SOURCED = ("vmeme", "sfx", "music")             # these play a part of a file: "off" is where in it they start
SAY, PLACES = 90, {"top": 0.2, "middle": 0.53, "bottom": 0.76}      # his own text: letters at most, where it stands (share of the height)
VIEWS, EDGE = ("pip", "game", "cam", "face"), 0.1                    # what a shot can show; s: a shot is not divided closer to its end than this


def kind_of(path):
    ext = Path(path).suffix.lower()
    return "image" if ext in IMAGE_EXT else "video" if ext in VIDEO_EXT else "audio" if ext in AUDIO_EXT else None


def find(tl, iid):
    x = next((x for x in tl["items"] if x["id"] == iid), None)
    if x is None:
        raise ValueError("Ta položka už ve střihu není.")
    return x


def _own(tl, x):
    return [y for y in tl["items"] if y.get("owner") == x["id"]]


def move(tl, iid, t):
    x, end = find(tl, iid), T.seconds(tl)
    d = x["t1"] - x["t0"]
    t = round(max(0.0, min(float(t), end - min(d, end) if x["type"] not in ("sfx", "music") else end - 0.1)), 3)
    by = t - x["t0"]
    for y in [x] + _own(tl, x):
        y["t0"], y["t1"] = round(y["t0"] + by, 3), round(y["t1"] + by, 3)
        if y["type"] == "drop":
            y["at"] = round(y["at"] + by, 3)
    if x["type"] == "music":
        x["t1"] = round(min(x["t1"], end), 3)


def span(tl, iid, t0, t1):
    """The item now runs t0–t1. Moving its left edge also moves the place in the file it starts from."""
    x = find(tl, iid)
    old0, old1 = x["t0"], x["t1"]
    t0, t1 = max(0.0, float(t0)), float(t1)
    if x["type"] in SOURCED:
        off = max(0.0, x.get("off", 0.0) + t0 - old0)
        full = ff.duration(x["path"]) or 0
        if x["type"] != "music":                                    # music goes round when the track ends
            t1 = min(t1, t0 + max(0.0, full - off))
        x["off"] = round(off, 3)
    if x["type"] != "sfx":
        t1 = min(t1, T.seconds(tl))
    if t1 - t0 < 0.15:
        raise ValueError("Tak krátké to být nemůže.")
    x["t0"], x["t1"] = round(t0, 3), round(t1, 3)
    for y in _own(tl, x):                                           # what started / ended with it still does
        if y["type"] == "sfx" and y.get("kind") == "meme_sound":
            y.update(t0=x["t0"], t1=x["t1"], off=x.get("off", 0.0))
        elif abs(y["t1"] - old1) < 0.05 and y["type"] != "sfx":
            y["t0"], y["t1"] = round(max(x["t0"], y["t0"] + t0 - old0), 3), x["t1"]
        else:
            y["t0"], y["t1"] = round(y["t0"] + t0 - old0, 3), round(y["t1"] + t0 - old0, 3)


def source(tl, iid, off, dur=None):
    """Which part of its file a video meme / sound / song plays."""
    x = find(tl, iid)
    if x["type"] not in SOURCED:
        raise ValueError("Tady se výřez nevybírá.")
    full = ff.duration(x["path"]) or 0
    x["off"] = round(max(0.0, min(float(off), max(0.0, full - 0.2))), 3)
    span(tl, iid, x["t0"], x["t0"] + float(dur or x["t1"] - x["t0"]))


def cut(tl, a, b):
    """Cuts out video time a–b; everything after it moves up."""
    a, b = max(0.0, float(a)), min(T.seconds(tl), float(b))
    if b - a < 0.1:
        raise ValueError("Úsek k vystřižení je moc krátký.")
    out = []
    for c in tl["clips"]:
        s, e = T.t0(c), T.t1(c)
        if e <= a + 0.01 or s >= b - 0.01:
            out.append(c)
            continue
        if a - s > 0.05:
            out.append(T.part(c, 0.0, a - s))
        if e - b > 0.05:
            k = T.part(c, b - s, e - s)
            if a - s > 0.05:
                k["id"] = T.new_id(tl, "c")
            out.append(k)
    if not out:
        raise ValueError("Takhle by z videa nic nezbylo.")
    tl["clips"] = out
    T.place(tl)
    d, gone = b - a, []
    for x in tl["items"]:
        if x["type"] == "music":
            if x["t0"] >= b:
                x["t0"], x["t1"] = x["t0"] - d, x["t1"] - d
            elif x["t1"] > a:                                      # it plays through the cut: it simply goes on
                if x["t0"] >= a:
                    x["off"], x["t0"] = x.get("off", 0.0) + b - x["t0"], a
                x["t1"] = max(a, x["t1"] - d) if x["t1"] >= b else a
            x["t0"], x["t1"] = round(x["t0"], 3), round(min(x["t1"], T.seconds(tl)), 3)
            if x["t1"] - x["t0"] < 1:
                gone.append(x["id"])
        elif a <= x["t0"] < b:
            gone.append(x["id"])
        elif x["t0"] >= b:
            x["t0"], x["t1"] = round(x["t0"] - d, 3), round(x["t1"] - d, 3)
            if x["type"] == "drop":
                x["at"] = round(x["at"] - d, 3)
        elif x["t1"] > a and x["type"] != "sfx":
            x["t1"] = round(max(a, x["t1"] - d), 3)
            if x["t1"] - x["t0"] < 0.3:
                gone.append(x["id"])
    T.remove_items(tl, gone)


def zoomed(c):
    """2: the shot stands close to one thing, 1: it jumps closer for a moment, 0: the whole picture."""
    m = c["motion"]
    return 2 if m.get("at") else int(any(not p.get("gag") for p in m["punch"]) or bool(m["focus"]))


def still(tl, cid, what="zoom"):
    """The shot without its zoom (or shake, or trans) and its sound: the whole picture, with the camera window again where the close look
    took it away."""
    c = next((c for c in tl["clips"] if c["id"] == cid), None)
    if c is None:
        raise ValueError("Ten záběr už ve střihu není.")
    m, why = c["motion"], {"přechod na jinou scénu"} if what == "trans" else set()
    if what == "zoom":
        why = {x.get("why") for x in m["punch"] + m["focus"] + [c] if not x.get("gag")} | {"náběh na pointu"}
        if m.pop("at", None) and c.get("shot") == "game" and c.get("pip"):
            c["shot"] = "pip"
        m.update(base=1.0, push=0.0, punch=[p for p in m["punch"] if p.get("gag")], focus=[])
        c.pop("why", None)
    else:
        m[what] = [] if what == "shake" else None
        if what == "shake":
            m.pop("fright", None)
    T.remove_items(tl, [x["id"] for x in T.items(tl, "sfx") if x["why"] in why and -0.3 <= x["t0"] - T.t0(c) < c["frames"] / FPS])


def shows(c):
    """What the shot shows, one of VIEWS; None when the camera is not a picture of its own."""
    return None if not c.get("pip") else "face" if c.get("shot") == "cam" and "at" in c["motion"] else c.get("shot")


def _divide(tl, t):
    """A new shot begins at time t; the recording runs on, only the picture may change there."""
    c = T.clip_at(tl, t)
    at, n = (round((t - T.t0(c)) * FPS) / FPS, c["frames"] / FPS) if c else (0, 0)
    if EDGE <= at <= n - EDGE:
        rest = T.part(c, at, n)
        rest.update(id=T.new_id(tl, "c"), jump=False)
        i = tl["clips"].index(c)
        tl["clips"][i:i + 1] = [T.part(c, 0.0, at), rest]
        T.place(tl)


def view(tl, what, a, b, takes):
    """From a to b the video shows the game with the camera window, the game alone, the camera over the whole picture or only his face."""
    a, b, by, done = max(0.0, float(a)), min(T.seconds(tl), float(b)), {t["id"]: t for t in takes}, 0
    if what not in VIEWS or b - a < 2 * EDGE:
        raise ValueError("Úsek je moc krátký." if what in VIEWS else "Neznámý záběr.")
    _divide(tl, a)
    _divide(tl, b)
    for c in tl["clips"]:
        if not c.get("pip") or T.t0(c) < a - EDGE or T.t1(c) > b + EDGE:
            continue
        spot = picture.face(by[c["take"]], (c["src_in"] + c["src_out"]) / 2) if what == "face" else None
        if what == "face" and not spot:
            raise ValueError("V tomhle místě není na kameře vidět obličej.")
        c["motion"].pop("at", None)
        if "cam" in (c["shot"], what) or spot:                              # a zoom belongs to the picture it was made for
            c["motion"]["punch"] = []
        c["motion"].update({"base": 1.0, "push": 0.0, "focus": [], **({"base": DETAIL, "at": spot} if spot else {})})
        c["shot"], done = "cam" if spot else what, done + 1
        c.pop("why", None)
    if not done:
        raise ValueError("Kamera tu není zvlášť vedle hry, není co přepnout.")


def say(tl, o):
    """The user's own words over the picture; with an id those of a text he has put there already."""
    text, place = " ".join(str(o.get("text") or "").split())[:SAY], o.get("place") if o.get("place") in PLACES else "middle"
    more = {"text": text, "place": place, "y": PLACES[place]}
    if not text:
        raise ValueError("Napiš, co má na obrazovce být.")
    if o.get("id"):
        x = find(tl, o["id"])
        if x["type"] != "text" or not x.get("user"):
            raise ValueError("Tenhle text se přepsat nedá.")
        x.update(more)
        return x
    end = T.seconds(tl)
    t = max(0.0, min(float(o.get("t") or 0), end - 0.5))
    return T.item(tl, "text", t, min(end, t + 2.0), "přidáno ručně", style="say", user=True, **more)


def add(tl, what, path, t):
    """The user's own file at video time t: a sound, a meme (picture or video) or music."""
    p, end = Path(path), T.seconds(tl)
    kind = kind_of(p)
    if not p.is_file():
        raise ValueError("Soubor neexistuje.")
    t = max(0.0, min(float(t), end - 0.5))
    full = ff.duration(p) if kind != "image" else None
    if kind != "image" and not full:
        raise ValueError("Tenhle soubor nejde přehrát.")
    base = {"path": str(p), "title": p.stem, "user": True}
    if what == "sfx" and kind in ("audio", "video"):
        return T.item(tl, "sfx", t, t + min(8.0, full), "přidáno ručně", **base, kind="user", gain=-9, off=0.0, prio=9)
    if what == "meme" and kind == "image":
        out = CACHE / "web2" / ("user2_" + hashlib.sha1(f"{p}{p.stat().st_mtime}".encode()).hexdigest()[:12] + ".png")
        if not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            catalog.sticker(p.read_bytes(), out, 720, border=0)
        return T.item(tl, "meme", t, min(end, t + 2.0), "přidáno ručně", **{**base, "path": str(out)})
    if what == "meme" and kind == "video":
        d = min(6.0, full, end - t)
        x = T.item(tl, "vmeme", t, t + d, "přidáno ručně", **base, off=0.0)
        if ff.probe(p)["audio_streams"]:
            T.item(tl, "sfx", t, t + d, p.stem, path=str(p), title=p.stem, user=True, owner=x["id"], kind="meme_sound", gain=-6, off=0.0, prio=9)
        return x
    if what == "music" and kind == "audio":                         # it takes over to the end of the song playing there
        songs = sorted(T.items(tl, "music"), key=lambda m: m["t0"])
        now = next((m for m in songs if m["t0"] <= t < m["t1"]), None)
        stop = now["t1"] if now else min([m["t0"] for m in songs if m["t0"] > t] + [end, t + 120])
        if now:
            if t - now["t0"] < 1:
                T.remove_items(tl, [now["id"]])
            else:
                now["t1"] = round(t, 3)
        return T.item(tl, "music", t, stop, "přidáno ručně", **base, off=0.0, mood="vlastní", risk="own")
    raise ValueError("Tenhle soubor sem nejde. Zvuk a hudba: mp3, wav… Meme: obrázek nebo video.")


OPS = {"del": lambda tl, o: T.remove_items(tl, o["ids"]), "move": lambda tl, o: move(tl, o["id"], o["t"]),
       "span": lambda tl, o: span(tl, o["id"], o["t0"], o["t1"]), "source": lambda tl, o: source(tl, o["id"], o["off"], o.get("dur")),
       "cut": lambda tl, o: cut(tl, o["a"], o["b"]), "still": lambda tl, o: [still(tl, i, o.get("what", "zoom")) for i in o.get("ids") or [o["id"]]], "add": lambda tl, o: add(tl, o.get("what"), o.get("path") or "", o.get("t") or 0),
       "say": say, "view": lambda tl, o: view(tl, o.get("what"), o["a"], o["b"], o["takes"])}


def apply(p, op):
    """One change of the project's cut. Returns the item before and after it (for learning)."""
    with p.lock:
        tl, name = p.state.get("timeline"), op.get("op")
        if not tl:
            raise ValueError("Nejdřív nech video sestříhat.")
        if name == "undo":
            if not p.undo:
                raise ValueError("Není co vrátit.")
            p.state["timeline"], p.state["edits"] = p.undo.pop()
            return None, None
        if name != "reset" and name not in OPS:
            raise ValueError("Neznámá úprava.")
        new = copy.deepcopy(p.state["timeline_auto"] if name == "reset" and p.state.get("timeline_auto") else tl)
        one = op.get("id") or (op.get("ids") or [None])[0]
        before = copy.deepcopy(next((x for x in tl["items"] if x["id"] == one), None))
        if name != "reset":
            try:
                OPS[name](new, {**op, "takes": p.state["takes"]})    # on a copy: a refused change leaves the cut as it was
            except (KeyError, TypeError):
                raise ValueError("Úprava nemá všechno, co potřebuje.") from None
        p.undo.append((tl, p.state.get("edits", 0)))
        del p.undo[:-UNDO]
        if not p.state.get("timeline_auto"):
            p.state["timeline_auto"] = tl
        p.state["timeline"], p.state["edits"] = new, 0 if name == "reset" else p.state.get("edits", 0) + 1
        return before, next((x for x in new["items"] if x["id"] == one), None)
