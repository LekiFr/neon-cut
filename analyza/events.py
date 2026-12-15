"""Around every edit the scan found: what was said in the 8 s before it (Whisper) and what is heard besides the voice
(PANNs) – the sound of the meme, a music sting, a whoosh…
usage: python events.py <video.mp4> <scan dir>   → <scan dir>/events_detail.json"""
import json
import subprocess
import sys
import tempfile
import types
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, r"C:\Users\Honza\Desktop\neon cut")
from neoncut import asr, media  # noqa: E402

SR = 32000
src, d = Path(sys.argv[1]), Path(sys.argv[2])
scan = json.loads((d / "scan.json").read_text())
ev = scan.get("events") or []
if not ev:
    (d / "events_detail.json").write_text("[]")
    sys.exit()
# one file with all windows: 8 s before the edit … 2 s after it ends, 1 s of silence between
wins, parts, pos = [], [], 0.0
for e in ev:
    a, b = max(0.0, e["t"] - 8), e["t"] + e["dur"] + 2
    raw = subprocess.run([media.ffmpeg_exe(), "-v", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(src), "-ac", "2",
                          "-ar", "44100", "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32).reshape(-1, 2)
    wins.append({"e": e, "a": a, "pos": pos, "len": len(x) / 44100})
    parts += [x, np.zeros((44100, 2), np.float32)]
    pos += len(x) / 44100 + 1
allx = np.concatenate(parts)
tmp = Path(tempfile.mkdtemp())
with wave.open(str(tmp / "a.wav"), "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
    w.writeframes((np.clip(allx, -1, 1) * 32767).astype("<i2").tobytes())
# measured on a sample: Demucs first changed little (the "Aura" sting: music 0.27 without, 0.21 with) and cost
# 30 min a video, so both the listening and the transcript run on the original mix
voc = rest = tmp / "a.wav"
# what is heard besides the voice: PANNs per 0.5 s
from panns_inference import SoundEventDetection, labels  # noqa: E402
sed = SoundEventDetection(checkpoint_path=str(Path.home() / "panns_data" / "Cnn14_DecisionLevelMax.pth"), device="cpu")
y = np.frombuffer(subprocess.run([media.ffmpeg_exe(), "-v", "error", "-i", str(rest), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                                 capture_output=True).stdout, np.float32)
fw = sed.inference(y[None, :])[0]                                  # 100 frames / s
IGN = {"Speech", "Male speech, man speaking", "Female speech, woman speaking", "Narration, monologue", "Conversation",
       "Silence", "Inside, small room", "Inside, large room or hall", "Speech synthesizer"}
# what was said: Whisper on the voice stem
words = asr.transcribe(str(voc), {"language": "cs"}, types.SimpleNamespace(progress=lambda *a, **k: None,
                                                                            log=lambda *a, **k: None, stop=False))["words"]
out = []
for w in wins:
    e, p0 = w["e"], w["pos"]
    on = p0 + (e["t"] - w["a"])                                    # the edit's start inside the joined file
    seg = fw[int(on * 100): int((on + e["dur"] + 1.5) * 100)]
    heard = []
    if len(seg):
        mx = seg.max(0)
        heard = [(labels[i], round(float(mx[i]), 2)) for i in np.argsort(-mx)[:12] if labels[i] not in IGN and mx[i] > 0.08][:5]
    said = " ".join(x["w"] for x in words if p0 <= x["s"] < on + 0.3).strip()
    out.append(dict(e, said_before=said[-220:], heard=heard))
(d / "events_detail.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(out)} events: speech + sounds")
