"""Where in the stream did the human editor take each part of the edited video from? Audio alignment of a pair.

Features: log-mel of the voice band (300–3400 Hz) at 20 frames/s, each band and each frame normalized, so music and
sound effects the editor laid on top weigh less. Every 3 s window of the edit is searched in the whole stream (FFT
cross-correlation, normalized); windows with a clear match and the same offset become kept segments.

    python analyza/pary_zarovnej.py 30 [vinesauce_vyber.json]   → audio of the first 30 pairs (pary.json) + data/analyza/pary/zarovnani/<id>.json"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PARY = ROOT / "data" / "analyza" / "pary"
AUD, ZAR = PARY / "audio", PARY / "zarovnani"
SR, HOP, NMEL = 8000, 400, 24           # 20 frames / s
WIN, STEP = 60, 30                      # 3 s windows every 1.5 s
MIN_SCORE = 0.45                        # normalized correlation of a real match (checked on Fat Chance)
LIMIT_GB = 40.0                         # the user's approval: data/analyza/pary at most 40 GB


class BotCheck(RuntimeError):
    """YouTube asks to prove we are not a bot: we slow down, we never log in or solve it."""


PAUSE_S = 120                           # between pairs: a person-like pace (19. 12.: dozens in a row → bot check)


def folder_gb():
    return sum(f.stat().st_size for f in PARY.rglob("*") if f.is_file()) / 2 ** 30


def audio(vid):
    """Audio only (small): the best low-bitrate track of a public video."""
    AUD.mkdir(parents=True, exist_ok=True)
    have = list(AUD.glob(vid + ".*"))
    if have:
        return have[0]
    if folder_gb() > LIMIT_GB:
        raise RuntimeError(f"limit {LIMIT_GB} GB pro data/analyza/pary dosažen")
    import time
    for i, fmt in enumerate(["ba[abr<=80]/ba", "18", "worst", "ba[abr<=80]/ba"]):   # YouTube's 403 (n challenge) often
        if i == 3:                                                                  # passes with another format or later
            time.sleep(120)
        r = subprocess.run([sys.executable, "-m", "yt_dlp", "-q", "--no-playlist", "--js-runtimes", "node", "-f", fmt,
                            "-o", str(AUD / "%(id)s.%(ext)s"), f"https://www.youtube.com/watch?v={vid}"], timeout=3600,
                           capture_output=True)
        got = [f for f in AUD.glob(vid + ".*") if not f.name.endswith((".part", ".ytdl"))]
        if r.returncode == 0 and got:
            return got[0]
        if b"not a bot" in r.stderr:                  # YouTube's bot check: never get around it, wait instead
            raise BotCheck(vid)
    raise RuntimeError(f"{vid}: YouTube stahování odmítl (403) i po 4 pokusech")


def features(path):
    import librosa
    from neoncut.config import ffmpeg_exe
    raw = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True, check=True, creationflags=0x08000000).stdout
    y = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    m = librosa.feature.melspectrogram(y=y, sr=SR, n_fft=1024, hop_length=HOP, n_mels=NMEL, fmin=300, fmax=3400)
    f = np.log(m + 1e-6).T                                           # frames × bands
    f = (f - f.mean(0)) / (f.std(0) + 1e-6)                          # each band
    f = f - f.mean(1, keepdims=True)                                 # each frame: loudness out
    rms = np.sqrt(np.convolve(y ** 2, np.ones(HOP) / HOP, "valid")[::HOP][:len(f)] + 1e-12)
    return f.astype(np.float32), rms


def align(fe, fv):
    """[(edit_t, vod_t, score)] for each window of the edit."""
    n = len(fv)
    size = 1 << int(np.ceil(np.log2(n + WIN)))
    FV = np.fft.rfft(fv, size, axis=0)                               # once per stream
    # local energy of the stream under a window, for the normalization
    e = np.concatenate([np.zeros(1), np.cumsum((fv ** 2).sum(1))])
    local = np.sqrt(np.maximum(e[WIN:] - e[:-WIN], 1e-6))
    out = []
    for s in range(0, len(fe) - WIN, STEP):
        w = fe[s:s + WIN]
        wn = np.sqrt((w ** 2).sum()) + 1e-6
        W = np.fft.rfft(w[::-1], size, axis=0)
        c = np.fft.irfft(FV * W, size, axis=0).sum(1)[WIN - 1:WIN - 1 + len(local)]
        sc = c / (local * wn)
        k = int(np.argmax(sc))
        out.append((s / 20, k / 20, float(sc[k])))
    return out


def segments(matches):
    """Matched windows with the same offset (±0.5 s) one after another → kept segments of the stream."""
    seg = []
    for et, vt, sc in matches:
        if sc < MIN_SCORE:
            continue
        if seg and abs((vt - et) - seg[-1]["off"]) < 0.5 and et - seg[-1]["e_end"] <= 3.1:
            seg[-1].update(e_end=et + WIN / 20, v_end=vt + WIN / 20, n=seg[-1]["n"] + 1, score=max(seg[-1]["score"], sc))
        else:
            seg.append({"e_start": et, "e_end": et + WIN / 20, "v_start": vt, "v_end": vt + WIN / 20, "off": vt - et, "n": 1,
                        "score": sc})
    return [s for s in seg if s["n"] >= 2]                           # one lucky window is no segment


def run_pair(p, vod_path=None):
    ZAR.mkdir(parents=True, exist_ok=True)
    out = ZAR / f"{p['video']['id']}.json"
    if out.exists():
        return json.loads(out.read_text(encoding="utf-8"))
    fe, _ = features(audio(p["video"]["id"]))
    fv, rms = features(vod_path or audio(p["stream"]["id"]))
    m = align(fe, fv)
    seg = segments(m)
    covered, last = 0.0, -1.0                                        # windows overlap: count each second once
    for s in sorted(seg, key=lambda s: s["e_start"]):
        covered += max(0.0, s["e_end"] - max(s["e_start"], last))
        last = max(last, s["e_end"])
    r = {"pair": p, "segments": seg, "pokryti_sestrihu": round(covered / max(1, len(fe) / 20), 3),
         "vyuzito_streamu_s": round(sum(s["v_end"] - s["v_start"] for s in seg), 1), "skore": [round(x[2], 3) for x in m]}
    out.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    return r


if __name__ == "__main__":
    import ctypes
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)   # below normal: NEON CUT first
    pairs = json.loads((PARY / (sys.argv[2] if len(sys.argv) > 2 else "pary.json")).read_text(encoding="utf-8"))
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    import time
    bots = 0
    for p in pairs[:n]:
        if (ZAR / f"{p['video']['id']}.json").exists():
            continue
        try:
            r = run_pair(p)
            bots = 0
            time.sleep(PAUSE_S)
            print(f"{p['video']['title'][:50]:50} pokrytí {r['pokryti_sestrihu']:.0%} · segmentů {len(r['segments'])}", flush=True)
        except BotCheck:
            bots += 1
            print(f"YouTube kontrola robota ({bots}×) – čekám hodinu", flush=True)
            if bots >= 3:
                print("3× po sobě kontrola robota – končím, zbytek jindy", flush=True)
                break
            time.sleep(3600)
        except Exception as e:
            print(f"{p['video']['title'][:50]:50} CHYBA {type(e).__name__}: {e}", flush=True)
