"""Regression tests: every mistake the user found in a finished video, as a check that runs on that video again.
A fix must never come back. Runs on a COPY of the project (nothing of the user's changes), cut without render, no AI
needed (what the AI saw is cached in the project: HUD checks, player tags, critic answers).

    python analyza/regrese.py            → OK / FAIL per check, exit code 1 on any FAIL
Add a check for each new mistake the user reports: (project, what he said, the test)."""
import json, re, shutil, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from neoncut import ai, pipeline                                   # noqa: E402
from neoncut.config import PROJECTS_DIR                            # noqa: E402
from neoncut.project import Project                                # noqa: E402
from creative.producer import FOCUS, card                          # noqa: E402

FN = "20261216-015852"          # Fortnite 6. 12., SmusaGames – komedie, the user's notes of 16. 12.


def copy(pid):
    src, dst = PROJECTS_DIR / pid, PROJECTS_DIR / ("regrese-" + pid)
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("*.mp4", "preview", "frames", "th_*.jpg"))
    j = json.loads((dst / "project.json").read_text(encoding="utf-8"))
    j["id"] = dst.name
    (dst / "project.json").write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
    return Project.get(dst.name)


SM = "20261216-143453"          # SMii7Y stream 1 h 44, WedryLP style, English; my own review of 16. 12.


def smii():
    from neoncut import assets
    p = copy(SM)
    pipeline.reselect(p)
    pipeline.edit(p, preview=True)
    st, tl = p.state, p.state["timeline"]
    sel = [s for s in sorted(st["stories"], key=lambda s: s["s"]) if s["selected"]]
    has = lambda txt: any(txt in (s.get("text") or "") for s in sel)
    hook = " ".join(w["w"] for c in tl["clips"] if c["kind"] == "hook" for w in c.get("words", []))  # what the teaser really says (punch + the line before)
    m = tl["frames"] / 30 / 60
    out = [
        ("SMii7Y: teaser má kontext (6+ slov), ne holé „Oh my gosh.“", len(hook.split()) >= 6),
        ("SMii7Y: bez vaty – každá scéna je silný moment, kostra děje, spojka nebo musí zůstat; 10–38 min (člověk: 31)",
         10 <= m <= 38 and all((s.get("brain") or "").startswith(("silný příběh", "kostra děje", "spojuje scénu", "musí zůstat",
                                                                    "náhrada", "přidal jsi"))
                               for s in sel)),
        ("SMii7Y: video končí rozloučením „See you guys“", "See you guys" in (sel[-1].get("text") or "")),
        ("SMii7Y: silné momenty zůstávají (Police finish, death count, face full of a jaw)",
         has("Police finish") and has("death count") and has("face full of a jaw")),
        ("SMii7Y: logistika venku („there's no food here“, „What if you need a crowbar?“)",
         not has("there's no food here") and not has("What if you need a crowbar?")),
        ("SMii7Y: aspoň 1 meme s vysokou jistotou (SMii7Y sám obrázkové memy nepoužívá – humor dělá střih)", len(tl["overlays"]) >= 1),
        ("SMii7Y: žádný meme není prázdná šablona (Surprised Joey s bílými poli)",
         not any(o["kind"] == "meme" and assets.blank(o["path"]) >= assets.BLANK for o in tl["overlays"])),
        ("SMii7Y: žádný záběr uvnitř slova", not __import__("midword").count(st)[1]),
    ]
    p.save()
    try:                                                # the human editor's own cut of this stream (analyza/pary_*.py, 21. 12.)
        import pary_neoncut
        r = pary_neoncut.compare(p.id, "bwteSD1jmNQ")
        out.append(("SMii7Y: délka a rytmus jako lidský střihač (Fat Chance: 25–38 min, úsek 12–25 s, 2–4 střihy/min; člověk 31 min, 15 s, 3,1)",
                    25 <= r["neoncut"]["ponechano_min"] <= 38 and 12 <= r["neoncut"]["delka_useku_median_s"] <= 25
                    and 2 <= r["neoncut"]["strihu_za_minutu"] <= 4))
    except FileNotFoundError:                           # no paired human cut on this PC
        pass
    shutil.rmtree(p.dir, ignore_errors=True)
    return out


def critic_reads_once(stories):
    """Speed (18. 12.): the critic asks every question about one text in a row, so the AI reads each text once."""
    from neoncut import critic
    st = [{k: v for k, v in s.items() if k != "critic"} for s in json.loads(json.dumps(stories))]
    calls, yes = [], ai.yes
    ai.yes = lambda ctx, q: calls.append(ctx) or 0.0
    try:
        critic.review(st, lambda *a: None)
    finally:
        ai.yes = yes
    return bool(calls) and 1 + sum(a != b for a, b in zip(calls, calls[1:])) == len(set(calls))


def main():
    ai.available = lambda: False                                    # everything the AI saw is in the project
    pipeline._render = lambda *a, **k: None
    p = copy(FN)
    pipeline.reselect(p)
    pipeline.edit(p, preview=True)
    st, tl, fps = p.state, p.state["timeline"], 30
    S = {s["id"]: s for s in st["stories"]}
    U = [u for u in st["units"]]
    kept = lambda a, b: [u for u in U if a <= u["s"] < b and u["selected"]]
    out_t = lambda c, rel: c["start"] / fps + rel
    focus = [(out_t(c, f["t"]), c["src_in"] + f["t"] * c["speed"], f) for c in tl["clips"] for f in c["motion"].get("focus", [])]
    checks = [
        ("Stormbreaker je zbraň: plán videa v intru (Thor, Stormbreaker) zůstává", S["t00_s006"]["selected"]),
        ("rate skinu: ohlášený rate i samotné hodnocení zůstávají",           # by text: story ids move when the analysis runs again
         all(x["selected"] for x in st["stories"] if "7 z 10" in (x.get("text") or "")
             for x in (x, S.get((x.get("critic") or {}).get("payoff_of")) or x))
         and any("7 z 10" in (x.get("text") or "") for x in st["stories"])),
        ("maturák / after: celá pasáž je venku", not kept(1470, 1566)),
        ("„Toto asi do videa dát nemůžu“: venku", not kept(2136, 2147)),
        ("zoom na „mapa nová“ v lobby: žádný HUD zoom do 0:30", not any(t < 30 and f["z"] == 2.0 and f["y"] < 0.2 for t, _, f in focus)),
        ("Stormbreaker ≠ storm: slovo nespouští zoom na mapu",
         not any(rx.search("stormbreaker") for rx, *_ in FOCUS) and any(rx.search("storm") for rx, *_ in FOCUS)),
        ("HUD zoom jen kde AI prvek viděla (ne smrt 34:42, ne quest 37:55)",
         not any(abs(src - 2082.4) < 1 or abs(src - 2275.0) < 1 for _, src, _ in focus)),
        ("zoom na Dana, když s ním mluví v lobby (0:37 zdroje)", any(abs(src - 37.6) < 0.5 for _, src, _ in focus)),
        ("vizitka DANHERNISVET při prvním zoomu na Dana", any(x["style"] == "nick" and x["text"] == "DANHERNISVET" for x in tl["text"])),
        ("autor (LekiFr) vizitku nedostává", card("LekiFr_") is None and not any(x["style"] == "nick" and "LEKI" in x["text"].upper() for x in tl["text"])),
        ("video ~20 min (styl Smusa)", 17 <= tl["frames"] / fps / 60 <= 22),
        ("žádný záběr nezačíná ani nekončí uvnitř slova", not __import__("midword").count(st)[1]),
        ("4.0 scénář: vyhozeno se správným důvodem (maturák = soukromé, „do videa dát nemůžu“ = tvůj příkaz)",
         any(x["proc"] == "soukromá řeč mimo hru" for x in st.get("scenar", {}).get("vyhozeno", []))
         and any(x["proc"].startswith("tvůj hlasový příkaz") for x in st.get("scenar", {}).get("vyhozeno", []))),
        ("4.0 mozky: každá scéna má zadání od creative brainu a odpověď NEON CUTu (délka, záběry)",
         bool(st.get("scenar", {}).get("sceny")) and all(x.get("zadani") and (x.get("odpoved") or {}).keys() & {"delka", "chybi"}
                                                          for x in st["scenar"]["sceny"])),
        ("4.0 scénář: každá vybraná scéna má roli a důvod",
         bool(st.get("scenar", {}).get("sceny")) and all(x["role"] and x["proc"] for x in st["scenar"]["sceny"])),
        ("shorts: každý klip má po vystřižení pauz aspoň 15 s řeči (Fortnite 18. 12.: klip 5 s)",
         all(sum(next(u for u in U if u["id"] == i)["e"] - next(u for u in U if u["id"] == i)["s"] + 0.26 for i in c["units"]) >= 15
             for c in __import__("neoncut.shorts", fromlist=["pick"]).pick(st, 4))),
        ("žádný otřes do běžné řeči bez pointy",
         not any(c["kind"] in ("talk", "hook") and s["a"] < 10 and not any(abs(q["t"] - s["t"]) <= 1.5 for q in c["motion"]["punch"])
                 for c in tl["clips"] for s in c["motion"].get("shake", []))),
        ("rychlost: kritik čte text každé scény jen jednou (otázky k ní jdou za sebou)", critic_reads_once(st["stories"])),
        ("obrázky 19. 12.: skutečná podoba (Shakira zpěvačka, Thor = herec z filmu), kamarád ani hra ne",
         all(ok for _, ok in __import__("test_obrazky").checks())),
        ("koš 19. 12.: smazaný projekt jde 30 dní vrátit (smazáno 20 projektů natrvalo)",
         all(ok for _, ok in __import__("test_kos").checks())),
        ("instalátor 21. 12.: přibalený model přepisu se použije, nic se nestahuje",
         all(ok for _, ok in __import__("test_instalace").checks())),
        ("asset pack 18. 12.: zvuky z packu se poznají podle názvu (dřív 490 nezařazených)",
         all(__import__("neoncut.assets", fromlist=["x"]).sfx_kind(n) == k for n, k in [
             ("08 Rewinding.wav", "rewind"), ("Wine Glass Shatter.mp3", "impact"), ("05 Reboot Failure.wav", "glitch"),
             ("01 Evolve_Brassy Swell.wav", "riser"), ("Take the L - Fortnite Sound Effect (HD).mp3", "meme"),
             ("Cvrček.mp3", "meme"), ("Water drop.mp3", None), ("Whoosh #3.mp3", "whoosh")])),
    ]
    shutil.rmtree(p.dir, ignore_errors=True)
    checks += smii()
    bad = 0
    for name, ok in checks:
        print(("OK   " if ok else "FAIL ") + name)
        bad += not ok
    print(f"{len(checks) - bad}/{len(checks)} v pořádku")
    return bad


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    sys.exit(1 if main() else 0)
