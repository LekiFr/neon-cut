"""NEON CUT as a Windows app: the server runs inside, the UI opens in its own window (pywebview + the WebView2 part
of Windows) – no browser, no console when started with pythonw (NEON CUT.exe does). Closing the window ends the program;
while an analysis or a render runs it asks first.

    pythonw -m neoncut              → the app window
    python -m neoncut 7071 --no-browser → only the server (tests, .claude/launch.json)"""
import ctypes
import importlib.util
import subprocess
import sys
import threading
import webbrowser

from .config import APP_DIR, DATA_DIR, ffmpeg_exe

NEEDED = ["numpy", "faster_whisper", "PIL", "yt_dlp", "cv2", "rembg", "webview"]
ICON = APP_DIR / "launcher" / "neoncut.ico"


def _quiet_output():
    """pythonw has no console: what the program prints goes to data/neoncut.log."""
    if sys.stdout is None or sys.stderr is None:
        log = open(DATA_DIR / "neoncut.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log


def _install_missing():
    """Missing libraries: install them in a visible window (the user sees the progress), then start again."""
    missing = [m for m in NEEDED if importlib.util.find_spec(m) is None]
    if not missing:
        return False
    py = sys.executable.replace("pythonw.exe", "python.exe")
    cmd = (f'echo Instaluji chybejici knihovny: {" ".join(missing)} & "{py}" -m pip install -r requirements.txt '
           f'&& start "" "{py.replace("python.exe", "pythonw.exe")}" -m neoncut || pause')
    subprocess.Popen(["cmd.exe", "/c", cmd], cwd=str(APP_DIR), creationflags=subprocess.CREATE_NEW_CONSOLE)
    return True


def _busy():
    from . import project
    return any(p.busy() for p in list(project._open.values()))


def _window(url):
    """The app window; returns when the user closes it. False when the window could not open (then the browser)."""
    try:
        import webview
    except ImportError:
        return False
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NeonCut.App")   # own taskbar icon, not Python's
    w = webview.create_window("NEON CUT", url, width=1400, height=900, min_size=(1000, 650), text_select=True)

    def closing():
        if _busy():                                     # an hours-long analysis must not die from one click
            return w.create_confirmation_dialog(
                "NEON CUT", "Právě běží analýza nebo render. Zavřením okna ji ukončíš a rozpracovaná část se ztratí.\n\n"
                            "Opravdu zavřít?")
        return True
    w.events.closing += closing
    webview.start(icon=str(ICON) if ICON.exists() else None)
    return True


def main():
    _quiet_output()
    if "--no-browser" not in sys.argv and _install_missing():
        return
    from .server import serve
    port = next((int(a) for a in sys.argv[1:] if a.isdigit()), 7070)
    url = f"http://127.0.0.1:{port}/"
    ffmpeg_exe()
    try:
        srv = serve(port)
    except OSError:                                    # NEON CUT already runs: one more window onto it
        print("NEON CUT už běží – otevírám další okno.")
        if not _window(url):
            webbrowser.open(url)
        return
    print(f"NEON CUT běží na {url}")
    server = threading.Thread(target=srv.serve_forever, daemon=True)
    server.start()
    try:
        if "--no-browser" in sys.argv or not _window(url):
            if "--no-browser" not in sys.argv:         # no pywebview: the old way, in the browser
                webbrowser.open(url)
            while server.is_alive():                   # join with a timeout: Ctrl+C still works on Windows
                server.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        from . import ai
        ai.stop()
        srv.shutdown()


main()
