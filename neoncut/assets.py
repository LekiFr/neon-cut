"""Asset pack scan (SFX / music / fonts), YouTube Content-ID risk of music, and pictures from the internet
(reaction memes from Imgflip, photos of mentioned people from Wikipedia). Only names are sent online."""
import hashlib
import io
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

from .config import AUDIO_EXT, CACHE_DIR, FONT_EXT, IMAGE_EXT, VIDEO_EXT

SFX_KINDS = {                                        # matched on whole words of the file name
    "whoosh": r"whoosh|swoosh|swish|woosh|swipe|transition|swoosh\w*|swing|portal hop|arrow\w*",
    "impact": r"impact|hit|boom|punch|slam|thud|cinematic boom|bass drop|explosion|shatter|smash|crash|ricochet|stomp|thump|drop|struck down|pan",
    "pop": r"pop|click|ding|bubble|tick|blip|notification|squish|boing|plop|shimmer|sparkle",
    "riser": r"riser|uplift|build ?up|tension|swell|ascending",
    "glitch": r"glitch|bitcrush\w*|reboot|malfunction|static|access denied|erased data|data transfer|processing|dial ?up|disconnected|intermodulation",
    "rewind": r"rewind\w*|fast forward|dj scratch|scratch|reverse|tape stop|slow ?mo(tion)?",
    "camera": r"camera|shutter",
}
# sounds with a voice / quote / reference: only ever used as a meme punch, never as a generic effect
VOICE = re.compile(r"oof|bruh|here we go|headshot|gta|vine|meme|airhorn|laugh|scream|fart|sus|among|dragon ball|dbz|"
                   r"ff7|minecraft|roblox|mlg|cena|wow|nani|omg|yeet|emotional damage|windows|xp |error sound|"
                   r"fbi|bonk|anime|movie|tiktok|lego|mario|sonic|nope|what|says|voice|harry potter|distorted|bam bap|i believe|"
                   r"zombies|epic meal|price is right|golf|pubg|wtf|mom get|"
                   # 18. 12.: quotes and reactions the scan left unsorted (crowd, cartoon voices, streamer lines)
                   r"derp|\bboi\b|take the l|bully|prank|terry|nelson|spongebob|yoshi|crowd|cheer|kids|shocked|awkward|cvr[cč]ek|"
                   r"cricket|party horn|fog ?horn|inception|\bnice\b|i got this|not up in here|hi how|bass boosted|metal pipe|"
                   r"\bfail\b|fahh+|\bhuh\b|\blol\b|noo+|dun dun|drum roll|applause|aww+|hallelujah|heaven|illuminati|jackpot|"
                   r"cash|kaching|coin|angry|disappointment|bone crack|cuckoo|meow|cartoon|bloop|splat", re.I)
# never in a video, whatever the event: painfully loud or vulgar
BANNED = re.compile(r"ear ?rape|distorted|b.?tch|fu?ck", re.I)
SKIP = re.compile(r"water|droplet|bell|piano|guitar|loop|music|ambience|ambient|rain", re.I)


def sfx_kind(name):
    n = re.sub(r"[_\-.()\[\]]+", " ", Path(name).stem.lower())
    if VOICE.search(n):
        return "meme"
    if SKIP.search(n) and not re.search(r"\b(impact|whoosh|swoosh)\b", n):
        return None
    return next((k for k, rx in SFX_KINDS.items() if re.search(rf"\b({rx})\b", n)), None)


# word starts (Czech folder names are stems: "akčn" = Akční); the classic royalty-free gaming tracks by name
MOODS = {"hype": ("hype", "trap", "phonk", "edm", "drop", "epic", "action", "energy", "bass", "dubstep", "akčn", "energick",
                  "beat", "funk", "groov", "keep it moving", "bring it", "rock", "hadouken", "break fast"),
         "funny": ("funny", "comedy", "silly", "quirky", "cartoon", "goofy", "meme", "sneaky", "comic", "hloup", "vesel",
                   "scheming", "marty gots", "investigat", "monkeys spinning", "pizzicato", "sugar plum", "hitman", "wacky",
                   "doodle", "swing", "jive", "disco", "fun house", "balloon"),
         "chill": ("chill", "lofi", "lo fi", "calm", "relax", "ambient", "soft", "piano", "klidn", "inspir", "dobrodru",
                   "lakey", "aura", "promenade", "bright life", "podcast", "clouds", "better days"),
         "tense": ("tense", "suspense", "dark", "horror", "thriller", "intense", "temn", "tajemn", "dramat", "legionnaire",
                   "military", "forest"),
         "sad": ("sad", "smut", "wistful", "lullab", "goodbye")}


def music_mood(path):
    """Mood from the track's folder first (the pack sorts music by mood: Akční, Temná, Sneaky…), then its name."""
    p = Path(path)
    for part in (p.parent.name, p.stem):
        part = re.sub(r"[_\-\[\]().]+", " ", part.lower())
        m = next((m for m, ks in MOODS.items() if any(re.search(r"\b" + k, part) for k in ks)), None)
        if m:
            return m
    return "any"


HIGH_RISK = re.compile(
    r"nintendo|mario|zelda|pok[eé]mon|kirby|smash|sonic|undertale|minecraft|fortnite|halo|tetris|sims|gta|fnaf|"
    r"\bost\b|soundtrack|official (audio|video|music)|lyrics|\bfeat\b|\bft\.|\bremix\b|spongebob|persona|"
    r"final fantasy|street fighter|cuphead|terraria|celeste|hollow knight|\bsong\b|(^|[\\/])es_|"
    r"animal crossing|yoshi|crash bandicoot|wii |miitomo|diddy kong|earthbound|deltarune|rude buster|kokiri|"
    r"herb al[bp]ert|spanish flea|curb your|gumball|andy griffith|bbc|metro boomin|einaudi|skriptonit|"
    r"dutty moonshine|crosstown traffic|instrumental|\(prod\.|tommyinnit|schlatt|sanic|mlg|banjo|donkey kong|"
    r"kingdom hearts|undertale|toby fox|splatoon|mii |nintendo|corneria|coconut mall|rainbow road|champion cynthia|"
    r"captain toad|blue archive|star fox|mario kart|bubble beam|day sonic|aqua star", re.I)
LOW_RISK = re.compile(r"copyright free|no copyright|royalty free|free music|audio library|nocopyrightsounds|\bncs\b|"
                      r"pixabay|uppbeat|kevin mac ?leod|kevin mcleod|bensound|silent partner|jeremy blake|scott buckley|"
                      r"lakey inspired|vibe tracks|artificial music|bezpe[cč]n|bez autorsk|safe music", re.I)


def music_risk(path):
    low = path.lower()
    if HIGH_RISK.search(low) and not LOW_RISK.search(low):
        return "high"
    return "low" if LOW_RISK.search(low) else "unknown"


def scan(folder, log=print):
    out = {"sfx": [], "music": [], "fonts": [], "images": [], "videos": []}
    if not folder or not Path(folder).is_dir():
        return out
    for dp, _, fs in os.walk(folder):
        for f in fs:
            p = Path(dp) / f
            ext, low = p.suffix.lower(), str(p).lower()
            if ext in FONT_EXT:
                out["fonts"].append(str(p))
            elif ext in AUDIO_EXT:
                size = p.stat().st_size
                is_music = any(k in low for k in ("music", "hudba", "song", "track", "bgm", "beat")) or \
                    (size > 1_500_000 and not re.search(r"sound effect|sfx|zvukov", low))
                if is_music:
                    mood = music_mood(str(p))
                    out["music"].append({"path": str(p), "name": f, "mood": mood, "risk": music_risk(str(p))})
                else:                                   # every short sound: event sounds search them by name
                    out["sfx"].append({"path": str(p), "name": f, "kind": sfx_kind(f)})
            elif ext in IMAGE_EXT:
                out["images"].append({"path": str(p), "name": f})
            elif ext in VIDEO_EXT and VMEME_RX.search(f):
                out["videos"].append({"path": str(p), "name": f})
    log(f"Asset pack: {len(out['sfx'])} zvuků, {len(out['music'])} skladeb, {len(out['images'])} obrázků, "
        f"{len(out['videos'])} video memů, {len(out['fonts'])} fontů.")
    return out


# ---------------------------------------------------------------- pictures from the internet
WEB = CACHE_DIR / "web2"
UA = {"User-Agent": "NeonCut/2.0 (personal offline video editor)"}
MEMES = {"surprised": "Surprised Pikachu", "fine": "This Is Fine", "sad": "Sad Pablo Escobar",
         "harold": "Hide the Pain Harold", "monkey": "Monkey Puppet", "disaster": "Disaster Girl",
         "rollsafe": "Roll Safe Think About It", "panik": "Panik Kalm Panik", "laughing": "Laughing Leo",
         "cheers": "Leonardo Dicaprio Cheers", "badluck": "Bad Luck Brian", "skeleton": "Waiting Skeleton",
         "cinema": "Absolute Cinema", "scientist": "You know, I'm something of a scientist myself",
         "kermit": "Evil Kermit", "gus": "Gus Fring we are not the same",
         "where": "where monkey", "megamind": "Megamind peeking", "seagull": "Inhaling Seagull",
         "squidward": "Squidward window", "terminator": "Anime Girl Hiding from Terminator",
         "reaper": "Grim Reaper Knocking Door", "bikefall": "Bike Fall",
         "trophy": "This Is Where I'd Put My Trophy If I Had One", "captain": "I'm The Captain Now",
         "pooh": "Tuxedo Winnie The Pooh", "cmon": "c'mon do something"}

# video memes from the asset pack: (file name, events, longest use in s, what it says – the AI matches the meaning)
VMEMES = [(r"spanish guy laugh", ["laugh", "noob", "fail"], 3.5, "nekontrolovatelný smích nad cizí smůlou nebo hloupostí"),
          (r"dog laugh", ["laugh", "noob"], 3.0, "výsměch – tohle je fakt k smíchu"),
          (r"lmfao", ["laugh", "noob"], 3.0, "hlasitý smích nad trapnou chybou"),
          (r"he he boy", ["plan", "brag"], 2.6, "potutelný úsměv – hráč má zlý nebo chytrácký plán"),
          (r"what meme", ["surprise", "scared"], 3.0, "nechápavé ‚cože?!‘ na úplně nečekanou věc"),
          (r"no god", ["death", "fail", "scared"], 3.6, "zoufalé ‚ne, prosím, ne!‘ – blíží se katastrofa nebo smrt"),
          (r"sad meme", ["death", "fail", "wait"], 3.5, "smutek po prohře, hráč je sám a nic nemá"),
          (r"explosion meme", ["kill", "win"], 1.8, "výbuch – nepřítel epicky zničen"),
          (r"goat", ["kill", "win", "brag"], 3.0, "hráč je nejlepší (GOAT) po skvělé akci"),
          (r"tv error", ["death"], 2.0, "totální selhání, hra i hráč ‚spadli‘"),
          (r"galaxy brain", ["plan"], 3.0, "‚geniální‘ nápad, který je ve skutečnosti hloupý"),
          (r"canny", ["win", "loot", "brag"], 3.0, "čím dál lepší – hráč je spokojený se svým úspěchem"),
          (r"ragebait", ["noob", "brag"], 3.0, "hráč schválně provokuje"),
          (r"^tryhard", ["brag", "kill"], 3.0, "tryhard – hráč to bere až moc vážně"),
          (r"boy confused", ["surprise", "search"], 2.5, "zmatený pohled – vůbec nechápe, co se děje"),
          (r"eww dude", ["noob", "fail"], 2.5, "znechucení – fuj, co to bylo za hru"),
          (r"facepalm", ["fail", "noob"], 3.0, "facepalm nad hloupou chybou"),
          (r"laughing in car", ["laugh", "noob", "fail"], 3.0, "smích až k slzám nad cizí chybou"),
          (r"tyler1 rage", ["death", "fail"], 3.0, "vztek po smrti nebo chybě"),
          (r"karate chopped", ["death", "fail"], 3.0, "vztek – hráč málem rozbil stůl"),
          (r"keyboard smash", ["death", "fail"], 2.5, "vztek – rozbitá klávesnice"),
          (r"what did you say", ["surprise"], 2.5, "‚cože jsi to řekl?‘ – reakce na šílenou větu"),
          (r"what do you mean by that", ["surprise", "plan"], 3.0, "podezřelá věta – jak to myslíš?"),
          (r"woooo yeah baby", ["win", "kill", "loot"], 2.5, "radostné ‚jo, baby!‘ po výhře nebo killu"),
          (r"zias yee", ["win", "kill"], 2.5, "nadšené ‚yeeeah‘ po skvělé akci"),
          (r"relax meme", ["scared"], 2.5, "uklidni se – hráč zbytečně panikaří"),
          (r"galifianakis laugh", ["laugh", "noob"], 3.0, "smích nad cizím neštěstím"),
          (r"disgusted i am", ["noob", "fail"], 3.5, "hluboké zklamání z hrozné hry"),
          (r"happy streamer", ["win", "loot"], 2.5, "upřímná radost z úspěchu"),
          (r"man i.m dead", ["laugh"], 2.5, "umírá smíchy"),
          (r"shrek crying", ["death", "fail", "wait"], 3.0, "pláč – smutná prohra"),
          (r"staring meme", ["surprise", "noob"], 2.5, "nevěřícný pohled – opravdu?"),
          (r"imposter is sus", ["plan", "search"], 3.0, "něco je podezřelé – sus"),
          (r"weird buddy", ["noob"], 2.5, "jsi divnej, kámo")]
# time-skip cards between distant stories
CARDS = [(r"5 minutes later", 0), (r"2000 years later", 3600), (r"one hour later", 900), (r"many hours later", 1800),
         (r"24 hours later", 2400), (r"several days later", 3000)]
VMEME_RX = re.compile("|".join([v[0] for v in VMEMES] + [r for r, _ in CARDS]), re.I)


def video_memes(lib):
    out = []
    for v in lib.get("videos", []):
        for rx, evs, longest, mean in VMEMES:
            if re.search(rx, v["name"], re.I):
                off, dur = meme_cut(v["path"], longest)
                out.append(dict(v, events=evs, dur=dur, off=off, mean=mean, title=Path(v["name"]).stem))
    return out


def meme_cut(path, longest):
    """Where the joke of a video meme is: skip its silent lead-in, stop at the first pause after the main sound
    (a meme that runs on into its next line, or starts with 3 s of nothing, kills the timing)."""
    import numpy as np
    from . import media
    env = np.convolve(media.envelope(path), np.ones(10) / 10, "same")   # dB, 100 Hz, smoothed over 0.1 s
    on = np.where(env > env.max() - 20)[0]
    if not len(on):
        return 0.0, longest
    a = int(on[0])
    b = min(len(env), a + int(longest * 100))
    quiet = env < env.max() - 30
    for i in range(a + 120, b - 35):                # at least 1.2 s of the meme, then the first 0.35 s pause
        if quiet[i:i + 35].all():
            b = i
            break
    return round(max(0.0, a / 100 - 0.05), 2), round((b - a) / 100 + 0.1, 2)


def card(lib, gap):
    """'5 Minutes Later' … for a jump of `gap` seconds in the recording (the bigger the jump, the bigger the joke)."""
    best = None
    for rx, need in CARDS:
        v = next((v for v in lib.get("videos", []) if re.search(rx, v["name"], re.I)), None)
        if v and gap >= need:
            best = v
    return best
CROP = {"panik": (0.5, 0.0, 1.0, 1.0),              # keep only the picture column of text-panel templates
        "Surprised Joey": (0.5, 0.5, 1.0, 1.0)}     # 2×2 template: blank text panels left, the shocked Joey bottom right
BLANK = 0.3                                        # a picture this white is an empty template, not a meme


def blank(path):
    """Share of the picture that is plain white (empty text panels of a meme template)."""
    from PIL import Image
    import numpy as np
    a = np.asarray(Image.open(path).convert("RGBA"))
    vis = a[..., 3] > 0
    white = vis & (a[..., :3] > 240).all(axis=-1)
    return float(white.sum() / max(1, vis.sum()))


def _get(url, timeout=15):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def _file(name, ext):
    WEB.mkdir(parents=True, exist_ok=True)
    return WEB / (hashlib.sha1(name.encode()).hexdigest()[:16] + ext)


def online():
    try:
        _get("https://api.imgflip.com/get_memes", timeout=6)
        return True
    except OSError:
        return False


def meme(key, lib=None):
    """Curated key (MEMES) or the title of any template in the asset pack."""
    title = MEMES.get(key, key)
    out = _file("meme_" + key, ".png")
    local = next((i["path"] for i in (lib or {}).get("images", []) if Path(i["name"]).stem.lower() == title.lower()), None)
    if key not in MEMES and not local:
        return None
    if local and not out.exists():
        sticker(Path(local).read_bytes(), out, 720, border=0, crop=CROP.get(key))
    if not out.exists():
        cat = _file("imgflip", ".json")
        if not cat.exists():
            cat.write_text(json.dumps({m["name"].lower(): m["url"] for m in
                                       json.loads(_get("https://api.imgflip.com/get_memes"))["data"]["memes"]}))
        url = json.loads(cat.read_text()).get(MEMES[key].lower())
        if not url:
            return None
        sticker(_get(url), out, 720, border=0, crop=CROP.get(key))
    if out.exists() and blank(out) >= BLANK:       # an empty template with text panels: no meme at all
        return None
    return {"path": str(out), "title": title, "credit": None}


def skins():
    """Fortnite outfit names → image (fortnite-api.com, free, no key). Cached for a week."""
    import time
    cat = _file("fortnite_outfits", ".json")
    old = cat.exists() and '"series": true' in cat.read_text(encoding="utf-8")[:20000]   # older cache: no series name
    if not cat.exists() or old or time.time() - cat.stat().st_mtime > 7 * 86400:
        try:
            js = json.loads(_get("https://fortnite-api.com/v2/cosmetics/br?language=en", 60))
            cat.write_text(json.dumps([{"n": c["name"], "img": c["images"].get("featured") or c["images"].get("icon"),
                                        "series": ((c.get("series") or {}).get("value") or "")} for c in js["data"]
                                       if c["type"]["value"] == "outfit" and c["images"].get("icon")]), encoding="utf-8")
        except (OSError, ValueError, KeyError):
            if not cat.exists():
                return []
    return json.loads(cat.read_text(encoding="utf-8"))


# collab skins named like things players say all the time ("the storm is coming" ≠ X-Men's Storm)
COMMON = {"storm", "zone", "ghost", "shadow", "hunter", "guard", "legend", "rocket", "turbo", "lynx", "raven", "drift"}
# collab series whose characters exist outside the game: the real look is searched with this hint (the user, 19. 12.:
# "Shakira v realitě, ne v battlepassu; Thor jak vypadal ve filmu"); other series (Gaming Legends…) keep the skin
SERIES_HINT = {"icon series": "", "marvel series": "Marvel Cinematic Universe", "dc series": "DC Extended Universe",
               "star wars series": "Star Wars"}


def skin_names():
    """lowercase name → outfit. Single-word names only for collab skins (Thor, Shakira), never 'Random' or 'Bolt'."""
    out = {}
    for c in skins():
        n = re.sub(r"[^\w ]", " ", c["n"].lower()).strip()
        if len(n) >= 4 and (" " in n or c["series"]) and n not in COMMON:
            out[n] = c
    return out


def skin(name):
    """A skin named in speech: its REAL look when it has one (a singer, a film character), else the game look."""
    c = skin_names().get(name)
    if not c:
        return None
    hint = SERIES_HINT.get(str(c.get("series") or "").lower())
    if hint is not None:
        got = real(c["n"], hint)
        if got:
            return got
    out = _file("skin_" + name, ".png")
    if not out.exists():
        sticker(_get(c["img"]), out, 560, border=0)
    return {"path": str(out), "title": c["n"], "credit": f"Fortnite skin „{c['n']}“: fortnite-api.com"}


# what is NOT the real thing: the game version, a name page, a disambiguation (a friend "Dan" → "Topics referred to…")
NOT_REAL = re.compile(r"video ?game|fortnite|battle royale|topics referred|disambiguation|given name|surname|family name|"
                      r"list of|rozcestník|křestní jméno|příjmení|videohr", re.I)
_last_wiki = [0.0]


def _wiki(url):
    """Wikimedia asks for gentle use: at most ~1 request a second (a burst got HTTP 429 on 19. 12.)."""
    import time
    wait = 1.0 - (time.time() - _last_wiki[0])
    if wait > 0:
        time.sleep(wait)
    _last_wiki[0] = time.time()
    return json.loads(_get(url))


def _words(s):
    return [t for t in re.sub(r"[^a-z0-9 ]", " ", s.lower()).split() if len(t) > 1]


def _actor(title, api):
    """A film / series character without a free picture: the actor who played it (Wikidata 'performer', with a photo)."""
    js = _wiki(f"{api}?action=query&titles={urllib.parse.quote(title)}&prop=pageprops&ppprop=wikibase_item&format=json")
    q = next(iter(js["query"]["pages"].values())).get("pageprops", {}).get("wikibase_item")
    if not q:
        return None
    cl = _wiki(f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={q}&props=claims&format=json")["entities"][q]["claims"]
    ids = [c["mainsnak"]["datavalue"]["value"]["id"] for c in cl.get("P175", []) if "datavalue" in c["mainsnak"]][:3]
    if not ids:
        return None
    ents = _wiki(f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={'|'.join(ids)}&props=labels|claims"
                 f"&languages=en&format=json")["entities"]
    for i in ids:                                   # the first performer with a photo (shortcut: a voice actor counts too)
        if ents[i]["claims"].get("P18"):
            return ents[i]["labels"].get("en", {}).get("value")
    return None


def real(term, hint=""):
    """The REAL look of what the player names: a person, a film character (else the actor who played it), a car, a gun,
    an animal, a place… from Wikipedia / Wikimedia Commons (free pictures only). None when there is no real thing:
    the game version, a friend's first name, a disambiguation. Cached; a network miss is never remembered."""
    term = term.strip()[:60]
    want = _words(term)
    if not want or len("".join(want)) < 3:
        return None
    out = _file("real_" + term.lower() + "|" + hint, ".png")
    meta = out.with_suffix(".json")
    if meta.exists():
        return json.loads(meta.read_text(encoding="utf-8")) or None
    info, net_error, exists, rejected = None, False, False, False
    q = f"{term} {hint}".strip()
    for api in ("https://en.wikipedia.org/w/api.php", "https://cs.wikipedia.org/w/api.php"):
        try:
            js = _wiki(f"{api}?action=query&generator=search&gsrsearch={urllib.parse.quote(q)}&gsrlimit=1"
                       "&prop=pageimages|info|description&piprop=thumbnail&pithumbsize=900&format=json&inprop=url")
            page = next(iter(((js.get("query") or {}).get("pages") or {}).values()), None)
            if not page:
                continue
            have, desc = _words(page["title"]), page.get("description", "") or ""
            # one word must BE the title ("Shakira", "AK-47"), more words must all be in it ("Lamborghini Aventador")
            match = set(want) <= set(have) if len(want) > 1 else want == have[:1]
            if not match:
                continue
            if NOT_REAL.search(desc) or NOT_REAL.search(page["title"]):
                rejected = True                          # a game thing / a first name / a disambiguation: no real look
                break
            exists = True
            src, title, credit = (page.get("thumbnail") or {}).get("source"), page["title"], page.get("fullurl", "")
            if not src and re.search(r"character|fictional|postava", desc, re.I):
                actor = _actor(page["title"], api)
                if actor:
                    js = _wiki(f"{api}?action=query&titles={urllib.parse.quote(actor)}&prop=pageimages|info&piprop=thumbnail"
                               "&pithumbsize=900&format=json&inprop=url&redirects=1")
                    ap = next(iter(js["query"]["pages"].values()))
                    src = (ap.get("thumbnail") or {}).get("source")
                    title, credit = f"{term} ({actor})", ap.get("fullurl", "")
            if src:
                sticker(_get(src), out, 560)
                info = {"path": str(out), "title": title,
                        "credit": f"Obrázek „{title}“: Wikipedia / Wikimedia Commons – {credit}"}
                break
        except (OSError, ValueError, KeyError, StopIteration):
            net_error = True
            continue
    # the wider internet (Openverse): only for a thing Wikipedia knows but has no free picture of, or a full name of
    # 2+ words – a single unknown word is a friend's name or a game name, not a celebrity
    if not info and not rejected and (exists or len(want) >= 2):
        try:
            info = _openverse(term, hint, out)
        except (OSError, ValueError, KeyError):
            net_error = True
    if info or not net_error:                          # never remember a miss caused by the network
        meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return info


# a photo of something else: a costume, a toy, a drawing (the user wants how the thing looks in reality)
NOT_PHOTO = re.compile(r"cosplay|lego|toy|figur|funko|fan ?art|drawing|sketch|cartoon|costume|minecraft|roblox|meme", re.I)


def _openverse(term, hint, out):
    """Openverse searches freely licensed pictures across the internet. Only licences that allow commercial use AND
    changes (client videos, the sticker crops and frames the picture); the title must name the thing."""
    want = set(_words(term))
    js = _wiki("https://api.openverse.org/v1/images/?q=" + urllib.parse.quote(f"{term} {hint}".strip())
               + "&license_type=commercial,modification&mature=false&page_size=12")
    for r in js.get("results", []):
        t = r.get("title") or ""
        if want <= set(_words(t)) and not NOT_REAL.search(t) and not NOT_PHOTO.search(t) and r.get("url"):
            try:
                sticker(_get(r["url"], 20), out, 560)
            except (OSError, ValueError):
                continue                                # a dead link or not a picture: the next one
            lic = (r.get("license") or "").upper() + " " + (r.get("license_version") or "")
            return {"path": str(out), "title": term,
                    "credit": f"Foto „{t}“ – {r.get('creator') or 'neznámý autor'}, CC {lic.strip()}: {r.get('foreign_landing_url', '')}"}
    return None


def person(term):
    """What the player names in the video (kept for the editor's call): its real look, see real()."""
    return real(term)


def sticker(data, out, max_side=560, border=12, crop=None):
    """Picture → transparent PNG sticker: empty caption bands trimmed, white border, soft shadow."""
    from PIL import Image, ImageFilter
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    if crop:
        w, h = im.size
        im = im.crop((int(crop[0] * w), int(crop[1] * h), int(crop[2] * w), int(crop[3] * h)))
    g = im.convert("L")
    w, h = g.size

    def empty(y):
        px = [g.getpixel((x, y)) for x in range(0, w, max(1, w // 40))]
        return max(px) - min(px) < 12 and (min(px) > 230 or max(px) < 25)
    top, bot = 0, h
    while top < h * 6 // 10 and empty(top):
        top += 1
    while bot > top + h // 4 and empty(bot - 1):
        bot -= 1
    im = im.crop((0, top, w, bot))
    im.thumbnail((max_side, max_side), Image.LANCZOS)
    if border:
        fr = Image.new("RGBA", (im.width + 2 * border, im.height + 2 * border), (255, 255, 255, 255))
        fr.paste(im, (border, border), im)
        im = fr
    pad = 28
    canvas = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sh.paste(Image.new("RGBA", im.size, (0, 0, 0, 150)), (pad + 8, pad + 10))
    canvas = Image.alpha_composite(canvas, sh.filter(ImageFilter.GaussianBlur(10)))
    canvas.paste(im, (pad, pad), im)
    canvas.save(out)
