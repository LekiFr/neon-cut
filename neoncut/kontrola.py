"""Kontrola hotového videa: after the render the program looks at its own output, so the user doesn't have to.
  black   – ffmpeg blackdetect: a black hole of 0.4 s+ in the video
  memes   – each meme / picture / video meme: is it really there on the frame? (vision model, as reference.py asks)
  cards   – each player card: can its name be read? (OCR, screen._read)
Findings go to the log as warnings and to state["kontrola"]; nothing is changed (the next cut uses them if needed)."""
import re
import shutil
from pathlib import Path

from . import ai, assets, media, screen

MEME_YES = 0.0      # log-odds: the meme is on screen if the model leans to yes


def black(out):
    txt = media.run(["-i", str(out), "-vf", "blackdetect=d=0.4:pix_th=0.06", "-an", "-f", "null", "-"],
                    check=False).stderr.decode("utf-8", "replace")
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", txt)]


SEEN = 0.85         # template match: the meme there 0.96–1.0 (SMii7Y); frames without it up to 0.76
SEEN_LOW, SEEN_GAIN = 0.7, 0.2   # or clearly more than 2.5 s before it (Koala on a dark game: 0.83 vs 0.45 before)


def seen(frame, pic):
    """How well the meme picture is found in the rendered frame (0–1), at the sizes the render uses."""
    import cv2
    import numpy as np
    fr = cv2.imdecode(np.fromfile(str(frame), np.uint8), cv2.IMREAD_GRAYSCALE)
    im = cv2.imdecode(np.fromfile(str(pic), np.uint8), cv2.IMREAD_UNCHANGED)
    if fr is None or im is None:
        return 0.0
    if im.ndim == 3 and im.shape[2] == 4:            # a sticker: only its opaque part (the pad and shadow show the game)
        ys, xs = np.where(im[..., 3] > 250)
        if len(ys):
            im = im[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        im = im[..., :3]
    h0, w0 = im.shape[:2]                            # and without its white frame: only the picture itself
    im = im[int(h0 * 0.06):h0 - int(h0 * 0.06), int(w0 * 0.06):w0 - int(w0 * 0.06)]
    im = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im
    best = 0.0
    for w in np.linspace(0.12, 0.6, 17) * fr.shape[1]:
        h = int(im.shape[0] * w / im.shape[1])
        if h < 12 or h >= fr.shape[0] or w >= fr.shape[1]:
            continue
        t = cv2.resize(im, (int(w), h), interpolation=cv2.INTER_AREA)
        best = max(best, float(cv2.minMaxLoc(cv2.matchTemplate(fr, t, cv2.TM_CCOEFF_NORMED))[1]))
    return best


def _dark(f):
    from PIL import Image, ImageStat
    return ImageStat.Stat(Image.open(f).convert("L")).mean[0] < 25


def check(p, out, tl, log=print, use_ai=True):
    """[(t, what is wrong)] for the rendered video `out` of timeline `tl`."""
    out, issues = Path(out), []
    d = p.dir / "kontrola"
    shutil.rmtree(d, ignore_errors=True)          # frames of an older render must never be checked again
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
    pics = [(i, o) for i, o in enumerate(tl.get("overlays", [])) if o["kind"] in ("meme", "person")]
    for i, o in pics:                                # a picture: found in the frame by matching it, no guessing
        t = (o["t0"] + o["t1"]) / 2
        f = media.thumbnail(str(out), t, str(d / f"o_{i:03d}.jpg"), 640)
        if not Path(f).exists():
            issues.append((t, f"{o['title']}: v tom čase video nemá snímek (meme mimo video?)"))
        elif Path(o["path"]).exists():
            sc = seen(f, o["path"])
            b = media.thumbnail(str(out), max(0.0, o["t0"] - 2.5), str(d / f"b_o{i:03d}.jpg"), 640)
            base = seen(b, o["path"]) if Path(b).exists() else 0.0
            if sc < SEEN and not (sc >= SEEN_LOW and sc - base >= SEEN_GAIN):
                issues.append((t, f"{o['title']}: na obraze ho nevidím (shoda {sc:.2f}, před ním {base:.2f})"))
        if Path(o["path"]).exists() and assets.blank(o["path"]) >= assets.BLANK:
            issues.append((t, f"{o['title']}: prázdná šablona memu (bílá pole)"))
    vids = [(i, o) for i, o in enumerate(tl.get("overlays", [])) if o["kind"] == "vmeme"]
    started = vids and use_ai and ai.mmproj() and ai.available() and ai.start(log)
    try:
        for i, o in vids:                            # a video meme changes frame to frame: the vision model looks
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


if __name__ == "__main__":       # self-check on a picture pasted into a frame
    import tempfile
    import numpy as np
    from PIL import Image
    tmp = Path(tempfile.mkdtemp())
    rng = np.random.default_rng(1)
    bg = Image.fromarray(rng.integers(0, 255, (360, 640, 3), dtype=np.uint8))
    pic = Image.fromarray(rng.integers(0, 255, (12, 10, 3), dtype=np.uint8)).resize((150, 180), Image.BICUBIC)
    pic.save(tmp / "pic.png")
    bg.save(tmp / "empty.jpg", quality=95)
    with_pic = bg.copy()
    with_pic.paste(pic.resize((192, 230), Image.BICUBIC), (220, 60))     # 30 % of the width, like a real meme
    with_pic.save(tmp / "frame.jpg", quality=95)
    assert seen(tmp / "frame.jpg", tmp / "pic.png") >= SEEN > seen(tmp / "empty.jpg", tmp / "pic.png")
    print("kontrola ok")
