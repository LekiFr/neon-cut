"""The user's options, the style presets and the styles measured from real channels (channels.json)."""
from .paths import DATA, PKG, read_json, write_json

W, H, FPS, SR = 1920, 1080, 30, 48000
AUDIO_BITRATE, LUFS = "256k", -14.0          # asked for 384k the encoder reached 245 anyway, only 2.5 times slower

# per minute of the video: punch (zooms), sfx, shake, trans; share = how much of the talk an automatic length keeps;
# still = the longest pause (nobody talks, the game makes only its usual sounds) that stays in the video, s. People who cut streams leave more:
# 0.9 agrees with them a bit less than 1.5 (F1 0.460 → 0.456), but the owner wants "a second or two where nobody says anything" out;
# hits (channels) = the share of zooms that land with a thud, the others only swish
# plain = no effects whatever the switches say; memes (few) and music still have their own switches
STYLES = {
    "letsplay": dict(label="Let's play", about="Málo střihů, žádné zoomy, otřesy ani přechody. Mem jen výjimečně.", plain=True,
                    pause=0.6, gap=12, fill=2.5, still=4.0, max_shot=600, punch_per_min=0, sfx_per_min=1.0, shake_per_min=0, trans_per_min=0, push=0,
                    share=0.70, longest=3600, meme_gap=180, meme_fit=0.6, meme_gate=8.0, energy=0.3),
    "calm":    dict(label="Klidný", about="Dlouhé záběry, málo efektů. Pro příběhové hry a atmosféru.",
                    pause=0.45, gap=6, still=2.0, max_shot=9.0, punch_per_min=2.5, sfx_per_min=3.0, shake_per_min=0.15, trans_per_min=0.4, push=0.03,
                    share=0.40, meme_gap=90, meme_fit=0.5, meme_gate=8.0, energy=0.3),
    "dynamic": dict(label="Dynamický", about="Normální gameplay video bez přehnaných efektů.",
                    pause=0.28, gap=3, still=0.9, max_shot=9.0, punch_per_min=3.0, sfx_per_min=4.5, shake_per_min=0.4, trans_per_min=1.0, push=0.05,
                    share=0.33, meme_gap=45, meme_fit=0.4, meme_gate=5.5, energy=0.6),
    "hyper":   dict(label="Hyper", about="Rychlé střihy, hodně zoomů, zvuků a memů.",
                    pause=0.16, still=0.6, max_shot=4.0, punch_per_min=7.0, sfx_per_min=16.0, shake_per_min=2.0, trans_per_min=3.0, push=0.07,
                    share=0.22, meme_gap=22, meme_fit=0.28, meme_gate=4.3, energy=1.0),
}

DEFAULTS = {
    "genre": "auto",                                               # auto | a key of brain/genre.py
    "players": "more",                                             # more (friends who talk to each other) | one (new in 5.1: waits for the user's word, never chosen for him)
    "style": "dynamic", "channel": "", "target_minutes": 0,        # 0 = automatic length
    "language": "cs", "voice_isolation": False, "local_ai": True,
    "glossary": "",                                                # "wrench = vreňč*, vrench": names and game words the transcript writes by ear
    "captions_mode": "off",                                        # off | punch | full
    "web_media": True, "effects": True, "music": True, "music_where": "all", "safe_music": False, "cold_open": True,
    "layout": "auto",                                              # auto | full (no camera) | corner | half (which one is found) | cam_left … (the user says which) | own (a file of its own)
    "cam_x": 0.0125, "cam_y": 0.022, "cam_w": 0.30, "cam_border": False,
    "bitrate": "30000cbr", "res": 1080, "encoder": "auto",
    "refs": ["", "", ""], "ref_mode": "niche",                     # videos whose editing pace is copied
    "trial_minutes": 0,
}
CAM_SIDES = 0.05                 # the camera window over the game loses this share of its width on the left and on the right, the height stays (the owner: "so that it is not that wide")
CHOICES = {"players": {"one", "more"}, "genre": {"auto", "akce", "komedie", "survival", "simulator", "horor", "pribeh"}, "style": set(STYLES), "language": {"cs", "sk", "en", "auto"}, "captions_mode": {"off", "punch", "full"}, "music_where": {"all", "ends"},
           "layout": {"auto", "full", "corner", "half", "cam_left", "cam_right", "cam_top", "cam_bottom", "own"}, "res": {1080, 1440},
           "encoder": {"auto", "qsv", "amf", "nvenc", "x264"}, "ref_mode": {"niche", "creator"}, "bitrate": {"30000cbr", "30000", "auto"}}
LIMITS = {"target_minutes": (0, 240), "cam_x": (0, 0.95), "cam_y": (0, 0.95), "cam_w": (0.08, 0.9), "trial_minutes": (0, 600)}
FILE, GLOSSARIES, OWN = DATA / "settings5.json", DATA / "slovnicky5.json", DATA / "kanaly5.json"


def clean(new):
    """Only known options with sane values: a bad value from the page or an old project never reaches the cut."""
    out = {}
    for k, v in (new or {}).items():
        if k not in DEFAULTS or v is None:
            continue
        d = DEFAULTS[k]
        try:
            if k == "refs":
                v = ([str(x).strip() for x in v] + ["", "", ""])[:3]
            elif isinstance(d, bool):
                v = bool(v)
            elif k in LIMITS:
                v = type(d)(min(LIMITS[k][1], max(LIMITS[k][0], float(v))))
            elif isinstance(d, int):
                v = int(v)
            else:
                v = str(v)
        except (TypeError, ValueError):
            continue
        if k in CHOICES and v not in CHOICES[k]:
            continue
        out[k] = v
    return out


# what belongs to one recording is never carried over to the next: a remembered "no camera there" ruined a whole video
OF_RECORDING = ("trial_minutes", "target_minutes", "refs", "layout", "genre", "players")


def load():
    kept = clean(read_json(FILE, read_json(DATA / "settings2.json", {})))
    return {**DEFAULTS, **{k: v for k, v in kept.items() if k not in OF_RECORDING}}


def save(new):
    s = {**load(), **clean(new)}
    write_json(FILE, s, 1)
    return s


def _profiles():
    """What came with the program and the user's own (OWN: a customer's name never leaves his computer); "misto" = the one of ours it replaces."""
    own = read_json(OWN, {})
    hidden = {x.get("misto") for x in own.values()}
    return {**{k: v for k, v in read_json(PKG / "channels.json", {}).items() if k not in hidden}, **own}


def channels():
    """The profiles; a glossary the user changed for a channel is used instead of the one that came with it."""
    out = _profiles()
    for name, text in read_json(GLOSSARIES, {}).items():
        if name in out:
            out[name]["options"]["glossary"] = text
    return out


def keep_glossary(opts):
    """Only one the user really changed: a kept copy of ours would hide the better one a new version of the program brings."""
    name, ours = opts.get("channel"), _profiles()
    if name in ours:
        mine = {k: v for k, v in read_json(GLOSSARIES, {}).items() if k != name}
        write_json(GLOSSARIES, mine if opts["glossary"] == ours[name]["options"].get("glossary", "") else {**mine, name: opts["glossary"]}, 1)


def style(opts):
    """The preset, with the chosen channel's own numbers on top (its shakes and whips have no limit unless it sets one)."""
    s = dict(STYLES[opts["style"]], name=opts["style"])
    ch = channels().get(opts.get("channel") or "")
    if ch and ch.get("knobs"):
        s.update({"shake_per_min": None, "trans_per_min": None, **ch["knobs"]}, label=f"{s['label']} · {opts['channel']}")
    return s
