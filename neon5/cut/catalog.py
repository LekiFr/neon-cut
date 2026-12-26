"""The asset pack and the pictures from the internet. Only names go online, nothing from the recording.
Every search is by file name; a missing or broken file is simply not offered."""
import hashlib
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

from .. import ff
from ..brain.scenes import plain
from ..brain.tables import MEMES, VMEMES
from ..paths import AUDIO_EXT, CACHE, FONT_EXT, IMAGE_EXT, VIDEO_EXT, read_json, write_json
from .tables import (BANNED, CARDS, COMMON, EVENT_SFX, HIGH_RISK, LOW_RISK, MOODS, NOT_PHOTO, NOT_REAL, SERIES_HINT, SFX_KINDS, SKIP, VOICE)

WEB = CACHE / "web2"
AGENT = {"User-Agent": "NeonCut/5.0 (personal offline video editor)"}
CROP = {"panik": (0.5, 0.0, 1.0, 1.0), "Surprised Joey": (0.5, 0.5, 1.0, 1.0)}     # the picture part of templates with text panels
VIDEO_MEME = re.compile("|".join([v[0] for v in VMEMES] + [r for r, _ in CARDS]), re.I)
PLAIN_NAMES = {"whoosh": r"whoosh|swoosh|swish|woosh", "impact": r"impact|hit|punch|boom", "pop": r"\bpop"}   # before "batman transition"
LONGEST = {"pop": 1.2, "whoosh": 2.0, "impact": 3.0}


def sfx_kind(name):
    n = re.sub(r"[_\-.()\[\]]+", " ", Path(name).stem.lower())
    if VOICE.search(n):
        return "meme"
    if SKIP.search(n) and not re.search(r"\b(impact|whoosh|swoosh)\b", n):
        return None
    return next((k for k, rx in SFX_KINDS.items() if re.search(rf"\b({rx})\b", n)), None)


def mood(path):
    """From the folder first (the pack sorts music by mood), then from the name."""
    for part in (Path(path).parent.name, Path(path).stem):
        part = re.sub(r"[_\-\[\]().]+", " ", part.lower())
        m = next((m for m, ks in MOODS.items() if any(re.search(r"\b" + k, part) for k in ks)), None)
        if m:
            return m
    return "any"


def risk(path):
    """How likely YouTube's Content ID claims the track: high | unknown | low."""
    low = bool(LOW_RISK.search(path))
    return "high" if HIGH_RISK.search(path) and not low else "low" if low else "unknown"


def scan(folder):
    """{sfx, music, fonts, images, videos}: [{path, name, …}], presets: files of Premiere presets"""
    out = {"root": str(folder or ""), "sfx": [], "music": [], "fonts": [], "images": [], "videos": [], "presets": []}
    for base, _, names in os.walk(folder) if folder and Path(folder).is_dir() else []:
        for n in sorted(names):
            p, ext = os.path.join(base, n), os.path.splitext(n)[1].lower()
            x = {"path": p, "name": n}
            if ext in FONT_EXT:
                out["fonts"].append(p)
            elif ext == ".prfpset":                                 # the same file lies in two folders of a pack; a bundle of all of them (36 MB) has nothing more
                if os.path.getsize(p) < 2e7 and n not in map(os.path.basename, out["presets"]):
                    out["presets"].append(p)
            elif ext in AUDIO_EXT:
                named = any(k in p.lower() for k in ("music", "hudba", "song", "track", "bgm", "beat"))
                if not os.path.isfile(p):                           # a path over 260 characters: Windows lists it and cannot open it
                    continue
                if named or os.path.getsize(p) > 1_500_000 and not re.search(r"sound effect|sfx|zvukov", p.lower()):
                    out["music"].append(dict(x, mood=mood(p), risk=risk(p)))
                else:
                    out["sfx"].append(dict(x, kind=sfx_kind(n)))
            elif ext in IMAGE_EXT:
                out["images"].append(x)
            elif ext in VIDEO_EXT and VIDEO_MEME.search(n):
                out["videos"].append(x)
    return out


def joke_part(path, longest):
    """(from, length) of a video meme: without its silent start, up to the first pause after the main sound."""
    e = np.convolve(ff.envelope(path), np.ones(10) / 10, "same")
    on = np.where(e > e.max() - 20)[0]
    if not len(on):
        return 0.0, longest
    a = int(on[0])
    b, quiet = min(len(e), a + int(longest * 100)), e < e.max() - 30
    b = next((i for i in range(a + 120, b - 35) if quiet[i:i + 35].all()), b)
    return round(max(0.0, a / 100 - 0.05), 2), round((b - a) / 100 + 0.1, 2)


class Pack:
    """The pack as the director uses it. bad: names the user threw out more than once."""

    def __init__(self, lib, bad=()):
        self.lib, self.bad, self._pal, self._last = lib, set(bad), {}, {}

    # -- sounds
    def _usable(self, s):
        return not BANNED.search(s["name"]) and s["name"] not in self.bad and Path(s["path"]).is_file()

    def sound(self, pattern):
        rx = re.compile(pattern, re.I)
        return next((s for s in self.lib["sfx"] if rx.search(s["name"]) and self._usable(s)), None)

    def named_sound(self, part):
        """The shortest name that holds the user's words: 'Airhorn.mp3', not 'Sad Violin Airhorn – MLG…'."""
        return min((s for s in self.lib["sfx"] if plain(part) in plain(s["name"]) and self._usable(s)), key=lambda s: len(s["name"]), default=None)

    def _turn(self, key, xs, rng, memory):
        """One of xs, not one of the last few used for this purpose."""
        last = self._last.setdefault(key, [])
        got = rng.choice([s for s in xs if s["name"] not in last] or xs) if xs else None
        if got:
            last[:] = (last + [got["name"]])[-memory:]
        return got

    def effect(self, kind, rng):
        """A short clean sound of this kind; one small set for the whole video, so it has its own sound."""
        if kind not in self._pal:
            xs = [s for s in self.lib["sfx"] if sfx_kind(s["name"]) == kind and self._usable(s)
                  and not (kind == "pop" and re.search(r"gun|shutter|camera|mouse|keyboard", s["name"], re.I))]
            rng.shuffle(xs)
            xs.sort(key=lambda s: not re.search(PLAIN_NAMES.get(kind, ""), s["name"], re.I))
            self._pal[kind] = []
            for s in xs:
                if 0 < (ff.duration(s["path"]) or 99) <= LONGEST.get(kind, 4.0):
                    self._pal[kind].append(s)
                if len(self._pal[kind]) == 6:
                    break
        return self._turn(kind, self._pal[kind], rng, 2)

    def event_sound(self, event, rng):
        rx = re.compile(EVENT_SFX.get(event, "^$"), re.I)
        return self._turn("event", [s for s in self.lib["sfx"] if rx.search(s["name"]) and self._usable(s)], rng, 6)

    # -- video memes and time cards
    def videos(self):
        """{'vid:<name>': {path, title, events, mean, off, dur}}"""
        if "videos" not in self._pal:
            self._pal["videos"] = out = {}
            for v in self.lib["videos"]:
                for rx, events, longest, mean in VMEMES:
                    if re.search(rx, v["name"], re.I) and v["name"] not in self.bad and Path(v["name"]).stem not in self.bad:
                        off, dur = joke_part(v["path"], longest)
                        t = Path(v["name"]).stem
                        out["vid:" + t] = {"path": v["path"], "title": t, "events": events, "mean": mean, "off": off, "dur": dur}
        return self._pal["videos"]

    def card(self, gap):
        """'5 Minutes Later': the biggest the jump in the recording earns."""
        got = None
        for rx, need in CARDS:
            v = gap >= need and next((v for v in self.lib["videos"] if re.search(rx, v["name"], re.I)), None)
            got = v or got
        return got

    # -- pictures
    def picture_names(self):
        return list(MEMES.items()) + [(Path(i["name"]).stem, Path(i["name"]).stem) for i in self.lib["images"]]

    def meme(self, key):
        """{path, title} of a reaction meme: from the pack, else from Imgflip. An empty template is not a meme."""
        title, out = MEMES.get(key, key), _file("meme_" + key, ".png")
        if {key, title} & self.bad:
            return None
        if not out.exists():
            own = next((i["path"] for i in self.lib["images"] if Path(i["name"]).stem.lower() == title.lower()), None)
            try:
                data = Path(own).read_bytes() if own else _get(_imgflip()[title.lower()]) if key in MEMES else None
                if data is None:
                    return None
                sticker(data, out, 720, border=0, crop=CROP.get(key))
            except (OSError, ValueError, KeyError):
                return None
        return {"path": str(out), "title": title} if white_share(out) < 0.3 else None


# ---------------------------------------------------------------- the internet
def _get(url, timeout=15):
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout) as r:
        return r.read()


def _file(name, ext):
    WEB.mkdir(parents=True, exist_ok=True)
    return WEB / (hashlib.sha1(name.encode()).hexdigest()[:16] + ext)


def _imgflip():
    f = _file("imgflip", ".json")
    if not f.exists():
        write_json(f, {m["name"].lower(): m["url"] for m in json.loads(_get("https://api.imgflip.com/get_memes"))["data"]["memes"]})
    return read_json(f, {})


def online():
    try:
        return bool(_get("https://api.imgflip.com/get_memes", 6))
    except OSError:
        return False


def outfits():
    """{name in lower case: {n, img, series}} of Fortnite skins; one-word names only when the character is known outside the game."""
    f = _file("fortnite_outfits", ".json")
    if not f.exists() or time.time() - f.stat().st_mtime > 7 * 86400:
        try:
            write_json(f, [{"n": c["name"], "img": c["images"].get("featured") or c["images"]["icon"], "series": (c.get("series") or {}).get("value") or ""}
                           for c in json.loads(_get("https://fortnite-api.com/v2/cosmetics/br?language=en", 60))["data"]
                           if c["type"]["value"] == "outfit" and c["images"].get("icon")])
        except (OSError, ValueError, KeyError):
            pass
    out = {}
    for c in read_json(f, []):
        n = re.sub(r"[^\w ]", " ", c["n"].lower()).strip()
        if len(n) >= 4 and (" " in n or c.get("series")) and n not in COMMON:
            out[n] = c
    return out


def outfit(name):
    """A skin somebody names: the real person or film character when there is one, else the skin."""
    c = outfits().get(name)
    if not c:
        return None
    hint = SERIES_HINT.get((c.get("series") or "").lower())
    got = real(c["n"], hint) if hint is not None else None
    if got:
        return got
    out = _file("skin2_" + name, ".png")                       # "skin_": those with the black plate
    try:
        if not out.exists():
            sticker(_get(c["img"]), out, 560, border=0)
    except (OSError, ValueError):
        return None
    return {"path": str(out), "title": c["n"], "credit": f"Fortnite skin „{c['n']}“: fortnite-api.com"}


_asked = [0.0]


def _api(url):
    """Wikimedia asks for about one request a second."""
    time.sleep(max(0.0, _asked[0] + 1 - time.time()))
    _asked[0] = time.time()
    return json.loads(_get(url))


def _names(s):
    return [t for t in re.sub(r"[^a-z0-9 ]", " ", s.lower()).split() if len(t) > 1]


def _actor(title, api):
    """Who played a character without a free picture (Wikidata), if there is a photo of them."""
    page = next(iter(_api(f"{api}?action=query&titles={urllib.parse.quote(title)}&prop=pageprops&ppprop=wikibase_item&format=json")["query"]["pages"].values()))
    q = page.get("pageprops", {}).get("wikibase_item")
    wd = "https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&ids="
    claims = _api(f"{wd}{q}&props=claims")["entities"][q]["claims"] if q else {}
    ids = [c["mainsnak"]["datavalue"]["value"]["id"] for c in claims.get("P175", []) if "datavalue" in c["mainsnak"]][:3]
    got = _api(f"{wd}{'|'.join(ids)}&props=labels|claims&languages=en")["entities"] if ids else {}
    return next((got[i]["labels"].get("en", {}).get("value") for i in ids if got[i]["claims"].get("P18")), None)


def _wikipedia(term, hint, out):
    """(picture or None, does the thing exist, is it only a game / a name)."""
    want, exists = _names(term), False
    for lang in ("en", "cs"):
        api = f"https://{lang}.wikipedia.org/w/api.php"
        js = _api(f"{api}?action=query&generator=search&gsrsearch={urllib.parse.quote(f'{term} {hint}'.strip())}&gsrlimit=1"
                  "&prop=pageimages|info|description&piprop=thumbnail&pithumbsize=900&format=json&inprop=url")
        page = next(iter(((js.get("query") or {}).get("pages") or {}).values()), None)
        have, about = _names(page["title"]) if page else [], (page or {}).get("description") or ""
        if not page or not (set(want) <= set(have) if len(want) > 1 else want == have[:1]):
            continue
        if NOT_REAL.search(about) or NOT_REAL.search(page["title"]):
            return None, True, True
        exists, src, title, url = True, (page.get("thumbnail") or {}).get("source"), page["title"], page.get("fullurl", "")
        if not src and re.search(r"character|fictional|postava", about, re.I):
            who = _actor(page["title"], api)
            if who:
                js = _api(f"{api}?action=query&titles={urllib.parse.quote(who)}&prop=pageimages|info&piprop=thumbnail&pithumbsize=900"
                          "&format=json&inprop=url&redirects=1")
                p = next(iter(js["query"]["pages"].values()))
                src, title, url = (p.get("thumbnail") or {}).get("source"), f"{term} ({who})", p.get("fullurl", "")
        if src:
            sticker(_get(src), out, 560)
            return {"path": str(out), "title": title, "credit": f"Obrázek „{title}“: Wikipedia / Wikimedia Commons – {url}"}, True, False
    return None, exists, False


def _openverse(term, hint, out):
    """Pictures whose licence allows commercial use and changes; the title must name the thing."""
    js = _api("https://api.openverse.org/v1/images/?q=" + urllib.parse.quote(f"{term} {hint}".strip())
              + "&license_type=commercial,modification&mature=false&page_size=12")
    for r in js.get("results", []):
        t = r.get("title") or ""
        if set(_names(term)) <= set(_names(t)) and not NOT_REAL.search(t) and not NOT_PHOTO.search(t) and r.get("url"):
            try:
                sticker(_get(r["url"], 20), out, 560)
            except (OSError, ValueError):
                continue
            return {"path": str(out), "title": term, "credit": f"Foto „{t}“ – {r.get('creator') or 'neznámý autor'}, CC "
                    f"{(r.get('license') or '').upper()} {r.get('license_version') or ''}: {r.get('foreign_landing_url', '')}"}
    return None


def real(term, hint=""):
    """How the thing somebody names looks in reality (a person, a car, a gun, an animal…), freely licensed; None when there is
    no such thing or it is only a game thing or a first name. Remembered, except when the network failed."""
    term = term.strip()[:60]
    if len("".join(_names(term))) < 3:
        return None
    out = _file("real_" + term.lower() + "|" + hint, ".png")
    meta = out.with_suffix(".json")
    if meta.exists():
        return read_json(meta) or None
    got = None
    try:
        got, _, game = _wikipedia(term, hint, out)
        if not got and not game and len(_names(term)) >= 2:       # one word fits the title of any picture
            got = _openverse(term, hint, out)
    except (OSError, ValueError, KeyError, StopIteration):
        return got
    write_json(meta, got)
    return got


def white_share(path):
    from PIL import Image
    a = np.asarray(Image.open(path).convert("RGBA"))
    seen = a[..., 3] > 0
    return float((seen & (a[..., :3] > 240).all(-1)).sum() / max(1, seen.sum()))


def sticker(data, out, side=560, border=12, crop=None):
    """Any picture → a transparent PNG with a soft shadow, its empty caption bands cut off."""
    from PIL import Image, ImageFilter
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    if crop:
        im = im.crop(tuple(int(v * n) for v, n in zip(crop, im.size * 2)))
    g = np.asarray(im.convert("L"))
    lo, hi, h = g.min(1).astype(int), g.max(1).astype(int), g.shape[0]
    empty = (hi - lo < 12) & ((lo > 230) | (hi < 25))
    top = next((y for y in range(h * 6 // 10) if not empty[y]), 0)
    bottom = next((y for y in range(h, top + h // 4, -1) if not empty[y - 1]), h)
    im = im.crop((0, top, im.width, bottom))
    im.thumbnail((side, side), Image.LANCZOS)
    if border:
        framed = Image.new("RGBA", (im.width + 2 * border, im.height + 2 * border), "white")
        framed.paste(im, (border, border), im)
        im = framed
    pad = 28
    shadow = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    shadow.paste(Image.new("RGBA", im.size, (0, 0, 0, 150)), (pad + 8, pad + 10), im)         # in its own shape: a skin without a background stood on a black plate
    shadow = shadow.filter(ImageFilter.GaussianBlur(10))
    shadow.alpha_composite(im, (pad, pad))
    shadow.save(out)
