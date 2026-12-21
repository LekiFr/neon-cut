# NEON CUT 2

> **© 2026 LekiFr · NEON CUT · Všechna práva vyhrazena.** Kód je zveřejněn jen ke čtení – bez svolení autora ho nesmíte kopírovat, upravovat ani používat. Viz [LICENSE](LICENSE).

Offline AI střihač gaming záznamů. Zdarma, bez internetu (kromě volitelných memů a fotek).

## Spuštění
Dvojklik na `run.bat`. Otevře se prohlížeč s aplikací (http://127.0.0.1:7070).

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
