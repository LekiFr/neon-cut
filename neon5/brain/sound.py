"""Sound without words: hits (shots, explosions), fights, how excited the voice is; and how a music track feels."""
import numpy as np

from .. import ff
from ..paths import read_json, write_json


SCREAM, LOUD = 1.4, 0.9                         # how much louder than usual (8 dB each) half a second of a scream is at least, and all of it from its beginning to its end


def level(env):
    """How loud it is ten times a second, dB."""
    return np.convolve(env, np.ones(15) / 15, "same")[:len(env) // 10 * 10].reshape(-1, 10).mean(1)


def analyze(path, words):
    """{hits: [[t, strength]], action: [[a, b, weight]], excite: 10 values a second (0 = the player's normal voice)}."""
    f = ff.cached(path, f"sound2{ff.mark(ff.tracks(path))}.json")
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
    ten = level(env)
    said = talk[:n // 10 * 10].reshape(-1, 10).mean(1) > 0.3
    base = float(np.median(ten[said])) if said.any() else mid
    d = {"hits": hits, "action": action, "excite": np.round(np.clip((ten - base) / 8, -1, 3) * said, 2).tolist(), "base_db": round(base, 1)}
    if words:                                                          # without words it is not worth keeping
        write_json(f, d)
    return d


def his(snd, env, talk):
    """(how loud his voice is, how loud everything is) ten times a second: 0 as he usually speaks, 1 = 8 dB more. talk: [(from, to)] where he is heard,
    whether the transcript has a word for it or not."""
    loud = real = np.asarray(snd["excite"], float)
    if loud.any() and "base_db" in snd:
        real, heard = (level(env) - snd["base_db"]) / 8, np.zeros(len(loud) + 1)
        for a, b in talk:                                               # the ear knows only the beginning of a long cry
            heard[max(0, int(a * 10) - 3):int(b * 10) + 4] = 1
        loud = real[:len(loud)] * heard[:len(real)][:len(loud)]
    return loud, real


def screams(loud, real):
    """[(from, to)] in s: where he screams. A cry is seldom a word: at the best moment of one video he screamed four times and the transcript had none of it."""
    out = []
    if not loud.any():
        return out
    even = np.convolve(loud, np.ones(5) / 5, "same")[:len(loud)]
    top = max(SCREAM, float(np.percentile(even[loud != 0], 99)))
    for i in np.flatnonzero(even >= top - 1e-6):
        if out and i - out[-1][1] <= 4:
            out[-1][1] = i
        else:
            out.append([i, i])
    out = [x for x in out if x[1] - x[0] >= 3]
    for x in out:                                                       # to where it is quiet; it does not last longer than 1.5 s after the last voice in it
        a, b = max(0, x[0] - 15), min(len(real) - 1, x[1] + 15)
        while x[0] > a and real[x[0] - 1] >= LOUD:
            x[0] -= 1
        while x[1] < b and real[x[1] + 1] >= LOUD:
            x[1] += 1
    return [(i / 10, (j + 1) / 10) for i, j in out]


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
