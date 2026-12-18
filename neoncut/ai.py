"""Free offline AI judge: llama.cpp server + Gemma GGUF. Story text first, question last → the KV cache
is reused, so every extra question about the same story costs only a few tokens."""
import hashlib
import json
import math
import os
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from .config import BIN_DIR, CACHE_DIR, MODELS_DIR

LLAMA = BIN_DIR / "llama" / "llama-server.exe"
PORT = 8091
_proc = None

SYSTEM = ("Jsi střihač českých a slovenských gaming videí na YouTube s 5 lety praxe (rychlé, vtipné, high-energy "
          "videa). Přepis může být česky nebo slovensky. "
          "Dostaneš úsek hrubého záznamu: přepis řeči hráče (s chybami rozpoznání) a značky ze zvuku hry. "
          "Posuzuješ ho jako celek – setup i pointu.")
YN = SYSTEM + " Odpovídáš vždy jediným slovem: Ano, nebo Ne."


_kind = "main"                     # which model the server runs: "main" (fast E2B) or "smart" (E4B, for memes)


def mmproj():
    """Vision projector made for the running model (lets the AI look at frames); E2B's projector does not fit E4B."""
    m = model(_kind)
    size = next((k for k in ("E4B", "E2B") if m and k in m.name), "")
    found = sorted(MODELS_DIR.glob(f"mmproj-*{size}*.gguf")) if size else sorted(MODELS_DIR.glob("mmproj-*.gguf"))
    return found[0] if found else None


def model(kind="main"):
    """main and smart are both the biggest model now (see below); smart was the one where it paid off first (memes:
    measured on 76 hand-labelled moments, E4B tells what happens in a moment far better than E2B)."""
    # 17. 12.: the result counts, not the speed (the user) – the biggest model that fits 8 GB RAM does everything;
    # E2B only if E4B is missing. 12B+ models need 8–16 GB for themselves: they do not run on this PC.
    order = ("gemma-4-E4B*.gguf", "gemma-4-E2B*.gguf")
    for pat in order + ("gemma*.gguf",):
        found = sorted(p for p in MODELS_DIR.glob(pat) if not p.name.startswith("mmproj"))
        if found:
            return found[0]
    return None


def available():
    return LLAMA.exists() and model() is not None


def start(log=print, kind="main"):
    global _proc, _kind
    if _proc and _proc.poll() is None:
        if model(kind) == model(_kind):
            return True
        stop()                                      # switch to the other model
    if not available():
        return False
    _kill_orphan()
    _kind = kind
    _proc = subprocess.Popen(
        [str(LLAMA), "-m", str(model(kind)), "--port", str(PORT), "--host", "127.0.0.1", "-c", "8192",
         "-t", str(os.cpu_count() or 4), "-np", "1", "--no-webui", "--reasoning-budget", "0",
         "--swa-full"]   # Gemma 4 = sliding window: without it the KV cache is never reused (measured 18. 12.: 2nd question on the same text 3 s → 0.3 s, +0.5 GB RAM)
        + (["--mmproj", str(mmproj())] if mmproj() else []),
        cwd=str(LLAMA.parent), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
    PIDFILE.write_text(str(_proc.pid))
    t0 = time.time()
    while time.time() - t0 < 240:
        if _proc.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", PORT), 0.3):
                pass
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2) as r:
                if json.loads(r.read()).get("status") == "ok":
                    return True
        except OSError:
            pass
        time.sleep(1)
    stop()
    return False


PIDFILE = CACHE_DIR / "llama.pid"


def _kill_orphan():
    """A llama-server we started earlier and never stopped (window closed during analysis): only that PID,
    and only if it really is llama-server.exe."""
    if not PIDFILE.exists():
        return
    pid = PIDFILE.read_text().strip()
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                         creationflags=0x08000000).stdout.decode("ascii", "replace")   # OEM codepage on Czech Windows
    if pid.isdigit() and "llama-server.exe" in out:
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True, creationflags=0x08000000)
        time.sleep(1)
    PIDFILE.unlink(missing_ok=True)


def stop():
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
        try:
            _proc.wait(10)
        except subprocess.TimeoutExpired:
            _proc.kill()
    _proc = None
    PIDFILE.unlink(missing_ok=True)


def _post(body):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())


def _cached(key, fn):
    m = model(_kind)
    if m and "E2B" not in m.name:                  # each model its own answers (E2B keeps its old cache)
        key = m.stem + "|" + key
    f = CACHE_DIR / "llm2" / (hashlib.sha1(key.encode()).hexdigest()[:20] + ".json")
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    v = fn()
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    return v


def yes(context, question):
    """Log-odds that the answer is 'Ano' (from token probabilities – far better calibrated than a 0-10 score)."""
    def ask():
        d = _post({"messages": [{"role": "system", "content": YN},
                                {"role": "user", "content": f"{context}\n\nOtázka: {question}"}],
                   "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 10, "cache_prompt": True,
                   "chat_template_kwargs": {"enable_thinking": False}})
        top = d["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        py = sum(math.exp(t["logprob"]) for t in top if t["token"].strip().lower().startswith(("ano", "yes")))
        pn = sum(math.exp(t["logprob"]) for t in top if t["token"].strip().lower().startswith(("ne", "no")))
        return max(-12.0, min(12.0, math.log((py + 1e-6) / (pn + 1e-6))))
    return _cached("yn2|" + context + "|" + question, ask)


def _img(path):
    import base64
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(Path(path).read_bytes()).decode()}}


def see(image, question, context=""):
    """Log-odds 'Ano' for a question about a video frame (None when no vision model)."""
    if not mmproj():
        return None
    def ask():
        d = _post({"messages": [{"role": "system", "content": YN},
                                {"role": "user", "content": [_img(image), {"type": "text", "text": f"{context}\n\nOtázka: {question}"}]}],
                   "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 10,
                   "chat_template_kwargs": {"enable_thinking": False}})
        top = d["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        py = sum(math.exp(t["logprob"]) for t in top if t["token"].strip().lower().startswith(("ano", "yes")))
        pn = sum(math.exp(t["logprob"]) for t in top if t["token"].strip().lower().startswith(("ne", "no")))
        return max(-12.0, min(12.0, math.log((py + 1e-6) / (pn + 1e-6))))
    return _cached("see|" + hashlib.sha1(Path(image).read_bytes()).hexdigest() + context + question, ask)


def see_en(image, question):
    """Like see(), asked in English without the Czech editor persona (the small model reads images better so)."""
    if not mmproj():
        return None
    def ask():
        d = _post({"messages": [{"role": "user", "content": [_img(image), {"type": "text", "text": question + " Answer Yes or No."}]}],
                   "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 10,
                   "chat_template_kwargs": {"enable_thinking": False}})
        top = d["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        py = sum(math.exp(t["logprob"]) for t in top if t["token"].strip().lower().startswith("yes"))
        pn = sum(math.exp(t["logprob"]) for t in top if t["token"].strip().lower().startswith("no"))
        return max(-12.0, min(12.0, math.log((py + 1e-6) / (pn + 1e-6))))
    return _cached("seen|" + hashlib.sha1(Path(image).read_bytes()).hexdigest() + question, ask)


def describe(image):
    """One English sentence about a game frame, incl. UI text like ELIMINATED / VICTORY ('' without vision model).
    English: the small model describes far more precisely than in Czech."""
    if not mmproj():
        return ""
    def ask():
        d = _post({"messages": [{"role": "user", "content": [_img(image), {"type": "text", "text":
                   "Describe this gameplay screenshot in one sentence: where is the player, what is happening, "
                   "and any big UI text (e.g. ELIMINATED, VICTORY, YOU PLACED, KNOCKED)."}]}],
                   "max_tokens": 60, "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}})
        return d["choices"][0]["message"]["content"].strip().split("\n")[0][:160]
    return _cached("desc|" + hashlib.sha1(Path(image).read_bytes()).hexdigest(), ask)


def json_ask(context, instruction, schema, max_tokens=160):
    def ask():
        d = _post({"messages": [{"role": "system", "content": SYSTEM + " Odpovídáš pouze JSON."},
                                {"role": "user", "content": f"{context}\n\nÚkol: {instruction}"}],
                   "max_tokens": max_tokens, "temperature": 0.2, "cache_prompt": True,
                   "response_format": {"type": "json_schema", "json_schema": {"name": "r", "schema": schema}},
                   "chat_template_kwargs": {"enable_thinking": False}})
        txt = d["choices"][0]["message"]["content"]
        return json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
    try:
        return _cached("js2|" + context + "|" + instruction + json.dumps(schema), ask)
    except (ValueError, KeyError):
        return {}


def sig(lo, temp=3.0):
    return 1 / (1 + math.exp(-lo / temp))
