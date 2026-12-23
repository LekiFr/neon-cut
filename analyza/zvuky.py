"""Co je v nahrávce slyšet (smích, křik, hudba, výbuchy…): YAMNet od Googlu (Apache 2.0, 16 MB, offline) na streamech z dvojic.
Ke každým 2 s záznamu uloží 521 pravděpodobností zvuků a 1024 čísel, kterými si model zvuk popisuje.

    python analyza/zvuky.py 2        2 = kolik streamů najednou (asi 1,5 min na dvouhodinový stream)"""
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent)]
from neon5.paths import NO_WINDOW, ffmpeg

P, MODEL = Path("data/analyza/pary"), Path("data/analyza/yamnet/yamnet.onnx")
OUT, SR, HOP, PIECE = P / "zvuky", 16000, 7680, 125          # kus = 125 oken po 0,48 s = 60 s


def hear(path):
    """(n × 521, n × 1024) na 2 s = průměr čtyř oken po 0,48 s (1,92 s); čte se proudem, takže hodiny zvuku nezaberou paměť."""
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = 1
    s = ort.InferenceSession(str(MODEL), o, providers=["CPUExecutionProvider"])
    p = subprocess.Popen([ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], stdout=subprocess.PIPE, creationflags=NO_WINDOW)
    size, tail, A, B = HOP * PIECE, np.zeros(0, np.float32), [], []
    while True:
        b = p.stdout.read((size + HOP - len(tail)) * 4)                      # o půl okna víc, ať poslední okno kusu není uříznuté
        x = np.r_[tail, np.frombuffer(b[:len(b) // 4 * 4], np.float32)]
        if len(x) < HOP * 2:
            break
        y, e = s.run(["output_0", "output_1"], {"waveform": x})
        A.append(y[:PIECE])
        B.append(e[:PIECE])
        tail = x[size:]
        if len(b) < 4:
            break
    p.stdout.close()
    p.wait()
    A, B = np.concatenate(A), np.concatenate(B)
    n = len(A) // 4 * 4
    return A[:n].reshape(-1, 4, A.shape[1]).mean(1), B[:n].reshape(-1, 4, B.shape[1]).mean(1)


def one(sid):
    f = OUT / f"{sid}.npz"
    a = next(iter((P / "audio").glob(sid + ".*")), None)
    if f.exists() or not a:
        return sid, "hotovo" if a else "chybí zvuk"
    y, e = hear(a)
    part = f.with_suffix(".part.npz")
    np.savez(part, y=y.astype(np.float16), e=e.astype(np.float16))
    part.replace(f)
    return sid, len(y)


def ids():
    """Učicí streamy; SMii7Y první. Tři měřicí tu nikdy nejsou."""
    from rank_uceni import MERENI, pair
    got = [pair(f)["pair"] for f in sorted((P / "zarovnani").glob("*.json"))]
    blocked = {p["stream"]["id"] for p in got if p["video"]["id"] in MERENI}
    return [i for _, i in sorted({(p["tvurce"] != "Vinesauce", p["stream"]["id"]) for p in got if p["stream"]["id"] not in blocked})]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(exist_ok=True)
    todo = ids()
    print(len(todo), "streamů")
    with ProcessPoolExecutor(int(sys.argv[1]) if len(sys.argv) > 1 else 2) as ex:
        for k, r in enumerate(ex.map(one, todo)):
            print(k + 1, *r, flush=True)
