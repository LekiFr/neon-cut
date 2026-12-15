"""Scan a WHOLE video: every cut, every insert (the editor jumps away from the game – meme, time card, full camera – and
comes back), silence, and contact sheets of the whole video (1 frame / 3 s, 3 min per sheet) for a human-style review.
usage: python scan.py <video.mp4> <outdir>"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"C:\Users\Honza\Desktop\neon cut")
from neoncut import ai, media  # noqa: E402

FF = media.ffmpeg_exe()
src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
dur = float(media.probe(str(src))["duration"])


def ff(*a):
    return subprocess.run([FF, "-v", "info", "-hide_banner", *a], capture_output=True).stderr.decode("utf-8", "replace")


# 1. cuts over the whole video
txt = ff("-i", str(src), "-vf", "scale=320:-2,scdet=t=8", "-an", "-f", "null", "-")
cuts = sorted(float(x) for x in re.findall(r"lavfi\.scd\.time: ([\d.]+)", txt))
# 2. tiny frames at 4 fps for the insert test (64x36 gray: 40 min = 9600 frames, ~22 MB)
FPS, w, h = 4, 64, 36
raw = subprocess.run([FF, "-v", "error", "-i", str(src), "-vf", f"fps={FPS},scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                     capture_output=True).stdout
fr = np.frombuffer(raw, np.uint8).reshape(-1, h, w).astype(np.float32)
at = lambda t: fr[min(len(fr) - 1, max(0, int(round(t * FPS))))]
mad = lambda a, b: float(np.abs(a - b).mean())
# an insert: two cuts close together, and the frame after the second looks like the frame before the first (back
# to the same game shot), while the middle looks different
inserts = []
for c1, c2 in zip(cuts, cuts[1:]):
    if not 0.4 <= c2 - c1 <= 8:
        continue
    a, b, m = at(c1 - 0.3), at(c2 + 0.3), at((c1 + c2) / 2)
    if mad(a, m) > 18 and mad(a, b) < 0.5 * mad(a, m):
        inserts.append({"t": round(c1, 2), "dur": round(c2 - c1, 2)})
for x in inserts:
    x["kind"] = "návrat"
# 2b. the webcam window replaced for a moment (a meme picture / video put where the camera is) – channels with a
# camera in a corner: its region compared with how it looks most of the time
from neoncut import layout  # noqa: E402
lay = layout.detect(str(src), lambda *a, **k: None, False)
overlays = []
if lay.get("type") == "corner" and lay.get("cam"):
    x0, y0, x1, y1 = lay["cam"]
    reg = fr[:, int(y0 * h):max(int(y0 * h) + 2, int(y1 * h)), int(x0 * w):max(int(x0 * w) + 2, int(x1 * w))]
    med = np.median(reg[:: max(1, len(reg) // 400)], axis=0)
    dist = np.abs(reg - med).mean(axis=(1, 2))
    base = float(np.percentile(dist, 90))
    away = dist > max(25.0, 2 * base)
    t = 0
    while t < len(away):
        if away[t]:
            n = 0
            while t + n < len(away) and away[t + n]:
                n += 1
            if 2 <= n <= 6 * FPS:                       # 0.5–6 s: a meme, not a scene where the camera was off
                overlays.append({"t": round(t / FPS, 2), "dur": round(n / FPS, 2), "kind": "mem místo kamery"})
            t += n
        else:
            t += 1
# 2c. every short shot (under 5 s) that is not the game: meme video, cartoon card, full camera… (the vision model)
edges = [0.0] + cuts + [dur]
shorts = [(a, b) for a, b in zip(edges, edges[1:]) if 0.4 <= b - a <= 5 and not any(abs(a - x["t"]) < 0.5 for x in inserts)]
cards = []
import os  # noqa: E402
# NO_AI=1: a second scan must never start the AI server the channel analysis is using (same port, it would kill it)
if shorts and not os.environ.get("NO_AI") and ai.mmproj() and ai.start(lambda *a, **k: None):
    tmp = out / "_f.jpg"
    for a, b in shorts:
        subprocess.run([FF, "-v", "error", "-y", "-ss", f"{(a + b) / 2:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=384:-2", str(tmp)])
        lo = None
        for attempt in range(3):                       # the AI server can restart under us: wait, retry, never crash
            try:
                lo = ai.see_en(tmp, "Is this a screenshot of video game gameplay?")   # measured: "is it a meme" fails
                break
            except Exception:
                import time  # noqa: E402
                time.sleep(10)
                ai.start(lambda *a, **k: None)
        if lo is not None and ai.sig(lo, 1) < 0.5:
            cards.append({"t": round(a, 2), "dur": round(b - a, 2), "kind": "vložený záběr (ne hra)"})
    tmp.unlink(missing_ok=True)
    ai.stop()
events = sorted(inserts + overlays + cards, key=lambda x: x["t"])
# 3. silence
txt = ff("-i", str(src), "-af", "silencedetect=n=-38dB:d=0.35", "-vn", "-f", "null", "-")
silent = sum(float(x) for x in re.findall(r"silence_duration: ([\d.]+)", txt))
# 4. contact sheets of the whole video: 1 frame / 3 s, 60 frames (3 min) per sheet
subprocess.run([FF, "-v", "error", "-y", "-i", str(src), "-vf", "fps=1/3,scale=256:-2,tile=10x6", str(out / "sheet_%03d.jpg")])
# 5. every insert: before | middle | after (8 inserts per sheet)
rows = []
for k, ins in enumerate(events):
    t0, t1 = ins["t"], ins["t"] + ins["dur"]
    for j, t in enumerate((t0 - 0.4, (t0 + t1) / 2, t1 + 0.4)):
        p = out / f"ev_{k:03d}_{j}.jpg"
        subprocess.run([FF, "-v", "error", "-y", "-ss", f"{max(0, t):.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=320:-2", str(p)])
        rows.append(p)
for s in range(0, len(rows), 24):
    lst = out / "ev_list.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in rows[s:s + 24]))
    subprocess.run([FF, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", "tile=3x8", "-frames:v", "1",
                    str(out / f"events_{s // 24:02d}.jpg")])
for p in rows:
    p.unlink(missing_ok=True)
shots = np.diff([0] + cuts + [dur])
res = {"video": src.stem, "minutes": round(dur / 60, 1), "cuts": len(cuts), "cuts_per_min": round(len(cuts) / (dur / 60), 2),
       "shot_median_s": round(float(np.median(shots)), 2), "shots_over_20s": int((shots > 20).sum()),
       "events": events, "events_per_min": round(len(events) / (dur / 60), 2), "returns": len(inserts), "overlays": len(overlays),
       "cards": len(cards), "short_shots_checked": len(shorts), "silence_share": round(silent / dur, 3)}
(out / "scan.json").write_text(json.dumps(res, indent=1))
print(json.dumps({k: v for k, v in res.items() if k != "events"}))
