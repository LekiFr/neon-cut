"""Speech → words with timestamps (faster-whisper, offline). Resumable, cached per file.

v3, tuned for Czech, Slovak and English (also mixed in one video):
- the microphone track is used when OBS recorded voice and game on separate tracks,
- optional voice isolation (Demucs) removes the game sound before transcription (slow),
- speech is cut into phrases (VAD) and the LANGUAGE IS DECIDED PER PHRASE: Slovak goes to the Slovak fine-tuned
  model (KInIT, ~3× fewer errors on Slovak), Czech and English to large-v3-turbo,
- beam search 5, word timestamps, hallucination filters."""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from . import media
from .config import MODELS_DIR

SR = 16000
SK_MODEL = MODELS_DIR / "whisper-large-v3-turbo-sk-ct2"
HALLU = re.compile(r"(titulky|subtitles by|amara\.org|děkuji za pozornost|ďakujem za pozornosť|titulky vytvoril|"
                   r"thanks for watching|www\.|\.com)", re.I)
# which languages a video may contain, and how much the chosen main language is preferred when Whisper hesitates
# (Czech and Slovak sound alike, so the main language wins unless the other one is clearly more likely)
ALLOWED = {"cs": {"cs": 1.0, "sk": 0.35}, "sk": {"sk": 1.0, "cs": 0.45},
           "en": {"en": 1.0, "cs": 0.3, "sk": 0.3}, "auto": {"cs": 1.0, "sk": 1.0, "en": 1.0}}
# English inside a Czech / Slovak video only for a long, clearly English stretch: short English bits ("nice",
# "well played", "you found pirate shop access") are transcribed fine in the main language, while switching a
# Czech phrase to English makes Whisper TRANSLATE it ("Tady je Shakira" → "That's a shocker")
EN_SWITCH = (0.9, 6.0)                                   # raw probability, seconds
VERSION = "v3"
_models = {}


def _model(key, log):
    if key not in _models:
        from faster_whisper import WhisperModel
        own = MODELS_DIR / f"faster-whisper-{key}"           # bundled by the full installer: no download on first use
        path = str(SK_MODEL) if key == "sk" else str(own) if (own / "model.bin").exists() else key
        log(f"Načítám model přepisu {'slovenský (KInIT)' if key == 'sk' else key}…")
        _models[key] = WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    return _models[key]


def release():
    """Free the speech models (~1 GB) before the AI model loads: the PC has 8 GB and both did not fit at once."""
    import gc
    _models.clear()
    gc.collect()


def voice_track(path):
    """Index of the audio track with the most speech (OBS: mic on its own track); 0 if there is only one."""
    n = media.probe(path)["audio_streams"]
    if n < 2:
        return 0
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    dur = min(240.0, media.probe(path)["duration"])
    best = (-1, 0)
    for k in range(n):
        a = media.read_audio(path, start=0, dur=dur, stream=k)
        sp = sum(s["end"] - s["start"] for s in get_speech_timestamps(a, VadOptions(min_silence_duration_ms=300))) / SR
        best = max(best, (sp, k))
    return best[1]


def isolate_voice(audio):
    """Demucs (htdemucs, two stems): keep the voice, drop game sound and music. ~1.3 s per second of audio."""
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "a.wav"
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        import wave
        with wave.open(str(src), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm)
        r = subprocess.run([sys.executable, "-m", "demucs.separate", "-n", "htdemucs", "--two-stems", "vocals",
                            "-d", "cpu", "-o", d, str(src)], capture_output=True, stdin=subprocess.DEVNULL,
                           creationflags=0x08000000)
        out = Path(d) / "htdemucs" / "a" / "vocals.wav"
        if r.returncode != 0 or not out.exists():
            return audio
        return media.read_audio(str(out))[:len(audio)]


def can_isolate():
    try:
        import demucs  # noqa: F401
        return True
    except ImportError:
        return False


def _language(turbo, chunk, main, prev):
    """Language of one phrase, limited to cs / sk / en and biased to the main language."""
    prior = ALLOWED.get(main, ALLOWED["auto"])
    if len(chunk) < 1.5 * SR:
        return prev or (main if main != "auto" else "cs")
    _, _, probs = turbo.detect_language(chunk)
    raw = dict(probs)
    if main != "en" and raw.get("en", 0) >= EN_SWITCH[0] and len(chunk) >= EN_SWITCH[1] * SR:
        return "en"
    scores = {l: p * prior.get(l, 0) for l, p in probs if l in prior}
    if not scores or max(scores.values()) < 1e-4:
        return prev or (main if main != "auto" else "cs")
    return max(scores, key=scores.get)


KW = dict(beam_size=5, word_timestamps=True, condition_on_previous_text=False, no_speech_threshold=0.55)
VAD = {"min_silence_duration_ms": 300, "speech_pad_ms": 250}


def _ok(s):
    return not ((s.no_speech_prob > 0.6 and s.avg_logprob < -0.8) or s.avg_logprob < -1.25
                or s.compression_ratio > 2.6 or HALLU.search(s.text or ""))


def _block(audio, lang, turbo, use_sk, log):
    """One block → [(segment, language)], always ONE pass (the CPU has no GPU: every extra pass doubles the time).
    Slovak → the Slovak fine-tuned model; Czech / English → large-v3-turbo; automatic → language of the block."""
    if lang == "auto":
        lang = _language(turbo, audio[:30 * SR], "auto", None)
    model = _model("sk", log) if lang == "sk" and use_sk else turbo
    segs, _ = model.transcribe(audio, language=lang, vad_filter=True, vad_parameters=VAD, **KW)
    return [(s, lang) for s in segs if _ok(s)]


def cache_file(path, opts):
    return media.cache_path(path, f"asr_{VERSION}_{opts['language']}{'_voice' if opts.get('voice_isolation') else ''}.json")


# English gaming words the Czech / Slovak models write phonetically (seen in real transcripts). Fixed after the
# transcription: a hint list given to Whisper (hotwords) was measured to make it skip whole sentences.
GAME_FIX = [(re.compile(r"^(erdrob|erdrop|érdrop)\w*$", re.I), "airdrop"),
            (re.compile(r"^forger(on|onu|onom|ona)?$", re.I), "forged iron"),
            (re.compile(r"^(dakt\w*tejp\w*|daktejp\w*|duktejp\w*|daktap\w*|daktape)$", re.I), "duct tape"),
            (re.compile(r"^džang\w*$", re.I), "junk")]


def fix_words(words):
    for w in words:
        core = re.sub(r"[^\w]", "", w["w"])
        for rx, good in GAME_FIX:
            if core and rx.match(core):
                w["w"] = w["w"].replace(core, good)
                break
    return words


def transcribe(path, opts, project):
    res = _transcribe(path, opts, project)
    fix_words(res["words"])
    return res


def _transcribe(path, opts, project):
    lang = opts["language"]
    cp = cache_file(path, opts)
    if cp.exists():
        return json.loads(cp.read_text(encoding="utf-8"))
    if not media.probe(path)["audio_streams"]:
        return {"language": lang, "words": []}
    log = project.log
    use_sk = SK_MODEL.exists() and lang in ("sk", "auto")
    turbo = None if lang == "sk" and use_sk else _model("large-v3-turbo", log)   # Slovak needs only its own model
    track = voice_track(path)
    if track:
        log(f"Hlas je na samostatné zvukové stopě č. {track + 1} – přepisuji jen ji.")
    isolate = opts.get("voice_isolation") and can_isolate()
    if isolate:
        log("Odděluji hlas od zvuku hry (Demucs) – přepis bude přesnější, ale pomalejší.")
    dur = media.probe(path)["duration"]
    env = media.envelope(path)
    part = cp.with_suffix(".part.json")
    t, words, langs = 0.0, [], {}
    if part.exists():
        pj = json.loads(part.read_text(encoding="utf-8"))
        t, words, langs = pj["t"], pj["words"], pj.get("langs", {})
        log(f"Navazuji na přerušený přepis od {t / 60:.1f} min.")
    while t < dur - 0.2:
        end = min(dur, t + 300)
        if end < dur:                                   # cut the block in the quietest 20 s → no split word
            a = int((end - 20) * 100)
            end = (a + int(np.argmin(env[a:int(end * 100)]))) / 100
        audio = media.read_audio(path, start=t, dur=end - t, stream=track)
        if isolate and len(audio) > SR:
            project.progress("asr", t / dur, f"Odděluji hlas {t / 60:.0f}–{end / 60:.0f} min")
            audio = isolate_voice(audio)
        if len(audio) > SR:
            for s, l in _block(audio, lang, turbo, use_sk, log):
                off = t
                ws = [{"w": w.word.strip(), "s": round(off + w.start, 3), "e": round(off + w.end, 3),
                       "p": round(w.probability, 2), "l": l} for w in (s.words or []) if w.word.strip()]
                words += ws
                langs[l] = langs.get(l, 0) + len(ws)
                project.progress("asr", (off + s.end) / dur, f"[{l}] {s.text.strip()[:80]}")
        t = end
        part.write_text(json.dumps({"t": t, "words": words, "langs": langs}, ensure_ascii=False), encoding="utf-8")
    main = max(langs, key=langs.get) if langs else lang
    if langs:
        log("Jazyky v řeči: " + ", ".join(f"{dict(cs='čeština', sk='slovenčina', en='angličtina')[k]} "
                                          f"{v * 100 // max(1, sum(langs.values()))} %" for k, v in
                                          sorted(langs.items(), key=lambda x: -x[1])))
    res = {"language": main, "langs": langs, "words": words}
    cp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    part.unlink(missing_ok=True)
    return res
