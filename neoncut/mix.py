"""Audio mix (48 kHz stereo float32): dialogue with micro-crossfades, slow-mo audio, SFX aligned to their
peaks, music beds ducked under speech. Loudness (-14 LUFS) is set in the final mux."""
import numpy as np

from . import media
from .config import FPS, SR


def _tempo(speed):
    f, s = [], speed
    while s < 0.5:
        f.append("atempo=0.5"); s /= 0.5
    f.append(f"atempo={s:.4f}")
    return ",".join(f)


def drop(gain_db, t, db):
    """The music stops before a punchline and comes back after the laugh (gain_db: 10 ms steps, edited in place):
    fade out 0.45–0.2 s before the line, silent until 0.6 s after it, back by 1.4 s."""
    pts = np.array([t - 0.45, t - 0.2, t + 0.6, t + 1.4]) * 100
    i0, i1 = max(0, int(pts[0])), min(len(gain_db), int(pts[3]) + 1)
    if i1 > i0:
        gain_db[i0:i1] += np.interp(np.arange(i0, i1), pts, [0, db, db, 0])


def mix(tl, takes, out_path, project):
    takes = {t["id"]: t for t in takes}
    n = int(tl["frames"] / FPS * SR) + SR
    buf = np.zeros((n, 2), np.float32)
    voice = np.zeros(n, np.float32)
    fade = int(0.008 * SR)
    for k, c in enumerate(tl["clips"]):
        if k % 20 == 0:
            project.progress("mix", 0.6 * k / len(tl["clips"]), "Dialog")
        i0 = int(c["start"] / FPS * SR)
        want = int(c["frames"] / FPS * SR)
        if c["kind"] == "freeze":
            continue
        af = None
        if c["speed"] != 1:
            af = _tempo(c["speed"]) + ",lowpass=f=2800"
        a = media.read_audio(c.get("path") or takes[c["take"]]["path"], sr=SR, ch=2, start=c["src_in"],
                             dur=c["src_out"] - c["src_in"], af=af)
        if not len(a):
            continue
        a = a[:want]
        if c["speed"] != 1:
            a *= 0.7
        m = min(fade, len(a) // 2)
        if m:
            r = np.linspace(0, 1, m, dtype=np.float32)[:, None]
            a[:m] *= r
            a[-m:] *= r[::-1]
        e = min(n, i0 + len(a))
        buf[i0:e] += a[: e - i0]
        if c["speed"] == 1:
            voice[i0:e] += np.abs(a[: e - i0]).mean(1)
    # music, ducked by the dialogue envelope (attack 60 ms, release 400 ms)
    if tl["music"]:
        project.progress("mix", 0.65, "Hudba")
        hop = SR // 100
        v = voice[: n // hop * hop].reshape(-1, hop).mean(1)
        speech = (20 * np.log10(v + 1e-6) > -42).astype(np.float32)
        duck = np.zeros_like(speech)
        g = 0.0
        for i, x in enumerate(speech):
            g += (x - g) * (0.17 if x > g else 0.025)
            duck[i] = g
        mm = tl.get("music_mix") or {}                  # the producer's levels; older cuts: the same values as before
        base, under = mm.get("base_db", -12.0), mm.get("speech_db", -25.0)
        gain_db = base + (under - base) * duck          # music −12 dB in action, −25 dB under speech (user: was too loud)
        for e in tl["sfx"]:                             # a meme with its own sound / WASTED: the music steps aside
            if e["kind"] in ("vmeme", "fxmeme"):
                i0, i1 = int(e["t"] * 100), int((e["t"] + e.get("dur", 2)) * 100)
                lo, hi = max(0, i0 - 8), min(len(gain_db), i1)
                if hi > lo:
                    idx = np.arange(lo, hi)
                    gain_db[lo:hi] += mm.get("meme_db", -14.0) * np.clip(np.minimum(idx - (i0 - 8), i1 - idx) / 8, 0, 1)   # 80 ms ramps
        for x in mm.get("drops", []):
            drop(gain_db, x["t"], x["db"])
        for m in tl["music"]:
            a0, a1 = int(m["start"] * SR), min(n, int(m["end"] * SR))
            need = (a1 - a0) / SR
            a = media.read_audio(m["path"], sr=SR, ch=2, start=m["offset"], dur=need + 0.1)
            if not len(a):
                continue
            while len(a) < a1 - a0:                     # loop short tracks
                a = np.concatenate([a, a])
            a = a[: a1 - a0]
            rms = float(np.sqrt((a * a).mean()) + 1e-6)
            a *= 0.1 / rms                              # same base level for every track
            f = min(int(0.6 * SR), len(a) // 3)
            a[:f] *= np.linspace(0, 1, f, dtype=np.float32)[:, None]
            a[-f:] *= np.linspace(1, 0, f, dtype=np.float32)[:, None]
            gi = np.repeat(gain_db[a0 // hop: a0 // hop + (len(a) + hop - 1) // hop], hop)[: len(a)]
            if len(gi) < len(a):
                gi = np.pad(gi, (0, len(a) - len(gi)), constant_values=-12)
            buf[a0:a0 + len(a)] += a * (10 ** (gi / 20))[:, None]
    # SFX: impacts/whooshes peak exactly on the cue, pops start on it
    project.progress("mix", 0.85, "Zvukové efekty")
    cache = {}
    for e in tl["sfx"]:
        ck = (e["path"], e.get("dur", 4), e.get("off", 0))
        if ck not in cache:
            cache[ck] = media.read_audio(e["path"], sr=SR, ch=2, start=e.get("off", 0), dur=e.get("dur", 4))
            m = min(int(0.15 * SR), len(cache[ck]) // 2)          # video memes are cut: no click at the end
            if m:
                cache[ck][-m:] *= np.linspace(1, 0, m, dtype=np.float32)[:, None]
        a = cache[ck]
        if not len(a):
            continue
        # level by loudness, not by peak: a peak-normalised "earrape" file is many times louder than a whoosh
        pk, loud = float(np.abs(a).max()) + 1e-6, a[np.abs(a).max(1) > 0.01]
        rms = float(np.sqrt((loud * loud).mean())) + 1e-6 if len(loud) else pk
        a = a * min(10 ** ((e["gain"] - 11) / 20) / rms, 10 ** (e["gain"] / 20) / pk)
        pk = int(np.argmax(np.abs(a).mean(1))) if e["kind"] in ("impact", "whoosh", "meme") else 0
        i0 = int(e["t"] * SR) - pk
        s0 = max(0, -i0)
        i0 = max(0, i0)
        end = min(n, i0 + len(a) - s0)
        buf[i0:end] += a[s0:s0 + end - i0]
    np.clip(buf, -1, 1, out=buf)
    buf.tofile(out_path)
    return {"samples": n}


if __name__ == "__main__":       # self-check of the music drop
    g = np.full(1000, -12.0)
    drop(g, 5.0, -40)
    assert g[450] == -12 and g[480] == -52 and g[520] == -52 and g[560] == -52 and g[641] == -12
    assert -52 < g[470] < -12 and -52 < g[600] < -12               # ramps, no clicks
    drop(g, 0.1, -40)                                                # at the very start: clipped, no error
    print("mix drop ok")
