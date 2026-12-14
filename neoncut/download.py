"""Recording from a link: Úschovna, WeTransfer, Google Drive, Dropbox, OneDrive, a direct file URL, or any page
that links to the file (also YouTube / Twitch via yt-dlp). Streams to disk with resume (a 49 GB recording over a
flaky line), checks free space first, unpacks a ZIP of several files. Only the given link is contacted."""
import http.cookiejar
import json
import re
import shutil
import time
import urllib.parse
import urllib.request
import zipfile
from html import unescape
from pathlib import Path

from .config import VIDEO_EXT

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"
CHUNK = 8 * 1024 * 1024
FILE_TYPES = re.compile(r"^(video/|audio/|application/(octet-stream|zip|x-zip|force-download|binary|x-matroska))")


def is_url(s):
    return bool(re.match(r"https?://", (s or "").strip(), re.I))


class Fetcher:
    def __init__(self, folder, progress, log):
        self.folder, self.progress, self.log = Path(folder), progress, log
        self.folder.mkdir(parents=True, exist_ok=True)
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def open(self, url, data=None, headers=None, start=0):
        h = {"User-Agent": UA, "Accept": "*/*", **(headers or {})}
        if start:
            h["Range"] = f"bytes={start}-"
        if isinstance(data, dict):
            data, h["Content-Type"] = json.dumps(data).encode(), "application/json"
        return self.op.open(urllib.request.Request(url, data=data, headers=h), timeout=60)

    # ------------------------------------------------------------------ services
    def direct(self, url):
        """Known services → a URL that serves the file itself (or None: look at the page)."""
        u = urllib.parse.urlparse(url)
        host = u.netloc.lower()
        if "drive.google.com" in host or "docs.google.com" in host:
            m = re.search(r"/d/([\w-]{20,})", u.path) or re.search(r"[?&]id=([\w-]{20,})", url)
            if m:      # confirm=t skips the "too big to scan for viruses" page
                return f"https://drive.usercontent.google.com/download?id={m[1]}&export=download&confirm=t"
        if "dropbox.com" in host:
            q = dict(urllib.parse.parse_qsl(u.query)); q["dl"] = "1"
            return urllib.parse.urlunparse(u._replace(query=urllib.parse.urlencode(q)))
        if "1drv.ms" in host or "onedrive.live.com" in host or "sharepoint.com" in host:
            return url + ("&" if "?" in url else "?") + "download=1"
        if "we.tl" in host or "wetransfer.com" in host:
            return self.wetransfer(url)
        return None

    def wetransfer(self, url):
        """The browser's own flow: short link → /downloads/<id>/<hash> → API gives a direct link."""
        r = self.open(url)
        final = r.geturl()
        r.close()
        m = re.search(r"/downloads/(\w+)/(?:(\w+)/)?(\w+)", final)
        if not m:
            return None
        tid, rid, sec = m[1], m[2], m[3]
        body = {"intent": "entire_transfer", "security_hash": sec}
        if rid:
            body["recipient_id"] = rid
        r = self.open(f"https://wetransfer.com/api/v4/transfers/{tid}/download", data=body,
                      headers={"X-Requested-With": "XMLHttpRequest", "Referer": final})
        return json.loads(r.read()).get("direct_link")

    def links(self, url, html):
        """Download links on a page (Úschovna and the like): file names, 'stáhnout', 'download', ZIP."""
        out = []
        for href, text in re.findall(r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", html, re.I | re.S):
            href = urllib.parse.urljoin(url, unescape(href))
            text = re.sub(r"<[^>]+>", " ", text).lower()
            score = (3 if re.search(r"\.(mp4|mkv|mov|avi|webm|flv|m4v|zip)(\?|$)", href, re.I) else 0) + \
                (2 if re.search(r"st[aá]hn|download|zip", href + " " + text, re.I) else 0)
            if score and href.startswith("http") and href != url:
                out.append((score, href))
        out += [(4, unescape(m)) for m in re.findall(r"https?://[^\"'\s<>]+\.(?:mp4|mkv|mov|zip)(?:\?[^\"'\s<>]*)?", html)]
        seen, res = set(), []
        for _, h in sorted(out, key=lambda x: -x[0]):
            if h not in seen:
                seen.add(h)
                res.append(h)
        return res[:6]

    # ------------------------------------------------------------------ streaming
    def stream(self, url, referer=None):
        """Download to the folder; resumes a .part file. Returns the file, or None when the URL is a web page."""
        r = self.open(url, headers={"Referer": referer} if referer else None)
        ctype = (r.headers.get("Content-Type") or "").lower()
        disp = r.headers.get("Content-Disposition") or ""
        if "text/html" in ctype and "attachment" not in disp:
            return None, r.read(3_000_000).decode("utf-8", "replace")
        m = re.search(r"filename\*=UTF-8''([^;]+)", disp) or re.search(r'filename="?([^";]+)"?', disp)
        name = urllib.parse.unquote(m[1] if m else Path(urllib.parse.urlparse(r.geturl()).path).name) or "zaznam.mp4"
        name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip() or "zaznam.mp4"
        total = int(r.headers.get("Content-Length") or 0)
        dst, part = self.folder / name, self.folder / (name + ".part")
        if dst.exists() and total and dst.stat().st_size == total:
            r.close()
            return dst, None
        free = shutil.disk_usage(self.folder).free
        if total and total > free - 2e9:
            r.close()
            raise RuntimeError(f"Málo místa na disku: záznam má {total / 1e9:.1f} GB, volných je {free / 1e9:.1f} GB.")
        done = part.stat().st_size if part.exists() else 0
        if done:                                   # continue where the last attempt stopped
            r.close()
            r = self.open(url, headers={"Referer": referer} if referer else None, start=done)
            if r.status != 206:
                done = 0
            elif total == 0:
                total = done + int(r.headers.get("Content-Length") or 0)
        else:
            total = total or 0
        mode = "ab" if done else "wb"
        t0, got0 = time.time(), done
        with open(part, mode) as f:
            while True:
                b = r.read(CHUNK)
                if not b:
                    break
                f.write(b)
                done += len(b)
                sp = (done - got0) / max(0.5, time.time() - t0)
                eta = f", zbývá ~{(total - done) / sp / 60:.0f} min" if total and sp > 0 else ""
                self.progress(done / total if total else 0.0,
                              f"Stahuji {name}: {done / 1e9:.2f}" + (f" / {total / 1e9:.2f}" if total else "") +
                              f" GB · {sp / 1e6:.1f} MB/s{eta}")
        r.close()
        if total and done < total:
            raise RuntimeError("Stahování se přerušilo – spusť analýzu znovu, naváže tam, kde skončilo.")
        part.replace(dst)
        return dst, None

    def ytdlp(self, url, generic=False):
        import yt_dlp

        def hook(d):
            if d.get("status") == "downloading":
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                self.progress(d.get("downloaded_bytes", 0) / tot if tot else 0.0, "Stahuji " + (d.get("filename") or "")[-60:])
        opts = {"outtmpl": str(self.folder / "%(title).80s.%(ext)s"), "format": "bv*+ba/b", "merge_output_format": "mp4",
                "progress_hooks": [hook], "quiet": True, "noprogress": True, "continuedl": True, "noplaylist": True}
        if not generic:
            opts["allowed_extractors"] = ["default", "-generic"]
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=True)
            return Path(y.prepare_filename(info)).with_suffix(".mp4") if info else None

    # ------------------------------------------------------------------ main
    def fetch(self, url):
        url = url.strip()
        self.log("Stahuji záznam z odkazu…")
        target = self.direct(url) or url
        f, html = self.stream(target, referer=url)
        if f is None:
            for link in self.links(target, html or ""):       # a share page: follow its download link
                try:
                    f, _ = self.stream(link, referer=target)
                except OSError:
                    continue
                if f:
                    break
        if f is None:
            for generic in (False, True):                   # video sites (YouTube, Twitch…) and pages with a player
                try:
                    f = self.ytdlp(url, generic)
                    if f and f.exists():
                        break
                except Exception:
                    f = None
        if f is None or not f.exists():
            raise RuntimeError("Z odkazu se nepodařilo stáhnout video. Zkus přímý odkaz ke stažení, nebo soubor stáhni ručně.")
        if f.suffix.lower() == ".zip":                      # Úschovna / WeTransfer pack several files into one ZIP
            with zipfile.ZipFile(f) as z:
                vids = [n for n in z.namelist() if Path(n).suffix.lower() in VIDEO_EXT]
                if not vids:
                    raise RuntimeError("V ZIPu není žádné video.")
                for n in vids:
                    out = self.folder / Path(n).name
                    if not out.exists():
                        with z.open(n) as src, open(out, "wb") as dst:
                            shutil.copyfileobj(src, dst, CHUNK)
            f.unlink()
        vids = sorted(p for p in self.folder.iterdir() if p.suffix.lower() in VIDEO_EXT)
        if not vids:
            raise RuntimeError("Stažený soubor není video.")
        self.log(f"Staženo: {', '.join(v.name for v in vids)} ({sum(v.stat().st_size for v in vids) / 1e9:.1f} GB).")
        return self.folder if len(vids) > 1 else vids[0]


def fetch(url, folder, progress=lambda f, m: None, log=print):
    return Fetcher(folder, progress, log).fetch(url)


if __name__ == "__main__":       # self-check with a local web server: share page → link, resume, ZIP
    import http.server
    import tempfile
    import threading
    root = Path(tempfile.mkdtemp())
    (root / "zaznam.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(3_000_000))
    with zipfile.ZipFile(root / "balik.zip", "w") as z:
        z.writestr("a.mp4", b"x" * 1000); z.writestr("b.mkv", b"y" * 1000); z.writestr("info.txt", "hi")
    (root / "zasilka.html").write_text('<html><a href="/nic">Domů</a><a href="/zaznam.mp4">Stáhnout soubor</a></html>')

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(s, *a, **k):
            super().__init__(*a, directory=str(root), **k)

        def log_message(s, *a):
            pass

        def guess_type(s, p):
            return "video/mp4" if str(p).endswith(".mp4") else "application/zip" if str(p).endswith(".zip") else "text/html"
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    out = Path(tempfile.mkdtemp())
    f = fetch(base + "/zasilka.html", out / "1", log=lambda m: None)
    assert f.name == "zaznam.mp4" and f.stat().st_size == 3_000_012, f
    (root / "muj zaznam.mp4").write_bytes(b"v" * 100)
    assert fetch(base + "/muj%20zaznam.mp4", out / "4", log=lambda m: None).name == "muj zaznam.mp4"
    (out / "2").mkdir()
    (out / "2" / "zaznam.mp4.part").write_bytes((root / "zaznam.mp4").read_bytes()[:1_000_000])   # broken download
    f = fetch(base + "/zaznam.mp4", out / "2", log=lambda m: None)
    assert f.read_bytes() == (root / "zaznam.mp4").read_bytes()
    f = fetch(base + "/balik.zip", out / "3", log=lambda m: None)
    assert f.is_dir() and sorted(p.name for p in f.iterdir()) == ["a.mp4", "b.mkv"]
    assert Fetcher(out, None, None).direct("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/view?usp=sharing") \
        == "https://drive.usercontent.google.com/download?id=1AbCdEfGhIjKlMnOpQrStUvWxYz012345&export=download&confirm=t"
    assert "dl=1" in Fetcher(out, None, None).direct("https://www.dropbox.com/scl/fi/abc/x.mp4?rlkey=k&dl=0")
    srv.shutdown()
    print("download ok")
