"""Runs the děj step (neoncut/dej.py) on an analysed project and prints how the program understood the recording."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neoncut import ai, dej   # noqa: E402
from neoncut.project import Project   # noqa: E402

p = Project.get(sys.argv[1])
t0 = time.time()
ai.start(print, kind="smart")
dej.analyze(p, p.state["stories"], p.state["units"], p.state["takes"], print)
ai.stop()
p.save()
print(f"--- {round((time.time() - t0) / 60, 1)} min")
for tid, r in p.state["dej"].items():
    for x in r["denik"]:
        print(f"[{x['kus']}] {dej.mmss(x['a'])} {x['co']}")
    print(r["pribeh"])
for s in sorted(p.state["stories"], key=lambda s: s["s"]):
    if s.get("dej"):
        print("KOSTRA", dej.mmss(s["s"]), s["dej"], "|", (s.get("text") or "")[:90])
