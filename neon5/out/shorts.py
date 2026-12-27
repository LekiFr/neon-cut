"""Vertical clips for Shorts, TikTok and Reels: the best moments cut on their own, the camera above the game (or the game over its
blurred copy), pauses cut out, big captions. The same moments are used for the thumbnails."""
import re
import time
from collections import Counter
from pathlib import Path

from .. import ff
from ..brain import llm, picture, speech
from ..brain.judge import language
from ..brain.scenes import plain
from ..cut.cutter import Words
from ..paths import mmss, replace
from ..settings import AUDIO_BITRATE, FPS, LUFS
from .render import _crop, _esc, _safe

W, H, CAM_H = 1080, 1920, 768
MIN, MAX, GAP = 15.0, 58.0, 8.0
VIRAL = "Fungoval by tento úsek sám o sobě jako vtipný YouTube Short nebo TikTok (je pochopitelný bez zbytku videa a má pointu nebo silnou reakci)?"
REAL = "Je to skutečné slovo, které by čtenář našel v textu, a ne zkomolenina?"
QUOTE = "Který z těchto výroků hráče nejvíc upoutá jako {} (vtipný, překvapivý nebo dramatický, pochopitelný i bez videa)?"
RUDE = re.compile(r"jeb|kurv|\bpic|kokot|curak|chuj|sra[tc]|sran[yeoi]|hovn|mrd|[zy]drb|\bbuz|prdel|\brit(i|e|ou)?\b|debil|retard|negr|hajzl")
FOREIGN = re.compile(r"(?![A-Za-z\u00C0-\u024F])[^\W\d_]")      # a letter of another writing: the small model finished a Slovak name with "готов"
TITLE_SHAPE = {"type": "object", "properties": {"t": {"type": "string"}}, "required": ["t"]}


def candidates(scenes, units, n, taken=()):
    """[{scene, take, units, a, b, score, title}]: n best scenes as clips with 15–58 s of speech. A short one takes its setup and the
    reaction from around it, a long one ends just after the punchline. taken: clips to stay away from."""
    lines, by = {}, {u["id"]: u for u in units}
    for u in sorted(units, key=lambda u: u["s"]):
        if not u.get("cut_why"):                                    # private talk and what the author wanted out never gets here
            lines.setdefault(u["take"], []).append(u)
    out = []
    good = [s for s in scenes if s["kind"] == "talk" and s["e"] - s["s"] >= 4]
    alive = lambda s: s.get("live", s["score"])
    for s in sorted(good, key=lambda s: (-alive(s) - 0.05 * bool(s["punch"]), s["id"])):
        line = lines.get(s["take"], [])
        ids = set(s["units"])
        at = [i for i, u in enumerate(line) if u["id"] in ids]
        if not at:
            continue
        i, j = at[0], at[-1]
        talk = lambda a, b: sum(line[k]["e"] - line[k]["s"] + 0.26 for k in range(a, b + 1))
        while talk(i, j) < MIN:
            before = i > 0 and line[i]["s"] - line[i - 1]["e"] < GAP
            after = j + 1 < len(line) and line[j + 1]["s"] - line[j]["e"] < GAP
            if before and (not after or talk(i, j) < MIN * 0.6):
                i -= 1
            elif after:
                j += 1
            else:
                break
        p = by.get(s["punch"])
        while p and j > i and talk(i, j) > MAX and line[j]["s"] > p["e"] + 3:
            j -= 1
        while j > i and talk(i, j) > MAX:
            i += 1
        a, b = line[i]["s"], line[j]["e"]
        if talk(i, j) < MIN or any(c["take"] == s["take"] and a < c["b"] + 30 and b > c["a"] - 30 for c in [*taken, *out]):
            continue
        out.append({"scene": s["id"], "take": s["take"], "a": round(a, 2), "b": round(b, 2), "score": alive(s), "title": s["title"], "punch": s["punch"],
                    "units": [u["id"] for u in line[i:j + 1]]})
        if len(out) == n:
            break
    return out


LINKS = {"a", "i", "ale", "alebo", "nebo", "ze", "lebo", "pretoze", "protoze", "takze", "cize", "tak", "tiez", "teda", "tedy", "no", "jo", "hej", "aby", "proste"}


def quotes(us, most):
    """What the player really said, cut at the commas: 2 to most words he was heard well in, nothing rude and no word before them that only
    ties them to the sentence ("ale fetch" and "který po mě střílil" stood on a thumbnail)."""
    out, seen = [], set()
    for u in us:
        part = []
        for w in u["words"]:
            part.append(w)
            if w["w"][-1] not in ".,!?…" and w is not u["words"][-1]:
                continue
            while part and (plain(part[0]["w"]) in LINKS or part[-1]["w"][-1] != "?" and re.match("kt[eo]r", plain(part[0]["w"]))):
                part = part[1:]
            text = " ".join(x["w"] for x in part).strip(" .,…-")
            key = plain(text)
            if 2 <= len(part) <= most and len(set(key.split())) > 1 and len(key) >= 7 and min(x.get("p", 1) for x in part) >= 0.5 and key not in seen and not RUDE.search(key):
                seen.add(key)
                out.append(text)
            part = []
    return out


def speller(units, lang, telling=False):
    """A test of a quote: he says each word more often, or the AI takes it for a real one. It cannot judge a whole sentence, a single word it
    can: 41 of 54 good ones pass and 2 of 38 broken (hluf, binz, ReageBet; Whisper was 0.98 sure of them).
    telling: one word at least is not of those he says all the time ("Čiže viete" names nothing)."""
    stem = lambda w: plain(w)[:5]
    often = Counter(s for u in units for s in {stem(w["w"]) for w in u["words"]})
    real = lambda w: often[stem(w)] > 3 or llm.yes(f"Slovo z automatického přepisu řeči ({lang}): „{w.strip('.,!?… ')}“", REAL) > 2

    def good(text):
        ws = [w for w in text.split() if len(plain(w)) >= 4]
        return (not telling or any(often[stem(w)] <= max(3, len(units) // 100) for w in ws)) and all(map(real, ws))
    return good


def quote(us, most, ask, good):
    """The player's own words for a thumbnail, a clip's name or a chapter, '' when he said nothing fit. People name videos so, and the
    spelling is the transcript's: the small model's own Slovak was full of mistakes (NAJVEČŠIU FÁRU). good: speller()."""
    said = quotes(us, most)
    if len(said) < 3:
        return ""
    got = llm.choice("Úsek videa:\n" + " ".join(u["text"] for u in us)[:900], ask, {x: x for x in said[-20:]})
    return next((x[0].upper() + x[1:] for x in sorted(got, key=got.get, reverse=True)[:8] if good(x)), "")


def best(p, n, progress, scenes=None, taken=()):
    """The n moments (of these scenes) that work on their own; the AI judges and names them."""
    st, o = p.state, p.options()
    by, cs = {u["id"]: u for u in st["units"]}, candidates(scenes or st["scenes"], st["units"], 12, taken)
    if not cs:
        raise ValueError("Nenašel jsem moment, který by fungoval sám o sobě.")
    if o["local_ai"] and llm.start(p.log):
        good = speller(st["units"], language(o))
        for k, c in enumerate(cs):
            progress(0.3 * k / len(cs), f"Vybírám momenty {k + 1} z {len(cs)}")
            text = "Úsek z gaming videa (přepis řeči hráče):\n" + " ".join(by[i]["text"] for i in c["units"])[:1200]
            c["score"] = round(0.5 * c["score"] + 0.5 * llm.share(llm.yes(text, VIRAL)), 3)
        for k, c in enumerate(sorted(cs, key=lambda c: -c["score"])[:n]):
            progress(0.3 + 0.7 * k / n, "Vymýšlím názvy")
            text = "Úsek z gaming videa (přepis řeči hráče):\n" + " ".join(by[i]["text"] for i in c["units"])[:1200]
            t = quote([by[i] for i in c["units"]], 7, QUOTE.format("název klipu"), good) or llm.ask(text, f"Napiš krátký chytlavý název klipu (max 6 slov) {language(o)}, pravdivý, bez emoji a bez uvozovek.", TITLE_SHAPE, 40).get("t")
            if t and len(t) > 3 and not FOREIGN.search(t):
                c["title"] = " ".join(t.replace('"', "").split()[:8])
    return sorted(cs, key=lambda c: -c["score"])[:n]


def pieces(clip, by, words):
    """The speech with the pauses cut out, at most 59 s. words (cutter.Words): as in the video, the voice tells where a word ends, not the transcript."""
    out = []
    for i in clip["units"]:
        s, e = by[i]["s"], by[i]["e"]
        a, b = max(0.0, words.outside(clip["take"], s - 0.08, s, e, -1)), words.outside(clip["take"], e + 0.18, s, e, 1)
        if out and a - out[-1][1] < 0.35:
            out[-1][1] = max(b, out[-1][1])
        else:
            out.append([a, b])
    left, keep = 59.0, []
    for a, b in out:
        if left > 0.3:
            keep.append((round(a, 3), round(min(b, a + left), 3)))
            left -= b - a
    return keep


def captions(clip, by, segs, y):
    """One to three words at a time, where the eye is."""
    words, t0, rows = [w for i in clip["units"] for w in by[i]["words"]], 0.0, []
    for a, b in segs:
        chunk = []
        for w in [w for w in words if a <= w["s"] < b] + [None]:
            if w and (not chunk or len(chunk) < 3 and len(" ".join(x["w"] for x in chunk + [w])) <= 18):
                chunk.append(w)
                continue
            if chunk:
                s = t0 + chunk[0]["s"] - a
                rows.append((s, max(s + 0.25, t0 + (w["s"] if w else min(b, chunk[-1]["e"] + 0.25)) - a), _safe(" ".join(x["w"] for x in chunk)).upper()))
            chunk = [w] if w else []
        t0 += b - a
    stamp = lambda t: f"0:{int(t // 60):02d}:{t % 60:05.2f}"
    return ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
            "OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
            "Style: cap,Arial Black,88,&H00FFFFFF,&H00000000,&H96000000,-1,1,8,4,5,60,60,0\n\n[Events]\nFormat: Layer, Start, End, Style, Text\n"
            + "".join(f"Dialogue: 0,{stamp(a)},{stamp(b)},cap,{{\\pos(540,{y})\\fscx80\\fscy80\\t(0,90,\\fscx100\\fscy100)}}{x}\n" for a, b, x in rows))


def make_one(clip, take, by, words, out, opts, folder):
    lay, segs, folder = take.get("layout") or {}, pieces(clip, by, words), Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ass = folder / f"{Path(out).stem}.ass"
    ass.write_text(captions(clip, by, segs, CAM_H if lay.get("cam") else 1380), encoding="utf-8-sig")
    inputs, g = [], []
    fill = lambda w, h: f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    for i, (a, b) in enumerate(segs):
        k, cam = inputs.count("-i"), picture.camera(take, a, b)
        inputs += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", take["path"]]
        if cam:
            own = cam[0] != take["path"]                            # a file of its own
            inputs += ["-ss", f"{cam[2]:.3f}", "-t", f"{b - a:.3f}", "-i", cam[0]] if own else []
            v = ((f"[{k + 1}:v]null[c{i}];[{k}:v]null[g{i}];" if own else f"[{k}:v]split[c{i}][g{i}];") +
                 f"[c{i}]{_crop(cam[1])},{fill(W, CAM_H)},setsar=1,fps={FPS}[x{i}];[g{i}]{_crop(lay['game'])},{fill(W, H - CAM_H)},setsar=1,fps={FPS}[y{i}];[x{i}][y{i}]vstack")
        else:
            v = (f"[{k}:v]split[c{i}][g{i}];[c{i}]{fill(W, H)},boxblur=24:2,eq=brightness=-0.12[x{i}];[g{i}]scale={W}:-2[y{i}];[x{i}][y{i}]overlay=0:(H-h)/2-120")
        d = b - a
        g.append(f"{v},fps={FPS},setsar=1,format=yuv420p,trim=duration={d:.3f},setpts=PTS-STARTPTS[v{i}];{ff.heard(take['path'], k)}aresample=48000,apad,atrim=duration={d:.3f},"
                 f"asetpts=PTS-STARTPTS,afade=t=in:d=0.02,afade=t=out:st={max(0.0, d - 0.03):.3f}:d=0.03[a{i}]")
    n = len(segs)
    g.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]")
    g.append(f"[v]ass='{_esc(ass)}'[vo];[a]loudnorm=I={LUFS}:TP=-1.5:LRA=11,aresample=48000[ao]")
    script = folder / f"{Path(out).stem}.txt"
    script.write_text(";".join(g), encoding="utf-8")
    part = Path(out).with_suffix(".part.mp4")
    ff.run(inputs + ["-/filter_complex", script, "-map", "[vo]", "-map", "[ao]", *ff.encode_args(ff.encoder(opts["encoder"]), True, opts["bitrate"]),
                     "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-movflags", "+faststart", "-y", part])
    replace(part, out)
    return sum(b - a for a, b in segs)


def make(p, progress, n=4):
    st, o = p.state, p.options()
    clips = best(p, n, lambda f, m: progress(0.4 * f, m))
    llm.stop()                                                      # its memory is needed for the render
    by, takes = {u["id"]: u for u in st["units"]}, {t["id"]: t for t in st["takes"]}
    game = " #fortnite" if any((t.get("layout") or {}).get("game_name") == "fortnite" for t in st["takes"]) else ""
    words, out = Words(st["units"], {i: speech.voice(t["path"], now=False) for i, t in takes.items()}), []
    for k, c in enumerate(clips, 1):
        progress(0.4 + 0.6 * (k - 1) / len(clips), f"Short {k} z {len(clips)}: {c['title'] or 'moment'}")
        text = " ".join(by[i]["text"] for i in c["units"])
        d = make_one(c, takes[c["take"]], by, words, p.dir / f"short_{k}.mp4", o, p.dir / "shorts_work")
        out.append({"file": f"short_{k}.mp4", "made": int(time.time()), "title": c["title"], "dur": round(d, 1), "at": c["a"], "text": text[:300],
                    "caption": f"{c['title'] or text[:60]} #shorts #gaming #fyp{game}"})
        p.log(f"Short {k}: {c['title'] or 'bez názvu'} ({d:.0f} s, v záznamu {mmss(c['a'])})")
    p.set(shorts=out)
