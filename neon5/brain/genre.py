"""What kind of game it is and the mood of the whole video that follows from it. Liveliness tells the good parts of a loud co-op comedy
(measured on SMii7Y); in a horror or a story the quiet is the tension and the plot, so there it weighs less, pauses are longer and effects
fewer. The music belongs to the game too: before, a calm moment got a calm or a funny tune in every game, a horror as well.

Measured on human cuts: the liveliness of akce, komedie, horor, simulator and survival (22 streams: anything from 1.8 to 4 does the same).
shortcut: the rest is an editor's judgement, for a story all of it, until there are pairs for them."""
import re
from collections import Counter
from pathlib import Path

from . import llm, picture
from .scenes import plain

# lively: weight of the liveliness in the choice; pause: × length of the pauses left in;
# gap: s of play between two sentences that stays; fx: × zooms, sounds, shakes and memes; hold: s of a conversation that stay together;
# still=0: silence is the tension, none is cut out; music: what plays in a calm moment (more of them take turns), in a fight, after a joke
GENRES = {
    "akce": dict(label="Akce, střílečka, závody", lively=4.0, pause=1.0, gap=0, fx=1.0, music=(("hype", "chill"), "hype", "funny"),
                 mood="Energická nálada: rychlý střih podle reakcí a hudba s tahem."),
    "komedie": dict(label="Komedie, hraní s kamarády", lively=4.0, pause=1.0, gap=0, fx=1.0, music=(("funny", "chill"), "hype", "funny"),
                    mood="Veselá nálada: střih podle smíchu a reakcí, hravá hudba, vtipy."),
    "survival": dict(label="Survival, stavění", lively=3.0, pause=1.1, gap=4, fx=0.7, music=(("chill", "funny"), "hype", "funny"),
                     mood="Dobrodružná nálada: zůstává i klidnější hraní, hudba je klidná a v boji přidá."),
    "simulator": dict(label="Simulátor, strategie", lively=2.5, pause=1.1, gap=4, fx=0.7, music=(("chill", "funny"), "hype", "funny"),
                      mood="Pohodová nálada: delší záběry z práce, klidná hudba, méně efektů."),
    "horor": dict(label="Horor", lively=1.8, pause=1.4, gap=8, fx=0.5, still=0, music=(("tense",), "tense", "tense"),
                  mood="Napjatá nálada: ticho zůstává, hudba je temná, efektů je málo."),
    "pribeh": dict(label="Příběhová hra", lively=0.2, pause=1.4, gap=12, fx=0.4, hold=45, still=0, films=True, music=(("chill", "sad"), "tense", "chill"),
                   mood="Filmová nálada: cutscény, rozhovory a ticho zůstávají celé, hudba je klidná, efektů je nejméně."),
}
# a game nobody knows: never louder, faster or fuller of effects than this
CAREFUL = dict(lively=2.5, gap=6, fx=0.7, still=2.0, music=(("chill", "funny"), "hype", "funny"))
GAMES = {
    "horor": r"phasmophobia|resident evil|outlast|amnesia|silent hill|dead by daylight|dbd\b|poppy playtime|five nights|\bfnaf|visage|exit 8|backrooms|alien isolation|"
             r"the mortuary|granny\b|sons of the forest|monochrome|slender|little nightmares|dead space|layers of fear|fears to fathom|\bbendy\b|hello neighbor|"
             r"choo.?choo charles|\bdevour\b|demonologist|iron lung|still wakes the deep|dark deception|garten of banban|cry of fear|the evil within|signalis|darkwood",
    "survival": r"7 ?days? to d.?[ie]e?|\b7 ?dtd|seven days|minecraft|\brust\b|\bark\b|valheim|the forest|subnautica|project zomboid|dayz|terraria|satisfactory|factorio|"
                r"raft\b|grounded\b|enshrouded|palworld|once human|no man.?s sky|green hell|conan exiles|v rising|core keeper|don.?t starve|astroneer|abiotic factor|"
                r"the long dark|stranded deep|dune.? awakening|planet crafter|medieval dynasty|windrose",
    "simulator": r"simul[aá]tor|euro truck|\bets ?2|farming|powerwash|viscera cleanup|house flipper|car mechanic|supermarket|cities skylines|"
                 r"planet (coaster|zoo)|tycoon|\bthe sims|\bsims ?4|fishing|job sim|schedule (i|1)\b|snowrunner|beamng|stardew|animal crossing|two point|playrooms|"
                 r"bloons|\bcivilization\b|age of empires|crusader kings|clash (royale|of clans)|plants vs|potato please|digging a hole",
    "pribeh": r"cyberpunk|last of us|\btlou|red dead|\brdr|god of war|uncharted|detroit|witcher|zakl[ií]na[cč]|baldur|life is strange|a plague tale|hellblade|kingdom come|"
              r"horizon (zero|forb)|assassin|\bmafia|metro (exodus|2033|last)|death stranding|alan wake|spider-?man|hogwarts|firewatch|heavy rain|until dawn|"
              r"walking dead|ghost of (tsushima|yotei)|clair obscur|expedition 33|starfield|fallout|skyrim|mass effect|tomb raider|a way out|disco elysium|days gone|"
              r"bioshock|half.?life|indiana jones|the quarry|beyond two souls|final fantasy",
    "komedie": r"lethal company|\br\.?e\.?p\.?o\b|content warning|fat chance|among us|gang beasts|human:? fall|peak\b|goat sim|overcooked|pummel party|roblox|fall guys|garry|"
               r"golf with|party animals|chained together|bigfoot|sledding|crab game|stick fight|chicken horse|mario (party|kart)|jackbox|goose goose duck|getting over it|"
               r"only up|baby steps|untitled goose|octodad|surgeon sim|it takes two|split fiction|mage arena",
    "akce": r"fortnite|call of duty|warzone|\bcs ?(2|go)\b|counter.?strike|valorant|apex|battlefield|\bgta\b|grand theft|vice city|helldivers|doom\b|overwatch|\bpubg|\bhalo\b|"
            r"destiny|elden ring|dark souls|left 4 dead|dying light|tarkov|rainbow six|the finals|marvel rivals|arc raiders|black ops|modern warfare|ready or not|"
            r"league of legends|\bdota|world of tanks|war thunder|sekiro|black myth|monster hunter|cuphead|hollow knight|silksong|meat boy|geometry dash|brawl stars|"
            r"vampire survivors|zombie survivors|\bhades\b|rocket league|need for speed|\bnfs\b|\bf1 ?2\d|gran turismo|forza|trackmania|wreckfest|\bea ?fc|\bfifa|\bnhl ?2|\bnba ?2k",
}
RX = {g: re.compile(rx, re.I) for g, rx in GAMES.items()}
# names of games that are ordinary words too: in speech they prove nothing ("we need a raft")
WORDS = {"raft", "rust", "ark", "peak", "grounded", "halo", "destiny", "apex", "doom", "mafia", "fishing", "farming", "backrooms", "granny", "outlast", "detroit",
         "assassin", "garry", "visage", "amnesia", "uncharted", "simulator", "simulátor", "tycoon", "bigfoot", "sledding", "slender", "devour", "bendy", "fallout",
         "hades", "supermarket", "civilization", "only up", "a way out", "baby steps", "mariokart", "the forest", "bloons", "monochrome", "windrose"}
# what only this game writes on the screen; read without spaces and signs, the reader leaves letters out
SCREEN = {"7 Days to Die": r"DAY\d{1,3}T[I1L]M?[NME]|DEN\d{1,3}C?AS\d|NAVEZGANE", "Fortnite": r"BATTLEROYALE|ZEROBUILD|VICTORYROYALE|INVASIONLEVEL|VBUCKS|STORMDAMAGE|REBOOTVAN",
          "GTA": r"AMMUNATION|LOSSANTOS|VICECITY", "The Sims": r"SIMOLEON", "Counter-Strike": r"TERRORISTSWIN|BOMBHASBEENPLANTED", "Valorant": r"SPIKEPLANTED",
          "Among Us": r"IMPOSTORS?AMONGUS|THEREISIMPOSTOR", "Lethal Company": r"PROFITQUOTA", "Elden Ring": r"SITEOFGRACE", "Cyberpunk 2077": r"NIGHTCITY|ARASAKA", "Playrooms": r"BALLSTOGO|PLAYROOMSINC"}
TITLES = {"7 Days to Die": r"^(7|sev)", "GTA": r"^(gta|grand|vice)", "Counter-Strike": r"^(cs|counter)", "Dead by Daylight": r"^(dbd|dead by)", "Five Nights at Freddy's": r"^(fnaf|five)",
          "The Last of Us": r"^(tlou|last of)", "Red Dead Redemption": r"^(rdr|red dead)", "R.E.P.O.": r"^r\.?e\.?p\.?o", "Zaklínač": r"^(zakl|witcher)"}
SHOP = 3                          # so many games named in one picture are a library or a shop, not what is played
ASK = "O jaký druh hry v tomto videu jde?"
SURE = 0.75
# the picture tells the kind, never the title: of 7 Days to Die the AI said Valheim, Rust, Satisfactory and Escape from Tarkov, each time sure that it is survival
LOOKS = {"A": "akce", "B": "komedie", "C": "survival", "D": "simulator", "E": "horor", "F": "pribeh", "G": "logicka", "N": "nic"}
LOOK = ("This is a frame from a video. Writing seen on the screen during the video (read by OCR, with mistakes):\n{written}\n\nWhat is it? Answer with ONE letter:\n"
        "A = action game: shooting, fighting, racing\nB = funny party or co-op game with friends, silly characters\nC = survival game: gathering, crafting, monsters or zombies\n"
        "D = simulator: a job, cleaning, driving, business, or life and houses like The Sims\nE = horror game: dark scary places, a flashlight, something hunts the player\n"
        "F = story game: cinematic scenes and dialogues with characters\nG = strategy, tower defense, puzzle, platform or mobile game\nN = not a video game: real people, a web page")
WRITTEN = 700                     # letters of it that the AI gets
KIN, NOTHING, PICTURE = {"logicka": "simulator"}, 0.6, 0.65      # a strategy or a puzzle has the calm mood of a simulator; how much the picture counts beside the story


def known(text):
    """(genre, the name that told it) of the first game we know in the text, else None."""
    hits = [(m.start(), g, m[0]) for g, rx in RX.items() for t in (text, plain(text)) if (m := rx.search(t))]
    return min(hits)[1:] if hits else None


def title(found):
    """The game's proper name for what was found of it: "7DTD" → 7 Days to Die."""
    return next((t for t, rx in TITLES.items() if re.match(rx, found, re.I)), found if found[:1].isupper() and not found.isupper() else found.title())


def on_screen(frames):
    """(title, in how many pictures) of the game that is written on the screen, or None. frames: [[text, …], …]."""
    count = Counter()
    for texts in frames:
        flat = re.sub(r"[^A-Z0-9]", "", "".join(texts).upper())
        here = {t for t, rx in SCREEN.items() if re.search(rx, flat)}
        here |= {title(m[0]) for rx in RX.values() for t in texts for m in rx.finditer(t) if m[0].lower() not in WORDS}
        if len(here) < SHOP:
            count.update(here)
    return next(iter(count.most_common(1)), None)


def tells(frames):
    """The writing for the AI: words of four and more letters, those from the most pictures first, each once."""
    count, first = Counter(), {}
    for texts in frames:
        for t in {t.strip(" ·.,:;|-") for t in texts}:
            k = re.sub(r"[^a-z]", "", t.lower())
            if len(k) >= 4:
                count[k] += 1
                first.setdefault(k, t)
    out, size = [], 0
    for k, _ in count.most_common():
        size += len(first[k]) + 3
        if size > WRITTEN:
            break
        out.append(first[k])
    return " | ".join(out)


def look(take, folder, use_ai, step=lambda f: None):
    """{"title": (name, pictures) or None, "kinds": {genre: probability}}: what the screen tells about the game."""
    frames, files = picture.writing(take, folder, lambda f: step(0.5 * f))
    kinds, asked = Counter(), LOOK.format(written=tells(frames))
    for k, f in enumerate(files if use_ai else []):
        step(0.5 + 0.5 * k / len(files))
        for g, p in llm.letters(f, asked, LOOKS).items():
            kinds[g] += p / len(files)
    return {"title": on_screen(frames), "kinds": {g: round(p, 3) for g, p in kinds.items()}}


def find(named, plots, units, use_ai, looks=()):
    """{id, game, sure, why}. named: names of the recording, its folder and the project; what the players say counts only when they say it more than once;
    looks: what the screen of each recording tells (look)."""
    game, seen = next((p["game"] for p in plots.values() if p.get("game")), ""), Counter()
    for x in looks:
        if x and x.get("title"):
            seen[x["title"][0]] += x["title"][1]
    seen = next((t for t, n in seen.most_common(1)), "")
    for text, why in ((" · ".join(named), "podle názvu záznamu"), (seen, "je to napsané na obrazovce"), (game, "podle děje")):
        got, told = known(text), known(game)
        if got:                                                     # the AI's full name only of the same game: it called a 7DTD recording "Rust", a survival too
            return {"id": got[0], "game": game if told and title(told[1]) == title(got[1]) else title(got[1]), "sure": True, "why": why}
    said, count = " ".join(u["text"] for u in units), {}
    for g, rx in RX.items():
        for t in rx.finditer(said):
            if t[0].lower() not in WORDS:
                count.setdefault((g, t[0].lower()), []).append(t.start())
    best = max(count.items(), key=lambda x: len(x[1]), default=None)
    if best and len(best[1]) >= 3:
        return {"id": best[0][0], "game": game or best[0][1], "sure": True, "why": f"hráči {len(best[1])}× řekli „{best[0][1]}“"}
    if game and plain(game) not in plain(" ".join(named) + " " + said):         # the AI made the name up or heard it wrong (Sevn D´s Doj)
        game = ""
    kinds, told, sees = Counter(), {}, [x["kinds"] for x in looks if x and x.get("kinds")]
    for x in sees:
        for g, p in x.items():
            kinds[KIN.get(g, g)] += p / len(sees)
    if kinds["nic"] >= NOTHING:
        return {"id": "akce", "game": "", "sure": False, "why": "v záznamu nevidím hru"}
    if use_ai and plots:
        p = next(iter(plots.values()))
        ctx = f"Hra: {game}\nCíl: {p.get('goal')}\nVideo: {p.get('about')}\n" + "\n".join(x["what"] for x in p.get("diary", [])[:14])
        told = llm.choice(ctx, ASK, {"akce": "akce, střílečka, souboje", "komedie": "bláznivá hra s kamarády pro zábavu", "survival": "přežití, stavění, těžba, výroba",
                                     "simulator": "simulátor práce, řízení nebo podnikání", "horor": "horor, děsivá hra", "pribeh": "příběhová hra s postavami a dialogy"})
    if not sees and not told:
        return {"id": "akce", "game": game, "sure": False, "why": "hru jsem nepoznal"}
    pr = {g: PICTURE * kinds[g] + (1 - PICTURE) * told.get(g, 0) if sees and told else kinds[g] if sees else told[g] for g in GENRES}
    g = max(pr, key=pr.get)
    return {"id": g, "game": game, "sure": pr[g] >= SURE, "why": f"podle toho, jak hra vypadá a co se v ní děje ({pr[g]:.0%})" if sees else f"odhad AI ({pr[g]:.0%})"}


def names(state):
    """What may say which game it is: the project, its recordings and their folders (a recorder makes one for each game)."""
    takes = state.get("takes") or []
    return [state.get("name") or "", *(t["name"] for t in takes), *{Path(t.get("path") or "").parent.name for t in takes}]


def chosen(opts, state):
    """The user's choice wins over what was found."""
    if opts.get("genre", "auto") != "auto":
        return {"id": opts["genre"], "game": "", "sure": True, "why": "vybral jsi ty"}
    return state.get("genre") or find(names(state), state.get("plots") or {}, state.get("units") or [], False, [t.get("look") for t in state.get("takes") or []])


def loud(g):
    """Whether laughter and shouting tell what people keep. Learned on wild games with friends, where it helps; in 7 Days to Die it would have
    thrown the bicycle, the task and the new trader out of the video and put the chopping of trees in."""
    return g["sure"] and g["id"] in ("akce", "komedie")


def apply(style, g, base="akce"):
    """The style for this genre. base: the genre the style's own numbers were measured on, so nothing is lowered twice."""
    want, was, s = GENRES[g["id"]], GENRES[base], dict(style)
    if not g["sure"]:
        want = {**want, "lively": min(want["lively"], CAREFUL["lively"]), "gap": max(want["gap"], CAREFUL["gap"]),
                "fx": min(want["fx"], CAREFUL["fx"]), "music": CAREFUL["music"]}
    fx = want["fx"] / was["fx"]
    s.update(music=want["music"], lively=want["lively"], pause=round(s["pause"] * want["pause"] / was["pause"], 3), gap=max(s.get("gap", 0), want["gap"] if g["id"] != base else 0))
    for k in ("punch_per_min", "sfx_per_min", "shake_per_min", "trans_per_min"):
        if s.get(k) is not None:
            s[k] = round(s[k] * fx, 2)
        elif fx < 1:                                        # a channel without a limit gets one in a quiet genre
            s[k] = round(1.5 * fx, 2)
    s["meme_gap"] = round(s["meme_gap"] / fx)
    if "hold" in want:
        s["hold"] = want["hold"]
    s["films"] = want.get("films", False)                               # its cutscenes are the story and stay whole
    if "still" in want and g["id"] != base:
        s["still"] = want["still"]
    elif s.get("still") and not g["sure"]:
        s["still"] = max(s["still"], CAREFUL["still"])
    return s
