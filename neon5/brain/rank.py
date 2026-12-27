"""How lively each 10 s of a recording is, 0–1 within that recording: what people keep when they cut a stream. Learned on 53 pairs
stream + finished video (analyza/rank_uceni.py): it puts the kept parts over the left ones in 75 % of cases on streams it never saw.
With laughter, shouting and what comes right before and after it is 79 %, and it helps with a creator it never learned from too:
that one waits for the user's approval ("lively" in learn.py).
One player alone is cut another way than a group of friends: shorter pieces (8 s, of a group 13 s), and other places. Learned apart on 9 streams of
one man and their cuts, always tried on one it never saw: by those weights the whole cut agrees with the human's in 0.318 instead of 0.291, but they see
nothing of what is around and tore the story of a let's play into islands. Half of each (0.312, better in 7 of 9) keeps it together."""
import subprocess

import numpy as np

from .. import ff
from ..ff import cached
from ..paths import MODELS, NO_WINDOW, PKG, ffmpeg, read_json

W, LEAST = 10, 30             # seconds in a window; a recording under five minutes is too short to compare with itself
FINE = 4                      # seconds in a window for one player alone; for a group it helps nothing (0.4603 → 0.4620 ± 0.0024)
EARS = MODELS / "yamnet.onnx"  # Google's YAMNet (Apache 2.0, 16 MB): how surely each of 521 everyday sounds is heard
LAUGH, SHOUT = [13, 15, 16, 17, 18], [6, 7, 8, 9, 10, 11]
STEP, PIECE = 7680, 125       # it hears every 0.48 s; a minute at once
HOP = STEP / 16000            # s between two rows of hear()
NEAR = (1, -1, 2, -2)         # windows before and after that a window also knows about: a reaction has a run-up


def _order(v):
    return np.argsort(np.argsort(v, kind="stable"), kind="stable") / max(1, len(v) - 1)


def _smooth(v, k):
    c = np.ones(2 * k + 1)
    n = len(v)
    return np.convolve(v, c)[k:k + n] / np.convolve(np.ones(n), c)[k:k + n]


def hear(path):
    """What laughter and shouting there is in the recording: a row of LAUGH + SHOUT each 0.48 s, or None without the model.
    Read as a stream, so hours of footage take no memory; two hours take about a minute."""
    f = cached(path, f"ears1{ff.mark(ff.tracks(path))}.npy")
    if f.exists():
        return np.load(f)
    if not EARS.exists():
        return None
    import onnxruntime
    ears = onnxruntime.InferenceSession(str(EARS), providers=["CPUExecutionProvider"])
    p = subprocess.Popen([ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), *ff.sound_args(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    out, rest = [], np.zeros(0, np.float32)
    try:
        while True:
            b = p.stdout.read((STEP * PIECE + STEP - len(rest)) * 4)             # half a window more, so that the last one is whole
            x = np.r_[rest, np.frombuffer(b[:len(b) // 4 * 4], np.float32)]
            if len(x) < 2 * STEP:
                break
            out.append(ears.run(["output_0"], {"waveform": x})[0][:PIECE, LAUGH + SHOUT])
            rest = x[STEP * PIECE:]
    finally:
        p.stdout.close()
        p.wait()
    v = np.concatenate(out or [np.zeros((0, len(LAUGH + SHOUT)))]).astype(np.float16)
    np.save(f, v)
    return v


def features(env, heard=None, w=W):
    """A row for each window: loudness, peaks, quiet floor, unrest and share of sound, alone and with 30 s and 2 min around, + place;
    with heard (hear()) also the first five a moment before and after, and the same for laughter and shouting."""
    e = np.asarray(env, float)
    n = len(e) // (w * 100)
    x, i = e[:n * w * 100].reshape(n, -1), np.arange(n)
    base = np.nan_to_num(np.median(e[e > -70]) if (e > -70).any() else -40.0)
    around = (30, 120) if w == W else (5, 12, 30, 120)
    wide = lambda f: [_order(f)] + [_order(_smooth(f, max(1, round(s / w)))) for s in around]
    cols = [c for f in (np.log10((10 ** (x / 10)).mean(1) + 1e-9) * 10, np.percentile(x, 98, axis=1), np.percentile(x, 10, axis=1), x.std(1), (x > base + 3).mean(1)) for c in wide(f)]
    if heard is None:
        near, more = [], []
    else:
        shift = lambda c: [c[np.clip(i - k, 0, n - 1)] for k in NEAR]
        near, more = [shift(cols[c])[k] for k in range(len(NEAR)) for c in range(0, 15, 3)], []
        h = heard[:len(heard) // 4 * 4].astype(np.float32).reshape(-1, 4, heard.shape[1]).mean(1)                 # 1.92 s
        t = np.minimum((np.arange(len(h)) * 4 * STEP / 16000 / W).astype(int), n - 1)
        for of in (slice(0, len(LAUGH)), slice(len(LAUGH), None)):
            most, much = np.zeros(n), np.bincount(t, h[:, of].sum(1), n) / np.bincount(t, minlength=n).clip(1)
            np.maximum.at(most, t, h[:, of].max(1))
            more += wide(most) + wide(much) + shift(_order(much))
    cols += [i / n, (i / n) ** 2, np.exp(-i * w / 300), np.exp(-(n - i) * w / 300)] + near + more
    return np.c_[np.array(cols).T - 0.5, np.ones(n)]


def live(env, heard=None, alone=False):
    """0–1 for each window (of W seconds, of FINE when one player is alone), or None when there is nothing to compare. heard: hear() of the
    recording, to go by laughter and shouting too (of a group: it is no help with one player)."""
    if len(env) < LEAST * W * 100:
        return None
    w = read_json(PKG / "brain" / "rank.json")
    if alone:
        wide, fine = _order(features(env) @ np.array(w["weights"])), _order(features(env, None, FINE) @ np.array(w["alone"]["weights"]))
        return _order(wide[((np.arange(len(fine)) + 0.5) * FINE / W).astype(int).clip(0, len(wide) - 1)] + fine)
    if heard is not None and len(heard):
        return _order(features(env, heard) @ np.array(w["laugh"]["weights"]))
    return _order(features(env) @ np.array(w["weights"]))


def at(curve, a, b, w=W):
    """The mean of a–b seconds; 0.5 = nothing known. w: seconds in a window of the curve."""
    if curve is None:
        return 0.5
    x = curve[int(a // w):int(max(a, b - 0.01) // w) + 1]
    return round(float(x.mean()), 3) if len(x) else 0.5
