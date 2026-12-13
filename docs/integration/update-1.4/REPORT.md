# CampusFlow AI Update 1.4 — Závěrečná zpráva

**Klasifikace vydání: READY_WITH_LIMITATIONS**

## 1. Přehled provedených změn

Aktualizace **Update 1.4** vychází z ověřeného stavu Update 1.3 (`7d53d6b`) na samostatné větvi `update/1.4-simple-ux` (lokální `main` i `update/1.3-conflict-resolution` zůstaly nedotčeny na `7d53d6b`). Řeší tři hlavní cíle operátora při úplném zachování funkcionality verzí 1.1–1.3 a všech tvrdých omezení H01–H11:

1. **Automatické hledání volných termínů před zásahem člověka (`LAST_CHANCE_SEARCH`):**
   - Do runtime `H68_ACTIVE` ([engine.py](file:///Users/xmatonoh/campus-flow-ai/src/campusflow/phase6_8/engine.py)) byla přidána omezená dvoufázová deterministická obnova před `HUMAN_HANDOFF` (při respektování `fallback=False`, zámků, chráněných rezervací, veta, `peer_preferences` a přesného souhlasu vlastníků):
     - **Fáze `FREE_SLOT`:** prohledává plné tvrdě přípustné domény (čas × oprávněné učebny) zbývajících událostí nad aktuální deskou, ignoruje reverzibilní zúžení (`EARLY`) i měkké preference (`Teacher.preferred_periods`) a při nalezení legálního umístění zaznamenává přesné odchylky od preferencí (`preference_deviations`).
     - **Fáze `CONFLICT_CLOSURE`:** pro nadále neumístěné události hledá blokující pohyblivé události v oprávněných učebnách (v časových blocích bez kolize učitele/studentů) a provádí omezené koaliční přesuny (max. 3 vlastníci, max. 12 událostí, max. 12 sond za průchod, cíl `MIN_DISRUPTION`).
   - Rezervace rozpočtu v rámci jediného globálního limitu (`_last_chance_reserve`, výchozí `RunOptions.operations = 96` v povoleném intervalu `1..128`), deduplikace přes `probe_history` a `last_chance_seen` (stejné hledání se neopakuje; `UNKNOWN` se odlišuje od `INFEASIBLE`), oddělená atribuce (`source="DETERMINISTIC"`, `last_chance_commits` oddělené od `llm_consumed`).
   - Do `LEGACY_READ_SOURCES` v [service.py](file:///Users/xmatonoh/campus-flow-ai/src/campusflow/phase6_8/service.py) byl doplněn hash Update 1.3 (`2b650c32dde294c83c7301423ca62e4f4fcbb812007d371ea135de21a32cf8f3`) pro zachování čitelnosti starších checkpointů.

2. **Jednoduchá rozhodnutí člověka bez textového potvrzování a skutečné pokračování po vynechání:**
   - V [contracts.py](file:///Users/xmatonoh/campus-flow-ai/src/campusflow/http_backend/contracts.py) bylo odstraněno povinné vyplnění textového důvodu pro `EXCLUDE_FOR_MANUAL_WORK`: auditní záznam používá strukturovaný kód (`reason_code="HUMAN_DEFER_UNRESOLVED_EVENT"`) a volitelný volný text (`reason=""`). Server nadále vynucuje roli `decision_maker`, `confirmed=true`, přesný `board_hash`, `expected_seq`, `expected_revision`, `reference_id`, `event_ids`, souhlasy dotčených stran i idempotenci.
   - V [service.py](file:///Users/xmatonoh/campus-flow-ai/src/campusflow/phase6_8/service.py) a [casework.py](file:///Users/xmatonoh/campus-flow-ai/src/campusflow/phase6_8/casework.py) vytváří vynechání způsobilé události/sekce navázaného potomka při neměnném zachování rodiče, jeho rozvrhu i exportu. Pokud zbývají další nepřiřazené aktivní události, potomek **skutečně pokračuje v plánování** z ponechaných platných přiřazení se sdíleným kumulativním rozpočtem (`initial_operations`, `initial_calls`, `initial_elapsed` — bez obcházení limitů). Podporuje řetězené vynechání dalších konfliktů, udržuje kumulativní `deferred_events` a `deferral_history`, zachovává původní jmenovatel (`original_complete: false`) a do exportu přidává `deferred-events.json` i samostatnou nezávislou validaci ponechaného rozsahu (`retained_scope_validation`).

3. **Zjednodušení celého českého uživatelského rozhraní (před / po):**
   - **Před (1.3):** Při vynechání musel uživatel vybrat rozsah, napsat povinný textový důvod, zaškrtnout potvrzení revize a kliknout na samostatné tlačítko; na monitoru se objevovaly syrové kódy (`OWNER_STRATEGY`, `CASE_PENDING`) a prázdné placeholdery `nedostupné`; v Nastavení byla dlouhá stránka všech 5 poskytovatelů s textovým polem; v Analytice se u chybějících tokenů zobrazovalo `[object Object]`.
   - **Po (1.4):** Přirozená navigace (`Datasety → Nastavení → Plánování → Rozvrh → Výsledek → Historie → Přehled`); jednoznačná přihlašovací obrazovka; import ZIP na prvním místě a příprava z PDF/prohlížeč entit ve sbalitelných sekcích; v Nastavení výběrový seznam všech nainstalovaných modelů Ollama (`<select>`) s okamžitým testem a sbalenými pokročilými rolemi i externími poskytovateli; v Plánování předvybraný režim, přehled uloženého modelu a hlavní tlačítko `Spustit plánování`; v Průběhu počeštěná časová osa bez prázdných placeholderů a banner pro automatickou `last-chance` fázi; v Konfliktu max. 3 kontextové akce (`Použít doporučené řešení`, `Vynechat a pokračovat`, `Zkusit znovu`), jediný krátký dialog bez psaní a automatické přesměrování na potomka; ve Výsledku jasné rozlišení úplného vs. upraveného rozsahu a opravená Analytika bez `[object Object]`.

## 2. Tabulka tvrdých a měkkých omezení ověřená ze zdrojového kódu

| Pole / pravidlo | Druh | Zdroj | Chování v `LAST_CHANCE_SEARCH` |
| --- | --- | --- | --- |
| H01 úplnost / platná ID / jedinečnost | Tvrdé | `phase6_4/checker.py` | Striktně zachováno |
| H02 `Section.allowed_room_ids` a `room_type` | Tvrdé | `phase6_4/solver.py`, `checker.py` | Striktně zachováno |
| H03 `Room.capacity >= len(students)` | Tvrdé | `phase6_4/solver.py`, `checker.py` | Striktně zachováno |
| H04 vybavení (`pc`, `chemistry`, `electro`, `isolated_circuit`) | Tvrdé | `phase6_4/solver.py`, `checker.py` | Striktně zachováno |
| H05 / H06 / H07 kolize učebny, učitele, studenta | Tvrdé | `phase6_4/solver.py`, `checker.py` | Striktně zachováno |
| H08 explicitní `unavailable_slots` (učebna, učitel, student) | Tvrdé | `phase6_4/solver.py`, `checker.py` | Striktně zachováno |
| H09 `Course.distinct_days` v rámci sekce | Tvrdé | `phase6_4/solver.py`, `checker.py` | Striktně zachováno |
| H10 směrované přesuny mezi budovami ve stejný den | Tvrdé | `phase6_4/solver.py`, `checker.py` | Striktně zachováno |
| H11 `problem.locks`, `protected`, `HostPolicy` souhlasy, veto, `peer_preferences` | Tvrdé | `phase6_4/planning.py`, `phase6_5/policy.py`, `phase6_8/interactive.py` | Striktně zachováno |
| `Teacher.preferred_periods` | Měkké | `phase6_4/domain.py`, `solver.py`, `planning.py` | Může být uvolněno pro splnitelnost; odchylky zaznamenány |
| `Runtime.early_slots` (strategie `EARLY`) | Měkké (reverzibilní zúžení) | `phase6_8/engine.py` | Uvolněno na plnou tvrdě přípustnou doménu; odchylky zaznamenány |
| Kvalitativní potenciál (prostoj, přesuny, preference) | Měkké (účelová funkce) | `phase6_4/planning.py`, `phase6_8/quality.py` | Optimalizováno po dosažení splnitelnosti |

## 3. Skutečné naměřené výsledky

| Scénář | Model | Výsledek | Validace a atribuce |
| --- | --- | --- | --- |
| **MENDELU LARGE** (`ed857063...`, 268 událostí) — živý prohlížeč | Ollama `qwen3.5:4b` (teplota `0.01`, `local_only`) | **`268/268`**, `DONE`, `FEASIBLE`, `0` konfliktů, 92 operací (46 s) | `PRODUCT_HYBRID_COMPLETE`, `valid=true`, `complete=true`, `0` tvrdých porušení; `20` rozhodnutí LLM (19/19 vlastníků), `24` modelově vedených kroků kvality, `5` deterministických `LAST_CHANCE_SEARCH` zápisů (+6 událostí, 2 mimo `preferred_periods`, 2 přesuny), `0` fallbacků. Export ZIP `3 439 B`, SHA-256 `393d20ad...`, CRC OK. |
| **SMALL demo** (`5b3b4b3a...`, 54 událostí) — živý lokální běh | Ollama `qwen3.5:4b` | **`54/54`**, `DONE` (12 s) | `PRODUCT_HYBRID_COMPLETE`, `valid=true`, `complete=true`, `5` rozhodnutí LLM, `0` fallbacků. Export CRC OK. |
| **Syntetický konflikt** (`SYN:UPDATE14:CONFLICT-DEMO`, 5 událostí) — živý prohlížeč | Ollama `qwen3.5:4b` | Rodič `4/5` (`HUMAN_HANDOFF`) → vynechání `event:Algoritmy:1` → potomek **`4/4` v upraveném rozsahu (`4/5` původně, `1` vynechaná)** | Nezávislá kontrola upraveného rozsahu: `valid=true`, `0` tvrdých porušení (H02–H11); úplnost původního katalogu: `false`; `deferred-events.json` v exportu (`3 431 B`, SHA-256 `506e6a2f...`, CRC OK). |
| **Vícekonfliktní pokračování** (`tests/test_update14.py`) | Regresní test API | Rodič `2/5` → vynechání `A_IMP1` → potomek pokračuje a naplánuje `C_SCHED` (`3/5`) → vynechání `B_IMP2` → vnuk **`3/3` v upraveném rozsahu (`3/5` původně, `2` vynechané)** | Ověřen skutečný běh pokračování, neměnnost rodiče, řetězené vynechání, přežití restartu, odmítnutí neautorizované role (`403`) i zastaralého hashe (`409`). |

## 4. Akceptační brány (U01–U10)

| Brána | Stav | Doklad |
| --- | --- | --- |
| U01 Zachování baseline a bezpečná integrace | **PASS** | Větev `update/1.4-simple-ux` nad `7d53d6b`, zachovány `main`, `update/1.3-conflict-resolution`, `LEGACY_READ_SOURCES` rozšířen, bez zásahu do uživatelského serveru `:5173`. |
| U02 Automatická `LAST_CHANCE_SEARCH` před `HUMAN_HANDOFF` | **PASS** | Dvě fáze (`FREE_SLOT` + `CONFLICT_CLOSURE`), všechny tvrdé podmínky H01–H11 a veto zachovány; MENDELU LARGE `262 → 268/268`, preference deviations zaznamenány, regrese v `tests/test_update14.py`. |
| U03 Bez opakovaných smyček, rezervace rozpočtu a perzistence | **PASS** | `_last_chance_reserve`, deduplikace přes `probe_history`/`last_chance_seen`, `UNKNOWN` odděleno od `INFEASIBLE`, `RECOVERY_ROUND_AUTHORIZATION_REQUIRED` zachováno, testy restartu prošly. |
| U04 Jednoduchá klikací rozhodnutí bez textového potvrzování | **PASS** | `reason_code="HUMAN_DEFER_UNRESOLVED_EVENT"` + volitelný `reason=""`, krátký dialog v `RecoveryCase.tsx`, serverové kontroly role/hash/revize/idempotence nedotčeny. |
| U05 Skutečné pokračování po vynechání a neměnný rodič | **PASS** | Navázaný potomek plánuje zbývající aktivní události s kumulativním rozpočtem, rodič a jeho export beze změny, původní jmenovatel a `original_complete=false` zachovány, `deferred-events.json` + `retained_scope_validation`. |
| U06 Zachování arbitráže, pokročilých detailů a reálného nastavení poskytovatelů | **PASS** | Poradní panel, `Podrobnosti`, 5 poskytovatelů, write-only klíče, PDF příprava a živý výběr Ollama modelů plně funkční. |
| U07 Build, regresní testy, živé SMALL a LARGE | **PASS** | Backend/engine `129 passed, 8 skipped`, Format Prepper `49 passed`, UI `33 passed`, Vite build OK, živé SMALL `54/54` a živé LARGE `268/268` na lokální Ollama `qwen3.5:4b`. |
| U08 Reálný průchod v prohlížeči a vynechání konfliktu | **PASS** | Kompletní průchod v headless Google Chrome (CDP) na izolovaném serveru `:15241`/`:18141` — přihlášení, LARGE import, lokální souhlas, výběr a uložení Ollama modelu, běh, last-chance, výsledek, rozvrh, export + samostatná syntetická demonstrace `Vynechat a pokračovat`. |
| U09 Číslované snímky obrazovky, český komentář a ověřený archiv | **PASS** | 17 vizuálně zkontrolovaných snímků (`01-login.png`–`17-synth-timetable.png`), `WALKTHROUGH.md` s relativními odkazy a samostatný ověřený archiv `campusflow-update-1.4-walkthrough.zip`. |
| U10 Soukromí, autorizace, nezávislá validace, Git a integrita důkazů | **PASS** | Žádná data neodeslána externím poskytovatelům, žádný ZIP ani token necommitnut do Gitu, ověřené SHA-256 a CRC všech archivů, sken tajemství čistý. |

## 5. Zbývající omezení a pokyny pro nasazení

- **Důvod klasifikace `READY_WITH_LIMITATIONS`:**
  1. Lokální simulace používá experimentální politiku souhlasů (`phase65-local-research-simulation`); pro ostré univerzitní nasazení je třeba reálný institucionální workflow souhlasů.
  2. Protože původní uživatelův Vite preview server (`PID 43441` na portu `5173`) běžel po celou dobu úlohy, nebyl lokální `main` posunut ani nebyla zastavena žádná cizí služba.
- **Bezpečné nasazení (až operátor zastaví původní server na `:8000` / `:5173`):**
  1. `git checkout main && git merge --ff-only update/1.4-simple-ux`
  2. `bash setup.sh`
  3. `bash start.sh` (pro spuštění paralelní instance na jiných portech použijte `CAMPUSFLOW_BYPASS_LOCK=1`).
  4. Nový běh nad datasetem MENDELU LARGE spustí již novou verzi s automatickou fází `LAST_CHANCE_SEARCH`; původní běhy z verze 1.3 zůstávají čitelné jen pro čtení.

Další podrobnosti viz [TEST-RESULTS.md](TEST-RESULTS.md), [QUICKSTART.md](QUICKSTART.md), [PROGRESS.md](PROGRESS.md) a ilustrovaný průchod [walkthrough/WALKTHROUGH.md](walkthrough/WALKTHROUGH.md).
