# Zlatá sada – návod a stav (18. 12. 2026)

Zlatá sada je měřítko kreativního mozku Neon Cutu. Ty ohodnotíš skutečné momenty ze záznamů. Program se s tvým hodnocením porovná a každá nová verze se změří na stejných momentech.

Návrh a důvody jsou v `HUMAN_INSTINCT_AUDIT.md` a v návrhu schváleném 18. 12.

---

## Jak začít

1. Spusť Neon Cut jako obvykle (`NEON CUT.exe`).
2. Vpravo nahoře klikni na **Zlatá sada**, nebo otevři `http://127.0.0.1:7070/web/zlata.html`.
3. Hodnoť. Rozpracovanou práci si stránka pamatuje, takže se k ní můžeš kdykoli vrátit.

### Záložka Hodnocení (~60 s na moment)

| Klávesa | Co dělá |
|---|---|
| mezerník | přehrát / pauza |
| R | přehrát moment od 10 s před ním |
| Z | celý klip (40 s před, 20 s po) |
| **W** | **širší kontext** přímo ze záznamu (od začátku scény, nejméně 90 s před). Stránka si zapamatuje, že byl potřeba. |
| ← → | posun o 5 s |
| Tab / Shift+Tab | další / předchozí krok |
| 1–9, 0 | volby v aktuálním kroku |
| N | jisté ↔ nejisté u aktuálního kroku |
| Enter | uložit (a pak další moment) |
| S | přeskočit |
| M | přidat vlastní moment z místa, které právě hraje |

Pod klipem je přepis. Rozbalovací „Přepis 3 minuty před klipem“ ukazuje, co se dělo předtím.

**Kroky:**
1. **Co se děje.**
2. **Emoce lidí ve videu.** Víc najednou, 2× klik = silná.
3. **Výklad.** 1× = nejpravděpodobnější, 2× = taky možné. Přepínače: „divák potřebuje scénu před“ a „odkaz na dřívější“.
4. **Divák, ne hráč.** Co má divák po střihu cítit.
5. **Potenciál** 0–3 a role.
6. **Zásah.** 1× ★ nejlepší · 2× ✓ stejně dobrá alternativa · 3× ~ slabší · 4× ✗ chyba.
7. **Proč.**
8. **Kdy nic.** Nedělat nic by tu bylo nutné / lepší / jedno / chyba.
9. **Obecné, nebo můj styl.** Udělal by to tak každý dobrý střihač, nebo je to tvůj vkus?
10. **Oprava skupiny**, pokud moment patří jinam.

**Po uložení** se ukáže odpověď programu. Když program zvolil něco, co jsi neoznačil, jedním klikem řekneš „alternativa / slabší / chyba“. Ukládá se to zvlášť jako „doplněno po odhalení“, protože takové hodnocení je ovlivněné tím, co program udělal.

### Záložka Výsledek střihu (D)

Přehraje testovací moment ve vyrenderovaném videu projektu (finál, jinak náhled). Hodnotíš:
- **D1** kvalitu
- **D2** přirozenost (5 stupňů)
- **D3** co divák skutečně cítí
- **D4** technické chyby

Hodnotí se znovu pro každou verzi programu.

### Záložka Učení a verze

Ukazuje stav sady a **aktivní verzi učení**. Nic naučeného se do střihu nedostane samo. Postup je vždy:
1. **Otestovat kandidáta.** Regresní testy proběhnou s novým učením (1–3 min).
2. **Schválit jako novou verzi.** Jde to jen po prošlém testu přesně tohoto kandidáta a jen do 24 h od testu.

---

## Příkazy

```powershell
python -m neoncut.zlata stav                 # postup, sady, kontrola, že se zmrazené sady nezměnily
python -m neoncut.zlata klipy                # dostříhat chybějící klipy (přerušitelné, pokračuje)
python -m neoncut.zlata zmraz T2 "popis"     # nová nezávislá testovací sada z nových momentů
python analyza/zlata_eval.py T1              # vysvědčení programu na sadě T1 (uloží běh)
python analyza/zlata_eval.py T1 --porovnej   # + porovnání s minulým během
python analyza/zlata_eval.py --prepocitej analyza/zlata_sada/behy/<soubor>.json
python -m neoncut.verze_uceni                # stav učení: aktivní verze, čekající změny, test
python -m neoncut.verze_uceni otestuj
python -m neoncut.verze_uceni schval "popis"
python -m neoncut.verze_uceni vrat 1         # návrat na verzi 1 (jako nová verze, historie zůstává)
python analyza/test_zlata.py                 # 48 testů základu (v dočasné složce)
```

---

## Jak jsou data chráněná

- **Test vs vývoj:** záznam se dělí na 10min bloky a celý blok je testovací, nebo vývojový. Sousední momenty si tak nevyzradí kontext. Rozdělení je pevně dané názvem bloku.
- **Zámek:** testovací štítky dostane jen vyhodnocení (`zlata_eval`), stránka a testy. Učení dostane jen `zlata.pro_uceni()`, tedy vývojové štítky bez těch doplněných po odhalení. Jiný modul, který sáhne na testovací štítky, skončí chybou (test to hlídá).
- **Zmrazené sady:** T1 má otisk. Každá změna jejích momentů se pozná a vyhodnocení pak odmítne běžet. Nové momenty patří do nové sady (T2…), T1 se nikdy nemění.
- **Jen přidávání:** oprava hodnocení je nová revize a stará zůstává.
- **Reprodukovatelnost:** každý běh vyhodnocení uloží verzi programu (git), revize štítků a surové odpovědi programu. `--prepocitej` dá stejný výsledek i po pozdější opravě štítků.
- **Obecné vs tvůj styl:** do vrstvy *obecné* jde zásah jen tehdy, když ho označíš jako obecný a platí na 3+ momentech se shodou 2/3. Jinak zůstává jako *pozorování*. Co označíš „můj styl“, jde do vrstvy stylu daného kanálu. Výsledky rozhodnutí se ukazují zvlášť pro obecné a pro tvůj styl.

---

## Stav: co funguje a co ještě ne

| Část | Stav |
|---|---|
| Výběr 167 momentů ze 3 záznamů podle kvót, sada T1 (139 testovacích) | funguje, otestováno |
| Hodnoticí stránka (klávesnice, nejistota, víc výkladů, alternativy, odhalení, širší kontext, přidání momentu, přeskočení) | funguje, otestováno v prohlížeči na kopii dat |
| Vrstva D (kvalita, přirozenost, účinek, chyby) | funguje, otestováno v prohlížeči |
| Vyhodnocení: 6 ukazatelů, matice, intervaly, běhy, přepočet | funguje, otestováno |
| Ochrana mozku: kandidát → test → schválení → verze, návrat | funguje, otestováno (i přes stránku na kopii) |
| Klipy | stříhají se na pozadí; do té doby stránka hraje přímo ze záznamu |
| **Kreativní mozek poznatky ze zlaté sady zatím nepoužívá** | sbírají se a verzují, ale producent je nečte (to je fáze „záměr“) |
| Program neumí emoce, výklad, záměr pro diváka | ukazatele 1 a 4 jsou proto „neměřeno“; to je výchozí stav, ne chyba |
| Slepé A/B dvou verzí ve vrstvě D | není hotové: potřebuje dva rendery stejného záznamu z různých verzí |
| Druhý hodnotitel | data to umí (pole `hodnotitel`), stránka zatím ne |
| Vrstva *publikum* | prázdná, dokud nebudou skutečná data (export z YouTube Studia) |
| „Víc mluvících“ | kandidáty program hledá jen hrubě (rychlá výměna s otázkou) a skupinu potvrzuješ ty |
