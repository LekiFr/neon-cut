"""Kontrola hotového videa: after the render the program looks at its own output, so the user doesn't have to.
  black   – ffmpeg blackdetect: a black hole of 0.4 s+ in the video
  memes   – each meme / picture / video meme: is it really there on the frame? (vision model, as reference.py asks)
  cards   – each player card: can its name be read? (OCR, screen._read)
Findings go to the log as warnings and to state["kontrola"]; nothing is changed (the next cut uses them if needed)."""
import re
from pathlib import Path

from . import ai, media, screen

MEME_YES = 0.0      # log-odds: the meme is on screen if the model leans to yes


def black(out):
    txt = media.run(["-i", str(out), "-vf", "blackdetect=d=0.4:pix_th=0.06", "-an", "-f", "null", "-"],
                    check=False).stderr.decode("utf-8", "replace")
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", txt)]


def _dark(f):
    from PIL import Image, ImageStat
    return ImageStat.Stat(Image.open(f).convert("L")).mean[0] < 25


def check(p, out, tl, log=print, use_ai=True):
    """[(t, what is wrong)] for the rendered video `out` of timeline `tl`."""
    out, issues = Path(out), []
    d = p.dir / "kontrola"
    d.mkdir(exist_ok=True)
    takes = {t["id"]: t for t in p.state["takes"]}
    for a, b in black(out):
        if a <= 0.5:                                 # a fade from black at the very start is fine
            continue
        c = next((c for c in tl["clips"] if c["start"] / 30 <= (a + b) / 2 < (c["start"] + c["frames"]) / 30), None)
        if c and c["take"] in takes:                 # black in the recording too ("Relocating…"): the game, not the render
            src = c["src_in"] + ((a + b) / 2 - c["start"] / 30) * c["speed"]
            f = media.thumbnail(takes[c["take"]]["path"], src, str(d / f"b_{int(a * 10):06d}.jpg"), 320)
            if Path(f).exists() and _dark(f):
                log(f"Kontrola videa {a // 60:.0f}:{a % 60:04.1f}: {b - a:.1f} s černé obrazovky přímo ve hře (ne chyba střihu).")
                continue
        issues.append((a, f"černý obraz {b - a:.1f} s (chyba renderu)"))
    started = use_ai and ai.mmproj() and ai.available() and ai.start(log)
    try:
        for i, o in enumerate(tl.get("overlays", [])):
            if not started:
                break
            t = (o["t0"] + o["t1"]) / 2
            f = media.thumbnail(str(out), t, str(d / f"o_{i:03d}.jpg"), 640)
            if Path(f).exists():
                lo = ai.see_en(f, "Is there a meme, reaction image, sticker or photo pasted on top of the gameplay by the video editor?")
                if lo is not None and lo < MEME_YES:
                    issues.append((t, f"{o['title']}: na obraze ho nevidím"))
    finally:
        if started:
            ai.stop()
    for i, x in enumerate(x for x in tl.get("text", []) if x["style"] == "nick"):
        t = min(x["e"] - 0.2, x["s"] + 1.0)
        f = media.thumbnail(str(out), t, str(d / f"n_{i:03d}.jpg"), 1280)
        name = re.sub(r"[^a-z0-9]", "", x["text"].lower())
        read = [re.sub(r"[^a-z0-9]", "", s.lower()) for s, *_ in screen._read(f)] if Path(f).exists() else []
        if not any(name[:8] in r for r in read):
            issues.append((t, f"vizitka {x['text']} nejde přečíst"))
    issues.sort()
    mm = lambda t: f"{int(t // 60)}:{t % 60:04.1f}"
    for t, w in issues:
        log(f"Kontrola videa {mm(t)}: {w}", "warn")
    log(f"Kontrola hotového videa: {len(issues)} problémů" + ("" if issues else " – v pořádku."))
    p.set(kontrola=[{"t": round(t, 2), "co": w} for t, w in issues])
    return issues
