"""Runs the komik step (neoncut/komik.py) on an analysed project, saves it and lists the found moments."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neoncut import ai, komik   # noqa: E402
from neoncut.project import Project   # noqa: E402

p = Project.get(sys.argv[1])
t0 = time.time()
ai.start(print, kind="smart")
komik.review(p.state["stories"], p.state["units"], print)
ai.stop()
p.save()
print(f"--- {round((time.time() - t0) / 60, 1)} min")
sel = {s["id"] for s in p.state["stories"] if s["selected"]}
for u in sorted(p.state["units"], key=lambda u: u["s"]):
    if u.get("gag"):
        print(f"{'✓' if u.get('story') in sel else '·'} {int(u['s'] // 60)}:{int(u['s'] % 60):02d} {u['gag']:9} | {u['gag_proc'][:60]} | {u['text'][:70]}")
