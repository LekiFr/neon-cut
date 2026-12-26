"""Everything that goes to YouTube with the video: chapters, music credits, the export of all files."""
import re
import shutil
from pathlib import Path

from ..cut import timeline as T
from ..paths import mmss, replace
from . import shorts

copying = False                                                     # closing the window asks first: half a video would stay in the user's folder

VAGUE = re.compile(r"agres[ií]v|frustrac|frustrác|reakc|útok|střet|stret|výstřel|výstrel|konfront|^akci?e", re.I)     # titles that say nothing
APART = 90.0
MOST = 500                                                          # characters of the description: "it is too long, it must have 500 at most"
CHAPTER = "Který z těchto výroků hráče se nejlíp hodí jako název kapitoly (je z něj poznat, co se v ní děje, nebo je vtipný, a dává smysl i sám o sobě)?"


def chapters(tl):
    """[(time, title)] by YouTube's rules: the first at 0:00, at least three, far enough from each other. Else []."""
    titles, out, last = {c["scene"]: c["title"].strip() for c in tl["chapters"]}, [(0.0, "Úvod")], 0.0
    for c in tl["clips"]:
        t, name = T.t0(c), titles.get(c["scene"], "")
        if not c.get("first") or c["kind"] == "hook" or not name or VAGUE.search(name) or any(name == n for _, n in out):
            continue
        if t < 30 and len(out) == 1:
            out[0] = (0.0, name)
        elif t - last >= APART:
            out.append((t, name))
            last = t
    return out if len(out) >= 3 else []


def name_chapters(tl, units, lang):
    """Chapters called by the player's own words: the small AI's Slovak names were vague or broken (Západné oblasti a džehna), he says
    "Prečo je hmla aj dnuka?". One without a good sentence keeps no name and joins the one before it."""
    starts, out, good = chapters(tl), [], shorts.speller(units, lang, telling=True)
    for (a, _), b in zip(starts, [t for t, _ in starts[1:]] + [T.seconds(tl)]):
        cs = [c for c in tl["clips"] if c["kind"] == "talk" and a - 0.01 <= T.t0(c) < b]
        us = [u for u in units if any(u["take"] == c["take"] and c["src_in"] - 0.2 <= u["s"] and u["e"] <= c["src_out"] + 0.5 for c in cs)]
        best = sorted(sorted(us, key=lambda u: -u["heur"])[:12], key=lambda u: us.index(u))
        name = shorts.quote(best, 6, CHAPTER, good)
        if name and all(name != x["title"] for x in out):
            out.append({"scene": T.clip_at(tl, a)["scene"], "title": name})
    if len(out) >= 3:
        tl["chapters"] = out


def author(title):
    """Who a song is from by the name of its file: "Hitman (Kevin McLeod) - Vanoss Gaming Background Music (HD) ( 160kbps ).mp3"."""
    if "uppbeat" in title.lower():
        return "Uppbeat"
    x = re.sub(r"\.\w{2,4}$|\[[^\]]*\]|\(\s*(hd|\d+\s*kbps|[^()]*(royalty|copyright)[^()]*)\s*\)|(vanoss )?(gaming )?(royalty free )?background music|(royalty|copyright) free( music)?", "", title, flags=re.I)
    who = re.search(r"\(([^()]{3,40})\)|\bby ([A-Z].*)", x)
    x = (who[1] or who[2]) if who else re.sub(r"^[\W_]+", "", x).split(" - ")[0]
    return "Kevin MacLeod (incompetech.com, CC BY 4.0)" if re.search(r"kevin ma?c\s?leod", x, re.I) else re.sub(r"\s+", " ", x).strip(" -_") or title


def title(st):
    """What the video can be called: what is on its first thumbnail and the game. The project has the name of a file, "2026-12-06 12-17-42"."""
    return " | ".join(x for x in ((st.get("thumbs") or [{}])[0].get("words"), (st.get("genre") or {}).get("game")) if x) or st["name"]


def description(name, tl):
    """What goes under the video on YouTube, at most MOST characters: the name, the chapters, who the music and the pictures are from.
    When it is too long, the chapters closest to the one before them go first. Everything in full is in sources()."""
    ch, songs = chapters(tl), sorted({author(m["title"]) for m in T.items(tl, "music")}, key=str.lower)
    pics = sorted({re.sub(r".*“(: | – )|( –|:) https?:.*", "", c) for c in tl.get("credits") or []}, key=str.lower)
    while True:
        text = "\n\n".join(x for x in (name, "\n".join(f"{mmss(t)} {n}" for t, n in ch), "\n".join(f"{what}: {', '.join(xs)}" for what, xs in (("Hudba", songs), ("Obrázky", pics)) if xs)) if x)
        if len(text) <= MOST:
            return text
        if len(ch) > 3:
            del ch[min(range(1, len(ch)), key=lambda k: ch[k][0] - ch[k - 1][0])]
        elif songs or pics:
            (pics or songs).pop()
        else:
            return text[:MOST]


def sources(tl):
    """Every song and picture with the licence, for the user: when somebody asks where it is from."""
    songs = sorted({m["title"] + (" (zkontroluj licenci)" if m.get("risk") == "unknown" else "") for m in T.items(tl, "music")})
    return "\n\n".join(x for x in ("Hudba:\n" + "\n".join(songs) if songs else "", "Obrázky:\n" + "\n".join(sorted(set(tl["credits"]))) if tl.get("credits") else "") if x)


def export(p, folder):
    """Copies the video, its description, thumbnails and Shorts to the user's folder. Nothing there is ever overwritten."""
    global copying
    folder, st = Path(folder), p.state
    if not st.get("output"):
        raise ValueError("Nejdřív vyrob finální video.")
    folder.mkdir(parents=True, exist_ok=True)
    base = name = re.sub(r'[\\/:*?"<>|]+', "", st["name"]).strip(" .")[:100] or "neon_cut"
    n = 1
    while any(x.name == f"{name}.mp4" or x.name.startswith(f"{name} – ") for x in folder.iterdir()):      # he may have written his own description there
        n += 1
        name = f"{base} ({n})"
    need = sum((p.dir / f).stat().st_size for f in [st["output"]] + [s["file"] for s in st.get("shorts") or []] if (p.dir / f).exists())
    if shutil.disk_usage(folder).free < need + 1e8:
        raise ValueError(f"Málo místa: potřebuju {need / 1e9:.1f} GB.")
    part, dst, copying = folder / f"{name}.part", folder / f"{name}.mp4", True
    try:
        shutil.copy2(p.dir / st["output"], part)
        replace(part, dst)
    finally:
        copying = False
        part.unlink(missing_ok=True)
    (folder / f"{name} – popis.txt").write_text(st.get("youtube") or description(title(st), st["timeline"]), encoding="utf-8")
    if sources(st["timeline"]):
        (folder / f"{name} – zdroje.txt").write_text(sources(st["timeline"]), encoding="utf-8")
    for what, xs in (("náhled", st.get("thumbs")), ("short", st.get("shorts"))):
        for i, x in enumerate(xs or [], 1):
            if (p.dir / x["file"]).exists():
                shutil.copy2(p.dir / x["file"], folder / f"{name} – {what} {i}{Path(x['file']).suffix}")
    if st.get("shorts"):
        (folder / f"{name} – shorts.txt").write_text("\n\n".join(f"Short {i}: {s['caption']}" for i, s in enumerate(st["shorts"], 1)), encoding="utf-8")
    return str(dst)
