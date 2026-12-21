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
AUTO_TOP = 0.17          # automatic length: only the recording's best 17 % of stories, no filler to reach 20 min
                         # (SMii7Y 1 h 44 → 14.4 min: its strong moments in, logistics out; 15 % lost two, 20 % = 17 min)
HOOK_WORDS = 6           # a teaser needs a line with context, not a bare "Oh my gosh."


def rank(s):
    return s["score"] + 0.25 * bool(s.get("premise") and s["s"] < 240)


def plan_stories(f):
    """facts: {stories: [{id, kind, s, e, score, premise, punch}], target (s, 0 = auto), keep, cold_open}
    plan: {selected: [ids], hook: id|None, why: {id: reason}, log: [lines]}"""
    st = {s["id"]: dict(s, rank=rank(s), d=(s["e"] - s["s"]) * KEEP_RATIO) for s in f["stories"]}
    total = sum(s["e"] - s["s"] for s in st.values())
    target = f.get("target") or min(1200.0, max(150.0, total * f.get("keep", 0.3)))
    limit = target * 1.08
    ranks = sorted(s["rank"] for s in st.values() if not s.get("must"))     # the skeleton's 1.0 must not raise the bar
    floor = max(MIN_RANK, ranks[int(len(ranks) * (1 - (f.get("auto_top") or AUTO_TOP)))]) if not f.get("target") and len(ranks) >= 20 else MIN_RANK
    why, log, out = {}, [], set()
    sel = set()
    used = 0.0
    for s in sorted(st.values(), key=lambda s: -s["rank"]):
        if s.get("must"):                               # kept for a reason (goodbye, context, plan): outside the length
            sel.add(s["id"])
            why[s["id"]] = "musí zůstat"
        elif s["rank"] >= floor and used + s["d"] <= limit:
            sel.add(s["id"])
            used += s["d"]
            why[s["id"]] = f"silný příběh ({s['rank']:.2f})" if s["rank"] >= STRONG else f"doplnění délky ({s['rank']:.2f})"

    def order():
        return sorted((st[i] for i in sel), key=lambda s: s["s"])

    def drop(s, reason):
        nonlocal used
        sel.discard(s["id"])
        out.add(s["id"])
        used -= 0 if s.get("must") else s["d"]
        why[s["id"]] = "vyřazeno: " + reason
        log.append(f"Vyřazeno ({reason}): {s.get('title') or s['id']}")
        for c in sorted(st.values(), key=lambda c: -c["rank"]):          # the best unused story that fits
            if c["id"] not in sel and c["id"] not in out and c["rank"] >= max(REFILL_RANK, floor) and used + c["d"] <= limit:
                sel.add(c["id"])
                used += c["d"]
                why[c["id"]] = f"náhrada za slabé místo ({c['rank']:.2f})"
                log.append(f"Náhrada: {c.get('title') or c['id']}")
                break

    weak = lambda s: 9.0 if s.get("must") else s["rank"]     # a story kept for a reason is never the one to go
    for _ in range(MAX_DROPS):
        xs = order()
        if len(xs) < 3:
            break
        t, pos = 0.0, []
        for s in xs:
            pos.append(t)
            t += s["d"]
        opening = [s for s, p in zip(xs, pos) if p < OPEN_S]
        if max(s["rank"] for s in opening) < STRONG and sum(1 for i in out if why[i].endswith("slabý začátek")) < 4 \
                and any(not s.get("must") for s in opening):
            drop(min(opening, key=weak), "slabý začátek")
            continue
        dead = None
        for i, p in enumerate(pos):                     # windows of DEAD_S starting at every story
            w = [s for s, q in zip(xs[i:], pos[i:]) if q < p + DEAD_S]
            if sum(s["d"] for s in w) >= DEAD_S * 0.8 and \
                    sum(s["rank"] * s["d"] for s in w) / sum(s["d"] for s in w) < DEAD_RANK:
                dead = w
                break
        if dead:
            drop(min(dead, key=weak), "hluché místo")
            continue
        if xs[-1]["rank"] < END_RANK and not xs[-1].get("must") and sum(1 for i in out if why[i].endswith("slabý konec")) < 3:
            drop(xs[-1], "slabý konec")
            continue
        break
    hook = None
    hs = lambda s: s.get("hook_score", s["score"])        # its own worth, not the 1.0 of a story kept for context
    if f.get("cold_open"):
        xs = order()
        t, late = 0.0, []
        for s in xs:
            if t > 180 and s["kind"] == "talk" and s.get("punch") and hs(s) >= STRONG and s.get("hook_words", 99) >= HOOK_WORDS:
                late.append(s)
            t += s["d"]
        cands = late or [s for s in xs if s["kind"] == "talk" and s.get("punch") and hs(s) >= STRONG
                         and s.get("hook_words", 99) >= HOOK_WORDS]
        if cands:
            hook = max(cands, key=hs)["id"]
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
    q = plan_stories(dict(facts, stories=[dict(s, hook_words=3) if s["id"] == "best" else s for s in facts["stories"]]))
    assert q["hook"] != "best", q                         # "Oh my gosh." alone is no teaser
    w = plan_stories(dict(facts, stories=[dict(s, score=1.0, hook_score=0.4) if s["id"] == "good" else s for s in facts["stories"]]))
    assert w["hook"] != "good", w                         # kept only for context: not the teaser
    many = {"target": 0, "keep": 0.3, "cold_open": False,
            "stories": [S(f"s{i}", i * 100, 60, 0.5 + i / 100) for i in range(40)]}
    r = plan_stories(many)
    assert len(r["selected"]) <= 7 and "s39" in r["selected"] and "s20" not in r["selected"], r["selected"]   # auto: best 15 %
    m = plan_stories(dict(many, stories=many["stories"] + [S("bye", 9000, 30, 0.3, must=True)]))
    assert "bye" in m["selected"] and set(r["selected"]) <= set(m["selected"]), m["selected"]   # outside the length
    print("stories ok", p["selected"], p["hook"])
