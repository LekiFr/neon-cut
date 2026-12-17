"""ffmpeg helpers: run, probe, audio decode, loudness envelope, encoder choice."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from .config import CACHE_DIR, ffmpeg_exe

NO_WINDOW = 0x08000000 if hasattr(subprocess, "STARTUPINFO") else 0


def run(args, check=True, input_bytes=None):
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostdin"] + [str(a) for a in args]
    p = subprocess.run(cmd, input=input_bytes, capture_output=True, creationflags=NO_WINDOW)
    if check and p.returncode != 0:
        raise RuntimeError("ffmpeg: " + p.stderr.decode("utf-8", "replace")[-1500:])
    return p


def popen(args):
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostdin", "-v", "error"] + [str(a) for a in args]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW)


def file_key(path):
    # same key as NEON CUT 1 → its cached transcripts / envelopes are reused
    st = Path(path).stat()
    return hashlib.sha1(f"{Path(path).resolve()}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16]


def cache_path(path, suffix):
    return CACHE_DIR / f"{file_key(path)}_{suffix}"


_DUR = re.compile(r"Duration: (\d+):(\d+):(\d+\.\d+)")
_VID = re.compile(r"Video: (\w+).*?, (\d{2,5})x(\d{2,5})")
_FPS = re.compile(r"(\d+(?:\.\d+)?) fps")


def probe(path):
    cp = cache_path(path, "probe.json")
    if cp.exists():
        return json.loads(cp.read_text())
    txt = run(["-i", path], check=False).stderr.decode("utf-8", "replace")
    info = {"path": str(path), "duration": 0.0, "video": None, "audio_streams": 0}
    m = _DUR.search(txt)
    if m:
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    for line in txt.splitlines():
        if ": Video:" in line and info["video"] is None and "attached pic" not in line:
            vm, fm = _VID.search(line), _FPS.search(line)
            if vm:
                info["video"] = {"codec": vm[1], "w": int(vm[2]), "h": int(vm[3]), "fps": float(fm[1]) if fm else 30.0}
        if ": Audio:" in line:
            info["audio_streams"] += 1
    if info["duration"] > 0:
        cp.write_text(json.dumps(info))
    return info


def read_audio(path, sr=16000, start=None, dur=None, ch=1, af=None, stream=0):
    args = (["-ss", f"{max(0.0, start):.3f}"] if start is not None else []) + \
           (["-t", f"{max(0.01, dur):.3f}"] if dur is not None else [])
    args += ["-i", path, "-map", f"0:a:{stream}?", "-vn"] + (["-af", af] if af else []) + \
            ["-ac", str(ch), "-ar", str(sr), "-f", "f32le", "-"]
    a = np.frombuffer(run(args, check=False).stdout, dtype=np.float32)
    return a.reshape(-1, ch).copy() if ch > 1 else a.copy()


def envelope(path):
    """RMS loudness in dBFS at 100 Hz (cached, chunked so a 2 h file fits in RAM)."""
    cp = cache_path(path, "env0.npy")
    if cp.exists():
        return np.load(cp)
    info = probe(path)
    if not info["audio_streams"]:
        return np.full(int(info["duration"] * 100) + 1, -90.0, np.float32)
    out, t = [], 0.0
    while t < info["duration"] - 0.01:
        a = read_audio(path, start=t, dur=300)
        n = len(a) // 160
        if not n:
            break
        fr = a[: n * 160].reshape(n, 160)
        out.append(20 * np.log10(np.sqrt((fr * fr).mean(1) + 1e-12)))
        t += 300
    e = np.concatenate(out).astype(np.float32) if out else np.full(1, -90.0, np.float32)
    np.save(cp, e)
    return e


def thumbnail(path, t, out, width=320):
    if not Path(out).exists():
        run(["-ss", f"{max(0, t):.2f}", "-i", path, "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "5",
             "-y", out], check=False)
    return out


_enc = {}


def encoder(pref="auto"):
    """'qsv' if Intel Quick Sync really encodes on this machine, else 'x264'."""
    if pref == "x264":
        return "x264"
    if "qsv" not in _enc:
        p = run(["-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30", "-t", "0.5", "-c:v", "h264_qsv",
                 "-f", "null", "-"], check=False)
        _enc["qsv"] = p.returncode == 0
    return "qsv" if _enc["qsv"] else "x264"


def video_args(enc, final=True, bitrate="auto"):
    """bitrate: "auto" = constant quality; "30000" = Quick Sync aiming at 30 Mbit/s (it saves on calm scenes:
    measured 24–25 Mbit/s); "30000cbr" = exactly 30 Mbit/s, constant (x264 with filler, measured 30.1 Mbit/s).
    x264 "veryfast": at 30 Mbit/s the bits are plenty – measured vs "medium": PSNR 48.9 vs 50.2 dB (both above the
    ~45 dB where it looks like the original), encoding 2.3× faster; the user compared it side by side and chose it."""
    tags = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
    if final and str(bitrate).endswith("cbr"):
        k = int(str(bitrate)[:-3])
        return ["-c:v", "libx264", "-preset", "veryfast", "-b:v", f"{k}k", "-minrate", f"{k}k", "-maxrate", f"{k}k",
                "-bufsize", f"{k}k", "-x264-params", "nal-hrd=cbr", "-profile:v", "high", "-bf", "2", "-g", "60",
                "-pix_fmt", "yuv420p"] + tags
    if final and str(bitrate).isdigit():
        k = int(bitrate)
        rate = ["-b:v", f"{k}k", "-maxrate", f"{k}k", "-bufsize", f"{2 * k}k"]
        if enc == "qsv":
            return ["-c:v", "h264_qsv", "-preset", "slower"] + rate + ["-profile:v", "high", "-bf", "2", "-g", "60",
                                                                       "-pix_fmt", "nv12"] + tags
        return ["-c:v", "libx264", "-preset", "medium"] + rate + ["-profile:v", "high", "-bf", "2", "-g", "60",
                                                                 "-pix_fmt", "yuv420p"] + tags
    if enc == "qsv":
        q = 17 if final else 23                        # 20 visibly smeared grass / foliage; HD preview: 23 (17. 12.)
        return ["-c:v", "h264_qsv", "-preset", "slower" if final else "veryfast", "-global_quality", str(q),
                "-profile:v", "high", "-bf", "2", "-g", "60", "-pix_fmt", "nv12"] + tags
    return ["-c:v", "libx264", "-preset", "medium" if final else "veryfast", "-crf", "17" if final else "23",
            "-profile:v", "high", "-bf", "2", "-g", "60", "-pix_fmt", "yuv420p"] + tags
