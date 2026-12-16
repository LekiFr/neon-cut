"""Calibrates the critic (neoncut/critic.py) on the Fortnite recording of 16. 12., where the user found the mistakes:
private talk (maturák / after: s058–s060), the promised skin rate (s009 → s012, s013), the plan in the intro (s006).
Prints each question's log-odds for those stories and how often it says yes on all the others (false alarms)."""
import json, sys
sys.path.insert(0, r"C:\Users\Honza\Desktop\neon cut")
from neoncut import ai, critic
from neoncut.project import Project

pid = next((a for a in sys.argv[1:] if not a.startswith("-")), "20261216-015852")
kind = "smart" if "--smart" in sys.argv else "main"
p = Project.get(pid)
ss = p.state["stories"]
for s in ss:
    s.pop("critic", None)
ai.start(print, kind=kind)
critic.review(ss, print)
ai.stop()
p.save()
want = {"private": {"t00_s058", "t00_s059", "t00_s060"}, "promise": {"t00_s009", "t00_s012"}, "plan": {"t00_s006"}}
for k, ids in want.items():
    print(f"== {k}")
    for s in ss:
        if s["id"] in ids:
            print("  CÍL", s["id"], s["critic"].get(k), "|", s["text"][:70])
    vals = sorted(((s["critic"][k], s["id"], s["text"][:60]) for s in ss if k in s["critic"] and s["id"] not in ids), reverse=True)
    print(f"  ostatní: {len(vals)}, nad prahem {sum(v[0] >= 1.5 for v in vals)}; nejvyšší:")
    for v in vals[:6]:
        print("   ", v)
print("== payoff", [(s["id"], s["critic"].get("payoff_of")) for s in ss if s["critic"].get("payoff_of")])
