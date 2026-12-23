"""Shots, effects and the finished file on a made-up recording."""
import copy
import re
from types import SimpleNamespace
from unittest import mock

import numpy as np

from neon5 import ff, pipeline, settings
from neon5.cut import catalog, cutter, director, edits, rules
from neon5.cut import timeline as T
from neon5.out import check, mix, render
from neon5.tests import fake


def make(style="dynamic", rules_text="", cam=False, st=None, **opts):
    takes, us, ss, snd, env = fake.material()
    if cam:
        takes[0]["layout"] = {"type": "split_v", "game": [0, 0, 0.5, 1], "cam": [0.5, 0, 1, 1], "game_name": "other"}
    o = fake.options(style=style, **opts)
    st, tl = st or settings.style(o), T.empty()
    lib = catalog.scan(fake.media()[1])
    by = {u["text"][:8]: u for u in us}
    by["Ty vole,"].update(meme={"key": "Surprised Koala", "fit": 0.9, "strength": 9.0, "still": None}, events=["surprise"])
    by["Umřel js"].update(gag="smrt", gag_why="spadl")
    cut = cutter.Cutter(tl, takes, us, env, snd, st, not st.get("plain"))
    cut.run(ss, next((s for s in ss if s["punch"]), None))
    d = director.Director(tl, takes, us, ss, cut.words, snd, catalog.Pack(lib), st, o, {}, rules_text)
    real = catalog.online
    catalog.online = lambda: False
    try:
        d.run()
    finally:
        catalog.online = real
    return tl, takes, o, lib, us, cut


def test_shots():
    tl, takes, _, _, us, cut = make()
    f = 0
    for c in tl["clips"]:
        assert c["start"] == f and c["frames"] > 1
        f += c["frames"]
        for w in cut.words.between("t00", 0, 90):
            if c["kind"] == "talk":
                for e in (c["src_in"], c["src_out"]):
                    assert not w["s"] + 0.03 < e < w["e"] - 0.03, f"řez uvnitř slova {w['w']}"
    assert tl["frames"] == f
    main = [c for c in tl["clips"] if c["kind"] in ("talk", "action", "slowmo")]
    assert all(a["src_out"] <= b["src_in"] + 0.01 for a, b in zip(main, main[1:])), "něco by ve videu zaznělo dvakrát"
    heard = sum(1 for w in cut.words.between("t00", 0, 90) if any(c["src_in"] <= w["s"] < c["src_out"] for c in main))
    assert heard == sum(len(u["words"]) for u in us), "chybí slova z vybraných scén"
    assert {"hook", "slowmo", "freeze"} <= {c["kind"] for c in tl["clips"]}


def test_the_music_fits_the_game():
    """The mood of the video follows from the game: a horror used to get a calm or a funny tune like any other."""
    from neon5.brain import genre
    calm, fight, joke, scare = ({g: director.feeling(x["music"], n, ev)[0] for g, x in genre.GENRES.items()} for n, ev in ((0, []), (3, []), (0, ["fail"]), (0, ["scared"])))
    assert calm == {"akce": "hype", "komedie": "funny", "survival": "chill", "simulator": "chill", "horor": "tense", "pribeh": "chill"}
    assert fight["akce"] == "hype" and joke["komedie"] == "funny" and set(scare.values()) == {"tense"}
    assert {calm["horor"], fight["horor"], joke["horor"]} == {"tense"} and "funny" not in (calm["pribeh"], fight["pribeh"], joke["pribeh"])

    def heard(kind, sure=True, without=()):
        lib = catalog.scan(fake.media()[1])
        lib["music"] = [m for m in lib["music"] if m["mood"] not in without]
        with mock.patch.object(catalog, "scan", return_value=lib):
            return {m["mood"] for m in T.items(make(st=genre.apply(settings.style(fake.options()), {"id": kind, "sure": sure}))[0], "music")}
    assert heard("horor") == {"tense"} and heard("horor", False) != {"tense"} and heard("pribeh", without=("tense",)) == {"chill"}
    assert not heard("horor", without=("tense",)), "bez temné hudby v balíčku radši žádná"


def test_equal_noises_are_no_fight():
    """Doors slamming in a horror game (all about as loud) got slow motion and BOOM over an empty wall."""
    takes, us, ss, snd, env = fake.material()
    snd["t00"]["hits"] = [[t, 3.0] for t, _ in snd["t00"]["hits"]]
    tl = T.empty()
    cutter.Cutter(tl, takes, us, env, snd, settings.style(fake.options()), True).run(ss, None)
    kinds = {c["kind"] for c in tl["clips"]}
    assert "action" in kinds and not kinds & {"slowmo", "freeze"}, kinds


def test_meme_only_once():
    takes, us, ss, snd, env = fake.material()
    for u in us:
        u.update(meme={"key": "Surprised Koala", "fit": 0.9, "strength": 9.0, "still": None}, events=["surprise"])
    o = fake.options(style="hyper")
    st, tl, lib = {**settings.style(o), "meme_gap": 1}, T.empty(), catalog.scan(fake.media()[1])
    cut = cutter.Cutter(tl, takes, us, env, snd, st, True)
    cut.run(ss, None)
    real, catalog.online = catalog.online, lambda: False
    try:
        director.Director(tl, takes, us, ss, cut.words, snd, catalog.Pack(lib), st, o, {}, "").run()
    finally:
        catalog.online = real
    assert sum(x.get("title") == "Surprised Koala" for x in tl["items"]) == 1


def test_effects_have_reasons():
    tl, *_ = make("hyper")
    kinds = {x["type"] for x in tl["items"]}
    assert {"meme", "look", "sfx", "music", "text"} <= kinds, kinds
    assert all(x["why"] for x in tl["items"]) and all(p["why"] for c in tl["clips"] for p in c["motion"]["punch"])
    pics = sorted(T.items(tl, *T.PICTURES), key=lambda x: x["t0"])
    assert all(a["t1"] <= b["t0"] for a, b in zip(pics, pics[1:]))
    ids = {x["id"] for x in tl["items"]}
    assert all(x["owner"] in ids for x in tl["items"] if x.get("owner"))
    assert not T.check(copy.deepcopy(tl), [{"id": "t00", "duration": 90.0}])
    look = next(x for x in tl["items"] if x["type"] == "look" and x["style"] == "none")
    gone = T.remove_items(tl, [look["id"]])
    assert len(gone) >= 3 and not any(x.get("owner") == look["id"] for x in tl["items"]), "s vtipem musí zmizet i jeho zvuk a text"


def test_not_every_zoom_is_a_thud():
    """The owner wanted a few more effects, yet in his own videos hits are rare and soft swishes common."""
    kinds = lambda tl: [x["kind"] for x in T.items(tl, "sfx") if x["kind"] in ("impact", "whoosh") and "na „" in x["why"]]
    zooms = lambda tl: [p for c in tl["clips"] for p in c["motion"]["punch"] if not p.get("gag")]
    many = dict(punch_per_min=9.0, sfx_per_min=30.0, trans_per_min=0)
    with mock.patch.dict(settings.STYLES["dynamic"], many):
        loud = make()[0]
    with mock.patch.dict(settings.STYLES["dynamic"], hits=0.1, **many):
        soft = make()[0]
    assert len(zooms(loud)) == len(zooms(soft)) > 1 and not any(p.get("soft") for p in zooms(loud)), "stejná přiblížení, jen jiný zvuk"
    assert sum(not p.get("soft") for p in zooms(soft)) == 1 and "whoosh" in kinds(soft) and "whoosh" not in kinds(loud), (kinds(loud), kinds(soft))


def test_effects_switched_off_are_off():
    """The switch says "Zoomy, vtipy a zvukové efekty" and took away only slow motion. A meme keeps its own sound: it has another switch."""
    fx = lambda tl: [c["motion"] for c in tl["clips"] if c["motion"]["base"] != 1 or any(c["motion"][k] for k in ("push", "punch", "focus", "shake", "trans"))] + \
        [x for x in T.items(tl, "sfx", "look") if x.get("kind") != "meme_sound"]
    for style in ("calm", "dynamic", "hyper"):
        on, off = [pipeline.style_of(SimpleNamespace(state={}, log=print), fake.options(style=style, effects=e), None) for e in (True, False)]
        assert not fx(make(style, st=off, cam=True)[0]) and (style == "calm" or fx(make(style, st=on)[0])), style


def test_same_input_same_cut():
    assert make()[0] == make()[0]


def test_budget():
    calm, hyper = make("calm")[0], make("hyper")[0]
    n = lambda tl: len([x for x in tl["items"] if x["type"] == "sfx"])
    assert n(calm) < n(hyper)


def test_lets_play_is_plain():
    """A viewer's wish: a normal let's play, few cuts and no effects; a rare meme is fine."""
    tl, full = make("letsplay")[0], make("dynamic")[0]
    for c in tl["clips"]:
        m = c["motion"]
        assert c["kind"] in ("hook", "talk", "action") and m["base"] == 1.0, c["kind"]
        assert not (m["punch"] or m["shake"] or m["focus"] or m["trans"] or m.get("push")), m
    assert not T.items(tl, "look") and len(tl["clips"]) < len(full["clips"])


def test_the_owners_own_style():
    """His finished videos: hard cuts, music only under the first and the last words. The program had put 75 whips in 20 minutes
    and music everywhere."""
    with mock.patch.multiple(director, INTRO=6.0, OUTRO=4.0):                       # the made-up video is shorter than a real start and end together
        tl, all_of_it = make(channel="Slovenský let's play", music_where="ends")[0], make(channel="Slovenský let's play")[0]
    long = lambda t: sum(m["t1"] - m["t0"] for m in T.items(t, "music"))
    end = T.seconds(tl)
    assert not any(c["motion"]["trans"] for c in tl["clips"] + all_of_it["clips"])
    assert all(c["motion"]["base"] == 1 and not c["motion"]["push"] for c in tl["clips"] if c["kind"] in T.TALK), "hra stojí na místě"
    assert T.items(tl, "music") and all(m["t0"] < 1 or m["t1"] > end - 1 for m in T.items(tl, "music")) and long(tl) < long(all_of_it), (long(tl), long(all_of_it))


def test_a_meme_over_the_last_words_of_a_scene():
    """Three of the strongest moments had no meme: the scene ended right after the line and nothing would fit behind it."""
    d = director.Director.__new__(director.Director)
    d.tl, d.words = T.empty(), cutter.Words([{"take": "t", "words": [{"w": "nie", "s": k / 2, "e": k / 2 + 0.45, "p": 0.9} for k in range(20)]}])
    a, _, b, _ = [T.clip(d.tl, "t", *x) for x in ((0, 10, "s1"), (100, 110, "s2"), (200, 201, "s3"), (300, 310, "s4"))]
    T.place(d.tl)
    d.index()
    at, long = d._find_room(a, 9.95, 2.2, 1.3)
    assert abs(at - 8.6) < 0.01 and abs(long - 1.3) < 0.01, (at, long)
    assert d._find_room(a, 5, 2.2, 1.3) == (5, 2.2) and d._find_room(a, 9.95, 2.2, 1.3, 0.6)[0] is None, "video meme by překrylo řeč"
    assert d._find_room(b, T.t1(b) - 0.05, 2.2, 1.3)[0] is None, "záběr kratší než mem"


def test_his_video_memes_stand_in_the_middle():
    """In his videos a meme is in the middle or over the whole picture; the program put a small one in the corner."""
    d, C = director.Director.__new__(director.Director), lambda a, b, shot: {"start": round(a * 30), "frames": round((b - a) * 30), "shot": shot, "motion": {}}
    d.tl, d._find_room, d.next_talk = T.empty(), lambda *a: (5.0, 1.5), lambda t: (9.0, 9.5)
    what = {"path": "x.mp4", "title": "x", "off": 0.0, "dur": 3.0}
    game, face, later, sooner = [C(0, 9, "pip")], [C(0, 9, "cam")], [C(0, 5.3, "cam"), C(5.3, 9, "pip")], [C(0, 6.2, "pip"), C(6.2, 9, "cam")]
    for place, cs, mid, span in ((None, game, False, (5, 6.5)), ("middle", game, True, (5, 6.5)), ("middle", face, False, (5, 6.5)),
                                 ("middle", later, True, (5.3, 6.5)), ("middle", sooner, True, (5, 6.2))):        # not over the face: with the cut back, or till the cut to it
        d.st, d.tl["clips"], d.tl["items"] = {"meme_place": place}, cs, []
        x = d.put(cs[0], 5.0, [("vmeme", what, 3.0, 1.0)], "proč", 5)
        g = render.picture(x, 1, "v", 0.0, 1.5, 1.0)
        assert bool(x.get("middle")) == mid and ("h=760" in g and "x='(W-w)/2'" in g) == mid, g
        assert abs(x["t0"] - span[0]) < 0.01 and abs(x["t1"] - span[1]) < 0.01, (span, x["t0"], x["t1"])


def test_the_check_sees_a_small_drawing():
    """Two memes that were in the video were reported missing: the check tried sizes 19 px apart and a drawing with thin lines matched none."""
    import cv2
    r = np.random.default_rng(3)

    def drawing():
        im = np.full((329, 636, 3), 230, np.uint8)
        for _ in range(60):
            a, b = r.integers(0, [636, 329], (2, 2)).tolist()
            cv2.line(im, a, b, r.integers(0, 200, 3).tolist(), 4)
        return im
    mine, other, frame = drawing(), drawing(), cv2.GaussianBlur(r.integers(0, 255, (360, 640, 3), np.uint8), (0, 0), 9)
    frame[44:125, 441:598] = cv2.resize(mine, (157, 81), interpolation=cv2.INTER_AREA)
    for name, im in (("mine.png", mine), ("other.png", other), ("frame.jpg", frame)):
        cv2.imencode(name[-4:], im)[1].tofile(str(fake.DIR / name))
    got = [check.seen(fake.DIR / "frame.jpg", fake.DIR / n) for n in ("mine.png", "other.png")]
    assert got[0] > 0.88 and got[1] < check.SEEN_LOW, got
    cut = np.zeros((329, 636), np.uint8)                                       # the same drawing without its background: a figure standing in the game
    cv2.ellipse(cut, (318, 165), (150, 160), 0, 0, 360, 255, -1)
    small = cv2.resize(cut, (157, 81), interpolation=cv2.INTER_NEAREST) > 0
    bare = cv2.GaussianBlur(r.integers(0, 255, (360, 640, 3), np.uint8), (0, 0), 9)
    bare[44:125, 441:598][small] = cv2.resize(mine, (157, 81), interpolation=cv2.INTER_AREA)[small]
    for name, im in (("figure.png", np.dstack([mine, cut])), ("nobody.png", np.dstack([other, cut])), ("game.jpg", bare)):
        cv2.imencode(name[-4:], im)[1].tofile(str(fake.DIR / name))
    got = [check.seen(fake.DIR / "game.jpg", fake.DIR / n) for n in ("figure.png", "nobody.png")]
    assert got[0] > check.SEEN_LOW + 0.05 and got[1] < got[0] - check.SEEN_GAIN * 2, got


def test_zoom_ends_with_the_sentence():
    """It stayed to the end of the shot: up to 8 s without the game's menu, or it came 0.3 s before the cut and only flashed."""
    for style in ("dynamic", "hyper"):
        zooms = [(c, p) for c in make(style)[0]["clips"] for p in c["motion"]["punch"] if not p.get("gag")]
        long = [round(min(p.get("until", 1e9), c["frames"] / T.FPS) - p["t"], 2) for c, p in zooms]
        assert zooms and all(director.FLASH - 0.1 <= x <= director.REACT + 1.2 for x in long), (style, long)
    c, p = next(((c, p) for c, p in zooms if "until" in p), (copy.deepcopy(zooms[0][0]), {"t": 1.0, "until": 2.0, "z": 1.2, "d": 0.1}))
    c = {**c, "motion": {**c["motion"], "punch": [p]}}
    q = T.part(c, p["t"] - 0.2, p["until"] + 0.2)["motion"]["punch"][0]
    assert abs(q["t"] - 0.2) < 0.002 and abs(q["until"] - q["t"] - (p["until"] - p["t"])) < 0.002


def test_a_fixed_framing_needs_no_zoom_filter():
    """zoompan went over 97 % of a video: slow, and a slow push trembles by whole pixels. A framing that does not move is only a scale."""
    c = next(c for c in make()[0]["clips"] if c["kind"] == "talk")
    c["motion"] = {"base": 1.06, "push": 0.0, "punch": [], "focus": [], "shake": [], "trans": None}
    g = render.shot(c, 0, 1920, 1080, "0:v")
    assert "zoompan" not in g and "crop='trunc(iw/1.06/2)*2'" in g and "scale=1920:1080:" in g, g
    c["motion"]["punch"] = [{"t": 0.5, "z": 1.34, "d": 0.14}]
    g = render.shot(c, 0, 1920, 1080, "0:v")
    assert "zoompan" in g and "scale=1920:1080:" in g, g


def test_shots_that_go_on_are_read_once(tmp=fake.DIR):
    """149 of the 262 shots of a real cut went straight on in the recording, yet each opened the 50 GB file and looked for its place again.
    Read together they must give the same picture, frame for frame, and the kept-open sound the same samples."""
    tl, takes, _, lib, _, _ = make(cam=True)
    cs, real, by = [c for c in tl["clips"] if c["kind"] != "card"], render.NEXT, {t["id"]: t for t in takes}
    font, fonts = render.font_of(lib)

    def frames(part):
        inputs, graph = render.piece(part, tl, by, 320, 180, font, fonts, tmp)
        p = ff.run([*inputs, "-filter_complex", graph, "-map", "[out]", "-an", "-f", "rawvideo", "-pix_fmt", "gray", "-"])
        return np.frombuffer(p.stdout, np.uint8).reshape(-1, 180 * 320), inputs.count("-i")
    fewer = 0
    try:
        for part in render.pieces(cs)[:3]:
            render.NEXT = 0
            a, n = frames(part)
            render.NEXT = real
            b, m = frames(part)
            fewer += n - m
            assert a.shape == b.shape and len(a) == sum(c["frames"] for c in part) and np.abs(a.astype(int) - b).mean(1).max() < 0.5, (n, m, a.shape, b.shape)
    finally:
        render.NEXT = real
    assert fewer > 0
    path = takes[0]["path"]
    track = ff.Track(path, 48000)
    for at, size in ((12.34, 1.7), (0.1, 0.5), (70.02, 3.0), (89.5, 2.0)):
        a, b = ff.audio(path, 48000, at, size, 2), track.read(at, size)
        n = min(len(a), len(b))
        assert abs(len(a) - len(b)) <= 1100 and n > 20000 and np.abs(a[:n] - b[:n]).max() < 0.001, (at, len(a), len(b))


def test_rules():
    R = rules.parse("# poznámka\n[ŠOK / WTF]\nslova: co to bylo, cože\nhlas: křik\nmeme: Surprised Koala\ndélka: 2\njak často: 45\nhudba: stopka\n"
                    "[SMRT]\nslova: umřel jsem\nnesmí: neumřel\nhra: akce\ndélka: do další věty\n[PRÁZDNÉ]\nmeme: nic\n[NIKDY]\nmem přes řeč")
    assert [r["name"] for r in R] == ["ŠOK / WTF", "SMRT"] and R[0]["length"] == 2.0 and R[1]["length"] == "next"
    assert rules.said(R[0], "Ty vole, CO to bylo", True, False) == "co to bylo" and not rules.said(R[0], "co to bylo", False, False)
    assert rules.said(R[1], "Kurva, umřel jsem!", False, True) and not rules.said(R[1], "umřel jsem", False, False)
    assert not rules.said(R[1], "ještě neumřel, umřel jsem", False, True) and not rules.said({"words": ["je"]}, "Valoran", False, False)
    tl = make(rules_text="[ŠOK]\nslova: co to bylo\nmeme: Surprised Koala\nsfx: bruh\n")[0]
    assert any("tvoje pravidlo [ŠOK]" in x["why"] and x["type"] == "meme" for x in tl["items"]), tl["skipped"]


def test_check_repairs():
    tl, takes, *_ = make()
    tl["clips"][2]["src_out"] = 500.0
    tl["items"].append({"id": "x1", "type": "meme", "t0": 5.0, "t1": 7.0, "why": "a", "path": "C:/neni.png", "title": "Není"})
    tl["items"].append({"id": "x2", "type": "sfx", "t0": 9999.0, "t1": 10000.0, "why": "a", "owner": "x1"})
    fixed = T.check(tl, takes)
    assert fixed and tl["clips"][2]["src_out"] == 90.0 and not {"x1", "x2"} & {x["id"] for x in tl["items"]}
    assert tl["frames"] == sum(c["frames"] for c in tl["clips"])


def test_render():
    tl, takes, o, lib, *_ = make("hyper", captions_mode="full")
    T.check(tl, takes)
    work, out, snd, logs = fake.DIR / "O'Brien", fake.DIR / "out.mp4", fake.DIR / "mix.f32", []      # an apostrophe in the name of the user's folder
    mix.mix(tl, takes, snd, lambda *a: None)
    assert snd.stat().st_size == int(tl["frames"] / 30 * 48000) * 8
    go = lambda: render.render(tl, takes, o, lib, work, snd, out, lambda *a: None, lambda m, *a: logs.append(m), preview=True)
    go()
    i = ff.probe(out)
    assert abs(i["duration"] - T.seconds(tl)) < 0.15 and (i["video"]["w"], i["video"]["h"]) == (1280, 720), i
    env = ff.envelope(out)
    assert env[:-50].max() > -20
    a, b = ff.audio(out, 48000, 0, 20), np.fromfile(snd, np.float32, 48000 * 40).reshape(-1, 2).mean(1)      # the sound sits on its place
    lag = int(np.argmax(np.fft.irfft(np.fft.rfft(a, 2 ** 21) * np.conj(np.fft.rfft(b, 2 ** 21)))))
    assert min(lag, 2 ** 21 - lag) <= 48, lag
    logs.clear()
    tl["items"] = [x for x in tl["items"] if x["type"] != "meme"]          # a small change: only the touched pieces again
    n = len(render.pieces(tl["clips"]))
    go()
    assert logs and "hotových částí" in logs[0], (n, logs)


def test_loudness_is_one_even_gain():
    """With peaks near the top loudnorm silently went to its dynamic mode: in one video the gain moved between 7.8 and 12.8 dB."""
    r, sr = np.random.default_rng(1), 48000
    x = r.normal(0, 0.02, (sr * 40, 2)).astype(np.float32)
    x[sr * 10:sr * 20] *= 0.4                                              # a quiet passage must stay as quiet as it was
    x[sr * 5::sr * 7] = 0.95                                               # clicks close to the ceiling
    f = fake.DIR / "loud.f32"
    x.tofile(f)
    pcm = ["-f", "f32le", "-ar", sr, "-ac", 2, "-i", f]
    y = np.frombuffer(ff.run([*pcm, "-af", render.loudness(pcm), "-f", "f32le", "-"]).stdout, np.float32).reshape(-1, 2)
    db = lambda a: 20 * np.log10(np.sqrt((a * a).mean()))
    quiet, loud = [db(y[i:j]) - db(x[i:j]) for i, j in ((sr * 13, sr * 18), (sr * 21, sr * 25))]
    assert abs(quiet - loud) < 0.1 and np.abs(y).max() < 0.86, (quiet, loud, np.abs(y).max())
    y.tofile(f)
    assert abs(float(re.search(r"volume=(-?[\d.]+)dB", render.loudness(pcm))[1])) < 0.6                    # it is where it should be
    (x * 0).tofile(f)
    assert render.loudness(pcm) == "anull"


def test_quiet_sentences_come_closer():
    sr, us, x = 48000, [], np.zeros((48000 * 60, 2), np.float32)
    for k in range(12):                                                    # one sentence every 5 s, the fourth is a whisper
        a, b = k * 5 + 1, k * 5 + 3
        x[a * sr:b * sr] = 0.1 * 10 ** ((-14 if k == 3 else -3 if k == 5 else 0) / 20)
        us.append({"id": f"u{k}", "take": "t", "s": a, "e": b, "words": [{"s": a, "e": a + 1}, {"s": a + 1, "e": b}]})
    clip = {"kind": "talk", "speed": 1, "take": "t", "src_in": 0, "src_out": 60, "start": 0, "frames": 1800}
    y = x.copy()
    mix.lift(y, {"clips": [clip]}, us)
    up = [20 * np.log10(y[(k * 5 + 2) * sr, 0] / x[(k * 5 + 2) * sr, 0]) for k in range(12)]
    assert abs(up[3] - 6) < 0.01 and all(abs(v) < 1e-6 for k, v in enumerate(up) if k != 3), up


def test_changed_final_takes_the_rest_from_the_last_one():
    """After a final the pieces are gone; a small change must take the others from the finished video, picture for picture the same."""
    tl, takes, o, lib, *_ = make("hyper")
    T.check(tl, takes)
    work, snd, logs = fake.DIR / "work_f", fake.DIR / "mix_f.f32", []
    mix.mix(tl, takes, snd, lambda *a: None)
    o = {**o, "res": 360, "bitrate": "auto", "encoder": "x264"}             # small: this is about the pieces, not the picture; x264 makes every final of a client
    go = lambda out, w: render.render(tl, takes, o, lib, w, snd, out, lambda *a: None, lambda m, *a: logs.append(m))
    out, clean = fake.DIR / "final.mp4", fake.DIR / "final_clean.mp4"
    night = fake.DIR / "night.mp4"                                          # black for two shots over a border of pieces: the video knows where
    ff.run(["-f", "lavfi", "-i", "color=c=black:s=640x360:r=30", "-t", 90, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", night])
    ps = render.pieces(tl["clips"])
    two = [ps[1][-1], ps[2][0]]
    for c in two:
        c["path"] = str(night)
    want = (T.t0(two[0]), T.t1(two[1]))
    tl["items"] = [x for x in tl["items"] if x["type"] in ("sfx", "music") or x["t1"] < want[0] or x["t0"] > want[1]]
    go(out, work)
    assert not list(work.glob("p_*")), "díly po finále nesmí zabírat místo"
    seen = render.black(out)
    assert len(seen) == 1 and max(abs(p - q) for p, q in zip(seen[0], want)) < 0.05, (seen, want)
    tl["items"] = [x for x in tl["items"] if x["type"] != "meme"]
    logs.clear()
    go(out, work)
    assert render.black(out) == seen, render.black(out)
    at = ff.times(out)                                                     # every picture at its time: pieces copied 0.01 s off made a video 0.9 s shorter than its sound
    assert np.abs(np.diff(at) - 1 / 30).max() < 1e-4 and len(at) == tl["frames"], (np.abs(np.diff(at) - 1 / 30).max(), len(at))
    n = len(render.pieces(tl["clips"]))
    assert logs and "hotových částí" in logs[0], (n, logs)
    go(clean, fake.DIR / "work_c")                                         # the same cut, everything encoded again
    look = lambda f: np.frombuffer(ff.run(["-i", f, "-vf", "scale=64:36,format=gray", "-f", "rawvideo", "-"]).stdout, np.uint8).reshape(-1, 36 * 64).astype(int)
    a, b = look(out), look(clean)
    assert len(a) == len(b) == tl["frames"], (len(a), len(b), tl["frames"])
    assert np.abs(a - b).mean(1).max() < 3, np.abs(a - b).mean(1).argmax()


def test_a_long_shot_is_divided_between_sentences():
    """The goodbye was cut to the full camera after "To" of the sentence "To je to, čo bude v ďalšej dieli": he breathed there a bit longer."""
    at = [k * 0.5 for k in range(60)]
    words = [{"w": "tlaky." if k == 31 else "slovo", "s": t, "e": t + (0.2 if k == 32 else 0.35), "p": 0.9} for k, t in enumerate(at)]      # the longest breath comes after the first word of a sentence
    k = cutter.Cutter(T.empty(), [{"id": "t", "duration": 40}], [{"id": "u", "take": "t", "s": 0, "e": 30, "text": "", "words": words}], {}, {}, {**settings.style(fake.options()), "max_shot": 16}, False)
    k._split(T.clip(k.tl, "t", 0, 30, "s"))
    assert len(k.tl["clips"]) == 2 and 15.8 < k.tl["clips"][0]["src_out"] < 16.0, [(c["src_in"], c["src_out"]) for c in k.tl["clips"]]


def test_camera_full_at_both_ends():
    """The measured habit of the let's player's editor: he speaks to the viewers with the camera full screen."""
    tl, takes, o, _, us, cut = make()
    takes[0]["layout"] = {"type": "split_v", "game": [0, 0, 0.5, 1], "cam": [0.5, 0, 1, 1], "game_name": "other"}
    full = {}
    for n in (0, 4):
        d = director.Director.__new__(director.Director)
        d.tl, d.st, d.takes, d.o, d.scenes, d.units = copy.deepcopy(tl), {"cam_ends": n}, {t["id"]: t for t in takes}, o, {}, us
        for c in d.tl["clips"]:
            c["motion"]["punch"] = []
        d._shots()
        full[n] = [c["shot"] == "cam" for c in d.tl["clips"] if c["kind"] == "talk"]
    assert not any(full[0]) and full[4][0] and full[4][-1] and not all(full[4])
    d.tl, d.st = T.empty(), {"cam_ends": 10}                               # long shots: the camera ends between two sentences, not with the shot (25 s of it at one start)
    T.clip(d.tl, "t00", 100, 120, "a"), T.clip(d.tl, "t00", 200, 230, "b"), T.place(d.tl)
    d.units = [{"take": "t00", "s": a, "e": b} for a, b in ((100, 104), (104.5, 109), (109.4, 119), (200, 209), (209.6, 221), (221.4, 229))]
    d.ends(), d._shots()
    assert [(c["frames"], c["shot"]) for c in d.tl["clips"]] == [(276, "cam"), (324, "pip"), (636, "pip"), (264, "cam")] and d.tl["frames"] == 1500, d.tl["clips"]
    assert len({c["id"] for c in d.tl["clips"]}) == 4 and d.tl["clips"][1]["src_in"] == 109.2


def test_dead_air_goes_and_what_is_heard_stays():
    """The owner on a finished video: pauses between speech are too long for no reason. Silence is cut to a breath; a sound of the game keeps its pause."""
    st = {**settings.style(fake.options()), "pause": 0.45, "gap": 6}

    def cut(still, *only, heard=None):
        """({start of a word in the recording: the pause before it in the video}, the cut)"""
        takes, us, ss, snd, env = fake.material()
        if heard:
            env["t00"][int(heard[0] * 100):int(heard[1] * 100)] = -28.0
        tl = T.empty()
        k = cutter.Cutter(tl, takes, us, env, snd, {**st, "still": still}, False)
        k.run([ss[i] for i in only] or ss, None)
        words = k.words.between("t00", 0, 90)
        said = [(T.t0(c) + w["s"] - c["src_in"], T.t0(c) + w["e"] - c["src_in"], w["s"]) for c in tl["clips"] for w in words if c["src_in"] <= w["s"] < c["src_out"]]
        assert only or len(said) == len(words), "chybí slovo"
        assert not any(w["s"] + 0.03 < e < w["e"] - 0.03 for c in tl["clips"] for e in (c["src_in"], c["src_out"]) for w in words), "řez uvnitř slova"
        assert tl["clips"][0]["first"] and not any(c.get("first") and c.get("jump") for c in tl["clips"])
        return {b[2]: b[0] - a[1] for a, b in zip(said, said[1:])}, tl
    (was, long), (now, short) = cut(0), cut(1.0)
    assert was[11] > 1.5 and abs(now[11] - 2 * cutter.RING) < 0.1, (was[11], now[11])                    # klíč? … Jo, tady je
    assert was[22.5] > 1 and now[22.5] > now[11] + 0.2, "pointa musí doznít"                             # co to bylo! … Umřel jsem
    assert T.seconds(short) < T.seconds(long) - 2
    assert abs(cut(1.0, heard=(9, 10.9))[0][11] - was[11]) < 0.1, "hra je slyšet, pauza zůstane"
    assert cut(1.0, heard=(9.9, 10.1))[0][11] < 1, "cvaknutí v tichu není důvod pauzu nechat"
    was, now = cut(0, 0, 5)[0][75], cut(1.0, 0, 5)[0][75]                                                # a jump elsewhere: a moment, not two seconds
    assert was > 2 and 0.7 < now < 1.3, (was, now)
    takes, us, ss, snd, env = fake.material()
    k = cutter.Cutter(T.empty(), takes, us, env, snd, {**st, "still": 1.0}, False)
    p, q, _ = next(x for x in k._silences("t00", 1, 89) if x[2] and x[1] - x[0] > 1)
    for t in (p - 0.2, q + 0.2):                                                                          # two shots met right beside a silence: a flash of a few frames was left
        k.tl["clips"] = []
        T.clip(k.tl, "t00", p - 2, t, "s0"), T.clip(k.tl, "t00", t, q + 1.2, "s0")
        k._tighten([])
        assert [(round(c["src_in"] - p, 1), round(c["src_out"] - q, 1)) for c in k.tl["clips"]] == [(-2.0, round(p - q, 1)), (round(q - p, 1), 1.2)], (t, k.tl["clips"])
    k.tl["clips"], k.env, k.heard = [], {"t00": np.full(9000, -90.0)}, {}                                  # a recording without sound is one silence: the video stays
    T.clip(k.tl, "t00", 40, 50, "s9", "play")
    k._tighten([{"id": "s9", "take": "t00", "units": [], "kind": "play"}])
    assert k.tl["clips"]


def test_no_half_second_of_nothing_beside_the_face():
    """After his face came 0.9 s of the game without a word and then another scene. The camera stays there; with words in it the game comes back."""
    word = lambda s: {"w": "slovo", "s": s, "e": s + 0.4, "p": 0.9}
    d = director.Director.__new__(director.Director)
    d.scenes, said = {}, [word(20 + k / 2) for k in range(4)]                       # 20.0–21.9
    for a, b, more, want in ((19.1, 22.9, [], (0.0, 3.8)), (19.0, 24.9, [22.6], (0.0, 3.4)), (17, 24.9, [17.5], (2.93, 5.4)), (18.9, 22.9, [19.0], (1.03, 4.0))):
        u = {"take": "t", "story": "s", "s": 20, "e": 21.9, "words": said, "heur": 1.0}
        d.tl, d.words = T.empty(), cutter.Words([u, {"take": "t", "words": [word(x) for x in more]}])
        T.clip(d.tl, "t", a, b, "s"), T.place(d.tl)
        d.index()
        _, _, (_, _, x, y, _) = d._tail(u, director.REACT, set())
        assert abs(x - want[0]) < 0.05 and abs(y - want[1]) < 0.05, (a, b, more, x, y)


def test_reactions_are_short_cuts_to_the_face():
    """The camera filled the screen for whole shots (6 s) and every other line got a zoom with a thud; the author's editor cuts to
    the face for 1–2.5 s and back, and the recording runs on under it."""
    st = {**settings.style(fake.options()), "react_every": 10}
    tl, takes, o, _, us, cut = make(cam=True)
    d = director.Director.__new__(director.Director)
    d.tl, d.st, d.takes, d.units, d.words, d.o = copy.deepcopy(tl), st, {t["id"]: t for t in takes}, us, cut.words, o
    d.tl["clips"] = [{k: v for k, v in c.items() if k != "shot"} for c in d.tl["clips"]]
    d.scenes = {s["id"]: s for s in fake.material()[2]}
    before = copy.deepcopy(d.tl)
    d.index()
    d.reactions()
    face = [c for c in d.tl["clips"] if c.get("shot") == "cam"]
    assert len(face) >= 2 and all(director.FLASH <= c["frames"] / T.FPS <= director.REACT + 2 for c in face), [c["frames"] / T.FPS for c in face]
    assert all(b["start"] - a["start"] >= 9.9 * T.FPS for a, b in zip(face, face[1:]))
    assert d.tl["frames"] == before["frames"] and len({c["id"] for c in d.tl["clips"]}) == len(d.tl["clips"])
    for c in before["clips"]:                                           # the same picture and sound, only seen from elsewhere
        mine = [k for k in d.tl["clips"] if c["start"] <= k["start"] < c["start"] + c["frames"]]
        assert mine[0]["src_in"] == c["src_in"] and abs(mine[-1]["src_out"] - c["src_out"]) < 0.02
        assert all(abs(a["src_out"] - b["src_in"]) < 0.002 for a, b in zip(mine, mine[1:]))
    assert not any(w["s"] + 0.05 < c["src_in"] < w["e"] - 0.05 for c in face for w in cut.words.between("t00", 0, 90)), "řez uvnitř slova"
    d.tl, d.st, real = copy.deepcopy(before), {**st, "close_share": 0.5}, director.picture.face      # on the strongest of them only the face
    d.index()
    try:
        director.picture.face = lambda take, t: [0.5, 0.4]
        d.reactions()
        near = [c for c in d.tl["clips"] if "at" in c["motion"]]
        assert 1 <= len(near) < len(face) and all(c["shot"] == "cam" and c["motion"]["base"] == director.DETAIL for c in near)
        director.picture.face = lambda take, t: None                    # he looks away: the whole camera
        d.tl = copy.deepcopy(before)
        d.index()
        d.reactions()
        assert [c["shot"] for c in d.tl["clips"] if c.get("shot") == "cam"] and not any("at" in c["motion"] for c in d.tl["clips"])
    finally:
        director.picture.face = real
    d.tl, d.st = copy.deepcopy(before), {**st, "react_every": 60, "grow_every": 5}
    d.index()
    d.reactions()                                                       # the other kind: the window with the camera grows for a while
    d._shots()
    wide = [c for c in d.tl["clips"] if c["shot"] == "pip" and c["pip"]["cam_w"] > o["cam_w"]]
    assert wide and all(c["pip"]["cam_w"] <= 0.45 and c["frames"] / T.FPS <= director.GROW + 2 for c in wide) and len(wide) < sum(c["shot"] == "pip" for c in d.tl["clips"])
    assert d.tl["frames"] == before["frames"]
    d.tl, d.units = copy.deepcopy(before), [{**u, "menu": True} for u in us]
    d.index()
    d.reactions()                                                       # never over a menu he has open
    assert not any(c.get("shot") == "big" for c in d.tl["clips"])


def test_what_he_reads_is_seen_close():
    """The camera goes away and the picture stands close to the line he reads, until the end of the sentence; no joke covers it."""
    for cam in (True, False):
        takes, us, ss, snd, env = fake.material()
        if cam:
            takes[0]["layout"] = {"type": "split_v", "game": [0, 0, 0.5, 1], "cam": [0.5, 0, 1, 1], "game_name": "other"}
        o = fake.options(style="dynamic")
        st, tl = {**settings.style(o), "cam_ends": 0}, T.empty()
        u = next(u for u in us if u["text"].startswith("Tohle prostě"))
        u.update(shown=[0.9, 0.2, 2.0, "Workbench", 0.0], meme={"key": "Surprised Koala", "fit": 0.9, "strength": 9.0, "still": None}, events=["surprise"])
        cut = cutter.Cutter(tl, takes, us, env, snd, st, True)
        cut.run(ss, None)
        n, real, catalog.online = tl["frames"], catalog.online, lambda: False
        try:
            director.Director(tl, takes, us, ss, cut.words, snd, catalog.Pack(catalog.scan(fake.media()[1])), st, o, {}, "").run()
        finally:
            catalog.online = real
        c, = [c for c in tl["clips"] if "at" in c["motion"]]
        assert tl["frames"] == n and c["shot"] == ("game" if cam else None) and c["motion"]["base"] == 2.0 and not c["motion"]["punch"]
        assert u["s"] - 0.1 <= c["src_in"] and u["e"] - 0.1 <= c["src_out"] <= u["e"] + 0.6 and c["src_out"] - c["src_in"] <= director.SHOW + 1
        assert all(x["t1"] <= T.t0(c) + 0.01 or x["t0"] >= T.t1(c) - 0.01 for x in T.items(tl, "meme", "vmeme", "look")), [(x["t0"], x["t1"], T.t0(c), T.t1(c)) for x in tl["items"]]
        g = render.shot(c, 0, 1920, 1080, "0:v")
        assert "zoompan" not in g and "crop='trunc(iw/2.0/2)*2'" in g and "clip(iw*0.9-ow/2,0,iw-ow)" in g, g
        said = lambda text: [{"w": w, "s": k * 0.5, "e": k * 0.5 + 0.4} for k, w in enumerate(text.split())]
        part = lambda text, there: " ".join(w["w"] for w in director.picture.named(said(text), there, 3.5))
        assert part("jo Bicykel, finulý, ó, konečne, about the end time, vari, about the end time", "Bicycle") == "Bicykel, finulý, ó, konečne, about the end"
        assert part("okay before you track into the brass forest you will need to complete a few", "Before you trek into the Burnt Forest, you will need") == "before you track into the brass forest"
        assert all(part(x, "Workbench") == x for x in ("potrebujeme si teraz spraviť hej nejaký ten workbench proste", "a toto je na nič vôbec neviem čo to má byť kamo"))
        tl["clips"][0]["motion"]["punch"] = [{"t": 0.1, "z": 1.3, "d": 0.1}]
        assert not director.shows({**st, "punch_per_min": 0.2}) and not director.shows({**st, "plain": True})


def test_camera_steps_aside_from_what_he_talks_about():
    """The owner: when he speaks of something on the screen and the camera stands on it, the camera goes to another corner and then comes
    back; not for every open menu ("is there that much of it?")."""
    from neon5.brain import picture
    box = lambda x0, y0, x1, y1: (round(x0 * picture.SEE_W), round(y0 * picture.SEE_H), round(x1 * picture.SEE_W), round(y1 * picture.SEE_H))
    row, far, corners, tasks = [0.29, 0.2, 0.4, 0.23], [0.29, 0.6, 0.4, 0.63], [[0.1, 0.1, 0.9, 0.12], [0.1, 0.9, 0.9, 0.92]], [box(0.8, 0.1, 0.98, 0.3)]
    assert sum(r.bit_count() for r in picture._rows([(0, 0, picture.SEE_W, picture.SEE_H)])) == 18 * 32 and picture._rows([]) == [0] * 18
    for style, named, close, there in (("dynamic", [row], False, True), ("letsplay", [row], False, True), ("dynamic", [far], False, False), ("dynamic", [], False, False),
                                       ("dynamic", corners, False, False), ("dynamic", [row], True, False)):
        takes, us, ss, snd, env = fake.material()
        takes[0]["layout"] = {"type": "split_v", "game": [0, 0, 0.5, 1], "cam": [0.5, 0, 1, 1], "game_name": "other"}
        o = fake.options(style=style, cam_x=0.0, cam_y=0.0, cam_w=0.27)
        real, director.ff.probe = director.ff.probe, lambda p: {"video": {"w": 3840, "h": 1080}}
        try:
            says = [u for u in us if u["text"].startswith(("Hele tohle", "Tak jdeme"))]                       # two sentences 3 s apart are one time
            for u in us:
                u.update(shown=False, menu=u in says)
            for u in says:
                u.update(named=named, taken=picture._rows(tasks), shown=[0.3, 0.2, 2.0, u["text"], 0.0] if close else False)
            st, tl = {**settings.style(o), "cam_ends": 0, "react_every": 1e9}, T.empty()
            cut = cutter.Cutter(tl, takes, us, env, snd, st, False)
            cut.run(ss, None)
            n, d = tl["frames"], director.Director(tl, takes, us, ss, cut.words, snd, None, st, o, {})
            d.index()
            with mock.patch.object(director, "SHOW_EVERY", 0):
                d.reactions()
            d._shots()
            pip = [c for c in tl["clips"] if c["shot"] == "pip"]
            away = [c for c in pip if c["pip"]["cam_x"] or c["pip"]["cam_y"]]
            assert tl["frames"] == n and len(pip) > len(away) and any(c["shot"] == "game" and "at" in c["motion"] for c in tl["clips"]) == close
            if not there:                                                   # nothing he speaks of is under it, no free corner, or it is seen close without a camera
                assert not away, (style, named, close)
                for c in [c for c in tl["clips"] if "at" in c["motion"]]:   # the user takes the close look back: the window is here again, and it would stand on it
                    edits.still(tl, c["id"])
                assert bool(director.windows(tl, us, {t["id"]: t for t in takes}, o)) == close
                continue
            assert {(c["pip"]["cam_x"], c["pip"]["cam_y"]) for c in away} == {(0.0, 0.73)}, "vpravo nahoře jsou úkoly, dole vlevo nic"
            assert min(c["src_in"] for c in away) <= says[0]["s"] and max(c["src_out"] for c in away) >= says[-1]["e"] - 0.05 and d.away == 1
            assert all(any(u["s"] < c["src_out"] and u["e"] > c["src_in"] for u in says) for c in away), "jen záběry, kde o tom mluví"
            director.windows(tl, us, {t["id"]: t for t in takes}, {**o, "cam_x": 0.73, "cam_y": 0.73})
            assert all(c["pip"]["cam_x"] == 0.73 for c in pip), "uživatel dal kameru jinam: tam nic nezakrývá, nikam neuhýbá"
        finally:
            director.ff.probe = real


def test_nothing_over_the_face_and_no_misheard_photos():
    tl, takes, o, _, us, cut = make()
    d = director.Director.__new__(director.Director)
    d.tl, d.st, d.o, d.takes = copy.deepcopy(tl), {}, o, {t["id"]: t for t in takes}
    d.pack = type("P", (), {"meme": staticmethod(lambda n: {"path": "C:/m.png", "title": n})})
    d._find_room, d.next_talk = lambda c, t, dur, least, quiet: (t, dur), lambda t: (t + 5, t + 6)
    c = next(c for c in d.tl["clips"] if c["kind"] == "talk")
    c["shot"] = "cam"
    x = d.put(c, T.t0(c), [("meme", "Test", 2.0, 1.5)], "proto", 1)
    assert x["box"][0] > 0.6, "mem vedle hlavy, ne přes obličej"
    asked, old = [], (director.catalog.real, director.catalog.online)
    director.catalog.real, director.catalog.online = lambda n: asked.append(n), lambda: True
    try:
        d.skip = lambda *a: None
        d.clip_of = lambda take, s: c
        w = lambda p: {"take": "t00", "mention": "Jakam", "words": [{"w": "Jakam", "s": c["src_in"] + 0.1, "e": c["src_in"] + 0.5, "p": p}]}
        d.units = [w(0.61)]
        d._things()
        assert not asked, "nejisté slovo nic nehledá"
        d.units = [w(0.95)]
        d._things()
        assert asked == ["Jakam"]
    finally:
        director.catalog.real, director.catalog.online = old
