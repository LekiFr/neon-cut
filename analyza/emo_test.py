"""Does voice emotion find the moments where human editors reacted (inserts)?

Positives: 3 s before each insert in the analysed channel videos.
Negatives: 3 s windows >= 15 s from any insert (3 per positive).
Compares loudness (what NEON CUT uses now), emotion2vec, and both.
Run: python analyza/emo_test.py [channel ...]
"""
import json, random, subprocess, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from neoncut.config import ffmpeg_exe
FULL = ROOT / "data" / "analyza" / "full"
OUT = ROOT / "data" / "analyza" / "emo_test.json"
SR, WIN = 16000, 3.0
LABELS = ["angry", "disgusted", "fearful", "happy", "neutral", "other", "sad", "surprised", "unknown"]


def audio(mp4):
    raw = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(mp4), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def windows(events, dur, rng):
    ins = sorted(e["t"] for e in events if "ne hra" in e["kind"] or "návrat" in e["kind"] or "meme" in e["kind"])
    pos, last = [], -99
    for t in ins:
        if t - last > 4 and t > WIN + 1:  # one window per reaction burst
            pos.append(t - 0.3)
        last = t
    neg, tries = [], 0
    while len(neg) < 3 * len(pos) and tries < 10000:
        tries += 1
        t = rng.uniform(WIN + 1, dur - 1)
        if all(abs(t - i) > 15 for i in ins):
            neg.append(t)
    return pos, neg


def auc(p, n):
    p, n = np.asarray(p), np.asarray(n)
    return float(((p[:, None] > n[None, :]).mean() + 0.5 * (p[:, None] == n[None, :]).mean()))


def prec_top(p, n, frac=0.1):
    s = sorted([(x, 1) for x in p] + [(x, 0) for x in n], reverse=True)
    k = max(1, int(len(s) * frac))
    return sum(l for _, l in s[:k]) / k


def main(chans):
    from funasr import AutoModel
    m = AutoModel(model="iic/emotion2vec_plus_base", hub="hf", disable_update=True, disable_pbar=True, log_level="ERROR")
    rng = random.Random(7)
    rows = []
    for ch in chans:
        for ev in sorted((FULL / ch).glob("*/events_detail.json")):
            mp4 = ev.parent.parent / (ev.parent.name + ".mp4")
            if not mp4.exists():
                continue
            x = audio(mp4)
            med = float(np.median([np.sqrt(np.mean(x[i:i + SR] ** 2)) + 1e-6 for i in range(0, len(x) - SR, SR)]))
            pos, neg = windows(json.load(open(ev, encoding="utf-8")), len(x) / SR, rng)
            for lab, ts in ((1, pos), (0, neg)):
                for t in ts:
                    w = x[int((t - WIN) * SR):int(t * SR)]
                    loud = 20 * np.log10(np.sqrt(np.mean(w ** 2)) + 1e-6) - 20 * np.log10(med)
                    sc = m.generate(w, granularity="utterance", extract_embedding=False)[0]["scores"]
                    rows.append({"ch": ch, "vid": ev.parent.name, "t": round(t, 1), "y": lab,
                                 "loud": round(float(loud), 2), "emo": [round(float(s), 4) for s in sc]})
            print(ch, ev.parent.name, len(pos), "reakcí", flush=True)
    OUT.write_text(json.dumps(rows), encoding="utf-8")
    report(rows)


def feats(r):
    e = dict(zip(LABELS, r["emo"]))
    return {"hlasitost": r["loud"],
            "emoce (ne-neutrál)": 1 - e["neutral"],
            "emoce silné": max(e["happy"], e["surprised"], e["angry"], e["fearful"]),
            "obojí": (1 - e["neutral"]) + r["loud"] / 20}


def report(rows):
    for ch in sorted({r["ch"] for r in rows}) + ["VŠE"]:
        rs = [r for r in rows if ch in ("VŠE", r["ch"])]
        print(f"\n{ch}: {sum(r['y'] for r in rs)} reakcí, {len(rs)} oken (náhoda = 25 %)")
        for name in feats(rs[0]):
            p = [feats(r)[name] for r in rs if r["y"]]
            n = [feats(r)[name] for r in rs if not r["y"]]
            print(f"  {name:20s} AUC {auc(p, n):.2f}   přesnost top10 % {prec_top(p, n):.0%}")


if __name__ == "__main__":
    assert abs(auc([2, 3], [1, 0]) - 1) < 1e-9 and prec_top([5], [1, 2, 3]) == 1.0
    if sys.argv[1:2] == ["--report"]:
        report(json.loads(OUT.read_text(encoding="utf-8")))
    else:
        main(sys.argv[1:] or ["WedryLP", "Alkanhraje"])
