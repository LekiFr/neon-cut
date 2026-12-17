"""Countdown: how long a job will still take, shown from its very start.

Expected time of a stage = how fast this PC did it last times (data/cache/casy.json, a running mean; seeded with the
times measured on 14. 12. 2026) × its size (minutes of footage or of the video being made). While a stage runs, its
own progress takes over the estimate. A stage that ends far faster than expected was cached and teaches nothing.
"""
import json
import threading
import time

from .config import CACHE_DIR

FILE = CACHE_DIR / "casy.json"
_lock = threading.Lock()
# seconds per minute of footage / of the video being made / per job – measured 14. 12. 2026 (i3-N305, 8 GB)
# render: final via Quick Sync / x264 CBR (the exact-bitrate final is slower), preview, DaVinci's clean video
SEED = {"asr": 28.0, "sound": 4.0, "ai": 72.0, "screen": 18.0, "dej": 20.0, "kritik": 12.0, "edit": 0.5, "mix": 7.2, "render": 46.0, "render_cbr": 66.0,
        "render_preview": 60.0, "render_davinci": 46.0, "thumbs": 540.0, "shorts": 600.0}
CACHED = {"asr", "sound"}  # stages that may come from the cache in seconds
KEEP = 5                 # the mean follows the last ~5 jobs


def _load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class Eta:
    def __init__(self, plan, render_key="render"):
        """plan: [(stage, size), …] in the order the job runs them; render_key: which render it is (final / preview /
        DaVinci's clean video – each has its own speed)."""
        self.plan, self.render_key = [list(x) for x in plan], render_key
        self.rates = {k: v[1] if isinstance(v, list) else v for k, v in {**SEED, **_load()}.items()}
        self.i, self.cur, self.t_stage = 0, None, time.time()

    def key(self, stage):
        return self.render_key if stage == "render" else stage

    def expect(self, i):
        stage, size = self.plan[i]
        return self.rates.get(self.key(stage), 0.0) * size

    def resize(self, stages, size):
        """The real size became known (the cut is made: now the video's length is exact)."""
        for x in self.plan:
            if x[0] in stages:
                x[1] = size

    def update(self, stage, frac):
        """Seconds left, or None when the job has no estimate."""
        now = time.time()
        if stage != self.cur:
            self._done(now)
            rest = [x[0] for x in self.plan[self.i:]]
            if stage in rest:
                self.i += rest.index(stage)
            self.cur, self.t_stage = stage, now
        in_plan = self.i < len(self.plan) and self.plan[self.i][0] == stage
        elapsed = now - self.t_stage
        exp = self.expect(self.i) if in_plan else 0.0
        left = max(0.0, exp - elapsed)
        if frac > 0.03 and elapsed > 15:             # the stage's own pace, the more of it is done the more it counts
            w = min(1.0, frac * 2)
            left = w * elapsed / frac * (1 - frac) + (1 - w) * left
        later = sum(self.expect(j) for j in range(self.i + 1, len(self.plan)))
        return round(left + later)

    def finish(self, ok):
        if ok:
            self._done(time.time())

    def _done(self, now):
        """The stage that just ended: remember how fast it was."""
        if self.cur is None or self.i >= len(self.plan) or self.plan[self.i][0] != self.cur:
            return
        size, dur, k = self.plan[self.i][1], now - self.t_stage, self.key(self.cur)
        if size <= 0 or k in CACHED and dur < 0.25 * self.expect(self.i):   # from the cache – not its real speed
            return
        with _lock:
            d = _load()
            n, rate = d.get(k, [0, self.rates.get(k, dur / size)])
            n = min(n + 1, KEEP)
            d[k] = [n, round(rate + (dur / size - rate) / n, 3)]
            FILE.parent.mkdir(parents=True, exist_ok=True)
            FILE.write_text(json.dumps(d, indent=1), encoding="utf-8")
        self.rates[k] = d[k][1]


if __name__ == "__main__":       # self-check on a temporary file, with a fake clock
    import tempfile
    from pathlib import Path
    FILE = Path(tempfile.mkdtemp()) / "c.json"
    clock = [1000.0]
    time.time = lambda: clock[0]
    e = Eta([("asr", 100), ("sound", 100), ("ai", 100)])
    assert e.update("asr", 0) == 100 * (28 + 4 + 72)            # right at the start: the whole job
    clock[0] += 1400                                             # half of the transcript in half the expected time
    assert e.update("asr", 0.5) == 1400 + 100 * (4 + 72)         # its own pace counts fully at 50 %
    clock[0] += 1400
    e.update("sound", 0)                                         # asr took 2800 s for 100 min → 28 s/min, kept
    clock[0] += 5
    e.update("ai", 0)                                            # sound took 5 s of 400 expected: cached, not learned
    assert _load() == {"asr": [1, 28.0]}, _load()
    clock[0] += 14400                                            # the AI took twice as long as expected
    e.finish(True)
    assert _load()["ai"] == [1, 144.0]
    assert Eta([("ai", 10)]).update("ai", 0) == 1440             # the next job expects the new speed
    t = Eta([("thumbs", 1)]); t.update("thumbs", 0); clock[0] += 120; t.finish(True)
    assert _load()["thumbs"] == [1, 120.0]                       # faster than expected, but real: learned
    p = Eta([("edit", 30), ("mix", 30), ("render", 30)], "render_preview")
    p.resize({"mix", "render"}, 40)
    assert p.update("edit", 0) == round(30 * 0.5 + 40 * (7.2 + 60))
    print("eta ok")
