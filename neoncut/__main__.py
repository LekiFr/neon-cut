import sys
import webbrowser

from .config import ffmpeg_exe
from .server import serve


def main():
    port = next((int(a) for a in sys.argv[1:] if a.isdigit()), 7070)
    url = f"http://127.0.0.1:{port}/"
    ffmpeg_exe()
    try:
        srv = serve(port)
    except OSError:                                    # an older window is still running on this port
        print("NEON CUT už běží v jiném okně – otevírám ho v prohlížeči.\n"
              "Pokud jsi program aktualizoval, zavři nejdřív to staré okno a spusť run.bat znovu.")
        webbrowser.open(url)
        return
    print(f"NEON CUT 3.0 běží na {url}  (zavřením okna ukončíš)")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        from . import ai
        ai.stop()


main()
