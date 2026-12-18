"""Protection of the creative brain: what the program learns never changes the active cut by itself.

  candidate – what was learned so far: Střižna edits and written feedback (learn.py → data/cache/uceni.json) and the
              lessons from the development part of the zlatá sada (poznatky(), by layer)
  test      – the regression tests run WITH the candidate (env NEONCUT_UCENI=kandidat), and the difference to the active
  approval  – only the user, only after a passed test of exactly this candidate: it becomes a new numbered version
  active    – data/uceni/aktivni.json: the only thing the cut reads (learn.active()); every version is kept, any can return

Layers (the user, 18. 12.: general editing know-how is not the same as my taste):
  obecne     – principles: a lesson the user marked 'obecné' and that holds on 3+ moments (2/3 agree)
  styl       – the user's / the creator's style: lessons marked 'můj styl', per channel style
  publikum   – audience preferences: empty until there is real data (a YouTube Studio export), views are not quality
  rozhodnuti – feedback on single decisions: the Střižna / ✓✗ learning of learn.py

    python -m neoncut.verze_uceni            → state
    python -m neoncut.verze_uceni otestuj    → test the candidate (regression tests with it)
    python -m neoncut.verze_uceni schval     → make the tested candidate the active version
    python -m neoncut.verze_uceni vrat 3     → the active becomes version 3 again (as a new version)"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from .config import APP_DIR, DATA_DIR

DIR = Path(os.environ.get("NEONCUT_UCENI_DIR") or DATA_DIR / "uceni")   # env: a test copy
TEST_VALID_H = 24


def _w(f, d):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def _r(f):
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _log(ev):
    DIR.mkdir(parents=True, exist_ok=True)
    with open(DIR / "denik.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(ev, cas=time.time()), ensure_ascii=False) + "\n")


def otisk(d):
    return hashlib.sha1(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def poznatky():
    """Lessons from the DEVELOPMENT labels of the zlatá sada (zlata.pro_uceni(): never test labels), by layer:
    {skupina: {zásah: {best, ok, slabsi, bad, n}}}. Not used by the producer yet – it is collected and versioned."""
    from . import zlata
    ms = zlata.momenty()
    lay = {"obecne": {}, "styl": {}, "publikum": {}, "pozorovani": {}}
    for s in zlata.pro_uceni():
        k, m = s["kroky"], ms[s["moment"]]
        grp = k.get("skupina_oprava") or m["skupina"]
        scope = {"obecné": "obecne", "můj styl": "styl"}.get(k.get("rozsah"), "pozorovani")
        tgt = lay[scope]
        if scope == "styl":
            tgt = tgt.setdefault((zlata._load(m["projekt"]) or {}).get("options", {}).get("channel") or "bez stylu", {})
        for a, v in ((k.get("zasah") or {}).get("volby") or {}).items():
            c = tgt.setdefault(grp, {}).setdefault(a, {"best": 0, "ok": 0, "slabsi": 0, "bad": 0, "n": 0})
            c[v] += 1
            c["n"] += 1
    for grp, acts in list(lay["obecne"].items()):         # a principle needs 3+ moments and a 2/3 agreement
        for a, c in list(acts.items()):
            agree = max(c["best"] + c["ok"], c["bad"])
            if c["n"] < 3 or agree < 2 / 3 * c["n"]:
                lay["pozorovani"].setdefault(grp, {})[a] = acts.pop(a)
        if not acts:
            del lay["obecne"][grp]
    return lay


def kandidat():
    from . import learn
    return {"uceni": learn.load(), "vrstvy": poznatky()}


def _init():
    """The first time: today's learning becomes version 1 as it is (nothing in the cut changes by switching on)."""
    from . import learn
    v = {"verze": 1, "uceni": learn.load(), "vrstvy": {"obecne": {}, "styl": {}, "publikum": {}, "pozorovani": {}},
         "meta": {"cas": time.time(), "popis": "převzato z dosavadního učení (beze změny)", "testy": None}}
    _w(DIR / "verze" / "v001.json", v)
    _w(DIR / "aktivni.json", v)
    _log({"udalost": "zalozeno", "verze": 1})
    return v


def aktivni():
    """What the cut uses. NEONCUT_UCENI=kandidat (only the test run sets it) gives the candidate instead."""
    if os.environ.get("NEONCUT_UCENI") == "kandidat":
        return dict(kandidat(), verze="kandidát")
    return _r(DIR / "aktivni.json") or _init()


def rozdil(a, b, path=""):
    """[(path, before, after)] – what would change."""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            out += rozdil(a.get(k), b.get(k), f"{path}/{k}")
    elif a != b:
        out.append((path, a, b))
    return out


def _cand_core(c):
    return {"uceni": c["uceni"], "vrstvy": c["vrstvy"]}


def otestuj(log=print):
    """Regression tests with the candidate in place of the active learning; the result is tied to the candidate's hash."""
    c = _cand_core(kandidat())
    a = aktivni()
    diff = rozdil(_cand_core(a), c)
    env = dict(os.environ, NEONCUT_UCENI="kandidat", PYTHONIOENCODING="utf-8")
    log("Pouštím regresní testy s kandidátem (1–3 min)…")
    r = subprocess.run([sys.executable, str(APP_DIR / "analyza" / "regrese.py")], cwd=str(APP_DIR), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=0x08000000)
    m = re.search(r"(\d+)/(\d+) v pořádku", r.stdout)
    ok = bool(m) and m.group(1) == m.group(2) and r.returncode == 0
    fails = [x[5:] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
    t = {"cas": time.time(), "otisk": otisk(c), "z_verze": a["verze"], "regrese": m.group(0) if m else "nespuštěno",
         "prosly": ok, "selhaly": fails, "chyba": "" if m else r.stderr[-800:], "zmen": len(diff),
         "rozdil": [[p, x, y] for p, x, y in diff[:200]],
         "zlata": "kreativní mozek zatím poznatky zlaté sady nepoužívá – na výsledky zlaté sady nemají vliv"}
    _w(DIR / "test.json", t)
    _log({"udalost": "test", "prosly": ok, "otisk": t["otisk"], "zmen": len(diff)})
    return t


def schval(popis=""):
    """The tested candidate becomes the next active version. Refused without a passed, fresh test of THIS candidate."""
    t = _r(DIR / "test.json")
    c = _cand_core(kandidat())
    if not t:
        raise RuntimeError("Kandidát ještě nebyl otestovaný.")
    if not t["prosly"]:
        raise RuntimeError(f"Test kandidáta neprošel ({t['regrese']}) – schválit nejde.")
    if t["otisk"] != otisk(c):
        raise RuntimeError("Kandidát se od testu změnil (přibylo učení) – otestuj ho znovu.")
    if time.time() - t["cas"] > TEST_VALID_H * 3600:
        raise RuntimeError("Test je starší než 24 h – otestuj znovu.")
    a = aktivni()
    n = max(int(f.stem[1:]) for f in (DIR / "verze").glob("v*.json")) + 1
    v = {"verze": n, **c, "meta": {"cas": time.time(), "popis": popis or "schváleno uživatelem", "z_verze": a["verze"],
                                    "testy": {k: t[k] for k in ("regrese", "prosly", "zmen", "otisk")}}}
    _w(DIR / "verze" / f"v{n:03d}.json", v)
    _w(DIR / "aktivni.json", v)
    _log({"udalost": "schvaleno", "verze": n, "z_verze": a["verze"]})
    return v


def vrat(n):
    """Back to version n: written as a new version (history never changes)."""
    old = _r(DIR / "verze" / f"v{int(n):03d}.json")
    if not old:
        raise RuntimeError(f"Verze {n} neexistuje.")
    a = aktivni()
    m = max(int(f.stem[1:]) for f in (DIR / "verze").glob("v*.json")) + 1
    v = {"verze": m, "uceni": old["uceni"], "vrstvy": old["vrstvy"],
         "meta": {"cas": time.time(), "popis": f"návrat na verzi {n}", "z_verze": a["verze"], "testy": None}}
    _w(DIR / "verze" / f"v{m:03d}.json", v)
    _w(DIR / "aktivni.json", v)
    _log({"udalost": "navrat", "verze": m, "na": int(n)})
    return v


def stav():
    a = aktivni()
    c = _cand_core(kandidat())
    t = _r(DIR / "test.json")
    diff = rozdil(_cand_core(a), c)
    return {"aktivni_verze": a["verze"], "aktivni_od": (a.get("meta") or {}).get("cas"),
            "cekajicich_zmen": len(diff), "zmeny": [[p, x, y] for p, x, y in diff[:50]],
            "test": t and {k: t[k] for k in ("cas", "prosly", "regrese", "selhaly", "zmen")},
            "test_plati": bool(t and t["prosly"] and t["otisk"] == otisk(c) and time.time() - t["cas"] < TEST_VALID_H * 3600),
            "verze": sorted(int(f.stem[1:]) for f in (DIR / "verze").glob("v*.json"))}


if __name__ == "__main__":
    cmd = sys.argv[1:] or ["stav"]
    if cmd[0] == "otestuj":
        print(json.dumps({k: v for k, v in otestuj().items() if k != "rozdil"}, ensure_ascii=False, indent=1))
    elif cmd[0] == "schval":
        print("Aktivní verze:", schval(" ".join(cmd[1:]))["verze"])
    elif cmd[0] == "vrat":
        print("Aktivní verze:", vrat(cmd[1])["verze"])
    else:
        print(json.dumps(stav(), ensure_ascii=False, indent=1))
