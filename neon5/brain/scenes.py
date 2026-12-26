"""Words → sentences → scenes (setup, punchline, reaction). A scene is the smallest thing that is kept or left out. It is short, as the
pieces people keep are (a median of 12 s in 6,934 of them): of a long scene the program had to take the dull half too. A setup
that ends up in the scene before comes along ("needs")."""
import re
import unicodedata

import numpy as np

from . import rank

EXCITED = set("vole kurva pica wow haha hahaha jo jooo ne neee boze pecka gg zabil umrel chcipl mrtvej mrtvy sileny silenost brutalni co "
              "coze jak proc kamo ty fakt vyhrali vyhral win victory omg what no preco ako zomrel sialeny sialene brutalne preboha jaj "
              "debil hej nie nieee riti".split())
STRONG = re.compile(r"(ty vole|do pr[dr]ele|kurva|to snad ne|ne ne ne|co to bylo|coze|wow|hahaha|to je silen|zabil jsem|zabil me|umrel jsem|"
                    r"vyhrali|vyhral jsem|gg|neverim|jak je to mozn|ja se z toho|do riti|do pice|to snad nie|co to bolo|to je sialen|"
                    r"zabil som|zabil ma|zomrel som|vyhral som|ako je to mozn|nie nie nie|oh my god|holy shit|what the f|no way|no no no)")
FILLER = set("ehm hm hmm eh no jako takze proste jo tak dobre okej ok ako teda vlastne hej um uh yeah okay".split())
LEANS = re.compile(r"^(a |ale |tak |takze |no a |protoze |jo |ne |to |ten |ta |on |ona |oni |tam |tady |pockej|a pak|potom|vsak|jenze|prave|"
                   r"presne|hele|pockaj|a potom|ved|lenze|lebo |pretoze |hej |tu |no tak|and |but |so |because |then |it |he |she |they |that )")
ANSWER = re.compile(r"^(jo|ano|ne|nevim|jasne|presne|asi|mozna|urcite|no jo|hej|nie|neviem|mozno|yes|yeah|no|maybe|sure)\b")
PREMISE = re.compile(r"(dneska|dnes|v tomhle videu|zkusime|challenge|budeme|cilem|musime|jdeme|v tomto videu|skusime|cielom|ideme|today we|in this video)")
PAUSE, LINK, SCENE_MAX, BEAT_MAX, NEEDS = 3.2, 25.0, 20.0, 14.0, 0.5
SAME = 10.0                                                            # s left out of the recording: up to here the same situation goes on
LEAD, LINGER = 2.0, 3.0                                                # pauses (style) of picture before its first and after its last words
SHORT, ALONE = 2.0, 8.0                                                # a word or two is no scene: it belongs to a neighbour this close
PLAY_MIN, PLAY_MAX, PLAY_LIVE, PLAY_SCORE = 4.0, 20.0, 0.6, 0.35      # play without words: seconds, how lively it must be, its worth
FIGHT = 4                                                           # how strong a fight is worth showing without words
# what the game itself announced (picture.moments): how lively such a scene counts at least; s before the message in which it happened, s shown before and
# after it; the pause it needs to be a scene of its own; s in which what he says next is about it
EVENT, LATE, RUN_UP, CALM, HUSH, AFTERMATH = 0.85, {"kill": 4.0, "win": 4.0, "death": 6.0, "cry": 0.0}, 6.5, 2.5, 2.5, 15.0
HAPPENED = {"kill": ("Zabití", "Hra píše zabití"), "death": ("Smrt", "Hra píše smrt"), "win": ("Výhra", "Hra píše výhru"), "cry": ("Výkřik", "Zařve a nic k tomu neřekne")}


def plain(text):
    """Lower case, no accents, single spaces: 'Pičovina, vole!' → 'picovina vole'."""
    t = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return re.sub(r"[^\w']+", " ", t).strip()


def sentences(words, take):
    out, cur = [], []

    def close():
        if cur:
            out.append({"id": f"{take}_u{len(out):04d}", "take": take, "s": cur[0]["s"], "e": cur[-1]["e"], "words": list(cur),
                        "text": " ".join(w["w"] for w in cur).strip(), "conf": round(float(np.mean([w.get("p", 0.8) for w in cur])), 3)})
            cur.clear()
    for w in words:
        if cur:
            gap = w["s"] - cur[-1]["e"]
            if gap > 0.7 or cur[-1]["w"].endswith((".", "?", "!")) and gap > 0.12 or w["e"] - cur[0]["s"] > 14:
                close()
        cur.append(w)
    close()
    return out


def feel(u, snd):
    """What the sentence sounds like: excitement, shots around it, strong words → 'heur' (a first guess of its worth)."""
    toks = [plain(w["w"]) for w in u["words"]]
    exc = snd["excite"][int(u["s"] * 10):max(int(u["s"] * 10) + 1, int(u["e"] * 10))] or [0]
    u["exc"] = round(float(np.percentile(exc, 90)), 2)
    u["hits"] = sum(1 for h in snd["hits"] if u["s"] - 1 <= h[0] <= u["e"] + 1.5)
    u["strong"] = bool(STRONG.search(plain(u["text"]))) or u["exc"] > 1.2
    u["filler"] = all(t in FILLER for t in toks)
    u["heur"] = round(float(np.clip(0.25 * min(u["exc"], 2) + 0.12 * min(u["hits"], 4) + 0.12 * min(sum(t in EXCITED for t in toks), 3)
                                    + 0.35 * u["strong"] + 0.1 * ("?" in u["text"]) - 0.3 * u["filler"] - 0.4 * (u["conf"] < 0.5), -1, 1.5)), 3)


def cries(spans, words):
    """[(from, to, "cry")] of screams nobody said a word in, those close to each other as one: he screamed four times in twelve seconds, it was the best moment
    of the recording and nothing of it was in the transcript."""
    out = []
    for a, b in spans:
        if any(w["s"] < b and w["e"] > a for w in words):               # a sentence with it is a scene of its own already
            continue
        if out and a - out[-1][1] <= RUN_UP + CALM:
            out[-1] = (out[-1][0], b, "cry")
        else:
            out.append((a, b, "cry"))
    return out


def wordless(us, moments):
    """{number of a moment: (from, to)} of those that happened while nobody talked: the pause they lie in."""
    pauses, out = list(zip([0.0] + [u["e"] for u in us], [u["s"] for u in us] + [1e9])), {}
    for k, (a, b, what) in enumerate(moments):
        size, p, q = max((min(q, b) - max(p, a - LATE[what]), p, q) for p, q in pauses if q - p >= HUSH) if any(q - p >= HUSH for p, q in pauses) else (0, 0, 0)
        if size >= 1.5:
            out[k] = p, q
    return out


def beats(us, snd, apart=()):
    """Sentences said together. A pause ends a beat unless something happens in it; non-stop talk splits at its biggest pause.
    apart: starts of sentences before which something happened that is a scene of its own."""
    raw, hits = [], [h[0] for h in snd["hits"]]
    for u in us:
        gap = u["s"] - raw[-1][-1]["e"] if raw else 99
        if raw and u["s"] not in apart and (gap <= PAUSE or gap < 12 and any(raw[-1][-1]["e"] < h < u["s"] for h in hits)):
            raw[-1].append(u)
        else:
            raw.append([u])
    out = []
    while raw:
        b = raw.pop(0)
        if len(b) > 1 and b[-1]["e"] - b[0]["s"] > BEAT_MAX:
            ok = [i for i in range(1, len(b)) if min(b[i - 1]["e"] - b[0]["s"], b[-1]["e"] - b[i]["s"]) >= SHORT]
            k = max(ok or range(1, len(b)), key=lambda i: b[i]["s"] - b[i - 1]["e"] - 0.002 * abs(i - len(b) / 2))
            raw[:0] = [b[:k], b[k:]]
        else:
            out.append(b)
    return out


def goes_on(a, b):
    """How likely beat b continues beat a, from the words alone (0–1)."""
    gap = b[0]["s"] - a[-1]["e"]
    if gap > LINK:
        return 0.0
    first, asks = plain(b[0]["text"]) + " ", a[-1]["text"].rstrip().endswith("?")
    stems = lambda us: {plain(w["w"])[:5] for u in us for w in u["words"] if len(w["w"]) > 3}
    return float(np.clip(0.35 * bool(LEANS.search(first)) + asks * (0.25 + 0.2 * bool(ANSWER.search(first))) + 0.2 * (a[-1]["strong"] and b[0]["strong"])
                         + 0.12 * min(3, len(stems(a[-2:]) & stems(b[:1]))) + 0.2 * (1 - gap / LINK) - 0.3 * bool(PREMISE.search(first)), 0, 1))


def as_text(us, limit=900):
    """A scene as the AI reads it: numbered sentences with what the game and the voice did."""
    t = "\n".join(f"[{i}] {u['text']}" + (" (výstřely/výbuch)" if u["hits"] >= 2 else "") + (" (křik)" if u["exc"] > 1.2 else "")
                  for i, u in enumerate(us))
    return t if len(t) <= limit else t[:limit // 2] + "\n…\n" + t[-limit // 2:]


def _whole(films, us):
    """The cutscenes with every sentence they touch: nobody's words are cut in half at their edges."""
    out = []
    for a, b in films:
        for u in us:
            if u["s"] < a < u["e"]:
                a = u["s"]
            if u["s"] < b < u["e"]:
                b = u["e"]
        if out and a <= out[-1][1]:
            out[-1][1] = max(b, out[-1][1])
        else:
            out.append([a, b])
    return out


def build(take, words, snd, moments=(), films=()):
    """(sentences, scenes) of one recording. needs = the scene before, when the first words lean on it and both together are too long.
    moments (picture.moments): what the game announced. Nobody has to say a word about it: it is a scene, and what is said next needs it.
    films (picture.films): cutscenes, each one scene from its beginning to its end; what is said over it belongs to it and is no scene of its own."""
    everything = us = sentences(words, take)
    for u in us:
        feel(u, snd)
    films = _whole(films, us)
    if films:
        for k, (a, b) in enumerate(films):
            for u in us:
                if a <= u["s"] and u["e"] <= b:
                    u.update(film=True, selected=False, story=f"{take}_f{k:03d}")
        us = [u for u in us if not u.get("film")]
        moments = [m for m in moments if not any(a <= m[0] <= b for a, b in films)]
    groups, quiet = [], wordless(us, moments)
    out = [dict(silent(f"{take}_f{k:03d}", take, round(a, 2), round(b, 2), 0.9, "", "Cutscéna, zůstává celá"), kind="film") for k, (a, b) in enumerate(films)]
    apart = {q for _, q in quiet.values()} | {u["s"] for _, b in films for u in [next((u for u in us if u["s"] >= b - 0.01), None)] if u}
    for b in beats(us, snd, apart):
        if groups and b[0]["s"] not in apart and goes_on(groups[-1], b) >= 0.5 and b[-1]["e"] - groups[-1][0]["s"] <= SCENE_MAX:
            groups[-1] += b
        else:
            groups.append(list(b))
    k, size = 0, lambda g: g[-1]["e"] - g[0]["s"]
    while k < len(groups):
        near = [(groups[j + 1][0]["s"] - groups[j][-1]["e"], j) for j in (k - 1, k) if 0 <= j < len(groups) - 1 and groups[j + 1][0]["s"] not in apart]
        gap, j = min(near, default=(99, 0))
        if size(groups[k]) < SHORT and gap <= ALONE:
            groups[j:j + 2] = [groups[j] + groups[j + 1]]
            k = j
        else:
            k += 1
    for k, g in enumerate(groups):
        best = max(g, key=lambda u: u["heur"])
        worth = round(float(0.6 * best["heur"] + 0.4 * np.mean([u["heur"] for u in g])), 3)
        for u in g:
            u["story"] = f"{take}_s{k:03d}"
        out.append({"id": f"{take}_s{k:03d}", "take": take, "kind": "talk", "s": g[0]["s"], "e": g[-1]["e"], "units": [u["id"] for u in g],
                    "text": " ".join(u["text"] for u in g)[:400], "score": round(min(1.0, 0.15 + 0.56 * worth), 3), "punch": best["id"] if best["heur"] > 0.3 else None,
                    "title": "", "premise": bool(PREMISE.search(plain(g[0]["text"]))), "needs": f"{take}_s{k - 1:03d}" if k and goes_on(groups[k - 1], g) >= NEEDS else None})
    for k, (a, b, what) in enumerate(moments):
        if k in quiet:
            p, q = quiet[k]
            x, y = max(p + 0.2, a - RUN_UP), min(q - 0.2, b + CALM, (snd.get("duration") or 1e9))
            after = next((s for s in out if s["units"] and s["s"] >= q - 0.01), None)
            out.append(dict(silent(f"{take}_e{k:03d}", take, round(x, 2), round(y, 2), 0.8, *HAPPENED[what]), event=what))
            if after and after["s"] - y <= AFTERMATH:
                after["needs"] = f"{take}_e{k:03d}"
        else:
            for s in out:
                if s["s"] < b + 1 and a - LATE[what] < s["e"]:
                    s["event"] = what
    spans = [(s["s"] - 0.5, s["e"] + 0.5) for s in out]
    for k, (a, b, w) in enumerate(snd["action"]):                    # a fight nobody talks over
        for x, y in spans:                                          # what runs into a conversation is shown from its end or to its start
            a, b = (y if x <= a < y else a), (x if x < b <= y else b)
        if w >= FIGHT and b - a >= 1.5 and not any(x < b and a < y for x, y in spans):
            out.append(silent(f"{take}_a{k:03d}", take, a, b, round(min(0.8, w / 12), 3), "Akce", "Přestřelka bez řeči"))
    return everything, sorted(out, key=lambda s: s["s"])


def enliven(ss, take, curve, duration, w=rank.W):
    """How lively each scene of the recording is (rank.live, windows of w seconds) + scenes of play nobody talks over: people keep a third to a half
    of their videos outside the sentences. Everything stays in the order of the recording. Again with another curve: those of play are found anew."""
    ss = [s for s in ss if s["take"] != take or s["kind"] != "play"]
    if curve is None:
        return ss
    mine = sorted((s for s in ss if s["take"] == take), key=lambda s: s["s"])
    for s in mine:
        s["live"] = max(rank.at(curve, s["s"], s["e"], w), EVENT if s.get("event") else 0.0)
    end, out = 0.0, []
    for a, b in [(s["s"], s["e"]) for s in mine] + [(duration, duration)]:
        n = max(1, round((a - end) / PLAY_MAX))
        for k in range(n):
            x, y = end + (a - end) * k / n + 0.3, end + (a - end) * (k + 1) / n - 0.3
            v = rank.at(curve, x, y, w) if y - x >= PLAY_MIN else 0
            if v >= PLAY_LIVE:
                out.append({**silent(f"{take}_p{len(out):03d}", take, round(x, 2), round(y, 2), PLAY_SCORE, "", "Hra bez řeči"), "kind": "play", "live": v})
        end = max(end, b)
    return sorted(ss + out, key=lambda s: (s["take"], s["s"]))


def silent(sid, take, a, b, score, title, note):
    return {"id": sid, "take": take, "kind": "action", "s": a, "e": b, "units": [], "text": "", "score": score,
            "punch": None, "title": title, "note": note, "premise": False}
