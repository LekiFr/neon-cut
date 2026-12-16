"""What the author tells the editor out loud: "tohle vystřihni", "mimo záznam", "dám time lapse".
A human editor obeys these; so does the producer. Pure text rules, no AI: a command must never be guessed.

find(units) -> [{kind: cut|lapse, s, e, units: [ids], said}]
  cut   – the units go (the command itself always goes too)
  lapse – the silent gameplay after the command is shown sped up (s..e in the source)
"""
import re
import unicodedata

BACK_GAP, BACK_MAX = 2.5, 25.0      # "tohle vystřihni" takes the talk before it, back to a real pause
OFF_MAX = 180.0                     # "mimo záznam" without "zpátky" ends after 3 min at most
LAPSE_MIN, LAPSE_OUT = 8.0, 4.0     # a time lapse needs >= 8 s of silent play; it lasts ~4 s in the video


def _n(t):
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# imperatives only ("vystřihni", "vyhoď"); an infinitive only after "musíme / treba" ("jak to mám vymazat?" is no command)
VERB = (r"(vystrihn(i|ete)|vystrihnite|strihni|vyhod(te)?|smaz(te)?|vymaz(te)?|zahod(te)?"
        r"|(musim|musime|musis|treba|potrebujem|chci|chcem)\s+(to\s+)?(vystrihnout|vystrihnut|vyhodit|smazat|vymazat|zahodit))\b")
NOT = re.compile(r"\b(nechci|nechcem|nechceme|nebudu|nebudem|nemusim|nemusime)\b|\?")
CUT_BACK = re.compile(r"\b(tohle|toto|tohleto|tuhle|tuto|tenhle kus|tento kus|to)\b.{0,20}?\b" + VERB +
                      r"|\b" + VERB + r"\s+(to|tohle|toto)\b"
                      r"|\bned[aá]v(ej|aj) (to|tohle|toto) (do videa|tam)|\b(tohle|toto|to) (tam )?ned[aá]v(ej|aj)\b"
                      r"|\b(tohle|toto|to) (bylo|bol[oa]?) mimo zaznam")
OFF_ON = re.compile(r"\bmimo zaznam|\boff record|\bteď nenahrava|\bted nenahrava|\bpauza nahravani")
OFF_END = re.compile(r"\b(zpatky|zpet|spat|naspat) (na zaznam|ve videu|v nahravani|nahravame)|\bjsme zpatky|\bsme spat"
                     r"|\buz (zase |znova |zas )?nahrava|\b(zase|znova) nahrava|\bback on record")
LAPSE = re.compile(r"\b(time ?laps\w*|tajm ?laps\w*|timelaps\w*|zrychl\w*|zryhl\w*)")


def find(units):
    us = sorted(units, key=lambda u: (u.get("take"), u["s"]))
    out, used = [], set()
    for i, u in enumerate(us):
        t = _n(u["text"])
        if u["id"] in used:
            continue
        if CUT_BACK.search(t) and not NOT.search(t):
            j = i
            while j > 0 and us[j - 1].get("take") == u.get("take") and us[j]["s"] - us[j - 1]["e"] < BACK_GAP \
                    and u["e"] - us[j - 1]["s"] <= BACK_MAX:
                j -= 1
            grp = us[j:i + 1]
        elif OFF_ON.search(t):
            grp = [u]
            for v in us[i + 1:]:
                if v.get("take") != u.get("take") or v["s"] - u["s"] > OFF_MAX:
                    break
                if OFF_END.search(_n(v["text"])):
                    grp.append(v)                   # "jsme zpátky" is not part of the video either
                    break
                grp.append(v)
        elif LAPSE.search(t):
            nxt = us[i + 1] if i + 1 < len(us) and us[i + 1].get("take") == u.get("take") else None
            a, b = u["e"] + 0.3, (nxt["s"] - 0.3 if nxt else u["e"] + 0.3)
            if b - a >= LAPSE_MIN:
                out.append({"kind": "lapse", "s": round(a, 2), "e": round(b, 2), "units": [u["id"]], "said": u["text"],
                            "speed": round(min(20.0, max(2.0, (b - a) / LAPSE_OUT)), 2)})
            continue
        else:
            continue
        used |= {g["id"] for g in grp}
        out.append({"kind": "cut", "s": grp[0]["s"], "e": grp[-1]["e"], "units": [g["id"] for g in grp], "said": u["text"]})
    return out


if __name__ == "__main__":
    U = lambda i, s, e, t: {"id": i, "take": "t", "s": s, "e": e, "text": t}
    us = [U("a", 0, 3, "tak jdeme na to"), U("b", 10, 12, "blbě jsem to řekl"), U("c", 12.5, 14, "tohle vystřihni"),
          U("d", 20, 22, "teď mimo záznam, musím na záchod"), U("e", 60, 62, "tak a jsme zpátky"), U("f", 63, 65, "pokračujeme"),
          U("g", 70, 72, "tady dám time lapse"), U("h", 100, 102, "hotovo, dům stojí"), U("i", 110, 112, "to je vole dobrý")]
    r = find(us)
    assert [x["kind"] for x in r] == ["cut", "cut", "lapse"], r
    assert r[0]["units"] == ["b", "c"] and r[1]["units"] == ["d", "e"], r
    assert r[2]["s"] == 72.3 and r[2]["e"] == 99.7 and r[2]["speed"] == 6.85, r
    assert find([U("x", 0, 2, "to je síla")]) == [] and find([U("x", 0, 2, "zrýchlime to")]) == []   # lapse needs silent play after
    assert find([U("y", 0, 2, "toto vystrihni prosím")])[0]["kind"] == "cut"
    assert find([U("z", 0, 2, "to je vyhodnocení zápasu")]) == [] and find([U("z", 0, 2, "to musíme vyhodit")])
    assert find([U("q", 0, 2, "jak to mám vymazať?")]) == [] and find([U("q", 0, 2, "ale to nechcem vyhodiť proste")]) == []
    print("commands ok")
