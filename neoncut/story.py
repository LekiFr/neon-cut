"""Words → sentences → beats → STORIES (setup … punchline … reaction), scored as a whole and selected whole.
A story is never cut in the middle, so a joke always keeps the context it refers to."""
import re
import unicodedata

import numpy as np

from . import ai

EXCITE = {"vole", "kurva", "pica", "piča", "wow", "haha", "hahaha", "jo", "jooo", "ne", "neee", "bože", "pecka",
          "gg", "zabil", "umřel", "chcípl", "mrtvej", "mrtvý", "šílený", "šílenost", "brutální", "co", "cože",
          "jak", "proč", "kámo", "ty", "fakt", "vyhráli", "vyhrál", "win", "victory", "omg", "what", "no",
          # slovensky
          "kamo", "čo", "čože", "prečo", "ako", "zomrel", "šialený", "šialené", "brutálne", "preboha", "jaj",
          "vyhrali", "vyhral", "debil", "hej", "nie", "nieee", "riti"}
STRONG = re.compile(r"(ty vole|do pr[dř]ele|kurva|to snad ne|ne ne ne|co to bylo|cože|wow|hahaha|to je šílen|"
                    r"zabil jsem|zabil mě|umřel jsem|vyhráli|vyhrál jsem|gg|nevěřím|jak je to možn|já se z toho|"
                    r"do riti|do piče|to snáď nie|čo to bolo|čože|to je šialen|zabil som|zabil ma|zomrel som|"
                    r"vyhrali sme|vyhral som|neverím|ako je to možn|nie nie nie)", re.I)
FILLER = {"ehm", "hm", "hmm", "eh", "no", "jako", "takže", "prostě", "jo", "tak", "dobře", "okej", "ok",
          "ako", "proste", "teda", "vlastne", "dobre", "hej"}
DEP = re.compile(r"^(a |ale |tak |takže |no a |protože |jo |ne,|ne |to |ten |ta |on |ona |oni |tam |tady |"
                 r"počkej|a pak|potom|však|jenže|právě|přesně|hele|"
                 r"počkaj|a potom|veď|lenže|práve|presne|lebo |pretože |hej |tu |no tak)", re.I)
ANSWER = re.compile(r"^(jo|ano|ne|nevím|jasně|přesně|asi|možná|určitě|no jo|hej|áno|nie|neviem|jasné|presne|možno|"
                    r"určite)\b", re.I)
PREMISE = re.compile(r"(dneska|dnes|v tomhle videu|zkusíme|challenge|budeme|cílem|musíme|jdeme|"
                     r"v tomto videu|skúsime|cieľom|ideme)", re.I)
BEAT_GAP, LINK_GAP, STORY_MAX, BEAT_MAX = 3.2, 25.0, 150.0, 40.0


def norm(w):
    w = unicodedata.normalize("NFKD", w.lower())
    return "".join(c for c in w if c.isalnum() or c == " ")


def sentences(words, take):
    out, cur = [], []

    def flush():
        if cur:
            out.append({"id": f"{take}_u{len(out):04d}", "take": take, "s": cur[0]["s"], "e": cur[-1]["e"],
                        "text": " ".join(w["w"] for w in cur).strip(), "words": list(cur),
                        "conf": float(np.mean([w.get("p", 0.8) for w in cur]))})
            cur.clear()

    for w in words:
        if cur and (w["s"] - cur[-1]["e"] > 0.7 or (cur[-1]["w"].endswith((".", "?", "!")) and w["s"] - cur[-1]["e"] > 0.12)
                    or w["e"] - cur[0]["s"] > 14):
            flush()
        cur.append(w)
    flush()
    return out


def features(u, snd):
    toks = [norm(w["w"]) for w in u["words"]]
    i0, i1 = int(u["s"] * 10), max(int(u["s"] * 10) + 1, int(u["e"] * 10))
    exc = snd["excite"][i0:i1] or [0]
    hits = [h for h in snd["hits"] if u["s"] - 1.0 <= h[0] <= u["e"] + 1.5]
    u["exc"] = round(float(np.percentile(exc, 90)), 2)
    u["hits"] = len(hits)
    u["strong"] = bool(STRONG.search(u["text"])) or u["exc"] > 1.2
    u["filler"] = all(t in FILLER for t in toks) or len(toks) == 0
    e_words = sum(t in EXCITE for t in toks)
    u["heur"] = round(float(np.clip(0.25 * min(u["exc"], 2) + 0.12 * min(u["hits"], 4) + 0.12 * min(e_words, 3)
                                    + 0.35 * u["strong"] + 0.1 * ("?" in u["text"]) - 0.3 * u["filler"]
                                    - 0.4 * (u["conf"] < 0.5), -1, 1.5)), 3)


def link_score(a, b):
    """How likely beat B continues beat A (0–1), from language alone."""
    ta, tb = a[-1]["text"], b[0]["text"]
    gap = b[0]["s"] - a[-1]["e"]
    sc = 0.0
    if DEP.search(norm(tb) + " "):
        sc += 0.35
    if ta.rstrip().endswith("?"):
        sc += 0.25 + 0.2 * bool(ANSWER.search(norm(tb)))
    if a[-1]["strong"] and b[0]["strong"]:
        sc += 0.2                                       # reaction chain
    sa = {norm(w["w"])[:5] for u in a[-2:] for w in u["words"] if len(w["w"]) > 3}
    sb = {norm(w["w"])[:5] for w in b[0]["words"] if len(w["w"]) > 3}
    sc += 0.12 * min(3, len(sa & sb))
    sc += 0.2 * max(0.0, 1 - gap / LINK_GAP)
    if PREMISE.search(tb):
        sc -= 0.3
    return float(np.clip(sc, 0, 1))


def text_of(units, limit=900):
    t = "\n".join(f"[{i}] {u['text']}" + (" (výstřely/výbuch)" if u["hits"] >= 2 else "")
                  + (" (křik)" if u["exc"] > 1.2 else "") for i, u in enumerate(units))
    return t if len(t) <= limit else t[: limit // 2] + "\n…\n" + t[-limit // 2:]


SCHEMA = {"type": "object", "properties": {
    "punch": {"type": "integer", "minimum": -1, "maximum": 60},
    "title": {"type": "string", "maxLength": 40},
    "meme": {"type": "string", "enum": ["none", "surprised", "fine", "sad", "harold", "monkey", "disaster", "rollsafe",
                                        "panik", "laughing", "cheers", "badluck", "skeleton", "cinema", "scientist",
                                        "kermit", "gus"]},
    "person": {"type": "string", "maxLength": 40}},
    "required": ["punch", "title", "meme", "person"]}


def build(take, words, snd, project, use_ai):
    """All stories of one take, scored. Returns (units, stories)."""
    units = sentences(words, take)
    for u in units:
        features(u, snd)
    beats, cur = [], []
    for u in units:
        if cur:
            gap = u["s"] - cur[-1]["e"]
            busy = any(cur[-1]["e"] < h[0] < u["s"] for h in snd["hits"])
            if gap > BEAT_GAP and not (busy and gap < 12):
                beats.append(cur); cur = []
        cur.append(u)
    if cur:
        beats.append(cur)
    # non-stop chatter (talking with a teammate) has no 3 s pauses: split long beats at their biggest gap,
    # otherwise 6 minutes become one "story" that never fits the video
    out_b = []
    while beats:
        b = beats.pop(0)
        if len(b) > 1 and b[-1]["e"] - b[0]["s"] > BEAT_MAX:
            k = max(range(1, len(b)), key=lambda i: b[i]["s"] - b[i - 1]["e"] - 0.002 * abs(i - len(b) / 2))
            beats[:0] = [b[:k], b[k:]]
        else:
            out_b.append(b)
    beats = out_b
    # link beats into stories; ask the AI only where language is ambiguous
    stories, cur = [], list(beats[0]) if beats else []
    asked = 0
    for k in range(1, len(beats)):
        a, b = beats[k - 1], beats[k]
        h = link_score(a, b) if b[0]["s"] - a[-1]["e"] <= LINK_GAP else 0.0
        p = h
        if use_ai and 0.25 < h < 0.65:
            lo = ai.yes(f"A:\n{text_of(a[-3:], 400)}\n\nB:\n{text_of(b[:3], 400)}",
                        "Navazuje úsek B přímo na úsek A, takže B bez A nedává smysl nebo není vtipné?")
            p = 0.45 * h + 0.55 * ai.sig(lo)
            asked += 1
            project.progress("ai", 0.3 * k / len(beats), f"Návaznost {k}/{len(beats)}")
        if p >= 0.5 and b[-1]["e"] - cur[0]["s"] <= STORY_MAX:
            cur += b
        else:
            stories.append(cur); cur = list(b)
    if cur:
        stories.append(cur)
    out = []
    for k, us in enumerate(stories):
        sid = f"{take}_s{k:03d}"
        for u in us:
            u["story"] = sid
        out.append(_story(sid, take, us, snd))
    # gameplay-only highlights (fights without talking)
    spans = [(s["s"] - 2, s["e"] + 2) for s in out]
    for k, (a, b, w) in enumerate(snd["action"]):
        if w >= 4 and not any(x < b and a < y for x, y in spans):
            out.append({"id": f"{take}_a{k:03d}", "take": take, "kind": "action", "s": a, "e": b, "units": [],
                        "heur": round(min(1.0, w / 10), 3), "score": round(min(0.8, w / 12), 3), "title": "Akce",
                        "punch": None, "why": f"Přestřelka bez řeči ({w:.0f})", "selected": False})
    # AI rating of whole talk stories (best heuristic candidates first, bounded time)
    talk = sorted([s for s in out if s["kind"] == "talk" and s["dur"] > 1.5], key=lambda s: -s["heur"])
    if use_ai:
        hours = (max(s["e"] for s in out) - min(s["s"] for s in out)) / 3600 if out else 0
        n = min(len(talk), int(np.clip(70 * hours, 70, 220)))   # long streams: the AI judges more stories
        for i, s in enumerate(talk[:n]):
            project.progress("ai", 0.3 + 0.7 * i / max(1, n), f"Hodnotím příběh {i + 1}/{n}: {s['text'][:60]}")
            _rate(s, units)
    out.sort(key=lambda s: s["s"])
    return units, out


def _story(sid, take, us, snd):
    best = max(us, key=lambda u: u["heur"])
    return {"id": sid, "take": take, "kind": "talk", "s": us[0]["s"], "e": us[-1]["e"], "dur": us[-1]["e"] - us[0]["s"],
            "units": [u["id"] for u in us], "text": " ".join(u["text"] for u in us)[:400],
            "heur": round(float(0.6 * best["heur"] + 0.4 * np.mean([u["heur"] for u in us])), 3),
            "score": round(float(0.6 * best["heur"] + 0.4 * np.mean([u["heur"] for u in us])), 3),
            "punch": best["id"] if best["heur"] > 0.3 else None, "title": "", "why": "", "selected": False,
            "premise": bool(PREMISE.search(us[0]["text"]))}


def _rate(s, units):
    us = [u for u in units if u["id"] in s["units"]]
    ctx = "Úsek:\n" + text_of(us)
    keep = ai.yes(ctx, "Nechal by zkušený střihač tento úsek ve finálním zábavném videu?")
    funny = ai.yes(ctx, "Je v úseku vtip, vtipná hláška, komická situace nebo silná reakce?")
    boring = ai.yes(ctx, "Je úsek nudný (čekání, technické řeči, nesrozumitelné mumlání)?")
    j = ai.json_ask(ctx, "Najdi pointu: index věty [n] s pointou nebo vrcholem (-1 když žádná). "
                         "Dej krátký název úseku (max 5 slov, v jazyce videa – česky, nebo slovensky). Vyber reakční meme, které by střihač dal hned "
                         "po pointě (none když se nehodí). person = konkrétní jméno něčeho, co existuje i ve skutečnosti a o čem hráč "
                         "mluví: osoba, filmová postava, značka a model auta, typ zbraně, zvíře, místo, značka (jinak prázdné; "
                         "ne obecné slovo jako auto nebo pistole, ne jméno kamaráda).", SCHEMA)
    a = 0.45 * ai.sig(keep) + 0.4 * ai.sig(funny) + 0.15 * (1 - ai.sig(boring))
    s["ai"] = round(a, 3)
    s["score"] = round(0.4 * s["heur"] + 0.6 * a, 3)
    s["title"] = (j.get("title") or "").strip()
    s["why"] = f"AI {a * 100:.0f} · vtip {ai.sig(funny) * 100:.0f} % · nuda {ai.sig(boring) * 100:.0f} %"
    pi = j.get("punch", -1)
    if isinstance(pi, int) and 0 <= pi < len(us):
        s["punch"] = us[pi]["id"]
        us[pi]["strong"] = True
        s["funny"] = round(ai.sig(funny), 3)          # memes are decided later in memes(), with the picture too
    person = (j.get("person") or "").strip()
    said = {norm(w["w"])[:5] for u in us for w in u["words"]}
    # a proper name (capital or a digit: "Shakira", "AK-47") the player really said – not an AI guess
    if person and re.search(r"[A-ZÁ-Ž0-9]", person) and any(norm(t)[:5] in said for t in person.split() if len(t) > 2):
        hit = next((u for u in us if any(norm(t)[:5] in norm(u["text"]) for t in person.split() if len(t) > 2)), None)
        if hit:
            hit["mention"] = person


MEANING = {   # what each reaction meme says – the AI must match the situation, not just "something funny"
    "surprised": "někdo je šokovaný něčím, co se dalo úplně čekat",
    "fine": "všechno se hroutí nebo hoří a hráč předstírá, že je v pohodě",
    "sad": "hráč je sám, opuštěný, nemá nic a smutně čeká",
    "harold": "hráč se snaží usmívat, i když ho situace bolí",
    "monkey": "trapná chvíle, hráč byl přistižen a nervózně uhýbá",
    "disaster": "hráč způsobil katastrofu nebo zničil ostatní a je s tím spokojený, škodolibost",
    "rollsafe": "‚geniální‘ nápad, který je ve skutečnosti hloupý",
    "panik": "situace se otočí: panika → úleva → zase panika",
    "laughing": "hráč se někomu vysmívá nebo se směje cizí smůle",
    "cheers": "oslava úspěchu: povedený kill, výhra, dobrá hra",
    "badluck": "smůla: hned po něčem dobrém přijde něco špatného, třeba smrt",
    "skeleton": "nekonečné čekání, nic se neděje",
    "cinema": "epický, dokonalý moment – povedená akce jako z filmu",
    "scientist": "hráč se chlubí, jak je chytrý nebo co všechno ví",
    "kermit": "pokušení udělat něco zlého, zlý nápad",
    "gus": "hráč se vytahuje, že je o třídu lepší než ostatní",
    "where": "hráč hledá nepřítele nebo něco, co zmizelo – kde to je?",
    "megamind": "hráč se plíží a potají někoho sleduje",
    "seagull": "hráč se nadechuje k výbuchu vzteku",
    "squidward": "hráč jen kouká z povzdálí, jak se ostatní baví (divák, spectate)",
    "terminator": "hráč se schovává před silnějším nepřítelem",
    "reaper": "blíží se jistá smrt (zóna, nepřítel) a hráč to tuší",
    "bikefall": "hráč si to pokazil úplně sám",
    "trophy": "zase žádná výhra – tady by byl pohár, kdyby nějaký byl",
    "captain": "hráč přebírá vedení / ukradl něco jinému",
    "pooh": "upgrade: lepší, nóbl verze věci (lepší zbraň, skin)",
    "cmon": "čekání, až se konečně něco stane",
}


# event → memes that can mean it. Words (Czech + gamer English) or big on-screen text decide the event;
# the AI only picks among these memes and checks the fit. No event → no meme.
EVENTS = {
    "kill": (r"zabil(a)? (jsem|jsme)|sejmul|dorazil|zmasakr|demis|knock|eliminac|vyvraždil|vystřílel|"
             r"(dva|dvě|tři|čtyř\w*|pět|\d+) lid|headshot|one ?shot|dal jsem ho|mám ho|je dole|sundal|knocknul jsem|"
             r"zabil som|zabili sme|dal som ho|zostrelil som|zložil som|odpravil|(dvoch|troch|štyroch|\d+) ľud", r"ELIMINATED (?!BY)[A-Z]|KNOCKED (?!BY|DOWN BY)[A-Z]|ELIMINATION",
             ["cinema", "cheers", "gus", "disaster"]),
    "death": (r"umřel|umřu|zabil mě|zabili mě|sejmul(i)? mě|vybombil|chcípl|jsem mrtv|jsem dead|knocknul mě|"
              r"to je konec|game over|zase jsem|zomrel|zomriem|zabil ma|zabili ma|zostrelil(i)? ma|som mŕtv|je koniec|"
              r"zase som", r"ELIMINATED BY|YOU PLACED|SPECTATING|YOU HAVE FALLEN",
              ["fine", "badluck", "harold", "sad", "trophy", "bikefall"]),
    "surprise": (r"cože|\bwhat\b|\bwait\b|co to bylo|ani nevím|to snad ne|to není možný|jak jako|čože|čo to bolo|ani neviem|"
                 r"to snáď nie|to nie je možné|ako akože",
                 None, ["surprised", "panik", "monkey"]),
    "search": (r"kde je|kde jsou|kam (šel|zmizel|utekl)|nevidím (ho|je)|kdo (to )?střílí|kde sú|kam (išiel|zmizol|ušiel)|"
               r"nevidím (ho|ich)|kto (to )?strieľa", None, ["where", "megamind"]),
    "win": (r"vyhráli|vyhrál jsem|victory|první místo|jsme první|máme win|dali jsme win|vyhrali sme|vyhral som|"
            r"prvé miesto|sme prví", r"VICTORY|#1\b", ["cheers", "cinema", "captain"]),
    "wait": (r"čekám|čekat|furt nic|pořád nic|nekonečn|nuda|spectat|koukám|čakám|čakať|stále nič|pozerám", r"SPECTATING", ["skeleton", "sad", "squidward", "cmon"]),
    "brag": (r"jsem (nejlepší|pro|bůh)|\bez\b|easy|lepší než|nejlepší hráč|ty to neumíš|som (najlepší|pro|boh)|lepší ako|"
             r"najlepší hráč|ty to nevieš", None, ["gus", "scientist"]),
    "plan": (r"mám (plán|nápad)|dobrej nápad|geniální|chytrý|vím, co dělám|dobrý nápad|geniálne|viem, čo robím", None, ["rollsafe", "scientist", "kermit"]),
    "laugh": (r"\bhaha|\bchacha|směju|to je k smíchu|lol\b|smejem|na smiech", None, ["laughing"]),
    "scared": (r"bojím|\bpomoc\b|uteč|utíkej|je za mnou|jdou po mně|jsou všude|schovej|zóna|bež|idú po mne|sú všade|"
               r"schovaj", None,
               ["panik", "surprised", "terminator", "reaper"]),
    "loot": (r"legendár|mythic|mýtick|zlat[áýé]|\bgold|nejlepší zbraň|jackpot|to je síla|najlepšia zbraň|to je sila", None, ["cheers", "cinema", "pooh"]),
    "noob": (r"\bnoob|\bbot\b|botík|blbec|idiot|neumí|je špatn|debil|nevie hrať|je zl[ýá]", None, ["laughing", "gus", "disaster"]),
    "fail": (r"\bfail|to se nepovedlo|minul|netrefil|spadl jsem|kurva|do prdele|prdel|nepodarilo|netrafil|spadol som|"
             r"do riti|do piče", None,
             ["fine", "harold", "monkey", "badluck", "seagull", "bikefall"]),
}


EVENT_Q = {"kill": "Hráč právě teď zabil nebo porazil nepřítele.", "death": "Hráč právě teď umřel nebo prohrál.",
           "surprise": "Hráče právě teď něco nečekaného překvapilo nebo šokovalo.",
           "search": "Hráč marně hledá něco, co zmizelo nebo co nemůže najít.",
           "win": "Hráč právě teď vyhrál.", "wait": "Hráč si stěžuje, že musí nekonečně dlouho čekat.",
           "brag": "Hráč se vytahuje, jak je dobrý.", "plan": "Hráč má chytrácký nápad, který je ve skutečnosti hloupý.",
           "laugh": "Hráč se něčemu směje.", "scared": "Hráč se právě teď něčeho bojí nebo před něčím utíká.",
           "loot": "Hráč právě teď našel vzácnou kořist.", "noob": "Hráč se posmívá někomu, že neumí hrát.",
           "fail": "Hráči se právě teď něco nepovedlo a štve ho to."}


def events_of(text):
    return [k for k, (w, _, _) in EVENTS.items() if re.search(w, text, re.I)]


def memes(stories, units, takes, snd, project, frames_dir, lib=None):
    """Reaction memes only where something actually happens: an event recognised from the words or from the
    big on-screen text (vision model), then the AI picks the meme whose meaning fits, out of that event's
    memes only, and must confirm the fit. Most moments get none."""
    from . import media, memecat
    from .assets import video_memes
    cat = memecat.entries((lib or {}).get("images", []))      # ~200 more reaction templates from the asset pack
    vids = {"vid:" + v["title"]: v for v in video_memes(lib or {})}
    pos = {u["id"]: i for i, u in enumerate(units)}
    rx = {k: (re.compile(w, re.I), re.compile(v) if v else None, m) for k, (w, v, m) in EVENTS.items()}
    for u in units:
        u.pop("meme", None)
        u.pop("events", None)
    path = {t["id"]: t["path"] for t in takes}
    sel_units = {x: s for s in stories if s["kind"] == "talk" and s["score"] >= 0.3 for x in s["units"]}
    cands = [u for u in units if u["id"] in sel_units and any(r[0].search(u["text"]) for r in rx.values())]
    if True:                            # plus every story's punchline: the AI names its event (or none)
        for s in stories:
            if s["kind"] == "talk" and s["score"] >= 0.45 and s.get("punch"):
                pu = next(u for u in units if u["id"] == s["punch"])
                if pu not in cands:
                    cands.append(pu)
    cands = sorted(cands, key=lambda u: -sel_units[u["id"]]["score"])[:80]
    by_id = {u["id"]: u for u in units}
    frames_dir.mkdir(exist_ok=True)
    # what is on screen: described by the fast model (cached from earlier runs) – the big model reading every frame
    # was the slowest part of the whole meme step on an 8 GB PC
    scenes = {}
    if ai.mmproj():
        for i, u in enumerate(cands):
            project.progress("ai", 0.3 * i / max(1, len(cands)), f"Memy: obraz {i + 1}/{len(cands)}")
            s = sel_units[u["id"]]
            frame = frames_dir / f"{s['id']}_{u['e']:.1f}.jpg"
            if not frame.exists():
                media.thumbnail(path[s["take"]], u["e"] + 0.4, str(frame), 512)
            scenes[u["id"]] = ai.describe(frame) if frame.exists() else ""
    if cands and ai.model("smart") != ai.model("main"):        # few questions here: the bigger model is worth it
        project.log("Memy posuzuje větší AI model (přesnější).")
        if not ai.start(project.log, "smart"):
            ai.start(project.log)
    placed = 0
    for i, u in enumerate(cands):
        project.progress("ai", 0.3 + 0.7 * i / max(1, len(cands)), f"Memy {i + 1}/{len(cands)}: {u['text'][:50]}")
        s = sel_units[u["id"]]
        scene = scenes.get(u["id"], "")
        events = [k for k, (w, v, _) in rx.items() if w.search(u["text"]) or (v and scene and v.search(scene))]
        if {"kill", "death"} <= set(events):            # "zabil mě" vs "zabil jsem": contradiction → no meme
            events = [e for e in events if e not in ("kill", "death")]
        if not events and u["id"] != s.get("punch"):
            continue
        # Is this a moment at all? A keyword is not ("Super, geniálne" ≠ a genius plan). On 76 hand-labelled
        # moments the keyword alone was right 26 % of the time; these two questions + story score: 56 %.
        i0 = pos[u["id"]]
        mom = (f"Před tím: {' '.join(x['text'] for x in units[max(0, i0 - 3):i0])[-260:]}\nMOMENT: „{u['text'][:240]}“"
               f"\nPotom: {' '.join(x['text'] for x in units[i0 + 1:i0 + 2])[:100]}")
        if not events:                                  # a punchline with no keyword: what kind of moment is it?
            ev = ai.json_ask(mom, "Jaká událost je MOMENT? " + ", ".join(f"{k}" for k in EVENTS) + ", nebo none.",
                             {"type": "object", "properties": {"e": {"type": "string", "enum": list(EVENTS) + ["none"]}},
                              "required": ["e"]}, 16).get("e")
            if ev not in EVENTS:
                continue
            events = [ev]
        real = ai.yes(mom, "Platí o MOMENTU toto? " + EVENT_Q[events[0]])        # did that really happen?
        strong = ai.yes(mom, "Je MOMENT silná reakce, vtipná hláška nebo nečekaný zvrat?") + \
            ai.yes(mom, "Je v MOMENTU slyšet silná emoce (vztek, šok, radost, strach)?") + 10 * s["score"]
        m = ai.model(ai._kind)
        if m and "E4B" in m.name:
            # E4B, measured on the same 76 moments: + "did it really happen" → AUC 0.87 (E2B 0.79); its thresholds
            # (7.6 / 9.5 / 11.8 = 47 / 68 / 83 % right) mapped onto the style gates made for E2B (4.3 / 5.5 / 8.0)
            strong = float(np.interp(strong + real, [-40, 7.6, 9.5, 11.8, 40], [-40, 4.3, 5.5, 8.0, 40]))
        elif u["id"] == s.get("punch") and real < 0:    # E2B: a named punchline must at least be true
            continue
        if strong < 4.3:                                # the lowest style gate (Hyper); each style filters in timeline
            continue
        u["events"] = events
        events = events[:1]                             # memes of the main event only (no cheers on a death)
        allowed = list(dict.fromkeys(m for k in events for m in rx[k][2]))
        extra = sorted((t for t, (_, ev, _) in cat.items() if set(ev) & set(events)), key=lambda t: hash((t, u["id"])) % 997)
        allowed += [k for k, v in vids.items() if events[0] in v["events"]]
        allowed += [t for t in extra if t not in allowed][:max(0, 18 - len(allowed))]   # keeps the prompt small
        us = [by_id[x] for x in s["units"]]
        hits = sum(1 for h in snd[s["take"]]["hits"] if u["s"] - 3 < h[0] < u["e"] + 2)
        ctx = ("Úsek:\n" + text_of(us) + f"\n\nMoment: {u['text']}\nUdálost: {', '.join(events)}"
               f"\nHlas: {'křik / vzrušení' if u['exc'] > 1.2 else 'normální'}"
               f"\nZvuk hry: {'střelba / výbuchy' if hits >= 2 else 'klid'}"
               + (f"\nObraz (EN): {scene}" if scene else ""))
        mean = {k: MEANING.get(k) or (vids[k]["mean"] if k in vids else cat[k][2]) for k in allowed}
        def pick(keys):
            if not keys:
                return None, 0
            k = ai.json_ask("Reakční memy (klíč: význam):\n" + "\n".join(f"{k}: {mean[k]}" for k in keys) + "\n\n" + ctx,
                            "Vyber meme, jehož význam nejlépe sedí na tento moment.",
                            {"type": "object", "properties": {"meme": {"type": "string", "enum": keys}},
                             "required": ["meme"]}, 20).get("meme")
            fit = ai.sig(ai.yes(ctx, f"Sedí na tento moment meme, které znamená: {mean[k]}?")) if k in keys else 0
            return (k, fit) if fit >= 0.25 else (None, 0)
        key, fit = pick(allowed)
        if key:
            u["meme"], u["meme_score"], u["meme_strength"] = key, round(fit, 3), round(strong, 2)
            if key in vids:     # a video meme needs a pause after the line; a picture as the fallback
                u["meme_alt"] = pick([k for k in allowed if k not in vids])[0]
            placed += 1
    project.log(f"Memy: {placed} kandidátů na meme, {sum(1 for u in units if u.get('events'))} momentů s událostí (kill, smrt, překvapení…) z {len(cands)} kandidátů"
                + (", AI viděla i obraz." if ai.mmproj() else "."))


from creative.stories import KEEP_RATIO


def select(stories, units, opts, style, total):
    """Which stories make the video and the cold-open hook: decided by the creative brain."""
    from creative.stories import plan_stories
    from creative.commands import find
    by_id = {u["id"]: u for u in units}
    cmds = find(units)                                  # the author's own "tohle vystřihni" / "mimo záznam" / "time lapse"
    cut = {i for c in cmds if c["kind"] == "cut" for i in c["units"]}
    from . import critic                               # the AI's second opinion, stored in the analysis
    for s in stories:
        if s["id"] in critic.private_ids(stories):
            cut |= set(s["units"])
    must = {i for c in cmds if c["kind"] == "keep" for i in c["units"]} - cut   # the intro's plan, an announced rate
    must |= {i for s in stories if critic.plan(s) for i in s["units"]} - cut
    pairs = {s["critic"]["payoff_of"] for s in stories if s.get("critic", {}).get("payoff_of")} | \
        {s["id"] for s in stories if s.get("critic", {}).get("payoff_of")}
    must |= {i for s in stories if s["id"] in pairs for i in s["units"]} - cut   # promise + its payoff: a whole little story
    must |= {i for s in stories if s.get("dej") for i in s["units"]} - cut    # the story of the recording: its skeleton (dej.py)
    for u in units:
        u["cmd_cut"] = u["id"] in cut
        u["cut_why"] = next((("soukromá řeč mimo hru" if c["said"] == "soukromé řeči" else
                              "nepovedený pokus o intro" if c["said"].startswith("intro") else
                              f"tvůj hlasový příkaz: „{c['said'][:60]}“") for c in cmds if c["kind"] == "cut" and u["id"] in c["units"]), None)
        u.pop("lapse", None)
    for c in cmds:
        if c["kind"] == "lapse":
            by_id[c["units"][0]]["lapse"] = [c["s"], c["e"], c["speed"]]
    target = [opts["target_minutes"] * 60]

    def run():
        return plan_stories({
            "target": target[0], "keep": style["keep"], "auto_top": style.get("auto_top"), "cold_open": bool(opts["cold_open"]),
            "stories": [{k: s.get(k) for k in ("id", "kind", "s", "e", "score", "premise", "title")} | {"punch": bool(s["punch"])}
                        | {"score": _worth(s, by_id)}                       # logistics −, real fun +, a sure meme moment +
                        | {"hook_score": _worth(s, by_id)}                  # a forced story is no teaser
                        | ({"score": max(s["score"], 1.0), "must": True} if must & set(s["units"]) else {})
                        | {"hook_words": _hook_words(s, by_id)}
                        for s in stories if not all(i in cut for i in s["units"])]})
    plan = run()
    chosen = set(plan["selected"])
    need = {i for s in stories if s["id"] in chosen and s.get("critic", {}).get("needs") not in (None, *chosen)
            for x in stories if x["id"] == s["critic"]["needs"] for i in x["units"]} - cut
    if need:                                           # a story the viewer only gets with the one before: both
        must |= need
        plan = run()
        chosen = set(plan["selected"])
    br = _bridges(stories, chosen, cut)                # scenes, not snippets: what lies between two close stories
    if br and target[0]:                               # a set length: the bridges count in it
        S = {s["id"]: s for s in stories}
        target[0] = max(60.0, target[0] - sum(S[i]["e"] - S[i]["s"] for i in br) * KEEP_RATIO)
        plan = run()
        chosen = set(plan["selected"])
        br = _bridges(stories, chosen, cut)
    chosen |= br
    for s in stories:
        s["selected"] = s["id"] in chosen
        s["brain"] = plan["why"].get(s["id"], "") or ("spojuje scénu" if s["id"] in chosen else "")
        if s.get("dej") and s["id"] in chosen:
            s["brain"] = f"kostra děje ({s['dej']['role']}): {s['dej']['co']}"
    for s in stories:
        _trim(s, by_id)
    for i in cut:
        by_id[i]["selected"] = False
    hook = next((s for s in stories if s["id"] == plan["hook"] and s["punch"] not in cut), None)
    for u in units:
        u["hook"] = False
    if hook:
        by_id[hook["punch"]]["hook"] = True
    return hook


MEME_BONUS = 0.05       # a story with a moment the AI is sure a meme fits is a strong reaction, whatever 'fun' says
                        # (SMii7Y: "face full of a jaw" → Surprised Joey 0.76 / 11.7, but 'fun' −3.4)


def _worth(s, by_id):
    from . import critic
    from creative.producer import SURE_FIT, SURE_STRENGTH
    sure = any(by_id[i].get("meme") and by_id[i].get("meme_score", 0) >= SURE_FIT and by_id[i].get("meme_strength", 0) >= SURE_STRENGTH
               for i in s["units"] if i in by_id)
    fun = critic.fun_plus(s)
    return s["score"] - critic.dull_minus(s) + (max(0.0, fun) + MEME_BONUS if sure else fun)


ROLE_CZ = {"úvod": "Úvod", "zlom": "Zlom děje", "vrchol": "Vrchol", "konec": "Konec"}


def _brief(s, us, role):
    """The creative brain's brief for NEON CUT on one scene: what it is for and what to do with it."""
    from creative.gags import TYPES
    want = {"úvod": "představit hru a situaci, nic nezkracovat na úkor srozumitelnosti",
            "zlom": "ukázat posun děje: " + ((s.get("dej") or {}).get("co") or ""), "vrchol": "vyvrcholení: plné napětí, nic nespěchat",
            "konec": "dovést děj ke konci a rozloučení", "spojka": "jen propojit scény, krátce",
            "moment": "pointa: rychle k ní, pak nechat dojít reakci"}.get(role, "")
    out = [want]
    p = next((u for u in us if u["id"] == s.get("punch")), None)
    if p:
        out.append(f"pointa na „{p['text'][:60]}“")
    for u in us:
        if u.get("gag"):
            out.append(f"vtip ({TYPES[u['gag']]}) na „{u['text'][:50]}“")
        if u.get("meme"):
            out.append(f"meme {u['meme']} na „{u['text'][:40]}“")
    return " · ".join(x for x in out if x)


def answer(scenar_, tl, talk_items, fps=30):
    """NEON CUT's answer to each scene's brief, after the cut: how long it is in the video, what it did, what did not
    work and why (from the talk of the two brains). Written into scenar["sceny"][i]["odpoved"]."""
    clips = tl.get("clips", [])
    span = {}
    for c in clips:
        a, b = c["start"] / fps, (c["start"] + c["frames"]) / fps
        x = span.setdefault(c["story"], {"a": a, "b": b, "clips": 0, "zoom": 0})
        x["a"], x["b"], x["clips"] = min(x["a"], a), max(x["b"], b), x["clips"] + 1
        x["zoom"] += len(c.get("motion", {}).get("punch", [])) + len(c.get("motion", {}).get("focus", []))
    where = lambda t: next((c["story"] for c in clips if c["start"] / fps <= t < (c["start"] + c["frames"]) / fps), None)
    did, bad = {}, {}
    for it in talk_items:
        sid = where(it.get("t", -1))
        if not sid or it["op"] == "proč":
            continue
        name = (it.get("final") or {}).get("asset") or ""
        if it["status"] == "done":
            did.setdefault(sid, []).append(f"{it['op']} {name}".strip())
        elif it["status"] in ("dropped", "unresolved"):
            bad.setdefault(sid, []).append(f"{it['op']} {name}: {it['talk'][-1][1] if it.get('talk') else ''}".strip())
    for sc in scenar_.get("sceny", []):
        x = span.get(sc["id"])
        sc["odpoved"] = {"ve_videu": round(x["a"], 1), "delka": round(x["b"] - x["a"], 1), "zaberu": x["clips"], "zoomu": x["zoom"],
                         "udelal": did.get(sc["id"], []), "neslo": bad.get(sc["id"], [])} if x else {"chybi": "ve střihu není"}
    return scenar_


def scenar(stories, units, dej_res=None):
    """The creative brain's script for NEON CUT (the contract of 4.0): what the video is about, the scenes in order
    with their role and why, and what was thrown out and why. Built from the selection; shown to the user."""
    from . import critic
    by_take = (dej_res or {})
    o_cem = next((r.get("pribeh") for r in by_take.values() if r.get("pribeh")), {}) or {}
    priv = critic.private_ids(stories)
    sc, out = [], []
    for s in sorted(stories, key=lambda s: (s["take"], s["s"])):
        us = [u for u in units if u.get("story") == s["id"]]
        text = (s.get("text") or s.get("title") or "")[:160]
        if s["selected"]:
            role = (s.get("dej") or {}).get("role") or ("spojka" if s.get("brain") == "spojuje scénu" else "moment")
            sc.append({"id": s["id"], "s": s["s"], "e": s["e"], "role": role, "proc": s.get("brain") or "", "text": text,
                       "zadani": _brief(s, us, role)})
            continue
        if us and all(u.get("cmd_cut") for u in us):
            continue                                   # listed with the cut pieces below
        why = ("soukromá řeč mimo hru" if s["id"] in priv
               else "nuda pro diváka, který hru nezná" if (s.get("critic") or {}).get("dull", -9) > -1.0 and s["score"] >= 0.6
               else None)
        if why:
            out.append({"id": s["id"], "s": s["s"], "e": s["e"], "proc": why, "text": text})
    run = []                                           # every piece cut by a command / the private-talk rule
    for u in sorted(units, key=lambda u: (u["take"], u["s"])) + [None]:
        if u and u.get("cmd_cut") and (not run or (u["take"] == run[-1]["take"] and u.get("cut_why") == run[-1].get("cut_why")
                                                    and u["s"] - run[-1]["e"] < 20)):
            run.append(u)
            continue
        if run:
            out.append({"id": run[0].get("story"), "s": run[0]["s"], "e": run[-1]["e"],
                        "proc": run[0].get("cut_why") or "tvůj hlasový příkaz", "text": " ".join(x["text"] for x in run)[:160]})
        run = [u] if u and u.get("cmd_cut") else []
    out.sort(key=lambda x: x["s"])
    return {"o_cem": o_cem, "sceny": sc, "vyhozeno": out,
            "minut": round(sum(x["e"] - x["s"] for x in sc) * 0.78 / 60, 1)}


SCENE_GAP, BRIDGE_MAX = 45.0, 40.0   # two chosen stories ≤ 45 s apart in the recording: the ≤ 40 s between them stays


def _bridges(stories, chosen, cut):
    """Stories that join two close chosen ones into one scene (the user: "nakouskované, nevím jak se tam dostali")."""
    ss = sorted(stories, key=lambda s: (s["take"], s["s"]))
    ch = [s for s in ss if s["id"] in chosen]
    out = set()
    for a, b in zip(ch, ch[1:]):
        if a["take"] != b["take"] or b["s"] - a["e"] > SCENE_GAP:
            continue
        mid = [x for x in ss if x["take"] == a["take"] and a["e"] <= x["s"] and x["e"] <= b["s"] and x["id"] not in chosen]
        if mid and sum(x["e"] - x["s"] for x in mid) <= BRIDGE_MAX and not any(set(x["units"]) & cut for x in mid):
            out |= {x["id"] for x in mid}
    return out


def _hook_words(s, by_id):
    """Words the teaser would say: the punchline and the line before it if it is close (as Editor.cut builds it)."""
    if not s.get("punch") or s["punch"] not in by_id:
        return 0
    u, us = by_id[s["punch"]], [by_id[i] for i in s["units"] if i in by_id]
    k = next((i for i, x in enumerate(us) if x["id"] == u["id"]), 0)
    prev = us[k - 1] if k > 0 and u["e"] - us[k - 1]["s"] < 7 else None
    return len(u["words"]) + (len(prev["words"]) if prev else 0)


def _trim(s, by_id):
    """Inside a story drop only what never breaks continuity: leading filler and retakes."""
    us = [by_id[i] for i in s["units"]]
    for u in us:
        u["selected"] = s["selected"]
    if not s["selected"]:
        return
    for u in us:
        if u["filler"]:
            u["selected"] = False
        else:
            break
    for a, b in zip(us, us[1:]):
        ta, tb = norm(a["text"]).split(), norm(b["text"]).split()
        if len(ta) >= 3 and len(set(ta) & set(tb)) / len(set(ta)) > 0.7 and b["s"] - a["e"] < 6:
            a["selected"] = False                          # retake: keep the later, better try
    if s["punch"]:
        pi = s["units"].index(s["punch"])
        tail = [u for u in us[pi + 1:] if u["selected"]]
        cut = False
        for u in tail[2:]:                             # reactions: keep two, then only what still refers back
            cut = cut or not DEP.search(norm(u["text"]) + " ")
            u["selected"] = not cut


if __name__ == "__main__":       # self-check
    S = lambda i, a, e: {"id": i, "take": "t", "s": a, "e": e, "units": [i]}
    st = [S("a", 0, 20), S("b", 25, 40), S("c", 50, 60), S("d", 300, 320), S("e", 330, 400), S("f", 410, 430)]
    assert _bridges(st, {"a", "c", "d", "f"}, set()) == {"b"}      # e (70 s) is too long to be a bridge
    assert _bridges(st, {"a", "c"}, {"b"}) == set()                 # a cut never comes back as a bridge
    for x in st:
        x.update(selected=x["id"] in ("a", "d"), score=0.7, text=x["id"], dej={"role": "úvod", "co": "hra"} if x["id"] == "a" else None)
    sc = scenar(st, [{"id": "b1", "story": "b", "take": "t", "s": 26, "e": 30, "text": "b", "cmd_cut": True, "cut_why": "soukromá řeč mimo hru"}],
                {"t": {"pribeh": {"hra": "X"}}})
    assert [x["role"] for x in sc["sceny"]] == ["úvod", "moment"] and sc["vyhozeno"][0]["proc"] == "soukromá řeč mimo hru" \
        and sc["o_cem"]["hra"] == "X", sc
    print("story ok")
