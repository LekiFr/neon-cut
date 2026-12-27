"""Speech → words with times (faster-whisper, offline). Czech, Slovak, English; goes on where it was stopped."""
import gc
import json
import os
import re
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .. import ff
from ..paths import MODELS, NO_WINDOW, read_json, write_json

SR = 16000
SK = MODELS / "whisper-large-v3-turbo-sk-ct2"            # KInIT: about 3× fewer errors on Slovak
NAMES = {"cs": "čeština", "sk": "slovenčina", "en": "angličtina"}
MADE_UP = re.compile(r"(titulky|subtitles by|amara\.org|děkuji za pozornost|ďakujem za pozornosť|thanks for watching|www\.|\.com)", re.I)
# Czech and Slovak sound alike: with "auto" the block's language is the likeliest of the three the program knows
KNOWN = ("cs", "sk", "en")
# game words the models write by ear. A hint list given to Whisper made it skip whole sentences, so they are fixed after it
FIXES = [(re.compile(r"^(erdrob|erdrop|érdrop)\w*$", re.I), "airdrop"), (re.compile(r"^forger(on|onu|onom|ona)?$", re.I), "forged iron"),
         (re.compile(r"^(dakt\w*tejp\w*|daktejp\w*|duktejp\w*|daktap\w*|daktape)$", re.I), "duct tape"), (re.compile(r"^džang\w*$", re.I), "junk")]
STRETCHED, PLACES = 6.0, 12                              # one word over this many seconds is something else the model did not understand; at most so many are heard again
_models = {}


def _model(name):
    if name not in _models:
        from faster_whisper import WhisperModel
        own = MODELS / f"faster-whisper-{name}"          # brought by the installer; otherwise downloaded once
        _models[name] = WhisperModel(str(SK) if name == "sk" else str(own) if (own / "model.bin").exists() else name,
                                     device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    return _models[name]


def release():
    """Frees ~1 GB before the AI loads: both at once do not fit in 8 GB."""
    _models.clear()
    gc.collect()


def _talk_seconds(audio):
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    return sum(s["end"] - s["start"] for s in get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300))) / SR


def voice(path, now=True):
    """[[from, to], …] where somebody is heard, whether the transcript knows the words or not; None for a file without sound.
    now=False: only what is known already. In a finished Fortnite video words were cut in half: the transcript had missed them or timed
    them wrong. It listens 8 s at a time (15 s of work for an hour): over minutes it gets used to the game and missed one word in six."""
    tracks = voice_tracks(path) if now else ff.known(path, "voices1.json", [0])
    f = ff.cached(path, f"voice2{_mark(tracks)}.json")
    got = read_json(f)
    if got is not None or not now:
        return got
    from faster_whisper.vad import get_vad_model
    info, ear, out = ff.probe(path), get_vad_model(), []
    if not info["audio_streams"]:
        return None
    frame, piece, window = 512, 9375, 250                                             # 32 ms, 5 minutes, 8 s
    with ThreadPoolExecutor(4) as ex:
        for k in range(int(info["duration"] * SR / frame / piece) + 1):
            x = ff.audio(path, SR, k * piece * frame / SR, (piece + window) * frame / SR, only=tracks)
            n = len(x) // frame
            p, starts = np.zeros(n, np.float32), range(0, n, window // 2)
            for a, y in zip(starts, ex.map(lambda a: np.asarray(ear(x[a * frame:min(n, a + window) * frame])).ravel(), starts)):
                p[a:a + len(y)] = np.maximum(p[a:a + len(y)], y)
            out.append(p[:piece])
    p = np.concatenate(out)
    e = np.flatnonzero(np.diff(np.r_[0, p > 0.25, 0].astype(int)))
    got = []
    for a, b in zip(e[::2], e[1::2]):
        if (p[a:b] > 0.5).any() and b - a > 3:                        # 0.1 s of it
            if got and a - got[-1][1] <= 3:
                got[-1][1] = b
            else:
                got.append([a, b])
    got = [[round(float(a) * frame / SR, 2), round(float(b) * frame / SR, 2)] for a, b in got]
    write_json(f, got)
    return got


def voice_tracks(path):
    """The sound tracks where people talk: OBS can record the microphone on one and the friends on another. The track of everything only when they
    are not to be had apart: the game under the words makes the transcript worse."""
    n = ff.probe(path)["audio_streams"]
    if n < 2:
        return [0]
    got = ff.known(path, "voices1.json")
    if not got:
        x = np.ascontiguousarray(ff.taste(path, SR, 12, 20.0))
        talk, has = [_talk_seconds(y) for y in x], ff.inside(x)
        best = max(range(n), key=lambda k: (talk[k], -k))
        got = [k for k in range(n) if not has[k] and talk[k] >= max(3.0, 0.15 * talk[best])]
        if not got or _talk_seconds(x[got].sum(0)) < 0.9 * talk[best]:                 # somebody is heard only in the track of everything
            got = [best]
        write_json(ff.cached(path, "voices1.json"), got)
    return got


def _mark(tracks):
    return ff.mark(tracks) if len(tracks) > 1 else ""                # one track, whichever it is, had no mark before there could be more


def can_isolate():
    import importlib.util
    return importlib.util.find_spec("demucs") is not None


def _isolate(audio):
    """Demucs keeps the voice and drops the game (slow). Any trouble: the original sound."""
    with tempfile.TemporaryDirectory() as d:
        with wave.open(f"{d}/a.wav", "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
        subprocess.run([sys.executable, "-m", "demucs.separate", "-n", "htdemucs", "--two-stems", "vocals", "-d", "cpu", "-o", d, f"{d}/a.wav"],
                       capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        out = Path(d) / "htdemucs" / "a" / "vocals.wav"
        got = ff.audio(out, SR) if out.exists() else audio
        return got[:len(audio)] if len(got) >= len(audio) * 0.95 else audio


def _language(audio, last):
    if len(audio) < 1.5 * SR:
        return last or "cs"
    probs = dict(_model("large-v3-turbo").detect_language(audio[:30 * SR])[2])
    best = max(KNOWN, key=lambda k: probs.get(k, 0))
    return best if probs.get(best, 0) > 1e-4 else last or "cs"


def _heard(seg):
    """False for text Whisper makes up over noise and silence."""
    return not (seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.8 or seg.avg_logprob < -1.25 or seg.compression_ratio > 2.6
                or MADE_UP.search(seg.text or ""))


def glossary(text):
    """'wrench = vreňč*, vrench' on a line → [([heard words], right)], longest first. * = any ending, which stays (vreňčom → wrenchom)."""
    out = []
    for line in (text or "").splitlines():
        right, eq, heard = line.partition("=")
        if eq and right.strip() and not line.lstrip().startswith("#"):
            out += [(h.lower().split(), right.strip()) for h in heard.split(",") if h.strip()]
    return sorted(out, key=lambda x: -len(x[0]))


def _match(word, heard):
    """The ending left over when the word is the heard one, else None."""
    if heard.endswith("*"):
        return word[len(heard) - 1:] if word.startswith(heard[:-1]) else None
    return "" if word == heard else None


def fix(words, text=""):
    """Words written by ear → right ones. Only after the transcript: a hint list inside Whisper made it worse."""
    rules, out, i = glossary(text), [], 0
    core = [re.sub(r"[^\w]", "", w["w"]).lower() for w in words]
    while i < len(words):
        for heard, right in rules:
            n = len(heard)
            ends = [_match(c, h) for c, h in zip(core[i:i + n], heard)]
            if len(ends) == n and None not in ends:
                a, b = words[i], words[i + n - 1]
                tail = re.search(r"[^\w]*$", b["w"])[0]
                big = a["w"][:1].isupper() and right[:1].islower()
                out.append({**a, "w": (right[:1].upper() + right[1:] if big else right) + ends[-1] + tail, "e": b["e"]})
                i += n
                break
        else:
            out.append(words[i])
            i += 1
    return _fix(out)


def _fix(words):
    for w in words:
        core = re.sub(r"[^\w]", "", w["w"])
        good = next((g for rx, g in FIXES if core and rx.match(core)), None)
        if good:
            w["w"] = w["w"].replace(core, good)
    return words


def _again(path, words, track, progress=lambda f, m="": None):
    """Places where one word lasts many seconds, heard once more by the big model in the language it finds there: the player read an English task
    aloud and the Slovak model wrote "byť?" over 14 seconds of it, so the program did not know that he speaks, nor what the task was."""
    long = sorted((w for w in words if w["e"] - w["s"] > STRETCHED), key=lambda w: w["s"] - w["e"])[:PLACES]
    for k, w in enumerate(long, 1):
        progress(1.0, f"Znovu poslouchám nejasná místa: {k} z {len(long)}")                            # Stop works here too
        x = ff.audio(path, SR, w["s"], w["e"] - w["s"], only=track)
        segs, info = _model("large-v3-turbo").transcribe(x, beam_size=5, word_timestamps=True, condition_on_previous_text=False, no_speech_threshold=0.55)
        if info.language not in KNOWN or info.language_probability < 0.5:
            continue
        new = [{"w": k.word.strip(), "s": round(float(w["s"] + k.start), 3), "e": round(float(w["s"] + k.end), 3), "p": round(float(k.probability), 2), "l": info.language}
               for s in segs if _heard(s) and s.avg_logprob > -0.8 for k in s.words or [] if k.word.strip() and k.end - k.start < STRETCHED]
        if len(new) > 2:
            i = next(i for i, y in enumerate(words) if y is w)
            words[i:i + 1] = new
    return words


def transcribe(path, opts, progress, log):
    """{"language", "langs", "words": [{w, s, e, p, l}]}. The block being read is stored: Stop costs at most 5 minutes of footage."""
    lang, deep = opts["language"], bool(opts.get("voice_isolation")) and can_isolate()
    track = voice_tracks(path)
    f = ff.cached(path, f"asr_v3_{lang}{'_voice' if deep else ''}{_mark(track)}.json")
    got = read_json(f)
    if got and got.get("again"):
        return dict(got, words=fix(got["words"], opts.get("glossary")))
    info = ff.probe(path)
    dur, part = info["duration"], f.with_suffix(".part.json")
    if not info["audio_streams"]:
        return {"language": lang, "langs": {}, "words": []}
    done = {"t": dur, **got} if got else read_json(part) or {"t": 0.0, "words": [], "langs": {}}         # a transcript made before places were heard again
    if done["t"] and not got:
        log(f"Přepis naváže od {done['t'] / 60:.0f}. minuty.")
    progress(done["t"] / dur, "Načítám model přepisu")
    env = ff.envelope(path)
    if track != [0]:
        log(f"Hlas je na zvukové stopě č. {' a '.join(str(k + 1) for k in track)}, přepisuju z ní.")
    last = max(done["langs"], key=done["langs"].get, default=None)
    while done["t"] < dur - 0.2:
        a, b = done["t"], min(dur, done["t"] + 300)
        if b < dur:                                       # blocks end in the quietest place: no word is cut in half
            i = int((b - 20) * 100)
            b = (i + int(np.argmin(env[i:int(b * 100)]))) / 100 if i < len(env) else b
        x = ff.audio(path, SR, a, b - a, only=track)
        if len(x) > SR:
            if deep:
                progress(a / dur, "Odděluji hlas od hry")
                x = _isolate(x)
            lg = _language(x, last) if lang == "auto" else lang
            segs, _ = _model("sk" if lg == "sk" and (SK / "model.bin").exists() else "large-v3-turbo").transcribe(
                x, language=lg, beam_size=5, word_timestamps=True, condition_on_previous_text=False, no_speech_threshold=0.55,
                vad_filter=True, vad_parameters={"min_silence_duration_ms": 300, "speech_pad_ms": 250})
            for s in segs:
                if _heard(s):
                    ws = [{"w": w.word.strip(), "s": round(float(a + w.start), 3), "e": round(float(a + w.end), 3), "p": round(float(w.probability), 2), "l": lg}
                          for w in s.words or [] if w.word.strip()]
                    done["words"] += ws
                    done["langs"][lg] = done["langs"].get(lg, 0) + len(ws)
                progress((a + s.end) / dur, s.text.strip()[:90])
            last = lg
        done["t"] = b
        write_json(part, done)
    res = {"language": last or lang, "langs": done["langs"], "words": done["words"]}
    try:
        res.update(words=_again(path, done["words"], track, progress), again=True)
    except InterruptedError:
        raise
    except Exception as e:                                          # an hour of work must not fall with it; the next analysis tries again
        log(f"Nejasná místa se nepovedlo poslechnout znovu ({e}). Přepis je hotový i bez toho.")
    write_json(f, res)
    part.unlink(missing_ok=True)
    if len(done["langs"]) > 1:
        n = sum(done["langs"].values())
        log("Jazyky v řeči: " + ", ".join(f"{NAMES.get(k, k)} {v * 100 // n} %" for k, v in sorted(done["langs"].items(), key=lambda x: -x[1])))
    return dict(res, words=fix(res["words"], opts.get("glossary")))
