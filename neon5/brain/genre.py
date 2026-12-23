"""What kind of game it is and the mood of the whole video that follows from it. Liveliness tells the good parts of a loud co-op comedy
(measured on SMii7Y); in a horror or a story the quiet is the tension and the plot, so there it weighs less, pauses are longer and effects
fewer. The music belongs to the game too: before, a calm moment got a calm or a funny tune in every game, a horror as well.

Measured on human cuts: the liveliness of akce, komedie, horor, simulator and survival (22 streams: anything from 1.8 to 4 does the same).
shortcut: the rest is an editor's judgement, for a story all of it, until there are pairs for them."""
import re

from . import llm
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
    "pribeh": dict(label="Příběhová hra", lively=0.2, pause=1.4, gap=12, fx=0.4, hold=90, still=0, music=(("chill", "sad"), "tense", "chill"),
                   mood="Filmová nálada: rozhovory a ticho zůstávají celé, hudba je klidná, efektů je nejméně."),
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
ASK = "O jaký druh hry v tomto videu jde?"
SURE = 0.75


def known(text):
    """(genre, the name that told it) of the first game we know in the text, else None."""
    hits = [(m.start(), g, m[0]) for g, rx in RX.items() for t in (text, plain(text)) if (m := rx.search(t))]
    return min(hits)[1:] if hits else None


def find(names, plots, units, use_ai):
    """{id, game, sure, why}. names: of the recording and the project; what the players say counts only when they say it more than once."""
    game = next((p["game"] for p in plots.values() if p.get("game")), "")
    for text, why in ((" · ".join(names), "podle názvu záznamu"), (game, "podle děje")):
        got = known(text)
        if got:
            return {"id": got[0], "game": game or got[1], "sure": True, "why": why}
    said, count = " ".join(u["text"] for u in units), {}
    for g, rx in RX.items():
        for t in rx.finditer(said):
            if t[0].lower() not in WORDS:
                count.setdefault((g, t[0].lower()), []).append(t.start())
    best = max(count.items(), key=lambda x: len(x[1]), default=None)
    if best and len(best[1]) >= 3:
        return {"id": best[0][0], "game": game or best[0][1], "sure": True, "why": f"hráči {len(best[1])}× řekli „{best[0][1]}“"}
    if use_ai and plots:
        p = next(iter(plots.values()))
        ctx = f"Hra: {game}\nCíl: {p.get('goal')}\nVideo: {p.get('about')}\n" + "\n".join(x["what"] for x in p.get("diary", [])[:14])
        pr = llm.choice(ctx, ASK, {"akce": "akce, střílečka, souboje", "komedie": "bláznivá hra s kamarády pro zábavu", "survival": "přežití, stavění, těžba, výroba",
                                   "simulator": "simulátor práce, řízení nebo podnikání", "horor": "horor, děsivá hra", "pribeh": "příběhová hra s postavami a dialogy"})
        g = max(pr, key=pr.get)
        return {"id": g, "game": game, "sure": pr[g] >= SURE, "why": f"odhad AI ({pr[g]:.0%})"}
    return {"id": "akce", "game": game, "sure": False, "why": "hru jsem nepoznal"}


def chosen(opts, state):
    """The user's choice wins over what was found."""
    if opts.get("genre", "auto") != "auto":
        return {"id": opts["genre"], "game": "", "sure": True, "why": "vybral jsi ty"}
    return state.get("genre") or find([state.get("name") or ""] + [t["name"] for t in state.get("takes") or []], state.get("plots") or {}, state.get("units") or [], False)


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
    if "still" in want and g["id"] != base:
        s["still"] = want["still"]
    elif s.get("still") and not g["sure"]:
        s["still"] = max(s["still"], CAREFUL["still"])
    return s
