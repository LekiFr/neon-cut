"""A recording from a link: Úschovna, WeTransfer, Google Drive, Dropbox, OneDrive, a direct file, or a page yt-dlp knows.
Goes on where a broken download stopped, looks at the free space first, unpacks a ZIP. Only the given link is contacted."""
import http.cookiejar
import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from html import unescape
from pathlib import Path

from .paths import VIDEO_EXT, ffmpeg, replace

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"
BLOCK = 8 << 20
FAIL = "Z odkazu se nepodařilo stáhnout video. Zkus přímý odkaz ke stažení, nebo soubor stáhni v prohlížeči."


def is_url(s):
    return bool(re.match(r"https?://", (s or "").strip(), re.I))


class Fetcher:
    def __init__(self, folder, progress):
        self.folder, self.progress = Path(folder), progress
        self.folder.mkdir(parents=True, exist_ok=True)
        self.web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def open(self, url, referer=None, data=None, start=0):
        h = {"User-Agent": AGENT, "Accept": "*/*"}
        if referer:
            h["Referer"] = referer
        if start:
            h["Range"] = f"bytes={start}-"
        if data is not None:
            data = json.dumps(data).encode()
            h.update({"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest"})
        return self.web.open(urllib.request.Request(url, data=data, headers=h), timeout=60)

    def direct(self, url):
        """What the known services serve the file itself from; the link as it is for others."""
        u = urllib.parse.urlparse(url)
        host = u.netloc.lower()
        at = lambda *names: any(host == n or host.endswith("." + n) for n in names)
        if at("drive.google.com", "docs.google.com"):
            m = re.search(r"/d/([\w-]{20,})", u.path) or re.search(r"[?&]id=([\w-]{20,})", url)
            return f"https://drive.usercontent.google.com/download?id={m[1]}&export=download&confirm=t" if m else url
        if at("dropbox.com"):
            return urllib.parse.urlunparse(u._replace(query=urllib.parse.urlencode({**dict(urllib.parse.parse_qsl(u.query)), "dl": "1"})))
        if at("1drv.ms", "onedrive.live.com", "sharepoint.com"):
            return url + ("&" if "?" in url else "?") + "download=1"
        if at("we.tl", "wetransfer.com"):
            with self.open(url) as r:
                final = r.geturl()
            m = re.search(r"/downloads/(\w+)/(?:(\w+)/)?(\w+)", final)
            if m:
                body = {"intent": "entire_transfer", "security_hash": m[3], **({"recipient_id": m[2]} if m[2] else {})}
                with self.open(f"https://wetransfer.com/api/v4/transfers/{m[1]}/download", final, body) as r:
                    return json.loads(r.read()).get("direct_link") or url
        return url

    def links(self, url, html):
        """Download links on a share page, the likeliest first."""
        found = {}
        for href, text in re.findall(r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", html, re.I | re.S):
            href, text = urllib.parse.urljoin(url, unescape(href)), re.sub(r"<[^>]+>", " ", text)
            points = 3 * bool(re.search(r"\.(mp4|mkv|mov|avi|webm|flv|m4v|zip)(\?|$)", href, re.I)) + 2 * bool(re.search(r"st[aá]hn|download|zip", f"{href} {text}", re.I))
            if points and href.startswith("http") and href != url:
                found[href] = max(points, found.get(href, 0))
        for m in re.findall(r"https?://[^\"'\s<>]+\.(?:mp4|mkv|mov|zip)(?:\?[^\"'\s<>]*)?", html):
            found[unescape(m)] = 4
        return sorted(found, key=lambda h: -found[h])[:6]

    def stream(self, url, referer=None):
        """(file, None) or (None, the page's HTML)."""
        r = self.open(url, referer)
        kind, disp = (r.headers.get("Content-Type") or "").lower(), r.headers.get("Content-Disposition") or ""
        if "text/html" in kind and "attachment" not in disp:
            with r:
                return None, r.read(3_000_000).decode("utf-8", "replace")
        m = re.search(r"filename\*=UTF-8''([^;]+)", disp) or re.search(r'filename="?([^";]+)"?', disp)
        name = urllib.parse.unquote(m[1] if m else Path(urllib.parse.urlparse(r.geturl()).path).name)
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", name).strip(" .")[-120:] or "zaznam.mp4"      # never a path from outside
        total, dst, part = int(r.headers.get("Content-Length") or 0), self.folder / name, self.folder / f"{name}.part"
        done = part.stat().st_size if part.exists() else 0
        if dst.exists() and total and dst.stat().st_size == total:
            r.close()
            return dst, None
        free = shutil.disk_usage(self.folder).free
        if total - done > free - 2e9:
            r.close()
            raise RuntimeError(f"Málo místa na disku: záznam má {total / 1e9:.1f} GB, volných je {free / 1e9:.1f} GB.")
        if done:
            r.close()
            try:
                r = self.open(url, referer, start=done)
            except urllib.error.HTTPError as e:
                if e.code != 416:
                    raise
                part.unlink()                                       # the rest of a different file
                return self.stream(url, referer)
            if r.status != 206:
                done = 0
            elif not total:
                total = done + int(r.headers.get("Content-Length") or 0)
        t0, had = time.time(), done
        with r, open(part, "ab" if done else "wb") as f:
            while b := r.read(BLOCK):
                f.write(b)
                done += len(b)
                speed = (done - had) / max(0.5, time.time() - t0)
                self.progress(done / total if total else 0.0, f"Stahuju {name}: {done / 1e9:.2f}" + (f" z {total / 1e9:.2f}" if total else "") + f" GB, {speed / 1e6:.1f} MB/s")
        if total and done < total:
            raise RuntimeError("Stahování se přerušilo. Spusť analýzu znovu, naváže tam, kde skončilo.")
        replace(part, dst)
        return dst, None

    def site(self, url):
        """Video sites and pages with a player."""
        import yt_dlp

        def hook(d):
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if d.get("status") == "downloading":
                self.progress(d.get("downloaded_bytes", 0) / total if total else 0.0, "Stahuju " + Path(d.get("filename") or "").name[-60:])
        with yt_dlp.YoutubeDL({"outtmpl": str(self.folder / "%(title).80s.%(ext)s"), "format": "bv*+ba/b", "merge_output_format": "mp4", "progress_hooks": [hook],
                               "quiet": True, "noprogress": True, "continuedl": True, "noplaylist": True, "ffmpeg_location": ffmpeg()}) as y:
            f = Path(y.prepare_filename(y.extract_info(url, download=True))).with_suffix(".mp4")
        return f if f.exists() else None

    def fetch(self, url):
        url = url.strip()
        target = self.direct(url)
        f, page = self.stream(target, url)
        for link in self.links(target, page) if page else []:
            try:
                f, _ = self.stream(link, target)
            except OSError:
                continue
            if f:
                break
        if not f:
            try:
                f = self.site(url)
            except InterruptedError:
                raise
            except Exception as e:
                raise RuntimeError(FAIL) from e
        if not f:
            raise RuntimeError(FAIL)
        if f.suffix.lower() == ".zip":
            with zipfile.ZipFile(f) as z:
                for n in [n for n in z.infolist() if Path(n.filename).suffix.lower() in VIDEO_EXT]:
                    out = self.folder / Path(n.filename).name       # only the name: nothing lands outside the folder
                    if not out.exists() or out.stat().st_size != n.file_size:
                        with z.open(n) as src, open(out, "wb") as dst:
                            shutil.copyfileobj(src, dst, BLOCK)
            f.unlink()
        vids = [x for x in self.folder.iterdir() if x.suffix.lower() in VIDEO_EXT]
        if not vids:
            raise RuntimeError("Na odkazu není žádné video.")
        return self.folder if len(vids) > 1 else vids[0]


def fetch(url, folder, progress):
    return Fetcher(folder, progress).fetch(url)
