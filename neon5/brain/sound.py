"""Sound without words: hits (shots, explosions), fights, how excited the voice is; and how a music track feels."""
import numpy as np

from .. import ff
from ..paths import read_json, write_json


def analyze(path, words):
    """{hits: [[t, strength]], action: [[a, b, weight]], excite: 10 values a second (0 = the player's normal voice)}."""
    f = ff.cached(path, "sound2.json")
    got = read_json(f)
    if got:
        return got
    env = ff.envelope(path)
    n = len(env)
    smooth = np.convolve(env, np.ones(15) / 15, "same")
    mid, spread = float(np.median(smooth)), float(np.std(smooth)) + 1.0
    hits, last = [], -1000
    for i in np.where(env[4:] - env[:-4] > 9)[0] + 4:                  # 9 dB up in 40 ms, to a loud peak
        if i - last < 25:
            continue
        pk = i + int(np.argmax(env[i:i + 10]))
        z = float((env[pk] - mid) / spread)
        if z > 1.2:
            hits.append([round(pk / 100, 2), round(z, 2)])
            last = pk
    talk = np.zeros(n, bool)
    for w in words:
        talk[int(w["s"] * 100):int(w["e"] * 100) + 1] = True
    action, i, t = [], 0, [h[0] for h in hits]
    while i < len(t):                                                   # a fight: 3+ hits at most 1.6 s apart
        j = i
        while j + 1 < len(t) and t[j + 1] - t[j] < 1.6:
            j += 1
        if j - i >= 2:
            a, b = t[i] - 0.4, t[j] + 0.8
            silent = 1 - talk[max(0, int(a * 100)):int(b * 100)].mean()
            action.append([round(a, 2), round(b, 2), round(float((j - i + 1) * (0.5 + silent)), 2)])
        i = j + 1
    ten = smooth[:n // 10 * 10].reshape(-1, 10).mean(1)
    said = talk[:n // 10 * 10].reshape(-1, 10).mean(1) > 0.3
    base = float(np.median(ten[said])) if said.any() else mid
    d = {"hits": hits, "action": action, "excite": np.round(np.clip((ten - base) / 8, -1, 3) * said, 2).tolist(), "base_db": round(base, 1)}
    if words:                                                          # without words it is not worth keeping
        write_json(f, d)
    return d


def beats(path):
    """Tempo and the first beat of a track."""
    f = ff.cached(path, "beats.json")
    got = read_json(f)
    if got:
        return got
    a, res = ff.audio(path, 11025, dur=240), {"bpm": 0.0, "first": 0.0}
    if len(a) > 11025 * 5:
        n = len(a) // 256
        spec = np.log1p(np.abs(np.fft.rfft(a[:n * 256].reshape(n, 256) * np.hanning(256), axis=1)))
        flux = np.maximum(0, np.diff(spec, axis=0)).sum(1)
        flux = (flux - flux.mean()) / (flux.std() + 1e-6)
        fps = 11025 / 256
        lo, hi = int(fps * 60 / 180), int(fps * 60 / 70)
        m = 1 << int(np.ceil(np.log2(2 * len(flux))))                   # through FFT: a direct correlation took seconds a track
        ac = np.fft.irfft(np.abs(np.fft.rfft(flux, m)) ** 2)
        lag = lo + int(np.argmax(ac[lo:hi]))
        res = {"bpm": round(60 * fps / lag, 1), "first": round(int(np.argmax([flux[p::lag].sum() for p in range(lag)])) / fps, 3)}
    write_json(f, res)
    return res


def character(path):
    """How a track really sounds: drive (loud, dense = hard) and brightness, whatever folder it lies in."""
    f = ff.cached(path, "music3.json")
    got = read_json(f)
    if got:
        return {"drive": got.get("drive", got["energy"]), "bright": got["bright"]}
    a = ff.audio(path, 11025, start=20, dur=60)                          # past the intro
    if len(a) < 11025 * 10:
        a = ff.audio(path, 11025, dur=60)
    res = {"energy": 0.5, "drive": 0.5, "bright": 0.5}
    if len(a) > 11025 * 5:
        n = len(a) // 512
        spec = np.abs(np.fft.rfft(a[:n * 512].reshape(n, 512) * np.hanning(512), axis=1))
        flux = np.maximum(0, np.diff(np.log1p(spec), axis=0)).sum(1)
        dense, level = float(np.mean(flux > flux.mean() + flux.std())), float(np.sqrt((a * a).mean()) + 1e-9)
        center = float((spec * np.fft.rfftfreq(512, 1 / 11025)).sum() / (spec.sum() + 1e-9))
        crest = float(np.percentile(np.abs(a), 95) / level)
        res = {"energy": 0.5, "drive": round(20 * np.log10(level) / 10 + dense * 25 - crest * 0.3, 3),
               "bright": round(float(np.clip((center - 800) / 1800, 0, 1)), 3)}
    write_json(f, res)
    return {"drive": res["drive"], "bright": res["bright"]}
