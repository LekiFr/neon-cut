"""What the author tells the editor out loud ("tohle vystřihni", "mimo záznam", "dám time lapse") and what an editor hears
between the lines: spoiled intros, private talk, the plan of the video, a promise and its payoff, the goodbye.
Plain rules on text, no AI: an order must never be guessed."""
import re

from .scenes import plain

BACK_GAP, BACK_MAX, OFF_MAX = 2.5, 25.0, 180.0
LAPSE_MIN, LAPSE_LEN = 8.0, 4.0
VERB = (r"(vystrihn(i|ete)|vystrihnite|strihni|vyhod(te)?|smaz(te)?|vymaz(te)?|zahod(te)?"
        r"|(musim|musime|musis|treba|potrebujem|chci|chcem) (to )?(vystrihnout|vystrihnut|vyhodit|smazat|vymazat|zahodit))\b")
NOT = re.compile(r"\b(nechci|nechcem|nechceme|nebudu|nebudem|nemusim|nemusime)\b")
CUT = re.compile(r"\b(tohle|toto|tohleto|tuhle|tuto|tenhle kus|tento kus|to)\b.{0,20}?\b" + VERB + r"|\b" + VERB + r" (to|tohle|toto)\b"
                 r"|\bnedav(ej|aj) (to|tohle|toto) (do videa|tam)|\b(tohle|toto|to) (tam )?nedav(ej|aj)\b|\b(tohle|toto|to) (bylo|bol[oa]?) mimo zaznam"
                 r"|\b(tohle|toto|to)\b.{0,12}\bdo videa\b.{0,8}\b(dat|davat) nemu\w*|\b(tohle|toto|to)\b.{0,12}\bnemu\w* .{0,8}\bdo videa\b")
OFF = re.compile(r"\bmimo zaznam|\boff record|\bted nenahrava|\bpauza nahravani")
ON = re.compile(r"\b(zpatky|zpet|spat|naspat) (na zaznam|ve videu|v nahravani|nahravame)|\bjsme zpatky|\bsme spat|\buz (zase |znova |zas )?nahrava"
                r"|\b(zase|znova) nahrava|\bback on record")
LAPSE = re.compile(r"\b(time ?laps\w*|tajm ?laps\w*|zrychl\w*|zryhl\w*)")
GREET = re.compile(r"\b(zdravim (vas|vsechny|vsetkych|te)|ahoj (vsichni|vsetci|lidi|ludia|vsem)|cau (lidi|vsichni|ludia)|vitejte (u|v|pri)\b"
                   r"|vitajte (u|pri|v|na)\b|dobry den (vsem|vsetkym)|vas (zdravi|vita))")
SPOILED = re.compile(r"\b(znova|znovu|este raz|jeste jednou|jeste raz|odznova|od zacatku|od zaciatku|pokazil\w*|zkazil\w*|sorry|pardon|kurva|do pice"
                     r"|do prdele|do riti|pockej|pockaj|blbe|zle)\b")
COUNTDOWN = re.compile(r"\b(tri|3) (dva|dve|2) (jedna|jeden|1)\b")
PRIVATE = re.compile(r"\b(maturak\w*|maturitak\w*|after\w*|vychlast\w*|chlast\w*|opil\w*|ozral\w*|kocovin\w*|alkohol\w*|panak\w*|tatran\w*|vodk\w*|slivovic\w*)\b")
PLAN = re.compile(r"\b(v (tomto|tomhle|dnesnim|dnesnom) (videu|dilu|diele)|co nas (dneska |dnes )?(ceka|caka))\b")
PROMISE = re.compile(r"\b(udelat|udelame|udelam|delam|urobime|spravime|jdeme|pojdme|ideme)\b( si)? (\w+ )?"
                     r"(rate|reit|rejt|raid|red|recenz\w*|hodnocen\w*|review|ohodnot\w*|zhodnot\w*) (.+)")
THIS = set("tohle tohohle toho tento tenhle tenhleten ten ta to toto tuto tu tyto teto tohto tieto".split())
BYE = re.compile(r"\b(see you|see ya|bye|peace out|goodnight|good night|mejte se|majte sa|uvidime se|uvidime sa|dovidenia|na shledanou|nashledanou|cauky"
                 r"|caute|cau cau|tak zatim|zatim cau|zatim ahoj|odebirej|odoberaj|ahojte)\b")
THANKS = re.compile(r"\b(ste (si )?(pozreli|dopozerali)|jste (se )?(podivali|dokoukali)|(dakujem|dekuju|dekuji|diky) za (pozretie|pozeranie|sledovani|sledovanie|zhlednuti)"
                    r"|(vidime|uvidime|vidime se|uvidime se) (sa |se )?(pri|v|u|zase|zas|opat) (dals\w+|pristi\w*|nabuduce)|thanks for watching|see you (in the )?next)")
INTRO_IN, NEW_TRY, SAME, BROKEN, AFTER = 600.0, 15.0, 0.4, 20.0, 90.0


def _scene(us, u):
    return [v["id"] for v in us if u.get("story") and v.get("story") == u["story"]] or [u["id"]]


def _order(kind, group, why, **kw):
    return {"kind": kind, "s": group[0]["s"], "e": group[-1]["e"], "units": [u["id"] for u in group], "why": why, **kw}


def _spoken(us):
    out, used = [], set()
    for i, u in enumerate(us):
        t = plain(u["text"])
        if u["id"] in used:
            continue
        if CUT.search(t) and not NOT.search(t) and "?" not in u["text"]:
            j = i                                              # it means the talk before it, back to a real pause
            while j and us[j]["s"] - us[j - 1]["e"] < BACK_GAP and u["e"] - us[j - 1]["s"] <= BACK_MAX:
                j -= 1
            group = us[j:i + 1]
        elif OFF.search(t):
            group = [u]
            for v in us[i + 1:]:
                if v["s"] - u["s"] > OFF_MAX:
                    break
                group.append(v)
                if ON.search(plain(v["text"])):
                    break
        elif LAPSE.search(t):
            b = us[i + 1]["s"] - 0.3 if i + 1 < len(us) else 0
            a = u["e"] + 0.3
            if b - a >= LAPSE_MIN:
                out.append({"kind": "lapse", "s": round(a, 2), "e": round(b, 2), "units": [u["id"]], "why": "tvůj time lapse",
                            "speed": round(min(20.0, max(2.0, (b - a) / LAPSE_LEN)), 2)})
            continue
        else:
            continue
        used |= {g["id"] for g in group}
        out.append(_order("cut", group, f"tvůj hlasový příkaz: „{u['text'][:60]}“"))
    return out


def _intro(us):
    """Several tries at the greeting: the last one stays. A second greeting is a new try only when the one before was broken
    off or is said again; a co-player saying hello is not."""
    starts = []
    for i, u in enumerate(us):
        if u["s"] - us[0]["s"] > INTRO_IN:
            break
        t = plain(u["text"])
        if COUNTDOWN.search(t) and i + 1 < len(us):
            starts.append(i + 1)
        elif GREET.search(t):
            starts.append(i)
    first = lambda i, j: set(" ".join(plain(u["text"]) for u in us[i:j]).split()[:15])
    tries = []
    for i in sorted(set(starts)):
        if tries:
            j = tries[-1]
            if us[i]["s"] - us[j]["s"] <= NEW_TRY:
                continue
            a, b = first(j, min(j + 3, i)), first(i, i + 3)
            if not (SPOILED.search(" ".join(plain(v["text"]) for v in us[j:i] if us[i]["s"] - v["e"] <= BROKEN)) or a and len(a & b) / len(a) >= SAME):
                continue
        tries.append(i)
    if len(tries) > 1:
        return [_order("cut", us[:tries[-1]], "nepovedený pokus o intro")]
    if tries and tries[0] and us[tries[0]]["s"] - us[0]["s"] <= AFTER:     # setting up the game and the camera: the video starts with the hello
        return [_order("cut", us[:tries[0]], "příprava před přivítáním")]
    return []


def _private(us):
    """Two or more lines about drinking and the like close together: the whole chat goes, not only the line with the word."""
    out, run = [], []
    for u in [u for u in us if PRIVATE.search(plain(u["text"]))] + [None]:
        if u and (not run or u["s"] - run[-1]["e"] <= 90):
            run.append(u)
            continue
        if len(run) >= 2:
            ids = set(_scene(us, run[0]) + _scene(us, run[-1]))
            span = [v for v in us if v["id"] in ids]
            if span[-1]["e"] - span[0]["s"] > 240:
                span = run
            out.append(_order("cut", [v for v in us if span[0]["s"] <= v["s"] <= span[-1]["s"]], "soukromá řeč mimo hru"))
        run = [u] if u else []
    return out


def _keep(us, spoiled=()):
    out = []
    for u in us:
        t = plain(u["text"])
        if PLAN.search(t) and u["s"] - us[0]["s"] <= INTRO_IN:
            out.append({"kind": "keep", "units": _scene(us, u), "why": "říkáš, o čem video bude"})
        m = PROMISE.search(t)
        thing = m and next((w for w in m[5].split() if w not in THIS and len(w) >= 3), None)
        if thing:
            rx = re.compile(r"\b" + re.escape(thing[:4]))
            ids = {i for v in us if u["e"] <= v["s"] <= u["e"] + 180 and rx.search(plain(v["text"])) for i in _scene(us, v)}
            if ids:
                out.append({"kind": "keep", "units": [v["id"] for v in us if v["id"] in ids], "why": f"splněný slib: „{u['text'][:50]}“"})
    hello = next((u for u in us if u["s"] - us[0]["s"] <= INTRO_IN and GREET.search(plain(u["text"])) and u["id"] not in spoiled), None)
    if hello:
        out.append({"kind": "keep", "units": _scene(us, hello), "why": "přivítání diváků"})
    end = [u for u in us if u["s"] >= us[-1]["e"] - 480]
    thanks = [u for u in end if THANKS.search(plain(u["text"]))]
    last = thanks or [u for u in end if BYE.search(plain(u["text"]))]
    if last:
        ids = _scene(us, last[-1])
        out.append({"kind": "keep", "units": ids, "why": "rozloučení"})
        rest = us[max(i for i, u in enumerate(us) if u["id"] in ids) + 1:]
        if thanks and rest and rest[-1]["e"] - rest[0]["s"] <= AFTER:      # what follows is for the editor, not for the viewer
            out.append(_order("cut", rest, "po rozloučení s diváky"))
    return out


def orders(units):
    """[{kind: cut | keep | lapse, units, why, s, e, speed}] for all recordings of a project."""
    out = []
    for take in sorted({u["take"] for u in units}):
        us = sorted((u for u in units if u["take"] == take), key=lambda u: u["s"])
        intro = _intro(us)
        out += _spoken(us) + intro + _private(us) + _keep(us, {i for o in intro for i in o["units"]})
    return out
