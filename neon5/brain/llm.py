"""The local AI judge: llama.cpp server + Gemma. Every answer is stored, so the same question never costs time twice.
The text goes first and the question last: the model keeps the text it has read and each next question about it is quick."""
import base64
import hashlib
import json
import math
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from ..paths import BIN, CACHE, MODELS, NO_WINDOW, local, read_json, write_json

PORT = 8095
CPU, VULKAN = BIN / "llama" / "llama-server.exe", BIN / "llama-vulkan" / "llama-server.exe"
PIDFILE = CACHE / "llama5.pid"
SYSTEM = ("Jsi střihač českých a slovenských gaming videí na YouTube s 5 lety praxe (rychlé, vtipné, high-energy "
          "videa). Přepis může být česky nebo slovensky. "
          "Dostaneš úsek hrubého záznamu: přepis řeči hráče (s chybami rozpoznání) a značky ze zvuku hry. "
          "Posuzuješ ho jako celek – setup i pointu.")
YES_NO = SYSTEM + " Odpovídáš vždy jediným slovem: Ano, nebo Ne."
_proc, _gpu = None, None


class Offline(RuntimeError):
    """The AI server can't answer (not installed, crashed twice)."""


def model():
    """The biggest installed Gemma: E4B, else E2B."""
    for pat in ("gemma-4-E4B*.gguf", "gemma-4-E2B*.gguf", "gemma*.gguf"):
        got = sorted(MODELS.glob(pat))
        if got:
            return got[0]
    return None


def eyes():
    """The vision part made for the installed model (another size's does not fit), or None."""
    m = model()
    size = m and re.search(r"E\dB", m.name)
    return next(iter(sorted(MODELS.glob(f"mmproj-*{size[0]}*.gguf"))), None) if size else None


def installed():
    return CPU.exists() and model() is not None


def gpu():
    """A dedicated card with 6 GB free (Vulkan: AMD, NVIDIA), else ''. Intel graphics were measured slower than the CPU."""
    global _gpu
    if _gpu is None:
        _gpu = ""
        if VULKAN.exists():
            try:
                r = subprocess.run([str(VULKAN), "--list-devices"], capture_output=True, text=True, errors="replace", timeout=90,
                                   cwd=VULKAN.parent, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
                for name, free in re.findall(r"Vulkan\d+: (.+?) \(\d+ MiB, (\d+) MiB free\)", r.stdout + r.stderr):
                    if "intel" not in name.lower() and int(free) >= 6000:
                        _gpu = name.strip()
                        break
            except (OSError, subprocess.SubprocessError):
                pass
    return _gpu


def _orphan():
    """A server left by a window that crashed: only the process we wrote down, and only if it still is llama-server."""
    try:
        pid = PIDFILE.read_text().strip()
    except OSError:
        return
    if pid.isdigit():
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, creationflags=NO_WINDOW).stdout
        if b"llama-server" in out:
            subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True, creationflags=NO_WINDOW)
            time.sleep(1)
    PIDFILE.unlink(missing_ok=True)


def _launch(card):
    global _proc
    exe = VULKAN if card else CPU
    cmd = [str(exe), "-m", str(model()), "--port", str(PORT), "--host", "127.0.0.1", "-c", "8192", "-t", str(os.cpu_count() or 4),
           "-np", "1", "--no-webui", "--reasoning-budget", "0", "--swa-full"]          # swa-full: without it Gemma re-reads the text
    cmd += ["-ngl", "99"] if card else []
    cmd += ["--mmproj", str(eyes())] if eyes() else []
    try:
        _proc = subprocess.Popen(cmd, cwd=exe.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=NO_WINDOW)
    except OSError:
        return False
    PIDFILE.write_text(str(_proc.pid))
    end = time.time() + 240
    while time.time() < end and _proc.poll() is None:
        try:
            socket.create_connection(("127.0.0.1", PORT), 0.3).close()
            with local(f"http://127.0.0.1:{PORT}/health", timeout=2) as r:
                if json.loads(r.read()).get("status") == "ok":
                    return True
        except OSError:
            pass
        time.sleep(0.5)
    stop()
    return False


def start(log=lambda *a: None):
    """True when the AI is ready. A graphics card that fails is given up for this run; the processor always works."""
    global _gpu
    if _proc and _proc.poll() is None:
        return True
    if not installed():
        return False
    _orphan()
    if gpu():
        if _launch(True):
            log(f"AI běží na grafice {gpu()}.")
            return True
        log(f"AI na grafice {gpu()} nešla spustit – jedu na procesoru.")
        _gpu = ""
    return _launch(False)


def stop():
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
        try:
            _proc.wait(10)
        except subprocess.TimeoutExpired:
            _proc.kill()
    if _proc:
        PIDFILE.unlink(missing_ok=True)
    _proc = None


def _post(body):
    """One answer. A crashed server is started again once; it comes up only when a question really needs it."""
    data = json.dumps({"temperature": 0, "chat_template_kwargs": {"enable_thinking": False}, **body}).encode()
    for attempt in range(2):
        if not start():
            break
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", data=data, headers={"content-type": "application/json"})
            with local(req, timeout=600) as r:
                return json.loads(r.read())["choices"][0]
        except urllib.error.HTTPError as e:                # a question it refuses (too long…): asking again won't help
            raise Offline(f"AI odmítla otázku ({e.code})") from e
        except OSError:
            stop()
    raise Offline("Lokální AI neodpovídá")


def _stored(key, ask):
    m = model()
    if m and "E2B" not in m.name:
        key = f"{m.stem}|{key}"
    f = CACHE / "llm2" / (hashlib.sha1(key.encode()).hexdigest()[:20] + ".json")
    got = read_json(f)
    if got is None:
        got = ask()
        write_json(f, got)
    return got


def _probs(messages, n=10):
    """{first letters of the answer: probability} of a one-token answer."""
    top = _post({"messages": messages, "max_tokens": 1, "logprobs": True, "top_logprobs": n, "cache_prompt": True})
    return [(t["token"].strip().lower(), math.exp(t["logprob"])) for t in top["logprobs"]["content"][0]["top_logprobs"]]


def _odds(a, b):
    return max(-12.0, min(12.0, math.log((a + 1e-6) / (b + 1e-6))))


def _yes_no(messages):
    pr = _probs(messages)
    return _odds(sum(p for t, p in pr if t.startswith(("ano", "yes"))), sum(p for t, p in pr if t.startswith(("ne", "no"))))


def yes(context, question, system=None):
    """Log-odds that the answer is yes: taken from the probabilities, far better calibrated than asking for a grade.
    system: another opening, the same as in ask(), so that several questions about one text read it only once."""
    return _stored(f"yn2|{context}|{question}{system or ''}", lambda: _yes_no([
        {"role": "system", "content": system or YES_NO}, {"role": "user", "content": f"{context}\n\nOtázka: {question}" + (" Odpověz jen Ano, nebo Ne." if system else "")}]))


def choice(context, question, options):
    """{key: probability}; options = {key: what it means}. One letter is the whole answer. The same opening as in yes(), so a
    yes/no question about the same context next is nearly free."""
    letter = {chr(65 + i): k for i, k in enumerate(options)}
    assert len(letter) <= 26
    text = f"{question}\n" + "\n".join(f"{c}) {options[k]}" for c, k in letter.items()) + "\nOdpověz jen písmenem."

    def go():
        got = dict.fromkeys(options, 0.0)
        for t, p in _probs([{"role": "system", "content": YES_NO}, {"role": "user", "content": f"{context}\n\nOtázka: {text}"}], 20):
            if t[:1].upper() in letter and len(t.strip(").")) == 1:
                got[letter[t[:1].upper()]] += p
        return got
    return _stored(f"abc|{context}|{text}", go)


def ask(context, instruction, schema, max_tokens=160, system=None):
    """A JSON answer of the given shape; {} when the model's answer can't be read."""
    def go():
        txt = _post({"messages": [{"role": "system", "content": system or SYSTEM + " Odpovídáš pouze JSON."},
                                  {"role": "user", "content": f"{context}\n\nÚkol: {instruction}"}],
                     "max_tokens": max_tokens, "temperature": 0.2, "cache_prompt": True,
                     "response_format": {"type": "json_schema", "json_schema": {"name": "r", "schema": schema}}})["message"]["content"]
        return json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
    try:
        got = _stored(f"js2|{context}|{instruction}{json.dumps(schema)}{system or ''}", go)
        return got if isinstance(got, dict) else {}
    except (ValueError, KeyError):
        return {}


def _look(image, question):
    return [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(Path(image).read_bytes()).decode()}},
        {"type": "text", "text": question}]}]


def _pic(image):
    return hashlib.sha1(Path(image).read_bytes()).hexdigest()


def see(image, question):
    """Log-odds of yes for an English question about a picture (the model reads pictures better in English); None = no eyes."""
    if not eyes():
        return None
    return _stored(f"seen|{_pic(image)}{question}", lambda: _yes_no(_look(image, question + " Answer Yes or No.")))


def letters(image, question, options, tag):
    """{name: log-odds} for a question answered with one letter; options = {letter: name}, the other letters count against."""
    def go():
        pr = {}
        for t, p in _probs(_look(image, question)):
            pr[t[:1].upper()] = pr.get(t[:1].upper(), 0.0) + p
        total = sum(pr.values())
        return {name: round(_odds(pr.get(c, 0.0), total - pr.get(c, 0.0)), 2) for c, name in options.items()}
    return _stored(f"{tag}|{_pic(image)}", go) if eyes() else None


def describe(image):
    """One English sentence about a game frame ('' without eyes). It is not asked about writing: it repeated the examples it was given."""
    if not eyes():
        return ""
    q = "Describe this gameplay screenshot in one sentence: where is the player and what is happening."
    return _stored(f"desc2|{_pic(image)}", lambda: _post({"messages": _look(image, q), "max_tokens": 60})["message"]["content"].strip().split("\n")[0][:160])


def share(odds, temp=3.0):
    """Log-odds → 0–1, softened: the model is surer than it should be."""
    return 1 / (1 + math.exp(-odds / temp))
