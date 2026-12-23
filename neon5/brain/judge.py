"""The AI reads the whole recording once, in pieces of three minutes with numbered sentences, and keeps an editor's notes: what happens,
what the piece could be called, private talk that must not get out, the moment for a joke and real things the players name.
It gives no marks: on 80 labelled scenes its answers (would you keep it, is it funny, boring, dull…) were a coin toss (AUC 0.49–0.58).
Which scenes people keep is told by the liveliness (rank.py). One question per piece and its wording first: the model keeps what it has
read, so of each piece it reads only the talk."""
import re

from .. import ff
from ..paths import mmss
from . import llm
from .scenes import as_text, plain
from .tables import EVENTS

IN = {"cs": "česky", "sk": "slovensky (ne česky)", "en": "anglicky"}
PIECE = 180.0
TALKS = 300                      # characters of speech in a piece: with less the picture tells what is going on
LONGEST = 2000                   # characters the AI gets at once; from a longer talk the weakest sentences are left out
# asked about the whole piece it feels it well (known private talk 5.6, other pieces of the same recording −5); as one more note it missed it
PRIVATE_HERE = "Mluví tu hráči někde i o svém životě mimo hru (večírek, alkohol, škola, práce, rodina, vztahy, zdraví)?"
PRIVATE = ("Je tento úsek hlavně soukromá řeč mimo hru (večírek, alkohol, škola, práce, rodina, vztahy, zdraví), "
           "kterou by youtuber do herního videa nedal?")
PRIVATE_MAYBE, PRIVATE_YES = 0.0, 0.3
GAGS = {"smrt": "něčí smrt v hře", "fail": "kiks, nepovedený pokus, trapná chyba", "trapnost": "trapné ticho, nikdo neví co říct",
        "lekacka": "lekačka, výkřik, náhlé leknutí", "hloupost": "hloupá hláška nebo otázka", "vyhra": "výhra, povedená akce",
        "zrada": "zrada spoluhráče (zabil vlastního, ukradl věc)", "absurdita": "absurdní, nečekaně divná situace"}
READER = ("Jsi střihač českých a slovenských gaming videí na YouTube. Čteš hrubý záznam hraní po tříminutových kusech a děláš si poznámky. Dostaneš "
          "přepis řeči s číslovanými větami (s chybami rozpoznání, česky nebo slovensky) a odpovíš pouze JSON:\n"
          "co = jednou krátkou větou česky, co KONKRÉTNĚ se v tomto kusu stalo: kdo (jména nebo přezdívky z řeči), jaký předmět, jaká událost (smrt, "
          "útěk, nález, nový úkol, souboj…). Nezačínej „Hráči se nacházejí“ ani „Hráči diskutují“, nepopisuj prostředí, jen děj.\n"
          "nazev = název kapitoly {lang}, 2 až 5 slov: konkrétní věc nebo událost odtud.\n"
          "vtip = jedna chvíle, která nejvíc volá po vtipu střihače: " + "; ".join(f"{k} = {v}" for k, v in GAGS.items()) + "; nic = žádná taková tu není.\n"
          "veta = číslo věty, po které má vtip přijít.\n"
          "zminka = konkrétní jméno něčeho, co existuje i ve skutečnosti a o čem hráč mluví: osoba, filmová postava, značka a model auta, typ zbraně, zvíře, "
          "místo, značka (jinak prázdné; ne obecné slovo jako auto nebo pistole, ne jméno kamaráda).")
_s = lambda n: {"type": "string", "maxLength": n}
NOTE = {"type": "object", "properties": {"co": _s(180), "nazev": _s(40), "vtip": {"type": "string", "enum": ["nic", *GAGS]}, "veta": {"type": "integer"},
                                         "zminka": _s(40)}, "required": ["co", "nazev", "vtip", "veta", "zminka"]}


def language(opts):
    return IN.get(opts["language"], "ve stejném jazyce jako přepis (česky nebo slovensky)")


def _fit(us):
    """The sentences the AI gets, in order: all of them, or without the weakest when there are too many."""
    size, out = 0, []
    for u in sorted(us, key=lambda u: -u["heur"]):
        size += len(u["text"]) + 6
        if size > LONGEST:
            break
        out.append(u)
    return sorted(out, key=lambda u: u["s"])


def _private(us):
    """Private talk in this piece, 25 s at a time. One flagged alone is no proof, two close together are a conversation."""
    groups = [[us[0]]]
    for u in us[1:]:
        if u["e"] - groups[-1][0]["s"] > 25:
            groups.append([])
        groups[-1].append(u)
    f = [g for g in groups if llm.yes("Úsek hrubého záznamu: " + " ".join(u["text"] for u in g), PRIVATE) >= PRIVATE_YES]
    for g in f:
        if any(x is not g and max(x[0]["s"] - g[-1]["e"], g[0]["s"] - x[-1]["e"]) <= 60 for x in f):
            for u in g:
                u["private"] = True


def _marks(us, j):
    """The joke where the AI heard it, and the real thing where it was said."""
    k, kind, who = j.get("veta"), j.get("vtip"), str(j.get("zminka") or "").strip()
    if kind in GAGS and isinstance(k, int) and 0 <= k < len(us):
        us[k]["gag"], us[k]["gag_why"] = kind, GAGS[kind]
    parts = [plain(t)[:5] for t in who.split() if len(t) > 2]
    if re.search(r"[A-ZÁ-Ž0-9]", who) and parts:                 # a proper name the player really said, not the AI's guess
        hit = next((u for u in us if any(plain(w["w"])[:5] == p for w in u["words"] for p in parts)), None)
        if hit:
            hit["mention"] = who


def read(p, take, units, lang, progress):
    """[{a, b, what, title}] for each piece, the title in lang; on the sentences "private", "gag" + "gag_why" and "mention"."""
    n, out, system = max(1, int(-(-take["duration"] // PIECE))), [], READER.replace("{lang}", lang)
    for i in range(n):
        a, b = i * PIECE, min(take["duration"], (i + 1) * PIECE)
        progress(i / n, f"Čtu záznam: {mmss(a)} z {mmss(take['duration'])}")
        us = [u for u in units if u["take"] == take["id"] and a <= u["s"] < b]
        mine = _fit(us)
        # where they talk, one frame out of three minutes only confuses it: 7DTD's notes were full of "YOU PLACED" that is not in the game
        shot = ff.frame(take["path"], (a + b) / 2, p.dir / "frames" / take["id"] / f"plot_{i:03d}.jpg", 512) if sum(len(u["text"]) for u in us) < TALKS and llm.eyes() else None
        ctx = (f"Obraz uprostřed: {llm.describe(shot)}\n" if shot else "") + f"Přepis řeči {mmss(a)}–{mmss(b)}:\n{as_text(mine, 9999) or '(ticho)'}"
        j = llm.ask(ctx, "poznámky k tomuto kusu.", NOTE, 170, system)
        out.append({"a": a, "b": b, "what": str(j.get("co") or "").strip(), "title": str(j.get("nazev") or "").strip(" .\"„“")})
        _marks(mine, j)
        if us and llm.yes(ctx, PRIVATE_HERE, system) >= PRIVATE_MAYBE:
            _private(us)
    return out


def events_of(text):
    """Game events the words speak of (kill, death, win…)."""
    return [k for k, (rx, _, _) in EVENTS.items() if re.search(rx, text, re.I)]
