"""The pace of reference videos, never their content: how often they cut, zoom, use memes and captions, how much silence they leave.
Eight low-resolution minutes of each are downloaded, measured and thrown away; only the numbers stay."""
import re
import subprocess
import sys

import numpy as np

from .. import ff
from ..paths import BIN, CACHE, NO_WINDOW, read_json, write_json
from . import llm

DIR, W, H = CACHE / "refs", 256, 144
FROM, TO = 60, 540
_WIN = np.outer(np.hanning(H // 2), np.hanning(W // 2))
_updated = False


def _yt(args, timeout=900):
    """yt-dlp; when YouTube changed something, its newest version once."""
    global _updated
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--no-warnings", "--ffmpeg-location", str(BIN), *args], capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=timeout, creationflags=NO_WINDOW)
    if r.returncode == 0:
        return r.stdout.decode("utf-8", "replace")
    if not _updated:
        _updated = True
        subprocess.run([sys.executable, "-m", "pip", "install", "-U", "-q", "yt-dlp"], capture_output=True, stdin=subprocess.DEVNULL, timeout=300, creationflags=NO_WINDOW)
        return _yt(args, timeout)
    raise RuntimeError((r.stderr.decode("utf-8", "replace").strip().splitlines() or ["bez hlášení"])[-1][:300])


def _ids(url, mode):
    if not re.search(r"/@|/channel/|/c/|/user/|list=|/videos|/streams", url):
        return _yt(["--print", "%(id)s", "--skip-download", "--", url], 120).split()[:1]
    rows = [x.split() for x in _yt(["--flat-playlist", "--playlist-end", "12", "--print", "%(id)s %(duration)s", "--", url], 180).splitlines()]
    long = [r[0] for r in rows if len(r) == 2 and r[1].replace(".", "").isdigit() and float(r[1]) >= 240]
    return long[:3 if mode == "creator" else 1]


def _shift(a, b):
    r = np.fft.fft2((a - a.mean()) * _WIN).conj() * np.fft.fft2((b - b.mean()) * _WIN)
    c = np.abs(np.fft.ifft2(r / (np.abs(r) + 1e-6)))
    y, x = np.unravel_index(np.argmax(c), c.shape)
    return x - W // 2 if x > W // 4 else x, y - H // 2 if y > H // 4 else y


def _outward(a, b):
    """How far each quarter of the picture moved from the centre: a zoom moves all four out, a pan does not."""
    h, w, out = H // 2, W // 2, []
    for y, x, sy, sx in ((0, 0, -1, -1), (0, w, -1, 1), (h, 0, 1, -1), (h, w, 1, 1)):
        dx, dy = _shift(a[y:y + h, x:x + w], b[y:y + h, x:x + w])
        out.append((dx * sx / (W / 4) + dy * sy / (H / 4)) / 2)
    return out


def measure(path):
    raw = ff.run(["-v", "error", "-i", path, "-vf", f"fps=10,scale={W}:{H},format=gray", "-f", "rawvideo", "-"], check=False).stdout
    f = np.frombuffer(raw, np.uint8)
    f = f[:len(f) // (W * H) * W * H].reshape(-1, H, W)
    minutes = len(f) / 600
    if minutes < 1:
        raise ValueError("ukázka je moc krátká")
    txt = ff.run(["-i", path, "-vf", "scale=320:-2,scdet=t=8", "-an", "-f", "null", "-"], check=False).stderr.decode("utf-8", "replace")
    cuts = sorted({round(float(x) * 10) for x in re.findall(r"lavfi\.scd\.time: ([\d.]+)", txt)})
    near, zooms, last = {c + k for c in cuts for k in range(-2, 3)}, 0, -99
    for t in range(1, len(f)):
        if t not in near and t - last >= 10:
            d = _outward(f[t - 1].astype(np.float32), f[t].astype(np.float32))
            if min(d) > 0.04 and np.median(d) > 0.08:
                zooms, last = zooms + 1, t
    txt = ff.run(["-i", path, "-vn", "-af", "silencedetect=n=-38dB:d=0.35", "-f", "null", "-"], check=False).stderr.decode("utf-8", "replace")
    out = {"cuts": round(len(cuts) / minutes, 2), "shot": round(float(np.median(np.diff([0] + cuts + [len(f)]))) / 10, 2),
           "zooms": round(2 * zooms / minutes, 2),                  # shortcut: it sees about half of the real zooms, so ×2; a learned detector would know
           "silence": round(sum(map(float, re.findall(r"silence_duration: ([\d.]+)", txt))) / (minutes * 60), 3)}
    if llm.eyes() and llm.start():
        seen = []
        for t in range(5, int(minutes * 60) - 1, 20):
            shot = DIR / "frame.jpg"
            shot.unlink(missing_ok=True)
            if ff.frame(path, t, shot, 512):
                seen.append([llm.see(shot, q) > 0.5 for q in ("Is there a meme, reaction image, sticker or photo pasted on top of the gameplay by the video editor?",
                                                              "Is there big caption text or subtitles added by the video editor (not the game's own interface)?")])
        if seen:
            out["memes"], out["captions"] = (round(float(x), 3) for x in np.mean(seen, 0))
    return out


def profile(urls, mode, progress, warn):
    """The middle of what the reference videos do, or None."""
    DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for url in urls:
        try:
            ids = _ids(url, mode)
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            warn(f"Vzorové video {url[:60]} nejde načíst: {e}")
            continue
        for v in ids:
            f, clip = DIR / f"{v}_5.json", DIR / f"{v}.mp4"
            got = read_json(f)
            try:
                if not got:
                    progress(0.0, "Stahuju ukázku vzorového videa")
                    _yt(["-f", "bv*[height<=360][ext=mp4]+ba[ext=m4a]/b[height<=360]/worst", "--download-sections", f"*{FROM}-{TO}", "-o", str(DIR / f"{v}.%(ext)s"),
                         "--merge-output-format", "mp4", f"https://www.youtube.com/watch?v={v}"])
                    progress(0.0, "Měřím tempo vzorového videa")
                    got = measure(clip)
                    write_json(f, got)
                rows.append(got)
            except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
                warn(f"Vzorové video {v} nejde změřit: {e}")
            finally:
                clip.unlink(missing_ok=True)
    return {k: round(float(np.median([r[k] for r in rows])), 3) for k in set.intersection(*map(set, rows))} if rows else None


def style(base, prof):
    """The chosen style with the measured pace. A reference never switches anything off: the detectors miss things."""
    s = dict(base, label=f"{base['label']} podle vzoru")
    s["max_shot"] = float(np.clip(prof["shot"] * 1.6, 2.5, 12))
    s["pause"] = float(np.clip(0.55 - 0.02 * prof["cuts"], 0.12, 0.5))
    s["punch_per_min"] = float(np.clip(max(prof["zooms"], s["punch_per_min"]), 0.5, 14))
    s["sfx_per_min"] = float(max(s["sfx_per_min"], np.clip(0.5 * prof["cuts"] + 0.5 * prof["zooms"], 1, 20)))
    if prof.get("memes", 0) * 30 > 0.05:                            # a meme is on screen ~2 s: share of frames → memes a minute
        s["meme_gap"] = float(min(s["meme_gap"], np.clip(60 / (prof["memes"] * 30), 15, 120)))
    return s


def about(prof):
    return f"{prof['cuts']:.0f} střihů za minutu, záběr {prof['shot']:.1f} s, {prof['zooms']:.0f} zoomů za minutu"
