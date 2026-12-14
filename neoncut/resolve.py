"""Export for DaVinci Resolve (free): the cut as an editable timeline (FCPXML 1.9).
V1 – the picture of every shot as its own clip (camera layout, zooms and looks baked in: Resolve cannot redo them),
     from a clean render without memes / text / sounds / music, with the voice;
V2 – memes and photos, A2 – sound effects, A3 – music: each item on its own, so it can be moved, cut or deleted."""
import copy
import os
from pathlib import Path
from xml.sax.saxutils import quoteattr

from .config import FPS


def _t(sec):
    return f"{max(0, int(round(sec * FPS)))}/{FPS}s"


def _url(path):
    from urllib.parse import quote
    return "file:///" + quote(str(Path(path).resolve()).replace("\\", "/"), safe=":/")


def fcpxml(tl, video, dur_video, name, out):
    from . import media
    res, ids = [], {}

    def asset(path, kind):
        if path not in ids:
            ids[path] = f"a{len(ids) + 1}"
            if kind == "image":
                res.append(f'<asset id="{ids[path]}" name={quoteattr(Path(path).stem)} src="{_url(path)}" start="0s" '
                           f'duration="0s" hasVideo="1" format="r2"/>')
            else:
                d = float(media.probe(path)["duration"])
                v = "1" if kind == "video" else "0"
                res.append(f'<asset id="{ids[path]}" name={quoteattr(Path(path).stem)} src="{_url(path)}" start="0s" '
                           f'duration="{_t(d)}" hasVideo="{v}" hasAudio="1" audioSources="1" audioChannels="2" '
                           f'{"format=" + chr(34) + "r1" + chr(34) if v == "1" else ""}/>')
        return ids[path]
    main = asset(video, "video")
    clips = [(c["start"] / FPS, (c["start"] + c["frames"]) / FPS) for c in tl["clips"]]
    children = {i: [] for i in range(len(clips))}

    def parent(t):
        for i, (a, b) in enumerate(clips):
            if a <= t < b:
                return i
        return len(clips) - 1

    def attach(t, xml):
        i = parent(t)
        children[i].append((t, xml))
    for o in tl["overlays"]:                       # V2: memes / photos / video memes
        d = o["t1"] - o["t0"]
        if o["kind"] == "vmeme":
            a = asset(o["path"], "video")
            xml = (f'<asset-clip ref="{a}" lane="1" name={quoteattr(o["title"])} offset="{{OFF}}" start="{_t(o.get("off", 0))}" '
                   f'duration="{_t(d)}" format="r1"><adjust-transform scale="0.4 0.4" position="55 -30"/></asset-clip>')
        else:
            a = asset(o["path"], "image")
            xml = (f'<video ref="{a}" lane="1" name={quoteattr(o["title"])} offset="{{OFF}}" start="0s" duration="{_t(d)}">'
                   f'<adjust-transform scale="0.55 0.55"/></video>')
        attach(o["t0"], xml)
    for e in tl["sfx"]:                            # A2: sound effects (video memes bring their own sound on V2)
        if e["kind"] == "vmeme":
            continue
        a = asset(e["path"], "audio")
        d = min(float(e.get("dur", 4)), float(media.probe(e["path"])["duration"]))
        attach(e["t"], f'<asset-clip ref="{a}" lane="-1" name={quoteattr(e["name"])} offset="{{OFF}}" start="{_t(e.get("off", 0))}" '
                       f'duration="{_t(d)}"><adjust-volume amount="{e["gain"] + 4:.0f}dB"/></asset-clip>')
    for m in tl["music"]:                          # A3: music, under the voice
        a = asset(m["path"], "audio")
        attach(m["start"], f'<asset-clip ref="{a}" lane="-2" name={quoteattr(m["name"])} offset="{{OFF}}" '
                           f'start="{_t(m.get("offset", 0))}" duration="{_t(m["end"] - m["start"])}">'
                           f'<adjust-volume amount="-20dB"/></asset-clip>')
    spine = []
    for i, (a, b) in enumerate(clips):             # V1 + A1: every shot of the clean render, the voice with it
        inner = "".join(x.replace("{OFF}", _t(t)) for t, x in children[i])   # parent's own time = output time
        spine.append(f'<asset-clip ref="{main}" name="Záběr {i + 1}" offset="{_t(a)}" start="{_t(a)}" duration="{_t(b - a)}" '
                     f'format="r1" tcFormat="NDF">{inner}</asset-clip>')
    total = clips[-1][1] if clips else dur_video
    doc = (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.9">\n<resources>\n'
           f'<format id="r1" name="FFVideoFormat1080p30" frameDuration="1/{FPS}s" width="1920" height="1080"/>\n'
           f'<format id="r2" name="FFVideoFormatRateUndefined" width="1920" height="1080"/>\n' + "\n".join(res) +
           f'\n</resources>\n<library><event name="NEON CUT"><project name={quoteattr(name)}>'
           f'<sequence format="r1" duration="{_t(total)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">'
           f'<spine>\n' + "\n".join(spine) + '\n</spine></sequence></project></event></library>\n</fcpxml>\n')
    Path(out).write_text(doc, encoding="utf-8")
    return out


def export(p):
    """Clean render (picture with the voice, nothing added) + the FCPXML next to it; opens the folder."""
    from .mix import mix
    from .render import render
    st, o = p.state, p.options()
    tl = st.get("timeline")
    if not tl:
        raise RuntimeError("Nejdřív nech video sestříhat.")
    folder = p.dir / "davinci"
    folder.mkdir(exist_ok=True)
    clean = copy.deepcopy(tl)
    clean.update(overlays=[], text=[], looks=[], sfx=[], music=[])
    for c in clean["clips"]:                        # the boom zoom of an effect meme belongs to the meme, not the shot
        c["motion"]["punch"] = [x for x in c["motion"].get("punch", []) if x.get("z", 0) < 1.5]
    work = folder / "work"
    work.mkdir(exist_ok=True)
    p.log("DaVinci: čisté video bez memů, zvuků a hudby (render)…")
    mix(clean, st["takes"], work / "mix.f32", p)
    video = folder / "video.mp4"
    render(clean, st["takes"], dict(o, bitrate="auto"), st["assets"], work, work / "mix.f32", video, p, False)
    (work / "mix.f32").unlink(missing_ok=True)
    name = st.get("name") or "NEON CUT"
    out = fcpxml(tl, video, clean["frames"] / FPS, name, folder / "projekt_davinci.fcpxml")
    p.log(f"DaVinci: hotovo – v DaVinci Resolve: File → Import → Timeline → {out}")
    try:
        os.startfile(folder)                        # show the folder
    except OSError:
        pass
    return str(out)
