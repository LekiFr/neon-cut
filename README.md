# NEON CUT

> **© 2026 LekiFr · NEON CUT · Všechna práva vyhrazena.** Kód je zveřejněn jen ke čtení – bez svolení autora ho nesmíte kopírovat, upravovat ani používat. Viz [LICENSE](LICENSE).

Offline AI střihač herních záznamů pro Windows. Dáš mu záznam hraní nebo streamu a dostaneš sestříhané video: program přepíše řeč, projde celý děj, vybere scény, sestříhá je a přidá přiblížení, memy, zvuky a hudbu podle druhu hry. AI běží na tvém počítači, záznamy nikam neodcházejí.

![Úvodní obrazovka](docs/5_start.jpg)

## Instalace
1. V **[Releases](https://github.com/LekiFr/neon-cut/releases/latest)** stáhni `NEON CUT Setup 5.0.exe` (na stránce se může jmenovat `NEON.CUT.Setup.5.0.exe`) a spusť ho.
2. Windows možná ukážou „Systém Windows ochránil počítač“ → **Další informace → Přesto spustit** (program není podepsaný placeným certifikátem).
3. Instalátor si sám stáhne AI modely (asi 7 GB, jen poprvé) z oficiálních zdrojů a ověří je. Pak NEON CUT spustíš ze Startu nebo z plochy.

Máš verzi 4? Nainstaluj 5.0 přes ni. Staré střihy zůstanou a otevřeš je na úvodní stránce v části „Střihy z NEON CUT 4“ jako kopii.

Požadavky: Windows 10/11 64bit, 8 GB RAM, asi 15 GB místa a místo na hotová videa. Grafická karta není potřeba.

## Postup
1. **Nový střih:** vyber soubor, složku nebo vlož odkaz (Úschovna, WeTransfer, Google Drive…). Asset pack se zvuky, hudbou a memy je nepovinný.
2. **Záznam:** zvol řeč, délku a styl (Let's play, Klidný, Dynamický, Hyper, nebo podle konkrétního kanálu). Druh hry pozná program z názvu, z děje a z řeči a řídí se jím nálada videa. Můžeš ho i vybrat sám.
3. **Scény:** program ukáže, co do videa vybral a proč. Zaškrtnutím scénu přidáš, odškrtnutím vyhodíš, posuvníkem změníš délku.
4. **Střih:** časová osa se záběry, memy, vtipy, zvuky a hudbou. Každou věc jde posunout, zkrátit nebo vyhodit a z asset packu přidat další.
5. **Hotové video:** 1080p nebo 1440p, náhledovky, Shorts, popis s kapitolami a projekt pro DaVinci Resolve.

![Výběr scén](docs/5_sceny.jpg)

![Střih](docs/5_strih.jpg)

![Hotové video](docs/5_hotovo.jpg)

## Co program dělá
- vybírá scény podle toho, co ve svých videích nechávají lidští střihači (naučeno na 53 dvojicích stream + hotové video)
- děj drží pohromadě: úvod, zlomy, vrchol a konec; na závěr si střih přečte jako divák a chybějící souvislosti doplní
- tempo, ticho, hudba a počet efektů podle druhu hry: horor a příběh nechávají ticho, akce a komedie jdou po reakcích
- přiblíží text, o kterém hráč mluví, a okénko kamery uhne, když by ho zakrývalo
- memy jen tam, kde se opravdu něco stalo, u každého je napsané proč
- hlasitost srovná na −14 LUFS a hotové video zkontroluje
- z tvých úprav se učí, nové chování ale zapne, až když ho schválíš

## Spuštění ze zdrojového kódu (pro vývoj)
Dvojklik na `run.bat`, nebo `python -m neon5`. Testy: `python -m neon5.tests`. Jak je program postavený, popisuje [neon5/STAVBA.md](neon5/STAVBA.md).
Verze 4 zůstává ve složkách `neoncut/` a `creative/` a spustí se přes `python -m neoncut`.

Licence součástí třetích stran: [THIRD_PARTY.txt](THIRD_PARTY.txt).
