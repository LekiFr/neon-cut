"""The editor's jokes: what an editor puts on a death, a fail, an awkward silence, a jump scare, a dumb line, a win,
a betrayal or something absurd. (The user, 17. 12.: "Někde se hodí udělat srandu ze smrti někoho – a to tam chybí.")

Each moment type has several variants from the asset pack that take turns, so the same joke never repeats the same
way. A variant is only usable if its sound is in the pack. draw() gives what the editor does, relative to the start:
looks (grey…), text (WASTED…), a punch zoom and the sound – the same form as Producer._fx_draw.
"""
TYPES = {"smrt": "něčí smrt v hře", "fail": "kiks, nepovedený pokus, trapná chyba", "trapnost": "trapné ticho, nikdo neví co říct",
         "lekacka": "lekačka, výkřik, náhlé leknutí", "hloupost": "hloupá hláška nebo otázka", "vyhra": "výhra, povedená akce",
         "zrada": "zrada spoluhráče (zabil vlastního, ukradl věc)", "absurdita": "absurdní, nečekaně divná situace"}

# id: (types it fits, sound regex, looks, text, punch, duration s)
V = {
    "wasted":    (("smrt",), r"wasted", [("gray", 0, 2.4)], [(0.35, 2.4, "WASTED", "wasted")], None, 2.4),
    "violin":    (("smrt", "fail"), r"^sad violin -", [("gray", 0, 3.0)], [], {"z": 1.12, "d": 1.2}, 3.0),
    "oof":       (("smrt", "hloupost"), r"minecraft damage|^oof", [], [], {"z": 1.35, "d": 0.05}, 0.8),
    "failed":    (("smrt", "fail"), r"mission failed", [("gray", 0, 2.6)], [(0.2, 2.6, "MISSION FAILED", "wasted")], None, 2.6),
    "shindeiru": (("smrt",), r"omae wa mou", [], [], {"z": 1.45, "d": 0.6}, 2.2),
    "trombone":  (("fail",), r"sad trombone", [], [], {"z": 1.2, "d": 0.4}, 2.0),
    "scratch":   (("fail", "trapnost", "hloupost"), r"record scratch", [("boom", 0, 0.5)], [], {"z": 1.3, "d": 0.05}, 1.0),
    "buzzer":    (("fail", "hloupost"), r"buzzer wrong", [], [], {"z": 1.25, "d": 0.05}, 1.0),
    "winerror":  (("fail",), r"windows xp error|windows 98 error", [], [], {"z": 1.2, "d": 0.05}, 1.0),
    "crickets":  (("trapnost",), r"crickets", [], [], {"z": 1.08, "d": 1.5}, 2.5),
    "vineboom":  (("lekacka", "hloupost", "absurdita"), r"vine boom|boom \(impact|boom sound effect", [("boom", 0, 0.9)], [],
                  {"z": 1.55, "d": 0.06}, 0.9),
    "wilhelm":   (("lekacka", "smrt"), r"wilhelm", [], [], {"z": 1.3, "d": 0.08}, 1.2),
    "bruh":      (("hloupost", "fail"), r"^bruh", [], [], {"z": 1.3, "d": 0.05}, 0.9),
    "huh":       (("hloupost", "absurdita"), r"^huh", [], [], {"z": 1.25, "d": 0.05}, 0.9),
    "bonk":      (("hloupost", "fail"), r"bonk", [], [], {"z": 1.3, "d": 0.04}, 0.7),
    "passed":    (("vyhra",), r"mission passed", [], [(0.1, 2.6, "MISSION PASSED", "passed"), (0.5, 2.6, "RESPECT +", "respect")],
                  None, 2.6),
    "wow":       (("vyhra",), r"anime wow", [], [], {"z": 1.3, "d": 0.08}, 1.5),
    "amongus":   (("zrada",), r"among us \(kill\)", [], [], {"z": 1.4, "d": 0.05}, 1.2),
    "goofy":     (("absurdita",), r"goofy", [], [], None, 1.5),
    "pipe":      (("absurdita", "fail"), r"metal pipe", [], [], {"z": 1.3, "d": 0.04}, 1.2),
    "boing":     (("absurdita",), r"cartoon boing", [], [], {"z": 1.2, "d": 0.1}, 0.8),
}
GAP = 20.0               # at least this many seconds of video between two gags
SAME_GAP = 150.0         # the same variant at most once per 2.5 min
# the komik marks 120 of 139 SMii7Y scenes, mostly weak "absurd" / "dumb line" ("Moon.", "We are penguins."), while
# deaths, betrayals and fails were right: the soft kinds only where the critic found the scene really funny
SOFT, SOFT_GAP, SOFT_FUN = {"absurdita", "hloupost", "trapnost"}, 45.0, 1.0


def available(find_sfx):
    """{variant id: its sound} for the variants whose sound is in the pack (find_sfx(regex) → sound or None)."""
    return {k: s for k, v in V.items() if (s := find_sfx(v[1]))}


def pick(typ, t, have, used):
    """The variant for a moment of `typ` at video time t: one that fits, is in the pack and was not used lately.
    used: {variant: last time}. Variants take turns (the least recently used first)."""
    ok = [k for k, v in V.items() if typ in v[0] and k in have and t - used.get(k, -1e9) >= SAME_GAP]
    return min(ok, key=lambda k: (used.get(k, -1e9), list(V).index(k))) if ok else None


def draw(k, snd, why=""):
    _, _, looks, text, punch, dur = V[k]
    out = {"looks": [{"type": a, "a": b, "b": c} for a, b, c in looks],
           "text": [{"a": a, "b": b, "text": t, "style": st} for a, b, t, st in text], "dur": dur}
    if punch:
        out["punch"] = dict(punch)
    if snd:
        out["sfx"] = {"kind": "fxmeme", "gain": -7, "why": why or k, "prio": 5, "path": snd["path"], "name": snd["name"],
                      "dur": max(dur, 1.5)}
    return out


if __name__ == "__main__":
    import re
    pack = [{"name": n, "path": n} for n in ("Gta 5 Wasted Sound effect.mp3", "Sad Violin - MLG Sound Effects (HD).mp3",
                                             "Bruh.mp3", "Crickets (Awkward Silence).mp3", "OOF.mp3")]
    have = available(lambda rx: next((s for s in pack if re.search(rx, s["name"], re.I)), None))
    assert set(have) == {"wasted", "violin", "bruh", "crickets", "oof"}, have
    used = {}
    a = pick("smrt", 100, have, used); used[a] = 100
    b = pick("smrt", 130, have, used); used[b] = 130
    assert a != b and {a, b} <= {"wasted", "violin", "oof"}, (a, b)      # deaths take turns
    assert pick("trapnost", 200, have, {}) == "crickets" and pick("zrada", 200, have, {}) is None
    d = draw("wasted", have["wasted"], "smrt: he died")
    assert d["looks"][0]["type"] == "gray" and d["text"][0]["text"] == "WASTED" and d["sfx"]["why"] == "smrt: he died"
    print("gags ok")
