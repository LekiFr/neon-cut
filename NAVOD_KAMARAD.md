# Jak posílat kamarádovi vždy nejnovější NEON CUT

Kód programu jde přes soukromé úložiště na GitHubu. Velká data (AI modely, cache, projekty ve složce `data`) a asset pack se neposílají. Ty má kamarád u sebe zvlášť.
Hodnocení zlaté sady se neposílají nikdy. Zůstávají jen u tebe.

---

## A) Ty – jednou (~10 min)

1. Založ si účet na https://github.com (zdarma), pokud ho nemáš.
2. Vpravo nahoře klikni na **+ → New repository**:
   - Repository name: `neon-cut`
   - **Private** (důležité: jinak by kód viděl kdokoli)
   - nic dalšího nezaškrtávej (žádné README, .gitignore ani licenci)
   - **Create repository**
3. Zkopíruj adresu úložiště (vypadá jako `https://github.com/TVOJE-JMENO/neon-cut.git`) a pošli mi ji do chatu.
   Já ho připojím a nahraju kód. Při prvním nahrání se otevře okno s přihlášením na GitHub. **Přihlásíš se ty**, ne já.
4. V úložišti otevři **Settings → Collaborators → Add people**, zadej kamarádův GitHub účet a pošli pozvánku.

## B) Kamarád – jednou (~15 min)

1. Přijme pozvánku na GitHubu (přijde mu e-mail).
2. Nainstaluje Git: https://git-scm.com/download/win (všude „Next“).
3. Svoji současnou složku `neon cut` na ploše přejmenuje na `neon cut STARA`.
4. Otevře PowerShell a stáhne nový NEON CUT (adresu mu pošleš ty):
   ```powershell
   git clone https://github.com/TVOJE-JMENO/neon-cut.git "$env:USERPROFILE\Desktop\neon cut"
   ```
   Při prvním stažení se přihlásí svým GitHub účtem v okně, které se otevře.
5. Ze `neon cut STARA` přesune složku **`data`** do nové `neon cut`. Tam jsou AI modely, bez nich NEON CUT nepoběží.
6. Spustí `run.bat` v nové složce. Poprvé doinstaluje knihovny, pak se otevře NEON CUT.
   Když všechno funguje, může `neon cut STARA` smazat.

Složka musí být na ploše a jmenovat se přesně `neon cut`. Spouštěč `NEON CUT.exe` ji hledá právě tam.

## C) Každá nová verze

1. **Ty:** napíšeš mi „pošli kamarádovi novou verzi“. Já ji commitnu (jen co prošlo testy) a nahraju na GitHub.
2. **Kamarád:** dvojklik na **`Aktualizovat.bat`** ve složce `neon cut` → „Hotovo“ → spustí NEON CUT jako vždy.

---

## Když něco nejde

| Hláška | Co s tím |
|---|---|
| „Chybí Git“ | nainstalovat Git (bod B2) |
| „Aktualizace se nepovedla – nejspíš máš v kódu vlastní úpravy“ | kamarád v kódu něco změnil. Napiš mi a vyřešíme to. |
| NEON CUT hlásí chybějící model | chybí složka `data` (bod B5) |
| Okno s přihlášením na GitHub | normální při prvním použití, přihlásit se svým účtem |
