"""Chosen scenes → shots. A cut falls into the quietest place and never inside a spoken word."""
import bisect
import copy

import numpy as np

from ..settings import FPS
from ..brain.scenes import FIGHT, LEAD, LINGER, SAME
from . import timeline as T

BREATH = 0.3          # after a punchline that ends a shot: the joke lands
STANDS_OUT = 1.5      # slow motion only into a hit this many times louder than the others: slamming doors are not a fight
FIGHT_MAX = 10.0      # a fight inside a conversation, seconds
TOUCH = 1.0           # s left out of the recording between shots that still touch
QUIET = 12.0                 # dB: the game is heard when it is at most this much under his voice
RING, ISLAND = 0.2, 1.0      # s around a word or a sound that stay with it; a shorter noise in a silence is no reason to keep it
LEAST, FLASH = 0.6, 0.45     # s: a shorter pause is not worth a cut whatever the style says; a shorter piece of a shot is a flash
LAND = 0.4                   # s of silence more after the last words of a situation (before the next ones: half)


class Words:
    """All spoken words of each recording, also those of sentences left out: they are heard too when a shot covers them."""

    def __init__(self, units):
        self.by = {}
        for u in units:
            self.by.setdefault(u["take"], []).extend(u["words"])
        for k, ws in self.by.items():
            ws.sort(key=lambda w: w["s"])
        self.starts = {k: [w["s"] for w in ws] for k, ws in self.by.items()}

    def between(self, take, a, b):
        s = self.starts.get(take, [])
        return self.by.get(take, [])[bisect.bisect_left(s, a):bisect.bisect_left(s, b)]

    def clear(self, take, t, lo, hi):
        """t, or the nearer edge of the word it would cut (when that edge lies in lo–hi)."""
        for w in reversed(self.between(take, t - 5, t)):
            if w["s"] + 0.03 < t < w["e"] - 0.03:
                ok = [x for x in (w["s"] - 0.02, w["e"] + 0.02) if lo <= x <= hi]
                return min(ok, key=lambda x: abs(x - t)) if ok else t
        return t


def _spans(m):
    """[(from, to)] of the stretches where it is true."""
    e = np.flatnonzero(np.diff(np.r_[0, np.asarray(m, np.int8), 0]))
    return list(zip(e[::2].tolist(), e[1::2].tolist()))


def quietest(env, a, b, prefer):
    """The quietest moment in a–b (100 values a second); of equally quiet ones the closest to `prefer`."""
    i, j = max(0, int(a * 100)), min(len(env) - 1, int(b * 100))
    if j <= i:
        return prefer
    ok = np.where(env[i:j + 1] <= env[i:j + 1].min() + 3)[0] + i
    return float(ok[np.argmin(np.abs(ok - prefer * 100))] / 100)


class Cutter:
    def __init__(self, tl, takes, units, envs, sounds, style, effects):
        self.tl, self.takes, self.env, self.snd = tl, {t["id"]: t for t in takes}, envs, sounds
        self.units, self.words, self.style, self.effects = {u["id"]: u for u in units}, Words(units), style, effects
        self.heard = {}                                                     # recording → from how loud its sounds are heard

    def before(self, take, s, pad):
        t = quietest(self.env[take], s - 0.6, s - 0.05, s - pad)
        return max(0.0, self.words.clear(take, t, s - 1, s))

    def after(self, take, e, pad, extra=0.0):
        t = quietest(self.env[take], e + 0.05, e + 0.8 + extra, e + pad + extra)
        return min(self.takes[take]["duration"] - 0.05, self.words.clear(take, t, e, e + 1))

    def _last(self, take):
        """The shot before, when it is from this recording and not the opening teaser."""
        c = self.tl["clips"][-1] if self.tl["clips"] else None
        return c if c and c["take"] == take and c["kind"] != "hook" else None

    def _new(self, take, a):
        """The recording jumps here to something else; a moment left out of one situation is only a jump cut."""
        c = self._last(take)
        return not c or not 0 <= a - c["src_out"] <= SAME

    def teaser(self, scene):
        """The punchline (with the sentence before it when it is close) before the video starts."""
        us = [self.units[i] for i in scene["units"]]
        k = next(i for i, u in enumerate(us) if u["id"] == scene["punch"])
        first = us[k - 1] if k and us[k]["e"] - us[k - 1]["s"] < 7 else us[k]
        T.clip(self.tl, scene["take"], self.before(scene["take"], first["s"], 0.15), self.after(scene["take"], us[k]["e"], 0.25), scene["id"], "hook", first=True)

    def fight(self, s):
        """A fight nobody talks over: normal speed; when one hit clearly stands out, slow motion into it and a frozen frame."""
        hits = [h for h in self.snd[s["take"]]["hits"] if s["s"] <= h[0] <= s["e"]]
        if len(hits) < 3 or max(h[1] for h in hits) < STANDS_OUT * float(np.median([h[1] for h in hits])) or not self.effects:
            T.clip(self.tl, s["take"], s["s"], s["e"], s["id"], "action", first=self._new(s["take"], s["s"]))
            return
        big = max(hits, key=lambda h: h[1])[0]
        a, b = max(s["s"], big - 0.7), min(s["e"], big + 0.5)
        parts = [("action", s["s"], a, 1.0), ("slowmo", a, big, 0.4), ("freeze", big, big + 1 / FPS, 1.0), ("slowmo", big, b, 0.6), ("action", b, s["e"], 1.0)]
        first = self._new(s["take"], s["s"])
        for kind, x, y, speed in parts:
            if kind == "freeze":
                T.clip(self.tl, s["take"], x, y, s["id"], kind, frames=int(0.7 * FPS))
            elif y - x >= (0.4 if kind == "action" else 0.1):
                T.clip(self.tl, s["take"], x, y, s["id"], kind, speed, first=first)
                first = False

    def _fight_between(self, s, a, b):
        """A strong fight in the pause between two sentences belongs to the video; of a long one the part around its biggest hit."""
        for x, y, w in self.snd[s["take"]]["action"]:
            x, y = max(x, a), min(y, b)
            if w < FIGHT or y - x < 1.5 or self.words.between(s["take"], x, y):
                continue
            hits = [h for h in self.snd[s["take"]]["hits"] if x <= h[0] <= y]
            if y - x > FIGHT_MAX and hits:
                x = max(x, min(max(hits, key=lambda h: h[1])[0] - FIGHT_MAX * 0.7, y - FIGHT_MAX))
            self.fight({**s, "s": x, "e": min(y, x + FIGHT_MAX)})

    def _runs(self, s):
        """Sentences that stay together: the play between a setup and its punchline stays (up to 8 s when something happens),
        dead air and left-out sentences end the shot."""
        us, runs = [self.units[i] for i in s["units"] if self.units[i]["selected"]], []
        order, hits = {i: k for k, i in enumerate(s["units"])}, self.snd[s["take"]]["hits"]
        for u in us:
            p = runs[-1][-1] if runs else None
            gap = u["s"] - p["e"] if p else 0
            if p and order[u["id"]] == order[p["id"]] + 1 and (gap <= max(self.style["pause"] + 0.3, self.style.get("gap", 0)) or gap < 8 and sum(p["e"] < h[0] < u["s"] for h in hits) >= 2):
                runs[-1].append(u)
            else:
                runs.append([u])
        return runs

    def talk(self, s):
        take, pad, said = s["take"], self.style["pause"] / 2, None
        for k, run in enumerate(self._runs(s)):
            a = self.before(take, run[0]["s"], pad)
            if said is not None:
                self._fight_between(s, said, a)
            b = self.after(take, run[-1]["e"], pad, BREATH if s["punch"] == run[-1]["id"] else 0.0)
            prev, joined = self.tl["clips"][-1] if self.tl["clips"] else None, False
            if prev and prev["kind"] == "talk" and prev["take"] == take and prev["src_in"] < a:
                if a < prev["src_out"]:                                # the shots overlap: one cut between them
                    a = self.words.clear(take, quietest(self.env[take], a, prev["src_out"], (a + prev["src_out"]) / 2), prev["src_in"] + 0.2, b - 0.2)
                    joined = True
                elif self._keeps(take, prev["src_out"], a):
                    joined = True
                if joined:
                    prev["src_out"] = round(a, 3)
                    prev["frames"] = T.length(prev)
            elif prev and prev["kind"] == "action" and self._last(take) and abs(a - prev["src_out"]) <= TOUCH and prev["src_out"] < run[0]["s"]:
                a, joined = prev["src_out"], True
            if b - a < 0.1:
                continue
            first = k == 0 and self._new(take, a)
            c = T.clip(self.tl, take, a, b, s["id"], first=first, jump=not first and not joined)
            self._split(c)
            said = b
            lapse = run[-1].get("lapse")
            if lapse:
                T.clip(self.tl, take, lapse[0], lapse[1], s["id"], "lapse", lapse[2], jump=True)

    def _keeps(self, take, a, b):
        """Whether the pause a–b between two shots stays: a jump of a moment is only a twitch, and in styles with "gap" the play between
        two conversations belongs to them. Never over a sentence that must not be heard."""
        if any(u["take"] == take and u.get("cut_why") and u["s"] < b and a < u["e"] for u in self.units.values()):
            return False
        return b - a < self.style.get("fill", 0.35) or b - a <= self.style.get("gap", 0) and not self.words.between(take, a, b)

    def _split(self, c):
        """A shot longer than the style likes is divided between words, best between two sentences: the next part gets its own framing."""
        most = self.style["max_shot"]
        while c["src_out"] - c["src_in"] > most * 1.4:
            ws = self.words.between(c["take"], c["src_in"] + 2.5, c["src_out"] - 2.5)
            gaps = [(y["s"] - x["e"], x["e"], x["w"][-1] in ".?!") for x, y in zip(ws, ws[1:]) if y["s"] - x["e"] > 0.02]
            if not gaps:
                return
            gap, at, _ = max(gaps, key=lambda g: g[0] + 0.3 * g[2] - 0.08 * abs(g[1] - c["src_in"] - most))
            t = round(at + min(0.12, gap / 2), 3)
            rest = T.clip(self.tl, c["take"], t, c["src_out"], c["scene"], jump=True)
            c["src_out"] = t
            c["frames"] = T.length(c)
            c = rest

    def _breathe(self):
        """Where the video jumps elsewhere, the last words get a moment to land and the next ones a moment to begin, but never with
        another word in it: 53 people's cuts leave 2.3 s after the last sentence and 1.9 s before the first."""
        cs = [c for c in self.tl["clips"] if c["kind"] != "hook"]
        for k, c in enumerate(cs):
            said = self.words.between(c["take"], c["src_in"], c["src_out"]) if c["kind"] == "talk" else []
            if not said:
                continue
            prev, nxt = cs[k - 1] if k else None, cs[k + 1] if k + 1 < len(cs) else None
            if c.get("first") or not prev:
                before = [w["e"] + 0.1 for w in self.words.between(c["take"], c["src_in"] - 9, c["src_in"])] + [prev["src_out"] if prev and prev["take"] == c["take"] and prev["src_out"] <= c["src_in"] else 0.0]
                c["src_in"] = round(min(c["src_in"], max(*before, said[0]["s"] - LEAD * self.style["pause"])), 3)
            if not nxt or nxt.get("first"):
                after = [w["s"] - 0.1 for w in self.words.between(c["take"], c["src_out"], c["src_out"] + 9)[:1]] + [nxt["src_in"] if nxt and nxt["take"] == c["take"] and nxt["src_in"] >= c["src_out"] else 1e9]
                c["src_out"] = round(max(c["src_out"], min(*after, self.takes[c["take"]]["duration"] - 0.05, said[-1]["e"] + LINGER * self.style["pause"])), 3)
            c["frames"] = T.length(c)

    def _silences(self, take, a, b):
        """[(from, to, stands between two words)]: nobody talks and the game is not heard. In four finished videos of the owner the pauses
        that stayed are those with a sound (12–26 % of the video) and silent ones make 4–6 %; ours made 13 %."""
        env, i, n, r = self.env[take], int(a * 100), round((b - a) * 100), int(RING * 100)
        if take not in self.heard:
            talk = np.zeros(len(env), bool)
            for w in self.words.between(take, 0, 1e9):
                talk[int(w["s"] * 100):int(w["e"] * 100) + 1] = True
            self.heard[take] = float(np.median(env[talk[:len(env)]])) - QUIET if talk.any() else -60.0
        if len(env[i:i + n]) < 100:
            return []
        x, said = np.convolve(env[i:i + n], np.ones(20) / 20, "same") > self.heard[take], np.zeros(len(env[i:i + n]), bool)
        for w in self.words.between(take, a - 5, b):
            said[max(0, int((w["s"] - a) * 100)):max(0, int((w["e"] - a) * 100) + 1)] = True
        for p, q in _spans(x):                                              # a click or a step in a silence
            if q - p < (ISLAND - 2 * RING) * 100 and not said[max(0, p - r):q + r].any():
                x[p:q] = False
        word = lambda p, q: said[max(0, p):max(0, q)].any()
        return [(a + p / 100, a + q / 100, word(p - 2 * r, p) and word(q, q + 2 * r)) for p, q in _spans(np.convolve(x | said, np.ones(2 * r + 1), "same") < 0.5)]

    def _tighten(self, scenes):
        """Dead air goes, what is heard stays. A silence between two words longer than the style's "still" is cut to a breath (between sounds
        of the game twice as long: it can be tension); where the video is cut anyway it goes at once, only a jump elsewhere keeps a moment."""
        most, out, cs, k = self.style.get("still") and max(LEAST, self.style["still"]), [], self.tl["clips"], 0
        lands = {(s["take"], self.units[s["punch"]]["e"]) for s in scenes if s.get("punch") in self.units}
        play = {s["id"] for s in scenes if not s["units"] and s["kind"] != "action" and not s.get("death") and s.get("why") != "vybráno ručně"}
        goes_on = lambda x, y: x and y and x["take"] == y["take"] and abs(y["src_in"] - x["src_out"]) < 0.02
        while most and k < len(cs):
            n = k + 1
            while n < len(cs) and cs[n - 1]["kind"] == cs[n]["kind"] == "talk" and goes_on(cs[n - 1], cs[n]):
                n += 1
            chain, prev, nxt, k = cs[k:n], out[-1] if out else None, cs[n] if n < len(cs) else None, n
            take, a, b, gone = chain[0]["take"], chain[0]["src_in"], chain[-1]["src_out"], []
            if chain[0]["scene"] not in play and (chain[0]["kind"] != "talk" or not self.words.between(take, a, b)):
                out += chain
                continue
            for p, q, between in self._silences(take, a, b):
                least = most - 2 * RING if between else 2 * most
                if p < a + 0.01:
                    least, q = most if goes_on(prev, chain[0]) else 0.1, q - (LAND / 2 if chain[0].get("first") else 0)
                elif q > b - 0.02:
                    least, q, p = most if goes_on(chain[-1], nxt) else 0.1, b, p + (LAND if not nxt or nxt.get("first") else 0)
                if any(x == take and -0.1 < p - e < 2 * RING for x, e in lands):
                    p += BREATH                                             # the joke lands
                if q - p >= least:
                    gone.append((round(p, 3), round(q, 3)))
            for x, y in zip(chain, chain[1:]):                              # two shots meet right beside a silence: at its edge, not a flash of a few frames
                t = next((e for g in gone for e, d in ((g[0], g[0] - x["src_out"]), (g[1], x["src_out"] - g[1])) if 0 < d < FLASH), None)
                if t and x["src_in"] < t < y["src_out"]:
                    x["src_out"] = y["src_in"] = t
            begins, m = chain[0].get("first"), len(out)
            for c in chain:
                parts, at, end = [], c["src_in"], c["src_out"]
                for p, q in [g for g in gone if g[0] < end and g[1] > at] + [(end, end)]:
                    if p - at >= (0.1 if c["kind"] == "talk" else 0.5):
                        parts.append((at, p))
                    at = max(at, q)
                for i, (p, q) in enumerate(parts):
                    x = {**copy.deepcopy(c), "id": T.new_id(self.tl, "c"), "first": False} if i else c
                    x.update(src_in=p, src_out=q, jump=not x.get("first") and (p > c["src_in"] or x.get("jump", False)))
                    x["frames"] = T.length(x)
                    out.append(x)
            if begins and len(out) > m:                                     # its first shot may have been nothing but silence
                out[m].update(first=True, jump=False)
            elif begins and nxt:
                nxt["first"] = True
        if out:                                                             # a recording without sound is one silence
            self.tl["clips"] = out

    def run(self, scenes, hook):
        if hook:
            self.teaser(hook)
        for s in scenes:
            if s["kind"] == "action":
                self.fight(s)
            elif not s["units"]:
                c = self._last(s["take"])
                a = c["src_out"] if c and abs(s["s"] - c["src_out"]) <= TOUCH else s["s"]      # else a twitch: the same half a second twice, or a hole
                T.clip(self.tl, s["take"], a, s["e"], s["id"], "action", first=self._new(s["take"], a))
            else:
                self.talk(s)
            if s.get("title"):
                self.tl["chapters"].append({"scene": s["id"], "title": s["title"]})
        if not self.tl["clips"]:
            raise ValueError("Nic nebylo vybráno – zkus delší cílovou délku nebo jiný styl.")
        self._breathe()
        self._tighten(scenes)
        return T.place(self.tl)
