"""What happens ON SCREEN, not only in the talk: a death (wins, kills, menus: see moments). One frame every 10 s, asked
the vision model one question; the probabilities of its one-letter answer give each class.
A death lifts the story that leads to it; a silent death becomes a short highlight."""
import json
from pathlib import Path

from . import ai, media

EVERY = 10.0       # deaths stay on screen 10 s+ ("YOU PLACED", spectating): every 10 s finds the same 7 of 7
# one question per frame (the image is the slow part: ~5 s on CPU), the answer's letter probabilities give all four
ASK = ("Look at this video game screenshot. Answer with ONE letter:\n"
       "W = a victory / win screen (e.g. VICTORY ROYALE, #1, YOU WIN)\n"
       "K = the player just eliminated or knocked down an enemy (e.g. ELIMINATED, KNOCKED, a kill popup)\n"
       "D = the player is dead, eliminated or spectating someone else (e.g. YOU PLACED, ELIMINATED BY, SPECTATING)\n"
       "M = a menu, lobby, locker, loading or waiting screen, not active gameplay\n"
       "P = normal gameplay")
LETTER = {"W": "win", "K": "kill", "D": "dead", "M": "menu"}
YES = 1.5           # log-odds: ~82 % sure


def classify(image):
    """{win, kill, dead, menu}: log-odds of each answer against all the others."""
    import hashlib, math
    def ask():
        d = ai._post({"messages": [{"role": "user", "content": [ai._img(image), {"type": "text", "text": ASK}]}],
                      "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 10,
                      "chat_template_kwargs": {"enable_thinking": False}})
        top = d["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        pr = {}
        for t in top:
            c = t["token"].strip().upper()[:1]
            if c in "WKDMP":
                pr[c] = pr.get(c, 0.0) + math.exp(t["logprob"])
        tot = sum(pr.values()) + 1e-6
        return {LETTER[c]: round(max(-12.0, min(12.0, math.log((pr.get(c, 0) + 1e-6) / (tot - pr.get(c, 0) + 1e-6)))), 2)
                for c in LETTER}
    return ai._cached("scr1|" + hashlib.sha1(Path(image).read_bytes()).hexdigest(), ask)


def scan(path, frames_dir, progress=lambda f, m: None):
    """[{t, win, kill, dead, menu}] log-odds per frame; cached next to the frames."""
    frames_dir = Path(frames_dir)
    cache = frames_dir / "screen.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    if not ai.mmproj():
        return []
    frames_dir.mkdir(parents=True, exist_ok=True)
    if not any(frames_dir.glob("f_*.jpg")):     # keyframes only: one pass over a 1 h recording takes ~30 s
        media.run(["-skip_frame", "nokey", "-i", str(path), "-vf", f"fps=1/{EVERY:g},scale=512:-2", "-q:v", "5",
                   "-fps_mode", "vfr", str(frames_dir / "f_%05d.jpg")], check=False)
    fs = sorted(frames_dir.glob("f_*.jpg"))
    out = []
    for i, f in enumerate(fs):
        if i % 20 == 0:
            progress(i / max(1, len(fs)), f"Co je na obrazovce: snímek {i + 1}/{len(fs)}")
        out.append({"t": round(i * EVERY, 1), **classify(str(f))})
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


DEATH_GAP = 60.0    # "YOU PLACED", "ELIMINATED BY" and spectating after one death are one death


def moments(marks):
    """Deaths only (measured on a 68 min Fortnite recording: 7 of 7 deaths found, none false). The small vision model
    mixes up the lobby, the locker and loot screens with a win or a kill, so those are not used.
    shortcut: wins / kills / menus off until a bigger vision model or game-specific templates tell them apart."""
    ev, last = [], -1e9
    for m in marks:
        if m["dead"] >= YES:
            if m["t"] - last > DEATH_GAP:
                ev.append({"kind": "death", "t": m["t"]})
            last = m["t"]
    return ev


def apply(stories, take, marks, log=print):
    """A death lifts the story that leads to it (the fight, the "ne ne ne"); a silent death becomes a short highlight."""
    ev = moments(marks)
    ts = [s for s in stories if s["take"] == take]
    added = 0
    for e in ev:
        a, b = e["t"] - 15, e["t"] + 3
        near = [s for s in ts if s["s"] < b and a < s["e"]]
        for s in near:
            s["score"] = round(min(1.0, s["score"] + 0.15), 3)
            s["why"] = (s.get("why") or "") + " · smrt na obrazovce"
        if not near:
            s = {"id": f"{take}_v{added:03d}", "take": take, "kind": "action", "s": max(0.0, e["t"] - 12), "e": b,
                 "units": [], "heur": 0.6, "score": 0.55, "title": "Smrt", "punch": None,
                 "why": "Na obrazovce: smrt (bez řeči)", "selected": False}
            stories.append(s)
            ts.append(s)
            added += 1
    stories.sort(key=lambda s: s["s"])
    log(f"Obrazovka: {len(ev)}× smrt, {added} z nich bez řeči (nový moment).")
    return ev



HUD_YES = 1.0       # log-odds: ~73 % sure the HUD element is in the frame


def hud(p, log=print):
    """Before a HUD zoom ("náboje", "na mapu"…) the vision model checks the element is really on screen at that word:
    no zoom onto an empty corner in the lobby. Sets word["hud"] (True/False) for the selected units; vision off = False."""
    import re
    from PIL import Image
    from creative.producer import FOCUS
    st = p.state
    takes = {t["id"]: t for t in st["takes"]}
    todo = [(u, w, xy, q) for u in st["units"] if u.get("selected") for w in u["words"] if "hud" not in w
            for rx, xy, q in FOCUS if rx.search(re.sub(r"\W", "", w["w"].lower()))]
    if not todo:
        return
    log(f"Kontrola obrazu u {len(todo)} slov o HUD (mapa, náboje, životy…)")
    for u, w, xy, q in todo:
        t = takes[u["take"]]
        g = (t.get("layout") or {}).get("game") or [0, 0, 1, 1]
        x, y = g[0] + xy[0] * (g[2] - g[0]), g[1] + xy[1] * (g[3] - g[1])
        d = p.dir / "screen" / t["id"]
        d.mkdir(parents=True, exist_ok=True)
        f = media.thumbnail(t["path"], w["s"] + 0.2, str(d / f"hud_{int(w['s'] * 10):07d}.jpg"), 1280)
        lo = None
        if Path(f).exists() and ai.mmproj():
            im = Image.open(f)
            W, H = im.size
            box = (max(0, x - 0.2), max(0, y - 0.22), min(1, x + 0.2), min(1, y + 0.22))
            crop = d / "hud_q.jpg"
            im.crop((int(box[0] * W), int(box[1] * H), int(box[2] * W), int(box[3] * H))).save(crop, quality=90)
            lo = ai.see_en(str(crop), f"Is this part of an active video game match screen, showing {q}?")
        w["hud"] = lo is not None and lo >= HUD_YES


TAG_EVERY = 400.0   # the squad list (bottom-left) is read this often to learn the players' names
_ocr = None


def _read(image):
    """[(text, x, y)] centres (0–1) of the text OCR finds in a frame (rapidocr, offline)."""
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    from PIL import Image
    W, H = Image.open(image).size
    r, _ = _ocr(str(image))
    return [(t, sum(p[0] for p in b) / 4 / W, sum(p[1] for p in b) / 4 / H) for b, t, sc in (r or []) if sc > 0.8]


def _tag(t):
    import re
    return re.sub(r"[^a-z0-9_]", "", t.lower())


def tag_spot(found, name):
    """Where the player `name` stands: his floating name tag, not the squad list, an off-screen arrow at the edge or
    the kill feed. The zoom centre is a bit under the tag: the tag and the character together."""
    for t, x, y in found:
        k = _tag(t)
        if k.startswith(name[:6]) and len(k) <= len(name) + 3 and 0.12 < x < 0.88 and y < 0.75:
            return [round(x, 3), round(min(0.8, y + 0.22), 3), t.strip(" +<>")]
    return None


def people(p, log=print):
    """Talking to / about a player whose character is on screen ("Dane, čau" in the lobby): word["look"] = where he
    stands, for a zoom onto him. Names come from the squad list; the check is OCR of the frame at the word."""
    import re
    from creative.commands import _n
    st = p.state
    takes = {t["id"]: t for t in st["takes"]}
    for t in st["takes"]:
        if "players" in t:
            continue
        d = p.dir / "screen" / t["id"]
        d.mkdir(parents=True, exist_ok=True)
        names = set()
        for i in range(max(1, int(t["duration"] // TAG_EVERY))):
            f = media.thumbnail(t["path"], 30 + i * TAG_EVERY, str(d / f"squad_{i:03d}.jpg"), 1280)
            if Path(f).exists():
                names |= {_tag(x) for x, cx, cy in _read(f) if cx < 0.2 and cy > 0.72 and len(_tag(x)) >= 4
                          and " " not in x.strip() and not x.isupper()}     # "READY", "Equip A Sprite": menu, not a player
        t["players"] = sorted(names)
        log(f"Hráči v záznamu: {', '.join(t['players']) or 'nenašel jsem'}")
    todo = []
    for u in st["units"]:
        if not u.get("selected"):
            continue
        for w in u["words"]:
            k = re.sub(r"\W", "", _n(w["w"]))
            name = w["w"][:1].isupper() and next((n for n in takes[u["take"]].get("players", [])
                                                  if len(k) >= 3 and n.startswith(k[:3])), None)   # a name: "Dane", not "lekký"
            if name and "look" not in w:
                todo.append((u, w, name))
    if todo:
        log(f"Hledám na obrazovce hráče, o kterých je řeč ({len(todo)}×)")
    for u, w, name in todo:
        t = takes[u["take"]]
        f = media.thumbnail(t["path"], w["s"] + 0.2, str(p.dir / "screen" / t["id"] / f"who_{int(w['s'] * 10):07d}.jpg"), 1280)
        w["look"] = (tag_spot(_read(f), name) or False) if Path(f).exists() else False


if __name__ == "__main__":
    M = lambda t, **k: {"t": t, "win": -5, "kill": -5, "dead": k.get("dead", -5), "menu": -5}
    marks = [M(0), M(100, dead=4), M(105, dead=4), M(140, dead=4), M(300), M(400, dead=6)]
    assert [e["t"] for e in moments(marks)] == [100, 400], moments(marks)
    st = [{"id": "s0", "take": "t", "kind": "talk", "s": 80, "e": 101, "score": 0.5}]
    apply(st, "t", marks, log=lambda *a: None)
    assert st[0]["score"] == 0.65 and any(s.get("title") == "Smrt" for s in st), st
    print("screen ok")
    F = [("LokiFr_", 0.07, 0.78), ("danhernisvetcz", 0.07, 0.81), ("< danhernisvetcz", 0.06, 0.29),
         ("CEDY knocked out danhernisvetcz(7) with the Last Gasp Pistol", 0.17, 0.59), ("+danhernisvetcz", 0.94, 0.67)]
    assert tag_spot(F, "danhernisvetcz") is None                # squad list, edge arrow, kill feed: he is not on screen
    assert tag_spot(F + [("danhernisvetcz", 0.67, 0.2)], "danhernisvetcz") == [0.67, 0.42, "danhernisvetcz"]   # lobby: tag above him
    print("people ok")
