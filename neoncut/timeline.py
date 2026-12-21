"""The editor (NEON CUT's hands): selected stories → clips cut at quiet points, then the creative producer
(../creative) decides motion, effects, text, pictures, memes, sound effects and music; the editor helps with what
needs hands (free slots, when the player talks, fetching files, measuring sounds)."""
import bisect
import re

import numpy as np

from pathlib import Path

from creative.producer import Producer
from creative.protocol import OP_CZ, mmss

from . import assets, learn, media, sound
from .config import APP_DIR, FPS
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
        self.music_mix = {"drops": []}                  # music levels and drops, as the producer sets them
        L = learn.active()                              # what the user taught – the APPROVED version only (verze_uceni)
        learned = dict(L, **{k: learn.bad(L, k) for k in ("meme_bad", "sfx_bad", "music_bad")})
        rules = APP_DIR / "PRAVIDLA_STRIHU.txt"          # the user's own rules: emotion → meme / sound / effect
        self.pr = Producer(style, opts, learned, FPS, project.id, rules.read_text(encoding="utf-8") if rules.exists() else "")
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
            a = self._clear(u["take"], quiet_point(e, first["s"] - 0.5, first["s"] - 0.05, first["s"] - 0.15), first["s"] - 1, first["s"])
            b = self._clear(u["take"], quiet_point(e, u["e"] + 0.05, u["e"] + 0.7, u["e"] + 0.25), u["e"], u["e"] + 1)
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
                a = self._clear(s["take"], quiet_point(e, run[0]["s"] - 0.6, run[0]["s"] - 0.05, run[0]["s"] - pause / 2),
                                run[0]["s"] - 1, run[0]["s"])
                br = self.pr.breath(s, run)              # the producer's rhythm: a breath after a punchline
                b = self._clear(s["take"], quiet_point(e, run[-1]["e"] + 0.05, run[-1]["e"] + 0.8 + br, run[-1]["e"] + pause / 2 + br),
                                run[-1]["e"], run[-1]["e"] + 1)
                prev = self.clips[-1] if self.clips else None
                joined = False
                if prev and prev["kind"] == "talk" and prev["take"] == s["take"] and 0 <= a - prev["src_out"] < self.st.get("fill", 0):
                    # a few seconds skipped are only a jump: keep them (human editors skip ~14 s, not 4 s; pary_rozbor 21. 12.)
                    prev["src_out"] = a
                    prev["frames"] = max(2, int(round((a - prev["src_in"]) * FPS)))
                    joined = True
                if prev and prev["kind"] == "talk" and prev["take"] == s["take"] and prev["src_in"] < a < prev["src_out"]:
                    m = self._clear(s["take"], quiet_point(e, a, self.clips[-1]["src_out"], (a + self.clips[-1]["src_out"]) / 2),
                                    self.clips[-1]["src_in"] + 0.2, b - 0.2)
                    self.clips[-1]["src_out"] = m
                    self.clips[-1]["frames"] = max(2, int(round((m - self.clips[-1]["src_in"]) * FPS)))
                    a = m
                c = self.add(s["take"], a, b, s["id"], story_start=ri == 0, jump=ri > 0 and not joined)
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
                    if u.get("gag"):                         # the komik's moment for an editor's joke (komik.py)
                        c.setdefault("gags", []).append({"t": u["e"] + 0.1, "typ": u["gag"], "proc": u.get("gag_proc", "")})
                    if u.get("mention"):
                        w0 = next((w for w in u["words"] if norm(u["mention"].split()[0])[:5] in norm(w["w"])), u["words"][0])
                        c.setdefault("marks", []).append({"type": "person", "t": w0["s"], "term": u["mention"]})
                    c.setdefault("lines", []).append({"t": u["e"] + 0.1, "s": u["s"], "text": u["text"],
                                                      "exc": u.get("exc", 1.0), "words": [w for w in u["words"] if a - 0.02 <= w["s"] < b]})
                    if DEATH.search(u["text"]):
                        c["fx"].append({"type": "glitch", "t": u["s"]})
                self.split_long(c)
                lap = run[-1].get("lapse")              # the author said "time lapse": the silent play after it, sped up
                if lap:
                    self.add(s["take"], lap[0], lap[1], s["id"], kind="lapse", speed=lap[2], jump=True)
            if s.get("title"):
                self.chapters.append({"story": s["id"], "title": s["title"]})
        # no automatic replays: sound alone never found the right moment (user feedback)

    def _clear(self, take, t, lo, hi):
        """t moved out of a spoken word (no clipped syllable) to the word's nearer edge that lies in [lo, hi].
        All words of the recording count, also those of unselected lines: they are heard too."""
        if not hasattr(self, "_w"):
            self._w = {}
            for u in self.units.values():
                self._w.setdefault(u["take"], []).extend((w["s"], w["e"]) for w in u["words"])
            for k in self._w:
                self._w[k].sort()
        L = self._w.get(take, [])
        i = bisect.bisect_right(L, (t, 9e9)) - 1
        if i < 0 or not (L[i][0] + 0.03 < t < L[i][1] - 0.03):
            return t
        opts = [x for x in (L[i][0] - 0.02, L[i][1] + 0.02) if lo <= x <= hi]
        return min(opts, key=lambda x: abs(x - t)) if opts else t

    def split_long(self, c):
        """Shots longer than the style allows are split at word gaps → alternate framing (no content removed)."""
        while (c["src_out"] - c["src_in"]) > self.st["max_shot"] * 1.4:
            ws = [w for w in c["words"] if c["src_in"] + 2.5 < w["e"] < c["src_out"] - 2.5]
            gaps = [(ws[i + 1]["s"] - ws[i]["e"], ws[i]["e"]) for i in range(len(ws) - 1)]
            if not gaps:
                return
            target = c["src_in"] + self.st["max_shot"]
            g = max(gaps, key=lambda x: x[0] - 0.08 * abs(x[1] - target))
            t = round(self._clear(c["take"], g[1] + min(0.12, g[0] / 2), c["src_in"] + 0.5, c["src_out"] - 0.5), 3)
            rest = dict(c, id=f"{c['id']}b", src_in=t, story_start=False, jump=True, split=True, motion={},
                        words=[w for w in c["words"] if w["s"] >= t], punch=[p for p in c["punch"] if p["t"] >= t],
                        fx=[f for f in c["fx"] if f["t"] >= t], marks=[m for m in c.get("marks", []) if m["t"] >= t],
                        lines=[x for x in c.get("lines", []) if x["t"] >= t],
                        events=[e for e in c.get("events", []) if e["t"] >= t], gags=[g for g in c.get("gags", []) if g["t"] >= t])
            c.update(src_out=t, words=[w for w in c["words"] if w["s"] < t], punch=[p for p in c["punch"] if p["t"] < t],
                     fx=[f for f in c["fx"] if f["t"] < t], marks=[m for m in c.get("marks", []) if m["t"] < t],
                     lines=[x for x in c.get("lines", []) if x["t"] < t],
                     events=[e for e in c.get("events", []) if e["t"] < t], gags=[g for g in c.get("gags", []) if g["t"] < t])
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
            ws = [(self.t_out(c, w["s"]), self.t_out(c, w["e"])) for c in self.clips if c["kind"] not in ("card", "hook")
                  for w in c["words"] if c["src_in"] <= w["s"] < c["src_out"]]
            self._speech = sorted(a for a, _ in ws)
            self._speech_end = {a: b for a, b in ws}
        i = bisect.bisect_right(self._speech, t + 0.25)
        return self._speech[i] if i < len(self._speech) else t + 99

    # ------------------------------------------------------------------ checking and doing the producer's decisions
    def _clip(self, cid):
        if getattr(self, "_clips_n", None) != len(self.clips):
            self._clips_by, self._clips_n = {c["id"]: c for c in self.clips}, len(self.clips)
        return self._clips_by.get(cid)

    def _blocker(self, t, dur):
        """What is already in [t, t + dur] (same rule as busy()): (title, its end) or None."""
        for o in self.overlays:
            if not (t + dur + 0.3 < o["t0"] or t > o["t1"] + 0.3):
                return o.get("title") or o["kind"], o["t1"] + 0.3
        for x in self.looks:
            if not (t + dur < x["t0"] or t > x["t1"]):
                return "efekt " + x["type"], x["t1"]
        return None

    def _quiet_from(self, t, need):
        """First moment from t on with `need` seconds before the player talks again (or None within 3 s)."""
        self.next_speech(t)
        ends, until = self._speech_end, t + 3.0
        while t < until:
            nxt = self.next_speech(t)
            if nxt - t >= need:
                return round(t + 0.001, 3)
            t = ends.get(nxt, nxt) + 0.05
        return None

    def check(self, dec):
        """Can the decision be done as the producer wants it? A report in the protocol's form."""
        op, a = dec["op"], dec.get("asset") or {}
        total = self.frames / FPS
        no = lambda code, detail, **sug: {"decision": dec["id"], "rev": dec["rev"], "ok": False, "code": code,
                                          "detail": detail, "suggest": sug}
        if not (0 <= dec["t0"] < total) or dec["t1"] <= dec["t0"]:
            return no("bad_time", f"Čas {mmss(dec['t0'])}–{mmss(dec['t1'])} je mimo video (0:00–{mmss(total)}).")
        if op == "sfx":
            if not a.get("path") or not Path(a["path"]).is_file():
                return no("asset_missing", f"Zvuk {a.get('title') or '?'} není na disku.")
            return {"decision": dec["id"], "rev": dec["rev"], "ok": True, "fit": {"t0": dec["t0"]}}
        if op == "mdrop":
            if not any(m["start"] <= dec["t0"] and dec["t1"] <= m["end"] for m in self.music):
                return no("bad_time", "Hudba tu nehraje – není co ztlumit.")
            return {"decision": dec["id"], "rev": dec["rev"], "ok": True, "fit": {"t0": dec["t0"], "t1": dec["t1"]}}
        if op == "music":
            if not Path(a["path"]).is_file():
                return no("asset_missing", f"Skladba {a['title']} není na disku.")
            return {"decision": dec["id"], "rev": dec["rev"], "ok": True, "fit": {"t0": dec["t0"], "t1": dec["t1"]}}
        c = self._clip(dec.get("clip"))
        if c is None:
            return no("impossible", "Záběr, ke kterému to patří, ve střihu není.")
        want = dec.get("dur") or dec["t1"] - dec["t0"]
        w = self.window(c, max(c["start"] / FPS, dec["t0"]), want, dec.get("min_dur"))   # t0 rounded: as the old code
        if w is None:
            return no("bad_time", f"Příběh končí dřív, než by {OP_CZ.get(op, op)} stihl aspoň {dec.get('min_dur') or want:.1f} s.")
        s, dur = w
        b = self._blocker(s, dur)
        if b:
            return no("overlap", f"V {mmss(s)} je už {b[0]} (do {mmss(b[1])}).", t0=round(b[1] + 0.001, 3))
        if dec.get("need_quiet"):                    # a meme with its own sound, or a rule that waits for a pause
            nxt = self.next_speech(s)
            if nxt - s < dec["need_quiet"]:
                q = self._quiet_from(s, dec["need_quiet"])
                return no("speech_overlap", f"Hráč znovu mluví v {mmss(nxt)} – zvuk memu by ho překryl. "
                          + (f"Pauza {dec['need_quiet']:.1f} s je až od {mmss(q)}." if q else "Do 3 s není pauza."),
                          **({"t0": q} if q else {}))
        if op == "vmeme":
            if not Path(a["path"]).is_file():
                return no("asset_missing", f"Video meme {a['title']} není na disku.")
            got = a
        elif op == "meme":
            got = self.meme(a["id"])
            if not got or got["title"] in a.get("avoid", ()):
                return no("asset_missing", f"Meme {a['id']} " + ("je zakázaný z tvých úprav." if got else "nejde najít ani stáhnout."))
        elif op == "person":
            got = self.skin(a["skin"]) if a.get("skin") else self.person(a["term"])
            if not got:
                return no("asset_missing", f"Obrázek {a['title']} nejde najít ani stáhnout.")
        else:
            if a.get("path") and not Path(a["path"]).is_file():
                return no("asset_missing", f"Zvuk efektu {a['title']} není na disku.")
            got = a
        ok = "Potvrzuji, proveditelné." + (f" Zkracuji na {dur:.1f} s – dál už je jiný příběh." if dur < want - 1e-6 else "")
        return {"decision": dec["id"], "rev": dec["rev"], "ok": True, "detail": ok,
                "fit": {"t0": s, "t1": s + dur, "dur": dur, "asset": got}}

    def apply(self, dec):
        """Does an agreed decision. Returns the asset used."""
        op, f = dec["op"], dec["fit"]
        s, a = f["t0"], f.get("asset") or dec.get("asset")
        if op == "mdrop":
            self.music_mix["drops"].append({"t": dec["punch"], "db": dec["volume_db"]})
            return a
        if op in ("meme", "person"):
            self.overlays.append({"kind": op, "path": a["path"], "t0": round(s, 3), "t1": round(f["t1"], 3), "title": a["title"]})
            pip = (self._clip(dec["clip"]) or {}).get("pip") if dec.get("place") == "cam" else None
            if pip:                                     # into the camera window: its place and width
                self.overlays[-1]["box"] = [pip.get("cam_x", 0.0125), pip.get("cam_y", 0.022), pip.get("cam_w", 0.3)]
            if a.get("credit"):
                self.credits.append(a["credit"])
        elif op == "vmeme":
            dur = f["dur"]
            self.overlays.append({"kind": "vmeme", "path": a["path"], "t0": round(s, 3), "t1": round(s + dur, 3),
                                  "title": a["title"], "dur": dur, "off": a["off"]})
            self.sfx.append({"kind": "vmeme", "t": round(s, 3), "gain": dec["volume_db"], "why": a["title"], "prio": 5,
                             "path": a["path"], "name": a["name"], "dur": min(dur, dec["sound_s"]), "off": a["off"]})
        elif op == "fxmeme":
            dr, c = dec["draw"], self._clip(dec["clip"])
            for x in dr.get("looks", []):
                self.looks.append({"type": x["type"], "t0": round(s + x["a"], 3), "t1": round(s + x["b"], 3)})
            for x in dr.get("text", []):
                self.text.append({"s": s + x["a"], "e": s + x["b"], "text": x["text"], "style": x["style"]})
            if dr.get("punch"):
                rel = (s - c["start"] / FPS) * c["speed"]
                c["motion"].setdefault("punch", []).append({"t": round(rel, 3), **dr["punch"]})
            if dr.get("sfx"):
                self.sfx.append(dict(dr["sfx"], t=round(s, 3)))
        return a

    def busy(self, t, dur):
        return any(not (t + dur + 0.3 < o["t0"] or t > o["t1"] + 0.3) for o in self.overlays) or \
            any(not (t + dur < x["t0"] or t > x["t1"]) for x in self.looks)

    def log(self, msg, level="info"):
        self.p.log(msg, level)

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

    def meme_names(self):
        """Every picture meme the producer may name: curated keys and the templates in the asset pack."""
        return list(assets.MEMES.items()) + [(Path(i["name"]).stem, Path(i["name"]).stem) for i in self.lib.get("images", [])]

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
        self.pr.rules_pass()                             # the user's rules find their moments before anything else
        self.p.progress("edit", 0.3, "Animace")
        self.pr.motion()
        self.p.progress("edit", 0.5, "Text")
        self.pr.captions()
        self.p.progress("edit", 0.6, "Memy a obrázky")
        self.pr.pictures()
        self.pr.gags()                                   # the editor's jokes: deaths, fails, awkward silences…
        self.p.progress("edit", 0.8, "Zvuk a hudba")
        self.pr.sound_design()
        self.pr.music_plan()
        self.pr.music_levels()
        self.pr.why()                                   # every zoom, shake, meme, sound and track must say why it is there
        for c in self.clips:
            c.pop("lines", None)                        # the sentences were for the producer's rules only
        return {"clips": self.clips, "frames": self.frames, "text": self.text, "overlays": self.overlays, "looks": self.looks,
                "music_mix": self.music_mix,
                "sfx": self.sfx, "music": self.music, "chapters": self.chapters, "credits": self.credits}
