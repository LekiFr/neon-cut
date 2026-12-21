"""Do human editors keep the moments with laughter, screams, gasps…? Sound events (PANNs, analyza/hear.py) of each
aligned stream against what the editor kept (analyza/pary_zarovnej.py).

  per 10 s window of the stream: the strongest probability of each group of vocal reactions
  AUC kept vs dropped, and the lift: how much more often a window with the reaction is kept than an average window

    python analyza/pary_emoce.py        → data/analyza/pary/emoce.json + summary (hearing ~15–25 min per 2 h stream)"""
import ctypes
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PARY = ROOT / "data" / "analyza" / "pary"
GROUPS = {"smich": ["Laughter", "Giggle", "Snicker", "Belly laugh", "Chuckle, chortle", "Baby laughter"],
          "vykrik": ["Screaming", "Shout", "Yell", "Bellow", "Battle cry", "Whoop"],
          "lapani_dechu": ["Gasp", "Pant", "Wheeze"],
          "povzdech": ["Sigh", "Groan", "Whimper"],
          "jasot": ["Cheering", "Applause", "Crowd"],
          "rec": ["Speech", "Male speech, man speaking", "Conversation"],
          "hudba": ["Music"]}
ON = 0.3                                      # a reaction "is there" in the window above this probability


def hear(src, sid):
    out = PARY / "hear" / sid
    if not (out / "hear.npy").exists():
        subprocess.run([sys.executable, str(ROOT / "analyza" / "hear.py"), str(src), str(out)], check=True,
                       creationflags=0x00004000)   # below normal: NEON CUT's work first
    P = np.load(out / "hear.npy").astype(np.float32)
    labels = json.loads((out / "labels.json").read_text())
    return P, labels


def auc(pos, neg):
    pos, neg = np.asarray(pos), np.asarray(neg)
    if not len(pos) or not len(neg):
        return None
    r = np.concatenate([pos, neg]).argsort().argsort() + 1
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def main():
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    per, allw = [], {g: ([], []) for g in GROUPS}
    for f in sorted((PARY / "zarovnani").glob("*.json")):
        z = json.loads(f.read_text(encoding="utf-8"))
        if z["pokryti_sestrihu"] < 0.6:
            continue
        sid = z["pair"]["stream"]["id"]
        src = next((PARY / "audio").glob(sid + ".*"), None)
        if z["pair"]["video"]["id"] == "bwteSD1jmNQ" and not src:
            src = Path(r"C:\Users\Honza\Desktop\nahrávky\smii7y_fat_chance.mp4")
        if not src:
            continue
        try:
            P, labels = hear(src, sid)
        except Exception as e:
            print(z["pair"]["video"]["title"][:40], "CHYBA", e, flush=True)
            continue
        idx = {g: [labels.index(l) for l in ls if l in labels] for g, ls in GROUPS.items()}
        nwin = len(P) // 10
        kept = np.zeros(nwin, bool)
        for s in z["segments"]:
            kept[int(s["v_start"] // 10):min(nwin, int(s["v_end"] // 10) + 1)] = True
        res = {"title": z["pair"]["video"]["title"], "podil_ponechanych_oken": round(float(kept.mean()), 3)}
        for g, ix in idx.items():
            w = P[:nwin * 10, ix].max(1).reshape(nwin, 10).max(1)
            on = w > ON
            res[g] = {"auc": round(auc(w[kept], w[~kept]), 3) if kept.any() and (~kept).any() else None,
                      "oken_s_reakci": int(on.sum()),
                      "ponechano_s_reakci": round(float(kept[on].mean()), 3) if on.any() else None}
            allw[g][0].extend(w[kept]); allw[g][1].extend(w[~kept])
        per.append(res)
        print(f"{res['title'][:42]:42} smích: AUC {res['smich']['auc']} · ponecháno s ním {res['smich']['ponechano_s_reakci']} "
              f"(průměr {res['podil_ponechanych_oken']})", flush=True)
    (PARY / "emoce.json").write_text(json.dumps(per, ensure_ascii=False, indent=1), encoding="utf-8")
    if per:
        base = np.mean([r["podil_ponechanych_oken"] for r in per])
        print(f"\n=== {len(per)} streamů · průměrně ponecháno {base:.0%} oken ===")
        for g in GROUPS:
            ks = [r[g]["ponechano_s_reakci"] for r in per if r[g]["ponechano_s_reakci"] is not None]
            print(f"{g:14} AUC (všechna okna) {auc(*allw[g]):.3f} · okno s reakcí ponecháno {np.mean(ks):.0%} "
                  f"(vs průměr {base:.0%}) · oken s reakcí celkem {sum(r[g]['oken_s_reakci'] for r in per)}")


if __name__ == "__main__":
    main()
