"""What an editor adds to the shots: camera moves, memes, jokes, text, sounds and music. Everything put in says why it is there
("why"); what did not fit is written to tl["skipped"] with the reason, so the user sees both."""
import random
import re
from bisect import bisect_left
from itertools import groupby
from pathlib import Path

import numpy as np

from .. import ff
from ..brain import genre, picture, rank, sound
from ..brain.judge import GAGS as GAG_NAMES, events_of
from ..brain.scenes import CALM, FIGHT, LATE, plain
from ..paths import PKG, mmss, read_json
from ..settings import CAM_SIDES, H, W
from . import catalog, presets, rules
from . import timeline as T
from .tables import GAGS

# memes the AI is sure of ("face full of a jaw" → Surprised Joey); only those go next to the user's own rules
SURE_FIT, SURE_POWER, PEAK = 0.69, 7.5, 8.0
FRESH, EARLY = 1.5, 1.4                      # a picture may come this much later than its line / before its end and still belong to it
BESIDE, HEARD = [0.69, 0.1, 0.28], 0.7       # where a picture stands next to a full-screen camera [x, y, width]; how sure the transcript must be of a name
REACT, GROW, REACT_EVERY, FLASH = 2.2, 5.0, 30, 0.7       # s of a sentence with the full camera / a bigger window, how far apart; a shorter shot is a flash
EMPTY = 1.3                                     # the same for a rest of a shot in which nobody speaks
SHOW, SHOW_EVERY, READ = picture.SEEN, 15, 1.5                    # the same for what is written on the screen (the owner: 0.25–0.9 a minute, 2.6 s); nobody reads it sooner
ICON, STAY = 0.05, 30.0                      # the picture in front of a line of a menu; two times nearer than this the camera window stays aside in between, s
DETAIL = 1.9                                 # how close the face comes on the strongest lines (style: close_share)
AGAIN, STEP, CLOSER = 3, 0.25, 1.3           # the same words so many times in a row: with each of them so much closer to his face, not more than this altogether
AGAIN_WHY = "říká to samé několikrát za sebou, s každým slovem blíž k obličeji"
NEVER_LONGER = 1.0                           # a still picture over the next words: at most this long
INTRO, OUTRO = 25.0, 15.0                    # music only under the first and the last words (option music_where = ends), seconds
MUSIC = {"base_db": -12.0, "speech_db": -25.0, "meme_db": -14.0}       # set by ear with the user on 12. 12.
DEATH = re.compile(r"(umrel|zabil me|zabili me|chcipl|jsem mrtv|zomrel|zabil ma|zabili ma|som mrtv)")
RULE_EFFECT = {"wasted": "wasted", "mission passed": "passed", "boom": "vineboom"}
# The video goes somewhere else, so the picture may smear: the next game (the game wrote that this one is over) or a jump this long, s. It smeared at each
# jump, 40 times in 24 minutes of Fortnite, also over 0, 12 and 16 s of one situation. A jump shorter than NEXT_GAME after a death is still the talk about it.
FAR, NEXT_GAME = 120.0, 15.0
# The only reasons for a zoom (the owner: "a laugh, a shout, a hit or a death"). It went to the stressed word of a strong sentence, "the point at „three“".
WHY = {"kill": "zabití", "death": "smrt", "win": "výhra"}
HEARD_IT, YELL = 0.03, 1.8                      # how sure rank.hear is of a laugh or a shout: with the game under it seldom surer, and only 1 in 500 moments gets here;
                                                # how much louder than usual (8 dB each) the loudest hundredth of his sentences must be to be a shout too
WOW = re.compile(r"w+[ou]+w+|w?[uo]?a+u+|([aeiou])\1{2,}h*|[ao]+h{2,}")
BANG = 3.6                                      # a hit this strong is one in the middle of a talk too
DIED = re.compile(r"\b(umrel|zomrel|chcipl)\w* (jsem|som)\b|\b(jsem|som) (to )?(umrel|zomrel|chcipl|mrtv)|\bzabil[iay]? (me|ma)\b")
MUSIC_FOR = {"hype": ("kill", "win"), "tense": ("scared",), "funny": ("fail", "death", "noob", "laugh", "plan", "search", "brag", "surprise")}
DRIVE = {"hype": 1.0, "tense": 0.6, "funny": 0.55, "chill": 0.15, "sad": 0.1}
CALMER = 0.3                                    # how much less drive hype and tense music has while nothing happens
FEELS = {"hype": "energická", "tense": "napjatá", "funny": "veselá", "chill": "klidná", "sad": "smutná"}


def strongest(cands, per_min, minutes):
    """(strength, time, thing) → the strongest things that fit a number per minute, spread out. None = no limit."""
    if per_min is None:
        return [c[2] for c in cands]
    out, used = [], []
    for _, t, x in sorted(cands, key=lambda c: (-c[0], c[1])):
        if len(out) < round(per_min * minutes) and all(abs(t - u) >= 20 / per_min for u in used):
            out.append(x)
            used.append(t)
    return out


def feeling(music, fights, events):
    """(mood of a part of the video, whether anything happens in it). music: what suits the game (genre.py)."""
    calm, fight, joke = music
    what = "hype" if fights >= 2 else next((m for m, es in MUSIC_FOR.items() if any(e in es for e in events)), None)
    return {"hype": fight, "funny": joke}.get(what, what or calm[0]), what is not None


def shows(style):
    """Whether this style zooms to what is written on the screen (picture.look_at_text is worth its two minutes)."""
    return not style.get("plain") and style["punch_per_min"] >= 0.5


def window(o, big=False):
    """The camera window as it is set now, without its sides (CAM_SIDES); big: made bigger for a moment. At the edge of the picture it stays there."""
    w = max(o["cam_w"], min(0.45, 1.6 * o["cam_w"])) if big else o["cam_w"]
    x, off = min(o["cam_x"], 1 - w), 2 * CAM_SIDES * w
    return {"cam_x": round(x + off * x / max(1e-6, 1 - w), 4), "cam_y": o["cam_y"], "cam_w": round(w - off, 4), "cam_border": o["cam_border"], "sides": CAM_SIDES, **({"big": True} if big else {})}


def movable(take):
    """Whether the camera is a window of its own; the one that is a part of the game's picture stays where it is."""
    lay = take.get("layout") or {}
    return bool(lay.get("cam")) and lay["type"] != "corner"


def aside(o, take, us):
    """[x, y] of the camera window while these sentences are said: the corner with the least writing. None when it stands on nothing he
    speaks of (picture.mentioned) or there is no free corner."""
    (x0, y0, x1, y1), v, w = take["layout"]["cam"], (take.get("cams") or [ff.probe(take["path"])["video"]])[0] or {"w": 16, "h": 9}, o["cam_w"]
    x, y, h = o["cam_x"], o["cam_y"], w * (y1 - y0) * v["h"] / ((x1 - x0) * (1 - 2 * o["sides"]) * v["w"]) * W / H
    on = lambda a, c: any(a < b[2] and b[0] - ICON < a + w and c < b[3] and b[1] < c + h for u in us for b in u["named"])
    writing = lambda at: sum((r >> round(at[0] * 32) & (1 << round(w * 32)) - 1).bit_count() for u in us for r in u["taken"][round(at[1] * 18):round((at[1] + h) * 18)])
    over, down = round(max(0.0, 1 - x - w), 4), round(max(0.0, 1 - y - h), 4)
    free = [at for at in ((over, y), (x, down), (over, down)) if on(x, y) and not on(*at)]                  # of equally empty ones the one next to it
    return min(free, key=writing, default=None)


def windows(tl, units, takes, o):
    """The camera window of every shot: as it is set now, or aside. The owner: when he speaks of something and the window stands on it, it
    goes to another corner and comes back. Whole shots, so it moves on a cut, and two times near each other are one: for every open menu
    it was 21 times in 24 minutes ("almost every other minute, is there that much of it?"). What is shown close has no camera over it."""
    runs, during = [], lambda u, c: u["take"] == c["take"] and min(u["e"], c["src_out"]) - max(u["s"], c["src_in"]) >= FLASH
    near = [c for c in tl["clips"] if c.get("shot") == "game" and "at" in c["motion"]]
    usual = window(o)
    named = [u for u in units if u.get("named") and movable(takes[u["take"]]) and aside(usual, takes[u["take"]], [u]) and not any(during(u, c) for c in near)]
    for c in tl["clips"]:
        us = [u for u in named if c["kind"] in T.TALK and during(u, c)]
        last = runs[-1] if us and runs and runs[-1][0]["take"] == c["take"] and T.t0(c) - T.t1(runs[-1][1]) < STAY else None
        if last and aside(usual, takes[c["take"]], last[2] + us):
            last[1:] = c, last[2] + us
        elif us:
            runs.append([c, c, us])
    for c in tl["clips"]:
        if "pip" in c and not c["pip"].get("own"):                      # own: put there by hand
            c["pip"] = window(o, c["pip"].get("big"))
            us = next((us for a, b, us in runs if c["take"] == a["take"] and T.t0(a) <= T.t0(c) <= T.t0(b)), None)
            at = us and aside(c["pip"], takes[c["take"]], us)
            if at:
                c["pip"].update(cam_x=at[0], cam_y=at[1])
    return len(runs)


def player_card(tag):
    """The card of a co-player the first time we see him; None for the author."""
    known, k = read_json(PKG / "players.json", {}), re.sub(r"[^a-z0-9_]", "", tag.lower())
    if any(k.startswith(a) for a in known.get("_autor", [])):
        return None
    c = next((v for key, v in known.items() if key[0] != "_" and k.startswith(key)), None) or \
        {"jmeno": tag, "pod": "spoluhráč", "panel": "#15151C", "pruh": "#FFD200", "zare": "#FFD200"}
    return {"text": c["jmeno"], "sub": c["pod"], "panel": c["panel"], "bar": c["pruh"], "glow": c["zare"], "blend": c.get("prechod")}


def closer(ts, long):
    """The slow zooms of a camera shot (long s) in which he says the same at the times ts: each lasts as long as what he says then, and neither starts nor
    ends with a jerk."""
    z, gaps, out = 1 + min(STEP, CLOSER / len(ts)), [b - a for a, b in zip(ts, ts[1:])], []
    for t, gap in zip(ts, gaps + gaps[-1:]):
        d = float(np.clip(min(gap, long - t - 0.1), 0.35, 0.9))
        x = np.linspace(0, 1, round(d * T.FPS) + 1)
        out.append({"t": round(max(0.0, t), 3), "z": round(z, 4), "d": round(d, 3), "way": (x * x * (3 - 2 * x)).round(3).tolist(), "step": True, "why": AGAIN_WHY})
    return out


def repeats(ws):
    """[[when each of them starts, …, when the last one ends]]: the same word, or the same two to four, at least three times in a row."""
    said, out, i = [plain(w["w"]) for w in ws], [], 0
    while i < len(ws):
        rows = []
        for n in range(1, 5):
            k = 1
            while all(said[i:i + n]) and said[i + k * n:i + (k + 1) * n] == said[i:i + n] and ws[i + k * n]["s"] - ws[i + k * n - 1]["e"] <= 1.5:
                k += 1
            rows += [(k * n, -n, k)] * (k >= AGAIN)
        long, n, k = max(rows, default=(1, 0, 0))
        if k:
            out.append([ws[i - j * n]["s"] for j in range(k)] + [ws[i + long - 1]["e"]])
        i += long
    return out


class Director:
    def __init__(self, tl, takes, units, scenes, words, sounds, pack, style, opts, learned, rules_text="", ears=None):
        """ears: {recording: rank.hear()}, laughter and shouting; without it only what the game writes and its bangs are reasons to zoom."""
        self.tl, self.st, self.o, self.L, self.pack = tl, style, opts, learned, pack
        self.takes, self.scenes, self.words, self.snd, self.ears = {t["id"]: t for t in takes}, {s["id"]: s for s in scenes}, words, sounds, ears or {}
        self.units = [u for u in units if u.get("selected")]
        self.yell = {i: max(YELL, float(np.percentile([u["exc"] for u in units if u["take"] == i] or [0], 99))) for i in self.takes}
        self.rng, self.rng_music = random.Random(7), random.Random(7)         # a moved meme must not change the music
        self.rules, self.moments, self.rule_zooms = rules.parse(rules_text), [], []
        self.fun = style["energy"]
        self.minutes = 1.0
        self.shouts = {i: self.screams(i) for i in self.takes}

    def skip(self, t, what, why):
        self.tl["skipped"].append({"t": round(t, 2), "what": what, "why": why})

    # ---------------------------------------------------------------- where things are
    def index(self):
        """The clips by recording and the words as the viewer hears them. After the last change of clips."""
        self.minutes = max(0.2, T.seconds(self.tl) / 60)
        self.main = {}
        for c in self.tl["clips"]:
            if c["kind"] not in ("hook", "card", "freeze"):
                self.main.setdefault(c["take"], []).append(c)
        self.heard = sorted((round(T.at_source(c, w["s"]), 3), round(T.at_source(c, w["e"]), 3)) for c in self.tl["clips"]
                            if c["kind"] in T.TALK for w in self.words.between(c["take"], c["src_in"], c["src_out"]))

    def clip_of(self, take, src):
        return next((c for c in self.main.get(take, []) if c["src_in"] <= src < c["src_out"]), None)

    def after(self, u):
        """(clip, video time) just after a sentence, or None when its end is not in the video."""
        c = self.clip_of(u["take"], u["e"])
        return (c, T.at_source(c, u["e"] + 0.1)) if c and c["kind"] == "talk" else None

    def screams(self, take):
        """[(from, to, what he says)] in times of the recording: where he screams or says "wooow"."""
        snd = self.snd[take]
        loud, real = sound.his(snd, ff.envelope(self.takes[take]["path"]) if "base_db" in snd else None, self.words.talk(take, 0, 1e9))
        if not loud.any():
            return []
        words, spans = self.words.between(take, 0, 1e9), []
        gasps = [(w["s"], w["e"]) for w in words if WOW.fullmatch(plain(w["w"])) and loud[int(w["s"] * 10):int(w["e"] * 10) + 1].max(initial=0) >= sound.LOUD]
        for no, ws in groupby(words, lambda w: plain(w["w"]) in ("nie", "ne", "no")):                       # "nie, nie, nie, nie": one after another, none is long enough
            ws = list(ws)
            if no and len(ws) >= 3 and np.mean(loud[int(ws[0]["s"] * 10):int(ws[-1]["e"] * 10) + 1] >= 1) >= 0.4:
                gasps.append((ws[0]["s"], ws[-1]["e"]))
        for a, b in sorted(sound.screams(loud, real) + gasps):
            if spans and a - spans[-1][1] <= 0.3:
                spans[-1][1] = max(spans[-1][1], b)
            else:
                spans.append([a, b])
        return [(a, b, " ".join(w["w"] for w in self.words.between(take, a - 0.2, b))) for a, b in spans]

    def next_talk(self, t):
        import bisect
        i = bisect.bisect_right(self.heard, (t + 0.25, 1e9))
        return self.heard[i] if i < len(self.heard) else (t + 99, t + 99)

    # ---------------------------------------------------------------- a free place for a picture
    def _room(self, c, t, dur, least, quiet):
        """(start, length) or (None, why not, a start that would work)."""
        cs = self.tl["clips"]
        j = cs.index(c)
        while j + 1 < len(cs) and cs[j + 1]["scene"] == c["scene"] and cs[j + 1]["kind"] in T.TALK:
            j += 1
        t = max(t, T.t0(c), 0.0)
        d = min(dur, T.t1(cs[j]) - 0.1 - t)
        if d < least - 1e-6:
            return None, "scéna končí dřív, než by šlo přečíst", T.t1(cs[j]) - 0.1 - least
        read = next((k for k in cs if "at" in k["motion"] and T.t0(k) < t + d and t < T.t1(k)), None)
        if read:
            return None, "obraz je zrovna přiblížený na text nebo na obličej", T.t1(read) + 0.01
        for x in T.items(self.tl, "look", *T.PICTURES):
            pad = 0 if x["type"] == "look" else 0.3
            if x["t0"] - pad <= t + d and t <= x["t1"] + pad:
                return None, "ve stejnou chvíli už je tu jiný efekt", x["t1"] + pad + 0.01
        if quiet:
            at = t
            while at < t + 3:
                a, b = self.next_talk(at)
                if a - at >= quiet:
                    break
                at = b + 0.05
            if at > t:
                return None, "zvuk by překryl řeč", at if at < t + 3 else None
        return t, d

    def _find_room(self, c, t, dur, least, quiet=0.0):
        """Tries the moment itself, a bit later, and at the very end of a scene over the last words of the line."""
        at = t
        for _ in range(5):
            got = self._room(c, at, dur, least, quiet)
            if got[0] is not None:
                return got
            _, why, other = got
            if other is None or not max(T.t0(c), t - EARLY) <= other <= t + FRESH:
                break
            at = other
        return None, why

    def put(self, c, t, forms, why, prio, quiet=0.0, zoom=True):
        """The first form of the joke that fits: (kind, what, length, least length). kind: meme | vmeme | gag. zoom: whether a gag may bring its own."""
        refused = "nic vhodného v asset packu"
        for kind, what, dur, least in forms:
            pic = self.pack.meme(what) if kind == "meme" else what
            if not pic:
                continue
            got = self._find_room(c, t, dur, least, max(0.6, quiet) if kind == "vmeme" else quiet)
            if got[0] is None:
                refused = got[1]
                continue
            s, d = got
            if kind == "gag":
                return self._draw_gag(c, s, what, why, prio, zoom)
            face = False                                              # the camera is full screen under it: it comes with the cut back or leaves before
            for k in [k for k in self.tl["clips"] if k.get("shot") == "cam" and T.t0(k) < s + d and s < T.t1(k)]:
                if T.t0(k) <= s and s + d - T.t1(k) >= least:
                    s, d = T.t1(k), s + d - T.t1(k)
                elif T.t0(k) - s >= least:
                    d = T.t0(k) - s
                else:
                    face = True
            if kind == "vmeme":
                mid = {"middle": True} if self.st.get("meme_place") == "middle" and not face else {}
                x = T.item(self.tl, "vmeme", s, s + d, why, path=what["path"], title=what["title"], off=what["off"], **mid)
                loud = min(what["dur"], d, max(1.2, self.next_talk(s)[0] - s + 0.8))
                T.item(self.tl, "sfx", s, s + loud, why, owner=x["id"], path=what["path"], title=what["title"], off=what["off"], kind="meme_sound", gain=-6, prio=5)
                return x
            end = max(s + 1.5, self.next_talk(s)[0] + NEVER_LONGER)
            more = {}
            if face:
                more["box"] = BESIDE                                  # his face fills the middle: never over it
            elif self.st.get("meme_place") == "cam" and c.get("shot") == "pip":
                more["box"] = [c["pip"]["cam_x"], c["pip"]["cam_y"], c["pip"]["cam_w"]]
            return T.item(self.tl, "meme", s, min(s + d, end), why, path=pic["path"], title=pic["title"], **more)
        self.skip(t, why, refused)
        return None

    def _draw_gag(self, c, s, key, why, prio, zoom=True):
        _, pattern, looks, texts, punch, dur = GAGS[key]
        x = T.item(self.tl, "look", s, s + dur, why, title=key.upper(), style="none")
        for kind, a, b in looks:
            T.item(self.tl, "look", s + a, s + b, why, owner=x["id"], style=kind)
        for a, b, text, style in texts:
            T.item(self.tl, "text", s + a, s + b, why, owner=x["id"], text=text, style=style)
        if zoom and punch and self.st["punch_per_min"]:
            at = round(s - T.t0(c), 3)                                    # two at once would add up: the one of the gag stays
            c["motion"]["punch"] = [p for p in c["motion"]["punch"] if p.get("gag") or abs(p["t"] - at) > 2.5] + [{"t": at, "why": why, "gag": True, **punch}]
        snd = self.pack.sound(pattern)
        T.item(self.tl, "sfx", s, s + max(dur, 1.5), why, owner=x["id"], path=snd["path"], title=snd["name"], kind="meme_sound", gain=-7, prio=prio)
        return x

    # ---------------------------------------------------------------- 1. time cards
    def cards(self):
        """'5 Minutes Later' where the recording jumps far."""
        if not self.o["web_media"] or self.fun < 0.6 or not self.pack.lib["videos"]:
            return
        least, every, inside = self.st.get("card_gap", 300), self.st.get("card_every", 150), self.st.get("card_inside")
        last, out = -999.0, []
        for b, c in zip([None] + self.tl["clips"], self.tl["clips"]):
            if b and b["kind"] not in ("hook", "card") and b["take"] == c["take"] and (c.get("first") or inside) \
                    and c["src_in"] - b["src_out"] > least and T.t0(c) - last > every:
                v = self.pack.card(c["src_in"] - b["src_out"])
                dur = ff_duration(v["path"]) if v else None
                if dur:
                    out.append((c["id"], v, dur))
                    last = T.t0(c)
        for cid, v, dur in out:
            i = next(i for i, c in enumerate(self.tl["clips"]) if c["id"] == cid)
            T.clip(self.tl, self.tl["clips"][i]["take"], 0.0, dur, self.tl["clips"][i]["scene"] + "_card", "card", at=i,
                   path=v["path"], path_dur=dur, title=Path(v["name"]).stem)
        T.place(self.tl)

    # ---------------------------------------------------------------- 2. the user's rules
    def find_rules(self):
        last, count, taken = {}, {}, []
        for u in self.units:
            got = self.rules and self.after(u)
            if not got:
                continue
            c, t = got
            fight = sum(u["s"] - 3 < h[0] < u["e"] + 2 for h in self.snd[u["take"]]["hits"]) >= 2
            for r in self.rules:
                phrase = rules.said(r, u["text"], u["exc"] > 1.2, fight)
                if not phrase:
                    continue
                if t - last.get(r["name"], -1e9) < (r.get("every") or self.st["meme_gap"]) or any(abs(t - x) < 3 for x in taken):
                    break
                first = plain(phrase).split()[0]
                w = next((w for w in u["words"] if first in plain(w["w"]) and c["src_in"] <= w["s"] < c["src_out"]), None)
                m = {"rule": r, "why": f"tvoje pravidlo [{r['name']}]: „{phrase}“", "clip": c, "t": t, "word": T.at_source(c, w["s"]) if w else t, "n": count.get(r["name"], 0)}
                count[r["name"]], last[r["name"]] = m["n"] + 1, t
                taken.append(t)
                self.moments.append(m)
                if r.get("zoom") in ("silny", "jemny"):
                    self._zoom(c, m["word"], r["zoom"] == "silny", m["why"])
                    self.rule_zooms.append(m["word"])
                if r.get("effect") == "glitch":
                    c["fx"].append({"type": "glitch", "t": round(max(0.0, (w["s"] if w else u["s"]) - c["src_in"]), 3), "why": m["why"]})
                break
        return count

    # ---------------------------------------------------------------- 3. camera
    def _filmed(self, u, window=False):
        """Whether his camera can be shown full screen (or its window made bigger): a small one that is a part of the game's picture cannot."""
        lay = self.takes[u["take"]].get("layout") or {}
        return lay.get("cam") and (lay["type"] != "corner" or not window and lay["cam"][2] - lay["cam"][0] >= 0.3)

    def _tail(self, u, most, there, since=0.0, until=None):
        """(strength, time, (time, clip, from, to, sentence)) of the last seconds of a sentence, from a word on (not before since); None where
        they are not in the video. until: a text, which stays on the screen that long and must be read."""
        ws = [w for w in u["words"] if w["s"] >= since - (picture.LATE if until else 0.05)]
        if until:
            ws = picture.named(ws, u["shown"][3], most)
        s, c = self.scenes.get(u["story"]) or {}, self.clip_of(u["take"], ws[-1]["e"] - 0.05) if ws else None
        ws = [w for w in ws if c and w["s"] >= c["src_in"] - 0.05]
        if not ws or c["kind"] != "talk" or c["id"] in there:
            return None
        end, n = ws[-1]["e"], c["frames"] / T.FPS
        start = next((w["s"] for w in ws if end - w["s"] <= most), ws[-1]["s"])
        after = next((w["s"] for w in self.words.between(c["take"], end + 0.01, c["src_out"])), c["src_out"])
        a, b = [round((x - c["src_in"]) * T.FPS) / T.FPS for x in (max(start - 0.06, since), min(max(end, after - 0.04), end + 0.5))]     # whole frames: nothing moves
        lead = self.words.between(c["take"], c["src_in"], start - 0.05)
        a = 0.0 if a < (FLASH if lead or until else EMPTY) else a
        if until and b - a < READ:                                      # it came up at the end of the sentence: over the next words too
            b = max(b, round(min(n, a + READ + 0.5, until - c["src_in"]) * T.FPS) / T.FPS)
        b, t = n if n - b < (FLASH if after < c["src_out"] or until else EMPTY) else b, T.t0(c) + a
        return (u["heur"] + 0.5 * s.get("live", 0.5), t, (t, c["id"], a, b, u)) if (READ if until else FLASH) <= b - a <= most + 2 else None

    def reactions(self):
        """What is written on the screen when he speaks of it, seen close (picture.look_at_text); the strongest sentences told by his face:
        a hard cut to the full camera or a bigger window with it, and back. In four finished videos of the author the full camera comes
        1.5–2.3 times a minute and mostly stays 1–2.5 s (whole shots with a talking head stayed 6), the window grows from 27 to about
        43 % of the width once or twice a minute and nearly every zoom goes to a menu he talks about."""
        if self.st.get("plain"):
            return
        there, strong = self._to_viewers(), [u for u in self.units if u["strong"] or (self.scenes.get(u["story"]) or {}).get("punch") == u["id"]]
        tails = lambda us, most: [x for u in us if (x := self._tail(u, most, there, *((*u["shown"][4:6], u["e"])[:2] if most == SHOW else ()))) and all(abs(x[1] - y[0]) >= 2 * GROW for y in look + face)]
        look, face = [], []
        read = {plain(x[2][4]["shown"][3])[:24]: x for x in reversed(tails([u for u in self.units if u.get("shown") and shows(self.st)], SHOW))}
        look = strongest_apart(read.values(), SHOW_EVERY)                      # one text is read once
        face = strongest_apart(tails([u for u in strong if self._filmed(u)], REACT), self.st.get("react_every", REACT_EVERY))
        grow = strongest_apart(tails([u for u in strong if self._filmed(u, True) and not u.get("menu")], GROW), self.st["grow_every"]) if self.st.get("grow_every") else []
        cuts, out, close, again = {}, [], [x[4]["id"] for x in face[:round(self.st.get("close_share", 0) * len(face))]], self._again()     # the strongest are first
        close += [u["id"] for *_, u in face if any(a < u["e"] and u["s"] < b for a, b, _ in self.shouts[u["take"]])]              # a scream full screen: onto his face
        for how, xs in (("look", look), ("cam", face), ("big", grow)):
            for _, i, a, b, u in xs:
                if not any(a < y and x < b for x, y, *_ in again.get(i, [])):
                    cuts.setdefault(i, []).append((a, b, how, u))
        for i, xs in again.items():
            cuts.setdefault(i, []).extend(xs)
        for c in self.tl["clips"]:
            at, n, parts = 0.0, c["frames"] / T.FPS, []
            for a, b, how, u in sorted(cuts.get(c["id"], []), key=lambda x: x[0]):
                parts += [(at, a, None, None), (a, b, how, u)]
                at = b
            for a, b, how, u in parts + [(at, n, None, None)]:
                if b - a > 0.02:
                    k = T.part(c, a, b) if parts else c
                    if a > 0:
                        k.update(id=T.new_id(self.tl, "c"), jump=False)                            # the picture changes, the recording runs on
                    if how:
                        k["shot"] = how
                    if how == "again":                                       # the owner: "when there are several same words in a row, a slow zoom on his face after each"
                        k["shot"], k["why"] = "cam", AGAIN_WHY
                        k["motion"].update(base=1.0, push=0.0, focus=[], at=picture.face(self.takes[c["take"]], (k["src_in"] + k["src_out"]) / 2) or [0.5, 0.45], punch=closer([t - a for t in u], b - a))
                    if how == "look":
                        k["motion"].update(base=u["shown"][2], at=u["shown"][:2])
                        k["why"] = f"na obrazovce je „{u['shown'][3]}“, divák si to přečte"
                    spot = how == "cam" and u["id"] in close and picture.face(self.takes[c["take"]], (k["src_in"] + k["src_out"]) / 2)
                    if spot:
                        k["motion"].update(base=DETAIL, at=spot)
                        k["why"] = "detail obličeje na jedné z nejsilnějších vět"
                    out.append(k)
        self.tl["clips"] = out
        T.place(self.tl)

    def _again(self):
        """{clip: [(from, to, "again", [when he says it each time])]}, s of the clip: he repeats himself and his camera can be shown full screen."""
        out = {}
        for c in [c for c in self.tl["clips"] if c["kind"] == "talk" and self._filmed(c)]:
            n = c["frames"] / T.FPS
            for *ts, end in repeats(self.words.between(c["take"], c["src_in"], c["src_out"])):
                after = next((w["s"] for w in self.words.between(c["take"], end + 0.01, c["src_out"])), c["src_out"])
                a, b = [round((x - c["src_in"]) * T.FPS) / T.FPS for x in (ts[0] - 0.06, min(max(end, after - 0.04), end + 0.5))]
                a, b, ts, xs = 0.0 if a < FLASH else a, n if n - b < FLASH else b, [t - c["src_in"] for t in ts], out.setdefault(c["id"], [])
                if xs and a - xs[-1][1] < FLASH:                                # "pohoda, pohoda, pohoda, čil, čil, čil": one shot, it goes on from where it was
                    xs[-1] = (xs[-1][0], b, "again", xs[-1][3] + ts)
                elif b - a >= FLASH:
                    xs.append((a, b, "again", ts))
        return out

    def _zoom(self, c, t, strong, why):
        c["motion"]["punch"].append({"t": round(max(0.0, t - T.t0(c) - 0.04), 3), "z": 1.34 if strong else 1.2, "d": self.st.get("punch_d", 0.14), "why": why})

    def camera(self):
        self._zooms()
        self._look_at()
        self._shots()
        self._moves()

    def _events(self, take):
        """[(time of the recording, kill | death | win)]: what the game wrote on the screen."""
        t = self.takes[take]
        if "moments" in t:
            return [(a, what) for a, _, what in t["moments"]]
        return [(s["e"] - (0 if s["units"] else CALM), s["event"]) for s in self.scenes.values() if s["take"] == take and s.get("event")]        # a project from before 5.1

    def _reasons(self, take):
        """[(how strong, from, to, big, why)] in times of the recording: what happened there that is worth a zoom."""
        out, hits, loud, wrote = [], self.snd[take]["hits"], self.snd[take]["excite"], self._events(take)
        for t, what in wrote:                                           # it is written a moment later: the loudest bang before it was the one
            at = max((h for h in hits if t - LATE[what] <= h[0] <= t + 0.5), key=lambda h: h[1], default=[t - 1.0])[0]
            out.append((3.0, at, at + 1.5, True, WHY[what]))
        for u in [u for u in self.units if u["take"] == take and u["words"]]:
            if u["exc"] >= self.yell[take]:
                w = max(u["words"], key=lambda w: max(loud[int(w["s"] * 10):int(w["e"] * 10) + 1], default=0))
                out.append((2.0 + u["exc"] / 10, w["s"], u["e"], True, f"výkřik „{w['w']}“"))
            if not wrote and DIED.search(plain(u["text"])):
                out.append((2.0, u["s"], u["s"] + 1.5, False, WHY["death"]))
        v, n = self.ears.get(take), len(rank.LAUGH)
        for row, why in ((v[:, :n].max(1), "smích"), (v[:, n:].max(1), "výkřik")) if v is not None and len(v) else ():
            spans = []
            for i in np.flatnonzero(row >= HEARD_IT):
                if spans and i - spans[-1][1] <= 2:
                    spans[-1][1] = i
                else:
                    spans.append([i, i])
            for i, j in spans:
                a, b = i * rank.HOP, (j + 2) * rank.HOP                 # a row hears 0.96 s
                c, sure = self.clip_of(take, a + 0.2), float(row[i:j + 1].max())
                mine = self.words.talk(take, a, b) or any(abs(t - a) <= 4 for t, _ in wrote)
                if why == "smích" or mine or c and c["kind"] == "action":          # somebody else screams: worth it only in a fight, not behind his talk
                    out.append((2.0 + sure, a + 0.2, b, why != "smích", why if why == "smích" or mine else "křik ve hře"))
        for h in hits:
            c = self.clip_of(take, h[0])
            if h[1] >= BANG:
                out.append((1.0 + h[1] / 10, h[0], h[0] + 1.0, False, "rána"))
            elif not wrote and not self.st.get("films") and c and c["kind"] == "action" and any(p <= h[0] <= q and w >= FIGHT for p, q, w in self.snd[take]["action"]):
                # a real fight: a bang while he went through a shopping basket got a zoom too, and in a story it is a door, steps or people talking
                out.append((h[1] / 10, h[0], h[0] + 1.0, False, "zásah v boji"))
        return out

    def _zooms(self):
        """Punch-ins where somebody laughs, shouts, is hit or dies, the strongest first. Where nothing of it happens the picture stays."""
        cands, there = [], self._to_viewers()                           # a hello to the viewers needs no zoom with a thud
        for take in self.main:
            for strength, a, b, big, why in self._reasons(take) if self.st["punch_per_min"] else ():
                c = self.clip_of(take, a)
                if c and c["kind"] in ("talk", "action") and not c.get("shot") and c["id"] not in there and c["src_out"] - c["src_in"] >= 2 * FLASH:      # one emphasis is enough
                    t = T.at_source(c, min(a, c["src_out"] - FLASH))
                    cands.append((strength, t, c, big, why, t + min(REACT + 1, max(1.2, b - a + 0.4))))
        used, per = list(self.rule_zooms), self.st["punch_per_min"]
        for _, t, c, big, why, end in sorted(cands, key=lambda x: (-x[0], x[1])):
            if len(used) >= int(per * self.minutes):
                break
            if all(abs(t - x) >= max(3, 20 / per) for x in used):       # few of them are spread over the whole video
                used.append(t)
                self._zoom(c, t, big, why)
                if len(used) > max(1, self.st.get("hits", 1.0) * per * self.minutes):
                    c["motion"]["punch"][-1]["soft"] = True             # only the strongest ones land with a thud
                if T.t1(c) - end > FLASH:                               # it ends with what it was for, not with the shot (8 s without the game's menu)
                    c["motion"]["punch"][-1]["until"] = round(end - T.t0(c), 3)

    def _far(self):
        """The clips before which the video goes somewhere else: the next game, another recording, a long jump."""
        out, last, over = set(), None, False
        for c in self.tl["clips"]:
            if c["kind"] in ("card", "hook"):                           # a card stands between the two, the teaser before all of it
                continue
            if last:
                jump = abs(c["src_in"] - last["src_out"]) if c["take"] == last["take"] else 1e9
                over = over or any(what != "kill" and last["src_in"] <= t < c["src_in"] for t, what in self._events(c["take"]))
                if jump >= (NEXT_GAME if over else FAR):
                    out.add(c["id"])
                    over = False
            last = c
        return out

    def _look_at(self):
        """Onto the map or the ammo when somebody speaks of it, onto a co-player who is on screen (checked in the picture)."""
        last, met = -99.0, set()
        for c in self.tl["clips"] if self.st["punch_per_min"] else []:
            lay = (self.takes.get(c["take"]) or {}).get("layout") or {}
            if c["kind"] != "talk" or lay.get("game_name") != "fortnite" or lay.get("cam"):
                continue
            for w in self.words.between(c["take"], c["src_in"], c["src_out"] - 1.0):
                spot, t = w.get("hud") or w.get("look"), T.at_source(c, w["s"])
                if not spot or t - last < 8:
                    continue
                rel = round(w["s"] - c["src_in"], 3)
                m = c["motion"]
                m["punch"] = [p for p in m["punch"] if abs(p["t"] - rel) > 1.8]
                m["focus"].append({"t": rel, "hold": round(min(1.4, c["src_out"] - w["s"] - 0.5), 2), "z": 2.0, "x": spot[0], "y": spot[1],
                                   "why": f"mluví o „{w['w']}“ a je to vidět na obrazovce"})
                last = t
                card = len(spot) > 2 and spot[2] not in met and player_card(spot[2])
                if len(spot) > 2:
                    met.add(spot[2])
                if card:
                    T.item(self.tl, "text", t + 0.15, t + 2.8, "spoluhráč poprvé v záběru", style="nick", **card)

    def _shots(self):
        """A recording with a camera: reactions and words to the viewers full screen, the game alone in action, otherwise the game with a small camera."""
        there = self._to_viewers()
        for c in self.tl["clips"]:
            lay = (self.takes.get(c["take"]) or {}).get("layout") or {}
            near = c.get("shot") == "look"
            if near:
                c["shot"] = None
            if not lay.get("cam") or c["kind"] == "card" or not picture.camera(self.takes[c["take"]], c["src_in"], c["src_out"]):
                continue
            grown, big = c.get("shot") == "big", c.get("shot") == "cam" or c["id"] in there
            c["cam_box"], c["game_box"] = lay["cam"], lay["game"]
            if lay["type"] == "corner":                              # already in the picture; a small one would be blurry in full
                big = big and lay["cam"][2] - lay["cam"][0] >= 0.3
                c["shot"] = "cam" if big else None
            else:
                wild = [(max(a, c["src_in"]), min(b, c["src_out"]), what) for a, b, what in self.shouts[c["take"]] if min(b, c["src_out"]) - max(a, c["src_in"]) >= 0.2]
                c["shot"] = "cam" if big else "pip" if (c["kind"] in T.TALK or wild) and not near else "game"
                c["pip"] = {"big": grown}
                if wild and c["shot"] == "pip" and not self.st.get("plain"):       # the owner: "when he screams, let the camera shake there where it is, only while he screams"
                    c["motion"]["fright"] = [{"t": round((a - c["src_in"]) / c["speed"], 3), "d": round((b - a) / c["speed"], 3), "why": f"výkřik „{what[:40]}“"} for a, b, what in wild]
        self.away = windows(self.tl, self.units, self.takes, self.o)

    def _to_viewers(self):
        """The first and the last seconds of the video, where the player speaks to the viewers: clips shown with the camera full screen."""
        n, end, talk = self.st.get("cam_ends") or 0, T.seconds(self.tl), [c for c in self.tl["clips"] if c["kind"] == "talk"]
        mid = lambda c: (T.t0(c) + T.t1(c)) / 2
        return {c["id"] for c in talk if mid(c) < T.t0(talk[0]) + n or mid(c) > end - n} | {talk[0]["id"], talk[-1]["id"]} if n and talk else set()

    def ends(self):
        """A shot that runs on past those seconds is divided between two sentences and the rest of it shows the game: at one start he
        spoke of the day in the game and of his clothes and the game came ten seconds later."""
        n, talk = self.st.get("cam_ends") or 0, [c for c in self.tl["clips"] if c["kind"] == "talk"]
        for t in (T.t0(talk[0]) + n, T.seconds(self.tl) - n) if n and talk else ():
            c = next((c for c in self.tl["clips"] if c["kind"] == "talk" and T.t0(c) < t < T.t1(c)), None)
            us = sorted((u["s"], u["e"]) for u in self.units if c and u["take"] == c["take"] and c["src_in"] <= u["s"] < c["src_out"])
            at = min((T.at_source(c, (max(a[1], b[0]) + a[1]) / 2) - T.t0(c) for a, b in zip(us, us[1:])), key=lambda x: abs(x + T.t0(c) - t), default=0)
            at, long = round(at * T.FPS) / T.FPS, c["frames"] / T.FPS if c else 0
            if REACT <= at <= long - REACT:
                rest = T.part(c, at, long)
                rest.update(id=T.new_id(self.tl, "c"), jump=False)                             # the picture changes, the recording runs on
                i = self.tl["clips"].index(c)
                self.tl["clips"][i:i + 1] = [T.part(c, 0, at), rest]
                T.place(self.tl)

    def _moves(self):
        cs, flip, far = self.tl["clips"], False, self._far()
        for c in cs:
            m, dur = c["motion"], c["frames"] / T.FPS
            if "at" in m:                                               # it stands on what he reads
                continue
            flip = bool(c.get("jump")) and not flip and not self.st.get("plain")                   # a jump cut alternates the framing a little
            m["base"] = self.st.get("flip", 1.06) if flip else 1.0
            if c["kind"] in ("card", "film"):                          # a cutscene has its own camera
                m["base"] = 1.0
                continue
            if c["kind"] in ("slowmo", "freeze") and not self.st["punch_per_min"]:
                pass
            elif c["kind"] == "slowmo":
                m["base"], m["push"] = 1.08, round(0.10 / max(dur, 0.5), 4)
            elif c["kind"] == "freeze":
                m["base"], m["push"] = 1.15, round(0.25 / dur, 4)
            elif not m["punch"] and dur > 2 and m["base"] == 1.0:
                m["push"] = round(self.st["push"] / dur, 4)
            if c["kind"] in ("talk", "action", "hook"):
                for h in [h for h in self.snd[c["take"]]["hits"] if c["src_in"] < h[0] < c["src_out"] and h[1] > 2.6][:3]:
                    a, t = min(18.0, 6 + 4 * (h[1] - 2.6)), (h[0] - c["src_in"]) / c["speed"]
                    if a >= 10 or c["kind"] == "action" or any(abs(p["t"] - t) <= 1.5 for p in m["punch"]):    # in talk only a hard hit
                        m["shake"].append({"t": round(t, 3), "a": round(a, 1), "why": f"rána nebo výkřik (síla {a:.0f})"})
            m["trans"] = "whip" if c["id"] in far else None
        if len(cs) > 1 and cs[0]["kind"] == "hook" and self.st["trans_per_min"] != 0:
            cs[1]["motion"]["trans"] = "rewind"
        ok = {id(s) for s in strongest([(s["a"], T.t0(c) + s["t"], s) for c in cs for s in c["motion"]["shake"]], self.st["shake_per_min"], self.minutes)}
        whips = [(abs(c["src_in"] - b["src_out"]) if b["take"] == c["take"] else 1e9, T.t0(c), c["id"]) for b, c in zip(cs, cs[1:]) if c["motion"]["trans"] == "whip"]
        keep = set(strongest(whips, self.st["trans_per_min"], self.minutes))
        for c in cs:
            c["motion"]["shake"] = [s for s in c["motion"]["shake"] if id(s) in ok]
            if c["motion"]["trans"] == "whip" and c["id"] not in keep:
                c["motion"]["trans"] = None

    # ---------------------------------------------------------------- 4. text
    def captions(self):
        if self.o["captions_mode"] == "punch":
            last = -99.0
            for u in self.units:
                if (self.scenes.get(u["story"]) or {}).get("punch") != u["id"]:
                    continue
                g = []
                for w in reversed(u["words"]):
                    if g and (g[0]["s"] - w["e"] > 0.35 or w["w"][-1] in ".?!,") or len(g) == 3 or len(" ".join(x["w"] for x in [w] + g)) > 18:
                        break
                    g.insert(0, w)
                c = g and self.clip_of(u["take"], g[0]["s"])
                t = c and T.at_source(c, g[0]["s"])
                if c and c["kind"] == "talk" and np.mean([w["p"] for w in g]) >= 0.72 and t - last >= 7:
                    T.item(self.tl, "text", max(0, t - 0.03), min(t + 1.25, T.t1(c)), "pointa", text=" ".join(w["w"] for w in g).strip(" ,."), style="punch")
                    last = t
        elif self.o["captions_mode"] == "full":
            for c in self.tl["clips"]:
                if c["kind"] not in T.TALK:
                    continue
                g, out = [], []
                for w in [w for w in self.words.between(c["take"], c["src_in"], c["src_out"]) if w["p"] >= 0.45] + [None]:
                    if g and (w is None or w["s"] - g[-1]["e"] > 0.3 or len(g) == 3 or g[-1]["w"][-1] in ".!?," or len(" ".join(x["w"] for x in g + [w])) > 16):
                        s = T.at_source(c, g[0]["s"])
                        out.append([s, min(T.t1(c), max(T.at_source(c, g[-1]["e"]) + 0.08, s + 0.5)), " ".join(x["w"] for x in g)])
                        g = []
                    if w:
                        g.append(w)
                for x, y in zip(out, out[1:] + [[1e9]]):
                    if min(x[1], y[0]) - x[0] >= 0.15:
                        T.item(self.tl, "text", x[0], min(x[1], y[0]), "titulky", text=x[2], style="cap")
        for c in self.tl["clips"]:
            if c["kind"] == "freeze":
                T.item(self.tl, "text", T.t0(c), T.t1(c), "největší rána přestřelky", text="BOOM", style="freeze")

    # ---------------------------------------------------------------- 5. pictures, memes, jokes
    def pictures(self):
        if not self.o["web_media"]:
            return
        self._things()
        ruled = [x["t0"] for m in self.moments if (x := self._rule_meme(m))]
        self._memes(ruled)

    def _things(self):
        """A picture of what somebody names: a person, a car, a gun, a Fortnite skin."""
        if not catalog.online():
            self.skip(0, "obrázky zmíněných věcí", "počítač není připojený k internetu")
            return
        skins = catalog.outfits() if any((t.get("layout") or {}).get("game_name") == "fortnite" for t in self.takes.values()) else {}
        marks = []
        for u in self.units:
            if u.get("mention"):
                k = plain(u["mention"].split()[0])[:5]
                w = next((w for w in u["words"] if k in plain(w["w"])), u["words"][0])
                if w.get("p", 1.0) >= HEARD:                           # a misheard word ("som Jakam") brought a photo of an Indian forest
                    marks.append((u["take"], w["s"], u["mention"], lambda n=u["mention"]: catalog.real(n)))
            ws, i = [plain(w["w"]) for w in u["words"]], 0
            while skins and i < len(ws):
                n = next((n for k in (3, 2, 1) if len(ws[i:i + k]) == k and (n := " ".join(ws[i:i + k])) in skins
                          and (len(n) >= 6 or u["words"][i]["w"][:1].isupper())), None)       # "dali" (gave) is not the skin Dalí
                if n:
                    marks.append((u["take"], u["words"][i]["s"], n, lambda n=n: catalog.outfit(n)))
                i += len(n.split()) if n else 1
        used, last = {}, -99.0
        for take, src, name, fetch in sorted(marks, key=lambda m: m[:2]):
            c = self.clip_of(take, src)
            t = T.at_source(c, src) if c and c["kind"] == "talk" else None
            if t is None or t - used.get(name.lower(), -999) < 180 or t - last < 12:
                continue
            pic = fetch()
            if not pic:
                self.skip(t, f"obrázek „{name}“", "volný obrázek nenalezen")
                continue
            got = self._find_room(c, t, 2.4, 2.4)
            if got[0] is None:
                self.skip(t, f"obrázek „{name}“", got[1])
                continue
            T.item(self.tl, "photo", got[0], got[0] + got[1], f"hráč zmínil „{name}“", path=pic["path"], title=pic["title"])
            used[name.lower()] = last = got[0]
            if pic.get("credit"):
                self.tl["credits"].append(pic["credit"])

    def _videos(self):
        cut = self.L.get("vmeme_cut", {})                              # how the user trimmed them
        return {k: dict(v, off=cut[v["path"]][0], dur=cut[v["path"]][1] or v["dur"]) if v["path"] in cut else v for k, v in self.pack.videos().items()}

    def _rule_meme(self, m):
        r, vids = m["rule"], self._videos()
        at = m["word"] if r.get("when") == "hned" else m["t"]
        gap, ln = self.next_talk(at)[0] - at, r.get("length")
        names, forms, pics = r.get("memes", []), [], self.pack.picture_names()
        dur = ln if isinstance(ln, float) else min(3.0, max(1.6, gap)) if ln == "next" else min(2.2, max(1.6, gap + 0.4))
        k = m["n"] % len(names) if names else 0                        # they take turns
        for name in names[k:] + names[:k]:
            n = plain(name)
            v = next((v for v in vids.values() if n == plain(v["title"])), None) or next((v for v in vids.values() if n in plain(v["title"])), None)
            p = next((k for k, t in pics if n == plain(t)), None) or next((k for k, t in pics if n in plain(t)), None)
            if v:
                forms.append(("vmeme", v, ln if isinstance(ln, float) else max(2.0, v["dur"]), 1.5))
            elif p:
                forms.append(("meme", p, dur, min(dur, 1.3)))
        gag = RULE_EFFECT.get(r.get("effect"))
        if gag and self.pack.sound(GAGS[gag][1]):
            forms.append(("gag", gag, GAGS[gag][5], GAGS[gag][5]))
        return self.put(m["clip"], at, forms, m["why"], 5, 0.6 if r.get("when") == "v pauze" else 0.0) if forms else None

    def _memes(self, ruled):
        """The AI's memes: strongest moments first, spaced out, each only once in a video."""
        cands, vids = [], self._videos()
        for u in self.units:
            m = u.get("meme")
            got = m and m["fit"] >= self.st["meme_fit"] and m["strength"] >= self.st["meme_gate"] and self.after(u)
            if got and (not ruled or m["fit"] >= SURE_FIT and m["strength"] >= SURE_POWER):
                cands.append((m["strength"] + 4 * m["fit"], got[1], got[0], u, m))
        taken, last = [(t, 0, None) for t in ruled], None
        learned = lambda key: self.L[key][1] if self.L.get(key, [0])[0] >= 3 else None
        for _, t, c, u, m in sorted(cands, key=lambda x: -x[0]):
            near = next((x for x in taken if abs(x[0] - t) < self.st["meme_gap"] * (0.6 if max(x[1], m["strength"]) >= PEAK else 1)), None)
            if t < 3 or near or any(x[2] == m["key"] for x in taken):
                if near:
                    self.skip(t, f"meme {m['key'].removeprefix('vid:')}", f"{abs(near[0] - t):.0f} s od silnějšího")
                continue
            pause, ev = self.next_talk(t)[0] - t, u["events"][0]
            dur = min(3.0, max(1.3, learned("meme_len"))) if learned("meme_len") else max(1.6, min(2.6 if pause > 2.5 else 2.2, pause + 0.4))
            forms = [("vmeme", vids[m["key"]], max(2.0, vids[m["key"]]["dur"]), 1.5)] if m["key"] in vids else [("meme", m["key"], dur, 1.3)]
            if m.get("still"):
                forms.append(("meme", m["still"], dur, 1.3))
            gag = {"death": "wasted", "kill": "passed", "win": "passed", "surprise": "vineboom", "scared": "vineboom"}.get(ev)
            if gag and self.fun >= (1.0 if gag == "vineboom" else 0.6) and self.pack.sound(GAGS[gag][1]) and \
                    all(x.get("title") != gag.upper() or abs(x["t0"] - t) > 150 for x in T.items(self.tl, "look")):
                forms.append(("gag", gag, GAGS[gag][5], GAGS[gag][5]))
            forms.sort(key=lambda f: f[0] == last and len(forms) > 1)    # not the same form twice in a row
            shift = max(-1.0, min(1.0, learned("meme_shift") or 0.0))
            x = self.put(c, t + shift, forms, f"{'vrchol' if m['strength'] >= PEAK else 'silný moment'} ({ev}): „{u['text'][:60]}“", 4 if m["strength"] >= PEAK else 3, zoom=ev != "surprise")
            if x:
                u["joked"] = True
                taken.append((t, m["strength"], m["key"]))
                last = {"look": "gag"}.get(x["type"], x["type"])

    def jokes(self):
        """Deaths, fails, awkward silence… the way an editor jokes about them; the variants take turns."""
        if not self.st.get("jokes", self.st["punch_per_min"] >= 1):    # calm and horror: nothing over the atmosphere
            return 0
        have, used, last, n = {k for k, v in GAGS.items() if self.pack.sound(v[1])}, {}, -1e9, 0
        for u in self.units:
            got = u.get("gag") and self.after(u)
            if not got:
                continue
            c, t = got
            soft = u["gag"] in ("absurdita", "hloupost", "trapnost")    # the AI sees these everywhere: only in a really lively scene
            lively = (self.scenes.get(u["story"]) or {}).get("live", 0.5)
            if t - last < (45 if soft else 20) or soft and lively < 0.7:
                continue
            ok = [k for k, v in GAGS.items() if u["gag"] in v[0] and k in have and t - used.get(k, -1e9) >= 150]
            if ok:
                k = min(ok, key=lambda k: used.get(k, -1e9))
                x = self.put(c, t, [("gag", k, GAGS[k][5], min(1.0, GAGS[k][5]))], f"{GAG_NAMES[u['gag']]}: {u.get('gag_why') or u['text'][:60]}", 4, zoom=not soft)
                if x:
                    used[k] = last = x["t0"]
                    n += 1
        return n

    # ---------------------------------------------------------------- 6. sounds
    def sounds(self):
        want, hyper, small, jumps, riser = [], self.fun >= 1, 0, 0, -99.0

        def add(kind, t, gain, why, prio, **more):
            want.append({"kind": kind, "t": t, "gain": gain, "why": why, "prio": prio, **more})
        for m in self.moments:
            names = m["rule"].get("sounds")
            f = names and self.pack.named_sound(names[m["n"] % len(names)])
            if f:
                add("rule", m["word"] if m["rule"].get("when") == "hned" else m["t"], -10, m["why"], 5, file=f)
        for c in self.tl["clips"]:
            t, m = T.t0(c), c["motion"]
            if m["trans"]:
                add("whoosh" if m["trans"] == "whip" else "rewind", t - 0.05 if m["trans"] == "whip" and not m.get("move") else t, -12, "přechod na jinou scénu", 3)
            for p in m["punch"]:
                if p.get("gag") or p.get("step"):
                    continue                                            # a gag has its own sound, going closer word by word has none
                if p.get("soft"):
                    add("whoosh", t + p["t"] - 0.05, -17, p["why"], 2)
                elif p["z"] > 1.25:
                    add("impact", t + p["t"] + p["d"], -12, p["why"], 2)
                    if hyper and p["t"] > 1.4 and t - riser > 45:
                        add("riser", t + p["t"] - 1.2, -17, "náběh na pointu", 1)
                        riser = t
                elif hyper:
                    small += 1
                    if small % 2:
                        add("whoosh", t + p["t"], -19, p["why"], 1)
            if hyper and c.get("jump") and not m["trans"]:
                jumps += 1
                if jumps % 3 == 1:
                    add("whoosh", t - 0.03, -20, "střih", 1)
            for f in m["focus"]:
                add("whoosh", t + f["t"] - 0.1, -16, f["why"], 2)
            if c.get("shot") == "game" and "at" in m or c.get("shot") == "look":
                add("whoosh", t - 0.05, -19, c["why"], 1)
            if c["kind"] == "freeze":
                add("impact", t, -9, "největší rána přestřelky", 4)
            for f in c["fx"]:
                add("glitch", t + f["t"], -13, f["why"], 3)
        for x in T.items(self.tl, "meme", "photo"):
            add("whoosh" if presets.slides(self.tl, x) else "pop", x["t0"], -13, x["title"], 4, owner=x["id"])
        for x in T.items(self.tl, "text"):
            if x["style"] == "punch":
                add("pop", x["t0"], -16, x["why"], 1, owner=x["id"])
        if hyper and not self.rules:                                    # a sound joke alone only where the AI is sure something happened
            for u in self.units:
                got = u.get("meme") and u.get("events") and not u.get("joked") and self.after(u)
                if got:
                    add("event", got[1] - 0.05, -10, f"{u['events'][0]}: „{u['text'][:50]}“", 3, event=u["events"][0])
        own = [x["t0"] for x in T.items(self.tl, "sfx")]                # sounds of memes are in already
        budget, keep = max(0, int(self.st["sfx_per_min"] * self.minutes) - len(own)), []
        for e in sorted(want, key=lambda e: (-e["prio"], e["t"])):
            if len(keep) < budget and all(abs(e["t"] - t) > 0.45 for t in own + [k["t"] for k in keep]):
                keep.append(e)
        for e in sorted(keep, key=lambda e: e["t"]):
            f = e.get("file") or (self.pack.event_sound(e["event"], self.rng) if e["kind"] == "event" else self.pack.effect(e["kind"], self.rng)) \
                or ({"glitch": "impact", "rewind": "whoosh"}.get(e["kind"]) and self.pack.effect({"glitch": "impact", "rewind": "whoosh"}[e["kind"]], self.rng))
            if f:
                t = max(0.0, e["t"])
                T.item(self.tl, "sfx", t, t + min(4.0, ff_duration(f["path"]) or 4.0), e["why"], path=f["path"], title=f["name"], kind=e["kind"],
                       gain=e["gain"], prio=e["prio"], **({"owner": e["owner"]} if e.get("owner") else {}))

    # ---------------------------------------------------------------- 7. music
    def music(self):
        self.tl["mix"] = dict(MUSIC)
        if not self.o["music"]:
            return
        lib = [m for m in self.pack.lib["music"] if m["name"] not in self.pack.bad and Path(m["path"]).is_file()]
        pool, spare = [m for m in lib if m["risk"] == "low"], [] if self.o["safe_music"] else [m for m in lib if m["risk"] == "unknown"]
        if len(pool) < 8:
            pool, spare = pool + spare, []
        if not pool:
            return
        sounds = {m["path"]: sound.character(m["path"]) for m in pool}  # how each track really sounds, ranked inside this pack
        drives = sorted(x["drive"] for x in sounds.values())
        rank = lambda m: bisect_left(drives, sounds.setdefault(m["path"], sound.character(m["path"]))["drive"]) / max(1, len(drives) - 1)
        of = lambda m: m["mood"] if m["mood"] != "any" else "hype" if rank(m) > 0.8 else "chill" if sounds[m["path"]]["bright"] < 0.25 else "funny"
        suits, blocks, used, last = self.st.get("music") or genre.CAREFUL["music"], [[]], [], None
        for c in self.tl["clips"]:
            if c.get("first") and blocks[-1] and T.t0(c) - T.t0(blocks[-1][0]) > 60:
                blocks.append([])
            blocks[-1].append(c)
        if self.o["music_where"] == "ends":
            cs = self.tl["clips"]
            first = [c for c in cs if T.t0(c) < INTRO]
            blocks = [b for b in (first, [c for c in cs[len(first):] if T.t1(c) > T.t1(cs[-1]) - OUTRO]) if b]
        title = lambda m: re.split(r"\(", re.sub(r"\[.*?\]|\.\w+$", "", m["name"]))[0].strip().lower()     # one track in two folders

        def tracks(mood, goal):
            """(tracks of this mood to choose from, whether nobody heard them yet). goal: how much drive they should have."""
            mine = sorted((m for m in pool if of(m) == mood), key=lambda m: abs(rank(m) - goal))
            new = [m for m in mine if title(m) not in used][:3]
            if not new:
                new = [m for m in spare if m["mood"] == mood and title(m) not in used]
                new = sorted(self.rng_music.sample(new, min(3, len(new))), key=lambda m: abs(rank(m) - goal))[:1]      # measuring one takes a second
            return new or [m for m in mine if title(m) != used[-1]][:3] or mine, bool(new)
        for cs in blocks:
            a, b = T.t0(cs[0]), T.t1(cs[-1])
            action = sum(c["kind"] in ("action", "slowmo") or len(c["motion"]["shake"]) for c in cs)
            ids = {c["scene"] for c in cs}
            ev = [e for u in self.units if u["story"] in ids for e in (u.get("events") or events_of(u["text"]))[:1]]
            mood, busy = feeling(suits, action, ev)
            if mood == last and len(blocks) > 2 and self.rng_music.random() < 0.5:
                mood = next((m for m in suits[0] if m != last), mood)
            for mood in dict.fromkeys((mood, *suits[0])):
                fit, new = tracks(mood, min(1.0, DRIVE[mood] + 0.15 * (action >= 4) - CALMER * (not busy and mood in ("hype", "tense"))))
                if fit:
                    break
            last = mood
            if not fit or mood == "tense" and not new and not busy:           # two dark tracks in the pack would play eight times each
                self.skip(a, "hudba", "ticho: napjatou hudbu z balíčku už divák slyšel" if fit else f"v balíčku není žádná {FEELS[mood]} hudba")
                continue
            m = self.rng_music.choice(fit)
            used.append(title(m))
            T.item(self.tl, "music", a, b, f"{FEELS[mood]} nálada" + (", velká akce" if action >= 4 else ""), path=m["path"], title=m["name"], risk=m["risk"],
                   mood=mood, off=sound.beats(m["path"])["first"])
        self._drops()

    def _drops(self):
        """The music stops just before the strongest punchlines: the silence makes them land."""
        loud = [(x["t0"] - 1, x["t1"] + 1) for x in T.items(self.tl, "sfx") if x["kind"] == "meme_sound"]
        if self.rules:
            cands = [(1.0, m["word"], m["why"], -40 if m["rule"]["music"] == "stopka" else -10) for m in self.moments if m["rule"].get("music") in ("stopka", "ztlumit")]
        else:
            cands = []
            for s in self.scenes.values() if self.o["music_where"] == "all" else []:
                alive = s.get("live", s["score"])
                u = alive >= 0.8 and next((u for u in self.units if u["id"] == s["punch"] and u["words"]), None)
                c = u and self.clip_of(u["take"], u["words"][-1]["s"])
                if c:
                    cands.append((alive, T.at_source(c, u["words"][-1]["s"]), f"pointa silné scény „{s['title']}“", -40))
        done, gap = [], 0 if self.rules else self.st["meme_gap"] * 1.5
        for _, t, why, db in sorted(cands, key=lambda c: -c[0]):
            if all(abs(t - x) >= max(gap, 2) for x in done) and not any(a <= t <= b for a, b in loud) and \
                    any(m["t0"] <= t - 0.45 and t + 1.4 <= m["t1"] for m in T.items(self.tl, "music")):
                T.item(self.tl, "drop", t - 0.45, t + 1.4, why, at=round(t, 3), db=db)
                done.append(t)

    # ---------------------------------------------------------------- all of it
    def run(self, progress=lambda f, m="": None):
        self.cards()
        self.ends()
        self.index()
        self.reactions()
        self.index()
        self.find_rules()
        progress(0.2, "Pohyb kamery")
        self.camera()
        self.captions()
        progress(0.35, "Memy a obrázky")
        self.pictures()
        self.jokes()
        presets.give(self.tl, self.pack.lib.get("presets") or [])
        for c in self.tl["clips"]:                                      # two effects at once fight: no shake under a picture
            c["motion"]["shake"] = [s for s in c["motion"]["shake"] if not any(x["t0"] <= T.t0(c) + s["t"] <= x["t1"] for x in T.items(self.tl, *T.PICTURES))]
        progress(0.7, "Zvuky a hudba")
        self.sounds()
        self.music()
        return self.tl


def strongest_apart(cands, gap):
    out, used = [], []
    for _, t, x in sorted(cands, key=lambda c: -c[0]):
        if all(abs(t - u) >= gap for u in used):
            out.append(x)
            used.append(t)
    return out


def ff_duration(path):
    from .. import ff
    return ff.duration(path)
