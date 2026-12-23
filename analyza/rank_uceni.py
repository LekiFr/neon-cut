"""Naučí neon5/brain/rank.json z dvojic stream + hotové video (data/analyza/pary) a křížově ho ověří: každý stream hodnotí
model, který ho neviděl. Tři dvojice, na kterých se měří celý střih, se do učení nikdy neberou.

    python analyza/rank_uceni.py                  jen změří
    python analyza/rank_uceni.py uloz             změří a uloží váhy
    python analyza/rank_uceni.py smich [uloz]     totéž se smíchem a křikem (streamy, které už prošel zvuky.py; oba tvůrci)"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
from neon5 import ff
from neon5.brain import rank

P = Path("data/analyza/pary")
MERENI = {"bwteSD1jmNQ", "GkmRKFtNddA", "_00qdY-e-iw"}


def pair(f):
    return json.loads(f.read_text(encoding="utf-8"))


def data(laugh=False):
    out, files = [], sorted((P / "zarovnani").glob("*.json"))
    blocked = {pair(f)["pair"]["stream"]["id"] for f in files if f.stem in MERENI}
    for f in files:
        d = pair(f)
        a = next(iter((P / "audio").glob(d["pair"]["stream"]["id"] + ".*")), None)
        ears = P / "zvuky" / (d["pair"]["stream"]["id"] + ".npz")
        if not a or d["pair"]["stream"]["id"] in blocked or (not ears.exists() if laugh else d["pair"]["tvurce"] == "Vinesauce"):
            continue
        X = rank.features(ff.envelope(a), np.repeat(np.load(ears)["y"][:, rank.LAUGH + rank.SHOUT], 4, 0) if laugh else None)
        m = np.zeros(len(X) * rank.W * 10)
        for s in d["segments"]:
            m[int(s["v_start"] * 10):int(s["v_end"] * 10)] = 1
        out.append((X, m.reshape(len(X), -1).mean(1)))
    return out


def fit(D, l=30.0):
    """Logistická regrese (Newton); každý stream váží stejně."""
    X, y = np.concatenate([x for x, _ in D]), np.concatenate([(y > 0.5) for _, y in D]).astype(float)
    w, b, keep = np.concatenate([np.full(len(y), 500 / len(y)) for _, y in D]), np.zeros(X.shape[1]), np.r_[np.full(X.shape[1] - 1, l), 0]
    for _ in range(12):
        q = 1 / (1 + np.exp(-X @ b))
        b += np.linalg.solve((X * (w * q * (1 - q))[:, None]).T @ X + np.diag(keep), X.T @ (w * (y - q)) - keep * b)
    return b


def auc(s, y):
    p, n = s[y > 0.5], s[y <= 0.5]
    r = np.argsort(np.argsort(np.r_[p, n]))
    return (r[:len(p)].sum() - len(p) * (len(p) - 1) / 2) / (len(p) * len(n))


if __name__ == "__main__":
    laugh = "smich" in sys.argv
    D = data(laugh)
    got = [auc(x @ fit(D[:i] + D[i + 1:]), y) for i, (x, y) in enumerate(D)]
    print(f"{len(D)} streamů, křížově ověřená přesnost pořadí {np.mean(got):.3f} (nejhorší {min(got):.3f}, náhoda 0,5)")
    if "uloz" in sys.argv:
        rank_file = Path(rank.__file__).with_name("rank.json")
        new = {"streams": len(D), "auc": round(float(np.mean(got)), 3), "weights": [round(float(x), 4) for x in fit(D)]}
        old = json.loads(rank_file.read_text(encoding="utf-8"))
        rank_file.write_text(json.dumps({**old, "laugh": new} if laugh else {**new, **{k: old[k] for k in ("laugh",) if k in old}}), encoding="utf-8")
        print("uloženo", rank_file)
