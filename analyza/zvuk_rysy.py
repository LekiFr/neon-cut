"""Zvukové rysy po 10 s pro učení výběru (rank_uceni.py): barva zvuku, výška hlasu, tempo řeči. Uloží se do data/analyza/pary/rysy,
hotové se přeskočí.    python analyza/zvuk_rysy.py [díl počet_dílů]"""
import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
from neon5.paths import ffmpeg

P, SR, WIN, BANDS = Path("data/analyza/pary"), 16000, 10, 20


def mel():
    f = np.fft.rfftfreq(512, 1 / SR)
    m = lambda x: 2595 * np.log10(1 + x / 700)
    e = np.linspace(m(80), m(7600), BANDS + 2)
    return np.array([np.clip(np.minimum((m(f) - a) / (b - a), (c - m(f)) / (c - b)), 0, None) for a, b, c in zip(e, e[1:], e[2:])]).T


M = mel()


def window(x):
    """Jeden desetisekundový kus → řádek rysů."""
    k = np.lib.stride_tricks.sliding_window_view(x, 512)[::256] * np.hanning(512)
    S = np.abs(np.fft.rfft(k)) ** 2
    L = 10 * np.log10(S @ M + 1e-7)
    e = L.mean(1)
    loud = e > np.median(e)
    # výška hlasu: autokorelace hlasitých okének, 80–500 Hz
    A = np.fft.irfft(S[loud], axis=1)[:, :256]
    A /= A[:, :1] + 1e-9
    lag = A[:, 32:200]
    v, top = lag.max(1), lag.argmax(1) + 32
    ok = v > 0.4
    f0 = SR / top[ok] if ok.sum() > 8 else np.array([0.0])
    # kolísání hlasitosti 2–8× za sekundu = slabiky
    q = np.abs(np.fft.rfft((e - e.mean()) * np.hanning(len(e)))) ** 2
    hz = np.fft.rfftfreq(len(e), 256 / SR)
    flux = np.clip(np.diff(L, axis=0), 0, None).mean(1)
    cen = (S @ np.fft.rfftfreq(512, 1 / SR)) / (S.sum(1) + 1e-9)
    return np.r_[L.mean(0), np.percentile(L, 90, axis=0), L.std(0), ok.mean(), np.median(f0), np.percentile(f0, 90), f0.std(), v.mean(),
                 q[(hz >= 2) & (hz < 8)].sum() / (q[hz > 0.2].sum() + 1e-9), flux.mean(), np.percentile(flux, 95), cen.mean(), cen.std()]


def features(path):
    p = subprocess.Popen([str(ffmpeg()), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], stdout=subprocess.PIPE)
    out, size = [], SR * WIN * 2
    while len(b := p.stdout.read(size)) == size:
        out.append(window(np.frombuffer(b, np.int16).astype(np.float32) / 32768))
    p.wait()
    return np.array(out, np.float32)


if __name__ == "__main__":                       # argumenty: díl, počet dílů (víc oken naráz); běží s nejnižší prioritou
    k, n = map(int, sys.argv[1:3]) if len(sys.argv) > 2 else (0, 1)
    k32 = ctypes.windll.kernel32
    k32.SetPriorityClass(ctypes.c_void_p(k32.GetCurrentProcess()), 0x40)
    (P / "rysy").mkdir(exist_ok=True)
    ids = sorted({json.loads(f.read_text(encoding="utf-8"))["pair"]["stream"]["id"] for f in (P / "zarovnani").glob("*.json")})
    for i in ids[k::n]:
        a, f = next(iter((P / "audio").glob(i + ".*")), None), P / "rysy" / (i + ".npy")
        if not a or f.exists():
            continue
        t = time.time()
        x = features(a)
        np.save(f, x)
        print(i, x.shape, round(time.time() - t), "s", flush=True)
