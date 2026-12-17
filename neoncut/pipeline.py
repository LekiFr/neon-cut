"""Stages: analyze (transcript, sound, stories) → edit (timeline, mix, render, QC, YouTube text) → export."""
import json
import shutil
import time
from pathlib import Path

from . import reference, layout, learn, ai, asr, assets, critic, dej, download, komik, kontrola, media, screen, shorts, sound, story, thumbnail
from .config import FPS, STYLES, VIDEO_EXT
from .mix import mix
from .render import render
from creative.protocol import mmss

from .timeline import Editor


def _takes(folder):
    f = Path(folder)
    files = [f] if f.is_file() else sorted(x for x in f.iterdir() if x.suffix.lower() in VIDEO_EXT)
    out = []
    for i, f in enumerate(files):
        pr = media.probe(f)
        if pr["video"] and pr["duration"] > 5:
            out.append({"id": f"t{i:02d}", "path": str(f), "name": f.name, "duration": pr["duration"]})
    return out


def assets_dir(p):
    """The project's asset pack; when it was moved (e.g. to the Desktop) the folder of the same name is found and
    remembered. A missing pack never passes silently: the video would come out without music, sounds and memes."""
    d = (p.state.get("assets_dir") or "").strip()
    if not d or Path(d).is_dir():
        return d
    name = Path(d).name
    home = Path.home()
    for cand in [home / "Desktop" / name, home / name, home / "Documents" / name] + \
            [x / name for x in (home / "Desktop").iterdir() if x.is_dir()]:
        if cand.is_dir():
            p.state["assets_dir"] = str(cand).replace("\\", "/")
            p.log(f"Asset pack byl přesunut – našel jsem ho tady: {cand}")
            return p.state["assets_dir"]
    p.log(f"POZOR: asset pack {d} neexistuje – video bude bez hudby, zvukových efektů a memů.", "warn")
    return d


def relink(p, tl):
    """A saved cut (Střižna edits) keeps file paths: after the asset pack moved, point them to its new place.
    Files still missing are reported – a video must never lose its music and sounds silently."""
    pack = assets_dir(p)
    if not pack or not tl:
        return
    new, name = Path(pack), Path(pack).name.lower()
    moved = missing = 0
    for x in [*tl.get("music", []), *tl.get("sfx", []), *tl.get("overlays", []), *tl.get("clips", [])]:
        f = x.get("path")
        if not f or Path(f).exists():
            continue
        parts = Path(f).parts
        i = max((k for k, part in enumerate(parts) if part.lower() == name), default=None)
        cand = new.joinpath(*parts[i + 1:]) if i is not None else None
        if cand and cand.exists():
            x["path"] = str(cand)
            moved += 1
        else:
            missing += 1
    if moved:
        p.log(f"Asset pack byl přesunut – {moved} souborů ve střihu přepojeno na {pack}.")
    if missing:
        p.log(f"POZOR: {missing} souborů ze střihu (hudba / zvuky / memy) nejde najít – ve videu nebudou.", "warn")


def style_for(p, o):
    """The style (+ the chosen channel's knobs) with what the user's feedback taught on top."""
    from creative.channels import knobs
    return learn.tuned(knobs(_base_style(p, o), o.get("channel")))


def _base_style(p, o):
    """Style preset, or the style measured from the reference videos (cached in the project)."""
    refs = [u for u in (o.get("refs") or []) if u and u.strip()]
    if not refs:
        return STYLES[o["style"]]
    k = reference.key(refs, o["ref_mode"])
    rp = p.state.get("ref_profile")
    if not rp or rp.get("key") != k:
        own = ai.mmproj() and not ai._proc and ai.start(p.log)
        prof = reference.profile(refs, o["ref_mode"], p)
        if own:
            ai.stop()
        rp = {"key": k, "prof": prof, "text": reference.describe(prof)}
        p.set(ref_profile=rp)
        p.log(f"Reference – styl změřen: {rp['text']}" if prof else "Reference se nepodařilo změřit – použit zvolený styl.",
              "info" if prof else "warn")
    prof = rp["prof"]
    if prof and prof.get("caption_frac", 0) > 0.35 and o["captions_mode"] == "off":
        o["captions_mode"] = "punch"
    return reference.style(o["style"], prof)


def analyze(p):
    st, o = p.state, p.options()
    p.set(stage="analyze")
    if download.is_url(st["footage_dir"]):          # a link (Úschovna, WeTransfer, Drive…): download it first
        url = st["footage_dir"].strip()
        got = download.fetch(url, p.dir / "stazeno", lambda f, m: p.progress("download", f, m), p.log)
        p.set(source_url=url, footage_dir=str(got))
        p.save()
    takes = _takes(st["footage_dir"])
    if o.get("trial_minutes") and takes:               # quick try-out: only the first N minutes (stream copy, seconds)
        trial = p.dir / "trial"
        trial.mkdir(exist_ok=True)
        left = o["trial_minutes"] * 60
        short = []
        for t in takes:
            if left <= 5:
                break
            dst = trial / t["name"]
            want = min(left, t["duration"])            # a try-out with another length must not reuse the old cut
            if not dst.exists() or abs(media.probe(dst)["duration"] - want) > 5:     # 5 s: stream copy ends on a keyframe
                media.run(["-i", t["path"], "-t", f"{left:.0f}", "-map", "0", "-c", "copy", "-y", str(dst)])
            pr = media.probe(dst)
            short.append(dict(t, path=str(dst), duration=pr["duration"]))
            left -= pr["duration"]
        takes = short
        p.log(f"Zkušební režim: jen prvních {o['trial_minutes']} minut záznamu.")
    if not takes:
        raise RuntimeError("Ve složce nejsou žádná videa.")
    p.plan([(k, t["duration"] / 60) for t in takes for k in ("asr", "sound", "ai", "screen", "dej", "kritik")])
    p.log(f"Footage: {len(takes)} videí, {sum(t['duration'] for t in takes) / 60:.1f} min.")
    lib = assets.scan(assets_dir(p), p.log)
    use_ai = o["local_ai"] and ai.available()
    units, stories, snd = [], [], {}
    for t in takes:
        p.progress("asr", 0, f"Přepis {t['name']}")
        tr = asr.transcribe(t["path"], o, p)
        asr.release()
        p.log(f"Přepis {t['name']}: {len(tr['words'])} slov.")
        p.progress("sound", 0.5, "Zvuk hry: výstřely, výbuchy, akce")
        snd[t["id"]] = sound.analyze(t["path"], tr["words"])
        if use_ai and not ai.start(p.log):
            p.log("Lokální AI se nespustila – hodnotím jen podle zvuku a jazyka.", "warn")
            use_ai = False
        p.progress("ai", 0, "Rozložení obrazu: kamera / hra")
        t["layout"] = layout.apply(layout.game_from_words(layout.detect(t["path"], p.log, use_ai), tr["words"]),
                                   o.get("layout", "auto"))
        u, s = story.build(t["id"], tr["words"], snd[t["id"]], p, use_ai)
        if use_ai and ai.mmproj():                  # what happens on screen: deaths (see screen.py)
            p.progress("screen", 0, "Co je na obrazovce")
            screen.apply(s, t["id"], screen.scan(t["path"], p.dir / "screen" / t["id"], lambda f, m: p.progress("screen", f, m)), p.log)
        units += u
        stories += s
    if use_ai and ai.start(p.log, kind="smart"):       # 2. what the recording is about: the producer watches it all
        p.progress("dej", 0, "Creative brain prochází celý záznam")
        dej.analyze(p, stories, units, takes, p.log)
        p.progress("kritik", 0, "Co do videa nepatří")   # 3. then it throws out what does not fit
        critic.review(stories, p.log)
        p.progress("kritik", 0.6, "Komik: kde se hodí vtip")   # and marks where an editor would joke (komik.py)
        komik.review(stories, units, p.log)
    if use_ai and o["web_media"]:
        story.memes(stories, units, takes, snd, p, p.dir / "frames", lib)
    st_ = style_for(p, o)
    ai.stop()
    total = sum(s["e"] - s["s"] for s in stories)
    hook = story.select(stories, units, o, st_, total)
    sel = [s for s in stories if s["selected"]]
    p.log(f"Příběhů: {len(stories)}, vybráno {len(sel)} ({sum(s['e'] - s['s'] for s in sel) / 60:.1f} min hrubě)"
          + (f", teaser: „{hook['title'] or hook['text'][:40]}“" if hook else ""))
    for t in takes:
        for s in stories:
            if s["take"] == t["id"] and not s.get("thumb"):
                s["thumb"] = media.thumbnail(t["path"], s["s"] + 1, str(p.dir / f"th_{s['id']}.jpg"))
    p.set(takes=takes, assets=lib, units=units, stories=stories, hook=hook["id"] if hook else None, stage="paper",
          scenar=story.scenar(stories, units, p.state.get("dej")))
    p.save()


def reselect(p):
    st, o = p.state, p.options()
    total = sum(s["e"] - s["s"] for s in st["stories"])
    hook = story.select(st["stories"], st["units"], o, style_for(p, o), total)
    p.set(hook=hook["id"] if hook else None, scenar=story.scenar(st["stories"], st["units"], st.get("dej")))
    p.save()


def edit(p, preview=False, manual=False):
    st, o = p.state, p.options()
    p.set(stage="edit")
    tl0 = st.get("timeline")                       # length of the video: the last cut's, else the chosen stories'
    om = tl0["frames"] / FPS / 60 if tl0 else sum(s["e"] - s["s"] for s in st["stories"] if s["selected"]) * 0.78 / 60
    p.plan(([] if manual and tl0 else [("edit", om)]) + [("mix", om), ("render", om)] + ([] if preview else [("thumbs", 1)]),
           "render_preview" if preview else "render_cbr" if str(o.get("bitrate")).endswith("cbr") else "render")
    if manual and st.get("timeline"):              # Střižna: render the user's own changes, no automatic re-edit
        p.log(f"Render schváleného střihu ({st.get('manual', 0)} zamítnutých / ručních úprav).")
        relink(p, st["timeline"])
        return _render(p, st["timeline"], preview)
    sty = style_for(p, o)
    p.log(f"Styl: {sty['label']} · text: {dict(off='bez textu', punch='jen pointy', full='celé titulky')[o['captions_mode']]}"
          f" · efekty: {'ano' if o['effects'] else 'ne'} · memy: {'ano' if o['web_media'] else 'ne'}")
    snd = {t["id"]: sound.analyze(t["path"], []) for t in st["takes"]}
    hook = next((s for s in st["stories"] if s["id"] == st.get("hook") and s["selected"]), None) if o["cold_open"] else None
    # layout (camera / game): detected once per recording and cached; older projects get it here, with the AI
    new = [t for t in st["takes"] if not layout.cached(t["path"])]
    own = bool(new) and ai.available() and o["local_ai"] and ai.start(p.log)
    for t in st["takes"]:                          # the user's choice (also back to "auto") applied every time
        words = [w for u in st["units"] if u["take"] == t["id"] for w in u["words"]]
        t["layout"] = layout.apply(layout.game_from_words(layout.detect(t["path"], p.log, bool(own)), words),
                                   o.get("layout", "auto"))
    if o["local_ai"] and ai.available() and ai.mmproj():   # HUD zooms only where the element is really on screen
        own = own or ai.start(p.log)
        if own:
            screen.hud(p, p.log)
    if own:
        ai.stop()
    screen.people(p, p.log)                        # "Dane, čau": a zoom onto his character when he is on screen
    if st.get("assets_dir"):                       # pick up memes / sounds added to the pack since the analysis
        st["assets"] = assets.scan(assets_dir(p), lambda *a: None)
    cam_take = next((t for t in st["takes"] if (t.get("layout") or {}).get("cam")), None)
    if cam_take and not (p.dir / "frame.jpg").exists():       # background of the camera editor in the app
        media.thumbnail(cam_take["path"], cam_take["duration"] * 0.4, str(p.dir / "frame.jpg"), 1600)
    ed = Editor(p, o, sty, st["takes"], st["units"], st["stories"], snd, st["assets"])
    tl = ed.run(hook)
    p.eta.resize({"edit", "mix", "render"}, tl["frames"] / FPS / 60)
    talk = ed.pr.talk.summary()                    # how the producer and the editor agreed (whole record for diagnosis)
    if st.get("scenar"):                           # NEON CUT answers the creative brain's brief, scene by scene
        st["scenar"] = story.answer(st["scenar"], tl, ed.pr.talk.items)
    (p.dir / "dialog.json").write_text(json.dumps({"summary": talk, "items": ed.pr.talk.items}, ensure_ascii=False),
                                       encoding="utf-8")
    p.log(f"Producent a střihač: {talk['proposals']} rozhodnutí, {talk['revised']} upraveno, {talk['dropped']} vypuštěno, "
          f"{talk['unresolved']} nevyřešeno ({talk['seconds']} s).")
    for x in talk["problems"]:
        p.log(f"Nevyřešeno v {mmss(x['t'])} ({x['op']}): {x['problem']} – nechal jsem to bez efektu.", "warn")
    p.set(timeline=tl, timeline_auto=None, manual=0, dialog=talk, approvals={})   # a new automatic cut replaces the Střižna changes
    p.save()
    _render(p, tl, preview)


def _render(p, tl, preview):
    st, o = p.state, p.options()
    for c in tl["clips"]:                           # camera position / frame: always the current setting
        if "pip" in c:
            c["pip"] = {k: o.get(k) for k in ("cam_x", "cam_y", "cam_w", "cam_border")}
    work = p.dir / ("preview" if preview else "render")
    t0 = time.time()
    p.log(f"Mix zvuku ({tl['frames'] / FPS / 60:.1f} min)…")
    work.mkdir(exist_ok=True)
    mix(tl, st["takes"], work / "mix.f32", p)
    enc = media.encoder(o["encoder"])
    res = "2560×1440" if int(o.get("res", 1080)) == 1440 else "1920×1080"
    how = f"x264 CBR {str(o['bitrate'])[:-3]} kbit/s" if not preview and str(o.get("bitrate")).endswith("cbr") \
        else "Intel Quick Sync" if enc == "qsv" else "x264"      # CBR is always x264 (media.video_args)
    p.log(f"Render {'náhledu 1280×720 (HD)' if preview else res + ' 30 fps'} přes {how}…")
    out = p.dir / ("preview.mp4" if preview else "neon_cut.mp4")
    render(tl, st["takes"], o, st["assets"], work, work / "mix.f32", out, p, preview)
    (work / "mix.f32").unlink(missing_ok=True)
    p.log(f"Hotovo za {(time.time() - t0) / 60:.1f} min.")
    p.set(**{"preview" if preview else "output": out.name, "rendered": time.time()})
    try:                                            # the program watches its own video: memes there, cards readable, no black
        kontrola.check(p, out, tl, p.log, use_ai=bool(o["local_ai"]))
    except Exception as e:                          # a failed check never costs the video
        p.log(f"Kontrola hotového videa se nepovedla: {e}", "warn")
    if not preview:
        p.set(qc=qc(out, tl), youtube=youtube(p, tl))
        p.progress("thumbs", 0, "Náhledové obrázky: hledám momenty")   # its own clock starts now, not at its first picture
        try:                                        # thumbnails come with every final (a failure never costs the video)
            thumbnail.make(p)
        except Exception as e:
            p.log(f"Náhledové obrázky se nepovedly: {e}", "warn")
    p.set(stage="review")
    p.save()


def make_shorts(p):
    """Clipper, only when the user asks: the 4 best moments as vertical Shorts / TikTok clips."""
    p.plan([("shorts", 1)])
    shorts.make(p)
    p.set(stage="review")
    p.save()


def davinci(p):
    from . import resolve
    tl = p.state.get("timeline") or {}
    relink(p, tl)
    p.plan([("mix", tl.get("frames", 0) / FPS / 60), ("render", tl.get("frames", 0) / FPS / 60)], "render_davinci")
    resolve.export(p)
    p.set(stage="review")
    p.save()


def make_thumbs(p):
    p.plan([("thumbs", 1)])
    thumbnail.make(p)
    p.set(stage="review")
    p.save()


def qc(out, tl):
    pr = media.probe(out)
    txt = media.run(["-i", out, "-af", "ebur128=peak=true", "-f", "null", "-"], check=False).stderr.decode("utf-8", "replace")
    lufs = float(txt[txt.rfind("I:"):].split()[1]) if "I:" in txt else None
    want = tl["frames"] / FPS
    res = {"duration": round(pr["duration"], 2), "w": pr["video"]["w"], "h": pr["video"]["h"], "fps": pr["video"]["fps"],
           "lufs": lufs, "issues": []}
    if abs(pr["duration"] - want) > 0.5:
        res["issues"].append(f"Délka {pr['duration']:.1f} s místo {want:.1f} s")
    if lufs is not None and abs(lufs - (-14)) > 1.5:
        res["issues"].append(f"Hlasitost {lufs} LUFS (cíl −14)")
    if pr["video"]["h"] not in (1080, 1440) or pr["video"]["w"] * 9 != pr["video"]["h"] * 16:
        res["issues"].append(f"Neočekávané rozlišení {pr['video']['w']}×{pr['video']['h']}")
    return res


def youtube(p, tl):
    """Chapters (YouTube rules: first 0:00, ≥ 10 s apart, ≥ 3), credits, title ideas."""
    def ts(t):
        return f"{int(t // 60)}:{int(t % 60):02d}" if t < 3600 else f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}"
    import re
    # the small AI labels half the stories "Agresivní útok / frustrace": such titles say nothing, skip them,
    # and keep chapters ≥ 60 s apart (25 chapters in 10 minutes is noise, not navigation)
    vague = re.compile(r"agresiv|agresív|frustrac|frustrác|reakc|útok|střet|stret|výstřel|výstrel|konfront|^akci?e", re.I)
    chap, last = [(0.0, "Úvod")], 0.0
    titles = {c["story"]: c["title"].strip() for c in tl["chapters"]}
    for c in tl["clips"]:
        t = c["start"] / FPS
        n = titles.get(c["story"], "")
        if c.get("story_start") and n and not vague.search(n) and t - last >= 60:
            if t < 30:
                chap[0] = (0.0, n)
            else:
                chap.append((t, n))
                last = t
    lines = [p.state["name"], ""]
    if len(chap) >= 3:
        lines += ["Kapitoly:"] + [f"{ts(t)} {n}" for t, n in chap] + [""]
    music = [m for m in tl["music"]]
    if music:
        lines += ["Hudba:"] + sorted({f"{m['name']}" + (" (zkontroluj licenci)" if m["risk"] == "unknown" else "") for m in music}) + [""]
    if tl["credits"]:
        lines += ["Obrázky:"] + sorted(set(tl["credits"])) + [""]
    text = "\n".join(lines)
    (p.dir / "youtube.txt").write_text(text, encoding="utf-8")
    return text


def export(p, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = "".join(ch for ch in p.state["name"] if ch not in '\\/:*?"<>|').strip() or "neon_cut"
    dst = folder / f"{name}.mp4"
    shutil.copy2(p.dir / p.state["output"], dst)
    (folder / f"{name}_YouTube.txt").write_text(p.state.get("youtube", ""), encoding="utf-8")
    for i, t in enumerate(p.state.get("thumbs") or [], 1):           # thumbnails and Shorts go along
        if (p.dir / t["file"]).exists():
            shutil.copy2(p.dir / t["file"], folder / f"{name}_nahled_{i}.jpg")
    for i, c in enumerate(p.state.get("shorts") or [], 1):
        if (p.dir / c["file"]).exists():
            shutil.copy2(p.dir / c["file"], folder / f"{name}_short_{i}.mp4")
    if p.state.get("shorts"):
        (folder / f"{name}_shorts.txt").write_text("\n\n".join(f"{name}_short_{i}.mp4\n{c['caption']}" for i, c in
                                                                enumerate(p.state["shorts"], 1)), encoding="utf-8")
    p.log(f"Exportováno do {dst}")
    return str(dst)


if __name__ == "__main__":       # self-check of relink() on temporary folders
    import tempfile
    from types import SimpleNamespace
    root = Path(tempfile.mkdtemp())
    (root / "Desktop" / "asset pack" / "sfx").mkdir(parents=True)
    (root / "Desktop" / "asset pack" / "sfx" / "boom.mp3").write_bytes(b"x")
    logs = []
    fake = SimpleNamespace(state={"assets_dir": str(root / "Desktop" / "asset pack")}, log=lambda m, level="info": logs.append(m))
    tl = {"sfx": [{"path": r"C:\old place\Asset Pack\sfx\boom.mp3"}, {"path": r"C:\old place\asset pack\sfx\gone.mp3"}],
          "music": [], "overlays": [], "clips": [{"take": "t00"}]}
    relink(fake, tl)
    assert tl["sfx"][0]["path"] == str(root / "Desktop" / "asset pack" / "sfx" / "boom.mp3"), tl
    assert tl["sfx"][1]["path"].endswith("gone.mp3") and "C:\\old place" in tl["sfx"][1]["path"]
    assert any("1 souborů ve střihu přepojeno" in m for m in logs) and any("1 souborů ze střihu" in m for m in logs), logs
    print("relink ok")
