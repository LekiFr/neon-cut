"""Reaction memes only where something happens: an event in the words or in big text on screen, or a scene's punchline.
The AI confirms it, picks the meme with the fitting meaning and must agree that it fits. Most moments get none."""
import re

import numpy as np

from . import llm, picture
from .scenes import as_text
from .tables import CAT, EVENT_Q, EVENTS, MEANING

RX = {k: (re.compile(w, re.I), re.compile(v) if v else None, m) for k, (w, v, m) in EVENTS.items()}
MAX_MOMENTS, LOWEST_GATE, FITS = 80, 4.3, 0.25
LOOKS = 6                        # places looked at for one meme: a style with six memes in the video found seven of its ten strongest in the first 36 of 80
SPARE = 1.5                      # how many more memes are found than the video can show: some fall out with a scene or in the user's hands
APART = 0.6                      # of the style's gap: two memes closer in the recording are never both in the video, so they count as one
NEAR = 13.0                      # s: even the fastest style never shows two memes closer, so the weaker moment need not be asked about


def templates(images):
    """Catalogue entries whose picture is in the asset pack: {title: (events, meaning)}."""
    have = {i["name"].rsplit(".", 1)[0].lower() for i in images}
    return {t: v for t, v in CAT.items() if t.lower() in have}


def _pick(mean, videos, ctx):
    """(meme, how well it fits, the best still picture when the meme is a video). The two likeliest are checked, the better one wins."""
    if not mean:
        return None, 0.0, None
    p = llm.choice(ctx, "Který význam reakčního memu nejlépe sedí na tento moment?", mean)
    order = sorted(mean, key=lambda k: -p[k])
    fit = {k: llm.share(llm.yes(ctx, f"Sedí na tento moment meme, které znamená: {mean[k]}?")) for k in order[:2]}
    k = max(fit, key=fit.get)
    if fit[k] < FITS:
        return None, 0.0, None
    return k, fit[k], next((x for x in order if x not in videos), None) if k in videos else None


def shown(take, u):
    """The events written over the game just after the sentence ("ELIMINATED BY…"); an empty list where a game writes nothing."""
    text = picture.big_text(take, u["e"] + 0.4)
    return [e for e, (_, v, _) in RX.items() if v and v.search(text)]


def find(scenes, units, takes, sounds, images, videos, want, style, progress):
    """Sets u["events"] and u["meme"] = {key, fit, strength, still}. scenes: those that may get into the video; videos: {key: {events, mean}}
    of the pack's video memes; want: how many the video can show, spread as the style likes: the strongest moments stand close together
    and of sixteen memes found that way five got into a video of 24 minutes."""
    pos, by = {u["id"]: i for i, u in enumerate(units)}, {u["id"]: u for u in units}
    scene = {i: s for s in scenes if s["kind"] == "talk" and s["score"] >= 0.3 for i in s["units"]}
    punch = {s["punch"] for s in scenes if s["kind"] == "talk" and s["score"] >= 0.45 and s["punch"]}
    todo = [u for u in units if u["id"] in scene and (u["id"] in punch or any(r[0].search(u["text"]) for r in RX.values()))]
    todo = sorted(todo, key=lambda u: -scene[u["id"]].get("value", scene[u["id"]]["score"]))[:min(MAX_MOMENTS, max(12, round(LOOKS * want)))]
    cat, strong = templates(images), []
    for k, u in enumerate(todo):
        progress(0.4 * k / len(todo), f"Hledám memy {k + 1} z {len(todo)}: {u['text'][:50]}")
        s, i = scene[u["id"]], pos[u["id"]]
        events = [e for e, (w, _, _) in RX.items() if w.search(u["text"])]
        seen = [] if events else shown(takes[u["take"]], u)   # the words say nothing: what is written on the screen?
        events = events or seen
        if {"kill", "death"} <= set(events):                  # "zabil mě" or "zabil jsem"? not clear: neither
            events = [e for e in events if e not in ("kill", "death")]
        if not events and u["id"] != s["punch"]:
            continue
        near = lambda a, b: " ".join(x["text"] for x in units[max(0, a):b] if x["take"] == u["take"])
        moment = f"Před tím: {near(i - 3, i)[-260:]}\nMOMENT: „{u['text'][:240]}“\nPotom: {near(i + 1, i + 2)[:100]}"
        if not events:
            e = llm.ask(moment, "Jaká událost je MOMENT? " + ", ".join(EVENTS) + ", nebo none.",
                        {"type": "object", "properties": {"e": {"type": "string", "enum": list(EVENTS) + ["none"]}}, "required": ["e"]}, 16).get("e")
            if e not in EVENTS:
                continue
            events = [e]
        # a keyword alone was right 26 % of the time on 76 hand-labelled moments; these questions + the scene: AUC 0.87
        power = (llm.yes(moment, "Platí o MOMENTU toto? " + EVENT_Q[events[0]])
                 + llm.yes(moment, "Je MOMENT silná reakce, vtipná hláška nebo nečekaný zvrat?")
                 + llm.yes(moment, "Je v MOMENTU slyšet silná emoce (vztek, šok, radost, strach)?") + 10 * s["score"])
        power = float(np.interp(power, [-40, 7.6, 9.5, 11.8, 40], [-40, 4.3, 5.5, 8.0, 40]))     # 47 / 68 / 83 % right
        if power < LOWEST_GATE:
            continue
        u["events"] = events
        strong.append((power, u, s))
    done, spread = [], []
    for k, (power, u, s) in enumerate(sorted(strong, key=lambda x: -x[0])):
        progress(0.4 + 0.6 * k / len(strong), f"Vybírám memy {k + 1} z {len(strong)}: {u['text'][:50]}")
        if len(spread) >= SPARE * want or len(done) >= 3 * SPARE * want:
            break
        if any(t == u["take"] and abs(u["e"] - e) < NEAR for t, e in done):
            continue
        seen = shown(takes[u["take"]], u)                     # "ELIMINATED BY" on the screen is surer than a word
        u["events"] = seen + [e for e in u["events"] if e not in seen]
        ev = u["events"][0]
        mean = {m: MEANING[m] for m in RX[ev][2]} | {key: v["mean"] for key, v in videos.items() if ev in v["events"]}
        rest = sorted((t for t, (es, _) in cat.items() if ev in es and t not in mean), key=lambda t: sum(map(ord, t + u["id"])) % 97)
        mean |= {t: cat[t][1] for t in rest[:max(0, 18 - len(mean))]}
        shots = sum(1 for h in sounds[u["take"]]["hits"] if u["s"] - 3 < h[0] < u["e"] + 2)
        ctx = (f"Úsek:\n{as_text([by[x] for x in s['units']])}\n\nMoment: {u['text']}\nUdálost: {ev}"
               f"\nHlas: {'křik / vzrušení' if u['exc'] > 1.2 else 'normální'}\nZvuk hry: {'střelba / výbuchy' if shots >= 2 else 'klid'}")
        key, fit, still = _pick(dict(list(mean.items())[:26]), videos, ctx)
        if key:
            done.append((u["take"], u["e"]))
            u["meme"] = {"key": key, "fit": round(fit, 3), "strength": round(power, 2), "still": still}
            if fit >= style["meme_fit"] and power >= style["meme_gate"] and all(t != u["take"] or abs(u["e"] - e) >= APART * style["meme_gap"] for t, e in spread):
                spread.append((u["take"], u["e"]))
    return len(done)
