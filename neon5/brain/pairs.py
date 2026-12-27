"""A webcam recorded into a file of its own: which game it belongs to and how much sooner or later it was started. Nobody is asked anything."""
import re
import shutil
from pathlib import Path

import numpy as np

from .. import ff
from ..paths import replace, write_json
from . import picture, speech

# An editor had the folders "Webka" and "Gameplay": the program showed first the one and then the other. Measured on two games and a webcam in a dark room:
# a big face in 0.94 of the moments of the webcam and in none of the games, the picture changes by 4 shades there and by 37 and 41 in a game.
FACE, STILL = 0.5, 14.0
NAMED = re.compile(r"web\W?(cam|k[auyo])|(?<![a-z])(face\W?)?cam(era)?(?![a-z])|kamer", re.I)
SR, STEP = 8000, 0.01
SURE, ALONE = 8.0, 1.5                          # × the usual noise that the same sound must stand out by, and × the next best place
SHARE, TOGETHER = 0.8, 1.5                      # without sound: how much of the shorter one must lie in the other by the times of the files; s of difference of two recordings started by one button


def look(path):
    """[share of the moments with a face as big as a webcam has, how much the calmer half of the picture changes]"""
    got = ff.known(path, "look1.json")
    if not got:
        dur, find, big, small = ff.probe(path)["duration"], picture.FACES.exists() and picture.faces(640, 360), [], []
        for t in np.linspace(dur * 0.05, dur * 0.95, 16):
            im = picture.view(path, picture.WHOLE, t, 640, 360)
            if im is not None:
                fs = find.detect(im)[1] if find else None
                big.append(any(x[2] > 640 * 0.08 for x in (fs if fs is not None else [])))
                small.append(im[::10, ::10].mean(2))
        got = [round(float(np.mean(big or [0])), 2), round(float(np.median(np.std(small, 0))) if small else 99.0, 1)]
        write_json(ff.cached(path, "look1.json"), got)
    return got


def webcam(path):
    face, change = look(path)
    return face >= FACE and change < STILL or bool(NAMED.search(f"{Path(path).parent.name}/{Path(path).stem}")) and (face >= 0.2 or change < STILL)


def beat(path, start=0.0, dur=None, step=STEP):
    """How much louder the voices get from one moment to the next: alike in every recording of one room, whatever its microphone and loudness."""
    hop, out, end = round(SR * step), [], ff.probe(path)["duration"] if dur is None else start + dur
    for t in np.arange(start, end, 300.0):
        x = ff.audio(path, SR, t, min(300.0, end - t), af="highpass=f=300,lowpass=f=3400", only=speech.voice_tracks(path))
        out.append((x[:len(x) // hop * hop].reshape(-1, hop) ** 2).mean(1))
    e = np.concatenate(out or [np.zeros(1)])
    k = max(1, round(0.02 / step))                                  # 20 ms
    e = 10 * np.log10(np.convolve(e, np.ones(k) / k, "same") + 1e-7)
    return np.maximum(0, e[k:] - e[:-k])


def shift(a, b, step=STEP):
    """(s by which the clock of b is ahead of the clock of a, how much that place stands out, the next best one)"""
    if min(len(a), len(b)) * step < 20 or not a.any() or not b.any():
        return 0.0, 0.0, 0.0
    a, b = (np.clip((x - x.mean()) / (x.std() + 1e-9), -3, 3) for x in (a, b))
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    c, k = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n), np.arange(n)
    k[k >= len(b)] -= n
    both = np.minimum(len(a), len(b) - k) - np.maximum(0, -k)        # how long they lie over each other
    ok = both * step >= 20
    z = np.where(ok, c / np.sqrt(np.maximum(both, 1)), 0.0)
    z /= 1.4826 * np.median(np.abs(z[ok])) + 1e-9
    i = int(np.argmax(z))
    far = np.abs(k - k[i]) * step > 1
    return float(k[i] * step), float(z[i]), float(z[far & ok].max(initial=0.0))


def exact(game, cam, s):
    """(shift, rate): the time of the webcam is shift + rate × the time of the game. To a few ms, and two devices do not count seconds quite alike:
    over two hours it can be a quarter of one."""
    a, b = max(0.0, -s), min(ff.probe(game)["duration"], ff.probe(cam)["duration"] - s)
    at, off = [], []
    for t in np.linspace(a + 1, max(a + 1, b - 22), 14):
        x, y = beat(game, t, 20.0, 0.001), beat(cam, t + s - 0.25, 20.5, 0.001)
        if len(x) < 15000 or len(y) <= len(x):
            continue
        x, y = x - x.mean(), y - y.mean()
        c = np.correlate(y, x, "valid")
        c = np.convolve(c, np.ones(5) / 5, "same")
        i = int(np.argmax(c))
        if 5 < i < len(c) - 6 and c[i] > 0.2 * np.sqrt((x * x).sum() * (y[i:i + len(x)] ** 2).sum()):
            at.append(t)
            off.append(s - 0.25 + i / 1000)
    if len(at) < 4:
        return round(s if not at else float(np.median(off)), 3), 1.0
    at, off = np.array(at), np.array(off)
    slopes = [(off[j] - off[i]) / (at[j] - at[i]) for i in range(len(at)) for j in range(i + 1, len(at)) if at[j] - at[i] > 60]
    slope = float(np.median(slopes)) if slopes and b - a > 600 else 0.0
    slope = slope if abs(slope) < 1e-3 else 0.0                    # more is a mistake, not a clock
    return round(float(np.median(off - slope * at)), 3), round(1 + slope, 7)


def _by_time(game, cam):
    """(shift, how much of the shorter one lies in the other) without any sound: started by one button, else by when the files were finished."""
    g, c = (ff.probe(x)["duration"] for x in (game, cam))
    if abs(g - c) <= TOGETHER:
        return 0.0, 1.0
    if abs(Path(game).stat().st_mtime - Path(cam).stat().st_mtime) < 2:                     # copied together: the times say nothing any more
        return 0.0, 0.0
    s = (Path(game).stat().st_mtime - g) - (Path(cam).stat().st_mtime - c)
    return round(s, 1), (min(g, c - s) - max(0.0, -s)) / min(g, c)


def _talk(path):
    """Seconds of speech in four minutes taken from all over the recording."""
    dur = ff.probe(path)["duration"]
    return speech._talk_seconds(np.concatenate([ff.audio(path, speech.SR, t, 20.0) for t in np.linspace(0, max(0.0, dur - 20), 12)]))


def with_voice(game, cam, s, rate, folder):
    """A copy of the game's recording that has the voice from the webcam as one more sound track; the picture is not encoded again. shortcut: it takes as much
    of the disk as the recording itself, until every reader of sound can take it from another file."""
    out = Path(folder) / f"{Path(game).stem} s hlasem.mp4"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        need, free = Path(game).stat().st_size / 1e9 + 1, shutil.disk_usage(out.parent).free / 1e9
        if free < need:
            raise RuntimeError(f"Málo místa na disku: hlas je jen ve webce a záznam hry se kvůli němu musí zkopírovat, to potřebuje asi {need:.0f} GB, volných je {free:.0f} GB.")
        part, begin = out.with_suffix(".part.mp4"), f"atrim=start={s:.3f},asetpts=PTS-STARTPTS" if s > 0 else f"adelay={-1000 * s:.0f}:all=1"
        ff.run(["-i", game, "-i", cam, "-filter_complex", f"{ff.heard(cam, 1)}{begin}{f',atempo={rate:.7f}' if rate != 1 else ''},apad[v]", "-map", "0:v:0", "-map", "0:a?", "-map", "[v]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-t", ff.probe(game)["duration"], "-y", part])
        replace(part, out)
    return str(out)


def _split(videos):
    """Which of them are webcams when the user says that there are some: those that look most like one, up to the biggest step between two of them."""
    like = [100 * face - change for face, change in (look(v["path"]) for v in videos)]
    order = sorted(like)
    k = int(np.argmax(np.diff(order)))
    return [x > order[k] for x in like]


def join(videos, choice="auto", progress=lambda f, m: None, log=lambda m, level="info": None, folder=None):
    """The recordings of the game, each with its webcams: {…, "cams": [{path, shift, rate, duration, w, h}]}. Videos that are not both go through as they came.
    choice: what the user said about the camera ("full": there is none, "own": it has a file of its own, "auto": find out, else it is in the picture of the game).
    folder: for a copy of the game with the voice, when only the webcam has it."""
    if len(videos) < 2 or choice not in ("auto", "own", "full"):
        return videos
    kind = []
    for k, v in enumerate(videos):
        progress(0.4 * k / len(videos), f"Poznávám webku a hru: {v['name']}")
        kind.append(webcam(v["path"]))
    if choice == "own" and len(set(kind)) < 2:
        kind = _split(videos)
    cams, games = ([dict(v) for v, c in zip(videos, kind) if c == want] for want in (True, False))
    if not cams or not games:
        return videos
    if choice == "full":
        log(f"Bez kamery: {', '.join(c['name'] for c in cams)} nechávám stranou.")
        return [{**v, "id": f"t{i:02d}"} for i, v in enumerate(games)]
    lost, beats, mute = [], {}, lambda f: not ff.probe(f)["audio_streams"] or _talk(f) < 10
    for k, c in enumerate(cams):
        progress(0.4 + 0.6 * k / len(cams), f"Srovnávám webku se hrou: {c['name']}")
        v, hers, found = ff.probe(c["path"])["video"], beat(c["path"]) if ff.probe(c["path"])["audio_streams"] else np.zeros(0), []
        for g in games:
            if len(hers) and g["id"] not in beats:
                beats[g["id"]] = beat(g["path"]) if ff.probe(g["path"])["audio_streams"] else np.zeros(0)
            s, z, near = shift(beats[g["id"]], hers) if len(hers) else (0.0, 0.0, 0.0)
            if z >= SURE and z >= ALONE * near:
                found.append((g, *exact(g["path"], c["path"], s)))
        if not found:                                               # nobody speaks in one of them; people who say other things in each were not recorded at one time
            s, share, g = max(((*_by_time(g["path"], c["path"]), g) for g in games if not g.get("cams") and (choice == "own" or mute(c["path"]) or mute(g["path"]))),
                              key=lambda x: x[1], default=(0, 0, None))
            if g and choice == "own" and share < SHARE and len(cams) == len(games) == 1:          # he says that they belong together
                s, share = 0.0, 1.0
            if share >= SHARE:
                found.append((g, s, 1.0))
                log(f"Webka {c['name']} nemá se hrou společný zvuk. Srovnal jsem je podle času nahrání, může být o chvilku mimo.", "warn")
        for g, s, rate in found:
            g.setdefault("cams", []).append({"path": c["path"], "shift": s, "rate": rate, "duration": c["duration"], "w": v["w"], "h": v["h"]})
            log(f"Webka {c['name']} patří ke hře {g['name']}" + (f", začala o {abs(s):.1f} s ".replace(".", ",") + ("dřív." if s > 0 else "později.") if abs(s) >= 0.1 else ", začaly spolu."))
        if not found:
            lost.append(c)
    for g in games:
        c = next((c for c in g.get("cams", []) if folder and ff.probe(c["path"])["audio_streams"]), None)
        if c and _talk(g["path"]) < 0.15 * _talk(c["path"]):
            progress(1.0, "Přidávám ke hře hlas z webky")
            log(f"V záznamu {g['name']} není slyšet hlas, beru ho z webky.")
            g.update(path=with_voice(g["path"], c["path"], c["shift"], c["rate"], folder))
    apart = [c for c in lost if choice == "auto" and not NAMED.search(f"{Path(c['path']).parent.name}/{Path(c['path']).stem}")]          # only looks like one: he may just be talking there
    for c in lost:
        log(f"Ke které hře patří webka {c['name']}, se nedalo poznat, " + ("beru ji jako další část záznamu." if c in apart else "ve videu nebude.") +
            (" Jestli k sobě patří, vyber u kamery „Zvlášť“." if choice == "auto" else ""), "warn")
    order = {v["id"]: i for i, v in enumerate(videos)}
    return [{**v, "id": f"t{i:02d}"} for i, v in enumerate(sorted(games + apart, key=lambda v: order[v["id"]]))]
