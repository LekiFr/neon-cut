"""One heavy job at a time (transcript, AI and render together do not fit in 8 GB), its progress and the time left."""
import os
import platform
import statistics
import threading
import time
import traceback
from pathlib import Path

from .paths import DATA, read_json, write_json
from .store import Project

SPEED_FILE = DATA / "casy5.json"                                    # not in the shared cache: the tests taught the program there how long ten-second videos take
# What the i3-N305 the program was made on needs, in seconds: before the first report of progress, for a recording of any length, for a minute of
# footage (analysis) or of the finished video (from 'texts' on), and what it depends on: "nets" compute, "video" decodes and encodes, "ai" is the language model.
COST = {"speech": (12, 0, 27.0, "nets"), "sound": (0, 10, 0.4, "video"), "layout": (0, 64, 0, "video"), "picture": (0, 15, 1.0, "video"), "look": (0, 63, 0, "ai"),
        "holes": (0, 1, 0.4, "video"), "films": (0, 1, 2.1, "video"), "read": (0, 10, 13.0, "ai"), "plot": (0, 120, 0.7, "ai"), "memes": (0, 120, 11.0, "ai"),
        "view": (0, 40, 15.0, "ai"), "texts": (0, 5, 12.0, "video"), "cut": (0, 12, 1.5, "video"), "mix": (0, 1, 2.2, "video"), "render": (0, 4, 48.0, "video"),
        "render_preview": (0, 3, 20.0, "video"), "check": (0, 16, 0.5, "video"), "chapters": (0, 0, 3.8, "ai"), "thumbs": (0, 110, 0, "ai"), "shorts": (0, 110, 0, "ai"),
        "premiere": (0, 1, 5.8, "video"), "premiere_build": (25, 0, 4.0, "video")}
NETS, VIDEO, CARD = 0.022, 1.12, 0.08                                # s of the two short tests on that PC; how much a graphics card shortens the AI. shortcut: CARD is a guess, measure it on a PC that has one
_gate = threading.Lock()


def test():
    """{part of the PC: how many times longer it needs than the i3-N305}: two seconds of the same kind of work, before anything is known here."""
    import numpy as np
    from . import ff
    from .brain import llm

    def best(n, f):
        took = []
        for _ in range(n):
            t = time.perf_counter()
            f()
            took.append(time.perf_counter() - t)
        return min(took)
    a = np.random.default_rng(1).random((1400, 1400), np.float32)
    nets = best(8, lambda: a @ a) / NETS
    video = best(1, lambda: ff.run(["-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30", "-t", 5, "-c:v", "libx264", "-preset", "veryfast", "-b:v", "30M", "-f", "null", "-"])) / VIDEO
    nets, video = (max(0.01, round(x, 3)) for x in (nets, video))
    return {"nets": nets, "video": video, "ai": CARD if llm.gpu() else nets}


def known():
    """{"pc", "power": what the test said, "took": {stage: its last five ratios here}}. Another processor starts anew."""
    pc, d = f"{platform.processor()} | {os.cpu_count()}", read_json(SPEED_FILE) or {}
    if d.get("pc") != pc:
        try:
            power = test()
        except (OSError, RuntimeError, ValueError):                 # a countdown is no reason to stop the work
            power = {}
        d = {"pc": pc, "power": power, "took": {}}
        write_json(SPEED_FILE, d, 1)
    return d


class Clock:
    """Time left of a job. A stage takes COST × the ratio of this PC: what the stage needed here the last times; before that what the other
    stages of its kind needed and what the short test said. The running stage corrects its ratio with every report."""

    def __init__(self, plan):
        self.plan, self.pc, self.here = [list(x) for x in plan], known() if plan else {}, {}
        self.i, self.stage, self.t0, self.f0, self.f, self.tick, self.r0, self.r = 0, None, time.time(), 0.0, 0.0, time.time(), 1.0, 1.0

    def ratio(self, stage):
        took = {k: statistics.median(v) for k, v in self.pc.get("took", {}).items()}
        if stage in took:                                           # half of what makes today slower or faster than usual (a game running beside it)
            today = [r / took[k] for k, r in self.here.items() if k in took]
            return took[stage] * (statistics.geometric_mean(today) ** 0.5 if today else 1)
        kind = COST[stage][3]
        return statistics.geometric_mean([self.pc.get("power", {}).get(kind, 1.0)] + [r for k, r in {**took, **self.here}.items() if COST[k][3] == kind])

    def cost(self, i):
        """What the stage would need on that i3: before its first report, after it."""
        head, base, per, _ = COST[self.plan[i][0]]
        return head, base + per * self.plan[i][1]

    def expect(self, i):
        stage, size = self.plan[i]
        return sum(self.cost(i)) * self.ratio(stage) if size else 0.0

    def also(self, stage, size):
        """One more stage after the one that runs now."""
        if self.plan:
            self.plan.insert(self.i + 1, [stage, size])

    def resize(self, minutes, *stages):
        for x in self.plan:
            if x[0] in stages:
                x[1] = minutes

    def update(self, stage, frac):
        """Seconds left, None when nothing is planned (a download)."""
        now = time.time()
        if stage != self.stage or frac < self.f - 0.5:              # the next stage, or the same one of the next recording
            self.learn(now)
            self.i = next((j for j in range(self.i + (stage == self.stage), len(self.plan)) if self.plan[j][0] == stage), self.i)
            self.stage, self.t0, self.f0, self.f, self.tick = stage, now, frac, frac, now
            self.r = self.r0 = self.ratio(stage) if stage in COST else 1.0
        if not self.plan:
            return None
        left = 0.0
        if self.plan[self.i][0] == stage:
            head, work = self.cost(self.i)
            if frac > self.f:                                       # work was done: how fast it really goes, against what was expected
                done, sure = head + work * (frac - self.f0), 80 if stage in self.pc["took"] else 20
                self.r = (self.r0 * sure + now - self.t0) / (sure + done)
                self.f, self.tick = frac, now
                if done > 30:
                    self.here[stage] = self.r
            left = self.r * (work * (1 - frac) + (head if self.f == self.f0 else 0))
            left = max(left - (now - self.tick), 0.1 * left)
        return left + sum(self.expect(j) for j in range(self.i + 1, len(self.plan)))

    def learn(self, now=None):
        """Remember how long the stage took. One that came from the cache or was resumed says nothing about the PC."""
        if self.stage is None or self.i >= len(self.plan) or self.plan[self.i][0] != self.stage or self.f0 > 0.05:
            return
        cost, took = sum(self.cost(self.i)), (now or time.time()) - self.t0
        if took < max(2, 0.1 * self.expect(self.i)):
            return
        self.here[self.stage] = took / cost
        last = self.pc["took"].setdefault(self.stage, [])
        last[:] = [*last[-4:], max(0.01, round(took / cost, 3))]
        write_json(SPEED_FILE, self.pc, 1)


class Job:
    """What a running step sees: job.progress() also ends the job when the user pressed Stop."""

    def __init__(self, project, what):
        self.p, self.what, self.clock = project, what, Clock([])
        self._emitted, self.began, self.guess = 0.0, time.time(), None

    def plan(self, stages):
        self.clock = Clock(stages)

    def progress(self, stage, frac, msg=""):
        if self.p.stop:
            raise InterruptedError
        frac = min(1.0, max(0.0, float(frac)))
        now = time.time()
        if now - self._emitted < 0.25 and stage == self.clock.stage and frac < 1:
            return                                     # the page needs 4 updates a second at most
        self._emitted = now
        left = self.clock.update(stage, frac)
        if now - self.began < 5 or self.guess is None:              # steps ready from the last time are passed in the first seconds
            self.guess = left and left + now - self.began
        pr = {"what": self.what, "stage": stage, "frac": round(frac, 4), "msg": msg, "until": left and round(now + left)}      # when it ends: the page counts down by itself
        self.p.state["progress"] = pr
        self.p.emit("progress", **pr)
        if now - self.p._saved > 30:
            self.p.save()

    def part(self, stage, a, b):
        """progress(frac, msg) of a sub-step that fills the stage from a to b."""
        return lambda f, msg="": self.progress(stage, a + (b - a) * f, msg)


def running():
    return next((p for p in Project.opened() if p.state.get("status") == "running"), None)


def awake(on):
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
    except (AttributeError, OSError):
        pass


def explain(e):
    """The error in words the user can act on."""
    if isinstance(e, MemoryError) or "bad allocation" in str(e):
        return "Došla paměť. Zavři prohlížeč, hry a další velké programy a spusť to znovu – naváže se tam, kde to skončilo."
    if isinstance(e, OSError) and getattr(e, "winerror", None) in (112, 39):
        return "Na disku došlo místo. Uvolni ho a spusť to znovu – naváže se tam, kde to skončilo."
    if isinstance(e, PermissionError):
        return f"K „{Path(str(e.filename2 or e.filename or '')).name}“ se nedostanu: má to otevřené jiný program (třeba přehrávač videa), nebo do té složky nesmím zapisovat. Zavři ho a spusť to znovu."
    if isinstance(e, FileNotFoundError):
        return f"Soubor chybí: {e.filename or e}"
    return str(e) or type(e).__name__


def run(p, what, fn):
    """Start fn(p, job) in the background. Refused while anything else runs."""
    with _gate:
        busy = running()
        if busy:
            raise ValueError("Na projektu už něco běží." if busy is p else
                             f"Právě běží projekt „{busy.state['name']}“ – počkej, až doběhne.")
        p.stop = False
        p.set(status="running", error=None, progress={"what": what, "stage": "", "frac": 0, "msg": "Začínám…", "until": None})
    job = Job(p, what)

    def go():
        from .brain import llm
        awake(True)
        end = "idle"
        try:
            fn(p, job)
            job.clock.learn()
            if (job.guess or 0) > 60:                                # how good the countdown is on this PC
                p.log(f"Trvalo to {(time.time() - job.began) / 60:.0f} min, odpočet na začátku ukazoval {job.guess / 60:.0f} min.")
        except InterruptedError:
            end = "stopped"
            p.warn("Zastaveno. Hotové kroky zůstaly uložené, příště se naváže.")
        except Exception as e:
            end = "error"
            (p.dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            p.state["error"] = explain(e)
            p.log("Chyba: " + explain(e), "error")
        finally:
            awake(False)
            try:
                llm.stop()                             # never leave the AI server holding gigabytes of memory
            finally:
                p.set(status=end)
                p.save()
                p.emit("done", status=end)

    p.thread = threading.Thread(target=go, daemon=True, name=f"job-{p.id}")
    p.thread.start()
    return p.thread
