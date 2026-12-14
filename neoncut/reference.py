"""Reference videos → editing STYLE (never content): how often the editor cuts, zooms, drops memes, uses captions
and how much dead air he leaves. Up to 3 links: videos of the same niche, or one creator's channel (his last 3 videos).
Downloads 8 low-res minutes of each (yt-dlp), measures, and turns the numbers into the style knobs NEON CUT uses."""
import hashlib
import json
import re
import subprocess
import sys

import numpy as np

from . import ai, media
from .config import BIN_DIR, CACHE_DIR, STYLES

REF = CACHE_DIR / "refs"
SAMPLE = (60, 540)                        # seconds of each video that are measured (skips intros)


_updated = False


def _yt(args, timeout=900):
    global _updated
    try:
        return _yt_run(args, timeout)
    except RuntimeError:
        if _updated:
            raise
        _updated = True                                 # YouTube changed something → newest yt-dlp, then once more
        subprocess.run([sys.executable, "-m", "pip", "install", "-U", "-q", "yt-dlp"], capture_output=True,
                       timeout=300, creationflags=0x08000000)
        return _yt_run(args, timeout)


def _yt_run(args, timeout):
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--no-warnings", "--ffmpeg-location", str(BIN_DIR)] + args,
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout, creationflags=0x08000000)
    # stdin: ffmpeg (run by yt-dlp) reads keys from stdin and dies without a console (exit 3436169992)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip().splitlines()[-1][:300])
    return r.stdout.decode("utf-8", "replace")


def videos(url, mode):
    """A link → video ids. Channel / playlist links give the creator's latest long videos."""
    many = re.search(r"/@|/channel/|/c/|/user/|list=|/videos|/streams", url)
    if not many:
        return [_yt(["--print", "%(id)s", "--skip-download", url], 120).split()[0]]
    out = _yt(["--flat-playlist", "--playlist-end", "12", "--print", "%(id)s %(duration)s", url], 180).split("\n")
    ids = [l.split()[0] for l in out if l.strip() and l.split()[1:] and l.split()[1].replace(".", "").isdigit()
           and float(l.split()[1]) >= 240]                   # no Shorts
    return ids[: 3 if mode == "creator" else 1]


W, H = 256, 144


def _frames(path):
    p = subprocess.run([media.ffmpeg_exe(), "-v", "error", "-i", path, "-vf", f"fps=10,scale={W}:{H},format=gray",
                        "-f", "rawvideo", "-"], capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
    return np.frombuffer(p.stdout, np.uint8).reshape(-1, H, W).astype(np.float32)


_WIN = np.outer(np.hanning(H // 2), np.hanning(W // 2))


def _shift(a, b):
    """Translation between two quadrants (phase correlation)."""
    R = np.fft.fft2((a - a.mean()) * _WIN).conj() * np.fft.fft2((b - b.mean()) * _WIN)
    c = np.abs(np.fft.ifft2(R / (np.abs(R) + 1e-6)))
    y, x = np.unravel_index(np.argmax(c), c.shape)
    return (x - W // 2 if x > W // 4 else x), (y - H // 2 if y > H // 4 else y)


def _divergence(a, b):
    """How far each quadrant moved away from the centre (zoom-in: all four > 0; a pan: they disagree)."""
    qh, qw = H // 2, W // 2
    div = []
    for y0, x0, sy, sx in ((0, 0, -1, -1), (0, qw, -1, 1), (qh, 0, 1, -1), (qh, qw, 1, 1)):
        x, y = _shift(a[y0:y0 + qh, x0:x0 + qw], b[y0:y0 + qh, x0:x0 + qw])
        div.append((x * sx / (W / 4) + y * sy / (H / 4)) / 2)
    return div


def measure(path, log):
    f = _frames(path)
    n = len(f)
    mins = n / 10 / 60
    txt = media.run(["-i", path, "-vf", "scale=320:-2,scdet=t=8", "-an", "-f", "null", "-"], check=False).stderr.decode(
        "utf-8", "replace")
    cuts = sorted({int(round(float(x) * 10)) for x in re.findall(r"lavfi\.scd\.time: ([\d.]+)", txt)})
    shots = np.diff([0] + cuts + [n]) / 10
    # punch zooms: all four quadrants jump outwards between two frames (>= ~8 %); gameplay movement
    # rarely moves all four consistently. shortcut: catches ~half of real punch zooms (measured on a synthetic
    # test with known zooms), so the count is doubled; a learned detector would do better.
    near_cut = {c + k for c in cuts for k in range(-2, 3)}
    zooms, last = 0, -99
    for t in range(1, n):
        if t in near_cut or t - last < 10:
            continue
        d = _divergence(f[t - 1], f[t])
        if min(d) > 0.04 and float(np.median(d)) > 0.08:
            zooms, last = zooms + 1, t
    zooms *= 2
    # dead air: share of silence in the audio
    txt = media.run(["-i", path, "-af", "silencedetect=n=-38dB:d=0.35", "-f", "null", "-"], check=False).stderr.decode(
        "utf-8", "replace")
    silent = sum(float(x) for x in re.findall(r"silence_duration: ([\d.]+)", txt))
    out = {"minutes": round(mins, 2), "cuts_per_min": round(len(cuts) / mins, 2), "shot_med": round(float(np.median(shots)), 2),
           "zooms_per_min": round(zooms / mins, 2), "silence": round(silent / max(1, n / 10), 3)}
    # memes / captions: the vision model looks at one frame every 20 s
    if ai.mmproj():
        tmp = REF / "frame.jpg"
        meme = cap = k = 0
        for t in np.arange(5, n / 10 - 1, 20):
            tmp.unlink(missing_ok=True)
            media.thumbnail(path, float(t), str(tmp), 512)
            if not tmp.exists():
                continue
            k += 1
            meme += ai.sig(ai.see_en(tmp, "Is there a meme, reaction image, sticker or photo pasted on top of the "
                                          "gameplay by the video editor?"), 1) > 0.5
            cap += ai.sig(ai.see_en(tmp, "Is there big caption text or subtitles added by the video editor "
                                         "(not the game's own interface)?"), 1) > 0.5
        if k:
            out["meme_frac"], out["caption_frac"] = round(meme / k, 3), round(cap / k, 3)
    return out


def profile(urls, mode, project):
    """Median measurements of all reference videos (cached per video)."""
    REF.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, url in enumerate(u.strip() for u in urls if u and u.strip()):
        project.progress("ai", i / 3, f"Reference {i + 1}: hledám videa")
        try:
            ids = videos(url, mode)
        except (RuntimeError, subprocess.TimeoutExpired, IndexError) as e:
            project.log(f"Reference „{url[:60]}“ nejde načíst: {e}", "warn")
            continue
        for vid in ids:
            meta = REF / f"{vid}.json"
            if meta.exists():
                rows.append(json.loads(meta.read_text()))
                continue
            project.progress("ai", i / 3, f"Reference {i + 1}: stahuji ukázku {vid} (360p, 8 min)")
            try:
                _yt(["-f", "bv*[height<=360][ext=mp4]+ba[ext=m4a]/b[height<=360]/worst", "--download-sections",
                     f"*{SAMPLE[0]}-{SAMPLE[1]}", "-o", str(REF / f"{vid}.%(ext)s"),
                     "--merge-output-format", "mp4", f"https://www.youtube.com/watch?v={vid}"])
                path = next(REF.glob(f"{vid}.mp4"))
                project.progress("ai", i / 3, f"Reference {i + 1}: měřím střihy, zoomy, memy")
                m = measure(str(path), project.log)
                path.unlink(missing_ok=True)                 # only the numbers are kept
            except (RuntimeError, StopIteration, subprocess.TimeoutExpired, ValueError) as e:
                project.log(f"Video {vid} nejde analyzovat: {e}", "warn")
                continue
            meta.write_text(json.dumps(m))
            rows.append(m)
    rows = [r for r in rows if r.get("minutes", 0) >= 2] or rows   # a 40 s sample (broken download) says little
    if not rows:
        return None
    keys = set.intersection(*(set(r) for r in rows))
    return {k: round(float(np.median([r[k] for r in rows])), 3) for k in keys} | {"videos": len(rows)}


def style(base_key, prof):
    """Reference numbers → the style knobs of the editor (base style fills what was not measured)."""
    st = dict(STYLES[base_key])
    if not prof:
        return st
    st["label"] = f"{st['label']} + reference"
    st["max_shot"] = float(np.clip(prof["shot_med"] * 1.6, 2.5, 12))
    # music beds hide the silences, so the tightness of talk cuts follows the cut rate instead
    st["pause"] = float(np.clip(0.55 - 0.02 * prof["cuts_per_min"], 0.12, 0.5))
    # references steer the style, they never switch a feature off: the detectors miss things (facecam zooms,
    # rare pictures between the sampled frames), so a measured 0 means "fewer", not "none"
    # effect density: the chosen style is the floor (Hyper must feel hyper), a busier reference can only raise it
    st["punch_per_min"] = float(np.clip(max(prof["zooms_per_min"], st["punch_per_min"]), 0.5, 14))
    st["sfx_per_min"] = float(max(st["sfx_per_min"], np.clip(0.5 * prof["cuts_per_min"] + 0.5 * prof["zooms_per_min"], 1, 20)))
    if prof.get("meme_frac", 0) * 30 > 0.05:       # a meme is on screen ~2 s: share of frames → memes per minute
        st["meme_gap"] = float(min(st["meme_gap"], np.clip(60 / (prof["meme_frac"] * 30), 15, 120)))
    return st


def describe(prof):
    if not prof:
        return ""
    s = (f"{prof['videos']} videí: {prof['cuts_per_min']:.0f} střihů/min (záběr ~{prof['shot_med']:.1f} s), "
         f"~{prof['zooms_per_min']:.0f} zoomů/min")
    if "meme_frac" in prof:
        s += f", memy na {prof['meme_frac'] * 100:.0f} % snímků, titulky na {prof['caption_frac'] * 100:.0f} %"
    return s


def key(urls, mode):
    return hashlib.sha1(("|".join(u.strip() for u in urls if u) + mode).encode()).hexdigest()[:12]
