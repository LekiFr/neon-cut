"""What the critic would change on a project (copy, nothing saved to the original): private talk thrown out,
plan kept, promise → payoff pairs. For checking false alarms on recordings the critic was not tuned on."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).parent))
from neoncut import ai, critic   # noqa: E402
import regrese                   # noqa: E402

p = regrese.copy(sys.argv[1])
ss = p.state["stories"]
for s in ss:
    s.pop("critic", None)
ai.start(print, kind="smart")
critic.review(ss, print)
ai.stop()
mm = lambda t: f"{int(t // 60)}:{int(t % 60):02d}"
priv = critic.private_ids(ss)
print("SOUKROMÉ (vyhodí):", len(priv))
for s in ss:
    if s["id"] in priv:
        print("  ", mm(s["s"]), s["critic"]["private"], "|", s["text"][:110])
print("PLÁN (nechá):")
for s in ss:
    if critic.plan(s):
        print("  ", mm(s["s"]), s["critic"]["plan"], "|", s["text"][:110])
print("SLIB → SPLNĚNÍ (nechá oba):")
S = {s["id"]: s for s in ss}
for s in ss:
    if s["critic"].get("payoff_of"):
        a = S[s["critic"]["payoff_of"]]
        print("  ", mm(a["s"]), "|", a["text"][-90:], "\n      →", mm(s["s"]), "|", s["text"][:90])
import shutil; shutil.rmtree(p.dir, ignore_errors=True)
