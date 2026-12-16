"""The critic's 'dull' question (game logistics nobody outside the game follows) on a project: highest and lowest."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neoncut import ai, critic   # noqa: E402
from neoncut.project import Project   # noqa: E402

p = Project.get(sys.argv[1])
ss = p.state["stories"]
for s in ss:
    s.get("critic", {}).pop("dull", None)
ai.start(print, kind="smart")
critic.review(ss, print)
ai.stop()
p.save()
v = sorted((s["critic"]["dull"], s["score"], s["selected"], s["text"][:110]) for s in ss if "dull" in s.get("critic", {}))
print("NEJVÍC NUDNÉ:"); [print("  ", x) for x in v[-14:][::-1]]
print("NEJMÉNĚ NUDNÉ:"); [print("  ", x) for x in v[:8]]
for t in (0.5, 1.0, 1.5, 2.0):
    print(f"nad {t}: {sum(x[0] >= t for x in v)} z {len(v)} (vybraných {sum(x[0] >= t and x[2] for x in v)})")
