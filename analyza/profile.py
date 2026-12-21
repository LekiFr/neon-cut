"""Channel profile from the analysed videos: tempo, kinds of inserts and how often, camera, the opening, music,
sounds at inserts and what the player says before them.   python analyza/profile.py <channel>  → profile.json + text"""
import collections
import json
import re
import statistics as S
import sys
from pathlib import Path

import numpy as np

SP = Path(__file__).resolve().parent.parent / "data" / "analyza"
ch = sys.argv[1]
vids = []
import os
for d in sorted((Path(os.environ.get("FULL") or SP / "full") / ch).iterdir()):   # FULL: as batch.py
    if (d / "events_detail.json").exists():
        sc = json.loads((d / "scan.json").read_text(encoding="utf-8"))
        ev = json.loads((d / "events_detail.json").read_text(encoding="utf-8"))
        lay = json.loads((d / "layout.json").read_text(encoding="utf-8") or "{}")
        hear = np.load(d / "hear.npy").astype(np.float32) if (d / "hear.npy").exists() else None
        labels = json.loads((d / "labels.json").read_text()) if (d / "labels.json").exists() else []
        vids.append((d.name, sc, ev, lay, hear, labels))
if not vids:
    sys.exit(f"{ch}: nothing analysed yet")
med = lambda xs: round(float(S.median(xs)), 2) if xs else None
kinds = collections.Counter()
for _, sc, ev, *_ in vids:
    kinds.update(e["kind"] for e in ev)
minutes = sum(sc["minutes"] for _, sc, *_ in vids)
prof = {"channel": ch, "videos": len(vids), "minutes": round(minutes, 1),
        "cuts_per_min": med([sc["cuts_per_min"] for _, sc, *_ in vids]),
        "cuts_per_min_range": [min(sc["cuts_per_min"] for _, sc, *_ in vids), max(sc["cuts_per_min"] for _, sc, *_ in vids)],
        "shot_median_s": med([sc["shot_median_s"] for _, sc, *_ in vids]),
        "inserts_per_min": {k: round(v / minutes, 2) for k, v in kinds.items()},
        "silence_share": med([sc["silence_share"] for _, sc, *_ in vids])}
# camera: where the corner camera sits (the median box over the videos that have one)
cams = [lay["cam"] for *_, lay, _, _ in [(v[0], v[1], v[2], v[3], v[4], v[5]) for v in vids] if lay.get("type") == "corner" and lay.get("cam")]
prof["camera"] = {"corner_videos": len(cams), "box": [round(float(np.median([c[i] for c in cams])), 3) for i in range(4)] if cams else None,
                  "types": dict(collections.Counter(v[3].get("type", "?") for v in vids))}
# the opening: how many inserts in the first 30 s, and the first words
prof["opening_inserts_30s"] = med([sum(1 for e in v[2] if e["t"] < 30) for v in vids])
# music: share of the video with music heard; at inserts
mus, at_ins, sfx = [], [], collections.Counter()
for _, sc, ev, lay, hear, labels in vids:
    if hear is not None and "Music" in labels:
        mus.append(float((hear[:, labels.index("Music")] > 0.3).mean()))
    at_ins += [any(h[0] == "Music" and h[1] > 0.15 for h in e["heard"]) for e in ev if e["kind"] != "návrat"]
    sfx.update(h[0] for e in ev for h in e["heard"] if h[1] > 0.15 and h[0] != "Music")
prof["music_share"] = med(mus)
prof["music_at_inserts"] = round(sum(at_ins) / max(1, len(at_ins)), 2)
prof["sounds_at_inserts"] = sfx.most_common(12)
# what is said right before an insert (last 6 words), and the most frequent words there vs. overall
before = [re.sub(r"[^\w\s]", " ", e["said_before"].lower()).split()[-6:] for v in vids for e in v[2] if e["kind"] != "návrat" and e["said_before"]]
words = collections.Counter(w for b in before for w in b if len(w) > 2)
prof["words_before_inserts"] = words.most_common(40)
prof["examples"] = [{"video": v[0], "t": e["t"], "kind": e["kind"], "said": e["said_before"][-120:], "heard": e["heard"][:3]}
                    for v in vids for e in v[2] if e["kind"] != "návrat"][:400]
(SP / f"profile_{ch}.json").write_text(json.dumps(prof, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in prof.items() if k not in ("examples", "words_before_inserts")}, ensure_ascii=False, indent=1))
print("words before inserts:", prof["words_before_inserts"][:25])
