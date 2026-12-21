"""NEON CUT against the human editor on the SAME stream: which seconds of the stream each kept, and how alike the cuts are.

    python analyza/pary_neoncut.py <project id> <edited video id>   (e.g. 20261216-143453 bwteSD1jmNQ = Fat Chance)
Precision = of what NEON CUT kept, how much the human kept too; recall = of what the human kept, how much NEON CUT has."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from neoncut.config import PROJECTS_DIR                                  # noqa: E402

FPS = 30


def merge(iv, gap=1.0):
    out = []
    for a, b in sorted(iv):
        if out and a - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def total(iv):
    return sum(b - a for a, b in iv)


def inter(x, y):
    i = j = 0
    s = 0.0
    while i < len(x) and j < len(y):
        a, b = max(x[i][0], y[j][0]), min(x[i][1], y[j][1])
        s += max(0.0, b - a)
        if x[i][1] < y[j][1]:
            i += 1
        else:
            j += 1
    return s


def compare(pid, vid, tol=0.0):
    st = json.loads((PROJECTS_DIR / pid / "project.json").read_text(encoding="utf-8"))
    tl = st["timeline"]
    clips = [c for c in tl["clips"] if c.get("take") == "t00" and c.get("kind") != "card"]
    nc = merge([(c["src_in"], c["src_out"]) for c in clips])
    z = json.loads((ROOT / "data" / "analyza" / "pary" / "zarovnani" / f"{vid}.json").read_text(encoding="utf-8"))
    hu = merge([(s["v_start"], s["v_end"]) for s in z["segments"]])
    widen = lambda iv: merge([(a - tol, b + tol) for a, b in iv])        # tolerance: near-misses of a few seconds
    ov = inter(widen(nc), hu) if tol else inter(nc, hu)
    dur = st["takes"][0]["duration"]
    stats = lambda iv, video_s, n_cuts: {"ponechano_min": round(total(iv) / 60, 1), "podil_streamu": round(total(iv) / dur, 3),
                                         "useku": len(iv), "delka_useku_median_s": round(float(np.median([b - a for a, b in iv])), 1),
                                         "strihu_za_minutu": round(n_cuts / max(0.1, video_s / 60), 2)}
    order = [c["src_in"] for c in clips]
    nc_cuts = sum(1 for i in range(len(clips) - 1) if abs(clips[i + 1]["src_in"] - clips[i]["src_out"]) > 1.0)
    hs = sorted(z["segments"], key=lambda s: s["e_start"])
    hu_cuts = sum(1 for i in range(len(hs) - 1) if abs(hs[i + 1]["v_start"] - hs[i]["v_end"]) > 1.0)
    return {"stream_min": round(dur / 60, 1),
            "neoncut": dict(stats(nc, tl["frames"] / FPS, nc_cuts), teaser=bool(order and order[0] > min(order[1:4] or [0]) + 60)),
            "clovek": dict(stats(hu, z["pair"]["video"]["dur"], hu_cuts), teaser=bool(len(hs) > 2 and hs[0]["v_start"] > min(s["v_start"] for s in hs[1:4]) + 60)),
            "shoda": {"tolerance_s": tol, "presnost": round(ov / max(1, total(nc)), 3), "uplnost": round(ov / max(1, total(hu)), 3),
                      "nahodou_by_vyslo": round(total(hu) / dur, 3)}}


if __name__ == "__main__":
    pid, vid = sys.argv[1], sys.argv[2]
    for tol in (0.0, 5.0):
        print(json.dumps(compare(pid, vid, tol), ensure_ascii=False, indent=1))
