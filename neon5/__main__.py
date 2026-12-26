"""NEON CUT as a Windows app: the server runs inside, the page opens in its own window. Closing the window ends the program; while
something runs it asks first.

    pythonw -m neon5                      the window
    python -m neon5 7072 --no-browser     only the server"""
import ctypes
import importlib.util
import json
import os
import subprocess
import sys
import threading
import traceback
import webbrowser

from .paths import APP, DATA, ffmpeg, local

NEEDED = ("numpy", "imageio_ffmpeg", "faster_whisper", "PIL", "yt_dlp", "cv2", "rembg", "rapidocr_onnxruntime", "webview")
ICON = APP / "launcher" / "neoncut.ico"
WINDOWS_N = "Tahle verze Windows (označená N) nemá součásti pro práci s videem. Otevři Nastavení → Aplikace → Volitelné funkce, přidej „Media Feature Pack“, restartuj počítač a spusť NEON CUT znovu."


def _missing():
    """Libraries that are not there are installed in a window the user sees; then the program starts again."""
    if all(importlib.util.find_spec(m) for m in NEEDED):
        return False
    py = sys.executable.replace("pythonw.exe", "python.exe")
    subprocess.Popen(f'cmd.exe /c "echo Doinstaluju chybejici knihovny & "{py}" -m pip install -r requirements.txt && start "" "{py.replace("python.exe", "pythonw.exe")}" -m neon5 || pause"',
                     cwd=APP, creationflags=subprocess.CREATE_NEW_CONSOLE)       # one string: in a list Python writes the quotes as \", which cmd does not know
    return True


def _tell(text):
    """The program has no console: why it did not start is said in a window."""
    print(text)
    if "--no-browser" not in sys.argv:
        ctypes.windll.user32.MessageBoxW(None, text, "NEON CUT", 0x10)


def _ours(url):
    """Is it NEON CUT 5 that already uses the port? (Version 4 uses the same one.)"""
    try:
        with local(url + "api/system", timeout=30) as r:            # busy with a video it answers late; a second copy beside it would be worse
            return str(json.load(r).get("version", "")).startswith("5")
    except (OSError, ValueError):
        return False


def _window(url):
    try:
        import webview
        from webview.platforms.winforms import renderer
    except Exception:                                               # no .NET, a broken library: the page opens in the browser
        traceback.print_exc()
        return False
    if renderer != "edgechromium":                                  # Windows without WebView2: the old Internet Explorer engine would show an empty page
        return False
    from . import jobs
    from .out import publish
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NeonCut.App")
    w = webview.create_window("NEON CUT", url, width=1440, height=920, min_size=(1040, 680), text_select=True, background_color="#0E0F13")

    def closing():
        now = "Video se ještě ukládá do tvojí složky. Když okno zavřeš, neuloží se." if publish.copying else \
            "Ještě se pracuje na videu. Když okno zavřeš, práce se zastaví. Hotové kroky zůstanou a příště se naváže." if jobs.running() else ""
        return not now or w.create_confirmation_dialog("NEON CUT", now + "\n\nZavřít?")
    w.events.closing += closing
    try:
        webview.start(icon=str(ICON) if ICON.exists() else None)
    except Exception:
        traceback.print_exc()
        return False
    return True


def main():
    if sys.stdout is None or sys.stderr is None:                    # pythonw has no console
        DATA.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(DATA / "neoncut5.log", "a", encoding="utf-8", buffering=1)
    alone = "--no-browser" in sys.argv
    if not alone and _missing():
        return
    from . import jobs, server
    from .brain import llm
    port, srv = next((int(a) for a in sys.argv[1:] if a.isdigit()), server.PORT), None
    for port in range(port, port + 10):
        url = f"http://127.0.0.1:{port}/"
        try:
            srv = server.serve(port)
            break
        except OSError:
            if _ours(url):                                          # it already runs: one more window onto it
                return _window(url) or webbrowser.open(url)
    if not srv:
        raise RuntimeError("není volný port 7070–7079")
    ffmpeg()
    print(f"NEON CUT běží na {url}")
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        if alone or not _window(url):
            if not alone:
                webbrowser.open(url)
            while t.is_alive():
                t.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        p = jobs.running()
        if p:                                                       # let the job store what it has
            p.stop = True
            p.thread.join(8)
            p.save()
        llm.stop()
        os._exit(0)                                                 # an ffmpeg call in a thread must not keep a closed program alive


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        traceback.print_exc()
        _tell(WINDOWS_N if "cv2" in str(e) else f"NEON CUT se nepodařilo spustit: {e}\n\nPodrobnosti jsou v souboru {DATA / 'neoncut5.log'}.")
        sys.exit(1)
