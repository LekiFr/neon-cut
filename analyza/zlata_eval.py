"""Evaluation of the creative brain on the zlatá sada: six separate indicators, never one score.

  1 emoce      – emotions of the people in the video (step 2)
  2 kontext    – what happens + interpretation + needs context (steps 1, 3)
  3 rozhodnuti – the intervention, when nothing (steps 6, 8), split by obecné / můj styl
  4 ucinek     – the viewer: intended (step 4) and achieved in the render (layer D)
  5 prirozenost– layer D, 5 levels
  6 kvalita    – layer D: works / ok / not, technical faults
A step the program has no notion of is 'neměřeno', never zero. Every number has a 95 % bootstrap interval; a version
is better than another only when the paired difference's interval excludes zero.

    python analyza/zlata_eval.py T1            → evaluate the current program on set T1, save the run, print the card
    python analyza/zlata_eval.py T1 --porovnej → also compare with the previous run on T1
    python analyza/zlata_eval.py --prepocitej behy/<file>.json  → recompute an old run from what it stored
Runs store the label revisions and the program's raw answers, so an old result can always be recomputed exactly."""
import hashlib
import json
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neoncut import zlata                                           # noqa: E402

N_BOOT = 1000


def verze():
    """git commit of the program (+ '+zmeny' when the working copy differs)."""
    root = Path(__file__).resolve().parents[1]
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "neoncut", "creative"], cwd=root,
                               capture_output=True, text=True).stdout.strip()
        return h + ("+zmeny" if dirty else "")
    except OSError:
        return "neznámá"


def ci(xs, seed=1):
    """(mean, low, high) with a 95 % bootstrap interval; None for no data."""
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    r = random.Random(seed)
    means = sorted(sum(r.choice(xs) for _ in xs) / len(xs) for _ in range(N_BOOT))
    return [round(sum(xs) / len(xs), 3), round(means[int(0.025 * N_BOOT)], 3), round(means[int(0.975 * N_BOOT)], 3), len(xs)]


def _w(step):
    return 0.5 if (step or {}).get("jistota") == "nejisté" else 1.0


def _keys(v):
    return set(v.keys()) if isinstance(v, dict) else set(v or [])


# ---------------------------------------------------------------- the indicators (pure: labels + answers → card)
def ukazatele(stitky, odpovedi, d_rows=(), po_odhaleni=()):
    """stitky: {moment: kroky}; odpovedi: {moment: program answer}; d_rows: layer D of this version;
    po_odhaleni: {moment: kroky} judged after the reveal (reported apart, never mixed in)."""
    card = {}
    # 1 emotions: micro precision / recall, an uncertain label counts half
    tp = fp = fn = 0.0
    per = []
    for mid, k in stitky.items():
        p = odpovedi.get(mid, {}).get("emoce")
        if p is None:
            continue
        h = _keys((k.get("emoce") or {}).get("volby")) - {"žádná výrazná"}
        w = _w(k.get("emoce"))
        p = set(p)
        tp += w * len(h & p); fp += w * len(p - h); fn += w * len(h - p)
        per.append(len(h & p) / len(h | p) if h | p else 1.0)
    card["1 emoce"] = {"neměřeno": "program emoce zatím nerozpoznává"} if not per else {
        "přesnost": round(tp / (tp + fp), 3) if tp + fp else None, "úplnost": round(tp / (tp + fn), 3) if tp + fn else None,
        "shoda (Jaccard)": ci(per), "pozn": "program bere emoce z událostí v řeči (heuristika), ne z vnímání"}
    # 2 context
    hit, vyk, kon = [], [], []
    for mid, k in stitky.items():
        p = odpovedi.get(mid, {})
        h = set((k.get("deje") or {}).get("volby") or [])
        if p.get("deje") is not None and h:
            hit.append(1.0 if h & set(p["deje"]) else 0.0)
        elif p.get("deje") is None and h and h <= {"kecání", "čekání / logistika", "menu / lobby", "technické", "plán"}:
            hit.append(1.0)                                   # the program saw no event, and there was none
        ok_v = {a for a, s in ((k.get("vyklad") or {}).get("vyklady") or {}).items() if s in ("best", "ok")}
        if p.get("vyklad") is not None and ok_v:
            vyk.append(1.0 if set(p["vyklad"]) & ok_v else 0.0)
        hk = (k.get("vyklad") or {}).get("kontext_pred")
        if p.get("kontext_pred") is not None and hk is not None:
            kon.append(1.0 if bool(p["kontext_pred"]) == bool(hk) else 0.0)
    card["2 kontext"] = {"co se děje (trefa)": ci(hit), "výklad (kterýkoli přípustný)": ci(vyk) or "neměřeno – program výklad nemá",
                         "potřebuje kontext": ci(kon) or "neměřeno"}
    # 3 decisions
    pts, by_scope, chyby, zbytecne, zmeskane, neoznac, nic_ok = [], {}, 0, 0, 0, 0, []
    matice = {"pochopil+rozhodl": 0, "pochopil, rozhodl špatně": 0, "nepochopil, rozhodl dobře": 0, "nepochopil+rozhodl špatně": 0}
    for mid, k in stitky.items():
        p = odpovedi.get(mid, {})
        if p.get("zasah") is None:
            continue
        z = (k.get("zasah") or {}).get("volby") or {}
        vals = [zlata.ZASAH_STAV[z[a]] for a in p["zasah"] if a in z]
        neoznac += sum(a not in z for a in p["zasah"])
        chyby += sum(z.get(a) == "bad" for a in p["zasah"])
        s = sum(vals) / len(vals) if vals else None
        pts.append(s)
        by_scope.setdefault(k.get("rozsah", "nevím"), []).append(s)
        prog_nic = p["zasah"] == ["nic"]
        hn = (k.get("nic") or {}).get("hodnota")
        if not prog_nic and hn in ("nutné", "lepší"):
            zbytecne += 1
        if prog_nic and hn == "chyba":
            zmeskane += 1
        if hn in ("nutné", "lepší", "chyba"):
            nic_ok.append(1.0 if prog_nic == (hn != "chyba") else 0.0)
        h = set((k.get("deje") or {}).get("volby") or [])
        pochopil = bool(p.get("deje") and h & set(p["deje"])) if p.get("deje") is not None else None
        if pochopil is not None and s is not None:
            matice[("pochopil+rozhodl" if s > 0 else "pochopil, rozhodl špatně") if pochopil else
                   ("nepochopil, rozhodl dobře" if s > 0 else "nepochopil+rozhodl špatně")] += 1
    card["3 rozhodnuti"] = {"body (★/✓ +1, ~ +0,25, ✗ −1)": ci(pts), "podle rozsahu": {k: ci(v) for k, v in by_scope.items()},
                            "skutečné chyby (✗)": chyby, "zbytečné zásahy": zbytecne, "zmeškané příležitosti": zmeskane,
                            "„nic“ správně": ci(nic_ok), "neoznačené volby programu": neoznac, "matice": matice}
    if po_odhaleni:
        extra = []
        for mid, k in po_odhaleni.items():
            p = odpovedi.get(mid, {})
            z = (k.get("zasah") or {}).get("volby") or {}
            v = [zlata.ZASAH_STAV[z[a]] for a in (p.get("zasah") or []) if a in z]
            extra.append(sum(v) / len(v) if v else None)
        card["3 rozhodnuti"]["doplněno po odhalení (zvlášť, ovlivněné)"] = ci(extra)
    # 4 viewer effect
    zam = []
    for mid, k in stitky.items():
        p = odpovedi.get(mid, {}).get("divak")
        h = _keys((k.get("divak") or {}).get("volby"))
        if p is not None and h:
            zam.append(1.0 if set(p) & h else 0.0)
    dos = []
    for r in d_rows:
        h = _keys((stitky.get(r["moment"], {}).get("divak") or {}).get("volby"))
        if h:
            dos.append(1.0 if set(r["divak"]) & h else 0.0)
    card["4 ucinek"] = {"zamýšlený = cíl": ci(zam) or "neměřeno – program zatím nemá záměr pro diváka",
                        "dosažený ve videu = cíl": ci(dos) or "neměřeno – žádné hodnocení vrstvy D"}
    # 5 naturalness, 6 quality (layer D)
    prir = {x: sum(r["prirozenost"] == x for r in d_rows) for x in zlata.PRIROZENOST}
    card["5 prirozenost"] = {"rozložení": prir, "umělé nebo mimo": ci([1.0 if r["prirozenost"] in zlata.PRIROZENOST[3:] else 0.0
                                                                    for r in d_rows])} if d_rows else {"neměřeno": "žádné hodnocení vrstvy D"}
    card["6 kvalita"] = {"rozložení": {x: sum(r["kvalita"] == x for r in d_rows) for x in zlata.KVALITA},
                         "technické chyby": {x: sum(x in r["chyby"] for r in d_rows) for x in zlata.CHYBY_D}} \
        if d_rows else {"neměřeno": "žádné hodnocení vrstvy D"}
    return card, {"rozhodnuti": dict(zip(stitky, pts)), "kontext": hit}


def konzistence(labels):
    """How the user agrees with himself: the blind repeats against the first rating (best intervention, emotions)."""
    first = {s["moment"]: s for s in labels if not s.get("opakovani") and not s.get("po_odhaleni")}
    zs, es = [], []
    for s in labels:
        if s.get("opakovani") and s["moment"] in first:
            a, b = first[s["moment"]]["kroky"], s["kroky"]
            ba = {x for x, v in (a.get("zasah") or {}).get("volby", {}).items() if v == "best"}
            bb = {x for x, v in (b.get("zasah") or {}).get("volby", {}).items() if v == "best"}
            zs.append(1.0 if ba & bb else 0.0)
            ea, eb = _keys((a.get("emoce") or {}).get("volby")), _keys((b.get("emoce") or {}).get("volby"))
            es.append(len(ea & eb) / len(ea | eb) if ea | eb else 1.0)
    return {"nejlepší zásah stejný": ci(zs), "emoce (Jaccard)": ci(es)} if zs else "zatím žádná opakování"


# ---------------------------------------------------------------- runs
def run(sada, program=zlata.program, save=True):
    m = zlata.manifest(sada)
    if sada != "vyvoj" and not m:
        raise SystemExit(f"Sada {sada} neexistuje.")
    if m and not zlata.over_sadu(sada):
        raise SystemExit(f"Sada {sada} se od zmrazení změnila – výsledky by nebyly srovnatelné.")
    ms = zlata.momenty()
    ids = m["momenty"] if m else [i for i, x in ms.items() if x["cast"] == "vyvoj"]
    labs = zlata.stitky(vse=True)
    main = {s["moment"]: s for s in labs if s["moment"] in ids and not s.get("opakovani") and not s.get("po_odhaleni")
            and s.get("hodnotitel", "honza") == "honza"}
    post = {s["moment"]: s["kroky"] for s in labs if s["moment"] in ids and s.get("po_odhaleni")}
    states = {}
    odp = {}
    for mid in main:
        mm = ms[mid]
        if mm["projekt"] not in states:
            states[mm["projekt"]] = zlata._load(mm["projekt"]) or {}
        odp[mid] = program(mm, states[mm["projekt"]])
    v = verze()
    d_rows = [r for r in zlata.vysledky_d() if r["verze"] == v and r["moment"] in ids]
    card, per = ukazatele({k: s["kroky"] for k, s in main.items()}, odp, d_rows, post)
    out = {"sada": sada, "verze": v, "cas": time.time(), "otisk_sady": m and m["otisk"], "schema": zlata.SCHEMA,
           "ohodnoceno": len(main), "v_sade": len(ids),
           "revize_stitku": {k: s["rev"] for k, s in main.items()},
           "stitky": {k: s["kroky"] for k, s in main.items()}, "po_odhaleni": post,
           "odpovedi": odp, "vrstva_d": d_rows, "vysvedceni": card, "po_momentech": per,
           "konzistence": konzistence([s for s in labs if s["moment"] in ids])}
    if save:
        d = zlata.ROOT / "behy"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{time.strftime('%Y%m%d-%H%M%S')}_{sada}_{v.replace('+', '_')}.json"
        f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        out["soubor"] = str(f)
    return out


def prepocitej(f):
    """Recompute an old run from its stored labels and answers: must give the same card."""
    r = json.loads(Path(f).read_text(encoding="utf-8"))
    card, _ = ukazatele(r["stitky"], r["odpovedi"], r["vrstva_d"], r.get("po_odhaleni") or {})
    return card == r["vysvedceni"], card


def porovnej(a, b):
    """Paired comparison of two runs on their common moments, per indicator with numbers per moment."""
    out = {}
    pa, pb = a["po_momentech"]["rozhodnuti"], b["po_momentech"]["rozhodnuti"]
    common = [k for k in pa if k in pb and pa[k] is not None and pb[k] is not None]
    diff = [pb[k] - pa[k] for k in common]
    c = ci(diff)
    out["3 rozhodnuti"] = "neměřeno" if not c else {
        "rozdíl": c, "výsledek": "zlepšeno" if c[1] > 0 else "zhoršeno" if c[2] < 0 else "beze změny (v rámci šumu)"}
    for key in ("1 emoce", "2 kontext", "4 ucinek", "5 prirozenost", "6 kvalita"):
        out[key] = {"před": a["vysvedceni"].get(key), "po": b["vysvedceni"].get(key)}
    return out


def tisk(card):
    for k, v in card.items():
        print(f"\n{k}")
        for kk, vv in (v.items() if isinstance(v, dict) else [("", v)]):
            print(f"   {kk}: {json.dumps(vv, ensure_ascii=False)}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--prepocitej":
        same, card = prepocitej(a[1])
        tisk(card)
        print("\nStejné jako při uložení:", "ANO" if same else "NE")
        sys.exit(0 if same else 1)
    sada = a[0] if a else "T1"
    r = run(sada)
    print(f"Sada {sada}, verze {r['verze']}: ohodnoceno {r['ohodnoceno']} z {r['v_sade']} momentů")
    tisk(r["vysvedceni"])
    print("\nKonzistence hodnotitele:", json.dumps(r["konzistence"], ensure_ascii=False))
    if "--porovnej" in a:
        prev = sorted((zlata.ROOT / "behy").glob(f"*_{sada}_*.json"))[:-1]
        if prev:
            print("\nPorovnání s", prev[-1].name)
            print(json.dumps(porovnej(json.loads(prev[-1].read_text(encoding="utf-8")), r), ensure_ascii=False, indent=1))
    print("\nUloženo:", r.get("soubor"))
