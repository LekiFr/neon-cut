"""The editor: selected stories → timeline of clips with camera motion, effects, text, pictures, SFX and music."""
import bisect
import random
import re

import numpy as np

from pathlib import Path

from . import assets, learn, media, sound
from .config import FPS
from .story import DEP, events_of, norm

def _title(m):
    """'Sneaky Snitch (Kevin MacLeod) - Gaming Background Music (HD) ( 160kbps ).mp3' → 'sneaky snitch'."""
    return re.split(r"\(", re.sub(r"\[.*?\]|\.\w+$", "", m["name"]))[0].strip().lower()


# shortcut: Fortnite HUD positions (1080p, default HUD) – other games / HUD layouts would need their own table
FOCUS = [(re.compile(r"^(map[auyěo]?|mapk\w*|zón\w*|zon[auyě]|kruh\w*|storm\w*|bouř\w*|búrk\w*)$", re.I), (0.915, 0.12)),
         (re.compile(r"^(hp|shield\w*|štít\w*|život\w*|heal\w*|medkit\w*|bandáž\w*|slurp\w*)$", re.I), (0.14, 0.86)),
         (re.compile(r"^(zbra[nň]\w*|brokovnic\w*|shotgun\w*|sniper\w*|pušk\w*|samopal\w*|smg|ammo|náboj\w*|"
                     r"inventář\w*|granát\w*)$", re.I), (0.79, 0.9))]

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
        self.rng = random.Random(7)
        self.clips, self.text, self.overlays, self.sfx, self.music, self.chapters, self.credits = [], [], [], [], [], [], []
        self.looks = []                                 # whole-frame looks over time (WASTED = black & white)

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

    EVENT_SFX = {
        "kill": r"airhorn|headshot|hitmarker|wow|triple|mlg|let.?s go|boom",
        "win": r"airhorn|victory|wow|let.?s go|triple|celebrat",
        "death": r"oof|bruh|sad|violin|mission failed|wasted|emotional damage|nooo|fail|get em",
        "fail": r"bruh|oof|fail|sad|violin|nope|bonk",
        "surprise": r"vine|boom|record scratch|what|huh|anime wow|gasp|nani",
        "scared": r"scream|horror|suspense|heartbeat|run",
        "laugh": r"laugh|haha",
        "noob": r"laugh|bruh|clown|circus|nelson",
        "wait": r"cricket|elevator|clock|tick",
        "brag": r"mlg|sunglasses|deal with it|smooth|wow",
        "plan": r"thinking|hmm|scheming|plan",
        "loot": r"ding|wow|angel|heaven|choir|sparkle|shine",
    }

    def sfx_event(self, ev):
        rx = re.compile(self.EVENT_SFX.get(ev, "^$"), re.I)
        bad = learn.bad(learn.load(), "sfx_bad")
        xs = [s for s in self.lib["sfx"] if rx.search(s["name"]) and not assets.BANNED.search(s["name"]) and s["name"] not in bad]
        recent = getattr(self, "_recent", [])
        xs = [s for s in xs if s["name"] not in recent] or xs        # don't play the same "bruh" twice in a row
        f = self.rng.choice(xs) if xs else None
        if f:
            self._recent = (recent + [f["name"]])[-6:]
        return f

    def sfx_pick(self, kind):
        if kind.startswith("ev:"):
            return self.sfx_event(kind[3:])
        pal = self.__dict__.setdefault("_palette", {})
        if kind not in pal:
            xs = [s for s in self.lib["sfx"] if assets.sfx_kind(s["name"]) == kind and not assets.BANNED.search(s["name"])
                  and not (kind == "pop" and re.search(r"gun|shutter|camera|mouse|keyboard", s["name"], re.I))
                  and s["name"] not in learn.bad(learn.load(), "sfx_bad")]
            self.rng.shuffle(xs)
            plain = {"whoosh": r"whoosh|swoosh|swish|woosh", "impact": r"impact|hit|punch|boom", "pop": r"\bpop"}.get(kind)
            if plain:                                  # plain names first: "batman transition" is a quote, not a whoosh
                xs.sort(key=lambda s: not re.search(plain, s["name"], re.I))
            longest = {"pop": 1.2, "whoosh": 2.0, "impact": 3.0}.get(kind, 4.0)
            pal[kind] = []
            for s in xs:                               # short, clean sounds only; 6 per kind
                try:
                    if media.probe(s["path"])["duration"] <= longest:
                        pal[kind].append(s)
                except (OSError, ValueError, KeyError):
                    continue
                if len(pal[kind]) == 6:
                    break
        xs = pal[kind]
        last = self.__dict__.setdefault("_last", {}).setdefault(kind, [])
        f = self.rng.choice([s for s in xs if s["name"] not in last] or xs) if xs else None
        if f:
            last[:] = (last + [f["name"]])[-2:]
        return f

    def add_sfx(self, kind, t, gain, why, prio):
        self.sfx.append({"kind": kind, "t": round(t, 3), "gain": gain, "why": why, "prio": prio})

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
                self.action_story(s)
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
                                                           "alt": u.get("meme_alt") if key else None})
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

    def action_story(self, s):
        """Fight without talking: normal speed → 0.4× slow-mo around the biggest hit → freeze frame → normal."""
        hits = [h for h in self.snd[s["take"]]["hits"] if s["s"] <= h[0] <= s["e"]]
        if not hits or not self.o["effects"]:
            self.add(s["take"], s["s"], s["e"], s["id"], kind="action", story_start=True)
            return
        big = max(hits, key=lambda h: h[1])[0]
        a, b = max(s["s"], big - 0.7), min(s["e"], big + 0.5)
        if a - s["s"] > 0.4:
            self.add(s["take"], s["s"], a, s["id"], kind="action", story_start=True)
        slow = self.add(s["take"], a, big, s["id"], kind="slowmo", speed=0.4, story_start=not self.clips or self.clips[-1]["story"] != s["id"])
        fr = self.add(s["take"], big, big + 1 / FPS, s["id"], kind="freeze")
        fr["frames"] = int(0.7 * FPS)
        self.add(s["take"], big, b, s["id"], kind="slowmo", speed=0.6)
        if s["e"] - b > 0.4:
            self.add(s["take"], b, s["e"], s["id"], kind="action")
        slow["fx"].append({"type": "ramp", "t": a})

    def replays(self):
        """Instant replay (slow-mo, 'REPLAY' tag) after the strongest gameplay punchlines – at most one per 90 s."""
        if not self.o["effects"]:
            return
        last, out = -999.0, []
        t = 0.0
        for c in list(self.clips):
            t += c["frames"] / FPS
            if c["kind"] != "talk" or not c["punch"] or t - last < 90:
                continue
            fights = [x for x in self.snd[c["take"]]["action"] if x[2] >= 3 and x[0] < c["src_out"] and c["src_in"] < x[1]]
            hits = [h for h in self.snd[c["take"]]["hits"] if c["src_in"] < h[0] < c["src_out"] and h[1] > 2.2
                    and any(x[0] <= h[0] <= x[1] for x in fights)]
            if not hits:                                # replay only real fights, never lobby noise
                continue
            h = max(hits, key=lambda x: x[1])[0]
            a, b = max(c["src_in"], h - 1.0), min(c["src_out"], h + 0.6)
            i = self.clips.index(c) + 1
            r = {"id": f"{c['id']}r", "take": c["take"], "src_in": a, "src_out": b, "speed": 0.5, "story": c["story"],
                 "kind": "replay", "words": [], "punch": [], "fx": [], "motion": {}, "frames": int((b - a) / 0.5 * FPS)}
            self.clips.insert(i, r)
            last = t

    def place(self):
        self.clips = [c for c in self.clips if c["kind"] == "freeze" or c["src_out"] - c["src_in"] >= 0.1]
        if self.o["web_media"] and self.st.get("event_sfx", 0) >= 0.6 and self.lib.get("videos"):
            out, last_t, t = [], -999.0, 0.0
            for i, c in enumerate(self.clips):
                prev = self.clips[i - 1] if i else None
                if prev and c.get("story_start") and prev["kind"] not in ("card", "hook") and c["take"] == prev["take"] \
                        and c["src_in"] - prev["src_out"] > 300 and t - last_t > 150:
                    v = assets.card(self.lib, c["src_in"] - prev["src_out"])
                    if v:
                        d = float(media.probe(v["path"])["duration"])
                        out.append({"id": f"k{i:04d}", "take": c["take"], "path": v["path"], "src_in": 0.0,
                                    "src_out": round(d, 3), "speed": 1.0, "story": c["story"] + "_card", "kind": "card",
                                    "words": [], "punch": [], "fx": [], "motion": {}, "frames": int(d * FPS),
                                    "title": Path(v["name"]).stem})
                        last_t = t
                out.append(c)
                t += c["frames"] / FPS
            self.clips = out
        f = 0
        for c in self.clips:
            c["start"] = f
            f += c["frames"]
        self.frames = f

    # ------------------------------------------------------------------ 2. motion
    def motion(self):
        minutes = max(0.2, self.frames / FPS / 60)
        budget = int(self.st["punch_per_min"] * minutes)
        cands = [(c, p) for c in self.clips for p in c["punch"] if c["src_in"] <= p["t"] < c["src_out"] - 0.1]
        cands.sort(key=lambda cp: -(cp[1]["strong"] * 1.0 + self.rng.random() * 0.1))
        used = []
        for c, p in cands:
            t = self.t_out(c, p["t"])
            if len(used) >= budget or any(abs(t - x) < 3.0 for x in used):
                continue
            used.append(t)
            c["motion"].setdefault("punch", []).append(
                {"t": round((p["t"] - c["src_in"]) / c["speed"] - 0.04, 3), "z": 1.34 if p["strong"] else 1.2, "d": 0.14})
        last_f = -99.0
        for c in self.clips:                            # zoom onto the HUD element being talked about
            lay = self.lay(c)
            if c["kind"] not in ("talk", "hook") or c["speed"] != 1 or lay.get("game_name") != "fortnite" or lay.get("cam"):
                continue
            g = lay["game"]
            for w in c["words"]:
                spot = next((xy for rx, xy in FOCUS if rx.search(re.sub(r"\W", "", w["w"].lower()))), None)
                if spot:
                    spot = (g[0] + spot[0] * (g[2] - g[0]), g[1] + spot[1] * (g[3] - g[1]))
                t = self.t_out(c, w["s"])
                if not spot or t - last_f < 8 or w["s"] < c["src_in"] or w["s"] > c["src_out"] - 1.0:
                    continue
                rel = round(w["s"] - c["src_in"], 3)
                c["motion"]["punch"] = [p for p in c["motion"].get("punch", []) if abs(p["t"] - rel) > 1.8]
                hold = min(1.4, c["src_out"] - w["s"] - 0.5)
                c["motion"].setdefault("focus", []).append({"t": rel, "hold": round(hold, 2), "z": 2.0, "x": spot[0], "y": spot[1]})
                last_f = t
        cam_run = 0.0
        for c in self.clips:                            # dual screen: cut it into two shots, game / camera
            lay = self.lay(c)
            if not lay.get("cam") or c["kind"] == "card":
                continue
            # punchline in speech → camera full screen; punchline in the game (action, slow-mo) → game alone;
            # otherwise game full screen with the camera small in the top-left corner
            react = c["kind"] in ("talk", "hook") and 1.2 <= c["frames"] / FPS <= 8 \
                and any(p["z"] > 1.25 for p in c["motion"].get("punch", []))
            react = react and cam_run < 6                   # a reaction, not a talking head
            if lay.get("type") == "corner":                 # the camera is already in the picture, in its corner
                big = lay["cam"][2] - lay["cam"][0] >= 0.3      # smaller would be blurry full screen
                c["shot"] = "cam" if react and big else None
                c["cam_box"], c["game_box"] = lay["cam"], lay["game"]
                cam_run = cam_run + c["frames"] / FPS if c["shot"] else 0.0
                continue
            c["shot"] = "cam" if react else "game" if c["kind"] in ("action", "slowmo", "freeze", "replay") else "pip"
            cam_run = cam_run + c["frames"] / FPS if react else 0.0
            c["cam_box"], c["game_box"] = lay["cam"], lay["game"]
            c["pip"] = {k: self.o.get(k, d) for k, d in (("cam_x", 0.0125), ("cam_y", 0.022), ("cam_w", 0.3), ("cam_border", False))}
        alt = False
        for i, c in enumerate(self.clips):
            m, dur = c["motion"], c["frames"] / FPS
            m.setdefault("punch", [])
            m["base"] = 1.0
            if c.get("jump"):                           # only real jump cuts get a (small) reframe: zoom = upscale = softer
                alt = not alt
                m["base"] = 1.06 if alt else 1.0
            else:
                alt = False
            if c["kind"] in ("slowmo", "replay"):
                m["base"], m["push"] = 1.08, round(0.10 / max(dur, 0.5), 4)
            elif c["kind"] == "freeze":
                m["base"], m["push"] = 1.15, round(0.25 / dur, 4)
            elif not m["punch"] and dur > 2.0 and m["base"] == 1.0:
                m["push"] = round(self.st["push"] / dur, 4)   # slow push-in from a sharp 1:1 frame, never a held zoom
            if c["kind"] == "card":
                c["motion"] = {"punch": [], "shake": [], "base": 1.0}
                continue
            hits = [h for h in self.snd[c["take"]]["hits"] if c["src_in"] < h[0] < c["src_out"] and h[1] > 2.6]
            m["shake"] = [{"t": round((h[0] - c["src_in"]) / c["speed"], 3), "a": float(np.clip(6 + 4 * (h[1] - 2.6), 6, 18))}
                          for h in hits[:3]] if c["kind"] in ("talk", "action", "hook") else []
            if c.get("story_start") and i > 0:
                m["trans"] = "whip"
            if c["kind"] == "replay":
                m["trans"] = "rewind"
            if i == 1 and self.clips[0]["kind"] == "hook":
                m["trans"] = "rewind"
        n = sum(len(c["motion"]["punch"]) for c in self.clips)
        nf = sum(len(c["motion"].get("focus", [])) for c in self.clips)
        self.p.log(f"Animace: {n} punch-in zoomů, {nf} zoomů na mapu/HP/zbraň, {sum(len(c['motion']['shake']) for c in self.clips)} otřesů, "
                   f"{sum(1 for c in self.clips if c['motion'].get('trans'))} přechodů, "
                   f"{sum(1 for c in self.clips if c['kind'] in ('slowmo', 'replay', 'freeze'))} zpomalení/replay/freeze.")

    # ------------------------------------------------------------------ 3. text
    def captions(self):
        mode = self.o["captions_mode"]
        out = []
        if mode == "punch":
            last = -99.0
            for c in self.clips:
                for p in c["punch"]:
                    if not p["strong"] or not (c["src_in"] <= p["t"] < c["src_out"]):
                        continue
                    ws = [w for w in c["words"] if w["s"] <= p["t"] + 0.01]
                    grp = []
                    for w in reversed(ws):
                        if grp and (grp[0]["s"] - w["e"] > 0.35 or w["w"].endswith((".", "?", "!", ","))):
                            break
                        if len(" ".join(x["w"] for x in [w] + grp)) > 18 or len(grp) >= 3:
                            break
                        grp.insert(0, w)
                    t0 = self.t_out(c, grp[0]["s"]) if grp else 0
                    if not grp or np.mean([w.get("p", 0.8) for w in grp]) < 0.72 or t0 - last < 7:
                        continue
                    out.append({"s": t0 - 0.03, "e": min(t0 + 1.25, (c["start"] + c["frames"]) / FPS),
                                "text": " ".join(w["w"] for w in grp).strip(" ,."), "style": "punch"})
                    last = t0
        elif mode == "full":
            for c in self.clips:
                if c["speed"] != 1:
                    continue
                end = (c["start"] + c["frames"]) / FPS
                ws = [w for w in c["words"] if w.get("p", 0.8) >= 0.45]
                grp = []
                for w in ws + [None]:
                    if grp and (w is None or w["s"] - grp[-1]["e"] > 0.3 or len(grp) >= 3
                                or len(" ".join(x["w"] for x in grp + [w])) > 16 or grp[-1]["w"].endswith((".", "!", "?", ","))):
                        s = self.t_out(c, grp[0]["s"])
                        out.append({"s": s, "e": min(end, max(self.t_out(c, grp[-1]["e"]) + 0.08, s + 0.5)),
                                    "text": " ".join(x["w"] for x in grp), "style": "cap"})
                        grp = []
                    if w:
                        grp.append(w)
        # labels: replay tag, freeze-frame title, story titles (chapters)
        for c in self.clips:
            t = c["start"] / FPS
            if c["kind"] == "replay":
                out.append({"s": t, "e": t + c["frames"] / FPS, "text": "REPLAY", "style": "tag"})
            if c["kind"] == "freeze":
                out.append({"s": t, "e": t + c["frames"] / FPS, "text": "BOOM", "style": "freeze"})
        out.sort(key=lambda x: x["s"])
        for a, b in zip(out, out[1:]):
            if a["style"] == b["style"]:
                a["e"] = min(a["e"], b["s"])
        self.text = [x for x in out if x["e"] - x["s"] >= 0.15]

    # ------------------------------------------------------------------ 4. memes + pictures
    def _window(self, c, t, dur, lo=None):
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

    def _next_speech(self, t):
        """Output time when the player starts talking again after t."""
        if not hasattr(self, "_speech"):
            self._speech = sorted(self.t_out(c, w["s"]) for c in self.clips if c["kind"] not in ("card", "hook")
                                  for w in c["words"] if c["src_in"] <= w["s"] < c["src_out"])
        i = bisect.bisect_right(self._speech, t + 0.25)
        return self._speech[i] if i < len(self._speech) else t + 99

    def _sfx_file(self, rx):
        r = re.compile(rx, re.I)
        return next((s for s in self.lib.get("sfx", []) if r.search(s["name"])), None)

    def pictures(self):
        """Persons / skins, then MEMES in three forms that take turns so the same joke never repeats the same way:
        an image (AI-checked meaning), a video meme from the asset pack (with its sound), or an effect meme
        (WASTED on a death, MISSION PASSED on a kill / win, vine-boom zoom on a surprise)."""
        if not self.o["web_media"]:
            return
        online = assets.online()
        # ---- people & Fortnite skins named in speech
        marks = [(self.t_out(c, m["t"]), m, c) for c in self.clips for m in c.get("marks", [])
                 if c["kind"] != "hook" and c["src_in"] <= m["t"] < c["src_out"] + 0.3]
        fortnite = any((t.get("layout") or {}).get("game_name", "fortnite") == "fortnite" for t in self.takes.values())
        names = assets.skin_names() if online and fortnite else {}
        for c in self.clips:
            if c["kind"] in ("hook", "card"):
                continue
            ws = [(norm(w["w"]), w) for w in c["words"] if c["src_in"] <= w["s"] < c["src_out"]]
            for i in range(len(ws)):
                for k in (3, 2, 1):
                    n = " ".join(x[0] for x in ws[i:i + k])
                    short_lower = len(n) < 6 and not ws[i][1]["w"][:1].isupper()   # "dali" (gave) ≠ skin Dalí
                    if len(ws[i:i + k]) == k and n in names and not short_lower:
                        marks.append((self.t_out(c, ws[i][1]["s"]), {"type": "person", "t": ws[i][1]["s"], "skin": n}, c))
                        break
        used, last_p = {}, -99.0
        for t, m, c in sorted(marks, key=lambda x: x[0]):
            key = m.get("skin") or m.get("term", "").lower()
            if not online or t - used.get(key, -999) < 180 or t - last_p < 12:
                continue
            w = self._window(c, t, 2.4)
            if w is None or self._busy(w[0], 2.4):
                continue
            t = w[0]
            try:
                img = assets.skin(m["skin"]) if m.get("skin") else assets.person(m["term"])
            except (OSError, ValueError):
                img = None
            if img:
                self.overlays.append({"kind": "person", "path": img["path"], "t0": round(t, 3), "t1": round(t + 2.4, 3),
                                      "title": img["title"]})
                used[key], last_p = t, t
                if img.get("credit"):
                    self.credits.append(img["credit"])
                self.p.log("Obrázek: " + img["title"])
        # ---- memes: only where the AI confirmed the moment AND picked the meme by its meaning (story.memes)
        L = learn.load()                                    # what the user taught in the Střižna
        bad_memes, cuts = learn.bad(L, "meme_bad"), L.get("vmeme_cut", {})
        mlen = L["meme_len"][1] if L.get("meme_len", [0])[0] >= 3 else None
        shift = max(-1.0, min(1.0, L["meme_shift"][1])) if L.get("meme_shift", [0])[0] >= 3 else 0.0
        vids = {"vid:" + v["title"]: dict(v, off=cuts[v["path"]][0], dur=cuts[v["path"]][1] or v["dur"])
                if v["path"] in cuts else v for v in assets.video_memes(self.lib) if v["title"] not in bad_memes}
        wasted, passed = self._sfx_file(r"wasted"), self._sfx_file(r"mission passed")
        boom = self._sfx_file(r"vine boom") or self._sfx_file(r"boom (impact|sound effect)")
        generic_ok = self.st.get("event_sfx", 0) >= 0.6     # Dynamic / Hyper: effect memes as a variation
        hyper = self.st.get("event_sfx", 0) >= 1
        last_form, last_t, last_fx, used = None, -999.0, {}, {}
        cands = sorted(((self.t_out(c, e["t"]), e, c) for c in self.clips for e in c.get("events", [])
                        if e.get("meme") and c["kind"] not in ("hook", "card") and c["src_in"] <= e["t"] - 0.1 < c["src_out"]),
                       key=lambda x: x[0])
        for t, e, c in cands:
            if t - last_t < self.st.get("meme_gap", 40) or t - used.get(e["meme"], -999) < 180:
                continue
            ev, key, forms = e.get("event"), e["meme"], []
            gap = self._next_speech(t) - t                      # the player's pause after the punchline
            if key in vids:
                v = vids[key]
                if gap >= 0.6:                                  # its own sound may only just overlap the next words
                    forms.append(("vid", dict(v, snd=min(v["dur"], max(1.2, gap + 0.8))), max(2.0, v["dur"]), 1.5))
            img = key if key not in vids else e.get("alt") if not forms else None
            if img and (online or self.lib.get("images")):
                forms.append(("img", img, max(1.3, min(3.0, mlen)) if mlen else min(2.2, max(1.6, gap + 0.4)), 1.3))
            if generic_ok and ev:                               # same moment, other form: keeps memes from repeating
                if ev == "death" and wasted and t - last_fx.get("wasted", -999) > 150:
                    forms.append(("fx", "wasted", 2.4, 2.4))
                if ev in ("kill", "win") and passed and t - last_fx.get("passed", -999) > 150:
                    forms.append(("fx", "passed", 2.6, 2.6))
                if ev in ("surprise", "scared") and hyper and boom and t - last_fx.get("boom", -999) > 60:
                    forms.append(("fx", "boom", 0.9, 0.9))
            # the AI's pick first; another form only so the same form does not come twice in a row
            forms.sort(key=lambda f: f[0] == last_form and len(forms) > 1)
            for form, what, dur, lo in forms:
                w = self._window(c, max(c["start"] / FPS, t + shift), dur, lo)
                if w is None or self._busy(*w):
                    continue
                s, dur = w
                if form == "img":
                    img = None
                    try:
                        img = assets.meme(what, self.lib)
                    except (OSError, ValueError):
                        pass
                    if not img or img["title"] in bad_memes:
                        continue
                    self.overlays.append({"kind": "meme", "path": img["path"], "t0": round(s, 3), "t1": round(s + dur, 3),
                                          "title": img["title"]})
                    self.p.log(f"Meme ({ev or 'AI'}): {img['title']}")
                elif form == "vid":
                    self.overlays.append({"kind": "vmeme", "path": what["path"], "t0": round(s, 3), "t1": round(s + dur, 3),
                                          "title": what["title"], "dur": dur, "off": what["off"]})
                    self.sfx.append({"kind": "vmeme", "t": round(s, 3), "gain": -6, "why": what["title"], "prio": 5,
                                     "path": what["path"], "name": what["name"], "dur": min(dur, what["snd"]), "off": what["off"]})
                    self.p.log(f"Video meme ({ev}): {what['title']}")
                else:
                    self._fx_meme(what, c, s, wasted if what == "wasted" else passed if what == "passed" else boom)
                    last_fx[what] = s
                    self.p.log(f"Efekt meme ({ev}): {what.upper()}")
                e["covered"] = True
                used[key] = s
                last_form, last_t = form, s
                break

    def _busy(self, t, dur):
        return any(not (t + dur + 0.3 < o["t0"] or t > o["t1"] + 0.3) for o in self.overlays) or \
            any(not (t + dur < x["t0"] or t > x["t1"]) for x in self.looks)

    def _fx_meme(self, kind, c, s, snd):
        if kind == "wasted":            # GTA: the world goes grey, red WASTED
            self.looks.append({"type": "gray", "t0": round(s, 3), "t1": round(s + 2.4, 3)})
            self.text.append({"s": s + 0.35, "e": s + 2.4, "text": "WASTED", "style": "wasted"})
        elif kind == "passed":
            self.text.append({"s": s + 0.1, "e": s + 2.6, "text": "MISSION PASSED", "style": "passed"})
            self.text.append({"s": s + 0.5, "e": s + 2.6, "text": "RESPECT +", "style": "respect"})
        elif kind == "boom":            # vine boom: a hard snap zoom on the reaction
            rel = (s - c["start"] / FPS) * c["speed"]
            c["motion"].setdefault("punch", []).append({"t": round(rel, 3), "z": 1.55, "d": 0.06})
            self.looks.append({"type": "boom", "t0": round(s, 3), "t1": round(s + 0.9, 3)})
        if snd:
            self.sfx.append({"kind": "fxmeme", "t": round(s, 3), "gain": -7, "why": kind, "prio": 5,
                             "path": snd["path"], "name": snd["name"], "dur": 4})

    # ------------------------------------------------------------------ 5. sound design
    def sound_design(self):
        soft = jumps = 0
        last_riser = -99.0
        hyper = self.st.get("event_sfx", 0) >= 1
        for c in self.clips:
            t = c["start"] / FPS
            m = c["motion"]
            if m.get("trans") == "whip":
                self.add_sfx("whoosh", t - 0.05, -12, "whip přechod", 3)
            if m.get("trans") == "rewind":
                self.add_sfx("rewind", t, -12, "přetočení", 3)
            for p in m["punch"]:                        # punchline: hit; in Hyper also a riser leading into it
                if p["z"] > 1.25:
                    self.add_sfx("impact", t + p["t"] + p["d"], -12, "pointa", 2)
                    if hyper and p["t"] > 1.4 and t - last_riser > 45:   # a build-up on every punch is cheesy
                        self.add_sfx("riser", t + p["t"] - 1.2, -17, "náběh na pointu", 1)
                        last_riser = t
                elif hyper:
                    soft += 1
                    if soft % 2:                        # every other small zoom: a whoosh on all of them is noise
                        self.add_sfx("whoosh", t + p["t"], -19, "zoom", 1)
            if hyper and c.get("jump") and not m.get("trans"):
                jumps += 1
                if jumps % 3 == 1:                      # ~100 jump cuts in 10 min: only every third one swooshes
                    self.add_sfx("whoosh", t - 0.03, -20, "jump cut", 1)
            for f in m.get("focus", []):
                self.add_sfx("whoosh", t + f["t"] - 0.1, -16, "zoom na HUD", 2)
            if c["kind"] == "freeze":
                self.add_sfx("camera", t, -10, "freeze frame", 4)
                self.add_sfx("impact", t, -9, "freeze frame", 4)
            for f in c["fx"]:
                if f["type"] == "glitch":
                    self.add_sfx("glitch", self.t_out(c, f["t"]), -13, "glitch", 3)
        for o in self.overlays:
            if o["kind"] != "vmeme":                    # a video meme brings its own sound
                self.add_sfx("pop", o["t0"], -13, o["title"], 4)
        # a joke sound with no picture feels random (customer feedback): Hyper only, on moments the AI confirmed
        for c in self.clips if hyper else []:
            for e in c.get("events", []):
                if e.get("event") and e.get("meme") and not e.get("covered") and c["src_in"] <= e["t"] - 0.1 < c["src_out"]:
                    self.add_sfx("ev:" + e["event"], self.t_out(c, e["t"] - 0.05), -10, e["event"], 3)
        for x in self.text:
            if x["style"] in ("punch", "title"):
                self.add_sfx("pop", x["s"], -16, "text", 1)
        minutes = max(0.2, self.frames / FPS / 60)
        budget = int(self.st["sfx_per_min"] * minutes)
        keep = []
        for e in sorted(self.sfx, key=lambda e: (-e["prio"], e["t"])):     # the most important sounds win the budget
            if len(keep) < budget and all(abs(e["t"] - k["t"]) > 0.45 for k in keep):
                keep.append(e)
        out = []
        for e in sorted(keep, key=lambda e: e["t"]):      # files chosen in time order: no same sound twice in a row
            f = (e if e.get("path") else None) or self.sfx_pick(e["kind"]) \
                or (self.sfx_pick("impact") if e["kind"] in ("camera", "glitch") else None) \
                or (self.sfx_pick("whoosh") if e["kind"] == "rewind" else None)
            if f:
                out.append(dict(e, path=f["path"], name=f["name"]))
        self.sfx = out

    def music_plan(self):
        if not self.o["music"]:
            return
        lib = [dict(m, risk=assets.music_risk(m["path"])) for m in self.lib["music"]]   # re-check: older scans
        badm = learn.bad(learn.load(), "music_bad")
        lib = [m for m in lib if m["name"] not in badm]
        pool = [m for m in lib if m["risk"] == "low"]
        if len(pool) < 8 and not self.o.get("safe_music"):       # unknown tracks only when the pack has almost no safe music (Content ID risk)
            pool += [m for m in lib if m["risk"] == "unknown"]
        if not pool:
            return
        total = self.frames / FPS
        # one track per block of stories (~60–120 s), mood from what happens in the block
        blocks, cur, t0 = [], [], 0.0
        for c in self.clips:
            t = c["start"] / FPS
            if c.get("story_start") and cur and t - t0 > 60:
                blocks.append((t0, t, cur)); cur, t0 = [], t
            cur.append(c)
        blocks.append((t0, total, cur))
        used = set()
        last_mood = None
        # how each track really sounds: its drive ranked inside this pack (0 = calmest, 1 = most driving);
        # tracks without a mood get one from their sound (dark / soft → calm, bright → comedy)
        ch = {m["path"]: sound.character(m["path"]) for m in pool}
        order = sorted(pool, key=lambda m: ch[m["path"]].get("drive", ch[m["path"]]["energy"]))
        rank = {m["path"]: i / max(1, len(order) - 1) for i, m in enumerate(order)}
        pool = [dict(m, mood=("hype" if rank[m["path"]] > 0.8 else "chill" if ch[m["path"]]["bright"] < 0.25 else "funny")
                     if m["mood"] == "any" else m["mood"]) for m in pool]
        want = {"hype": 1.0, "tense": 0.6, "funny": 0.55, "chill": 0.15, "sad": 0.1}
        for a, b, cs in blocks:
            action = sum(c["kind"] in ("action", "slowmo", "replay") or len(c["motion"].get("shake", [])) for c in cs)
            ev = [e["event"] for c in cs for e in c.get("events", []) if e.get("event")]
            n = lambda *k: sum(x in k for x in ev)
            # what an editor would put under it: fights → energy, scares → tension, fails/deaths → comedy,
            # schemes / searching / bragging → sneaky comedy, talk → calm; a repeated mood often gives way
            mood = ("hype" if action >= 2 or n("kill", "win") else "tense" if n("scared")
                    else "funny" if n("fail", "death", "noob", "laugh", "plan", "search", "brag", "surprise")
                    else "chill")
            if mood == last_mood and len(blocks) > 2 and self.rng.random() < 0.5:
                mood = {"chill": "funny", "funny": "chill", "tense": "chill", "hype": "funny"}.get(mood, mood)
            last_mood = mood
            cand = [m for m in pool if m["mood"] == mood and _title(m) not in used] or [m for m in pool if _title(m) not in used] or pool
            target = min(1.0, want.get(mood, 0.5) + (0.15 if action >= 4 else 0))   # a big fight: the hardest track
            cand = sorted(cand, key=lambda m: abs(rank[m["path"]] - target))[:3]       # closest in sound, a little variety
            m = self.rng.choice(cand)
            used.add(_title(m))           # same track can sit in two folders / two qualities
            bt = sound.beats(m["path"])
            self.music.append({"path": m["path"], "name": m["name"], "start": round(a, 3), "end": round(b, 3),
                               "offset": bt.get("first", 0.0), "mood": mood, "risk": m["risk"]})

    # ------------------------------------------------------------------ run
    def run(self, hook):
        self.cut(hook)
        if not self.clips:
            raise RuntimeError("Nic nebylo vybráno – zkus delší cílovou délku nebo jiný styl.")
        self.place()
        self.p.progress("edit", 0.3, "Animace")
        self.motion()
        self.p.progress("edit", 0.5, "Text")
        self.captions()
        self.p.progress("edit", 0.6, "Memy a obrázky")
        self.pictures()
        self.p.progress("edit", 0.8, "Zvuk a hudba")
        self.sound_design()
        self.music_plan()
        return {"clips": self.clips, "frames": self.frames, "text": self.text, "overlays": self.overlays, "looks": self.looks,
                "sfx": self.sfx, "music": self.music, "chapters": self.chapters, "credits": self.credits}
