"""Audio understanding without speech: hits (shots/explosions), action bursts, excitement, music beats."""
import json

import numpy as np

from . import media


def analyze(path, words):
    """Per-take sound map (cached): env 100 Hz, hits, action windows, voice excitement 10 Hz."""
    cp = media.cache_path(path, "sound2.json")
    env = media.envelope(path)
    if cp.exists():
        d = json.loads(cp.read_text())
        d["env"] = env
        return d
    n = len(env)
    sm = np.convolve(env, np.ones(15) / 15, mode="same")
    med = float(np.median(sm))
    sd = float(np.std(sm)) + 1.0
    # hits: sharp rise (≥ 9 dB in 40 ms) to a loud local peak
    rise = env[4:] - env[:-4]
    hits, last = [], -1000
    for k in np.where(rise > 9)[0]:
        i = k + 4
        if i - last < 25:
            continue
        pk = i + int(np.argmax(env[i:i + 10]))
        z = (env[pk] - med) / sd
        if z > 1.2:
            hits.append([round(pk / 100, 2), round(float(z), 2)])
            last = pk
    # speech activity from words (to tell game action from talking)
    talk = np.zeros(n, bool)
    for w in words:
        talk[int(w["s"] * 100):int(w["e"] * 100) + 1] = True
    # action windows: ≥ 3 hits within 4 s, mostly outside speech
    action, ht = [], np.array([h[0] for h in hits]) if hits else np.zeros(0)
    i = 0
    while i < len(ht):
        j = i
        while j + 1 < len(ht) and ht[j + 1] - ht[j] < 1.6:
            j += 1
        if j - i >= 2:
            s, e = ht[i] - 0.4, ht[j] + 0.8
            quiet = 1 - talk[int(s * 100):int(e * 100)].mean() if e > s else 0
            action.append([round(s, 2), round(e, 2), round(float((j - i + 1) * (0.5 + quiet)), 2)])
        i = j + 1
    # voice excitement 10 Hz: loudness of speech relative to the speaker's normal level
    ten = sm[: n // 10 * 10].reshape(-1, 10).mean(1)
    talk10 = talk[: n // 10 * 10].reshape(-1, 10).mean(1) > 0.3
    base = float(np.median(ten[talk10])) if talk10.any() else med
    exc = np.clip((ten - base) / 8, -1, 3) * talk10
    d = {"hits": hits, "action": action, "excite": np.round(exc, 2).tolist(), "base_db": round(base, 1)}
    cp.write_text(json.dumps(d))
    d["env"] = env
    return d


def beats(path):
    """BPM + beat times of a music file (onset autocorrelation), cached."""
    cp = media.cache_path(path, "beats.json")
    if cp.exists():
        return json.loads(cp.read_text())
    a = media.read_audio(path, sr=11025, dur=240)
    res = {"bpm": 0.0, "first": 0.0, "rms_db": -60.0, "dur": media.probe(path)["duration"]}
    if len(a) > 11025 * 5:
        hop = 256
        nfr = len(a) // hop
        fr = a[: nfr * hop].reshape(nfr, hop)
        e = np.log1p(np.abs(np.fft.rfft(fr * np.hanning(hop), axis=1)))
        flux = np.maximum(0, np.diff(e, axis=0)).sum(1)
        flux = (flux - flux.mean()) / (flux.std() + 1e-6)
        fps = 11025 / hop
        ac = np.correlate(flux, flux, "full")[len(flux) - 1:]
        lo, hi = int(fps * 60 / 180), int(fps * 60 / 70)
        lag = lo + int(np.argmax(ac[lo:hi]))
        bpm = 60 * fps / lag
        phase = int(np.argmax([flux[p::lag].sum() for p in range(lag)]))
        res.update(bpm=round(bpm, 1), first=round(phase / fps, 3), rms_db=round(float(20 * np.log10(np.sqrt((a * a).mean()) + 1e-9)), 1))
    cp.write_text(json.dumps(res))
    return res


def character(path):
    """How a music track actually sounds (cached): energy 0–1 (loudness × density of hits), brightness 0–1,
    tempo. Used to put a calm track under talk and a driving one under a fight, whatever folder it sits in."""
    cp = media.cache_path(path, "music3.json")
    if cp.exists():
        return json.loads(cp.read_text())
    a = media.read_audio(path, sr=11025, start=20, dur=60)            # skip the intro
    if len(a) < 11025 * 10:
        a = media.read_audio(path, sr=11025, dur=60)
    res = {"energy": 0.5, "bright": 0.5, "bpm": 0.0}
    if len(a) > 11025 * 5:
        hop = 512
        n = len(a) // hop
        fr = a[: n * hop].reshape(n, hop)
        spec = np.abs(np.fft.rfft(fr * np.hanning(hop), axis=1))
        flux = np.maximum(0, np.diff(np.log1p(spec), axis=0)).sum(1)
        onsets = float(np.mean(flux > flux.mean() + flux.std()))        # share of frames with a hit
        rms = float(20 * np.log10(np.sqrt((a * a).mean()) + 1e-9))
        freqs = np.fft.rfftfreq(hop, 1 / 11025)
        cent = float((spec * freqs).sum() / (spec.sum() + 1e-9))
        dyn = float(np.percentile(np.abs(a), 95) / (np.sqrt((a * a).mean()) + 1e-9))   # crest: soft piano is high
        res = {"energy": round(float(np.clip(0.5 * np.clip((rms + 30) / 20, 0, 1) + 0.5 * np.clip(onsets / 0.12, 0, 1)
                                             - 0.1 * np.clip(dyn - 3, 0, 2), 0, 1)), 3),
               "drive": round(rms / 10 + onsets * 25 - dyn * 0.3, 3),        # unclipped: ranked inside the library
               "bright": round(float(np.clip((cent - 800) / 1800, 0, 1)), 3),
               "bpm": beats(path).get("bpm", 0.0)}
    cp.write_text(json.dumps(res))
    return res
