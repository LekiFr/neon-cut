"""Scenes and voice orders on made-up talk (every case comes from a real recording)."""
import json
import tempfile
from pathlib import Path

from neon5 import settings
from neon5.brain import scenes, voice


def U(i, s, e, t, st=None):
    return {"id": i, "take": "t", "s": s, "e": e, "text": t, "story": st}


def kinds(us):
    return [(o["kind"], o["units"]) for o in voice.orders(us)]


def test_spoken_orders():
    us = [U("a", 0, 3, "tak jdeme na to"), U("b", 10, 12, "blbě jsem to řekl"), U("c", 12.5, 14, "tohle vystřihni"),
          U("d", 20, 22, "teď mimo záznam, musím na záchod"), U("e", 60, 62, "tak a jsme zpátky"), U("f", 63, 65, "pokračujeme"),
          U("g", 70, 72, "tady dám time lapse"), U("h", 100, 102, "hotovo, dům stojí")]
    o = voice.orders(us)
    assert [(x["kind"], x["units"]) for x in o] == [("cut", ["b", "c"]), ("cut", ["d", "e"]), ("lapse", ["g"])]
    assert (o[2]["s"], o[2]["e"], o[2]["speed"]) == (72.3, 99.7, 6.85)


def test_not_an_order():
    for t in ("to je síla", "zrýchlime to", "to je vyhodnocení zápasu", "jak to mám vymazať?", "ale to nechcem vyhodiť proste"):
        assert kinds([U("x", 0, 2, t)]) == [], t
    for t in ("toto vystrihni prosím", "to musíme vyhodit", "Toto asi do videa dát nemůžu", "Teď nenahráváme"):
        assert kinds([U("x", 0, 2, t)])[0][0] == "cut", t


def test_intro_tries():
    us = [U("p", 0, 3, "beží to? okej"), U("q", 5, 9, "Zdravím vás u nového dílu, dneska… kurva, ještě jednou"),
          U("r", 30, 34, "Zdravím vás u nového dílu, dneska jdeme"), U("s", 35, 40, "na bossa"), U("u", 700, 702, "zdravím vás, pokračujeme")]
    assert kinds(us) == [("cut", ["p", "q"]), ("keep", ["r"])]
    one = [U("a", 0, 5, "už běží"), U("b", 18, 20, "tři, dva, jedna"), U("c", 23, 29, "Ahoj krásní hráči, dneska nová sezóna"),
           U("d", 40, 42, "Čau čau lidi čau"), U("e", 72, 75, "skin vypadá libově")]
    assert kinds(one)[0] == ("cut", ["a", "b"]) and len([k for k in kinds(one) if k[0] == "cut"]) == 1        # not up to a co-player's hello


def test_greeting_and_goodbye():
    """The 7DTD order: a hello to a trader in the game threw away the first five minutes, the video ended with a note to the editor."""
    us = [U("a", 1, 10, "okej, beží to", "s0"), U("b", 33, 40, "Takže zdravím vás, príci", "s1"), U("c", 41, 60, "dneska potrebujeme workbench", "s1"),
          U("d", 150, 152, "počkaj, to je blbě", "s2"), U("e", 325, 330, "Dobrý deň, príteli, vítajte, vítajte", "s3"),
          U("f", 8000, 8004, "ideme domov", "s4"), U("g", 8516, 8527, "Som rád, že ste pozreli toto videjko a dúfam, že sa vidíme pri ďalšom", "s5"),
          U("h", 8528, 8529, "čau", "s5"), U("i", 8531, 8540, "Dobre, pán editor, veľa šťastia", "s6")]
    assert kinds(us) == [("cut", ["a"]), ("keep", ["b", "c"]), ("keep", ["g", "h"]), ("cut", ["i"])]
    assert kinds(us[:-1])[-1] == ("keep", ["g", "h"])
    us[-2]["text"], us[-3]["text"] = "bye", "to je všetko"
    assert ("cut", ["i"]) not in kinds(us), "obyčejné bye ve hře nesmí zahodit konec"


def test_private_and_keep():
    us = [U("a", 0, 3, "dám si kofolu", "s1"), U("b", 10, 13, "jak jsem na to maturáko, kolik jsem vychlastal", "s2"),
          U("c", 30, 33, "dvě zelený, jednu modrou", "s2"), U("d", 50, 53, "byl jsem unavený", "s3"),
          U("e", 70, 73, "říkal jsem ať nechodíš na to after", "s4"), U("f", 80, 83, "přišel jsem v jednu", "s4"),
          U("h", 400, 403, "after update je to lepší", "s6"), U("i", 990, 993, "tak zatím čau", "s7")]
    assert kinds(us) == [("cut", ["b", "c", "d", "e", "f"]), ("keep", ["i"])]
    pr = [U("a", 0, 3, "můžeme rovnou udělat raid tohle skinu", "s1"), U("c", 60, 63, "samotnej skin má hezký varianty", "s3"),
          U("d", 70, 73, "efekty pěkný", "s3"), U("f", 500, 503, "nový skin", "s5"), U("g", 510, 513, "co nás dneska čeká, Stormbreaker", "s6")]
    assert kinds(pr) == [("keep", ["c", "d"]), ("keep", ["g"])]


def test_scenes():
    words, t = [], 0.0
    for line, gap in (("Kde je ten klíč?", 0.0), ("Jo, tady je.", 1.0), ("Ty vole, co to bylo!", 60.0), ("Hahaha.", 0.5)):
        t += gap
        for w in line.split():
            words.append({"w": w, "s": t, "e": t + 0.3, "p": 0.9})
            t += 0.35
    snd = {"hits": [], "action": [[30.0, 36.0, 6.0]], "excite": []}
    us, ss = scenes.build("t", words, snd)
    assert [s["kind"] for s in ss] == ["talk", "action", "talk"] and len(us) == 4
    assert len(ss[0]["units"]) == 2 and ss[2]["punch"] and ss[2]["score"] > ss[0]["score"]
    said = [("Tak to bola naozaj dlhá veta na začiatok.", 0.0), ("Ok.", 4.0), ("A toto je tiež dosť dlhá veta tu.", 60.0), ("Hej.", 20.0)]
    words, t = [], 0.0
    for line, gap in said:
        t += gap
        for w in line.split():
            words.append({"w": w, "s": t, "e": t + 0.3, "p": 0.9})
            t += 0.35
    _, ss = scenes.build("t", words, {"hits": [], "action": [], "excite": []})
    assert [len(s["units"]) for s in ss] == [2, 1, 1], "slovo samo o sobě není scéna: patří k sousední, když je blízko"
    assert scenes.plain("Pičovina,  VOLE!") == "picovina vole"


def test_glossary():
    from neon5.brain import speech
    w = lambda text: [{"w": x, "s": i, "e": i + 0.5, "p": 0.9} for i, x in enumerate(text.split())]
    said = lambda text, g: [(x["w"], x["s"], x["e"]) for x in speech.fix(w(text), g)]
    g = "# poznámka\nwrench = vreňč*, vreng\nworkbench = work bandž\nguys = geis\nprázdné =\nnesmysl"
    assert said("Vreňčom, dobre work bandž, Geis?", g) == [("Wrenchom,", 0, 0.5), ("dobre", 1, 1.5), ("workbench,", 2, 3.5), ("Guys?", 4, 4.5)]
    assert said("work nebol bandž vrenga", g) == said("work nebol bandž vrenga", ""), "jen celá slova a jen vedle sebe"


def test_only_a_changed_glossary_is_kept():
    ours = settings.channels()["Slovenský let's play"]["options"]["glossary"]
    o = {"channel": "Slovenský let's play", "glossary": ours}
    try:
        settings.keep_glossary(o)
        assert "Slovenský let's play" not in settings.read_json(settings.GLOSSARIES, {}), "nezměněný slovníček by zakryl ten z nové verze programu"
        settings.keep_glossary({**o, "glossary": ours + "\nKájo = kajo"})
        assert settings.channels()["Slovenský let's play"]["options"]["glossary"].endswith("kajo")
    finally:
        settings.keep_glossary(o)
    assert settings.channels()["Slovenský let's play"]["options"]["glossary"] == ours


def test_own_profile_stays_on_this_computer():
    """A customer's profile lives in the data folder, never in the program that is public, and replaces the one of ours it comes from."""
    ours = "Slovenský let's play"
    settings.write_json(settings.OWN, {"Zákazník": {**settings.channels()[ours], "misto": ours}})
    try:
        assert "Zákazník" in settings.channels() and ours not in settings.channels()
        assert settings.style({**settings.DEFAULTS, "channel": "Zákazník"})["still"] == 0.8
    finally:
        settings.OWN.unlink()
    assert ours in settings.channels()


def _story(*parts):
    """[(selected, kind, sentences)] → (scenes, units); a sentence with ! in front was left out of its scene."""
    ss, us, t = [], [], 0.0
    for k, (on, more, lines) in enumerate(parts):
        ids, a = [], t
        for line in lines:
            u = {"id": f"u{len(us)}", "take": "t", "s": t, "e": t + 5, "text": line.lstrip("!"), "selected": on and line[0] != "!", "hits": 0, "exc": 0}
            us.append(u)
            ids.append(u["id"])
            t += 5.5
        ss.append({"id": f"s{k}", "take": "t", "s": a, "e": t, "units": ids, "score": 0.5, "value": 0.5, "selected": on, "why": "", "punch": None, **more})
        t += 10
    return ss, us


def test_viewer():
    from neon5.brain import llm, viewer
    fill = [(True, {}, [f"Scéna {i}.", f"Druhá věta {i}.", f"Třetí věta {i}."]) for i in range(12)]
    parts = fill[:3] + [(False, {}, ["Mám velkého králíka jménem Karel."]), (True, {}, ["Tak on ti ho Karel snědl."])] + fill[3:6] + [
        (True, {}, ["Skočím dolů a uvidíme.", "!Umřel jsem, to je konec."])] + fill[6:] + [(True, {"value": 0.1}, ["Nuda nuda, jen kopu kámen."])]
    asked = []

    def yes(ctx, q):
        asked.append(q)
        if q == viewer.SENSE:
            return 5 if "snědl" not in ctx.split("B:")[1] or "králíka" in ctx else -5
        if q == viewer.ENDS:
            return 3 if ctx.rstrip().endswith("uvidíme.") else -3
        if q == viewer.END:
            return -5 if "Nuda" in ctx else 5
        return 5 if q != viewer.SAME else -5
    old, llm.yes = llm.yes, yes
    try:
        ss, us = _story(*parts)
        found = viewer.review(ss, us, {})
        by, text = {s["id"]: s for s in ss}, {u["text"]: u["selected"] for u in us}
        assert by["s3"]["selected"] and "vrácená" in by["s3"]["why"], "chybějící začátek se vrátí"
        assert text["Umřel jsem, to je konec."], "uříznutá pointa se vrátí"
        assert not ss[-1]["selected"] and {x["kind"] for x in found} == {"skok", "uříznutý konec", "slabý konec"}, found
        ss3, us3 = _story(*parts[:3], (False, {}, ["Mám velkého králíka jménem Karel.", "Je bílý.", "A žere mrkev."]), *parts[4:])
        viewer.review(ss3, us3, {})
        assert not ss3[3]["selected"], "patnáct vteřin řeči kvůli jedné větě"
        ss2, us2 = _story(*parts)
        viewer.again(ss2, us2, viewer.changes(viewer.state(*_story(*parts)), ss, us))
        assert viewer.state(ss2, us2) == viewer.state(ss, us), "opravy jdou zopakovat bez nových otázek"
        for name, hand, must in (("ručně vyřazené", {"s3": False, ss[-1]["id"]: True}, False), ("povinné", {"s3": False}, True)):
            ss, us = _story(*parts)
            ss[-1]["must"] = must
            viewer.review(ss, us, hand)
            assert not ss[3]["selected"] and ss[-1]["selected"], name
        ss, us = _story(*parts)
        ss[0]["needs"] = ss[-1]["id"]
        viewer.review(ss, us, {})
        assert ss[-1]["selected"], "na téhle scéně stojí jiná"
        ss, us = _story(*parts)
        was = [s["selected"] for s in ss], [u["selected"] for u in us]

        def broken(ctx, q):
            if q == viewer.END:
                raise RuntimeError("AI spadla")
            return yes(ctx, q)
        llm.yes = broken
        try:
            viewer.review(ss, us, {})
            raise AssertionError("chyba se ztratila")
        except RuntimeError:
            assert was == ([s["selected"] for s in ss], [u["selected"] for u in us]), "po chybě musí výběr zůstat, jaký byl"
    finally:
        llm.yes = old


def test_reading():
    """One reading of the recording: notes for each piece, private talk only when it lasts, a joke and a real name where they were said."""
    from neon5.brain import judge, llm
    talk = {5: "Dneska stavíme základnu.", 20: "Támhle stojí Ferrari!", 40: "Spadl jsem ze střechy.", 200: "V pátek jdu na pivo se spolužáky.",
            230: "Včera jsme pili až do rána.", 262: "A ráno jsem nemohl do školy.", 300: "Tak jdeme zpátky do hry.", 420: "Kámo, ty vole."}
    us = [{"id": f"u{k}", "take": "t", "s": float(t), "e": t + 4.0, "text": x, "heur": 0.5, "hits": 0, "exc": 0, "words": [{"w": w} for w in x.split()]} for k, (t, x) in enumerate(talk.items())]

    def ask(ctx, q, shape, n, system=None):
        return {"co": "Staví základnu.", "nazev": "Základna.", **({"vtip": "fail", "veta": 2, "zminka": "Ferrari"} if "Ferrari" in ctx else
                                                                 {"vtip": "nic", "veta": 0, "zminka": "Lamborghini"})}
    yes = lambda ctx, q, system=None: 3.0 if any(w in ctx for w in ("pivo", "pili", "školy")) else -5.0
    old = llm.ask, llm.yes, llm.eyes
    llm.ask, llm.yes, llm.eyes = ask, yes, lambda: None
    try:
        notes = judge.read(None, {"id": "t", "path": "", "duration": 500.0}, us, "slovensky", lambda f, m="": None)
    finally:
        llm.ask, llm.yes, llm.eyes = old
    assert [(x["a"], x["title"]) for x in notes] == [(0, "Základna"), (180, "Základna"), (360, "Základna")]
    assert [u["id"] for u in us if u.get("private")] == ["u3", "u4", "u5"], "soukromá řeč celá, návrat do hry už ne"
    assert us[2]["gag"] == "fail" and us[1]["mention"] == "Ferrari" and not any("mention" in u or "gag" in u for u in us[3:])


def _screen(words, size):
    """A picture of a game with writing: words = [(text, x, y)] in shares of it."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (1280, 720), (40, 60, 40))
    d = ImageDraw.Draw(im)
    for t, x, y in words:
        d.text((x * 1280, y * 720), t, font=ImageFont.truetype("arialbd.ttf", size), fill=(240, 240, 240), anchor="mm")
    return np.asarray(im)[:, :, ::-1].copy()


def test_what_he_reads_on_the_screen():
    """The owner zooms to the thing he talks about in an open menu and to a description or a letter he reads. He says it by ear and in his
    own case; what is always on the screen (a list of tasks), the help of an empty menu or a text gone before he finishes is not it."""
    from neon5.brain import picture as P
    names = ["Mechanical Parts", "Forged Iron", "Duct Tape", "Leather", "Cooking Pot", "Wooden Club", "Stone Arrow", "First Aid", "Yucca Juice", "Murky Water"]
    menu = [(names[(3 * r + c) % 10] if (r, c) != (4, 1) else "Workbench", 0.15 + 0.17 * c, 0.12 + 0.055 * r) for r in range(9) for c in range(3)]
    task = [("Locate the nearest trader", 0.88, 0.2)]
    aid = [("Click to inspect an item or effect", 0.75, 0.72), ("Hold and drag to take a half stack", 0.75, 0.76)]
    book = [("Mountain lions are often found here", 0.75, 0.72), ("Do more damage against these cats", 0.75, 0.76)]
    U = lambda i, s, text: {"id": i, "take": "t", "s": s, "e": s + 3, "text": text, "words": [{"w": w, "s": s, "e": s + 1, "p": 0.9} for w in text.split()]}
    us = [U("a", 10, "potrebujem ísť k workbenchu"), U("b", 120, "ideme hľadať trader"), U("c", 230, "tak toto je workbench"), U("d", 340, "nemám žrádlo proste kamo")]
    us += [U("e", 450, "počkajte prečítam vám to")] + [U("f", 500, "napíšem workbench a je tu"), U("g", 520, "napíšem workbench a nič")]
    us += [U(f"n{i}", 600 + 10 * i, "ideme hľadať trader") for i in range(5)] + [U("h", 236, "škoda že ten workbench zmizol")]

    def screen(t):                                                           # the menu closes at the end of the sentence "c", before "h"; "e" has a book open, in "f" he looks the thing up
        look_up = [w for w in menu if w[0] != "Workbench" or t >= (501.4 if t < 512 else 523.4)]
        return _screen(task + (menu + (book if 440 < t < 460 else aid) if t < 234 or 330 < t < 460 else look_up + aid if 490 < t < 530 else []), 20)

    def keys(take):                                                          # key frames every 4 s
        def at(t, after=False):
            t = t // 4 * 4 + 4 * after
            return t, screen(t)
        return at
    real, P._keys, P.view = (P._keys, P.view), keys, lambda path, box, t, w, h: screen(t)
    try:
        assert P.look_at_text({"t": {"path": ""}}, us) == 4, [u["shown"] for u in us]
        assert abs(us[5]["shown"][4] - 501.4) < 0.35 and us[5]["shown"][3] == "Workbench" and not us[6]["shown"], (us[5]["shown"], us[6]["shown"])
        assert [len(u.get("named", [])) for u in us[:7]] == [1, 0, 1, 0, 0, 1, 1] and us[0]["named"][0][0] < 0.32 < us[0]["named"][0][2], [u.get("named") for u in us]
        x, y, near, text, since, until = us[0]["shown"]
        assert until >= us[0]["words"][-1]["e"] and text == "Workbench" and abs(x - 0.32) < 0.02 and abs(y - 0.34) < 0.02 and near == 2.0 and since <= us[0]["e"] - P.SEEN
        x, y, near, text, since, until = us[4]["shown"]
        assert text.startswith("Mountain") and abs(x - 0.75) < 0.02 and abs(y - 0.74) < 0.02 and 2.5 < near <= P.CLOSE[1], us[4]["shown"]
        assert not any(u["shown"] for u in us if u["id"] not in "acef") and us[2]["shown"][5] < 234, [u["shown"] for u in us]
        assert [u["id"] for u in us if u["menu"]] == list("abcdefg"), [u["menu"] for u in us]
        P._keys = None                                                       # all of it is known: nothing is read again
        assert P.look_at_text({"t": {}}, us) == 0 and us[0]["shown"]
    finally:
        P._keys, P.view = real
    R = lambda t: [(t, 0.5, 0.5, 0.1, 0.02)]
    assert P.match("mechanikal parta natreba".split(), R("Mechanical Parts")) and P.match(["Bicykel,"], R("Bicycle")) and not P.match("tu máme time".split(), R("DAY:6TIME:16:17"))
    for said, there in (("Speed Lúd bonus sa to dáva", "Loot Bonus"), ("môžete si zobrať ELEKAL TRAPS?", "Electrical Traps"), ("alebo ten GRIL MEAT neni", "Grlled Meat (3)"),
                        ("možno s kobylstvom bloky by sme mohli", "Cobblestone Block")):
        assert P.match(said.split(), R(there)), said                         # what he really said over a menu, the way it was transcribed
    for said, there in (("30 spajkov poňatých? Vy ste zlé.", "Wood Spikes Trap"), ("Lebo lepší back pack pack stojí koľko.", "Large Backpack"), ("Kobl, stóny. Týchto nám", "Cobblestone Block"),
                        ("Budú krásť ten blok on", "Building Block"), ("splniť ten kvest, chápeš?", "Quest : Retrieve the Supplies")):
        assert P.mentioned(said.split(), R(there)) and not P.match(said.split(), R(there)) or "Kobl" in said, said      # enough for the camera to go off it
    for said, there in (("aké dobré to už bude, také pekné", "[LEFT CLICK] hold and drag to take a stack"), ("Jaj, to nebolo drevo na toto", "Wood Door"), ("dobre, ideme ďalej rovno", "Iron Door"),
                        ("celý rok som to nerobil", "Small Rock")):
        assert not P.mentioned(said.split(), R(there)), said
    for said, there in (("bonus sa to dáva", "Loot Bonus"), ("ten blok a potom drevo", "Wood Block"), ("dobré dvere a brána", "Iron Door"), ("to je na nič", "Red Tea")):
        assert not P.match(said.split(), R(there)), said


def test_a_long_sentence_and_the_text_he_named_at_its_start():
    """He read a task for ten seconds, closed it and spoke on: at the end of the sentence nothing was there and the task stayed small. And
    "Bicykel, konečne": the list came up between two key frames, so the bicycle was taken as there four seconds too late."""
    from unittest import mock
    from neon5.brain import picture as P
    task, prize = [("Before you trek into the Burnt Forest", 0.5, 0.46), ("you will need to complete a few", 0.5, 0.5), ("challenges to survive the winter", 0.5, 0.54)], [("Bicycle", 0.4, 0.4)]
    U = lambda i, s, text: {"id": i, "take": "t", "s": s, "e": s + 0.5 * len(text.split()), "text": text, "words": [{"w": w, "s": s + k / 2, "e": s + k / 2 + 0.4, "p": 0.9} for k, w in enumerate(text.split())]}
    us = [U("a", 100, "before you trek into the forest you will need to complete okay dobre tak potom pôjdeme niekam preč odtiaľto kamo"), U("b", 200, "tak Bicykel konečne ten sme chceli už celý čas a ja vám poviem že toto je super"),
          U("c", 300, "chcem ten Bicykel konečne kamo počkajte otvorím si to menu tak a hneď vám to všetko ukážem tu ho máme")]
    menu = [(f"Thing number {k}", 0.15 + 0.17 * (k % 5), 0.1 + 0.05 * (k // 5)) for k in range(40) if k // 5 != 6]            # enough writing for a menu
    screen = lambda t: _screen(task if 96 <= t < 103.8 else prize + menu if 201 <= t < 215 or 305.5 <= t < 320 else [], 20)
    keys = lambda take: lambda t, after=False: (t // 4 * 4 + 4 * after, screen(t // 4 * 4 + 4 * after))
    with mock.patch.object(P, "_keys", keys), mock.patch.object(P, "view", lambda path, box, t, w, h: screen(t)):
        P.look_at_text({"t": {"path": ""}}, us)
    a, b, c = (u["shown"] for u in us)
    assert a and "Forest" in a[3] and a[4] <= 100 and 103 <= a[5] < 103.8, a
    assert b and b[3] == "Bicycle" and 200.9 < b[4] < 201.4, b
    assert [w["w"] for w in P.named([w for w in us[1]["words"] if w["s"] >= b[4] - P.LATE], b[3], P.SEEN)][0] == "Bicykel"
    assert c and c[3] == "Bicycle" and 305.5 <= c[4] <= 308 and c[5] >= us[2]["e"], c                          # he named it and opened the list later


def test_a_task_opens_where_the_prompts_are():
    """He read a task aloud and it stayed small: "press E" stands in the middle of the screen so often that the place counted as a part of the game's bars."""
    from unittest import mock
    from neon5.brain import picture as P
    things = ["wooden crate", "kitchen drawer", "garbage bags", "office cabinet", "metal locker"]
    task = [("We are expanding our routes to the north", 0.5, 0.42), ("Tell the people there that we are ready", 0.5, 0.46), ("Before that you will need to complete", 0.5, 0.5), ("a few challenges to survive the winter", 0.5, 0.54)]
    us = [{"id": f"u{k}", "take": "t", "s": 100.0 * k, "e": 100.0 * k + 6, "text": x, "words": [{"w": w, "s": 100.0 * k, "e": 100.0 * k + 1, "p": 0.9} for w in x.split()]}
          for k, x in enumerate(["pozrieme sa sem", "ideme ďalej kamo", "ešte tuto nájdeme", "toto necháme tak", "a posledný proste", "okay you will need to complete a few challenges"])]
    screen = lambda t: _screen(task if t >= 480 else [(f"Press E to search the {things[int(t + 5) // 100]}", 0.5, 0.5)], 20)
    keys = lambda take: lambda t, after=False: (t // 4 * 4 + 4 * after, screen(t // 4 * 4 + 4 * after))
    with mock.patch.object(P, "_keys", keys), mock.patch.object(P, "view", lambda path, box, t, w, h: screen(t)):
        P.look_at_text({"t": {"path": ""}}, us)
    assert us[5]["shown"] and abs(us[5]["shown"][1] - 0.48) < 0.03 and not any(u["shown"] for u in us[:5]), [u["shown"] for u in us]


def test_help_and_tasks_are_not_worth_a_look():
    """Real close-ups of the first cut: the help of an empty panel, the list of tasks at the edge, a list of names."""
    from neon5.brain import picture as P
    row = lambda t, x, y: (t, x, y, 0.2, 0.02)
    letter = [row("Thank you survivor for finishing some", 0.36, 0.13), row("of those tasks for me. Check back tomorrow", 0.36, 0.16)]
    assert P.description(letter) == letter
    assert not P.description([row("[LEFT CLICK] to inspect an item or recipe", 0.6, 0.1), row("[RIGHT CLICK] to drop one item at a time", 0.6, 0.13)])
    assert not P.description([row("Before going too far make sure to check the", 0.92, 0.2), row("Biomes tab of the Challenges window", 0.92, 0.23)])
    assert not P.description([row("Grandpa's Awesome Sauce", 0.2, 0.5), row("Grandpa's Learnin' Elixir", 0.2, 0.53)])


def test_few_memes_need_few_looks():
    """For six memes in a video the program went through 80 places, ten minutes of the AI's time."""
    from neon5.brain import memes
    us = [{"id": f"u{i}", "take": "t", "s": i * 20.0, "e": i * 20.0 + 3, "text": "a je to", "exc": 0, "hits": 0} for i in range(60)]
    ss = [{"kind": "talk", "score": 0.9, "value": 1 - i / 100, "units": [u["id"]], "punch": u["id"]} for i, u in enumerate(us)]
    asked, real = [], (memes.llm, memes.shown)
    memes.llm = type("Fake", (), {"ask": staticmethod(lambda text, *a: asked.append(text) or {"e": "surprise"}), "yes": staticmethod(lambda *a: 4.0),
                                  "share": staticmethod(lambda x: 0.9), "choice": staticmethod(lambda ctx, q, mean: dict.fromkeys(mean, 0.1))})
    memes.shown = lambda take, u: []
    try:
        n = memes.find(ss, us, {"t": {}}, {"t": {"hits": []}}, [{"name": f"{t}.png"} for t in memes.CAT], {}, 1.0, {"meme_fit": 0, "meme_gate": 0, "meme_gap": 1}, lambda f, m: None)
    finally:
        memes.llm, memes.shown = real
    assert len(asked) == 12 and n == 2 == sum("meme" in u for u in us), (len(asked), n)


def test_memes_are_found_all_over_the_video():
    """The strongest moments stand close together: of sixteen memes found that way five got into a video of 24 minutes with the first after eleven."""
    from unittest import mock
    from neon5.brain import memes
    at = [100.0 + 20 * k for k in range(10)] + [600.0 + 300 * k for k in range(6)]                       # ten strong ones in three minutes, then weaker ones far apart
    us = [{"id": f"u{k}", "take": "t", "s": t, "e": t + 3, "text": "ty vole, co to bylo", "exc": 0, "hits": 0} for k, t in enumerate(at)]
    ss = [{"id": f"s{k}", "take": "t", "kind": "talk", "s": u["s"], "e": u["e"], "units": [u["id"]], "score": 0.99 - k / 100, "punch": u["id"]} for k, u in enumerate(us)]
    with mock.patch.object(memes, "shown", lambda take, u: []), mock.patch.object(memes, "_pick", lambda *a: ("Surprised Koala", 0.7, None)), \
            mock.patch.object(memes.llm, "yes", lambda *a: 0.0), mock.patch.object(memes.llm, "ask", lambda *a: {"e": "surprise"}):
        n = memes.find(ss, us, {"t": {}}, {"t": {"hits": []}}, [], {}, 4, {"meme_fit": 0.4, "meme_gate": 4.5, "meme_gap": 150}, lambda f, m: None)
    got = [u["s"] for u in us if u.get("meme")]
    assert n == len(got) and sum(t >= 600 for t in got) >= 4, got


def test_big_writing_is_read_not_guessed():
    """The AI described frames of 7 Days to Die with ELIMINATED and YOU PLACED that were not there; events came of it, and memes."""
    from neon5.brain import memes, picture as P
    real = P._game
    try:
        for words, want in (([("ELIMINATED BY", 0.5, 0.8), ("DanHernis", 0.5, 0.85)], ["death"]), ([("ELIMINATED Pepa", 0.5, 0.7)], ["kill"]), ([("VICTORY", 0.5, 0.3)], ["win"]),
                            ([("Pepa eliminated Karel", 0.2, 0.6), ("Workbench", 0.5, 0.5)], [])):       # the list of others' kills is in small letters
            P._game = lambda take, t: _screen(words, 34)
            assert memes.shown({}, {"e": 5.0}) == want, (words, memes.shown({}, {"e": 5.0}), P.big_text({}, 5.0))
        P._game = lambda take, t: None                                        # past the end of the video
        assert memes.shown({}, {"e": 5.0}) == [] and memes.RX["death"][1].search("VOUPLACED#14")
    finally:
        P._game = real


def test_unclear_places_are_heard_again():
    """The Slovak model wrote one word over 14 seconds in which he read an English task aloud. The answer is stored: no second wait."""
    from types import SimpleNamespace as N
    from unittest import mock
    from neon5.brain import speech
    words = lambda: [{"w": "Dobre,", "s": 1.0, "e": 1.4, "p": 0.9, "l": "sk"}, {"w": "byť?", "s": 2.0, "e": 16.5, "p": 0.6, "l": "sk"}, {"w": "ideme", "s": 17.0, "e": 17.4, "p": 0.9, "l": "sk"}]
    heard = [N(word=f" {w}", start=k * 1.0, end=k + 0.5, probability=0.8) for k, w in enumerate("we are expanding trade routes".split())]
    asked = []

    def model(lang, n):
        said = N(words=heard[:n], text="we are", avg_logprob=-0.3, no_speech_prob=0.1, compression_ratio=1.2)
        return lambda name: N(transcribe=lambda x, **k: (asked.append(name) or [said], N(language=lang, language_probability=0.9)))
    with mock.patch.object(speech.ff, "audio", lambda *a, **k: None):
        for lang, n, want in (("en", 5, "Dobre, we are expanding trade routes ideme"), ("en", 2, "Dobre, byť? ideme"), ("ja", 5, "Dobre, byť? ideme")):
            with mock.patch.object(speech, "_model", model(lang, n)):
                got = speech._again("x", words(), 0)
            assert " ".join(w["w"] for w in got) == want and [w["s"] for w in got] == sorted(w["s"] for w in got), (lang, n, got)
        assert asked == ["large-v3-turbo"] * 3
        with tempfile.TemporaryDirectory() as d, mock.patch.object(speech, "_model", model("en", 5)), mock.patch.object(speech.ff, "cached", lambda p, name: Path(d, name)), \
                mock.patch.object(speech.ff, "probe", lambda p: {"duration": 20.0, "audio_streams": 1}), mock.patch.object(speech.ff, "envelope", lambda p: []), mock.patch.object(speech, "voice_tracks", lambda p: [0]):
            Path(d, "asr_v3_sk.json").write_text(json.dumps({"language": "sk", "langs": {"sk": 3}, "words": words()}), "utf-8")        # made by an older version
            for _ in range(2):
                assert len(speech.transcribe("x", {"language": "sk"}, lambda f, m="": None, lambda m: None)["words"]) == 7
            assert len(asked) == 4, "podruhé už se neposlouchá"
            Path(d, "asr_v3_sk.json").write_text(json.dumps({"language": "sk", "langs": {"sk": 3}, "words": words()}), "utf-8")
            said = []
            with mock.patch.object(speech, "_model", side_effect=OSError("model chybí")):                    # the transcript of an hour stays
                assert len(speech.transcribe("x", {"language": "sk"}, lambda f, m="": None, said.append)["words"]) == 3 and "model chybí" in said[0]
