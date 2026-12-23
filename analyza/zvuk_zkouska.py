"""Pomohou zvukové rysy (barva, výška hlasu, tempo řeči) výběru? Křížově ověřená přesnost živosti bez nich a s nimi, stejné streamy,
stejné rozdělení. Jen měří, nic neukládá.    python analyza/zvuk_zkouska.py"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import rank_uceni as R  # noqa: E402
from neon5 import ff  # noqa: E402
from neon5.brain import rank  # noqa: E402


def data():
    out, files = [], sorted((R.P / "zarovnani").glob("*.json"))
    blocked = {R.pair(f)["pair"]["stream"]["id"] for f in files if f.stem in R.MERENI}
    for f in files:
        d = R.pair(f)
        i = d["pair"]["stream"]["id"]
        a, z = next(iter((R.P / "audio").glob(i + ".*")), None), R.P / "rysy" / f"{i}.npy"
        if not a or not z.exists() or i in blocked:
            continue
        X, Z = rank.features(ff.envelope(a)), np.load(z)
        n = min(len(X), len(Z))
        m = np.zeros(len(X) * rank.W * 10)
        for s in d["segments"]:
            m[int(s["v_start"] * 10):int(s["v_end"] * 10)] = 1
        Z = np.nan_to_num(Z[:n])
        V = np.array([rank._order(v) for c in Z.T for v in (c, rank._smooth(c, 3))]).T - 0.5
        out.append((X[:n], V, m.reshape(len(X), -1).mean(1)[:n]))
    return out


D = data()


def folds(make, l, k=10):
    """k skupin streamů: model hodnocený stream nikdy neviděl."""
    S, got = [(make(x, v), y) for x, v, y in D], [0.0] * len(D)
    for j in range(k):
        b = R.fit([s for i, s in enumerate(S) if i % k != j], l)
        for i in range(j, len(S), k):
            got[i] = R.auc(S[i][0] @ b, S[i][1])
    return np.array(got)


both = lambda x, v: np.c_[x[:, :-1], v, x[:, -1]]
if __name__ == "__main__":
    base = folds(lambda x, v: x, 30.0)
    print(f"{len(D)} streamů · dnešní rysy {base.mean():.3f} (nejhorší {base.min():.3f})")
    for l in (30.0, 300.0, 3000.0):
        g = folds(both, l)
        d = g - base
        print(f"+ zvukové rysy, regularizace {l:.0f}: {g.mean():.3f} (nejhorší {g.min():.3f}), rozdíl {d.mean():+.4f} ± {d.std() / len(d) ** .5:.4f}, lepší u {int((d > 0).sum())} z {len(d)}", flush=True)
