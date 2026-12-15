"""Paths, output spec and settings of NEON CUT 3.0."""
import json
import os
import shutil
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = Path(__file__).resolve().parent / "web"
DATA_DIR = APP_DIR / "data"
PROJECTS_DIR = DATA_DIR / "projects2"
CACHE_DIR = DATA_DIR / "cache"
BIN_DIR = DATA_DIR / "bin"
MODELS_DIR = DATA_DIR / "models"
SETTINGS_FILE = DATA_DIR / "settings2.json"

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
for d in (DATA_DIR, PROJECTS_DIR, CACHE_DIR, BIN_DIR, MODELS_DIR):
    d.mkdir(parents=True, exist_ok=True)

# YouTube-recommended upload spec
W, H, FPS = 1920, 1080, 30
SR = 48000
AUDIO_BITRATE = "384k"
TARGET_LUFS = -14.0

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".m2ts", ".flv", ".wmv", ".mpg", ".mpeg", ".m2v",
             ".ts", ".vob"}
AUDIO_EXT = {".wav", ".mp3", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".aiff", ".aif"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
FONT_EXT = {".ttf", ".otf"}

# style presets: how a 3+ year editor would pace three kinds of videos
STYLES = {
    "calm":    {"label": "Klidný",     "pause": 0.45, "max_shot": 9.0, "punch_per_min": 2.5, "sfx_per_min": 3,
                "fx_per_min": 0.8, "push": 0.03, "keep": 0.40, "meme_gap": 90, "meme_fit": 0.5, "meme_gate": 8.0, "event_sfx": 0.3},
    "dynamic": {"label": "Dynamický",  "pause": 0.28, "max_shot": 6.0, "punch_per_min": 4.5, "sfx_per_min": 6,
                "fx_per_min": 1.6, "push": 0.05, "keep": 0.30, "meme_gap": 45, "meme_fit": 0.4, "meme_gate": 5.5, "event_sfx": 0.6},
    "hyper":   {"label": "Hyper",      "pause": 0.16, "max_shot": 4.0, "punch_per_min": 7.0, "sfx_per_min": 16,
                "fx_per_min": 2.6, "push": 0.07, "keep": 0.22, "meme_gap": 22, "meme_fit": 0.28, "meme_gate": 4.3, "event_sfx": 1.0},
}

DEFAULTS = {
    "style": "dynamic",
    "captions_mode": "off",          # off | punch | full
    "web_media": True,               # memes + pictures from the internet
    "effects": True,                 # speed ramps, replays, freeze frames, glitches
    "cold_open": True,
    "music": True,
    "safe_music": False,             # paid work: only tracks marked royalty-free (no "unknown" licence)
    "bitrate": "30000cbr",           # final video: exactly 30 000 kbit/s H.264 (user default) | "auto" | "30000" (Quick Sync)
    "res": 1080,                     # final export height: 1080 or 1440 (YouTube then uses its better VP9 encode)
    "target_minutes": 0,             # 0 = automatic
    "channel": "",                   # style of a YouTube channel from creative/styly_kanalu.json ("" = none)
    "refs": ["", "", ""],            # reference video / channel links: copy their editing style, never content
    "ref_mode": "niche",             # niche (3 videos of the same kind) | creator (one channel, his last 3 videos)
    "whisper_model": "large-v3-turbo",
    "language": "cs",
    "voice_isolation": False,
    "cam_border": False,             # split screen: white frame around the small camera
    "cam_x": 0.0125,                 # small camera: left edge, top edge and width as a share of the frame
    "cam_y": 0.022,
    "cam_w": 0.30,
    "layout": "auto",                # auto | full | cam_left | cam_right | cam_top | cam_bottom
    "trial_minutes": 0,              # 0 = whole recording; e.g. 20 = quick try-out on the first 20 minutes        # Demucs removes game sound before transcription (more accurate, +1.3× video length)
    "local_ai": True,
    "encoder": "auto",               # auto | qsv | x264
}


def ffmpeg_exe():
    p = BIN_DIR / "ffmpeg.exe"
    if p.exists():
        return str(p)
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg
    src = imageio_ffmpeg.get_ffmpeg_exe()
    shutil.copy2(src, p)
    return str(p)


def load_settings():
    s = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            s.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except ValueError:
            pass
    return s


def save_settings(new):
    s = load_settings()
    s.update({k: v for k, v in new.items() if k in DEFAULTS})
    SETTINGS_FILE.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    return s
