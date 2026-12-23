"""Everything around the cut: the choice of scenes, the user's changes, learning, export, downloads, old projects, the server."""
import copy
import http.server
import json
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
from neon5.out import publish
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
    with mock.patch.object(ff, "envelope", lambda path: env), mock.patch.object(pipeline.sound, "analyze", lambda path, m: {"hits": [], "action": [], "excite": []}):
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
        for w, want in ((0.27, 0.432), (0.2, 0.32), (0.5, 0.5)):                  # a new size of the window moves the bigger ones too
            p.state["options"]["cam_w"] = w
            try:
                pipeline.make(p, jobs.Job(p, "preview"), True)
            except ZeroDivisionError:
                pass
            assert seen[cs[0]["id"]] == want and {v for i, v in seen.items() if i != cs[0]["id"]} == {w}, (w, seen)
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
    cutter.Cutter(tl, takes, us, {k: np.full(20000, -40.0, np.float32) for k in env}, {t: {"hits": [], "action": []}}, settings.style(fake.options(style="dynamic")), False).run(mine, None)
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
    before = p.state["timeline"]
    for bad in ({"op": "still", "id": "neni"}, {"op": "cut", "a": 0, "b": 9999}, {"op": "move", "id": "neni", "t": 1}, {"op": "move"}, {"op": "smaž vše"}, {"op": "add", "what": "sfx", "path": "neni.mp3"}):
        assert refused(edits.apply, p, bad), bad
    assert p.state["timeline"] is before, "odmítnutá úprava změnila střih"
    for _ in range(7):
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
    with mock.patch.object(pipeline, "show", shown.append):                        # the DaVinci project was made and nobody said where
        assert call(f"/api/p/{p.id}/show", {"what": "davinci"})[0] == 400 and call(f"/api/p/{p.id}/show", {})[0] == 200
        p.set(davinci=str(p.dir / "neon_cut.mp4"))
        assert call(f"/api/p/{p.id}/show", {"what": "davinci"})[0] == 200 and shown[-1] == p.dir / "neon_cut.mp4"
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


def test_davinci_project_belongs_to_its_cut():
    """The page kept saying the project was ready also after the cut had changed."""
    import shutil
    from xml.etree import ElementTree
    takes, us, ss, _, _ = fake.material()
    p = Project.create("DaVinci", takes=takes, units=us, scenes=ss)
    p.set(options={**p.state["options"], **fake.options(assets_dir=str(fake.media()[1]))})
    p.set(davinci="starý")
    with mock.patch.object(pipeline.llm, "installed", lambda: False):
        pipeline.cut(p, jobs.Job(p, "cut"))
    assert p.state["davinci"] is None
    p.set(edits=3)
    with mock.patch.object(pipeline.mix, "mix"), mock.patch.object(pipeline.render, "render", lambda tl, tk, o, lib, work, sound, out, *a, **k: shutil.copy(takes[0]["path"], out)):
        pipeline.make_davinci(p, jobs.Job(p, "davinci"))
    x = ElementTree.fromstring(Path(p.state["davinci"]).read_text("utf-8").split("\n", 2)[2])
    assert len(x.findall(".//spine/asset-clip")) == len(p.state["timeline"]["clips"]) and p.state["davinci_edits"] == 3


def test_quotes():
    """Texts for thumbnails are the player's own words: whole phrases, heard well, nothing rude, nothing twice."""
    from neon5.out import shorts
    u = lambda text, p=0.9: {"text": text, "words": [{"w": w, "p": p} for w in text.split()]}
    us = [u("Dobrý deň, máte dreň?"), u("Dobrý deň, ty si kokot, kámo."), u("My sme v riti."), u("Toto je sranda!"), u("No, holý peak!"), u("Zle počuté slová.", 0.3), u("Toto je ale príliš dlhá veta bez čiarky."), u("Dajte to, dobre, ale fetch, fetch."),
          u("A tak kde je kľúč?")]
    assert shorts.quotes(us, 4) == ["Dobrý deň", "máte dreň?", "Toto je sranda!", "holý peak!", "Dajte to", "kde je kľúč?"], shorts.quotes(us, 4)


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


def test_sparse_deaths():
    from neon5.brain import picture
    asked, truth = [], {7: 5, 8: 6, 21: 0, 22: 4, 99: 3}
    got = picture.sparse(100, lambda i: asked.append(i) or truth.get(i, -9))
    assert {i for i, x in got.items() if x > 1} == {7, 8, 22, 99} and len(asked) == len(set(asked)) < 60
    asked.clear()                                                    # only where somebody reacts, but always the end
    got = picture.sparse(100, lambda i: asked.append(i) or truth.get(i, -9), worth=lambda i: 6 <= i <= 9)
    assert {i for i, x in got.items() if x > 1} == {7, 8, 99} and len(asked) < 15, asked


def test_quiet_story_scene_survives():
    """A quiet scene with a good text loses to a loud empty one in an action game, but not in a story."""
    from neon5.brain import choose, genre
    quiet, loud = ({"id": i, "s": s, "e": s + 20, "take": "t", "units": [], "score": v, "live": l, "kind": "talk"} for i, s, v, l in (("a", 300, 0.55, 0.15), ("b", 900, 0.35, 0.9)))
    v = lambda s, g: choose.value(s, {}, 0.5, genre.GENRES[g]["lively"])
    assert v(loud, "akce") > v(quiet, "akce") and v(quiet, "pribeh") > v(loud, "pribeh")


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
