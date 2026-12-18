"""Clipper (only on request): the 4 best moments of the recording, each cut on its own as a vertical 9:16 clip
for YouTube Shorts / TikTok – webcam on top and game below (or the game over its own blurred copy), tight jump cuts
on the pauses, big word-by-word captions, −14 LUFS."""
import subprocess
from pathlib import Path

from . import media
from .config import FPS

W, H = 1080, 1920
MIN, MAX = 15.0, 58.0                  # Shorts: up to 60 s; under 15 s a moment has no setup
GAP = 8.0                              # a clip may grow over pauses this long (they are cut out anyway)
CAM_H = 768                            # split layout: camera on top, game below (2 : 3)
FONT_DIR = "C:/Windows/Fonts"


def rate(s):
    """AI view of a story: keep-worthy, funny, with a punchline."""
    return 0.6 * s.get("ai", 0) + 0.4 * s.get("funny", s.get("ai", 0)) + (0.05 if s.get("punch") else 0)


def pick(st, n=4):
    """The n best stories as clips of 15–58 s: a short one takes its setup / reaction from the recording around
    it, a long one is cut so it ends a few seconds after the punchline. No two clips from the same minute."""
    units = {u["id"]: u for u in st["units"]}
    by_take = {}
    for u in sorted(st["units"], key=lambda u: u["s"]):
        by_take.setdefault(u["take"], []).append(u)
    rated = [s for s in st["stories"] if s["kind"] == "talk" and "ai" in s and s["e"] - s["s"] >= 4]
    out = []
    for s in sorted(rated, key=rate, reverse=True):
        line = by_take[s["take"]]
        ids = set(s["units"]) | ({s["punch"]} if s.get("punch") in units else set())
        idx = sorted(i for i, u in enumerate(line) if u["id"] in ids)
        if not idx:
            continue
        i0, i1 = idx[0], idx[-1]
        # the clip keeps only the speech (pauses are jump-cut): its length is the speech, not the window
        # (Fortnite 18. 12.: a 15 s window became a 5 s short)
        talk = lambda a, b: sum(line[i]["e"] - line[i]["s"] + 0.26 for i in range(a, b + 1))
        while talk(i0, i1) < MIN:                                  # too short: setup before, reaction after
            before = i0 > 0 and line[i0]["s"] - line[i0 - 1]["e"] < GAP
            after = i1 + 1 < len(line) and line[i1 + 1]["s"] - line[i1]["e"] < GAP
            if before and (not after or talk(i0, i1) < MIN * 0.6):
                i0 -= 1
            elif after:
                i1 += 1
            else:
                break
        end = line[i1]["e"]
        p = units.get(s.get("punch"))
        if p and end - line[i0]["s"] > MAX:                        # too long: keep what leads to the punchline
            end = min(end, p["e"] + 3)
            i1 = max(i for i in range(i0, i1 + 1) if line[i]["s"] < end)
        while line[i1]["e"] - line[i0]["s"] > MAX and i0 < i1:
            i0 += 1
        a, b = line[i0]["s"], line[i1]["e"]
        if talk(i0, i1) < MIN or any(c["take"] == s["take"] and a < c["b"] + 30 and b > c["a"] - 30 for c in out):
            continue
        out.append({"story": s["id"], "take": s["take"], "a": round(a, 2), "b": round(b, 2), "score": round(rate(s), 3),
                    "title": (s.get("title") or "").strip(), "units": [u["id"] for u in line[i0:i1 + 1]]})
        if len(out) == n:
            break
    return out


LANG = {"cs": "česky", "sk": "slovensky (ne česky)", "en": "anglicky"}


def best(p, n=4):
    """The n moments the clipper and the thumbnails use: the 12 best by the story rating, then the bigger AI
    judges each one as a stand-alone short (makes sense without the rest of the video, has a punchline) and names
    it in the video's language."""
    from . import ai
    st = p.state
    units = {u["id"]: u for u in st["units"]}
    cands = pick(st, 12)
    if not (ai.available() and p.options().get("local_ai", True) and cands):
        return cands[:n]
    if not ai.start(p.log, "smart"):
        return cands[:n]
    lang = LANG.get(p.options().get("language"), "ve stejném jazyce jako přepis (česky nebo slovensky)")
    try:
        for k, c in enumerate(cands):
            p.progress("shorts", 0.3 * k / len(cands), f"AI vybírá momenty {k + 1}/{len(cands)}")
            text = " ".join(units[u]["text"] for u in c["units"])[:1200]
            ctx = "Úsek z gaming videa (přepis řeči hráče):\n" + text
            c["viral"] = round(ai.sig(ai.yes(ctx, "Fungoval by tento úsek sám o sobě jako vtipný YouTube Short nebo TikTok "
                                                  "(je pochopitelný bez zbytku videa a má pointu nebo silnou reakci)?")), 3)
            t = ai.json_ask(ctx, f"Napiš krátký chytlavý název klipu (max 6 slov) {lang}, pravdivý, bez emoji "
                                 "a bez uvozovek.",
                            {"type": "object", "properties": {"t": {"type": "string"}}, "required": ["t"]}, 40).get("t")
            if t and len(t) > 3:
                c["title"] = " ".join(t.replace('"', "").split()[:8])
            c["score"] = round(0.5 * c["score"] + 0.5 * c["viral"], 3)
    finally:
        ai.stop()
    return sorted(cands, key=lambda c: -c["score"])[:n]


def segments(clip, units):
    """Speech pieces with the pauses cut out (jump cuts), ≤ 59 s in total."""
    segs = []
    for uid in clip["units"]:
        u = units[uid]
        a, b = u["s"] - 0.08, u["e"] + 0.18
        if segs and a - segs[-1][1] < 0.35:
            segs[-1][1] = max(segs[-1][1], b)
        else:
            segs.append([a, b])
    out, total = [], 0.0
    for a, b in segs:
        if total >= 59:
            break
        b = min(b, a + 59 - total)
        out.append((round(max(0.0, a), 3), round(b, 3)))
        total += b - a
    return out


def captions(clip, units, segs, path, split):
    """Big captions, 1–3 words at a time, placed where the eye is (between camera and game)."""
    words = [w for uid in clip["units"] for w in units[uid]["words"]]
    timeline, out = 0.0, []
    for a, b in segs:
        ws = [w for w in words if a <= w["s"] < b]
        chunk = []
        for w in ws + [None]:
            if w is not None and (not chunk or (len(chunk) < 3 and len(" ".join(x["w"] for x in chunk + [w])) <= 18)):
                chunk.append(w)
                continue
            if chunk:
                s0 = timeline + chunk[0]["s"] - a
                e0 = timeline + (w["s"] - a if w else min(b - a, chunk[-1]["e"] - a + 0.25))
                out.append((s0, max(s0 + 0.25, e0), " ".join(x["w"] for x in chunk)))
            chunk = [w] if w is not None else []
        timeline += b - a

    def ts(t):
        return f"0:{int(t // 60):02d}:{t % 60:05.2f}"
    y = CAM_H if split else 1380
    lines = [f"Dialogue: 0,{ts(s)},{ts(e)},cap,,0,0,0,,{{\\pos(540,{y})\\fscx80\\fscy80\\t(0,90,\\fscx100\\fscy100)}}"
             + t.upper().replace("{", "(").replace("}", ")") for s, e, t in out]
    Path(path).write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding\n"
        "Style: cap,Arial Black,88,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,1,0,1,8,4,5,60,60,0,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(lines) + "\n",
        encoding="utf-8-sig")


def _box(v):
    return f"crop=iw*{v[2] - v[0]:.4f}:ih*{v[3] - v[1]:.4f}:iw*{v[0]:.4f}:ih*{v[1]:.4f}"


def render(clip, take, units, out, opts, work):
    """One clip → vertical MP4."""
    lay = take.get("layout") or {}
    split = bool(lay.get("cam"))
    segs = segments(clip, units)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    ass = work / f"{Path(out).stem}.ass"
    captions(clip, units, segs, ass, split)
    inputs, parts = [], []
    for i, (a, b) in enumerate(segs):
        inputs += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", take["path"]]
        if split:          # camera on top (face zoomed in), the middle of the game below
            v = (f"[{i}:v]split[c{i}][g{i}];[c{i}]{_box(lay['cam'])},scale={W}:{CAM_H}:force_original_aspect_ratio=increase,"
                 f"crop={W}:{CAM_H}[ct{i}];[g{i}]{_box(lay['game'])},scale={W}:{H - CAM_H}:force_original_aspect_ratio=increase,"
                 f"crop={W}:{H - CAM_H}[gb{i}];[ct{i}][gb{i}]vstack")
        else:              # the whole game picture over its own blurred, enlarged copy
            v = (f"[{i}:v]split[b{i}][f{i}];[b{i}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                 f"boxblur=24:2,eq=brightness=-0.12[bg{i}];[f{i}]scale={W}:-2[fg{i}];[bg{i}][fg{i}]overlay=0:(H-h)/2-120")
        d = b - a
        parts.append(f"{v},fps={FPS},setsar=1,format=yuv420p,trim=duration={d:.3f},setpts=PTS-STARTPTS[v{i}];"
                     f"[{i}:a]aresample=48000,atrim=duration={d:.3f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:d=0.02,afade=t=out:st={max(0.0, d - 0.03):.3f}:d=0.03[a{i}]")
    n = len(segs)
    esc = str(ass).replace("\\", "/").replace(":", r"\:")
    g = ";".join(parts) + ";" + "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[cv][ca];" \
        f"[cv]ass='{esc}':fontsdir='{FONT_DIR.replace(':', chr(92) + ':')}'[vo];[ca]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[ao]"
    script = work / f"{Path(out).stem}.txt"
    script.write_text(g, encoding="utf-8")
    enc = media.encoder(opts.get("encoder", "auto"))
    args = inputs + ["-/filter_complex", str(script), "-map", "[vo]", "-map", "[ao]"] + \
        media.video_args(enc, True, opts.get("bitrate", "auto")) + ["-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart",
                                                                    "-y", str(out)]
    r = subprocess.run([media.ffmpeg_exe(), "-v", "error"] + args, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, creationflags=0x08000000)
    if r.returncode != 0 or not Path(out).exists():
        raise RuntimeError("Render klipu selhal: " + (r.stderr or "")[-300:])
    return sum(b - a for a, b in segs)


def make(p, n=4):
    """Pick and render the clips into the project folder; returns their list for the app."""
    st, o = p.state, p.options()
    clips = best(p, n)
    if not clips:
        raise RuntimeError("Nenašel jsem žádný vhodný moment na klip.")
    units = {u["id"]: u for u in st["units"]}
    takes = {t["id"]: t for t in st["takes"]}
    fortnite = any((t.get("layout") or {}).get("game_name") == "fortnite" for t in st["takes"])
    tags = "#shorts #gaming #fyp" + (" #fortnite" if fortnite else "")
    res = []
    for k, c in enumerate(clips, 1):
        p.progress("shorts", 0.3 + 0.7 * (k - 1) / len(clips), f"Klip {k}/{len(clips)}: {c['title'] or 'moment'}")
        name = f"short_{k}.mp4"
        dur = render(c, takes[c["take"]], units, p.dir / name, o, p.dir / "shorts_work")
        text = " ".join(units[u]["text"] for u in c["units"])
        res.append(dict(c, file=name, dur=round(dur, 1), text=text[:300],
                        caption=f"{c['title'] or text[:60]} {tags}".strip()))
        p.log(f"Klip {k}: {c['title'] or '–'} ({dur:.0f} s, záznam {c['a'] / 60:.1f} min)")
    game = " #fortnite" if fortnite else ""
    plat = {"TikTok": "#fyp #foryou #gaming" + game, "YouTube Shorts": "#shorts #gaming" + game,
            "Instagram Reels": "#reels #gaming #gamer" + game}                 # ready to paste, per platform
    (p.dir / "shorts.txt").write_text("\n\n".join(
        f"{r['file']} ({r['dur']:.0f} s)\n" + "\n".join(f"{k}: {(r['title'] or r['text'][:60]).strip()} {v}" for k, v in plat.items())
        for r in res), encoding="utf-8")
    p.set(shorts=res)
    p.save()
    return res


if __name__ == "__main__":       # self-check: the length counts the speech that stays, not the pauses
    U = lambda i, a, e: {"id": f"u{i}", "take": "t", "s": a, "e": e, "story": "s1" if i < 2 else "x"}
    us = [U(i, i * 6.0, i * 6.0 + 2.5) for i in range(12)]       # 2.5 s of speech every 6 s
    st = {"units": us, "stories": [{"id": "s1", "kind": "talk", "ai": 1.0, "s": 0, "e": 8.5, "take": "t",
                                    "units": ["u0", "u1"], "punch": "u1"}]}
    c = pick(st, 1)[0]
    assert sum(us[int(u[1:])]["e"] - us[int(u[1:])]["s"] + 0.26 for u in c["units"]) >= MIN, c
    print("shorts ok", len(c["units"]), "vět")
