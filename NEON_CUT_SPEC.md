# NEON CUT — Technická a produktová specifikace

**Verze:** 0.1 (návrh k realizaci)
**Datum:** 2026-12-09
**Cíl dokumentu:** sloužit jako závazný podklad pro stavbu systému, který z hrubých záběrů a asset packu vytvoří finální YouTube video na úrovni špičkového lidského editora.

---

## 0. Realistický rámec (číst jako první)

Tato specifikace míří na laťku „nahradit špičkového editora“. Aby se z ní dalo reálně stavět, je potřeba hned na začátku pojmenovat, co je řešitelné inženýrsky a co je otevřený výzkumný problém:

| Oblast | Stav proveditelnosti | Důsledek pro návrh |
|---|---|---|
| Odstranění mrtvých míst, jump cuty, titulky, ducking, loudness, export | Řešeno, deterministické | Musí fungovat bezchybně už v MVP |
| Detekce silných momentů (smích, křik, výbuch energie, klíčové věty) | Dobře řešitelné kombinací signálů | MVP úroveň „dobrý junior editor“ |
| Narativní struktura (hook → build-up → climax → payoff) | Řešitelné s LLM nad přepisem + vizuálním popisem | Kvalita závisí na kvalitě „Moment Graph“ (kap. 3.2) |
| Timing vtipů, cit pro rytmus, „lidský“ střih | Částečně; nejtěžší část | Hybrid: pravidla odvozená z referencí + naučený scorer + kritik + uživatelský zásah |
| Plná náhrada top editora bez zásahu | Dnes nedosažitelné spolehlivě | Systém musí mít **checkpointy**, **vysvětlitelné rozhodnutí** a **export do NLE** (Premiere/Resolve) |

**Klíčové strategické rozhodnutí:** Konkurenční výhodou nebude jeden „magický model“, ale (1) kvalitní mezireprezentace materiálu (Moment Graph), (2) měřitelný profil stylu z referencí (Style DNA), (3) optimalizační střihový engine s vysvětlitelnými rozhodnutími a (4) dlouhodobě **datová smyčka** z uživatelských korekcí a párů *raw → finální střih* od profesionálních editorů (se souhlasem). Bez těchto dat se strop kvality zastaví na úrovni „velmi dobrý mid-level editor“.

**Předpoklady (pokud uživatel neurčí jinak):**
- Cílová délka videa je odvozena z referencí (medián jejich délek ±25 %) a z množství kvalitního materiálu; uživatel ji může přepsat.
- Footage a assety zůstávají lokálně. Do cloudu (LLM/VLM) jdou jen přepisy, metadata a zmenšené klíčové snímky — a to jen se souhlasem (lze zcela vypnout → lokální modely, nižší kvalita plánování).
- Reference z YouTube se stahují lokálně výhradně pro analýzu (yt-dlp); uživatel odpovídá za soulad s podmínkami YouTube. Alternativa: uživatel nahraje referenční soubory přímo.

---

## 1. Celková architektura systému

### 1.1 Přehled vrstev

```
┌──────────────────────────────────────────────────────────────────────┐
│  UI SHELL (Tauri + React/TS, WebGPU preview)                         │
│  Hub · Ingest · References · Style DNA · Live Cut · Review · Export  │
└──────────────▲──────────────────────────────▲────────────────────────┘
               │ event stream (10–20 Hz)      │ commands (approve, override)
┌──────────────┴──────────────────────────────┴────────────────────────┐
│  ORCHESTRATOR (Rust)  — job DAG, priority queue, checkpoints, cache   │
└──┬────────┬─────────┬──────────┬──────────┬──────────┬───────────┬───┘
   │        │         │          │          │          │           │
 INGEST  ASSET     REFERENCE  FOOTAGE    STORY     EDIT ENGINE   RENDER
 & MEDIA LIBRARIAN ANALYZER   ANALYZER   PLANNER   (cut solver,  ENGINE
 INDEX                │          │          │       layout, FX,   (preview
   │        │      Style DNA  Moment Graph  │       text, audio,  + final)
   │        │         └──────────┴──────────┘       color)         │
   │        │                    │                     │            │
   └────────┴──── PROJECT STORE (SQLite + content-addressed cache) ─┘
                                 │
                          QC & CRITIC  ←→  DECISION LOG (explainability)
```

### 1.2 Moduly a odpovědnosti

| # | Modul | Odpovědnost | Výstup |
|---|---|---|---|
| M1 | **Ingest & Media Index** | Rekurzivní sken složek, ffprobe metadata, hash (xxh3 ze vzorku + velikost), detekce VFR, HDR, rotace, poškozených souborů, duplicit | `media_items` v DB |
| M2 | **Proxy & Cache Manager** | Generování proxy (540p, all-intra H.264 nebo MJPEG pro scrub), audio extrakce 48 kHz float WAV, thumbnaily, waveformy; content-addressed cache | proxy soubory, cache klíče |
| M3 | **Asset Librarian** | Klasifikace asset packu: hudba (BPM, tónina, nálada, energie, struktura, stemy), SFX (kategorie přes CLAP embeddingy), transitiony (délka, alfa kanál, „peak frame“), overlaye, fonty, LUTy, Lottie, lower thirdy | `asset_catalog` |
| M4 | **Reference Analyzer** | Stažení/načtení ≥4 referencí, rozbor střihu, hudby, SFX, textu, zoomů, barev, layoutu, struktury | **Style DNA** (JSON) |
| M5 | **Footage Analyzer** | Přepis s word-level časy, diarizace, emoce, audio události, energie, obličeje, pohyb, kvalita, synchronizace multicam | **Moment Graph** |
| M6 | **Story Planner** | Narativní oblouk, výběr segmentů, pořadí, cílová délka, hook | **Paper Edit** (strukturovaný scénář) |
| M7 | **Edit Engine** | Přesné střihové body, typy střihů, rytmus, layout (dual), zoomy, speed ramp, efekty, texty, SFX, hudba | **Timeline** (OTIO-kompatibilní) |
| M8 | **Audio Mix Engine** | Čištění dialogu, ducking, loudness, crossfady, limiter | mix graf + render |
| M9 | **Color Engine** | Normalizace, shot matching, look z referencí, ochrana pleti | per-clip grade + LUT |
| M10 | **Render Engine** | GPU compositor (náhled + finální export), jediné finální kódování | MP4 |
| M11 | **QC & Critic** | Technická kontrola + kreativní kritika + opravná smyčka | QC report, opravné operace |
| M12 | **Decision Log** | Každé rozhodnutí s důvodem, důkazy, jistotou a alternativami | stream pro UI |
| M13 | **Orchestrator** | Plánování úloh (DAG), priority, přerušení, pokračování, checkpointy | stav projektu |

### 1.3 Tok dat

1. **Ingest** (M1 → M2 → M3) běží okamžitě po výběru složek. Paralelně s tím uživatel zadává reference.
2. **Reference** (M4) se zpracovávají souběžně s analýzou footage — jsou na sobě nezávislé až do fáze plánování.
3. **Footage Analyzer** (M5) běží ve vlnách (viz 1.4): nejdřív levné signály ze všeho, drahé signály jen pro kandidátní úseky.
4. **Story Planner** (M6) spojí Moment Graph + Style DNA → Paper Edit → **Checkpoint A** (uživatel schválí/upraví strukturu).
5. **Edit Engine** (M7) staví timeline v průchodech: hrubý střih → **Checkpoint B** → jemný střih → layout → FX/texty → zvuk → barva.
6. **QC & Critic** (M11) → automatické opravy → **Checkpoint C** (Review).
7. **Render** (M10) → finální QC souboru → export.

### 1.4 Datový model (jádro)

Timeline je ukládána jako **event-sourced log operací** nad OTIO-kompatibilní strukturou:

```json
{
  "op_id": "op_000482",
  "pass": "fine_cut",
  "type": "trim_out",
  "target": "clip_0137",
  "before": {"out_tc": "00:14:02:11"},
  "after":  {"out_tc": "00:14:01:27"},
  "decision_id": "dec_00311",
  "ts": "2026-12-09T14:02:11.120Z"
}
```

Výhody event sourcingu (rozhodnutí s přímým dopadem na požadavky):
- **Pozorování procesu** = přehrávání logu (lze živě i zpětně, ve zrychlení).
- **Undo/redo a větvení** („zkus alternativu B od tohoto bodu“).
- **Učení z korekcí**: každý uživatelský override je dvojice (návrh systému, korekce) → trénovací data.
- **Cache invalidace**: změna v jednom úseku přepočítá jen závislé operace.

Další klíčové entity: `MediaItem`, `Asset`, `Reference`, `StyleDNA`, `Moment`, `Segment`, `PaperEdit`, `Decision`, `QCIssue`, `RenderJob`.

### 1.5 Progresivita a zásah uživatele

Systém pracuje v **průchodech s rostoucí přesností**. Každý průchod produkuje použitelný (přehratelný) výsledek:

| Průchod | Co vzniká | Typický čas* | Uživatel může |
|---|---|---|---|
| P0 Ingest | index, proxy, waveformy | 10–25 min | procházet materiál, označit „must include“ / „nikdy nepoužít“ |
| P1 Rychlá analýza | přepis, energie, smích/křik, obličeje (řídké vzorkování) | 15–30 min | vidět heatmapu nejsilnějších míst |
| P2 Paper Edit | struktura videa, vybrané segmenty | 3–8 min | **Checkpoint A**: přeskládat, vyřadit, přidat |
| P3 Rough Cut | časová osa bez efektů, jump cuty, layout v hrubé podobě | 5–10 min | **Checkpoint B**: přehrát, označit úseky „moc dlouhé / nudné / chybí“ |
| P4 Polish | zoomy, texty, SFX, hudba, barva, přechody | 20–45 min | sledovat Live Cut, zamítat rozhodnutí |
| P5 QC + Critic | report + automatické opravy | 10–20 min | **Checkpoint C**: finální schválení |
| P6 Export | finální render + kontrola souboru | 15–35 min | — |

*Pro referenční projekt z kap. 6.4.

**Pravidla zásahu:**
- Checkpointy jsou **neblokující, pokud je uživatel nepřítomen** — v režimu „Autopilot“ systém po timeoutu (nastavitelném, default 0 = nečeká) pokračuje a změny lze zpětně aplikovat.
- Každý zásah je typovaný (`reject`, `pick_alternative`, `lock`, `adjust_param`, `note`), aby šel propagovat: např. „zamítnutý zoom“ snižuje váhu zoomů v podobném kontextu ve zbytku projektu.
- **Zamčené (locked) úseky** nesmí žádný pozdější průchod měnit.
- Uživatel může kdykoliv zadat textovou poznámku k úseku („tady je to moc pomalé“, „víc reakce“) → přeloženo na operace přes LLM s omezeným slovníkem operací (nikdy volný kód).

---

## 2. UI/UX v cyberpunk 2070 stylu

### 2.1 Designový systém

**Principy:** prémiový profesionální nástroj, ne gamer HUD. Neon je *informace*, ne dekorace — glow se používá pouze pro aktivní stav, fokus, živé procesy a výběr. Klidová obrazovka je převážně monochromatická.

**Barevné tokeny**

| Token | Hodnota | Použití |
|---|---|---|
| `bg-0` | `#05060A` | pozadí aplikace |
| `bg-1` | `#0A0D14` | pozadí panelů pod sklem |
| `glass` | `rgba(16,20,30,0.62)` + `backdrop-filter: blur(18px) saturate(140%)` | skleněné panely |
| `stroke` | `rgba(140,220,255,0.10)` 1 px | okraje panelů |
| `text-hi` | `#E8F1FF` | primární text |
| `text-lo` | `#7C879C` | sekundární text |
| `cyan` | `#00E5FF` | primární akcent, video stopy, aktivní prvek |
| `magenta` | `#FF2BD6` | rozhodnutí AI, kreativní zásahy, efekty |
| `violet` | `#8B5CFF` | hudba, emoce, analýza |
| `ice` | `#3D7BFF` | audio/dialog, informace |
| `ok` / `warn` / `err` | `#2CFFB5` / `#FFC23D` / `#FF4D6A` | stavy QC |

- Glow: `box-shadow: 0 0 0 1px <accent>40, 0 0 24px <accent>33` — max. jeden „zářící“ prvek ve fokusu na obrazovku.
- Kontrast textu min. WCAG AA (4.5:1) i na skle; sklo má vždy tmavý podklad, nikdy přímo přes video.
- **Typografie:** nadpisy *Space Grotesk* / *Sora* (600, tracking +2 %), UI *Inter* 13–14 px, timecode a čísla *JetBrains Mono* (tabular numbers). Žádné „hacker“ fonty.
- **Geometrie:** 4px grid, rohy 10 px (panely) / 6 px (prvky), zkosené rohy (chamfer 8 px) pouze u primárních CTA a hlavičky Live Cut — podpisový prvek.
- **Motion:** 120–180 ms, `cubic-bezier(.2,.8,.2,1)`; mikroanimace: scanline sweep 600 ms při dokončení fáze, „data trickle“ v progress barech, jemný pulz (2 s) u běžícího procesu. Respektovat `prefers-reduced-motion`.
- **Zvuk UI:** volitelné, velmi tiché, default vypnuto.

### 2.2 Obrazovky a stavy

**S1 — HUB (projekty)**
Mřížka projektů (thumbnail, délka, stav pipeline jako segmentovaný prstenec), tlačítko `NEW CUT`. Stav systému (GPU, VRAM, volné místo v cache, režim cloud/lokál).

**S2 — INGEST**
- Dva drop-zóny: `FOOTAGE` a `ASSET PACK` (výběr složky, rekurzivně).
- Živý sken: počítadlo souborů, celková délka, rozpad podle typu.
- Asset pack se třídí do „šuplíků“: Music · SFX · Transitions · Overlays/FX · Fonts · Lower thirds · Intro/Outro · LUTs · Unknown.
- Varování: VFR, HDR, poškozené soubory, nepodporované formáty (např. `.aep`/`.mogrt` — viz 3.0), duplicitní soubory.
- Uživatel může jedním klikem přeřadit chybně kategorizovaný asset.

**S3 — REFERENCES (povinný krok)**
- 4–10 polí pro URL (validace, náhled thumbnailu a délky). `CONTINUE` je neaktivní, dokud nejsou ≥4 platné.
- U každé reference přepínač: `SAME CONTENT TYPE` / `CREATOR STYLE`.
- Volba formátu — dvě velké karty s animovaným náhledem:
  - `FULL 16:9`
  - `DUAL LAYOUT` (facecam + hra) — po výběru se zobrazí nastavení: který zdroj je kamera, který hra (auto-detekce s potvrzením), výchozí poměr.
- Volitelný „Brief“ (sbalený): cílová délka, zakázaná témata, povinné momenty, jazyk titulků. Default = vše automaticky.

**S4 — STYLE DNA**
Po analýze referencí: „otisk stylu“ — radarový graf (tempo, hustota SFX, hustota textu, zoomy, hudební energie, agresivita layoutu), pacing křivka po sekcích, paleta barev, ukázky typografie, 6–10 „signature moves“ s videoukázkou z reference (např. „punch-in zoom 120 % na zdůrazněné slovo, ~4× za minutu“). Uživatel může jednotlivé parametry posunout sliderem nebo vypnout.

**S5 — ANALYSIS MONITOR**
Pipeline jako horizontální řetězec uzlů s průběhem; pod ním **heatmapa materiálu** (každý soubor jako řádek, barva = skóre momentu). Kliknutí na hot-spot přehraje úsek. Odhad zbývajícího času (průběžně kalibrovaný).

**S6 — PAPER EDIT (Checkpoint A)**
Struktura videa jako vertikální „story rail“: sekce (Hook, Setup, Build, Climax, Payoff, Outro) → karty segmentů (thumbnail, přepis, skóre, důvod výběru). Drag & drop přeskládání, `drop`, `swap with alternative` (ke každému segmentu 2 alternativy). Ukazatel odhadované délky vs. cílové.

**S7 — LIVE CUT (režim pozorování)** — viz 2.4.

**S8 — REVIEW (Checkpoint C)**
Přehrávač celého videa + QC panel (seznam nálezů s timecode, závažnost, stav „auto-fixed / needs you“), kreativní skórecard (kap. 10), srovnání metrik se Style DNA. Tlačítka `BACK TO EDIT`, `RE-RUN PASS…`, `APPROVE`.

**S9 — EXPORT**
Výběr cílové složky, název souboru, shrnutí parametrů (fixní: 1920×1080, 30 fps, H.264 High, AAC 320 kbps stereo), volitelně: export projektu do **FCPXML / Premiere XML / OTIO** + složka s použitými médii, export titulků (SRT), export decision logu (HTML). Průběh renderu s náhledem aktuálního snímku.

### 2.3 User flow (od spuštění po export)

```
Spuštění → HUB → NEW CUT
 → INGEST (výběr 2 složek) ──────────────┐ (sken a proxy běží na pozadí)
 → REFERENCES (≥4 URL, typ, formát) ─────┤ (stahování a analýza referencí na pozadí)
 → STYLE DNA (náhled, volitelné úpravy)  │
 → ANALYSIS MONITOR (čekání / procházení heatmapy)
 → PAPER EDIT [Checkpoint A]
 → LIVE CUT: Rough cut [Checkpoint B] → Polish (sledování, zásahy)
 → REVIEW + QC [Checkpoint C] ──(vrátit se)──→ LIVE CUT / konkrétní průchod
 → EXPORT → hotový MP4 + volitelné NLE projekty
```

Režim **Autopilot** (přepínač v hlavičce): checkpointy se jen zaznamenají a systém jede bez čekání; uživatel dostane notifikaci po dokončení Review.

### 2.4 LIVE CUT — režim pozorování střihu

**Rozložení (1920×1080 okno):**
```
┌──────────────────────────────┬────────────────────────────┐
│  PROGRAM MONITOR (náhled)    │  DECISION FEED             │
│  + overlay: aktuální operace │  (karty rozhodnutí, živě)  │
├──────────────────────────────┴────────────────────────────┤
│  ENERGY / EMOTION LANE  (křivka energie, emoce, smích)     │
│  STRUCTURE LANE         (Hook | Build | Climax | Payoff)   │
│  V3 TEXT    ▮▮   ▮      ▮▮▮                               │
│  V2 FX/OVL     ▮      ▮                                    │
│  V1 VIDEO   ███▌██▌████▌██  (layout stavy barevně)         │
│  A1 DIALOG  ≈≈≈≈≈≈≈≈≈≈≈≈≈                                  │
│  A2 SFX       ▴  ▴   ▴▴                                    │
│  A3 MUSIC   ════════╗══════  (ducking křivka viditelná)     │
└───────────────────────────────────────────────────────────┘
```

**Jak to funguje:**
- Engine emituje operace do event logu; UI je **vzorkuje a animuje** (max. 20 Hz, dávkování). Rendering UI nikdy neblokuje engine — pokud UI nestíhá, přeskakuje animace a ukazuje konečný stav.
- Nová operace: klip „vjede“ na stopu (180 ms), efekt se rozsvítí magentou, hlasitostní křivka se plynule překreslí, text se objeví s náhledem své animace.
- **Playhead následuje práci** (režim `FOLLOW`), nebo je volný (`FREE`) — uživatel si může přehrávat už hotovou část, zatímco engine pracuje dál.
- **Rychlost pozorování:** `LIVE` (reálný průběh), `REPLAY ×2/×4/×8` (přehrání logu po dokončení průchodu), `SUMMARY` (jen klíčová rozhodnutí).
- Náhled v programovém monitoru je proxy render (540p/30) s GPU kompozicí v reálném čase; finální kvalita se počítá až při exportu.
- Filtry feedu: Cuts · Layout · FX · Text · SFX · Music · Color · Mix · Jen nízká jistota.

### 2.5 Jak systém komunikuje rozhodnutí

Každé rozhodnutí = **Decision Card**:

```
▌CUT · 04:12.18                               confidence 0.82
  Odstraněno 2.6 s váhání před pointou.
  Proč: pauza > 0.45 s (ref. medián 0.18 s); pointa „…a on tam fakt skočil“
  začíná 04:14.80; smích v 04:15.20.
  Styl: ref #2, #4 — střih těsně před punchline, reakce držena 0.9 s.
  [✓ OK]  [✕ Vrátit]  [⇄ Alternativa A: ponechat 0.4 s náběh]
```

Pravidla komunikace:
- **Max. 2 řádky zdůvodnění**, vždy s konkrétním důkazem (číslo, citace, odkaz na referenci). Žádné obecné fráze („pro lepší dynamiku“).
- Uvádí se **jistota** (kalibrovaná, viz 8.4); karty s jistotou < 0.6 jsou zvýrazněny žlutým okrajem a řazeny do fronty „Needs eyes“.
- Klíčová rozhodnutí (výběr hudby pro sekci, struktura, layoutové přepnutí na celou kameru, výrazný efekt) mají vždy alternativu.
- Rutinní rozhodnutí (odstranění ticha < 1 s, crossfade, ducking) se agregují: „Odstraněno 214 pauz (celkem 6:42) — rozbalit“.

---

## 3. Kompletní AI pipeline

### 3.0 Ingest a katalogizace assetů

**Footage:**
- ffprobe: kodek, rozlišení, fps (průměrné i reálné — detekce VFR z OBS/telefonů), barevný prostor (BT.709/BT.2020, PQ/HLG), rozsah (limited/full), audio stopy (OBS často ukládá mic a game audio do oddělených stop → **zachovat oddělené**, je to obrovská výhoda pro mix).
- Seskupení do „sessions“ podle časových značek, názvů a audio korelace; **multicam synchronizace** křížovou korelací audio obálek (chroma/onset features), přesnost ±1 snímek; drift se kompenzuje lineárním time-warp po kontrole na začátku/konci.
- Rozpoznání role zdroje: facecam (obličej zabírá >5 % plochy, statická kamera) vs. gameplay/screen (UI prvky, HUD, text) vs. IRL kamera vs. dron atd. — klasifikátor nad SigLIP embeddingy několika snímků + heuristiky.

**Asset pack:**
| Typ | Analýza | Použití v rozhodování |
|---|---|---|
| Hudba | BPM, beat/downbeat grid, tónina, struktura (intro/verse/drop), energetická křivka, nálada (embedding + klasifikace), vokál ano/ne, loudness; volitelně stemy (Demucs) | výběr podle energie sekce, střih na beat, ducking |
| SFX | CLAP embedding → kategorie (whoosh, impact, riser, pop, ding, glitch, meme zvuk, crowd…), délka, onset/peak, loudness | sémantické hledání „správného zvuku“ |
| Transitiony | délka, alfa kanál, frame s maximálním pokrytím (střihový bod schovaný pod přechodem), dominantní barvy, směr pohybu | volba a přesné časování |
| Overlaye/FX | alfa, blend mode heuristika (černé pozadí → screen/add), délka, loopovatelnost | |
| Fonty | rodina, váha, podpora diakritiky (CZ!) | typografie titulků |
| Lower thirds / intro / outro | délka, textová pole (pokud jde o šablonu v podporovaném formátu) | |
| LUTy | .cube validace, náhled | barva |

**Nepodporované formáty (otevřeně):** After Effects projekty (`.aep`) a Premiere `.mogrt` nelze bez Adobe aplikací renderovat. Podporujeme: video s alfou (ProRes 4444, WebM VP9 alfa, PNG sekvence), Lottie JSON, statické PNG/SVG, a vlastní textové šablony NEON CUT (JSON). Uživatel dostane seznam nepoužitelných assetů s doporučením (vyrenderovat jako ProRes 4444).

### 3.1 Analýza referencí → Style DNA

**Vstup:** ≥4 videa. Pro každé:

1. **Střihová struktura**
   - Detekce střihů (TransNetV2 + PySceneDetect jako fallback), odlišení střihu od přechodu (gradual transition) a od zoomu/pohybu.
   - Statistiky: ASL (průměrná délka záběru), medián, distribuce (log-normal fit), ASL po sekcích videa (prvních 30 s / střed / konec), poměr střihů zarovnaných na beat hudby (±2 snímky).
   - Jump cut rate (střih uvnitř téhož záběru — porovnání embeddingů před/po).
2. **Kamera a pohyb v postprodukci**
   - Digitální zoomy (odhad škálování přes optický tok / feature matching mezi snímky bez střihu): četnost, velikost (%), délka náběhu, easing (skok vs. plynulý).
   - Camera shake (vysokofrekvenční globální pohyb), speed ramping (změna rychlosti pohybu v čase), freeze frames (identické snímky > 4).
3. **Text a grafika**
   - OCR (PaddleOCR) na vzorkovaných snímcích 4–6 fps → časové výskyty textu, velikost, pozice, barvy, obrys/stín, počet slov, doba zobrazení, animace (scale-in, pop, typewriter — klasifikace z posloupnosti bounding boxů).
   - Titulky: word-by-word vs. věty, zvýrazňování klíčových slov, velikost.
   - Meme prvky/emoji/obrázkové overlaye (detekce nových objektů s ostrou hranou, které nejsou součástí scény).
4. **Zvuk**
   - Separace (Demucs htdemucs): hlas / hudba / ostatní (SFX).
   - Hudba: počet skladeb, délka použití, změny skladby ve vztahu ke struktuře, energie, poměr hlasitosti hudba vs. hlas (LU rozdíl), chování duckingu (hloubka, attack/release odhad).
   - SFX: hustota za minutu, kategorie (audio tagging na stopě „other“), vztah k vizuálním událostem (whoosh na střihu, impact na textu).
   - Loudness: integrovaná LUFS, LRA, dynamika hlasu.
5. **Obsah a struktura**
   - Přepis (Whisper) + LLM analýza: hook (co se slíbí v prvních 5–15 s), sekce, eskalace, kde je climax, payoff, call-to-action, tempo vyprávění (slova/min), počet „pattern interrupts“ (změna obrazu/zvuku/tématu) za 10 s.
   - **Timing humoru:** detekce pointy (LLM nad přepisem + smích/reakce) a měření: pauza před pointou, délka držení reakce po pointě, zda následuje SFX/zoom/text a s jakým zpožděním.
6. **Barva**
   - Statistiky v Lab: průměrná/medianová luminance, kontrast (percentily 1/99), saturace, posun bílé, rozložení odstínů ve stínech/světlech; reprezentativní snímky pro odhad look-LUT.
7. **Layout (pro dual)** — pokud reference používají facecam: detekce obdélníku kamery v čase (detekce obličeje + stabilní hrany), stavy layoutu, frekvence a délka přepnutí, typ animace.

**Agregace:** Parametry ze všech referencí se spojí do Style DNA s váhami:
- reference typu `SAME CONTENT TYPE` → váha 1.0 pro strukturu i styl,
- reference typu `CREATOR STYLE` → váha 1.0 pro styl (zoomy, text, zvuk, barva), 0.5 pro strukturu.
- Každý parametr má **rozptyl**; pokud se reference rozcházejí (např. ASL 1.2 s vs. 3.5 s), systém to v S4 vizuálně ukáže a zvolí medián, s možností vybrat „primární“ referenci.

**Style DNA (výřez schématu):**
```json
{
  "pacing": {
    "asl_sec": {"hook": 1.1, "body": 2.3, "climax": 1.4},
    "max_shot_sec": 6.5,
    "pause_keep_ms": {"median": 180, "p90": 420},
    "beat_aligned_cut_ratio": 0.38
  },
  "zoom": {"per_min": 4.2, "scale_pct": [108, 125], "style": "snap_ease_out", "ease_frames": 4},
  "shake": {"per_min": 0.8, "trigger": ["impact", "scream"]},
  "text": {"per_min": 6.0, "words_avg": 2.4, "style_cluster": "bold_outline_yellow_accent",
           "captions": "word_highlight", "safe_area_pct": 6},
  "sfx": {"per_min": 9.5, "categories": {"whoosh": 0.31, "impact": 0.22, "pop": 0.18, "meme": 0.11}},
  "music": {"track_change_avg_sec": 64, "music_vs_voice_lu": -14, "duck_depth_db": 9},
  "humor": {"pre_punch_pause_ms": 120, "reaction_hold_ms": 900, "punch_fx_delay_frames": 2},
  "structure": {"hook_sec": 12, "sections": ["hook","setup","escalation","climax","payoff","outro"]},
  "color": {"contrast": 1.12, "saturation": 1.18, "lut_estimate": "dna_lut_33.cube", "strength": 0.45},
  "layout": {"modes_share": {"game_pip": 0.46, "split": 0.21, "cam_full": 0.18, "game_full": 0.15},
             "min_dwell_sec": 1.8, "transition_frames": 8}
}
```

### 3.2 Analýza footage → Moment Graph

**Vlna 1 — levné signály ze všeho (rychle, CPU/GPU):**
- Audio: RMS/LUFS obálka (100 ms), VAD, detekce smíchu/křiku/potlesku/výbuchu (audio tagger: PANNs/BEATs), spektrální novost.
- Přepis: faster-whisper (large-v3-turbo) s word-level časy, zarovnání (WhisperX/forced alignment) pro přesnost ±20 ms, diarizace (pyannote) — kdo mluví.
- Video: vzorkování 2 fps → obličeje (detekce + tracking), pohybová energie (rozdíl snímků/optický tok v nízkém rozlišení), ostrost, expozice, černé/zamrzlé úseky, detekce scénových změn.
- Výstup: **heatmapa zájmu** po 1s oknech — slouží k prioritizaci.

**Vlna 2 — drahé signály jen pro kandidáty (top ~30–40 % času + okolí ±10 s):**
- Hustší vzorkování (6–10 fps), výrazy obličeje (FER model), gesta/ pohyb těla (pose), emoce v hlase (emotion2vec), SigLIP embeddingy, OCR herního HUD (skóre, kill feed, „VICTORY“), detekce herních událostí (kill, smrt, gól, výhra — kombinace OCR, audio událostí a změn HUD).
- **VLM popis** klíčových snímků (lokálně menší VLM, nebo cloud) → krátký textový popis „co se děje“ pro LLM plánovač.

**Vlna 3 — sémantika (LLM nad přepisem + popisy):**
- Segmentace na **beaty obsahu** (micro-story units, 3–60 s): setup → pointa, otázka → odpověď, pokus → výsledek.
- Klasifikace: vtip/pointa, reakce, informační dialog, akce, výplň, opakování, „inside joke“, sponzorský blok, CTA.
- Detekce **opakování** (stejná historka řečená dvakrát → vybrat lepší verzi) a **retakes** (stejná věta víckrát → poslední/nejlépe podaná).
- Detekce narativních kotev: cíl challenge, sázka, překážky, výsledek.

**Moment (uzel grafu):**
```json
{
  "id": "m_0412",
  "src": "cam_A_0003.mp4", "in": 812.44, "out": 829.10,
  "type": "punchline",
  "transcript": "…a on tam fakt skočil!",
  "signals": {"laughter": 0.91, "voice_arousal": 0.84, "motion": 0.35, "face_count": 3},
  "scores": {"interest": 0.88, "clarity": 0.79, "quality": 0.92, "novelty": 0.70},
  "edges": [{"to": "m_0409", "rel": "setup_of"}, {"to": "m_0415", "rel": "reaction_to"}],
  "ideal_cut": {"pre_roll_ms": 120, "post_hold_ms": 950}
}
```
Hrany: `setup_of`, `reaction_to`, `same_event_other_angle`, `duplicate_of`, `callback_to`, `causes`. Graf je klíčový pro to, aby se pointa nikdy nepoužila bez setupu a reakce se nepoužila bez příčiny.

**Skóre zájmu** (počáteční ruční váhy, později naučené – kap. 8.3):
```
interest = σ( 1.4·laughter + 1.1·arousal + 0.9·event + 0.8·semantic_llm
            + 0.5·face_emotion + 0.4·motion − 0.8·filler − 1.2·tech_defect )
```

### 3.3 Generování hrubé struktury (Story Planner)

1. **Cílová délka** `T` = f(Style DNA, množství materiálu s interest > θ). Pravidlo: nikdy nenatahovat — pokud silného materiálu je na 9 min a reference mají 15 min, video má 9–10 min a systém to v S6 vysvětlí.
2. **LLM plánovač** (Claude Opus 5.5 nebo nejlepší dostupný; lokální fallback) dostane: kompaktní Moment Graph (jen top-N momentů + souhrny zbytku), Style DNA structure, cíl `T`. Výstup v **pevném JSON schématu**: sekce, pořadí momentů, hook návrh(y), zdůvodnění.
3. **Hook:** generují se 3 varianty (např. „cold open na climax“, „otázka/sázka“, „nejsilnější reakce + slib“) a každá se ohodnotí kritikem; vybere se nejlepší, ostatní jsou alternativy v S6.
4. **Validace plánu deterministicky:** setup vždy před pointou, časová kauzalita (pokud nejde o záměrný flash-forward), žádný moment dvakrát (kromě hooku jako teaseru — pak v hlavním těle zkrácená/jiná verze), délka sekcí v toleranci Style DNA, energie má eskalovat (viz 3.5).
5. **Výběr segmentů** jako optimalizace: maximalizovat `Σ interest·w_section − λ·redundance − μ·|délka − T|` za omezení grafu → řešeno ILP/DP (malý problém, desítky až stovky kandidátů, < 1 s).

### 3.4 Detailní střih, efekty, zvuk, texty (Edit Engine)

Edit Engine pracuje ve **specializovaných průchodech**, každý s rozpočtem odvozeným ze Style DNA (např. zoomy 4.2/min ±30 %). Rozpočty brání přeplácání — nejčastější „AI look“.

**Průchod E1 — Střihové body (frame-accurate):**
- Řez jen na hranicích slov (forced alignment), nikdy uprostřed slova; ponechat dech/„handle“ 40–120 ms dle Style DNA `pause_keep_ms`.
- Pauzy > `pause_keep_ms.p90` se zkracují; pauzy, které jsou **dramatické** (před pointou, po šokující větě, napětí) se **zachovávají** — rozhodnutí kombinuje LLM tag „dramatic pause“ + prosodii.
- Odstranění filler slov („ehm“, „jako“, „prostě“ v roli vycpávky) jen pokud střih nebude vizuálně rušivý (pohyb hlavy, gesto — kontrola rozdílu embeddingů obličeje/pózy; jinak použít zoom-in jako maskování jump cutu, nebo filler nechat).
- Na každém audio střihu crossfade 5–12 ms (žádné kliky).

**Průchod E2 — Typy střihů:**
| Technika | Kdy (heuristika) |
|---|---|
| Jump cut | uvnitř jednoho monologu, odstranění pauz/filleru; pokud by skok vypadal rušivě → alternovat zoom 100/112 % |
| J-cut | audio dalšího záběru začne 4–12 snímků dřív — reakce, odpověď, přechod do nové scény s jasným zvukem |
| L-cut | audio pokračuje přes obraz reakce/B-rollu — dovysvětlení, reakce posluchačů |
| Smash cut | kontrast energie (ticho ↔ chaos, „to se nestane“ → stane se); střih bez přechodu, často s ostrým SFX nebo naopak náhlým tichem |
| Match cut | podobnost tvaru/pohybu/kompozice mezi záběry (SigLIP + pozice objektů) — jen pokud podobnost > práh, je to „bonus“, ne cíl |
| Motivovaný přechod | změna lokace/času/sekce; transition asset umístěn tak, aby jeho „peak frame“ překryl střihový bod |
| Cutaway/B-roll | během informativního dialogu bez vizuální hodnoty |

**Průchod E3 — Layout** (pouze dual, kap. 4).

**Průchod E4 — Pohyb a čas:**
- **Zoom/punch-in** na: zdůrazněné slovo (prosodie + LLM emphasis), pointu, reakci, odhalení. Velikost 105–130 % dle DNA; **kvalitativní limit**: zdroj 1080p → max 115 % (jinak měkkost), 1440p → 135 %, 4K → 200 %. Kotva zoomu = střed obličeje/akce (tracking), ne střed obrazu.
- **Camera shake**: jen na fyzické impakty, výbuchy, křik; amplituda a frekvence dle DNA; s motion blurem (shutter emulace), trvání 6–15 snímků.
- **Speed ramp**: zrychlení nudných přechodových akcí (chůze, čekání, loading) 2–8× s ramp in/out 6 snímků; zpomalení jen tam, kde to zdroj unese (60+ fps zdroj, nebo interpolace RIFE s kontrolou artefaktů — při detekci artefaktů se slow-mo nepoužije).
- **Freeze frame**: „record scratch“ moment, představení osoby, před odhalením; vždy s textem nebo SFX, jinak nedává smysl.

**Průchod E5 — Text a grafika:**
- Typy: (a) titulky (pokud DNA ukazuje titulky), (b) „emphasis text“ — 1–4 slova velkým písmem na klíčové momenty, (c) lower thirds (představení osob, míst), (d) kontext/čísla (skóre, čas, peníze), (e) meme prvky.
- Pravidla:
  - Minimální doba zobrazení `max(0.6 s, 0.25 s × počet slov + 0.3 s)`; text nikdy nezmizí uprostřed čtení.
  - Text nezakrývá obličej ani HUD-kritickou oblast (mapa zakázaných zón z detekce obličejů/HUD), drží safe area (DNA, default 6 %).
  - Animace vstupu 4–8 snímků, výstup 3–6 snímků; vstup se synchronizuje s onsetem slova (±1 snímek).
  - Pravopisná kontrola (Hunspell CZ/EN + LLM), správná diakritika, typografické uvozovky.
  - Rozpočet textů/min z DNA; žádné dva emphasis texty do 2 s, pokud nejde o sérii.
- Meme prvky jen z asset packu nebo uživatelem dodané; nikdy generované obrázky vydávané za reálné.

**Průchod E6 — Sound design:**
- Kandidáti SFX vznikají z událostí timeline: střih s přechodem → whoosh (peak zarovnán na střih, začátek tedy 3–10 snímků před), odhalení → riser (konec na odhalení) + impact, text pop → pop/ding, zoom snap → swish, pointa → (volitelně) meme zvuk dle DNA.
- Výběr zvuku: sémantická shoda (CLAP: popis události ↔ zvuk) × energie × **variabilita** (stejný sample ne dvakrát během 45 s; stejná kategorie ne víc než 3× za sebou).
- Hlasitost SFX relativně k dialogu: −6 až −14 LU dle kategorie a DNA; SFX nikdy nemaskuje slovo (kontrola překryvu se slovem → přesun/ztlumení o 6 dB).
- Ambient/room tone pod tvrdými střihy dialogu, aby nevznikaly „díry“ v pozadí.

**Průchod E7 — Hudba:**
- Každá sekce dostane cílovou energii (z energetické křivky videa, kap. 3.5). Skladba se volí podle energie, nálady, tempa a vokálu (pod dialogem preferovat instrumentály).
- Střihy hudby jen na hranicích taktů/frází (downbeat grid); změna skladby na střihu sekce, nebo přes SFX/přechod; konec sekce/videa na hudebním „hitu“, ne na fade-outu uprostřed taktu (pokud lze — jinak 1–2 takty fade).
- Hudební **drop/hit synchronizovaný s climaxem** (hledá se offset skladby, aby drop padl na klíčový moment ±2 snímky; to je jeden z nejsilnějších „lidských“ signálů).
- Ticho jako nástroj: krátké vypnutí hudby (0.5–2 s) před pointou nebo po šoku, pokud to DNA podporuje.
- Ducking: viz 5.2.

**Průchod E8 — Barva:** viz 5.1.

### 3.5 Jak systém rozhoduje o rytmu, výběru záběrů, layoutu a emocích

**Energetická křivka videa (target curve):**
Z Style DNA a struktury se vytvoří cílová křivka energie E*(t) (0–1) — typicky: hook vysoko (0.8–0.95), krátký pokles na setup (0.5), postupná eskalace se „schody“, vrchol v climaxu, payoff, rychlý konec. Skutečná energie E(t) se počítá ze signálů vybraného materiálu + „přidané energie“ (střihy, zoomy, SFX, hudba). Edit Engine minimalizuje `∫|E(t) − E*(t)|` — **přidaná energie se používá jen tam, kde materiál sám nestačí**, a naopak se ubírá, kde je materiál sám silný (silná reakce nepotřebuje zoom + shake + text + SFX najednou).

**Rytmus:**
- Délka záběru se vzorkuje z distribuce ASL dané sekce DNA, ale **obsah má přednost** — střih nesmí useknout myšlenku. Tvrdá omezení: max. délka záběru bez vizuální změny (DNA `max_shot_sec`); pokud monolog trvá déle, vloží se vizuální změna (zoom, cutaway, text, layout).
- Pattern interrupt: každých N sekund (z DNA, typicky 3–8 s) musí nastat změna (obraz/zvuk/text). Kontroluje se v QC.
- Beat alignment: střihy v sekcích s výraznou hudbou se posouvají na nejbližší beat, pokud posun ≤ 3 snímky a nepoškodí slovo.

**Timing vtipů (explicitní pravidla, parametry z DNA):**
1. Setup musí být srozumitelný — nezkracovat informace, na kterých pointa závisí (LLM označí „load-bearing“ slova).
2. Pauza před pointou: zkrátit na `pre_punch_pause_ms` (typicky 80–200 ms), ale nikdy na nulu.
3. Pointa → reakce: držet reakci `reaction_hold_ms` (typicky 600–1200 ms), nebo do vrcholu smíchu + 300 ms, pak střih **dřív, než smích odezní** („leave them wanting more“).
4. Zdůraznění pointy (zoom/SFX/text) se zpožděním `punch_fx_delay_frames` — **nikdy dřív než pointa**, jinak ji prozradí.
5. Callback: pokud se později odkazuje na dřívější vtip, lze použít krátký flashback záběr (0.5–1 s) s efektem.

**Výběr záběrů (multicam / více zdrojů stejné akce):** skóre záběru = obličej mluvčího viditelný + ostrost + kompozice + emoce + novost vůči předchozímu záběru; penalizace za kameru použitou v posledních X s (variabilita), bonus za „reakční“ úhel při pointě.

---

## 4. Dual layout systém

### 4.1 Interpretace formátu

Výstup je vždy 1920×1080. „Dual layout“ znamená, že **obsah je koncipován jako dvě poloviny** (kamera + hra), které systém dynamicky skládá. Podporované vstupy:
- **A)** oddělené soubory: facecam a záznam hry (typicky OBS se dvěma nahrávkami nebo source record),
- **B)** jeden široký záznam (např. 3840×1080) s kamerou a hrou vedle sebe → systém automaticky detekuje dělicí linii a rozdělí ho,
- **C)** jeden 16:9 záznam hry s již vloženou facecam (PIP) → detekce oblasti kamery; možnosti jsou omezené (lze ořezat a zvětšit kameru, ale ne odstranit ji ze hry — otevřeně uvedeno v UI).

Pokud facecam nemá vlastní soubor (případ C), kvalita „cam full“ stavu je omezena rozlišením PIP — systém to v S3 hlásí a omezí stavy `CAM_FULL` (max. upscale 1.5× s kvalitním škálováním, jinak se stav nepoužije).

### 4.2 Stavy layoutu

| Stav | Popis | Typické použití |
|---|---|---|
| `GAME_FULL` | hra přes celou plochu, kamera skryta | čistá akce, souboj, důležitý vizuál |
| `GAME_PIP` | hra full, kamera jako PIP (18–28 % šířky), pozice mimo HUD | běžné hraní s komentářem |
| `SPLIT_GAME` | asymetrické dělení 35/65 ve prospěch hry | akce s výraznou reakcí |
| `SPLIT_50` | 960×1080 + 960×1080 (smart crop obou) | rozhovor nad hrou, rovnováha |
| `SPLIT_CAM` | 65/35 ve prospěch kamery | dlouhá reakce s kontextem hry |
| `CAM_FULL` | kamera přes celou plochu | punchline, silná emoce, důležitý monolog |
| `CAM_FULL_INSET` | kamera full + malý inset hry | reakce na právě probíhající věc |
| `OVERLAY_CUTOUT` | kamera s odstraněným pozadím (matting) jako výřez přes hru | high-energy momenty, styl dle DNA |

Mezi stavy se přechází **animací geometrie** (pozice, velikost, ořez, zaoblení), nikdy prolínačkou (cross-dissolve).

### 4.3 Rozhodovací logika

**Krok 1 — Priorita obsahu po snímcích (30 Hz, vyhlazeno):**
```
P_cam(t)  = 1.2·face_emotion_intensity + 1.0·voice_arousal + 1.3·is_punchline/reaction
          + 0.9·speech_importance(LLM) + 0.6·laughter − 0.5·speech_is_filler
P_game(t) = 1.3·game_event(kill/death/goal/win) + 1.0·game_motion_saliency
          + 0.9·hud_change + 0.8·speech_refers_to_screen(LLM: "podívej", "tamhle")
          + 0.6·game_audio_event
Δ(t) = P_cam(t) − P_game(t)
```

**Krok 2 — Optimální sekvence stavů (Viterbi / dynamické programování):**
Pro každý stav `s` a čas `t` je náklad `C(s,t)` = nesoulad stavu s Δ(t) (každý stav má „ideální rozsah Δ“) + porušení pravidel. Přechod mezi stavy má náklad `S(a,b)` (větší skok = vyšší náklad; přepnutí mimo střihový bod nebo beat = přirážka). Minimalizuje se `Σ C(s_t,t) + Σ S(s_{t−1}, s_t)` s omezením **minimální doby setrvání** (DNA `min_dwell_sec`, typ. 1.5–4 s). Tím vznikne plynulé, motivované přepínání bez nervozity — a hlavně **globálně optimální**, ne reaktivní snímek po snímku.

**Krok 3 — Časování přechodu (anticipace):**
- Přepnutí na kameru u pointy: **začátek animace 2–6 snímků před koncem pointy**, aby byl obličej plně viditelný ve chvíli reakce (reakce se nesmí „ztratit“ v animaci).
- Přepnutí na hru u události: animace musí **skončit** nejpozději 4–8 snímků **před** herní událostí (detekovanou zpětně z HUD/audio) — divák musí akci vidět celou. Protože pracujeme offline, „budoucnost“ známe — to je výhoda proti živému přepínání.
- Přednostně zarovnat na střihový bod nebo beat; pokud není v okně ±8 snímků, použít samostatnou animaci.

### 4.4 Pravidla a heuristiky (tvrdá = nesmí být porušena)

**Tvrdá:**
1. Během detekované klíčové herní události (± okno) se hra nesmí zmenšit pod 65 % plochy ani zakrýt.
2. PIP/overlay kamera nesmí zakrýt HUD-kritické oblasti (minimapa, skóre, kill feed, zaměřovač, titulky hry). Mapa zakázaných zón = statické oblasti s textem/ikonami (OCR + variance analýza přes delší úsek) + zaměřovač (střed obrazu u FPS).
3. Obličej v kameře nesmí být oříznut (smart crop drží bounding box obličeje + 15 % rezervu + hlavu celou).
4. Žádné přepnutí kratší než `min_dwell_sec`, kromě záměrného „punch“ (CAM_FULL na 0.6–1.2 s při extrémní reakci, max. 1× za 20 s).
5. Max. škálování zdroje dle kvalitativních limitů (4.1, 3.4 E4).

**Měkká (penalizace):**
- Nepřepínat během věty, pokud to není nutné kvůli herní události; preferovat hranice vět/pauzy.
- Podíl stavů v celém videu se má blížit `layout.modes_share` z DNA (±15 %).
- Po `CAM_FULL` preferovat návrat do předchozího „herního“ stavu (vizuální kontinuita).
- Při dlouhé pasáži v jednom stavu (> 2× průměrné setrvání) přidat jemnou variaci (změna velikosti PIP, mírný zoom kamery), aby obraz „žil“.

### 4.5 Částečné překryvy, ořezy a animace

- **Smart crop hry** v `SPLIT_*` stavech: ořez sleduje saliency (pohyb, zaměřovač, postava hráče, HUD události), vyhlazený kritickým tlumením (spring, aby se ořez „nehoupal“); ořez se mění jen pozvolna (max. rychlost posunu ~8 % šířky/s), skokem jen na střihu.
- **Smart crop kamery**: tracking obličeje, kompozice dle pravidla třetin pro split, centrování pro full.
- **Overlay cutout**: matting (Robust Video Matting / BiRefNet-video) v rozlišení zdroje, okraj s jemným cyan/magenta rim lightem pouze pokud to DNA připouští; fallback na zaoblený obdélník s 1–2 px světlým okrajem a stínem, pokud je matting nestabilní (detekce blikání masky).
- **Animace přechodů**: 6–12 snímků (DNA `transition_frames`), easing `easeOutExpo` pro „snap“ styl, `easeInOutCubic` pro klidný styl; motion blur na pohybujících se hranách (2–3 subsnímky); jemný parallax (kamera o 2–4 % rychlejší než hra) pro prémiový pocit.
- **Dělicí linie**: 2–4 px, barva z palety projektu (default `#0A0D14` s 1 px cyan 25 %), nikdy tlustý rámeček.
- Zvuk při přepnutí layoutu: volitelný jemný swish jen pokud DNA má SFX na layout změnách; jinak bez zvuku.

---

## 5. Zajištění kvality obrazu a zvuku

### 5.1 Obraz — minimalizace ztrát

**Principy:**
1. **Jediné ztrátové kódování.** Každý zdrojový snímek se dekóduje jednou a finální H.264 se kóduje jednou. Žádné mezirendery do H.264. Pokud je cache mezivýsledků nutná (např. matting, slow-mo interpolace), ukládá se bezztrátově (FFV1) nebo vizuálně bezztrátově (ProRes 422 HQ / DNxHR HQX) — volba podle místa na disku, default FFV1 pro krátké úseky.
2. **Pracovní barevný prostor**: kompozice v 16bit float (half) lineárním světle na GPU; vstupy převedené z jejich skutečného prostoru (BT.709 / BT.2020 PQ/HLG → tone mapping pro HDR záznamy z konzolí; správné limited/full range). Výstup BT.709, limited range, s korektními metadaty (`colour_primaries`, `transfer`, `matrix` = bt709).
3. **Škálování**: Lanczos3 / EWA (mpv-like) pro zmenšování, pro zvětšování nad 100 % volitelný ML upscaler (Real-ESRGAN-like) **jen** pro malé facecam zdroje a pouze pokud nevytváří artefakty (kontrola skóre ostrosti/artefaktů).
4. **Framerate**: konformace VFR → CFR 30 podle skutečných PTS (ne předpokladem); 60 → 30 výběrem snímků (bez blendování, ostré snímky); 24/25 → 30 duplikací snímků se správnou kadencí, optická interpolace jen na vyžádání. Zdroje s 29.97 se mapují na 30 s korekcí synchronizace zvuku (žádný drift).
5. **Banding**: konverze z 16bit na 8bit s **dither** (ordered/blue-noise), na gradientech (tmavé pozadí, neonové glow!) volitelná jemná zrnitost 1–2 % před kódováním; x264 `aq-mode 3` podporuje tmavé gradienty.
6. **Ostrost**: žádné přeostřování; jemné doostření (unsharp ≤ 0.3) jen po zvětšení.
7. **Grafika a text** se renderují vektorově přímo v cílovém rozlišení (ne škálovaná bitmapa), s antialiasingem a premultiplied alfa.

**Finální kódování (doporučení):**
```
libx264 -preset slow -profile:v high -level 4.2 -pix_fmt yuv420p
  -crf 14 -maxrate 40M -bufsize 80M         # YouTube re-kóduje; vysoký upload bitrate = méně artefaktů po re-kódování
  -x264-params "aq-mode=3:aq-strength=0.8:psy-rd=1.0,0.15:deblock=-1,-1:keyint=60:min-keyint=30:bframes=3:ref=4"
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv
  -movflags +faststart -r 30
```
- **Kompromis rychlost/kvalita:** x264 `slow` na 8jádrovém CPU ~0.8–1.5× realtime pro 1080p30. Alternativa **NVENC (preset p7, tune hq, rc vbr, cq 17, spatial+temporal AQ, b_ref_mode middle)** je 4–8× rychlejší s mírně horší efektivitou; při vysokém bitrate (25–40 Mbps) je rozdíl na YouTube po re-kódování prakticky neviditelný. **Doporučení:** default = NVENC/QSV/AMF při dostupnosti GPU s vysokým bitrate, volba „Max quality“ = x264 slow. Obojí splňuje požadavek H.264 High.

**Color grading pipeline:**
1. Technická normalizace (expozice, white balance — auto, s limity, aby se nezničila záměrná atmosféra).
2. **Shot matching** mezi kamerami/zdroji (color transfer v Lab s ochranou pleti).
3. **Look z referencí**: odhad 3D LUT (33³) z distribucí barev reprezentativních snímků referencí vs. footage (regularizovaný optimal transport), aplikovaný se **sílou 30–60 %** — nikdy 100 %, reference mají jiné světlo.
4. **Ochrana pleti**: maska tónů pleti (skin line na vektorskopu ±10°) — look na pleť působí max. 40 %.
5. Cyberpunk akcenty **pouze** v grafice, textech, přechodech a dělicích liniích — ne v pleti a ne jako plošný teal-orange/magenta filtr. Herní záznam se barevně neupravuje (kromě HDR→SDR a mírného kontrastu), protože hra má vlastní záměrnou barevnost.
6. Kontrola gamutu a „legal range“ (žádné clippované světla vzniklé gradingem; soft-clip v horních 3 %).

### 5.2 Zvuk — dynamika a čistota

**Interní formát:** 48 kHz, 32bit float, všechny operace v plovoucí čárce, žádné mezikódování.

**Řetězec pro dialog (per mluvčí/mikrofon):**
1. HPF 70–90 Hz (podle hlasu), odstranění DC.
2. Denoise (DeepFilterNet 3 nebo RNNoise; síla adaptivní podle SNR, max. tak, aby nevznikaly „podvodní“ artefakty — kontrola metrikou DNSMOS).
3. De-reverb volitelně (jen u výrazně dozvučných nahrávek).
4. EQ: korekce rezonancí (automatická detekce úzkých špiček), jemný presence boost 2–5 kHz dle potřeby.
5. De-esser (5–9 kHz, dynamický).
6. Komprese: 2 stupně (leveler pomalý + rychlý kompresor 3:1, attack 5–10 ms, release 60–120 ms) → konzistentní hlasitost i při křiku.
7. **Křik a clipping ve zdroji**: detekce clippingu (ploché vrcholy) → declipping (ML/spline rekonstrukce); pokud nelze opravit, úsek se označí v QC jako „zdrojová vada“.
8. Herní zvuk (oddělená stopa) → vlastní bus s mírnou kompresí a EQ zářezem v oblasti řeči (1–4 kHz) během dialogu.

**Ducking hudby:**
- Sidechain z VAD dialogu (lookahead 50–80 ms — offline to jde přesně), hloubka dle DNA (typicky 8–14 dB), attack 80–150 ms, release 300–600 ms, hold 200 ms mezi slovy, aby hudba „nepumpovala“ mezi slovy.
- **Spektrální ducking** navíc: dynamický EQ −3 až −6 dB v pásmu 1–4 kHz hudby jen při řeči → hudba může zůstat hlasitější a stále nepřekáží.
- V pauzách bez řeči hudba „vystoupí“ na plnou úroveň pouze pokud pauza > 1.5 s.

**SFX:** normalizace všech SFX z packu na referenční loudness (pre-analýza LUFS/peak), pak relativní úrovně dle kategorie (3.4 E6). Transienty impaktů nepodléhají master kompresi příliš (paralelní bus).

**Master:**
- Bus kompresor jemně (1.5–2:1, −2 dB GR max).
- **True-peak limiter** (oversampling 4×) se stropem −1.0 dBTP.
- Cíl loudness **−14 LUFS integrated** (YouTube normalizace) ± 0.5 LU; LRA hlídaná (dialog 4–8 LU, celý mix ≤ 12 LU).
- Mono kompatibilita (korelace, kontrola zrušení fází u stereo assetů).
- Kódování: AAC-LC 48 kHz stereo **320 kbps** (FFmpeg nativní AAC nebo libfdk_aac, pokud ho licence distribuce dovolí — pak preferovat FDK kvůli kvalitě). Kontrola, že dekódovaný AAC nemá true-peak > −1 dBTP (kodek může přidat inter-sample špičky — proto rezerva 1 dB).

**Bez kliků a děr:** crossfade 5–12 ms na každém střihu, room tone pod mezerami, fade-in/out 10–30 ms na začátcích a koncích assetů bez vlastních náběhů.

---

## 6. Rychlost a práce na slabším hardware

### 6.1 Architektonická rozhodnutí

1. **Dekódování jednou, analýza na proxy.** Všechny analytické modely pracují na proxy (540p) a podvzorkovaném videu (2–10 fps); plné rozlišení se čte jen při finálním renderu a pro lokální úlohy vyžadující detail (OCR malého HUD textu → výřez v plném rozlišení).
2. **Hardwarové dekódování** (NVDEC / Intel QSV / AMD AMF / D3D11VA) pro proxy i render.
3. **Kaskáda modelů:** levný detektor rozhoduje, kde spustit drahý model (Vlna 1 → 2 → 3). Úspora typicky 60–70 % výpočtu.
4. **ONNX Runtime** s DirectML/CUDA/OpenVINO/CoreML backendy, INT8/FP16 kvantizace pro detekční modely; dávkování snímků (batch 16–64).
5. **Content-addressed cache**: klíč = hash(vstup, verze modelu, parametry). Opakované spuštění, změna referencí nebo nová verze stylu nepřepočítává analýzu footage.
6. **Inkrementální přepočet** díky event sourcingu: změna v úseku → přepočet jen závislých operací a jen dotčených úseků renderu.
7. **Pipeline paralelismus**: CPU (dekódování, audio DSP), GPU (vize, ASR), síť (cloud LLM, stahování referencí) běží souběžně; orchestrátor drží GPU vytížené a hlídá VRAM (modely se načítají/uvolňují dle fronty).
8. **Render**: GPU kompozice (wgpu) → hardwarový nebo x264 encoder; segmentovaný render po kapitolách v paralelních procesech je **zakázán u x264** (zhoršuje rate control na hranicích) — místo toho jeden encoder a GPU kompozice napřed (pipelining).

### 6.2 Progressive processing a prioritizace

- **Priorita úloh** = (fáze, potřeba pro další checkpoint, interest heatmapa). Úseky s vysokým skóre z Vlny 1 se zpracovávají ve Vlně 2 jako první → Paper Edit může začít dřív, než je analyzováno 100 % materiálu (začne při pokrytí ~80 % odhadované „hodnoty“ materiálu; zbytek se doplní a plán se případně aktualizuje s upozorněním).
- **Náhled před finálem**: Rough cut je přehratelný okamžitě (proxy, real-time kompozice).
- **Dlouhé projekty (> 4 h footage)**: Vlna 2 se omezí na top 25 % času; uživatel může v S5 ručně „posvítit“ na úseky, které chce analyzovat detailně.

### 6.3 Profily hardware

| Profil | Příklad | Strategie |
|---|---|---|
| **Performance** | RTX 4060 Laptop 8 GB, 32 GB RAM, 8C CPU | vše lokálně kromě LLM plánování (cloud), NVENC |
| **Balanced** | iGPU (Intel Arc/Radeon 780M), 16–32 GB RAM | ASR a vize přes OpenVINO/DirectML, menší modely (whisper turbo int8), QSV/AMF encoder |
| **Low** | 16 GB RAM bez GPU akcelerace | volitelný cloud offload pro ASR (se souhlasem), nižší hustota vzorkování, x264 `medium`; čas 2–3× delší |
| **Offline** | bez internetu | lokální LLM (7–14B kvantizovaný) pro plánování — **výrazně nižší kvalita struktury a humoru, UI to musí otevřeně říct** |

### 6.4 Časový rozpočet — referenční projekt

*Vstup: 2 h footage (facecam 1080p60 + gameplay 1440p60, oddělené soubory), 4 reference à 15 min, výstup ~18 min. HW: profil Performance. Odhady k ověření benchmarkem v MVP.*

| Fáze | Odhad |
|---|---|
| Ingest + proxy (HW dekódování, 2 zdroje) | 12–20 min |
| Stažení + analýza referencí (paralelně s ingestem) | 15–25 min (skryto) |
| ASR + alignment + diarizace (2 h audio) | 8–15 min |
| Vlna 1 vize/audio | 10–15 min |
| Vlna 2 (top 35 %) + VLM popisy | 15–30 min |
| Paper edit (LLM) | 2–5 min |
| Rough cut + layout | 3–8 min |
| Polish (FX, text, SFX, hudba, barva, mix) | 10–20 min |
| QC + critic + opravy (vč. náhledového renderu) | 10–20 min |
| Finální render (NVENC / x264 slow) | 6–10 min / 15–30 min |
| **Celkem** | **≈ 1.5–3 h** (bez času uživatele na checkpointech) |

---

## 7. Doporučený technický stack

| Vrstva | Technologie | Zdůvodnění |
|---|---|---|
| Desktop shell | **Tauri 2** (Rust) | malá režie oproti Electronu, nativní přístup k souborům a procesům, Windows/macOS |
| UI | **React + TypeScript**, Zustand/Jotai, **WebGPU/WebGL** pro timeline a waveformy, Framer Motion pro mikroanimace | rychlý vývoj, bohaté UI; timeline musí být kreslena na GPU (tisíce prvků) |
| Orchestrátor, project store, render | **Rust** (tokio), **SQLite** (rusqlite), **wgpu** compositor | výkon, bezpečná paralelizace, GPU kompozice nezávislá na platformě |
| Media I/O | **FFmpeg (libav*)** přes `ffmpeg-next`; ffprobe | standard, HW dekódování/kódování, všechny kodeky |
| Timeline formát | **OpenTimelineIO** (superset vlastní metadata) | interoperabilita: export do Premiere (XML), Resolve (FCPXML/OTIO) |
| ML runtime | **Python sidecar** (PyTorch pro vývoj) → produkčně **ONNX Runtime** (CUDA/DirectML/OpenVINO/CoreML) | flexibilita výzkumu + výkon a přenositelnost v produkci |
| IPC | gRPC nebo msgpack přes lokální socket mezi Rust a Python | typované zprávy, streaming událostí |
| ASR | faster-whisper (CTranslate2) large-v3-turbo + WhisperX alignment, pyannote diarizace | nejlepší poměr kvalita/rychlost, word-level časy |
| Audio | Demucs (separace), beat_this/madmom (beat tracking), PANNs/BEATs (tagging), CLAP (sémantika SFX), emotion2vec, DeepFilterNet, pyloudnorm/libebur128, vlastní DSP v Rustu (`dasp`/`fundsp`) pro mix | |
| Vize | TransNetV2 (střihy), SCRFD/YuNet + ByteTrack (obličeje), FER model, RTMPose, RAFT-small/ NVOF (optický tok), SigLIP (embeddingy), PaddleOCR, RVM/BiRefNet (matting), RIFE (interpolace) | ověřené open modely s ONNX exportem |
| LLM/VLM | **Claude Opus 5.5** (plánování, struktura, humor, kritik), **Claude Haiku 5.5** (hromadné klasifikace segmentů, popisy) přes API; lokální fallback: kvantizovaný open model 7–14B + malý VLM | nejvyšší kvalita narativního úsudku; lokální režim pro soukromí/offline |
| Optimalizace | OR-Tools (CP-SAT/ILP), vlastní Viterbi/DP | deterministické, rychlé, vysvětlitelné |
| Texty a grafika | vlastní renderer (Skia přes `skia-safe` nebo vello) + HarfBuzz shaping, Lottie (`rlottie`/skottie) | kvalitní typografie s diakritikou, vektorový render v cílovém rozlišení |
| Stahování referencí | yt-dlp (lokálně, uživatelská odpovědnost za ToS) | |
| Telemetrie kvality | lokální metriky + volitelné anonymní sdílení korekcí (opt-in) | datová smyčka |

**Alternativa zvážená a zamítnutá:** postavit render přes generování dlouhých FFmpeg filtergraphů. Je to rychlé pro prototyp (a **povoleno v MVP**), ale neškáluje na animované layouty, text s animacemi, motion blur a interaktivní náhled. Od střední verze vlastní wgpu compositor.

---

## 8. AI přístupy a typy modelů

### 8.1 Mapa: pravidla vs. učení

| Úloha | Přístup | Proč |
|---|---|---|
| Detekce střihů, ticha, clippingu, loudness | **deterministický DSP / klasické CV** | přesné, měřitelné |
| Přepis, diarizace, audio události, obličeje, OCR | **naučené (předtrénované) modely** | nelze dělat pravidly |
| Skóre zajímavosti momentu | **naučený scorer** (gradient boosting → později malý transformer nad vícemodálními featury), start s ručními váhami | potřebuje data, ale musí fungovat od 1. dne |
| Sémantika obsahu, vtipy, struktura, hook | **LLM** s pevným JSON schématem + validace pravidly | narativní úsudek je dnes doménou LLM |
| Výběr segmentů a délka | **optimalizace (ILP/DP)** nad skóre z modelů | globálně optimální, vysvětlitelné, rychlé |
| Přesné střihové body | **pravidla** nad word-level časy + prosodií | potřebná snímková přesnost a determinismus |
| Layout (dual) | **Viterbi/DP** nad naučenými/heuristickými prioritami | plynulost + kontrola pravidel |
| Zoomy, SFX, texty — *kde* | **naučený klasifikátor příležitostí** + rozpočty ze Style DNA | |
| Zoomy, SFX, texty — *jak* (parametry) | **pravidla parametrizovaná Style DNA** | konzistence se stylem |
| Výběr hudby a SFX | **embeddingy (CLAP) + ranking** | sémantické hledání |
| Barva | **klasická barevná věda** (color transfer, LUT fit) + ochranná pravidla | ML grading je nepředvídatelný |
| Mix | **DSP pravidla**, ML jen pro denoise/declip | spolehlivost |
| Kritik kvality | **VLM/LLM kritik** + **naučený preference model** (z A/B hodnocení) + pravidlové QC | |

### 8.2 Agentní orchestrace — ano, ale omezená

LLM **nikdy přímo needituje timeline volným textem nebo kódem**. Komunikuje přes **typované operace** (`select_segment`, `set_hook`, `request_emphasis(t, type)`, `flag_issue`), které validuje engine. Důvod: determinismus, opakovatelnost, bezpečnost, a hlavně čitelný decision log.

### 8.3 Učení stylu a datová smyčka

1. **Fáze 0 (bez dat):** ruční váhy + Style DNA parametry. Kvalita = dobře nastavená pravidla.
2. **Fáze 1:** sběr korekcí uživatelů (opt-in): každé `reject`/`pick_alternative` → preference pár. Trénink **preference modelu** (Bradley–Terry / pairwise ranker) pro skóre momentů, příležitostí efektů a layoutu.
3. **Fáze 2:** dataset **raw footage → finální střih** od partnerských editorů (projektové soubory Premiere/Resolve + raw). Z nich se odvodí supervizované labely: co bylo vybráno, kde byly střihy, kde zoomy/SFX/texty. Trénink:
   - *selection model* (P(moment v finálním videu | featury, kontext)),
   - *cut-point model* (přesný in/out vzhledem ke slovům a prosodii),
   - *embellishment model* (typ a čas efektu),
   - *layout policy*.
   Toto je hlavní cesta k úrovni top editora a hlavní investice projektu.
4. **Reference-conditioned modely:** Style DNA jako podmiňující vektor → jeden model, mnoho stylů.

### 8.4 Kalibrace jistoty

Každé rozhodnutí nese jistotu (pravděpodobnost, že ho profesionální editor ponechá). Kalibrace přes isotonic regression na validačních datech z korekcí. Jistota řídí: (a) zobrazení v „Needs eyes“, (b) zda vygenerovat alternativu, (c) zda kritik úsek prověří podrobněji.

### 8.5 Kritik (QC creative)

- Vstup: náhledový render úseku (snímky 2–4 fps + audio featury), přepis, decision log, Style DNA.
- VLM/LLM odpovídá na **konkrétní checklist** (ne „je to dobré?“): Je pointa srozumitelná? Je reakce vidět? Není efekt dřív než pointa? Není mrtvé místo > X s? Je hook do 5 s? Je text čitelný a nezakrývá obličej?
- Nálezy → typované opravné operace → opakovaný průchod (max. 2 iterace na úsek, aby se nezacyklilo).

---

## 9. Fázovaný implementační plán

### 9.1 MVP — „Spolehlivý rough cut + čistý export“

**Rozsah:**
- Ingest (rekurzivní sken, metadata, VFR/HDR detekce), proxy, cache.
- Asset librarian: hudba (BPM, energie, nálada), SFX (CLAP kategorie), fonty; transitiony jen video s alfou.
- Reference: stažení, detekce střihů, ASL, OCR textu (hustota), hudba/SFX hustota (separace), loudness → zjednodušená Style DNA (pacing, text, sfx, music, structure).
- Footage: ASR + alignment + diarizace, VAD, audio tagging (smích/křik), energie, obličeje (řídce), LLM segmentace a scoring.
- Story planner + Paper Edit (Checkpoint A).
- Edit engine: jump cuty na hranicích slov, odstranění pauz/fillerů/retakes, J/L cuty u reakcí, punch-in zoomy (rozpočet z DNA), titulky + emphasis text (1 styl šablony), SFX na přechodech a textech, hudba po sekcích na beat, ducking.
- Dual layout: stavy `GAME_PIP`, `SPLIT_50`, `CAM_FULL`, `GAME_FULL` + Viterbi + tvrdá pravidla 1–4.
- Barva: normalizace + shot matching (bez look LUT).
- Render: FFmpeg filtergraph (povoleno), NVENC/x264, AAC 320 kbps, −14 LUFS, −1 dBTP.
- UI: S1–S9 ve funkční podobě, Live Cut s decision feedem (bez replay), design systém tokenů.
- QC technický (kap. 9.4) + export do FCPXML/Premiere XML.

**Hotovo, když:**
- 10 testovacích projektů (3 typy obsahu) projde end-to-end bez pádu; export splní 100 % technických kontrol.
- Na referenčním HW (6.4) je celkový čas ≤ 3.5 h pro 2 h footage.
- Žádné useknuté slovo (automatická kontrola + ruční audit 200 náhodných střihů: ≤ 1 % vadných).
- Mrtvá místa > 1.0 s (bez dramatického důvodu) v ≤ 1 % délky výstupu.
- Blind test: proti střihu **mid-level freelancera** vyhrává/remizuje NEON CUT v ≥ 35 % párových srovnání (hodnotí cílové publikum + 3 editoři).
- Import do Premiere/Resolve funguje, timeline je editovatelná.

### 9.2 Střední verze — „Dobrý editor se stylem“

**Rozsah navíc:**
- Plná Style DNA (zoomy, shake, speed ramp, timing humoru, barva, layout z referencí), editace v S4.
- Moment Graph s hranami, detekce herních událostí (HUD OCR + audio), kaskáda Vlna 1–3.
- Vlastní wgpu compositor: animované layouty, motion blur, matting overlay, vektorové texty s animacemi, Lottie.
- Všechny dual stavy, smart crop se saliency, anticipace přechodů.
- Hudební drop sync na climax, spektrální ducking, declip, room tone.
- Look LUT z referencí s ochranou pleti.
- Kritik (VLM) + opravná smyčka; kalibrovaná jistota; alternativy u klíčových rozhodnutí.
- Live Cut replay, uživatelské poznámky → operace, propagace overrides.
- Sběr preferenčních dat (opt-in) a první preference model.

**Hotovo, když:**
- Blind test vs. mid-level freelancer: NEON CUT vyhrává/remizuje v ≥ 50 %.
- Style DNA metriky výstupu (ASL, zoom/min, sfx/min, text/min) v toleranci ±20 % od referencí u ≥ 80 % projektů — a zároveň hodnotitelé nehlásí „generický AI look“ u ≥ 80 % videí.
- Dual layout: ≤ 1 zakrytí herní události na 10 min, 0 oříznutých obličejů; editoři hodnotí přepínání ≥ 4/5.
- Uživatel v průměru zasáhne ≤ 15× na 10 min výstupu, aby byl spokojen (měřeno z logu).

### 9.3 Plná verze — „Top editor“

**Rozsah navíc:**
- Modely trénované na datech raw → finální střih (selection, cut-point, embellishment, layout policy), podmíněné Style DNA.
- Pokročilé techniky: match cuty, callbacky/flashbacky, cold open montáže, montáže na hudbu (montage builder), speed ramp s interpolací.
- Personalizace: profil kanálu (učí se z historie projektů a korekcí konkrétního tvůrce).
- Multi-pass „alternativní střihy“ (A/B varianty hooku a struktury s predikcí retence).
- Predikce retence (model natrénovaný na veřejných/partnerských datech retention křivek — pokud budou k dispozici; jinak proxy metriky).
- Plný offline režim s kvalitními lokálními modely (podle vývoje open modelů).

**Hotovo, když:**
- Blind test vs. **top editoři** velkých kanálů (stejné raw): NEON CUT vyhrává/remizuje v ≥ 45 %, a v kategoriích konzistence a absence mrtvých míst statisticky lépe.
- Profesionální editor potřebuje na „finální polish“ výstupu ≤ 20 % času, který by potřeboval na celý střih.
- 0 kritických QC nálezů v 95 % exportů.

### 9.4 Technické QC (automatické, od MVP)

| Kontrola | Kritérium |
|---|---|
| Kontejner/kodeky | MP4, H.264 High, 1920×1080, 30/1 CFR, yuv420p, BT.709 tagy, AAC-LC 48 kHz stereo ≥ 320 kbps |
| A/V sync | drift ≤ 1 snímek v celé délce (cross-korelace s timeline referencí) |
| Loudness | −14 ±0.5 LUFS integrated, TP ≤ −1.0 dBTP, žádný sample clipping |
| Mezery | žádné digitální ticho > 300 ms, pokud není záměr (označené) |
| Obraz | žádné neplánované černé/zamrzlé snímky, žádné prázdné snímky mezi klipy (gap), žádné „flash frames“ (1–2 snímky zbytků) |
| Fotosenzitivita | kontrola blikání (≤ 3 záblesky/s, analogie k Harding test) — glitch efekty! |
| Text | v safe area, čitelná doba, pravopis, nepřekrývá obličej, kontrast vůči pozadí ≥ 4.5:1 |
| Kvalita | VMAF finálu vůči bezeztrátovému mezirenderu vzorku ≥ 95; detekce bandingu (metrika na gradientech) |
| Duplicity | žádný zdrojový úsek dvakrát (kromě označeného teaseru) |
| Licence | seznam použitých assetů (z uživatelského packu) v reportu |

---

## 10. Vyhodnocování kvality výstupu

### 10.1 Metodika

1. **Blind párové srovnání (zlatý standard):** stejný raw materiál, střih NEON CUT vs. střih lidského editora (mid-level a top). Hodnotí (a) 3+ profesionální editoři, (b) 20+ diváků z cílové skupiny kanálu. Otázky: „Které video byste dokoukali?“, „Které působí profesionálněji?“, „Které je vtipnější/napínavější?“. Metrika: win+tie rate s 95% CI.
2. **Rubrika profesionálního editora (1–5) pro každé video:**

| # | Kritérium | Co znamená 5/5 |
|---|---|---|
| 1 | Hook | do 5 s jasný slib/napětí, divák ví proč zůstat |
| 2 | Výběr materiálu | nic zbytečného, nic důležitého nechybí |
| 3 | Rytmus a tempo | dýchá; zrychluje a zpomaluje motivovaně, ne monotónně |
| 4 | Timing humoru | pointy sedí, reakce drženy správně, nic není prozrazeno |
| 5 | Emoční oblouk | eskalace, climax, uspokojivý payoff |
| 6 | Střihová řemesla | čisté jump/J/L cuty, žádné rušivé skoky |
| 7 | Efekty a grafika | motivované, střídmé, ve stylu referencí, prémiové |
| 8 | Sound design a hudba | hudba nese energii, SFX podporují, nic nepřebíjí řeč |
| 9 | Layout (dual) | vždy vidím to podstatné; přepínání neruší |
| 10 | Technická kvalita | čistý obraz i zvuk, konzistentní hlasitost a barva |
| 11 | Stylová věrnost | „tohle by mohl být střih toho kanálu“ |
| 12 | Lidskost | žádný mechanický vzorec, video má „autora“ |

   Cíl plné verze: průměr ≥ 4.3, žádná položka < 3.5.
3. **Objektivní proxy metriky** (automaticky, každý export):
   - podíl mrtvých míst (bez řeči, bez akce, bez hudby) — cíl < 1 %,
   - čas do prvního „payoffu“ hooku,
   - interval pattern interruptů (medián a max),
   - odchylka od Style DNA (ASL, zoom/min, sfx/min, text/min, layout podíly),
   - **entropie efektů** — rozmanitost typů a parametrů (nízká entropie = mechanický vzorec),
   - pravidelnost (autokorelace) rozmístění efektů — vysoká periodicita = red flag „AI look“,
   - podíl rozhodnutí přepsaných uživatelem (míra důvěry).
4. **Reálná data (s povolením tvůrce):** retence a CTR publikovaných videí vs. historický průměr kanálu.

### 10.2 Red flags — výsledek ještě není dost dobrý

**Střih a rytmus**
- Efekty rozmístěné pravidelně („každých 7 s zoom“) — periodicita místo motivace.
- Stejná délka záběrů napříč videem; chybí zpomalení před důležitým momentem.
- Useknutá slova, nádech uprostřed střihu, „cvaknutí“ na střihu.
- Odstraněné *všechny* pauzy včetně dramatických → video „bez dechu“.
- Jump cuty, kde hlava skáče do strany bez maskování.

**Humor a emoce**
- Zoom/SFX/text přijde **před** pointou nebo současně s ní (prozradí ji).
- Reakce useknutá dřív, než ji divák uvidí; nebo naopak držená, dokud smích neodezní.
- Pointa bez setupu, reakce bez příčiny (porušený Moment Graph).
- Climax bez hudební/energetické podpory; payoff chybí nebo je odbytý.

**Efekty, text, zvuk**
- „Všechno najednou“: zoom + shake + text + SFX + meme na jeden moment, opakovaně.
- Stejný whoosh/pop opakovaně slyšitelný.
- Text zakrývá obličej, HUD nebo titulky hry; text zmizí dřív, než se dá přečíst; překlepy.
- Hudba pumpuje mezi slovy, přebíjí řeč, nebo končí uprostřed taktu.
- Kolísající hlasitost mezi segmenty; šum se mění skokově mezi střihy.

**Layout**
- Přepnutí uprostřed věty bez důvodu; „ping-pong“ mezi stavy.
- Facecam zmenšená přesně v okamžiku reakce; hra zakrytá během klíčové akce.
- Oříznutý obličej, kmitající ořez, blikající maska výřezu.

**Obraz**
- Měkký obraz po přílišném zoomu; banding v tmavých gradientech a glow efektech.
- Rozdílná barva stejné kamery v různých částech; oranžová/zelená pleť po gradingu.
- „Neonový filtr“ přes celé video — levný cyberpunk místo prémiového.

**Proces**
- Zdůvodnění rozhodnutí jsou obecná („pro dynamiku“) — znamená, že systém nemá skutečný důvod.
- Uživatel musí opravovat stejný typ chyby opakovaně v jednom projektu — propagace overrides nefunguje.
- Kritik nehlásí nic, ale lidští hodnotitelé ano — kritik je nekalibrovaný.

---

## 11. Otevřené otázky a rozhodnutí k potvrzení

1. **Cloud vs. lokál pro LLM/VLM:** doporučení = cloud default (kvalita), lokální režim jako volba. Potřeba potvrdit postoj k odesílání přepisů a náhledů snímků.
2. **Zdroj referencí:** yt-dlp stahování (uživatelská odpovědnost) vs. pouze lokální soubory. Doporučení: obojí, s jasným upozorněním.
3. **Jazyky:** CZ + EN v MVP (ASR, pravopis, LLM prompty pro humor); další jazyky později.
4. **Datová strategie pro plnou verzi:** získání párů raw → finální střih od partnerských editorů — bez nich je cíl „top editor“ nedosažitelný. Je potřeba zahájit souběžně s MVP.
5. **Distribuce a licence kodeků:** libfdk_aac a x264 (GPL) mají licenční dopady na distribuci aplikace — rozhodnout model distribuce (GPL build vs. komerční licence x264, FFmpeg nativní AAC).
6. **Formát „dual layout“:** potvrdit, že výstup je vždy 1920×1080 a „2× širší“ označuje kompozici dvou polovin (případně širokoúhlý zdroj typu B v kap. 4.1).

---

## Příloha A — Klíčové parametry (výchozí hodnoty, přepisované Style DNA)

| Parametr | Default |
|---|---|
| Ponechaná pauza mezi větami | 150–250 ms |
| Handle kolem slova | 40–120 ms |
| Audio crossfade na střihu | 8 ms |
| J/L cut offset | 4–12 snímků |
| Pauza před pointou | 120 ms |
| Držení reakce | 900 ms |
| Zoom punch-in | 108–125 %, náběh 3–5 snímků |
| Max. zoom 1080p zdroje | 115 % |
| Min. doba textu | max(0.6 s, 0.25 s/slovo + 0.3 s) |
| Safe area | 6 % |
| SFX vs. dialog | −6 až −14 LU |
| Hudba vs. dialog | −12 až −16 LU (po duckingu) |
| Ducking | 8–14 dB, attack 100 ms, release 450 ms, hold 200 ms |
| Min. setrvání layoutu | 1.8 s |
| Animace layoutu | 8 snímků |
| Loudness / true peak | −14 LUFS / −1.0 dBTP |
| Video | H.264 High, 1920×1080, 30 fps CFR, CRF 14 / NVENC CQ 17, max 40 Mbps |
| Audio | AAC-LC 48 kHz stereo 320 kbps |
