"""The program's own web server: JSON API, live events, video with seeking, Windows file dialogs. It serves only this computer and
only its own page: every request is checked, files outside a project are served only when its cut uses them."""
import json
import mimetypes
import queue
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, fetch, ff, importer, jobs, learn, pipeline, settings
from .brain import genre, llm, speech
from .cut import edits
from .cut import timeline as T
from .out import publish
from .paths import AUDIO_EXT, IMAGE_EXT, VIDEO_EXT, WEB, bare
from .store import Project

PORT, BLOCK, BODY_MAX = 7070, 8 << 20, 4 << 20
_frames = threading.Lock()                                          # one picture at a time: fifty at once would choke the PC
UNIT = ("id", "s", "e", "text", "selected", "cut_why", "gag", "events")


def view(p):
    """The project as the page needs it: no word lists, no saved automatic cut."""
    with p.lock:
        s = p.state
        st = {k: v for k, v in s.items() if k not in ("units", "timeline_auto", "fonts", "analyzed", "timeline")}
        st["units"] = {u["id"]: {k: u[k] for k in UNIT if u.get(k) not in (None, False)} for u in s.get("units", [])}
        tl = s.get("timeline")
        st["timeline"] = {**tl, "clips": [{**{k: c.get(k) for k in ("id", "kind", "take", "src_in", "src_out", "speed", "scene", "start", "frames", "why")}, "near": edits.zoomed(c), "view": edits.shows(c)}
                                                    for c in tl["clips"]]} if tl else None
        st.update(opts=p.options(), can_undo=bool(p.undo), has_auto=bool(s.get("timeline_auto")), here={k: (p.dir / k).exists() for k in ("neon_cut.mp4", "preview.mp4")})
        if tl and s.get("scenes"):
            st["stale"] = s.get("chosen_for") != pipeline.signature(p) and bool(s.get("chosen_for"))
        return bare(st)


def dialog(kind):
    """The Windows dialog over the program's window; [] when the user cancels. The window opens it itself: the Python in the installer has
    no tkinter, so on other computers every such button did nothing and a finished video could not be saved."""
    import webview
    want = {"folder": (), "media": ("Zvuk obrázek video", AUDIO_EXT | IMAGE_EXT | VIDEO_EXT)}.get(kind, ("Video", VIDEO_EXT))
    if webview.windows:
        types = (f"{want[0]} ({';'.join('*' + x for x in sorted(want[1]))})", "Vše (*.*)") if want else ()
        got = webview.windows[0].create_file_dialog(webview.FileDialog.OPEN if want else webview.FileDialog.FOLDER, allow_multiple=kind == "media", file_types=types)
        return [x for x in got or () if x]
    try:                                                            # the page runs in a browser
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        raise ValueError("Okno pro výběr jde otevřít jen v okně programu, ne v prohlížeči.") from None
    out = []

    def go():
        r = tk.Tk()
        r.withdraw()
        r.attributes("-topmost", True)
        types = [(want[0], " ".join("*" + x for x in sorted(want[1]))), ("Vše", "*.*")] if want else []
        try:
            out.extend([filedialog.askdirectory(parent=r)] if not want else filedialog.askopenfilenames(parent=r, filetypes=types) if kind == "media"
                       else [filedialog.askopenfilename(parent=r, filetypes=types)])
        finally:
            r.destroy()
    t = threading.Thread(target=go)
    t.start()
    t.join()
    return [x for x in out if x]


# ---------------------------------------------------------------- what the page can ask for
def system():
    return {"version": __version__, "ai": llm.installed(), "eyes": bool(llm.eyes()), "gpu": llm.gpu() or "", "encoder": ff.encoder("auto"), "isolation": speech.can_isolate(),
            "pack": pipeline.default_pack()}


GET = {
    "projects": lambda q: Project.all(), "trash": lambda q: Project.trash(), "old": lambda q: importer.available(), "learning": lambda q: learn.state(), "system": lambda q: system(),
    "settings": lambda q: {"settings": settings.load(), "styles": settings.STYLES, "genres": {k: v["label"] for k, v in genre.GENRES.items()},
                          "moods": {k: v["mood"] for k, v in genre.GENRES.items()}, "cam_sides": settings.CAM_SIDES,
                           "channels": {k: {x: v.get(x) for x in ("popis", "style", "options")} for k, v in settings.channels().items()}},
}


def _setup(p, b):
    """New footage → analysis."""
    src = str(b.get("footage") or p.state.get("footage") or "").strip().strip('"')
    if not src or not (fetch.is_url(src) or Path(src).exists()):
        raise ValueError("Záznam tu není. Vyber soubor nebo složku, nebo vlož odkaz.")
    pack = str(b.get("assets_dir") or "").strip().strip('"')
    if pack and not Path(pack).is_dir():
        raise ValueError("Složka asset packu neexistuje.")
    p.set(footage=src, assets_dir=pack, options={**p.state["options"], **settings.clean(b.get("options"))})
    if str(b.get("name") or "").strip():
        p.set(name=str(b["name"]).strip()[:120])
    settings.save(p.state["options"])
    settings.keep_glossary(p.options())
    p.save()
    jobs.run(p, "analyze", pipeline.analyze)


def _options(p, b):
    p.set(options={**p.state["options"], **settings.clean(b)})
    if p.state.get("scenes") and not (set(settings.clean(b)) <= {"cam_x", "cam_y", "cam_w", "cam_border", "bitrate", "res", "encoder"}):
        pipeline.select(p)
    p.save()


def _select(p, b):
    if b.get("again"):                                              # forget the choices by hand
        p.set(by_hand={})
        pipeline.select(p, {})
    else:
        want = {str(k): bool(v) for k, v in (b.get("scenes") or {}).items() if any(s["id"] == k for s in p.state["scenes"])}
        pipeline.select(p, want)
    p.save()


def _render(p, b):
    if not p.state.get("scenes") and not p.state.get("timeline"):
        raise ValueError("Nejdřív nech záznam projít.")
    preview, recut = bool(b.get("preview")), bool(b.get("recut"))
    jobs.run(p, "preview" if preview else "final", lambda pp, job: pipeline.make(pp, job, preview, recut))


def _media(p, b):
    """The user's own files for the editor."""
    have = p.state.setdefault("media", [])
    if b.get("remove"):
        p.set(media=[m for m in have if m["path"] != b["remove"]])
    from .cut.edits import kind_of
    for f in [Path(str(x)) for x in b.get("paths") or []]:
        kind = kind_of(f)
        if kind and f.is_file() and not any(m["path"] == str(f) for m in have):
            m = {"path": str(f), "name": f.name, "kind": kind}
            if kind != "image":
                m["dur"] = round(ff.duration(f) or 0, 2)
            have.append(m)
    p.set(media=p.state["media"])
    p.save()


def _verdict(p, b):
    """✓ or ✗ on something the program put in: ✗ takes it out of the cut and is remembered."""
    x = next((x for x in (p.state.get("timeline") or {}).get("items", []) if x["id"] == b.get("id")), None)
    if not x:
        raise ValueError("Tahle věc už ve střihu není.")
    ok = bool(b.get("ok"))
    if not ok:
        pipeline.edit(p, {"op": "del", "ids": [x["id"]]})
    else:
        p.set(approvals={**(p.state.get("approvals") or {}), x["id"]: True})
        p.save()


def _feedback(p, b):
    if b.get("verdict") not in ("bezva", "ok", "trash"):
        raise ValueError("Vyber, jak se video povedlo.")
    text, tl, done = str(b.get("text") or "").strip()[:4000], p.state.get("timeline"), 0
    same = tl and abs((p.state.get("report") or {}).get("duration", 0) - T.seconds(tl)) < 1      # his times are of the finished video
    got, missed, ops = learn.remark(text, tl if same else None)
    for op in ops:
        try:
            edits.apply(p, op)
            done += 1
        except ValueError:                                          # two remarks about one thing
            pass
    p.set(feedback=(p.state.get("feedback") or []) + [{"at": time.time(), "verdict": b["verdict"], "text": text, "learned": got}])
    p.save()
    return {"learned": got, "missed": missed, "done": done}


def _export(p, b):
    folder = b.get("folder") or next(iter(dialog("folder")), None)
    if not folder:
        return {"path": None}
    path = publish.export(p, folder)
    p.log(f"Uloženo do {path}")
    pipeline.show(path)
    return {"path": path}


def _rename(p, b):
    if not str(b.get("name") or "").strip():
        raise ValueError("Projekt musí mít jméno.")
    p.set(name=str(b["name"]).strip()[:120])
    p.save()


def _show(p, b):
    f = Path(p.state.get("premiere") or "-") if b.get("what") == "premiere" else p.dir / (p.state.get("output") or "project.json")
    if not f.is_file():
        raise ValueError("Soubor tu není.")
    pipeline.show(f)


# what can be done with a project
ACT = {"setup": _setup, "options": _options, "select": _select, "render": _render, "edit": pipeline.edit, "media": _media, "verdict": _verdict, "feedback": _feedback,
       "export": _export, "rename": _rename, "shorts": lambda p, b: jobs.run(p, "shorts", pipeline.make_shorts), "thumbs": lambda p, b: jobs.run(p, "thumbs", pipeline.make_thumbs),
       "premiere": lambda p, b: jobs.run(p, "premiere", pipeline.make_premiere), "show": _show}


def _learning(b):
    if b.get("op") == "test":
        if jobs.running():
            raise ValueError("Počkej, až doběhne střih, test potřebuje celý počítač.")
        return learn.test()
    if b.get("op") == "approve":
        return learn.approve()
    if b.get("op") == "back":
        return learn.back(b.get("version") or 0)
    if b.get("op") == "drop":
        return learn.drop(str(b.get("path") or ""))
    raise ValueError("Neznámý krok učení.")


POST = {"projects": lambda b: {"id": Project.create(str(b.get("name") or "")).id}, "projects/delete": lambda b: Project.delete(str(b.get("id") or "")),
        "projects/import": lambda b: {"id": importer.bring(b.get("id") or "").id}, "trash/restore": lambda b: {"id": Project.restore(b.get("name") or "")},
        "trash/purge": lambda b: Project.purge(str(b["name"]) if b.get("name") else None), "settings": lambda b: settings.save(b), "learning": _learning,
        "pick": lambda b: {"paths": dialog(b.get("kind"))}}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 120

    def log_message(self, *a):
        pass

    def reply(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def trusted(self, post):
        """Only our own page: not another site open in a browser, nor a foreign name pointed at 127.0.0.1."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return ((self.headers.get("Host") or "").lower() in hosts and (not origin or origin.lower() in {f"http://{h}" for h in hosts})
                and (self.headers.get("Sec-Fetch-Site") or "none") in ("same-origin", "none")
                and (not post or (self.headers.get("Content-Type") or "").lower().startswith("application/json")))

    def answer(self, make):
        try:
            data = make()
            if data is not NotImplemented:
                self.reply(200, {"ok": True} if data is None else data)
        except ConnectionError:
            self.close_connection = True
        except (ValueError, RuntimeError) as e:                     # said to the user as it is
            self.reply(400, {"error": str(e)})
        except Exception as e:
            self.close_connection = True
            try:
                self.reply(500, {"error": jobs.explain(e)})
            except OSError:
                pass

    def file(self, path):
        path = Path(path)
        if not path.is_file():
            self.reply(404, {"error": "Soubor tu není."})
            return NotImplemented
        size, m = path.stat().st_size, re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        a, b = 0, size - 1
        if m and (m[1] or m[2]):
            if m[1]:
                a = int(m[1])
                b = min(size - 1, int(m[2]) if m[2] else a + BLOCK)
            else:
                a = max(0, size - int(m[2]))
            if a > b:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return NotImplemented
        else:
            m = None
        self.send_response(206 if m else 200)
        kind = {".js": "text/javascript", ".mkv": "video/x-matroska", ".webp": "image/webp"}.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith("text/") else ""))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")               # a new version of the program shows at once
        self.send_header("Content-Length", str(b - a + 1))
        if m:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        while a <= b:                                               # opened again for every piece: a paused player would hold the video
            try:
                with open(path, "rb") as f:                         # open and the new one could not take its place
                    f.seek(a)
                    x = f.read(min(1 << 20, b - a + 1))
            except OSError:                                         # gone in the middle: an error message now would be a part of the video
                x = b""
            if not x:                                               # it did and it is shorter
                self.close_connection = True
                break
            self.wfile.write(x)
            a += len(x)
        return NotImplemented

    def events(self, p):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        q = queue.Queue()
        p.listeners.append(q)
        try:
            while True:
                try:
                    self.wfile.write(f"data: {json.dumps(q.get(timeout=15), ensure_ascii=False)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except OSError:
            self.close_connection = True
        finally:
            p.listeners.remove(q)
        return NotImplemented

    def project(self, pid):
        p = Project.get(pid)
        if not p:
            raise ValueError("Takový projekt neexistuje.")
        return p

    def do_GET(self):
        if not self.trusted(False):
            self.close_connection = True
            return self.reply(403, {"error": "zakázáno"})
        u = urllib.parse.urlparse(self.path)
        parts, q = [urllib.parse.unquote(x) for x in u.path.strip("/").split("/")], {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        self.answer(lambda: self.get(parts, q))

    def get(self, parts, q):
        if parts == [""]:
            return self.file(WEB / "index.html")
        if parts[0] == "web":
            f = WEB.joinpath(*parts[1:]).resolve()
            return self.file(f if WEB.resolve() in f.parents else "")
        if parts[0] == "api" and len(parts) == 2 and parts[1] in GET:
            return GET[parts[1]](q)
        if parts[:2] == ["api", "p"] and len(parts) == 3:
            p = self.project(parts[2])
            pipeline.find_takes(p)
            return view(p)
        if parts[:2] == ["api", "p"] and len(parts) == 4 and parts[3] == "events":
            return self.events(self.project(parts[2]))
        if parts[0] == "p" and len(parts) == 3:                     # a file of the project itself
            p = self.project(parts[1])
            f = (p.dir / parts[2]).resolve()
            return self.file(f if f.parent == p.dir.resolve() and f.suffix in (".mp4", ".jpg") else "")
        if parts[0] == "frame" and len(parts) == 4:                 # a picture from the recording: /frame/<project>/<take>/<second>
            p = self.project(parts[1])
            t = next((t for t in p.state.get("takes", []) if t["id"] == parts[2]), None)
            at, w = max(0.0, float(parts[3])), 1280 if q.get("big") else 320
            with _frames:
                f = ff.frame(t["path"], at, p.dir / "frames" / t["id"] / f"view_{w}_{int(at * 10)}.jpg", w) if t else None
            return self.file(f or "")
        if parts[0] == "src" and len(parts) == 2:                   # a meme or a sound for its preview: only what this project uses
            p = self.project(parts[1])
            ok = {x.get("path") for x in (p.state.get("timeline") or {}).get("items", [])} | {m["path"] for m in p.state.get("media", [])}
            return self.file(q.get("p") if q.get("p") in ok else "")
        self.reply(404, {"error": "nenalezeno"})
        return NotImplemented

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not self.trusted(True) or n > BODY_MAX:
            self.close_connection = True
            return self.reply(403, {"error": "zakázáno"})
        raw, parts = self.rfile.read(n), urllib.parse.urlparse(self.path).path.strip("/").split("/")
        self.answer(lambda: self.post(parts, raw))

    def post(self, parts, raw):
        b = json.loads(raw or b"{}")
        if not isinstance(b, dict):
            raise ValueError("Požadavek nedává smysl.")
        if parts[0] == "api" and "/".join(parts[1:]) in POST:
            return POST["/".join(parts[1:])](b)
        if parts[:2] == ["api", "p"] and len(parts) == 4:
            p, act = self.project(parts[2]), parts[3]
            if act == "stop":
                p.stop = True
                return None
            if act in ACT:
                if p.state.get("status") == "running" and act not in ("rename", "show"):
                    raise ValueError("Počkej, až doběhne, co se právě dělá, nebo to zastav.")
                got = ACT[act](p, b)
                return {**view(p), **(got if isinstance(got, dict) else {})}
        self.reply(404, {"error": "nenalezeno"})
        return NotImplemented


class Server(ThreadingHTTPServer):
    allow_reuse_address = False                                     # on Windows reuse would let a second program take the same port
    daemon_threads = True

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(port=PORT):
    return Server(("127.0.0.1", port), Handler)
