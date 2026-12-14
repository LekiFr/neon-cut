"""Which stories make the video – the way an editor builds it, not only "the best N".

1. The best stories up to the target length (as before).
2. Strong start: the first 90 s of the video decide if a viewer stays – weak stories before the first strong one go.
3. No dead stretch: 2 minutes of the video in a row that are all weak lose their weakest story.
4. Strong ending: the video does not fade out on a weak story.
Every story that leaves is replaced by the best one not yet used (if it fits). The teaser comes from later in
the video, so it does not repeat what the viewer sees in the first minutes anyway.
"""
KEEP_RATIO = 0.78        # measured in NEON CUT: the cut keeps ~77 % of a story's raw time
MIN_RANK = 0.35          # weaker stories never make the video
REFILL_RANK = 0.45       # a replacement must be better than "just ok", or it only moves the problem
STRONG = 0.55
OPEN_S, DEAD_S, DEAD_RANK, END_RANK = 90.0, 120.0, 0.42, 0.5
MAX_DROPS = 25


def rank(s):
    return s["score"] + 0.25 * bool(s.get("premise") and s["s"] < 240)


def plan_stories(f):
    """facts: {stories: [{id, kind, s, e, score, premise, punch}], target (s, 0 = auto), keep, cold_open}
    plan: {selected: [ids], hook: id|None, why: {id: reason}, log: [lines]}"""
    st = {s["id"]: dict(s, rank=rank(s), d=(s["e"] - s["s"]) * KEEP_RATIO) for s in f["stories"]}
    total = sum(s["e"] - s["s"] for s in st.values())
    target = f.get("target") or min(1200.0, max(150.0, total * f.get("keep", 0.3)))
    limit = target * 1.08
    why, log, out = {}, [], set()
    sel = set()
    used = 0.0
    for s in sorted(st.values(), key=lambda s: -s["rank"]):
        if s["rank"] >= MIN_RANK and used + s["d"] <= limit:
            sel.add(s["id"])
            used += s["d"]
            why[s["id"]] = f"silný příběh ({s['rank']:.2f})" if s["rank"] >= STRONG else f"doplnění délky ({s['rank']:.2f})"

    def order():
        return sorted((st[i] for i in sel), key=lambda s: s["s"])

    def drop(s, reason):
        nonlocal used
        sel.discard(s["id"])
        out.add(s["id"])
        used -= s["d"]
        why[s["id"]] = "vyřazeno: " + reason
        log.append(f"Vyřazeno ({reason}): {s.get('title') or s['id']}")
        for c in sorted(st.values(), key=lambda c: -c["rank"]):          # the best unused story that fits
            if c["id"] not in sel and c["id"] not in out and c["rank"] >= REFILL_RANK and used + c["d"] <= limit:
                sel.add(c["id"])
                used += c["d"]
                why[c["id"]] = f"náhrada za slabé místo ({c['rank']:.2f})"
                log.append(f"Náhrada: {c.get('title') or c['id']}")
                break

    for _ in range(MAX_DROPS):
        xs = order()
        if len(xs) < 3:
            break
        t, pos = 0.0, []
        for s in xs:
            pos.append(t)
            t += s["d"]
        opening = [s for s, p in zip(xs, pos) if p < OPEN_S]
        if max(s["rank"] for s in opening) < STRONG and sum(1 for i in out if why[i].endswith("slabý začátek")) < 4:
            drop(min(opening, key=lambda s: s["rank"]), "slabý začátek")
            continue
        dead = None
        for i, p in enumerate(pos):                     # windows of DEAD_S starting at every story
            w = [s for s, q in zip(xs[i:], pos[i:]) if q < p + DEAD_S]
            if sum(s["d"] for s in w) >= DEAD_S * 0.8 and \
                    sum(s["rank"] * s["d"] for s in w) / sum(s["d"] for s in w) < DEAD_RANK:
                dead = w
                break
        if dead:
            drop(min(dead, key=lambda s: s["rank"]), "hluché místo")
            continue
        if xs[-1]["rank"] < END_RANK and sum(1 for i in out if why[i].endswith("slabý konec")) < 3:
            drop(xs[-1], "slabý konec")
            continue
        break
    hook = None
    if f.get("cold_open"):
        xs = order()
        t, late = 0.0, []
        for s in xs:
            if t > 180 and s["kind"] == "talk" and s.get("punch") and s["score"] >= STRONG:
                late.append(s)
            t += s["d"]
        cands = late or [s for s in xs if s["kind"] == "talk" and s.get("punch") and s["score"] >= STRONG]
        if cands:
            hook = max(cands, key=lambda s: s["score"])["id"]
            why[hook] += " · teaser na začátek"
    return {"selected": [s["id"] for s in order()], "hook": hook, "why": why, "log": log,
            "minutes": round(used / 60, 1)}


if __name__ == "__main__":       # self-check
    def S(i, a, dur, sc, **k):
        return dict(id=i, kind="talk", s=a, e=a + dur, score=sc, punch=True, title=i, **k)
    facts = {"target": 300, "keep": 0.3, "cold_open": True, "stories": [
        S("weak_open", 0, 60, 0.40), S("ok1", 100, 60, 0.50), S("great", 200, 60, 0.80),
        S("dull1", 300, 70, 0.36), S("dull2", 400, 70, 0.37), S("good", 500, 60, 0.70),
        S("spare", 600, 60, 0.60), S("weak_end", 700, 60, 0.38), S("best", 800, 60, 0.85)]}
    p = plan_stories(facts)
    assert "weak_open" not in p["selected"] and "great" in p["selected"], p
    assert p["selected"][-1] != "weak_end" and "best" in p["selected"], p
    assert p["hook"] and p["hook"] != p["selected"][0], p
    assert all(i in p["why"] for i in p["selected"])
    print("stories ok", p["selected"], p["hook"])
