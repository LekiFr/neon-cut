"""The stages of the work: analyse (what is in the recording) → choose → cut → render → check. Every finished step is stored, so a
stopped or broken job goes on where it was. Steps the video can live without never stop it."""
import copy
import json
import os
import subprocess
import time
from pathlib import Path

from . import fetch, ff, learn, settings
from .brain import choose, genre, judge, llm, memes, pace, pairs, picture, plot, rank, scenes, sound, speech, viewer
from .cut import catalog, cutter, director, presets, edits
from .cut import timeline as T
from .out import check, mix, premiere, publish, render, shorts, thumbs
from .paths import APP, NO_WINDOW, VIDEO_EXT, bare, desktop, mmss, replace

RULES = "PRAVIDLA_STRIHU.txt"
TIGHT = 0.94                                                        # the share of the planned length that stays when the pauses go; measured again with every choice


# ---------------------------------------------------------------- the user's files
def footage(path):
    """[{id, path, name, duration}] of the videos in a folder or of one file."""
    f = Path(path)
    out = []
    for x in [f] if f.is_file() else sorted(x for x in f.iterdir() if x.suffix.lower() in VIDEO_EXT):
        i = ff.probe(x)
        if i["video"] and i["duration"] > 5:
            out.append({"id": f"t{len(out):02d}", "path": str(x), "name": x.name, "duration": i["duration"]})
    return out


def recordings(p, job, choice):
    """What the user has chosen as recordings of the game; one with the camera in a file of its own knows it (brain/pairs.py). The two kinds may lie in a folder each."""
    src = Path(p.state["footage"])
    videos, folders = footage(src), []
    if not videos:
        folders = sorted({x.parent.name for x in src.glob("*/*") if x.suffix.lower() in VIDEO_EXT})
        videos = [{**v, "id": f"t{i:02d}"} for i, v in enumerate(v for d in folders for v in footage(src / d))]
    if not videos:
        raise ValueError("Není tu žádné video, které by šlo přečíst.")
    if choice == "own" and len(videos) < 2:
        raise ValueError("Máš vybráno, že kamera má zvláštní soubor, ale video je tu jen jedno. Vyber složku, kde je kamera i hra.")
    takes = p.step("pairs", [[ff.key(v["path"]) for v in videos], choice], lambda: pairs.join(videos, choice, lambda f, m: job.progress("pairs", f, m), p.log, p.dir / "zaznam"))
    if len(folders) > 1 and len(takes) == len(videos):              # they would only play one after another
        raise ValueError(f"Videa jsou ve víc složkách: {', '.join(folders)}. Webku a hru ze stejné chvíle jsem mezi nimi nenašel, vyber tedy přímo tu, kterou chceš sestříhat.")
    return takes


def _places():
    """Where a folder put aside by the user may be: beside the program, on the desktop (also in a folder there: it gets tidied up), in the documents."""
    return [APP, APP.parent, desktop(), Path.home() / "Documents", *(x for x in desktop().glob("*") if x.is_dir()), Path.home()]


def default_pack():
    """The asset pack nobody had to choose: a folder of that name."""
    return next((str(x / "asset pack") for x in _places() if (x / "asset pack").is_dir()), "")


def pack_folder(p):
    """The asset pack; one that was moved is found again by its name. A missing pack is always said aloud: the video would come
    out without music, sounds and memes."""
    d = (p.state.get("assets_dir") or "").strip()
    if not d:
        return default_pack()
    if Path(d).is_dir():
        return d
    name = Path(d).name
    for x in _places():
        if (x / name).is_dir():
            p.set(assets_dir=str(x / name))
            p.log(f"Asset pack se přesunul, našel jsem ho v {x / name}.")
            return str(x / name)
    p.warn(f"Asset pack {d} jsem nenašel – video bude bez hudby, zvuků a memů z něj.")
    return ""


def find_takes(p):
    """A recording moved elsewhere (he tidied his desktop into one folder) is found by its name and length. → those that are nowhere"""
    lost, src, takes = [], p.state.get("footage") or "", p.state.get("takes") or []
    near = lambda old: (x for n in (3, 2, 1) if n < len(old.parts) for place in _places() if (x := place.joinpath(*old.parts[-n:])).exists())
    if src and not takes and not fetch.is_url(src) and not Path(src).exists():
        p.set(footage=str(next(near(Path(src)), src)))
    for t in [x for take in takes for x in (take, *take.get("cams", []))]:                         # and the webcams
        old = Path(t["path"])
        if old.is_file():
            continue
        new = next((x for x in near(old) if x.is_file() and abs(ff.probe(x)["duration"] - t["duration"]) < 1), None)
        if not new:
            lost.append(t["path"])
            continue
        ff.moved(old, new)
        if src == t["path"]:
            p.set(footage=str(new))
        t["path"] = str(new)
        p.log(f"Záznam se přesunul, našel jsem ho v {new.parent}.")
        p.save()
    return lost


def reconnect(p):
    """A finished cut keeps paths of files; after the pack moved they point to its new place."""
    root = pack_folder(p)
    if not root:
        return
    name, n = Path(root).name.lower(), 0
    for x in p.state["timeline"]["items"] + p.state["timeline"]["clips"]:
        f = x.get("path")
        if f and not Path(f).exists():
            parts = Path(f).parts
            i = max((k for k, part in enumerate(parts) if part.lower() == name), default=None)
            if i is not None and Path(root, *parts[i + 1:]).exists():
                x["path"] = str(Path(root, *parts[i + 1:]))
                n += 1
    if n:
        p.log(f"{n} souborů ve střihu přepojeno na nové místo asset packu.")


def style_of(p, o, progress):
    """The preset + the channel + the reference videos + what the user approved."""
    ch = settings.channels().get(o["channel"]) or {}
    s = genre.apply(settings.style(o), genre.chosen(o, p.state), ch.get("genre", "akce"))
    urls = [u for u in o["refs"] if fetch.is_url(u)]
    if urls:
        prof = p.step("pace", [urls, o["ref_mode"]], lambda: pace.profile(urls, o["ref_mode"], progress, p.warn), needed=False)
        if prof:
            s = pace.style(s, prof)
            p.log("Tempo podle vzorových videí: " + pace.about(prof))
    s = learn.tuned(s, learn.in_use())
    if not o["effects"]:                                            # "Zoomy, vtipy a zvukové efekty"; memes and music have switches of their own
        s.update(punch_per_min=0, shake_per_min=0, trans_per_min=0, sfx_per_min=0, push=0, flip=1.0, close_share=0, jokes=False)
    return s


# ---------------------------------------------------------------- 1. what is in the recording
def _trial(p, takes, minutes):
    """Only the first minutes, copied without encoding: a quick try-out."""
    left, out = minutes * 60, []
    for t in takes:
        if left <= 5:
            break
        dst, want = p.dir / "trial" / f"{minutes}min_{Path(t['name']).stem}.mkv", min(left, t["duration"])
        if not dst.exists():
            dst.parent.mkdir(exist_ok=True)
            part = dst.with_suffix(".part.mkv")
            ff.run(["-i", t["path"], "-t", f"{want:.0f}", "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-y", part])
            replace(part, dst)
        d = ff.probe(dst)["duration"]
        out.append({**t, "path": str(dst), "duration": d})
        left -= d
    p.log(f"Zkouška nanečisto: jen prvních {minutes} minut záznamu.")
    return out


def analyze(p, job):
    o = p.options()
    if fetch.is_url(p.state["footage"]):
        url = p.state["footage"].strip()
        p.log("Stahuju záznam z odkazu.")
        got = fetch.fetch(url, p.dir / "stazeno", lambda f, m: job.progress("fetch", f, m))
        p.set(source_url=url, footage=str(got))
    takes = recordings(p, job, o["layout"])
    if o["trial_minutes"]:
        takes = _trial(p, takes, o["trial_minutes"])
    minutes = sum(t["duration"] for t in takes) / 60
    use_ai = o["local_ai"] and llm.installed()
    if o["local_ai"] and not use_ai:
        p.warn("Místní AI není nainstalovaná – vybírám jen podle zvuku a slov.")
    lost = [what for f, what in ((speech.SK / "model.bin", "přesnější přepis slovenštiny"), (picture.FACES, "hledání kamery podle obličeje"), (rank.EARS, "poznávání smíchu a křiku")) if not f.exists()]
    if lost:
        p.warn(f"Chybí modely ({', '.join(lost)}). Video se udělá i bez nich. Doplní je instalátor, když ho spustíš znovu.")
    each = lambda *stages: [(k, t["duration"] / 60) for t in takes for k in stages]
    job.plan(each("speech", "sound", "layout", "picture", "look", "holes") + (each("read", "plot") + [("memes", minutes), ("view", minutes / 5)] if use_ai else []))
    p.log(f"{len(takes)} videí, {minutes:.0f} minut záznamu.")
    model, names = llm.model().stem if use_ai else "", genre.names({"name": p.state["name"], "takes": takes})
    units, scs, snd = [], [], {}
    for t in takes:
        i, mark = t["id"], [ff.key(t["path"]), o["language"], o["voice_isolation"], o["glossary"]]
        n, whole = ff.probe(t["path"])["audio_streams"], ff.tracks(t["path"])
        if n > 1:
            p.log(f"{t['name']}: zvukových stop je {n}, " + ("ve videu zazní všechny." if len(whole) == n else f"ve videu zazní č. {' a '.join(str(k + 1) for k in whole)}, ostatní už v ní jsou."))
        job.progress("speech", 0, f"Přepisuju řeč: {t['name']}")
        words = speech.transcribe(t["path"], o, lambda f, m="": job.progress("speech", f, m), p.log)["words"]
        p.log(f"{t['name']}: {len(words)} slov.")
        job.progress("sound", 0, "Poslouchám hru: výstřely, výbuchy, křik")
        snd[i], heard = sound.analyze(t["path"], words), None
        speech.voice(t["path"])
        speech.release()
        if use_ai and not llm.start(p.log):
            p.warn("Místní AI se nespustila – vybírám jen podle zvuku a slov.")
            use_ai = False
        job.progress("layout", 0, "Kde je kamera a kde hra")
        ask = "own" if t.get("cams") else o["layout"] if o["layout"] in ("corner", "half") else "auto"
        found = picture.game_from_talk(p.step(f"{i}/layout", [mark[0], model, "faces", *[ask] * (ask != "auto")], lambda: picture.layout(t["path"], use_ai, ask)), words)
        t["layout"] = picture.chosen(found, o["layout"])
        if ask == "corner" and found["type"] != "corner":
            p.warn(f"{t['name']}: kameru v rohu obrazu jsem nenašel. Ve videu zůstane, jak je v záznamu, jen ji neukážu přes celý obraz.")
        if o["layout"] != "auto" and found["type"] not in picture.NOT_HALVES and (found["type"], found["cam"]) != (t["layout"]["type"], t["layout"]["cam"]):
            p.warn(f"{t['name']}: v nastavení máš jiné místo kamery, než vidím v obraze ({picture.NAMES[found['type']]}). Zkontroluj „Kde je v záznamu kamera“.")
        told = p.step(f"{i}/moments", [mark[0], t["layout"].get("game"), t["layout"].get("game_name"), picture.MOST], lambda: picture.moments(
            t, lambda f: job.progress("picture", f, "Čtu, co hra píše na obrazovku")), needed=False, empty=[])
        t["look"] = p.step(f"{i}/game", [mark[0], model, t["layout"].get("game")], lambda: genre.look(
            t, p.dir / "screen" / i, use_ai, lambda f: job.progress("look", f, "Jaká je to hra")), needed=False)
        said = [{"text": " ".join(w["w"] for w in words)}]
        if learn.in_use().get("lively") == "laugh" and genre.loud(genre.find(names, {}, said, False, [t["look"]]) if o["genre"] == "auto" else genre.chosen(o, {})):
            job.progress("look", 1, "Poslouchám smích a křik")
            heard = rank.hear(t["path"])
        t["laugh"] = heard is not None
        t["holes"] = p.step(f"{i}/holes", [mark[0], t["layout"].get("cam"), t["layout"].get("game")], lambda: picture.holes(
            t, lambda f: job.progress("holes", f, "Hledám místa, kde v záznamu chybí obraz")), needed=False, empty=[])
        t["moments"], t["films"] = told, None                           # None: nobody looked for cutscenes
        if (genre.find(names, {}, said, False, [t["look"]]) if o["genre"] == "auto" else genre.chosen(o, {}))["id"] == "pribeh":
            job.clock.also("films", t["duration"] / 60)                 # only now it is known that they will be looked for
            t["films"] = p.step(f"{i}/films", [mark[0], t["layout"].get("cam"), t["layout"].get("game")], lambda: picture.films(
                t, lambda f: job.progress("films", f, "Hledám cutscény")), needed=False, empty=[])
            if t["films"]:
                p.log(f"{t['name']}: {len(t['films'])}× cutscéna nebo rozhovor, {mmss(sum(b - a for a, b in t['films']))}. Ve videu zůstanou celé.")
        heard_at = cutter.Words([{"take": i, "words": words}], {i: speech.voice(t["path"])}).talk(i, 0, 1e9)
        cries = scenes.cries(sound.screams(*sound.his(snd[i], ff.envelope(t["path"]), heard_at)), words)
        us, ss = scenes.build(i, words, snd[i], sorted([*map(tuple, told), *cries]), t["films"] or ())
        for u in us:
            if any(min(u["e"], b) - max(u["s"], a) > 0.1 for a, b in t["holes"]):
                u["unseen"] = True
        units, scs = units + us, scs + _enliven(ss, t, o["players"])
    kind, plots, mark = None, {}, [model, [ff.key(t["path"]) for t in takes], o["language"], o["voice_isolation"], o["glossary"], len(units), sum(s["kind"] != "play" for s in scs)]
    if use_ai:
        by = {u["id"]: u for u in units}
        for t in takes:
            def read():
                mine = [u for u in units if u["take"] == t["id"]]
                notes = judge.read(p, t, mine, judge.language(o), lambda f, m="": job.progress("read", f, m))
                return [notes, {u["id"]: got for u in mine if (got := {x: u[x] for x in ("private", "gag", "gag_why", "mention") if x in u})}]
            notes, marks = p.step(f"{t['id']}/read", mark, read, needed=False, empty=[None, {}])
            for i, got in marks.items():
                by[i].update(got)
            for s in scs:                                          # the piece's name is the scene's: chapters and the list of scenes are made of it
                if s["take"] == t["id"] and s["units"] and notes:
                    s["title"] = notes[min(len(notes) - 1, int(s["s"] // judge.PIECE))]["title"]
            got = notes and p.step(f"{t['id']}/plot", mark, lambda: plot.understand(t, scs, notes, lambda f, m="": job.progress("plot", f, m)), needed=False)
            if got:
                plots[t["id"]] = got
        job.progress("plot", 1.0, "Jaký je to druh hry")
        kind = p.step("genre", mark + [[t.get("look") for t in takes]], lambda: genre.find(names, plots, units, True, [t.get("look") for t in takes]), needed=False)
        if o["web_media"]:
            p.set(genre=kind)
            lib, style = catalog.scan(pack_folder(p)), style_of(p, o, lambda *a: None)
            choose.choose(scs, units, plots, o, style)
            chosen = [s for s in scs if s["selected"]]
            want = choose.heard(chosen, by, style, lambda s, i: by[i]["selected"]) / style["meme_gap"]
            likely = sorted(scs, key=lambda s: (not s["selected"], -s["value"]))[:round(1.4 * len(chosen))]      # + what may get in when the user changes his mind

            def find():
                memes.find(likely, units, {t["id"]: t for t in takes}, snd, lib["images"], catalog.Pack(lib).videos(), want, style, lambda f, m="": job.progress("memes", f, m))
                return {u["id"]: {k: u[k] for k in ("events", "meme") if k in u} for u in units if "meme" in u or "events" in u}
            got = p.step("memes", mark + [round(want), [style[k] for k in ("meme_fit", "meme_gate", "meme_gap")], [x["name"] for x in lib["images"] + lib["videos"]]], find, needed=False, empty={})
            for u in units:
                u.update(got.get(u["id"], {}))
        for t in takes:
            t["players"] = p.step(f"{t['id']}/squad", mark, lambda: picture.squad(p, t), needed=False, empty=[]) if t["layout"].get("game_name") == "fortnite" else []
    llm.stop()
    kind = kind or genre.find(names, plots, units, False, [t.get("look") for t in takes])
    p.log(f"Žánr: {genre.GENRES[kind['id']]['label']} ({kind['why']})" + ("" if kind["sure"] else " – nejsem si jistý, stříhám opatrněji") + ". Změnit ho můžeš u stylu střihu.")
    p.set(**bare({"takes": takes, "units": units, "scenes": scs, "plots": plots, "genre": kind}), by_hand={}, stage="paper", analyzed=o)      # as after opening it again
    select(p)
    p.save()
    watch(p, job)
    llm.stop()
    p.save()


def _shots(st, o, style, now=True):
    """The chosen scenes as shots: the cutter with its timeline. now=False: only an estimate, nothing new is listened to."""
    takes = {t["id"]: t["path"] for t in st["takes"]}
    c = cutter.Cutter(T.empty(), st["takes"], st["units"], {i: ff.envelope(f) for i, f in takes.items()}, {i: sound.analyze(f, []) for i, f in takes.items()},
                      style, o["effects"] and not style.get("plain") and style.get("slowmo", True), {i: speech.voice(f, now) for i, f in takes.items()})
    c.run([s for s in st["scenes"] if s["selected"]], next((s for s in st["scenes"] if s["id"] == st.get("hook")), None) if o["cold_open"] else None)
    return c


def _paper(st, o, style):
    """How long the video will be. The cutter itself says it: what choose thinks was 3–8 % more, silences go. tight = the share that stays."""
    used, by = [s for s in st["scenes"] if s["selected"]], {u["id"]: u for u in st["units"]}
    said = choose.heard(used, by, style, lambda s, i: by[i]["selected"])
    try:
        real = T.seconds(_shots(st, o, style, now=False).tl)
        st["tight"] = round(max(0.7, min(1.1, real / said)), 3)
    except (OSError, ValueError, ZeroDivisionError):                # the recording is not here now, or nothing is chosen
        real = said * st.get("tight", TIGHT)
    st["paper"] = {"scenes": len(used), "seconds": round(real)}


def _enliven(ss, t, players):
    """The scenes of the recording t with how lively they are; one player alone is cut another way than a group of friends (brain/rank.py)."""
    one, t["cut_for"] = players == "one", players
    heard = rank.hear(t["path"]) if t.get("laugh") and not one else None
    return scenes.enliven(ss, t["id"], rank.live(ff.envelope(t["path"]), heard, one), t["duration"], rank.FINE if one else rank.W)


def select(p, by_hand=None):
    """Chooses the scenes for the current settings. by_hand: {scene: True/False} – the user's word on top; None keeps what he said before."""
    o = p.options()
    for t in p.state["takes"]:
        if t.get("cut_for", "more") != o["players"]:                # the user says it is another kind of recording than its scenes were counted for
            try:
                ss = _enliven(p.state["scenes"], t, o["players"])
            except (OSError, RuntimeError) as e:
                p.warn(f"Výběr zůstává, jak byl: záznam {t['name']} teď nejde přečíst ({e}).")
                continue
            play = {s["id"] for s in p.state["scenes"] if s["kind"] == "play" and s["take"] == t["id"]}                  # the new ones have other places
            p.set(scenes=ss, by_hand={k: v for k, v in (p.state.get("by_hand") or {}).items() if k not in play})
    if style_of(p, o, lambda *a: None).get("films") and any(t.get("films") is None for t in p.state["takes"]):
        p.warn("Cutscény v tomhle záznamu ještě nejsou najité. Spusť analýzu znovu: hotové kroky zůstanou a cutscény pak budou ve videu celé.")
    with p.lock:
        st, style, want = p.state, style_of(p, o, lambda *a: None), o["target_minutes"]
        hand, seen = {**(st.get("by_hand") or {}), **(by_hand or {})}, st.get("viewer_fix") or {}
        same = seen.get("for") == _look_of(o)                       # ticking a scene must not undo what the viewer check repaired
        for _ in range(2):                                          # the second time only when the first missed the wanted length
            tight = st.get("tight", TIGHT)
            hook = choose.choose(st["scenes"], st["units"], st.get("plots") or {}, {**o, "target_minutes": want / tight}, style)
            if same:
                viewer.again(st["scenes"], st["units"], seen["fix"])
            if hand:
                choose.by_hand(st["scenes"], st["units"], hand)
            st.update(by_hand=hand, hook=hook if next((s["selected"] for s in st["scenes"] if s["id"] == hook), False) else None)
            _paper(st, o, style)
            if not want or abs(st["paper"]["seconds"] / 60 / want - 1) < 0.03 or abs(st.get("tight", TIGHT) - tight) < 0.01:
                break
        if same:
            st["watched"] = signature(p)
    p.emit("state", keys=["scenes"])
    p.log(f"Vybráno {st['paper']['scenes']} z {len(st['scenes'])} scén, asi {mmss(st['paper']['seconds'])} videa.")


def watch(p, job):
    """The chosen scenes read by the AI as a viewer (brain/viewer.py); one round for one choice. The cut never depends on it."""
    st, o = p.state, p.options()
    if not o["local_ai"] or not llm.installed() or st.get("watched") == signature(p):
        return
    found, was = [], viewer.state(st["scenes"], st["units"])
    try:
        if not llm.start(p.log):
            return
        found = viewer.review(st["scenes"], st["units"], st.get("by_hand") or {}, lambda f, m="": job.progress("view", f, m))
    except InterruptedError:
        raise
    except Exception as e:
        p.warn(f"Kontrola očima diváka se nepovedla ({e}) – stříhám bez ní.")
    if st.get("hook") not in {s["id"] for s in st["scenes"] if s["selected"]}:
        st["hook"] = None
    _paper(st, o, style_of(p, o, lambda *a: None))
    for x in found:
        p.log(f"Kontrola diváka, {mmss(x['s'])} záznamu, {x['kind']}: {x['what']} {x['fix'] or 'Nechávám, podívej se na to.'}")
    if found:
        p.log(f"Kontrola diváka: {len(found)} nálezů, {sum(bool(x['fix']) for x in found)} opraveno. Video teď má asi {mmss(st['paper']['seconds'])}.")
    p.set(viewer=found, watched=signature(p), viewer_fix={"for": _look_of(o), "fix": viewer.changes(was, st["scenes"], st["units"])})
    p.emit("state", keys=["scenes"])


# ---------------------------------------------------------------- 2. the cut
def cut(p, job):
    """Chosen scenes → the finished timeline."""
    st, o = p.state, p.options()
    st.setdefault("by_hand", {})
    watch(p, job)
    say = lambda f, m="": job.progress("cut", f, m)
    job.progress("texts", 0, "Připravuju záběry")
    style, L, takes = style_of(p, o, say), learn.in_use(), {t["id"]: t for t in st["takes"]}
    effects = o["effects"] and not style.get("plain")
    lost = find_takes(p)
    if lost:
        raise ValueError(f"Záznam {lost[0]} už na svém místě není. Vrať ho tam, nebo založ střih znovu.")
    for t in st["takes"]:
        t["layout"] = picture.chosen(t.get("layout") or picture.layout(t["path"], False), o["layout"])
    snd = {i: sound.analyze(t["path"], []) for i, t in takes.items()}
    on = [u for u in st["units"] if u.get("selected")]
    fortnite = lambda u: takes[u["take"]]["layout"].get("game_name") == "fortnite"
    maps = [u for u in on if fortnite(u) and not takes[u["take"]]["layout"].get("cam")]           # the only place director._look_at uses it
    if effects:
        try:                                                        # a word about the map → where the map is; "Dane, čau" → where he stands
            if o["local_ai"] and llm.eyes() and any(rx.search(scenes.plain(w["w"])) for rx, *_ in picture.HUD for u in maps for w in u["words"] if "hud" not in w) and llm.start(p.log):
                job.progress("texts", 0, "Kontroluju, na co ve hře ukázat")
                picture.look_at_hud(p, takes, maps)
            if any(t.get("players") for t in takes.values()):
                job.progress("texts", 0, "Hledám spoluhráče na obraze")
                picture.look_at_people(p, takes, on)
        except InterruptedError:
            raise
        except Exception as e:
            p.warn(f"Hledání věcí na obraze se nepovedlo ({e}) – pokračuju bez něj.")
        llm.stop()
    near = effects and director.shows(style)
    if near or any(map(director.movable, takes.values())):
        try:                                                        # "mobility mínus 5" over an open inventory → a zoom to that line; the camera window goes off a menu
            n = picture.look_at_text(takes, [u for u in on if not fortnite(u)], lambda f: job.progress("texts", f, "Hledám na obrazovce text, o kterém je řeč"))
            if n and near:
                p.log(f"{n}× je na obrazovce text, o kterém je řeč nebo který si divák může přečíst. Vybraná místa přiblížím.")
        except InterruptedError:
            raise
        except Exception as e:
            p.warn(f"Čtení textu z obrazovky se nepovedlo ({e}) – stříhám bez něj.")
    lib = catalog.scan(pack_folder(p))
    if not (lib["sfx"] or lib["music"] or lib["images"] or lib["videos"]) and (o["music"] or o["web_media"] or effects):
        p.warn("Nemám žádný asset pack (složku se zvuky, hudbou a memy). Video bude bez nich. Složku vybereš na stránce Záznam.")
    rules = Path(lib["root"], RULES) if lib["root"] else None
    c = _shots(st, o, style)
    tl = c.tl
    gone = {s["id"] for s in st["scenes"] if s["selected"]} - {x["scene"] for x in tl["clips"]}
    if gone:
        p.log(f"{len(gone)}× jsem vynechal vybrané místo, kde nikdo nemluví a není slyšet ani hra.")
    pack = catalog.Pack(lib, learn.bad(L, "meme_bad") | learn.bad(L, "sfx_bad"))
    pack.lib["music"] = [m for m in lib["music"] if m["name"] not in learn.bad(L, "music_bad")]
    text = rules.read_text(encoding="utf-8-sig", errors="replace") if rules and rules.is_file() else ""
    ears = {}
    if effects and style["punch_per_min"]:                          # a zoom has to have a reason: laughter and shouting are two of them
        say(0, "Poslouchám smích a křik")
        try:
            ears = {i: rank.hear(t["path"]) for i, t in takes.items()}
        except Exception as e:
            p.warn(f"Smích a křik se nepovedlo poslechnout ({e}) – zoomy budou jen na zabití, smrti a rány.")
    d = director.Director(tl, st["takes"], st["units"], st["scenes"], c.words, snd, pack, style, o, L, text, ears)
    d.run(say)
    for w in T.check(tl, st["takes"]):
        p.warn("Oprava střihu – " + w)
    p.undo.clear()
    p.set(timeline=tl, timeline_auto=None, edits=0, approvals={}, style=style["label"], preview=None, premiere=None, stage="review", chosen_for=signature(p), fonts=lib["fonts"])
    n = {k: len(T.items(tl, k)) for k in ("meme", "vmeme", "photo", "look", "sfx", "music")}
    p.log(f"Střih hotový: {mmss(T.seconds(tl))}, {len(tl['clips'])} záběrů, {n['meme'] + n['vmeme'] + n['photo']} memů a obrázků, {n['look']} vtipů, "
          f"{n['sfx']} zvuků, {n['music']} skladeb.")
    if d.away:
        p.log(f"{d.away}× uhne okénko kamery do volnějšího rohu, protože by zakrývalo, o čem je řeč.")
    p.save()


def _look_of(o):
    """The settings the choice of scenes depends on."""
    return json.dumps({k: o[k] for k in ("genre", "players", "style", "channel", "target_minutes", "refs", "ref_mode", "local_ai")}, sort_keys=True, ensure_ascii=False)


def signature(p):
    """What the cut depends on: when it changes, the old cut no longer shows the current choice."""
    o = p.options()
    keep = {k: o[k] for k in ("genre", "style", "channel", "captions_mode", "web_media", "effects", "music", "safe_music", "cold_open", "layout", "refs", "ref_mode")}
    if o["music_where"] != "all":
        keep["music_where"] = o["music_where"]
    return json.dumps([keep, sorted(s["id"] for s in p.state["scenes"] if s["selected"]), learn.in_use().get("tune")], sort_keys=True, ensure_ascii=False)


# ---------------------------------------------------------------- 3. the video
def _minutes(p):
    tl = p.state.get("timeline")
    return T.seconds(tl) / 60 if tl else (p.state.get("paper") or {}).get("seconds", 600) / 60


def make(p, job, preview, recut=False):
    """Cuts when needed (or asked) and renders. The user's own changes are never thrown away silently: a new automatic cut is
    made only when he asks or when he has changed nothing."""
    st, o = p.state, p.options()
    fresh = st.get("timeline") and st.get("chosen_for") in (None, signature(p))        # None: a cut brought from version 4
    need = recut or not st.get("timeline") or not fresh and not st.get("edits")
    m = _minutes(p)
    job.plan(([("view", 0 if st.get("watched") == signature(p) or not o["local_ai"] else m), ("texts", m), ("cut", m)] if need else []) + [("mix", m), ("render_preview" if preview else "render", m), ("check", m)] + ([] if preview else [("chapters", m if o["local_ai"] and llm.installed() else 0), ("thumbs", 1)]))
    if need:
        cut(p, job)
        job.clock.resize(_minutes(p), "mix", "render", "render_preview", "check")
    tl = st["timeline"]
    find_takes(p)
    reconnect(p)
    for w in T.check(tl, st["takes"]):
        p.warn("Oprava střihu – " + w)
    director.windows(tl, st["units"], {t["id"]: t for t in st["takes"]}, o)      # the camera window: always as it is set now
    presets.give(tl, lambda: catalog.scan(pack_folder(p))["presets"])            # a picture the user added, a cut from an older version
    p.save()
    out, t0 = p.dir / ("preview.mp4" if preview else "neon_cut.mp4"), time.time()
    _video(p, job, tl, out, preview)
    p.log(f"{'Náhled hotový' if preview else 'Video hotové'} za {(time.time() - t0) / 60:.0f} min.")
    p.set(**{"preview" if preview else "output": out.name, "preview_at" if preview else "output_at": time.time(),
             "preview_edits" if preview else "output_edits": st.get("edits", 0)})
    p.save()
    try:                                                            # from here on nothing can cost the user the finished video
        rep = check.check(out, tl, st["takes"], p.dir / "check", preview, lambda f, m="": job.progress("check", f, m or "Kontroluju hotové video"))
        p.set(report=rep)
        for x in rep["problems"]:
            p.warn("Kontrola videa – " + x["what"])
        if not rep["problems"]:
            p.log("Kontrola hotového videa: v pořádku.")
    except InterruptedError:
        raise
    except Exception as e:
        p.warn(f"Kontrola videa se nepovedla ({e}).")
    if not preview:
        p.set(youtube=publish.description(st["name"], tl))
        try:
            if o["local_ai"] and llm.start(p.log):
                job.progress("chapters", 0, "Názvy kapitol podle toho, co hráč říká")
                publish.name_chapters(tl, st["units"], shorts.language(o))
                p.set(youtube=publish.description(st["name"], tl))
            thumbs.make(p, lambda f, m="": job.progress("thumbs", f, m))
            p.set(youtube=publish.description(publish.title(p.state), tl))
        except InterruptedError:
            raise
        except Exception as e:
            p.warn(f"Názvy kapitol a náhledovky se nepovedly ({e}).")
        finally:
            llm.stop()
    p.save()


def _video(p, job, tl, out, preview):
    st, o = p.state, p.options()
    work = p.dir / ("work_preview" if preview else "work")
    work.mkdir(exist_ok=True)
    with mix.scratch(work / "mix.f32") as snd:
        mix.mix(tl, st["takes"], snd, lambda f, m="": job.progress("mix", f, m), st["units"])
        enc = ff.encoder(o["encoder"])
        p.log(f"Renderuju {'náhled 1280×720' if preview else ('2560×1440' if o['res'] == 1440 else '1920×1080')}, "
              + ("přesně 30 Mbit/s." if not preview and o["bitrate"].endswith("cbr") else {"qsv": "na grafice Intel.", "amf": "na grafice AMD.", "nvenc": "na grafice NVIDIA."}.get(enc, "na procesoru.")))
        render.render(tl, st["takes"], o, {"fonts": st.get("fonts") or []}, work, snd, out,
                      lambda f, m="": job.progress("render_preview" if preview else "render", f, m), p.log, preview)


def make_shorts(p, job):
    job.plan([("shorts", 1)])
    shorts.make(p, lambda f, m="": job.progress("shorts", f, m))
    p.save()


def make_thumbs(p, job):
    job.plan([("thumbs", 1)])
    thumbs.make(p, lambda f, m="": job.progress("thumbs", f, m), other=True)
    p.save()


def make_premiere(p, job):
    st = p.state
    if not st.get("timeline"):
        raise ValueError("Nejdřív nech video sestříhat.")
    lost = find_takes(p)
    if lost:
        raise ValueError(f"Záznam {lost[0]} už na svém místě není. Projekt pro Premiere stříhá přímo z něj, vrať ho tam.")
    native, m = premiere.program() is not None, _minutes(p)
    if native and premiere.running():
        raise ValueError("Premiere už běží. Ulož si v něm práci, zavři ho a zkus to znovu.")
    job.plan([("premiere", m)] + ([("premiere_build", m)] if native else []))
    reconnect(p)
    tl = copy.deepcopy(st["timeline"])
    T.check(tl, st["takes"])
    folder, done = p.dir / "premiere", [0.0, ""]
    out, more = premiere.project(tl, st["takes"], {"fonts": st.get("fonts") or []}, st["name"], folder, lambda f: job.progress("premiere", f, "Skládám stopy pro Premiere"), native, st["units"])
    if native:
        def told(f, what=""):
            done[:] = done if f is None else [f, what]
            job.progress("premiere_build", done[0], f"Premiere staví projekt: {done[1]}" if done[1] else "Otevírám Premiere")
        out = premiere.build(more, st["name"], folder, told, p.warn)
    p.set(premiere=str(out), premiere_edits=st.get("edits", 0))
    p.log(f"Projekt pro Premiere: {out}" if native else f"Projekt pro Premiere: v Premiere dej File → Import a vyber {out}")
    p.save()


def edit(p, op):
    """One change in the editor; the program notes what it teaches (it is used only after a test and approval)."""
    had = {x["id"] for x in (p.state.get("timeline") or {}).get("items", [])}
    before, after = edits.apply(p, op)
    learn.record(op, before, after)
    if op.get("op") in ("undo", "reset"):
        learn.forget([x for x in p.state["timeline"]["items"] if x["id"] not in had])
    p.save()


def show(path):
    """Opens the folder with this file selected."""
    if os.name == "nt":
        subprocess.Popen(f'explorer /select,"{Path(path)}"', creationflags=NO_WINDOW)


