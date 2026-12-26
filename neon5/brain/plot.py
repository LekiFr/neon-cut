"""What the recording is about, from the AI's notes (judge.read): the story with its intro, turning points, climax and end.
One scene shows each of them and those scenes are the skeleton of the video; the best moments fill in around it."""
from ..paths import mmss
from . import llm

STORY = ("Popiš děj celého záznamu. hra = správný název hry, ne jak ho přepis slyšel; hraci = jména nebo přezdívky hráčů, kteří v deníku "
         "vystupují (ne slovo „hráči“); cil = o co ve hře konkrétně jde; "
         "video = jednou větou pro diváka, o čem bude video z tohoto záznamu. "
         "uvod = čísla kousků, kde se divák dozví, o jakou hru jde a jaká je situace (1–2). "
         "zlomy = 4–8 hlavních posunů děje v pořadí (nové místo, splněný úkol, důležitý předmět, útěk, "
         "smrt, výhra) s číslem kousku a krátce co. vrchol = kousek s největším napětím nebo rozhodující "
         "chvílí celého záznamu. konec = kousek, kde děj končí.")
_s, _i = lambda n: {"type": "string", "maxLength": n}, {"type": "integer"}
STORY_SHAPE = {"type": "object", "properties": {
    "hra": _s(60), "hraci": _s(120), "cil": _s(200), "video": _s(200), "uvod": {"type": "array", "items": _i, "maxItems": 2},
    "zlomy": {"type": "array", "maxItems": 8, "items": {"type": "object", "properties": {"kus": _i, "co": _s(140)}, "required": ["kus", "co"]}},
    "vrchol": _i, "konec": _i}, "required": ["hra", "hraci", "cil", "video", "uvod", "zlomy", "vrchol", "konec"]}
PICK_SHAPE = {"type": "object", "properties": {"usek": _i}, "required": ["usek"]}


def _shows(scenes, piece, what):
    """The scene of this piece that shows it best."""
    cs = [s for s in scenes if s["text"] and s["s"] < piece["b"] and s["e"] > piece["a"]]
    alive = lambda s: s.get("live", s["score"])
    cs = sorted(sorted(cs, key=lambda s: -alive(s))[:9], key=lambda s: s["s"])
    if len(cs) < 2:
        return cs[0] if cs else None
    j = llm.ask(f"Hledám úsek, který ukazuje: {what}\n\n" + "\n".join(f"[{i}] {s['text'][:300]}" for i, s in enumerate(cs)),
                "Číslo úseku, který to ukazuje nejlépe a je srozumitelný.", PICK_SHAPE, 20)
    k = j.get("usek")
    return cs[k] if isinstance(k, int) and 0 <= k < len(cs) else max(cs, key=alive)


def understand(take, scenes, diary, progress):
    """{game, players, goal, about, beats: [{role, what, scene}], diary}"""
    progress(0.1, "Skládám děj celého záznamu")
    # the file's name often says which game it is; in the speech it is misheard (Sevn D´s Doj = 7 Days to Die)
    st = llm.ask(f"Soubor se záznamem: {take['name']}\nDeník celého záznamu po kouscích:\n" + "\n".join(f"[{i}] {mmss(x['a'])}: {x['what']}" for i, x in enumerate(diary)),
                 STORY, STORY_SHAPE, 700)
    marks = [("úvod", k, f"{st.get('hra') or ''} – {st.get('cil') or ''}") for k in st.get("uvod") or []]
    marks += [("zlom", z.get("kus"), str(z.get("co") or "")) for z in st.get("zlomy") or [] if isinstance(z, dict)]
    marks += [(r, st.get(r), "") for r in ("vrchol", "konec")]
    mine, beats = [s for s in scenes if s["take"] == take["id"]], []
    for n, (role, k, what) in enumerate(marks):
        progress(0.6 + 0.4 * n / len(marks), "Hledám scény, které děj ukazují")
        if isinstance(k, int) and 0 <= k < len(diary):
            s = _shows(mine, diary[k], {"úvod": "úvod: " + what, "zlom": what}.get(role, role))
            if s:
                beats.append({"role": role, "what": what or diary[k]["what"], "scene": s["id"]})
    return {"game": st.get("hra", ""), "players": st.get("hraci", ""), "goal": st.get("cil", ""), "about": st.get("video", ""),
            "beats": beats, "diary": diary}
