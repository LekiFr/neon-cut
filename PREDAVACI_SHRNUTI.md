# NEON CUT – předávací shrnutí (stav 14. 12. 2026)

## Co to je
Offline AI střihač gaming záznamů pro Honzu (komunikace česky). Python + webové UI v prohlížeči.
Zdarma, bez placených API, běží lokálně. Uživatel testuje sám. Smí se instalovat programy. Chce stručné odpovědi a šetřit usage.
- Spuštění: `run.bat` → http://127.0.0.1:7070 (test: `python -m neoncut 7071 --no-browser`, `.claude/launch.json` „neoncut-test“)
- Kód: `neoncut/`, data: `data/` (projekty `data/projects2/<id>/project.json`, cache `data/cache`, modely `data/models`, ffmpeg `data/bin`)
- PC: Intel i3-N305 (8 malých jader), **7,7 GB RAM** (hlavní brzda), Intel UHD, NVMe SSD.

## Moduly (neoncut/)
pipeline (analýza/střih/render/export), asr (přepis), story (příběhy, memy+AI brána), timeline (Editor: střih, zoomy, memy, SFX, hudba),
render, mix, layout (kamera: půlka/půlka i roh), assets (asset pack, VMEMES katalog, nálady hudby), memecat (201 meme šablon),
ai (llama.cpp server, modely main/smart), shorts (clipper), thumbnail (náhledy YT), resolve (export DaVinci), download (záznam z odkazu),
learn (učení z úprav), manual (Střižna – odebrána z UI, kód nečinný), reference (styl z YouTube referencí), server, web/ (UI).
**Dva „lidé“:** `neoncut/` = střihač (mechanická práce, ruce), `creative/` = kreativní producent (výběr příběhů, memy, zoomy, efekty, titulky, SFX, hudba, hlasitosti). Producent nic neimportuje z neoncut; střihač mu půjčuje ruce (`timeline.Editor`: window/busy/next_speech/meme/duration…). Přesun 14. 12. ověřen: časové osy bajt po bajtu stejné jako před přesunem.
**Spolupráce (14. 12.):** producent posílá rozhodnutí (memy, obrázky, efektové memy, SFX, hudba) jako JSON návrhy, střihač je kontroluje (`timeline.Editor.check`: čas, místo, řeč, asset) a provádí (`apply`); revize max 4, opakovaná chyba/15 s → „bez efektu“ + nevyřešeno. Protokol `creative/protocol.py`, záznam `data/projects2/<id>/dialog.json`, panel „Spolupráce mozků“ v Kontrole. Zoomy/zpomalovačky zatím mimo protokol.

## Hotové a ověřené
- Přepis: slovenský Whisper (KInIT fine-tune) / large-v3-turbo; oprava herních slov po přepisu (airdrop, forged iron, duct tape, junk).
- Memy: AI brána měřená na 76 ručně ohodnocených místech: přesnost 56 % (E2B) → **68 %** (E4B, styl Dynamický). E4B (`gemma-4-E4B`) jen na memy, E2B na zbytek; snímky popisuje E2B (rychlost).
- Video memy: 34 v katalogu, střih na pointu (meme_cut), zvuk nehraje přes řeč. Hlasitost SFX podle loudness (ne peak).
- Hudba: nálada podle složek + změřeného zvuku (sound.character), ducking pod řečí (−12/−25 dB), ztišení pod memem.
- Kamera: split i roh (YuNet obličeje + hrany); editor pozice/velikosti/rámečku v UI (Kontrola). Default bez rámečku, 30 % šířky.
- Finál: **H.264, přesně 30 000 kbit/s CBR, x264 veryfast** (přání zákazníka, default `bitrate: "30000cbr"`), 1080p30, −14 LUFS.
- Clipper (tlačítko, jen na vyžádání): top 4 momenty → 9:16 s titulky, AI hodnotí „funguje samostatně“. Náhledy YT (3 varianty) se dělají s finálem + tlačítko.
- Export do DaVinci Resolve (tlačítko „Do DaVinci ↗“): čisté video + FCPXML (záběry/memy/SFX/hudba zvlášť) – **neověřeno v DaVinci**.
- Záznam z odkazu (Drive, Dropbox, OneDrive, WeTransfer, stránky s odkazem, YouTube); formáty i MPG/AVI/TS/VOB.
- Učení: smazané věci 2× → nepoužívat, ořez video memu, délka/posun memů (`data/cache/uceni.json`).
- Asset pack přesunut → program ho sám najde na ploše podle názvu (opraveno dnes; dřív potichu bez hudby/SFX/memů).

## Zkoušeno a zamítnuto (měřeno)
Herní slovník do Whisperu (vynechával věty), Parakeet TDT v3 (2,3× rychlejší, ale míchá polštinu/angličtinu), AI na grafice Vulkan (+17 %, E4B se nevejde),
dekódování Quick Sync v renderu (zaseklo se), 3 souběžné rendery (+1,5 %), rychlejší nastavení Whisperu (−14 % času, horší přepis), Střižna (nefungovala dle představ → odebrána z UI).

## Časy (2h22m slovenský záznam)
Přepis ~66 min, AI příběhy+memy ~80–90 min, finál ~50 min, náhled ~32 min. PC je blízko svého maxima.

## Projekty
- **Zakázka (slovenské 7DTD, zákazník @Xioraxik): `20261212-174849`** – Dynamický + reference, kamera vlevo. Reklamace (náhodné SFX 10:50/30:50, malá kamera) opravena, **nový finál vyrenderován 14. 12.** (`neon_cut.mp4`, 41,6 min, x264 CBR 30,1 Mbit/s, −14,2 LUFS, kamera 30 %); zaplacená 1. verze zálohována jako `neon_cut_v1_zaplacena.mp4`. Zbývá: poslat zákazníkovi.
- `20261214-132517`, `20261214-161518` (záznam „závodíme v undergroundech…“ .mpg) – finály vznikly **pravděpodobně bez hudby/SFX/memů** (asset pack nebyl nalezen) → stříhat znovu.

## Otevřené body / další kroky
1. Zakázka: „Stříhat finál“ a zkontrolovat 10:50 a 30:50 + velikost kamery.
2. Dnešní 2 projekty: „Stříhat finál“ znovu (teď s hudbou).
3. Na ploše jsou 2 asset packy (`Desktop\asset pack`, `Desktop\claude ai\asset pack`) – program bere první; jeden smazat/sjednotit.
4. DaVinci export ověřit po instalaci DaVinci Resolve (pozice/velikost memů, hlasitosti).
5. Navržené, neudělané: hodnocení 👍/👎 v aplikaci (učení vkusu uživatele), pravidla J/L-cut, „pattern interrupt“ ~15 s, nádech po pointě, ztišení hudby před pointou.
6. `data/settings.json` má staré `"encoder": "x264"` (náhled tím nejede přes Quick Sync) – zvážit `auto`.
7. Smazatelné: `data/bin/llama-vulkan` (76 MB), `data/models/parakeet-tdt-0.6b-v3` (640 MB), `srovnani kvality` (467 MB).
8. `requirements.txt` + kontrola v `run.bat` doplněny o `opencv-python-headless<5` a `rembg`.

Podrobnosti o novinkách: `NEON CUT 3.0 - co je nového a protokol testu.md`.
