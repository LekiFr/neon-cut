"""Proč? Before the video is done the producer asks itself, for every intervention, why it is there and what it helps.
An answer must point at something real in the recording: a word said, a hit in the sound, the punchline a meme reacts
to, the mood of the block a track plays under. No such answer, or one that says it would not help: it is taken out.
Every answer (yes and no) is written to the talk, so the user sees why each zoom, shake, meme, sound and track is there.

Questions (draft `d` as in protocol.py; times in the video unless said otherwise):
  zoom     – which word does it stress?        a word starts within ZOOM_WORD s of the zoom, else out
  HUD zoom – is the thing really on screen?     the word was checked by vision (word["hud"]), else out
  shake    – what hit does it carry?            a loud hit; in talk only next to a punchline or a very loud one,
                                                never under a meme (two effects fight)
  meme     – what does it react to, why this long?   the decision's own reason, else out; a still picture that runs
                                                over the next words by more than LINGER s is shortened to that
  sound    – why this sound?                    its reason (event / rule / meme), else out
  cut      – why does the shot end here?        not inside a word (reported: the cut point is chosen earlier)
"""
ZOOM_WORD = 0.35          # a punch-in lands on the stressed word (it starts 0.04 s before the word)
SHAKE_NEAR = 1.5          # in talk a shake needs a punchline this near…
SHAKE_LOUD = 10.0         # …or a hit this strong (shake amplitude, 6–18)
LINGER = 1.0              # a still meme may stay this long over new words, then it hides them
MEME_MIN = 1.5            # shorter than this a picture can't be read


def _word_near(c, src, span):
    return next((w for w in c["words"] if abs(w["s"] - src) <= span and c["src_in"] <= w["s"] < c["src_out"]), None)


def review(d, talk, fps):
    """Asks every intervention why; removes the ones without a reason. Returns {kept, removed, shortened}."""
    out = {"kept": 0, "removed": 0, "shortened": 0}
    n = [0]

    def ask(op, t, question, answer, ok):
        n[0] += 1
        talk.items.append({"id": f"why{n[0]:04d}", "op": "proč", "t": round(t, 3), "revisions": 0,
                           "status": "done" if ok else "dropped",
                           "talk": [["producent", f"Proč {question}?"], ["producent", answer + ("" if ok else " → nedělám.")]],
                           "final": {"op": op, "t0": round(t, 3), "why": answer}})
        out["kept" if ok else "removed"] += 1
        return ok

    def mmss(t):
        return f"{int(t // 60)}:{t % 60:04.1f}"

    done = {}
    for x in talk.items:
        if x.get("status") == "done" and x["op"] in ("meme", "vmeme", "person", "fxmeme", "sfx", "music", "mdrop"):
            done.setdefault(x["op"], []).append(x["final"])
    keep = []
    for o in d.overlays:
        rec = next((f for f in done.get(o["kind"], []) if f.get("why") and abs(f["t0"] - o["t0"]) < 2.0), None)
        if not ask(o["kind"], o["t0"], f"{o['title']} v {mmss(o['t0'])}",
                   rec["why"] if rec else "nevím, na co reaguje", bool(rec)):
            continue
        if o["kind"] in ("meme", "person"):
            nxt = d.next_speech(o["t0"])
            end = max(o["t0"] + MEME_MIN, nxt + LINGER)
            if o["t1"] > end + 0.05:
                ask(o["kind"], o["t0"], f"{o['title']} takhle dlouhý ({o['t1'] - o['t0']:.1f} s)",
                    f"hráč mluví dál v {mmss(nxt)}, déle by mu překryl řeč – zkracuji na {end - o['t0']:.1f} s", True)
                o["t1"] = round(end, 3)
                out["shortened"] += 1
        keep.append(o)
    d.overlays[:] = keep
    vm = {o["t0"] for o in d.overlays if o["kind"] == "vmeme"}
    d.sfx[:] = [e for e in d.sfx if e["kind"] != "vmeme" or e["t"] in vm]     # a removed video meme takes its sound along
    keep = []
    for e in d.sfx:
        why = e.get("why") or ""
        if ask("zvuk", e["t"], f"zvuk {e.get('name') or e['kind']} v {mmss(e['t'])}", why or "nemá důvod", bool(why)):
            keep.append(e)
    d.sfx[:] = keep
    covered = [(o["t0"], o["t1"]) for o in d.overlays]
    for c in d.clips:
        m, t0 = c.get("motion") or {}, c["start"] / fps
        src = lambda rel: c["src_in"] + rel * c["speed"]
        keep = []
        for p in m.get("punch", []):
            w = _word_near(c, src(p["t"] + 0.04), ZOOM_WORD)
            t = t0 + p["t"]
            if ask("zoom", t, f"zoom v {mmss(t)}", f"důraz na „{w['w']}“" if w else "není tu žádné slovo, které by zdůraznil", w):
                keep.append(p)
        m["punch"] = keep
        keep = []
        for f in m.get("focus", []):
            w = _word_near(c, src(f["t"]), 0.05)
            t = t0 + f["t"]
            ok = bool(w and (w.get("hud") or w.get("look")))
            if ask("zoom HUD", t, f"zoom v {mmss(t)} na " + ("hráče" if w and w.get("look") else "HUD"),
                   (f"mluví s/o „{w['w']}“ a jeho postava je vidět" if w.get("look") else
                    f"mluví o „{w['w']}“ a AI to vidí na obrazovce") if ok else "na obrazovce to není", ok):
                keep.append(f)
        if "focus" in m:
            m["focus"] = keep
        keep = []
        for s in m.get("shake", []):
            t = t0 + s["t"]
            under = any(a <= t <= b for a, b in covered)
            near = any(abs(p["t"] - s["t"]) <= SHAKE_NEAR for p in m["punch"])
            talky = c["kind"] in ("talk", "hook") and not near and s["a"] < SHAKE_LOUD
            ok = not under and not talky
            if ask("otřes", t, f"otřes v {mmss(t)}",
                   "pod memem – dva efekty by se praly" if under else
                   "jen hlasitější místo v řeči, žádná pointa ani rána" if talky else
                   f"rána / výkřik (síla {s['a']:.0f})" + (" u pointy" if near else ""), ok):
                keep.append(s)
        if "shake" in m:
            m["shake"] = keep

    for m in d.music:
        ask("hudba", m["start"], f"hudba {m['name']} {mmss(m['start'])}–{mmss(m['end'])}",
            f"blok má náladu {m.get('mood')}, skladba ji má taky", True)
    mid = 0
    for c in d.clips:
        w = next((w for w in c["words"] if w["s"] < c["src_out"] - 0.05 < w["e"] - 0.08), None)
        mid += bool(w)
    if mid:
        d.log(f"Proč? {mid} záběrů končí uvnitř slova – zkontroluj ve Střižně.")
    d.log(f"Proč? {out['kept']} zásahů zdůvodněno, {out['removed']} bez dobrého důvodu vypuštěno, {out['shortened']} memů zkráceno.")
    return out


if __name__ == "__main__":
    from creative.protocol import Talk

    class D:
        def __init__(self):
            w = lambda t, s: {"w": t, "s": s, "e": s + 0.4}
            self.clips = [{"start": 0, "src_in": 100.0, "src_out": 110.0, "speed": 1.0, "kind": "talk",
                           "words": [w("kurva", 101.0), {"w": "náboje", "s": 103.0, "e": 103.5, "hud": False}, w("dál", 106.0)],
                           "motion": {"punch": [{"t": 0.96}, {"t": 4.5}], "focus": [{"t": 3.0}],
                                      "shake": [{"t": 1.0, "a": 7}, {"t": 8.0, "a": 7}, {"t": 9.0, "a": 16}]}}]
            self.overlays = [{"kind": "meme", "t0": 1.5, "t1": 9.0, "title": "Bruh"}, {"kind": "meme", "t0": 8.5, "t1": 9.5, "title": "X"}]
            self.sfx = [{"kind": "event", "t": 1.0, "why": "smrt"}, {"kind": "event", "t": 2.0, "why": ""}]
            self.music, self.logs = [], []

        def next_speech(self, t):
            return 6.0 if t < 6 else 99

        def log(self, s):
            self.logs.append(s)

    d, tk = D(), Talk("p")
    tk.items.append({"op": "meme", "status": "done", "final": {"op": "meme", "t0": 1.5, "why": "pointa „kurva“"}})
    r = review(d, tk, 30)
    m = d.clips[0]["motion"]
    assert [p["t"] for p in m["punch"]] == [0.96], m          # 4.5 s: no word there
    assert m["focus"] == [], m                                # vision did not see the ammo
    assert [s["t"] for s in m["shake"]] == [1.0, 9.0], m      # 8.0: loud talk only; 1.0 next to the punchline; 9.0 very loud
    assert [o["title"] for o in d.overlays] == ["Bruh"] and d.overlays[0]["t1"] == 7.0, d.overlays   # X: no reason; Bruh shortened
    assert [e["why"] for e in d.sfx] == ["smrt"]
    assert r == {"kept": 6, "removed": 5, "shortened": 1}, r
    print("why ok")
