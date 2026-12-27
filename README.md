# NEON CUT

> **© 2026 LekiFr · NEON CUT · Všechna práva vyhrazena.** Kód je zveřejněn jen ke čtení – bez svolení autora ho nesmíte kopírovat, upravovat ani používat. Viz [LICENSE](LICENSE).

Offline AI střihač herních záznamů pro Windows. Dáš mu záznam hraní nebo streamu a dostaneš sestříhané video: program přepíše řeč, projde celý děj, vybere scény, sestříhá je a přidá přiblížení, memy, zvuky a hudbu podle druhu hry. AI běží na tvém počítači, záznamy nikam neodcházejí.

![Úvodní obrazovka](docs/5_start.jpg)

## Instalace
1. V **[Releases](https://github.com/LekiFr/neon-cut/releases/latest)** stáhni `NEON CUT Setup 5.2.exe` (na stránce se může jmenovat `NEON.CUT.Setup.5.2.exe`) a spusť ho.
2. Windows možná ukážou „Systém Windows ochránil počítač“ → **Další informace → Přesto spustit** (program není podepsaný placeným certifikátem).
3. Instalátor má asi 1 GB, protože je v něm rovnou model na slovenštinu. Zbylé AI modely (asi 7 GB, jen poprvé) si sám stáhne z oficiálních zdrojů a ověří je. Pak NEON CUT spustíš ze Startu nebo z plochy.

Máš starší verzi? Nainstaluj 5.2 přes ni. Střihy z verze 5 zůstanou, jak jsou, a ty z verze 4 otevřeš na úvodní stránce v části „Střihy z NEON CUT 4“ jako kopii.

Požadavky: Windows 10/11 64bit, 8 GB RAM, asi 15 GB místa a místo na hotová videa. Grafická karta není potřeba.

## Postup
1. **Nový střih:** vyber soubor, složku s videi nebo vlož odkaz (Úschovna, WeTransfer, Google Drive…). Máš webku a hru ve dvou souborech? Vyber složku, kde jsou, klidně každý ve své podsložce. Asset pack se zvuky, hudbou, memy a presety pro Premiere (`.prfpset`) je nepovinný.
2. **Záznam:** kde je kamera, pozná program sám; když chceš, vybereš to jedním tlačítkem (bez kamery, v rohu obrazu, vedle hry, zvlášť). Zvol řeč, délku a styl (Let's play, Klidný, Dynamický, Hyper, nebo podle konkrétního kanálu). Druh hry pozná program z názvu, z obrazu, z děje a z řeči a řídí se jím nálada videa. Můžeš ho i vybrat sám.
3. **Scény:** program ukáže, co do videa vybral a proč. Zaškrtnutím scénu přidáš, odškrtnutím vyhodíš, posuvníkem změníš délku.
4. **Střih:** časová osa se záběry, memy, vtipy, zvuky a hudbou. Každou věc jde posunout, zkrátit nebo vyhodit, přidat vlastní zvuk, obrázek i text a u záběru přepnout, jestli je vidět hra, kamera, nebo jen obličej. Tlačítko **Otevřít v Premiere** postaví celý střih v Premiere Pro po stopách (hra, kamera, přechody, memy, texty, zvuky, hudba) a všechno v něm jde dál upravit.
5. **Hotové video:** 1080p nebo 1440p, náhledovky, Shorts, popis na YouTube do 500 znaků s kapitolami a projekt pro Premiere Pro.

![Výběr scén](docs/5_sceny.jpg)

![Střih](docs/5_strih.jpg)

![Hotové video](docs/5_hotovo.jpg)

## Co program dělá
- vybírá scény podle toho, co ve svých videích nechávají lidští střihači (naučeno na 53 dvojicích stream + hotové video)
- jiný výběr pro jednoho hráče a pro partu kamarádů; přepneš ho na stránce Scény a hned vidíš rozdíl
- děj drží pohromadě: úvod, zlomy, vrchol a konec; na závěr si střih přečte jako divák a chybějící souvislosti doplní
- tempo, ticho, hudba a počet efektů podle druhu hry: horor a příběh nechávají ticho, akce a komedie jdou po reakcích
- v příběhové hře pozná cutscény podle obrazu a nechá je celé, nic přes ně nedá a ztiší v nich hudbu
- hluchá místa zkrátí na nádech a stříhá podle hlasu, ne podle přepisu, takže neusekne slovo
- co hra napíše na obrazovku (zabití, smrt, výhra), ve videu zůstane, i když u toho nikdo nemluví
- přiblíží se jen z důvodu: smích, výkřik, zásah, zabití nebo smrt; rozmazaný přechod dá jen do další hry nebo po dlouhém skoku
- webku natočenou do vlastního souboru najde, srovná ji se hrou podle zvuku a použije ji jako okénko i přes celý obraz
- smíchá všechny zvukové stopy záznamu (mikrofon, hra, kamarádi z OBS), nic nezazní dvakrát a v projektu pro Premiere je každá zvlášť
- přiblíží text, o kterém hráč mluví, a okénko kamery uhne, když by ho zakrývalo
- když hráč zakřičí, okénko kamery se zatřese, dokud křičí
- když několikrát za sebou řekne to samé, kamera se s každým slovem pomalu přiblíží k jeho obličeji
- všechno přes hru má stín; memy, přechody, otřesy a přiblížení se hýbou podle tvých vlastních presetů pro Premiere, když je v asset packu máš
- memy jen tam, kde se opravdu něco stalo, u každého je napsané proč
- hlasitost srovná na −14 LUFS a hotové video zkontroluje
- z tvých úprav se učí, nové chování ale zapne, až když ho schválíš

## Spuštění ze zdrojového kódu (pro vývoj)
Dvojklik na `run.bat`, nebo `python -m neon5`. Testy: `python -m neon5.tests`. Jak je program postavený, popisuje [neon5/STAVBA.md](neon5/STAVBA.md).

Licence součástí třetích stran: [THIRD_PARTY.txt](THIRD_PARTY.txt).
