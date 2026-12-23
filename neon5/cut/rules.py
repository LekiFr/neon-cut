"""The user's own rules (PRAVIDLA_STRIHU.txt): how an emotion is recognised and what to do with it. A rule fires only when one of
its phrases is really said and its voice / game conditions hold, so it can always be explained."""
import re

from ..brain.scenes import plain

KEYS = {"slova": "words", "nesmi": "never", "hlas": "voice", "hra": "game", "meme": "memes", "sfx": "sounds", "efekt": "effect",
        "zoom": "zoom", "hudba": "music", "delka": "length", "kdy": "when", "jak casto": "every"}


def parse(text):
    rules, cur = [], None
    for line in (text or "").splitlines():
        line = line.split("#", 1)[0].strip()
        head = re.fullmatch(r"\[(.+)\]", line)
        if head:
            cur = {"name": head[1].strip()} if plain(head[1]) != "nikdy" else None      # [NIKDY] is a note for people
            rules += [cur] if cur else []
            continue
        key, colon, val = line.partition(":")
        key, val = KEYS.get(plain(key)), val.strip()
        if cur is None or not colon or not key or not val:
            continue
        if key in ("words", "never", "memes", "sounds"):
            cur[key] = [x.strip() for x in val.split(",") if x.strip()]
        elif key in ("length", "every"):
            try:
                cur[key] = float(val.replace(",", "."))
            except ValueError:
                cur[key] = "next" if "dal" in plain(val) else None                      # "do další věty"
        else:
            cur[key] = plain(val)
    return [r for r in rules if r.get("words")]


def said(rule, text, loud, fight):
    """The phrase of the rule said in the text, or None. A phrase starts at the start of a word: 'nenaj' finds 'nenajdu'."""
    t = f" {plain(text)} "
    if any(f" {plain(n)}" in t for n in rule.get("never", [])) or \
            {"krik": not loud, "normalni": loud}.get(rule.get("voice"), False) or {"akce": not fight, "klid": fight}.get(rule.get("game"), False):
        return None
    return next((w for w in rule["words"] if f" {plain(w)}" in t), None)
