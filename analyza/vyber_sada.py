"""Celý výběr a střih pětky (bez AI) na učicích streamech SMii7Y proti tomu, co ve videu nechal člověk. Tady se smí ladit;
tři měřicí dvojice tu nikdy nejsou a slouží jen k závěrečnému změření (analyza/vyber_mereni.py).

    python analyza/vyber_sada.py            shoda (F1) při délce, jakou má lidské video, a při automatické délce"""
import copy
import os
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent)]
from rank_uceni import P, fit
from sceny_sada import human, words
from titulky import OUT, streams
from neon5 import ff, settings
from neon5.brain import choose, genre, rank, scenes, sound
from neon5.cut import cutter
from neon5.cut import timeline as T

STAV = P / "stav"
KIND = {"id": "komedie", "game": "", "sure": True, "why": "SMii7Y"}


def state(sid):
    """Slova a zvuk streamu z titulků; podruhé z disku."""
    f = STAV / f"{sid}.pkl"
    if f.exists():
        return pickle.loads(f.read_bytes())
    c, a = next(iter(OUT.glob(sid + ".*orig*")), None), next(iter((P / "audio").glob(sid + ".*")), None)
    if not c or not a:
        return None
    env, ws = ff.envelope(a), words(c)
    snd = sound.analyze(a, ws)
    d = {"sid": sid, "audio": str(a), "duration": len(env) / 100, "words": ws, "snd": snd, "h": human(sid, len(env) // 10 + 20), "X": rank.features(env)}
    STAV.mkdir(exist_ok=True)
    f.write_bytes(pickle.dumps(d))
    return d


def ready():
    return [s for s in streams() if (STAV / f"{s}.pkl").exists() or list(OUT.glob(s + ".*orig*")) and list((P / "audio").glob(s + ".*"))]


def h10(d):
    n = len(d["X"])
    return d["h"][:n * 100].reshape(n, 100).mean(1)


def f1(m, h):
    o = (m & h).sum()
    p, r = o / max(1, m.sum()), o / max(1, h.sum())
    return 2 * p * r / max(1e-9, p + r), p, r


MODS = {"choose": choose, "scenes": scenes, "cutter": cutter}
WAS = {}


def patch(over):
    """over s klíči "modul.KONSTANTA" přepíše konstantu jen pro tenhle běh; vrátí zbytek (styl)."""
    for (m, k), v in WAS.items():
        setattr(MODS[m], k, v)
    for x in [x for x in over if "." in x]:
        m, k = x.split(".")
        WAS.setdefault((m, k), getattr(MODS[m], k))
        setattr(MODS[m], k, over[x])
    return {k: v for k, v in over.items() if "." not in k}


def moments(m):
    """(počet, medián délky v s) souvislých míst záznamu: kusy s mezerou do 20 s jsou pro diváka jedna situace."""
    i = np.flatnonzero(m)
    if not len(i):
        return 0, 0.0
    cut = np.flatnonzero(np.diff(i) > 200)
    a, b = i[np.r_[0, cut + 1]], i[np.r_[cut, len(i) - 1]]
    return len(a), float(np.median(b - a + 1)) / 10


def one(args):
    """(F1, přesnost, úplnost, délka, délka člověka, záběrů, situací, délka situace, totéž u člověka); live = živost z vah, které stream neviděly."""
    sid, live, opts, over = args
    d, over = state(sid), patch(over)
    us, ss = scenes.build("t", copy.deepcopy(d["words"]), d["snd"])
    hm = d["h"].sum() / 600
    o = {**settings.DEFAULTS, **opts}
    if o["target_minutes"] == "člověk":
        o["target_minutes"] = hm
    env = ff.envelope(d["audio"])
    ss = scenes.enliven(ss, "t", live, d["duration"])
    sty = {**genre.apply(settings.style(o), KIND), **over}
    choose.choose(ss, us, {}, o, sty)
    take = {"id": "t", "path": d["audio"], "duration": d["duration"], "name": sid}
    tl = T.empty()
    cutter.Cutter(tl, [take], us, {"t": env}, {"t": d["snd"]}, sty, True).run([s for s in ss if s["selected"]], None)
    m = np.zeros(len(d["h"]), bool)
    for c in tl["clips"]:
        m[int(c["src_in"] * 10):int(c["src_out"] * 10)] = 1
    return (*f1(m, d["h"]), T.seconds(tl) / 60, hm, len(tl["clips"]), *moments(m), *moments(d["h"]))


def lively(ids):
    """Živost každého streamu z vah naučených na ostatních."""
    F = [(d["X"], h10(d)) for d in map(state, ids)]
    return {s: rank._order(F[i][0] @ fit(F[:i] + F[i + 1:])) for i, s in enumerate(ids)}


def score(ex, ids, live, over={}, **opts):
    return np.array(list(ex.map(one, [(s, live[s], opts, over) for s in ids])))


def show(name, r, base=None):
    better = f"  lepší u {(r[:, 0] > base[:, 0]).sum()} z {len(r)}" if base is not None else ""
    print(f"{name:34} F1 {r[:, 0].mean():.3f}  přesnost {r[:, 1].mean():.2f}  úplnost {r[:, 2].mean():.2f}  délka {r[:, 3].mean():.1f} (člověk {r[:, 4].mean():.1f}) min, záběrů {r[:, 5].mean():.0f}, "
          f"situací {r[:, 6].mean():.0f} po {r[:, 7].mean():.0f} s (člověk {r[:, 8].mean():.0f} po {r[:, 9].mean():.0f} s){better}", flush=True)
    return r


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    with ProcessPoolExecutor(int(os.environ.get("JADER", 4))) as ex:
        ids = ready()
        list(ex.map(state, ids))
        live = lively(ids)
        print(len(ids), "učicích streamů")
        show("délka člověka", score(ex, ids, live, target_minutes="člověk"))
        show("automatická délka", score(ex, ids, live, target_minutes=0))
