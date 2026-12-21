@echo off
rem NEON CUT - stahne nejnovejsi verzi programu (slozka data s modely a projekty zustava)
cd /d "%~dp0"
where git >nul 2>nul || (echo Chybi Git. Nainstaluj ho z https://git-scm.com/download/win a spust znovu. & pause & exit /b 1)
echo Stahuji novou verzi...
git pull --ff-only || (echo. & echo Aktualizace se nepovedla - nejspis mas v kodu vlastni upravy. Napis Honzovi. & pause & exit /b 1)
echo Kontroluji knihovny...
python -m pip install -q -r requirements.txt
echo.
echo Hotovo - spust NEON CUT jako obvykle.
pause
