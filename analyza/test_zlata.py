"""Tests of the zlatá sada foundation (neoncut/zlata.py, neoncut/verze_uceni.py, analyza/zlata_eval.py).
Everything runs in a temporary folder: the real ratings are never touched.

    python analyza/test_zlata.py        → OK / FAIL per check, exit 1 on any FAIL"""
import importlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from neoncut import zlata                                          # noqa: E402

FN = "20261216-015852"
OK = []


def check(name, cond):
    OK.append((name, bool(cond)))


def label(best="nic", nic="lepší", rozsah="obecné", **extra):
    k = {"deje": {"volby": ["smrt"], "jistota": "jisté"}, "emoce": {"volby": {"zklamání": 1}},
         "vyklad": {"vyklady": {"sarkasmus": "best"}, "kontext_pred": True}, "divak": {"volby": {"pobavení": 1}},
         "potencial": {"hodnota": 2}, "zasah": {"volby": {best: "best"}}, "proc": {"volby": ["reakce stačí sama"]},
         "nic": {"hodnota": nic}, "rozsah": rozsah}
    k.update(extra)
    return k


def zlata_eval_test(tmp):
    import zlata_eval as E
    ms = zlata.momenty()
    ids = zlata.manifest("T1")["momenty"]
    a, b = ids[0], ids[1]
    lab = {a: label(best="nic", nic="lepší", rozsah="obecné", zasah={"volby": {"nic": "best", "jemný zoom": "ok", "meme": "bad"}}),
           b: label(best="SFX", nic="chyba", rozsah="můj styl")}
    for mid, k in lab.items():
        zlata.uloz_stitek(mid, k)
    def prog(choice):
        return lambda m, st: {"deje": ["smrt"], "emoce": None, "vyklad": None, "divak": None, "kontext_pred": True,
                              "potencial": 2, "zasah": choice[m["id"]], "nic": choice[m["id"]] == ["nic"], "proc": None}
    alt = E.run("T1", prog({a: ["jemný zoom"], b: ["SFX"]}), save=False)["vysvedceni"]
    check("eval: legitimní alternativa (✓) se netrestá – stejně jako nejlepší", alt["3 rozhodnuti"]["body (★/✓ +1, ~ +0,25, ✗ −1)"][0] == 1.0)
    bad = E.run("T1", prog({a: ["meme"], b: ["nic"]}), save=False)["vysvedceni"]["3 rozhodnuti"]
    check("eval: chyba ✗ = −1 a počítá se jako skutečná chyba", bad["skutečné chyby (✗)"] == 1 and bad["body (★/✓ +1, ~ +0,25, ✗ −1)"][0] < 0)
    check("eval: zbytečný zásah a zmeškaná příležitost se počítají zvlášť", bad["zbytečné zásahy"] == 1 and bad["zmeškané příležitosti"] == 1)
    un = E.run("T1", prog({a: ["titulek"], b: ["SFX"]}), save=False)["vysvedceni"]["3 rozhodnuti"]
    check("eval: neoznačená volba není chyba (jen se spočítá)", un["neoznačené volby programu"] == 1 and un["skutečné chyby (✗)"] == 0)
    check("eval: rozhodnutí odděleně pro obecné / můj styl", set(alt["3 rozhodnuti"]["podle rozsahu"]) == {"obecné", "můj styl"})
    check("eval: co program neumí = neměřeno, ne nula", "neměřeno" in alt["1 emoce"] and "neměřeno" in str(alt["4 ucinek"]))
    check("eval: šest samostatných ukazatelů, žádné souhrnné skóre", list(alt) == ["1 emoce", "2 kontext", "3 rozhodnuti",
          "4 ucinek", "5 prirozenost", "6 kvalita"] and not any("celkem" in k or "skóre" in k for k in alt))
    check("eval: matice pochopil/rozhodl (neoznačená volba se nepočítá)", sum(bad["matice"].values()) == 1 and bad["matice"]["pochopil, rozhodl špatně"] == 1)
    zlata.uloz_d(a, E.verze(), "ok", "výrazně umělé", ["nic zvláštního"], ["reakce nedoznila"])
    r = E.run("T1", prog({a: ["meme"], b: ["nic"]}), save=True)
    c = r["vysvedceni"]
    check("eval: vrstva D – přirozenost a kvalita jsou samostatné", c["5 prirozenost"]["rozložení"]["výrazně umělé"] == 1
          and c["6 kvalita"]["rozložení"]["ok"] == 1 and c["4 ucinek"]["dosažený ve videu = cíl"][0] == 0.0)
    same, _ = E.prepocitej(r["soubor"])
    check("eval: uložený běh jde přesně přepočítat (reprodukovatelnost)", same)
    zlata.uloz_stitek(a, label(best="meme"))                        # a later fix of the label …
    same2, _ = E.prepocitej(r["soubor"])
    check("eval: pozdější oprava štítku starý výsledek nezmění", same2)
    p = E.porovnej(r, r)
    check("eval: stejné verze = beze změny (v rámci šumu)", "beze změny" in str(p["3 rozhodnuti"]))


def verze_uceni_test(tmp):
    import json as J
    import time as T
    from neoncut import learn, verze_uceni as V
    V.DIR = tmp / "uceni"
    learn.FILE = tmp / "uceni_kandidat.json"
    learn._save({"meme_bad": {"Old": 2}})
    a = V.aktivni()
    check("ochrana: první spuštění převezme dosavadní učení beze změny (verze 1)", a["verze"] == 1
          and a["uceni"] == {"meme_bad": {"Old": 2}})
    m = {"kind": "meme", "title": "Bike Fall", "t0": 10.0, "t1": 11.6}
    learn.record({"op": "del", "track": "overlays"}, m, None)
    learn.record({"op": "del", "track": "overlays"}, m, None)
    check("ochrana: nové učení je jen v kandidátovi, střih ho nevidí", "Bike Fall" in learn.load().get("meme_bad", {})
          and "Bike Fall" not in learn.active().get("meme_bad", {}))
    try:
        V.schval()
        check("ochrana: bez testu nejde schválit", False)
    except RuntimeError:
        check("ochrana: bez testu nejde schválit", True)
    cand = V._cand_core(V.kandidat())
    V._w(V.DIR / "test.json", {"cas": T.time(), "otisk": V.otisk(cand), "prosly": False, "regrese": "26/27 v pořádku", "zmen": 1})
    try:
        V.schval()
        check("ochrana: neprošlý test = nejde schválit", False)
    except RuntimeError:
        check("ochrana: neprošlý test = nejde schválit", True)
    V._w(V.DIR / "test.json", {"cas": T.time(), "otisk": V.otisk(cand), "prosly": True, "regrese": "27/27 v pořádku", "zmen": 1})
    learn.record({"op": "del", "track": "sfx"}, {"name": "boom.mp3", "kind": "impact"}, None)
    try:
        V.schval()
        check("ochrana: kandidát změněný po testu = otestovat znovu", False)
    except RuntimeError:
        check("ochrana: kandidát změněný po testu = otestovat znovu", True)
    cand = V._cand_core(V.kandidat())
    V._w(V.DIR / "test.json", {"cas": T.time() - 25 * 3600, "otisk": V.otisk(cand), "prosly": True, "regrese": "27/27", "zmen": 1})
    try:
        V.schval()
        check("ochrana: test starší než 24 h neplatí", False)
    except RuntimeError:
        check("ochrana: test starší než 24 h neplatí", True)
    V._w(V.DIR / "test.json", {"cas": T.time(), "otisk": V.otisk(cand), "prosly": True, "regrese": "27/27", "zmen": 1})
    v2 = V.schval("test")
    check("ochrana: po testu a schválení je učení aktivní jako verze 2", v2["verze"] == 2
          and "Bike Fall" in learn.active().get("meme_bad", {}))
    v3 = V.vrat(1)
    check("ochrana: návrat na verzi 1 = nová verze 3, historie zůstává", v3["verze"] == 3
          and "Bike Fall" not in learn.active().get("meme_bad", {}) and (V.DIR / "verze" / "v002.json").exists())
    ev = [J.loads(x)["udalost"] for x in (V.DIR / "denik.jsonl").read_text(encoding="utf-8").splitlines()]
    check("ochrana: deník zaznamenal založení, schválení i návrat", ev[0] == "zalozeno" and "schvaleno" in ev and "navrat" in ev)
    # layers: general vs my style; general needs 3 agreeing moments; test labels never enter
    t = 30000.0
    rated = lambda: {s["moment"] for s in zlata.stitky(vse=True)}
    while sum(mm["cast"] == "vyvoj" and i not in rated() for i, mm in zlata.momenty().items()) < 4:
        zlata.pridej_moment(FN, "t99", t, "nic se neděje", "test")
        t += 600
    dev = [i for i, mm in zlata.momenty().items() if mm["cast"] == "vyvoj" and i not in {s["moment"] for s in zlata.stitky(vse=True)}]
    for i in dev[:2]:
        zlata.uloz_stitek(i, label(best="nic", rozsah="obecné", skupina_oprava="pauzy a ticho"))
    lay = V.poznatky()
    check("vrstvy: obecné pravidlo potřebuje 3+ shodné momenty (2 nestačí → pozorování)", not lay["obecne"]
          and any("nic" in v for v in lay["pozorovani"].values()))
    zlata.uloz_stitek(dev[2], label(best="nic", rozsah="obecné", skupina_oprava="pauzy a ticho"))
    lay = V.poznatky()
    check("vrstvy: 3 shodné momenty → obecné pravidlo", any(v.get("nic", {}).get("n", 0) >= 3 for v in lay["obecne"].values()))
    zlata.uloz_stitek(dev[3], label(best="silný zoom", rozsah="můj styl"))
    lay = V.poznatky()
    check("vrstvy: „můj styl“ jde do vrstvy stylu, ne do obecných", lay["styl"] and not any(
          "silný zoom" in v for v in lay["obecne"].values()))
    test_ids = {i for i, mm in zlata.momenty().items() if mm["cast"] == "test"}
    used = {s["moment"] for s in zlata.pro_uceni()}
    check("vrstvy: poznatky nikdy nevznikají z testovacích momentů", not (used & test_ids))


def main():
    tmp = Path(tempfile.mkdtemp(prefix="zlata_test_"))
    zlata.ROOT = tmp

    # split: fixed by the block, the same block always the same part
    b = zlata.blok("p", "t00", 1234.0)
    check("rozdělení: blok má pevnou část (test/vývoj) a stejný blok vždy stejnou", zlata.rozdeleni(b) == zlata.rozdeleni(b)
          and b == zlata.blok("p", "t00", 1799.0) and b != zlata.blok("p", "t00", 1800.0))
    share = sum(zlata.rozdeleni(f"x/t/{i}") == "test" for i in range(2000)) / 2000
    check(f"rozdělení: ~70 % bloků je test ({share:.0%})", 0.65 < share < 0.75)

    # moments: written once, same place = same moment
    ms = []
    i = 0
    while len([m for m in ms if m["cast"] == "test"]) < 3 or len([m for m in ms if m["cast"] == "vyvoj"]) < 3:
        ms.append(zlata.pridej_moment(FN, "t00", 60 + i * 600.0, "silné emoce", "test"))
        i += 1
    again = zlata.pridej_moment(FN, "t00", 60.0, "pauzy a ticho", "test")
    check("moment: stejné místo = stejný moment, skupina se nepřepíše", again["skupina"] == "silné emoce"
          and len(zlata.momenty()) == len(ms))
    test = [m["id"] for m in ms if m["cast"] == "test"]
    dev = [m["id"] for m in ms if m["cast"] == "vyvoj"]

    # frozen sets
    zlata.zmraz("T1", test[:2], "test")
    check("sada: zmrazená sada sedí s otiskem", zlata.over_sadu("T1"))
    for bad, why in [(("T1", test[2:3]), "stejné id"), (("T2", dev[:1]), "vývojový moment"), (("T2", test[:1]), "už v T1")]:
        try:
            zlata.zmraz(*bad)
            check(f"sada: odmítne {why}", False)
        except ValueError:
            check(f"sada: odmítne {why}", True)
    rows = (tmp / "momenty.jsonl").read_text(encoding="utf-8").splitlines()
    k = next(j for j, r in enumerate(rows) if json.loads(r)["id"] == test[0])
    m0 = json.loads(rows[k]); m0["t"] += 1
    (tmp / "momenty.jsonl").write_text("\n".join(rows[:k] + [json.dumps(m0)] + rows[k + 1:]) + "\n", encoding="utf-8")
    tampered = not zlata.over_sadu("T1")
    (tmp / "momenty.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    check("sada: změna zmrazeného momentu se pozná", tampered and zlata.over_sadu("T1"))

    # labels: validation, append only, revisions
    check("štítek: bez nejlepšího zásahu se neuloží", zlata.zkontroluj(dict(label(), zasah={"volby": {"meme": "bad"}})))
    check("štítek: neznámá emoce se neuloží", zlata.zkontroluj(dict(label(), emoce={"volby": {"hlad": 1}})))
    check("štítek: platný projde", zlata.zkontroluj(label()) is None)
    zlata.uloz_stitek(test[0], label())
    zlata.uloz_stitek(test[0], label(best="jemný zoom"))
    zlata.uloz_stitek(dev[0], label())
    zlata.uloz_stitek(dev[1], {"zasah": {"volby": {"meme": "ok"}}}, po_odhaleni=True)
    lines = (tmp / "stitky.jsonl").read_text(encoding="utf-8").splitlines()
    newest = [s for s in zlata.stitky(vse=True) if s["moment"] == test[0] and not s.get("po_odhaleni")]
    check("štítek: oprava = nová revize, stará zůstává v souboru", len(lines) == 4 and len(newest) == 1
          and newest[0]["rev"] == 1 and "jemný zoom" in newest[0]["kroky"]["zasah"]["volby"])

    # the test lock: a learning module sees development labels only
    mod = tmp / "ucici_modul.py"
    mod.write_text("from neoncut import zlata\n"
                   "def vse():\n    return zlata.stitky(vse=True)\n"
                   "def moje():\n    return zlata.stitky()\n", encoding="utf-8")
    sys.path.insert(0, str(tmp))
    um = importlib.import_module("ucici_modul")
    try:
        um.vse()
        check("zámek: učicí modul nesmí číst testovací štítky", False)
    except PermissionError:
        check("zámek: učicí modul nesmí číst testovací štítky", True)
    mine = um.moje()
    check("zámek: učicí modul dostane jen vývojové štítky", mine and all(zlata.momenty()[s["moment"]]["cast"] == "vyvoj" for s in mine))
    pu = zlata.pro_uceni()
    check("zámek: pro_uceni() = vývoj bez štítků doplněných po odhalení", pu and all(not s.get("po_odhaleni") for s in pu)
          and all(zlata.momenty()[s["moment"]]["cast"] == "vyvoj" for s in pu))

    # the program's answer on a real project
    st = zlata._load(FN)
    p = zlata.program(zlata.momenty()[test[0]], st)
    check("odpověď programu: má všechny kroky, neznámé = None (neumí)", set(zlata.STEPS) <= set(p) and p["divak"] is None
          and p["vyklad"] is None and isinstance(p["zasah"], list))

    # selection with quotas on the real projects (fresh folder)
    zlata.ROOT = Path(tempfile.mkdtemp(prefix="zlata_vyber_"))
    new = zlata.vyber(log=lambda *a: None)
    grp = {}
    for m in new:
        grp[m["skupina"]] = grp.get(m["skupina"], 0) + 1
    close = [(a["id"], b["id"]) for a in new for b in new if a is not b and a["projekt"] == b["projekt"]
             and a["take"] == b["take"] and abs(a["t"] - b["t"]) < 45]
    check(f"výběr: ~{zlata.TARGET} momentů ({len(new)})", 140 <= len(new) <= zlata.TARGET + 5)
    check(f"výběr: všechny skupiny zastoupené ({len(grp)}/{len(zlata.SKUPINY)})", len(grp) == len(zlata.SKUPINY))
    check("výběr: žádné dva momenty blíž než 45 s", not close)
    check(f"výběr: ~15 % náhodných ({sum(m['zdroj'] == 'náhodně' for m in new)})",
          sum(m["zdroj"] == "náhodně" for m in new) >= 0.12 * len(new))
    check("výběr: ze všech 3 záznamů", len({m["projekt"] for m in new}) == 3)
    check("výběr: moment má kontext (zdroj má 40 s před a 20 s po)",
          all(m["t"] >= zlata.CLIP_BEFORE for m in new))
    d = zlata.detail(new[0])
    check("detail: přepis momentu a širší kontext (3 min před)", d["prepis"] and "prepis_pred" in d and d["zdroj_url"] and d["zdroj"] in ("program", "náhodně"))
    zlata.ROOT = tmp

    for mod_name in ("verze_uceni_test", "zlata_eval_test"):
        f = globals().get(mod_name)
        if f:
            f(tmp)

    bad = 0
    for name, ok in OK:
        print(("OK   " if ok else "FAIL ") + name)
        bad += not ok
    print(f"{len(OK) - bad}/{len(OK)} v pořádku")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
