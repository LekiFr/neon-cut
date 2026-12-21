"""Local web app: JSON API, live events (SSE), video streaming with Range, native folder picker."""
import json
import mimetypes
import queue
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import story, download, learn, manual, media, pipeline
from .config import APP_DIR, DEFAULTS, STYLES, WEB_DIR, load_settings, save_settings
from .project import Project

UNIT_KEYS = ("id", "take", "s", "e", "text", "story", "selected", "hook", "strong", "meme", "mention", "conf")


def public(p):
    """Snapshot of the state for the app. A running job may change the state meanwhile: copy it whole, retry."""
    for attempt in range(5):
        try:
            return _public(p)
        except RuntimeError:                   # "dictionary changed size during iteration"
            if attempt == 4:
                raise


def _public(p):
    st = json.loads(json.dumps(p.state, ensure_ascii=False))
    st["units"] = [{k: u.get(k) for k in UNIT_KEYS} for u in st.get("units", [])]
    tl = st.get("timeline")
    if tl:
        st["timeline"] = dict(tl, clips=[{k: v for k, v in c.items() if k != "words"} for c in tl["clips"]])
    st["has_auto"] = bool(st.pop("timeline_auto", None))     # the saved automatic cut stays on the server
    st["busy"] = p.busy()
    st["opts"] = p.options()
    return st


def pick(kind):
    """Native Windows dialog (tkinter) – runs in its own thread so the server stays responsive."""
    res = {}

    def go():
        import tkinter as tk
        from tkinter import filedialog
        r = tk.Tk(); r.withdraw(); r.attributes("-topmost", True)
        types = {"media": [("Zvuk, obrázek, video", "*.mp3 *.wav *.ogg *.m4a *.flac *.png *.jpg *.jpeg *.webp *.mp4 *.mov *.webm"),
                           ("Vše", "*.*")]}.get(kind, [("Video", "*.mp4 *.mkv *.mov *.avi *.mpg *.mpeg *.ts *.vob *.webm *.flv *.wmv *.m4v"), ("Vše", "*.*")])
        if kind == "folder":
            res["path"] = filedialog.askdirectory()
        elif kind == "media":                              # several files at once into the media bin
            res["paths"] = list(filedialog.askopenfilenames(filetypes=types))
        else:
            res["path"] = filedialog.askopenfilename(filetypes=types)
        r.destroy()
    t = threading.Thread(target=go)
    t.start(); t.join()
    return res.get("paths", []) if kind == "media" else res.get("path") or ""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _trusted(self, post=False):
        """Only the app's own page may talk to the server: not another website open in the browser (cross-site
        request), nor a foreign domain pointed at 127.0.0.1 (DNS rebinding)."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if (self.headers.get("Host") or "").lower() not in hosts:
            return False
        origin = self.headers.get("Origin")
        if origin and origin.lower() not in {f"http://{h}" for h in hosts}:
            return False
        if (self.headers.get("Sec-Fetch-Site") or "none") not in ("same-origin", "none"):
            return False
        if post and not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            return False                       # forces a CORS preflight, which this server never answers
        return True

    def _fail(self, e):
        """An unexpected error: answer it (the browser would wait for ever) and close the connection."""
        self.close_connection = True
        try:
            self._send(500, {"error": str(e) or type(e).__name__})
        except OSError:
            pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _file(self, path):
        path = Path(path)
        if not path.is_file():
            return self._send(404, {"error": "nenalezeno"})
        size = path.stat().st_size
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        a, b = 0, size - 1
        if rng:
            a = int(rng[1] or 0)
            b = min(size - 1, int(rng[2])) if rng[2] else min(size - 1, a + 8 * 1024 * 1024)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        if path.suffix in (".js", ".css", ".html"):        # a new version of the app is picked up without Ctrl+F5
            self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(b - a + 1))
        if rng:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(a)
            left = b - a + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def do_GET(self):
        if not self._trusted():
            return self._send(403, {"error": "zakázáno"})
        u = urllib.parse.urlparse(self.path)
        parts = [urllib.parse.unquote(x) for x in u.path.strip("/").split("/")]
        try:
            if u.path == "/":
                return self._file(WEB_DIR / "index.html")
            if parts[0] == "web":
                f = (WEB_DIR / "/".join(parts[1:])).resolve()
                return self._file(f) if WEB_DIR.resolve() in f.parents else self._send(403, {})
            if parts[:2] == ["api", "zlata"] or (parts[0] == "zlata" and len(parts) == 3):     # zlatá sada (zlata_web.py)
                from . import zlata_web
                code, body = zlata_web.handle("get", parts, urllib.parse.parse_qs(u.query))
                if code == "file":
                    return self._file(body) if body and Path(body).exists() else self._send(404, {})
                return self._send(code, body)
            if parts[:2] == ["api", "kos"]:
                return self._send(200, Project.trash())
            if parts[:2] == ["api", "projects"]:
                from . import zlata                        # how many gold-set moments each project holds (a warning on delete)
                used = {}
                for m in zlata.momenty().values():
                    used[m["projekt"]] = used.get(m["projekt"], 0) + 1
                return self._send(200, [dict(p, zlata=used.get(p["id"], 0)) for p in Project.list_all()])
            if parts[:2] == ["api", "settings"]:
                from creative.channels import library
                return self._send(200, {"settings": load_settings(), "defaults": DEFAULTS, "styles": STYLES,
                                        "channels": library()})
            if parts[:2] == ["api", "pick"]:
                q = urllib.parse.parse_qs(u.query)
                kind = q.get("kind", ["folder"])[0]
                return self._send(200, {"paths": pick(kind)} if kind == "media" else {"path": pick(kind)})
            if parts[:2] == ["api", "p"] and len(parts) >= 3:
                p = Project.get(parts[2])
                if not p:
                    return self._send(404, {"error": "projekt nenalezen"})
                if len(parts) == 3:
                    return self._send(200, public(p))
                if parts[3] == "events":
                    return self._events(p)
            if parts[0] == "src" and len(parts) == 2:            # a file the cut uses (meme / sound / song preview)
                p = Project.get(parts[1])
                want = urllib.parse.parse_qs(u.query).get("p", [""])[0]
                tl = (p.state.get("timeline") or {}) if p else {}
                used = {x.get("path") for k in ("overlays", "sfx", "music") for x in tl.get(k, [])} | \
                    {x["path"] for x in (p.state.get("media") or [])} if p else set()
                return self._file(want) if want and want in used else self._send(404, {})
            if parts[0] == "media" and len(parts) == 3:          # a file of the project's media bin (images for thumbnails)
                p = Project.get(parts[1])
                bin_ = (p.state.get("media") or []) if p else []
                i = int(parts[2]) if parts[2].isdigit() else -1
                return self._file(bin_[i]["path"]) if 0 <= i < len(bin_) else self._send(404, {})
            if parts[0] == "files" and len(parts) == 3:
                p = Project.get(parts[1])
                f = (p.dir / parts[2]).resolve() if p else None
                if p and parts[2] == "frame.jpg" and not f.exists():        # camera editor of older projects
                    t = next((t for t in p.state.get("takes", []) if (t.get("layout") or {}).get("cam")), None)
                    if t:
                        media.thumbnail(t["path"], t["duration"] * 0.4, str(f), 1600)
                return self._file(f) if f and p.dir.resolve() == f.parent else self._send(404, {})
            self._send(404, {"error": "nenalezeno"})
        except ConnectionError:
            pass
        except Exception as e:
            self._fail(e)

    def _events(self, p):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        q = p.subscribe()
        try:
            while True:
                try:
                    ev = q.get(timeout=15)
                    self.wfile.write(f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except ConnectionError:
            pass
        finally:
            p.unsubscribe(q)

    def do_POST(self):
        if not self._trusted(post=True):
            self.close_connection = True
            return self._send(403, {"error": "zakázáno"})
        parts = self.path.strip("/").split("/")
        try:
            b = self._body()
            if parts[:2] == ["api", "kos"] and len(parts) == 3:
                try:
                    if parts[2] == "obnovit":
                        return self._send(200, {"ok": True, "id": Project.restore(str(b.get("name") or ""))})
                    if parts[2] == "smazat":
                        Project.purge(str(b.get("name") or ""))
                        return self._send(200, {"ok": True})
                    if parts[2] == "vysypat":
                        Project.purge()
                        return self._send(200, {"ok": True})
                except (ValueError, RuntimeError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(404, {})
            if parts[:3] == ["api", "projects", "delete"]:
                try:
                    Project.delete(str(b.get("id") or ""))
                except (ValueError, RuntimeError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"ok": True})
            if parts[:2] == ["api", "projects"]:
                return self._send(200, {"id": Project.create(b.get("name") or "Nový střih").id})
            if parts[:2] == ["api", "settings"]:
                return self._send(200, save_settings(b))
            if parts[:2] == ["api", "zlata"]:
                from . import zlata_web
                return self._send(*zlata_web.handle("post", parts, b))
            if parts[:2] != ["api", "p"] or len(parts) < 4:
                return self._send(404, {})
            p = Project.get(parts[2])
            if not p:
                return self._send(404, {"error": "projekt nenalezen"})
            act = parts[3]
            if act == "stop":
                p.stop = True
                return self._send(200, {"ok": True})
            if p.busy():
                return self._send(409, {"error": "Na projektu právě něco běží."})
            if act == "setup":
                folder = (b.get("footage_dir") or "").strip()
                if not folder or not (download.is_url(folder) or Path(folder).exists()):
                    return self._send(400, {"error": "Složka, soubor ani odkaz se záznamem neexistuje."})
                if b.get("assets_dir") and not Path(b["assets_dir"]).is_dir():
                    return self._send(400, {"error": "Složka asset packu neexistuje."})
                own = APP_DIR / "asset pack"               # the full installer's pack: used when the field is left empty
                p.state.update(footage_dir=folder, assets_dir=(b.get("assets_dir") or "").strip() or (str(own) if own.is_dir() else ""),
                               name=b.get("name") or p.state["name"])
                p.state["options"].update({k: v for k, v in (b.get("options") or {}).items() if k in DEFAULTS})
                p.save()
                p.run_job(pipeline.analyze)
            elif act == "options":
                p.state["options"].update({k: v for k, v in b.items() if k in DEFAULTS})
                p.save()
            elif act == "select":
                sel = b.get("stories", {})
                usel = b.get("units", {})
                for s in p.state["stories"]:
                    if s["id"] in sel:
                        s["selected"] = bool(sel[s["id"]])
                        for u in p.state["units"]:
                            if u["story"] == s["id"]:
                                u["selected"] = s["selected"]
                for u in p.state["units"]:
                    if u["id"] in usel:
                        u["selected"] = bool(usel[u["id"]])
                for s in p.state["stories"]:                # the user's own pick shows in the script too
                    if s["id"] in sel and sel[s["id"]] and not s.get("brain"):
                        s["brain"] = "přidal jsi ručně"
                p.state["scenar"] = story.scenar(p.state["stories"], p.state["units"], p.state.get("dej"))
                p.save()
            elif act == "reselect":
                pipeline.reselect(p)
            elif act == "edit":
                prev, man = bool(b.get("preview")), bool(b.get("manual"))
                p.run_job(lambda pp: pipeline.edit(pp, prev, man))
            elif act == "shorts":                          # clipper: only on request
                p.run_job(pipeline.make_shorts)
            elif act == "davinci":
                p.run_job(pipeline.davinci)
            elif act == "thumbs":
                p.run_job(pipeline.make_thumbs)
            elif act == "manual":
                try:
                    manual.apply(p.state, dict(b, folder=str(p.dir / "user")), p.__dict__.setdefault("undo", []))
                except (ValueError, KeyError, TypeError, OSError) as e:
                    if p.undo and b.get("op") != "undo" and p.undo[-1] == p.state.get("timeline"):
                        p.undo.pop()                       # nothing changed: no empty Ctrl+Z step
                    return self._send(400, {"error": str(e)})
                p.save()
            elif act == "export":
                folder = b.get("folder") or pick("folder")
                if not folder:
                    return self._send(200, {"ok": False})
                return self._send(200, {"ok": True, "path": pipeline.export(p, folder)})
            elif act == "feedback":                        # the user's verdict on the last render
                text = str(b.get("text") or "").strip()[:4000]
                if b.get("verdict") == "learn":                # older app: "✗ Ještě učit" = trash
                    b["verdict"] = "trash"
                if b.get("verdict") not in ("bezva", "ok", "trash"):
                    return self._send(400, {"error": "Vyber Bezva / OK / Trash."})
                o = p.options()
                e = {"at": time.time(), "verdict": b["verdict"], "text": text, "video": b.get("video") or "output",
                     "rendered": p.state.get("rendered"), "style": o.get("style")}
                if text:                                   # notes (any verdict) → what the next cut does differently
                    e["learned"] = learn.learn_feedback(text, p.state.get("timeline"))
                p.state.setdefault("feedback", []).append(e)
                p.save()
                learn.note(dict(e, project=p.id, name=p.state.get("name")))
            elif act == "approve":                         # ✓ / ✗ on one decision before the final
                from . import approve
                items = json.loads((p.dir / "dialog.json").read_text(encoding="utf-8"))["items"]
                it = next((x for x in items if x["id"] == b.get("id")), None)
                if not it or not approve.approvable(it) or not p.state.get("timeline"):
                    return self._send(400, {"error": "Tohle rozhodnutí už ve střihu není."})
                ap = p.state.setdefault("approvals", {})
                if not b.get("ok") and ap.get(it["id"]) is not False:
                    track, gone = approve.remove(p.state["timeline"], it)
                    if track and gone:
                        learn.record({"op": "del", "track": track}, gone, None)     # the program learns from the ✗
                    p.state["manual"] = p.state.get("manual", 0) + 1
                elif b.get("ok") and ap.get(it["id"]) is False:
                    return self._send(400, {"error": "Zamítnuté už je ze střihu venku – vrátí ho nový „Náhled znovu“."})
                ap[it["id"]] = bool(b.get("ok"))
                p.save()
            elif act == "rename":
                p.state["name"] = b.get("name") or p.state["name"]
                p.save()
            else:
                return self._send(404, {})
            return self._send(200, public(p))
        except ConnectionError:
            pass
        except Exception as e:
            self._fail(e)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False                       # on Windows reuse lets a 2nd window bind the same port

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(port=7070):
    srv = Server(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    return srv
