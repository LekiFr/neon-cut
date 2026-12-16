"""The critic's 'fun' and 'needs the story before' questions on a project (saved): distributions and examples."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neoncut import ai, critic   # noqa: E402
from neoncut.project import Project   # noqa: E402

p = Project.get(sys.argv[1])
ss = p.state["stories"]
for s in ss:
    for k in ("fun", "needs", "needs_lo"):
        s.get("critic", {}).pop(k, None)
ai.start(print, kind="smart")
critic.review(ss, print)
ai.stop()
p.save()
v = sorted((s["critic"]["fun"], round(s["score"], 2), s["selected"], s["text"][:100]) for s in ss if "fun" in s.get("critic", {}))
print("NEJZÁBAVNĚJŠÍ:"); [print("  ", x) for x in v[-12:][::-1]]
print("NEJMÉNĚ:"); [print("  ", x) for x in v[:10]]
S = {s["id"]: s for s in ss}
n = [s for s in ss if s.get("critic", {}).get("needs")]
print("POTŘEBUJE PŘEDCHOZÍ:", len(n), "z", sum("needs_lo" in s.get("critic", {}) for s in ss))
for s in n[:12]:
    a = S[s["critic"]["needs"]]
    print(f"   {s['critic']['needs_lo']} | A: …{a['text'][-70:]}\n        B: {s['text'][:90]}")
