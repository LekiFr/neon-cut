"""Everything that goes through ffmpeg: probing, decoding sound, frames, choosing and setting the encoder."""
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

from .paths import CACHE, NO_WINDOW, ffmpeg, read_json, write_json


def _cmd(args, *extra):
    return [ffmpeg(), "-hide_banner", "-nostdin", *extra, *map(str, args)]


def run(args, check=True):
    p = subprocess.run(_cmd(args), capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if check and p.returncode:
        raise RuntimeError("ffmpeg: " + p.stderr.decode("utf-8", "replace")[-1500:].strip())
    return p


def start(args, err):
    """A background encode. Its messages go to a file: a full pipe nobody reads would block ffmpeg."""
    return subprocess.Popen(_cmd(args, "-v", "error"), stdin=subprocess.DEVNULL, stdout=err, stderr=err,
                            creationflags=NO_WINDOW)


def key(path, was=None):
    """Identity of a file (path, size, time): the same key NEON CUT 4 uses, so finished transcripts are reused. was: where it lay before."""
    st = Path(path).stat()
    return hashlib.sha1(f"{Path(was or path).resolve()}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16]


def moved(old, new):
    """What is known about a recording (the transcript took an hour) goes with it to its new place."""
    a, b = key(new, old), key(new)
    for f in CACHE.glob(a + "_*"):
        g = f.with_name(b + f.name[len(a):])
        if not g.exists():
            try:
                os.link(f, g)
            except OSError:                                         # a disk that knows no links
                shutil.copy2(f, g)


def cached(path, suffix):
    return CACHE / f"{key(path)}_{suffix}"


def probe(path):
    f = cached(path, "probe.json")
    got = read_json(f)
    if got:
        return got
    txt = run(["-i", path], check=False).stderr.decode("utf-8", "replace")
    info = {"path": str(path), "duration": 0.0, "video": None, "audio_streams": 0}
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", txt)
    if m:
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    for line in txt.splitlines():
        if ": Audio:" in line:
            info["audio_streams"] += 1
        elif ": Video:" in line and not info["video"] and "attached pic" not in line:
            v, r = re.search(r"Video: (\w+).*?, (\d{2,5})x(\d{2,5})", line), re.search(r"(\d+(?:\.\d+)?) fps", line)
            if v:
                info["video"] = {"codec": v[1], "w": int(v[2]), "h": int(v[3]), "fps": float(r[1]) if r else 30.0}
    if info["duration"] > 0:
        write_json(f, info)
    return info


def duration(path):
    """Length of a media file, or None when it can't be read (a broken sound in the pack must not stop the cut)."""
    try:
        return probe(path)["duration"] or None
    except OSError:
        return None


def known(path, name, else_=None):
    """What is remembered about a file under this name."""
    return read_json(cached(path, name)) or else_


def taste(path, sr, places, length):
    """(tracks, samples): a little of every sound track, the same moments from all over the recording."""
    info, out = probe(path), []
    n = info["audio_streams"]
    graph = "".join(f"[0:a:{k}]aresample={sr},aformat=sample_fmts=flt:channel_layouts=mono[a{k}];" for k in range(n)) + "".join(f"[a{k}]" for k in range(n)) + f"amerge=inputs={n}[a]"
    for t in np.linspace(0, max(0.0, info["duration"] - length), places):
        x = np.frombuffer(run(["-ss", f"{t:.2f}", "-t", length, "-i", path, "-filter_complex", graph, "-map", "[a]", "-f", "f32le", "-"], check=False).stdout, np.float32)
        out.append(x[:len(x) // n * n].reshape(-1, n))
    return np.concatenate(out).T


def inside(x):
    """[{…}]: which other tracks each of them has in itself. A mix is its parts added together, so they are looked for all at once; the
    microphone is the mix without the game, but nobody is taken away in a real mix."""
    x = np.diff(x.astype(float))                                    # the low tones alone would look alike in anything
    n, power = x.shape[1], (x * x).mean(1)
    g, out = x @ x.T, [set() for _ in x]
    for i in range(len(x)):
        o = [j for j in range(len(x)) if j != i and power[j] > 1e-9]
        if not o or power[i] <= 1e-9:
            continue
        back = np.linalg.pinv(g[np.ix_(o, o)], 1e-9)
        a = back @ g[o, i]
        off = np.sqrt(np.maximum(max(0.0, g[i, i] - a @ g[o, i]) / (n / 50) * np.diag(back), 0))            # how wrong each share may be: 50 samples of a voice tell as much as one
        sure = np.abs(a) > 5 * off
        if not (sure & (a < -0.3)).any():
            out[i] = {j for j, share, s in zip(o, a, sure) if s and 0.5 <= share <= 2 and power[j] <= 1.1 * power[i]}
    return out


def tracks(path):
    """The sound tracks that together are all there is to hear. OBS writes the microphone, the game and the friends each on a track of its own, often
    beside one where all of them are: what is in another track already is left out, else it would be heard twice. An editor's video had only his voice."""
    if probe(path)["audio_streams"] < 2:
        return [0]
    got = known(path, "tracks1.json")
    if not got:
        has, todo, got = inside(taste(path, 8000, 24, 5.0)), set(range(probe(path)["audio_streams"])), []
        while todo:
            i = max(todo, key=lambda i: (len(has[i] & todo), -i))
            got.append(i)
            todo -= {i} | has[i]
        write_json(cached(path, "tracks1.json"), sorted(got))
    return sorted(got)


def heard(path, i=0, only=None):
    """How a filter chain with the whole sound of input i begins."""
    ks = only or tracks(path)
    return "".join(f"[{i}:a:{k}]" for k in ks) + (f"amix=inputs={len(ks)}:normalize=0," if len(ks) > 1 else "")


def sound_args(path, af=None, only=None):
    """What to give ffmpeg to get the whole sound of its first input, or only these tracks of it."""
    ks = only or tracks(path)
    return ["-map", f"0:a:{ks[0]}?", *(["-af", af] if af else [])] if len(ks) == 1 else ["-filter_complex", f"{heard(path, 0, ks)}{af or 'anull'}[a]", "-map", "[a]"]


def mark(ks):
    """A part of the name of what is remembered about a sound, when it is not just the first track."""
    return "" if list(ks) == [0] else "_" + "-".join(map(str, ks))


def audio(path, sr=16000, start=None, dur=None, ch=1, af=None, only=None):
    """float32 samples; (n, ch) when ch > 1. An unreadable or silent file gives an empty array. only: these tracks, else all that is heard."""
    a = ["-ss", f"{max(0.0, start):.3f}"] if start is not None else []
    a += ["-t", f"{max(0.01, dur):.3f}"] if dur is not None else []
    a += ["-i", path, *sound_args(path, af, only), "-vn", "-ac", ch, "-ar", sr, "-f", "f32le", "-"]
    x = np.frombuffer(run(a, check=False).stdout, np.float32)
    return x[:len(x) // ch * ch].reshape(-1, ch).copy() if ch > 1 else x.copy()


def pictures(path):
    """How many pictures a finished file has, as its header says."""
    import av
    with av.open(str(path)) as c:
        return c.streams.video[0].frames


def times(path):
    """When each picture of the file is shown (s), read without decoding."""
    import av
    with av.open(str(path)) as c:
        v = c.streams.video[0]
        return sorted(float(x.pts * v.time_base) for x in c.demux(v) if x.pts is not None)


class Track:
    """The sound of one recording that stays open: ffmpeg opens a 50 GB file for half a second to a second and a half, and a cut has 260 shots."""
    def __init__(self, path, sr, k=None):
        import av
        first, *more = tracks(path) if k is None else [k]
        self.file, self.sr = av.open(str(path)), sr
        self.stream = next(iter(self.file.streams.audio[first:]), None)
        self.zero, self.others = (self.file.start_time or 0) / 1e6, [Track(path, sr, m) for m in more]

    def read(self, a, dur):
        """float32 (n, 2), the same samples as audio(path, sr, a, dur, 2)"""
        x = self._read(a, dur)
        for y in (t.read(a, dur) for t in self.others):
            x, y = (x, y) if len(x) >= len(y) else (y, x)
            x[:len(y)] += y
        return x

    def _read(self, a, dur):
        import av
        n, got, first = round(dur * self.sr), [], None
        if not self.stream:
            return np.zeros((0, 2), np.float32)
        self.file.seek(max(0, int((a + self.zero - 0.2) / self.stream.time_base)), stream=self.stream)      # the first packet after a jump is not whole
        to = av.AudioResampler(format="flt", layout="stereo", rate=self.sr)
        try:
            for f in self.file.decode(self.stream):
                t = f.time - self.zero
                if t >= a + dur:
                    break
                first = t if first is None else first
                got += [g.to_ndarray().reshape(-1, 2) for g in to.resample(f)]
            got += [g.to_ndarray().reshape(-1, 2) for g in to.resample(None)]
        except av.error.FFmpegError:                                      # a damaged place: what was read before it
            pass
        if not got:
            return np.zeros((0, 2), np.float32)
        x, i = np.concatenate(got), round((a - first) * self.sr)
        x = x[i:] if i >= 0 else np.concatenate([np.zeros((-i, 2), np.float32), x])
        return x[:n].astype(np.float32)


def envelope(path):
    """Loudness in dBFS, 100 values a second, read in 5-minute pieces (a 5 h stream fits in RAM)."""
    f = cached(path, f"env0{mark(tracks(path))}.npy")
    if f.exists():
        return np.load(f)
    info = probe(path)
    out, t = [], 0.0
    while info["audio_streams"] and t < info["duration"] - 0.01:
        a = audio(path, start=t, dur=300)
        n = len(a) // 160
        if not n:
            break
        fr = a[:n * 160].reshape(n, 160)
        out.append(20 * np.log10(np.sqrt((fr * fr).mean(1) + 1e-12)))
        t += 300
    e = np.concatenate(out).astype(np.float32) if out else np.full(int(info["duration"] * 100) + 1, -90.0, np.float32)
    np.save(f, e)
    return e


def frame(path, t, out, width=320):
    """One picture at time t; returns its path, or None when the video has nothing there."""
    out = Path(out)
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        run(["-ss", f"{max(0, t):.2f}", "-i", path, "-frames:v", 1, "-vf", f"scale={width}:-2", "-q:v", 5, "-y", out], check=False)
    return str(out) if out.exists() else None


def gray(path, t, w, h):
    p = run(["-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", 1, "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"], check=False)
    return np.frombuffer(p.stdout, np.uint8).reshape(h, w) if len(p.stdout) == w * h else None


_works = {}


def encoder(want="auto"):
    """The graphics encoder that really works on this PC (Intel 'qsv', AMD 'amf', NVIDIA 'nvenc'), else 'x264'."""
    if want == "x264":
        return want
    for hw in ("nvenc", "qsv", "amf") if want == "auto" else (want,):
        if hw not in _works:
            _works[hw] = run(["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30", "-t", 0.5, "-c:v", f"h264_{hw}", "-f", "null", "-"],
                             check=False).returncode == 0
        if _works[hw]:
            return hw
    return "x264"


def encode_args(enc, final, bitrate="auto"):
    """'30000cbr' = exactly 30 Mbit/s (x264 with filler: the only encoder that holds it); '30000' = around it; 'auto' = quality.
    Quality numbers are those measured for NEON CUT 4: qsv 17 (20 smeared grass), preview 23, x264 veryfast for CBR."""
    tail = ["-profile:v", "high", "-g", 60, "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
    yuv = ["-pix_fmt", "yuv420p"] if enc in ("x264", "nvenc") else ["-pix_fmt", "nv12"]
    rate = str(bitrate)
    if final and rate.endswith("cbr"):
        k = f"{int(rate[:-3])}k"
        return ["-c:v", "libx264", "-preset", "veryfast", "-b:v", k, "-minrate", k, "-maxrate", k, "-bufsize", k,
                "-x264-params", "nal-hrd=cbr", "-bf", 2, "-pix_fmt", "yuv420p", *tail]
    if final and rate.isdigit():
        k = int(rate)
        name = {"qsv": ["h264_qsv", "-preset", "slower"], "nvenc": ["h264_nvenc", "-preset", "p6"],
                "amf": ["h264_amf", "-quality", "quality"]}.get(enc, ["libx264", "-preset", "medium"])
        return ["-c:v", *name, "-b:v", f"{k}k", "-maxrate", f"{k}k", "-bufsize", f"{2 * k}k", *yuv, *tail]
    if enc == "qsv":
        return ["-c:v", "h264_qsv", "-preset", "slower" if final else "veryfast", "-global_quality", 17 if final else 23, "-bf", 2, *yuv, *tail]
    if enc == "amf":
        q = 18 if final else 24
        return ["-c:v", "h264_amf", "-quality", "quality" if final else "speed", "-rc", "cqp", "-qp_i", q, "-qp_p", q, "-qp_b", q + 2, *yuv, *tail]
    if enc == "nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p6" if final else "p2", "-rc", "vbr", "-cq", 19 if final else 26, "-b:v", 0, *yuv, *tail]
    return ["-c:v", "libx264", "-preset", "medium" if final else "veryfast", "-crf", 17 if final else 23, "-bf", 2, *yuv, *tail]
