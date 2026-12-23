"""Scény z učicích streamů (slova z automatických titulků) a kolik z každé člověk ve videu nechal. Měřicí dvojice tu nikdy nejsou.

    python analyza/sceny_sada.py            postaví data/analyza/pary/sceny.json"""
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent)]
from rank_uceni import P, fit, pair
from titulky import OUT, streams
from neon5 import ff
from neon5.brain import rank, scenes, sound

SADA = P / "sceny.json"


def words(f):
    """Slova titulků jako z přepisu: {w, s, e, p}; [laughter] a značky mluvčích pryč."""
    out = []
    for e in json.loads(f.read_text(encoding="utf-8"))["events"]:
        for g in e.get("segs", []):
            w = re.sub(r"\[.*?\]|>>", "", g["utf8"].replace("\xa0", " ")).strip()
            if w:
                out.append({"w": w, "s": (e["tStartMs"] + g.get("tOffsetMs", 0)) / 1000, "p": 0.9})
    out.sort(key=lambda w: w["s"])
    for a, b in zip(out, out[1:] + [{"s": 1e9}]):
        a["e"] = round(min(b["s"], a["s"] + 0.12 + 0.065 * len(a["w"])), 3)         # titulky znají jen začátek slova
    return out


def human(sid, n):
    m = np.zeros(n, bool)
    for f in (P / "zarovnani").glob("*.json"):
        d = pair(f)
        if d["pair"]["stream"]["id"] == sid:
            for s in d["segments"]:
                m[int(s["v_start"] * 10):int(s["v_end"] * 10)] = 1
    return m


def text_row(us, s):
    """Co jde poznat ze slov bez AI a bez ohledu na jazyk."""
    ws = [scenes.plain(w["w"]) for u in us for w in u["words"]]
    d, n = max(0.5, s["e"] - s["s"]), max(1, len(ws))
    said = sum(w["e"] - w["s"] for u in us for w in u["words"])
    return {"delka": np.log(d), "tempo": n / d, "mluvi": said / d, "vet": len(us) / d, "slov_na_vetu": n / max(1, len(us)), "otazky": sum("?" in u["text"] for u in us) / len(us),
            "vykriky": sum("!" in u["text"] for u in us) / len(us), "opak": 1 - len(set(ws)) / n, "vzruch": max(u["exc"] for u in us), "vzruch_prumer": float(np.mean([u["exc"] for u in us])),
            "rany": np.log1p(sum(u["hits"] for u in us)), "silna": np.mean([u["strong"] for u in us]), "vypln": np.mean([u["filler"] for u in us])}


def one(sid):
    """Scény a věty jednoho streamu bez živosti; uloží se, podruhé je to hned."""
    f = P / "scene" / f"{sid}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    c, a = next(iter(OUT.glob(sid + ".*orig*")), None), next(iter((P / "audio").glob(sid + ".*")), None)
    if not c or not a:
        return None
    env, ws = ff.envelope(a), words(c)
    h, us, ss = human(sid, len(env) // 10 + 20), *scenes.build("t", ws, sound.analyze(a, ws))
    by, dur = {u["id"]: u for u in us}, len(env) / 100
    at = lambda x, y: round(float(h[int(x * 10):int(y * 10) + 1].mean()), 3)
    rows = [{"id": s["id"], "s": s["s"], "e": s["e"], "text": scenes.as_text([by[k] for k in s["units"]]), "heur": s["heur"], "pos": s["s"] / dur, "premise": s["premise"],
             "row": {k: round(float(v), 4) for k, v in text_row([by[k] for k in s["units"]], s).items()}, "keep": at(s["s"], s["e"]),
             "vety": [[by[k]["s"], by[k]["e"], by[k]["heur"], at(by[k]["s"], by[k]["e"])] for k in s["units"]]}
            for s in ss if s["kind"] == "talk" and s["e"] - s["s"] > 1.5]
    d = {"stream": sid, "delka": dur, "nechal": round(float(h.mean()), 3), "X": rank.features(env).round(4).tolist(), "h10": h[:len(env) // 1000 * 100].reshape(-1, 100).mean(1).round(3).tolist(),
         "scenes": rows}
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def build():
    """Všechny streamy, co mají titulky; živost každého z vah, které ho neviděly."""
    with ProcessPoolExecutor(4) as ex:
        D = [d for d in ex.map(one, streams()) if d]
    F = [(np.array(d["X"]), np.array(d["h10"])) for d in D]
    for i, d in enumerate(D):
        d["live10"] = rank._order(F[i][0] @ fit(F[:i] + F[i + 1:])).round(4).tolist()
        for s in d["scenes"]:
            s["live"] = rank.at(np.array(d["live10"]), s["s"], s["e"])
        del d["X"]
    SADA.write_text(json.dumps(D, ensure_ascii=False), encoding="utf-8")
    print(len(D), "streamů,", sum(len(d["scenes"]) for d in D), "scén; člověk nechal", f"{np.mean([d['nechal'] for d in D]):.0%}")
    return D


if __name__ == "__main__":
    build()
