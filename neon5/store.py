"""Projects on disk: one folder each, saved all-or-nothing, a trash with a 30-day way back, results of finished steps."""
import hashlib
import json
import math
import re
import shutil
import threading
import time
from datetime import datetime

from . import settings
from .paths import PROJECTS, TRASH, bare, read_json, write_json

TRASH_DAYS = 30
LOG_MAX = 400
_open, _rows, _lock = {}, {}, threading.RLock()


def _row(s):
    """What the list of projects shows; strip = where the video's scenes lie in the recording ([start %, length %])."""
    takes, scenes = s.get("takes") or [], [x for x in s.get("scenes") or [] if x.get("selected")]
    total, at, start = sum(t["duration"] for t in takes), 0.0, {}
    for t in takes:
        start[t["id"]] = at
        at += t["duration"]
    first = scenes[len(scenes) // 2] if scenes else None
    return {**{k: s.get(k) for k in ("id", "name", "created", "stage", "status", "output", "preview", "source")},
            "length": ((s.get("timeline") or {}).get("frames") or 0) / settings.FPS, "footage_s": total,
            "first": f"{first['take']}/{first['s'] + 1:.0f}" if first else None,
            "strip": [[round(100 * (start[x["take"]] + x["s"]) / total, 2), round(100 * (x["e"] - x["s"]) / total, 2)] for x in scenes] if total else []}


class Project:
    def __init__(self, pid):
        self.id, self.dir = pid, PROJECTS / pid
        self.state = read_json(self.dir / "project.json") or read_json(self.dir / "project.bak.json")
        if self.state is None:
            raise ValueError("Projekt nejde přečíst.")
        self.lock = threading.RLock()                 # held while the state is changed or copied for the page
        self.undo, self.listeners, self.stop, self._saved = [], [], False, 0.0
        if self.state.get("status") == "running":     # the program was closed in the middle: nothing runs now
            self.state["status"] = "stopped"

    # -- finding, creating
    @staticmethod
    def get(pid):
        with _lock:
            if pid not in _open:
                if not re.fullmatch(r"[\w-]+", str(pid)) or not (PROJECTS / pid / "project.json").exists():
                    return None
                _open[pid] = Project(pid)
            return _open[pid]

    @staticmethod
    def create(name, **state):
        with _lock:
            base = pid = datetime.now().strftime("%Y%m%d-%H%M%S")
            n = 1
            while (PROJECTS / pid).exists():
                n += 1
                pid = f"{base}-{n}"
            write_json(PROJECTS / pid / "project.json", {
                "v": 5, "id": pid, "name": (name or "").strip()[:120] or "Nový střih", "created": time.time(), "stage": "new", "status": "idle",
                "footage": "", "assets_dir": "", "options": {}, "log": [], **state})
        return Project.get(pid)

    @staticmethod
    def opened():
        with _lock:
            return list(_open.values())

    @staticmethod
    def all():
        """A row for each project. A saved one is read again only when its file changed (a long project has megabytes)."""
        out = []
        for f in PROJECTS.glob("*/project.json"):
            live, at = _open.get(f.parent.name), f.stat().st_mtime_ns
            if live:
                with live.lock:
                    out.append(_row(live.state))
            else:
                if _rows.get(f, (0,))[0] != at:
                    s = read_json(f)
                    _rows[f] = (at, s and _row({**s, "status": "stopped" if s.get("status") == "running" else s.get("status")}))
                if _rows[f][1]:
                    out.append(_rows[f][1])
        return sorted(out, key=lambda s: -(s["created"] or 0))

    # -- trash
    @staticmethod
    def delete(pid):
        with _lock:
            p = Project.get(pid)
            if not p:
                raise ValueError("Takový projekt neexistuje.")
            if p.state.get("status") == "running":
                raise ValueError("Na projektu právě něco běží – nejdřív to zastav.")
            TRASH.mkdir(parents=True, exist_ok=True)
            p.dir.rename(TRASH / f"{pid}__{int(time.time())}")      # all or nothing; shutil.move would copy it and leave a torso when a video is open
            _open.pop(pid, None)

    @staticmethod
    def _trashed(name):
        d = TRASH / str(name)
        if not re.fullmatch(r"[\w-]+__\d+", str(name)) or not d.is_dir():
            raise ValueError("V koši takový projekt není.")
        return d

    @staticmethod
    def trash():
        out = []
        for d in TRASH.glob("*__*") if TRASH.exists() else []:
            pid, _, ts = d.name.rpartition("__")
            if not ts.isdigit():
                continue
            age = (time.time() - int(ts)) / 86400
            if age > TRASH_DAYS:
                shutil.rmtree(d, ignore_errors=True)
                continue
            out.append({"name": d.name, "title": (read_json(d / "project.json") or {}).get("name", pid), "deleted": int(ts),
                        "days_left": math.ceil(TRASH_DAYS - age)})
        return sorted(out, key=lambda x: -x["deleted"])

    @staticmethod
    def restore(name):
        d = Project._trashed(name)
        pid = d.name.rpartition("__")[0]
        if (PROJECTS / pid).exists():
            raise ValueError("Projekt se stejným ID už existuje.")
        d.rename(PROJECTS / pid)
        return pid

    @staticmethod
    def purge(name=None):
        for d in [Project._trashed(name)] if name else [Project._trashed(x["name"]) for x in Project.trash()]:
            shutil.rmtree(d)

    # -- state
    def save(self):
        with self.lock:
            f = self.dir / "project.json"
            if f.exists() and time.time() - self._saved > 60:        # the last good state, should the file ever be damaged
                shutil.copy2(f, self.dir / "project.bak.json")
            write_json(f, self.state)
            self._saved = time.time()

    def set(self, **kw):
        with self.lock:
            self.state.update(kw)
        self.emit("state", keys=list(kw))

    def snapshot(self):
        """A whole copy for the page; a running job can't change it half way."""
        with self.lock:
            return bare(self.state)

    def options(self):
        return {**settings.load(), **settings.clean(self.state.get("options"))}

    # -- events for the page
    def emit(self, kind, **data):
        for q in list(self.listeners):
            q.put({"kind": kind, **data})

    def log(self, msg, level="info"):
        with self.lock:
            log = self.state.setdefault("log", [])
            log.append({"t": round(time.time(), 1), "msg": msg, "level": level})
            del log[:-LOG_MAX]
        self.emit("log", msg=msg, level=level)

    def warn(self, msg):
        self.log(msg, "warn")

    # -- results of finished steps: an interrupted analysis goes on where it stopped
    def step(self, name, inputs, make, needed=True, empty=None):
        """The stored result when it was made from the same inputs, else make(). A step the cut can live without
        (needed=False) may fail: it is reported and `empty` is used, but not stored, so the next run tries again."""
        f = self.dir / "steps" / f"{name}.json"
        mark = hashlib.sha1(json.dumps(inputs, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
        got = read_json(f)
        if got and got.get("mark") == mark:
            return got["data"]
        try:
            data = make()
        except InterruptedError:
            raise
        except Exception as e:
            if needed:
                raise
            self.warn(f"Krok „{name.rpartition('/')[2]}“ se nepovedl ({e}) – pokračuju bez něj.")
            return empty
        write_json(f, {"mark": mark, "data": data})
        return data
