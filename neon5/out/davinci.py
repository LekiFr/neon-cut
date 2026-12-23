"""The cut for DaVinci Resolve (free) as an editable timeline (FCPXML 1.9). Track 1: every shot of a clean render (camera, zooms
and looks are part of the picture, Resolve cannot redo them) with the voice; over it memes, under it sounds and music, each on its own."""
import copy
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import quoteattr

from .. import ff
from ..cut import timeline as T
from ..settings import FPS


def _s(sec):
    return f"{max(0, round(sec * FPS))}/{FPS}s"


def clean(tl):
    """The cut without what goes on its own tracks."""
    c = copy.deepcopy(tl)
    c["items"] = []
    for x in c["clips"]:                                            # the zoom of an effect meme belongs to the meme
        x["motion"]["punch"] = [z for z in x["motion"]["punch"] if z["z"] < 1.5]
    return c


def fcpxml(tl, video, name):
    res, ids = [], {}

    def asset(path):
        if path not in ids:
            ids[path] = f"a{len(ids) + 1}"
            src = "file:///" + quote(str(Path(path).resolve()).replace("\\", "/"), safe=":/")
            head = f'<asset id="{ids[path]}" name={quoteattr(Path(path).stem)} src={quoteattr(src)} start="0s" '
            i = ff.probe(path)
            if i["video"] and not i["duration"]:
                res.append(head + 'duration="0s" hasVideo="1" format="r2"/>')
            else:
                v = ' hasVideo="1" format="r1"' if i["video"] else ""
                a = ' hasAudio="1" audioSources="1" audioChannels="2"' if i["audio_streams"] else ""
                res.append(head + f'duration="{_s(i["duration"])}"{v}{a}/>')
        return ids[path]
    main, over = asset(video), {c["id"]: [] for c in tl["clips"]}
    for x in tl["items"]:
        if x["type"] not in (*T.PICTURES, "sfx", "music") or x.get("kind") == "meme_sound":        # a video meme brings its own sound
            continue
        d, title = x["t1"] - x["t0"], quoteattr(x.get("title") or x["type"])
        if x["type"] in ("sfx", "music"):
            full = ff.duration(x["path"]) or d
            off = min(x.get("off", 0.0), max(0.0, full - 0.5))
            lane, gain = (-1, x["gain"] + 4) if x["type"] == "sfx" else (-2, -20)
            xml = (f'<asset-clip ref="{asset(x["path"])}" lane="{lane}" name={title} offset="{_s(x["t0"])}" start="{_s(off)}" '
                   f'duration="{_s(min(d, full - off))}"><adjust-volume amount="{gain:.0f}dB"/></asset-clip>')
        elif x["type"] == "vmeme":
            place = 'scale="0.7 0.7"' if x.get("middle") else 'scale="0.4 0.4" position="55 -30"'
            xml = (f'<asset-clip ref="{asset(x["path"])}" lane="1" name={title} offset="{_s(x["t0"])}" start="{_s(x.get("off", 0.0))}" duration="{_s(d)}" '
                   f'format="r1"><adjust-transform {place}/></asset-clip>')
        else:
            xml = (f'<video ref="{asset(x["path"])}" lane="1" name={title} offset="{_s(x["t0"])}" start="0s" duration="{_s(d)}">'
                   '<adjust-transform scale="0.55 0.55"/></video>')
        c = T.clip_at(tl, max(0.0, x["t0"]))
        if c:
            over[c["id"]].append(xml)
    spine = "\n".join(f'<asset-clip ref="{main}" name="Záběr {i}" offset="{c["start"]}/{FPS}s" start="{c["start"]}/{FPS}s" duration="{c["frames"]}/{FPS}s" format="r1" '
                      f'tcFormat="NDF">{"".join(over[c["id"]])}</asset-clip>' for i, c in enumerate(tl["clips"], 1))
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.9">\n<resources>\n'
            f'<format id="r1" name="FFVideoFormat1080p30" frameDuration="1/{FPS}s" width="1920" height="1080"/>\n'
            f'<format id="r2" name="FFVideoFormatRateUndefined" width="1920" height="1080"/>\n' + "\n".join(res) +
            f'\n</resources>\n<library><event name="NEON CUT"><project name={quoteattr(name)}><sequence format="r1" duration="{tl["frames"]}/{FPS}s" tcStart="0s" '
            f'tcFormat="NDF" audioLayout="stereo" audioRate="48k"><spine>\n{spine}\n</spine></sequence></project></event></library>\n</fcpxml>\n')
