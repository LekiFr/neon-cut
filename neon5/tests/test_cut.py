"""Shots, effects and the finished file on a made-up recording."""
import copy
import json
import re
import shutil
from types import SimpleNamespace
from unittest import mock

import numpy as np

from neon5 import ff, pipeline, settings
from neon5.brain import rank, scenes
from neon5.cut import catalog, cutter, director, edits, presets, rules
from neon5.cut import timeline as T
from neon5.out import check, mix, premiere, render, shorts
from neon5.tests import fake


def ears(laughs=(), shouts=(), seconds=90):
    """What rank.hear would say of a recording with laughter and shouting at these times."""
    v = np.zeros((int(seconds / rank.HOP), len(rank.LAUGH + rank.SHOUT)), np.float16)
    for at, col in ((laughs, 1), (shouts, len(rank.LAUGH))):
        for t in at:
            v[int(t / rank.HOP):int(t / rank.HOP) + 2, col] = 0.2
    return {"t00": v}


def make(style="dynamic", rules_text="", cam=False, st=None, his=(), hears=None, moments=None, **opts):
    takes, us, ss, snd, env = fake.material()
    if moments is not None:
        takes[0]["moments"] = moments
    if cam:
        takes[0]["layout"] = {"type": "split_v", "game": [0, 0, 0.5, 1], "cam": [0.5, 0, 1, 1], "game_name": "other"}
    o = fake.options(style=style, **opts)
    st, tl = st or settings.style(o), T.empty()
    lib = {**catalog.scan(fake.media()[1]), "presets": list(his)}
    by = {u["text"][:8]: u for u in us}
    by["Ty vole,"].update(meme={"key": "Surprised Koala", "fit": 0.9, "strength": 9.0, "still": None}, events=["surprise"])
    by["Umřel js"].update(gag="smrt", gag_why="spadl")
    cut = cutter.Cutter(tl, takes, us, env, snd, st, not st.get("plain"))
    cut.run(ss, next((s for s in ss if s["punch"]), None))
    d = director.Director(tl, takes, us, ss, cut.words, snd, catalog.Pack(lib), st, o, {}, rules_text, hears)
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


def test_a_kill_after_a_sentence_is_not_heard_twice():
    """The shot of the sentence before a kill nobody talked over ran three seconds into it, and the same three seconds came again."""
    takes, us, ss, snd, env = fake.material()
    snd["t00"].update(hits=[], action=[])
    for gap in (-0.2, 0.1, 0.4):                                            # the scene of the kill begins this long after the words end
        talk = next(s for s in ss if s["units"] and s["e"] < 60)
        kill = {**scenes.silent("t00_e000", "t00", talk["e"] + gap, talk["e"] + 6, 0.8, "Zabití", ""), "event": "kill", "selected": True}
        tl = T.empty()
        cutter.Cutter(tl, takes, us, env, snd, {**settings.style(fake.options()), "pause": 1.2}, False).run([talk, kill], None)
        shots = [(c["src_in"], c["src_out"]) for c in tl["clips"]]
        assert abs(shots[-1][0] - shots[-2][1]) < 0.02 and shots[-1][1] >= kill["e"] - 0.1 and all(a[1] <= b[0] + 0.01 for a, b in zip(shots, shots[1:])), (gap, shots)


def test_what_he_reacts_to_is_seen():
    """He shouted at something and the shot began with the shout: people keep the loud moment before it in 79 of 100 such cuts. His own words
    before that are no loud moment: in 7 Days to Die a second and a half of nothing stayed in front of "Prečo"."""
    us = [{"id": f"u{k}", "take": "t", "s": a, "e": a + 1.0, "strong": strong, "words": [{"w": "Ty", "s": a, "e": a + 0.4, "p": 0.9}, {"w": "vole!", "s": a + 0.5, "e": a + 1.0, "p": 0.9}],
           "text": "Ty vole!", "selected": True, "heur": 1} for k, (a, strong) in enumerate(((50.0, True), (90.0, False), (130.0, True), (170.6, True), (168.0, False)))]
    ss = [{"id": f"s{k}", "take": "t", "kind": "talk", "s": u["s"], "e": u["e"], "units": [u["id"]], "punch": None, "selected": True} for k, u in enumerate(us[:4])]
    env = np.full(20000, -50.0, np.float32)
    for t in (47.0, 87.0):                                                  # a bang three seconds before the first two shouts, none before the third
        env[int(t * 100):int(t * 100) + 40] = -12.0
    for u in us:
        env[int(u["s"] * 100):int(u["e"] * 100)] = -20.0
    k = cutter.Cutter(T.empty(), [{"id": "t", "path": "", "duration": 200.0}], us, {"t": env}, {"t": {"hits": [], "action": []}}, settings.style(fake.options()), False)
    k.run(ss, None)
    starts = [min(c["src_in"] for c in k.tl["clips"] if c["src_in"] <= u["s"] < c["src_out"] or c["scene"] == s["id"]) for u, s in zip(us, ss)]
    assert starts[0] < 46.5 and starts[1] > 88.5 and starts[2] > 128.5 and starts[3] > 170.1, starts


def test_the_camera_window_loses_its_sides():
    """The owner: "crop the camera over the game, about 5 % on the right and on the left, so that it is not that wide." The height stays."""
    at = lambda x, w=0.27, big=False: director.window({"cam_x": x, "cam_y": 0.1, "cam_w": w, "cam_border": False}, big)
    left, right, middle, big = at(0.0), at(0.73), at(0.365), at(0.0, big=True)
    assert left["cam_x"] == 0 and abs(left["cam_w"] - 0.243) < 1e-3 and abs(right["cam_x"] + right["cam_w"] - 1) < 1e-3, "u kraje obrazu zůstane u kraje"
    assert abs(middle["cam_x"] + middle["cam_w"] / 2 - 0.5) < 1e-3 and abs(big["cam_w"] - 0.9 * 0.432) < 1e-3
    c = {"cam_box": [0, 0, 0.5, 1], "pip": left}
    x0, _, x1, _ = render._narrow(c)
    assert abs(x0 - 0.025) < 1e-9 and abs(x1 - 0.475) < 1e-9
    high = lambda pip: render._fit(3840 * (render._narrow({**c, "pip": pip})[2] - render._narrow({**c, "pip": pip})[0]), 1080, w=int(1920 * pip["cam_w"]) // 2 * 2)[1]
    assert abs(high(left) - high({"cam_w": 0.27})) <= 2, "výška zůstane"


def test_a_figure_does_not_stand_on_a_plate():
    """A Fortnite skin has no background, but the soft shadow made under it was a rectangle, and the Drop Shadow made a big black box of it."""
    import io
    from PIL import Image

    def made(im):
        data = io.BytesIO()
        Image.fromarray(im).save(data, "PNG")
        catalog.sticker(data.getvalue(), fake.DIR / "plate.png", 560, border=0)
        return np.asarray(Image.open(fake.DIR / "plate.png")).astype(int)[..., 3]
    im = np.zeros((300, 300, 4), np.uint8)
    im[:, 120:180] = (200, 80, 80, 255)
    a = made(im)
    assert a[178, 178] == 255 and a[178, 60] < 5 and a[178, 300] < 5 and 40 < a[178, 211] < 150, (a[178, 60], a[178, 300], a[178, 211])
    im[:] = (200, 80, 80, 255)
    a = made(im)
    assert a[178, 178] == 255 and 40 < a[178, 331] < 150, "obdélník má stín jako dřív"


def test_where_he_screams():
    """The camera shakes while he screams with fright or says "wooow", not while he only talks louder; over the whole picture it goes to his face instead."""
    d, say = director.Director.__new__(director.Director), lambda *ws: [{"w": w, "s": a, "e": b, "p": 0.9} for w, a, b in ws]
    loud = np.zeros(900)
    loud[100:112], loud[112:115], loud[96:100] = 1.7, 1.0, 1.0                 # "nie, nie, nie": all of it, also its quieter ends
    loud[300:302], loud[400:420], loud[500:505] = 2.5, 1.2, 1.0                  # a thud, a lively sentence, "wooow" said more quietly
    loud[700:703], loud[706:709], loud[712:715], loud[800:802] = 1.2, 1.2, 1.2, 1.2                    # short cries "nie, nie, nie", and the same words said calmly
    ws = say(("nie,", 9.6, 10.4), ("nie!", 10.5, 11.5), ("bum", 30.0, 30.3), ("takto", 40.0, 42.0), ("Wooow,", 50.0, 50.6), ("wow", 60.0, 60.4),
             ("Nie,", 70.0, 70.3), ("nie,", 70.6, 70.9), ("nie!", 71.2, 71.5), ("tak", 72.0, 72.2), ("nie,", 80.0, 80.3), ("nie,", 80.5, 80.8), ("nie.", 81.0, 81.4), ("nie", 85.0, 85.2))
    d.snd, d.words = {"t": {"excite": loud.tolist()}}, cutter.Words([{"take": "t", "words": ws}])
    got = d.screams("t")
    assert [(a, b) for a, b, _ in got] == [(9.6, 11.5), (50.0, 50.6), (70.0, 71.5)] and "nie!" in got[0][2] and got[1][2] == "Wooow,", got
    assert d.screams("t") and not director.WOW.fullmatch("no") and not director.WOW.fullmatch("a") and not director.WOW.fullmatch("ahoj")
    env = np.full(9000, -30.0)                                          # a cry without a word in the transcript: the ear hears only its beginning; and a bang of the game
    env[4500:], env[2000:2160], env[4000:4200] = -28, -15, -10
    d.snd, d.words, d.takes = {"t": {"excite": [0.0, 0.1] * 450, "base_db": -30.0}}, cutter.Words([{"take": "t", "words": say(("hej", 5.0, 5.4))}], {"t": [[20.0, 20.4], [45.0, 89.9]]}), {"t": {"path": ""}}
    with mock.patch.object(director.ff, "envelope", lambda path: env):
        [(a, b, what)] = d.screams("t")
    assert abs(a - 20) <= 0.1 and abs(b - 21.6) <= 0.1 and what == "", (a, b, what)
    d.snd = {"t": {"excite": []}}
    assert d.screams("t") == []
    d = director.Director.__new__(director.Director)
    d.tl, d.o, d.units, d.takes = T.empty(), {**fake.options(), "cam_w": 0.27}, [], {"t": {"id": "t", "path": "", "layout": {"type": "split_v", "cam": [0, 0, 0.5, 1], "game": [0.5, 0, 1, 1]}}}
    d.shouts, d._to_viewers = {"t": [(9.6, 11.5, "nie, nie!")]}, lambda: set()
    for a, b, kind in ((8, 11, "talk"), (11, 14, "action"), (20, 24, "action")):
        T.clip(d.tl, "t", a, b, "s", kind)
    T.place(d.tl)
    for plain, want in (({}, [[(1.6, 1.4)], [(0.0, 0.5)], []]), ({"plain": True}, [[], [], []])):
        d.st = {**settings.style(fake.options()), **plain}
        for c in d.tl["clips"]:
            c["motion"].pop("fright", None)
        d._shots()
        assert [[(p["t"], p["d"]) for p in c["motion"].get("fright", [])] for c in d.tl["clips"]] == want
    assert [c["shot"] for c in d.tl["clips"]] == ["pip", "pip", "game"], "při křiku je kamera vidět i v akci"


def test_only_his_camera_shakes_while_he_screams():
    """The owner: "when he screams with fright, let the camera shake, there where it is, but only while he screams." The game under its window stands, and
    a camera over the whole picture does not shake either ("then no, just a zoom on the face")."""
    src, tl = fake.DIR / "fright.mp4", T.empty()
    ff.run(["-f", "lavfi", "-i", "color=gray:s=640x180:r=30:d=3,drawbox=0:0:320:180:white:fill,drawbox=140:70:40:40:black:fill,drawbox=560:20:40:40:black:fill", "-pix_fmt", "yuv420p", "-y", src])
    c = T.clip(tl, "t00", 0, 2, "s", cam_box=[0, 0, 0.5, 1], game_box=[0.5, 0, 1, 1], pip={"cam_x": 0.1, "cam_y": 0.1, "cam_w": 0.25, "cam_border": False, "sides": 0})
    c["motion"]["fright"] = [{"t": 0.5, "d": 0.7, "why": ""}]
    T.place(tl)

    def pictures(shot):
        c["shot"] = shot
        inputs, g = render.piece([c], tl, {"t00": {"id": "t00", "path": str(src), "duration": 3.0}}, 640, 360, "Arial", None, fake.DIR)
        return np.frombuffer(ff.run([*inputs, "-filter_complex", g + ";[out]format=gray[x]", "-map", "[x]", "-f", "rawvideo", "-"]).stdout, np.uint8).reshape(-1, 360, 640).astype(int)

    def middle(on):
        ys, xs = np.nonzero(on)
        return np.array([xs.mean(), ys.mean()])
    ps, full = pictures("pip"), pictures("cam")
    way = np.array([middle(p[10:170, 30:260] > 200) for p in ps])
    calm, wild = np.r_[way[1:14], way[37:]], way[16:35]
    assert np.abs(calm - calm[0]).max() < 0.3, ("mimo křik stojí", calm)
    assert np.ptp(wild, 0).min() > 5 and np.abs(np.diff(wild, axis=0)).max(1).mean() > 2 and np.abs(wild - calm[0]).max() < 7, wild
    assert np.abs(ps[:, 20:140, 450:600] - ps[5, 20:140, 450:600]).max() < 12, "hra pod okénkem stojí"
    keys = render.jumps(c["motion"], 60)
    assert [k for k, _ in keys] == list(range(14, 38)) and keys[0][1] == keys[-1][1] == (0.0, 0.0)
    assert np.abs(np.array([xy for _, xy in keys[1:-1]]) / 3 - (way[15:37] - calm[0])).max() < 2.5, "v projektu pro Premiere se hýbe stejně"
    assert np.abs(full - full[5]).max() < 12, "kamera přes celý obraz se netřese"
    a, b = T.part(c, 0, 0.8), T.part(c, 0.8, 2)                              # a cut in the middle of a scream: it goes on after it
    assert [(p["t"], p["d"]) for k in (a, b) for p in k["motion"]["fright"]] == [(0.5, 0.3), (0.0, 0.4)] and not T.part(c, 1.3, 2)["motion"]["fright"]


def test_everything_over_the_game_has_its_shadow():
    """The owner's "Drop Shadow" twice on everything that lies over the game, so that it stands out. Both to one side they were a black stripe there."""
    from PIL import Image
    alpha = np.zeros((400, 500), np.float32)
    alpha[100:300, 100:400] = 1
    s = render.shade(alpha, 1.0)
    right, down, left, up = s[200, 405], s[305, 250], s[200, 94], s[94, 250]
    assert 0.5 < min(right, down) and s[alpha == 0].max() < 0.8 and 0.2 < min(left, up) and max(left, up) < min(right, down) - 0.15, (right, down, left, up, "všude kolem, víc doprava a dolů")
    assert max(s[0].max(), s[:, 0].max(), s[100 - render.ROUND, 250], s[200, 399 + render.ROUND]) < 0.01, "vejde se do svého okraje"
    pic = fake.DIR / "sticker.png"
    im = np.zeros((100, 200, 4), np.uint8)
    im[20:80, 50:150] = (255, 0, 0, 255)                                    # a picture without a background: the shadow follows what is seen
    Image.fromarray(im).save(pic)
    f, m = render.shadowed(fake.DIR, 1.0, (400, 200), pic)
    got = np.asarray(Image.open(f)).astype(int)
    assert got.shape == (200 + 2 * m, 400 + 2 * m, 4) and got[m + 100, m + 200].tolist() == [255, 0, 0, 255]
    assert got[m + 100, m + 315, 3] > 80 and got[m + 100, m + 315, :3].sum() == 0 and got[m + 5, m + 5, 3] < 10, "kolem postavy, ne kolem rámu"
    window = lambda *edges: np.asarray(Image.open(render.shadowed(fake.DIR, 1.0, (400, 200), None, edges)[0])).astype(int)[..., 3]
    loose, corner = window(False, False, False, False), window(False, False, True, True)
    assert abs(corner[m + 199, m - 5] - corner[m + 100, m - 5]) < 2 and corner[m + 199, m - 5] > loose[m + 199, m - 5] + 15, "u kraje obrazu nezeslábne"

    def files(end, **kw):
        tl, takes, *_ = make(**kw)
        graphs = [render.piece(cs, tl, {t["id"]: t for t in takes}, 1280, 720, "Arial", None, fake.DIR) for cs in render.pieces(tl["clips"])]
        return tl, [str(x) for inputs, _ in graphs for x in inputs if "s_" in str(x) and str(x).endswith(end)]
    tl, under = files(".png", cam=True, cam_x=0.75, cam_y=0.0, cam_w=0.25)
    for f in under:                                                         # the camera in the right upper corner: its shadow goes on over these two ends
        a = np.asarray(Image.open(f)).astype(int)[..., 3]
        assert a[a.shape[0] // 2, -1] > 100 and a[0, a.shape[1] // 2] > 100 and a[-1].max() < 5 and a[:, 0].max() < 5
    assert under
    tl, films = files(".mov", captions_mode="punch")
    assert len(films) == sum(len([x for x in T.items(tl, k) if x]) for k in T.PICTURES) > 0, "každý mem má svůj stín"
    text = render.subtitles([(0, 2, {"style": "punch", "text": "co to bylo"})], "Arial")
    own = render.subtitles([(0, 2, {"style": "say", "text": "{\\b1}dejte like nebo na vás hodím míček", "y": 0.76})], "Arial")
    assert own.count("\\fnImpact") == 3 == own.count("\\pos(960,821)") and own.count("\\N") == 3 and "(/B1)DEJTE LIKE" in own, own[-900:]
    assert text.count("Dialogue:") == 3 and text.count("\\1a&HFE&\\3a&HFF&") == 2 and "shad0\\" not in text


HIS = {"Fast Slide UP": {"Position": [(0, "0.5:1.5"), (0.4, "0.5:0.5")]}, "Big POP-IN": {"Scale Height": [(0, "0."), (0.1, "115."), (0.2, "100.")]},
       "Nice POP OUT": {"Scale Height": [(0, "100."), (0.1, "110."), (0.3, "0.")]}, "SKEW OUT": {"Skew": [(0, "0."), (0.3, "50.")], "Scale Height": [(0, "100."), (0.3, "20.")]},
       "Smooth Slide - Left": {"Position": [(0, "0.5:0.5"), (0.195, "1.5:0.5"), (0.2, "-0.5:0.5"), (0.4, "0.5:0.5")], "Scale Height": [(0, "300.")]},
       "Nudge UP": {"Position": [(0, "0.5:0.5"), (0.15, "0.5:0.46"), (0.4, "0.5:0.5")]}, "Mr Beast Style": {"Position": [(0, "0.57:0.4"), (0.2, "0.5:0.5")], "Scale Height": [(0, "300.")]},
       "Smooth Zoom": {"Scale Height": [(0, "100."), (0.2, "200.")]}, "Rainbow": {"Scale Height": [(0, "100."), (0.2, "200.")]},
       "Smooth Slide - Up": {"Position": [(0, "0.5"), (0.2, "0.7")]}, "Nudge DOWN": {"Scale Height": [(0, "100."), (0.2, "0.")]}, "Smooth Zoom OUT": {"Scale Height": [(0, "0."), (0.2, "0.")]}}     # nonsense: skipped


def test_the_moves_are_those_of_his_presets():
    """Memes only jumped out and were gone, a new scene came with a white flash; he has Premiere presets for all of it and wants them used."""
    f, bad = fake.premiere("his.prfpset", HIS), fake.DIR / "bad.prfpset"
    bad.write_text("<not xml", encoding="utf-8")
    m = presets.Moves([bad, f])
    assert set(m.comes) == {"Fast Slide UP", "Big POP-IN"} and set(m.goes) == {"Nice POP OUT", "SKEW OUT"} and set(m.swaps) == {"Smooth Slide - Left"}
    assert set(m.hits) == {"Nudge UP", "Mr Beast Style"} and set(m.zooms) == {"Smooth Zoom"}
    up, pop, skew = m.comes["Fast Slide UP"], m.comes["Big POP-IN"], m.goes["SKEW OUT"]
    assert 0.5 < up[0][1] < 0.7 and abs(up[-1][1]) < 0.01 and len(up) < 0.4 * presets.RATE, "začíná, až když je vidět, a končí na místě"
    assert max(r[3] for r in pop) > 1.1 and abs(pop[-1][3] - 1) < 0.01 and skew[0][6] == 0 and skew[-1][6] > 40, "přeskočí a vrátí se, zkosí se"
    a, b = m.swaps["Smooth Slide - Left"]
    assert a[0][0] == 0 and a[-1][0] > 0.9 and b[0][0] < -0.9 and b[-1][:4] == (0, 0, 1, 1) and len(a) == len(b) == 0.2 * presets.RATE + 1, (a[-1], b[0], b[-1])
    tl = make(meme_gap=1)[0]
    c = [c for c in tl["clips"] if c["frames"] > 40]
    tl["items"] = [T.item(tl, "meme", t, t + 1.5, "", path=str(fake.media()[1] / "Surprised Koala.png"), title="x") for t in (1, 5, 9)]
    c[1]["motion"].update(trans="whip", shake=[{"t": 0.5, "a": 14.0, "why": ""}, {"t": 0.9, "a": 7.0, "why": ""}], punch=[{"t": 0.6, "z": 1.2, "d": 0.14, "why": ""}, {"t": 1.0, "z": 1.2, "d": 0.04, "why": ""}])
    for x in tl["clips"]:
        x["motion"].pop("move", None)
    asked = []
    presets.give(tl, lambda: asked.append(1) or [f])
    ways, got, hits, zooms = [x["move"] for x in tl["items"]], c[1]["motion"], [s["move"] for s in c[1]["motion"]["shake"]], c[1]["motion"]["punch"]
    assert ways[0][0] != ways[1][0] and ways[0][1] != ways[1][1] and got["move"] == "Smooth Slide - Left" and hits == ["Mr Beast Style", "Nudge UP"], (ways, got)
    assert zooms[0]["way"][0] == 0 and zooms[0]["way"][-1] == 1 and 0.4 < zooms[0]["t"] < 0.6 and "way" not in zooms[1], "zoom skokem zůstane skokem"
    assert {n for x in tl["items"] for n in x["move"]} | set(presets.halves(got["move"])) | set(hits) <= set(tl["moves"])
    assert presets.slides(tl, tl["items"][0]) != presets.slides(tl, tl["items"][1])
    before = copy.deepcopy(tl)
    presets.give(tl, lambda: asked.append(1) or [f])
    assert tl == before and len(asked) == 1, "hotový střih si pohyby nechá a balíček znovu neprohledává"
    assert set(presets.Moves([]).comes) == set(presets.ours()[0]) and presets.Moves([bad]).swap() is None, "bez presetů má program svoje"


def test_a_sound_hits_on_its_moment():
    """Every file has another silence at its beginning (a pop 0.3 s), and the swish belongs to the cut in the middle of a move between two scenes."""
    late, quiet, snd = fake.DIR / "late.wav", fake.DIR / "quiet.mp4", fake.DIR / "hits.f32"
    ff.run(["-f", "lavfi", "-i", "sine=f=900:d=0.05", "-af", "adelay=300,apad=pad_dur=0.2", "-y", late])
    ff.run(["-f", "lavfi", "-i", "color=c=gray:s=64x36:r=30:d=6", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", 6, "-c:v", "libx264", "-c:a", "aac", "-y", quiet])
    tl = T.empty()
    T.place(T.clip(tl, "t00", 0, 5, "s") and tl)
    for at, kind in ((1.0, "pop"), (2.0, "whoosh"), (3.0, "impact")):
        T.item(tl, "sfx", at, at + 0.5, "", path=str(late), title="x", kind=kind, gain=0, prio=1)
    mix.mix(tl, [{"id": "t00", "path": str(quiet), "duration": 6.0}], snd, lambda *a: None)
    a = np.abs(np.fromfile(snd, np.float32)).reshape(-1, 2).mean(1)
    loud = np.flatnonzero(a > a.max() / 2) / 48000
    assert all(np.abs(loud - t).min() < 0.03 for t in (1, 2, 3)) and all(min(abs(x - t) for t in (1, 2, 3)) < 0.06 for x in loud), sorted({round(float(x), 1) for x in loud})
    with mock.patch.object(director, "FAR", 5.0):                        # the made-up recording is too short for a really long jump
        tl = make(his=[fake.premiere("his.prfpset", HIS)], st={**settings.style(fake.options()), "sfx_per_min": 60})[0]
    swaps = [T.t0(c) for c in tl["clips"] if c["motion"].get("trans") == "whip" and c["motion"].get("move")]
    assert swaps and all(any(x["kind"] == "whoosh" and abs(x["t0"] - t) < 0.01 for x in T.items(tl, "sfx")) for t in swaps), swaps


def test_moves_are_drawn_where_they_belong():
    """The picture moves only while its move lasts (in the middle of a real transition one picture stood still: a cut at a third of a second), rests
    exactly on its place in its own colours (red came out orange) and does not start again in the next piece of the render."""
    tl, take = T.empty(), {"id": "t00", "path": str(fake.media()[0]), "layout": {"type": "full"}}
    for a, n in ((5, 46), (40, 45)):
        T.clip(tl, "t00", a, a + n / 30, "s", frames=n)
    T.place(tl)

    def frames(cs):
        inputs, g = render.piece(cs, json.loads(json.dumps(tl)), {"t00": take}, 640, 360, "Arial", None, fake.DIR)             # as it comes back from the disk
        p = ff.run([*inputs, "-filter_complex", g + ";[out]scale=in_color_matrix=bt709:in_range=tv,format=rgb24[x]", "-map", "[x]", "-f", "rawvideo", "-"])
        return np.frombuffer(p.stdout, np.uint8).reshape(-1, 360, 640, 3).astype(int)
    plain = frames(tl["clips"])
    a, b = (c["motion"] for c in tl["clips"])
    a["shake"], b["trans"] = [{"t": 0.333, "a": 7.0, "why": ""}], "whip"
    presets.give(tl, [fake.premiere("his.prfpset", HIS)])
    moved = np.abs(frames(tl["clips"]) - plain).mean((1, 2, 3))
    on = set(np.flatnonzero(moved > 1))
    assert len(moved) == len(plain) == 91 and set(range(42, 51)) <= on <= set(range(10, 23)) | set(range(40, 52)) and len(on & set(range(10, 23))) > 5, sorted(on)
    b.update(trans=None)
    a["shake"] = []
    x = T.item(tl, "meme", 1.0, 2.5, "", path=str(fake.media()[1] / "Surprised Koala.png"), title="x", move=["Fast Slide UP", "Nice POP OUT"])
    tl["moves"] = {n: x for m in [presets.Moves([fake.DIR / "his.prfpset"])] for n, x in {**m.comes, **m.goes}.items()}
    whole, parts = frames(tl["clips"]), np.concatenate([frames([c]) for c in tl["clips"]])
    red = lambda f: (np.abs(f - (200, 40, 40)).max(-1) < 8)
    assert (whole == parts).all(), "mem přes hranici dvou částí pokračuje, nezačíná znovu"
    (w, h), rest = render.size(x, 1 / 3), red(whole[55])
    ys, xs = np.nonzero(rest)
    assert abs(rest.sum() / (w * h) - 1) < 0.03 and abs(xs.mean() - 319.5) < 1 and abs(ys.mean() - 169.5) < 1, (rest.sum(), w * h, xs.mean(), ys.mean())
    assert not red(whole[29]).sum() > 50 and not red(whole[75]).sum() > 50 and red(whole[60]).sum() == rest.sum(), "je vidět jen od začátku do konce"
    still = {**tl["clips"][0], "kind": "freeze"}
    assert "white" in render.shot(still, 0, 640, 360, "0:v") and "white" not in render.shot(still, 0, 640, 360, "0:v", since=1.0), "bliknutí patří jen na začátek"
    text = render.subtitles([(0, 2, {"style": "nick", "text": "a", "panel": "#0000ff", "blend": "#0000ff", "bar": "#e61e1e", "glow": "#ffffff"})], "Arial")
    assert "1E1EE6" not in text and "&HFFFFFF" in text and "&H000000&" in text, "barvy textu jsou přepočítané, bílá a černá zůstávají"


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


def test_every_zoom_has_a_reason():
    """The owner: a zoom only for a laugh, a shout, a hit or a death. In 24 minutes of Fortnite there were 51 of them, most on the stressed word of a
    strong sentence ("the point at „three“"); in 7 Days to Die all 21."""
    many = dict(punch_per_min=20.0)
    zooms = lambda tl: [(round(c["src_in"] + p["t"], 1), p["why"], p["z"]) for c in tl["clips"] if c["kind"] in ("talk", "action") for p in c["motion"]["punch"]]
    with mock.patch.dict(settings.STYLES["dynamic"], many):
        plain, heard, wrote = zooms(make()[0]), zooms(make(hears=ears([11.5], [43.5, 70.0]))[0]), zooms(make(moments=[[26.0, 26.0, "death"], [44.0, 44.0, "kill"]])[0])
        gags = [p for c in make()[0]["clips"] for p in c["motion"]["punch"] if p.get("gag")]
    why = lambda xs: [w for _, w, _ in xs]
    assert why(plain) and all(re.match("rána|zásah|smrt|něčí smrt|největší", w) for w in why(plain)), plain                  # only bangs and "umřel jsem"
    assert "smích" in why(heard) and "výkřik" in why(heard) and not any(69 < t < 72 for t, *_ in heard), heard              # nobody of us at 70: a monster behind the talk
    assert next(z for _, w, z in heard if w == "smích") < next(z for _, w, z in heard if w == "výkřik")
    assert [w for w in why(wrote) if w in ("smrt", "zabití")] and all(20 <= t <= 26 or 40 <= t <= 44.5 or w == "rána" for t, w, _ in wrote), wrote
    assert not any("Kde" in w or "klíč" in w for w in why(plain + heard + wrote)) and not any("hloup" in p["why"] or "absurd" in p["why"] for p in gags)
    d = director.Director.__new__(director.Director)                     # a bang without words is a hit only in a fight, not while he goes through a basket
    d.takes, d.units, d.yell, d.ears, d.scenes, d.words = {"t": {"moments": []}}, [], {"t": 9}, {}, {}, cutter.Words([])
    d.snd = {"t": {"hits": [[5.0, 1.5], [30.0, 1.6]], "excite": [0.0] * 400, "action": [[4.0, 6.0, 2.9], [28.0, 33.0, 6.0]]}}
    d.main = {"t": [{"kind": "action", "src_in": 0.0, "src_out": 40.0, "id": "c"}]}
    d.st = {}
    assert [(a, w) for _, a, _, _, w in d._reasons("t")] == [(30.0, "zásah v boji")]
    d.st = {"films": True}                                               # The Last of Us 2 zoomed in on doors and steps in the snow
    assert d._reasons("t") == []
    for c in make("hyper", hears=ears([20.6], [22.6]))[0]["clips"]:                                                        # two at once would add up
        at = sorted(p["t"] for p in c["motion"]["punch"])
        assert all(b - a >= 2.4 for a, b in zip(at, at[1:])), at


def test_the_picture_smears_only_on_the_way_elsewhere():
    """It smeared at each jump, 40 times in 24 minutes, also over 12 s of one situation. Now before the next game and over a long time."""
    d = director.Director.__new__(director.Director)
    d.scenes, d.takes = {}, {"a": {"moments": [[100.0, 100.0, "death"], [260.0, 260.0, "kill"]]}, "b": {}}
    d.tl = T.empty()
    for take, a, b in (("a", 50, 60), ("a", 60, 64), ("a", 90, 104), ("a", 104.5, 112), ("a", 140, 150), ("a", 200, 210), ("a", 250, 262), ("a", 300, 310), ("a", 440, 450), ("b", 5, 9), ("b", 30, 35)):
        T.clip(d.tl, take, a, b, "s")
    T.clip(d.tl, "a", 0, 2, "s_card", "card", at=5)                      # a time card between two shots is no place of its own
    T.clip(d.tl, "a", 300, 304, "s", "hook", at=0)
    far = d._far()
    assert [(c["take"], c["src_in"]) for c in d.tl["clips"] if c["id"] in far] == [("a", 140), ("a", 440), ("b", 5)]
    d.takes["a"] = {}                                                    # a project from an older version: by its scenes
    d.scenes = {"s": {"take": "a", "event": "death", "units": [], "s": 94.0, "e": 102.5}}
    assert [c["src_in"] for c in d.tl["clips"] if c["id"] in d._far()] == [140, 440, 5]


def test_not_every_zoom_is_a_thud():
    """The owner wanted a few more effects, yet in his own videos hits are rare and soft swishes common."""
    kinds = lambda tl: [x["kind"] for x in T.items(tl, "sfx") if x["kind"] in ("impact", "whoosh") and x["why"] in ("smích", "výkřik", "rána", "smrt")]
    zooms = lambda tl: [p for c in tl["clips"] for p in c["motion"]["punch"] if not p.get("gag")]
    many = dict(punch_per_min=9.0, sfx_per_min=30.0, trans_per_min=0)
    hears = ears((), [8.5, 11.5, 43.5, 47.0])
    with mock.patch.dict(settings.STYLES["dynamic"], many):
        loud = make(hears=hears)[0]
    with mock.patch.dict(settings.STYLES["dynamic"], hits=0.1, **many):
        soft = make(hears=hears)[0]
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
        with mock.patch.object(render.ff, "probe", lambda p: {"video": {"w": 640, "h": 360}}):
            big = render.size(x, 1.0)
        at = render.place(x, 1.0, 1920, 1080, big)
        assert bool(x.get("middle")) == mid and (big[1] == 760 and at == (960, 510)) == mid and (mid or at[0] > 1400 and at[1] > 600), (big, at)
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
        zooms = [(c, p) for c in make(style, hears=ears([25.5, 47.0], [11.0, 43.5]))[0]["clips"] for p in c["motion"]["punch"] if not p.get("gag")]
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


def test_a_short_does_not_cut_a_word():
    """The video is cut by the voice, but Shorts were still cut by the transcript, which begins a word late and ends it half a second early."""
    us = [{"id": i, "take": "t", "s": a, "e": b, "words": [{"w": "slovo", "s": a, "e": b}]} for i, a, b in (("a", 10.0, 12.0), ("b", 20.0, 21.0))]
    clip, by = {"take": "t", "units": ["a", "b"]}, {u["id"]: u for u in us}
    assert shorts.pieces(clip, by, cutter.Words(us, {"t": [[9.6, 12.5], [20.0, 21.0]]})) == [(9.58, 12.52), (19.92, 21.18)]
    assert shorts.pieces(clip, by, cutter.Words(us)) == [(9.92, 12.18), (19.92, 21.18)], "bez rozpoznaného hlasu platí přepis"


def test_writing_is_heavy():
    """The font was the first of the pack when none was called bold: a thin one. And a folder "…extras" made any font in it a heavy one."""
    from PIL import ImageFont
    fonts = [fake.DIR / "tilemap.extras" / "Dosis.ttf", fake.DIR / "Ours-Black.ttf"]
    fonts[0].parent.mkdir(exist_ok=True)
    for f in fonts:
        shutil.copy(r"C:\Windows\Fonts\arialbd.ttf", f)
    assert render.font_of({"fonts": [str(f) for f in fonts]}) == (ImageFont.truetype(str(fonts[1])).getname()[0], str(fake.DIR))
    assert render.font_of({"fonts": [str(fonts[0]), str(fake.DIR / "neni-Bold.ttf")]}) == render.font_of(None) == ("Arial Black", None)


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
    holes, joins = [round(float(at[i]) * 30, 2) for i in np.flatnonzero(np.abs(np.diff(at) - 1 / 30) >= 1e-4)], np.cumsum([sum(c["frames"] for c in x) for x in ps]).tolist()
    assert not holes and len(at) == tl["frames"], ("chybí snímek za", holes, "díly končí", joins, len(at), tl["frames"], logs)
    n = len(render.pieces(tl["clips"]))
    assert logs and "hotových částí" in logs[0], (n, logs)
    go(clean, fake.DIR / "work_c")                                         # the same cut, everything encoded again
    look = lambda f: np.frombuffer(ff.run(["-i", f, "-vf", "scale=64:36,format=gray", "-f", "rawvideo", "-"]).stdout, np.uint8).reshape(-1, 36 * 64).astype(int)
    a, b = look(out), look(clean)
    assert len(a) == len(b) == tl["frames"], (len(a), len(b), tl["frames"])
    assert np.abs(a - b).mean(1).max() < 3, np.abs(a - b).mean(1).argmax()


def test_a_piece_without_a_picture_is_made_again():
    """Once in many runs one piece had 29 pictures instead of 30, ffmpeg said it was all right and the video had a hole nobody was told about."""
    job = lambda name, n: (fake.DIR / name, ["-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=1", "-an", "-c:v", "libx264"], n)
    good, logs = job("piece_a.mp4", 30), []
    good[0].unlink(missing_ok=True)
    counted = iter((29, 30))
    with mock.patch.object(render.ff, "pictures", lambda f: next(counted)):
        render._encode([good], lambda *a: None, lambda m, *a: logs.append(m), {})
    assert good[0].exists() and len(logs) == 1 and "znovu" in logs[0], logs
    assert ff.pictures(good[0]) == 30
    try:
        render._encode([job("piece_b.mp4", 31)], lambda *a: None, lambda *a: None, {})
        raise AssertionError("kus, kterému chybí snímek, prošel")
    except RuntimeError as e:
        assert "snímky" in str(e)


def test_the_render_says_how_much_is_ready():
    """The countdown heard of the pieces taken from the last render only when the next one was done, and a long piece counted as much as a short one."""
    job = lambda name, n: (fake.DIR / name, ["-f", "lavfi", "-i", f"testsrc=s=320x180:r=30:d={n // 30}", "-an", "-c:v", "libx264"], n)
    ready, todo, said = job("piece_c.mp4", 30), [job("piece_d.mp4", 60), job("piece_e.mp4", 30)], []
    ff.run([*ready[1], "-y", ready[0]])
    for f, *_ in todo:
        f.unlink(missing_ok=True)
    render._encode([ready, *todo], lambda f, m: said.append(f), lambda *a: None, {})
    assert said[0] == 0.25 and said[-1] == 1 and said == sorted(said), said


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
        d.shouts = {"t00": []}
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
    was, now = cut(0, 0, 5)[0][75], cut(1.0, 0, 5)[0][75]                                                # a jump elsewhere: a moment, not two seconds (nor one)
    assert was > 2 and 0.6 < now < 0.8, (was, now)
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


def test_cuts_listen_to_the_voice():
    """In the owner's finished Fortnite video words were cut in half: the transcript had missed them, or timed them half a second wrong."""
    word = lambda w, a, b: {"w": w, "s": a, "e": b, "p": 0.9}
    us = [{"id": f"u{k}", "take": "t", "s": ws[0]["s"], "e": ws[-1]["e"], "words": ws, "text": "Tak.", "selected": True, "heur": 0} for k, ws in
          enumerate(([word("Tak", 10, 10.3), word("jo.", 10.4, 11)], [word("Hele,", 30, 30.4), word("tady.", 30.5, 31)], [word("Já", 50, 51.6), word("nevím.", 51.7, 52)]))]
    ss = [{"id": f"s{k}", "take": "t", "kind": "talk", "s": u["s"], "e": u["e"], "units": [u["id"]], "punch": None, "selected": True} for k, u in enumerate(us)]
    voice = [[9.7, 11.5], [14.0, 15.2], [27.0, 28.4], [29.7, 31.0], [50, 50.3], [51.7, 52]]      # said before and after what the transcript knows
    env = np.full(6000, -50.0, np.float32)
    for a, b in voice:
        env[int(a * 100):int(b * 100)] = -20.0
    st = {**settings.style(fake.options()), "pause": 1.2, "still": 0.9}

    def shots(voices):
        k = cutter.Cutter(T.empty(), [{"id": "t", "path": "", "duration": 60.0}], us, {"t": env}, {"t": {"hits": [], "action": []}}, st, False, voices)
        k.run(ss, None)
        return [(c["src_in"], c["src_out"]) for c in k.tl["clips"]]
    inside = lambda cs: [(round(e, 2), v) for c in cs for e in c for v in voice if v[0] + 0.03 < e < v[1] - 0.03]
    got = shots({"t": voice})
    assert inside(shots(None)) and not inside(got), (shots(None), got)
    assert got[0][0] <= 9.7 and 11.5 <= got[0][1] <= 14.0 and 28.4 <= got[1][0] <= 29.7, f"celé slovo, i když ho přepis slyší později ({got})"
    last = [c for c in got if c[0] > 40]
    assert len(last) == 2 and last[0][1] < 50.7 and last[1][0] > 51.3, f"„Já“ natažené přes ticho: ticho pryč ({last})"


def test_usual_sounds_of_the_game_are_no_reason_for_a_pause():
    """Fortnite is never quiet: 12 of 28 minutes of the owner's video were pauses with nothing but steps and wind in them."""
    us = [{"id": f"u{k}", "take": "t", "s": a, "e": a + 1, "words": [{"w": "Slovo.", "s": a, "e": a + 0.5, "p": 0.9}, {"w": "Dvě.", "s": a + 0.5, "e": a + 1, "p": 0.9}],
           "text": "Slovo. Dvě.", "selected": True, "heur": 0} for k, a in enumerate((100, 103, 106))]
    ss = [{"id": "s", "take": "t", "kind": "talk", "s": 100, "e": 107, "units": [u["id"] for u in us], "punch": None, "selected": True}]

    def pauses(game):
        env = np.full(20000, float(game), np.float32)
        env[10410:10560] = -16.0                                        # shots in the second pause only
        for u in us:
            env[int(u["s"] * 100):int(u["e"] * 100)] = -20.0
        k = cutter.Cutter(T.empty(), [{"id": "t", "path": "", "duration": 200.0}], us, {"t": env}, {"t": {"hits": [], "action": []}}, {**settings.style(fake.options()), "gap": 12, "still": 0.9}, False)
        k.run(ss, None)
        said = [T.t0(c) + u["s"] - c["src_in"] for u in us for c in k.tl["clips"] if c["src_in"] <= u["s"] < c["src_out"]]
        return [round(b - a - 1, 1) for a, b in zip(said, said[1:])]
    for game in (-50, -27):                                             # a quiet game, a loud one
        first, second = pauses(game)
        assert first <= 0.6 and second >= 1.9, (game, first, second)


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


def test_closer_to_his_face_with_every_repeated_word():
    """The owner: "when there are several same words in a row, do a slow zoom on his face after each of them"."""
    say = lambda text, gap=0.0: [{"w": w, "s": round(i * (0.4 + gap), 2), "e": round(i * (0.4 + gap) + 0.3, 2)} for i, w in enumerate(text.split())]
    for text, gap, want in (("tak uši, Uši uši! uši jo", 0, [[0.4, 0.8, 1.2, 1.6, 1.9]]), ("my sme kukt, my sme kukt, my sme kukt. Dobre", 0, [[0.0, 1.2, 2.4, 3.5]]),
                            ("dobre, dobre, takže nie nie nie nie nie nie", 0, [[1.2, 1.6, 2.0, 2.4, 2.8, 3.2, 3.5]]), ("nie nie nie", 2.0, []), ("- - - -", 0, []), ("", 0, [])):
        assert director.repeats(say(text, gap)) == want, text
    tl, takes, o, _, us, cut = make(cam=True)
    d = director.Director.__new__(director.Director)
    d.tl, d.st, d.takes, d.units, d.words, d.o = copy.deepcopy(tl), {**settings.style(fake.options()), "react_every": 10}, {t["id"]: t for t in takes}, us, cut.words, o
    d.tl["clips"] = [{**{k: v for k, v in c.items() if k != "shot"}, "motion": T.clip(T.empty(), "t00", 0, 1, "s")["motion"]} for c in d.tl["clips"]]
    d.scenes, d.shouts, n = {s["id"]: s for s in fake.material()[2]}, {"t00": []}, d.tl["frames"]
    c = next(c for c in d.tl["clips"] if c["kind"] == "talk" and len(cut.words.between("t00", c["src_in"], c["src_out"])) >= 7)
    ws, real = cut.words.between("t00", c["src_in"], c["src_out"])[1:7], director.picture.face
    for i, w in enumerate(ws):
        w["w"] = "nie," if i < 3 else "čil,"                                # two rows at once are one zoom
    d.index()
    try:
        director.picture.face = lambda take, t: [0.6, 0.4]
        d.reactions()
    finally:
        director.picture.face = real
    d.index()
    d._shots()
    [k] = [c for c in d.tl["clips"] if any(p.get("step") for p in c["motion"]["punch"])]
    m, n1 = k["motion"], k["frames"]
    assert d.tl["frames"] == n and k["shot"] == "cam" and m["at"] == [0.6, 0.4] and m["base"] == 1.0 and "slovem" in k["why"]
    assert [round(k["src_in"] + p["t"], 2) for p in m["punch"]] == [round(w["s"], 2) for w in ws], "každé slovo jeden krok"
    how = lambda m, n: np.interp(np.arange(n), *zip(*(premiere._zoom(m, n) or [(0, m["base"])])))
    near = how(m, n1)
    assert near[0] < 1.05 and (np.diff(near) >= -1e-6).all() and 2.2 <= near[-1] <= 1 + director.CLOSER + 0.01, near
    t = m["punch"][2]["t"] + 0.6
    assert abs(how(T.part(k, t, n1 / T.FPS)["motion"], round((n1 / T.FPS - t) * T.FPS))[-1] - near[-1]) < 0.02, "po střihu uprostřed jede dál odtamtud"
    slow = copy.deepcopy(m["punch"])
    presets.give(d.tl, [])
    assert m["punch"] == slow and max(np.diff(near)) < 0.04 and all(p["way"][1] < 0.03 and p["way"][-2] > 0.97 for p in slow), "pomalu, bez trhnutí na začátku i na konci"
    edits.view(d.tl, "pip", T.t0(k), T.t1(k), takes)
    assert not any(p.get("step") for c in d.tl["clips"] for p in c["motion"]["punch"]) and k["shot"] == "pip" and "at" not in k["motion"]
    d.tl, d.st = copy.deepcopy(tl), {**d.st, "plain": True}
    d.index()
    d.reactions()
    assert not any(p.get("step") for c in d.tl["clips"] for p in c["motion"]["punch"]), "obyčejný styl nic takového nemá"


def test_reactions_are_short_cuts_to_the_face():
    """The camera filled the screen for whole shots (6 s) and every other line got a zoom with a thud; the author's editor cuts to
    the face for 1–2.5 s and back, and the recording runs on under it."""
    st = {**settings.style(fake.options()), "react_every": 10}
    tl, takes, o, _, us, cut = make(cam=True)
    d = director.Director.__new__(director.Director)
    d.tl, d.st, d.takes, d.units, d.words, d.o = copy.deepcopy(tl), st, {t["id"]: t for t in takes}, us, cut.words, o
    d.tl["clips"] = [{k: v for k, v in c.items() if k != "shot"} for c in d.tl["clips"]]
    d.scenes = {s["id"]: s for s in fake.material()[2]}
    d.shouts = {"t00": []}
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
            assert all(c["pip"]["cam_x"] == 0.757 for c in pip), "uživatel dal kameru jinam: tam nic nezakrývá, nikam neuhýbá"
            pip[0]["pip"].update(cam_x=0.4, cam_w=0.3, own=True)
            director.windows(tl, us, {t["id"]: t for t in takes}, o)
            assert (pip[0]["pip"]["cam_x"], pip[0]["pip"]["cam_w"], pip[1]["pip"]["cam_x"]) == (0.4, 0.3, 0.0), "okénko umístěné ručně zůstane"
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


def test_cutscenes_are_known_by_faces():
    """When he plays he sees his character from behind, in a cutscene the camera looks people in the face. His own camera in the corner is no cutscene."""
    from neon5.brain import picture

    def looks(spans, his=False, black=(), bars=()):
        face = lambda t: [(0.5 + 0.01 * (t % 7), 0.4, 0.12)] if any(a <= t < b and t % 15 for a, b in spans) else []
        strips = lambda t: (([0.9, 0.7, 1.0, 0.9] + [0.1] * 6, [1.0] * 4 + [0.0] * 6) if any(p <= t < q for p, q in bars) else ([0.7, 0.2] * 5, [0.1] * 10))
        return [(t, face(t) + ([(0.9, 0.85, 0.08)] if his and t % 10 else []), 2.0 if t in black else 60.0, strips(t)) for t in np.arange(0.0, 900.0, 5.0)]
    assert picture._cutscenes(looks([(200, 320), (500, 508)], black=(180, 340))) == [[180.0, 340.0]], "od tmy do tmy, jeden pohled do tváře nestačí"
    assert picture._cutscenes(looks([(200, 320)], True, (180, 340))) == [[180.0, 340.0]] and picture._cutscenes(looks([], True)) == []
    one = picture._cutscenes(looks([(200, 260), (270, 340)]))
    assert len(one) == 1 and one[0][0] <= 206 and one[0][1] >= 325, one                          # a shot without a face does not divide it
    assert picture._cutscenes(looks([], bars=[(300, 380)])) == [[296.0, 379.0]], "černé pruhy nad a pod obrazem, i když přes ně má stream nápis"
    assert picture._cutscenes(looks([], bars=[(0, 900)])) == [], "pruhy v celém záznamu nic neznamenají"


def test_cutscenes_stay_whole():
    """In story games the program skipped cutscenes: scenes were made only of what the player says, and there he keeps quiet and watches."""
    from neon5.brain import choose, genre
    takes, us, _, snd, env = fake.material()
    words = [w for u in us for w in u["words"]]
    build = lambda *films: scenes.build("t00", copy.deepcopy(words), snd["t00"], (), films)
    us, ss = build([19.5, 36.0])
    film = [s for s in ss if s["kind"] == "film"]
    assert [(s["s"], s["e"]) for s in film] == [(19.5, 36.0)] and all(s["e"] <= 19.5 or s["s"] >= 36 for s in ss if s not in film), "co je v ní, není scéna zvlášť"
    assert [u["text"][:4] for u in us if u.get("film")] == ["Ty v", "Umře", "Tohl"] and not any(set(s["units"]) & {u["id"] for u in us if u.get("film")} for s in ss)
    late = next(u for u in us if u["s"] == 40)
    assert abs(next(s for s in build([19.5, 40.5])[1] if s["kind"] == "film")["e"] - late["e"]) < 0.01, "větu na kraji nerozřízne"
    st, plain = settings.style(fake.options()), settings.style(fake.options())
    st = genre.apply(st, {"id": "pribeh", "sure": True})
    assert st["films"] and not genre.apply(plain, {"id": "survival", "sure": True})["films"]
    choose.choose(ss, us, {}, fake.options(cold_open=False), st)
    assert film[0]["selected"] and film[0]["must"] and film[0]["why"] == "cutscéna, děj hry"
    tl = T.empty()
    cut = cutter.Cutter(tl, takes, us, env, snd, st, True)
    cut.run([s for s in ss if s["selected"]], None)
    with mock.patch.object(catalog, "online", lambda: False):
        director.Director(tl, takes, us, ss, cut.words, snd, catalog.Pack(catalog.scan(fake.media()[1])), st, fake.options(), {}, "", ears((), [24.0, 30.0])).run()
    c, = [c for c in tl["clips"] if c["kind"] == "film"]
    assert abs(c["src_in"] - 19.5) < 0.6 and abs(c["src_out"] - 36) < 0.6, (c["src_in"], c["src_out"])
    assert c["motion"]["base"] == 1 and not any(c["motion"][k] for k in ("punch", "shake", "push", "trans", "focus")), c["motion"]
    assert all(k["src_out"] <= c["src_in"] + 0.01 or k["src_in"] >= c["src_out"] - 0.01 for k in tl["clips"] if k is not c and k["kind"] != "card"), "nic z ní nezazní dvakrát"
    assert not any(T.t0(c) < x["t1"] and x["t0"] < T.t1(c) for x in T.items(tl, "text", "look", *T.PICTURES))
    us, ss = build([19.5, 36.0])
    choose.choose(ss, us, {}, fake.options(cold_open=False, target_minutes=0.4), st)
    assert not next(s for s in ss if s["kind"] == "film")["must"], "z nastavené délky smí zabrat nejvýš půlku"


def test_no_music_over_a_cutscene():
    quiet, snd = fake.DIR / "quiet6.mp4", fake.DIR / "film.f32"
    ff.run(["-f", "lavfi", "-i", "color=c=gray:s=64x36:r=30:d=9", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", 9, "-c:v", "libx264", "-c:a", "aac", "-y", quiet])
    tl = T.empty()
    T.clip(tl, "t00", 0, 3, "a"), T.clip(tl, "t00", 3, 6, "b", "film"), T.clip(tl, "t00", 6, 9, "c")
    T.place(tl)
    T.item(tl, "music", 0, 9, "", path=str(fake.media()[1] / "Music/Chill/NCS lofi.mp3"), title="x", off=0)
    mix.mix(tl, [{"id": "t00", "path": str(quiet), "duration": 9.0}], snd, lambda *a: None)
    a = np.abs(np.fromfile(snd, np.float32)).reshape(-1, 2).mean(1)
    loud = lambda x, y: float(a[int(x * 48000):int(y * 48000)].mean())
    assert loud(1, 2) > 0.005 and loud(7.2, 8) > 0.005 and loud(3.2, 5.8) < 0.02 * loud(1, 2), (loud(1, 2), loud(3.2, 5.8), loud(7.2, 8))
