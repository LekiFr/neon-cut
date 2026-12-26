"""Draws the NEON CUT icon (launcher/neoncut.ico): a neon "N" on a dark rounded square, cut by a cyan slash.
Colours from the app (neoncut/web/app.css). Drawn at 1024 px, downsampled to every Windows icon size.

    python launcher/ikona.py"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024
BG, NEON, VIOLET, CYAN = (14, 14, 23), (255, 45, 139), (139, 92, 255), (32, 227, 255)


def gradient(size, a, b):
    """Top-left → bottom-right blend of two colours."""
    g = Image.new("RGB", (size, size))
    px = g.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * size - 2)
            px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return g


def draw():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bg = Image.new("L", (S, S), 0)
    ImageDraw.Draw(bg).rounded_rectangle((24, 24, S - 24, S - 24), radius=210, fill=255)
    img.paste(Image.new("RGBA", (S, S), BG + (255,)), (0, 0), bg)
    # the "N": two posts and a diagonal, as one shape
    n = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(n)
    l, r, t, b, w = 250, 774, 230, 794, 150
    d.rectangle((l, t, l + w, b), fill=255)
    d.rectangle((r - w, t, r, b), fill=255)
    d.polygon([(l, t), (l + w, t), (r, b), (r - w, b)], fill=255)
    glow = n.filter(ImageFilter.GaussianBlur(38))
    img.paste(Image.new("RGBA", (S, S), NEON + (150,)), (0, 0), glow.point(lambda v: v * 0.9))
    img.paste(gradient(S, NEON, VIOLET).convert("RGBA"), (0, 0), n)
    # the cut: a cyan slash across, with a dark gap so the N looks sliced
    cut = Image.new("L", (S, S), 0)
    ImageDraw.Draw(cut).line((150, 700, 874, 330), fill=255, width=46)
    gap = Image.new("L", (S, S), 0)
    ImageDraw.Draw(gap).line((150, 700, 874, 330), fill=255, width=110)
    img.paste(Image.new("RGBA", (S, S), BG + (255,)), (0, 0), Image.composite(gap, Image.new("L", (S, S), 0), n))
    img.paste(Image.new("RGBA", (S, S), CYAN + (170,)), (0, 0), cut.filter(ImageFilter.GaussianBlur(22)))
    img.paste(Image.new("RGBA", (S, S), CYAN + (255,)), (0, 0), cut)
    return img.crop((0, 0, S, S))


if __name__ == "__main__":
    out = Path(__file__).with_name("neoncut.ico")
    im = draw()
    sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
    im.save(out, sizes=sizes)
    im.resize((256, 256), Image.LANCZOS).save(out.with_name("neoncut_nahled.png"))
    check = Image.open(out)
    assert set(check.info.get("sizes", [])) >= {(16, 16), (32, 32), (48, 48), (256, 256)}, check.info
    print("ikona:", out, sorted(check.info["sizes"]))
