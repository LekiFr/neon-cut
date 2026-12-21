"""Project state on disk + live event stream (Server-Sent Events) + background job runner."""
import json
import math
import queue
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from .config import PROJECTS_DIR, load_settings

_open = {}
KOS_DAYS = 30


def _kos():
    return PROJECTS_DIR.parent / "kos"


def _kos_item(name):
    """A trash folder by its name – only directly in the trash (a name from the page is untrusted)."""
    import re
    d = (_kos() / str(name)).resolve()
    if not re.fullmatch(r"[\w-]+__\d+", str(name)) or d.parent != _kos().resolve() or not d.is_dir():
        raise ValueError("V koši takový projekt není.")
    return d


def _awake(on):
    """Windows must not sleep in the middle of a 30-minute render (per-thread flag, cleared at the end)."""
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
    except (AttributeError, OSError):
        pass
_lock = threading.Lock()


class Project:
    def __init__(self, pid=None, name="Nový střih"):
        self.id = pid or datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = PROJECTS_DIR / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        f = self.dir / "project.json"
        if f.exists():
            self.state = json.loads(f.read_text(encoding="utf-8"))
        else:
            self.state = {"id": self.id, "name": name, "created": time.time(), "stage": "new", "status": "idle",
                          "footage_dir": "", "assets_dir": "", "options": {}, "log": []}
        self.subs = []
        self.stop = False
        self.thread = None
        self._last_save = 0.0

    # ---------------------------------------------------------------- persistence
    @classmethod
    def get(cls, pid):
        with _lock:
            if pid not in _open:
                if not (PROJECTS_DIR / pid / "project.json").exists():
                    return None
                _open[pid] = cls(pid)
            return _open[pid]

    @classmethod
    def create(cls, name):
        p = cls(name=name)
        p.save()
        with _lock:
            _open[p.id] = p
        return p

    @classmethod
    def delete(cls, pid):
        """Moves the whole project folder to the trash (PROJECTS_DIR/../kos): it can come back for 30 days (the user, 19. 12.:
        20 projects deleted for good, a client's final among them). The source recordings stay: they live elsewhere.
        Only a folder directly in PROJECTS_DIR, never while a job runs on it."""
        import re
        import shutil
        d = (PROJECTS_DIR / str(pid)).resolve()
        if not re.fullmatch(r"[\w-]+", str(pid)) or d.parent != PROJECTS_DIR.resolve() or not (d / "project.json").exists():
            raise ValueError("Takový projekt neexistuje.")
        with _lock:
            p = _open.get(pid)
            if p and p.busy():
                raise RuntimeError("Na projektu právě něco běží – nejdřív to zastav.")
            _open.pop(pid, None)
        kos = _kos()
        kos.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d), str(kos / f"{pid}__{int(time.time())}"))      # same disk: a rename, instant even for GBs

    @staticmethod
    def trash(purge_days=KOS_DAYS):
        """[{name, id, title, deleted, days_left}] in the trash, newest first; older than purge_days is removed for good."""
        import shutil
        out = []
        kos = _kos()
        for d in sorted(kos.glob("*__*"), reverse=True) if kos.exists() else []:
            pid, _, ts = d.name.rpartition("__")
            age = (time.time() - int(ts)) / 86400 if ts.isdigit() else 0
            if age > purge_days:
                shutil.rmtree(d, ignore_errors=True)
                continue
            try:
                title = json.loads((d / "project.json").read_text(encoding="utf-8")).get("name", pid)
            except (OSError, ValueError):
                title = pid
            out.append({"name": d.name, "id": pid, "title": title, "deleted": int(ts) if ts.isdigit() else 0,
                        "days_left": max(0, math.ceil(purge_days - age))})
        return out

    @staticmethod
    def restore(name):
        """Back from the trash under its old id (refused when a project of that id exists again)."""
        import shutil
        d = _kos_item(name)
        pid = d.name.rpartition("__")[0]
        if (PROJECTS_DIR / pid).exists():
            raise RuntimeError("Projekt se stejným ID už existuje – nejdřív ho přejmenuj nebo smaž.")
        shutil.move(str(d), str(PROJECTS_DIR / pid))
        return pid

    @staticmethod
    def purge(name=None):
        """For good: one item of the trash, or all of it (name=None)."""
        import shutil
        for d in [_kos_item(name)] if name else list(_kos().glob("*__*")):
            shutil.rmtree(d)

    @staticmethod
    def list_all():
        out = []
        for f in sorted(PROJECTS_DIR.glob("*/project.json"), reverse=True):
            try:
                s = json.loads(f.read_text(encoding="utf-8"))
                out.append({k: s.get(k) for k in ("id", "name", "created", "stage", "status", "output")})
            except ValueError:
                pass
        return out

    def save(self):
        tmp = self.dir / "project.json.tmp"
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        for attempt in range(25):                        # Windows: a reader / antivirus may hold the file a moment
            try:
                tmp.replace(self.dir / "project.json")
                break
            except PermissionError:
                if attempt == 24:
                    raise
                time.sleep(0.2)
        self._last_save = time.time()

    def options(self):
        s = load_settings()
        s.update({k: v for k, v in self.state.get("options", {}).items() if v is not None})
        return s

    # ---------------------------------------------------------------- events
    def emit(self, kind, **data):
        ev = {"kind": kind, "t": round(time.time(), 2), **data}
        for q in list(self.subs):
            q.put(ev)
        return ev

    def log(self, msg, level="info"):
        self.state["log"] = (self.state.get("log", []) + [{"t": time.time(), "msg": msg, "level": level}])[-300:]
        self.emit("log", msg=msg, level=level)

    def plan(self, stages, render_key="render"):
        """The job's stages [(stage, size)] – from now on every progress carries the time left (eta.py)."""
        from .eta import Eta
        self.eta = Eta(stages, render_key)
        self.progress(stages[0][0], 0, "Začínám…")

    def progress(self, stage, frac, msg=""):
        eta = self.eta.update(stage, frac) if getattr(self, "eta", None) else None
        self.state["progress"] = {"stage": stage, "frac": round(float(frac), 4), "msg": msg, "eta": eta}
        self.emit("progress", stage=stage, frac=round(float(frac), 4), msg=msg, eta=eta)
        if self.stop:
            raise InterruptedError()
        if time.time() - self._last_save > 20:
            self.save()

    def set(self, **kw):
        self.state.update(kw)
        self.emit("state", keys=list(kw))

    def subscribe(self):
        q = queue.Queue()
        self.subs.append(q)
        return q

    def unsubscribe(self, q):
        if q in self.subs:
            self.subs.remove(q)

    # ---------------------------------------------------------------- jobs
    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def run_job(self, fn):
        if self.busy():
            raise RuntimeError("Na projektu už něco běží.")
        other = next((x for x in _open.values() if x is not self and x.busy()), None)
        if other:                                       # whisper / AI / render twice at once would run out of RAM
            raise RuntimeError(f"Právě běží projekt „{other.state.get('name', other.id)}“ – počkej, až doběhne.")
        self.stop = False
        self.eta = None

        def wrap():
            self.set(status="running", error=None)
            _awake(True)
            try:
                fn(self)
                self.set(status="idle")
            except InterruptedError:
                self.set(status="stopped")
                self.log("Zastaveno.", "warn")
            except Exception as e:
                self.set(status="error", error=str(e))
                self.log(f"Chyba: {e}", "error")
                (self.dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            finally:
                if self.eta:
                    self.eta.finish(self.state.get("status") == "idle")
                    self.eta = None
                _awake(False)
                from . import ai              # an error / Stop mid-analysis must not leave llama-server holding GBs of RAM
                try:
                    ai.stop()
                except OSError:
                    pass
                self.save()
                self.emit("done")

        self.thread = threading.Thread(target=wrap, daemon=True)
        self.thread.start()
