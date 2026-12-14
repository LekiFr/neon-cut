# NEON CUT 3.0

## Co je nového

### Memy: kdy a jaký
- Klíčové slovo už nestačí. Program se lokální AI zeptá, jestli je moment silná reakce, vtipná hláška nebo zvrat, a jestli je v něm slyšet emoce.
  Měřeno na 76 místech, která jsem ručně ohodnotil: přesnost stoupla z 26 % na 56 %. Dřív byly memy z velké části náhodné, teď víc než polovina sedí.
- Kandidáty na meme jsou nově i pointy příběhů. Tam by meme dal i střihač.
- Hranici, od kdy se meme dá, určuje styl: Klidný je přísný, Dynamický střední a Hyper volný.
- AI vybírá meme podle významu ze všech šablon i ze 34 video memů v asset packu, včetně celé složky „Meme Videos“. Urážlivé memy jsou vynechané.
- Video memy už nedostávají náhodný meme jen podle typu události.

### Memy: kdy ho uříznout
- Meme přijde vždy až po pointě, nikdy před ní.
- Obrázek vydrží přes pauzu v řeči, 1,6 až 2,2 s.
- Video meme začíná, kde začíná jeho vtip, takže se přeskočí ticho na začátku. Zvuk skončí v první pauze po hlavní hlášce.
- Zvuk video memu nehraje přes řeč hráče. Když hráč nedělá pauzu, místo videa se použije obrázek se stejným významem.

### Zvukové efekty
- Hlasitost se řídí skutečnou hlasitostí zvuku, ne jeho špičkou. Takzvané earrape soubory už nejsou hlasitější než whoosh.
- Každé video má vlastní sadu 6 zvuků pro každý druh efektu. Stejný zvuk nikdy nezazní dvakrát po sobě.
- Přednost mají obyčejné názvy (whoosh, impact). Hlášky jako „batman transition“ se jako běžný efekt nepoužijí.
- Vtipné zvuky bez obrázku hrají jen v Hyperu a jen u momentů, které potvrdila AI.
- Ve stylu Hyper je náběh na pointu nejvýš jednou za 45 s.

### Hudba
- Program rozumí složkám s hudbou v asset packu (Akční, Temná, Sneaky, Veselá…) i známým skladbám bez autorských práv, například od Kevina MacLeoda nebo z Uppbeatu.
- Náladu určuje obsah úseku: přestřelka nebo kill dostane energickou hudbu, strach napínavou, fail a smrt vtipnou, pokec klidnou. Stejná nálada se dlouho neopakuje.
- Když hraje meme se zvukem nebo WASTED, hudba se ztiší o 14 dB.
- Známé herní soundtracky (Mario Kart, Pokémon, Star Fox…) jsou označené jako rizikové kvůli Content ID.

### Kamera (split screen)
- V aplikaci je editor kamery. Kameru přetáhneš myší kamkoli a za modré kolečko ji zvětšíš nebo zmenšíš. Jsou tam i tlačítka pro rohy a posuvník velikosti.
- Rámeček kolem kamery jde zapnout a vypnout. Výchozí je bez rámečku.
- Kamera přes celou obrazovku už nebliká (záběr nejméně 1,2 s) a nevydrží jako mluvící hlava déle než 6 s.

### Střižna: vlastní editor
Otevřeš ji tlačítkem „✎ Upravit ve Střižně“ na obrazovce Kontrola.

- **Časová osa** má stopy Záběry, Memy a fotky, Efekty a text, Zvuky a Hudba. Kolečko myši posouvá v čase, posuvník Přiblížení mění měřítko.
- **Kliknutí** položku vybere a přehrávač na ni skočí. **Delete** ji smaže.
- **Tažení** položku přesune jinam.
- **Úchyty na okrajích** fungují jako v CapCutu. Levý posune začátek: u videa nebo zvuku přeskočí začátek souboru, u záběru ho zkrátí. Pravý posune konec.
- **Ořez memu nebo zvuku:** u vybrané položky je malý přehrávač s tlačítky „Od tady“ a „Do tady“ a políčka Od a Délka. Například 5s meme, kde je pointa od 2 s do 4 s: Od = 2, Délka = 2.
- **Výřez:** klávesa I nebo tlačítko „[“ je začátek, klávesa O nebo „]“ konec, tlačítko ✂ úsek vystřihne. Zbytek videa se přisune.
- **Ctrl+Z** nebo tlačítko „↶ Zpět“ vrátí poslední úpravu, až 30 kroků. Historie zpět platí, dokud běží okno programu.
- **Média:** „+ Importovat…“ přidá tvoje soubory, i víc najednou: obrázky, videa, zvuky a hudbu. V záložce Asset pack přidáš cokoli z asset packu tlačítkem ＋.
  Soubor z Médií přetáhneš na stopu: na stopu Memy jde obrázek i video, na Zvuky zvuk, na Hudbu skladbu (hraje od toho místa do konce bloku). Dvojklik ho vloží na pozici přehrávače.
- **Render:** „Náhled s úpravami“ a „Finál s úpravami“ vyrenderují video s tvými úpravami. Analýza ani automatický střih se znovu nedělají.
- **Návrat:** „Vrátit automatický střih“ zruší všechny ruční úpravy.
- Pozor: „Stříhat znovu“ na obrazovce Kontrola udělá nový automatický střih a ruční úpravy přepíše a vrátit se to nedá. Po úpravách ve Střižně proto renderuj tlačítky ve Střižně.

### Záznam z odkazu
- Do pole „Video, složka s videi, nebo odkaz“ vlož odkaz místo složky. Program záznam stáhne (krok „Stahování“) a rovnou pokračuje analýzou.
- Umí Úschovnu a podobné stránky (sám najde odkaz „Stáhnout“), WeTransfer, Google Drive (i velké soubory), Dropbox, OneDrive, přímý odkaz na soubor a YouTube/Twitch.
- Velké záznamy: před stahováním zkontroluje volné místo. Když se stahování přeruší, příště naváže tam, kde skončilo (pokud to server umí). ZIP s několika videi sám rozbalí.
- Stažené video se uloží do složky projektu (`data/projects2/<projekt>/stazeno`).

### Výstup pro zákazníka
- Finál: H.264, přesně 30 000 kbit/s (výchozí nastavení, kodér x264 „veryfast“). Jde přepnout v nastavení „Bitrate finálu“.

### Opravené chyby
- Fotky lidí se hledají jen podle celého jména. Dřív se postava Jane ze hry ukázala jako Jane Birkinová.
- Glitch efekt se spouštěl při nadávce. Teď jen při skutečné smrti.
- Webkamera měla ve finálu jen 19 % šířky místo 30 %.
- Nová verze aplikace se v prohlížeči načte bez Ctrl+F5.

## Vylepšení přesnosti (měřeno před a po)
| Oblast | Před | Po | Jak |
|---|---|---|---|
| Memy, rozpoznání situace (AUC, 76 ručně ohodnocených míst) | 0,79 | **0,87** | Memy posuzuje větší model Gemma E4B (příběhy dál rychlý E2B). |
| Memy, přesnost ve stylu Dynamický / Klidný / Hyper | 56 % / – / 42 % | **68 % / 83 % / 47 %** | Hranice změřené pro nový model. Hyper záměrně dává víc memů, i za cenu nižší přesnosti. |
| Kamera v rohu záznamu | neuměl | **2/2 rozpoznány, 0/2 falešné** | Detektor obličeje YuNet + hledání okrajů okna. Kamera se nekopíruje dvakrát; přes celou obrazovku jen když je dost velká. |
| Herní slova v přepisu (erdrob, forgeron, daktejp, džang) | špatně | **airdrop, forged iron, duct tape, junk** | Oprava po přepisu. Herní slovník přímo v přepisu jsem změřil a zhoršoval ho (vynechával věty), proto se nepoužívá. |
| Hudba | jen podle složek | **podle skutečného zvuku** | Program si každou skladbu změří (energie, tempo, jas) a vybírá tu, která nejlépe sedí k scéně. |
| Učení ze Střižny | – | **nové** | Dvakrát smazaný meme, zvuk nebo skladba se už nepoužije. Tvůj ořez video memu se použije příště. Délka a načasování memů se přizpůsobí tomu, jak je upravuješ. Paměť je v `data/cache/uceni.json`. |

Daň: analýza memů trvá s větším modelem déle. Změřeno na slovenském záznamu (142 min) **asi o 50 minut**.

### Závěrečný test (slovenské video, tři styly, nová logika)
| Styl | Memy | Zvuky/min | Hudba (nálady) | Chyby |
|---|---|---|---|---|
| Klidný | 5 | 4,7 | vtipná 16, klidná 9, napínavá 7, energická 1 | 0 |
| Dynamický | 10 | 6,0 | vtipná 17, klidná 8, napínavá 7, energická 1 | 0 |
| Hyper | 18 | 13,9 | vtipná 16, klidná 10, napínavá 6, energická 1 | 0 |

Ruční kontrola memů v Dynamickém: 7 z 10 sedí k tomu, co hráč řekl. Render úseku: H.264 1920×1080 30 fps, 30,5 Mbit/s, −14,3 LUFS.

## Protokol testu (slovenské video 7DTD, 142 min záznamu, cíl 35 min)

### 1. kolo: nalezené nepřesnosti (všechny opravené)
| Závažnost | Nález | Oprava |
|---|---|---|
| vážná | Zvuky podle jednoho slova („do riti“ → MLG airhorn, „bežala“ → EARRAPE scream) | vtipné zvuky jen v Hyperu a jen po potvrzení AI, hlasitost podle skutečné hlasitosti |
| vážná | Fotka „Jane Birkinová“ za postavu Jane ze hry | fotky lidí jen podle celého jména |
| střední | Kamera přes celou obrazovku blikala (kratší než 1 s) | nejméně 1,2 s |
| střední | Memy jen podle klíčových slov, pointy příběhů nehrály roli | kandidáty jsou i pointy, událost určí AI |
| malá | Kamera přes celou obrazovku déle než 12 s | nejvýš 6 s v kuse |
| malá | Stejný whoosh dvakrát po sobě (29×) | výběr zvuků v časovém pořadí, 6 zvuků na druh |
| malá | Memy jen 1,3 s | 1,6 až 2,2 s |
| malá | Ke memu zvuk spouště foťáku nebo cvaknutí zbraně | jen čisté „pop“ zvuky |

### Závěrečné kolo
| Styl | Délka | Memy | Zvuky/min | Hudba (nálady) | Chyby |
|---|---|---|---|---|---|
| Klidný | 37,6 min | 0 | 4,7 | vtipná 15, klidná 13, napínavá 4, energická 1 | 0 |
| Dynamický | 37,6 min | 2 | 6,0 | stejné | 0 |
| Hyper | 37,6 min | 6 | 13,5 | stejné | 0 |

Render úseků ve všech stylech: hlasitost −14 LUFS (norma YouTube), špička −1,4 dB. Kamera s rámečkem i bez a na vlastní pozici se vykreslila správně.
Střižna je vyzkoušená v aplikaci: mazání, výřez (video o 6 s kratší), Média, přetahování, posun, úchyty, ořez video memu, Ctrl+Z i render s úpravami.

Délka je ve všech stylech stejná, protože projekt má jako referenci tvůrce a jeho tempo střihu má přednost.
