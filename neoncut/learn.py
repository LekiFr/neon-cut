"""What the user teaches the program in the Střižna (one file for all projects):
- a meme / sound / song deleted twice is not used again,
- the part of a video meme the user trimmed it to is used next time,
- how long the user keeps meme pictures and how much later / earlier he moves them becomes the default."""
import json
import re
import threading

from .config import CACHE_DIR

FILE = CACHE_DIR / "uceni.json"
_lock = threading.Lock()
BAD_AFTER = 2                                    # deletions before a thing is dropped for good


def load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def active():
    """What the CUT uses: the approved version (verze_uceni), never the fresh learning above. load() / record() /
    learn_feedback() only build the candidate; it reaches the cut after a test and the user's approval."""
    from . import verze_uceni
    return verze_uceni.aktivni()["uceni"]


def _save(d):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def _avg(d, key, v, n=20):
    """Running mean of the last ~n values."""
    k, m = d.get(key, [0, 0.0])
    k = min(k + 1, n)
    d[key] = [k, round(m + (v - m) / k, 3)]


def record(op, before, after):
    """op: the Střižna change; before / after: the item it touched (None when not applicable)."""
    if not before or before.get("user"):            # the user's own inserts teach nothing about the program
        return
    with _lock:
        d = load()
        kind, track = op.get("op"), op.get("track")
        if kind == "del":
            name = before.get("title") if track == "overlays" else before.get("name") if track in ("sfx", "music") else None
            if name and before.get("kind") not in ("pop",) and not (track == "sfx" and before.get("kind") == "vmeme"):
                bad = d.setdefault({"overlays": "meme_bad", "sfx": "sfx_bad", "music": "music_bad"}[track], {})
                bad[name] = bad.get(name, 0) + 1
        elif after and track == "overlays":
            if before.get("kind") == "vmeme" and (after.get("off"), after.get("dur")) != (before.get("off"), before.get("dur")):
                d.setdefault("vmeme_cut", {})[before["path"]] = [after.get("off", 0.0), after.get("dur")]
            if before.get("kind") == "meme" and kind in ("trim", "span"):
                _avg(d, "meme_len", after["t1"] - after["t0"])
            if kind == "move" and abs(after["t0"] - before["t0"]) < 4:          # a timing fix, not a new place
                _avg(d, "meme_shift", after["t0"] - before["t0"])
        _save(d)


def note(entry):
    """The user's written verdict on a render, kept for all projects together (material for the next fixes)."""
    with _lock:
        d = load()
        d.setdefault("notes", []).append(entry)
        _save(d)


# ------------------------------------------------------------- learning from the written feedback
# One line = one remark, e.g. "10:50 náhodný zvuk", "30:50 mem pozdě", "tempo pomalé", "chybí memy".
# shortcut: keywords, not understanding; a remark with none of them teaches nothing (it stays in "notes").
_T = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?::(\d{2}))?(?!\d)")
_KW = {
    "meme": re.compile(r"\bm[eé]m|meme", re.I),
    "sfx": re.compile(r"zvuk|efekt|sfx|ruch", re.I),
    "music": re.compile(r"hudb|p[ií]s[nň]|song", re.I),
    "slow": re.compile(r"pomal|nud|zdlouhav|dlouh[eéáý]|vleče|vlece", re.I),
    "fast": re.compile(r"moc rychl|zbrkl|uspěch|uspech|nestíh|nestih", re.I),
    "more": re.compile(r"chyb[ií]|m[aá]lo|v[ií]c|v[ií]ce|přidat|pridat", re.I),
    "late": re.compile(r"pozd|pozdě|pozde", re.I),
    "early": re.compile(r"brzo|brzy|d[rř][ií]v", re.I),
}
# how far one remark moves a style knob, and the limits it never crosses
STEP = {"meme_gate": 0.3, "sfx_per_min": 0.9, "pace": 0.93}
LIMIT = {"meme_gate": (-2.0, 2.0), "sfx_per_min": (0.5, 1.5), "pace": (0.6, 1.4)}


def _secs(m):
    a, b, c = (int(x) if x else None for x in m.groups())
    return a * 3600 + b * 60 + c if c is not None else a * 60 + b


def _fmt(t):
    return f"{int(t // 60)}:{int(t % 60):02d}"


def _tune(d, key, mul=None, add=None):
    t = d.setdefault("tune", {})
    lo, hi = LIMIT[key]
    v = t.get(key, 0.0 if add is not None else 1.0)
    t[key] = round(min(hi, max(lo, v + add if add is not None else v * mul)), 3)


def learn_feedback(text, timeline):
    """Turns the written feedback into what the program uses on the next cut. Returns what it learned (Czech)."""
    tl = timeline or {}
    got = []
    with _lock:
        d = load()
        for line in re.split(r"[\n;]+", text or ""):
            k = {n for n, rx in _KW.items() if rx.search(line)}
            m = _T.search(line)
            t = _secs(m) if m else None
            when = f" v {_fmt(t)}" if t is not None else ""
            if "meme" in k and "more" in k and "late" not in k:
                _tune(d, "meme_gate", add=-STEP["meme_gate"])
                got.append(f"víc memů{when}")
            elif "meme" in k and t is not None:
                ov = min((o for o in tl.get("overlays", []) if o.get("kind") in ("meme", "vmeme")
                          and o["t0"] - 3 <= t <= o["t1"] + 3), key=lambda o: abs(o["t0"] - t), default=None)
                if not ov:
                    got.append(f"v {_fmt(t)} jsem mem nenašel")
                elif k & {"late", "early"}:            # right meme, wrong timing: the default shift moves
                    _avg(d, "meme_shift", -0.5 if "late" in k else 0.5)
                    d["meme_shift"][0] = max(d["meme_shift"][0], 3)
                    got.append(f"mem{when} {'dřív' if 'late' in k else 'později'}")
                else:
                    bad = d.setdefault("meme_bad", {})
                    bad[ov["title"]] = bad.get(ov["title"], 0) + 1
                    _tune(d, "meme_gate", add=STEP["meme_gate"])
                    got.append(f"mem „{ov['title']}“ špatně → přísnější výběr memů")
            elif "sfx" in k and t is not None:
                s = min((x for x in tl.get("sfx", []) if x.get("name") and abs(x["t"] - t) <= 3),
                        key=lambda x: abs(x["t"] - t), default=None)
                if not s:
                    got.append(f"v {_fmt(t)} jsem zvuk nenašel")
                else:
                    bad = d.setdefault("sfx_bad", {})
                    bad[s["name"]] = BAD_AFTER                  # named by the user: out right away
                    _tune(d, "sfx_per_min", mul=STEP["sfx_per_min"])
                    got.append(f"zvuk „{s['name'][:40]}“ už nepoužít, méně zvuků")
            elif "music" in k and t is not None:
                s = next((x for x in tl.get("music", []) if x["start"] <= t <= x["end"]), None)
                if s:
                    bad = d.setdefault("music_bad", {})
                    bad[s["name"]] = BAD_AFTER
                    got.append(f"hudbu „{s['name'][:40]}“ už nepoužít")
                else:
                    got.append(f"v {_fmt(t)} jsem hudbu nenašel")
            elif "slow" in k:
                _tune(d, "pace", mul=STEP["pace"])
                got.append("rychlejší tempo")
            elif "fast" in k:
                _tune(d, "pace", mul=1 / STEP["pace"])
                got.append("pomalejší tempo")
        _save(d)
    return got


def tuned(style):
    """The style with what the feedback taught (memes stricter / looser, fewer sounds, faster cuts)."""
    t = active().get("tune")
    if not t:
        return style
    s = dict(style)
    s["meme_gate"] = s.get("meme_gate", 6.7) + t.get("meme_gate", 0.0)
    s["sfx_per_min"] = s["sfx_per_min"] * t.get("sfx_per_min", 1.0)
    s["pause"] = s["pause"] * t.get("pace", 1.0)
    s["max_shot"] = s["max_shot"] * t.get("pace", 1.0)
    return s


def bad(d, what):
    return {k for k, n in d.get(what, {}).items() if n >= BAD_AFTER}


if __name__ == "__main__":                       # self-check on a temporary file
    import os
    import tempfile
    os.environ["NEONCUT_UCENI"] = "kandidat"     # the self-check tests the learning itself, not the approval
    from pathlib import Path
    FILE = Path(tempfile.mkdtemp()) / "u.json"
    import neoncut.learn as _same                # run as -m: the package's copy must use the temporary file too
    _same.FILE = FILE
    m = {"kind": "meme", "title": "Bike Fall", "t0": 10.0, "t1": 11.6}
    record({"op": "del", "track": "overlays"}, m, None)
    assert bad(load(), "meme_bad") == set()
    record({"op": "del", "track": "overlays"}, m, None)
    assert bad(load(), "meme_bad") == {"Bike Fall"}
    record({"op": "trim", "track": "overlays"}, m, dict(m, t1=12.4))
    record({"op": "move", "track": "overlays"}, m, dict(m, t0=10.5, t1=12.1))
    v = {"kind": "vmeme", "title": "What", "path": "w.mp4", "off": 0.0, "dur": 3.1, "t0": 5.0, "t1": 8.1}
    record({"op": "trim", "track": "overlays"}, v, dict(v, off=2.0, dur=2.0))
    record({"op": "del", "track": "overlays"}, dict(m, user=True), None)        # own insert: ignored
    d = load()
    assert d["meme_len"][1] == 2.4 and d["meme_shift"][1] == 0.5 and d["vmeme_cut"]["w.mp4"] == [2.0, 2.0]
    assert d["meme_bad"]["Bike Fall"] == 2
    tl = {"overlays": [{"kind": "meme", "title": "Bruh", "t0": 650.0, "t1": 652.0}],
          "sfx": [{"t": 1850.4, "name": "boom.mp3"}], "music": [{"name": "song.mp3", "start": 0, "end": 100}]}
    got = learn_feedback("10:50 tenhle mem nesedí\n30:50 náhodný zvuk; 0:40 hudba nesedí\ntempo pomalé\n5:00 mem", tl)
    assert len(got) == 5 and "nenašel" in got[4], got
    d = load()
    assert d["meme_bad"]["Bruh"] == 1 and "boom.mp3" in bad(d, "sfx_bad") and "song.mp3" in bad(d, "music_bad")
    st = tuned({"meme_gate": 5.5, "sfx_per_min": 6, "pause": 0.28, "max_shot": 6.0})
    assert st["meme_gate"] == 5.8 and st["sfx_per_min"] == 5.4 and st["max_shot"] < 6.0
    learn_feedback("10:50 mem pozdě", tl)
    assert load()["meme_shift"][1] < 0.5
    print("learn ok")
