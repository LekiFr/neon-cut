# NEON CUT 5 – stavba

Přepis od základu (zadání 21. 12. 2026). Ve srovnání s lidským střihem skončila pětka líp než čtyřka (tabulka na konci), vydaná je od 23. 12. 2026.

## Pravidla
- Verze 4 (`neoncut/`, `creative/`) je od 23. 12. 2026 jen v historii (značky v4.0 až v4.2). Zbyla po ní společná data: `data/models`, `data/bin`, `data/cache` (přepisy, obálky).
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
| výstup | `out/mix render check publish thumbs shorts premiere` | zvuk, obraz, kontrola, YouTube, náhledovky |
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
19. **Mrtvé pauzy** (`cutter._tighten`, knoflík `still`): pauza, ve které nikdo nemluví a hra nedělá víc než své obvyklé zvuky, se zkrátí na nádech (0,4 s),
    když je delší než `still`. Obvyklé = do 80. percentilu její hlasitosti (Fortnite není nikdy tichý), nebo o víc než 12 dB pod hlasem. Hlasitější chvíle
    zůstane, cvaknutí nerozhoduje. Po poslední větě situace a po pointě zůstane chvíle navíc. V záběrech hry beze slov se krátí jen skutečné ticho.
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
31. **Střihá se podle hlasu, ne podle přepisu** (`speech.voice`, Silero po 8 s). Přepis některá slova nezná, jiná posune o půl vteřiny nebo natáhne přes ticho.
    Poslední slovo má `cutter._between_words`: střih uvnitř řeči se posune na její kraj, mezi dvěma větami jedním dechem doprostřed.
    Po minutách poslechu v kuse si detektor na hru zvykl a přeslechl každé šesté slovo, po osmi vteřinách jen 2 ze 100.
32. **Co hra sama napíše, to se stalo** (`picture.moments`): KNOCKED!, DOUBLE ELIM!, YOU PLACED, VICTORY, v přeložených hrách ZEMŘEL JSI, ZOMREL SI, VÍTĚZSTVÍ. Čte se jen tam, kde hlášky stojí. Zabití, u kterého
    nikdo nemluví, je vlastní scéna (`event`), má živost aspoň 0,85 a řeč o něm ho vezme s sebou (`needs`). U her bez hlášek stačí třetina pohledů.
33. **Na co hráč reaguje, musí být vidět** (`cutter._cause`): před zvoláním po tichu, těsně před kterým něco bouchlo, nechávají lidé hru v 79 případech ze 100.
34. **Která je to hra** (`genre.find`): název souboru a složky, nápisy na obrazovce, řeč, děj. Pohled AI rozhoduje jen o druhu hry, nikdy o názvu:
    7 Days to Die nazvala Valheim, Rust i Tarkov, ale vždycky survival. Druhem hry se řídí tempo, ticho, hudba (`director.feeling`) a počet efektů.
35. **Všechno, co leží přes hru, má dvojitý stín** (`render.shade`), čísla jako v Premiere: první černý, 65 %, 135°, vzdálenost 20, měkkost 40; druhý 60 %, vzdálenost 0,
    měkkost 60, tedy jemně kolem dokola. Dřív to byl dvakrát preset 80 %/30/40 jedním směrem: vpravo a dole černý pruh, vlevo nic, a kamera v pravém dolním rohu neměla
    stín žádný. Okno kamery u kraje obrazu má stín až do kraje (`edges`), dřív začínal o 40 bodů níž. Obrázek má stín zapečený v okraji, takže se s ním hýbe; texty ho mají
    jako dvě vrstvy pod sebou, s písmeny vidět z 1/255: úplně neviditelná vrhala stín jen obrysem a dal se číst jako druhý nápis.
    Všechno, co si render kreslí sám, je `s_*` pojmenované obsahem, aby se nezměněný kus nerenderoval znovu, a vzniká až těsně před kusem, který to potřebuje.
36. **Okénko kamery je bez 5 % z každé strany** (`settings.CAM_SIDES`, `director.window`): výška zůstane, u kraje obrazu zůstane u kraje. Editor ukazuje totéž.

37. **Pohyby jsou z uživatelových presetů pro Premiere** (`cut/presets.py`): `.prfpset` je XML s klíči a rychlostmi, čtou se z asset packu stejně jako hudba a memy.
    Do programu, do gitu ani do instalátoru z nich nesmí nic. Vybírá se podle jména: `COMES`/`GOES` (jak obrázek přijde a odejde), `SWAPS` (přechod mezi scénami,
    půlka na každé straně střihu), `HITS` (otřes), `ZOOMS` (přiblížení na slovo, jen kde styl nemá zoom skokem). Pohyby se střídají a uloží se do střihu
    (`tl["moves"]`), takže další render vypadá stejně. Bez balíčku má program dva svoje pohyby pro obrázky a staré zoomy, otřesy a bliknutí.
38. **Rychlý pohyb je rozmazaný** (`render._ways`): věc leží v jednom snímku vícekrát přes sebe, po 6 bodech dráhy, jako u kamery s otevřenou závěrkou.
    Obrázek je film s průhledností (`film`), pohyb celého obrazu neprůhledný film přes pár snímků (`swing`), za okrajem pokračuje zrcadlově.
39. **Barvy nad hrou se převádějí do BT.709.** ffmpeg bez toho počítá obrázky i text jako ve staré televizi: červená vyšla oranžová, zelená tmavší (i v 5.0).
    Obrázky mají `out_color_matrix=bt709`, barvy textu přepočítá předem `render._paint`, protože filtr `ass` to neumí.

40. **Jeden hráč a parta se vybírají jinak** (`rank.live(alone=True)`, volba `players`): lidé nechávají u jednoho hráče kratší kousky (8 s proti 13 s) a okna 4 s
    místo 10. Váhy zvlášť z 9 streamů Vinesauce (`analyza/rank_uceni.py sam uloz`), půl na půl s vahami party, aby zůstala souvislost děje. Celý střih se s člověkem
    shodne na 0,312 místo 0,291, vždy na streamu, který neviděl. Na 7DTD se to měřit nedá a výběr se změní asi u pětiny scén, proto se to **samo nikdy nezapne**.
    Přepnutí (`pipeline._enliven`) nic neprochází znovu.
41. **Díra v záznamu.** Hráč přepnul v nahrávacím programu scénu a na čtyři vteřiny zmizela kamera i hra (černá s logem). Poslední kontrola to brala jako tmu
    ve hře a dvě vteřiny z toho byly v hotovém videu. Pozná se to podle toho, že jsou v jedné barvě obě půlky: hra zčernat může, kamera vedle ní ne
    (`picture.gone`, `holes`). Věta, která do díry zasahuje, se nevybere, delší záběr se kolem ní rozstřihne. Díru kratší než čtyři vteřiny může hledání
    minout, tu nahlásí poslední kontrola.
42. **Shorts se stříhají podle hlasu jako video** (`shorts.pieces` používá `cutter.Words.outside`). Podle přepisu padlo doprostřed řeči 17 z 84 konců (7DTD)
    a 36 ze 154 (Fortnite), teď 5 z 80 a 2 ze 144; zbylé jsou mezi dvěma slovy řečenými na jeden dech.
43. **Stín pod obrázkem z internetu má tvar obrázku** (`catalog.sticker`). Skin z Fortnite nemá pozadí, stín pod ním byl obdélník a dvojitý Drop Shadow z něj
    udělal černou desku. Skiny proto mají v cache nové jméno (`skin2_`).
44. **Náhledovka bez kamery** (`thumbs.make_one`): hra je přiblížená 1,6× místo 1,2×, takže zmizí mapa, zprávy i zbraně, a vyhraje záběr, na kterém není nic
    napsané. Obraz, který se za vteřinu nehne, je načítací obrazovka a nepoužije se. Slova jsou v jednom řádku přes celou šířku, dokud vyjdou aspoň 120 bodů
    vysoká. Text dole nesahá do pravého rohu, YouTube tam píše délku videa. Vzorem byla náhledovka, kterou uživatel pochválil; ty s kamerou se nemění.
45. **Popis na YouTube má nejvýš 500 znaků** (`publish.description`): název, kapitoly a od koho je hudba a obrázky. Když se nevejde, ubírají se kapitoly, které
    jsou nejblíž té předchozí. Celé názvy skladeb, licence a odkazy na obrázky jsou v souboru „… – zdroje.txt“ vedle videa.
46. **Zoom má vždycky důvod** (`director._reasons`): zabití, smrt nebo výhra napsaná hrou, smích a křik (`rank.hear`), věta mnohem hlasitější, než hráč obvykle
    mluví, rána. Dřív šel na přízvučné slovo silné věty: 51 zoomů ve 24 minutách Fortnite („pointa na „tři““), teď 27. V 7 Days to Die 21 → 15. Křik, který není
    hlas hráče, platí jen v boji beze slov. Vtip nad pouhou divností nebo hloupostí zoom nemá. Přiblížení na text nebo mapu, o které je řeč, je něco jiného a zůstává.
    V příběhové hře rána beze slov důvod není: v The Last of Us 2 to byly dveře, kroky ve sněhu a řeč postav (6 z 23 zoomů).
47. **Rozmazaný přechod jen tam, kde video odchází jinam** (`director._far`): do další hry (hra napsala, že tahle skončila), do jiného záznamu nebo o víc než
    dvě minuty. Dřív byl na každém skoku, 40× ve 24 minutách, i přes 0, 12 a 16 vteřin jedné situace; teď 8×. Jinak je obyčejný střih.
48. **Cutscény v příběhových hrách zůstávají celé** (`picture.films`, scéna i záběr druhu `film`). Scény vznikaly jen z toho, co řekne hráč, a při cutscéně mlčí a dívá
    se. Poznají se podle tváří: při hraní je postava vidět zezadu, v cutscéně jsou velké obličeje (první hodina The Last of Us 2: 69 % klíčových snímků proti 10 %).
    Druhá stopa jsou černé pruhy nad a pod obrazem, v jedné hře vždycky stejně vysoké: v Red Dead Redemption 2 je bez nich našlo 11 minut cutscén ze tří hodin, s nimi 43.
    Začínají a končí tam, kde obraz zčerná. Vlastní kamera hráče v rohu se nepočítá. Nic se z nich nevystřihne, nic přes ně nepřijde a hudba v nich mlčí. Z délky, kterou
    uživatel nastaví, zaberou nejvýš půlku. Hledají se jen u příběhové hry; když ji uživatel zvolí až po analýze, program řekne, ať ji pustí znovu.
    Hraní mezi nimi se krátí: kolem zlomu děje zůstane pohromadě 45 vteřin (`hold`), ne 90. V první hodině The Last of Us 2 pak z hraní zbude 57 % místo 72 % a z cutscén
    pořád 92 %. Při 30 vteřinách by z nich zůstalo už jen 87 %, protože ty nerozpoznané drží pohromadě právě `hold`.
49. **Vlastní text a co je vidět** (`edits.say`, `edits.view`): uživatel napíše text (Impact, bílý, stejný stín jako všechno přes hru; nahoře, uprostřed, dole) a u záběru
    nebo označeného úseku přepne hru s kamerou, jen hru, kameru přes celý obraz nebo detail obličeje. Úsek uprostřed záběru ho rozdělí, délka videa se nezmění. Vzorem je
    jeho vlastní střih, kde má takových vtipných textů pět za 26 minut; do té doby kvůli nim musel do Premiere. Přepnout jde jen kamera, která je v záznamu zvlášť.
50. **Projekt pro Premiere** (`out/premiere.py`, `premiere.jsx`) místo exportu pro DaVinci, na přání uživatele: v Premiere jde upravit všechno, co je ve videu. Stříhá se
    přímo původní záznam, nic se předem nerenderuje. Premiere projekt staví sám: program připraví XML (Final Cut Pro 7), Premiere ho otevře přes `/C es.processFile` a skript přidá
    efekty. Okno kamery = Crop + Transform + 2× Drop Shadow, takže Motion hýbe oknem i stínem; mem = obrázek přes celý obraz + Transform s klíči jeho presetu; přechod = dvě vrstvy
    úprav (spodní zrcadlí okraje, horní hýbe obrazem; v jedné Premiere 14.3 klíče za efektem Mirror nepřehraje); text = grafika z „Basic Title.mogrt“, kterou má každý Premiere,
    s vlastním textem, písmem a délkou. Vrstva úprav (`premiere_layer.prproj`) je černé video s příznakem AdjustmentLayer, průhledné nepůsobí. Změřeno v Premiere 2020 (14.3): poloha
    v XML je podíl velikosti zdroje od středu a kotevní bod se k ní přičítá, klíče jsou v čase záznamu, zrychlený záběr má začátek v už zrychleném čase, zvuk jsou dvě stopy
    (`currentExplodedTrackIndex`). Bez Premiere vznikne jen XML se stíny jako obrázky. Nepřenáší se záblesk u časové karty a efekt „glitch“.
    **Zvuk** se před exportem smíchá stejně jako pro video a co s hlasitostí udělal (`mix.mix` to vrací), je v projektu jako klíče: hudba ustupuje řeči, tiché věty jsou zesílené.
    Zesílení celku na −14 LUFS dělá Hard Limiter na Masteru, takže i záběr přidaný ručně je stejně hlasitý. Skript efekt na stopu jen přidá, nenastaví ho a na Master nedosáhne,
    proto projekt po importu uloží a zavře, `_master` limiter v souboru přesune a nastaví (Input Boost −100 až 50 dB, Maximum Amplitude −100 až 0) a Premiere ho otevře znovu.
    Změřeno na celém 7 Days to Die: 281 z 281 záběrů, 99 % pětin vteřiny do 0,5 dB od videa. Premiere čte zvuk MP4 o jeden rámec AAC (21 ms) dřív než ffmpeg, to se neopravuje.
    Přiblížení na místo (`motion.at`), které se v záběru mění, potřebuje klíče velikosti i polohy (`slides`): bez nich se v Premiere přibližovalo na střed obrazu, ve videu na obličej.
    K poloze s klíči Premiere kotevní bod nepřičítá (k poloze bez klíčů ano), proto tam kotva zůstává uprostřed zdroje. Změřeno na snímcích: 2–4 px z 1920, měřítko do 1 %.
51. **Okénko kamery se zatřese, když hráč zakřičí** (`director.screams`, `render.fright`), na přání uživatele: „až se kamera zatřese v tom místě, kde je, ale jen po dobu, kdy řve nebo
    říká wooow a tyhle věci“. Křik = půl vteřiny jeho hlasu (`words.talk`: slova i to, co slyší detektor hlasu a přepis pro to nemá slovo) aspoň o 11 dB hlasitější než obvyklá řeč (jednotka 1 = 8 dB) a zároveň nejhlasitější setina hráče, nejmíň 0,4 s; k tomu protažená „wooow“, „aaa“, „ooh“
    z přepisu. Hra pod okénkem stojí, stín jde s okénkem. Kamera přes celý obraz se netřese („ne, pokud zabírá celý obraz, tak ne, jen se udělá zoom na obličej“): reakce, ve které
    křičí, je proto detail obličeje. Je to `motion.fright` [{t, d}], v editoru ho „bez otřesu“ smaže i s otřesy, v projektu pro Premiere jsou to klíče polohy okénka.
    Krátké výkřiky za sebou („nie, nie, nie, nie“) nemají půl vteřiny křiku ani jeden, proto se počítají jako řada: aspoň tři a 40 % jejich času aspoň o 8 dB nad řečí.
    Změřeno: 7 Days to Die (142 min) 38 míst, jen podle slov jich bylo 17. V jednom záznamu byl nejsilnější moment čtyři výkřiky za sebou a přepis z nich neměl ani jeden. Okénko s příznakem `pip.own` (umístěné ručně) `director.windows` nechá na místě.
52. **S každým stejným slovem blíž k obličeji** (`director.repeats`, `Director._again`), na přání uživatele: „když je tam několik slov stejných za sebou, tak udělej pomalý zoom po každém slovu
    na jeho obličej“. Totéž slovo, nebo tatáž dvě až čtyři slova („my sme kukt“), aspoň třikrát za sebou s pauzou do 1,5 s = kamera přes celý obraz a na začátku každého opakování o 25 %
    blíž, dohromady nejvýš o 130 %. Každé přiblížení trvá tak dlouho, jak dlouho to jednou říká (0,35–0,9 s), a rozjede se i zastaví plynule (`director.closer`). Dvě řady hned za sebou („pohoda, pohoda, pohoda, čil, čil, čil“) jsou jeden záběr. Má přednost před ostatními reakcemi na stejném místě, nemá zvuk
    a presety ho nemění. Je to `motion.punch` s `step`; když se záběr uprostřed rozdělí, druhá půlka pokračuje odtamtud (`timeline.part`). Obyčejný styl nic takového nemá.
53. **Výkřik beze slov je událost** (`scenes.cries`, stejná cesta jako hlášky hry v `picture.moments`): kde zařve a přepis k tomu nemá slovo, vznikne scéna `event: cry` od 6,5 s před
    prvním výkřikem do 2,5 s po posledním (výkřiky do 9 s od sebe jsou jedna) a co řekne hned potom, ji potřebuje. V jednom záznamu byly nejsilnější moment čtyři výkřiky
    beze slov; výběr ho měl za hluché místo a zahodil. Změřeno bez AI: ten záznam (76 min) 2 události, výběr se změní o 17 s a moment je ve videu; 7 Days to Die (142 min) 4 události,
    výběr se změní o 20 s. Proti střihům lidí na devíti streamech jednoho hráče nic nezměnilo (shoda 0,3113 → 0,3120, rozdíl +0,0008 ± 0,0011, 11 událostí), neškodí ani tam.
54. **Zbývající čas podle počítače** (`jobs.Clock`), na přání uživatele: „aby odpočet ukazoval reálný zbývající čas, ať už běží na jakémkoliv PC… podle výkonu PC se ten odpočet
    od začátku přizpůsobí“. `COST` říká, kolik vteřin která část potřebuje na i3-N305; počítač má ke každé části poměr. Než tu část poprvé dodělá, poměr je z dvouvteřinové
    zkoušky výkonu (`jobs.test`: násobení matic pro neuronové sítě, x264 pro video) a z toho, jak si vedly podobné části; potom medián z posledních pěti běhů. Běžící část svůj
    poměr opravuje při každém hlášení. Každá část proto musí hlásit postup od 0 do 1 rovnoměrně, být v plánu a mít řádek v `COST` (hlídá test).
    Dřív se počítalo s rychlostí i3-N305, na počítači aspoň 5× rychlejším se to nikdy neopravilo a 6 minut záznamu mělo trvat 6 minut místo 17.
55. **Všechny zvukové stopy** (`ff.tracks`): OBS nahrává mikrofon, hru a kamarády každého na vlastní stopu, často ještě jednu se vším. Dřív se brala jen první a druhému editorovi
    zbyl ve videu jen jeho hlas. Míchají se všechny, které nejsou obsažené v jiné: stopa je směs, když se dá složit z ostatních s kladnými podíly (nejmenší čtverce na 2 minutách
    z celého záznamu). Přepisuje se ze stop, kde se mluví (`speech.voice_tracks`), směs jen když někdo na vlastní stopě není. Vyzkoušeno na deseti rozloženích. `ff.audio`, `ff.Track`
    i filtry (`ff.heard`) berou celý zvuk samy, nikdo nemá sahat na `0:a:0`. V Premiere má každá stopa svoji (číslo stopy, ne kanálu, tak to zapisuje Premiere sám).
56. **Webka ve vlastním souboru** (`brain/pairs.py`), na přání uživatele „potřebuju, aby to program poznal sám“. Webka má ve většině okamžiků velký obličej a obraz se skoro nehýbe
    (0,94 a 4 stupně šedi proti 0 a 37–51 u her), pomůže i jméno složky. Ke které hře patří a o kolik začala jinde, řekne zvuk: jak hlas nabíhá, 100× za vteřinu, přes celé záznamy;
    pak se posun dorovná na milisekundy a změří se, o kolik jdou jedny hodiny rychleji. Zkouška se známým posunem 3,217 s, cizím mikrofonem a ozvěnou: 3,218 s. Bez společného zvuku se
    srovná podle času nahrání a řekne to. Je-li hlas jen ve webce, přidá se ke hře jako další stopa. Nic se nepřekóduje: `take["cams"]` a `picture.camera(take, od, do)` řeknou, ze
    kterého souboru a času kameru číst; kdo chce obraz kamery, ptá se tam (render, Shorts, náhledovky, Premiere, obličej). Kde webka záběr nepokrývá, je vidět jen hra.
57. **Kde je kamera** jedním tlačítkem: poznat sám, bez kamery, v rohu, vedle hry, zvlášť (`layout`: auto, full, corner, half, own). Půlka se vybírá, jen když je kamera vedle hry.

## Časová osa
```
clip  {id, kind: talk|hook|action|slowmo|freeze|lapse|card, take, src_in, src_out, speed, start, frames, scene,
       first, jump, motion{base,at?,push,punch[{…,way?,step?}],focus[],shake[{…,move?}],fright?[{t,d}],trans,move?}, fx[], shot, cam_box, game_box, pip}
item  {id, type: meme|vmeme|photo|look|text|sfx|music|drop, t0, t1, why, owner?, user?, path?, title?, off?, gain?, style?, move?, place?, y?…}
moves {jméno: řádky [doprava, dolů, šířka, výška, otočení, krytí, zkosení, osa] po 1/120 s}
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
