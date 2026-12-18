"""Zlatá sada: moments of real recordings rated by a human, to TEST the creative brain (and, the development part only,
to teach it). Design: HUMAN_INSTINCT_AUDIT.md + the approved proposal of 18. 12. 2026.

Layout (analyza/zlata_sada/):
  momenty.jsonl   – what is rated; written once, never changed (id = project + take + time)
  stitky.jsonl    – the user's ratings, append only; a fix is a new line with a higher rev
  vysledky_d.jsonl– layer D: how a moment came out in one version's render (rated again for every version)
  sady/<id>/manifest.json – a frozen set: its moment ids + a hash; never changes after freezing
  klipy/<id>.mp4  – 60 s around the moment (40 s before, 20 s after), 720p; wider context plays from the source
  behy/           – evaluation runs (analyza/zlata_eval.py)

Test vs learning: a recording is cut into 10-minute blocks; a whole block is TEST or DEVELOPMENT (neighbouring moments
share context, so splitting inside a block would leak the answer). Test labels are handed out only to the evaluation
and to the rating page (stitky(..., kdo=...)); learning gets only development labels (pro_uceni())."""
import hashlib
import json
import os
import random
import re
import subprocess
import threading
import time
from pathlib import Path

from .config import APP_DIR, PROJECTS_DIR

ROOT = Path(os.environ.get("NEONCUT_ZLATA_ROOT") or APP_DIR / "analyza" / "zlata_sada")   # env: a test copy, never the real ratings
SCHEMA = 1
BLOCK = 600.0                      # s: the split unit
TEST_SHARE = 0.7
CLIP_BEFORE, CLIP_AFTER = 40.0, 20.0
TARGET = 170
PROJECTS = ["20261216-015852", "20261216-143453", "20261212-174849"]   # Fortnite CZ, SMii7Y EN, the client's SK
_lock = threading.Lock()

# ---------------------------------------------------------------- vocabulary (the page reads it from /api/zlata/schema)
DEJE = ["smrt", "fail", "výhra", "kill", "souboj", "nález", "útěk", "lekačka", "kecání", "plán", "čekání / logistika",
        "menu / lobby", "soukromé", "technické", "jiné"]
EMOCE = ["radost", "nadšení", "smutek", "zklamání", "vztek", "frustrace", "překvapení", "šok", "strach", "nejistota",
         "nervozita", "zmatek", "nuda", "trapnost", "ironie", "sarkasmus", "sebeironie", "sarkastické rozhořčení",
         "znechucení", "úleva", "zvědavost", "očekávání", "zklidnění", "napětí", "žádná výrazná"]
VYKLAD = ["upřímně", "sarkasmus", "ironie", "sebeironie", "černý humor", "nadsázka", "nechtěně vtipné", "dvojznačné",
          "vážně míněné", "nejasné"]
DIVAK = ["pobavení", "napětí", "překvapení", "soucit", "škodolibost", "úleva", "zvědavost", "nadšení", "nuda",
         "zmatení", "trapnost za někoho", "nic zvláštního"]
ROLE = ["hook", "úvod / kontext", "setup", "pointa", "reakce", "payoff", "zlom", "vrchol", "závěr", "výplň"]
ZASAH = ["nic", "nechat doznít", "zkrátit", "vystřihnout", "jemný zoom", "silný zoom", "otřes", "meme", "SFX",
         "gag (WASTED…)", "stop hudby", "změna hudby", "zpomalit", "zrychlit", "titulek", "vizitka", "přechod"]
ZASAH_STAV = {"best": 1.0, "ok": 1.0, "slabsi": 0.25, "bad": -1.0}     # ★ nejlepší · ✓ alternativa · ~ slabší · ✗ chyba
PROC = ["zdůraznit pointu", "reakce stačí sama", "srozumitelnost", "tempo", "napětí", "autenticita", "překvapení",
        "doznění emoce", "efekt by byl násilný", "zbytečné / nuda", "kontext pro diváka"]
NIC = ["nutné", "lepší", "jedno", "chyba"]
ROZSAH = ["obecné", "můj styl", "nevím"]       # would every good editor do it, or is it my taste?
PRIROZENOST = ["velmi přirozené", "přirozené", "lehce umělé", "výrazně umělé", "úplně mimo situaci"]
KVALITA = ["funguje", "ok", "nefunguje"]
CHYBY_D = ["uříznutá pointa", "reakce nedoznila", "střih uprostřed slova", "efekt přes řeč", "chybí kontext",
           "příliš dlouhé", "efekt mimo čas"]
JISTOTA = ["jisté", "nejisté"]
SKUPINY = {      # group: share of the set (the approved quotas)
    "nic se neděje": 0.20, "nejlepší je nic": 0.15, "sarkasmus a ironie": 0.12, "kontextový humor": 0.10,
    "nechtěně vtipné": 0.10, "víc mluvících": 0.08, "silné emoce": 0.10, "smutné / zklamání": 0.05,
    "rozpor obrazu a hlasu": 0.05, "pauzy a ticho": 0.05}
STEPS = ["deje", "emoce", "vyklad", "divak", "potencial", "zasah", "proc", "nic"]


def schema():
    return {k: v for k, v in globals().items() if k in ("DEJE", "EMOCE", "VYKLAD", "DIVAK", "ROLE", "ZASAH", "PROC",
            "NIC", "ROZSAH", "PRIROZENOST", "KVALITA", "CHYBY_D", "JISTOTA", "STEPS")} | {
        "SKUPINY": list(SKUPINY), "ZASAH_STAV": list(ZASAH_STAV), "SCHEMA": SCHEMA}


# ---------------------------------------------------------------- storage (append only)
def _read(name):
    f = ROOT / name
    if not f.exists():
        return []
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]


def _append(name, rows):
    ROOT.mkdir(parents=True, exist_ok=True)
    with _lock, open(ROOT / name, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def momenty():
    return {m["id"]: m for m in _read("momenty.jsonl")}


def _h(*xs):
    return hashlib.sha1("|".join(str(x) for x in xs).encode()).hexdigest()


def blok(projekt, take, t):
    return f"{projekt}/{take}/{int(t // BLOCK)}"


def rozdeleni(b):
    """'test' or 'vyvoj' for a block – fixed forever by the block's name (no seed to change, no file to lose)."""
    return "test" if int(_h("zlata-v1", b)[:8], 16) / 0xFFFFFFFF < TEST_SHARE else "vyvoj"


def pridej_moment(projekt, take, t, skupina, zdroj, extra=None):
    """A new moment (or the existing one at the same place). Its split comes from its block."""
    mid = f"{projekt}-{take}-{int(round(t * 10)):06d}"
    ms = momenty()
    if mid in ms:
        return ms[mid]
    b = blok(projekt, take, t)
    m = {"id": mid, "projekt": projekt, "take": take, "t": round(t, 2), "blok": b, "cast": rozdeleni(b),
         "skupina": skupina, "zdroj": zdroj, "vytvoreno": time.time(), **(extra or {})}
    _append("momenty.jsonl", [m])
    return m


# ---------------------------------------------------------------- frozen sets
def _sada_dir(sid):
    return ROOT / "sady" / sid


def manifest(sid):
    f = _sada_dir(sid) / "manifest.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def sady():
    d = ROOT / "sady"
    return sorted(p.name for p in d.iterdir() if (p / "manifest.json").exists()) if d.exists() else []


def otisk(ids):
    ms = momenty()
    return _h(*[json.dumps(ms[i], sort_keys=True, ensure_ascii=False) for i in sorted(ids)])


def zmraz(sid, ids, popis=""):
    """Freeze a test set: its moments never change. Refuses an existing id and moments already in another test set."""
    if manifest(sid):
        raise ValueError(f"sada {sid} už existuje a je zmrazená")
    ms = momenty()
    jinde = {i for s in sady() for i in (manifest(s) or {}).get("momenty", [])}
    bad = [i for i in ids if i not in ms or ms[i]["cast"] != "test" or i in jinde]
    if bad:
        raise ValueError(f"tyto momenty do testovací sady nesmí: {bad[:5]}")
    m = {"id": sid, "vytvoreno": time.time(), "popis": popis, "schema": SCHEMA, "momenty": sorted(ids),
         "otisk": otisk(ids)}
    _sada_dir(sid).mkdir(parents=True, exist_ok=True)
    (_sada_dir(sid) / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    return m


def over_sadu(sid):
    """The frozen set still has exactly the moments it was frozen with (the reproducibility check)."""
    m = manifest(sid)
    return bool(m) and otisk(m["momenty"]) == m["otisk"]


# ---------------------------------------------------------------- labels + the test lock
_SMI = {"zlata_eval", "server", "zlata", "test_zlata", "regrese"}     # modules that may see test labels


def _modul(depth):
    import inspect
    f = inspect.stack()[depth]
    return Path(f.filename).stem


def stitky(vse=False, kdo=None):
    """The newest revision of each (moment, rater, repeat) label. Test labels only for _SMI modules (kdo is checked
    against the real caller, so a learning module cannot pass someone else's name)."""
    caller = _modul(2)
    smi_test = caller in _SMI
    ms = momenty()
    last = {}
    for s in _read("stitky.jsonl"):
        k = (s["moment"], s.get("hodnotitel", "honza"), bool(s.get("opakovani")), bool(s.get("po_odhaleni")))
        if k not in last or s["rev"] >= last[k]["rev"]:
            last[k] = s
    out = [s for s in last.values() if s["moment"] in ms]
    if not smi_test:
        if vse:
            raise PermissionError(f"modul {caller} nesmí číst testovací štítky")
        out = [s for s in out if ms[s["moment"]]["cast"] == "vyvoj"]
    return out


def pro_uceni():
    """Development labels only – the one door for learning. Never test labels, never post-reveal ones."""
    ms = momenty()
    out = [s for s in stitky() if ms[s["moment"]]["cast"] == "vyvoj" and not s.get("po_odhaleni")]
    assert all(ms[s["moment"]]["cast"] == "vyvoj" for s in out)
    return out


def uloz_stitek(moment, kroky, hodnotitel="honza", opakovani=False, po_odhaleni=False):
    if moment not in momenty():
        raise ValueError("neznámý moment")
    chyba = zkontroluj(kroky, po_odhaleni)
    if chyba:
        raise ValueError(chyba)
    revs = [s["rev"] for s in _read("stitky.jsonl") if s["moment"] == moment and s.get("hodnotitel", "honza") == hodnotitel
            and bool(s.get("opakovani")) == opakovani and bool(s.get("po_odhaleni")) == po_odhaleni]
    s = {"moment": moment, "rev": max(revs, default=-1) + 1, "hodnotitel": hodnotitel, "cas": time.time(),
         "schema": SCHEMA, "opakovani": opakovani, "po_odhaleni": po_odhaleni, "kroky": kroky}
    _append("stitky.jsonl", [s])
    return s


def zkontroluj(k, po_odhaleni=False):
    """None, or what is wrong with a label (trust boundary: it comes from the page)."""
    if not isinstance(k, dict):
        return "štítek musí být objekt"
    if po_odhaleni:
        z = k.get("zasah", {}).get("volby", {})
        return None if z and all(a in ZASAH and v in ZASAH_STAV for a, v in z.items()) else "chybí hodnocení zásahu"
    def sub(step, key, allowed):
        v = (k.get(step) or {}).get(key)
        vals = v.keys() if isinstance(v, dict) else v if isinstance(v, list) else [v] if v is not None else []
        return [x for x in vals if x not in allowed]
    for step, key, allowed in [("deje", "volby", DEJE), ("emoce", "volby", EMOCE), ("vyklad", "vyklady", VYKLAD),
                               ("divak", "volby", DIVAK), ("zasah", "volby", ZASAH), ("proc", "volby", PROC)]:
        if sub(step, key, allowed):
            return f"{step}: neznámá hodnota {sub(step, key, allowed)[:3]}"
    if not (k.get("deje") or {}).get("volby") and not (k.get("deje") or {}).get("jine"):
        return "1. Co se děje: vyber aspoň jednu možnost"
    z = (k.get("zasah") or {}).get("volby") or {}
    if not any(v == "best" for v in z.values()):
        return "6. Zásah: označ nejlepší zásah (může to být „nic“)"
    if any(v not in ZASAH_STAV for v in z.values()):
        return "6. Zásah: neznámý stav"
    if (k.get("nic") or {}).get("hodnota") not in NIC:
        return "8. Kdy nic: vyber jednu možnost"
    if k.get("rozsah") not in ROZSAH:
        return "rozsah: obecné / můj styl / nevím"
    for step in STEPS:
        j = (k.get(step) or {}).get("jistota")
        if j is not None and j not in JISTOTA:
            return f"{step}: jistota je jisté / nejisté"
    if k.get("skupina_oprava") and k["skupina_oprava"] not in SKUPINY:
        return "skupina: neznámá hodnota"
    if (k.get("potencial") or {}).get("role") not in (None, *ROLE):
        return "5. Potenciál: neznámá role"
    p = (k.get("potencial") or {}).get("hodnota")
    if p not in (0, 1, 2, 3):
        return "5. Potenciál: 0–3"
    return None


def uloz_d(moment, verze, kvalita, prirozenost, divak, chyby, varianta="", hodnotitel="honza"):
    if kvalita not in KVALITA or prirozenost not in PRIROZENOST or any(x not in DIVAK for x in divak) \
            or any(x not in CHYBY_D for x in chyby):
        raise ValueError("vrstva D: neznámá hodnota")
    r = {"moment": moment, "verze": verze, "varianta": varianta, "kvalita": kvalita, "prirozenost": prirozenost,
         "divak": list(divak), "chyby": list(chyby), "hodnotitel": hodnotitel, "cas": time.time()}
    _append("vysledky_d.jsonl", [r])
    return r


def vysledky_d():
    return _read("vysledky_d.jsonl")


# ---------------------------------------------------------------- selection with quotas
SARK = re.compile(r"(no to se (nám|mi)? ?(fakt |opravdu |teda )?povedl|to je (fakt )?(super|paráda|skvěl)|"
                  r"výborně|bezva|paráda|skvělý|super(r)?\b|díky moc|jasně no|to se podařilo|tak to sedí|"
                  r"great|nice one|perfect|of course|love that|good job|well done|amazing|wonderful|"
                  r"to je (ale )?krása|výborne|skvelé|super že)", re.I)
SAD = re.compile(r"škoda|smutn|zklam|sakra|to snad ne|ach jo|ah jo|no nic|nee+\b|damn|sad|oh no|nooo|ľutuj|škoda", re.I)
NEG_EV = {"death", "fail", "dead", "noob", "rage", "disaster", "badluck"}


def _load(pid):
    f = PROJECTS_DIR / pid / "project.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def kandidati(pid, st):
    """{group: [(take, t, why)]} – where the program thinks a moment of that group may be. Only a hint: the user
    corrects the group on the page, and random moments + the user's own finds keep the program's blind spots in."""
    U = sorted(st.get("units", []), key=lambda u: (u["take"], u["s"]))
    S = st.get("stories", [])
    g = {k: [] for k in SKUPINY}
    ev = lambda u: set(u.get("events") or [])
    for i, u in enumerate(U):
        t, tk, txt = u["s"], u["take"], u.get("text", "")
        near = [x for x in U[max(0, i - 6):i + 1] if x["take"] == tk and t - x["e"] < 30]
        neg = any(ev(x) & NEG_EV for x in near)
        if SARK.search(txt) and neg:
            g["sarkasmus a ironie"].append((tk, t, "kladná slova po neúspěchu"))
        elif SARK.search(txt):
            g["sarkasmus a ironie"].append((tk, t, "kladná slova (možná ironie)"))
        if SAD.search(txt):
            g["smutné / zklamání"].append((tk, t, "slova zklamání"))
        if ev(u) & {"fail", "noob", "badluck"} or u.get("gag") in ("fail", "trapnost", "hloupost", "absurdita"):
            g["nechtěně vtipné"].append((tk, t, f"událost {sorted(ev(u))} / gag {u.get('gag')}"))
        if (u.get("exc") or 0) > 1.0 or ev(u) & {"rage", "scared", "surprise", "win"}:
            g["silné emoce"].append((tk, t, f"vzrušení {u.get('exc')} / {sorted(ev(u))}"))
            g["nejlepší je nic"].append((tk, t, "silná reakce – stačí sama?"))
        if neg and (u.get("exc") or 0) < 0.3 and ev(u) & {"death", "dead"}:
            g["rozpor obrazu a hlasu"].append((tk, t, "smrt, ale klidný hlas"))
        if (u.get("hits") or 0) >= 2 and (u.get("exc") or 0) < 0:
            g["rozpor obrazu a hlasu"].append((tk, t, "ve hře akce, hlas klidný"))
        if re.search(r"\bhaha|\bchacha|lol\b|směju", txt) and neg:
            g["rozpor obrazu a hlasu"].append((tk, t, "smích po neúspěchu"))
        nxt = U[i + 1] if i + 1 < len(U) and U[i + 1]["take"] == tk else None
        if nxt and nxt["s"] - u["e"] > 4.0:                  # silence between two sentences
            g["pauzy a ticho"].append((tk, u["e"] + 1.0, f"ticho {nxt['s'] - u['e']:.0f} s po větě"))
        ws = u.get("words") or []
        if len(ws) >= 8 and len(ws) / max(0.5, u["e"] - u["s"]) > 3.2 and txt.count("?") >= 1:
            g["víc mluvících"].append((tk, t, "rychlá výměna s otázkou (hrubý odhad)"))
    for s in S:
        c = s.get("critic") or {}
        if (c.get("needs_lo") or -9) > 0.5 or c.get("payoff_of") or c.get("needs"):
            g["kontextový humor"].append((s["take"], s["s"], "navazuje na scénu před / splnění slibu"))
        if s.get("score", 1) < 0.25 and not s.get("selected"):
            g["nic se neděje"].append((s["take"], (s["s"] + s["e"]) / 2, f"slabá scéna {s.get('score')}"))
    words = {}                                           # callbacks: a rare word said again 5+ min later
    for u in U:
        for w in set(re.findall(r"\w{6,}", u.get("text", "").lower())):
            words.setdefault(w, []).append((u["take"], u["s"]))
    for w, occ in words.items():
        if 2 <= len(occ) <= 4 and occ[-1][1] - occ[0][1] > 300:
            g["kontextový humor"].append((occ[-1][0], occ[-1][1], f"„{w}“ znovu po {int((occ[-1][1] - occ[0][1]) / 60)} min"))
    return g


def vyber(projekty=PROJECTS, cil=TARGET, seed=18122026, log=print):
    """Pick the moments by the quotas: ~85 % from the program's hints spread over the projects, ~15 % random.
    Moments closer than 45 s to an already picked one are skipped (one situation, one moment)."""
    rnd = random.Random(seed)
    data = {pid: _load(pid) for pid in projekty}
    data = {k: v for k, v in data.items() if v and v.get("takes")}
    picked = list(momenty().values())
    def free(pid, tk, t):
        return all(not (m["projekt"] == pid and m["take"] == tk and abs(m["t"] - t) < 45) for m in picked)
    def dur(pid, tk):
        return next(t["duration"] for t in data[pid]["takes"] if t["id"] == tk)
    new = []
    hints = {pid: kandidati(pid, st) for pid, st in data.items()}
    n_rand = round(cil * 0.15)
    for grp, share in SKUPINY.items():
        want = round((cil - n_rand) * share)
        pools = [[(pid, *c) for c in hints[pid][grp]] for pid in data]
        for p in pools:
            rnd.shuffle(p)
        got = 0
        while got < want and any(pools):
            for p in pools:                               # round robin over the recordings
                while p and got < want:
                    pid, tk, t, why = p.pop()
                    t = min(max(t, CLIP_BEFORE), dur(pid, tk) - CLIP_AFTER)
                    if free(pid, tk, t):
                        m = pridej_moment(pid, tk, t, grp, "program", {"proc_vybran": why})
                        picked.append(m); new.append(m); got += 1
                        break
        if got < want:
            log(f"Skupina „{grp}“: našel jsem jen {got} z {want} kandidátů – doplní náhodné a tvoje nálezy (M).")
    tries = 0
    while sum(1 for m in new if m["zdroj"] == "náhodně") < n_rand and tries < 5000:
        tries += 1
        pid = rnd.choice(list(data))
        tk = rnd.choice(data[pid]["takes"])
        t = rnd.uniform(CLIP_BEFORE, tk["duration"] - CLIP_AFTER)
        if free(pid, tk["id"], t):
            m = pridej_moment(pid, tk["id"], t, "nic se neděje", "náhodně", {"proc_vybran": "náhodný moment"})
            picked.append(m); new.append(m)
    return new


# ---------------------------------------------------------------- what the rating page shows
def _take(st, tk):
    return next((t for t in st.get("takes", []) if t["id"] == tk), None)


def prepis(st, take, a, b):
    """[(t, text)] sentences (units) of a take between a and b."""
    return [(round(u["s"], 1), u.get("text", "")) for u in sorted(st.get("units", []), key=lambda u: u["s"])
            if u["take"] == take and a <= u["s"] < b]


def scena(st, m):
    """The story the moment is in (setup … reaction), so the page can show where the situation starts."""
    return next((s for s in st.get("stories", []) if s["take"] == m["take"] and s["s"] - 1 <= m["t"] <= s["e"] + 1), None)


def detail(m):
    st = _load(m["projekt"]) or {}
    tk = _take(st, m["take"]) or {}
    sc = scena(st, m)
    a0 = max(0.0, m["t"] - CLIP_BEFORE)
    return {**m, "nazev": st.get("name", m["projekt"]), "delka_zdroje": tk.get("duration"),
            "klip": f"/zlata/klip/{m['id']}.mp4" if klip_soubor(m).exists() else None, "klip_od": a0,
            "zdroj_url": f"/zlata/zdroj/{m['id']}" if tk.get("path") and Path(tk["path"]).exists() else None,
            "scena": {"s": sc["s"], "e": sc["e"], "nazev": sc.get("title", "")} if sc else None,
            "prepis_pred": prepis(st, m["take"], m["t"] - 180, m["t"] - CLIP_BEFORE),   # wider context: 3 min of talk
            "prepis": prepis(st, m["take"], a0, m["t"] + CLIP_AFTER)}


def dalsi(sada=None, hodnotitel="honza", vynech=()):
    """The next moment to rate: first a repeat (10 % of labels older than 7 days, shown blind), then the first unrated."""
    ms = momenty()
    ids = (manifest(sada) or {}).get("momenty") if sada else None
    ids = ids if ids is not None else [i for i, m in ms.items() if m["cast"] == "vyvoj" or i in _v_testu()]
    lab = [s for s in stitky(vse=True) if s.get("hodnotitel", "honza") == hodnotitel and not s.get("po_odhaleni")]
    done = {s["moment"] for s in lab if not s.get("opakovani")}
    rep = {s["moment"] for s in lab if s.get("opakovani")}
    old = sorted(s["moment"] for s in lab if not s.get("opakovani") and time.time() - s["cas"] > 7 * 86400 and s["moment"] in ids)
    if len(rep) < 0.1 * len(done):
        for i in old:
            if i not in rep and int(_h("opak", i)[:4], 16) % 10 == 0:      # a fixed 10 %, not chosen by convenience
                return ms[i], True
    for i in sorted(ids, key=lambda i: _h("poradi", i)):                     # mixed order, the same every time
        if i not in done and i not in vynech:
            return ms[i], False
    return None, False


def _v_testu():
    return {i for s in sady() for i in (manifest(s) or {}).get("momenty", [])}


def postup(hodnotitel="honza"):
    ms = momenty()
    lab = [s for s in stitky(vse=True) if s.get("hodnotitel", "honza") == hodnotitel and not s.get("opakovani")
           and not s.get("po_odhaleni")]
    done = {s["moment"] for s in lab}
    sk = {}
    for s in lab:
        g = s["kroky"].get("skupina_oprava") or ms[s["moment"]]["skupina"]
        sk[g] = sk.get(g, 0) + 1
    return {"momentu": len(ms), "ohodnoceno": len(done), "test": sum(m["cast"] == "test" for m in ms.values()),
            "vyvoj": sum(m["cast"] == "vyvoj" for m in ms.values()), "sady": sady(), "skupiny_ohodnocene": sk,
            "kvoty": {g: round(TARGET * p) for g, p in SKUPINY.items()},
            "klipy_hotove": sum(klip_soubor(m).exists() for m in ms.values())}


# ---------------------------------------------------------------- clips
def klip_soubor(m):
    return ROOT / "klipy" / f"{m['id']}.mp4"


def priprav_klipy(log=print):
    """Cut every missing clip (60 s, 720p 30 fps, ~13 s of work each on the i3). Resumable: done clips are skipped,
    a half-written one is written to .part first."""
    from .config import ffmpeg_exe
    ms = [m for m in momenty().values() if not klip_soubor(m).exists()]
    for i, m in enumerate(ms):
        st = _load(m["projekt"]) or {}
        tk = _take(st, m["take"])
        if not tk or not Path(tk["path"]).exists():
            log(f"{m['id']}: zdroj chybí")
            continue
        out = klip_soubor(m)
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_suffix(".part.mp4")
        a = max(0.0, m["t"] - CLIP_BEFORE)
        r = subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-ss", f"{a:.2f}", "-i", tk["path"], "-t",
                            f"{CLIP_BEFORE + CLIP_AFTER:.2f}", "-vf", "fps=30,scale=-2:720", "-c:v", "libx264",
                            "-preset", "veryfast", "-crf", "30", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
                            str(part)], capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
        if r.returncode == 0 and part.exists():
            part.replace(out)
        else:
            part.unlink(missing_ok=True)
            log(f"{m['id']}: klip se nepovedl")
        if i % 10 == 0:
            log(f"Klipy: {i + 1}/{len(ms)}")


# ---------------------------------------------------------------- the program's answer (for the reveal and the evaluation)
EV2DEJE = {"death": "smrt", "dead": "smrt", "fail": "fail", "win": "výhra", "kill": "kill", "fight": "souboj",
           "loot": "nález", "find": "nález", "escape": "útěk", "scared": "lekačka", "noob": "fail", "badluck": "fail",
           "rage": "souboj", "plan": "plán"}
EV2EMO = {"rage": "vztek", "scared": "strach", "surprise": "překvapení", "laugh": "radost", "win": "nadšení",
          "fail": "frustrace", "badluck": "zklamání", "death": "zklamání"}


def _out_time(tl, take, t, fps=30):
    for c in tl.get("clips", []):
        if c.get("take") == take and c["src_in"] <= t <= c["src_out"]:
            return c["start"] / fps + (t - c["src_in"]) / max(0.01, c.get("speed", 1.0))
    return None


def program(m, st=None):
    """What the program did / thinks about the moment, step by step. A step it has no notion of is None ('neumí'),
    so the evaluation can tell 'wrong' from 'not measured'. Source: the project's saved analysis and cut."""
    st = st if st is not None else (_load(m["projekt"]) or {})
    U = [u for u in st.get("units", []) if u["take"] == m["take"] and abs(u["s"] - m["t"]) <= 6]
    evs = {e for u in U for e in (u.get("events") or [])}
    sc = scena(st, m)
    c = (sc or {}).get("critic") or {}
    out = {"deje": sorted({EV2DEJE[e] for e in evs if e in EV2DEJE}) or None,
           "emoce": sorted({EV2EMO[e] for e in evs if e in EV2EMO}) or None,      # heuristic from events, not perception
           "vyklad": None, "divak": None, "proc": None}
    out["kontext_pred"] = (c.get("needs") is not None and c.get("needs") is not False) if "needs" in c else None
    sel = bool(sc and sc.get("selected"))
    sc_score = (sc or {}).get("score")
    out["potencial"] = None if sc_score is None else (3 if sel and sc_score >= 0.6 else 2 if sel else 1 if sc_score >= 0.3 else 0)
    tl = st.get("timeline") or {}
    z = []
    to = _out_time(tl, m["take"], m["t"])
    if to is None:
        z = ["vystřihnout"] if tl else []
    else:
        near = lambda a, b: a - 3 <= to <= b + 3
        if any(o.get("kind") in ("meme", "vmeme", "person") and near(o["t0"], o["t1"]) for o in tl.get("overlays", [])):
            z.append("meme")
        if any(s.get("kind") != "pop" and near(s["t"], s["t"]) for s in tl.get("sfx", [])):
            z.append("SFX")
        if any(near(lk["t0"], lk["t1"]) for lk in tl.get("looks", [])):
            z.append("gag (WASTED…)")
        for cl in tl.get("clips", []):
            a = cl["start"] / 30
            if not near(a, a + cl.get("frames", 0) / 30):
                continue
            mo = cl.get("motion") or {}
            if any(abs(a + p["t"] - to) <= 3 for p in mo.get("punch", [])):
                z.append("silný zoom")
            if any(abs(a + f["t"] - to) <= 3 for f in mo.get("focus", [])):
                z.append("jemný zoom")
            if any(abs(a + s["t"] - to) <= 3 for s in mo.get("shake", [])):
                z.append("otřes")
            if cl.get("speed", 1) < 0.95:
                z.append("zpomalit")
            elif cl.get("speed", 1) > 1.05:
                z.append("zrychlit")
        z = sorted(set(z)) or ["nic"]
    out["zasah"] = z or None
    out["nic"] = None if not z else ("nic" in z)
    return out


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stav"
    if cmd == "vyber":                               # pick the moments and freeze the first test set
        new = vyber()
        print(f"Nových momentů: {len(new)}")
        if "T1" not in sady():
            ids = [m["id"] for m in momenty().values() if m["cast"] == "test"]
            zmraz("T1", ids, "první testovací sada: Fortnite CZ, SMii7Y EN, klient SK (18. 12. 2026)")
            print(f"Zmrazená sada T1: {len(ids)} momentů")
    elif cmd == "klipy":
        priprav_klipy()
    elif cmd == "zmraz":                             # python -m neoncut.zlata zmraz T2 "popis" – unfrozen test moments
        jinde = _v_testu()
        ids = [i for i, m in momenty().items() if m["cast"] == "test" and i not in jinde]
        print(zmraz(sys.argv[2], ids, sys.argv[3] if len(sys.argv) > 3 else ""))
    else:
        print(json.dumps(postup(), ensure_ascii=False, indent=1))
        for s in sady():
            print(s, "v pořádku" if over_sadu(s) else "ZMĚNĚNA – neplatná!")
