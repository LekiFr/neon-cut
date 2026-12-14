"""Where memes go and for how long.

Before: memes went in time order, so a weak meme early on blocked a stronger one 30 s later.
Now: the strongest moments first; spacing is kept around each one; a very strong moment may come closer to the
previous meme (a peak of the video); the same meme not twice within 3 minutes. The length follows the pause the
player leaves after the punchline (a meme never talks over him) and what the user taught (learned length / shift).
"""
PEAK = 8.0               # meme strength of a real peak (style gates are 4.3 / 5.5 / 8.0)
SAME_MEME_S = 180.0


def plan_memes(f):
    """facts: {cands: [{id, t, strength, fit, gap, meme}], gap (s), shift (s), mlen (s|None)}
    plan: {memes: [{id, t, dur, why}], log: [lines]}"""
    gap, shift, mlen = f.get("gap", 40.0), f.get("shift", 0.0), f.get("mlen")
    taken, log = [], []
    for c in sorted(f["cands"], key=lambda c: -(c.get("strength", 5.0) + 4 * c.get("fit", 0.5))):
        if c["t"] < 3:
            continue
        near = next((x for x in taken if abs(x["t"] - c["t"]) < gap * (0.6 if max(x["s"], c.get("strength", 0)) >= PEAK else 1.0)), None)
        if near:
            log.append(f"{c['t']:.0f} s: bez memu, {abs(near['t'] - c['t']):.0f} s od silnějšího")
            continue
        if any(x["meme"] == c["meme"] and abs(x["t"] - c["t"]) < SAME_MEME_S for x in taken):
            continue
        pause = c.get("gap", 1.0)
        if mlen:
            dur, how = max(1.3, min(3.0, mlen)), "délka naučená z tvých úprav"
        else:
            dur = max(1.6, min(2.6 if pause > 2.5 else 2.2, pause + 0.4))   # under 1.6 s a picture is not read
            how = "dlouhá pauza po pointě" if pause > 2.5 else "krátká pauza, nemluví přes hráče"
        peak = "vrchol" if c.get("strength", 0) >= PEAK else "silný moment"
        taken.append({"id": c["id"], "t": round(c["t"] + shift, 3), "dur": round(dur, 2), "meme": c["meme"], "s": c.get("strength", 0),
                      "why": f"{peak} (síla {c.get('strength', 0):.1f}, sedí {c.get('fit', 0):.2f}), {how}"})
    taken.sort(key=lambda x: x["t"])
    return {"memes": [{k: x[k] for k in ("id", "t", "dur", "why")} for x in taken], "log": log}


if __name__ == "__main__":       # self-check
    C = lambda i, t, s, fit=0.6, m=None, g=1.0: dict(id=i, t=t, strength=s, fit=fit, gap=g, meme=m or i)
    p = plan_memes({"gap": 40, "shift": 0.0, "mlen": None, "cands": [
        C("weak_early", 10, 4.5), C("strong", 30, 7.0), C("peak", 55, 9.0, g=3.0), C("late", 120, 6.0),
        C("dup", 170, 6.0, m="late"), C("start", 1, 9.0)]})
    ids = [m["id"] for m in p["memes"]]
    assert ids == ["strong", "peak", "late"], ids          # strong beats the earlier weak one, peak may be 25 s close
    assert p["memes"][1]["dur"] == 2.6 and p["memes"][0]["dur"] == 1.6
    assert plan_memes({"gap": 40, "shift": -0.5, "mlen": 2.0, "cands": [C("a", 20, 6)]})["memes"][0] == \
        {"id": "a", "t": 19.5, "dur": 2.0, "why": "silný moment (síla 6.0, sedí 0.60), délka naučená z tvých úprav"}
    print("memes ok")
