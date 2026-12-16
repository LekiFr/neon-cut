"""Before / after test: a COPY of a project cut with given options (preview render), then scanned like the channels.
python analyza/test_style.py <source project id> <test id> "<name>" '<options json>'"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from neoncut import pipeline  # noqa: E402
from neoncut import ai  # noqa: E402

# the channel analysis runs its own AI server on the same port: the test must not start (and so kill) another one
ai.start = lambda *a, **k: False
ai.mmproj = lambda: None
ai.available = lambda: False
from neoncut.config import PROJECTS_DIR  # noqa: E402
from neoncut.project import Project  # noqa: E402

src, tid, name, opts = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
d = PROJECTS_DIR / tid
d.mkdir(parents=True, exist_ok=True)
st = json.loads((PROJECTS_DIR / src / "project.json").read_text(encoding="utf-8"))
for k in ("output", "preview", "rendered", "qc", "thumbs", "shorts", "ref_profile", "timeline", "timeline_auto", "dialog", "approvals"):
    st.pop(k, None) if "--rescan" not in sys.argv else None
st.update(id=tid, name=name, status="idle", manual=0, log=[])
st["options"].update(opts)
if "--rescan" not in sys.argv:
    (d / "project.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
p = Project.get(tid)
if "--rescan" not in sys.argv:
    pipeline.reselect(p)                     # the automatic selection as a new analysis would make it (voice commands too)
t0 = time.time()
if not (d / "preview.mp4").exists() or "--rescan" not in sys.argv:
    pipeline.edit(p, preview=True)
print(f"cut + preview render: {(time.time() - t0) / 60:.1f} min", flush=True)
scan = ROOT / "data" / "analyza" / "test" / tid
r = subprocess.run([sys.executable, str(ROOT / "analyza" / "scan.py"), str(d / "preview.mp4"), str(scan)], capture_output=True,
                   env=dict(__import__("os").environ, NO_AI="1"))
print(r.stdout.decode("utf-8", "replace").strip()[-600:])
tl = p.state["timeline"]
FPS = 30
shots = [c["frames"] / FPS for c in tl["clips"]]
kinds = {}
for e in tl["sfx"]:
    kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
covered = {round(o["t0"], 1) for o in tl["overlays"]}
joke = [e for e in tl["sfx"] if str(e["kind"]).startswith("ev:")]       # a joke sound with no picture = unmotivated
res = {"minutes": round(tl["frames"] / FPS / 60, 2), "timeline_cuts_per_min": round(len(tl["clips"]) / (tl["frames"] / FPS / 60), 2),
       "timeline_shot_median": sorted(shots)[len(shots) // 2], "cam_full_shots": sum(1 for c in tl["clips"] if c.get("shot") == "cam"),
       "overlays": len(tl["overlays"]), "sfx_kinds": kinds, "unmotivated_sfx": len(joke), "dialog": p.state.get("dialog"),
       "memes": [(round(o["t0"], 1), o["kind"], o.get("title")) for o in tl["overlays"]]}
(scan / "test.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in res.items() if k != "memes"}, ensure_ascii=False))
