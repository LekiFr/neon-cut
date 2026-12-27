"""Everything around the cut: the choice of scenes, the user's changes, learning, export, downloads, old projects, the server."""
import copy
import http.server
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

import numpy as np

from neon5 import fetch, ff, importer, jobs, learn, pipeline, server, settings
from neon5.brain import choose, rank, scenes
from neon5.cut import cutter, director, edits
from neon5.cut import timeline as T
from neon5.out import mix, premiere, publish
from neon5.paths import DATA, SHARED, desktop, mmss, replace
from neon5.store import Project

from . import fake
from .test_cut import make

assert DATA != SHARED, "testy nesmí sahat na skutečné projekty"


def refused(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


def project(**kw):
    tl, takes, _, _, us, _ = make(**kw)
    return Project.create("Test: díl 1/2", takes=takes, units=us, timeline=tl, scenes=[])


def test_choose():
    def world(n=60):
        us, ss = [], []
        for k in range(n):
            u = {"id": f"u{k}", "take": "t", "s": k * 30.0, "e": k * 30.0 + 10, "text": f"věta číslo {k} o hře", "heur": 0.5, "filler": False, "conf": 0.9, "exc": 0, "hits": 0, "strong": False,
                 "words": [{"w": w, "s": k * 30.0 + i, "e": k * 30.0 + i + 0.8, "p": 0.9} for i, w in enumerate("věta číslo pět o hře tady dnes".split())]}
            good = k % 3 == 0
            us.append(u)
            ss.append({"id": f"s{k}", "take": "t", "kind": "talk", "s": u["s"], "e": u["e"], "units": [u["id"]], "text": u["text"], "score": 0.5, "punch": u["id"], "title": "",
                       "premise": False, "live": 0.8 if good else 0.4})
        return us, ss
    us, ss = world()
    o = fake.options(target_minutes=3)
    hook = choose.choose(ss, us, {}, o, settings.style(o))
    kept = [s for s in ss if s["selected"]]
    assert 120 < sum(s["e"] - s["s"] for s in kept) < 230, "délka nesedí se zadáním"
    assert sum(int(s["id"][1:]) % 3 == 0 for s in kept) >= 0.8 * len(kept), "vybral slabé scény místo silných"
    assert all(s["why"] for s in ss) and next(s for s in ss if s["id"] == hook)["selected"]
    weak = next(s for s in ss if not s["selected"])
    choose.by_hand(ss, us, {weak["id"]: True, kept[0]["id"]: False})
    assert weak["selected"] and not kept[0]["selected"] and us[int(weak["id"][1:])]["selected"]
    us, ss = world()                                                  # private talk never; a turn of the story with what was said right around it
    for k, (a, b) in {4: (120, 130), 5: (131, 141), 6: (142, 152), 7: (170, 180)}.items():
        us[k].update(s=a, e=b)
        ss[k].update(s=a, e=b)
    us[0]["private"] = True
    choose.choose(ss, us, {"t": {"beats": [{"role": "zlom", "what": "našel klíč", "scene": "s5"}]}}, fake.options(target_minutes=1), settings.style(o))
    assert not ss[0]["selected"] and "soukromá" in ss[0]["why"]
    assert [k for k in range(3, 9) if ss[k]["must"]] == [4, 5] and "našel klíč" in ss[4]["why"]


def test_the_length_is_the_one_he_asked_for():
    """The pauses go only in the cut and the choice did not know it: of 30 minutes asked 28 were made."""
    us, ss, t = [], [], 5.0
    for k in range(80):
        ids = []
        for i in range(5):
            words = [{"w": w, "s": round(t + j * 0.4, 2), "e": round(t + j * 0.4 + 0.35, 2), "p": 0.9} for j, w in enumerate(np.random.default_rng(k * 5 + i).choice([a + b + c for a in "bcdfgh" for b in "aeiou" for c in ("lka", "rek", "sto", "zna")], 6))]
            ids.append(f"u{k}_{i}")
            us.append({"id": ids[-1], "take": "t", "s": t, "e": words[-1]["e"], "text": " ".join(w["w"] for w in words), "words": words, "heur": 0.5, "filler": False, "conf": 0.9, "exc": 0, "hits": 0, "strong": False})
            t += 5.8
        ss.append({"id": f"s{k}", "take": "t", "kind": "talk", "s": us[-5]["s"], "e": us[-1]["e"], "units": ids, "text": "", "score": 0.5, "punch": ids[-1], "title": "", "premise": False, "live": 0.3 + k % 7 / 10})
        t += 10
    env = np.full(int(t * 100) + 500, -60.0, np.float32)
    for u in us:
        for w in u["words"]:
            env[int(w["s"] * 100):int(w["e"] * 100)] = -20
    p = Project.create("délka", takes=[{"id": "t", "name": "x", "path": "x", "duration": t + 5, "layout": {"type": "full"}}], units=us, scenes=ss)
    with mock.patch.object(ff, "envelope", lambda path: env), mock.patch.object(pipeline.sound, "analyze", lambda path, m: {"hits": [], "action": [], "excite": []}), \
            mock.patch.object(pipeline.speech, "voice", lambda path, now=True: None):
        for minutes in (5, 12):
            p.set(options={**p.state["options"], **fake.options(target_minutes=minutes)})
            p.state.pop("tight", None)
            pipeline.select(p)
            real = T.seconds(pipeline._shots(p.state, p.options(), pipeline.style_of(p, p.options(), None)).tl)
            assert abs(real / 60 / minutes - 1) < 0.05 and p.state["paper"]["seconds"] == round(real), (minutes, real / 60, p.state["paper"], p.state["tight"])
    pipeline.select(p)                                              # the recording is away: still a choice and a guess
    assert abs(p.state["paper"]["seconds"] / 60 / 12 - 1) < 0.1


def test_a_short_moment_gets_its_surroundings():
    """Three words with a cut on both sides mean nothing: what was said right before comes along, then right after; never what must not be heard."""
    def world(**other):
        us, ss = [], []
        for k in range(30):                                            # five sentences without a pause, then a minute of nothing
            a = k // 5 * 80.0 + k % 5 * 3.0
            us.append({"id": f"u{k}", "take": "t", "s": a, "e": a + 2.5, "text": f"věta číslo {k} o hře", "heur": 0.5, "filler": False, "conf": 0.9, "exc": 0, "hits": 0, "strong": False,
                       "words": [{"w": "věta", "s": a, "e": a + 2.4, "p": 0.9}], **(other if k == 11 else {})})
            ss.append({"id": f"s{k}", "take": "t", "kind": "talk", "s": a, "e": a + 2.5, "units": [f"u{k}"], "text": us[-1]["text"], "score": 0.5, "punch": f"u{k}", "title": "", "premise": False,
                       "live": 0.9 if k % 5 == 2 else 0.1})
        choose.choose(ss, us, {}, fake.options(target_minutes=1), settings.style(fake.options()))
        return ss
    ss = world()
    assert [ss[k]["selected"] for k in range(10, 15)] == [True, True, True, True, False] and "krátká" in ss[10]["why"], [(s["id"], s["why"]) for s in ss[10:15]]
    assert sum(s["e"] - s["s"] for s in ss if s["selected"]) <= 63, "přidané věty se počítají do délky"
    ss = world(private=True)
    assert [ss[k]["selected"] for k in range(10, 15)] == [False, False, True, True, True], [(s["id"], s["why"]) for s in ss[10:15]]


def test_lively_parts():
    """What people keep: the loud half wins over the quiet one, lively play without words becomes a scene, a pause stays in styles that keep it."""
    env = np.full(60000, -45.0, np.float32) + np.random.default_rng(1).normal(0, 1, 60000).astype(np.float32)
    env[20000:32000] += np.random.default_rng(2).choice([0, 25], 12000)
    curve = rank.live(env)
    assert rank.at(curve, 200, 320) > 0.8 > 0.6 > rank.at(curve, 400, 600) and rank.live(env[:9000]) is None and rank.at(None, 0, 5) == 0.5
    ears = np.random.default_rng(3).random((1250, len(rank.LAUGH + rank.SHOUT))) * 0.02       # the same recording with laughter at 420–440 s
    ears[875:917, 0] = 0.8
    laughed = rank.live(env, ears)
    assert len(laughed) == len(curve) and rank.at(laughed, 400, 440) > rank.at(curve, 400, 440) + 0.1, "smích a to, co k němu vedlo, zvedá živost"
    if rank.EARS.exists():                                                                    # the model itself, on a real file
        heard, long = rank.hear(fake.media()[0]), ff.duration(fake.media()[0])
        assert heard.shape[1] == 11 and abs(len(heard) * 0.48 - long) < 1.5 and 0 <= heard.min() <= heard.max() <= 1, (heard.shape, long)
    talk = {"id": "s0", "take": "t", "kind": "talk", "s": 100.0, "e": 230.0, "units": ["u"], "text": "a", "score": 0.5}
    ss = scenes.enliven([talk], "t", curve, 600.0)
    play = [s for s in ss if s["kind"] == "play"]
    best = max(play, key=lambda s: s["live"])
    assert 230 <= best["s"] < best["e"] <= 340 and all(s["live"] >= scenes.PLAY_LIVE and (s["e"] <= 100 or s["s"] >= 230) for s in play) and talk["live"] and [s["s"] for s in ss] == sorted(s["s"] for s in ss)
    by = {"a": {"s": 0.0, "e": 2.0}, "b": {"s": 8.0, "e": 10.0}}
    two = [{"take": "t", "s": 0.0, "e": 10.0, "units": ["a", "b"]}]
    assert abs(choose.heard(two, by, {"pause": 0.3, "gap": 12}, lambda s, i: True) - 11) < 1 and choose.heard(two, by, {"pause": 0.3}, lambda s, i: True) < 6


def test_a_recording_gone_through_and_cut_without_closing_the_program():
    """Times straight from the transcript are numbers of numpy: a comparison of them stood in the cut and the project could not be saved or
    shown. Found only by a run from nothing; whoever opened the program again never saw it."""
    takes, us, ss, _, _ = fake.material()
    for x in [*us, *ss, *(w for u in us for w in u["words"])]:
        x.update({k: np.float64(x[k]) for k in ("s", "e") if k in x})
    p = Project.create("naráz", takes=takes, units=us, scenes=ss)
    p.set(options={**p.state["options"], **fake.options(assets_dir=str(fake.media()[1]))})
    with mock.patch.object(pipeline.llm, "installed", lambda: False):
        pipeline.cut(p, jobs.Job(p, "cut"))
    tl = p.state["timeline"]
    tl["clips"][0].update(jump=np.float64(2.0) > 1, start=np.int64(0))
    p.save()
    got = json.loads((p.dir / "project.json").read_text("utf-8"))["timeline"]["clips"][0]
    assert got["jump"] is True and got["start"] == 0 and server.view(p)["timeline"]["clips"] and p.snapshot()["timeline"]["clips"][0]["jump"] is True


def test_a_cut_outside_fortnite_needs_no_ai():
    """A word about the map started the AI (4 GB of memory, a minute) in every game; only Fortnite without a camera uses what it finds."""
    from neon5.brain import llm, picture
    takes, us, ss, _, _ = fake.material()
    us[0]["words"][0]["w"] = "mapu"
    p, started = Project.create("Test střihu", takes=takes, units=us, scenes=ss), []
    p.set(options={**p.state["options"], **fake.options(assets_dir=str(fake.media()[1]))})
    real = llm.start, llm.eyes, llm.installed, picture.look_at_hud
    llm.start, llm.eyes, llm.installed, picture.look_at_hud = lambda *a: started.append(1) or True, lambda: True, lambda: False, lambda *a: None
    try:
        for game, want in (("other", 0), ("fortnite", 1)):
            p.state["takes"][0]["layout"]["game_name"] = game
            pipeline.cut(p, jobs.Job(p, "cut"))
            assert len(started) == want and p.state["stage"] == "review" and p.state["timeline"]["clips"], (game, started, p.state["stage"])
    finally:
        llm.start, llm.eyes, llm.installed, picture.look_at_hud = real


def test_the_bigger_window_gets_into_the_video():
    """The director made the camera window bigger 21 times and the step before the render set all of them back: it was in no video."""
    tl, takes, _, _, us, _ = make(cam=True)
    p, real, seen = Project.create("Test okna", takes=takes, units=us, scenes=[], timeline=tl, stage="review"), pipeline._video, {}
    p.set(options={**p.state["options"], **fake.options()})
    cs = [c for c in p.state["timeline"]["clips"] if "pip" in c]
    cs[0]["pip"] = director.window(p.options(), True)
    pipeline._video = lambda p, job, tl, *a: seen.update({c["id"]: c["pip"]["cam_w"] for c in tl["clips"] if "pip" in c}) or 1 / 0
    try:
        for w, want in ((0.27, 0.3888), (0.2, 0.288), (0.5, 0.45)):               # a new size of the window moves the bigger ones too; the sides are off
            p.state["options"]["cam_w"] = w
            try:
                pipeline.make(p, jobs.Job(p, "preview"), True)
            except ZeroDivisionError:
                pass
            assert seen[cs[0]["id"]] == want and {v for i, v in seen.items() if i != cs[0]["id"]} == {round(0.9 * w, 4)}, (w, seen)
    finally:
        pipeline._video = real


def test_kept_pause_never_brings_back_a_cut():
    takes, us, ss, snd, env = fake.material()
    for u in us:
        u["selected"] = True
    st = {**settings.style(fake.options(style="calm")), "gap": 12, "fill": 12}
    a, b, c = us[1], us[2], us[3]
    b.update(selected=False, cut_why="řekl jsi to vystřihnout")
    tl = T.empty()
    cutter.Cutter(tl, takes, us, env, snd, st, False).run(ss, None)
    inside = lambda t: any(k["src_in"] < t < k["src_out"] for k in tl["clips"])
    assert not inside((b["s"] + b["e"]) / 2), "zakázaná věta je zpátky"
    assert inside((a["s"] + a["e"]) / 2) and inside((c["e"] + us[4]["s"]) / 2), "pauza mezi větami zmizela"


def test_one_situation_is_one_place():
    """Short scenes one after another are not new places in the video: no transition, no hole and no moment twice around the play between them."""
    takes, us, ss, snd, env = fake.material()
    us = us[:4]
    for u, (x, y) in zip(us, ((2, 6), (7, 11), (22, 26), (45, 49))):
        u.update(s=float(x), e=float(y), selected=True, words=[{"w": "slovo", "s": float(x), "e": x + 0.5, "p": 0.9}, {"w": "konec", "s": y - 0.5, "e": float(y), "p": 0.9}])
    t = takes[0]["id"]
    mine = [{"id": f"s{k}", "take": t, "kind": "talk", "s": u["s"], "e": u["e"], "units": [u["id"]], "punch": None, "title": ""} for k, u in enumerate(us)]
    mine.insert(2, {"id": "p", "take": t, "kind": "play", "s": 11.3, "e": 21.7, "units": [], "punch": None, "title": ""})
    tl = T.empty()
    cutter.Cutter(tl, takes, us, {k: np.full(20000, -40.0, np.float32) for k in env}, {t: {"hits": [], "action": []}}, {**settings.style(fake.options(style="dynamic")), "still": 0}, False).run(mine, None)
    cs = tl["clips"]
    assert [c["scene"] for c in cs if c["first"]] == ["s0", "s3"], [(c["scene"], c["first"]) for c in cs]
    assert all(b["src_in"] == a["src_out"] for a, b in zip(cs, cs[1:]) if b["scene"] != "s3"), [(c["src_in"], c["src_out"]) for c in cs]
    a, b = next((a, b) for a, b in zip(cs, cs[1:]) if b["scene"] == "s3")
    assert a["src_out"] - 26 > 0.8 and 45 - b["src_in"] > 0.5, "konec a začátek situace jsou useknuté"


def test_edits():
    p = project()
    tl0 = copy.deepcopy(p.state["timeline"])
    x = next(i for i in tl0["items"] if i["type"] == "meme")
    n = T.seconds(tl0)
    edits.apply(p, {"op": "move", "id": x["id"], "t": x["t0"] + 1})
    edits.apply(p, {"op": "cut", "a": 3, "b": 6})
    tl = p.state["timeline"]
    assert abs(T.seconds(tl) - (n - 3)) < 0.1 and not T.check(copy.deepcopy(tl), p.state["takes"])
    assert abs(next(i for i in tl["items"] if i["id"] == x["id"])["t0"] - (x["t0"] + 1 - 3)) < 0.01
    edits.apply(p, {"op": "del", "ids": [x["id"]]})
    assert not any(i["id"] == x["id"] or i.get("owner") == x["id"] for i in p.state["timeline"]["items"]), "zvuk smazaného memu zůstal"
    for path, what in ((fake.media()[1] / "sfx" / "Pop.mp3", "sfx"), (fake.media()[1] / "Facepalm meme.mp4", "meme"), (fake.media()[1] / "Music/Chill/NCS lofi.mp3", "music")):
        edits.apply(p, {"op": "add", "what": what, "path": str(path), "t": 5})
    assert sum(bool(i.get("user")) for i in p.state["timeline"]["items"]) == 4
    c = next(c for c in p.state["timeline"]["clips"] if c["kind"] == "talk")
    c.update(shot="game", pip={"cam_w": 0.3}, why="na obrazovce je „Workbench“")
    c["motion"].update(base=2.0, at=[0.9, 0.2])
    edits.apply(p, {"op": "still", "id": c["id"]})                  # a close look he does not want: the whole picture and the camera are back
    k = next(k for k in p.state["timeline"]["clips"] if k["id"] == c["id"])
    assert k["shot"] == "pip" and k["motion"]["base"] == 1.0 and "at" not in k["motion"] and k["frames"] == c["frames"]
    n = p.state["timeline"]["frames"]                               # his own words over the picture, moved and written again
    edits.apply(p, {"op": "say", "text": " Jsi v  poho bro? ", "t": 4})
    x = p.state["timeline"]["items"][-1]
    edits.apply(p, {"op": "say", "id": x["id"], "text": "Teď už jo", "place": "bottom"})
    x = next(i for i in p.state["timeline"]["items"] if i["id"] == x["id"])
    assert (x["type"], x["text"], x["place"], x["user"], x["t0"], x["t1"]) == ("text", "Teď už jo", "bottom", True, 4, 6)
    c = next(k for k in p.state["timeline"]["clips"] if k["id"] == c["id"])
    a, b, src = T.t0(c), T.t1(c), (c["src_in"], c["src_out"])       # the last part of a shot shows his face, the rest stays; the video is as long as before
    with mock.patch.object(edits.picture, "face", return_value=[0.4, 0.3]):
        edits.apply(p, {"op": "view", "what": "face", "a": b - 1, "b": b})
    one, two = [k for k in p.state["timeline"]["clips"] if src[0] - 0.01 <= k["src_in"] and k["src_out"] <= src[1] + 0.01 and a - 0.01 <= T.t0(k) < b - 0.05]
    assert (edits.shows(one), edits.shows(two)) == ("pip", "face") and one["id"] == c["id"] != two["id"] and abs(T.t0(two) - (b - 1)) < 0.05
    assert two["motion"]["at"] == [0.4, 0.3] and one["src_out"] == two["src_in"] and p.state["timeline"]["frames"] == n
    edits.apply(p, {"op": "view", "what": "game", "a": T.t0(two), "b": T.t1(two)})
    two = next(k for k in p.state["timeline"]["clips"] if k["id"] == two["id"])
    assert edits.shows(two) == "game" and two["motion"]["base"] == 1.0 and "at" not in two["motion"] and not T.check(copy.deepcopy(p.state["timeline"]), p.state["takes"])
    before = p.state["timeline"]
    with mock.patch.object(edits.picture, "face", return_value=None):
        assert refused(edits.apply, p, {"op": "view", "what": "face", "a": a, "b": b}), "obličej není vidět"
    other = next(k for k in before["clips"] if not k.get("pip"))
    for bad in ({"op": "say", "text": "  "}, {"op": "say", "id": "neni", "text": "a"}, {"op": "view", "what": "game", "a": T.t0(other), "b": T.t1(other)}, {"op": "view", "what": "nic", "a": 1, "b": 3}, {"op": "view"}):
        assert refused(edits.apply, p, bad), bad
    for bad in ({"op": "still", "id": "neni"}, {"op": "cut", "a": 0, "b": 9999}, {"op": "move", "id": "neni", "t": 1}, {"op": "move"}, {"op": "smaž vše"}, {"op": "add", "what": "sfx", "path": "neni.mp3"}):
        assert refused(edits.apply, p, bad), bad
    assert p.state["timeline"] is before, "odmítnutá úprava změnila střih"
    for _ in range(11):
        edits.apply(p, {"op": "undo"})
    assert p.state["timeline"] == tl0 and p.state["edits"] == 0 and refused(edits.apply, p, {"op": "undo"})


def test_learning_needs_approval():
    p, kept = project(), learn.candidate()
    active = copy.deepcopy(learn._active())
    x = next(i for i in p.state["timeline"]["items"] if i["type"] == "meme")
    pipeline.edit(p, {"op": "del", "ids": [x["id"]]})
    pipeline.edit(p, {"op": "undo"})
    assert x["title"] not in learn.candidate().get("meme_bad", {}), "vzaté zpět, a přesto naučené"
    for _ in range(2):
        learn.record({"op": "del"}, x, None)
    assert learn.remark("tempo je pomalé", p.state["timeline"])[0] == ["rychlejší tempo"]
    assert x["title"] in learn.bad(learn.candidate(), "meme_bad") and learn._active() == active, "poznatek se použil bez schválení"
    assert any(x[0] == "tune/pace" and isinstance(x[2], float) for x in learn.state()["changes"]), "stránka by ukázala surová data"
    learn.drop("tune/pace")                                         # one of them he does not want; the others stay
    assert "tune" not in learn.candidate() and x["title"] in learn.candidate()["meme_bad"]
    assert refused(learn.approve), "schválení bez testu"
    ran = []

    def tests(cmd, env, **kw):
        ran.append(json.loads(Path(env["NEON5_DATA"], "uceni5", "kandidat.json").read_text("utf-8")))
        return mock.Mock(returncode=0, stdout="67/67 v pořádku")
    with mock.patch.object(learn.subprocess, "run", tests):
        assert learn.test()["ready"] and ran == [learn._core(learn.candidate())], "zkouška běžela bez toho, co se zkouší"
    learn.write_json(learn.TEST, {"mark": learn._mark(learn.candidate()), "ok": True, "result": "", "time": learn.time.time()})
    learn.approve()
    assert x["title"] in learn.bad(learn._active()["learned"], "meme_bad")
    learn.back(active["version"])
    assert learn._active()["learned"] == active["learned"]
    learn.write_json(learn.CANDIDATE, kept)


def test_remarks_about_effects():
    """What a friend of the owner wrote under a video, and the program answered "learned: nothing" to every line."""
    kept = learn.candidate()
    try:
        for text, want in (("0:18 žádný zoomování", ["méně přiblížení"]), ("PUNCH ZOOMY NEDAVAT", ["žádných přiblížení"]), ("3:12 punch zoomy, nelíbí se mi to", ["méně přiblížení"]),
                           ("2:15 – 2:16 nedávat punch zoomy", ["méně přiblížení"]), ("nechci aby to dávalo punch zoomy nebo otřesy", ["žádných přiblížení", "žádných otřesů"]),
                           ("trochu víc efektů", ["víc přiblížení", "víc otřesů", "víc přechodů", "víc zvuků"]), ("moc memů", ["méně memů, budu přísnější"]), ("rozumím, dobrá punchline", []), ("super", []),
                           ("zoomy byly super", []), ("přidej nějaké zoomy", ["víc přiblížení"]), ("viac zoomov", ["víc přiblížení"]), ("nechci tolik zvuků", ["méně zvuků"]), ("nejvíc mi vadily zoomy", ["méně přiblížení"]),
                           ("zoomy navíc", ["méně přiblížení"]), ("v mém videu nechci zoomy", ["žádných přiblížení"]), ("není tam žádný zoom", ["víc přiblížení"]), ("zoomy nejsou dobré", ["méně přiblížení"]),
                           ("méně zoomů, víc memů", ["méně přiblížení", "víc memů"]), ("pomalejší tempo", ["pomalejší tempo"]), ("moc rychlé střihy, nestíhám", ["pomalejší tempo"]), ("nebylo to nudné", [])):
            learn.write_json(learn.CANDIDATE, {})
            got = learn.remark(text, None)[0]
            assert got == want, (text, got)
        assert learn.remark("super\nzvuk mikrofonu praská", None) == ([], ["zvuk mikrofonu praská"], []), "čemu nerozumí, to má říct"
        learn.write_json(learn.CANDIDATE, {})
        learn.remark("nechci zoomy", None)
        base = settings.style(fake.options(style="dynamic"))
        st = learn.tuned(base, learn.candidate())
        assert st["punch_per_min"] == st["push"] == 0 and st["flip"] == 1.0 and st["jokes"] and st["sfx_per_min"] == base["sfx_per_min"]
        assert learn.tuned({**base, "shake_per_min": None}, {"tune": {"shake_per_min": 0.0}})["shake_per_min"] == 0, "kanál bez limitu"
        assert learn.tuned(base, {}) == {**base, "jokes": True} and not learn.tuned({**base, "punch_per_min": 0.3}, {})["jokes"]
        learn.remark("víc zoomů", None)
        assert 0 < learn.tuned(base, learn.candidate())["punch_per_min"] < base["punch_per_min"], "z nuly se dá vrátit"
    finally:
        learn.write_json(learn.CANDIDATE, kept)


def test_a_remark_changes_this_cut_too():
    """The friend wrote it under his video, and nothing happened to the video."""
    p, kept = project(), learn.candidate()
    tl = p.state["timeline"]
    a, b = [c for c in tl["clips"] if c["kind"] == "talk" and c["frames"] > 60][:2]
    for c, why in ((a, "důraz na „klíč“"), (b, "pointa na „umřel“")):
        c["motion"].update(punch=[{"t": 0.5, "z": 1.3, "d": 0.1, "why": why}], shake=[{"t": 0.5, "d": 0.3, "a": 5}])
        T.item(tl, "sfx", T.t0(c) + 0.6, T.t0(c) + 1.2, why, path="x", title="Boom.mp3", kind="impact", gain=-12, prio=2)
    zooms = lambda: [bool(k["motion"]["punch"]) for c in (a, b) for k in p.state["timeline"]["clips"] if k["id"] == c["id"]]
    booms = lambda: sum(x.get("title") == "Boom.mp3" for x in p.state["timeline"]["items"])
    say = lambda text: server._feedback(p, {"verdict": "ok", "text": text})
    try:
        p.state["report"] = {"duration": T.seconds(tl) + 30}         # the cut changed since: his times are of another video
        assert say(f"{mmss(T.t0(a) + 0.5)} nedávat zoom")["done"] == 0 and zooms() == [True, True]
        p.state["report"] = {"duration": T.seconds(tl)}
        assert say(f"{mmss(T.t0(a) + 0.5)} nedávat zoom")["done"] == 1 and zooms() == [False, True] and booms() == 1, "zoom i s jeho zvukem"
        assert say("nechci otřesy")["done"] == 1 and not any(c["motion"]["shake"] for c in p.state["timeline"]["clips"]) and zooms() == [False, True]
        assert say("moc zoomů")["done"] == 0 and p.state["edits"] == 2, "o kolik méně, to rozhodne až nový střih"
    finally:
        learn.write_json(learn.CANDIDATE, kept)


def test_other_peoples_computers():
    """OpenCV cannot open a file in C:\\Users\\Jiří, so there the camera was never found; and without Edge WebView2 the window stayed empty."""
    import shutil
    from neon5 import __main__
    from neon5.brain import picture
    there = DATA / "Žluťoučký kůň" / "oči.onnx"
    there.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(picture.FACES, there)
    with mock.patch.object(picture, "FACES", there):
        assert picture.faces(640, 360).detect(np.zeros((360, 640, 3), np.uint8))[1] is None
    with mock.patch("webview.platforms.winforms.renderer", "mshtml"), mock.patch("webview.create_window") as made:
        assert __main__._window("http://127.0.0.1:1/") is False and not made.called, "stará Internet Explorer"
    with mock.patch.object(__main__, "NEEDED", ("tuhle_nema",)), mock.patch.object(__main__.subprocess, "Popen") as run:
        assert __main__._missing()
    cmd = run.call_args[0][0].replace("-m pip install -r requirements.txt", "--version").replace('start ""', "echo spoustim")
    said = __main__.subprocess.run(cmd, capture_output=True, text=True, stdin=__main__.subprocess.DEVNULL, timeout=60).stdout
    assert "Python 3" in said and "spoustim" in said, (cmd, said)                                       # cmd did not understand the quotes: nothing was installed
    assert desktop().is_dir()


def test_a_tidied_desktop():
    """He moved everything from the desktop into one folder on it: a new video would have come out without music, sounds and memes."""
    desk = DATA / "plocha"
    there = desk / "vsechno" / "asset pack"
    there.mkdir(parents=True, exist_ok=True)
    p = Project.create("úklid", assets_dir=str(desk / "asset pack"))
    with mock.patch.object(pipeline, "desktop", lambda: desk), mock.patch.object(pipeline, "APP", DATA / "program" / "neon cut"):
        assert pipeline.default_pack() == pipeline.pack_folder(p) == p.state["assets_dir"] == str(there)


def test_a_moved_recording_is_found_with_its_transcript():
    """The same tidying: the program only said that the recording is not there, and a new cut would transcribe it for an hour again."""
    import shutil
    from neon5 import ff
    desk = DATA / "plocha2"
    old, new, other = desk / "nahrávky" / "hra.mp4", desk / "vsechno" / "nahrávky" / "hra.mp4", desk / "Programy" / "hra.mp4"
    for x in (old, other):
        x.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(fake.media()[0], old)
    ff.run(["-f", "lavfi", "-i", "testsrc2=s=64x36:r=30", "-t", 5, "-y", other])                          # another recording of the same name
    ff.cached(old, "asr_v3_sk.json").write_text("{}", "utf-8")
    p = Project.create("přesun", takes=[{"id": "t", "name": "hra.mp4", "path": str(old), "duration": ff.probe(old)["duration"]}], footage=str(old))
    with mock.patch.object(pipeline, "desktop", lambda: desk):
        assert pipeline.find_takes(p) == [] and p.state["takes"][0]["path"] == str(old)
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(old, new)
        assert pipeline.find_takes(p) == [] and p.state["takes"][0]["path"] == p.state["footage"] == str(new)
        assert ff.cached(new, "asr_v3_sk.json").read_text("utf-8") == "{}"
        new.unlink()
        assert pipeline.find_takes(p) == [str(new)] == [p.state["footage"]], "jiný záznam stejného jména"
        q = Project.create("ještě neprojitý", footage=str(desk / "Programky" / "hra.mp4"))
        assert pipeline.find_takes(q) == [] and q.state["footage"] == str(other)


def test_dialog_without_tkinter():
    """The Python in the installer has no tkinter: on other computers no button for choosing a file or a folder did anything."""
    import sys
    import webview
    asked = []
    window = mock.Mock(create_file_dialog=lambda kind, **k: asked.append((kind, k)) or (("C:/Videa",) if kind == webview.FileDialog.FOLDER else None))
    with mock.patch.dict(sys.modules, {"tkinter": None}):
        with mock.patch.object(webview, "windows", [window]):
            assert server.dialog("folder") == ["C:/Videa"] and server.dialog("file") == [] == server.dialog("media")
        for _, k in asked:
            [webview.util.parse_file_type(t) for t in k["file_types"]]                     # a comma in the name of the filter is an error
        assert [k["allow_multiple"] for _, k in asked] == [False, False, True]
        with mock.patch.object(webview, "windows", []):
            assert refused(server.dialog, "folder"), "v prohlížeči bez tkinteru musí být vidět proč"


def test_description_for_youtube():
    """"The description is too long, it must have 500 characters at most." The names of the music files alone took a thousand."""
    songs = {"Hitman (Kevin McLeod) - Vanoss Gaming Background Music (HD) ( 160kbps ).mp3": "Kevin MacLeod (incompetech.com, CC BY 4.0)", "Hej (Rysk) - Royalty Free Background Music (HD) ( 160kbps ).mp3": "Rysk",
             "Lupus Nocte - Hadouken (Royalty Free Music).mp3": "Lupus Nocte", "[UPPBEAT] aura-tatami-main-version-02-18-7741.mp3": "Uppbeat", "Home.mp3": "Home",
             "Strategic Action Music Loop - Chasing Background Music - Royalty Free.mp3": "Strategic Action Music Loop", "Copyright Free Military Music - _Legionnaire_ by Scott Buckley.mp3": "Scott Buckley"}
    assert {x: publish.author(x) for x in songs} == songs
    tl = T.empty()
    for k in range(24):
        T.clip(tl, "a", 100 * k, 100 * k + 95, f"s{k}", "talk", first=True)
        tl["chapters"].append({"scene": f"s{k}", "title": f"Tohle je kapitola číslo {k}"})
    T.place(tl)
    for k, x in enumerate(songs):
        T.item(tl, "music", 10 * k, 10 * k + 9, "", title=x, risk="unknown" if x == "Home.mp3" else "low")
    tl["credits"] = ["Fortnite skin „Tracer“: fortnite-api.com", "Obrázek „Rat“: Wikipedia / Wikimedia Commons – https://en.wikipedia.org/wiki/Rat", "Foto „Les“ – Jan Novák, CC BY-SA 4.0: https://commons.wikimedia.org/w/index.php?curid=68"]
    assert publish.title({"name": "2026-12-06 12-17-42", "genre": {"game": "Fortnite"}, "thumbs": [{"words": "Kdo umřel dřív?"}]}) == "Kdo umřel dřív? | Fortnite"
    assert publish.title({"name": "Můj díl 5"}) == "Můj díl 5"
    d, full = publish.description("Test", tl), publish.sources(tl)
    lines = d.split("\n")
    assert len(d) <= 500 and lines[0] == "Test" and lines[2].startswith("0:00 ") and sum(x[:1].isdigit() for x in lines) >= 8 and "http" not in d and "licenc" not in d, d
    assert "Obrázky: fortnite-api.com, Jan Novák, CC BY-SA 4.0, Wikipedia / Wikimedia Commons" in d and "Scott Buckley" in d, d
    assert "Home.mp3 (zkontroluj licenci)" in full and "https://en.wikipedia.org/wiki/Rat" in full, full
    tl["credits"] = [f"Foto „x“ – {'autor' * 9} {k}, CC BY 4.0: https://x" for k in range(20)]
    assert len(publish.description("Test", tl)) <= 500 and len(publish.description("x" * 900, tl)) <= 500


def test_publish():
    p, out = project(), DATA / "export"
    assert refused(publish.export, p, out)
    (p.dir / "neon_cut.mp4").write_bytes(b"video")
    p.set(output="neon_cut.mp4")
    a, b = publish.export(p, out), publish.export(p, out)
    assert a != b and a.endswith("Test díl 12.mp4") and open(a, "rb").read() == b"video", (a, b)
    his = out / "Test díl 12 – popis.txt"                                  # he moved the video away and wrote his own description
    Path(a).unlink()
    his.write_text("moje", encoding="utf-8")
    assert publish.export(p, out) not in (a, b) and his.read_text("utf-8") == "moje"

    def full(src, dst):
        Path(dst).write_bytes(b"vi")
        raise OSError("disk")
    with mock.patch.object(publish.shutil, "copy2", full):
        try:
            publish.export(p, out)
        except OSError:
            pass
    assert not list(out.glob("*.part")) and not publish.copying
    tl = {"chapters": [{"scene": f"s{k}", "title": f"Kapitola {k}"} for k in range(4)],
          "clips": [{"start": k * 1800 * 2, "frames": 3600, "kind": "talk", "scene": f"s{k}", "first": True} for k in range(4)], "frames": 14400}
    ch = publish.chapters(tl)
    assert ch[0][0] == 0 and len(ch) == 4 and all(y[0] - x[0] >= 10 for x, y in zip(ch, ch[1:]))
    for k, c in enumerate(tl["clips"]):                                    # and in his own words; the third part has nothing to choose from
        c.update(take="t", src_in=k * 1000, src_out=k * 1000 + 120, id=f"c{k}")
    say = lambda k, i, text: {"id": f"{k}{i}", "take": "t", "s": k * 1000 + i * 5, "e": k * 1000 + i * 5 + 3, "heur": 1.0, "text": text,
                              "words": [{"w": w, "s": 0, "e": 0, "p": 0.9} for w in text.split()]}
    us = [say(k, i, t) for k in (0, 1, 3) for i, t in enumerate([f"prečo je hmla číslo {k}?", "tak dobre teda", "ideme ďalej kamo"])] + [say(2, 0, "dobre dobre")]
    us += [say(k, 5, "kde je ten hluf?") for k in (0, 1, 3)]               # a misheard word: the next best instead
    llm = publish.shorts.llm
    real, llm.choice, llm.yes = (llm.choice, llm.yes), lambda ctx, ask, opts: {x: 2 * ("hluf" in x) + ("?" in x) for x in opts}, lambda ctx, ask: 5 - 9 * ("hluf" in ctx)
    try:
        publish.name_chapters(tl, us, "slovensky")
    finally:
        llm.choice, llm.yes = real
    many = us + [say(9, i, "čiže viete dobre") for i in range(9)]          # what he says all the time names no chapter
    assert publish.shorts.speller(many, "slovensky")("čiže viete") and not publish.shorts.speller(many, "slovensky", telling=True)("čiže viete")
    assert publish.chapters(tl) == [(0.0, "Prečo je hmla číslo 0?"), (120.0, "Prečo je hmla číslo 1?"), (360.0, "Prečo je hmla číslo 3?")], publish.chapters(tl)


def test_fetch():
    data = bytes(range(256)) * 4000

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/sdileni":
                body, kind = b'<a href="/x">nic</a><a href="/soubor">St\xc3\xa1hnout</a>', "text/html"
            else:
                body, kind = data, "video/mp4"
            r = self.headers.get("Range")
            start = int(r[6:-1]) if r else 0
            self.send_response(206 if r else 200)
            self.send_header("Content-Type", kind)
            if kind != "text/html":
                self.send_header("Content-Disposition", 'attachment; filename="../../zly.mp4"')
            self.send_header("Content-Length", str(len(body) - start))
            self.end_headers()
            try:
                self.wfile.write(body[start:])
            except OSError:
                pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base, d = f"http://127.0.0.1:{s.server_address[1]}", DATA / "stazeno"
    f = fetch.fetch(base + "/sdileni", d, lambda *a: None)
    assert f.parent == d and f.read_bytes() == data, "soubor mimo složku nebo poškozený"
    f.rename(d / (f.name + ".part"))
    (d / (f.name + ".part")).write_bytes(data[:1000])                 # a broken download goes on
    assert fetch.fetch(base + "/soubor", d, lambda *a: None).read_bytes() == data
    s.shutdown()


def test_import():
    old = {"id": "x", "name": "Starý", "footage_dir": "C:/v", "options": {"style": "hyper", "nesmysl": 1},
           "takes": [{"id": "t00", "path": "C:/v/a.mp4", "name": "a", "duration": 60.0, "layout": {"type": "full"}}],
           "units": [{"id": "t00_u0", "take": "t00", "s": 1.0, "e": 3.0, "words": [], "text": "ahoj", "selected": True}, {"id": "t00_u1", "take": "t00", "s": 4.0, "e": 6.0, "words": [], "text": "škola"},
                     {"id": "t00_u2", "take": "t00", "s": 7.0, "e": 9.0, "words": [], "text": "doma"}],
           "stories": [{"id": "s0", "take": "t00", "kind": "talk", "s": 1.0, "e": 3.0, "units": ["t00_u0"], "text": "ahoj", "score": 0.6, "punch": None, "title": "A", "selected": True, "ai": 0.8, "brain": "silné"},
                       {"id": "s1", "take": "t00", "kind": "talk", "s": 4.0, "e": 6.0, "units": ["t00_u1"], "text": "škola", "score": 0.6, "punch": None, "critic": {"private": 0.5, "needs": "s0"}},
                       {"id": "s2", "take": "t00", "kind": "talk", "s": 7.0, "e": 9.0, "units": ["t00_u2"], "text": "doma", "score": 0.6, "punch": None, "critic": {"private": 0.4}}],
           "timeline": {"clips": [{"kind": "talk", "take": "t00", "src_in": 1.0, "src_out": 3.0, "frames": 60, "story": "s0", "story_start": True}],
                        "music": [{"start": 0, "end": 2, "path": str(fake.media()[1] / "sfx" / "Pop.mp3"), "name": "m"}], "sfx": [], "overlays": []}}
    keep = copy.deepcopy(old)
    st = importer.convert(old)
    assert old == keep and st["stage"] == "review" and st["scenes"][0]["selected"] and st["options"]["style"] == "hyper" and "nesmysl" not in st["options"]
    assert importer.convert({**old, "options": {"effects": False}})["options"]["effects"], "ve čtyřce to bylo jen zpomalení"
    assert T.seconds(st["timeline"]) == 2 and T.items(st["timeline"], "music")
    assert [bool(u.get("private")) for u in st["units"]] == [False, True, True] and st["scenes"][1]["needs"] == "s0", "soukromá řeč ze čtyřky zůstává venku"
    old["takes"][0].update(path=str(fake.media()[0]), duration=90.0)                         # the recording is there: version 5 adds scenes of play without words
    folder = DATA / "stare" / "x"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "project.json").write_text(json.dumps(old), "utf-8")
    more = lambda ss, take, *a: ss + [{"id": "t00_p0", "take": take, "kind": "play", "s": 20.0, "e": 30.0, "units": [], "text": "", "score": 0.5, "punch": None, "title": "", "live": 0.9}]
    with mock.patch.object(importer, "OLD_PROJECTS", folder.parent), mock.patch.object(importer.scenes, "enliven", more):
        p = importer.bring("x")
    assert [s["selected"] for s in p.state["scenes"]][-1] is False and server.view(p)["stage"] == "review", "nešel otevřít"
    word = lambda w, **k: {"w": w, "s": 1.0, "e": 1.4, "p": 0.9, **k}
    u = importer._units([{**old["units"][0], "words": [word("mapu.", hud=True), word("mapu", hud=False), word("vole", hud=True), word("Dane", look=[0.6, 0.4, "dan"])]}])[0]
    assert [w.get("hud") for w in u["words"]] == [[0.915, 0.12], False, False, None] and u["words"][3]["look"][2] == "dan", "střih na tom spadl"
    left, right = [0, 0, 0.5, 1], [0.5, 0, 1, 1]
    take = lambda: {"id": "t00", "path": "x", "layout": {"type": "split_v", "cam": right, "game": left, "game_name": "other"}}
    for on_left, on_right, swapped in ((0.9, 0.0, True), (0.0, 0.9, False), (0.19, 0.0, False), (0.0, 0.0, False)):      # version 4 says the camera is on the right;
        cam, game, t, tl = left if swapped else right, right if swapped else left, take(), {"clips": [{"take": "t00", "cam_box": right, "game_box": left}, {"take": "t00"}]}
        with mock.patch.object(importer.picture, "_faces_in", lambda path, dur, box: on_left if box == left else on_right), \
                mock.patch.object(importer.picture.ff, "probe", lambda path: {"duration": 60.0}):                        # a dark room says nothing: it once swapped right ones
            assert importer._sides(t, tl) is swapped, (on_left, on_right)
        assert t["layout"] == {"type": "split_v", "cam": cam, "game": game, "game_name": "other"} and tl["clips"] == [{"take": "t00", "cam_box": cam, "game_box": game}, {"take": "t00"}]


def test_server():
    s = server.serve(0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    port, p = s.server_address[1], project()

    def call(path, body=None, **head):
        h = {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in head.items()}}
        r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", None if body is None else json.dumps(body).encode(), h)
        try:
            with urllib.request.urlopen(r, timeout=20) as x:
                return x.status, x.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    (p.dir / "neon_cut.mp4").write_bytes(b"0123456789")
    item = next(x for x in p.state["timeline"]["items"] if x.get("path"))
    q = urllib.parse.quote
    assert call("/")[0] == 200 and call("/web/app.js")[0] == 200
    assert call(f"/p/{p.id}/neon_cut.mp4", Range="bytes=2-4") == (206, b"234") and call(f"/p/{p.id}/neon_cut.mp4", Range="bytes=99-")[0] == 416
    assert call(f"/src/{p.id}?p={q(item['path'])}")[0] == 200
    for path in (f"/src/{p.id}?p={q('C:/Windows/win.ini')}", "/web/..%2fserver.py", "/web/../server.py", f"/p/{p.id}/project.json", f"/p/{p.id}/..%2f..%2fsettings5.json"):
        assert call(path)[0] in (400, 404), path
    assert call("/api/projects", Origin="http://zla.cz")[0] == 403 and call("/api/projects", Host="zla.cz")[0] == 403 and call("/api/projects", Sec_Fetch_Site="cross-site")[0] == 403
    assert call("/api/projects", {"name": "x"}, Content_Type="text/plain")[0] == 403
    shown = []
    with mock.patch.object(pipeline, "show", shown.append):                        # the project for Premiere was made and nobody said where
        assert call(f"/api/p/{p.id}/show", {"what": "premiere"})[0] == 400 and call(f"/api/p/{p.id}/show", {})[0] == 200
        p.set(premiere=str(p.dir / "neon_cut.mp4"))
        assert call(f"/api/p/{p.id}/show", {"what": "premiere"})[0] == 200 and shown[-1] == p.dir / "neon_cut.mp4"
    page, sent = (Path(server.__file__).parent / "web/editor.js").read_text(encoding="utf-8"), json.loads(call(f"/api/p/{p.id}")[1])["timeline"]["clips"]
    missing = set(re.findall(r"\b[ck]\.([a-z_]+)", page)) - set(sent[0])           # the side panel was empty: it read what the server had not sent
    assert not missing and any(c["near"] == 1 for c in sent), missing
    code, body = call(f"/api/p/{p.id}/edit", {"op": "del", "ids": [item["id"]]})
    assert code == 200 and all(x["id"] != item["id"] for x in json.loads(body)["timeline"]["items"])
    assert call(f"/api/p/{p.id}/edit", {"op": "undo"})[0] == 200 and call(f"/api/p/{p.id}/edit", {"op": "undo"})[0] == 400
    video, new = p.dir / "neon_cut.mp4", p.dir / "new.mp4"
    video.write_bytes(bytes(24 << 20))
    new.write_bytes(b"new")
    with socket.create_connection(("127.0.0.1", port)) as page:                    # a paused player: it asked for the video and reads no more
        page.sendall(f"GET /p/{p.id}/neon_cut.mp4 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        page.recv(1000)
        time.sleep(0.5)
        replace(new, video)
        page.settimeout(20)
        rest = b"".join(iter(lambda: page.recv(1 << 20), b""))                     # and when it reads on: no error message inside the video
        assert b"error" not in rest and len(rest) < 24 << 20
    from neon5 import __main__
    with mock.patch.dict(__main__.os.environ, {"http_proxy": "http://127.0.0.1:9"}):
        assert __main__._ours(f"http://127.0.0.1:{port}/"), "proxy nastavená ve Windows"
    with open(video, "rb"):                                                        # open in another program: nothing is deleted, not even a part
        code, body = call("/api/projects/delete", {"id": p.id})
        assert code == 500 and "jiný program" in json.loads(body)["error"] and (p.dir / "project.json").exists() and call("/api/trash")[1] == b"[]"
    assert call("/api/projects/delete", {"id": p.id})[0] == 200 and call(f"/api/p/{p.id}")[0] == 400
    name = json.loads(call("/api/trash")[1])[0]["name"]
    assert call("/api/trash/restore", {"name": name})[0] == 200 and call(f"/api/p/{p.id}")[0] == 200
    assert call("/api/trash/purge", {"name": "../projects5"})[0] == 400
    s.shutdown()


def test_a_new_video_waits_for_the_player():
    """The last version was open in a player: half an hour of work ended with an error."""
    old, new = DATA / "old.bin", DATA / "new.bin"
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    player, told = open(old, "rb"), []

    def wait():
        told.append(1)
        if len(told) == 3:
            player.close()
    replace(new, old, wait)
    assert old.read_bytes() == b"new" and len(told) == 3 and not new.exists()


def test_thumbnail_frame():
    """A black frame of a horror game never beats one with something to see, and a dark one is brightened."""
    import numpy as np
    from PIL import Image

    from neon5.out import thumbs
    rng = np.random.default_rng(1)
    dark = Image.fromarray(rng.integers(0, 14, (360, 640, 3), dtype=np.uint8))
    y, x = np.mgrid[0:360, 0:640]
    seen = Image.fromarray(np.stack([x * 255 // 640, y * 255 // 360, (x // 40 + y // 40) % 2 * 200], 2).astype(np.uint8))
    assert thumbs._eye(seen) > thumbs._eye(dark)
    busy = np.zeros((360, 640, 3), np.uint8)
    busy[:150] = rng.integers(0, 255, (150, 640, 3))
    assert thumbs._calm(Image.fromarray(busy), 0, 0.9) == "bottom" and thumbs._calm(Image.fromarray(busy[::-1].copy()), 0, 0.9) == "top"
    dim = Image.fromarray((np.asarray(seen) * 0.2).astype(np.uint8))
    assert np.asarray(thumbs._light(dim)).mean() > 1.8 * np.asarray(dim).mean() and thumbs._light(seen) is seen


def test_thumbnail_light_and_words():
    """The webcam in a dark room is lit without a yellow mask of the face; one with enough light stays as it is, whatever the skin."""
    import numpy as np
    from PIL import Image

    from neon5.out import thumbs
    face = [0.4, 0.2, 0.25, 0.5]

    def lit(room, skin):
        a = np.full((270, 480, 3), room, np.uint8)
        a[54:189, 192:312] = skin
        return np.asarray(thumbs._lit(Image.fromarray(a), face)).astype(float)[120, 250]
    night = lit(26, (62, 30, 14))
    assert 2.2 * 35 < night.mean() < 200 and night[0] / night[2] < 0.6 * 62 / 14, night
    for skin in ((224, 172, 140), (96, 64, 48)):
        assert np.abs(lit(170, skin) - skin).max() < 3, (skin, lit(170, skin))
    img = Image.new("RGBA", (1280, 720), (60, 60, 60, 255))
    thumbs._write(img, "Kde je tá srna?", 563, 1240, "top")
    a = np.asarray(img.convert("RGB")).astype(int)
    white, yellow = (a.min(2) > 240).nonzero(), ((a[..., 0] > 240) & (a[..., 1] > 200) & (a[..., 2] < 60)).nonzero()
    assert white[0].size and yellow[0].size and white[0].mean() < yellow[0].mean()                       # the last line is the yellow one
    assert min(white[1].min(), yellow[1].min()) > 540 and max(white[1].max(), yellow[1].max()) < 1265      # and nothing leaves the picture


def test_thumbnail_without_a_camera():
    """Fortnite without a camera: the map, the messages and the weapons were all over it and two lines of words over the rest. And in the corner
    YouTube writes the length of the video over the words."""
    from PIL import Image

    from neon5.out import thumbs
    ink = lambda img: (lambda a: ((a.min(2) > 240) | (a[..., 0] > 240) & (a[..., 1] > 200) & (a[..., 2] < 60)).nonzero())(np.asarray(img.convert("RGB")).astype(int))
    for words, x0, x1, lines in (("Kdo umřel dřív?", 48, 1232, 1), ("Spadli ze stromu?!", 48, 1232, 1), ("Nejnebezpečnější nepřítel celého ostrova", 48, 1232, 2), ("Kde je tá srna?", 563, 1240, 2)):
        img = Image.new("RGBA", (1280, 720), (60, 60, 60, 255))
        thumbs._write(img, words, x0, x1, "bottom")
        y, x = ink(img)
        assert (y.max() - y.min() > 260) == (lines == 2), (words, y.min(), y.max())
        assert not ((x > thumbs.LENGTH[0]) & (y > thumbs.LENGTH[1])).any() and x.min() > 20 and x.max() < 1265, (words, x.min(), x.max(), y[x > thumbs.LENGTH[0]].max())
    rng, asked = np.random.default_rng(2), []
    plain = Image.fromarray(np.uint8(rng.integers(60, 200, (45, 80, 3)))).resize((640, 360))
    other = Image.fromarray(np.uint8(rng.integers(60, 200, (45, 80, 3)))).resize((640, 360))
    loading = Image.fromarray(np.uint8(rng.integers(0, 2, (45, 80, 3)) * 255)).resize((640, 360))

    def at(path, t):                                                        # 10–20: a loading screen, the most colourful of all
        asked.append(t)
        return loading if 10 <= t < 20 else plain if int(t) % 2 else other
    out = DATA / "t.jpg"
    with mock.patch.object(thumbs, "_picture", at), mock.patch.object(thumbs, "_writing", lambda im: 0), mock.patch.object(thumbs, "_calm", lambda *a: "top"):
        assert thumbs.make_one({"path": "x", "layout": {"cam": None}}, 31.0, "A", out, "left", [12.0, 25.0])
    low = np.asarray(Image.open(out).resize((640, 360))).astype(int)[300:]
    alike = lambda im: np.corrcoef(low.ravel(), np.asarray(im.crop((120, 67, 520, 292)).resize((640, 360))).astype(int)[300:].ravel())[0, 1]
    assert alike(loading) < 0.3 and max(alike(plain), alike(other)) > 0.8, (alike(loading), alike(plain), alike(other))
    cam = np.array(plain) // 2                                              # his window in the corner is not there a second time
    cam[200:, 440:] = 255, 0, 255
    with mock.patch.object(thumbs, "_picture", lambda path, t: Image.fromarray(cam)), mock.patch.object(thumbs, "_writing", lambda im: 0), mock.patch.object(thumbs, "_person", lambda im: None):
        assert thumbs.make_one({"path": "x", "layout": {"type": "corner", "cam": [440 / 640, 200 / 360, 1, 1]}}, 31.0, "A", out, "left")
    a = np.asarray(Image.open(out)).astype(int)
    assert not ((a[..., 0] > 200) & (a[..., 1] < 60) & (a[..., 2] > 200)).any()


def test_other_thumbnails_are_other_moments():
    """"Udělat jiné" made the same three again. And a picture must not promise what is not in the video (scene 1)."""
    from neon5.out import thumbs
    us = [{"id": f"u{k}", "take": "t", "s": k * 100.0, "e": k * 100.0 + 20, "text": "kde je tá srna", "words": []} for k in range(8)]
    ss = [{"id": f"s{k}", "take": "t", "kind": "talk", "s": u["s"], "e": u["e"], "units": [u["id"]], "score": 0.5, "live": 1 - k / 10, "punch": u["id"], "title": f"m{k}", "selected": k != 1}
          for k, u in enumerate(us)]
    p, made = Project.create("náhledovky", takes=[{"id": "t", "path": "x"}], units=us, scenes=ss, options={"local_ai": False}), []
    with mock.patch.object(thumbs, "make_one", lambda take, t, words, out, side, views=(): made.append(words) or True):
        for other in (False, True, True, False):
            thumbs.make(p, lambda f, m: None, other=other)
    assert " ".join(made) == "m0 m2 m3 m4 m5 m6 m7 m0 m2 m0 m2 m3" and all(x["made"] for x in p.state["thumbs"]), made
    p.state["takes"][0]["layout"] = {"cam": [0, 0, 0.5, 1]}                 # without the model there are pictures without him and he is told why
    with mock.patch.object(thumbs, "make_one", lambda *a: True), mock.patch.object(thumbs, "_scissors", side_effect=OSError("bez internetu")):
        thumbs.make(p, lambda f, m: None)
    assert len(p.state["thumbs"]) == 3 and any(x["level"] == "warn" and "176 MB" in x["msg"] for x in p.state["log"]), p.state["log"][-2:]


def _title_template(path):
    """What "Basic Title.mogrt" of Premiere looks like inside, as much of it as the program touches."""
    import base64
    import gzip
    import io
    import struct
    import zipfile
    keys = ("mFontName", "mFontSize", "mFillColor", "mStrokeVisible", "mStrokeWidth", "mStrokeColor")
    text = json.dumps({"mTextParam": {"mStyleSheet": {"mText": "Your Title Here", **{k: {"mParamValues": [[0, 1]]} for k in keys}}}}).encode("utf-16-le")
    code = base64.b64encode(struct.pack("<II", len(text), 0) + text).decode()
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("a.prproj", gzip.compress(f"<OriginalDuration>1000</OriginalDuration><End>1000</End><Name>Source Text</Name><StartKeyframeValue Encoding=\"base64\" BinaryHash=\"x\">{code}</StartKeyframeValue>".encode()))
    about = {"clientControls": [{"type": 6, "value": {"strDB": [{"localeString": "en_US", "str": "Your Title Here"}]}}], "sourceInfoLocalized": {"en_US": {"duration": {"scale": 100, "value": 492}}}}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.prgraphic", inner.getvalue())
        z.writestr("definition.json", json.dumps(about))
    return path


def test_premiere_project():
    """The owner: "every shot, everything that is in the video, I want to be able to change in Premiere." The recording itself is on the timeline, each kind of
    thing on a track of its own, nothing over itself, and what the script adds belongs to clips that are there."""
    import base64
    import gzip
    import io
    import zipfile
    from xml.etree import ElementTree
    tl, takes, _, lib, _, _ = make(cam=True)
    tl["items"] += [{"id": "x1", "type": "text", "t0": 1.0, "t1": 3.0, "why": "", "style": "say", "text": "Jsi v poho bro?", "y": 0.53, "user": True}]
    tl["clips"][2]["motion"]["punch"] = [{"t": 0.3, "z": 1.3, "d": 0.1, "why": "", "until": 0.8}]
    for c in tl["clips"]:
        c["motion"].pop("fright", None)
    next(c for c in tl["clips"] if c.get("shot") == "pip" and c["frames"] > 45)["motion"]["fright"] = [{"t": 0.5, "d": 0.45, "why": ""}]
    word = next(i for i, c in enumerate(tl["clips"]) if i > 2 and c.get("shot") and c["frames"] > 60 and not c["motion"].get("fright"))      # closer to his face with each word
    tl["clips"][word]["shot"] = "cam"
    tl["clips"][word]["motion"].update(base=1.0, at=[0.3, 0.35], focus=[], punch=[{"t": t, "z": 1.25, "d": 0.3, "step": True, "why": ""} for t in (0.2, 0.6, 1.0)])
    folder, template = fake.DIR / "premiere", _title_template(fake.DIR / "Basic Title.mogrt")
    read = lambda f: ElementTree.fromstring(f.read_text("utf-8").split("\n", 2)[2])
    for native in (False, True):
        with mock.patch.object(premiere, "_template", lambda: template):
            f, more = premiere.project(tl, takes, lib, "Díl 1/2", folder, native=native)
        x = read(f)
        video, audio = ([t.findall("clipitem") for t in x.findall(f".//sequence/media/{m}/track")] for m in ("video", "audio"))
        for t in video + audio:
            assert all(int(a.findtext("end")) <= int(b.findtext("start")) for a, b in zip(t, t[1:])), "dvě věci přes sebe v jedné stopě"
        assert len(video[0]) == len(tl["clips"]) and len(audio) == 2 * len(more["sounds"]) and more["names"][:2] == ["Hra", "Kamera" if native else "Stín kamery"]
        assert sum(int(c.findtext("end")) - int(c.findtext("start")) for c in video[0]) == tl["frames"]
        for c in x.iter("pathurl"):
            assert Path(urllib.parse.unquote(c.text.removeprefix("file://localhost/"))).is_file(), c.text
        zoom = [float(k.findtext("value")) for k in video[0][2].iter("keyframe")]
        assert zoom and zoom[0] == zoom[-1] == min(zoom) and abs(max(zoom) / zoom[0] * tl["clips"][2]["motion"]["base"] - 1.3) < 0.01, zoom
        c, (sw, sh), par = tl["clips"][word], [premiere.ff.probe(takes[0]["path"])["video"][k] for k in "wh"], lambda name: next(p for p in video[0][word].iter("parameter") if p.findtext("parameterid") == name)
        value, corner = lambda v: (float(v.find("horiz").text), float(v.find("vert").text)), c["cam_box"]
        off = value(par("centerOffset").find("value"))
        assert off == (0, 0), "k poloze s klíči Premiere kotevní bod nepřičítá, obličej by byl vedle"
        for k, want in ((0, (0.5, 0.5)), (-1, (0.3, 0.425))):          # what of his camera is in the middle: first the middle of it, at the end his face (of its height only a half is seen)
            s, by = float(par("scale").findall("keyframe")[k].findtext("value")) / 100, value(par("center").findall("keyframe")[k].find("value"))
            seen = [(o + 0.5) - (p + o) / s for o, p in zip(off, by)]
            assert np.allclose([(seen[0] - corner[0]) / (corner[2] - corner[0]), (seen[1] - corner[1]) / (corner[3] - corner[1])], want, atol=0.01), (k, seen, want)
        at = [[(int(k.findtext("when")), float(k.find("value/horiz").text), float(k.find("value/vert").text)) for k in p.iter("keyframe")] for c in video[1] for p in c.iter("parameter") if p.findtext("parameterid") == "center"]
        (scream,) = [ks for ks in at if ks]                               # the window shakes only in the one shot he screams in, there and back
        assert len(scream) == 16 and scream[0][1:] == scream[-1][1:] and len({k[1:] for k in scream}) == 15, scream
    small = [c for c in tl["clips"] if c.get("shot") == "pip"]
    assert small and [t for t, _, _ in more["fx"]].count(1) == len(small) and all(k < len(video[t]) for t, k, _ in more["fx"])
    assert [names[-1] for _, names, _ in more["fx"][0][2]] == ["Transform", "Drop Shadow", "Drop Shadow"]
    (track, at, file, _), = [t for t in more["texts"] if "JSI V POHO" in t[2]]
    assert len(video) <= track < more["tracks"] and at == 1.0
    with zipfile.ZipFile(file) as z:
        s = gzip.decompress(zipfile.ZipFile(io.BytesIO(z.read("project.prgraphic"))).read("a.prproj")).decode()
        about = json.loads(z.read("definition.json"))
    raw = base64.b64decode(re.search(r">([^<>]+)</StartKeyframeValue>", s)[1])
    look = json.loads(raw[8:].decode("utf-16-le"))["mTextParam"]["mStyleSheet"]
    assert (look["mText"], look["mFontName"]["mParamValues"]) == ("JSI V POHO BRO?", [[0, "Impact"]]) and int.from_bytes(raw[:4], "little") == len(raw) - 8
    assert about["clientControls"][0]["value"]["strDB"][0]["str"] == "JSI V POHO BRO?" and about["sourceInfoLocalized"]["en_US"]["duration"]["value"] == 200 and str(2 * premiere.TICKS) in s


def test_premiere_sounds_as_the_video():
    """The picture was the same and the sound was not: 9 dB quieter and with music that did not step back. What the mix does with the volume is in the project as
    keyframes, what the whole video gets at the end is on the master (without Premiere in every clip), a faster shot keeps its pitch."""
    from xml.etree import ElementTree
    takes, tl = fake.material()[0], T.empty()
    T.clip(tl, "t00", 5, 9, "s")
    T.clip(tl, "t00", 20, 28, "s", "lapse", 4)
    T.place(tl)
    song = next(str(f) for f in fake.media()[1].rglob("*.*") if f.suffix in (".mp3", ".wav") and (ff.duration(f) or 0) > 7)
    tl["items"] = [{"id": "m1", "type": "music", "t0": 0.0, "t1": 6.0, "path": song, "off": 0.0}]

    def mixed(tl, takes, out, *a):
        out.touch()
        return [(1.0, 2.0, 5.0)], np.where((np.arange(700) > 250) & (np.arange(700) < 350), -12.0, -25.0)
    db = lambda v: 20 * np.log10(float(v))
    for native, boost in ((False, 6.0), (True, 0.0)):
        with mock.patch.object(premiere.mix, "mix", mixed), mock.patch.object(premiere.render, "loudness", lambda pcm: "volume=6.00dB,alimiter=limit=0.84"):
            f, more = premiere.project(tl, takes, {}, "zvuk", fake.DIR / "premiere zvuk", native=native)
        tracks = ElementTree.fromstring(f.read_text("utf-8").split("\n", 2)[2]).findall(".//sequence/media/audio/track")
        lines = [[(int(k.findtext("when")), db(k.findtext("value"))) for k in c.iter("keyframe")] for c in tracks[0].findall("clipitem")]
        assert more["sounds"] == ["Záznam", "Hudba"] and more["loud"] == 6.0 and more["fast"] == [[0, 1, 4.0]]
        said = lambda t: np.interp((5 + t) * 30, *zip(*lines[0])) - boost                       # its keys are in the time of the recording
        assert len(lines[0]) < 10 and all(abs(said(t) - want) < 0.5 for t, want in ((0, 0), (0.95, 0), (1.15, 5), (1.8, 5), (2.05, 0), (3.9, 0))), lines[0]
        assert not lines[1] and abs(db(tracks[0].findall("clipitem")[1].find(".//parameter[parameterid='level']/value").text) - boost + 3) < 0.01
        way = [(int(k.findtext("when")), db(k.findtext("value"))) for k in tracks[2].iter("keyframe")]
        heard = lambda t: np.interp(t * 30, *zip(*way))
        assert abs(heard(3.0) - heard(1.5) - 13) < 0.1 and abs(heard(5.0) - heard(1.5)) < 3 and max(heard(0), heard(5.95)) < heard(1.5) - 20, way


def test_stop_while_the_sound_is_mixed():
    """Stop came out as "WinError 32" and the sound of the whole video stayed on the disk: the stopped function still held it open."""
    from neon5.out import mix
    takes, tl, snd = fake.material()[0], T.empty(), fake.DIR / "stop.f32"
    T.clip(tl, "t00", 5, 9, "s")
    T.place(tl)

    def stop(f, what=""):
        raise InterruptedError
    for run in (lambda: mix.mix(tl, takes, snd, stop), lambda: premiere.project(tl, takes, {}, "stop", snd.parent, stop, native=True)):
        try:
            with mix.scratch(snd):
                run()
            raise AssertionError("nezastavilo se to")
        except InterruptedError:
            assert not snd.exists() and not list((snd.parent / "obrazky").glob("*.f32"))


def test_premiere_master():
    """No script can set the effect of a track or reach the master, so the program does it in the project Premiere has saved."""
    import gzip
    par = lambda i, name, v: f'<AudioComponentParam ObjectID="{i}" Version="9"><Name>{name}</Name><StartKeyframe>-9,{v},0,0</StartKeyframe><CurrentValue>{v}</CurrentValue></AudioComponentParam>'
    chain = lambda i, *xs: f'<AudioComponentChain ObjectID="{i}">' + "<Components>" + "".join(f'<Component Index="{k}" ObjectRef="{x}"/>' for k, x in enumerate(xs)) + "</Components></AudioComponentChain>"
    s = ('<AudioClipTrack ObjectUID="a"><Components ObjectRef="1"/></AudioClipTrack><AudioMixTrack ObjectID="5"><Components ObjectRef="2"/></AudioMixTrack>' + chain(1, 11, 12, 13) + chain(2, 21, 22) +
         '<AudioFilterComponent ObjectID="13"><Param Index="1" ObjectRef="31"/><Param Index="2" ObjectRef="32"/></AudioFilterComponent>' + par(31, "Maximum Amplitude", 0.999) + par(32, "Input Boost", 0.6667))
    raw, out = fake.DIR / "raw.prproj", fake.DIR / "out.prproj"
    raw.write_bytes(gzip.compress(s.encode()))
    premiere._master(raw, out, 8.0)
    got = gzip.decompress(out.read_bytes()).decode()
    assert chain(1, 11, 12) in got and chain(2, 21, 22, 13) in got
    assert par(32, "Input Boost", "0.720000000") in got and par(31, "Maximum Amplitude", "0.984855857") in got, got
    raw.write_bytes(gzip.compress(b"<Project/>"))                             # no limiter in it: as it was
    premiere._master(raw, out, 8.0)
    assert gzip.decompress(out.read_bytes()) == b"<Project/>"


def test_premiere_moves_the_whole_picture():
    """A move between two scenes jumps at the cut and has mirrored copies around; a shake comes just so much closer that no edge is seen."""
    rows = lambda *ys: [(0.0, y, 1.0, 1.0, 0.0, 1.0, 0.0, 0.0) for y in ys for _ in range(4)][:-3]
    tl = T.empty()
    for a, b in ((0, 2), (10, 12), (20, 22)):
        T.clip(tl, "t00", a, b, "s")
    T.place(tl)
    tl["moves"] = {"Slide 1/2": rows(0, -0.2, -1), "Slide 2/2": rows(1, 0.2, 0), "Nudge": rows(0, 0.05, 0)}
    tl["clips"][1]["motion"].update(trans="whip", move="Slide")
    tl["clips"][2]["motion"]["shake"] = [{"t": 0.5, "a": 9, "move": "Nudge", "why": ""}]
    (tile,), (slide, shake) = premiere._layers(tl)
    assert (tile["start"], tile["end"]) == (slide["start"], slide["end"]) == (58, 62) and [n[-1] for _, n, _ in tile["fx"]] == ["Transform"] + ["Mirror"] * 4
    ys = [(t, v[1]) for t, v in slide["fx"][0][2][1]["k"]]
    cut = [b - a for (_, a), (_, b) in zip(ys, ys[1:])]
    assert max(cut) > 1.9 and abs(ys[cut.index(max(cut)) + 1][0] - 2 / 30) < 0.001 and ys[0][1] == ys[-1][1] == 0.5, ys
    assert shake["start"] == 135 and max(v for _, v in shake["fx"][0][2][3]["k"]) == 110.0
    assert premiere._few([0, 1, 2, 3, 3, 3], 0.01) == [(0, 0), (3, 3), (5, 3)]


def test_premiere_builds_it():
    """The program waits for Premiere, tells what it says and never writes over a project the user may have worked on."""
    import gzip
    said, warned = [], []

    def opened(lines):
        def start(cmd):
            code = Path(cmd[-1]).read_text("utf-8")
            assert cmd[1:3] == ["/C", "es.processFile"] and " " not in cmd[-1]
            p = json.loads(code[len("var P = "):code.index(";\n")])
            Path(p["raw"]).write_bytes(gzip.compress(b"<Project/>"))
            Path(p["log"]).write_text(lines, "utf-8")
            return mock.Mock(poll=lambda: None)
        return mock.patch.object(premiere.subprocess, "Popen", start)
    folder = fake.DIR / "premiere stavba"
    folder.mkdir(exist_ok=True)
    (folder / "Díl.prproj").write_text("moje práce", "utf-8")
    with mock.patch.object(premiere, "program", lambda: Path("Premiere.exe")):
        with opened("ULOZENO\nKROK 0.5 Efekty 5 z 10\nPOZOR text: nešlo to\nHOTOVO 1\n"):
            out = premiere.build({"fx": [], "loud": 3.0}, "Díl", folder, lambda f, what="": said.append((f, what)), warned.append)
        assert out.name == "Díl (2).prproj" and out.exists() and not (folder / "premiere.prproj").exists() and said[0] == (0.5, "Efekty 5 z 10") and len(warned) == 1 and "nešlo to" in warned[0]
        with opened("CHYBA střih nejde načíst\n"):
            try:
                premiere.build({"fx": []}, "Díl", folder, lambda *a: None, warned.append)
                raise AssertionError("chyba z Premiere se ztratila")
            except RuntimeError as e:
                assert "nejde načíst" in str(e)


def test_premiere_project_belongs_to_its_cut():
    """The page kept saying the project was ready also after the cut had changed."""
    takes, us, ss, _, _ = fake.material()
    p = Project.create("Premiere", takes=takes, units=us, scenes=ss)
    p.set(options={**p.state["options"], **fake.options(assets_dir=str(fake.media()[1]))})
    p.set(premiere="starý")
    with mock.patch.object(pipeline.llm, "installed", lambda: False):
        pipeline.cut(p, jobs.Job(p, "cut"))
    assert p.state["premiere"] is None
    p.set(edits=3)
    with mock.patch.object(premiere, "program", lambda: None):
        pipeline.make_premiere(p, jobs.Job(p, "premiere"))
    assert p.state["premiere"].endswith(".xml") and Path(p.state["premiere"]).is_file() and p.state["premiere_edits"] == 3
    with mock.patch.object(premiere, "program", lambda: Path("Premiere.exe")), mock.patch.object(premiere, "running", lambda: True):
        assert refused(pipeline.make_premiere, p, jobs.Job(p, "premiere")), "rozdělanou práci v Premiere nezavře"


def test_quotes():
    """Texts for thumbnails are the player's own words: whole phrases, heard well, nothing rude, nothing twice."""
    from neon5.out import shorts
    u = lambda text, p=0.9: {"text": text, "words": [{"w": w, "p": p} for w in text.split()]}
    us = [u("Dobrý deň, máte dreň?"), u("Dobrý deň, ty si kokot, kámo."), u("My sme v riti."), u("Toto je sranda!"), u("No, holý peak!"), u("Zle počuté slová.", 0.3), u("Toto je ale príliš dlhá veta bez čiarky."), u("Dajte to, dobre, ale fetch, fetch."),
          u("A tak kde je kľúč?"), u("Který po mě střílil, který to je?")]
    assert shorts.FOREIGN.search("Získali sme to, je готов") and not shorts.FOREIGN.search("Ľahký WRENCH na 7 Days, čiže 100 %!")
    assert shorts.quotes(us, 4) == ["Dobrý deň", "máte dreň?", "Toto je sranda!", "holý peak!", "Dajte to", "kde je kľúč?", "po mě střílil", "který to je?"], shorts.quotes(us, 4)


def test_every_library_gets_installed():
    """A library the code imports and the start does not look for would be missing on another computer without a word."""
    import ast
    import sys
    from neon5 import __main__
    from neon5.paths import PKG
    used = set()
    for n in (n for f in PKG.rglob("*.py") for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))):
        used |= {a.name.split(".")[0] for a in n.names} if isinstance(n, ast.Import) else {n.module.split(".")[0]} if isinstance(n, ast.ImportFrom) and not n.level else set()
    assert used - set(sys.stdlib_module_names) <= {*__main__.NEEDED, "neon5", "av", "onnxruntime"}, "av a onnxruntime přijdou s faster_whisper"


def test_genre():
    from neon5 import settings
    from neon5.brain import genre
    get = lambda name, game="", said="", ai=False: genre.find([name], {"t": {"game": game}} if game else {}, [{"text": said}], ai)
    assert get("7DTD_5.mp4")["id"] == "survival" and get("a.mp4", "Cyberpunk 2077")["id"] == "pribeh" and get("Zaklínač 3")["id"] == "pribeh"
    assert get("x", said="ten Fortnite, Fortnite je Fortnite")["id"] == "akce" and not get("x", said="hrál jsem včera Fortnite")["sure"]
    assert get("mp4 video")["sure"] is False and not get("x", said="we need a raft, the raft, my raft")["sure"]
    base = settings.style(fake.options(style="dynamic"))
    to = lambda g, sure=True, b="akce": genre.apply(base, {"id": g, "sure": sure}, b)
    story, action = to("pribeh"), to("akce")
    assert {k: action[k] for k in base} == {**base, "gap": action["gap"]} if "gap" in base else all(action[k] == v for k, v in base.items())
    assert story["lively"] < action["lively"] and story["pause"] > action["pause"] and story["sfx_per_min"] < action["sfx_per_min"] and story["gap"] >= 10
    assert to("survival", b="survival")["sfx_per_min"] == base["sfx_per_min"], "naměřený kanál se nesmí snížit dvakrát"
    unsure = to("akce", False)
    assert unsure["lively"] < action["lively"] and unsure["punch_per_min"] < action["punch_per_min"], "neznámá hra = opatrněji"
    assert story["still"] == 0 == to("horor")["still"] and action["still"] == base["still"] < unsure["still"], "v příběhu a hororu je ticho napětí, ne díra"


def test_which_game_it_is():
    """"The program should find out which game it is, the mood of the whole video follows from it." What is written is trusted; the AI's eye called
    7 Days to Die Valheim, Rust and Escape from Tarkov, but always survival."""
    from neon5.brain import genre
    days, royale = [["DAY:5 TIME: 16:59", "Trader Rekt"], ["+308 XP", "DAY33TINE:1541"], ["Workbench"]], [["BATTLE", "ROYALE", "CONNECTING.."], ["SIDEWATCH"]]
    assert genre.on_screen(days) == ("7 Days to Die", 2) and genre.on_screen(royale) == ("Fortnite", 1) and genre.on_screen([["OBJECTIVES:GARAGES", "$23"]]) is None
    assert genre.on_screen([["Fortnite", "Minecraft", "Valorant", "Rust Console"], ["Minecraft"]]) == ("Minecraft", 1), "knihovna her není hra, která se hraje"
    assert genre.on_screen([["V2.1(b9)", "Borovy les", "DEN:140", "CAS:18:11"], ["Plenění"]]) == ("7 Days to Die", 1), "hra v češtině"
    assert genre.on_screen([["Ball Pit 3", "1872balls togo", "to submit"], ["Playrooms Inc.", "Human Resources"], ["Playroom", "47,8%"]]) == ("Playrooms", 2)
    assert genre.tells([["LVL 5", "TRADER", "TRADER"], ["Trader", "Workbench"]]) == "TRADER | Workbench"
    seen = lambda title=None, **kinds: [{"title": title, "kinds": kinds}]
    find = lambda looks=(), named=("2026-12-06",), game="", said="": genre.find(named, {"t": {"game": game}} if game else {}, [{"text": said}], False, looks)
    got = find(seen(("7 Days to Die", 9), horor=0.9))
    assert (got["id"], got["game"], got["sure"]) == ("survival", "7 Days to Die", True), got
    assert find(seen(("GTA", 1)), named=("7DTD_5.mp4",))["game"] == "7 Days to Die", "název souboru je nejjistější"
    assert find(named=("7DTD krvavá noc",), game="Rust")["game"] == "7 Days to Die" and find(seen(("7 Days to Die", 7)), game="Rust")["game"] == "7 Days to Die", "AI název nepřebije"
    assert find(named=("tlou2.mp4",), game="The Last of Us Part II")["game"] == "The Last of Us Part II", "celé jméno téže hry je lepší"
    folder = genre.names({"name": "2026.12.06", "takes": [{"name": "2026.12.06.mp4", "path": "D:/Videos/Fortnite/2026.12.06.mp4"}]})
    assert find(named=folder)["id"] == "akce" and find(named=folder)["game"] == "Fortnite"
    assert find(seen(horor=0.9, akce=0.1))["id"] == "horor" and find(seen(horor=0.9))["sure"] and not find(seen(horor=0.5, akce=0.4))["sure"]
    assert find(seen(logicka=0.9))["id"] == "simulator" and not find(seen(nic=0.8, akce=0.2))["sure"] and "nevidím hru" in find(seen(nic=0.8))["why"]
    assert find(seen(survival=0.9), game="Sevn D´s Doj")["game"] == "" and find(seen(survival=0.9), game="Potato Please", said="tahle potato please je divná")["game"] == "Potato Please"
    assert not find()["sure"] and find()["id"] == "akce"


def test_the_game_says_what_happened():
    """What Fortnite wrote in the owner's recording, as the reader read it. A quest, a gun's name and what others did are no events."""
    from neon5.brain import picture
    for what, texts in {"kill": ("KNOCKED!", "ENEMVTEAM WIPED!", "ENENY TEAM WIPED!", "DOUBLEELIM!", "ENEMY DOWNED", "ENEMY ELIMINATED", "ELIMINATONX2 KNOCKED", "ELIMINATION!"),
                        "death": ("VOU PLACED", "VOUPLACED#33", "YOU PLACED #14 ELIMINATED BV", "ELIMINATED BY", "YOU DIED", "You died!", "Zemrel jsi!", "ZEMRELA JSI", "Zomrel si", "Jsi mrtvy"),
                        "win": ("VICTORY ROYALE", "YOU PLACED #1", "VITEZSTVI", "ViTEzSTVIi", "VYHRALI JSTE!"),
                        None: ("KNOCK TALLY SHOTGUN", "Knocksincreasemagazin se.", "ELIMINATION ASSISTED", "ELIMINATIONS", "BATTLE ROYALE", "SPECTATING:BEECRABONAT",
                               "READY", "KNOCKED BY PEPA", "Eliminateopponentswithahiredspecialist", "+980P",
                               "10  Boom Headshot", "Your #1 sourceof allbackpack needs!", "Intellectmprovesheadshotdamagewith", "You died here before", "Zemrel jsem tu vcera a nic", "Vyhrali jste 20 dukes")}.items():      # the menus of 7 Days to Die
        for t in texts:
            assert picture.message([t]) == what, (t, picture.message([t]), what)
    looks, take = [], {"path": "x", "duration": 400.0, "layout": {"game_name": "fortnite"}}
    said = {100.0: "kill", 108.0: "kill", 112.0: "kill", 200.0: "death", 204.0: "death", 212.0: "death", 300.0: "kill", 396.0: "death"}

    def read(says):
        looks.clear()
        with mock.patch.object(picture, "_keys", lambda take: lambda t: (t // 4 * 4, t // 4 * 4)), mock.patch.object(picture, "_announced", lambda im, places, eye: looks.append(im) or says.get(im)):
            return picture.moments(take)
    assert read(said) == [[100.0, 112.0, "kill"], [200.0, 200.0, "death"], [300.0, 300.0, "kill"], [396.0, 396.0, "death"]] and len(looks) == 100
    assert read({}) == [] and len(looks) == 34, "kde hra nic nepíše, stačí třetina pohledů"
    page, read_lines = np.zeros((picture.SEE_H, picture.SEE_W, 3), np.uint8), []

    def eye(im, use_det, use_cls, use_rec):                                                    # a page with this many lines where messages stand
        if use_det:
            return [[(10, y * 26), (200, y * 26), (200, y * 26 + 20), (10, y * 26 + 20)] for y in range(lines)], None
        read_lines.append(1)
        return [("KNOCKED!", 0.99)], None
    for lines, what in ((1, "kill"), (8, "kill"), (picture.MOST + 1, None)):
        read_lines.clear()
        assert picture._announced(page, picture.PLACES, eye) == what and len(read_lines) == (lines if what else 0), "otevřené menu není hláška a nečte se"


def test_a_kill_nobody_talks_over_stays():
    """The funniest moment of the owner's video: two enemies fell out of a tree, he killed them and said nothing for seven seconds. The program
    threw it out as dull and kept him talking about it."""
    from neon5 import settings
    from neon5.brain import choose, genre, scenes
    said = [(2, "Tak jdeme se podívat na ten barák."), (30, "Tady nic není, tady taky nic není."), (80, "Třeba tady ten barák, ten je hezký."),
            (88, "To jsem trošku cítil, ale nevadí."), (93.4, "Tady je brokovnice, tak už můžu víc zabíjet."), (103.6, "Magore."),
            (111.3, "Kámo oni prostě tady spadli dva na zem z toho stromu."), (116.4, "Oni dostali brutální pád a já je tam dorazil."), (150, "Teď půjdeme zase někam dál.")]
    words = [{"w": w, "s": round(t + k * 0.35, 2), "e": round(t + k * 0.35 + 0.3, 2), "p": 0.9} for t, line in said for k, w in enumerate(line.split())]
    snd = {"hits": [[98, 2], [99, 2], [101, 2], [106, 2], [108, 2]], "action": [], "excite": [0.0] * 2000}

    def cut(moments):
        us, ss = scenes.build("t", [dict(w) for w in words], snd, moments)
        with mock.patch.object(scenes.rank, "at", lambda curve, a, b, w: 0.75 if 104 < b and a < 120 else 0.2):       # loud only when he talks about it
            ss = scenes.enliven(ss, "t", [0], 200)
        o = fake.options(target_minutes=0.4, cold_open=False)
        choose.choose(ss, us, {}, o, genre.apply(settings.style(o), {"id": "akce", "sure": True}))
        return us, ss
    us, ss = cut([[100.0, 100.0, "kill"]])
    kill, talk = next(s for s in ss if s.get("event")), next(s for s in ss if "spadli" in s["text"])
    assert not kill["units"] and kill["s"] < 97.2 and 102 < kill["e"] < 103.6 and kill["live"] >= 0.85 and talk["needs"] == kill["id"]
    assert kill["selected"] and talk["selected"] and talk["text"].startswith("Magore."), "zabití i řeč o něm"
    on = [u["text"] for u in us if u["selected"]]
    assert any("zabíjet" in t for t in on) and not any("nic není" in t for t in on), ("věta těsně před tím patří k tomu", on)
    assert not any(s["selected"] and s["s"] < 100 < s["e"] for s in cut([])[1]), "bez hlášky by to zase vypadlo"
    us, ss = scenes.build("t", [dict(w) for w in words], snd, [[118.0, 118.0, "kill"]])                              # he talks through it: no scene of its own
    assert [s["event"] for s in ss if s.get("event")] == ["kill"] and all(s["units"] for s in ss)


def test_a_cry_without_a_word_is_a_scene():
    """At the best moment of one recording he screamed four times in twelve seconds, the transcript had none of it and the choice threw it away."""
    from neon5.brain import scenes, sound
    words = [{"w": f"slovo{i}", "s": i * 0.5, "e": i * 0.5 + 0.4, "p": 0.9} for i in [*range(20), *range(116, 140)]]
    got = scenes.cries([(4.0, 5.0), (30.0, 31.0), (33.0, 34.5), (41.0, 42.4)], words)
    assert got == [(30.0, 42.4, "cry")], "výkřik ve větě už scénu má, ty blízko sebe jsou jeden"
    snd = {"hits": [], "action": [], "excite": [0.0] * 900}
    us, ss = scenes.build("t", [dict(w) for w in words], snd, got)
    [cry] = [s for s in ss if s.get("event")]
    assert cry["s"] <= 24 and cry["e"] >= 44 and not cry["units"] and cry["title"] == "Výkřik"
    after = next(s for s in ss if s["units"] and s["s"] >= 50)
    assert after["needs"] == cry["id"], "co řekne hned potom, bez toho nedává smysl"
    loud = np.zeros(900)
    loud[300:310] = 1.8
    assert sound.screams(loud, loud) == [(30.0, 31.0)] and sound.screams(np.zeros(9), np.zeros(9)) == []


def test_quiet_story_scene_survives():
    """A quiet scene with a good text loses to a loud empty one in an action game, but not in a story."""
    from neon5.brain import choose, genre
    quiet, loud = ({"id": i, "s": s, "e": s + 20, "take": "t", "units": [], "score": v, "live": l, "kind": "talk"} for i, s, v, l in (("a", 300, 0.55, 0.15), ("b", 900, 0.35, 0.9)))
    v = lambda s, g: choose.value(s, {}, 0.5, genre.GENRES[g]["lively"])
    assert v(loud, "akce") > v(quiet, "akce") and v(quiet, "pribeh") > v(loud, "pribeh")


def test_play_between_cutscenes_gets_shorter():
    """Of an hour of a story 70 % of the play stayed: 90 s around every turn of it, a guess from before the program knew the cutscenes."""
    from neon5.brain import choose, genre
    us = [{"id": f"u{k}", "s": k * 7.0, "e": k * 7 + 6.0, "take": "t", "text": f"věta číslo {k}", "words": [], "filler": False} for k in range(60)]
    ss = [{"id": f"s{k}", "s": u["s"], "e": u["e"], "take": "t", "units": [u["id"]], "score": 0.3, "kind": "talk"} for k, u in enumerate(us)]

    def kept(g):
        c = choose.Chooser(ss, us, {}, fake.options(), genre.apply(settings.style(fake.options()), {"id": g, "sure": True}))
        near = [c.sc[i] for i in c.around("s30")]
        return near[-1]["e"] - near[0]["s"]
    assert kept("akce") <= 30 < kept("pribeh") <= 45, (kept("akce"), kept("pribeh"))


def test_layout_is_not_carried_over():
    """7DTD: "the camera is not there" from the recording before was used silently and the whole video came out cut in half."""
    from neon5 import settings
    from neon5.brain import picture
    settings.save({"layout": "full", "genre": "horor", "target_minutes": 20, "cam_w": 0.31})
    got = settings.load()
    assert (got["layout"], got["genre"], got["target_minutes"], got["cam_w"]) == ("auto", "auto", settings.DEFAULTS["target_minutes"], 0.31)
    left, right = [0, 0, 0.5, 1], [0.5, 0, 1, 1]
    ask = lambda faces, ai: lambda how, box: (faces if how == "faces" else ai)[box is right]
    assert picture._which(left, right, ask((0.9, 0.1), (0.0, 1.0))) is left, "obličeje mají přednost před AI"
    assert picture._which(left, right, ask((0.1, 0.0), (0.0, 1.0))) is right, "bez jasných obličejů rozhodne AI"


def test_laughter_counts_only_where_it_was_measured():
    """Learned on wild games with friends. In 7 Days to Die it would have thrown out the bicycle, the task and the new trader."""
    from neon5.brain import genre
    loud = lambda name, said="", **o: genre.loud(genre.chosen(o, {"name": name, "takes": [], "units": [{"text": said}]}))
    assert loud("Fortnite s Danem") and loud("x", "ten Fortnite je Fortnite, prostě Fortnite") and loud("neznámá hra", genre="komedie")
    assert not loud("7DTD_5.mp4") and not loud("neznámá hra") and not loud("Fortnite", genre="pribeh")


def test_one_player_and_a_group_are_chosen_apart():
    """People cut one player alone another way than a group of friends. The owner: "split it, so that we have the options one player and more
    players". The switch works at once, without going through the recording again, and never turns itself on."""
    from neon5.brain import rank, scenes
    rnd = np.random.default_rng(3)
    env = np.repeat(rnd.normal(-35, 8, 1800), 50).astype(np.float32)                              # 15 minutes
    group, one = rank.live(env), rank.live(env, alone=True)
    assert len(group) == 900 // rank.W and len(one) == 900 // rank.FINE and one.min() == 0 and one.max() == 1 and np.corrcoef(group.repeat(rank.W), one.repeat(rank.FINE))[0, 1] > 0.5
    assert rank.at(one, 100, 104, rank.FINE) == round(float(one[25]), 3) and rank.live(env[:20000], alone=True) is None
    words = [{"w": w, "s": round(t + k * 0.4, 2), "e": round(t + k * 0.4 + 0.3, 2), "p": 0.9} for t in range(5, 880, 25) for k, w in enumerate("tohle je další věta o hře".split())]
    us, ss = scenes.build("t", words, {"hits": [], "action": [], "excite": [0.0] * 9000})
    first, second = np.r_[np.ones(112), np.zeros(113)], np.r_[np.zeros(45), np.ones(45)]              # one player: the first half is the good one; a group: the second
    p = Project.create("sám", takes=[{"id": "t", "name": "x", "path": "x", "duration": 900.0, "layout": {"type": "full"}, "players": ["Dan"]}], units=us, scenes=ss)
    with mock.patch.object(ff, "envelope", lambda path: env), mock.patch.object(pipeline.sound, "analyze", lambda path, m: {"hits": [], "action": [], "excite": []}), \
            mock.patch.object(pipeline.speech, "voice", lambda path, now=True: None), mock.patch.object(rank, "live", lambda e, heard=None, alone=False: first if alone else second):
        def chosen(**o):
            p.set(options={**p.state["options"], **fake.options(target_minutes=2, **o)})
            pipeline.select(p)
            mine = [s for s in p.state["scenes"] if s["selected"]]
            return p.state["takes"][0].get("cut_for", "more"), np.mean([s["s"] < 450 for s in mine]), {s["id"]: s["s"] for s in p.state["scenes"] if s["kind"] == "play"}
        assert chosen()[0] == "more" and settings.DEFAULTS["players"] == "more" and "players" in settings.OF_RECORDING, "samo se nic nezapne"
        kind, share, play = chosen(players="one")
        assert kind == "one" and share == 1 and play and max(play.values()) < 450, (kind, share, play)
        kept = next(s["id"] for s in p.state["scenes"] if s["units"])
        p.set(by_hand={next(iter(play)): True, kept: True})
        kind, share, play = chosen(players="more")
        assert kind == "more" and share < 0.5 and min(play.values()) > 440 and list(p.state["by_hand"]) == [kept], (kind, share, play, p.state["by_hand"])
        assert p.state["takes"][0]["players"] == ["Dan"]


def test_a_hole_in_the_recording_is_cut_out():
    """The player switched the scene in his recorder: two seconds of a black screen with a piece of his logo were in a finished video. A game that goes
    black beside a camera that does not is a part of the play."""
    from neon5.brain import picture
    from neon5.out import check
    v = fake.DIR / "diry.mp4"
    ff.run(["-f", "lavfi", "-i", "testsrc=s=320x360:r=30:d=30", "-f", "lavfi", "-i", "testsrc2=s=320x360:r=30:d=30", "-filter_complex",
            "[0][1]hstack,drawbox=c=0x0e0e0e:t=fill:enable='between(t,10.5,13.5)',drawbox=x=300:y=170:w=40:h=20:c=white:t=fill:enable='between(t,11,13)',"
            "drawbox=x=320:w=320:c=black:t=fill:enable='between(t,20,24)'", "-c:v", "libx264", "-preset", "ultrafast", "-g", 120, "-y", v])
    lay = {"type": "split_v", "cam": [0, 0, 0.5, 1], "game": [0.5, 0, 1, 1]}
    (a, b), = got = picture.holes({"path": str(v), "duration": 30.0, "layout": lay})
    assert abs(a - 10.4) < 0.15 and abs(b - 13.7) < 0.15 and picture.holes({"path": str(v), "duration": 30.0, "layout": {"type": "full", "cam": None}}) == [], got
    said = {6.0: "jdeme se podívat do lesa", 11.0: "tady asi nebude vůbec nic", 16.0: "našel jsem konečně novou zbraň"}
    words = [{"w": w, "s": t + k * 0.4, "e": t + k * 0.4 + 0.3, "p": 0.9} for t, x in said.items() for k, w in enumerate(x.split())]
    us, ss = scenes.build("t", words, {"hits": [], "action": [], "excite": [0.0] * 300})
    us[1]["unseen"] = True
    choose.choose(ss, us, {}, fake.options(target_minutes=1, cold_open=False), settings.style(fake.options()))
    assert [u["selected"] for u in us] == [True, False, True] and "obraz" in us[1]["cut_why"]
    k = cutter.Cutter(T.empty(), [{"id": "t", "path": "", "duration": 30.0, "holes": got}], us, {"t": np.full(3000, -30.0, np.float32)}, {"t": {"hits": [], "action": []}}, settings.style(fake.options()), False)
    for x, y in ((8, 16), (10.2, 15), (11, 13), (16, 18)):
        T.clip(k.tl, "t", x, y, "s", first=True)
    k._over_holes()
    assert [(c["src_in"], c["src_out"], c["first"]) for c in k.tl["clips"]] == [(8, a, True), (b, 16, False), (b, 15, True), (16, 18, True)] and len({c["id"] for c in k.tl["clips"]}) == 4
    assert all(c["frames"] == round((c["src_out"] - c["src_in"]) * 30) for c in k.tl["clips"])
    whole = T.empty()                                                          # one shorter than the looks are apart gets into the video: the last check says so
    T.clip(whole, "t", 0, 30, "s")
    T.place(whole)
    with mock.patch.object(check.render, "black", return_value=[(11.5, 12.5)]):
        told = lambda layout: [x["what"] for x in check.check(v, whole, [{"id": "t", "path": str(v), "duration": 30.0, "layout": layout}], fake.DIR / "diry", True)["problems"]]
        assert any("zmizel obraz" in x for x in told(lay)) and not any("obraz" in x for x in told({"type": "full", "cam": None, "game": [0, 0, 1, 1]}))


def test_one_word_makes_no_fortnite():
    """Three minutes of 7 Days to Die were Fortnite because of "napustiť" (it holds "stit", a shield): no text on the screen was read then."""
    from neon5.brain import picture
    game = lambda n, *more, was="fortnite": picture.game_from_talk({"game_name": was}, [{"w": w} for w in ["kamo"] * n + list(more)])["game_name"]
    assert game(320, "napustiť", "napustiť", "napustiť") == game(320, "štít") == "other" and game(320, "štít", "zóna", "bourka", was="other") == "fortnite"
    assert game(100) == "fortnite" and game(100, was="other") == "other", "z pár slov se nepozná nic, platí obraz"


def test_two_pictures_side_by_side_meet_in_the_middle():
    """From a short dark recording the program took the edge of a cupboard for the border: a third of the camera stood beside the game in the whole video."""
    from neon5.brain import picture
    for w, found, faces, want in ((3840, ("split_v", 0.3), (0, 0), ("split_v", 0.5)), (3840, None, (0.7, 0.1), ("split_v", 0.5)), (3840, None, (0.1, 0.0), None), (1920, ("split_v", 0.3), (0, 0), ("split_v", 0.3)), (1920, None, (0.9, 0), None)):
        with mock.patch.object(picture, "_halves", lambda f: found), mock.patch.object(picture.ff, "probe", lambda p: {"video": {"w": w, "h": 1080}}), \
                mock.patch.object(picture, "_faces_in", lambda p, d, box: faces[box[0] > 0]):
            assert picture._border("x", 60, None) == want, (w, found, faces)


def test_picture_left_in_halves():
    import numpy as np
    from neon5.brain import picture
    rnd = np.random.default_rng(1)
    base = rnd.normal(0, 30, (32, 1, 1))
    game = np.repeat(np.repeat(120 + base, 180, 1), 320, 2) + rnd.normal(0, 4, (32, 180, 320))
    other = np.repeat(np.repeat(120 + rnd.normal(0, 30, (32, 1, 1)), 180, 1), 320, 2) + rnd.normal(0, 4, (32, 180, 320))
    half, corner = game.copy(), game.copy()
    half[:, :, :160] = other[:, :, :160]
    corner[:, :49, :86] = other[:, :49, :86]
    see = lambda f: picture._halves(f.astype(np.float32), whole=True)
    assert see(half) == ("split_v", 0.5) and see(corner) is None and see(game) is None


def _pair_of_files():
    """(one wide recording, the game with three sound tracks, the webcam started 1.2 s sooner and ended sooner): the same pictures in both"""
    d = fake.DIR / "dvojice"
    wide, game, cam = d / "siroky.mp4", d / "Gameplay" / "hra.mp4", d / "Webka" / "kamera.mp4"
    if not cam.exists():
        for f in (game, cam):
            f.parent.mkdir(parents=True, exist_ok=True)
        face, play, code = "testsrc=s=320x180:r=30", "testsrc2=s=320x180:r=30", ["-c:v", "libx264", "-preset", "ultrafast", "-crf", 10]
        tones = [x for f in (300, 700, 1500) for x in ("-f", "lavfi", "-i", f"sine=f={f}:r=48000")]
        ff.run(["-f", "lavfi", "-i", f"{face},trim=start=1.2,setpts=PTS-STARTPTS", "-f", "lavfi", "-i", play, *tones, "-filter_complex", "[0:v][1:v]hstack[v]", "-map", "[v]", "-map", "2:a", "-t", 20, *code, "-y", wide])
        ff.run(["-f", "lavfi", "-i", play, *tones, "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:a", "-t", 20, *code, "-y", game])
        ff.run(["-f", "lavfi", "-i", face, "-t", 18, *code, "-y", cam])
    one = {"id": "t00", "path": str(wide), "name": wide.name, "duration": 20.0, "layout": {"type": "split_v", "cam": [0, 0, 0.5, 1], "game": [0.5, 0, 1, 1], "game_name": "other"}}
    two = {"id": "t00", "path": str(game), "name": game.name, "duration": 20.0, "layout": {"type": "own", "cam": [0.0, 0.0, 1.0, 1.0], "game": [0.0, 0.0, 1.0, 1.0], "game_name": "other"},
           "cams": [{"path": str(cam), "shift": 1.2, "rate": 1.0, "duration": 18.0, "w": 320, "h": 180}]}
    return one, two


def _cut_of(take, shots):
    tl = T.empty()
    for a, b, what, motion in shots:
        c = T.clip(tl, "t00", a, b, "s", jump=True)
        c.update(shot=what, cam_box=take["layout"]["cam"], game_box=take["layout"]["game"], pip=director.window(fake.options()))
        c["motion"].update(motion)
    T.place(tl)
    return tl


def test_a_camera_in_a_file_of_its_own_looks_the_same():
    """Another editor records the webcam and the game apart: the program showed one after the other. A picture later would be a voice beside the lips."""
    from neon5.out import render
    shots, films = [(2, 4, "pip", {}), (4, 5, "cam", {"base": 1.3, "at": [0.4, 0.4]}), (5, 6, "pip", {"fright": [{"t": 0.3, "d": 0.4}]}), (12, 13, "game", {}), (16, 18, "pip", {})], []
    for name, take in zip(("jeden", "dva"), _pair_of_files()):
        tl, out, snd = _cut_of(take, shots), fake.DIR / f"kamera_{name}.mp4", fake.DIR / f"kamera_{name}.f32"
        mix.mix(tl, [take], snd, lambda *a: None)
        render.render(tl, [take], fake.options(bitrate="auto"), {}, fake.DIR / f"kamera_{name}", snd, out, lambda *a: None, lambda *a: None, True)
        films.append(np.frombuffer(ff.run(["-i", out, "-vf", "scale=160:90,format=gray", "-f", "rawvideo", "-"]).stdout, np.uint8).reshape(-1, 90, 160).astype(int))
    a, b = films
    off = lambda x, y: np.abs(x - y).mean((1, 2))
    assert len(a) == len(b) == 210 and off(a[:150], b[:150]).max() < 3, off(a[:150], b[:150]).max()
    assert off(a[1:60], b[:59]).mean() > 2 * off(a[:60], b[:60]).mean(), "posun o jediný snímek by byl vidět"
    assert off(a[150:], b[150:]).min() > 3, "webka skončila dřív než tenhle záběr: jen hra, ne zmrzlá kamera"


def test_shorts_and_premiere_know_both_files():
    from xml.etree import ElementTree

    from neon5.cut.cutter import Words
    from neon5.out import shorts
    pair, seen = _pair_of_files(), []
    us = [{"id": "u0", "take": "t00", "s": 3.0, "e": 5.0, "text": "tohle je věta", "words": [{"w": w, "s": 3 + k * 0.5, "e": 3.4 + k * 0.5, "p": 0.9} for k, w in enumerate("tohle je věta".split())]}]
    for name, take in zip(("jeden", "dva"), pair):
        out = fake.DIR / f"short_{name}.mp4"
        shorts.make_one({"units": ["u0"], "take": "t00", "a": 3, "b": 5, "title": "x"}, take, {"u0": us[0]}, Words(us, {"t00": None}), out, fake.options(bitrate="auto"), fake.DIR / f"short_{name}")
        seen.append(np.frombuffer(ff.run(["-i", out, "-vf", "scale=90:160,format=gray", "-f", "rawvideo", "-"]).stdout, np.uint8).reshape(-1, 160, 90).astype(int))
    assert len(seen[0]) == len(seen[1]) and np.abs(seen[0] - seen[1]).mean((1, 2)).max() < 2
    take = pair[1]
    tl = _cut_of(take, [(2, 4, "pip", {}), (4, 5, "cam", {}), (5, 6, "game", {})])
    with mock.patch.object(ff, "known", lambda f, name, *a, real=ff.known: [0] if name == "voices1.json" else real(f, name, *a)):
        f, more = premiere.project(tl, [take], {}, "dvojice", fake.DIR / "premiere dvojice", native=True)
    x = ElementTree.fromstring(f.read_text("utf-8").split("\n", 2)[2])
    video, audio = ([t.findall("clipitem") for t in x.findall(f".//sequence/media/{m}/track")] for m in ("video", "audio"))
    names = {f.get("id"): f.findtext("name") for f in x.iter("file") if f.findtext("name")}
    what = lambda c: (names[c.find("file").get("id")], int(c.findtext("in")))
    assert [what(c) for c in video[0]] == [("hra.mp4", 60), ("kamera.mp4", 156), ("hra.mp4", 150)] and [what(c) for c in video[1]] == [("kamera.mp4", 96)], "webka začala o 1,2 s dřív"
    assert [[(what(c)[0], c.findtext("sourcetrack/trackindex")) for c in t] for t in audio if t] == [[("hra.mp4", str(k))] * 3 for k in (1, 2, 3)], "každá zvuková stopa má v Premiere svoji"
    assert more["sounds"] == ["Hlas", "Zvuk hry", "Zvuk hry 2"], more["sounds"]
    assert len(next(f for f in x.iter("file") if f.findtext("name") == "hra.mp4").findall("media/audio")) == 3


def test_every_sound_track_is_heard_once():
    """An editor's video had only his voice: OBS had the game on another track and the program took the first one."""
    from neon5.brain import speech
    _, take = _pair_of_files()
    f, rms = take["path"], lambda x: float(np.sqrt((x * x).mean()))
    alone = [ff.audio(f, 48000, 3, 2, 2, only=[k]) for k in range(3)]
    n = min(map(len, alone))
    assert ff.tracks(f) == [0, 1, 2] and rms(ff.audio(f, 48000, 3, 2, 2)[:n] - sum(x[:n] for x in alone)) < 1e-4
    assert abs(rms(ff.Track(f, 48000).read(3, 2)) / rms(sum(x[:n] for x in alone)) - 1) < 0.02
    rnd = np.random.default_rng(3)
    mic, game, friend = (rnd.normal(0, 0.1, 200000) * np.repeat(rnd.random(100) > quiet, 2000) for quiet in (0.4, 0.0, 0.8))
    for what, want in (((mic, game), [set(), set()]), ((mic + game, mic, game), [{1, 2}, set(), set()]), ((mic, mic, game), [{1}, {0}, set()]),
                       ((mic + game, mic), [{1}, set()]), ((mic, game, friend, mic + game + friend), [set(), set(), set(), {0, 1, 2}]), ((mic, 0 * mic), [set(), set()])):
        assert ff.inside(np.array(what)) == want, (ff.inside(np.array(what)), want)
    talk = {"mic": 100.0, "game": 4.0, "friend": 40.0, "all": 125.0}
    for names, want in ((("mic", "game", "friend"), [0, 2]), (("all", "mic", "game"), [0]), (("game", "mic"), [1])):
        rows = {"mic": mic, "game": game, "friend": friend, "all": mic + game + friend}
        x = np.array([rows[k] for k in names])
        said = lambda y: next((talk[k] for k in names if np.array_equal(y, rows[k])), 135.0 if "friend" in names else 100.0)
        with mock.patch.object(speech.ff, "probe", lambda p: {"audio_streams": len(names)}), mock.patch.object(speech.ff, "known", lambda *a: None), mock.patch.object(speech.ff, "cached", lambda *a: Path("x")), \
                mock.patch.object(speech.ff, "taste", lambda *a: x), mock.patch.object(speech, "_talk_seconds", said), mock.patch.object(speech, "write_json", lambda *a: None):
            assert speech.voice_tracks("x") == want, (names, speech.voice_tracks("x"))


def test_a_webcam_finds_its_game():
    """Nobody is asked anything: a face and a still picture make a webcam, the same voices tell which game it belongs to and by how much it started sooner."""
    from neon5.brain import pairs
    rnd = np.random.default_rng(5)
    voice, other = (np.maximum(0, rnd.normal(0, 1, 60000)) ** 3 for _ in range(2))
    late, soon = pairs.shift(voice, np.r_[rnd.random(1234), voice[:40000]] + 2 * rnd.random(41234)), pairs.shift(voice, voice[777:50000])
    assert abs(late[0] - 12.34) < 0.011 and abs(soon[0] + 7.77) < 0.011 and late[1] > pairs.SURE and late[1] > pairs.ALONE * late[2], (late, soon)
    s, z, near = pairs.shift(voice, other)
    assert z < pairs.SURE or z < pairs.ALONE * near, "cizí zvuk"                 # an introduction recorded with the webcam alone, before the game
    video = lambda name, minutes: {"id": name, "path": name, "name": Path(name).name, "duration": minutes * 60.0}
    looks = {"a/cam1.mp4": (0.9, 4.0), "b/hra1.mp4": (0.0, 40.0), "b/hra2.mp4": (0.1, 35.0), "a/jine.mp4": (0.8, 6.0)}
    beats = {"a/cam1.mp4": voice[500:50000], "b/hra1.mp4": other, "b/hra2.mp4": voice, "a/jine.mp4": rnd.random(60000)}
    probe = lambda p: {"duration": 600.0, "audio_streams": 1, "video": {"w": 1280, "h": 720}}
    said = []
    with mock.patch.object(pairs, "look", lambda p: looks[p]), mock.patch.object(pairs, "beat", lambda p, *a: beats[p]), mock.patch.object(pairs, "exact", lambda g, c, s: (s, 1.0)), \
            mock.patch.object(pairs.ff, "probe", probe), mock.patch.object(pairs, "_by_time", lambda g, c: (0.0, 1.0)), mock.patch.object(pairs, "_talk", lambda f: 90.0):
        got = pairs.join([video(x, 10) for x in looks], log=lambda m, *a: said.append(m))
        assert [(t["id"], t["path"], [(c["path"], round(c["shift"], 1)) for c in t.get("cams", [])]) for t in got] == \
            [("t00", "b/hra1.mp4", []), ("t01", "b/hra2.mp4", [("a/cam1.mp4", -5.0)]), ("t02", "a/jine.mp4", [])], (got, said)
        assert [t["path"] for t in pairs.join([video(x, 10) for x in looks], "full")] == ["b/hra1.mp4", "b/hra2.mp4"], "bez kamery"
        parts = [video(x, 10) for x in ("b/hra1.mp4", "b/hra2.mp4")]
        assert pairs.join(parts) == parts and pairs.join([video("a/cam1.mp4", 10), *parts], "half")[0]["path"] == "a/cam1.mp4", "díly jednoho záznamu zůstanou, jak jsou"


def test_the_voice_may_be_only_in_the_webcam():
    """The game recorded without the microphone: his voice comes from the webcam, at the moment he said it."""
    from neon5.brain import pairs
    d = fake.DIR / "hlas"
    d.mkdir(exist_ok=True)
    ff.run(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=300:r=48000", "-t", 12, "-c:v", "libx264", "-preset", "ultrafast", "-y", d / "hra.mp4"])
    ff.run(["-f", "lavfi", "-i", "testsrc=s=320x180:r=30", "-f", "lavfi", "-i", "sine=f=1000:r=48000", "-af", "volume=0:enable='not(between(t,6,7))'", "-t", 11, "-c:v", "libx264", "-preset", "ultrafast", "-y", d / "webka.mp4"])
    for k, (s, want) in enumerate(((1.5, 4.5), (-2.0, 8.0))):               # the webcam was started sooner, later
        f = pairs.with_voice(str(d / "hra.mp4"), str(d / "webka.mp4"), s, 1.0, d / str(k))
        assert ff.probe(f)["audio_streams"] == 2 and abs(ff.probe(f)["duration"] - 12) < 0.1 and ff.pictures(f) == 360, ff.probe(f)
        loud = np.flatnonzero(np.abs(ff.audio(f, 8000, only=[1])) > 0.05) / 8000
        assert abs(loud[0] - want) < 0.03 and abs(loud[-1] - want - 1) < 0.03, (s, loud[0], loud[-1])
    talk = {"hra.mp4": 2.0, "webka.mp4": 90.0}
    videos, said = [{"id": n, "path": str(d / n), "name": n, "duration": 12.0} for n in talk], []
    with mock.patch.object(pairs, "webcam", lambda f: "webka" in f), mock.patch.object(pairs, "beat", lambda *a: np.zeros(0)), mock.patch.object(pairs, "_talk", lambda f: talk.get(Path(f).name, 90.0)):
        (got,) = pairs.join(videos, log=lambda m, *a: said.append(m), folder=d / "spolu")
        assert got["path"].endswith("hra s hlasem.mp4") and got["name"] == "hra.mp4" and any("beru ho z webky" in m for m in said), (got, said)
        talk["hra.mp4"] = 80.0
        assert pairs.join(videos, folder=d / "spolu")[0]["path"] == str(d / "hra.mp4"), "hlas ve hře je"


def test_folders_with_a_webcam_and_a_game():
    """An editor chose a folder with only "Webka" and "Gameplay" in it and read that there is no video."""
    top, said = Path(_pair_of_files()[1]["path"]).parent.parent, []
    (top / "siroky.mp4").replace(fake.DIR / "siroky_stranou.mp4")
    game, cam, now = top / "Gameplay" / "hra.mp4", top / "Webka" / "kamera.mp4", time.time()
    os.utime(game, (now, now))
    os.utime(cam, (now - 3.2, now - 3.2))                                       # 18 s long and finished 3.2 s before the 20 s of the game: started 1.2 s sooner
    empty = fake.DIR / "jen hudba"
    empty.mkdir(exist_ok=True)
    (empty / "pisen.mp3").write_bytes(b"")
    p = lambda f: mock.Mock(dir=fake.DIR / "slozky", state={"footage": str(f)}, step=lambda n, i, make: make(), log=lambda m, *a: said.append(m))
    why = lambda f, choice: next((str(e) for e in [_error(pipeline.recordings, p(f), mock.Mock(), choice)] if e), None)
    try:
        with mock.patch.object(pipeline.pairs, "webcam", lambda f: "Webka" in f):
            got = pipeline.recordings(p(top), mock.Mock(), "auto")                # the webcam has no sound, but both were made at one time
            assert [t["name"] for t in got] == ["hra.mp4"] and [Path(c["path"]).name for c in got[0]["cams"]] == ["kamera.mp4"] and any("nemá se hrou společný zvuk" in m for m in said), (got, said)
            assert got[0]["cams"][0]["shift"] == 1.2
            os.utime(cam, (now, now))
            assert "cams" not in pipeline.recordings(p(top), mock.Mock(), "auto")[0] and "vyber u kamery „Zvlášť“" in said[-1] and pipeline.recordings(p(top), mock.Mock(), "own")[0]["cams"], "zkopírované soubory mají stejný čas, věří se jim, jen když to uživatel řekne"
            assert "cams" not in pipeline.recordings(p(top), mock.Mock(), "full")[0]
        with mock.patch.object(pipeline.pairs, "webcam", lambda f: False):
            assert "víc složkách: Gameplay, Webka" in why(top, "auto")
        assert "jen jedno" in why(top / "Gameplay", "own") and "Není tu žádné video" in why(empty, "auto")
    finally:
        (fake.DIR / "siroky_stranou.mp4").replace(top / "siroky.mp4")


def _error(fn, *a):
    try:
        fn(*a)
    except ValueError as e:
        return e


def _countdown(pc, power, took=None, takes=(60.0,), stages=("speech", "sound", "picture"), cached=()):
    """A whole job on a pretended PC. pc: {kind: how many times slower it really is than the i3-N305}, power: what its short test said.
    → [(share of the job that has passed, what the countdown shows, what really is left)], what the PC remembers afterwards"""
    now, mine = [1000.0], {"pc": "x", "power": power, "took": took or {}}
    with mock.patch.object(jobs.time, "time", lambda: now[0]), mock.patch.object(jobs, "known", lambda: mine), mock.patch.object(jobs, "write_json", lambda *a: None):
        clock, shown = jobs.Clock([(k, m) for m in takes for k in stages]), []
        for n, m in enumerate(takes):
            for k in stages:
                head, base, per, kind = jobs.COST[k]
                shown.append((now[0], clock.update(k, 0.0)))
                now[0] += 0.05 if k in cached else head * pc[kind]
                for i in range(1, 101 if k not in cached else 1):
                    now[0] += (base + per * m) * pc[kind] / 100
                    shown.append((now[0], clock.update(k, i / 100)))
        clock.learn()
    end = now[0]
    return [((t - 1000) / (end - 1000), s, end - t) for t, s in shown], mine["took"]


def _off(shown, since=0.0, until=0.9):
    """The biggest mistake of the countdown in that part of the job, as a share of the whole."""
    whole = shown[0][2]
    return max(abs(s - left) / whole for x, s, left in shown if since <= x <= until)


def test_countdown_fits_the_pc_from_the_start():
    """It counted with the speed of the PC the program was made on: on a faster one it showed hours too many until every stage had ended there once."""
    for slow in (0.2, 1.0, 3.0):
        pc = {"nets": slow, "video": slow, "ai": slow}
        good, learned = _countdown(pc, pc)
        assert _off(good) < 0.05, (slow, "zkouška výkonu sedí", _off(good))
        rough, _ = _countdown(pc, {k: v * 1.6 for k, v in pc.items()})
        assert _off(rough, 0.15) < 0.2, (slow, "zkouška výkonu přestřelila o 60 %, po chvíli práce se to srovná", _off(rough, 0.15))
        again, _ = _countdown(pc, {k: v * 1.6 for k, v in pc.items()}, learned)
        assert _off(again) < 0.05, (slow, "podruhé už ten počítač zná", _off(again))
        assert all(abs(v[-1] / slow - 1) < 0.05 for v in learned.values()) and set(learned) == {"speech", "sound", "picture"}, learned


def test_countdown_of_more_recordings_and_of_work_done_before():
    pc = {"nets": 1.0, "video": 1.0, "ai": 1.0}
    three, _ = _countdown(pc, pc, takes=(20.0, 45.0, 10.0), stages=("speech", "sound", "picture"))
    assert _off(three) < 0.05, "víc záznamů za sebou"
    ready, learned = _countdown(pc, pc, cached=("speech",))
    assert "speech" not in learned and abs(ready[1][1] - ready[1][2]) / ready[1][2] < 0.05, ("přepis z minula: odpočet ho hned přeskočí a nic se z něj neučí", ready[:2], learned)


def test_speeds_of_the_tests_stay_out_of_the_program():
    assert SHARED not in jobs.SPEED_FILE.parents, jobs.SPEED_FILE


def test_every_stage_has_its_cost():
    """A stage the countdown does not know would count as nothing."""
    said = set(re.findall(r'job\.progress\("(\w+)"', Path(pipeline.__file__).read_text(encoding="utf-8")))
    assert {"speech", "layout", "texts", "render_preview", "chapters"} <= said and said - {"fetch", "pairs"} <= set(jobs.COST), said - set(jobs.COST)


def test_a_finished_job_says_how_good_its_countdown_was():
    """The only way to learn how it does on somebody else's PC: he sends the line from the log."""
    def work(p, job):
        job.plan([("speech", 10.0)])
        job.progress("speech", 0.0)
        job.began -= 1200                                               # as if it had worked for twenty minutes
        job.guess = 900.0
    p = Project.create("Test odpočtu")
    with mock.patch.object(jobs, "known", lambda: {"power": {"nets": 1.0}, "took": {}}):
        jobs.run(p, "analyze", work).join(20)
    assert p.state["status"] == "idle" and p.state["progress"]["until"] - time.time() > 60, p.state.get("error") or p.state["progress"]
    assert p.state["log"][-1]["msg"] == "Trvalo to 20 min, odpočet na začátku ukazoval 15 min.", p.state["log"]
