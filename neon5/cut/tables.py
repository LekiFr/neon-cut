"""Data of the asset pack: how sounds and music are recognised by their names, which sounds fit an event, the effect memes.
GAGS = {id: (moments it fits, sound, whole-frame looks (type, from, to), texts (from, to, text, style), zoom, length)}."""
import re

SFX_KINDS = {                                        # matched on whole words of the file name
    "whoosh": r"whoosh|swoosh|swish|woosh|swipe|transition|swoosh\w*|swing|portal hop|arrow\w*",
    "impact": r"impact|hit|boom|punch|slam|thud|cinematic boom|bass drop|explosion|shatter|smash|crash|ricochet|stomp|thump|drop|struck down|pan",
    "pop": r"pop|click|ding|bubble|tick|blip|notification|squish|boing|plop|shimmer|sparkle",
    "riser": r"riser|uplift|build ?up|tension|swell|ascending",
    "glitch": r"glitch|bitcrush\w*|reboot|malfunction|static|access denied|erased data|data transfer|processing|dial ?up|disconnected|intermodulation",
    "rewind": r"rewind\w*|fast forward|dj scratch|scratch|reverse|tape stop|slow ?mo(tion)?",
    "camera": r"camera|shutter",
}

VOICE = re.compile(r"oof|bruh|here we go|headshot|gta|vine|meme|airhorn|laugh|scream|fart|sus|among|dragon ball|dbz|"
                   r"ff7|minecraft|roblox|mlg|cena|wow|nani|omg|yeet|emotional damage|windows|xp |error sound|"
                   r"fbi|bonk|anime|movie|tiktok|lego|mario|sonic|nope|what|says|voice|harry potter|distorted|bam bap|i believe|"
                   r"zombies|epic meal|price is right|golf|pubg|wtf|mom get|"
                   # 18. 12.: quotes and reactions the scan left unsorted (crowd, cartoon voices, streamer lines)
                   r"derp|\bboi\b|take the l|bully|prank|terry|nelson|spongebob|yoshi|crowd|cheer|kids|shocked|awkward|cvr[cč]ek|"
                   r"cricket|party horn|fog ?horn|inception|\bnice\b|i got this|not up in here|hi how|bass boosted|metal pipe|"
                   r"\bfail\b|fahh+|\bhuh\b|\blol\b|noo+|dun dun|drum roll|applause|aww+|hallelujah|heaven|illuminati|jackpot|"
                   r"cash|kaching|coin|angry|disappointment|bone crack|cuckoo|meow|cartoon|bloop|splat", re.I)

BANNED = re.compile(r"ear ?rape|distorted|b.?tch|fu?ck", re.I)

SKIP = re.compile(r"water|droplet|bell|piano|guitar|loop|music|ambience|ambient|rain", re.I)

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

CARDS = [(r"5 minutes later", 0), (r"2000 years later", 3600), (r"one hour later", 900), (r"many hours later", 1800),
         (r"24 hours later", 2400), (r"several days later", 3000)]

SERIES_HINT = {"icon series": "", "marvel series": "Marvel Cinematic Universe", "dc series": "DC Extended Universe",
               "star wars series": "Star Wars"}

COMMON = {"storm", "zone", "ghost", "shadow", "hunter", "guard", "legend", "rocket", "turbo", "lynx", "raven", "drift"}

NOT_REAL = re.compile(r"video ?game|fortnite|battle royale|topics referred|disambiguation|given name|surname|family name|"
                      r"list of|rozcestník|křestní jméno|příjmení|videohr", re.I)

NOT_PHOTO = re.compile(r"cosplay|lego|toy|figur|funko|fan ?art|drawing|sketch|cartoon|costume|minecraft|roblox|meme", re.I)

EVENT_SFX = {
    "kill": r"airhorn|headshot|hitmarker|wow|triple|mlg|let.?s go|boom",
    "win": r"airhorn|victory|wow|let.?s go|triple|celebrat",
    "death": r"oof|bruh|sad|violin|mission failed|wasted|emotional damage|nooo|fail|get em",
    "fail": r"bruh|oof|fail|sad|violin|nope|bonk",
    "surprise": r"vine|boom|record scratch|what|huh|anime wow|gasp|nani",
    "scared": r"scream|horror|suspense|heartbeat|run",
    "laugh": r"laugh|haha",
    "noob": r"laugh|bruh|clown|circus|nelson",
    "wait": r"cricket|elevator|clock|tick",
    "brag": r"mlg|sunglasses|deal with it|smooth|wow",
    "plan": r"thinking|hmm|scheming|plan",
    "loot": r"ding|wow|angel|heaven|choir|sparkle|shine",
}

GAGS = {
    "wasted":    (("smrt",), r"wasted", [("gray", 0, 2.4)], [(0.35, 2.4, "WASTED", "wasted")], None, 2.4),
    "violin":    (("smrt", "fail"), r"^sad violin -", [("gray", 0, 3.0)], [], {"z": 1.12, "d": 1.2}, 3.0),
    "oof":       (("smrt", "hloupost"), r"minecraft damage|^oof", [], [], {"z": 1.35, "d": 0.05}, 0.8),
    "failed":    (("smrt", "fail"), r"mission failed", [("gray", 0, 2.6)], [(0.2, 2.6, "MISSION FAILED", "wasted")], None, 2.6),
    "shindeiru": (("smrt",), r"omae wa mou", [], [], {"z": 1.45, "d": 0.6}, 2.2),
    "trombone":  (("fail",), r"sad trombone", [], [], {"z": 1.2, "d": 0.4}, 2.0),
    "scratch":   (("fail", "trapnost", "hloupost"), r"record scratch", [("boom", 0, 0.5)], [], {"z": 1.3, "d": 0.05}, 1.0),
    "buzzer":    (("fail", "hloupost"), r"buzzer wrong", [], [], {"z": 1.25, "d": 0.05}, 1.0),
    "winerror":  (("fail",), r"windows xp error|windows 98 error", [], [], {"z": 1.2, "d": 0.05}, 1.0),
    "crickets":  (("trapnost",), r"crickets", [], [], {"z": 1.08, "d": 1.5}, 2.5),
    "vineboom":  (("lekacka", "hloupost", "absurdita"), r"vine boom|boom \(impact|boom sound effect", [("boom", 0, 0.9)], [],
                  {"z": 1.55, "d": 0.06}, 0.9),
    "wilhelm":   (("lekacka", "smrt"), r"wilhelm", [], [], {"z": 1.3, "d": 0.08}, 1.2),
    "bruh":      (("hloupost", "fail"), r"^bruh", [], [], {"z": 1.3, "d": 0.05}, 0.9),
    "huh":       (("hloupost", "absurdita"), r"^huh", [], [], {"z": 1.25, "d": 0.05}, 0.9),
    "bonk":      (("hloupost", "fail"), r"bonk", [], [], {"z": 1.3, "d": 0.04}, 0.7),
    "passed":    (("vyhra",), r"mission passed", [], [(0.1, 2.6, "MISSION PASSED", "passed"), (0.5, 2.6, "RESPECT +", "respect")],
                  None, 2.6),
    "wow":       (("vyhra",), r"anime wow", [], [], {"z": 1.3, "d": 0.08}, 1.5),
    "amongus":   (("zrada",), r"among us \(kill\)", [], [], {"z": 1.4, "d": 0.05}, 1.2),
    "goofy":     (("absurdita",), r"goofy", [], [], None, 1.5),
    "pipe":      (("absurdita", "fail"), r"metal pipe", [], [], {"z": 1.3, "d": 0.04}, 1.2),
    "boing":     (("absurdita",), r"cartoon boing", [], [], {"z": 1.2, "d": 0.1}, 0.8),
}
