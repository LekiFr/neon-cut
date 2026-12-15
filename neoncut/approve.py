"""The user's ✓ / ✗ on the producer's decisions before the final. ✗ takes the decision out of the cut as it is (no re-cut,
so everything else stays exactly as approved). The decision comes from dialog.json (creative/protocol.py)."""

# what the user approves: what a viewer notices – not the technical whooshes / hits of every cut
OPS = {"meme", "vmeme", "person", "fxmeme", "mdrop"}


def approvable(item):
    f = item.get("final") or {}
    return item.get("status") == "done" and (f.get("op") in OPS or f.get("op") == "sfx" and str(f.get("kind", "")).startswith(("ev:", "rule")))


def _near(a, b, tol=0.06):
    return a is not None and b is not None and abs(a - b) <= tol


def remove(tl, item):
    """Take one agreed decision out of the timeline. Returns (track, the removed item) for learning, or (None, None)."""
    f = item["final"]
    op, t0, title = f["op"], f.get("t0"), f.get("asset")
    sfx, ov = tl.setdefault("sfx", []), tl.setdefault("overlays", [])
    if op in ("meme", "person", "vmeme"):
        o = next((o for o in ov if o["kind"] == op and _near(o["t0"], t0, 0.2)), None)
        if not o:
            return None, None
        ov.remove(o)                                # its pop / its own sound go with it
        tl["sfx"] = [e for e in sfx if not (_near(e["t"], o["t0"]) and (e.get("why") == o.get("title") or e["kind"] in ("pop", "vmeme")))]
        return "overlays", o
    if op == "fxmeme":
        tl["looks"] = [x for x in tl.get("looks", []) if not _near(x["t0"], t0, 0.2)]
        tl["text"] = [x for x in tl.get("text", []) if not (x.get("style") in ("wasted", "passed", "respect") and t0 - 0.1 <= x["s"] <= t0 + 0.7)]
        hit = next((e for e in sfx if e["kind"] == "fxmeme" and _near(e["t"], t0, 0.2)), None)
        if hit:
            sfx.remove(hit)
        return "sfx", hit
    if op == "sfx":
        e = next((e for e in sfx if _near(e["t"], t0) and e.get("name") == title), None)
        if e:
            sfx.remove(e)
        return "sfx", e
    if op == "mdrop":
        mm = tl.get("music_mix") or {}
        mm["drops"] = [d for d in mm.get("drops", []) if not _near(d["t"], t0 + 0.45, 0.1)]
        return None, None
    return None, None


if __name__ == "__main__":       # self-check
    tl = {"overlays": [{"kind": "meme", "t0": 10.0, "t1": 12.0, "title": "Picard Wtf"}],
          "sfx": [{"kind": "pop", "t": 10.0, "why": "Picard Wtf", "name": "pop.mp3"}, {"kind": "rule", "t": 20.0, "name": "airhorn.mp3"},
                  {"kind": "whoosh", "t": 10.0, "why": "whip přechod", "name": "w.mp3"}],
          "looks": [], "text": [], "music_mix": {"drops": [{"t": 30.45, "db": -40}]}}
    item = lambda op, t0, asset, **k: {"status": "done", "final": {"op": op, "t0": t0, "asset": asset, **k}}
    assert approvable(item("meme", 10, "x")) and approvable(item("sfx", 20, "a", kind="rule")) and not approvable(item("sfx", 1, "w", kind="whoosh"))
    assert remove(tl, item("meme", 10.03, "Picard Wtf"))[1]["title"] == "Picard Wtf"
    assert not tl["overlays"] and [e["kind"] for e in tl["sfx"]] == ["rule", "whoosh"]      # the pop left, the cut's whoosh stayed
    assert remove(tl, item("sfx", 20.0, "airhorn.mp3", kind="rule"))[1]["name"] == "airhorn.mp3"
    remove(tl, item("mdrop", 30.0, ""))
    assert tl["music_mix"]["drops"] == [] and remove(tl, item("meme", 99, "nic")) == (None, None)
    print("approve ok")
