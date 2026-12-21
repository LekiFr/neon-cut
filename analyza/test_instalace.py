"""Full installer: the bundled speech model is used instead of a download (temp folder, nothing real is touched)."""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def checks():
    from neoncut import asr
    import faster_whisper
    seen, out = [], []
    real_dir, real_cls, real_models = asr.MODELS_DIR, faster_whisper.WhisperModel, dict(asr._models)
    faster_whisper.WhisperModel = lambda path, **kw: seen.append(path) or object()
    try:
        with tempfile.TemporaryDirectory() as d:
            asr.MODELS_DIR, asr._models = Path(d), {}
            asr._model("large-v3-turbo", lambda *a: None)
            out.append(("bez přibaleného modelu: stáhne se podle jména", seen[-1] == "large-v3-turbo"))
            own = Path(d) / "faster-whisper-large-v3-turbo"
            own.mkdir()
            (own / "model.bin").write_bytes(b"x")
            asr._models = {}
            asr._model("large-v3-turbo", lambda *a: None)
            out.append(("přibalený model z data\\models se použije", seen[-1] == str(own)))
    finally:
        asr.MODELS_DIR, faster_whisper.WhisperModel, asr._models = real_dir, real_cls, real_models
    return out


if __name__ == "__main__":
    r = checks()
    for name, ok in r:
        print("OK  " if ok else "FAIL", name)
    print(f"{sum(ok for _, ok in r)}/{len(r)} v pořádku")
