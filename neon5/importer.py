"""A project of version 4 opened in version 5: always a copy, the old one is only read."""
from pathlib import Path

from . import ff, pipeline, settings
from .brain import picture, rank, scenes
from .brain.judge import PRIVATE_YES
from .cut import timeline as T
from .paths import OLD_PROJECTS, read_json
from .settings import FPS
from .store import Project

FEEL = ("id", "take", "s", "e", "words", "text", "conf", "exc", "hits", "strong", "filler", "heur", "story", "selected", "cut_why", "lapse", "gag", "events", "mention")


def _word(w):
    """Version 4 only noted that the map or the ammo he names can be seen; version 5 wants to know where."""
    return {**w, "hud": bool(w["hud"]) and next((list(xy) for rx, xy, _ in picture.HUD if rx.search(scenes.plain(w["w"]))), False)} if "hud" in w else w


def _units(old):
    out = []
    for u in old:
        x = {k: u[k] for k in FEEL if u.get(k) is not None}
        x.setdefault("selected", False)
        if u.get("gag_proc"):
            x["gag_why"] = u["gag_proc"]
        if u.get("words"):
            x["words"] = [_word(w) for w in u["words"]]
        if u.get("meme"):
            x["meme"] = {"key": u["meme"], "fit": u.get("meme_score", 0.5), "strength": u.get("meme_strength", 5.0), "still": u.get("meme_alt")}
        out.append(x)
    return out


def _scenes(old):
    out = []
    for s in old:
        x = {k: s.get(k) for k in ("id", "take", "kind", "s", "e", "units", "text", "score", "punch", "title", "premise", "selected")}
        x.update(selected=bool(s.get("selected")), why=s.get("brain") or "", death=bool(s.get("death")), needs=(s.get("critic") or {}).get("needs"))
        out.append(x)
    return out


def _private(old, units):
    """Private talk found by version 4 (one scene alone was no proof, two close together were) stays out here too."""
    f = [s for s in old if ((s.get("critic") or {}).get("private") or -99) >= PRIVATE_YES]
    ids = {i for s in f for x in f if x is not s and x["take"] == s["take"] and max(x["s"] - s["e"], s["s"] - x["e"]) <= 60 for i in s["units"]}
    for u in units:
        if u["id"] in ids:
            u["private"] = True
    return units


def _plots(dej, scenes):
    out = {}
    for take, d in (dej or {}).items():
        st = d.get("pribeh") or {}
        out[take] = {"game": st.get("hra", ""), "players": st.get("hraci", ""), "goal": st.get("cil", ""), "about": st.get("video", ""),
                     "diary": [{"a": x["a"], "b": x["b"], "what": x.get("co", "")} for x in d.get("denik") or []],
                     "beats": [{"role": s["dej"]["role"], "what": s["dej"].get("co") or "", "scene": s["id"]} for s in scenes if s.get("dej") and s["take"] == take]}
    return out


def _timeline(old):
    """The finished cut with the user's changes: clips as they are, everything over them as items."""
    tl = T.empty()
    for c in old["clips"]:
        if c.get("path") and c["kind"] != "card":
            continue
        n = T.clip(tl, c.get("take") or "", c["src_in"], c["src_out"], c.get("story") or "", c["kind"], c.get("speed", 1.0), frames=c["frames"],
                   first=bool(c.get("story_start")), jump=bool(c.get("jump")), fx=[{**f, "t": round(f["t"] / c.get("speed", 1.0), 3)} for f in c.get("fx") or [] if "t" in f])
        n["motion"].update({k: v for k, v in (c.get("motion") or {}).items() if k in n["motion"]})
        n.update({k: c[k] for k in ("shot", "cam_box", "game_box", "pip", "path", "path_dur", "title") if k in c})
    T.place(tl)
    for x in old.get("looks") or []:
        T.item(tl, "look", x["t0"], x["t1"], x.get("why") or "vtip", style={"wasted": "gray", "gray": "gray", "boom": "boom"}.get(x.get("type"), "none"))
    for x in old.get("overlays") or []:
        T.item(tl, {"person": "photo"}.get(x["kind"], x["kind"]), x["t0"], x["t1"], x.get("why") or "z původního střihu", path=x["path"], title=x.get("title"),
               off=x.get("off", 0), **({"box": x["box"]} if x.get("box") else {}))
    for x in old.get("text") or []:
        style = x.get("style", "cap")
        if style != "nick":                                              # the player cards changed their form
            T.item(tl, "text", x["s"], x["e"], x.get("why") or "z původního střihu", text=x["text"], style=style)
    for x in old.get("sfx") or []:
        T.item(tl, "sfx", x["t"], x["t"] + min(4.0, x.get("dur") or 4.0), x.get("why") or "", path=x["path"], title=x.get("name"),
               kind="meme_sound" if x["kind"] == "vmeme" else x["kind"], gain=x["gain"], off=x.get("off", 0), prio=x.get("prio", 1))
    for x in old.get("music") or []:
        T.item(tl, "music", x["start"], x["end"], "podle nálady scén", path=x["path"], title=x["name"], off=x.get("offset", 0), mood=x.get("mood"), risk=x.get("risk"))
    tl["credits"] = list(old.get("credits") or [])
    tl["chapters"] = [{"scene": c["story"], "title": c["title"]} for c in old.get("chapters") or [] if c.get("title")]
    return tl


def convert(old):
    """State of a version 4 project → the parts of a version 5 state."""
    st = {"name": old.get("name") or "Starý projekt", "footage": old.get("source_url") or old.get("footage_dir") or "", "assets_dir": old.get("assets_dir") or "",
          "options": settings.clean({**(old.get("options") or {}), "effects": True}), "source": "v4:" + str(old.get("id", ""))}
    if old.get("takes") and old.get("stories"):
        scenes = _scenes(old["stories"])
        st.update(takes=[{**{k: t.get(k) for k in ("id", "path", "name", "duration", "players")}, "layout": t.get("layout") or {}} for t in old["takes"]], units=_private(old["stories"], _units(old["units"])),
                  scenes=scenes, plots=_plots(old.get("dej"), old["stories"]), hook=old.get("hook"), stage="paper")
        for k, t in enumerate(sorted(st["takes"], key=lambda t: t["id"])):
            t["layout"].setdefault("type", "full")
        if old.get("timeline"):
            st.update(timeline=_timeline(old["timeline"]), stage="review")
            T.check(st["timeline"], st["takes"])
    return st


def available():
    """Old projects not opened in version 5 yet."""
    have = {p["source"] for p in Project.all() if p.get("source")}
    out = []
    for f in OLD_PROJECTS.glob("*/project.json"):
        s = read_json(f)
        if s and f"v4:{s.get('id')}" not in have:
            tl = s.get("timeline") or {}
            out.append({"id": s["id"], "name": s.get("name"), "created": s.get("created") or 0, "length": tl.get("frames", 0) / FPS})
    return sorted(out, key=lambda x: -x["created"])


def _sides(take, tl):
    """Version 4 could take the camera for the game. A face on the other half: the copy gets them right, in every shot."""
    was = take["layout"]
    if was["type"] in picture.NOT_HALVES or not picture.swapped(take["path"], was):
        return False
    right = {"cam": was["game"], "game": was["cam"]}
    take["layout"] = {**was, **right}
    for c in tl["clips"] if tl else []:
        if c["take"] == take["id"] and "cam_box" in c:
            c.update(cam_box=right["cam"], game_box=right["game"])
    return True


def bring(pid):
    """Copies an old project; returns the new one."""
    f = OLD_PROJECTS / Path(str(pid)).name / "project.json"
    old = read_json(f)
    if not old:
        raise ValueError("Starý projekt nejde přečíst.")
    st, swapped = convert(old), []
    p = Project.create(st.pop("name"), **st)
    pipeline.find_takes(p)
    for t in p.state.get("takes", []):                              # what version 5 knows on top of it
        if Path(t["path"]).is_file():
            p.state["scenes"] = scenes.enliven(p.state["scenes"], t["id"], rank.live(ff.envelope(t["path"])), t["duration"])
            swapped += [t["name"]] if _sides(t, p.state.get("timeline")) else []
    for s in p.state.get("scenes", []):                             # the new ones (play without words) are not in the old cut
        s.setdefault("selected", False)
    p.log(f"Kopie projektu z verze 4 ({old.get('id')}). Původní projekt zůstal beze změny.")
    if swapped:
        p.warn(f"Verze 4 měla prohozenou kameru a hru ({', '.join(swapped)}). V téhle kopii už jsou správně.")
    p.save()
    return p
