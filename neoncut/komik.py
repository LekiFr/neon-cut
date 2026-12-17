"""Komik: the creative brain looks at every better story for the moment an editor would joke about – a death,
a fail, an awkward silence, a jump scare, a dumb line, a win, a betrayal, something absurd – and the line it lands
on. Works in any language (the model reads the transcript). The joke itself comes from creative/gags.py.
Stored as unit["gag"] = type; the producer places the gags (Producer.gags)."""
from creative.gags import TYPES

from . import ai

S_GAG = {"type": "object", "properties": {
    "typ": {"type": "string", "enum": list(TYPES) + ["nic"]}, "veta": {"type": "integer"},
    "proc": {"type": "string", "maxLength": 120}}, "required": ["typ", "veta", "proc"]}
ASK = ("Jsi střihač vtipných gaming videí. V tomto úseku najdi JEDNU chvíli, kde by střihač udělal vtip (zvuk, efekt): "
       + "; ".join(f"{k} = {v}" for k, v in TYPES.items())
       + ". typ = jeden z nich, nebo „nic“, pokud tu žádná taková chvíle není (to je v pořádku a časté). "
         "veta = číslo věty, na které vtip sedí (po ní přijde). proc = krátce česky, co se stalo.")


def review(stories, units, log=print):
    """Asks the better half of the talk stories (cached by the AI); sets unit["gag"] and unit["gag_proc"]."""
    by_story = {}
    for u in units:
        by_story.setdefault(u.get("story"), []).append(u)
        u.pop("gag", None)
        u.pop("gag_proc", None)
    talk = sorted((s for s in stories if s.get("kind") == "talk"), key=lambda s: s["score"])
    med = talk[len(talk) // 2]["score"] if talk else 0
    todo = [s for s in talk if s["score"] >= med]
    log(f"Komik: hledám vtipné chvíle v {len(todo)} scénách (smrt, fail, trapnost, lekačka…)")
    n = 0
    for s in todo:
        us = sorted(by_story.get(s["id"], []), key=lambda u: u["s"])[:14]
        if not us:
            continue
        ctx = "\n".join(f"[{i}] {u['text'][:160]}" for i, u in enumerate(us))
        j = ai.json_ask(ctx, ASK, S_GAG, max_tokens=80)
        k, i = j.get("typ"), j.get("veta")
        if k in TYPES and isinstance(i, int) and 0 <= i < len(us):
            us[i]["gag"], us[i]["gag_proc"] = k, (j.get("proc") or "")[:120]
            n += 1
    log(f"Komik: {n} chvil pro vtip")
    return n
