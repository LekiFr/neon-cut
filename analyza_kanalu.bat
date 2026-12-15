@echo off
chcp 65001 >nul
cd /d "%~dp0"
title NEON CUT - analyza 6 kanalu
echo.
echo  NEON CUT: analyza stylu 6 YouTube kanalu (36 videi, 10-12 hodin)
echo  Muzes kdykoli zavrit okno - pri dalsim spusteni pokracuje, kde skoncila.
echo  Prubeh: data\analyza\batch.log
echo.
start "NEON CUT - stahovani videi" /min python analyza\batch.py download
python analyza\batch.py scan
echo.
echo  Hotovo. Napis Claudovi, at projde vysledky.
pause
