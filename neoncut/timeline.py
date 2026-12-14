"""The editor (NEON CUT's hands): selected stories → clips cut at quiet points, then the creative producer
(../creative) decides motion, effects, text, pictures, memes, sound effects and music; the editor helps with what
needs hands (free slots, when the player talks, fetching files, measuring sounds)."""
import bisect
import re

import numpy as np

from pathlib import Path

from creative.producer import Producer

from . import assets, learn, media, sound
from .config import FPS
from .story import events_of, norm

DEATH = re.compile(r"(umřel|zabil mě|zabili mě|chcípl|jsem mrtv|zomrel|zabil ma|zabili ma|som mŕtv)", re.I)   # no swearing


def quiet_point(env, a, b, prefer):
    """Quietest 10 ms frame in [a, b] (within 3 dB of the minimum, closest to `prefer`)."""
    i0, i1 = max(0, int(a * 100)), min(len(env) - 1, int(b * 100))
    if i1 <= i0:
        return prefer
    seg = env[i0:i1 + 1]
    ok = np.where(seg <= seg.min() + 3)[0] + i0
    return float(ok[np.argmin(np.abs(ok - prefer * 100))] / 100)


class Editor:
    def __init__(self, project, opts, style, takes, units, stories, snd, lib):
        self.p, self.o, self.st = project, opts, style
        self.takes = {t["id"]: t for t in takes}
        self.units = {u["id"]: u for u in units}
        self.stories = [s for s in stories if s["selected"]]
        self.snd, self.lib = snd, lib
        self.clips, self.text, self.overlays, self.sfx, self.music, self.chapters, self.credits = [], [], [], [], [], [], []
        self.looks = []                                 # whole-frame looks over time (WASTED = black & white)
        L = learn.load()                                # what the user taught (Střižna edits, written feedback)
        learned = dict(L, **{k: learn.bad(L, k) for k in ("meme_bad", "sfx_bad", "music_bad")})
        self.pr = Producer(style, opts, learned, FPS)
        self.pr.work_on(self)

    # ------------------------------------------------------------------ helpers
    def add(self, take, a, b, story, kind="talk", speed=1.0, **kw):
        a, b = max(0.0, a), min(b, self.takes[take]["duration"] - 0.05)
        c = {"id": f"c{len(self.clips):04d}", "take": take, "src_in": round(a, 3), "src_out": round(b, 3),
             "speed": speed, "story": story, "kind": kind, "words": [], "punch": [], "fx": [], "motion": {}, **kw}
        c["frames"] = max(2, int(round((b - a) / speed * FPS)))
        self.clips.append(c)
        return c

    def lay(self, c):
        return self.takes.get(c["take"], {}).get("layout") or {"type": "full", "game": [0, 0, 1, 1], "cam": None,
                                                                "game_name": "fortnite"}

    def t_out(self, c, src_t):
        """Output time (s) of source time src_t inside clip c."""
        return c["start"] / FPS + (src_t - c["src_in"]) / c["speed"]

    # ------------------------------------------------------------------ 1. cuts
    def cut(self, hook):
        env = {tid: self.snd[tid]["env"] for tid in self.takes}
        pause = self.st["pause"]
        if hook:
            u = self.units[hook["punch"]]
            us = [self.units[i] for i in hook["units"]]
            k = us.index(u)
            first = us[max(0, k - 1)] if u["e"] - us[max(0, k - 1)]["s"] < 7 else u
            e = env[u["take"]]
            a = quiet_point(e, first["s"] - 0.5, first["s"] - 0.05, first["s"] - 0.15)
            b = quiet_point(e, u["e"] + 0.05, u["e"] + 0.7, u["e"] + 0.25)
            c = self.add(u["take"], a, b, hook["id"], kind="hook")
            c["words"] = [w for x in us[max(0, k - 1):k + 1] for w in x["words"] if a <= w["s"] < b]
            c["punch"] = [{"t": u["words"][-1]["s"], "strong": True}] if u["words"] else []
        for s in self.stories:
            e = env[s["take"]]
            if s["kind"] == "action":
                self.pr.action_story(s)
                continue
            us = [self.units[i] for i in s["units"] if self.units[i]["selected"]]
            if not us:
                continue
            runs, cur = [], [us[0]]
            for prev, u in zip(us, us[1:]):
                gap = u["s"] - prev["e"]
                # keep the gameplay between setup and punch (up to 8 s of action), cut dead air otherwise
                action = sum(1 for h in self.snd[s["take"]]["hits"] if prev["e"] < h[0] < u["s"])
                adjacent = s["units"].index(u["id"]) == s["units"].index(prev["id"]) + 1
                if adjacent and (gap <= pause + 0.3 or (action >= 2 and gap < 8)):
                    cur.append(u)
                else:
                    runs.append(cur); cur = [u]
            runs.append(cur)
            for ri, run in enumerate(runs):
                a = quiet_point(e, run[0]["s"] - 0.6, run[0]["s"] - 0.05, run[0]["s"] - pause / 2)
                b = quiet_point(e, run[-1]["e"] + 0.05, run[-1]["e"] + 0.8, run[-1]["e"] + pause / 2)
                prev = self.clips[-1] if self.clips else None
                if prev and prev["kind"] == "talk" and prev["take"] == s["take"] and prev["src_in"] < a < prev["src_out"]:
                    m = quiet_point(e, a, self.clips[-1]["src_out"], (a + self.clips[-1]["src_out"]) / 2)
                    self.clips[-1]["src_out"] = m
                    self.clips[-1]["frames"] = max(2, int(round((m - self.clips[-1]["src_in"]) * FPS)))
                    a = m
                c = self.add(s["take"], a, b, s["id"], story_start=ri == 0, jump=ri > 0)
                c["words"] = [w for u in run for w in u["words"] if a - 0.02 <= w["s"] < b]
                for u in run:
                    if u["id"] == s["punch"] or (u["strong"] and u["words"]):
                        pw = max(u["words"], key=lambda w: (norm(w["w"]) in {"vole", "ne", "kurva", "co", "wow"}, w["s"]))
                        c["punch"].append({"t": pw["s"], "strong": u["id"] == s["punch"]})
                    evs = u.get("events") or events_of(u["text"])
                    key = u.get("meme") if u.get("meme_score", 1) >= self.st.get("meme_fit", 0.4) \
                        and u.get("meme_strength", 99) >= self.st.get("meme_gate", 6.7) else None
                    if evs or key:
                        c.setdefault("events", []).append({"t": u["e"] + 0.1, "event": evs[0] if evs else None, "meme": key,
                                                           "alt": u.get("meme_alt") if key else None,
                                                           "strength": u.get("meme_strength", 5.0), "fit": u.get("meme_score", 0.5)})
                    if u.get("mention"):
                        w0 = next((w for w in u["words"] if norm(u["mention"].split()[0])[:5] in norm(w["w"])), u["words"][0])
                        c.setdefault("marks", []).append({"type": "person", "t": w0["s"], "term": u["mention"]})
                    if DEATH.search(u["text"]):
                        c["fx"].append({"type": "glitch", "t": u["s"]})
                self.split_long(c)
            if s.get("title"):
                self.chapters.append({"story": s["id"], "title": s["title"]})
        # no automatic replays: sound alone never found the right moment (user feedback)

    def split_long(self, c):
        """Shots longer than the style allows are split at word gaps → alternate framing (no content removed)."""
        while (c["src_out"] - c["src_in"]) > self.st["max_shot"] * 1.4:
            ws = [w for w in c["words"] if c["src_in"] + 2.5 < w["e"] < c["src_out"] - 2.5]
            gaps = [(ws[i + 1]["s"] - ws[i]["e"], ws[i]["e"]) for i in range(len(ws) - 1)]
            if not gaps:
                return
            target = c["src_in"] + self.st["max_shot"]
            g = max(gaps, key=lambda x: x[0] - 0.08 * abs(x[1] - target))
            t = round(g[1] + min(0.12, g[0] / 2), 3)
            rest = dict(c, id=f"{c['id']}b", src_in=t, story_start=False, jump=True, split=True, motion={},
                        words=[w for w in c["words"] if w["s"] >= t], punch=[p for p in c["punch"] if p["t"] >= t],
                        fx=[f for f in c["fx"] if f["t"] >= t], marks=[m for m in c.get("marks", []) if m["t"] >= t],
                        events=[e for e in c.get("events", []) if e["t"] >= t])
            c.update(src_out=t, words=[w for w in c["words"] if w["s"] < t], punch=[p for p in c["punch"] if p["t"] < t],
                     fx=[f for f in c["fx"] if f["t"] < t], marks=[m for m in c.get("marks", []) if m["t"] < t],
                     events=[e for e in c.get("events", []) if e["t"] < t])
            c["frames"] = max(2, int(round((t - c["src_in"]) * FPS)))
            rest["frames"] = max(2, int(round((rest["src_out"] - t) * FPS)))
            self.clips.insert(self.clips.index(c) + 1, rest)
            c = rest

    def place(self):
        self.clips = [c for c in self.clips if c["kind"] == "freeze" or c["src_out"] - c["src_in"] >= 0.1]
        self.pr.cards()
        f = 0
        for c in self.clips:
            c["start"] = f
            f += c["frames"]
        self.frames = f

    # ------------------------------------------------------------------ hands for the producer
    def window(self, c, t, dur, lo=None):
        """Slot for an overlay starting at t (after the punchline, never earlier): it ends by the end of c's own
        story (talk clips in a row) and, if lo is given, is trimmed to that story down to lo seconds.
        Returns (start, duration) or None."""
        j = self.clips.index(c)
        while j + 1 < len(self.clips) and self.clips[j + 1].get("story") == c.get("story") \
                and self.clips[j + 1]["kind"] in ("talk", "hook"):
            j += 1
        end = (self.clips[j]["start"] + self.clips[j]["frames"]) / FPS - 0.1
        t = max(t, c["start"] / FPS)
        d = min(dur, end - t)
        return (t, d) if d >= (lo or dur) - 1e-6 else None

    def next_speech(self, t):
        """Output time when the player starts talking again after t."""
        if not hasattr(self, "_speech"):
            self._speech = sorted(self.t_out(c, w["s"]) for c in self.clips if c["kind"] not in ("card", "hook")
                                  for w in c["words"] if c["src_in"] <= w["s"] < c["src_out"])
        i = bisect.bisect_right(self._speech, t + 0.25)
        return self._speech[i] if i < len(self._speech) else t + 99

    def busy(self, t, dur):
        return any(not (t + dur + 0.3 < o["t0"] or t > o["t1"] + 0.3) for o in self.overlays) or \
            any(not (t + dur < x["t0"] or t > x["t1"]) for x in self.looks)

    def log(self, msg):
        self.p.log(msg)

    norm = staticmethod(norm)
    online = staticmethod(assets.online)
    skin_names = staticmethod(assets.skin_names)
    sfx_kind = staticmethod(assets.sfx_kind)
    music_risk = staticmethod(assets.music_risk)
    character = staticmethod(sound.character)
    beats = staticmethod(sound.beats)

    @staticmethod
    def banned(name):
        return bool(assets.BANNED.search(name))

    @staticmethod
    def duration(path):
        try:
            return media.probe(path)["duration"]
        except (OSError, ValueError, KeyError):
            return None

    @staticmethod
    def _get(fetch, *a):
        try:
            return fetch(*a)
        except (OSError, ValueError):
            return None

    def skin(self, name):
        return self._get(assets.skin, name)

    def person(self, term):
        return self._get(assets.person, term)

    def meme(self, key):
        return self._get(assets.meme, key, self.lib)

    def video_memes(self):
        return assets.video_memes(self.lib)

    def card(self, gap):
        v = assets.card(self.lib, gap)
        return dict(v, stem=Path(v["name"]).stem) if v else None

    # ------------------------------------------------------------------ run
    def run(self, hook):
        self.cut(hook)
        if not self.clips:
            raise RuntimeError("Nic nebylo vybráno – zkus delší cílovou délku nebo jiný styl.")
        self.place()
        self.p.progress("edit", 0.3, "Animace")
        self.pr.motion()
        self.p.progress("edit", 0.5, "Text")
        self.pr.captions()
        self.p.progress("edit", 0.6, "Memy a obrázky")
        self.pr.pictures()
        self.p.progress("edit", 0.8, "Zvuk a hudba")
        self.pr.sound_design()
        self.pr.music_plan()
        return {"clips": self.clips, "frames": self.frames, "text": self.text, "overlays": self.overlays, "looks": self.looks,
                "sfx": self.sfx, "music": self.music, "chapters": self.chapters, "credits": self.credits}
