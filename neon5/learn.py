"""What the user teaches the program: things removed twice are not used again, how long pictures stay, when they come, his written
remarks. Nothing of it changes the cut by itself: it is only a candidate. The candidate is tested, the user approves it, and it
becomes a numbered version; any older version can be brought back."""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .cut import edits
from .cut import timeline as T
from .paths import APP, LEARN, NO_WINDOW, SHARED, read_json, write_json

_lock = threading.Lock()
BAD_AFTER, FRESH_H = 2, 24
CANDIDATE, ACTIVE, TEST = LEARN / "kandidat.json", LEARN / "aktivni.json", LEARN / "test.json"
KINDS = {"meme": "meme_bad", "vmeme": "meme_bad", "photo": "meme_bad", "sfx": "sfx_bad", "music": "music_bad"}


def _version(n):
    return LEARN / "verze" / f"v{n:03d}.json"


def _versions():
    return sorted(int(f.stem[1:]) for f in (LEARN / "verze").glob("v*.json"))


def _start():
    """The first time: what version 4 had approved is taken over as version 1."""
    old = (read_json(SHARED / "uceni" / "aktivni.json") or {}).get("uceni") or {}
    v = {"version": 1, "learned": {k: v for k, v in old.items() if k != "notes"}, "about": "převzato z NEON CUT 4", "time": time.time()}
    write_json(_version(1), v, 1)
    write_json(ACTIVE, v, 1)
    if not CANDIDATE.exists():
        write_json(CANDIDATE, v["learned"], 1)
    return v


def _active():
    return read_json(ACTIVE) or _start()


def candidate():
    a = _active()
    return read_json(CANDIDATE, a["learned"])


def in_use():
    """What the cut uses: the approved version (only the test of the candidate sees the candidate)."""
    return candidate() if os.environ.get("NEON5_LEARN") == "candidate" else _active()["learned"]


def bad(d, kind):
    return {k for k, n in d.get(kind, {}).items() if n >= BAD_AFTER}


def _mean(d, key, v, n=20):
    k, m = d.get(key, [0, 0.0])
    k = min(k + 1, n)
    d[key] = [k, round(m + (v - m) / k, 3)]


def record(op, before, after):
    """One change made in the editor. The user's own items teach nothing about the program."""
    if not before or before.get("user") or op.get("op") not in ("del", "move", "span", "source"):
        return
    with _lock:
        d, kind, name = candidate(), before["type"], before.get("title")
        if op["op"] == "del":
            if name and kind in KINDS and not before.get("owner"):
                x = d.setdefault(KINDS[kind], {})
                x[name] = x.get(name, 0) + 1
        elif after and kind == "vmeme" and op["op"] != "move":
            d.setdefault("vmeme_cut", {})[before["path"]] = [after.get("off", 0.0), round(after["t1"] - after["t0"], 2)]
        elif after and kind == "meme" and op["op"] == "span":
            _mean(d, "meme_len", after["t1"] - after["t0"])
        elif after and kind in ("meme", "vmeme") and op["op"] == "move" and abs(after["t0"] - before["t0"]) < 4:    # a timing fix, not a new place
            _mean(d, "meme_shift", after["t0"] - before["t0"])
        write_json(CANDIDATE, d, 1)


def forget(back):
    """Items the user removed and then took back: the removal was not meant."""
    with _lock:
        d = candidate()
        for x in back:
            known = d.get(KINDS.get(x["type"]), {})
            if x.get("title") in known and not x.get("owner") and not x.get("user"):
                known[x["title"]] -= 1
                if known[x["title"]] <= 0:
                    del known[x["title"]]
        write_json(CANDIDATE, {k: v for k, v in d.items() if v != {} or k not in KINDS.values()}, 1)


# ---------------------------------------------------------------- written remarks: "10:50 náhodný zvuk", "tempo pomalé", "2:15 nedávat zoomy"
_TIME = re.compile(r"(?<!\d)(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?!\d)")
_THINGS = {"meme": r"\bm[eé]m|meme", "sfx": r"zvuk|sfx|ruch", "zoom": r"zoom|\bz[uů]m|p[rř]ibl[ií][zž](?!n)|punch(?!l)", "shake": r"ot[rř]es(?!n)|otras(?!n)|shak|\bt[rř]es[eou]", "trans": r"p[rř]echod",
           "fx": r"efekt", "music": r"hudb|p[ií]s[nň]|song"}
_MY = re.compile(r"\b(ve?|na|o|po|ke?|kv[uů]li|d[ií]ky|proti|s|z|do|u)\s+m[eé](m|ho|mu)\b", re.I)              # "v mém videu" is no meme
_FEW, _MORE = r"\bm[aá]lo", r"\bchyb|\bv[ií]ce?\b|\bviac|p[rř]id[aáe]"
_LESS = r"\b(moc|mnoho|m[eé]n[eěií]|menej|m[ií][nň]|tolik|to[lľ]ko|hodn[eě]|ve[lľ]a|uber|ubrat)\b|p[rř][ií]li[sš]|nav[ií]c"
_OFF = r"\bnechc|\bned[aá]v|[zž](?:[aá]|ia)dn|nel[ií]b|nep[aá][cč]|\bbez\b|\bne\b|zru[sš]|vypn|nepou[zž]|\bpry[cč]\b|odstra[nň]"
_BAD = r"\bvad[ií]|otravn|\bru[sš][ií]|zbyte[cč]|zbyto[cč]|hrozn|[sš]patn|\bdivn|n[aá]hodn|nehod[ií]|nesed[ií]|trapn"
_GOOD = r"super|par[aá]d|skv[eě]l|\bl[ií]b|p[aá][cč][ií]|fajn|\bdobr|bezva|kr[aá]sn|\bsed[ií]"
_NOT = r"\b(nen[ií]|nejsou|nebyl\w*|nie (je|s[uú]))\b"
_FASTER, _SLOWER = r"(?<!z)pomal(?!ej)|rychlej|zrychl|\bnud|zdlouhav|dlouh[eéáý]|vle[cč]e", r"moc rychl|pomalej|zpomal(?!en|ov)|zbrkl|usp[eě]ch|nest[ií]h"
_LATE, _EARLY = r"pozd", r"brz[oy]|d[rř][ií]v"
_STEP = {"meme_gate": (0.3, -2.0, 2.0), "sfx_per_min": (0.9, 0.5, 1.5), "pace": (0.93, 0.6, 1.4), "punch_per_min": (0.7, 0.0, 2.0), "shake_per_min": (0.7, 0.0, 2.0), "trans_per_min": (0.7, 0.0, 2.0)}
_FX = {"zoom": ("punch_per_min", "přiblížení"), "shake": ("shake_per_min", "otřesů"), "trans": ("trans_per_min", "přechodů"), "sfx": ("sfx_per_min", "zvuků")}


def _tune(d, key, up):
    step, lo, hi = _STEP[key]
    t = d.setdefault("tune", {})
    if key != "meme_gate" and t.get(key) == 0 and not up:           # none at all is already less
        return
    v = t.get(key, 0.0) + (step if up else -step) if key == "meme_gate" else (t.get(key, 1.0) or up * step ** 2) * (1 / step if up else step)
    t[key] = round(min(hi, max(lo, v)), 3)


def _wish(said):
    """What he wants of the thing he names: more | less | off (none at all) | good (as it is) | None = he does not say."""
    has = lambda rx: re.search(rx, said, re.I)
    turned = has(_NOT)
    if has(_FEW) or turned and has(r"[zž](?:[aá]|ia)dn") or has(_MORE) and not has(_OFF):
        return "more"
    if has(_LESS) or has(_MORE) or has(_GOOD if turned else _BAD):
        return "less"
    return "off" if has(_OFF) else "good" if has(_BAD if turned else _GOOD) else None


def remark(text, tl):
    """Written feedback → the candidate, for the videos to come. Returns what was understood (Czech), the lines that say nothing it could
    change, and the edits that do it in this cut right away. Praise is no complaint: a thing is changed only when he says how, or that it is
    wrong at a time."""
    got, missed, ops = [], [], []

    def near(kinds, t, reach):
        xs = [x for x in (tl or {}).get("items", []) if x["type"] in kinds and not x.get("owner") and x["t0"] - reach <= t <= x["t1"] + reach]
        return min(xs, key=lambda x: abs(x["t0"] - t), default=None)

    def shots(what, t):
        """The shots with this effect: the one at the time he wrote, or all."""
        cs = [c for c in (tl or {}).get("clips", []) if (edits.zoomed(c) if what == "zoom" else c["motion"][what])]
        far = lambda c: max(0, T.t0(c) - t, t - T.t1(c))
        return cs if t is None else [c for c in sorted(cs, key=far) if far(c) <= 3][:1]

    def learnt(said, wish, d):
        k, m = {n for n, rx in _THINGS.items() if re.search(rx, _MY.sub(" ", said), re.I)}, _TIME.search(said)
        t, when = (int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]), m[0]) if m else (None, "")
        has = lambda rx: re.search(rx, said, re.I)
        if "sfx" in k and t is None and re.search(r"\bzvuk(u|em)?\b", said, re.I):
            k.discard("sfx")                                        # "zvuk je potichu": the sound of the recording, not the effects
        if "fx" in k and not k & set(_FX):                          # "efekt" at a time is a sound, in general all of them
            k |= {"sfx"} if t is not None else set(_FX)
        fx = [_FX[x] for x in _FX if x in k and (x != "sfx" or t is None)]
        timing = "meme" in k and t is not None and (has(_LATE) or has(_EARLY))
        if not timing and (wish == "good" or wish is None and t is None):
            wish = "good" if wish else None
            if not k and not wish and has(_SLOWER) or not k and has(_FASTER) and not has(_NOT):
                slower = bool(has(_SLOWER))
                _tune(d, "pace", slower)
                return ["pomalejší tempo" if slower else "rychlejší tempo"]
            return ["nechám, jak to je"] if wish else []
        if "meme" in k and wish == "more" and not timing:
            _tune(d, "meme_gate", False)
            return ["víc memů"]
        if "meme" in k and t is not None:
            x = near(("meme", "vmeme", "photo"), t, 3)
            if not x:
                return [f"v {when} jsem meme nenašel"]
            if timing:
                late = bool(has(_LATE))
                ops.append({"op": "move", "id": x["id"], "t": x["t0"] + (-0.5 if late else 0.5)})
                _mean(d, "meme_shift", -0.5 if late else 0.5)
                d["meme_shift"][0] = max(3, d["meme_shift"][0])
                return ["memy o kousek " + ("dřív" if late else "později")]
            b = d.setdefault("meme_bad", {})
            b[x["title"]] = b.get(x["title"], 0) + 1
            _tune(d, "meme_gate", True)
            ops.append({"op": "del", "ids": [x["id"]]})
            return [f"meme „{x['title']}“ se nehodil, budu přísnější"]
        out = []
        if "meme" in k and wish == "off":
            d.setdefault("tune", {})["meme_gate"] = _STEP["meme_gate"][2]
            ops.append({"op": "del", "ids": [x["id"] for x in (tl or {}).get("items", []) if x["type"] in T.PICTURES and not x.get("user")]})
            out.append("skoro žádné memy")
        elif "meme" in k:
            _tune(d, "meme_gate", True)
            out.append("méně memů, budu přísnější")
        for what in [x for x in _FX if _FX[x] in fx and (wish == "off" or t is not None and wish != "more")]:
            ops.append({"op": "still", "ids": [c["id"] for c in shots(what, t)], "what": what} if what != "sfx" else
                       {"op": "del", "ids": [x["id"] for x in (tl or {}).get("items", []) if x["type"] == "sfx" and not x.get("owner") and not x.get("user")]})
        for key, name in fx:
            if wish == "off" and t is None:                         # said in general; about one place it only means fewer
                d.setdefault("tune", {})[key] = 0.0
            else:
                _tune(d, key, wish == "more")
            out.append(("víc " if wish == "more" else "méně " if d["tune"][key] else "žádných ") + name)
        if not out and k & {"sfx", "music"} and t is not None:
            what = "music" if "music" in k else "sfx"
            x = near((what,), t, 0 if what == "music" else 3)
            if not x:
                return [f"v {when} jsem {'hudbu' if what == 'music' else 'zvuk'} nenašel"]
            d.setdefault(KINDS[what], {})[x["title"]] = BAD_AFTER   # named by the user: out right away
            ops.append({"op": "del", "ids": [x["id"]]})
            if what == "sfx":
                _tune(d, "sfx_per_min", False)
            return [f"„{x['title'][:40]}“ už nepoužít"]
        if not k and (has(_SLOWER) or has(_FASTER)):
            slower = bool(has(_SLOWER))
            _tune(d, "pace", slower)
            return ["pomalejší tempo" if slower else "rychlejší tempo"]
        return out
    with _lock:
        d = candidate()
        for line in filter(str.strip, re.split(r"[\n;]+", text or "")):
            wish, out = None, []
            for said in re.split(r",|\bale\b", line):               # "nechci zoomy, otřesy ani přechody": the wish holds until another one comes
                wish, kept = _wish(said) or wish, copy.deepcopy(d)
                new = learnt(said, wish, d)
                if new and all(x in out for x in new):              # "moc rychlé, nestíhám" is one complaint
                    d.clear()
                    d.update(kept)
                else:
                    out += new
            got += [x for x in out if x != "nechám, jak to je"]
            if not out:
                missed.append(line.strip()[:120])
        if text and text.strip():
            d["notes"] = (d.get("notes") or [])[-199:] + [{"time": round(time.time()), "text": text.strip()[:2000]}]
        write_json(CANDIDATE, d, 1)
    return got, missed, [x for x in ops if x.get("ids") or x.get("id")]


def drop(path):
    """The user does not want this one learned: that one thing is again as in the version in use."""
    k, _, name = path.partition("/")
    with _lock:
        d, was = candidate(), _active()["learned"]
        new, old = (d.setdefault(k, {}), was.get(k) or {}) if name else (d, was)
        new.pop(name or k, None)
        if (name or k) in old:
            new[name or k] = old[name or k]
        if name and not new and k not in was:
            del d[k]
        write_json(CANDIDATE, d, 1)
    return state()


def tuned(style, learned):
    """The style with what the remarks taught on top."""
    t, s = learned.get("tune") or {}, dict(style)
    s["meme_gate"] += t.get("meme_gate", 0.0)
    s.setdefault("jokes", s["punch_per_min"] >= 1)                  # fewer zooms are no reason for fewer jokes
    for k, _ in _FX.values():
        if k in t and (s.get(k) is not None or t[k] < 1):           # None = no limit
            s[k] = round((1.5 if s.get(k) is None else s[k]) * t[k], 3)
    if not s["punch_per_min"]:
        s.update(push=0, flip=1.0, close_share=0)
    s.update({k: round(s.get(k, 0) * t.get("pace", 1.0), 3) for k in ("pause", "max_shot", "still")})
    return s


# ---------------------------------------------------------------- candidate → test → approval
def _core(d):
    return {k: v for k, v in d.items() if k != "notes"}


def _mark(d):
    return hashlib.sha1(json.dumps(_core(d), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _changes(a, b, path=""):
    if isinstance(a, dict) or isinstance(b, dict):                  # the first lesson of its kind: the page names it, not {"punch_per_min":0.49}
        a, b = a or {}, b or {}
        return [x for k in sorted(set(a) | set(b)) for x in _changes(a.get(k), b.get(k), f"{path}/{k}" if path else k)]
    return [] if a == b else [[path, a, b]]


def test():
    """All tests of the program with a copy of the candidate in place (they have data of their own); the result holds only for exactly this candidate."""
    c = candidate()
    with tempfile.TemporaryDirectory(prefix="neon5_", ignore_cleanup_errors=True) as data:
        write_json(Path(data, LEARN.name, CANDIDATE.name), _core(c), 1)
        r = subprocess.run([sys.executable, "-m", "neon5.tests"], cwd=APP, env={**os.environ, "NEON5_DATA": data, "NEON5_LEARN": "candidate", "PYTHONIOENCODING": "utf-8"},
                           capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    last = (r.stdout.strip().splitlines() or ["nespuštěno"])[-1]
    write_json(TEST, {"mark": _mark(c), "ok": r.returncode == 0, "result": last[:300], "time": time.time()}, 1)
    return state()


def approve():
    t, c = read_json(TEST), candidate()
    if not t or t["mark"] != _mark(c):
        raise ValueError("Tyhle poznatky ještě nejsou otestované.")
    if not t["ok"]:
        raise ValueError(f"Test neprošel ({t['result']}).")
    if time.time() - t["time"] > FRESH_H * 3600:
        raise ValueError("Test je starší než den, spusť ho znovu.")
    return _store(_core(c), "schváleno")


def _store(learned, about):
    n = max(_versions(), default=0) + 1
    v = {"version": n, "learned": learned, "about": about, "time": time.time()}
    write_json(_version(n), v, 1)
    write_json(ACTIVE, v, 1)
    return state()


def back(n):
    """An older version again (stored as a new one); the candidate starts from it."""
    old = read_json(_version(int(n)))
    if not old:
        raise ValueError(f"Verze {n} neexistuje.")
    with _lock:
        write_json(CANDIDATE, {**old["learned"], "notes": candidate().get("notes", [])}, 1)
    return _store(old["learned"], f"návrat k verzi {n}")


def state():
    a, c, t = _active(), candidate(), read_json(TEST)
    fresh = bool(t and t["mark"] == _mark(c) and time.time() - t["time"] < FRESH_H * 3600)
    return {"version": a["version"], "versions": [{k: read_json(_version(n), {}).get(k) for k in ("version", "about", "time")} for n in _versions()],
            "changes": _changes(a["learned"], _core(c))[:60], "test": t if fresh else None, "ready": fresh and t["ok"]}
