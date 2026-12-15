"""The user's editing rules (PRAVIDLA_STRIHU.txt): which emotion is recognised how, and what to do with it.

A block [NAME] with lines "key: values" (comma separated). Recognised by: slova (phrases, a piece of a word is enough),
nesmí (phrases that rule it out), hlas (křik), hra (akce). Actions: meme, sfx, efekt, zoom, hudba, délka, kdy, jak často.
Matching is exact and explainable: a rule fires on a sentence only when one of its phrases is in it (case and
diacritics ignored) and its voice / game conditions hold.
"""
import re
import unicodedata

KEYS = {"slova": "words", "nesmí": "never", "nesmi": "never", "hlas": "voice", "hra": "game", "meme": "memes",
        "sfx": "sfx", "efekt": "effect", "zoom": "zoom", "hudba": "music", "délka": "length", "delka": "length",
        "kdy": "when", "jak často": "every", "jak casto": "every"}
LISTS = {"words", "never", "memes", "sfx"}


def plain(s):
    """Lower case, no diacritics, single spaces: 'Pičovina!' → 'picovina'."""
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", "".join(c for c in s if not unicodedata.combining(c)))).strip()


def parse(text):
    """→ list of rules (dicts). Unknown keys and empty values are ignored; [NIKDY] is free text for a human."""
    rules, cur = [], None
    for line in (text or "").splitlines():
        line = line.split("#", 1)[0].rstrip() if not line.lstrip().startswith("#") else ""
        m = re.match(r"^\s*\[(.+)\]\s*$", line)
        if m:
            cur = None if plain(m.group(1)) == "nikdy" else {"name": m.group(1).strip()}
            if cur is not None:
                rules.append(cur)
            continue
        m = re.match(r"^\s*([^:]{2,12}):\s*(.*)$", line)
        if not (cur is not None and m and m.group(1).strip().lower() in KEYS):
            continue
        key, val = KEYS[m.group(1).strip().lower()], m.group(2).strip()
        if not val:
            continue
        if key in LISTS:
            cur[key] = [x.strip() for x in val.split(",") if x.strip()]
        elif key in ("length", "every"):
            try:
                cur[key] = float(val.replace(",", "."))
            except ValueError:
                cur[key] = "next" if "dal" in plain(val) else None      # "do další věty"
        else:
            cur[key] = plain(val)
    return [r for r in rules if r.get("words")]


def match(rule, text, loud, action):
    """The phrase of `rule` said in `text` (or None). loud: the player shouts; action: shooting / explosions around."""
    t = " " + plain(text) + " "
    if any(" " + plain(n) in t for n in rule.get("never", [])):
        return None
    if rule.get("voice") == "krik" and not loud or rule.get("game") == "akce" and not action:
        return None
    if rule.get("voice") == "normalni" and loud or rule.get("game") == "klid" and action:
        return None
    return next((w for w in rule["words"] if " " + plain(w) in t), None)    # a phrase starts at a word boundary


if __name__ == "__main__":       # self-check
    R = parse("""
# poznámka
[ŠOK / WTF]
slova: what the fuck, co to je
hlas: křik
meme: Picard Wtf, What Meme
délka: 2
jak často: 45
[SMRT]
slova: umřel jsem, zabil mě
nesmí: neumřel
hra: akce
efekt: wasted
délka: do další věty
[PRÁZDNÉ]
meme: nic
[NIKDY]
mem přes řeč
""")
    assert [r["name"] for r in R] == ["ŠOK / WTF", "SMRT"], R          # a block without words never fires
    sok, smrt = R
    assert sok["memes"] == ["Picard Wtf", "What Meme"] and sok["length"] == 2.0 and sok["every"] == 45 and sok["voice"] == "krik"
    assert smrt["length"] == "next" and smrt["effect"] == "wasted"
    assert match(sok, "No a asi tak, WHAT the fuck, jako.", True, False) == "what the fuck"
    assert match(sok, "what the fuck", False, False) is None                   # needs shouting
    assert match(smrt, "Kurva, umřel jsem!", False, True) == "umřel jsem"
    assert match(smrt, "Ještě jsem neumřel jsem rád", False, True) is None      # ruled out by 'nesmí'
    assert match(smrt, "umřel jsem", False, False) is None                      # no fight in the game
    assert match({"words": ["nenaj"]}, "To nenajdu prostě", False, False) == "nenaj"   # a piece of a word
    assert match({"words": ["je"]}, "Valoran", False, False) is None
    print("rules ok")
