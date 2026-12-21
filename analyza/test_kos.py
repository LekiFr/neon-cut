"""The project trash (the user, 19. 12.: 20 projects deleted for good, a client's final among them). Runs in a temporary
folder: the real projects are never touched.   python analyza/test_kos.py; checks() is also run by regrese.py"""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import neoncut.project as P                                         # noqa: E402


def checks():
    saved = P.PROJECTS_DIR
    root = Path(tempfile.mkdtemp(prefix="kos_test_"))
    P.PROJECTS_DIR = root / "projects2"
    P.PROJECTS_DIR.mkdir()
    out = []
    try:
        a = P.Project.create("Zakázka")
        (a.dir / "neon_cut.mp4").write_bytes(b"final")
        P.Project.delete(a.id)
        t = P.Project.trash()
        out.append(("smazání = přesun do koše (složka i finál zůstanou)", not a.dir.exists() and len(t) == 1
                    and (root / "kos" / t[0]["name"] / "neon_cut.mp4").read_bytes() == b"final"))
        out.append(("koš ukazuje název a zbývající dny", t[0]["title"] == "Zakázka" and t[0]["days_left"] == 30))
        pid = P.Project.restore(t[0]["name"])
        out.append(("obnovení vrátí projekt pod stejným ID s finálem", pid == a.id and (P.PROJECTS_DIR / a.id / "neon_cut.mp4").exists()
                    and not P.Project.trash()))
        P.Project.delete(a.id)
        name = P.Project.trash()[0]["name"]
        (P.PROJECTS_DIR / a.id).mkdir(); (P.PROJECTS_DIR / a.id / "project.json").write_text("{}")
        try:
            P.Project.restore(name); out.append(("obnovení odmítne, když ID už zase existuje", False))
        except RuntimeError:
            out.append(("obnovení odmítne, když ID už zase existuje", (root / "kos" / name).exists()))
        for bad in ["..", "../projects2", "x", name + "/..", ""]:
            try:
                P.Project.restore(bad); P.Project.purge(bad) if bad else None
                out.append((f"koš odmítne podvržený název „{bad}“", bad == "" and False))
            except ValueError:
                out.append((f"koš odmítne podvržený název „{bad}“", True))
        old = root / "kos" / f"stary__{int(time.time()) - 31 * 86400}"
        old.mkdir(); (old / "project.json").write_text(json.dumps({"name": "Starý"}))
        names = [x["name"] for x in P.Project.trash()]
        out.append(("po 30 dnech se z koše smaže sám", not old.exists() and name in names))
        P.Project.purge(name)
        out.append(("„Smazat natrvalo“ smaže jen tu jednu položku", not (root / "kos" / name).exists()))
        keep = P.Project(pid="ponechat"); keep.save()
        time.sleep(1.1); b = P.Project.create("B"); time.sleep(1.1); c = P.Project.create("C")   # the id is the time in s
        P.Project.delete(b.id); P.Project.delete(c.id)
        P.Project.purge()
        out.append(("„Vysypat koš“ smaže všechno v koši, projekty ne", not P.Project.trash() and (P.PROJECTS_DIR / "ponechat").exists()))
        time.sleep(1.1); d = P.Project.create("D")
        d.thread = threading.Thread(target=lambda: time.sleep(1.5)); d.thread.start()
        try:
            P.Project.delete(d.id); out.append(("běžící projekt nejde smazat", False))
        except RuntimeError:
            out.append(("běžící projekt nejde smazat", d.dir.exists()))
        d.thread.join()
    finally:
        P.PROJECTS_DIR = saved
    return out


if __name__ == "__main__":
    res = checks()
    for n, ok in res:
        print(("OK   " if ok else "FAIL ") + n)
    print(f"{sum(bool(o) for _, o in res)}/{len(res)} v pořádku")
    sys.exit(0 if all(o for _, o in res) else 1)
