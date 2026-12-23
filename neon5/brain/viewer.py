"""The finished cut read by somebody who never saw the recording. The local AI gets only what is heard in the video and says where a
viewer would be lost: a jump that makes no sense, a joke without its beginning, a cut-off punchline or reaction, the same thing
said twice, a weak start or end. Every finding is repaired at most once and only when the repaired place reads better to the same AI.
Scenes chosen by hand and scenes that must stay are never touched. Dull stretches are left to the liveliness (choose.weak_spot):
the AI's word on what is boring was right in 49–53 % of pairs, a coin toss."""
import difflib

from . import llm
from .scenes import plain

NEAR = 75.0                       # s of the recording around a scene where its missing beginning can be
TAIL = 6.0                        # a reaction starts at most this long after the last sentence we hear
LOST, BETTER = 0.0, 1.5           # log-odds: "would not understand" / how much better the repair must read
MAX_CHECKS = 45                   # neighbours asked about, the best moments first (10 s each on the i3-N305): all five repairs of a 71-jump video were among them
EXPLAIN = 8.0, 2.0                # what explains a moment may take 8 s or twice the moment itself: 19 s of talk came back before three words
MAX_NOTES = 5                     # jumps without a repair that are shown
MAX_ADD, MAX_DROP = 0.08, 0.10    # share of the video's length the repairs may add or take

SENSE = ("Divák záznam neviděl a slyšel jen tohle. Je KONEC (úsek B) srozumitelný, tedy pozná z toho, o čem nebo o kom se tam mluví a co se děje?")
ENDS = "Končí úsek uprostřed věci, takže divák čeká, jak to dopadne nebo co na to ostatní řeknou, a už to neuslyší?"
SAME = "Říkají nebo řeší hráči v úseku B znovu totéž co v úseku A, takže by střihač jeden z nich vyhodil jako opakování?"
START = "Je tohle dobrý začátek herního videa: divák hned pochopí, co se hraje, nebo ho něco zaujme?"
END = "Působí tohle jako přirozený konec videa (rozloučení, výsledek, pointa nebo uzavření děje), a ne jako náhlé utnutí?"


def heard(s, by):
    return " ".join(by[i]["text"] for i in s["units"] if by[i]["selected"])


def _seconds(s, by):
    if not s["units"]:
        return s["e"] - s["s"]
    return sum(by[i]["e"] - by[i]["s"] for i in s["units"] if by[i]["selected"])


def fixed(s, hand):
    """Not ours to change."""
    return s["id"] in hand or bool(s.get("must"))


class Viewer:
    def __init__(self, scenes, units, hand, progress=lambda f, m="": None):
        self.all = sorted(scenes, key=lambda s: (s["take"], s["s"]))
        self.by, self.hand, self.progress = {u["id"]: u for u in units}, hand, progress
        self.lines = {}
        for u in sorted(units, key=lambda u: u["s"]):
            self.lines.setdefault(u["take"], []).append(u)
        self.found, self.touched = [], set()
        self.total = sum(_seconds(s, self.by) for s in self.on()) or 1.0
        self.added = self.dropped = 0.0

    def on(self):
        return [s for s in self.all if s["selected"]]

    def runs(self):
        """The chosen scenes joined where the recording goes on: what the viewer hears between two cuts."""
        out = []
        for s in self.on():
            if s["units"]:
                if out and s["take"] == out[-1][-1]["take"] and s["s"] - out[-1][-1]["e"] <= 3:
                    out[-1].append(s)
                else:
                    out.append([s])
        return out

    def text(self, ss):
        return " ".join(heard(s, self.by) for s in ss)

    def note(self, s, kind, what, fix=""):
        self.found.append({"scene": s["id"], "take": s["take"], "s": round(s["s"], 1), "kind": kind, "what": what, "fix": fix})

    # ---------------------------------------------------------------- what may be changed
    def room(self, seconds):
        return self.added + seconds <= MAX_ADD * self.total

    def add(self, s, ids, why):
        """Sentences come back into the video."""
        for i in ids:
            self.by[i]["selected"] = True
            self.added += self.by[i]["e"] - self.by[i]["s"]
        if not s["selected"]:
            s["selected"] = True
            s["why"] = why
        self.touched.add(s["id"])

    def drop(self, s, why):
        size = _seconds(s, self.by)
        leaned = any(x.get("needs") == s["id"] for x in self.on())    # another scene stands on it
        if leaned or fixed(s, self.hand) or s["id"] in self.touched or self.dropped + size > MAX_DROP * self.total or len(self.on()) < 4:
            return False
        s["selected"], s["why"] = False, why
        for i in s["units"]:
            self.by[i]["selected"] = False
        self.dropped += size
        self.touched.add(s["id"])
        return True

    def free(self, s):
        """Sentences of a scene that may come back: not private, not cut on the player's word, not thrown out by hand."""
        if s["id"] in self.hand and not self.hand[s["id"]]:
            return []
        return [i for i in s["units"] if not self.by[i]["selected"] and not self.by[i].get("cut_why") and not self.by[i].get("lapse")]

    # ---------------------------------------------------------------- the questions
    def jumps(self):
        """Is what follows a cut clear after what the viewer has just heard? If not, what was left out just before it may explain it."""
        runs = self.runs()
        pairs = list(zip(runs, runs[1:]))
        pairs = sorted(sorted(pairs, key=lambda x: -max(s.get("value") or s["score"] for s in x[1]))[:MAX_CHECKS], key=lambda x: (x[1][0]["take"], x[1][0]["s"]))
        lost = []
        for k, (a, run) in enumerate(pairs):
            self.progress(0.6 * k / len(pairs), f"Dívám se na střih jako divák: {k + 1} z {len(pairs)}")
            b, before, now = run[0], self.text(a)[-300:], self.text(run)[:500]
            ask = lambda extra="": llm.yes(f"A: {before}\n[střih]\nB: {(extra + ' ' + now).strip()}", SENSE)
            clear, back, fixed_it, i = ask(), [], False, self.all.index(b)
            if clear >= LOST:
                continue
            for x in [x for x in self.all[max(0, i - 4):i][::-1] if x["units"]][:3]:                  # one scene back, then two, then three
                ids = self.free(x)
                if x["take"] != b["take"] or b["s"] - x["e"] > NEAR or not ids:
                    break
                back.insert(0, (x, ids))
                size = sum(self.by[j]["e"] - self.by[j]["s"] for _, js in back for j in js)
                if not self.room(size) or size > max(EXPLAIN[0], EXPLAIN[1] * sum(_seconds(s, self.by) for s in run)):
                    break
                if ask(" ".join(self.by[j]["text"] for _, js in back for j in js)[-500:]) >= max(LOST, clear + BETTER):
                    for x, ids in back:
                        self.add(x, ids, "vrácená kontrolou: bez ní by divák nechápal další scénu")
                    self.note(b, "skok" if not b.get("punch") else "chybí začátek", "Divák by nevěděl, o čem je řeč.", f"Vráceno, co bylo těsně před tím ({size:.0f} s).")
                    fixed_it = True
                    break
            if not fixed_it:
                lost.append((clear, k, b))

        for _, _, b in sorted(sorted(lost, key=lambda x: x[0])[:MAX_NOTES], key=lambda x: x[1]):      # nobody reads thirty of them
            self.note(b, "skok", "Divák možná nebude vědět, o čem je řeč.")

    def tails(self):
        """A scene cut before its punchline or before what the others say to it."""
        runs = self.runs()
        for k, run in enumerate(runs):
            self.progress(0.6 + 0.25 * k / len(runs), f"Kontroluju konce scén: {k + 1} z {len(runs)}")
            s = run[-1]
            last = max((self.by[i] for x in run for i in x["units"] if self.by[i]["selected"]), key=lambda u: u["e"], default=None)
            if not last:
                continue
            line = self.lines[s["take"]]
            nxt = next((u for u in line if u["s"] >= last["e"] - 0.05 and u is not last), None)
            if not nxt or nxt["selected"] or nxt["s"] - last["e"] > TAIL:
                continue                                            # nothing was left out here, or it is another matter
            text = self.text(run)[-500:]
            cut = llm.yes(f"Úsek: {text}", ENDS)
            if cut <= 0:
                continue
            home = next((x for x in self.all if nxt["id"] in x["units"]), None)
            ids = []
            for i in (home["units"] if home else []):
                u = self.by[i]
                if u["s"] >= nxt["s"] and i in self.free(home) and len(ids) < 3 and u["e"] - last["e"] <= 14:
                    ids.append(i)
            size = sum(self.by[i]["e"] - self.by[i]["s"] for i in ids)
            if ids and self.room(size) and llm.yes(f"Úsek: {text} {' '.join(self.by[i]['text'] for i in ids)}", ENDS) <= cut - BETTER:
                self.add(home, ids, "vrácená kontrolou: dokončuje předchozí scénu")
                self.note(s, "uříznutý konec", "Scéna končila uprostřed věci.", f"Přidáno pokračování ({size:.0f} s).")

    def repeats(self):
        """Two scenes about the same thing with nearly the same words: the weaker one goes."""
        on = [s for s in self.on() if s["units"]]
        words = {s["id"]: [w for w in plain(heard(s, self.by)).split() if len(w) > 3] for s in on}
        close = []
        for i, a in enumerate(on):
            for b in on[i + 1:i + 25]:
                x, y = set(words[a["id"]]), set(words[b["id"]])
                if min(len(x), len(y)) >= 6 and len(x & y) / min(len(x), len(y)) >= 0.45:
                    close.append((len(x & y) / min(len(x), len(y)), a, b))
        for k, (_, a, b) in enumerate(sorted(close, key=lambda x: -x[0])[:12]):
            self.progress(0.85 + 0.08 * k / 12, "Hledám opakování")
            if not (a["selected"] and b["selected"]):
                continue
            x, y = heard(a, self.by)[:450], heard(b, self.by)[:450]
            if difflib.SequenceMatcher(None, plain(x), plain(y)).ratio() > 0.75 or llm.yes(f"A: {x}\n\nB: {y}", SAME) > 1.0:
                weak = min((a, b), key=lambda s: (fixed(s, self.hand), s.get("value") or s["score"]))
                done = self.drop(weak, "vyřazená kontrolou: opakuje jinou scénu")
                self.note(weak, "opakování", "Totéž zazní ve videu dvakrát.", "Slabší z obou scén vyřazena." if done else "")

    def edges(self):
        """The first and the last thing the viewer hears."""
        self.progress(0.93, "Kontroluju začátek a konec")
        for kind, ask, name in ((0, START, "slabý začátek"), (-1, END, "slabý konec")):
            on = [s for s in self.on() if s["units"]]
            if len(on) < 4:
                return
            view = lambda xs: self.text(xs[:9])[:700] if kind == 0 else self.text(xs[-9:])[-600:]
            now = llm.yes(view(on), ask)
            if now >= 0:
                continue
            s, rest = on[kind], on[1:] if kind == 0 else on[:-1]
            done = not fixed(s, self.hand) and llm.yes(view(rest), ask) >= now + BETTER and self.drop(s, f"vyřazená kontrolou: {name}")
            self.note(s, name, "Začátek diváka nechytne." if kind == 0 else "Video končí utnutím.", "Krajní scéna vyřazena, takhle to působí líp." if done else "")

    def run(self):
        self.jumps()
        self.tails()
        self.repeats()
        self.edges()
        return self.found


def state(scenes, units):
    return {s["id"]: s["selected"] for s in scenes}, {u["id"]: u.get("selected", False) for u in units}


def changes(was, scenes, units):
    """What the review changed: {scenes: {id: [selected, why]}, units: {id: selected}}."""
    return {"scenes": {s["id"]: [s["selected"], s["why"]] for s in scenes if s["selected"] != was[0][s["id"]]},
            "units": {u["id"]: u["selected"] for u in units if u.get("selected", False) != was[1][u["id"]]}}


def again(scenes, units, fix):
    for s in scenes:
        if s["id"] in fix["scenes"]:
            s["selected"], s["why"] = fix["scenes"][s["id"]]
    for u in units:
        u["selected"] = fix["units"].get(u["id"], u.get("selected", False))


def review(scenes, units, hand, progress=lambda f, m="": None):
    """The findings; the repairs are made right in the scenes and sentences ("selected"). An error leaves the choice as it was."""
    was = [(s, s["selected"], s.get("why")) for s in scenes], [(u, u.get("selected", False)) for u in units]
    try:
        return Viewer(scenes, units, hand, progress).run()
    except BaseException:
        for s, on, why in was[0]:
            s["selected"], s["why"] = on, why
        for u, on in was[1]:
            u["selected"] = on
        raise
