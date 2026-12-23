"""How many effects a style puts in: cuts a COPY of a project without render and counts them.
    python analyza/efekty.py <project> [style] [channel]"""
import shutil
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).parent)]
from neoncut import ai, pipeline                                   # noqa: E402
from regrese import copy                                           # noqa: E402


def count(tl):
    cl = tl["clips"]
    m = tl["frames"] / 30 / 60
    n = {"zoomy": sum(len(c["motion"].get("punch", [])) for c in cl), "otresy": sum(len(c["motion"].get("shake", [])) for c in cl),
         "prechody": sum(bool(c["motion"].get("trans")) for c in cl), "memy": len(tl["overlays"]), "zvuky": len(tl["sfx"])}
    return {"minut": round(m, 1), "strihu": len(cl), **n, "za_minutu": {k: round(v / m, 2) for k, v in n.items()}}


def measure(pid, style="dynamic", channel="", minutes=0):
    ai.available = lambda: False                                    # what the AI saw is cached in the project
    pipeline._render = lambda *a, **k: None
    p = copy(pid)
    try:
        p.state["options"].update(style=style, channel=channel, target_minutes=float(minutes), refs=["", "", ""])
        pipeline.reselect(p)
        pipeline.edit(p, preview=True)
        return count(p.state["timeline"])
    finally:
        shutil.rmtree(p.dir, ignore_errors=True)


def brain():
    """The creative brain against the human editor on two streams (F1 of the kept seconds; before 22. 12.: 0.33 and 0.29)."""
    import pary_neoncut
    out = []
    for pid, vid, least in (("vyzkum-HwUpfhjs8bM", "GkmRKFtNddA", 0.46), ("vyzkum-JTDj8AqltfQ", "_00qdY-e-iw", 0.32)):
        ai.available = lambda: False
        pipeline._render = lambda *a, **k: None
        try:
            p = copy(pid)
        except FileNotFoundError:                                   # no paired human cut on this PC
            continue
        try:
            p.state["options"].update(style="dynamic", channel="", target_minutes=0, refs=["", "", ""])
            pipeline.reselect(p)
            pipeline.edit(p, preview=True)
            p.save()
            a, b = (pary_neoncut.compare(p.id, vid)["shoda"][k] for k in ("presnost", "uplnost"))
        finally:
            shutil.rmtree(p.dir, ignore_errors=True)
        f1 = 2 * a * b / (a + b)
        out.append((f"mozek: Dynamický se shodne s lidským střihačem ({vid}: F1 {f1:.2f}, nejmíň {least})", f1 >= least))
    return out


def checks():
    """Beta tester, 21. 12.: Dynamic put in far too many effects (81 zooms, 67 shakes, 111 transitions)."""
    from creative.channels import knobs, library
    from creative.producer import strongest
    from neoncut.config import STYLES
    st = STYLES["dynamic"]
    loud = [(6 + i % 13, i * 2.0, i) for i in range(600)]            # 20 minutes of shooting: a hit every 2 s
    r = measure("20261212-174849", minutes=20)
    print("   ", r)
    m = r["za_minutu"]
    from neoncut import story
    late = story._late([{"id": i, "take": "t", "s": i * 60, "e": i * 60 + 60} for i in range(10)])
    return [
        ("mozek 22. 12.: začátek záznamu má malé plus, konec malé minus (46 z 53 lidských sestřihů)",
         late[0] < 0 < late[9] and abs(late[0]) <= 0.05 and abs(late[9]) <= 0.05),
        ("Dynamický: 20 min střelby = nejvýš 8 otřesů, a to ty nejsilnější (dřív každá rána)",
         0 < len(strongest(loud, st["shake_per_min"], 20)) <= 8 and all(6 + i % 13 >= 17 for i in strongest(loud, st["shake_per_min"], 20))),
        ("Dynamický: normální gameplay – nejvýš 3,5 zoomu, 0,5 otřesu, 1,2 přechodu a 5 zvuků za minutu",
         m["zoomy"] <= 3.5 and m["otresy"] <= 0.5 and m["prechody"] <= 1.2 and m["zvuky"] <= 5),
        ("Dynamický: zadaných 20 minut dá video 17–23 min", 17 <= r["minut"] <= 23),
        ("styly kanálů: limity obecného stylu na otřesy a přechody neplatí",
         all(knobs(st, n)["trans_per_min"] is None and knobs(st, n)["shake_per_min"] is None for n in library())),
    ]


if __name__ == "__main__":
    print(measure(*sys.argv[1:]))
