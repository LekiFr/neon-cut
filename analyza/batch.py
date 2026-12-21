"""The big analysis: the last 6 videos of each channel, downloaded whole (360p) and scanned whole.
python batch.py download   – fetch the videos one by one
python batch.py scan       – scan each finished download (waits for the downloader), + camera layout
Progress: batch.log (one line per step). Safe to restart: finished steps are skipped."""
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent                       # the analysis scripts
SP = HERE.parent / "data" / "analyza"                         # videos, results, log
ROOT = r"C:\Users\Honza\Desktop\neon cut"
import os as _os
FULL = Path(_os.environ.get("FULL") or SP / "full")   # FULL=…/pary/tvurci: new creators inside the approved folder
CH = ["WedryLP", "Alkanhraje", "SmusaGames", "m1th", "SMii7Y"]   # SMii7Y: faceless style (user, 17. 12.)
import os
CH = os.environ.get("CH", "").split(",") if os.environ.get("CH") else CH   # CH=SMii7Y: only that channel
HEIGHT = int(os.environ.get("HEIGHT", 360))    # HEIGHT=720: HD, the AI sees memes, texts and effects in detail (17. 12.)
LOG = SP / "batch.log"
EXTRA = {"WedryLP": [("rFW7xMhwCmk", 33), ("6WWUqTfe8HU", 43)]}   # 7 Days to Die #18, #16: the same game as the order


def log(m):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%H:%M:%S ") + m + "\n")


def videos():
    skip = set((SP / "skip.txt").read_text().split()) if (SP / "skip.txt").exists() else set()
    out = []
    for ch in CH:
        n = 0
        for line in open(SP / "meta" / f"{ch}.txt", encoding="utf-8", errors="replace"):
            p = line.strip().split("|", 3)
            if len(p) == 4 and p[1].replace(".", "").isdigit() and float(p[1]) >= 240 and n < 6 and p[0] not in skip:
                out.append((ch, p[0], float(p[1])))
                n += 1
        out += [(ch, v, m * 60) for v, m in EXTRA.get(ch, []) if (FULL / ch / f"{v}.mp4").exists()]
    return out


def download():
    for ch, vid, sec in videos():
        dst = FULL / ch / f"{vid}.mp4"
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        time.sleep(int(os.environ.get("PAUSE", 0)))   # PAUSE=300: a person-like pace (YouTube's bot check, 19. 12.)
        for attempt in range(3):
            log(f"stahuji {ch} {vid} ({sec / 60:.0f} min), pokus {attempt + 1}")
            r = subprocess.run([sys.executable, "-I", "-m", "yt_dlp", "--no-warnings", "-q", "--js-runtimes", "node", "--ffmpeg-location", ROOT + r"\data\bin",
                                "-f", f"bv*[height<={HEIGHT}][ext=mp4]+ba[ext=m4a]/b[height<={HEIGHT}]/worst", "-o", str(dst.with_suffix(".%(ext)s")),
                                "--merge-output-format", "mp4", f"https://www.youtube.com/watch?v={vid}"], capture_output=True)
            if dst.exists():
                log(f"staženo {ch} {vid} ({dst.stat().st_size / 1e6:.0f} MB)")
                break
            err = r.stderr.decode("utf-8", "replace")
            log(f"chyba stahování {ch} {vid}: {err[-300:]}")
            if "not a bot" in err:                            # YouTube's bot check: stop, never get around it
                log("YouTube kontrola robota – stahování končí")
                log("STAHOVÁNÍ HOTOVO")
                return
            if "members-only" in err or "Private video" in err or "unavailable" in err:
                with open(SP / "skip.txt", "a") as f:         # never downloadable: the next video of the channel instead
                    f.write(vid + "\n")
                break
            time.sleep(60 * (attempt + 1))                # YouTube 429: wait and try again
    log("STAHOVÁNÍ HOTOVO")


def scan():
    todo = videos()
    while todo:
        ch, vid, sec = todo[0]
        src, out = FULL / ch / f"{vid}.mp4", FULL / ch / vid
        if (out / "events_detail.json").exists():
            todo.pop(0)
            continue
        if not src.exists():
            if "STAHOVÁNÍ HOTOVO" in (LOG.read_text(encoding="utf-8") if LOG.exists() else ""):
                log(f"přeskakuji {ch} {vid}: nestaženo")
                todo.pop(0)
            else:
                time.sleep(30)
            continue
        t0 = time.time()
        log(f"procházím {ch} {vid} ({sec / 60:.0f} min)")
        try:
            r = subprocess.run([sys.executable, str(HERE / "scan.py"), str(src), str(out)], capture_output=True, timeout=4 * 3600)
            log(f"  {r.stdout.decode('utf-8', 'replace').strip()[-400:]}")
            if r.returncode:
                log(f"  chyba: {r.stderr.decode('utf-8', 'replace')[-500:]}")
            code = ("import json,sys; sys.path.insert(0, r'%s'); from neoncut import layout; "
                    "print(json.dumps(layout.detect(r'%s', lambda *a, **k: None, False)))" % (ROOT, src))
            lay = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=1800).stdout.decode().strip().splitlines()
            (out / "layout.json").write_text(lay[-1] if lay else "{}")
            for step in ("hear.py", "events.py"):            # whole-video sounds; speech + sounds around every edit
                r = subprocess.run([sys.executable, str(HERE / step), str(src), str(out)], capture_output=True, timeout=4 * 3600)
                log(f"  {step}: {r.stdout.decode('utf-8', 'replace').strip()[-200:]}" + (
                    f" CHYBA {r.stderr.decode('utf-8', 'replace')[-300:]}" if r.returncode else ""))
            log(f"  kamera: {lay[-1] if lay else '?'} | {(time.time() - t0) / 60:.1f} min")
        except Exception:
            log(f"  chyba: {traceback.format_exc()[-500:]}")
            out.mkdir(parents=True, exist_ok=True)
            (out / "layout.json").write_text("{}")
            (out / "scan.json").exists() or (out / "scan.json").write_text("{}")
        todo.pop(0)
    log("PROCHÁZENÍ HOTOVO")


if __name__ == "__main__":
    {"download": download, "scan": scan}[sys.argv[1]]()
