# NEON CUT 5 – stavba

Přepis od základu (zadání 21. 12. 2026). Verze 4 (`neoncut/`, `creative/`) zůstává beze změny, dokud pětka neprojde testy
a neskončí ve srovnání s lidským střihem aspoň stejně dobře.

## Pravidla
- `neon5` nic neimportuje z `neoncut` ani `creative`. Sdílí jen data: `data/models`, `data/bin`, `data/cache` (přepisy, obálky).
- Projekty pětky: `data/projects5`. Starý projekt se otevře jako **kopie** (`importer.py`), originál se nikdy nemění.
- Texty pro uživatele česky, kód a komentáře anglicky.

## Vrstvy (vyšší smí volat jen nižší)
| vrstva | moduly | co dělá |
|---|---|---|
| základ | `paths settings ff` | cesty, volby, styly, ffmpeg |
| běh | `store jobs` | projekty (atomické uložení, koš), jedna úloha najednou, odhad času, události |
| poznání | `brain/llm speech sound picture scenes rank voice pace` | co v záznamu je: řeč, zvuk, obraz, scény, hlasové příkazy autora |
| úsudek | `brain/judge plot memes choose genre viewer` | poznámky ze čtení, děj, memy, co do videa patří, žánr hry, kontrola očima diváka |
| střih | `cut/timeline cutter catalog rules director edits` | časová osa, záběry, efekty, memy, zvuky, hudba, ruční úpravy |
| výstup | `out/mix render check publish thumbs shorts davinci` | zvuk, obraz, kontrola, YouTube, náhledovky |
| učení | `learn` | poučení z úprav → kandidát → test → schválení (zlatá sada zůstává ve verzi 4) |
| aplikace | `pipeline server __main__ web/` | kroky, rozhraní, okno |

## Co je jinak než ve 4
1. **Kroky analýzy se ukládají** (`steps/<záznam>/<krok>.json` s otiskem vstupů): po pádu nebo zastavení se naváže.
   Nepovinný krok (děj, memy, vtipy), který selže, střih nezastaví – jen se to napíše.
2. **Jedna časová osa, jeden seznam prvků.** Každý prvek má `id`, `why` a případně `owner` (zvuk memu patří memu).
   Smazat, posunout, zamítnout = jedna operace podle `id`, nic nezůstane viset.
3. **Osa se před renderem ověří** (`timeline.check`): mimo video, chybějící soubor, překryv… se opraví nebo vypustí a napíše se to.
4. **Render po kusech s pamětí**: kus se stejným obsahem se podruhé nerenderuje. Zastavený render naváže. Záběry, které v záznamu navazují
   (mezera do 4 s), se čtou jedním otevřením (`render.NEXT`); čtení záznamu je 79 % času renderu. Zvuk se kóduje souběžně s obrazem.
   Hlasitost: jedno zesílení na −14 LUFS a omezovač špiček (`render.loudness`). `loudnorm` tu nepoužívat: když špičky nevyjdou pod strop,
   tiše přejde do dynamického režimu a hlasitost plave (7,8–12,8 dB v jednom videu). Tiché věty zesílí `mix.lift`.
5. **Výběr scén** stojí na naučené živosti (`rank`, 53 dvojic stream + lidský sestřih SMii7Y; na streamech, které neviděl, dá nechanou část
   nad vyhozenou v 75 % případů, u jiného tvůrce v 67 %). Učení: `python analyza/rank_uceni.py uloz`. Tři měřicí dvojice se neučí.
   Scény jsou krátké (do 20 s) jako kusy, které nechávají lidé. Ladí se jen na učicích streamech: `python analyza/vyber_sada.py`.
   Při výběru se délka odhaduje (`choose.heard`), konečnou řekne střihač (bod 21).
6. **Hra beze slov patří do videa.** Věty pokrývají jen 33–55 % toho, co lidé nechali. Živé úseky bez řeči jsou scény `play`,
   přestřelka mezi větami zůstává a styl s volbou `gap` nechá pauzu mezi dvěma nechanými větami (lidé nechají 98 % pauz do 6 s).
7. **AI čte celý záznam jednou** po tříminutových kusech (`judge.read`) a zapisuje si děj, název kapitoly, soukromou řeč, místo pro vtip a skutečné věci,
   o kterých je řeč. Scény neznámkuje: na 80 scénách byly její známky (nechal bys to, je to vtipné, nudné…) jako hod mincí (AUC 0,49–0,58).
   Otázky k jednomu kusu začínají stejným textem, takže ho model čte jen jednou.
8. **Co je na obrazovce napsané, se čte, ne popisuje** (`picture.big_text`, RapidOCR). AI si nápisy vymýšlela: v 5 z 20 snímků 7 Days to Die viděla
   ELIMINATED, KNOCKED nebo YOU PLACED. Čtečka našla hlášku u 7 ze 7 smrtí ve Fortnite za 1–3 s místo 11 s.
9. **Přiblížení na text, o kterém je řeč** (`picture.look_at_text`): řečené slovo je v otevřené nabídce, nebo je otevřený popis, dopis či zpráva.
   Neplatí to, co je na obrazovce pořád, ani nápověda, která se opakuje. Kamera při tom zmizí. V editoru jde každé přiblížení zrušit.
10. **Profil letsplayera** (`channels.json`) nese naměřená čísla (`mereni`) a zvlášť říká, co je jen odhad (`odhad`). Kamera přes celý obraz trvá
   1,5–2,7 s na konci nejsilnějších vět (`react_every`), na čtvrtině z nich je jen obličej (`close_share`), hudba hraje jen na krajích (`music_where`).
11. **Začátky a konce situací dýchají** (`cutter._breathe`): nechá se doznít poslední věta i nádech před první, tvrdý střih není uprostřed slova.
12. **Žádné útržky bez souvislosti** (`choose.LONE`): chvíle kratší než 9 s dostane, co se řeklo těsně před ní a po ní. Lidé mají kratších než 5 s
   jen 4 % situací a na učicích streamech je s tím výběr blíž jejich. Kontrola diváka smí kvůli vysvětlení vrátit nejvýš 8 s nebo dvojnásobek dané chvíle.
13. **Kapitoly se jmenují slovy hráče** (`publish.name_chapters`): AI vybírá z toho, co v kapitole řekl. Její vlastní slovenské názvy byly
    obecné nebo zkomolené („Západné oblasti a džehna“) a sama to nepozná (zkoušeno na 48 názvech). Jedno slovo ale posoudit umí
    (`shorts.speller`): z 54 dobrých slov pustí 41, z 38 zkomolených 2. Whisper sám si byl zkomoleninami jistý až na 99 %.
14. **Černá místa hlídá render sám** (`render.black`): filtr v řetězu nestojí nic, dodatečné čtení hotových 6 GB trvalo přes 3 minuty.
    Nález zůstává u svého kusu v `neon_cut.parts.json`, takže platí i pro kusy převzaté z minulého videa. Převzatý kus se vyjímá
    na mikrosekundu a ověří se jeho časy snímků (`ff.times`); dřív se na každém spoji ztratila setina a za 55 spojů byl obraz o 0,9 s kratší než zvuk.
15. **Náhledovky** (`thumbs`) mají stavbu podle uživatelových vlastních pro stejného hráče: postava velká u kraje bez obrysu, hra bez menu
    a ukazatelů, 2–4 slova hráče, poslední řádek žlutý. Kamera ze tmy se rozsvítí podle světla v místnosti (`_lit`), osvětlená zůstane.
16. **Stránka čte jen to, co server pošle** (`server.view`): test porovná pole, která používá `editor.js`, s tím, co přijde. Bez něj zůstal
    po přidání přiblížení boční panel prázdný.
17. **Otevřený soubor není důvod k chybě** (`paths.replace`). Windows nenahradí video, které má někdo otevřené. Server ho proto čte po kouscích
    a mezi nimi zavírá (stačil pozastavený přehrávač na stránce), na cizí přehrávač render čeká s hláškou. Projekt se do koše přejmenuje celý, nebo vůbec.
18. **Kopie projektu ze čtyřky** (`importer._sides`): když je obličej v půlce, kterou čtyřka brala jako hru, strany se prohodí ve všech záběrech kopie.
19. **Mrtvé pauzy** (`cutter._tighten`, knoflík `still`): ticho, ve kterém nikdo nemluví a hra je o víc než 12 dB pod hlasem, se zkrátí na nádech (0,4 s),
    když je delší než `still`. Pauza se zvukem hry zůstane, cvaknutí v tichu nerozhoduje. Po poslední větě situace a po pointě zůstane chvíle navíc.
    Horor a příběh mají `still` = 0: tam je ticho napětí a nestříhá se.
20. **Okénko kamery uhne** (`director.windows`, `aside`): jen když hráč jmenuje řádek z otevřeného menu a okénko na tom řádku (nebo jeho ikoně) stojí
    (`u["named"]` z `picture.mentioned`). Jde do volného rohu, kde je textu nejmíň (`u["taken"]`), a pak se vrátí. Mění se jen na střihu, dvě místa blíž
    než 30 s jsou jedno. Kvůli každému otevřenému menu uhýbalo 21× za 24 minut a uživatel to nechtěl, teď 3×. Počítá se znovu před každým renderem.
21. **Délka videa** (`pipeline._paper`): kolik po vystříhání ticha zbude, řekne sám střihač, ne odhad (ten byl o 3–8 % delší). Když délka nesedí
    se zadáním, vybere se jednou znovu.
22. **Poznámky k videu** (`learn.remark`): větě se rozumí po částech (víc, méně, vůbec, pochvala, zápor). Co jmenuje čas nebo „žádné“, se v tomhle
    střihu upraví hned a jde to vrátit; do dalších videí až po zkoušce a schválení.
23. **Vypnuté efekty** (`style_of`): bez přiblížení, otřesů, přechodů, zvuků i vtipů. Memy a hudba mají vlastní vypínač.
24. **Okna Windows otevírá okno programu** (`server.dialog`, pywebview), ne tkinter. Python v instalátoru tkinter nemá, takže na cizím počítači nešlo vybrat
    složku pro uložení videa. Instalátor ho teď přibaluje taky (kvůli prohlížeči a čtyřce) a při sestavení ho vyzkouší.
25. **Nejasná místa přepisu** (`speech._again`): kde jedno slovo trvá přes 6 s, je řeč, které model nerozuměl, často čtení anglického textu. Velký model ji
    poslechne znovu v jazyce, který tam najde. Hledat všechnu nepřepsanou řeč se nevyplatí: jsou to hlavně postavy ze hry.
26. **Text zblízka přijde, když ho hráč řekne** (`picture.named`): od prvního slova, které do textu patří, nejvýš 3,5 s. V dlouhé větě se čtou i dřívější
    klíčové snímky, přesný snímek rozhodne, kdy text přišel a jestli tam ještě je. Místo, kde bývá nápis „stiskni E“, neplatí za lištu hry pro víceřádkový text.
27. **Memy po celém videu** (`memes.find`): hledá se, dokud jich není 1,5× víc, než se vejde, a počítají se jen ty, které od sebe stojí aspoň 0,6 rozestupu stylu.
    Když scéna končí hned za větou, obrázek jde přes její poslední slova (`director.EARLY`).
28. **Přesunuté soubory** (`pipeline.find_takes`, `_places`): záznam i asset pack se hledají u programu, na ploše i ve složkách na ní a v dokumentech. Záznam musí
    mít stejné jméno i délku a jeho přepis jde s ním (`ff.moved`).
29. **Dva obrazy vedle sebe** (`picture._border`): záznam 32:9 (3840 × 1080) má předěl uprostřed, jakmile pro dva obrazy cokoli mluví. V krátkém tmavém záznamu
    vypadala hrana skříňky víc jako předěl než předěl sám.
30. **Stav projektu drží jen obyčejná čísla** (`paths.bare`): výsledek analýzy se předá stejný, jaký by byl po znovuotevření. Každou velkou změnu vyzkoušet i od nuly
    v jednom běhu (prázdná paměť, analýza a hned střih), z paměti se tyhle chyby neukážou.

## Časová osa
```
clip  {id, kind: talk|hook|action|slowmo|freeze|lapse|card, take, src_in, src_out, speed, start, frames, scene,
       first, jump, motion{base,at?,push,punch[],focus[],shake[],trans}, fx[], shot, cam_box, game_box, pip}
item  {id, type: meme|vmeme|photo|look|text|sfx|music|drop, t0, t1, why, owner?, user?, path?, title?, off?, gain?, style?…}
```
Čas prvků je v sekundách videa, čas uvnitř záběru v sekundách od jeho začátku. `motion.at` = místo, na které je záběr přiblížený (podíly obrazu).

## Kdy pětka nahradí čtyřku
Zadání uživatele (22. 12. 2026): „Chci aby 5.0 byla lepší ve všech ohledech.“ Měří se proti 4.2 na stejném záznamu a stejném počítači.
Co není změřené, není splněné. Dokud něco vychází hůř nebo stejně, zůstává čtyřka hlavní.

| ohled | jak se to pozná | stav 22. 12. 2026 |
|---|---|---|
| výběr scén | shoda s lidským střihem stejným metrem pro obě verze, i na záznamech, na kterých se neladilo | tři měřicí dvojice, neladilo se na nich: pětka 0,516, čtyřka 0,340 (střihy 4.x z 19.–21. 12., přesná verze neověřená). Se smíchem a křikem 0,557, to je zatím neschválený kandidát. Náhoda je 0,24 |
| výběr mimo SMii7Y | totéž na dvojici záznam + sestřih SmusaGames nebo WedryLP | chybí. Na jiném tvůrci (Vinesauce, 12 dvojic) dá živost nechanou část nad vyhozenou v 67 % případů, u SMii7Y v 75 % |
| memy, vtipy, zvuky, hudba | uživatel vybere lepší video naslepo, bez označení verze | uživatel viděl obě celá videa 7DTD: „ta stará 4.2 je úplně mimo náladu toho videa, takže v tomhle posun máme“. Nebylo to naslepo, verze byly označené. Efektů chtěl v pětce o trochu víc |
| rychlost | čas analýzy a finálního renderu na záznamu, který není v žádné cache | 10 minut ze 7DTD (1:00:00–1:10:00), prázdná cache, stejné kódování: pětka 30 min včetně náhledu a finále (23. 12.), čtyřka asi 63 min (analýza 50 min proti 21). Pětka je dvakrát rychlejší. Celý záznam nesrovnán |
| spolehlivost | stejné záznamy bez chyby, zastavení a navázání, chybějící soubory | testy projdou (83), nainstalovaná kopie udělala dvakrát celé video od nuly bez chyby, přesunuté záznamy a zvuky si najde; čtyřka se na stejných chybách nezkoušela |
| funkce | nic ze čtyřky nechybí | chybí stránka Zlatá sada: měřidlo pro mozek čtyřky (167 momentů, uživatel ohodnotil 8), na video nemá vliv; přenést jen na přání |
