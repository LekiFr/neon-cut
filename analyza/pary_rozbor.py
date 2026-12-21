"""What the human editor did with the stream (from analyza/pary_zarovnej.py): the measurable part of "human feel".

  vyber     – how much of the stream stays, kept chunk lengths, skipped gaps, order (teaser = a chunk from later first)
  strihy    – cuts per minute of the video; is a cut placed in a pause (quiet) – against random places as the baseline
  co_zustane– which 10 s windows of the stream are kept: loudness, peaks (excitement), silence (AUC per feature)
  dozneni   – after the loudest moment of a kept chunk, how long the chunk goes on (the reaction left to breathe)
  zasahy    – where the editor laid his own sound on top (the alignment score drops inside a kept chunk)

    python analyza/pary_rozbor.py   → data/analyza/pary/rozbor.json + printed summary"""
import json
import random
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PARY = ROOT / "data" / "analyza" / "pary"
FPS = 20


def rms_track(path):
    """Loudness at 20 frames/s (8 kHz mono) of the stream's audio."""
    from neoncut.config import ffmpeg_exe
    raw = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                         capture_output=True, check=True, creationflags=0x08000000).stdout
    y = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    n = len(y) // 400
    return np.sqrt((y[:n * 400].reshape(n, 400) ** 2).mean(1) + 1e-12)


def db(x):
    return 20 * np.log10(np.maximum(x, 1e-6))


def auc(pos, neg):
    pos, neg = np.asarray(pos), np.asarray(neg)
    if not len(pos) or not len(neg):
        return None
    allv = np.concatenate([pos, neg])
    ranks = allv.argsort().argsort() + 1
    return round(float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))), 3)


def quiet_at(rdb, t, base):
    """Is the stream quiet at time t (±0.25 s around a cut): below its local median by 6 dB."""
    i = int(t * FPS)
    w = rdb[max(0, i - 5):i + 6]
    loc = rdb[max(0, i - 200):i + 200]
    return bool(len(w) and len(loc) and w.min() < np.median(loc) - 6) if base else None


def one(z, vod_rms):
    seg = sorted(z["segments"], key=lambda s: s["e_start"])
    dur_v = len(vod_rms) / FPS
    rdb = db(vod_rms)
    out = {"id": z["pair"]["video"]["id"], "title": z["pair"]["video"]["title"], "stream_min": round(dur_v / 60, 1),
           "video_min": round(z["pair"]["video"]["dur"] / 60, 1), "pokryti": z["pokryti_sestrihu"]}
    # selection
    chunks = []                                                  # merge segments contiguous in the stream (≤1 s apart)
    for s in sorted(seg, key=lambda s: s["v_start"]):
        if chunks and s["v_start"] - chunks[-1][1] <= 1.0:
            chunks[-1][1] = max(chunks[-1][1], s["v_end"])
        else:
            chunks.append([s["v_start"], s["v_end"]])
    lens = [b - a for a, b in chunks]
    gaps = [chunks[i + 1][0] - chunks[i][1] for i in range(len(chunks) - 1)]
    out["vyber"] = {"podil_streamu": round(sum(lens) / dur_v, 3), "useku": len(chunks),
                    "delka_useku_median_s": round(float(np.median(lens)), 1) if lens else None,
                    "delka_useku_p25_p75": [round(float(np.percentile(lens, q)), 1) for q in (25, 75)] if lens else None,
                    "vynechano_median_s": round(float(np.median(gaps)), 1) if gaps else None,
                    # a teaser: the video opens with a chunk from later in the stream, then jumps back
                    "teaser_na_zacatku": bool(len(seg) > 2 and seg[0]["e_start"] < 20 and
                                              seg[0]["v_start"] > min(s["v_start"] for s in seg[1:4]) + 60),
                    "chronologicky": round(float(np.mean([seg[i + 1]["v_start"] >= seg[i]["v_start"] for i in range(len(seg) - 1)])), 3) if len(seg) > 1 else None}
    # cuts: every jump in the stream between consecutive segments of the video = a cut
    cuts = [(seg[i]["v_end"], seg[i + 1]["v_start"]) for i in range(len(seg) - 1)
            if abs(seg[i + 1]["v_start"] - seg[i]["v_end"]) > 1.0]
    vid_min = max(0.1, z["pair"]["video"]["dur"] / 60)
    q_out = [quiet_at(rdb, a, True) for a, _ in cuts]            # where the editor left the stream
    q_in = [quiet_at(rdb, b, True) for _, b in cuts]             # where he came back in
    rnd = random.Random(1)
    q_rand = [quiet_at(rdb, rnd.uniform(10, dur_v - 10), True) for _ in range(400)]
    out["strihy"] = {"za_minutu": round(len(cuts) / vid_min, 2),
                     "odchod_v_pauze": round(float(np.mean(q_out)), 3) if q_out else None,
                     "prichod_v_pauze": round(float(np.mean(q_in)), 3) if q_in else None,
                     "nahodne_misto_v_pauze": round(float(np.mean(q_rand)), 3)}
    # what stays: 10 s windows of the stream
    kept = np.zeros(int(dur_v // 10) + 1, bool)
    for a, b in chunks:
        kept[int(a // 10):int(b // 10) + 1] = True
    feats = {"hlasitost": [], "spicky": [], "ticho": []}
    for k in range(len(kept)):
        w = rdb[k * 200:(k + 1) * 200]
        if len(w) < 50:
            continue
        loc = np.median(rdb[max(0, k * 200 - 6000):(k + 1) * 200 + 6000])   # ±5 min: the stream's own level
        feats["hlasitost"].append((kept[k], float(np.mean(w) - loc)))
        feats["spicky"].append((kept[k], float(np.percentile(w, 97) - loc)))
        feats["ticho"].append((kept[k], float(np.mean(w < loc - 12))))
    out["co_zustane_auc"] = {f: auc([v for k, v in xs if k], [v for k, v in xs if not k]) for f, xs in feats.items()}
    # breathing room after the loudest moment of a kept chunk
    tails = []
    for a, b in chunks:
        if b - a < 4:
            continue
        w = rdb[int(a * FPS):int(b * FPS)]
        pk = int(np.argmax(w))
        tails.append((len(w) - pk) / FPS)
    out["dozneni_po_vrcholu_s"] = {"median": round(float(np.median(tails)), 1), "p25": round(float(np.percentile(tails, 25)), 1)} if tails else None
    # the editor's own sound: windows inside the video's matched stretch with a low score (music, effects, memes)
    sc = np.array(z["skore"])
    added = int(((sc < 0.45) & (sc > -1)).sum())
    out["zasahy"] = {"oken_s_vlastnim_zvukem": added, "podil_videa": round(float((sc < 0.45).mean()), 3)}
    return out


def main():
    res = []
    for f in sorted((PARY / "zarovnani").glob("*.json")):
        z = json.loads(f.read_text(encoding="utf-8"))
        if z["pokryti_sestrihu"] < 0.6:                          # a bad alignment teaches nothing
            continue
        sid = z["pair"]["stream"]["id"]
        src = next((PARY / "audio").glob(sid + ".*"), None)
        if z["pair"]["video"]["id"] == "bwteSD1jmNQ" and not src:
            src = Path(r"C:\Users\Honza\Desktop\nahrávky\smii7y_fat_chance.mp4")
        if not src:
            continue
        res.append(one(z, rms_track(src)))
        print(f"{res[-1]['title'][:48]:48} ponecháno {res[-1]['vyber']['podil_streamu']:.0%} · střihů/min {res[-1]['strihy']['za_minutu']}", flush=True)
    (PARY / "rozbor.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if not res:
        return
    med = lambda xs: round(float(np.median([x for x in xs if x is not None])), 3) if any(x is not None for x in xs) else None
    print("\n=== Souhrn přes", len(res), "dvojic ===")
    print("ponecháno streamu:", med([r["vyber"]["podil_streamu"] for r in res]),
          "· délka úseku (medián s):", med([r["vyber"]["delka_useku_median_s"] for r in res]),
          "· vynecháno mezi úseky (s):", med([r["vyber"]["vynechano_median_s"] for r in res]))
    print("teaser na začátku:", sum(r["vyber"]["teaser_na_zacatku"] for r in res), "z", len(res),
          "· chronologicky:", med([r["vyber"]["chronologicky"] for r in res]))
    print("střihů za minutu videa:", med([r["strihy"]["za_minutu"] for r in res]),
          "· odchod v pauze:", med([r["strihy"]["odchod_v_pauze"] for r in res]),
          "· příchod v pauze:", med([r["strihy"]["prichod_v_pauze"] for r in res]),
          "· náhodné místo v pauze:", med([r["strihy"]["nahodne_misto_v_pauze"] for r in res]))
    for f in ("hlasitost", "spicky", "ticho"):
        print(f"co zůstane – AUC {f}:", med([r["co_zustane_auc"][f] for r in res]))
    print("doznění po vrcholu (medián s):", med([r["dozneni_po_vrcholu_s"]["median"] for r in res if r["dozneni_po_vrcholu_s"]]),
          "· podíl videa s vlastním zvukem střihače:", med([r["zasahy"]["podil_videa"] for r in res]))


if __name__ == "__main__":
    main()
