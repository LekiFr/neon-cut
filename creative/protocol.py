"""How the producer and the editor agree on each decision – structured, logged, and never endless.

Decision (producer → editor), one per meme / picture / effect meme / sound / music track:
    {"project", "id": "d0042", "rev": 0, "op": "meme|vmeme|person|fxmeme|sfx|music",
     "t0", "t1" (s in the video), "min_dur" (shortest the producer accepts), "clip" (clip id the moment is in),
     "asset": {"id", "path", "title", "avoid": [titles the user banned]}, "intensity", "volume_db", "priority",
     "why", "status": proposed|done|dropped|unresolved}
Report (editor → producer):
    {"decision", "rev", "ok", "code": speech_overlap|asset_missing|bad_time|overlap|impossible, "detail",
     "suggest": {"t0": …}, "fit": {"t0", "t1", "asset"} when ok}
The producer answers a failed report with a revised decision or gives it up ("no effect" is always possible).
Limits: MAX_REV revisions per decision, the same problem with the same proposal stops it, TIME_LIMIT for the whole
talk. What stops on a limit is "unresolved": logged and shown to the user. A drop by the producer's own choice is not.
"""
import time

MAX_REV = 4              # the old code tried up to 4 forms of a meme; the talk must not be poorer than that
TIME_LIMIT = 15.0        # seconds for the whole talk of one cut (rules only, no AI: normally well under 1 s)

OP_CZ = {"meme": "meme", "vmeme": "video meme", "person": "obrázek", "fxmeme": "efekt", "sfx": "zvuk", "music": "hudbu",
         "mdrop": "ztlumení hudby"}


DROP_CZ = {"asset_missing": "Vypouštím – náhradu nemám.",
           "bad_time": "Vypouštím – na tohle tu není místo.",
           "overlap": "Vypouštím – dva efekty přes sebe by byly moc.",
           "speech_overlap": "Vypouštím – řeč hráče je přednější.",
           "impossible": "Vypouštím – nejde to."}


def mmss(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


class Talk:
    def __init__(self, project=""):
        self.project, self.items, self.n, self.t_start = project, [], 0, time.monotonic()

    def new(self, op, t0, t1, asset, why, priority=3, **kw):
        self.n += 1
        return {"project": self.project, "id": f"d{self.n:04d}", "rev": 0, "op": op, "t0": round(t0, 3),
                "t1": round(t1, 3), "asset": asset, "why": why, "priority": priority, "status": "proposed", **kw}

    def negotiate(self, dec, check, revise):
        """check(dec) → report; revise(dec, report) → (new decision, what the producer says) or None (give up).
        Returns the decision as agreed (status "done", its "fit" says how the editor will do it) or None."""
        rec = {"id": dec["id"], "op": dec["op"], "t": dec["t0"], "talk": [], "status": "", "revisions": 0}
        say = lambda who, text: rec["talk"].append([who, text])
        title = (dec.get("asset") or {}).get("title") or (dec.get("asset") or {}).get("id") or ""
        say("producent", f"{mmss(dec['t0'])} {dec['why']} → navrhuji {OP_CZ.get(dec['op'], dec['op'])} {title}".strip())
        seen = set()
        while True:
            rep = check(dec)
            if rep["ok"]:
                say("střihač", rep.get("detail") or "Potvrzuji, proveditelné.")
                dec["status"], dec["fit"] = "done", rep.get("fit", {})
                return self._end(rec, dec, "done")
            say("střihač", rep["detail"])
            key = (rep["code"], dec["op"], round(dec["t0"], 2), (dec.get("asset") or {}).get("id"))
            limit = ("stejný problém u stejného návrhu" if key in seen else
                     f"{MAX_REV} revize vyčerpány" if dec["rev"] >= MAX_REV else
                     "časový limit vyjednávání" if time.monotonic() - self.t_start > TIME_LIMIT else None)
            if limit:
                say("střihač", f"Nevyřešeno ({limit}) – bezpečně bez efektu.")
                dec["status"] = "unresolved"
                rec["problem"] = f"{rep['code']}: {rep['detail']}"
                return self._end(rec, dec, "unresolved")
            seen.add(key)
            out = revise(dec, rep)
            if not out:
                say("producent", DROP_CZ.get(rep["code"], "Vypouštím – tady bude líp bez efektu."))
                dec["status"] = "dropped"
                return self._end(rec, dec, "dropped")
            dec, text = out
            say("producent", text)
            rec["revisions"] = dec["rev"]

    def _end(self, rec, dec, status):
        rec["status"] = status
        rec["final"] = {k: dec.get(k) for k in ("op", "t0", "t1", "volume_db", "priority", "why", "kind")} | \
            {"asset": (dec.get("asset") or {}).get("title") or (dec.get("asset") or {}).get("id")}
        self.items.append(rec)
        return dec if status == "done" else None

    def revised(self, dec, **changes):
        """A new revision of a decision (the producer's alternative)."""
        return dict(dec, rev=dec["rev"] + 1, status="proposed", **changes)

    def summary(self):
        its = [x for x in self.items if x["op"] != "proč"]      # the Proč? answers are not decisions of the talk
        n = lambda s: sum(1 for x in its if x["status"] == s)
        changed = [x for x in its if x["revisions"] or x["status"] != "done"]
        return {"proposals": len(its), "ok": sum(1 for x in its if x["status"] == "done" and not x["revisions"]),
                "revised": sum(1 for x in its if x["status"] == "done" and x["revisions"]),
                "dropped": n("dropped"), "unresolved": n("unresolved"),
                "problems": [{"t": x["t"], "op": x["op"], "problem": x.get("problem")} for x in its if x["status"] == "unresolved"],
                "negotiated": len(changed), "seconds": round(time.monotonic() - self.t_start, 2)}


if __name__ == "__main__":       # self-check
    tk = Talk("p")
    # 1. speech in the way → the producer moves it → ok
    d = tk.new("vmeme", 10.0, 12.0, {"id": "vid:Bruh", "title": "Bruh"}, "pointa (síla 9.1)", 4)
    chk = lambda d: {"ok": True, "fit": {"t0": d["t0"], "t1": d["t1"]}} if d["t0"] >= 10.8 else \
        {"ok": False, "code": "speech_overlap", "detail": "Hráč mluví do 10,8 s.", "suggest": {"t0": 10.8}}
    rev = lambda d, r: (tk.revised(d, t0=r["suggest"]["t0"], t1=r["suggest"]["t0"] + 2), "Posouvám o 0,8 s za konec věty.")
    out = tk.negotiate(d, chk, rev)
    assert out and out["t0"] == 10.8 and out["rev"] == 1 and tk.items[-1]["talk"][-1] == ["střihač", "Potvrzuji, proveditelné."]
    # 2. the producer keeps proposing the same thing → stopped as unresolved, not endless
    d = tk.new("meme", 20.0, 22.0, {"id": "x"}, "test")
    assert tk.negotiate(d, lambda d: {"ok": False, "code": "overlap", "detail": "Překryv."}, lambda d, r: (tk.revised(d), "Znovu.")) is None
    assert tk.items[-1]["status"] == "unresolved" and "stejný problém" in tk.items[-1]["talk"][-1][1]
    # 3. always a new problem → MAX_REV stops it
    d = tk.new("meme", 30.0, 32.0, {"id": "x"}, "test")
    tk.negotiate(d, lambda d: {"ok": False, "code": "overlap", "detail": "Překryv."},
                 lambda d, r: (tk.revised(d, t0=d["t0"] + 0.1), "Posouvám."))
    assert tk.items[-1]["status"] == "unresolved" and tk.items[-1]["revisions"] == MAX_REV
    # 4. the producer gives up by choice → dropped, not a problem for the user
    d = tk.new("person", 40.0, 42.4, {"id": "y"}, "test")
    assert tk.negotiate(d, lambda d: {"ok": False, "code": "asset_missing", "detail": "Obrázek nejde stáhnout."}, lambda d, r: None) is None
    s = tk.summary()
    assert (s["proposals"], s["revised"], s["dropped"], s["unresolved"]) == (4, 1, 1, 2), s
    print("protocol ok", s)
