# NEON CUT

> **© 2026 LekiFr · NEON CUT · Všechna práva vyhrazena.** Kód je zveřejněn jen ke čtení – bez svolení autora ho nesmíte kopírovat, upravovat ani používat. Viz [LICENSE](LICENSE).

Offline AI střihač herních záznamů pro Windows. Z několikahodinového streamu udělá video jako od střihače: projde celý záznam, pochopí, o čem je, vybere nejlepší scény, sestříhá je a přidá efekty, memy, zvuky a hudbu. AI běží na tvém počítači – záznamy nikam neodcházejí.

![Úvodní obrazovka](docs/1_start.jpg)

## Instalace
1. V **[Releases](https://github.com/LekiFr/neon-cut/releases/latest)** stáhni `NEON CUT Setup <verze>.exe` (jeden soubor) a spusť ho.
2. Windows možná ukážou „Systém Windows ochránil počítač“ → **Další informace → Přesto spustit** (program není podepsaný placeným certifikátem).
3. Instalátor si sám stáhne AI modely (~6,7 GB, jen poprvé) z oficiálních zdrojů a ověří je. Pak NEON CUT spustíš ze Startu nebo z plochy.

Požadavky: Windows 10/11 64bit, 8 GB RAM, ~15 GB místa. Grafická karta není potřeba.

## Jak to vypadá
**Creative brain projde celý záznam** – o čem video bude, kdo hraje, zlomy děje:

![Scénář](docs/2_scenar.png)

**Střih** – časová osa (řeč, akce, zpomalení, memy, zoomy) a styl jako tvůj oblíbený youtuber:

![Střih](docs/3_strih.jpg)

**Ty máš poslední slovo** – každý meme, obrázek a zvuk před finálem schválíš nebo vyhodíš:

![Schválení před finálem](docs/4_schvaleni.jpg)

## Spuštění ze zdrojového kódu (pro vývoj)
Dvojklik na `run.bat`.

## Postup
1. **Nový střih** → vyber video nebo složku s videi, případně asset pack (zvuky, hudba, fonty).
2. Zvol **styl** (Klidný / Dynamický / Hyper) a volby:
   - text ve videu: bez textu / jen pointy / celé titulky
   - efekty (zpomalovačky, replaye, freeze frame, glitch)
   - memy a fotky z internetu
   - teaser na začátku
   - hudba
3. **Analyzovat**: přepis řeči (uložený, podruhé hned), zvuk hry, lokální AI, která posoudí příběhy.
4. **Příběhy**: zaškrtni, co má být ve videu. Vždy se bere celý příběh (setup → pointa → reakce).
5. **Rychlý náhled** (960×540, za pár minut), nebo rovnou **Stříhat finál** (1080p30, −14 LUFS, připraveno pro YouTube).
6. **Kontrola**: video, časová osa efektů, YouTube popis s kapitolami. Volby se dají změnit a stříhat znovu bez nové analýzy.
7. **Export**: MP4 a text pro YouTube do zvolené složky.

## Co program dělá
- střih jen mezi celými větami v nejtišším místě, hluché pauzy pryč, herní akce mezi setupem a pointou zůstává
- punch-in zoom na pointě, otřes při výbuchu, whip zoom s bleskem mezi příběhy, jemný pohyb kamery, střídání výřezu
- přestřelky bez řeči: zpomalení → freeze frame „BOOM“ → zpět; replay nejlepší akce
- glitch při smrti, reakční memy, fotky zmíněných osob (jen ověřené osoby z Wikipedie)
- zvukové efekty k animacím, hudba podle nálady, ztišená pod řečí
- render přes Intel Quick Sync (pokud je), dva kusy najednou

Starý program je zazálohovaný v `zaloha/stary_program_2026-12-11.zip`.
