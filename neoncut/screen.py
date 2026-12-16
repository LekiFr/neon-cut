"""What happens ON SCREEN, not only in the talk: a win, a kill, a death, a menu / lobby. One frame every 5 s, asked
the vision model four yes/no questions (the image is encoded once, the questions reuse it).
A silent win or kill becomes a highlight; a story spent in the lobby / menus loses rank."""
import json
from pathlib import Path

from . import ai, media

EVERY = 5.0
Q = {"win": "Is a victory / win screen shown (e.g. VICTORY ROYALE, #1, YOU WIN)?",
     "kill": "Does the screen show that the player just eliminated or knocked down an enemy (e.g. ELIMINATED, KNOCKED, a kill popup)?",
     "dead": "Is the player dead, eliminated or spectating someone else (e.g. YOU PLACED, ELIMINATED BY, SPECTATING)?",
     "menu": "Is this a menu, lobby, locker, loading screen or a waiting screen instead of active gameplay?"}
YES = 1.5           # log-odds: ~82 % sure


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
        r = {"t": round(i * EVERY, 1)}
        for k, q in Q.items():
            r[k] = round(ai.see_en(str(f), q) or 0.0, 2)
        out.append(r)
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


def moments(marks):
    """Wins and kills as moments (neighbouring frames merged), and the menu frames' times."""
    ev = []
    for k in ("win", "kill"):
        for m in marks:
            if m[k] >= YES and m["dead"] < YES and m["menu"] < YES:
                if ev and ev[-1]["kind"] == k and m["t"] - ev[-1]["t"] <= 2 * EVERY:
                    continue
                ev.append({"kind": k, "t": m["t"]})
    menu = [m["t"] for m in marks if m["menu"] >= YES]
    return sorted(ev, key=lambda e: e["t"]), menu


def apply(stories, take, marks, log=print):
    """A win / kill lifts the story around it, or becomes a gameplay highlight if nobody talked; menu time drags down."""
    ev, menu = moments(marks)
    ts = [s for s in stories if s["take"] == take]
    added = 0
    for e in ev:
        a, b = (e["t"] - 25, e["t"] + 6) if e["kind"] == "win" else (e["t"] - 10, e["t"] + 3)
        near = [s for s in ts if s["s"] < b and a < s["e"]]
        boost = 0.3 if e["kind"] == "win" else 0.12
        for s in near:
            s["score"] = round(min(1.0, s["score"] + boost), 3)
            s["why"] = (s.get("why") or "") + (" · výhra na obrazovce" if e["kind"] == "win" else " · eliminace na obrazovce")
        if not near:
            s = {"id": f"{take}_v{added:03d}", "take": take, "kind": "action", "s": max(0.0, a), "e": b, "units": [],
                 "heur": 0.8, "score": 0.85 if e["kind"] == "win" else 0.6, "title": "Výhra" if e["kind"] == "win" else "Eliminace",
                 "punch": None, "why": "Na obrazovce: " + ("výhra" if e["kind"] == "win" else "eliminace") + " (bez řeči)",
                 "selected": False}
            stories.append(s)
            ts.append(s)
            added += 1
    slow = 0
    for s in ts:
        inside = [t for t in menu if s["s"] <= t <= s["e"]]
        n = max(1, int((s["e"] - s["s"]) / EVERY))
        if s["kind"] == "talk" and len(inside) / n >= 0.7:
            s["score"] = round(s["score"] * 0.7, 3)
            s["why"] = (s.get("why") or "") + " · většinou menu / lobby"
            slow += 1
    stories.sort(key=lambda s: s["s"])
    log(f"Obrazovka: {sum(e['kind'] == 'win' for e in ev)}× výhra, {sum(e['kind'] == 'kill' for e in ev)}× eliminace, "
        f"{added} nových momentů bez řeči, {slow} příběhů hlavně v menu.")
    return ev


if __name__ == "__main__":
    M = lambda t, **k: {"t": t, "win": k.get("win", -5), "kill": k.get("kill", -5), "dead": k.get("dead", -5), "menu": k.get("menu", -5)}
    marks = [M(0, menu=4), M(5, menu=4), M(10, menu=4), M(100, kill=3), M(105, kill=3), M(300, win=6)]
    ev, menu = moments(marks)
    assert [e["kind"] for e in ev] == ["kill", "win"] and menu == [0, 5, 10], ev
    st = [{"id": "s0", "take": "t", "kind": "talk", "s": 0, "e": 12, "score": 0.5},
          {"id": "s1", "take": "t", "kind": "talk", "s": 280, "e": 302, "score": 0.5}]
    apply(st, "t", marks, log=lambda *a: None)
    by = {s["id"]: s for s in st}
    assert by["s0"]["score"] == 0.35 and by["s1"]["score"] == 0.8 and any(s.get("title") == "Eliminace" for s in st), st
    print("screen ok")
