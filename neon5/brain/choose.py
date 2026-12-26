"""Which scenes make the video, the way an editor builds it and not only "the best N":
the best scenes up to the wanted length, a strong start, no dead stretch, no weak ending; what belongs together stays
together. The length is measured on the sentences that will be heard, every time, so a set length is met."""
from bisect import bisect_left

from . import voice
from .scenes import LEAD, LINGER, PAUSE, SAME, SHORT, plain

MIN_AUTO, MIN_SET = 0.35, 0.2      # weaker scenes never get in; with a length set by the user they may (he asked for 30 minutes)
STRONG, REFILL, DEAD, ENDING = 0.55, 0.45, 0.42, 0.5
OPEN_S, DEAD_S, LONGEST = 90.0, 120.0, 1800.0             # 53 people's cuts of two-hour streams: a median of 33 minutes
HOLD, BRIDGE_MAX = 30.0, 40.0      # s of one situation that stay together: people's have a median of 29
LONE = 9.0                         # s: a shorter moment on its own gets what was said right before and after it. Of people's 14 % are shorter than 8 s, 4 % than 5 s;
                                   # with it the choice is closer to theirs in 38 of 53 streams (F1 0.460 → 0.464)
NEXT = 1.5                         # s: words this close to a kill nobody talked over come along with it
LATE = 0.1                         # people keep more of a stream's beginning: 46 of 53 human cuts
LIVELY = 4.0                       # weight of what people keep (rank.py) against the AI's view: of eight scenes side by side it finds
                                   # the kept ones in 82 % of pairs, the AI in 50–60 %, and both together no better than it alone
EDGE = 0.43                        # s of breath around a piece of speech (18 cuts of 3 recordings: the length is then right within 4 %)
ROOM = 0.67                        # of the breath at both ends of a situation: more often than not the next word comes sooner
MEME_BONUS, SURE_FIT, SURE_POWER = 0.05, 0.69, 7.5


def value(s, by, late, lively=LIVELY):
    """How much the scene is worth in the video. late: 0 = start of the recording, 1 = its end; lively: its weight by genre (genre.py)."""
    m, v = [by[i]["meme"] for i in s["units"] if by[i].get("meme")], s["score"]
    if any(x["fit"] >= SURE_FIT and x["strength"] >= SURE_POWER for x in m):
        v += MEME_BONUS
    v -= bool(s["units"]) and all(by[i]["filler"] for i in s["units"])      # "Ehm… ehm… ehm…" hummed over the inventory is loud and says nothing
    v -= s["e"] - s["s"] < SHORT                                    # "Ok," on its own is a flash, not a scene: only as a part of something
    v += lively * (s["live"] - 0.55) if "live" in s else -LATE * (late - 0.5)      # the liveliness knows the place in the recording
    return v + (0.25 if s.get("premise") and s["s"] < 240 else 0)


def heard(scenes, by, style, on):
    """Seconds of video these scenes make: sentences for which on(scene, id) holds and the pauses the cutter leaves between them."""
    t, last, order = 0.0, None, 0
    for s in scenes:
        for i in s["units"] or [None]:
            order += 1
            if i and not on(s, i):
                continue
            x = by[i] if i else s
            gap = max(0.0, x["s"] - last[1]) if last and last[0] == s["take"] else 0.0
            whole = last and last[0] == s["take"] and last[2] == order - 1 and gap <= max(style.get("gap", 0), style["pause"])
            away = not last or last[0] != s["take"] or gap > SAME                       # the video jumps elsewhere and takes a breath
            t += x["e"] - x["s"] + (gap if whole else min(gap, style["pause"]) + EDGE + away * ROOM * (LEAD + LINGER - 1) * style["pause"])
            last = (s["take"], x["e"], order)
    return t


def trim(s, by):
    """Sentences to leave out inside a scene: filler at its start, a line said again right after."""
    us, out = [by[i] for i in s["units"]], set()
    for u in us:
        if not u["filler"]:
            break
        out.add(u["id"])
    for a, b in zip(us, us[1:]):
        x, y = set(plain(a["text"]).split()), set(plain(b["text"]).split())
        if len(plain(a["text"]).split()) >= 3 and len(x & y) / len(x) > 0.7 and b["s"] - a["e"] < 6:
            out.add(a["id"])
    return out if len(out) < len(us) else set()


class Chooser:
    def __init__(self, scenes, units, plots, opts, style):
        self.by, self.style = {u["id"]: u for u in units}, style
        self.scenes = sorted(scenes, key=lambda s: (s["take"], s["s"]))
        self.sc = {s["id"]: s for s in self.scenes}
        self.home = {i: s["id"] for s in self.scenes for i in s["units"]}
        self.line = sorted((self.by[i] for i in self.home), key=lambda u: (u["take"], u["s"]))        # everything that was said, in order
        self.at = {u["id"]: k for k, u in enumerate(self.line)}
        self.target = opts["target_minutes"] * 60
        self.cut, self.lapse = {}, {}                             # sentence → why it must not be heard / its time lapse
        self.must = {}                                            # scene → why it must stay
        self._orders(units, plots)
        total, t = sum(s["e"] - s["s"] for s in self.scenes) or 1.0, 0.0
        self.v = {}
        for s in self.scenes:
            self.v[s["id"]] = value(s, self.by, t / total, style.get("lively", LIVELY))
            t += s["e"] - s["s"]
        line = sorted(self.v.values())
        self.than = {i: f"{100 * bisect_left(line, x) // len(line)} % záznamu" for i, x in self.v.items()}    # what the user is told instead of a mark
        self.out = {s["id"]: trim(s, self.by) | {i for i in s["units"] if i in self.cut} for s in self.scenes}
        self.free = [s["id"] for s in self.scenes if not s["units"] or len(self.out[s["id"]]) < len(s["units"])]
        self.must = {i: w for i, w in self.must.items() if i in self.free}

    def _orders(self, units, plots):
        keep = {}
        for o in voice.orders(units):
            if o["kind"] == "cut":
                self.cut.update({i: o["why"] for i in o["units"]})
            elif o["kind"] == "keep":
                keep.update({i: o["why"] for i in o["units"]})
            else:
                self.lapse[o["units"][0]] = [o["s"], o["e"], o["speed"]]
        self.cut.update({u["id"]: "soukromá řeč mimo hru" for u in units if u.get("private")})
        self.cut.update({u["id"]: "v záznamu tu na chvíli zmizel obraz" for u in units if u.get("unseen")})
        for s in self.scenes:
            why = next((keep[i] for i in s["units"] if i in keep), None)
            if why:
                self.must[s["id"]] = why
        left = self.target / 2 or 1e9                             # of a set length they take half at most, the longest first: he wants to be heard too
        for s in sorted((s for s in self.scenes if s["kind"] == "film" and self.style.get("films")), key=lambda s: s["s"] - s["e"]):
            if s["e"] - s["s"] <= left:
                self.must[s["id"]] = "cutscéna, děj hry"
                left -= s["e"] - s["s"]
        for pl in plots.values():
            for b in pl["beats"]:
                for i in self.around(b["scene"]) if b["scene"] in self.sc else []:
                    self.must[i] = f"kostra děje ({b['role']}): {b['what']}"

    def around(self, i):
        """A turn of the story is shown whole: its scene and what was said right before and after it, HOLD seconds together."""
        xs, hold = [s for s in self.scenes if s["take"] == self.sc[i]["take"] and s["units"]], self.style.get("hold", HOLD)
        a = b = next((k for k, s in enumerate(xs) if s["id"] == i), None)
        if a is None:
            return [i]
        while True:
            near = [(xs[a]["s"] - xs[a - 1]["e"], a - 1, b)] if a else []
            near += [(xs[b + 1]["s"] - xs[b]["e"], a, b + 1)] if b + 1 < len(xs) else []
            gap, x, y = min(near, default=(1e9, a, b))
            if gap > PAUSE or xs[y]["e"] - xs[x]["s"] > hold:
                return [s["id"] for s in xs[a:b + 1]]
            a, b = x, y

    # ---------------------------------------------------------------- length and what belongs together
    def seconds(self, ids):
        return heard([s for s in self.scenes if s["id"] in ids], self.by, self.style, lambda s, i: i not in self.out[s["id"]])

    def whole(self, ids):
        """+ the scene without which one makes no sense, + short pieces between two close scenes (no jumping about)."""
        ids, why = set(ids), {}
        for i in list(ids):
            n = self.sc[i].get("needs")
            if n in self.free and n not in ids:
                ids.add(n)
                why[n] = "bez ní nedává smysl další scéna"
        a, mid = None, []
        for s in self.scenes:
            if s["id"] in ids:
                if a and mid and a["take"] == s["take"] and s["s"] - a["e"] <= self.style.get("hold", HOLD) / 2 and sum(x["e"] - x["s"] for x in mid) <= BRIDGE_MAX \
                        and not any(i in self.cut for x in mid for i in x["units"]):
                    why.update({x["id"]: "spojuje dvě scény" for x in mid})
                a, mid = s, []
            else:
                mid.append(s)
        return ids | set(why), why

    def around_short(self, ids):
        """The sentences a moment shorter than LONE seconds needs to make sense on its own: what was said right before it, then right after."""
        runs, more = [], []
        for s in self.scenes:
            if s["id"] in ids:
                if runs and runs[-1][-1]["take"] == s["take"] and s["s"] - runs[-1][-1]["e"] <= SAME:
                    runs[-1].append(s)
                else:
                    runs.append([s])
        follows = lambda k: 0 <= k < len(self.line) - 1 and self.line[k]["take"] == self.line[k + 1]["take"] and self.line[k + 1]["s"] - self.line[k]["e"] <= PAUSE
        for s in self.scenes:                                             # what the game announced while nobody talked: with the words right before and after it
            if s["id"] in ids and s.get("event") and not s["units"]:
                more += [u["id"] for u in self.line if u["take"] == s["take"] and u["id"] not in self.cut and (0 <= s["s"] - u["e"] <= NEXT or 0 <= u["s"] - s["e"] <= NEXT)]
        for run in runs:
            said = [i for s in run for i in s["units"] if i not in self.out[s["id"]]]
            if not said or not all(s["units"] for s in run):              # a fight without words needs none
                continue
            a, b, size = self.at[said[0]], self.at[said[-1]], sum(self.by[i]["e"] - self.by[i]["s"] for i in said)
            while size < LONE:
                if follows(a - 1) and self.line[a - 1]["id"] not in self.cut:
                    a = k = a - 1
                elif follows(b) and self.line[b + 1]["id"] not in self.cut:
                    b = k = b + 1
                else:
                    break
                more.append(self.line[k]["id"])
                size += self.line[k]["e"] - self.line[k]["s"]
        return more

    def pick(self, order, limit):
        """The best scenes from the top of `order` that fit the length (with everything that comes along with them)."""
        def size(n):
            ids = self.whole(set(self.must) | set(order[:n]))[0]
            return self.seconds(ids) + sum(self.by[i]["e"] - self.by[i]["s"] for i in self.around_short(ids))
        lo, hi = 0, len(order)
        while lo < hi:
            n = (lo + hi + 1) // 2
            lo, hi = (n, hi) if size(n) <= limit else (lo, n - 1)
        if self.target and lo < len(order) and size(lo + 1) - limit < limit - size(lo):       # closer to the wanted length
            lo += 1
        return order[:lo]

    # ---------------------------------------------------------------- the video as a whole
    def weak_spot(self, core):
        """(scene to leave out, why) or None."""
        xs, t, pos = [s for s in self.scenes if s["id"] in core], 0.0, []
        if len(xs) < 3:
            return None
        q = lambda s: 1.0 if s["id"] in self.must else self.v[s["id"]]
        d = {s["id"]: self.seconds({s["id"]}) for s in xs}
        for s in xs:
            pos.append(t)
            t += d[s["id"]]

        def worst(w):
            w = [s for s in w if s["id"] not in self.must]
            return min(w, key=q)["id"] if w else None
        start = [s for s, p in zip(xs, pos) if p < OPEN_S]
        if max(map(q, start)) < STRONG and self.dropped.get("slabý začátek", 0) < 4 and worst(start):
            return worst(start), "slabý začátek"
        for i, p in enumerate(pos):
            w = [s for s, x in zip(xs[i:], pos[i:]) if x < p + DEAD_S]
            size = sum(d[s["id"]] for s in w)
            if size >= DEAD_S * 0.8 and sum(q(s) * d[s["id"]] for s in w) / size < DEAD and worst(w):
                return worst(w), "hluché místo"
        if q(xs[-1]) < ENDING and self.dropped.get("slabý konec", 0) < 3:
            return xs[-1]["id"], "slabý konec"
        return None

    def run(self):
        """{scene: why it stays}, {scene: why it was left out}"""
        order = sorted((i for i in self.free if i not in self.must), key=lambda i: (-self.v[i], i))
        if self.target:
            limit, order = self.target, [i for i in order if self.v[i] >= MIN_SET]
        else:
            limit = self.style.get("longest", LONGEST) + sum(s["e"] - s["s"] for s in self.scenes if s["kind"] == "film" and s["id"] in self.must)
            top = max(1, round(len(self.scenes) * self.style["share"])) if len(self.scenes) >= 20 else len(order)
            order = [i for i in order if self.v[i] >= MIN_AUTO][:top] + [i for i in order[top:] if self.v[i] >= max(MIN_AUTO, REFILL)]
            size = min(limit, self.seconds(self.whole(set(self.must) | set(order[:top]))[0]))
            limit = max(150.0, size)
        core, left, self.dropped = self.pick(order, limit), {}, {}
        for _ in range(25):
            bad = self.weak_spot(set(core) | set(self.must))
            if not bad:
                break
            left[bad[0]] = bad[1]
            self.dropped[bad[1]] = self.dropped.get(bad[1], 0) + 1
            first = set(core)                                     # what comes in instead must be better than "just ok"
            order = [i for i in order if i not in left and (i in first or self.v[i] >= REFILL)]
            core = self.pick(order, limit)
        ids, why = self.whole(set(self.must) | set(core))
        for i in self.around_short(ids):
            s = self.home[i]
            if s not in ids:
                ids.add(s)
                self.out[s], why[s] = set(self.sc[s]["units"]), "aby krátká chvíle vedle ní dávala smysl"
            self.out[s].discard(i)
        for i in core:
            why[i] = f"{'silný moment' if self.v[i] >= STRONG else 'doplňuje délku'}, živější než {self.than[i]}"
        return {i: self.must.get(i) or why[i] for i in ids}, left

    def teaser(self, ids):
        """A strong line from later in the video: not what the viewer hears in the first minutes anyway."""
        t, late, early = 0.0, [], []
        for s in self.scenes:
            if s["id"] not in ids:
                continue
            p = s["punch"]
            if p and s["kind"] == "talk" and p not in self.out[s["id"]] and self.v[s["id"]] >= STRONG:
                k = s["units"].index(p)
                before = self.by[s["units"][k - 1]] if k and self.by[p]["e"] - self.by[s["units"][k - 1]]["s"] < 7 else None
                if len(self.by[p]["words"]) + (len(before["words"]) if before else 0) >= 6:
                    (late if t > 180 else early).append(s["id"])
            t += self.seconds({s["id"]})
        return max(late or early, key=lambda i: self.v[i], default=None)


def choose(scenes, units, plots, opts, style):
    """Marks scenes and sentences ("selected", "why") and returns the id of the scene for the opening teaser or None."""
    c = Chooser(scenes, units, plots, opts, style)
    keep, left = c.run()
    hook = c.teaser(keep) if opts["cold_open"] else None
    for s in scenes:
        i = s["id"]
        s["value"], s["selected"], s["must"] = round(c.v[i], 3), i in keep, i in c.must
        s["why"] = keep.get(i) or left.get(i) or next((c.cut[u] for u in s["units"] if u in c.cut), None) or \
            f"jiné scény jsou silnější, tahle je živější jen než {c.than[i]}"
        if i == hook:
            s["why"] += " · ukázka na začátku"
        for u in s["units"]:
            c.by[u].update(selected=i in keep and u not in c.out[i], cut_why=c.cut.get(u), lapse=c.lapse.get(u))
    return hook


def by_hand(scenes, units, wanted):
    """The user's own choice of scenes: his word is final, only spoken orders to cut still count inside a scene."""
    by = {u["id"]: u for u in units}
    for s in scenes:
        s["selected"] = bool(wanted.get(s["id"], s["selected"]))
        if s["id"] in wanted:
            s["why"] = "vybráno ručně" if s["selected"] else "vyřazeno ručně"
        out = trim(s, by)
        for u in s["units"]:
            by[u]["selected"] = s["selected"] and u not in out and not (by[u].get("cut_why") and s["id"] not in wanted)
