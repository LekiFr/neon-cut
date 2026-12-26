"""Where things live. NEON5_DATA moves the projects and settings elsewhere (tests); models and caches stay shared."""
import json
import os
import shutil
import time
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
PKG = Path(__file__).resolve().parent
SHARED = APP / "data"
DATA = Path(os.environ.get("NEON5_DATA") or SHARED)
PROJECTS, TRASH, OLD_PROJECTS = DATA / "projects5", DATA / "kos5", SHARED / "projects2"
CACHE, BIN, MODELS = SHARED / "cache", SHARED / "bin", SHARED / "models"
LEARN = DATA / "uceni5"
WEB = PKG / "web"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
local = urllib.request.build_opener(urllib.request.ProxyHandler({})).open       # the program's own servers: a proxy set in Windows does not know them

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
for _d in (PROJECTS, CACHE, BIN, MODELS):
    _d.mkdir(parents=True, exist_ok=True)

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".m2ts", ".flv", ".wmv", ".mpg", ".mpeg", ".m2v", ".ts", ".vob"}
AUDIO_EXT = {".wav", ".mp3", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".aiff", ".aif"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
FONT_EXT = {".ttf", ".otf"}


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def replace(tmp, path, wait=None):
    """Puts tmp in the place of path. Windows refuses while somebody has path open: a reader or an antivirus lets go in a moment, a player
    when the user closes it. wait() is called meanwhile (it tells him, or raises to end it); after 10 minutes the error comes out."""
    last = 3000 if wait else 24
    for attempt in range(last + 1):
        try:
            return Path(tmp).replace(path)
        except PermissionError:
            if attempt == last:
                raise
            if wait and attempt > 4:
                wait()
            time.sleep(0.2)


def _bare(x):
    """A number of numpy as a plain one. Times straight from the transcript are such; one comparison of them in the cut and a project gone
    through and cut without closing the program could not be saved."""
    if hasattr(x, "item"):
        return x.item()
    raise TypeError(f"{type(x).__name__} se nedá uložit")


def bare(data):
    """A copy that is what a reader of its file would get."""
    return json.loads(json.dumps(data, ensure_ascii=False, default=_bare))


def write_json(path, data, indent=None):
    """All or nothing: a crash in the middle never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent, default=_bare), encoding="utf-8")
    return replace(tmp, path)


def ffmpeg():
    """The program's own; the one somebody has in Windows can be years old and without what the program needs."""
    exe = BIN / "ffmpeg.exe"
    if not exe.exists():
        import imageio_ffmpeg
        tmp = exe.with_suffix(".tmp")                               # closed in the middle of the first start: not half a program
        shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), tmp)
        replace(tmp, exe)
    return str(exe)


def desktop():
    """The real one: OneDrive moves it to a folder of its own."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return Path(os.path.expandvars(winreg.QueryValueEx(k, "Desktop")[0]))
    except (ImportError, OSError):
        return Path.home() / "Desktop"


def mmss(t):
    t = max(0, int(t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"
