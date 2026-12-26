"""One heavy job at a time (transcript, AI and render together do not fit in 8 GB), its progress and the time left."""
import threading
import time
import traceback
from pathlib import Path

from .paths import CACHE, read_json, write_json
from .store import Project

SPEED_FILE = CACHE / "casy5.json"
# seconds per minute of footage (analysis) or of the finished video (mix, render); 'thumbs' and 'shorts' per job.
# Start values from the i3-N305 the program was made on; every finished stage moves them to this PC's own speed.
SPEED = {"speech": 28.0, "sound": 4.0, "picture": 3.0, "read": 13.0, "plot": 1.5, "memes": 8.0, "cut": 0.5, "view": 25.0, "mix": 5.0,
         "render": 66.0, "render_preview": 45.0, "thumbs": 400.0, "shorts": 600.0, "check": 4.0, "premiere": 3.0, "premiere_build": 8.0}
_gate = threading.Lock()


class Clock:
    """Time left of a job = the rest of this stage by its own pace + the later stages by this PC's usual speed."""

    def __init__(self, plan):
        self.plan = [list(x) for x in plan]
        self.speed = {**SPEED, **{k: v[1] for k, v in (read_json(SPEED_FILE) or {}).items()}}
        self.i, self.stage, self.t0, self.f0 = 0, None, time.time(), None

    def expect(self, i):
        return self.speed.get(self.plan[i][0], 0.0) * self.plan[i][1]

    def resize(self, minutes, *stages):
        for x in self.plan:
            if x[0] in stages:
                x[1] = minutes

    def update(self, stage, frac):
        now = time.time()
        if stage != self.stage:
            self.learn(now)
            self.i = next((j for j in range(self.i, len(self.plan)) if self.plan[j][0] == stage), self.i)
            self.stage, self.t0, self.f0 = stage, now, frac
        spent, here = now - self.t0, self.i < len(self.plan) and self.plan[self.i][0] == stage
        left = max(0.0, self.expect(self.i) * (1 - (self.f0 or 0)) - spent) if here else 0.0
        gone = frac - (self.f0 or 0)                   # a resumed stage starts at e.g. 60 %: only what this run did counts
        if gone > 0.03 and spent > 15:
            w = min(1.0, gone * 2)
            left = w * spent / gone * (1 - frac) + (1 - w) * left
        return round(left + sum(self.expect(j) for j in range(self.i + 1, len(self.plan))))

    def learn(self, now=None):
        """Remember how fast the stage was. One that came from the cache or was resumed says nothing about speed."""
        if self.stage is None or self.i >= len(self.plan) or self.plan[self.i][0] != self.stage or (self.f0 or 0) > 0.05:
            return
        size, took = self.plan[self.i][1], (now or time.time()) - self.t0
        if size <= 0 or took < 0.2 * self.expect(self.i):
            return
        d = read_json(SPEED_FILE) or {}
        n, v = d.get(self.stage, [0, 0.0])
        n = min(n + 1, 5)
        d[self.stage] = [n, round(v + (took / size - v) / n, 3)]
        write_json(SPEED_FILE, d, 1)


class Job:
    """What a running step sees: job.progress() also ends the job when the user pressed Stop."""

    def __init__(self, project, what):
        self.p, self.what, self.clock = project, what, Clock([])
        self._emitted = 0.0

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
        pr = {"what": self.what, "stage": stage, "frac": round(frac, 4), "msg": msg, "eta": self.clock.update(stage, frac)}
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
        p.set(status="running", error=None, progress={"what": what, "stage": "", "frac": 0, "msg": "Začínám…", "eta": None})
    job = Job(p, what)

    def go():
        from .brain import llm
        awake(True)
        end = "idle"
        try:
            fn(p, job)
            job.clock.learn()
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
