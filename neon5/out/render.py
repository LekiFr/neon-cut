"""The cut → a video file. It is rendered in small pieces, two at a time; a piece that has not changed since the last render is not
rendered again, so a stopped render goes on and a small change in the cut takes only a moment."""
import hashlib
import json
import re
import shutil
import tempfile
import time
import zlib
from pathlib import Path

from .. import ff
from ..cut import timeline as T
from ..paths import read_json, replace, write_json
from ..settings import AUDIO_BITRATE, FPS, LUFS, SR, W, H

NEXT = 4.0                                        # s: a pause between two clips up to this long is read through rather than jumped over
ZT, OT = "it", "if(isnan(t),0,t)"                 # time inside zoompan / inside overlay (t is not a number while a filter starts)


def ease(t0, d, var=ZT):
    return f"(1-pow(1-clip(({var}-{t0:.3f})/{d:.3f},0,1),3))"


def camera(m, w, h):
    """Zooms, looks at a place, shakes: one zoompan, computed for every frame."""
    base = m.get("base", 1.0)
    (x0, y0) = m.get("at", (0.5, 0.5))
    z, cx, cy, sx, sy = [f"{base:.4f}"], [f"{x0}"], [f"{y0}"], ["0"], ["0"]
    if m.get("push"):
        z.append(f"{m['push']:.5f}*{ZT}")
    z += [f"{p['z'] - base:.4f}*{ease(max(0.0, p['t']), p['d'])}" + (f"*lt({ZT},{p['until']:.3f})" if "until" in p else "") for p in m.get("punch", [])]
    if m.get("trans") == "whip":
        z.append(f"0.32*pow(1-clip({ZT}/0.22,0,1),2)")
    for f in m.get("focus", []):
        on = f"{ease(f['t'], 0.25)}*(1-{ease(f['t'] + 0.25 + f['hold'], 0.25)})"
        z.append(f"{f['z'] - base:.3f}*{on}")
        cx.append(f"{f['x'] - 0.5:.3f}*{on}")
        cy.append(f"{f['y'] - 0.5:.3f}*{on}")
    for s in m.get("shake", []):
        a, on = s["a"] * w / W, f"gte({ZT},{s['t']:.3f})*exp(-({ZT}-{s['t']:.3f})*9)"
        sx.append(f"{a:.1f}*{on}*sin(({ZT}-{s['t']:.3f})*71)")
        sy.append(f"{a * 0.7:.1f}*{on}*cos(({ZT}-{s['t']:.3f})*53)")
    if len(z) == 1 and len(sx) == 1:                       # nothing moves: a fixed framing is done by the scaling, sharper and much faster
        return ""
    return (f",zoompan=z='max(1,({'+'.join(z)}))':d=1:s={w}x{h}:fps={FPS}:"
            f"x='clip(iw*({'+'.join(cx)})-iw/zoom/2+{'+'.join(sx)},0,iw-iw/zoom)':"
            f"y='clip(ih*({'+'.join(cy)})-ih/zoom/2+{'+'.join(sy)},0,ih-ih/zoom)',unsharp=5:5:0.5")


def _crop(b):
    return f"crop=iw*{b[2] - b[0]:.4f}:ih*{b[3] - b[1]:.4f}:iw*{b[0]:.4f}:ih*{b[1]:.4f}"


LOOK = {"slowmo": "eq=contrast=1.08:saturation=1.25", "freeze": "eq=saturation=1.35:contrast=1.1,vignette=PI/5"}


def shot(c, i, w, h, src, a=None):
    """The filter of one clip: [src] → [v{i}], exactly c["frames"] frames. a: where it starts in an input shared with other clips."""
    n, kind = c["frames"], c.get("shot")
    f = f"[{src}]" + (f"trim=start={a:.3f}:end={a + c['src_out'] - c['src_in'] + 0.2:.3f}," if a is not None else "")
    f += f"trim=end_frame=1,loop=loop={n}:size=1,setpts=N/{FPS}/TB" if c["kind"] == "freeze" else f"setpts=(PTS-STARTPTS)/{c['speed']}"
    if kind == "pip":
        f += f",split[g{i}][k{i}];[g{i}]null"
    if kind:
        f += "," + _crop(c["cam_box"] if kind == "cam" else c["game_box"])
    move, still, (x, y) = camera(c["motion"], w, h), c["motion"].get("base", 1.0), c["motion"].get("at", (0.5, 0.5))
    if not move and still != 1:                                # only the part that is seen is made bigger
        f += f",crop='trunc(iw/{still}/2)*2':'trunc(ih/{still}/2)*2':'clip(iw*{x}-ow/2,0,iw-ow)':'clip(ih*{y}-oh/2,0,ih-oh)'"
    f += f",fps={FPS},scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,format=yuv420p" + move
    if c["kind"] in LOOK:
        f += "," + LOOK[c["kind"]]
    for x in c.get("fx", []):
        if x["type"] == "glitch":
            a, on = x["t"] / c["speed"], int(14 * w / W)
            en = f"enable='between(t,{a:.2f},{a + 0.28:.2f})'"
            f += f",rgbashift=rh=-{on}:bh={on}:{en},noise=alls=45:allf=t:{en}"
    trans = c["motion"].get("trans")
    if trans == "whip" or c["kind"] == "freeze":
        f += ",fade=t=in:st=0:d=0.12:color=white"
    elif trans == "rewind":
        f += ",gblur=sigma=18:enable='lt(t,0.12)',fade=t=in:st=0:d=0.15:color=black"
    if kind == "pip":
        p = c["pip"]
        cw, b = max(2, int(w * p["cam_w"]) // 2 * 2), max(2, int(4 * w / W)) if p.get("cam_border") else 0
        edge = f",pad=iw+{2 * b}:ih+{2 * b}:{b}:{b}:white" if b else ""
        f += (f"[m{i}];[k{i}]{_crop(c['cam_box'])},fps={FPS},scale={cw}:-2{edge}[s{i}];"
              f"[m{i}][s{i}]overlay='min(max(0,{int(p['cam_x'] * w)}),W-w)':'min(max(0,{int(p['cam_y'] * h)}),H-h)'")
    return f + f",setsar=1,tpad=stop_mode=clone:stop={n},trim=end_frame={n}[v{i}]"


def picture(o, i, under, a0, a1, k):
    """A picture over the video ([under] → [o{i}]); a0, a1 = its time in this piece (a0 < 0: it started in the piece before)."""
    a, p = max(0.0, a0), f"clip(({OT}-{a0:.3f})/0.16,0,1)"
    back = f"(1+2.2*pow({p}-1,3)+1.2*pow({p}-1,2))"                                      # pops in with a small overshoot
    grow, pre = back, f"scale=w=-2:h={int(620 * k)}"
    x, y = "(W-w)/2", "(H-h)/2-30"
    if o.get("box"):
        bx, by, bw = o["box"]
        pre, x, y = f"scale=w={max(2, int(bw * W * k) // 2 * 2)}:h=-2", f"{bx:.4f}*W", f"{by:.4f}*H"
    elif o.get("middle"):
        pre = f"fps={FPS},scale=w=-2:h={int(760 * k)}"
    elif o["type"] == "vmeme":
        pre, x, y = f"fps={FPS},scale=w=-2:h={int(420 * k)}", f"W-w-{int(50 * k)}", f"H-h-{int(150 * k)}"
    elif o["type"] == "photo":
        pre, grow = f"scale=w=-2:h={int(560 * k)}", f"(0.6+0.4*{back})"
        x, y = f"W-w-{int(40 * k)}+{int(260 * k)}*(1-{ease(a0, 0.2, OT)})", f"{int(110 * k)}"
    return (f"[{i}:v]format=rgba,{pre},setpts=PTS-STARTPTS+{a:.3f}/TB,scale=w='trunc(iw*max(0.05,{grow})/2)*2':h=-2:eval=frame,"
            f"fade=t=out:st={max(a, a1 - 0.18):.3f}:d=0.18:alpha=1[p{i}];"
            f"[{under}][p{i}]overlay=x='{x}':y='{y}':eof_action=pass:enable='between(t,{a:.3f},{a1:.3f})'[o{i}]")


# ---------------------------------------------------------------- text (ASS subtitles)
_COLS = "Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, " \
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
# style: (size, colour, outline colour, shadow colour, spacing, border style, outline, shadow, alignment, margins l r v, how it comes in, upper case)
STYLES = {
    "cap": (84, "00FFFFFF", "00000000", "80000000", 1, 1, 6, 2, 2, (80, 80, 140), r"\fscx85\fscy85\t(0,80,\fscx100\fscy100)", False),
    "punch": (132, "00FFFFFF", "00000000", "96000000", 2, 1, 9, 5, 2, (80, 80, 190), r"\frz-3\fscx40\fscy40\t(0,110,\fscx118\fscy118)\t(110,190,\fscx100\fscy100)\fad(0,120)", True),
    "tag": (64, "00FFFFFF", "000000E0", "00000000", 6, 3, 14, 0, 7, (60, 60, 50), r"\fad(80,80)", True),
    "freeze": (120, "0000E5FF", "00000000", "96000000", 3, 1, 10, 6, 5, (80, 80, 80), r"\fscx30\fscy30\frz6\t(0,140,\fscx112\fscy112\frz-2)\t(140,240,\fscx100\fscy100\frz0)", True),
    "title": (76, "00FFFFFF", "00FF2D8B", "00000000", 3, 3, 18, 0, 1, (70, 70, 90), r"\fad(120,200)\move(-500,990,70,990,0,260)", True),
    "wasted": (190, "002020C8", "00000000", "64000000", 6, 1, 8, 6, 5, (80, 80, 80), r"\fad(250,200)\fscx120\fscy120\t(0,600,\fscx100\fscy100)", True),
    "passed": (120, "0000B4F0", "00000000", "64000000", 4, 1, 7, 5, 5, (80, 80, 120), r"\fad(150,250)\fscx60\fscy60\t(0,180,\fscx105\fscy105)\t(180,300,\fscx100\fscy100)", True),
    "respect": (70, "00FFFFFF", "00000000", "64000000", 3, 1, 5, 4, 5, (80, 80, 0), r"\fad(200,250)\pos(960,640)", True),
    "nick": (70, "00FFFFFF", "00FFD200", "00000000", 4, 1, 0, 0, 7, (0, 0, 0), "", True),
}


def _bgr(c):
    return f"&H{c[5:7]}{c[3:5]}{c[1:3]}&"


def _card(x):
    """A co-player's card in the colours of his channel; slides in at the bottom left."""
    w, h = 720, 150
    mv = lambda dx, dy: rf"\an7\move({dx - 820},{800 + dy},{80 + dx},{800 + dy},0,240)\fad(0,300)\bord0\shad0"
    name, sub = _safe(x["text"]).upper(), _safe(x.get("sub") or "")
    return [rf"{{{mv(0, 0)}\p1\1c{_bgr(x['panel'])}\1a&H08&}}m 0 0 l {w} 0 {w} {h} 0 {h}",
            rf"{{{mv(0, 0)}\p1\blur40\1c{_bgr(x.get('blend') or x['panel'])}\1a&H30&}}m {w // 2} 20 l {w - 20} 20 {w - 20} {h - 20} {w // 2} {h - 20}",
            rf"{{{mv(0, 0)}\p1\1c{_bgr(x['bar'])}}}m 0 0 l 14 0 14 {h} 0 {h}",
            rf"{{{mv(34, 20)}\p1\blur1\1c{_bgr(x['bar'])}}}m 22 0 l 58 0 38 44 64 44 10 108 26 58 0 58",
            rf"{{{mv(130, 18)}\fs70\bord9\blur12\3c{_bgr(x['glow'])}\1a&HFF&}}{name}",
            rf"{{{mv(130, 18)}\fs70\bord2\blur1\3c{_bgr(x['glow'])}\1c&HFFF4F8&}}{name}",
            rf"{{{mv(132, 96)}\fs34\1c{_bgr(x['bar'])}}}{sub}"]


def _safe(s):
    return s.replace("{", "(").replace("}", ")").replace("\\", "/").replace("\n", " ")


def subtitles(texts, font):
    """ASS file of [(from, to, item)] in seconds."""
    stamp = lambda t: f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
    out = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]", "Format: " + _COLS]
    for name, (size, col, edge, back, space, border, line, shadow, align, (ml, mr, mv), _, _) in STYLES.items():
        out.append(f"Style: {name},{font},{size},&H{col},&H00FFFFFF,&H{edge},&H{back},-1,0,0,0,100,100,{space},0,{border},{line},{shadow},{align},{ml},{mr},{mv},1")
    out += ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for a, b, x in texts:
        st = STYLES.get(x["style"], STYLES["cap"])
        if x["style"] == "nick":
            lines = _card(x)
        else:
            s = _safe(x["text"])
            s = s.upper() if st[11] else s
            if x["style"] == "punch" and " " in s:                                       # the last word in yellow
                head, _, tail = s.rpartition(" ")
                s = head + r" {\c&H0000E5FF&}" + tail
            lines = ["{" + st[10] + "}" + s]
        out += [f"Dialogue: {i},{stamp(max(0, a))},{stamp(max(0, b))},{x['style'] if x['style'] in STYLES else 'cap'},,0,0,0,,{ln}" for i, ln in enumerate(lines)]
    return "\n".join(out) + "\n"


def font_of(lib):
    fonts = sorted((f for f in (lib or {}).get("fonts", []) if Path(f).is_file()), key=lambda f: not re.search(r"black|heavy|bold|extra", f, re.I))
    if not fonts:
        return "Arial Black", None
    try:
        from PIL import ImageFont
        return ImageFont.truetype(fonts[0]).getname()[0], str(Path(fonts[0]).parent)       # the real family name, not the file's
    except OSError:
        return "Arial Black", None


# ---------------------------------------------------------------- pieces
def pieces(clips):
    """Up to 10 clips / 25 s each. The borders depend on the clips themselves, so a change early in the video
    does not move all the later borders (and the finished pieces can be used again)."""
    out = [[]]
    for c in clips:
        if out[-1] and (len(out[-1]) >= 10 or sum(x["frames"] for x in out[-1]) > 25 * FPS or
                        len(out[-1]) >= 4 and zlib.crc32(f"{c['take']}{c['src_in']}".encode()) % 5 == 0):
            out.append([])
        out[-1].append(c)
    return out


def _esc(p):
    return str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"\'\''")       # an apostrophe leaves the quotes, goes in escaped and comes back


def piece(cs, tl, takes, w, h, font, fonts, folder):
    """(ffmpeg inputs, filter graph) of one piece; the text goes to a file named by its content."""
    inputs, g, runs = [], [], []
    off, end = T.t0(cs[0]), T.t1(cs[-1])
    k = h / H
    for i, c in enumerate(cs):                              # clips that go on in the recording are read once: each opening and way to the place costs seconds
        path, still = c.get("path") or takes[c["take"]]["path"], c["kind"] == "freeze"
        if runs and not still and runs[-1][0] == path and 0 <= round(c["src_in"] - runs[-1][2], 3) < NEXT:
            runs[-1][2] = c["src_out"]
            runs[-1][3].append(i)
        else:
            runs.append([path, c["src_in"], -1e9 if still else c["src_out"], [i]])
    for r, (path, a, b, ids) in enumerate(runs):
        inputs += ["-ss", f"{a:.3f}", "-t", f"{max(0.0, b - a) + 0.2:.3f}", "-i", path]             # no Quick Sync decoding: it hung with ~10 inputs
        if len(ids) > 1:
            g.append(f"[{r}:v]split={len(ids)}" + "".join(f"[r{i}]" for i in ids))
        g += [shot(cs[i], i, w, h, f"r{i}", cs[i]["src_in"] - a) if len(ids) > 1 else shot(cs[i], i, w, h, f"{r}:v") for i in ids]
    g.append("".join(f"[v{i}]" for i in range(len(cs))) + f"concat=n={len(cs)}:v=1:a=0[cat]")
    cur, n = "cat", len(runs)
    here = [(x["t0"] - off, x["t1"] - off, x) for x in tl["items"] if x["t1"] > off and x["t0"] < end]
    for j, (a, b, x) in enumerate(x for x in here if x[2]["type"] == "look" and x[2]["style"] != "none"):
        on = f"enable='between(t,{max(0, a):.3f},{b:.3f})'"
        g.append(f"[{cur}]" + (f"hue=s=0:{on},eq=brightness=-0.04:contrast=1.12:{on}" if x["style"] == "gray" else f"eq=contrast=1.25:saturation=1.5:{on}") + f"[l{j}]")
        cur = f"l{j}"
    for a, b, x in here:
        if x["type"] in T.PICTURES:
            left = f"{b - max(0.0, a) + 0.2:.2f}"
            inputs += ["-ss", f"{x.get('off', 0) + max(0.0, -a):.2f}", "-t", left, "-i", x["path"]] if x["type"] == "vmeme" else \
                ["-framerate", FPS, "-loop", 1, "-t", left, "-i", x["path"]]
            g.append(picture(x, n, cur, a, min(b, end - off), k))
            cur, n = f"o{n}", n + 1
    texts = [x for x in here if x[2]["type"] == "text"]
    if texts:
        body = subtitles([(round(a, 2), round(b, 2), x) for a, b, x in texts], font)
        f = folder / f"t_{hashlib.sha1(body.encode()).hexdigest()[:12]}.ass"
        f.write_text(body, encoding="utf-8-sig")
        g.append(f"[{cur}]ass='{_esc(f)}'" + (f":fontsdir='{_esc(fonts)}'" if fonts else "") + "[out]")
    else:
        g.append(f"[{cur}]null[out]")
    return [str(x) for x in inputs], ";".join(g)


BLACK = "blackdetect=d=0.4:pix_th=0.06,metadata=print:file=-"        # costs nothing here; reading the finished 6 GB again for it took 3 minutes


def _dark(txt, frames):
    """[[from, to], …] in seconds of the piece. Black that lasts to its end has no end written."""
    out = []
    for what, t in re.findall(r"lavfi\.black_(start|end)=([\d.]+)", txt):
        if what == "start":
            out.append([float(t), frames / FPS])
        elif out:
            out[-1][1] = float(t)
    return out


def black(video):
    """[(from, to), …]: black places of a finished video at least 0.4 s long, as the pieces saw them while they were made."""
    d, out = read_json(_parts(video)) or {}, []
    for name, at in sorted(d.get("parts", {}).items(), key=lambda x: x[1]):
        for a, b in d.get("black", {}).get(name, []):
            a, b = a + at / FPS, b + at / FPS
            if out and a - out[-1][1] < 1.5 / FPS:                                      # goes on from the piece before
                out[-1][1] = b
            else:
                out.append([a, b])
    return [(a, b) for a, b in out if b - a >= 0.4]


def _encode(jobs, progress, log):
    """Runs the missing pieces, two at once. One that fails is tried again alone (memory, a busy graphics card)."""
    todo, live, done, tried = [j for j in jobs if not j[0].exists()], [], 0, set()
    total, at_once = len(todo), 2
    if total < len(jobs):
        log(f"Z minulého renderu použiju {len(jobs) - total} z {len(jobs)} hotových částí.")
    try:
        while todo or live:
            while todo and len(live) < at_once:
                f, args, frames = todo.pop(0)
                err = tempfile.TemporaryFile()
                part = f.with_suffix(".part.mp4")
                live.append((ff.start(args + ["-frames:v", frames, "-y", part], err), (f, args, frames), part, err))
            time.sleep(0.15)
            for x in list(live):
                p, job, part, err = x
                if p.poll() is None:
                    continue
                live.remove(x)
                if p.returncode == 0 and part.exists() and part.stat().st_size > 1000:
                    err.seek(0)
                    write_json(job[0].with_suffix(".json"), _dark(err.read().decode("utf-8", "replace"), job[2]))
                    replace(part, job[0])
                    done += 1
                elif job[0] not in tried:
                    tried.add(job[0])
                    todo.insert(0, job)
                    at_once = 1
                    log(f"Část {jobs.index(job) + 1} se nepovedla, zkouším ji znovu samostatně.", "warn")
                else:
                    err.seek(0)
                    raise RuntimeError(f"Render části {jobs.index(job) + 1} selhal: {err.read().decode('utf-8', 'replace')[-800:].strip() or 'bez hlášení'}")
                err.close()
            progress((len(jobs) - total + done) / len(jobs), f"Část {len(jobs) - total + done} z {len(jobs)}")
    finally:
        for p, *_ in live:                                                              # stopped or failed: nothing stays running
            p.kill()
            p.wait()


def _parts(video):
    return Path(video).with_suffix(".parts.json")


def _us(n):
    """The microsecond picture n starts in, rounded up: a seek never lands before it, and pieces joined at such times never drift."""
    return -(-n * 10 ** 6 // FPS)


def _again(jobs, video):
    """A finished video is its pieces one after another, each starting with a whole picture. The pieces themselves are deleted (they are
    as big as the video), so those that have not changed are copied back out of it: seconds instead of minutes of encoding."""
    d = read_json(_parts(video)) or {}
    if not Path(video).is_file() or d.get("key") != ff.key(video):
        return
    for f, _, frames in jobs:
        if f.name in d["parts"] and not f.exists():
            part = f.with_suffix(".part.mp4")
            ff.run(["-ss", f"{_us(d['parts'][f.name]) / 1e6:.6f}", "-i", video, "-map", "0:v", "-frames:v", frames, "-c", "copy", "-y", part], check=False)
            at = ff.times(part) if part.exists() and part.stat().st_size > 1000 else []
            if len(at) == frames and at[0] == 0 and abs(at[-1] - (frames - 1) / FPS) < 1e-3:   # 0.01 s off in every piece made the picture 0.9 s shorter than the sound
                write_json(f.with_suffix(".json"), d.get("black", {}).get(f.name, []))
                replace(part, f)
            else:                                                    # not exactly the piece: it is encoded again
                part.unlink(missing_ok=True)


def loudness(pcm):
    """One even gain to the wanted loudness and a limiter for the few peaks that do not fit under the ceiling (0.08 % of the samples).
    loudnorm quietly turns to another mode when they do not: its gain moved between 7.8 and 12.8 dB in one video, 30 times slower."""
    gain, f = 0.0, "anull"
    for _ in range(2):                                                                  # the limiter takes a little away: measured again with it
        txt = ff.run(pcm + ["-af", f + ",ebur128=framelog=quiet", "-f", "null", "-"]).stderr.decode("utf-8", "replace")
        now = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", txt)[-1])
        if now <= -69:                                                                  # silence: nothing to measure
            return "anull"
        gain += LUFS - now
        f = f"volume={gain:.2f}dB,alimiter=limit=0.84:attack=5:release=50:level=disabled:latency=1"
    return f


def render(tl, takes, opts, lib, folder, sound, out, progress, log, preview=False, last=None):
    """folder keeps the finished pieces. The file `out` appears only when it is whole. last: a finished video to take unchanged pieces from
    (else the one `out` replaces)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    takes = {t["id"]: t for t in takes}
    h = 720 if preview else opts["res"]
    w = h * 16 // 9
    need, free = T.seconds(tl) / 60 * (0.08 if preview else 0.23 * (h / 1080) ** 2) * 2.2 + 0.5, shutil.disk_usage(folder).free / 1e9
    if free < need:
        raise RuntimeError(f"Málo místa na disku: render potřebuje asi {need:.0f} GB, volných je {free:.0f} GB.")
    enc = ff.encoder(opts["encoder"])
    (font, fonts), quality = font_of(lib), ff.encode_args(enc, not preview, opts["bitrate"])
    jobs = []
    for cs in pieces(tl["clips"]):
        inputs, graph = piece(cs, tl, takes, w, h, font, fonts, folder)
        frames = sum(c["frames"] for c in cs)
        name = hashlib.sha1(json.dumps([inputs, graph, quality, frames, [ff.key(p) for i, p in zip(inputs, inputs[1:]) if i == "-i"]], default=str).encode()).hexdigest()[:16]
        script = folder / f"g_{name}.txt"
        script.write_text(f"{graph.removesuffix('[out]')},{BLACK}[out]", encoding="utf-8")
        jobs.append((folder / f"p_{name}.mp4", inputs + ["-/filter_complex", script, "-map", "[out]", "-an", *quality], frames))
    used = {j[0].name for j in jobs}
    for f in folder.glob("p_*.mp4"):                                                    # pieces of older versions of the cut
        if f.name not in used:
            f.unlink(missing_ok=True)
            f.with_suffix(".json").unlink(missing_ok=True)
    pcm, track, err = ["-f", "f32le", "-ar", SR, "-ac", 2, "-i", sound], folder / "sound.m4a", tempfile.TemporaryFile()
    aac = ff.start([*pcm, "-af", loudness(pcm), "-c:a", "aac", "-b:a", "160k" if preview else AUDIO_BITRATE, "-y", track], err)
    try:                                                                                # one core for minutes: the picture is made meanwhile
        _again(jobs, last or out)
        _encode(jobs, lambda f, m: progress(0.95 * f, m), log)
        while aac.poll() is None:
            progress(0.95, "Dokončuju zvuk")
            time.sleep(0.15)
        if aac.returncode:
            err.seek(0)
            raise RuntimeError(f"Zvuk videa se nepovedlo uložit: {err.read().decode('utf-8', 'replace')[-800:].strip()}")
    finally:
        aac.kill()
        aac.wait()
        err.close()
    progress(0.96, "Skládám výsledný soubor")
    starts, at, parts = {}, 0, folder / "list.txt"
    for f, _, frames in jobs:
        starts[f.name], at = at, at + frames
    parts.write_text("".join(f"file '{f.as_posix().replace("'", r"'\''")}'\nduration {(_us(starts[f.name] + n) - _us(starts[f.name])) / 1e6:.6f}\n" for f, _, n in jobs), encoding="utf-8")
    out = Path(out)
    tmp = out.with_suffix(".part.mp4")
    ff.run(["-f", "concat", "-safe", 0, "-i", parts, "-i", track, "-map", "0:v", "-map", "1:a", "-c", "copy", "-shortest", "-movflags", "+faststart", "-y", tmp])
    track.unlink()
    replace(tmp, out, lambda: progress(0.98, f"Nové video je hotové, ale {out.name} má otevřené jiný program. Zavři přehrávač, ať ho můžu vyměnit."))
    write_json(_parts(out), {"key": ff.key(out), "parts": starts, "black": {j[0].name: d for j in jobs if (d := read_json(j[0].with_suffix(".json")))}})
    for f in list(folder.glob("g_*.txt")) + list(folder.glob("t_*.ass")) + ([] if preview else [x for j in jobs for x in (j[0], j[0].with_suffix(".json"))]):
        f.unlink(missing_ok=True)
    return str(out)
