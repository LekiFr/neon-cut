"""Timeline → video. Each chunk is one ffmpeg graph (clips + camera moves + effects + stickers + text);
chunks render two at a time (Quick Sync / x264), then concat + loudness-normalised AAC."""
import json
import re
import time
from pathlib import Path

from . import media
from .config import AUDIO_BITRATE, FPS, H, SR, TARGET_LUFS, W

PIP_WIDTH = 0.30                   # corner webcam: default share of the output width
TV = "if(isnan(t),0,t)"            # t is NaN while a filter initialises


T = "it"                           # zoompan: input timestamp of the frame


def _ease(t0, d, var=T):                # var: "it" inside zoompan, TV in overlay / other filters
    return f"(1-pow(1-clip(({var}-{t0:.3f})/{d:.3f},0,1),3))"


def motion(m, w, h):
    """Virtual camera: zoom / HUD focus / shake. zoompan is evaluated per frame (crop's w/h are not)."""
    base = float(m.get("base", 1.0))
    z = [f"{base:.4f}"]
    if m.get("push"):
        z.append(f"{m['push']:.5f}*{T}")
    for p in m.get("punch", []):
        z.append(f"{p['z'] - base:.4f}*{_ease(max(0.0, p['t']), p['d'])}")
    if m.get("trans") == "whip":
        z.append(f"0.32*pow(1-clip({T}/0.22,0,1),2)")
    c0 = m.get("center", [0.5, 0.5])                 # camera recordings: zoom into the game part
    cx, cy = [f"{c0[0]:.3f}"], [f"{c0[1]:.3f}"]
    for f in m.get("focus", []):
        a = 0.07 if f.get("fast") else 0.25           # face zoom snaps in
        env = f"{_ease(f['t'], a)}*(1-{_ease(f['t'] + a + f['hold'], 0.25)})"
        z.append(f"{f['z'] - base:.3f}*{env}")
        cx.append(f"{f['x'] - c0[0]:.3f}*{env}")
        cy.append(f"{f['y'] - c0[1]:.3f}*{env}")
    sx, sy = ["0"], ["0"]
    k = w / W
    for s in m.get("shake", []):
        env = f"gte({T},{s['t']:.3f})*exp(-({T}-{s['t']:.3f})*9)"
        sx.append(f"{s['a'] * k:.1f}*{env}*sin(({T}-{s['t']:.3f})*71)")
        sy.append(f"{s['a'] * 0.7 * k:.1f}*{env}*cos(({T}-{s['t']:.3f})*53)")
    if len(z) == 1 and base == 1.0 and len(sx) == 1:
        return ""
    Z = "max(1,(" + "+".join(z) + "))"
    return (f",zoompan=z='{Z}':d=1:s={w}x{h}:fps={FPS}:"
            f"x='clip(iw*({'+'.join(cx)})-iw/zoom/2+{'+'.join(sx)},0,iw-iw/zoom)':"
            f"y='clip(ih*({'+'.join(cy)})-ih/zoom/2+{'+'.join(sy)},0,ih-ih/zoom)'")


def clip_filter(c, idx, w, h):
    n = c["frames"]
    if c["kind"] == "freeze":
        f = f"[{idx}:v]trim=end_frame=1,loop=loop={n}:size=1,setpts=N/{FPS}/TB"
    else:
        f = f"[{idx}:v]setpts=(PTS-STARTPTS)/{c['speed']}"
    def crop(v):
        return f",crop=iw*{v[2] - v[0]:.4f}:ih*{v[3] - v[1]:.4f}:iw*{v[0]:.4f}:ih*{v[1]:.4f}"
    shot, cam = c.get("shot"), c.get("cam_box")
    if shot == "cam":                                 # dual screen, reaction: the camera alone, full screen
        f += crop(cam)
    elif shot in ("game", "pip"):                     # game alone (game punchline) or game + small camera
        if shot == "pip":
            f += f",split[g{idx}][c{idx}];[g{idx}]null"
        f += crop(c["game_box"])
    f += (f",fps={FPS},scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},"
          "setsar=1,format=yuv420p")
    mv = motion(c["motion"], w, h)
    f += mv + (",unsharp=5:5:0.5" if mv else "")   # zoom = upscale of 1080p source: win back some edge detail
    look = {"slowmo": "eq=contrast=1.08:saturation=1.25", "replay": "eq=saturation=0.35:contrast=1.15,vignette=PI/4",
            "freeze": "eq=saturation=1.35:contrast=1.1,vignette=PI/5"}.get(c["kind"])
    if look:
        f += "," + look
    for fx in c["fx"]:
        if fx["type"] == "glitch":
            a = max(0.0, (fx["t"] - c["src_in"]) / c["speed"])
            en = f"enable='between(t,{a:.2f},{a + 0.28:.2f})'"
            f += f",rgbashift=rh=-{int(14 * w / W)}:bh={int(14 * w / W)}:{en},noise=alls=45:allf=t:{en}"
    tr = c["motion"].get("trans")
    if tr == "whip" or c["kind"] == "freeze":
        f += ",fade=t=in:st=0:d=0.12:color=white"
    elif tr == "rewind":
        f += f",gblur=sigma=18:enable='lt(t,0.12)',fade=t=in:st=0:d=0.15:color=black"
    if shot == "pip":                                 # small camera where the user put it (default: top-left, 30 %)
        pp = c.get("pip") or {}
        cw = max(2, int(w * min(0.9, max(0.08, float(pp.get("cam_w", PIP_WIDTH))))) // 2 * 2)
        b = max(2, int(4 * w / W)) if pp.get("cam_border") else 0
        x, y = int(float(pp.get("cam_x", 0.0125)) * w), int(float(pp.get("cam_y", 0.022)) * h)
        frame = f",pad=iw+{2 * b}:ih+{2 * b}:{b}:{b}:white" if b else ""
        f += (f"[gm{idx}];[c{idx}]{crop(cam)[1:]},fps={FPS},scale={cw}:-2{frame}[cm{idx}];"
              f"[gm{idx}][cm{idx}]overlay='min(max(0,{x}),W-w)':'min(max(0,{y}),H-h)'")
    f += f",setsar=1,tpad=stop_mode=clone:stop={n},trim=end_frame={n}[v{idx}]"
    return f


def sticker(o, idx, cur, off, end, k):
    """Meme: big pop in the centre (ease-out-back); person photo: slides in from the right. Both fade out."""
    a, b = max(o["t0"], off) - off, min(o["t1"], end) - off
    T0, T1 = o["t0"] - off, o["t1"] - off
    p = f"clip(({TV}-{T0:.3f})/0.16,0,1)"
    back = f"(1+2.2*pow({p}-1,3)+1.2*pow({p}-1,2))"
    if o["kind"] == "vmeme":           # video meme: picture-in-picture bottom right, pops in
        pre = f"fps={FPS},scale=w=-2:h={int(420 * k)},"
        sc = f"scale=w='trunc(iw*max(0.05,{back})/2)*2':h=-2:eval=frame"
        x, y = f"W-w-{int(50 * k)}", f"H-h-{int(150 * k)}"
    elif o["kind"] == "meme" and o.get("box"):     # in the camera window's place (a channel's style)
        bx, by, bw = o["box"]
        pre = f"scale=w={max(2, int(bw * 1920 * k) // 2 * 2)}:h=-2,"
        sc = f"scale=w='trunc(iw*max(0.05,{back})/2)*2':h=-2:eval=frame"
        x, y = f"{bx:.4f}*W", f"{by:.4f}*H"
    elif o["kind"] == "meme":
        pre = f"scale=w=-2:h={int(620 * k)},"
        sc = f"scale=w='trunc(iw*max(0.05,{back})/2)*2':h=-2:eval=frame"
        x, y = "(W-w)/2", "(H-h)/2-30"
    else:
        pre = f"scale=w=-2:h={int(560 * k)}," if k != 1 else ""
        sc = f"scale=w='trunc(iw*max(0.05,0.6+0.4*{back})/2)*2':h=-2:eval=frame"
        x, y = f"W-w-{int(40 * k)}+{int(260 * k)}*(1-{_ease(T0, 0.2, TV)})", f"{int(110 * k)}"
    lab = f"o{idx}"
    return (f"[{idx}:v]format=rgba,{pre}setpts=PTS-STARTPTS+{a:.3f}/TB,{sc},"
            f"fade=t=out:st={max(a, T1 - 0.18):.3f}:d=0.18:alpha=1[{lab}s];"
            f"[{cur}][{lab}s]overlay=x='{x}':y='{y}':eof_action=pass:enable='between(t,{a:.3f},{b:.3f})'[{lab}]"), lab


ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: cap,{f},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,1,0,1,6,2,2,80,80,140,1
Style: punch,{f},132,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,2,0,1,9,5,2,80,80,190,1
Style: tag,{f},64,&H00FFFFFF,&H00FFFFFF,&H000000E0,&H00000000,-1,0,0,0,100,100,6,0,3,14,0,7,60,60,50,1
Style: freeze,{f},120,&H0000E5FF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,3,0,1,10,6,5,80,80,80,1
Style: title,{f},76,&H00FFFFFF,&H00FFFFFF,&H00FF2D8B,&H00000000,-1,0,0,0,100,100,3,0,3,18,0,1,70,70,90,1
Style: wasted,{f},190,&H002020C8,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,6,0,1,8,6,5,80,80,80,1
Style: passed,{f},120,&H0000B4F0,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,4,0,1,7,5,5,80,80,120,1
Style: nick,{f},70,&H00FFFFFF,&H00FFFFFF,&H00FFD200,&H00000000,-1,0,0,0,100,100,4,0,1,0,0,7,0,0,0,1
Style: respect,{f},70,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,3,0,1,5,4,5,80,80,-60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
ANIM = {
    "cap": r"{\fscx85\fscy85\t(0,80,\fscx100\fscy100)}",
    "punch": r"{\frz-3\fscx40\fscy40\t(0,110,\fscx118\fscy118)\t(110,190,\fscx100\fscy100)\fad(0,120)}",
    "tag": r"{\fad(80,80)\t(0,400,\alpha&H40&)\t(400,800,\alpha&H00&)}",
    "freeze": r"{\fscx30\fscy30\frz6\t(0,140,\fscx112\fscy112\frz-2)\t(140,240,\fscx100\fscy100\frz0)}",
    "title": r"{\fad(120,200)\move(-500,990,70,990,0,260)}",
    "wasted": r"{\fad(250,200)\fscx120\fscy120\t(0,600,\fscx100\fscy100)}",
    "passed": r"{\fad(150,250)\fscx60\fscy60\t(0,180,\fscx105\fscy105)\t(180,300,\fscx100\fscy100)}",
    "respect": r"{\fad(200,250)\pos(960,640)}",
    "nick": r"{\fad(100,250)\move(2400,910,1830,910,0,220)}",
}


def _bgr(h):
    h = h.lstrip("#")
    return f"&H{h[4:6]}{h[2:4]}{h[0:2]}&"


def nick_card(x):
    """A player's card in his channel's colours, sliding in bottom-left: dark panel, a coloured bar with a lightning
    bolt, his name glowing like neon, a small line under it. ASS drawings only: no image files."""
    X, Y, W, H = 80, 800, 720, 150
    mv = lambda dx, dy: rf"\move({X + dx - 900},{Y + dy},{X + dx},{Y + dy},0,240)\fad(0,300)"
    name = x["text"].replace("{", "(").replace("}", ")").upper()
    sub = (x.get("sub") or "").replace("{", "(").replace("}", ")")
    return [rf"{{\an7{mv(0, 0)}\p1\bord0\shad0\1c{_bgr(x['panel'])}\1a&H08&}}m 0 0 l {W} 0 {W} {H} 0 {H}{{\p0}}",
            rf"{{\an7{mv(0, 0)}\p1\bord0\shad0\blur40\1c{_bgr(x.get('prechod') or x['panel'])}\1a&H30&}}"
            rf"m {W // 2} 20 l {W - 20} 20 {W - 20} {H - 20} {W // 2} {H - 20}{{\p0}}",
            rf"{{\an7{mv(0, 0)}\p1\bord0\shad0\1c{_bgr(x['pruh'])}}}m 0 0 l 14 0 14 {H} 0 {H}{{\p0}}",
            rf"{{\an7{mv(34, 20)}\p1\bord0\shad0\blur1\1c{_bgr(x['pruh'])}}}m 22 0 l 58 0 38 44 64 44 10 108 26 58 0 58{{\p0}}",
            rf"{{\an7{mv(130, 18)}\fs70\bord9\blur12\shad0\3c{_bgr(x['zare'])}\1a&HFF&}}{name}",
            rf"{{\an7{mv(130, 18)}\fs70\bord2\blur1\shad0\3c{_bgr(x['zare'])}\1c&HFFF4F8&}}{name}",
            rf"{{\an7{mv(132, 96)}\fs34\bord0\shad0\1c{_bgr(x['pruh'])}}}{sub}"]


def write_ass(text, path, font):
    def ts(t):
        t = max(0.0, t)
        return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
    lines = []
    for x in text:
        s = x["text"].replace("{", "(").replace("}", ")").replace("\n", " ")
        if x["style"] in ("punch", "freeze", "title", "tag", "wasted", "passed", "respect", "nick"):
            s = s.upper()
        if x["style"] == "punch" and len(s.split()) > 1:
            ws = s.split()
            s = " ".join(ws[:-1]) + r" {\c&H0000E5FF&}" + ws[-1]
        if x["style"] == "nick" and x.get("sub") is not None:
            lines += [f"Dialogue: {i},{ts(x['s'])},{ts(x['e'])},nick,,0,0,0,,{t}" for i, t in enumerate(nick_card(x))]
            continue
        lines.append(f"Dialogue: 0,{ts(x['s'])},{ts(x['e'])},{x['style']},,0,0,0,,{ANIM[x['style']]}{s}")
    Path(path).write_text(ASS_HEAD.replace("{f}", font) + "\n".join(lines) + "\n", encoding="utf-8-sig")


def _esc(p):
    return str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def render(tl, takes, opts, lib, work, mix_path, out, project, preview=False):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    takes = {t["id"]: t for t in takes}
    k = 720 / H if preview else int(opts.get("res", 1080)) / H     # preview in HD (the user, 17. 12.), final Full HD
    w, h = int(W * k), int(H * k)
    import shutil
    need = tl["frames"] / FPS / 60 * (0.08 if preview else 0.2 * k * k) * 2.2 + 0.5     # GB: chunks + final + audio
    free = shutil.disk_usage(work).free / 1e9
    if free < need:
        raise RuntimeError(f"Málo místa na disku: render potřebuje ~{need:.0f} GB, volných je {free:.0f} GB. "
                           "Smaž staré projekty (data/projects je starý program).")
    enc = media.encoder(opts["encoder"])
    font, fontsdir = "Arial Black", None
    bold = sorted(lib.get("fonts", []), key=lambda f: not re.search(r"black|heavy|bold|extra", f, re.I))
    if bold:
        fontsdir, font = str(Path(bold[0]).parent), Path(bold[0]).stem.split("-")[0]
    ass = work / "text.ass"
    write_ass(tl["text"], ass, font)
    chunks, cur = [], []
    for c in tl["clips"]:
        cur.append(c)
        if len(cur) >= 10 or sum(x["frames"] for x in cur) > 25 * FPS:
            chunks.append(cur); cur = []
    if cur:
        chunks.append(cur)
    jobs = []
    for n, ch in enumerate(chunks):
        inputs, parts = [], []
        for i, c in enumerate(ch):
            dur = 0.2 if c["kind"] == "freeze" else (c["src_out"] - c["src_in"]) + 0.2
            # shortcut: no Quick Sync decoding here – measured: with ~10 inputs per chunk it stalled (> 8 min vs 96 s)
            inputs += ["-ss", f"{c['src_in']:.3f}", "-t", f"{dur:.3f}", "-i", c.get("path") or takes[c["take"]]["path"]]
            parts.append(clip_filter(c, i, w, h))
        off = ch[0]["start"] / FPS
        end = off + sum(c["frames"] for c in ch) / FPS
        g = ";".join(parts) + ";" + "".join(f"[v{i}]" for i in range(len(ch))) + f"concat=n={len(ch)}:v=1:a=0[cat]"
        cur_l, idx = "cat", len(ch)
        for li, lk in enumerate(x for x in tl.get("looks", []) if x["t1"] > off and x["t0"] < end):
            en = f"enable='between(t,{lk['t0'] - off:.3f},{lk['t1'] - off:.3f})'"
            f = (f"hue=s=0:{en},eq=brightness=-0.04:contrast=1.12:{en}" if lk["type"] == "gray"   # WASTED
                 else f"eq=contrast=1.25:saturation=1.5:{en}")                                    # vine boom
            g += f";[{cur_l}]{f}[lk{li}]"
            cur_l = f"lk{li}"
        for o in tl["overlays"]:
            if o["t1"] > off and o["t0"] < end:
                if o["kind"] == "vmeme":
                    inputs += ["-ss", f"{o.get('off', 0):.2f}", "-t", f"{o['t1'] - o['t0'] + 0.2:.2f}", "-i", o["path"]]
                else:
                    inputs += ["-framerate", str(FPS), "-loop", "1", "-t", f"{o['t1'] - o['t0'] + 0.2:.2f}", "-i", o["path"]]
                gg, cur_l = sticker(o, idx, cur_l, off, end, k)
                g += ";" + gg
                idx += 1
        if tl["text"]:
            fd = f":fontsdir='{_esc(fontsdir)}'" if fontsdir else ""
            g += f";[{cur_l}]setpts=PTS+{off:.4f}/TB,ass='{_esc(ass)}'{fd},setpts=PTS-STARTPTS[out]"
        else:
            g += f";[{cur_l}]null[out]"
        script = work / f"g{n:04d}.txt"
        script.write_text(g, encoding="utf-8")
        frames = sum(c["frames"] for c in ch)
        f = work / f"c{n:04d}.mp4"
        jobs.append((f, inputs + ["-/filter_complex", str(script), "-map", "[out]", "-an"] +
                     media.video_args(enc, final=not preview, bitrate=opts.get("bitrate", "auto")) + ["-frames:v", str(frames), "-y", str(f)]))
    # two encoders at once keeps both the CPU (filters) and the GPU (Quick Sync) busy
    running, done, t0, par, retried = [], 0, time.time(), 2, set()
    pending = list(jobs)
    while pending or running:
        while pending and len(running) < par:
            f, args = pending.pop(0)
            running.append((f, args, media.popen(args)))
        time.sleep(0.2)
        for r in list(running):
            if r[2].poll() is not None:
                running.remove(r)
                if r[2].returncode != 0 and r[0] not in retried:
                    retried.add(r[0])                   # transient (RAM / Quick Sync): retry alone
                    pending.insert(0, (r[0], r[1]))
                    par = 1
                    project.log(f"Kus {r[0].stem} selhal, zkouším znovu samostatně…", "warn")
                    continue
                if r[2].returncode != 0:
                    err = r[2].stderr.read().decode("utf-8", "replace")[-1500:].strip()
                    for x in running:
                        x[2].kill()
                    (work / f"{r[0].stem}.args.txt").write_text(" ".join(f'"{a}"' for a in r[1]), encoding="utf-8")
                    raise RuntimeError(f"Render selhal (kus {r[0].stem}, kód {r[2].returncode}): {err or 'bez hlášení'}")
                done += 1
                eta = (time.time() - t0) / done * (len(jobs) - done)
                project.progress("render", done / len(jobs), f"Render {done}/{len(jobs)} · zbývá ~{eta / 60:.0f} min")
        if project.stop:
            for x in running:
                x[2].kill()
            raise InterruptedError()
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{f.as_posix()}'\n" for f, _ in jobs), encoding="utf-8")
    project.progress("render", 0.99, "Hlasitost a finální soubor")
    pcm = ["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(mix_path)]
    meas = media.run(pcm + ["-af", f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                     check=False).stderr.decode("utf-8", "replace")
    js = json.loads(meas[meas.rfind("{"): meas.rfind("}") + 1])
    ln = (f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11:measured_I={js['input_i']}:measured_TP={js['input_tp']}:"
          f"measured_LRA={js['input_lra']}:measured_thresh={js['input_thresh']}:offset={js['target_offset']}:linear=true")
    media.run(["-f", "concat", "-safe", "0", "-i", str(lst)] + pcm +
              ["-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", ln + f",aresample={SR}", "-c:a", "aac",
               "-b:a", AUDIO_BITRATE, "-ar", str(SR), "-shortest", "-movflags", "+faststart",
               "-y", str(out)])
    for f, _ in jobs:
        f.unlink(missing_ok=True)
    return str(out)
