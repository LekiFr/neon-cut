"""The creative producer: decides what the viewer sees and hears. NEON CUT (the editor) does the hands' work.

They share one draft of the video (clips, text, overlays, looks, sfx, music). The editor cuts the clips at quiet
points and hands the draft over; the producer decides camera motion and shots, effects, captions, memes and pictures,
sound effects, music and their volumes, and asks the editor for what needs hands (is this slot free, when does the
player talk again, fetch this meme, how long is this sound file, how does this track sound).

The editor's side of the conversation (`d`): clips, frames, text, overlays, looks, sfx, music, credits, snd, lib,
add(), lay(), t_out(), window(), busy(), next_speech(), log(), and the asset hands: online(), skin_names(), skin(),
person(), meme(), video_memes(), card(), duration(), sfx_kind(), banned(), music_risk(), character(), beats().
"""
import random
import re

import numpy as np

from . import gags
from .memes import plan_memes
from .protocol import OP_CZ, Talk, mmss
from .rules import match, parse, plain

# shortcut: Fortnite HUD positions (1080p, default HUD) – other games / HUD layouts would need their own table
# "na mapu / na mapě" = looking at the minimap; "mapa nová" (the season's map) or "Stormbreaker" (a weapon) is not
FOCUS = [(re.compile(r"^(map[uě]|mapk[uyě]|mapce|zón\w*|zon[auyě]|kruh\w*|storm(u|em|y)?|bouř\w*|búrk\w*)$", re.I), (0.915, 0.12), "a game minimap (a small top-down map of the island)"),
         (re.compile(r"^(hp|shield\w*|štít\w*|život\w*|heal\w*|medkit\w*|bandáž\w*|slurp\w*)$", re.I), (0.14, 0.86), "health or shield bars of a game HUD"),
         (re.compile(r"^(zbra[nň]\w*|brokovnic\w*|shotgun\w*|sniper\w*|pušk\w*|samopal\w*|smg|ammo|náboj\w*|"
                     r"inventář\w*|granát\w*)$", re.I), (0.79, 0.9), "game weapon or item slots (an inventory bar)")]

def card(tag):
    """A player's card (creative/hraci.json, made from his own channel); unknown player: his in-game name, neutral colours."""
    import json
    from pathlib import Path
    k = re.sub(r"[^a-z0-9_]", "", tag.lower())
    known = json.loads((Path(__file__).with_name("hraci.json")).read_text(encoding="utf-8"))
    if any(k.startswith(a) for a in known.get("_autor", [])):
        return None                                     # the author himself: no card
    c = next((v for key, v in known.items() if not key.startswith("_") and k.startswith(key)), None)
    c = c or {"jmeno": tag, "pod": "spoluhráč", "panel": "#15151C", "pruh": "#FFD200", "zare": "#FFD200"}
    return {"text": c["jmeno"], "sub": c["pod"], "panel": c["panel"], "pruh": c["pruh"], "zare": c["zare"],
            "prechod": c.get("prechod")}


# AI memes next to the user's rules: only the sure ones (SMii7Y: "face full of a jaw" → Surprised Joey 0.76 / 11.7,
# "he touched the egg" → Surprised Joey 0.73 / 8.5; weak pairs like "sbírat náboje" → cheers 0.76 / 5.2 stay out)
EARLY = 0.6              # a meme on a reaction at the very end of a story may start this much earlier
SURE_FIT, SURE_STRENGTH = 0.69, 7.5     # + "blast our head off. Yes!" → Dabbing Dude, "10 HP haha" → Laughing Lizard

BREATH_S = 0.3           # silence left after a punchline that ends a shot, before the cut: the joke lands
# music levels (dB): in action, under speech, under a meme with its own sound – set by ear with the user on 12. 12.
MUSIC_DB = {"base_db": -12.0, "speech_db": -25.0, "meme_db": -14.0}
DROP_SCORE = 0.7         # only a story this strong gets the music cut out before its punchline
FX_RULE = {"wasted": ("wasted", 2.4), "mission passed": ("passed", 2.6), "boom": ("boom", 0.9)}   # rule effect → effect meme
FRESH_S = 1.5            # a meme / picture may move this much later and the punchline is still fresh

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


def _title(m):
    """'Sneaky Snitch (Kevin MacLeod) - Gaming Background Music (HD) ( 160kbps ).mp3' → 'sneaky snitch'."""
    return re.split(r"\(", re.sub(r"\[.*?\]|\.\w+$", "", m["name"]))[0].strip().lower()


class Producer:
    def __init__(self, style, opts, learned, fps, project="", rules=""):
        """learned: what the user taught – meme_bad / sfx_bad / music_bad (sets), vmeme_cut, meme_len, meme_shift."""
        self.st, self.o, self.L, self.fps = style, opts, learned, fps
        self.rng = random.Random(7)
        self.rng_music = random.Random(7)          # own draws: a moved meme or sound must not change the music
        self.d = None
        self.talk = Talk(project)                  # every decision the editor checked, and how they agreed
        self.rules = parse(rules)                  # the user's PRAVIDLA_STRIHU.txt: when they exist, they decide
        self.moments, self._rule_zooms = [], []

    def work_on(self, draft):
        self.d = draft

    # ------------------------------------------------------------------ choosing sound files
    def sfx_event(self, ev):
        d = self.d
        rx = re.compile(EVENT_SFX.get(ev, "^$"), re.I)
        xs = [s for s in d.lib["sfx"] if rx.search(s["name"]) and not d.banned(s["name"]) and s["name"] not in self.L["sfx_bad"]]
        recent = getattr(self, "_recent", [])
        xs = [s for s in xs if s["name"] not in recent] or xs        # don't play the same "bruh" twice in a row
        f = self.rng.choice(xs) if xs else None
        if f:
            self._recent = (recent + [f["name"]])[-6:]
        return f

    def sfx_pick(self, kind):
        d = self.d
        if kind.startswith("ev:"):
            return self.sfx_event(kind[3:])
        pal = self.__dict__.setdefault("_palette", {})
        if kind not in pal:
            xs = [s for s in d.lib["sfx"] if d.sfx_kind(s["name"]) == kind and not d.banned(s["name"])
                  and not (kind == "pop" and re.search(r"gun|shutter|camera|mouse|keyboard", s["name"], re.I))
                  and s["name"] not in self.L["sfx_bad"]]
            self.rng.shuffle(xs)
            plain = {"whoosh": r"whoosh|swoosh|swish|woosh", "impact": r"impact|hit|punch|boom", "pop": r"\bpop"}.get(kind)
            if plain:                                  # plain names first: "batman transition" is a quote, not a whoosh
                xs.sort(key=lambda s: not re.search(plain, s["name"], re.I))
            longest = {"pop": 1.2, "whoosh": 2.0, "impact": 3.0}.get(kind, 4.0)
            pal[kind] = []
            for s in xs:                               # short, clean sounds only; 6 per kind
                dur = d.duration(s["path"])
                if dur is None:
                    continue
                if dur <= longest:
                    pal[kind].append(s)
                if len(pal[kind]) == 6:
                    break
        xs = pal[kind]
        last = self.__dict__.setdefault("_last", {}).setdefault(kind, [])
        f = self.rng.choice([s for s in xs if s["name"] not in last] or xs) if xs else None
        if f:
            last[:] = (last + [f["name"]])[-2:]
        return f

    def add_sfx(self, kind, t, gain, why, prio):
        self.d.sfx.append({"kind": kind, "t": round(t, 3), "gain": gain, "why": why, "prio": prio})

    def _sfx_file(self, rx):
        r = re.compile(rx, re.I)
        return next((s for s in self.d.lib.get("sfx", []) if r.search(s["name"])), None)

    # ------------------------------------------------------------------ 1. structure
    def action_story(self, s):
        """Fight without talking: normal speed → 0.4× slow-mo around the biggest hit → freeze frame → normal."""
        d, FPS = self.d, self.fps
        hits = [h for h in d.snd[s["take"]]["hits"] if s["s"] <= h[0] <= s["e"]]
        if not hits or not self.o["effects"]:
            d.add(s["take"], s["s"], s["e"], s["id"], kind="action", story_start=True)
            return
        big = max(hits, key=lambda h: h[1])[0]
        a, b = max(s["s"], big - 0.7), min(s["e"], big + 0.5)
        if a - s["s"] > 0.4:
            d.add(s["take"], s["s"], a, s["id"], kind="action", story_start=True)
        slow = d.add(s["take"], a, big, s["id"], kind="slowmo", speed=0.4, story_start=not d.clips or d.clips[-1]["story"] != s["id"])
        fr = d.add(s["take"], big, big + 1 / FPS, s["id"], kind="freeze")
        fr["frames"] = int(0.7 * FPS)
        d.add(s["take"], big, b, s["id"], kind="slowmo", speed=0.6)
        if s["e"] - b > 0.4:
            d.add(s["take"], b, s["e"], s["id"], kind="action")
        slow["fx"].append({"type": "ramp", "t": a})

    def breath(self, s, run):
        """Extra silence after this run of sentences: a punchline that ends the shot gets a breath before the cut."""
        return BREATH_S if s.get("punch") and run[-1]["id"] == s["punch"] else 0.0

    def cards(self):
        """A time card ('5 Minutes Later') where the recording jumps: between stories far apart (Dynamic / Hyper), and
        in a channel's style also inside a story when boring play was cut out (card_gap: the jump that earns a card)."""
        d, FPS = self.d, self.fps
        if not (self.o["web_media"] and self.st.get("event_sfx", 0) >= 0.6 and d.lib.get("videos")):
            return
        min_gap, every, inside = self.st.get("card_gap", 300), self.st.get("card_every", 150), self.st.get("card_inside", False)
        out, last_t, t = [], -999.0, 0.0
        for i, c in enumerate(d.clips):
            prev = d.clips[i - 1] if i else None
            if prev and (c.get("story_start") or inside) and prev["kind"] not in ("card", "hook") and c["take"] == prev["take"] \
                    and c["src_in"] - prev["src_out"] > min_gap and t - last_t > every:
                v = d.card(c["src_in"] - prev["src_out"])
                if v:
                    dur = d.duration(v["path"]) or 0.0
                    out.append({"id": f"k{i:04d}", "take": c["take"], "path": v["path"], "src_in": 0.0,
                                "src_out": round(dur, 3), "speed": 1.0, "story": c["story"] + "_card", "kind": "card",
                                "words": [], "punch": [], "fx": [], "motion": {}, "frames": int(dur * FPS),
                                "title": v["stem"]})
                    last_t = t
            out.append(c)
            t += c["frames"] / FPS
        d.clips[:] = out

    # ------------------------------------------------------------------ 2. motion and shots
    def motion(self):
        d, FPS = self.d, self.fps
        minutes = max(0.2, d.frames / FPS / 60)
        budget = int(self.st["punch_per_min"] * minutes)
        cands = [(c, p) for c in d.clips for p in c["punch"] if c["src_in"] <= p["t"] < c["src_out"] - 0.1]
        cands.sort(key=lambda cp: -(cp[1]["strong"] * 1.0 + self.rng.random() * 0.1))
        used = list(self._rule_zooms)
        for c, p in cands:
            t = d.t_out(c, p["t"])
            if len(used) >= budget or any(abs(t - x) < 3.0 for x in used):
                continue
            used.append(t)
            c["motion"].setdefault("punch", []).append(
                {"t": round((p["t"] - c["src_in"]) / c["speed"] - 0.04, 3), "z": 1.34 if p["strong"] else 1.2,
                 "d": self.st.get("punch_d", 0.14)})            # punch_d: a channel's snap zoom (~0.04) or a smooth one
        last_f, introduced = -99.0, set()
        for c in d.clips:                               # zoom onto the HUD element being talked about
            lay = d.lay(c)
            if c["kind"] not in ("talk", "hook") or c["speed"] != 1 or lay.get("game_name") != "fortnite" or lay.get("cam"):
                continue
            g = lay["game"]
            for w in c["words"]:
                hit = next(((xy, q) for rx, xy, q in FOCUS if rx.search(re.sub(r"\W", "", w["w"].lower()))), None)
                spot = hit and hit[0]
                if spot:
                    spot = (g[0] + spot[0] * (g[2] - g[0]), g[1] + spot[1] * (g[3] - g[1]))
                look = not spot and w.get("look")           # "Dane, čau": his character is on screen (screen.people)
                spot = spot or (look and tuple(look))
                t = d.t_out(c, w["s"])
                if not spot or t - last_f < 8 or w["s"] < c["src_in"] or w["s"] > c["src_out"] - 1.0:
                    continue
                if not (w.get("hud") or look):               # seen on screen (screen.hud / people): not an empty corner
                    continue
                rel = round(w["s"] - c["src_in"], 3)
                c["motion"]["punch"] = [p for p in c["motion"].get("punch", []) if abs(p["t"] - rel) > 1.8]
                hold = min(1.4, c["src_out"] - w["s"] - 0.5)
                c["motion"].setdefault("focus", []).append({"t": rel, "hold": round(hold, 2), "z": 2.0, "x": spot[0], "y": spot[1]})
                last_f = t
                if look and len(look) > 2 and look[2] not in introduced and card(look[2]):   # first time on screen: his card
                    introduced.add(look[2])
                    d.text.append({"s": round(t + 0.15, 3), "e": round(t + 2.8, 3), "style": "nick", **card(look[2])})
        cam_run, allowed = 0.0, None
        if self.st.get("react_every"):                  # a channel's style: the strongest reactions only, spaced out
            score = {x["id"]: x.get("score", 0) for x in d.stories}
            base = [c for c in d.clips if c["kind"] in ("talk", "hook") and 1.2 <= c["frames"] / FPS <= 8
                    and any(p["z"] > 1.25 for p in c["motion"].get("punch", []))]
            allowed, taken = set(), []
            for c in sorted(base, key=lambda c: -score.get(c["story"], 0)):
                t = c["start"] / FPS
                if all(abs(t - x) >= self.st["react_every"] for x in taken):
                    allowed.add(c["id"])
                    taken.append(t)
        for c in d.clips:                               # dual screen: cut it into two shots, game / camera
            lay = d.lay(c)
            if not lay.get("cam") or c["kind"] == "card":
                continue
            # punchline in speech → camera full screen; punchline in the game (action, slow-mo) → game alone;
            # otherwise game full screen with the camera small in the top-left corner
            react = c["kind"] in ("talk", "hook") and 1.2 <= c["frames"] / FPS <= 8 \
                and any(p["z"] > 1.25 for p in c["motion"].get("punch", []))
            react = react and cam_run < 6                   # a reaction, not a talking head
            react = react and (allowed is None or c["id"] in allowed)
            if lay.get("type") == "corner":                 # the camera is already in the picture, in its corner
                big = lay["cam"][2] - lay["cam"][0] >= 0.3      # smaller would be blurry full screen
                c["shot"] = "cam" if react and big else None
                c["cam_box"], c["game_box"] = lay["cam"], lay["game"]
                cam_run = cam_run + c["frames"] / FPS if c["shot"] else 0.0
                continue
            c["shot"] = "cam" if react else "game" if c["kind"] in ("action", "slowmo", "freeze", "replay", "lapse") else "pip"
            cam_run = cam_run + c["frames"] / FPS if react else 0.0
            c["cam_box"], c["game_box"] = lay["cam"], lay["game"]
            c["pip"] = {k: self.o.get(k, v) for k, v in (("cam_x", 0.0125), ("cam_y", 0.022), ("cam_w", 0.3), ("cam_border", False))}
        alt = False
        for i, c in enumerate(d.clips):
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
            hits = [h for h in d.snd[c["take"]]["hits"] if c["src_in"] < h[0] < c["src_out"] and h[1] > 2.6]
            m["shake"] = [{"t": round((h[0] - c["src_in"]) / c["speed"], 3), "a": float(np.clip(6 + 4 * (h[1] - 2.6), 6, 18))}
                          for h in hits[:3]] if c["kind"] in ("talk", "action", "hook") else []
            if c.get("story_start") and i > 0:
                m["trans"] = "whip"
            if c["kind"] == "replay":
                m["trans"] = "rewind"
            if i == 1 and d.clips[0]["kind"] == "hook":
                m["trans"] = "rewind"
        n = sum(len(c["motion"]["punch"]) for c in d.clips)
        nf = sum(len(c["motion"].get("focus", [])) for c in d.clips)
        d.log(f"Animace: {n} punch-in zoomů, {nf} zoomů na mapu/HP/zbraň, {sum(len(c['motion']['shake']) for c in d.clips)} otřesů, "
              f"{sum(1 for c in d.clips if c['motion'].get('trans'))} přechodů, "
              f"{sum(1 for c in d.clips if c['kind'] in ('slowmo', 'replay', 'freeze'))} zpomalení/replay/freeze.")

    # ------------------------------------------------------------------ last: Proč? (creative/why.py)
    def why(self):
        from creative.why import review
        return review(self.d, self.talk, self.fps)

    # ------------------------------------------------------------------ 3. text
    def captions(self):
        d, FPS = self.d, self.fps
        mode = self.o["captions_mode"]
        out = []
        if mode == "punch":
            last = -99.0
            for c in d.clips:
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
                    t0 = d.t_out(c, grp[0]["s"]) if grp else 0
                    if not grp or np.mean([w.get("p", 0.8) for w in grp]) < 0.72 or t0 - last < 7:
                        continue
                    out.append({"s": t0 - 0.03, "e": min(t0 + 1.25, (c["start"] + c["frames"]) / FPS),
                                "text": " ".join(w["w"] for w in grp).strip(" ,."), "style": "punch"})
                    last = t0
        elif mode == "full":
            for c in d.clips:
                if c["speed"] != 1:
                    continue
                end = (c["start"] + c["frames"]) / FPS
                ws = [w for w in c["words"] if w.get("p", 0.8) >= 0.45]
                grp = []
                for w in ws + [None]:
                    if grp and (w is None or w["s"] - grp[-1]["e"] > 0.3 or len(grp) >= 3
                                or len(" ".join(x["w"] for x in grp + [w])) > 16 or grp[-1]["w"].endswith((".", "!", "?", ","))):
                        s = d.t_out(c, grp[0]["s"])
                        out.append({"s": s, "e": min(end, max(d.t_out(c, grp[-1]["e"]) + 0.08, s + 0.5)),
                                    "text": " ".join(x["w"] for x in grp), "style": "cap"})
                        grp = []
                    if w:
                        grp.append(w)
        # labels: replay tag, freeze-frame title
        for c in d.clips:
            t = c["start"] / FPS
            if c["kind"] == "replay":
                out.append({"s": t, "e": t + c["frames"] / FPS, "text": "REPLAY", "style": "tag"})
            if c["kind"] == "freeze":
                out.append({"s": t, "e": t + c["frames"] / FPS, "text": "BOOM", "style": "freeze"})
        out.sort(key=lambda x: x["s"])
        for a, b in zip(out, out[1:]):
            if a["style"] == b["style"]:
                a["e"] = min(a["e"], b["s"])
        d.text[:] = [x for x in d.text if x["style"] == "nick"] + [x for x in out if x["e"] - x["s"] >= 0.15]   # cards stay

    # ------------------------------------------------------------------ 4. memes + pictures
    def pictures(self):
        """Persons / skins, then MEMES in three forms that take turns so the same joke never repeats the same way:
        an image (AI-checked meaning), a video meme from the asset pack (with its sound), or an effect meme
        (WASTED on a death, MISSION PASSED on a kill / win, vine-boom zoom on a surprise)."""
        d, FPS = self.d, self.fps
        if not self.o["web_media"]:
            return
        online = d.online()
        # ---- people & Fortnite skins named in speech
        marks = [(d.t_out(c, m["t"]), m, c) for c in d.clips for m in c.get("marks", [])
                 if c["kind"] != "hook" and c["src_in"] <= m["t"] < c["src_out"] + 0.3]
        fortnite = any((t.get("layout") or {}).get("game_name", "fortnite") == "fortnite" for t in d.takes.values())
        names = d.skin_names() if online and fortnite else {}
        for c in d.clips:
            if c["kind"] in ("hook", "card"):
                continue
            ws = [(d.norm(w["w"]), w) for w in c["words"] if c["src_in"] <= w["s"] < c["src_out"]]
            for i in range(len(ws)):
                for k in (3, 2, 1):
                    n = " ".join(x[0] for x in ws[i:i + k])
                    short_lower = len(n) < 6 and not ws[i][1]["w"][:1].isupper()   # "dali" (gave) ≠ skin Dalí
                    if len(ws[i:i + k]) == k and n in names and not short_lower:
                        marks.append((d.t_out(c, ws[i][1]["s"]), {"type": "person", "t": ws[i][1]["s"], "skin": n}, c))
                        break
        tk = self.talk
        used, last_p = {}, -99.0
        for t, m, c in sorted(marks, key=lambda x: x[0]):
            key = m.get("skin") or m.get("term", "").lower()
            if not online or t - used.get(key, -999) < 180 or t - last_p < 12:
                continue
            asset = {"id": key, "title": m.get("skin") or m["term"], "skin": m.get("skin"), "term": m.get("term")}
            dec = tk.new("person", t, t + 2.4, asset, "hráč zmínil " + asset["title"], 2, clip=c["id"], min_dur=2.4)
            dec = tk.negotiate(dec, d.check, self._move_only)
            if dec:
                img = d.apply(dec)
                used[key], last_p = dec["fit"]["t0"], dec["fit"]["t0"]
                d.log("Obrázek: " + img["title"])
        # ---- memes: only where the AI confirmed the moment AND picked the meme by its meaning
        L = self.L                                          # what the user taught
        bad_memes, cuts = L["meme_bad"], L.get("vmeme_cut", {})
        mlen = L["meme_len"][1] if L.get("meme_len", [0])[0] >= 3 else None
        shift = max(-1.0, min(1.0, L["meme_shift"][1])) if L.get("meme_shift", [0])[0] >= 3 else 0.0
        vids = {"vid:" + v["title"]: dict(v, off=cuts[v["path"]][0], dur=cuts[v["path"]][1] or v["dur"])
                if v["path"] in cuts else v for v in d.video_memes() if v["title"] not in bad_memes}
        wasted, passed = self._sfx_file(r"wasted"), self._sfx_file(r"mission passed")
        boom = self._sfx_file(r"vine boom") or self._sfx_file(r"boom (impact|sound effect)")
        generic_ok = self.st.get("event_sfx", 0) >= 0.6     # Dynamic / Hyper: effect memes as a variation
        hyper = self.st.get("event_sfx", 0) >= 1
        last_form, last_fx = None, {}
        snd = {"wasted": wasted, "passed": passed, "boom": boom}
        sure = any(r.get("memes") or r.get("effect") in FX_RULE for r in self.rules)
        if sure:
            n0 = len(d.overlays)
            for m in self.moments:                      # the user's rules first
                self._rule_meme(m, vids, snd, online)
            ruled = [o["t0"] for o in d.overlays[n0:]]
        cands = sorted(((d.t_out(c, e["t"]), e, c) for c in d.clips for e in c.get("events", [])
                        if e.get("meme") and c["kind"] not in ("hook", "card") and c["src_in"] <= e["t"] - 0.1 < c["src_out"]),
                       key=lambda x: x[0])
        if sure:                                        # next to the rules only the AI's sure picks, never near a rule meme
            gap = self.st.get("meme_gap", 40)
            cands = [x for x in cands if x[1].get("fit", 0) >= SURE_FIT and x[1].get("strength", 0) >= SURE_STRENGTH
                     and all(abs(x[0] - r) >= gap for r in ruled)]
        # where and how long: strongest moments first, spacing, the pause after the line (memes.py)
        plan = plan_memes({"gap": self.st.get("meme_gap", 40), "shift": shift, "mlen": mlen, "cands": [
            {"id": i, "t": t, "strength": e.get("strength", 5.0), "fit": e.get("fit", 0.5), "meme": e["meme"],
             "gap": d.next_speech(t) - t} for i, (t, e, c) in enumerate(cands)]})
        for pm in plan["memes"]:
            _, e, c = cands[pm["id"]]
            t = pm["t"]
            ev, key, forms = e.get("event"), e["meme"], []
            # the forms this moment may take, best first; the editor says which one fits
            if key in vids:
                forms.append(("vmeme", vids[key], max(2.0, vids[key]["dur"]), 1.5))
            img = key if key not in vids else e.get("alt")
            if img and (online or d.lib.get("images")):
                forms.append(("meme", img, pm["dur"], 1.3))
                if e.get("alt") and e["alt"] != img:     # the AI's second pick, if the first cannot be found
                    forms.append(("meme", e["alt"], pm["dur"], 1.3))
            if generic_ok and ev:                               # same moment, other form: keeps memes from repeating
                if ev == "death" and wasted and t - last_fx.get("wasted", -999) > 150:
                    forms.append(("fxmeme", "wasted", 2.4, 2.4))
                if ev in ("kill", "win") and passed and t - last_fx.get("passed", -999) > 150:
                    forms.append(("fxmeme", "passed", 2.6, 2.6))
                if ev in ("surprise", "scared") and hyper and boom and t - last_fx.get("boom", -999) > 60:
                    forms.append(("fxmeme", "boom", 0.9, 0.9))
            if not forms:
                continue
            # the AI's pick first; another form only so the same form does not come twice in a row
            forms.sort(key=lambda f: f[0] == last_form and len(forms) > 1)
            dec = self._place(c, t, forms, snd, pm["why"], 4 if pm.get("why", "").startswith("vrchol") else 3)
            if not dec:
                continue
            s0, op = dec["fit"]["t0"], dec["op"]
            if op == "meme":
                d.log(f"Meme ({ev or 'AI'}): {dec['fit']['asset']['title']} – {pm['why']}")
            elif op == "vmeme":
                d.log(f"Video meme ({ev}): {dec['asset']['title']}")
            else:
                last_fx[dec["asset"]["id"]] = s0
                d.log(f"Efekt meme ({ev}): {dec['asset']['id'].upper()}")
            e["covered"] = True
            last_form = op

    def _place(self, c, t, forms, snd, why, prio, quiet=0.0):
        """One moment, its possible forms best first [(op, what, dur, min dur)]: proposed to the editor until one
        fits (moved into the pause, or the next form) – then done. Returns the agreed decision or None."""
        d, FPS, tk = self.d, self.fps, self.talk
        bad_memes = self.L["meme_bad"]

        def fields(i, at):
            op, what, dur, lo = forms[i]
            at = max(c["start"] / FPS, at)
            f = {"op": op, "t0": round(at, 3), "t1": round(at + dur, 3), "dur": dur, "min_dur": lo, "form": i, "clip": c["id"]}
            if op == "vmeme":       # its own sound may only just overlap the next words
                f["asset"] = {"id": "vid:" + what["title"], "title": what["title"], "path": what["path"], "name": what["name"],
                              "off": what["off"]}
                f["need_quiet"] = max(0.6, quiet)
                f["sound_s"] = min(what["dur"], max(1.2, d.next_speech(at) - at + 0.8))
                f["volume_db"] = -6
            elif op == "meme":
                f["asset"] = {"id": what, "title": what, "avoid": sorted(bad_memes)}
                if self.st.get("meme_place") == "cam" and c.get("shot") == "pip":
                    f["place"] = "cam"              # a channel's style: the meme takes the camera window's place
            else:
                f["asset"] = {"id": what, "title": what.upper(), "path": (snd.get(what) or {}).get("path")}
                f["draw"] = self._fx_draw(what, snd.get(what))
                f["volume_db"] = -7
            if quiet and op != "vmeme":
                f["need_quiet"] = quiet
            return f

        t_first = max(c["start"] / FPS, t)

        def revise(dec, rep):
            at = (rep.get("suggest") or {}).get("t0")
            if rep["code"] in ("speech_overlap", "overlap") and at is not None and at - t_first <= FRESH_S:
                why = "za konec věty" if rep["code"] == "speech_overlap" else "za předchozí efekt"
                return tk.revised(dec, **fields(dec["form"], at)), f"Posouvám o {at - dec['t0']:.1f} s {why} – pointa je pořád čerstvá."
            if rep["code"] == "bad_time" and not dec.get("early") and dec["t0"] - EARLY >= c["start"] / FPS:
                return tk.revised(dec, early=True, **fields(dec["form"], dec["t0"] - EARLY)), \
                    f"Příběh končí hned po pointě – dávám to o {EARLY:.1f} s dřív, přes poslední slovo."
            if dec["form"] + 1 < len(forms):
                nf = fields(dec["form"] + 1, t_first)
                late = f"Pauza je moc daleko (+{at - t_first:.1f} s), pointa by vychladla. " if at is not None else ""
                return tk.revised(dec, **nf), f"{late}Místo toho {OP_CZ[nf['op']]} {nf['asset']['title']}."
            return None

        dec = tk.negotiate(tk.new(why=why, priority=prio, **fields(0, t)), d.check, revise)
        if dec:
            d.apply(dec)
        return dec

    # ------------------------------------------------------------------ the user's rules (PRAVIDLA_STRIHU.txt)
    def rules_pass(self):
        """Find the moments the user's rules describe: a phrase said in a sentence (+ shouting / a fight if the rule
        wants it), each rule at most once per its 'jak často'. Zooms and glitches go in now, before the motion pass."""
        d = self.d
        if not self.rules:
            return
        last, count, taken = {}, {}, []
        for c in d.clips:
            if c["kind"] != "talk":
                continue
            for ln in c.get("lines", []):
                if not c["src_in"] <= ln["t"] - 0.1 < c["src_out"]:
                    continue
                t = d.t_out(c, ln["t"])
                fight = sum(1 for h in d.snd[c["take"]]["hits"] if ln["s"] - 3 < h[0] < ln["t"] + 2) >= 2
                for r in self.rules:
                    ph = match(r, ln["text"], ln["exc"] > 1.2, fight)
                    if not ph:
                        continue
                    if t - last.get(r["name"], -1e9) < (r.get("every") or self.st.get("meme_gap", 40)) or \
                            any(abs(t - x) < 3 for x in taken):
                        break                           # one rule per sentence; too soon after the last one
                    first = plain(ph).split()[0]
                    w = next((w for w in ln["words"] if first in plain(w["w"]) and c["src_in"] <= w["s"] < c["src_out"]), None)
                    m = {"rule": r, "phrase": ph, "c": c, "t": t, "t_word": d.t_out(c, w["s"]) if w else t,
                         "n": count.get(r["name"], 0)}
                    count[r["name"]], last[r["name"]] = m["n"] + 1, t
                    taken.append(t)
                    self.moments.append(m)
                    if r.get("zoom") in ("silny", "jemny"):
                        rel = ((w["s"] if w else ln["t"] - 0.1) - c["src_in"]) / c["speed"]
                        c["motion"].setdefault("punch", []).append(
                            {"t": round(max(0.0, rel - 0.04), 3), "z": 1.34 if r["zoom"] == "silny" else 1.2, "d": 0.14})
                        self._rule_zooms.append(m["t_word"])
                    if r.get("effect") == "glitch":
                        c["fx"].append({"type": "glitch", "t": w["s"] if w else ln["s"]})
                    break
        d.log(f"Pravidla střihu: {len(self.rules)} pravidel, {len(self.moments)} míst – "
              + ", ".join(f"{k} {v}×" for k, v in count.items()))

    def _rule_meme(self, m, vids, snd, online):
        d, r = self.d, m["rule"]
        at = m["t_word"] if r.get("when") == "hned" else m["t"]
        quiet = 0.6 if r.get("when") == "v pauze" else 0.0
        names = r.get("memes", [])
        names = names[m["n"] % len(names):] + names[:m["n"] % len(names)] if names else []   # they take turns
        gap = d.next_speech(at) - at
        L = r.get("length")
        img_dur = L if isinstance(L, float) else max(1.6, min(3.0, gap)) if L == "next" else max(1.6, min(2.2, gap + 0.4))
        pics = d.meme_names()
        forms = []
        for name in names:
            n = plain(name)
            v = next((v for v in vids.values() if n == plain(v["title"])), None) or \
                next((v for v in vids.values() if n in plain(v["title"])), None)
            if v:
                forms.append(("vmeme", v, L if isinstance(L, float) else max(2.0, v["dur"]), 1.5))
                continue
            k = next((k for k, t in pics if n == plain(t)), None) or next((k for k, t in pics if n in plain(t)), None)
            if k and (online or d.lib.get("images")):
                forms.append(("meme", k, img_dur, min(img_dur, 1.3)))
        fx = FX_RULE.get(r.get("effect"))
        if fx:
            forms.append(("fxmeme", fx[0], fx[1], fx[1]))
        if not forms:
            if names:
                d.log(f"Pravidlo [{r['name']}]: žádný z memů {', '.join(names)} není v asset packu.", "warn")
            return
        why = f"pravidlo [{r['name']}]: „{m['phrase']}“"
        dec = self._place(m["c"], at, forms, snd, why, 5, quiet)
        if dec:
            d.log(f"{why} → {OP_CZ[dec['op']]} {dec['asset']['title']}")

    def _move_only(self, dec, rep):
        """A picture of a person: moved a little if something is in the way, otherwise left out."""
        at = (rep.get("suggest") or {}).get("t0")
        if rep["code"] == "overlap" and at is not None and at - dec["t0"] <= FRESH_S:
            return self.talk.revised(dec, t0=round(at, 3), t1=round(at + 2.4, 3)), f"Posouvám o {at - dec['t0']:.1f} s za předchozí obrázek."
        return None

    def _fx_draw(self, kind, snd):
        """What an effect meme looks like, relative to its start: the editor only draws it."""
        if kind in gags.V and kind not in ("wasted", "passed"):
            return gags.draw(kind, snd)
        if kind == "wasted":            # GTA: the world goes grey, red WASTED
            out = {"looks": [{"type": "gray", "a": 0, "b": 2.4}], "text": [{"a": 0.35, "b": 2.4, "text": "WASTED", "style": "wasted"}]}
        elif kind == "passed":
            out = {"text": [{"a": 0.1, "b": 2.6, "text": "MISSION PASSED", "style": "passed"},
                            {"a": 0.5, "b": 2.6, "text": "RESPECT +", "style": "respect"}]}
        else:                           # vine boom: a hard snap zoom on the reaction
            out = {"punch": {"z": 1.55, "d": 0.06}, "looks": [{"type": "boom", "a": 0, "b": 0.9}]}
        if snd:
            out["sfx"] = {"kind": "fxmeme", "gain": -7, "why": kind, "prio": 5, "path": snd["path"], "name": snd["name"], "dur": 4}
        return out

    # ------------------------------------------------------------------ 4b. the editor's jokes (gags.py)
    def gags(self):
        """On the komik's moments (a death, a fail, an awkward silence…) the gag an editor would make: variants take
        turns, GAP s apart, the editor says if it fits (a meme there, speech in the way). Not in a calm style."""
        d, FPS = self.d, self.fps
        if self.st.get("punch_per_min", 1) < 1:          # horror / calm: no jokes over the atmosphere
            return
        have = gags.available(self._sfx_file)
        cands = sorted(((d.t_out(c, g["t"]), g, c) for c in d.clips for g in c.get("gags", [])
                        if c["kind"] not in ("hook", "card") and c["src_in"] <= g["t"] - 0.1 < c["src_out"]), key=lambda x: x[0])
        fun = {x["id"]: (x.get("critic") or {}).get("fun", 0) for x in d.stories}
        used, last, n = {}, -1e9, 0
        for t, g, c in cands:
            soft = g["typ"] in gags.SOFT                 # absurd / dumb line / awkward: only in a truly funny scene
            if t - last < (gags.SOFT_GAP if soft else gags.GAP) or (soft and fun.get(c["story"], 0) < gags.SOFT_FUN):
                continue
            k = gags.pick(g["typ"], t, have, used)
            if not k:
                continue
            dur = gags.V[k][5]
            dec = self._place(c, t, [("fxmeme", k, dur, min(dur, 1.0))], have, f"{gags.TYPES[g['typ']]}: {g['proc']}", 4)
            if dec:
                used[k], last, n = dec["fit"]["t0"], dec["fit"]["t0"], n + 1
                for e in d.sfx[::-1]:                    # its sound says why it is there (Proč?)
                    if e["kind"] == "fxmeme" and abs(e["t"] - dec["fit"]["t0"]) < 0.01:
                        e["why"] = f"gag {k} – {g['typ']}: {g['proc']}"
                        break
                d.log(f"Gag ({g['typ']}): {k} – {g['proc']}")
        d.log(f"Gagy: {n} z {len(cands)} vtipných chvil (smrt, fail, trapnost…)")

    # ------------------------------------------------------------------ 5. sound design
    def sound_design(self):
        d, FPS = self.d, self.fps
        soft = jumps = 0
        for m in self.moments:                          # the user's rules: their sound, exactly on their moment
            names = m["rule"].get("sfx") or []
            if not names:
                continue
            name = plain(names[m["n"] % len(names)])
            f = min((s for s in d.lib["sfx"] if name in plain(s["name"]) and s["name"] not in self.L["sfx_bad"]),
                    key=lambda s: len(s["name"]), default=None)  # "Airhorn.mp3", not "Sad Violin Airhorn – MLG…"
            if f:
                t = m["t_word"] if m["rule"].get("when") == "hned" else m["t"]
                d.sfx.append({"kind": "rule", "t": round(t, 3), "gain": -10, "why": f"pravidlo [{m['rule']['name']}]",
                              "prio": 5, "path": f["path"], "name": f["name"]})
        last_riser = -99.0
        hyper = self.st.get("event_sfx", 0) >= 1
        for c in d.clips:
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
                    self.add_sfx("glitch", d.t_out(c, f["t"]), -13, "glitch", 3)
        for o in d.overlays:
            if o["kind"] != "vmeme":                    # a video meme brings its own sound
                self.add_sfx("pop", o["t0"], -13, o["title"], 4)
        # a joke sound with no picture feels random (customer feedback): Hyper only, on moments the AI confirmed
        for c in d.clips if hyper and not self.rules else []:
            for e in c.get("events", []):
                if e.get("event") and e.get("meme") and not e.get("covered") and c["src_in"] <= e["t"] - 0.1 < c["src_out"]:
                    self.add_sfx("ev:" + e["event"], d.t_out(c, e["t"] - 0.05), -10, e["event"], 3)
        for x in d.text:
            if x["style"] in ("punch", "title"):
                self.add_sfx("pop", x["s"], -16, "text", 1)
        minutes = max(0.2, d.frames / FPS / 60)
        budget = int(self.st["sfx_per_min"] * minutes)
        keep = []
        for e in sorted(d.sfx, key=lambda e: (-e["prio"], e["t"])):     # the most important sounds win the budget
            if len(keep) < budget and all(abs(e["t"] - k["t"]) > 0.45 for k in keep):
                keep.append(e)
        out, tk = [], self.talk
        for e in sorted(keep, key=lambda e: e["t"]):      # files chosen in time order: no same sound twice in a row
            f = (e if e.get("path") else None) or self.sfx_pick(e["kind"]) \
                or (self.sfx_pick("impact") if e["kind"] in ("camera", "glitch") else None) \
                or (self.sfx_pick("whoosh") if e["kind"] == "rewind" else None)
            if not f:
                continue
            dec = tk.new("sfx", e["t"], e["t"] + min(e.get("dur") or 0.7, 3), {"id": f["name"], "title": f["name"], "path": f["path"]},
                         e["why"], e["prio"], volume_db=e["gain"], kind=e["kind"])
            dec = tk.negotiate(dec, d.check, self._revise_sfx)
            if dec:
                out.append(dict(e, t=dec["t0"], path=dec["asset"]["path"], name=dec["asset"]["title"]))
        d.sfx[:] = out

    def music_levels(self):
        """How loud the music is, and the drops: on the strongest punchlines the music stops just before the line and
        comes back after the laugh – the silence makes the joke land. Not on every joke, or it stops being a trick."""
        d, FPS, tk = self.d, self.fps, self.talk
        d.music_mix.update(MUSIC_DB)
        if not d.music:
            return
        score = {s["id"]: s.get("score", 0) for s in d.stories}
        own_sound = [(e["t"] - 1, e["t"] + e.get("dur", 2) + 1) for e in d.sfx if e["kind"] in ("vmeme", "fxmeme")]
        cands = sorted(((score.get(c["story"], 0), d.t_out(c, p["t"])) for c in d.clips if c["kind"] == "talk"
                        for p in c["punch"] if p["strong"] and c["src_in"] <= p["t"] < c["src_out"]
                        and score.get(c["story"], 0) >= DROP_SCORE), reverse=True)
        if self.rules:                                  # the user's rules say where the music stops
            cands = [(1.0, m["t_word"], m["rule"]["music"]) for m in self.moments if m["rule"].get("music") in ("stopka", "ztlumit")]
        else:
            cands = [(sc, tp, "stopka") for sc, tp in cands]
        gap, done = (0 if self.rules else self.st.get("meme_gap", 40) * 1.5), []
        for sc, tp, how in cands:
            if any(abs(tp - x) < gap for x in done) or any(a <= tp <= b for a, b in own_sound):
                continue                                # a meme with its own sound already moves the music aside
            why = "podle tvého pravidla" if self.rules else f"pointa silného příběhu (skóre {sc:.2f})"
            dec = tk.new("mdrop", tp - 0.45, tp + 1.4, {"id": "", "title": ""}, f"{why} – ticho před vtipem", 2,
                         volume_db=-40 if how == "stopka" else -10, punch=round(tp, 3))
            if tk.negotiate(dec, d.check, lambda dec, rep: None):
                d.apply(dec)
                done.append(tp)

    def _revise_sfx(self, dec, rep):
        if rep["code"] == "bad_time" and -0.5 <= dec["t0"] < 0:        # a whoosh just before the very start
            return self.talk.revised(dec, t0=0.0, t1=dec["t1"] - dec["t0"]), "Posouvám na úplný začátek videa."
        if rep["code"] == "asset_missing" and dec["kind"] not in ("vmeme", "fxmeme"):
            f = self.sfx_pick(dec["kind"])
            if f and f["path"] != dec["asset"]["path"]:
                return self.talk.revised(dec, asset={"id": f["name"], "title": f["name"], "path": f["path"]}), f"Beru jiný zvuk: {f['name']}."
        return None

    # ------------------------------------------------------------------ 6. music
    def music_plan(self):
        d, FPS = self.d, self.fps
        if not self.o["music"]:
            return
        lib = [dict(m, risk=d.music_risk(m["path"])) for m in d.lib["music"]]   # re-check: older scans
        lib = [m for m in lib if m["name"] not in self.L["music_bad"]]
        pool = [m for m in lib if m["risk"] == "low"]
        if len(pool) < 8 and not self.o.get("safe_music"):       # unknown tracks only when the pack has almost no safe music (Content ID risk)
            pool += [m for m in lib if m["risk"] == "unknown"]
        if not pool:
            return
        total = d.frames / FPS
        # one track per block of stories (~60–120 s), mood from what happens in the block
        blocks, cur, t0 = [], [], 0.0
        for c in d.clips:
            t = c["start"] / FPS
            if c.get("story_start") and cur and t - t0 > 60:
                blocks.append((t0, t, cur)); cur, t0 = [], t
            cur.append(c)
        blocks.append((t0, total, cur))
        used = set()
        last_mood = None
        # how each track really sounds: its drive ranked inside this pack (0 = calmest, 1 = most driving);
        # tracks without a mood get one from their sound (dark / soft → calm, bright → comedy)
        ch = {m["path"]: d.character(m["path"]) for m in pool}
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
            if mood == last_mood and len(blocks) > 2 and self.rng_music.random() < 0.5:
                mood = {"chill": "funny", "funny": "chill", "tense": "chill", "hype": "funny"}.get(mood, mood)
            last_mood = mood
            cand = [m for m in pool if m["mood"] == mood and _title(m) not in used] or [m for m in pool if _title(m) not in used] or pool
            target = min(1.0, want.get(mood, 0.5) + (0.15 if action >= 4 else 0))   # a big fight: the hardest track
            cand = sorted(cand, key=lambda m: abs(rank[m["path"]] - target))[:3]       # closest in sound, a little variety
            m = self.rng_music.choice(cand)
            if m["mood"] != mood:                       # Proč tahle hudba? No track of this block's mood: none
                d.log(f"Proč hudba {mmss(a)}–{mmss(b)}? Blok má náladu {mood}, v balíčku na ni nic nezbylo → bez hudby.")
                continue
            used.add(_title(m))           # same track can sit in two folders / two qualities
            others = [x for x in cand if x["path"] != m["path"]]

            def revise(dec, rep, others=others):
                if rep["code"] != "asset_missing" or not others:
                    return None
                x = others.pop(0)
                return self.talk.revised(dec, asset={"id": x["path"], "title": x["name"], "path": x["path"], "risk": x["risk"]}), \
                    f"Beru jinou skladbu se stejnou náladou: {x['name']}."
            dec = self.talk.new("music", a, b, {"id": m["path"], "title": m["name"], "path": m["path"], "risk": m["risk"]},
                                f"nálada {mood}" + (", velká akce" if action >= 4 else ""), 2, volume_db=None, mood=mood)
            dec = self.talk.negotiate(dec, d.check, revise)
            if not dec:
                continue
            m = dec["asset"]
            bt = d.beats(m["path"])
            d.music.append({"path": m["path"], "name": m["title"], "start": round(a, 3), "end": round(b, 3),
                            "offset": bt.get("first", 0.0), "mood": mood, "risk": m["risk"]})
