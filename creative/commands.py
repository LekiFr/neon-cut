"""What the author tells the editor out loud: "tohle vystřihni", "mimo záznam", "dám time lapse".
A human editor obeys these; so does the producer. Pure text rules, no AI: a command must never be guessed.

find(units) -> [{kind: cut|lapse, s, e, units: [ids], said}]
  cut   – the units go (the command itself always goes too)
  lapse – the silent gameplay after the command is shown sped up (s..e in the source)
"""
import re
import unicodedata

BACK_GAP, BACK_MAX = 2.5, 25.0      # "tohle vystřihni" takes the talk before it, back to a real pause
OFF_MAX = 180.0                     # "mimo záznam" without "zpátky" ends after 3 min at most
LAPSE_MIN, LAPSE_OUT = 8.0, 4.0     # a time lapse needs >= 8 s of silent play; it lasts ~4 s in the video


def _n(t):
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# imperatives only ("vystřihni", "vyhoď"); an infinitive only after "musíme / treba" ("jak to mám vymazat?" is no command)
VERB = (r"(vystrihn(i|ete)|vystrihnite|strihni|vyhod(te)?|smaz(te)?|vymaz(te)?|zahod(te)?"
        r"|(musim|musime|musis|treba|potrebujem|chci|chcem)\s+(to\s+)?(vystrihnout|vystrihnut|vyhodit|smazat|vymazat|zahodit))\b")
NOT = re.compile(r"\b(nechci|nechcem|nechceme|nebudu|nebudem|nemusim|nemusime)\b|\?")
CUT_BACK = re.compile(r"\b(tohle|toto|tohleto|tuhle|tuto|tenhle kus|tento kus|to)\b.{0,20}?\b" + VERB +
                      r"|\b" + VERB + r"\s+(to|tohle|toto)\b"
                      r"|\bned[aá]v(ej|aj) (to|tohle|toto) (do videa|tam)|\b(tohle|toto|to) (tam )?ned[aá]v(ej|aj)\b"
                      r"|\b(tohle|toto|to) (bylo|bol[oa]?) mimo zaznam"
                      r"|\b(tohle|toto|to)\b.{0,12}\bdo videa\b.{0,8}\b(dat|davat) nemu\w*"
                      r"|\b(tohle|toto|to)\b.{0,12}\bnemu\w* .{0,8}\bdo videa\b")
OFF_ON = re.compile(r"\bmimo zaznam|\boff record|\bteď nenahrava|\bted nenahrava|\bpauza nahravani")
OFF_END = re.compile(r"\b(zpatky|zpet|spat|naspat) (na zaznam|ve videu|v nahravani|nahravame)|\bjsme zpatky|\bsme spat"
                     r"|\buz (zase |znova |zas )?nahrava|\b(zase|znova) nahrava|\bback on record")
LAPSE = re.compile(r"\b(time ?laps\w*|tajm ?laps\w*|timelaps\w*|zrychl\w*|zryhl\w*)")


GREET = re.compile(r"\b(zdravim (vas|vsechny|vsetkych|te)|ahoj (vsichni|vsetci|lidi|ludia|vsem)|cau (lidi|vsichni|ludia)"
                   r"|vitejte (u|v|pri)|vitajte (u|pri|v|na)|dobry den (vsem|vsetkym)|vas (zdravi|vita))")
ABORT = re.compile(r"\b(znova|znovu|este raz|jeste jednou|jeste raz|odznova|od zacatku|od zaciatku|pokazil\w*|zkazil\w*"
                   r"|sorry|pardon|kurva|do pice|do prdele|do riti|pockej|pockaj|blbe|zle|jeste jednou)\b")
INTRO_IN, NEW_TRY = 600.0, 15.0     # intro attempts are looked for in the first 10 min; a greeting 15 s+ later is a new try


COUNT = re.compile(r"\b(tri|3)[ ,.…]+(dva|dve|2)[ ,.…]+(jedna|jeden|1)\b")
SAME = 0.4                          # a retake repeats the intro: >= 40 % of its first words again


def _words(us, n=15):
    return [w for u in us for w in re.findall(r"\w+", _n(u["text"]))][:n]


def intro(units):
    """Several tries at the intro ("Zdravím vás…" four times): keep the last one, cut the earlier tries and the talk before.
    A greeting is a NEW try only if it repeats the previous one's words or the previous one was broken off ("ještě jednou",
    "kurva", "pardon"…). Otherwise it belongs to the same intro (a co-player saying hi). One try: nothing is cut."""
    out = []
    for take in sorted({u.get("take") for u in units}, key=str):
        us = sorted((u for u in units if u.get("take") == take), key=lambda u: u["s"])
        if not us:
            continue
        t0, cands = us[0]["s"], []
        for i, u in enumerate(us):
            if u["s"] - t0 > INTRO_IN:
                break
            t = _n(u["text"])
            if COUNT.search(t) and i + 1 < len(us):
                cands.append(i + 1)                 # "tři, dva, jedna" → the intro starts right after
            elif GREET.search(t):
                cands.append(i)
        tries = []
        for i in sorted(set(cands)):
            if not tries:
                tries.append(i)
                continue
            j = tries[-1]
            if us[i]["s"] - us[j]["s"] <= NEW_TRY:
                continue
            before = " ".join(_n(v["text"]) for v in us[j:i])
            a, b = set(_words(us[j:min(j + 3, i)])), set(_words(us[i:i + 3]))
            if ABORT.search(before) or (a and len(a & b) / len(a) >= SAME):
                tries.append(i)
        if len(tries) < 2:
            continue
        cut = us[:tries[-1]]
        out.append({"kind": "cut", "s": cut[0]["s"], "e": cut[-1]["e"], "units": [u["id"] for u in cut],
                    "said": f"intro: {len(tries)} pokusů, nechávám poslední"})
    return out


# private life (school-leaving party, drinking): an editor drops the whole chat, not just the line with the word
PRIVATE = re.compile(r"\b(maturak\w*|maturitak\w*|after\w*|vychlast\w*|chlast\w*|opil\w*|ozral\w*|kocovin\w*|alkohol\w*|panak\w*"
                     r"|tatran\w*|vodk\w*|slivovic\w*)\b")
PRIV_GAP, PRIV_HITS, PRIV_MAX = 90.0, 2, 240.0     # lines with such words <= 90 s apart; 2+ of them; at most 4 min cut
# what the video promises must stay: the plan in the intro, and the "rate" he announced
PLAN = re.compile(r"\b(v (tomto|tomhle|dnesnim|dnesnom|dnesnim) (videu|dilu|diele)|co nas (dneska |dnes )?(ceka|caka))\b")
PROMISE = re.compile(r"\b(udelat|udelame|udelam|delam|urobime|spravime|jdeme|pojdme|ideme)\b(\s+si)?\s+(\w+\s+)?"
                     r"(rate|reit|rejt|raid|red|recenz\w*|hodnocen\w*|review|ohodnot\w*|zhodnot\w*)\s+(.+)")
DEMO = {"tohle", "tohohle", "toho", "tento", "tenhle", "tenhleten", "ten", "ta", "to", "toto", "tuto", "tu", "tyto", "teto", "tohto", "tieto"}
PROMISE_IN = 180.0                                  # the payoff comes within 3 min


# the goodbye at the end ("See you guys", "mějte se", "čaute"): an editor always ends the video on it
OUTRO = re.compile(r"\b(see you|see ya|bye|peace out|goodnight|good night|mejte se|majte sa|uvidime se|uvidime sa|dovidenia"
                   r"|na shledanou|nashledanou|cauky|caute|cau cau|tak zatim|zatim cau|zatim ahoj|odebirej|odoberaj|ahojte)\b")
OUTRO_IN = 480.0                                    # looked for in the last 8 min of a recording


def outro(us):
    out = []
    for take in {u.get("take") for u in us}:
        ts = [u for u in us if u.get("take") == take]
        end = max(u["e"] for u in ts)
        last = [u for u in ts if u["s"] >= end - OUTRO_IN and OUTRO.search(_n(u["text"]))]
        if last:
            out.append({"kind": "keep", "units": [v["id"] for v in _story(us, last[-1])], "said": "rozloučení na konci"})
    return out


def _story(us, u):
    return [v for v in us if u.get("story") and v.get("story") == u["story"]] or [u]


def private(us):
    out, run = [], []
    for u in [u for u in us if PRIVATE.search(_n(u["text"]))] + [None]:
        if u and (not run or (u.get("take") == run[-1].get("take") and u["s"] - run[-1]["e"] <= PRIV_GAP)):
            run.append(u)
            continue
        if len(run) >= PRIV_HITS:
            a, b = _story(us, run[0])[0], _story(us, run[-1])[-1]
            if b["e"] - a["s"] > PRIV_MAX:
                a, b = run[0], run[-1]
            grp = [v for v in us if v.get("take") == a.get("take") and a["s"] <= v["s"] <= b["s"]]
            out.append({"kind": "cut", "s": a["s"], "e": b["e"], "units": [v["id"] for v in grp], "said": "soukromé řeči"})
        run = [u] if u else []
    return out


def keep(us):
    out = []
    for u in us:
        t = _n(u["text"])
        if PLAN.search(t) and u["s"] - us[0]["s"] <= INTRO_IN:
            out.append({"kind": "keep", "units": [v["id"] for v in _story(us, u)], "said": "plán videa v intru"})
        m = PROMISE.search(t)
        if m:
            obj = next((w for w in re.findall(r"\w+", m.group(5)) if w not in DEMO and len(w) >= 3), None)
            if obj:
                stem = obj[:4]
                hit = [v for v in us if v.get("take") == u.get("take") and u["e"] <= v["s"] <= u["e"] + PROMISE_IN
                       and re.search(r"\b" + stem, _n(v["text"]))]
                ids = {w["id"] for v in hit for w in _story(us, v)}
                if ids:
                    out.append({"kind": "keep", "units": [v["id"] for v in us if v["id"] in ids], "said": u["text"]})
    return out


def find(units):
    us = sorted(units, key=lambda u: (u.get("take"), u["s"]))
    out, used = [], set()
    for i, u in enumerate(us):
        t = _n(u["text"])
        if u["id"] in used:
            continue
        if CUT_BACK.search(t) and not NOT.search(t):
            j = i
            while j > 0 and us[j - 1].get("take") == u.get("take") and us[j]["s"] - us[j - 1]["e"] < BACK_GAP \
                    and u["e"] - us[j - 1]["s"] <= BACK_MAX:
                j -= 1
            grp = us[j:i + 1]
        elif OFF_ON.search(t):
            grp = [u]
            for v in us[i + 1:]:
                if v.get("take") != u.get("take") or v["s"] - u["s"] > OFF_MAX:
                    break
                if OFF_END.search(_n(v["text"])):
                    grp.append(v)                   # "jsme zpátky" is not part of the video either
                    break
                grp.append(v)
        elif LAPSE.search(t):
            nxt = us[i + 1] if i + 1 < len(us) and us[i + 1].get("take") == u.get("take") else None
            a, b = u["e"] + 0.3, (nxt["s"] - 0.3 if nxt else u["e"] + 0.3)
            if b - a >= LAPSE_MIN:
                out.append({"kind": "lapse", "s": round(a, 2), "e": round(b, 2), "units": [u["id"]], "said": u["text"],
                            "speed": round(min(20.0, max(2.0, (b - a) / LAPSE_OUT)), 2)})
            continue
        else:
            continue
        used |= {g["id"] for g in grp}
        out.append({"kind": "cut", "s": grp[0]["s"], "e": grp[-1]["e"], "units": [g["id"] for g in grp], "said": u["text"]})
    return out + intro(units) + private(us) + keep(us) + outro(us)


if __name__ == "__main__":
    U = lambda i, s, e, t: {"id": i, "take": "t", "s": s, "e": e, "text": t}
    us = [U("a", 0, 3, "tak jdeme na to"), U("b", 10, 12, "blbě jsem to řekl"), U("c", 12.5, 14, "tohle vystřihni"),
          U("d", 20, 22, "teď mimo záznam, musím na záchod"), U("e", 60, 62, "tak a jsme zpátky"), U("f", 63, 65, "pokračujeme"),
          U("g", 70, 72, "tady dám time lapse"), U("h", 100, 102, "hotovo, dům stojí"), U("i", 110, 112, "to je vole dobrý")]
    r = find(us)
    assert [x["kind"] for x in r] == ["cut", "cut", "lapse"], r
    assert r[0]["units"] == ["b", "c"] and r[1]["units"] == ["d", "e"], r
    assert r[2]["s"] == 72.3 and r[2]["e"] == 99.7 and r[2]["speed"] == 6.85, r
    assert find([U("x", 0, 2, "to je síla")]) == [] and find([U("x", 0, 2, "zrýchlime to")]) == []   # lapse needs silent play after
    assert find([U("y", 0, 2, "toto vystrihni prosím")])[0]["kind"] == "cut"
    assert find([U("z", 0, 2, "to je vyhodnocení zápasu")]) == [] and find([U("z", 0, 2, "to musíme vyhodit")])
    assert find([U("q", 0, 2, "jak to mám vymazať?")]) == [] and find([U("q", 0, 2, "ale to nechcem vyhodiť proste")]) == []
    it = [U("p", 0, 3, "beží to? okej"), U("q", 5, 9, "Zdravím vás u nového dílu, dneska… kurva, ještě jednou"),
          U("r", 30, 34, "Zdravím vás u nového dílu, dneska jdeme"), U("s", 35, 40, "na bossa, tak jdeme na to"),
          U("t", 60, 64, "a teď hrajeme"), U("u", 700, 702, "zdravím vás, pokračujeme")]
    r = intro(it)
    assert len(r) == 1 and r[0]["units"] == ["p", "q"], r
    four = [U(f"x{k}", 40 * k, 40 * k + 5, "tři, dva, jedna") if k % 2 == 0 else U(f"x{k}", 40 * k, 40 * k + 5, "Ahoj krásní hráči, vítejte u dalšího dílu")
            for k in range(8)]
    assert intro(four)[0]["units"] == [f"x{k}" for k in range(7)], intro(four)      # 4 tries, the last one stays
    fn = [U("a", 0, 5, "už běží"), U("b", 18, 20, "tři, dva, jedna"), U("c", 23, 29, "Ahoj krásní hráči, dneska nová sezóna"),
          U("d", 40, 42, "Čau čau čau lidi čau"), U("e", 72, 75, "skin vypadá libově")]
    assert intro(fn) == [], intro(fn)          # the co-player's "čau lidi" is the same intro, one try: nothing cut
    assert find([U("n", 0, 2, "Toto asi do videa dát nemůžu")])[0]["kind"] == "cut"
    S = lambda i, s, t, st: dict(U(i, s, s + 3, t), story=st)
    pv = [S("a", 0, "dám si kofolu", "s1"), S("b", 10, "jak jsem na to maturáko, kolik jsem vychlastal", "s2"),
          S("c", 30, "dvě zelený, jednu modrou", "s2"), S("d", 50, "byl jsem unavený", "s3"),
          S("e", 70, "říkal jsem ať nechodíš na to after", "s4"), S("f", 80, "přišel jsem v jednu", "s4"),
          S("g", 300, "jdeme do lokace", "s5"), S("h", 400, "after update je to lepší", "s6")]
    assert [x["units"] for x in private(pv)] == [["b", "c", "d", "e", "f"]], private(pv)   # one "after" alone cuts nothing
    pr = [S("a", 0, "můžeme rovnou udělat raid tohle skinu", "s1"), S("b", 20, "mám full loot", "s2"),
          S("c", 60, "takže dělám si red, samotnej skin má hezký varianty", "s3"), S("d", 70, "efekty pěkný", "s3"),
          S("e", 100, "skin jako takovej 7 z 10", "s4"), S("f", 500, "nový skin", "s5"),
          S("g", 510, "co nás dneska čeká, Stormbreaker", "s6")]
    k = keep(pr)
    assert k[0]["units"] == ["c", "d", "e"], k            # the rate itself; not the loot chat, not a skin 8 min later
    assert not any(x["said"] == "plán videa v intru" for x in keep(pr[:1]))
    ou = [S("a", 0, "ahoj lidi, see you later haha", "s1"), S("b", 900, "dobrá hra", "s2"), S("c", 990, "pre-order it, see you guys", "s3")]
    assert [x["units"] for x in outro(ou)] == [["c"]], outro(ou)   # only the last goodbye, only near the end
    print("commands ok")
