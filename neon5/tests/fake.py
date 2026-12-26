"""A made-up recording, asset pack and scenes for the tests: no AI, no real footage."""
import atexit
import random
import shutil
import tempfile
from pathlib import Path

import numpy as np

from neon5 import ff, settings
from neon5.brain import scenes

DIR = Path(tempfile.mkdtemp(prefix="neon5_fake_"))
atexit.register(shutil.rmtree, DIR, ignore_errors=True)             # 80 MB a run: two hundred runs left 30 GB on the disk


def media():
    """(video 90 s with sound, folder of a small asset pack)"""
    v, pack = DIR / "hra.mp4", DIR / "pack"
    if not v.exists():
        ff.run(["-f", "lavfi", "-i", "testsrc2=s=640x360:r=30", "-f", "lavfi", "-i", "sine=f=300:r=48000", "-t", 90, "-c:v", "libx264",
                "-preset", "ultrafast", "-c:a", "aac", "-y", v])
        for sub, name, src, dur in (("sfx", "Whoosh 1.mp3", "anoisesrc=a=0.4", 0.6), ("sfx", "Impact hit.mp3", "sine=f=80", 0.8), ("sfx", "Pop.mp3", "sine=f=900", 0.2),
                                    ("sfx", "GTA Wasted.mp3", "sine=f=120", 2.0), ("sfx", "Bruh.mp3", "sine=f=200", 0.8), ("sfx", "Vine Boom.mp3", "sine=f=60", 0.9),
                                    ("Music/Funny", "Kevin MacLeod - Sneaky.mp3", "sine=f=440", 30), ("Music/Chill", "NCS lofi.mp3", "sine=f=220", 30),
                                    ("Music/Hype", "Epic hype trap.mp3", "sine=f=330", 30), ("Music/Tense", "Dark forest.mp3", "sine=f=110", 30)):
            (pack / sub).mkdir(parents=True, exist_ok=True)
            ff.run(["-f", "lavfi", "-i", src, "-t", dur, "-y", pack / sub / name])
        from PIL import Image
        Image.new("RGB", (400, 300), (200, 40, 40)).save(pack / "Surprised Koala.png")
        ff.run(["-f", "lavfi", "-i", "testsrc=s=320x240:r=30", "-f", "lavfi", "-i", "sine=f=500", "-t", 3, "-y", pack / "Facepalm meme.mp4"])
    return v, pack


def premiere(name, moves):
    """A file of Premiere presets of our own: moves = {preset: {parameter: [(second, value), …]}}, a value is "100." or "0.5:0.5"."""
    from neon5.cut.presets import TICK
    key = lambda t, v: f"{int(t * TICK)},{v},5,0,0,0.3,0,0.3,5,4,0,0,0,0"
    out, n = [], 0
    for preset, params in moves.items():
        n += 100
        out.append(f'<TreeItem ObjectID="{n}"><TreeItemBase><Name>{preset} [SOMEBODY]</Name></TreeItemBase><Data ObjectRef="{n + 1}"/></TreeItem>')
        out.append(f'<VideoFilterComponent ObjectID="{n + 1}"><MatchName>AE.ADBE Geometry2</MatchName>' + "".join(f'<Param ObjectRef="{n + 2 + i}"/>' for i in range(len(params))) + "</VideoFilterComponent>")
        out += [f'<PointComponentParam ObjectID="{n + 2 + i}"><Name>{p}</Name><IsTimeVarying>{str(len(ks) > 1).lower()}</IsTimeVarying><StartKeyframe>{key(*ks[0])}</StartKeyframe>'
                f'<Keyframes>{"".join(key(*k) + ";" for k in ks)}</Keyframes></PointComponentParam>' for i, (p, ks) in enumerate(params.items())]
    f = DIR / name
    f.write_text(f"<PremiereData>{''.join(out)}</PremiereData>", encoding="utf-8")
    return f


LINES = [(2, "Zdravím vás, dneska jdeme na bossa."), (8, "Kde je ten klíč?"), (11, "Jo, tady je, super."), (20, "Ty vole, co to bylo!"),
         (22.5, "Umřel jsem, no to snad ne."), (25, "Tohle prostě není možný, já to nechápu, vždyť jsem stál úplně jinde."), (40, "Tak jdeme znova na to."), (43, "Hele tohle je dobrý místo."), (60, "Zabil jsem ho, vyhráli jsme!"), (63.5, "To je síla kámo."), (75, "Tak zatím čau lidi.")]


def material():
    """(takes, units, scenes, sounds, envelopes)"""
    v, _ = media()
    words, rnd = [], random.Random(1)
    for t, line in LINES:
        for w in line.split():
            d = 0.12 + 0.03 * len(w)
            words.append({"w": w, "s": round(t, 3), "e": round(t + d, 3), "p": 0.9})
            t += d + 0.05 + 0.03 * rnd.random()
    env = np.full(9001, -50.0, np.float32)
    for w in words:
        env[int(w["s"] * 100):int(w["e"] * 100)] = -20
    snd = {"hits": [[20.5, 4.0], [30.0, 3.0], [30.8, 5.0], [31.5, 3.0], [61.0, 3.5]], "action": [[29.6, 32.3, 5.0]], "excite": [0.0] * 200 + [1.5] * 50 + [0.0] * 650}
    us, ss = scenes.build("t00", words, snd)
    take = {"id": "t00", "name": v.name, "path": str(v), "duration": 90.0, "layout": {"type": "full", "game": [0, 0, 1, 1], "cam": None, "game_name": "other"}}
    for u in us:
        u["selected"] = True
    for s in ss:
        s["selected"], s["title"] = True, s["title"] or s["text"][:20]
    return [take], us, ss, {"t00": snd}, {"t00": env}


def options(**kw):
    return {**settings.DEFAULTS, "encoder": "x264", **kw}
