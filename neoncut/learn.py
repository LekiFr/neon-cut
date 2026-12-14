"""What the user teaches the program in the Střižna (one file for all projects):
- a meme / sound / song deleted twice is not used again,
- the part of a video meme the user trimmed it to is used next time,
- how long the user keeps meme pictures and how much later / earlier he moves them becomes the default."""
import json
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


def bad(d, what):
    return {k for k, n in d.get(what, {}).items() if n >= BAD_AFTER}


if __name__ == "__main__":                       # self-check on a temporary file
    import tempfile
    from pathlib import Path
    FILE = Path(tempfile.mkdtemp()) / "u.json"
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
    print("learn ok")
