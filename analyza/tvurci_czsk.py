"""CZ/SK gaming creators for the style analysis: which channel handles exist, and their recent long videos
(metadata only) → data/analyza/meta/<channel>.txt in the format batch.py reads (id|seconds|views|title)."""
import subprocess
import sys
from pathlib import Path

META = Path(__file__).resolve().parents[1] / "data" / "analyza" / "meta"
# candidates (CZ/SK gaming, edited videos); handles that do not exist are skipped
CANDIDATES = ["GoGoManTV", "Herdyn", "Agraelus", "MenTGaming", "PedrosGaming", "Restt", "Datel", "DanHerniSvet",
              "Morry", "Kelo", "ExploitedCZ", "Gejmr", "Freezetv", "Shopaholic", "TheAgraelus", "Baxtrix", "Jirka"]


def main():
    found = []
    for h in CANDIDATES:
        r = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "--playlist-end", "20", "--print",
                            "%(id)s|%(duration)s|%(view_count)s|%(title)s", f"https://www.youtube.com/@{h}/videos"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        rows = [l for l in r.stdout.splitlines() if l.count("|") >= 3 and l.split("|")[1].replace(".", "").isdigit()
                and float(l.split("|")[1]) >= 480]
        if rows:
            (META / f"{h}.txt").write_text("\n".join(rows[:12]) + "\n", encoding="utf-8")
            found.append((h, len(rows)))
        print(h, "→", len(rows), "videí ≥ 8 min" if rows else "(kanál nenalezen / nic)", flush=True)
    print("Nalezeno:", found)


if __name__ == "__main__":
    main()
