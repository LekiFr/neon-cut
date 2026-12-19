@echo off
cd /d "%~dp0"
python -c "import numpy, faster_whisper, PIL, yt_dlp, cv2, rembg, webview" 2>nul || python -m pip install -r requirements.txt
python -m neoncut %*
pause
