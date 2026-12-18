"""Kritik: a second opinion on the stories, from the local AI, so the cut needs no human to catch the classic mistakes.
Asked once per story in the analysis (cached; reselect uses what is stored in story["critic"]):
  private – private life, not the game (the after-party, drinking, school…): out of the video
  promise – "I'll rate this skin now": then the stories within PROMISE_IN s are asked if they are the payoff
  plan    – the intro tells what the video will be about: it stays
Log-odds (ai.yes); the thresholds are set on the Fortnite recording of 16. 12. (see analyza/critic_eval.py)."""
from . import ai

# E4B ("smart"): on the Fortnite of 16. 12. private talk 0.09–0.59 vs ≤ 0.10 elsewhere, plan 2.9 vs ≤ −0.2, the rate's
# payoff the only one found. E2B could not tell private talk at all (−11), so the critic runs on the smart model.
PRIVATE_YES, PROMISE_YES, PAYOFF_YES, PLAN_YES = 0.3, 1.5, 1.0, 1.5
DULL_LO, DULL_HI, DULL_W = -3.0, -1.0, 0.08   # 'dull' is a ranking, not a verdict (SMii7Y: logistics −1.6…−0.9, action
                                              # and reactions −3.9…−3.5): a small minus, never a cut
PRIVATE_NEAR = 60.0
CTX_YES = 1.5
FUN_W = 0.06            # SMii7Y: 'Police finish? Holy shit, bro!' +3.8, puzzles −3.9, but the outro gag −3.4: a tip, not a verdict     # private talk is a conversation: two neighbouring stories, one alone is no proof
PROMISE_IN, PLAN_IN, MIN_SCORE = 180.0, 600.0, 0.3
Q_PRIVATE = ("Je tento úsek hlavně soukromá řeč mimo hru (večírek, alkohol, škola, práce, rodina, vztahy, zdraví), "
             "kterou by youtuber do herního videa nedal?")
Q_PROMISE = "Ohlašuje hráč v tomto úseku, že hned potom něco udělá nebo ukáže (třeba hodnocení skinu, test, výzvu)?"
Q_PLAN = "Říká tu hráč divákům, o čem bude dnešní video (plán dílu, co nás čeká)?"
Q_DULL = ("Je tento úsek hlavně řešení hry (kam jít, co kam dát, jaký předmět hledat, co zmáčknout) bez vtipu, "
          "napětí nebo silné reakce, takže by diváka, který hru nezná, nudil?")
Q_FUN = "Je tento úsek pro diváka gaming videa opravdu vtipný nebo napínavý (pointa, silná reakce, překvapení)?"
Q_CTX = ("Úsek A je v záznamu těsně před úsekem B. Navazuje B na něco z A tak, že by divák bez A nepochopil, "
         "o čem B je (zmíněný předmět, otázka, situace)?")
CTX_IN = 120.0          # A at most this long before B
Q_PAYOFF = "Je úsek B splněním toho, co hráč ohlásil v úseku A (B je to slíbené hodnocení, test, výzva…)?"


def _t(s, n=700, end=False):
    t = s.get("text") or ""
    return t[-n:] if end else t[:n]


def review(stories, log=print):
    """Fills story["critic"] = {private, promise, plan, payoff_of}; stories already reviewed are skipped."""
    todo = [s for s in stories if "critic" not in s and s["score"] >= MIN_SCORE and s.get("kind") == "talk"]
    if todo:
        log(f"Kritik: posuzuji {len(todo)} příběhů (soukromé řeči, sliby, plán videa)")
    talk = sorted([s for s in stories if s.get("kind") == "talk"], key=lambda s: s["score"])
    med = talk[len(talk) // 2]["score"] if talk else 0
    fresh = {id(s) for s in todo}
    # Speed: every question with the same story text in a row (private, plan, dull, fun), the other texts after it –
    # the AI keeps the text read (KV cache) and reads only the new question. Same prompts → same answers and cache.
    for s in stories:
        new = id(s) in fresh
        if not new and "critic" not in s:
            continue
        c = s.setdefault("critic", {})
        ctx = f"Úsek hrubého záznamu: {_t(s)}"
        if new:
            c["private"] = round(ai.yes(ctx, Q_PRIVATE), 2)
            if s["s"] - min(x["s"] for x in stories if x["take"] == s["take"]) <= PLAN_IN:
                c["plan"] = round(ai.yes(ctx, Q_PLAN), 2)
        if "dull" not in c and s["score"] >= MIN_SCORE and s.get("kind") == "talk":   # older analyses too (newer question)
            c["dull"] = round(ai.yes(ctx, Q_DULL), 2)
        better = s.get("kind") == "talk" and s["score"] >= med   # the bigger model's own view of the better half
        if better and "fun" not in c:
            c["fun"] = round(ai.yes(ctx, Q_FUN), 2)
        if new:
            c["promise"] = round(ai.yes(f"Úsek hrubého záznamu (konec): {_t(s, 500, end=True)}", Q_PROMISE), 2)
        if better and "needs" not in c:
            prev = max((x for x in stories if x["take"] == s["take"] and x["e"] <= s["s"] and s["s"] - x["e"] <= CTX_IN),
                       key=lambda x: x["e"], default=None)
            c["needs"] = None
            if prev:
                lo = ai.yes(f"Úsek A: {_t(prev, 400, end=True)}\n\nÚsek B: {_t(s, 400)}", Q_CTX)
                c["needs_lo"] = round(lo, 2)
                if lo >= CTX_YES:
                    c["needs"] = prev["id"]
    for s in todo:
        if s["critic"]["promise"] < PROMISE_YES:
            continue
        nxt = [x for x in stories if x["take"] == s["take"] and s["e"] <= x["s"] <= s["e"] + PROMISE_IN and x is not s][:3]
        for x in nxt:
            lo = ai.yes(f"Úsek A (konec): {_t(s, 400, end=True)}\n\nÚsek B: {_t(x, 500)}", Q_PAYOFF)
            if lo >= PAYOFF_YES:
                x.setdefault("critic", {})["payoff_of"] = s["id"]
    for s in stories:
        s.setdefault("critic", {})


def private_ids(stories):
    """Private talk: a story the critic flags whose neighbour (within PRIVATE_NEAR s) it flags too.
    shortcut: calibrated on one recording, the margin is small (0.3); keyword rules in creative/commands.py back it up."""
    f = [s for s in stories if s.get("critic", {}).get("private", -99) >= PRIVATE_YES]
    return {s["id"] for s in f for x in f if x is not s and x["take"] == s["take"]
            and min(abs(x["s"] - s["e"]), abs(s["s"] - x["e"])) <= PRIVATE_NEAR}


def dull_minus(s):
    v = s.get("critic", {}).get("dull")
    return 0.0 if v is None else round(DULL_W * min(1.0, max(0.0, (v - DULL_LO) / (DULL_HI - DULL_LO))), 3)


def fun_plus(s):
    v = s.get("critic", {}).get("fun")
    return 0.0 if v is None else round(FUN_W * max(-1.0, min(1.0, v / 3)), 3)


def plan(s):
    return s.get("critic", {}).get("plan", -99) >= PLAN_YES


if __name__ == "__main__":
    S = lambda i, s, e, pv: {"id": i, "take": "t", "s": s, "e": e, "critic": {"private": pv}}
    st = [S("a", 0, 20, 0.5), S("b", 30, 50, 0.4), S("c", 300, 320, 0.9), S("d", 400, 420, -3)]
    assert private_ids(st) == {"a", "b"}, private_ids(st)          # c alone is no proof
    assert fun_plus({"critic": {"fun": 3.8}}) == FUN_W and fun_plus({"critic": {"fun": -1.5}}) == -FUN_W / 2 and fun_plus({}) == 0
    assert dull_minus({"critic": {"dull": -0.9}}) == DULL_W and dull_minus({"critic": {"dull": -3.9}}) == 0 and dull_minus({}) == 0
    print("critic ok")
