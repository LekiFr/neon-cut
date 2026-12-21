"""Stream + edited video pairs: a full stream (VOD) and the video a human editor cut from it (metadata only, no download).
Source 1: SMii7Yminus posts full streams as "<title> [SMii7Y VOD]", SMii7Yplus the edited video with the same title.

    python analyza/pary_hledej.py   → data/analyza/pary/pary.json"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "analyza" / "pary"
SOURCES = [("SMii7Y", "https://www.youtube.com/@SMii7Yplus/videos", "https://www.youtube.com/@SMii7Yminus/videos")]


def listing(url):
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "--print", "%(id)s\t%(duration)s\t%(title)s", url],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
    out = []
    for line in r.stdout.splitlines():
        p = line.split("\t", 2)
        if len(p) == 3 and p[1] not in ("NA", "None", ""):
            out.append({"id": p[0], "dur": float(p[1]), "title": p[2]})
    return out


def norm(t):
    t = re.sub(r"\[.*?vod.*?\]|\(.*?vod.*?\)", "", t, flags=re.I)
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pairs = []
    for name, edited_url, vod_url in SOURCES:
        ed, vods = listing(edited_url), listing(vod_url)
        by = {}
        for v in vods:
            by.setdefault(norm(v["title"]), []).append(v)
        for e in ed:
            for v in by.get(norm(e["title"]), []):
                if v["dur"] >= 1.5 * e["dur"] and e["dur"] >= 300:     # the stream is longer; no Shorts
                    pairs.append({"tvurce": name, "stream": v, "video": e, "pomer": round(e["dur"] / v["dur"], 3)})
        print(f"{name}: sestřihů {len(ed)}, streamů {len(vods)}, dvojic {sum(p['tvurce'] == name for p in pairs)}")
    (OUT / "pary.json").write_text(json.dumps(pairs, ensure_ascii=False, indent=1), encoding="utf-8")
    hours = sum(p["stream"]["dur"] for p in pairs) / 3600
    print(f"Celkem {len(pairs)} dvojic, {hours:.0f} h streamů, poměr sestřih/stream průměrně "
          f"{sum(p['pomer'] for p in pairs) / max(1, len(pairs)):.2f}")


if __name__ == "__main__":
    main()
