"""'Hear' a video: AudioSet sound events (PANNs, 527 classes) per second -> hear.json in the out dir.
usage: python hear.py <video.mp4> <outdir>   (CPU; ~1-2 min per 10 min of audio)"""
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, r"C:\Users\Honza\Desktop\neon cut")
from neoncut import media  # noqa: E402
from panns_inference import SoundEventDetection, labels  # noqa: E402

SR, CHUNK = 32000, 600                     # 10-minute chunks keep the RAM small
src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
t0 = time.time()
sed = SoundEventDetection(checkpoint_path=str(Path.home() / "panns_data" / "Cnn14_DecisionLevelMax.pth"), device="cpu")
dur = float(media.probe(str(src))["duration"])
sec = []                                   # per second: probability of each class (max over the second)
for a in range(0, int(dur) + 1, CHUNK):
    raw = subprocess.run([media.ffmpeg_exe(), "-v", "error", "-ss", str(a), "-t", str(CHUNK), "-i", str(src), "-ac", "1",
                          "-ar", str(SR), "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    if len(x) < SR:
        break
    fw = sed.inference(x[None, :])[0]      # (frames at 100 Hz, 527)
    n = len(fw) // 100
    sec.append(fw[: n * 100].reshape(n, 100, -1).max(1))
P = np.concatenate(sec).astype(np.float16)
np.save(out / "hear.npy", P)
(out / "labels.json").write_text(json.dumps(labels))
print(f"{len(P)} s heard in {(time.time() - t0) / 60:.1f} min")
