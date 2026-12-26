"""The sound of the video: speech, music that steps back under it, effects. Written straight to disk, so a one-hour video
does not need a gigabyte of memory. The final loudness (−14 LUFS) is set when the picture and sound are put together."""
import contextlib
import traceback

import numpy as np

from .. import ff
from ..cut import timeline as T
from ..settings import FPS, SR

HOP = SR // 100
QUIET, MOST = 4.0, 6.0                            # dB: a sentence this much under the usual one gets louder, by this much at most
EDGE = 0.08                                       # s it takes to get there


@contextlib.contextmanager
def scratch(path):
    """A big file that is gone afterwards, also when the user pressed Stop: Windows does not delete what the stopped functions still hold open."""
    try:
        yield path
    except BaseException as e:
        traceback.clear_frames(e.__traceback__)
        raise
    finally:
        path.unlink(missing_ok=True)


def _tempo(speed):
    f = []
    while speed < 0.5:
        f.append("atempo=0.5")
        speed /= 0.5
    while speed > 2:
        f.append("atempo=2")
        speed /= 2
    return ",".join(f + [f"atempo={speed:.4f}"])


def _fade(a, n_in, n_out=None):
    n_in, n_out = min(n_in, len(a) // 2), min(n_in if n_out is None else n_out, len(a) // 2)
    if n_in:
        a[:n_in] *= np.linspace(0, 1, n_in, dtype=np.float32)[:, None]
    if n_out:
        a[-n_out:] *= np.linspace(1, 0, n_out, dtype=np.float32)[:, None]
    return a


def duck(speech_db):
    """0–1 how much the music steps back, from the loudness of the speech (100 values a second): fast down, slow up."""
    out, g = np.zeros(len(speech_db), np.float32), 0.0
    for i, on in enumerate(speech_db > -42):
        g += (on - g) * (0.17 if on > g else 0.025)
        out[i] = g
    return out


def drop(gain, t, db):
    """The music goes away 0.45–0.2 s before a punchline and is back 1.4 s after it."""
    pts = np.array([t - 0.45, t - 0.2, t + 0.6, t + 1.4]) * 100
    i, j = max(0, int(pts[0])), min(len(gain), int(pts[3]) + 1)
    if j > i:
        gain[i:j] += np.interp(np.arange(i, j), pts, [0, db, db, 0])


def factor(a, gain):
    """How many times louder an effect has to be. By its loudness, not its peak: a clipped meme sound is many times louder than a whoosh."""
    pk, loud = float(np.abs(a).max()) + 1e-6, a[np.abs(a).max(1) > 0.01]
    rms = float(np.sqrt((loud * loud).mean())) + 1e-6 if len(loud) else pk
    return min(10 ** ((gain - 11) / 20) / rms, 10 ** (gain / 20) / pk)


def lift(buf, tl, units):
    """Quiet sentences closer to the others, as an editor does by hand (12 dB under them: +5 dB). Everything else keeps its loudness.
    [(from, to, dB)] of what it made louder, s."""
    at, edge, out = {}, int(EDGE * SR), []
    for c in tl["clips"]:
        for u in units if c["kind"] == "talk" and c["speed"] == 1 else ():
            if u["take"] == c["take"] and u["e"] > c["src_in"] and u["s"] < c["src_out"]:
                ws = [w for w in u["words"] if w["s"] >= c["src_in"] and w["e"] <= c["src_out"]]
                if ws:
                    at.setdefault(u["id"], []).append((int(T.at_source(c, ws[0]["s"]) * SR), int(T.at_source(c, ws[-1]["e"]) * SR)))
    loud = {k: 10 * np.log10(np.mean([float((buf[i:j] ** 2).mean()) for i, j in xs if j > i] or [1.0]) + 1e-9) for k, xs in at.items()}
    usual = np.median(list(loud.values())) if loud else 0
    for k, xs in at.items():
        up = min(MOST, 0.6 * (usual - QUIET - loud[k]))
        for i, j in xs if up > 0.5 else ():
            i, j = max(0, i - edge), min(len(buf), j + edge)
            buf[i:j] *= (10 ** (np.interp(np.arange(j - i), [0, edge, j - i - edge, j - i], [0, up, up, 0]) / 20)).astype(np.float32)[:, None]
            out.append((i / SR, j / SR, up))
    return out


def mix(tl, takes, out, progress, units=()):
    """Writes it to `out`. (what `lift` made louder, how loud the music is 100 times a second in dB): the Premiere project has them as keyframes."""
    takes, tracks, gain = {t["id"]: t for t in takes}, {}, None
    n = int(tl["frames"] / FPS * SR)
    buf = np.memmap(out, np.float32, "w+", shape=(n, 2))
    voice = np.full(n // HOP + 2, -99.0, np.float32)

    def add(a, i):
        a = a[max(0, -i):]
        i = max(0, i)
        m = min(len(a), n - i)
        if m > 0:
            buf[i:i + m] += a[:m]
    for k, c in enumerate(tl["clips"]):
        if k % 20 == 0:
            progress(0.6 * k / len(tl["clips"]), "Řeč a zvuk hry")
        if c["kind"] == "freeze":
            continue
        i, want = int(c["start"] / FPS * SR), int(c["frames"] / FPS * SR)
        path, size = c.get("path") or takes[c["take"]]["path"], c["src_out"] - c["src_in"]
        if c["speed"] == 1 and path not in tracks:
            tracks[path] = ff.Track(path, SR)
        a = (tracks[path].read(c["src_in"], size) if c["speed"] == 1 else ff.audio(path, SR, c["src_in"], size, 2, _tempo(c["speed"]) + ",lowpass=f=2800"))[:want]
        if not len(a):
            continue
        a = _fade(a * (0.7 if c["speed"] != 1 else 1.0) * 10 ** (c.get("gain", 0) / 20), int(0.008 * SR))
        add(a, i)
        if c["speed"] == 1:
            m = len(a) // HOP
            db = 20 * np.log10(np.abs(a[:m * HOP]).mean(1).reshape(m, HOP).mean(1) + 1e-6)
            voice[i // HOP:i // HOP + m] = db[:len(voice) - i // HOP]
    lifted = lift(buf, tl, units)
    songs, fx = T.items(tl, "music"), T.items(tl, "sfx")
    if songs:
        progress(0.65, "Hudba")
        mm = {"base_db": -12.0, "speech_db": -25.0, "meme_db": -14.0, **tl.get("mix", {})}
        gain = mm["base_db"] + (mm["speech_db"] - mm["base_db"]) * duck(voice)
        for e in fx:
            if e["kind"] == "meme_sound":
                i, j = max(0, int(e["t0"] * 100) - 8), min(len(gain), int(e["t1"] * 100))
                if j > i:
                    x = np.arange(i, j)
                    gain[i:j] += mm["meme_db"] * np.clip(np.minimum(x - i, j - x) / 8, 0, 1)
        for d in T.items(tl, "drop"):
            drop(gain, d["at"], d["db"])
        for c in tl["clips"]:                                           # a cutscene has music of its own and its people talk
            if c["kind"] == "film":
                at = np.arange(len(gain)) / 100
                gain -= 90 * np.clip(np.minimum(at - T.t0(c) + 0.8, T.t1(c) + 0.8 - at) / 0.8, 0, 1)
        for m in songs:
            i, j = int(m["t0"] * SR), min(n, int(m["t1"] * SR))
            a = ff.audio(m["path"], SR, m.get("off", 0), (j - i) / SR + 0.1, 2)
            if len(a) < SR or j <= i:
                continue
            a = np.concatenate([a] * -(-(j - i) // len(a)))[:j - i]                   # short tracks go round
            a = _fade(a * (0.1 / (float(np.sqrt((a * a).mean())) + 1e-6)), int(0.6 * SR))
            t = np.arange(len(a)) / HOP + i / HOP
            add(a * (10 ** (np.interp(t, np.arange(len(gain)), gain + m.get("gain", 0)) / 20)).astype(np.float32)[:, None], i)
    progress(0.85, "Zvukové efekty")
    ready = {}
    for e in fx:
        length = round(min(8.0, e["t1"] - e["t0"]), 2)
        k = (e["path"], e.get("off", 0), length)
        if k not in ready:
            ready[k] = _fade(ff.audio(e["path"], SR, k[1], length, 2), 0, int(0.15 * SR))
        a = ready[k]
        if len(a):
            a = a * factor(a, e["gain"])
            peak = int(np.argmax(np.abs(a).mean(1))) if e["kind"] in ("impact", "whoosh", "pop") else 0      # its hit falls on the moment
            add(a, int(e["t0"] * SR) - peak)
    for i in range(0, n, SR * 60):
        np.clip(buf[i:i + SR * 60], -1, 1, out=buf[i:i + SR * 60])
    buf.flush()
    del buf
    return lifted, gain
