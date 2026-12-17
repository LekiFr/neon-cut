"""Děj: before choosing anything the producer goes through the WHOLE recording and understands what happens in it,
as an editor who watches it once first. (The user, 17. 12.: "Nejprve musí vědět, co se děje během celého záznamu,
ne jen hodnoty zajímavosti.")

1. diary  – every CHUNK s: what happens there, from the transcript and one frame (the bigger model, cached)
2. story  – the whole diary read at once: game, players, goal, which chunks are the intro, the turning points
            (progress: a new place, a task done, an important item, an escape, a death), the climax and the end
3. beats  – for each of those, the one story that shows it best (asked among the stories of that chunk)
The beats are stored on the stories (story["dej"]) and become the video's skeleton in story.select: they always
stay, the best moments fill in around them. state["dej"] keeps the diary and the story for the log and the user."""
from . import ai, media

CHUNK = 180.0
TEXT_MAX = 1500          # characters of transcript per chunk (the bigger model, 8192 tokens of context)

S_DIARY = {"type": "object", "properties": {"co": {"type": "string", "maxLength": 240}}, "required": ["co"]}
S_STORY = {"type": "object", "properties": {
    "hra": {"type": "string", "maxLength": 60}, "hraci": {"type": "string", "maxLength": 120},
    "cil": {"type": "string", "maxLength": 200},
    "video": {"type": "string", "maxLength": 200},
    "uvod": {"type": "array", "items": {"type": "integer"}, "maxItems": 2},
    "zlomy": {"type": "array", "maxItems": 8, "items": {"type": "object", "properties": {
        "kus": {"type": "integer"}, "co": {"type": "string", "maxLength": 140}}, "required": ["kus", "co"]}},
    "vrchol": {"type": "integer"}, "konec": {"type": "integer"}},
    "required": ["hra", "hraci", "cil", "video", "uvod", "zlomy", "vrchol", "konec"]}
S_PICK = {"type": "object", "properties": {"usek": {"type": "integer"}}, "required": ["usek"]}


def mmss(t):
    return f"{int(t // 60)}:{int(t % 60):02d}"


def diary(p, take, units, log=print):
    us = sorted((u for u in units if u["take"] == take["id"]), key=lambda u: u["s"])
    d = p.dir / "dej" / take["id"]
    d.mkdir(parents=True, exist_ok=True)
    out, a = [], 0.0
    n = int(take["duration"] // CHUNK) + 1
    for i in range(n):
        a, b = i * CHUNK, min(take["duration"], (i + 1) * CHUNK)
        text = " ".join(u["text"] for u in us if a <= u["s"] < b)[:TEXT_MAX]
        see = ""
        if ai.mmproj():
            f = media.thumbnail(take["path"], (a + b) / 2, str(d / f"k_{i:03d}.jpg"), 512)
            see = ai.describe(f) if f else ""
        j = ai.json_ask(f"Kus záznamu {mmss(a)}–{mmss(b)}.\nObraz uprostřed: {see or '?'}\nPřepis řeči: {text or '(ticho)'}",
                        "Napiš česky jednou až dvěma větami, co KONKRÉTNĚ se v tomto kusu stalo: kdo (jména nebo přezdívky "
                        "z řeči), jaký předmět, jaká událost (smrt, útěk, nalezený klíč, nový úkol, souboj…). "
                        "Nezačínej „Hráči se nacházejí“, nepopisuj prostředí, jen děj.", S_DIARY, max_tokens=140)
        out.append({"kus": i, "a": a, "b": b, "co": (j.get("co") or "").strip(), "obraz": see})
        p.progress("dej", (i + 1) / n * 0.9, f"Creative brain prochází záznam: {mmss(b)} z {mmss(take['duration'])}")
        if i % 5 == 0:
            log(f"Děj: procházím záznam, {mmss(b)} z {mmss(take['duration'])}")
    return out


def story(dia):
    ctx = "Deník celého záznamu po kouscích:\n" + "\n".join(f"[{x['kus']}] {mmss(x['a'])}: {x['co']}" for x in dia)
    return ai.json_ask(ctx, "Popiš děj celého záznamu. hra = jaká hra; hraci = jména nebo přezdívky hráčů, kteří v deníku "
                            "vystupují (ne slovo „hráči“); cil = o co ve hře konkrétně jde; "
                            "video = jednou větou pro diváka, o čem bude video z tohoto záznamu. "
                            "uvod = čísla kousků, kde se divák dozví, o jakou hru jde a jaká je situace (1–2). "
                            "zlomy = 4–8 hlavních posunů děje v pořadí (nové místo, splněný úkol, důležitý předmět, útěk, "
                            "smrt, výhra) s číslem kousku a krátce co. vrchol = kousek s největším napětím nebo rozhodující "
                            "chvílí celého záznamu. konec = kousek, kde děj končí.",
                       S_STORY, max_tokens=700)


def pick(stories, chunk, what):
    """The story of this chunk that shows `what` best (one question among its stories)."""
    cs = [s for s in stories if s.get("kind") == "talk" and s.get("text") and s["s"] < chunk["b"] and s["e"] > chunk["a"]]
    if len(cs) <= 1:
        return cs[0] if cs else None
    ctx = f"Hledám úsek, který ukazuje: {what}\n\n" + "\n".join(f"[{i}] {s['text'][:300]}" for i, s in enumerate(cs[:9]))
    j = ai.json_ask(ctx, "Číslo úseku, který to ukazuje nejlépe a je srozumitelný.", S_PICK, max_tokens=20)
    k = j.get("usek")
    return cs[k] if isinstance(k, int) and 0 <= k < len(cs[:9]) else max(cs, key=lambda s: s["score"])


def analyze(p, stories, units, takes, log=print):
    """Diary → story → beats on the stories. Needs the AI running (the bigger model)."""
    res = {}
    for t in takes:
        dia = diary(p, t, units, log)
        st = story(dia)
        ts = [s for s in stories if s["take"] == t["id"]]
        for s in ts:
            s.pop("dej", None)
        n = len(dia)
        ok = lambda k: isinstance(k, int) and 0 <= k < n
        marks = [(k, "úvod: " + (st.get("hra") or "") + " – " + (st.get("cil") or ""), "úvod") for k in st.get("uvod", []) if ok(k)]
        marks += [(z["kus"], z["co"], "zlom") for z in st.get("zlomy", []) if ok(z.get("kus"))]
        marks += [(st[k], k, k) for k in ("vrchol", "konec") if ok(st.get(k))]
        for k, what, role in marks:
            s = pick(ts, dia[k], what)
            if s:
                s["dej"] = {"role": role, "co": what}
        res[t["id"]] = {"denik": dia, "pribeh": st}
        log(f"Děj záznamu: {st.get('hra', '?')} · hrají: {st.get('hraci', '?')} · cíl: {st.get('cil', '?')}")
        if st.get("video"):
            log(f"O čem bude video: {st['video']}")
        for z in st.get("zlomy", []):
            if ok(z.get("kus")):
                log(f"  zlom v {mmss(dia[z['kus']]['a'])}: {z['co']}")
    p.state["dej"] = res
    return res
