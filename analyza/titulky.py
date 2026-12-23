"""Automatické titulky YouTube (čas každého slova) k učicím streamům. Jen veřejné titulky, žádné přihlášení; měřicí dvojice vynechá.

    python analyza/titulky.py [kolik]"""
import json
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rank_uceni import MERENI, P, pair

OUT = P / "titulky"


def streams():
    files = sorted((P / "zarovnani").glob("*.json"))
    blocked = {pair(f)["pair"]["stream"]["id"] for f in files if f.stem in MERENI}
    return sorted({pair(f)["pair"]["stream"]["id"] for f in files} - blocked)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    todo = [s for s in streams() if not list(OUT.glob(s + ".*"))][:int(sys.argv[1]) if len(sys.argv) > 1 else 999]
    for i, s in enumerate(todo):
        r = subprocess.run([sys.executable, "-m", "yt_dlp", "--skip-download", "--write-auto-subs", "--sub-langs", "en-orig", "--sub-format", "json3", "-q",
                            "-o", str(OUT / "%(id)s"), "https://www.youtube.com/watch?v=" + s], capture_output=True, text=True, encoding="utf-8", errors="replace")
        got = list(OUT.glob(s + ".*"))
        print(i + 1, len(todo), s, [f.name for f in got], r.stderr.strip()[-160:], flush=True)
        if "429" in r.stderr or "not a bot" in r.stderr:          # YouTube nechce: neobcházet, skončit
            break
        time.sleep(6 + 5 * random.random())
