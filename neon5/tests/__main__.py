"""python -m neon5.tests [part of a file name …] – runs every test_* function; no extra library needed."""
import atexit
import importlib
import shutil
import sys
import tempfile
import os
import time
import traceback
from pathlib import Path

if "NEON5_DATA" not in os.environ:                                              # never the user's projects
    os.environ["NEON5_DATA"] = tempfile.mkdtemp(prefix="neon5_")
    atexit.register(shutil.rmtree, os.environ["NEON5_DATA"], ignore_errors=True)
want, bad, n = sys.argv[1:], [], 0
for f in sorted(Path(__file__).parent.glob("test_*.py")):
    if want and not any(w in f.stem for w in want):
        continue
    m = importlib.import_module(f"neon5.tests.{f.stem}")
    for name, fn in list(vars(m).items()):
        if name.startswith("test_") and callable(fn):
            t, n = time.time(), n + 1
            try:
                fn()
                print(f"OK    {f.stem}.{name} ({time.time() - t:.1f} s)")
            except Exception:
                bad.append(f"{f.stem}.{name}")
                print(f"CHYBA {bad[-1]}\n{"".join(traceback.format_exc().splitlines(True)[-7:])}")
print(f"{n - len(bad)}/{n} v pořádku" + (": " + ", ".join(bad) if bad else ""))
sys.exit(bool(bad))
