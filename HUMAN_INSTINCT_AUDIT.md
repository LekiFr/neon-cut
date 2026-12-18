# NEON CUT – Project Human Instinct: audit a plán (fáze 1)

18. 12. 2026. Vychází ze skutečného kódu a z měření na tvém PC (i3-N305, 8 GB, bez grafiky). Kód se v této fázi neměnil.

---

## 0. Shrnutí v pěti větách

1. Neon Cut už dnes má **kostru kreativního mozku**: příběhy jako celky (setup → pointa → reakce), děj celého záznamu, kritika, komika, kontrolu „Proč?“ u každého zásahu, protokol rozhodnutí a kontrolu hotového videa.
2. Rozpoznávání emocí ale stojí skoro jen na **jazyce** (AI otázky Ano/Ne nad přepisem) a na **hlasitosti**. Obraz obličeje, tón hlasu, smích, sarkasmus ani vícenásobné emoce s mírou jistoty program nemá.
3. Největší omezení není model, ale **data**. Pro učení dnes existuje 1 písemná poznámka, 6 zakázaných zvuků a 3 zakázané memy. Bez zlaté sady ručně ohodnocených momentů se nedá změřit, jestli je nová verze lepší.
4. Hotový pokus to potvrzuje: rozpoznávání emocí z hlasu (emotion2vec) předpovídalo, kde střihači WedryLP a Alkan přidali reakci, **na úrovni náhody** (AUC 0,52, `data/analyza/emo_test.log`). Samotná „detekce emocí“ tedy střih nezlepší, potřebuje kontext a vlastní měření.
5. Klíčový nový fakt: tvůj model **Gemma 4 E4B umí i zvuk** (projektor má `clip.has_audio_encoder`). Tón, smích a sarkasmus v hlase může AI slyšet sama, bez nové knihovny a bez další RAM. Rychlost a přesnost je potřeba změřit.

---

## 1. Co program v této oblasti už umí (ze skutečného kódu)

| Schopnost ze zadání | Co existuje | Kde | Jak to doopravdy funguje |
|---|---|---|---|
| Jazyková analýza, humor | Hodnocení příběhu: nechat / vtipné / nudné | `neoncut/story.py` `_rate` | 3 otázky Ano/Ne, pravděpodobnost z tokenů (log-odds), plus JSON s pointou a názvem |
| Struktura vtipu | Příběh = věty → beaty → příběh se setupem, pointou (`punch`) a reakcí; příběh se nikdy nestříhá napůl | `story.py` `build`, `_trim` | Hranice z jazyka (`link_score`) a AI otázka „navazuje B na A?“ |
| Události, reakce | Smrt, výhra, vztek, strach, smích… z jazyka, AI ověří „platí to opravdu?“ a „je to silná reakce / emoce?“ | `story.py` `events_of`, `memes` | Regex události + 3 AI otázky na moment |
| Zvuk | Výstřely, výbuchy, akční úseky, **vzrušení hlasu** (hlasitost proti normálu mluvčího, 10 Hz), beaty hudby | `neoncut/sound.py` | Signálové zpracování, bez AI |
| Obraz | Smrt / výhra / kill / menu (1 snímek za 10 s), HUD, jmenovky (OCR), kamera vs hra (YuNet obličeje) | `neoncut/screen.py`, `layout.py` | Vision model Gemma, otázka s jedním písmenem |
| Kontext a děj | Deník celého záznamu po 3 min → děj, hráči, zlomy, vrchol, konec → kostra videa | `neoncut/dej.py` | JSON od většího modelu (E4B) |
| Kontext mezi scénami | „Pochopí divák B bez A?“, slib → splnění (payoff), soukromá řeč, plán videa | `neoncut/critic.py` | Otázky Ano/Ne, prahy kalibrované na Fortnite 16. 12. |
| Komika | 21 typů gagů (smrt, fail, trapnost, lekačka…), jeden návrh na lepší polovinu scén, „nic“ je platná odpověď | `neoncut/komik.py`, `creative/gags.py` | JSON s výběrem z výčtu |
| Kreativní rozhodování | Producent rozhoduje o kameře, zoomech, efektech, titulcích, memech, SFX, hudbě a hlasitostech | `creative/producer.py` (813 ř.) | Pravidla + síla momentu + styl kanálu + pravidla uživatele (`PRAVIDLA_STRIHU.txt`) |
| Účel zásahu („Proč?“) | Každý zoom, otřes, meme, zvuk a skladba musí ukázat na něco skutečného, jinak jde pryč | `creative/why.py` | Kontrola vazby na slovo / ránu / pointu |
| Rozhodnutí a jejich log | Návrh → zpráva → revize, „žádný efekt“ je vždy možný, vše v `state["dialog"]` | `creative/protocol.py` | Strukturovaný protokol |
| Struktura videa | Silný začátek, žádné mrtvé 2 minuty, silný konec, teaser | `creative/stories.py` | Pravidla nad skóre |
| Rytmus | Střih v nejtišším místě, délka memu podle pauzy po pointě, hudba zmizí před pointou | `timeline.py` `quiet_point`, `creative/memes.py`, `mix.py` `drop` | Měření ticha a obálky |
| Sebekontrola | Černá místa, je meme opravdu vidět, jde přečíst jmenovka; zadání scény vs výsledek | `kontrola.py`, `story.py` `answer` | Technická kontrola, ne obsahová |
| Učení | Smazané 2× = nepoužívat, délka a posun memů, písemná zpětná vazba → hrubé ladění, ✓/✗ u rozhodnutí | `learn.py`, `approve.py` | Klíčová slova a průměry; jeden soubor bez verzí |
| Styl tvůrce | WedryLP, SmusaGames, SMii7Y – měřené z videí | `creative/channels.py`, `styly_kanalu.json` | Knoflíky stylu |
| Měření | 27 regresních testů, evaluace kritika, nudy a vtipu, test emocí z hlasu, „slyšení“ videa (PANNs, 527 zvuků) | `analyza/` | Skripty mimo pipeline |

**Poctivě:** dnešní „porozumění“ je pravděpodobnostní úsudek malého jazykového modelu nad přepisem a jednoduché signály zvuku. Je měřitelný a vysvětlitelný, ale model emoce **nevnímá**, odhaduje je z textu.

---

## 2. Co zásadně chybí

1. **Emoce jako rozložení s jistotou.** Dnes je to pár samostatných otázek (vtipné, nudné, silná emoce). Chybí 24 kategorií ze zadání, víc emocí najednou a příznak „nevím“.
2. **Jak to říká vs co říká.** Sarkasmus a ironie potřebují tón hlasu. Ten program neslyší, má jen hlasitost.
3. **Smích, vzdech, výkřik, ticho jako událost.** PANNs (`analyza/hear.py`) je nainstalované a umí „Laughter, Sigh, Gasp, Scream“, ale do pipeline zapojené není.
4. **Obličej.** Detekce obličeje (YuNet) je, rozpoznání výrazu ne. Pro faceless styl (SMii7Y) to nehraje roli.
5. **Kontext v čase u emocí.** Kritik zná sousední scénu, ale hodnocení emocí („povedlo se nám to“ po smrti = sarkasmus) se dělá bez toho, co se stalo před chvílí. Opakující se vtipy a interní narážky na delší vzdálenost program nehledá.
6. **Záměr před nástrojem.** Producent volí nástroj podle síly momentu a pravidel. Chybí explicitní krok „co má divák cítit“ → „jaké nástroje to dokážou“ → „je potřeba vůbec něco dělat“.
7. **Divák jako vrstva.** Nuda se řeší pravidlem mrtvých 2 minut, nepochopení otázkou „needs“. Chybí souvislá křivka „co divák ví / očekává / kdy se nudí“.
8. **Načasování pointy.** Délka memu se řídí pauzou, ale chybí pravidlo pro doznění reakce a měření, o kolik střih „ukousl“ pointu.
9. **Obsahová sebekritika.** Kontrola po renderu je technická. Nikdo se neptá, jestli zkrácená scéna dává smysl a jestli efekt pomáhá. Program také neporovnává dvě varianty.
10. **Data a verzované učení.** Žádná zlatá sada, skoro žádná zpětná vazba, učení v jednom souboru bez verzí a bez pojistky, že nová zkušenost nerozbije starou.

---

## 3. Nové moduly (napojené na to, co už je)

Nic funkčního se nepřepisuje. Nové moduly zapisují do existujících struktur (`story`, `unit`, `state`) a producent je čte. Když modul chybí nebo selže, pipeline jede jako dnes.

| # | Modul (soubor) | Vrstva ze zadání | Vstup | Výstup (kam se uloží) |
|---|---|---|---|---|
| A | `neoncut/hlas.py` – zvukové události | Emotion Perception (zvuk) | Hlasová stopa | `unit["hlas"]`: smích, vzdech, výkřik, lapání po dechu, ticho; pravděpodobnost a čas |
| B | `neoncut/cteni.py` – čtení momentu | Perception + Human Context | Text scény **a 1–2 scény před ní**, hlasitost, události z A, děj z `dej.py`, volitelně zvukový klip pro Gemmu | `story["cteni"]`: emoce jako {kategorie: pravděpodobnost}, sarkasmus/ironie, „co se stalo předtím“, `jistota`, `nejiste: true/false` |
| C | rozšíření `komik.py` – anatomie vtipu | Humor Intelligence | Věty scény + čtení B | `unit["vtip"]`: setup / build / pauza / pointa / reakce / payoff, druh humoru, „lze zkrátit“ |
| D | `creative/zamer.py` – záměr | Creative Editing Instinct | Čtení B, anatomie C, rytmus E, divák F, styl kanálu | `story["zamer"]`: co má divák cítit, alternativy nástrojů (**včetně „nic“**) s odhadem dopadu a zvolená varianta s důvodem |
| E | `neoncut/rytmus.py` | Rhythm & Timing | Slova s časy, pauzy, vzrušení, beaty hudby | Rychlost řeči, gradace, doznění, „chráněné ticho“ (nesmí se vystřihnout), skóre načasování střihu |
| F | `creative/divak.py` | Viewer Psychology + Storytelling | Děj, kritik (needs/dull/fun), čtení, hotový timeline | `state["divak"]`: křivka po 10 s (zájem, nejasnost, napětí), **vždy označená jako odhad** |
| G | rozšíření `why.py` + `kontrola.py` | Self-Criticism | Hotový střih | Smysl po zkrácení, efekt pomáhá / nepomáhá, A/B dvou variant u nejsilnějších scén |
| H | `neoncut/uceni/` – verzované učení | Long-Term Learning | ✓/✗ rozhodnutí, ★/✓/✗ videa, poznámky, A/B volby | 4 oddělené vrstvy (obecné / tvůrce / publikum / jednotlivá rozhodnutí), verze `vN.json`, aktivace jen po regresních testech |

---

## 4. Jak budou spolupracovat (jeden rozhodovací proces)

```
záznam
 ├─ přepis (asr) ─┐
 ├─ zvuk (sound) ─┼─► A hlas.py (smích, vzdech, výkřik)
 └─ obraz (screen, layout)
                  ▼
        story.py: scény (setup…pointa…reakce)        dej.py: děj celého záznamu
                  └──────────────┬──────────────────────────┘
                                 ▼
                 B cteni.py  ◄── kontext: 1–2 scény před + děj
                 (emoce s jistotou, sarkasmus, význam)
                                 ▼
                 C komik: anatomie vtipu      E rytmus: pauzy, doznění, chráněné ticho
                                 └──────────┬──────────┘
                                            ▼
                         F divák (odhad: ví / čeká / nudí se)
                                            ▼
                 D záměr: co má divák cítit → alternativy (i „nic“) → volba + důvod
                                            ▼
                 producer.py provede (kamera, meme, SFX, hudba…) přes protocol.py
                                            ▼
                 G sebekritika: dává to smysl? pomáhá efekt? varianta A vs B
                                            ▼
                 Ty: ✓/✗ u rozhodnutí, ★/✓/✗ u videa, výběr A/B
                                            ▼
                 H učení (verze, pojistka testy) ──► zpět do D, B a stylu
```

Tvůj příklad: věta „No, tak to se nám povedlo“
1. A slyší krátký smích.
2. B vidí, že scéna před ní je smrt (`events_of` a `screen.py`), a čte ji jako sarkasmus nad neúspěchem s jistotou třeba 0,7. Alternativu „upřímná radost“ uvede s 0,1.
3. C najde pointu na té větě a reakci 1,5 s po ní.
4. F odhadne, že divák smrt viděl, takže vtip pochopí.
5. D porovná: nic / zoom / meme / zvuk. Smích je přirozený, a pokud jsou efekty v posledních 30 s husté, volí „nechat bez úpravy, nestříhat 1,5 s reakce“.
6. G po střihu ověří, že reakce zůstala celá.
7. Rozhodnutí i důvod jsou vidět v aplikaci a tvoje ✗ ho naučí.

Vše se loguje do stávajícího `state["dialog"]` a scénáře (`state["scenar"]`), takže v aplikaci je u každé scény vidět, *proč*.

---

## 5. Technologie a modely

| Potřeba | Řešení | Nové? | RAM | Poznámka |
|---|---|---|---|---|
| Jazyk, kontext, humor, sarkasmus z textu | Gemma 4 E4B (už máš) přes llama.cpp | ne | 4,7 GB (už běží) | Ptát se Ano/Ne přes pravděpodobnosti, ne generovat dlouhé texty (psaní je 6 tokenů/s) |
| Tón hlasu, smích, sarkasmus v hlase | **Gemma 4 E4B – zvukový vstup** (enkodér je v `mmproj`) | ne, jen ověřit | 0 navíc | Nutno změřit: podporuje to tvá verze llama-serveru? kolik stojí 10 s klipu? |
| Zvukové události (smích, vzdech, výkřik) | PANNs CNN14 (nainstalované, `analyza/hear.py`) | zapojit | ~0,5 GB, jen během své fáze | ~1–2 min na 10 min zvuku → 2,5 h ≈ 15–30 min; jen hlasová stopa |
| Výraz obličeje (jen s kamerou) | Malý ONNX model výrazu (např. ENet-B0, ~16 MB) + YuNet, který už je | nový soubor modelu | <0,2 GB | Jen 7 základních výrazů, „přirozenost úsměvu“ spolehlivě ne. **Zapojit, až když test ukáže přínos** |
| Emoce z hlasu (emotion2vec) | — | — | — | **Nedoporučuju:** změřeno AUC 0,52 (náhoda) |
| Volitelně: silnější mozek pro top momenty | Claude API (v nastavení už je `claude_api_key`, teď prázdné) | volitelně | 0 | Řádově lepší na sarkasmus a humor v CZ/SK. Posílal by jen text top ~40 scén (centy až desítky korun za video). Rozhodnutí je na tobě (offline vs kvalita) |
| Větší lokální model | — | — | — | 12B+ se do 8 GB nevejde (už ověřeno) |

**Co technicky realizovat nejde, a čím to nahradit:**
- *Program „cítí“ emoce* → nelze. Jde o pravděpodobnostní odhad. Program musí vždy ukazovat jistotu a umět říct „nevím“.
- *Jemná mimika (oči, obočí, pravost úsměvu) na tomhle PC* → bez grafiky a s ~5 snímky obličeje za minutu je to nespolehlivé. Náhrada: hrubý výraz + hlas + text a kombinace s měřenou přesností.
- *Více lidí mluvících najednou* → přepis má jednu stopu a nerozliší mluvčí (diarizace na CPU je drahá a u Discordu nepřesná). Náhrada: OBS stopy zvlášť (už se používají, pokud existují) a jména hráčů z děje.
- *Publikum* → bez dat z YouTube Studia (retence) není co učit. Náhrada: export retence z YouTube Studia, kde ho máš, jako volitelný vstup. Vysoká sledovanost se **nebere** jako důkaz kvality střihu.

---

## 6. Výpočetní náklady (odhad pro 2,5 h záznam, ~400 scén)

Naměřené rychlosti na tvém PC (18. 12.):

| Operace | Čas |
|---|---|
| První otázka Ano/Ne ke scéně (přečíst text) | ~3 s |
| Další otázka ke **stejnému** textu (od dnešní opravy `--swa-full`) | **~0,3 s** |
| Generovaný text / JSON | ~6 tokenů/s (50 tokenů ≈ 8 s) |
| Otázka nad obrázkem | ~3 s |

| Modul | Odhad navíc | Jak udržet nízko |
|---|---|---|
| A hlas.py (PANNs) | +15–30 min | Jen hlasová stopa, cache, přerušitelné |
| B čtení momentu | +10–20 min | Kontext první (přečte se jednou), pak ~20 emocí jako Ano/Ne po 0,3 s; jen scény se skóre nad prahem |
| B se zvukem (Gemma audio) | ? (změřit), odhad +10–25 min | Jen lepší polovina scén, klip ±5 s kolem pointy |
| C anatomie vtipu | ~0 navíc | Sloučit do stávajícího JSON dotazu komika |
| D záměr | +5–10 min | Jen scény ve finálním výběru (~60–80) |
| E rytmus, F divák | <1 min | Výpočet nad daty, bez AI |
| G sebekritika | +5–15 min | Text po zkrácení (bez renderu); A/B jen u top 5 scén |
| **Celkem** | **+45–100 min** k dnešním ~4,5 h (po dnešním zrychlení) | Každý modul jde vypnout a má cache; při navazování po přerušení se nic nepočítá znovu |

Dnešní zrychlení (−34 % u kritika) je pro tenhle plán klíčové. Bez něj by každá otázka navíc stála 3 s místo 0,3 s a plán by byl 10× dražší.

---

## 7. Jak budeme měřit skutečné zlepšení

**Zlatá sada (bez ní nic dalšího nemá smysl):**
- ~150 momentů ze 3 záznamů: Fortnite `20261216-015852` (CZ, komedie), SMii7Y `20261216-143453` (EN, faceless) a klientův slovenský záznam (kamera, Wedry).
- Hodnotíš ty v jednoduché stránce v aplikaci: klip ±10 s, zaškrtneš emoce (víc najednou), jestli je to vtipné, jestli sarkasmus, nechat/vyhodit, efekt ano/ne/který. Zabere to ~1,5–2 h tvého času.
- Uloží se jako `analyza/zlata_sada.json`. Pro každý moment pak jde porovnat: původní materiál → interpretace programu → kreativní návrh → výsledný střih → tvoje hodnocení → chyby.
- Testovací scénáře ze zadání (sarkasmus, ironie, trapnost, dlouhé pauzy, obraz vs hlas v rozporu…) se do sady vyberou záměrně, ne náhodně.

**Ukazatele (každý zvlášť, žádné jedno souhrnné skóre):**

| Ukazatel | Jak se měří | Dnešní stav |
|---|---|---|
| Přesnost emocí | Shoda s tvými štítky (F1 na kategorii), kalibrace jistoty | neměřeno |
| Sarkasmus / ironie | Přesnost a úplnost na sarkastických momentech | neměřeno |
| Rozpoznání humoru | AUC „vtipné“ proti tvým štítkům | kritik `fun` měřen na jednom záznamu |
| Kontext | „Pochopí divák scénu?“ proti tvým štítkům | `needs` – jeden záznam |
| Instinkt střihače | Kde skuteční střihači (WedryLP, Alkan) dali reakci: 450 reakcí v `data/analyza` | hlas: AUC 0,52 (náhoda) – výchozí laťka |
| Načasování | Pointa nikdy neuříznutá, doznění reakce ≥ X s (regresní test) | 0 testů |
| Zachování významu | Zkrácené scény dávají smysl (tvůj štítek + AI kontrola) | neměřeno |
| Přirozenost / kreativní rozhodnutí | Podíl ✓ u rozhodnutí v aplikaci; slepé A/B starý vs nový střih stejného záznamu | ★/✓/✗ jen u celého videa |

**Pravidlo:** modul se zapne do pipeline jen tehdy, když na zlaté sadě porazí dnešní chování. Každá chyba, kterou najdeš, se stane regresním testem (jako dnes).

---

## 8. Optimální pořadí implementace

| Fáze | Co | Proč v tomhle pořadí | Brána (kdy je hotovo) |
|---|---|---|---|
| 1 | **Zlatá sada + stránka na hodnocení** | Bez ní nejde nic změřit | ~150 ohodnocených momentů |
| 2 | **Ověřit Gemma audio** (podpora, rychlost, přesnost na 30 momentech) | Rozhodne, jestli tón hlasu půjde zadarmo | Číslo: s/klip a přesnost vs text samotný |
| 3 | A `hlas.py` (smích, vzdech, výkřik) | Nejspolehlivější signál humoru, model už je | Smích zlepší „vtipné“ na zlaté sadě |
| 4 | B `cteni.py` (emoce s jistotou + kontext + sarkasmus) | Jádro celého systému | Lepší než dnešní `_rate` na zlaté sadě; kalibrovaná jistota |
| 5 | C anatomie vtipu + E rytmus | Přímo opraví pointy a doznění | Regresní testy „neuříznutá pointa“, „chráněné ticho“ |
| 6 | D záměr (s volbou „nic“) | Propojí vnímání s rozhodnutím | Méně ✗ u rozhodnutí; méně efektů, ne víc |
| 7 | F divácká křivka | Potřebuje B a D | Shoda s místy, kde střihači reagovali (laťka 0,52) |
| 8 | G sebekritika + A/B | Potřebuje hotové D | Najde chyby, které jsi označil v zlaté sadě |
| 9 | H verzované učení (4 vrstvy, rollback, pojistka testy) | Má smysl až s daty z fází 1–8 | Nová verze se aktivuje jen po 100 % regresních testů |
| 10 | Validace: slepé A/B starého a nového střihu na klientově záznamu | Konečný důkaz | Ty vybereš nový častěji než starý |

Každá fáze dostane vlastní sekci v tomto dokumentu (co se udělalo, co se naměřilo, co nefungovalo).

---

## Otevřená rozhodnutí pro tebe

1. **Zlatá sada:** máš ~2 hodiny na ohodnocení ~150 momentů? Bez toho plán stojí na odhadech.
2. **Claude API pro top momenty:** zůstat čistě offline, nebo povolit volitelný silnější mozek pro sarkasmus a humor (stojí peníze, text jde mimo PC)?
3. **Obličej:** přidat rozpoznání výrazu jen pro záznamy s kamerou (klient), nebo zatím vynechat?
