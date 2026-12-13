# CampusFlow AI — UI Review 1

## 0. Metadata a rozsah

| Položka | Hodnota |
|---|---|
| **Datum auditu** | 2026-12-12 |
| **Workspace (relativně)** | `.` (podstrom aplikace: `ui/`; fyzická cesta ověřena `pwd -P`, bez symlinků) |
| **Git větev a HEAD** | větev `ui`, commit `c10a8e889f9a6b0b83b63e2836514a41dc9c0210` (`Add UI README`) |
| **Vstupní stav (`git status --short`)** | `?? ui-review-prompt.md` (čistý strom sledovaných souborů; `report-ui-1.md` neexistoval) |
| **Koncový stav (`git status --short`)** | ověřen po zápisu reportu; žádné změny zdrojových souborů, závislostí ani konfigurace (viz sekce 11) |
| **Kontrolní SHA-256 otisky (začátek = před zápisem)** | `README.md`: `5952d66ef6ad...`, `ui/package.json`: `3aeb973952ae...`, `ui/src/App.tsx`: `b3bfece5235f...`, `ui/src/store.ts`: `38aea347d1b9...`, `ui/src/api/index.ts`: `b18d78abe556...`, `ui/src/api/types.ts`: `a37970dd7ae3...` (beze změny během auditu) |
| **Souběžné změny jiné instance** | Žádné nezaznamenány ve workspace během auditu |
| **Skutečný technologický stack** | React `19.3.1`, React DOM `19.3.1`, TypeScript `7.0.2` (`strict: true`), Vite `8.4.2` (`@vitejs/plugin-react` `6.3.1`), Vitest `5.1.2`, `@phosphor-icons/react` `2.1.10`, čisté CSS s custom properties (`ui/src/styles.css`, bez UI frameworku), vlastní hash router (`App.tsx`) a `useSyncExternalStore` (`store.ts`), vlastní typovaná čeština (`ui/src/i18n/cs/`), in-browser mock adaptér nad `sessionStorage` (`ui/src/api/mock/`) |
| **Požadovaný / ověřený model a effort** | Požadováno: `gemini-4-neon-high`, `reasoning_effort: high`. Ověřeno v session nastavení: Gemini 4 Neon (High); přesná interní konfigurace effortu platformy mimo UI nastavení není přímo čitelná (`UNKNOWN` pro nízkou úroveň runtime parametrů) |
| **Požadovaná / ověřená temperature** | Požadováno: `0.01`. Ověřeno: `UNSUPPORTED_OR_UNVERIFIED` (session neposkytuje podporovaný lokální runtime parametr pro nastavení ani čtení sampling temperature; prompt sám teplotu nemění) |
| **Režim auditu** | `read_only_audit` — **výhradně statická analýza zdrojového kódu a dokumentace** |
| **Omezení a neprovedené kroky** | `ui/node_modules` ve workspace **neexistuje** a v prostředí nejsou globálně dostupné `tsc`, `vite`, `vitest`, `eslint` ani `playwright`. Protože instalace závislostí a síťová volání jsou pravidly auditu zakázány, nebyl proveden build, typecheck, spuštění testů ani vizuální/dynamický test v prohlížeči. Reálný backend a hlavní plánovací jádro nejsou v této větvi přítomny ani připojeny. |

### Dostupnost dokumentů a zdrojů pravdy ve workspace

| Dokument / artefakt | Stav ve workspace | Poznámka |
|---|---|---|
| `README.md` | Přítomen (1 řádek: `# campus-flow-ai`) | Neobsahuje specifikaci |
| `ui/README.md` | Přítomen (127 řádků) | Popisuje implementaci podle `CampusFlowAI_UI_SPEC_v1.0.md` (UI 1.0), mapuje mock vs. budoucí backend, uvádí otevřené předpoklady a mapu AC01–AC11 |
| `ui/package.json`, `ui/package-lock.json`, `ui/tsconfig.json`, `ui/vite.config.ts`, `ui/index.html` | Přítomny | Kompletní manifest UI aplikace (lockfile v3), ale `ui/node_modules` chybí |
| `ui/src/**` (31 zdrojových a testovacích souborů) | Přítomny | Kompletně přečteny všechny soubory |
| `AGENTS.md`, `GEMINI.md`, `UI_REQUIREMENTS.md` | **Chybí** | Neexistují ve workspace |
| `CampusFlowAI_UI_SPEC_v1.0.md` | **Chybí** | Odkazována v `ui/README.md:3`, ale není ve workspace |
| `CampusFlowAI_DATASET_FORMAT_v1.0.md` | **Chybí** | `ui/README.md:100` výslovně uvádí, že nebyla dostupná ani během vývoje UI |
| `CampusFlow_AI_final.md`, `final.md`, `planner-prompt.md`, phase 6+, provider registry, backend kód | **Chybí** | V repozitáři existují vzdálené větve (`origin/engine`, `origin/format-prepper`, `origin/main`), ale v auditovaném pracovním stromu větve `ui` nejsou přítomny (a přepínání větví je zakázáno) |

---

## 1. Executive summary

### Verdikty

- **Verdikt pro původní MVP / UI 1.0 prototyp: PARTIALLY READY (funkční čistý frontend prototyp nad mockem, NENÍ připraveno pro produkční/reálné použití).**
  Současná implementace ve větvi `ui` je po řemeslné stránce velmi disciplinovaný, čitelný a koncepčně promyšlený **mock prototyp** pěti obrazovek (`ImportScreen`, `ConfigScreen`, `MonitorScreen`, `CaseScreen`, `ResultScreen`) podle nedodané specifikace UI 1.0. Výborně odděluje prezentační vrstvu od autoritativního jádra, poctivě odlišuje mock/demo režim, neznámé hodnoty (`nedostupné`), návrhy od potvrzených transakcí i nezávislou validaci od stavu solveru. **Zásadní blokátory MVP však přetrvávají:** neexistuje žádný HTTP/SSE adaptér na reálný backend (`UI-001`), chybí CSV export (`UI-005`), chybí plnohodnotný přehled rozdílů rozvrhu (diff, `UI-012`), existuje přímý specifikační rozpor ohledně AI/NL vstupu nedostupnosti předmětu či učebny (`UI-011`) a nebylo možné spustit build ani testy kvůli chybějícím `node_modules` (`UI-015`).
- **Verdikt pro konsolidovanou cílovou vizi (12. 12. 2026, A01–K05): NOT READY (značné funkční i integrační mezery).**
  Proti konsolidovanému checklistu chybí celé produktové oblasti: kompletní správa LLM providerů, klíčů, modelů, kvót a rozpočtu (`J01–J05`, `UI-009`), Dashboard (`B01–B02`), samostatná editační obrazovka Timetable s ručním návrhem přesunu a zámky (`D04–D05`), AI asistent v kontextu rozvrhu (`E01–E03`), Analytics (`I02`), Experiments (`I03`), plnohodnotná History (`I04`) i pokročilá konfigurace plánovače a měkkých vah (`F02–F03`).

### Nejsilnější oblasti současného UI

1. **Disciplinovaná doménová sémantika a poctivost stavů:** UI nikdy nenahrazuje chybějící backendová čísla nulou (`val()` -> `nedostupné` v `ui/src/components/ui.tsx:20-21`), nepřivlastňuje si validitu bez nezávislého přehrání (`ResultScreen.tsx:249-250` dokonce degraduje chybný backendový `VALID_COMPLETE` na `UNKNOWN`), rozlišuje `PROPOSAL_PUBLISHED` od `TRANSACTION_COMMITTED` (`reducer.ts:39-55`) a jasně označuje `DEMO / MOCK`.
2. **Propracovaný flow eskalace a lidského rozhodnutí (`CaseScreen.tsx`):** Dossier rozlišuje ověřená/neověřená fakta a argumenty stran, uvádí neznámé údaje, historii nabídek/vet a `closure` (`infeasible_proven` vs. `budget_exhausted`), používá optimistickou souběžnost (`expected_board_revision` / `STALE_REVISION`), idempotentní `request_id`, explicitní potvrzovací checkbox a omezení akcí výhradně na `allowed_actions` z backendu.
3. **Dynamický kalendář a korektní počítání sdílených událostí:** `scheduleModel.ts:6-17,48` řadí periody chronologicky dle `start_minute`, vkládá přestávky, podporuje libovolné dny i nesouvislá `period_id` a počítá sdílenou událost přes jeden `event_id` přesně jednou.
4. **Přístupnost, kontrast a minimalismus kódu:** Kód má nulové přebujelé závislosti, matematicky ověřený WCAG AA kontrast všech barevných párů (`styles.css:2-26`), ikony+text u každého stavu, promyšlenou správu fokusu (skip link, přesun fokusu po importu, při otevření/zavření detailu, v dialogu zastavení) a podporu `prefers-reduced-motion`.
5. **Čistá lokalizační vrstva (`ui/src/i18n/`):** Veškeré texty jsou odděleny do typovaných namespace souborů `cs/*.ts(x)` bez tvrdě zadrátovaných řetězců v komponentách.

### 5 nejzásadnějších nedostatků

1. **`UI-001` [BLOCKER] Absence reálného backend adaptéru a neověřený API/dataset kontrakt:** `ui/src/api/index.ts:9` natvrdo používá `createMockApi`. Žádný HTTP/SSE klient neexistuje, `importDataset` ignoruje nahrané soubory a schéma `Dataset` je pouze odhad bez `CampusFlowAI_DATASET_FORMAT_v1.0.md`.
2. **`UI-009` [BLOCKER] Kompletní absence vrstvy Settings / Provider & Quota Management (`J01–J05`):** Chybí jakákoli podpora konfigurace Ollama/cloud providerů, bezpečné správy secrets, registru modelů, health checku bez placené inference, budget/quota guardů a privacy/cloud consent policy.
3. **`UI-002` + `UI-003` [HIGH] Křehká správa životního cyklu spojení a startu (`store.ts`):** Neošetřená chyba `init()` (např. nedostupný backend či poškozené `sessionStorage`) zablokuje celou aplikaci v nekonečném skeleton stavu; chybí automatický reconnect SSE/streamu bez browserové události `online`, v `connect()` hrozí souběhové race conditions a ztráta událostí mezi paralelním `getRun` a `getEvents`.
4. **`UI-011` [HIGH] Rozpor se specifikací a chybějící AI asistent / NL zadávání (`E01`, `E02`):** Původní MVP požaduje český volný text pro nedostupnost předmětu/učebny a potvrzení/editaci strukturované interpretace (vč. `NEEDS_CLARIFICATION`). Aktuální UI 1.0 naopak explicitně tvrdí, že volný text není vstupem pro model a tvrdé změny vstupu se řeší mimo aplikaci — vyžaduje rozhodnutí vlastníka produktu.
5. **`UI-004` + `UI-005` + `UI-015` [HIGH] Konkrétní frontendové defekty a neověřená spustitelnost:** Přepnutí běhu v `ResultScreen` neresetuje formulář `FeedbackPanel` ani stav `Schedule` (a navazující běh z `validate_existing` předvyplní `validate_existing`), přepnutí `caseId` v `CaseScreen` neresetuje lokální stav, chybí CSV export (`D07`) a `download()` synchronně ruší Object URL; build ani testy nebylo možné ověřit bez `node_modules`.

### Doporučený další krok

1. **Sladit kontrakty a scope (rozhodnutí před kódováním):** Doložit do repozitáře `CampusFlowAI_DATASET_FORMAT_v1.0.md`, `CampusFlowAI_UI_SPEC_v1.0.md` a backendové OpenAPI/SSE schéma z větve `engine`; explicitně rozhodnout rozpor `UI-011` (NL nedostupnost v UI vs. striktní externí příprava datasetu).
2. **Stabilizovat stávající UI (rychlý patch UI 1.0.1):** Opravit `UI-002`, `UI-003`, `UI-004`, `UI-005`, `UI-007`, `UI-008`, přidat CSV export a souhrnný diff tabulkou, doplnit komponentové testy a ověřit `npm run build` + `npm test`.
3. **Napojit reálný backend (`UI 1.1`):** Implementovat `createHttpApi` (REST + SSE s reconnectem a `AbortController`) v `ui/src/api/`, provést integrační testy nad reálným jádrem a následně budovat `Settings / Providers` (`J01–J05`) jako první zásadní novou oblast.

### Podmínky platnosti závěrů

Závěry platí ke commitu `c10a8e8` větve `ui` a vycházejí výhradně ze **statické revize** souborů v tomto workspace. Jakékoli zjištění o chování za běhu, kompilaci TypeScript 7, výsledku Vitest testů, vizuálním rozvržení na `1440×900` / `1024×768` či kompatibilitě s větví `engine` vyžaduje dodatečné ověření v prostředí s nainstalovanými závislostmi a připojeným backendem.

---

## 2. Inventura architektury a obrazovek

### Inventura obrazovek a rout

| Route / obrazovka | Účel | Hlavní komponenty / soubory | Data source | Akce / API volání | Stav (mock / live / neověřené) |
|---|---|---|---|---|---|
| Globální shell + navigace (`App.tsx`) | Horní lišta, navigace mezi 3 sekcemi, indikátor čekajících eskalací, stav spojení, `DEMO / MOCK` badge, focus management | `App` (`ui/src/App.tsx:26-92`), `Badge` (`ui.tsx`) | `useStore()` (`store.ts`), `location.hash` | `init()` -> `getCapabilities()`, `getImport()`, `getDataset()`, `getRun()`, `getEvents()`, `subscribe()`, `listRuns()` | **MOCK** (staticky ověřeno; live backend chybí; runtime neověřeno) |
| `#/datasets` (výchozí route) — `ImportScreen` | Upload ZIP/adresáře nebo výběr mock scénáře, zobrazení bran G0–G6 a diagnostiky, metadata aktivního datasetu, read-only prohlížeč entit, náhled `existing_schedule` | `ImportScreen`, `Browser`, `IssueTable` (`ui/src/screens/ImportScreen.tsx:21-264`), `Schedule` (`Schedule.tsx`) | `store.importReport`, `store.dataset`, `store.caps` | `importDataset()` -> `api.importDataset()`, polling `api.getImport()` (250 ms), `api.getDataset()`, stažení `import_report_*.json` | **MOCK** (upload ignoruje obsah souborů; live backend chybí) |
| `#/planning` (bez aktivního běhu) — `ConfigScreen` | Volba režimu (`fresh`/`replan`/`validate_existing`), plánovače, časového rozpočtu, penalizace změn, preflight brány G6 a explicitní spuštění běhu | `ConfigScreen` (`ui/src/screens/ConfigScreen.tsx:17-174`), `IssueTable` | `store.dataset`, `store.caps`, `store.draft`, lokální `check` | `api.checkRun()` (jen s `mode`), `startRun()` -> `api.startRun()` + `connect()` + `api.listRuns()` | **MOCK** (live backend chybí) |
| `#/planning` (s aktivním/posledním během v session) — `MonitorScreen` | Sledování stavu běhu, ukazatelů, seznamu agentů, průběžného týdenního rozvrhu (s návrhy a konflikty), konfliktních případů, časové osy událostí a zastavení běhu | `MonitorScreen`, `Elapsed`, `Agents`, `Conflicts`, `Timeline` (`ui/src/screens/MonitorScreen.tsx:25-341`), `Schedule` | `store.run`, `store.runDataset`, `store.events`, `store.caps`, `store.connection` | `stopRun()` -> `api.sendCommand({ command: 'STOP' })`, `leaveRun()`, přechod na `#/planning/case/:id` a `#/result` | **MOCK** (přehrávané skripty v `scripts.ts`; live stream chybí) |
| `#/planning/case/:case_id` — `CaseScreen` | Detail konfliktu, eskalační dossier (fakta, argumenty, neznámé, historie, `closure`), srovnání alternativ před/po, odeslání lidského rozhodnutí a evidence rozhodnutí | `CaseScreen` (`ui/src/screens/CaseScreen.tsx:17-329`) | `store.run`, `store.runDataset`, `store.events`, lokální `CaseDossier` | `api.getCase()`, `api.decide()`, `leaveRun(draft, ds)` + `go('planning')` pro předání (`handoff_id`) | **MOCK** (live backend chybí) |
| `#/result` — `ResultScreen` | Přepínač dokončených běhů, verdikt a nezávislá validace, výsledný rozvrh, panel připomínek (`FeedbackPanel`), příprava navazujícího běhu a export JSON souborů | `ResultScreen`, `FeedbackPanel` (`ui/src/screens/ResultScreen.tsx:21-391`), `Schedule` | `store.runs`, `store.run`, lokální `RunResult`, `Dataset`, `Feedback[]` | `api.getResult()`, `api.getDataset()`, `api.listFeedback()`, `api.postFeedback()`, `api.confirmFeedback()`, `leaveRun(draft, ds)`, `download()` | **MOCK** (SHA-256 nad mock daty se počítá reálně přes Web Crypto; live backend a CSV chybí) |
| Dashboard, Timetable (samostatný), Agents (samostatný), Conflicts (samostatný), AI assistant, Analytics, Experiments, History (samostatný), Settings | Cílové obrazovky z konsolidovaného checklistu | **Neexistují** | N/A | N/A | **CHYBÍ** (`MISSING_TARGET_FEATURE` / u Settings `J01–J05` jádrová mezera) |

### Skutečná architektura a datový tok (staticky doloženo)

```mermaid
flowchart LR
  subgraph Browser["Prohlížeč (ui/src/)"]
    Main["main.tsx -> init()"]
    App["App.tsx (Hash router + Topbar)"]
    Store["store.ts (useSyncExternalStore + RAF batch)"]
    Reducer["run/reducer.ts (applyEvent: dedup/gap/foreign)"]
    UI["5 obrazovek: Import, Config, Monitor, Case, Result"]
    Sched["components/Schedule.tsx + scheduleModel.ts (read-only)"]
    I18n["i18n/index.ts + i18n/cs/*.ts(x)"]
    SessUI["sessionStorage: cfai.ui"]
  end

  subgraph ApiLayer["API hranice (ui/src/api/)"]
    Idx["api/index.ts (natvrdo createMockApi)"]
    Types["api/types.ts (navrhovaný Api kontrakt)"]
    Mock["mock/adapter.ts + fixture.ts + scripts.ts"]
    SessMock["sessionStorage: cfai.mock"]
  end

  RealBE["Reálný backend (REST + SSE + CP-SAT + agenti + LLM) — NEPŘIPOJENO / CHYBÍ"]

  Main --> Store
  App --> Store
  App --> UI
  UI --> Sched
  UI --> I18n
  UI --> Store
  Store --> Reducer
  Store <--> SessUI
  Store --> Idx
  UI -. přímá volání checkRun/getCase/decide/feedback/result .-> Idx
  Idx --> Types
  Idx --> Mock
  Mock --> Reducer
  Mock <--> SessMock
  Idx -. neimplementováno .-> RealBE
```

> **Poznámka k architektuře:** Komponenty `ConfigScreen`, `CaseScreen` a `ResultScreen` volají část `api` metod přímo (`checkRun`, `getCase`, `decide`, `getResult`, `listFeedback`, `postFeedback`, `confirmFeedback`), zatímco sdílený životní cyklus importu a aktivního běhu drží `store.ts`. Hranice vůči budoucímu backendu je soustředěna čistě v `ui/src/api/index.ts` a `ui/src/api/types.ts`.

---

## 3. Matice požadavků

Legenda:
- **Důkaz:** `STATIC` = ověřeno čtením zdrojového kódu; `NONE` = bez implementace ve workspace. Protože `ui/node_modules` chybí a žádný reálný backend nebyl připojen, žádný požadavek nemá důkaz typu `TESTED`, `MOCK` (spuštěné demo) ani `RUNTIME`.
- **Zkratky ve sloupci frontend/backend stav:** `FE` = frontend (`ui/src/`), `BE` = reálný backend (mimo workspace / nepřipojeno), `MOCK` = in-browser mock adaptér v `ui/src/api/mock/`.

| ID | Původ | Priorita | Požadavek (souhrn) | Stav | Důkaz (typ + cesta:řádek/symbol) | Frontend / Backend stav | Chybějící část / dílčí výsledky | Nález ID |
|---|---|---|---|---|---|---|---|---|
| **A01** | N | P0 | Navigace přes všechny cílové sekce; AI asistent dostupný z rozvrhu | PARTIAL | `STATIC`: `ui/src/App.tsx:12,53-89` (`NAV`, `App`) | FE: 3 sekce (`Datasety`, `Plánování`, `Výsledek`) + podstránka `case`; BE: N/A | **Splněno:** jasný 3-krokový tok UI 1.0. **Chybí (`MISSING_TARGET_FEATURE`):** Dashboard, samostatný Timetable, Agents, Conflicts, Analytics, Experiments, History, Settings; AI asistent z rozvrhu. | `UI-011`, `UI-017` |
| **A02** | N | P0 | Kontext projektu/datasetu/revize/běhu; přepnutí projektů; ochrana přepsání; prázdné/loading/error/disconnected stavy | PARTIAL | `STATIC`: `ui/src/App.tsx:58-77`, `ui/src/store.ts:15,44-60,105-110`, `ui/src/screens/ImportScreen.tsx:209-212,230-253` | FE: částečně (dataset/revize/runId/loading/empty/stale); BE: nepřipojeno | **Splněno:** kontext datasetu/revize/běhu, ochrana aktivního datasetu při zamítnutí importu, `stale` banner. **Chybí:** výběr/přepínání projektů (`MISSING_TARGET_FEATURE`), startup error/retry při selhání `init()` (zasekne se v skeletonu). | `UI-002`, `UI-008`, `UI-017` |
| **A03** | N | P1 | Vizuální systém, desktop-first, resize, mobilní degradace, light/dark, lokalizace, klávesnice, focus, kontrast, nejen barva, bez zbytečných animací | PARTIAL | `STATIC`: `ui/src/styles.css:2-26,41-42,62-63,274-301`, `ui/index.html:6`, `ui/src/i18n/index.ts:9`, `ui/src/components/ui.tsx:9-16,37-46` | FE: silné v a11y/kontrastu/CSS; BE: N/A | **Splněno:** CSS tokeny, WCAG AA kontrast, focus management, klávesnice, ikony+text, responsivní breakpointy, `prefers-reduced-motion`, `cs` lokalizace. **Chybí:** tmavý režim (`color-scheme: light` napevno, `MISSING_TARGET_FEATURE`), přepínač jazyků, chybí `.badge.info`; vizuální/resize chování je `NOT_VERIFIED` v prohlížeči. | `UI-013`, `UI-015` |
| **A04** | C | P0 | Dynamická data bez fixních počtů a vazby jen na MENDELU; degradace pro velké datasety (filtrace/paginace/virtualizace) | PARTIAL | `STATIC`: `ui/src/components/scheduleModel.ts:6-17`, `ui/src/components/ui.tsx:76-84` (`usePaged`), `ui/src/components/Schedule.tsx:63-75,158-175`, `ui/src/styles.css:1` | FE: plně dynamický model, částečná paginace; BE: MOCK | **Splněno:** žádné fixní počty agentů/dnů/period/místností ani MENDELU datová vazba (pouze MENDELU barevná paleta); `usePaged` na Browser/chips/feedback a `PAGE=150` na Timeline. **Chybí:** virtualizace/seskupení v `Schedule` (`all` pohled) a optimalizace `O(P×D×E)` a `O(A×E)` smyček. | `UI-014` |
| **B01** | N | P0 | Dashboard: počty událostí, stav validace, konflikty, nenaplánované, agenti, zdroje; rozlišení reálných/neznámých/demo dat | FAIL | `STATIC`: `ui/src/App.tsx:12` (absence route); dílčí metriky jen v `MonitorScreen.tsx:304-320`, `ResultScreen.tsx:279-321`, `ui.tsx:20-21` | FE: obrazovka neexistuje; BE: nepřipojeno | **`MISSING_TARGET_FEATURE`:** obrazovka Dashboard vůbec neexistuje. Pozitivní poznámka: poctivé rozlišení neznámých (`nedostupné`) a demo dat je zavedeno na ostatních obrazovkách. | `UI-017` |
| **B02** | N | P1 | Dashboard: poslední běhy, živý stav, eskalace, dostupnost providerů, tokeny/náklady, odkazy do detailů | FAIL | `STATIC`: `ui/src/App.tsx:12,59-64` (pouze topbar tlačítko eskalace) | FE: obrazovka neexistuje; BE: provider/cost API chybí | **`MISSING_TARGET_FEATURE`:** Dashboard neexistuje, dostupnost providerů a náklady nejsou vůbec modelovány; existuje pouze topbar odkaz na čekající eskalaci a select běhů v `ResultScreen`. | `UI-009`, `UI-017` |
| **C01** | C | P0 | Načtení normalizovaného planning problem, zobrazení verze/revize/původu/`data_kind`, podpora `campusflowai/1.0` a rozdíly | PARTIAL | `STATIC`: `ui/src/screens/ImportScreen.tsx:170,235-247`, `ui/src/api/types.ts:40-63`, `ui/README.md:100` | FE: zobrazuje metadata `campusflowai/1.0`; BE: MOCK (chybí reálný parser a kontrakt `v1.0`) | **Splněno v UI:** zobrazení `format_version`, `revision`, `data_kind` (označeno jako neověřené), `manifest_hash`, `academic_period`, `solvability`. **Chybí:** reálný backend import a sladění `Dataset` schématu se skutečnou specifikací `CampusFlowAI_DATASET_FORMAT_v1.0.md` (chybí ve workspace). | `UI-001`, `UI-016` |
| **C02** | C | P0 | Striktní validace schématu, ID, referencí, kalendáře, kapacit, dostupnosti, cestovní matice, checksum; chyby + umístění; blokování plánování | PARTIAL | `STATIC`: `ui/src/screens/ImportScreen.tsx:21-44,148-153,201-228`, `ui/src/screens/ConfigScreen.tsx:156-161`, `ui/src/api/mock/adapter.ts:177-205` | FE: brány G0–G6 + `IssueTable` + blokování; BE: MOCK (soubory se nečtou) | **Splněno v UI:** brány G0–G6, tabulka chyb (severity, code, file, JSON Pointer, entity_id), export diagnostiky, blokace spuštění, žádné tiché opravy. **Chybí:** reálná validace na backendu (mock ignoruje nahrané soubory); drobná chyba: prázdný drop spustí `importDataset([])`. | `UI-001`, `UI-007` |
| **C03** | O+C | P0 | Prohlížeče/tabulky předmětů, sekcí/událostí, učitelů, studentů/skupin, budov, místností, kapacit, vybavení, dostupnosti, ownership, kalendáře a omezení | PARTIAL | `STATIC`: `ui/src/screens/ImportScreen.tsx:46-138` (`Browser`), `ui/src/api/types.ts:8-63` | FE: 5 tabulek/seznamů (komponenty, sekce, skupiny, místnosti, učitelé); BE: MOCK | **Splněno:** filtrace a paginace pro komponenty (s detailem ownership/učitelů/skupin/sekcí), sekce, skupiny, místnosti, učitele. **Chybí:** pohledy na kurzy (`ds.courses` je v typu, ale nevykresluje se), události, budovy, agenty, vybavení, časovou dostupnost, kalendář a omezení/cestovní matici; chybí křížové odkazy mezi entitami. | `UI-012` |
| **C04** | C | P0 | Volitelný úplný i částečný `existing_schedule`; rozlišení vstup/existující/výsledný/benchmark reference; izolace witness | PARTIAL | `STATIC`: `ui/src/api/types.ts:29-37,61,166-167`, `ui/src/screens/ImportScreen.tsx:245,255-259`, `ui/src/api/mock/fixture.ts:34-47` | FE: `existing_schedule` + `board` + `reference`; BE: MOCK (izolace witness neověřitelná) | **Splněno v UI:** podpora úplného i částečného `existing_schedule` (`assignments`, `unassigned_event_ids`, `locked`), náhled rozvrhu, oddělení od výsledného `board` a `reference`. **Chybí:** model benchmark reference a ověření izolace witness na reálném backendu. | `UI-001`, `UI-016` |
| **C05** | C | P0 | Režimy `fresh`/`replan`/`validate_existing` explicitně; `fresh` neignoruje zámky; `replan` zachovává tvrdé zámky; `validate` jen kontroluje | PARTIAL | `STATIC`: `ui/src/screens/ConfigScreen.tsx:11-15,96-111`, `ui/src/api/mock/adapter.ts:119-135,223-243`, `ui/src/api/mock/adapter.test.ts:39-55` | FE: plně podpořeno; BE: MOCK (pravidla jen v mock `preflight`) | **Splněno v UI + mock:** všechny 3 režimy, popisy, blokování `fresh` se zámky (`FRESH_WITH_HARD_LOCKS`) a konfliktních zámků v `replan` (`CONFLICTING_HARD_LOCKS`), povolení nezamčeného konfliktu v `replan`, `validate_existing` bez solveru. **Chybí:** napojení a ověření na reálném backendu. | `UI-001` |
| **D01** | O | P0 | Týdenní kalendář z datasetu (dny, časy, délky bloků, předmět, typ, místnost, učitel, skupina, agent); bez duplikátů sdílených událostí; seznam nepřiřazených | PARTIAL | `STATIC`: `ui/src/components/Schedule.tsx:81-196`, `ui/src/components/scheduleModel.ts:6-17,48`, `ui/README.md:102` | FE: silná implementace 1-periodové mřížky; BE: MOCK | **Splněno:** dynamické dny/periody/přestávky, název, typ aktivity, sekce, místnost, učitel, čas, vlastník agent, 1 `event_id` pro sdílenou událost, seznam nepřiřazených. **Chybí:** víceperiodové bloky (`period_id` je jen jeden), název skupiny přímo na kartě (jen v detailu/filtru), vizuální ověření v prohlížeči. | `UI-006`, `UI-015` |
| **D02** | N | P0 | Pohledy student, skupina, učitel, učebna, budova, předmět, agent, globální; hledání, kombinované filtry, reset filtrů | PARTIAL | `STATIC`: `ui/src/components/Schedule.tsx:22,47-60,120-142`, `ui/src/components/scheduleModel.ts:19,37-45` | FE: 5 pohledů (`all`, `group`, `agent`, `teacher`, `room`) + hledání; BE: N/A | **Chybí (`MISSING_TARGET_FEATURE`):** pohledy student, budova, předmět; kombinované filtry; tlačítko reset filtrů; seskupování pro velké datasety; hledání neprohledává učitele/místnost/skupinu/agenta. | `UI-014`, `UI-017` |
| **D03** | N | P1 | Detail události (identita, sekce, učitel, studenti/kapacita, typ místnosti, dostupnost, priority, vlastník, zámky, konflikty, předchozí přiřazení), klávesnice | PARTIAL | `STATIC`: `ui/src/components/Schedule.tsx:34-45,198-253` | FE: přístupný inline detail s Escape/focus návratem; BE: MOCK | **Splněno:** identita, sekce, učitel, zapsaní/kapacita, povolené místnosti, priority skupin, vlastník, zámky/interní ochrana, odkazy na konflikty, referenční stav, návrhy. **Chybí (`MISSING_TARGET_FEATURE`):** typ/vybavení místnosti, časová dostupnost (nejsou v `Dataset` typu). | `UI-017` |
| **D04** | N | P1 | Ruční návrh přesunu (drag & drop + formulář), zamítnutí nepřípustného, vysvětlení, rollback; backend je autoritou | FAIL | `STATIC`: `ui/src/components/Schedule.tsx:2` (explicitně read-only) | FE: neimplementováno; BE: bez endpointu pro návrh přesunu | **`MISSING_TARGET_FEATURE`:** rozvrh je striktně read-only, bez drag & drop i bez formuláře pro ruční přesun (odpovídá UI 1.0 filozofii, ale chybí proti cílové vizi). | `UI-017` |
| **D05** | C+N | P1 | Lock/unlock s rozlišením tvrdého uživatelského zámku a interního agentního zámku; změna jen explicitně s auditem | PARTIAL | `STATIC`: `ui/src/components/Schedule.tsx:104-106,216-217`, `ui/src/api/types.ts:34-36,194`, `ui/src/api/mock/fixture.ts:273` | FE: zobrazuje rozlišení + `APPROVE_UNLOCK` v `CaseScreen`; BE: MOCK | **Splněno:** jasné rozlišení `locked` („tvrdý zámek“) vs. `protected` („interní ochrana“) + `move_permit_agent_id`; `APPROVE_UNLOCK` podléhá backendové autorizaci a auditu v `CaseScreen`. **Chybí:** ovládání lock/unlock přímo v rozvrhu (`MISSING_TARGET_FEATURE`) a reálný backend audit/oprávnění. | `UI-001`, `UI-010`, `UI-017` |
| **D06** | O | P0 | Původní vs. nový rozvrh, zvýraznění přesunutých událostí, seznam rozdílů den/perioda/místnost proti referenci, počet změn, konflikty a neúplnost | PARTIAL | `STATIC`: `ui/src/components/Schedule.tsx:84,107,218`, `ui/src/screens/ResultScreen.tsx:271-326`, `ui/src/api/mock/adapter.ts:243` | FE: badge `přesunuto` + referenční stav v detailu; BE: MOCK | **Splněno:** zvýraznění přesunutých v `replan`, zobrazení původního slotu v detailu, zobrazení konfliktů a neúplnosti. **Chybí:** celkový počet přesunutých událostí, dedikovaný seznam/tabulka rozdílů (před -> po), filtr „jen změněné“, porovnání libovolných verzí. | `UI-012` |
| **D07** | O+N | P0 | CSV/JSON export skutečného rozvrhu, výstupní manifest, stav úplnosti/validace; PDF/ICS P2; neúplný označen jako draft | PARTIAL | `STATIC`: `ui/src/screens/ResultScreen.tsx:368-379`, `ui/src/components/ui.tsx:96-101`, `ui/src/api/mock/adapter.ts:145-170` | FE: JSON export + `incomplete` badge; BE: MOCK (reálný SHA-256 jen nad mock daty) | **Splněno:** `schedule.json`, `result_manifest.json` (SHA-256, `complete`, `valid`), `report.json`, `validation_report.json`, jasné označení neúplného výstupu. **Chybí:** **CSV export (`O/P0`)**, `download()` natvrdo nastavuje `application/json` a synchronně volá `revokeObjectURL`; chybí PDF/ICS (P2) a reálná backendová data. | `UI-005`, `UI-001` |
| **E01** | O | P1 | Český volný text pro nedostupnost předmětu/učebny v bloku; rozpoznání stabilních ID a kalendáře; panel chatu/návrhu v rozvrhu | FAIL | `STATIC`: `ui/src/screens/ResultScreen.tsx:21-202`, `ui/src/i18n/cs/result.tsx:82`, `ui/src/components/Schedule.tsx` | FE: chybí chat/NL panel v rozvrhu; BE: neexistuje | **MVP gap + rozpor specifikací:** UI má pouze strukturovaný formulář připomínek na `ResultScreen`, který explicitně zakazuje NL interpretaci pro model a nepodporuje nedostupnost předmětu/učebny. | `UI-011` |
| **E02** | O | P0 | Strukturovaná interpretace před provedením, editovat/zrušit/potvrdit; nejasnost -> `NEEDS_CLARIFICATION`; jen validovaná akce mění stav | PARTIAL | `STATIC`: `ui/src/screens/ResultScreen.tsx:187-192,330-366`, `ui/src/api/types.ts:254`, `ui/src/api/mock/adapter.ts:360-399` | FE: potvrzení interpretace ve `FeedbackPanel`; BE: MOCK (`NOT_APPLIED`) | **Splněno:** zobrazení strukturované interpretace a vyžadování explicitního schválení (`confirmFeedback`) před zahrnutím do nového běhu; validace ID v mocku. **Chybí:** NL parsování, možnost interpretaci editovat nebo zrušit/odmítnout, stav `NEEDS_CLARIFICATION`, reálné vykonání změny na backendu. | `UI-011`, `UI-001` |
| **E03** | N | P1 | Rozšířené operace AI asistenta (učitel, přesun cvičení, zámky, budova, měkké preference, min přesunů, vysvětlení konfliktu a alternativ) | FAIL | `STATIC`: `ui/src/screens/` (absence komponenty AI asistenta) | FE: neexistuje; BE: neexistuje | **`MISSING_TARGET_FEATURE`:** žádný AI asistent pro rozšířené operace ani vysvětlování konfliktů neexistuje. | `UI-011`, `UI-017` |
| **E04** | C | P0 | LLM nevaliduje ani nepřiděluje mimo solver; UI rozlišuje LLM / solver / nezávislou validaci; chyba/timeout/kvóta ≠ úspěch | PARTIAL | `STATIC`: `ui/src/components/ui.tsx:49-52` (`SourceBadge`), `ui/src/screens/ResultScreen.tsx:249-250,292`, `ui/src/i18n/cs/codes.ts:21-23` | FE: architektonicky korektní rozlišení zdrojů a validace; BE/LLM: neexistuje (`NOT_VERIFIED`) | **Splněno v designu UI:** `DecisionSource` (`LLM`/`DETERMINISTIC`/`FALLBACK`/`MOCK_REPLAY`) oddělen od solveru i nezávislé validace; volný text nikdy nemění rozvrh. **Chybí:** reálná integrace LLM a ověření chyb/timeoutu/kvót LLM. | `UI-001`, `UI-009` |
| **F01** | C | P0 | `fresh`/`replan`/`validate_existing`; metody central CP-SAT, independent baseline, multi-agent rule based, multi-agent LLM assisted; disabled s důvodem | PARTIAL | `STATIC`: `ui/src/screens/ConfigScreen.tsx:96-124`, `ui/src/api/types.ts:90-91` | FE: 3 režimy + 2 plánovače (`centralized`, `multiagent`); BE: MOCK | **Splněno:** explicitní režimy a `disabled` s důvodem, podpora `Capabilities`. **Chybí:** rozlišení `independent baseline`, `multi-agent rule based` vs. `multi-agent LLM assisted`, kontrola prázdného `caps.planners`, reálný backend. | `UI-001`, `UI-007`, `UI-018` |
| **F02** | C+N | P1 | Konfigurace solver limitů, seed, deadline, iterace, strategie vyjednávání, arbitr, koalice, limit opakovaných konfliktů, modely/role, temperature `0.01` | PARTIAL | `STATIC`: `ui/src/screens/ConfigScreen.tsx:24,34,125-131`, `ui/src/api/types.ts:100,106-114` | FE: pouze `time_budget_s`; BE: MOCK | **Splněno:** `time_budget_s` s validací rozsahu z `Capabilities`. **Chybí (`MISSING_TARGET_FEATURE` / kontrakt):** seed, deadline, iterace, vyjednávací strategie, arbitr/koalice, limit opakovaných konfliktů, výběr modelů/rolí, temperature `0.01`. | `UI-018`, `UI-009` |
| **F03** | C+N | P1 | Měkké cíle/priority (změny, cestování, mezery, kapacita, priority předmětů); tvrdá omezení nelze vypnout checkboxem | PARTIAL | `STATIC`: `ui/src/screens/ConfigScreen.tsx:25,132-136`, `ui/src/api/types.ts:99,110` | FE: pouze checkbox `penalize_changes` v `replan`; BE: MOCK | **Splněno:** tvrdá omezení nelze omylem vypnout; nepodporované cíle UI nepředstírá. **Chybí (`MISSING_TARGET_FEATURE` / kontrakt):** konfigurace vah pro cestování, mezery, kapacitu a priority předmětů. | `UI-018` |
| **F04** | C | P0 | Asynchronní plánování bez blokování UI; pravdivé eventy/fáze; bez vymyšlených procent; rozlišení čekání, timeout, chyba, ukončení | PARTIAL | `STATIC`: `ui/src/store.ts:63-94`, `ui/src/screens/MonitorScreen.tsx:13-18,260-302`, `ui/src/i18n/cs/monitor.tsx:37` | FE: silné zobrazení fází a stavů + RAF batch; BE: MOCK (časovač v prohlížeči) | **Splněno v UI:** neblokující stream, neurčitý progress bar bez vymyšlených %, fáze i počty, jasné rozlišení `WAITING_FOR_HUMAN`/`STOPPED`/`FINISHED`/`FAILED`. **Chybí:** explicitní stav `TIMEOUT` (odděleně od `FAILED`/`STOPPED`) a reálný SSE/WS backend. | `UI-001`, `UI-003` |
| **F05** | N | P1 | Pause/Resume/Cancel s reálnou sémantikou, potvrzením cancel, reload/reconnect, bez duplicitních běhů/požadavků | PARTIAL | `STATIC`: `ui/src/screens/MonitorScreen.tsx:219-293`, `ui/src/store.ts:44-70,124-133`, `ui/src/api/mock/adapter.ts:217-218,288-295` | FE: Stop + potvrzení + idempotence + poctivá absence Pause; BE: MOCK | **Splněno:** potvrzení zastavení, idempotentní `request_id`, poctivé sdělení že Pause není podporováno, obnova po reloadu v mocku. **Chybí:** Pause/Resume (`MISSING_TARGET_FEATURE`), automatický reconnect po výpadku SSE bez browserové `online` události, ochrana proti souběhu `connect()`. | `UI-003`, `UI-018` |
| **G01** | C+N | P1 | Dynamický seznam/graf agentů, koordinátora, arbitra, vazeb a stavů; rozlišení agent vs. solver vs. LLM; koordinátor ≠ centrální solver | PARTIAL | `STATIC`: `ui/src/screens/MonitorScreen.tsx:36-82`, `ui/src/i18n/cs/codes.ts:11-13,28`, `ui/src/i18n/cs/monitor.tsx:66-67` | FE: dynamický seznam agentů + oddělená role arbitra a aktérů; BE: MOCK | **Splněno:** dynamický seznam z datasetu, explicitní oddělení arbitra, koordinátora, validátoru a solveru. **Chybí (`MISSING_TARGET_FEATURE`):** graf vazeb/komunikace a explicitní oddělení lokálního solveru vs. LLM komponenty u každého agenta. | `UI-018`, `UI-014` |
| **G02** | C+N | P1 | Detail ownership, lokální návrh, sdílené read-only události, solver state, provider/model, zprávy, vyjednávání, důvod rozhodnutí, tokeny/latence; bez skrytého CoT | PARTIAL | `STATIC`: `ui/src/screens/MonitorScreen.tsx:53-77,309-317`, `ui/src/api/types.ts:118,142-151` | FE: rozbalovací detail agenta + globální metriky; BE: MOCK (`llm_*` jsou `null`) | **Splněno:** ownership komponent/událostí, otevřené nabídky, historie akcí se `SourceBadge`, nezobrazuje skryté CoT. **Chybí:** seznam sdílených read-only událostí, per-agent solver state, per-agent provider/model/tokeny/latence, bohatší strukturované důvody rozhodnutí a reálná data. | `UI-018`, `UI-001` |
| **G03** | N | P1 | Živá/historická časová osa komunikace, filtrace (agent, konflikt, iterace, typ), konzistentní ID/revize, označení simulace/mock | PARTIAL | `STATIC`: `ui/src/screens/MonitorScreen.tsx:115-208,331-337`, `ui/src/i18n/index.ts:56-88` | FE: `Timeline` s filtry a `DEMO / MOCK` odznakem; BE: MOCK | **Splněno:** filtrace dle aktéra, druhu akce, případu a závažnosti, paginace `PAGE=150`, `seq` a `board_revision`, jasné `DEMO / MOCK události`. **Chybí:** filtr dle iterace, textové hledání, reset filtrů, chytrý auto-scroll, přístup k historické časové ose dokončených běhů po opuštění monitoru. | `UI-013`, `UI-018` |
| **H01** | C | P0 | Seznam a detail konfliktů (učitel, student, místnost, kapacita, dostupnost, travel, zámek…), dotčené události/agenti, stav; rozlišení missing vs. kolize | PARTIAL | `STATIC`: `ui/src/screens/MonitorScreen.tsx:84-113`, `ui/src/screens/CaseScreen.tsx:125-163`, `ui/src/screens/ResultScreen.tsx:300-321`, `ui/src/api/mock/fixture.ts:166-201` | FE: kompletní taxonomie `caseType` + H01–H11 + oddělení missing; BE: MOCK (ověřuje jen část pravidel) | **Splněno v UI:** kompletní seznam a detail případů, oddělení `missing_event_ids` od `hard_violations`, podpora zobrazení `transfer` minut. **Chybí:** reálný validátor (mock neověřuje `availability`, `equipment`, `transfer`). | `UI-001` |
| **H02** | C+N | P1 | Návrhy agentů, historie zamítnutí, opakování téhož konfliktu, rozhodnutí arbitra, metriky priorit bez vymyšlených skóre | PARTIAL | `STATIC`: `ui/src/screens/CaseScreen.tsx:125-193`, `ui/src/api/mock/fixture.ts:217-244` | FE: silná struktura dossieru; BE: MOCK (statický dossier) | **Splněno v UI:** historie nabídek/vet/arbitráže, `attempts` (`used/limit`), `closure`, `affected_count`, `group_ids`, ověřená/neověřená fakta, bez vymyšlených skóre (chybějící ECTS poctivě v `unknowns`). **Chybí:** reálná data arbitra a volitelné metriky priorit (kredity, program, závislí učitelé). | `UI-001` |
| **H03** | C+N | P1 | Eskalace člověku po limitu (historicky 5); volba alternativy, explicitní unlock kde povolený, odmítnutí/ukončení; arbitr neuvolní hard lock; audit, re-validace, ochrana proti dvojkliku | PARTIAL | `STATIC`: `ui/src/screens/CaseScreen.tsx:17-328`, `ui/src/api/mock/adapter.ts:310-354`, `ui/src/api/mock/scripts.ts:146-176`, `ui/src/api/mock/adapter.test.ts:57-114` | FE: velmi kompletní rozhodovací formulář + audit; BE: MOCK | **Splněno v UI + mock:** eskalace po `5/5`, alternativy s před/po tabulkou, `allowed_actions` (hard lock zakázán), `expected_board_revision`, idempotentní `request_id`, potvrzovací checkbox, post-decision ověření, audit log a handoff. **Chybí:** reset lokálního stavu při změně `caseId` v `CaseScreen`, napojení na reálný backend. | `UI-004`, `UI-001` |
| **I01** | C | P0 | Validita, počty událostí, hard violations, úplnost, objective, počet změn; platný jen nezávisle validovaný kompletní rozvrh; přesné rozlišení stavů | PARTIAL | `STATIC`: `ui/src/screens/ResultScreen.tsx:245-322`, `ui/src/api/types.ts:134-141,260-270`, `ui/src/i18n/cs/codes.ts:35-40` | FE: striktní kontrola `VALID_COMPLETE` + rozlišení stavů; BE: MOCK | **Splněno v UI:** `VALID_COMPLETE` jen při 0 missing, 0 hard violations a `independent_replay === 'PASSED'` (jinak fallback na `UNKNOWN`), rozlišení všech stavů i `validate_existing` bez solveru. **Chybí:** explicitní `TIMEOUT`, počet přesunutých změn ve shrnutí, reálné `soft_metrics`/objective (v mocku vždy `null`) a reálný validátor. | `UI-001`, `UI-012` |
| **I02** | N | P1 | Statistiky studentů, učitelů, učeben/budov (mezery, délka dne, přesuny, obsazenost), vyjednávání/arbitráže/LLM latence/tokeny/ceny/fallback, grafy a drill-down | FAIL | `STATIC`: `ui/src/App.tsx:12`, `ui/src/screens/MonitorScreen.tsx:304-320` (jen základní čítače, LLM vše `null`) | FE: obrazovka Analytics neexistuje; BE: bez analytických metrik | **`MISSING_TARGET_FEATURE`:** žádná obrazovka Analytics, žádné statistiky rozvrhu (mezery, délka dne, přesuny, obsazenost), žádné grafy ani LLM náklady/fallback analytika. | `UI-017`, `UI-009` |
| **I03** | C | P2 | Experimentální matice (dataset/seed/metoda/model/strategie/replikace), srovnání včetně neúspěchů/skip/timeout, export, oddělení demo a měření | FAIL | `STATIC`: `ui/src/App.tsx:12`, `ui/src/api/types.ts` (žádné typy ani obrazovka) | FE: neexistuje; BE: neexistuje | **`MISSING_TARGET_FEATURE` / chybějící experimentální vrstva:** nulová implementace v UI i v navrženém API kontraktu. | `UI-017` |
| **I04** | C | P1 | Historie (run ID, datum, config bez secrets, dataset hash/revize, verze SW, audit, metriky, logy, výsledky, chyby), přežití restartu, export, verze/diff/rollback | PARTIAL | `STATIC`: `ui/src/screens/ResultScreen.tsx:206-208,263-270,279-299`, `ui/src/api/mock/adapter.ts:261-265` | FE: pouze `<select id="run-pick">` na `ResultScreen`; BE: MOCK (`sessionStorage` nepřežije zavření okna/restart) | **Splněno:** výběr dřívějších dokončených běhů, metadat běhu, vazby `parent_run_id`, verzí SW a exportu. **Chybí:** samostatná obrazovka History, trvalá persistence po restartu, prohlížení logů/časové osy minulých běhů, diff a auditovatelný návrat k verzi; bug: přepnutí běhu neresetuje `FeedbackPanel` a `Schedule`. | `UI-004`, `UI-017`, `UI-001` |
| **J01** | C | P0 | Správa providerů (Ollama URL, Google AI Studio, OpenRouter, Cloudflare Workers AI, Groq…); rozlišení local/free-tier/paid; nehardcodovat modely/ceny | FAIL | `NONE`: v celém `ui/src/` neexistuje žádná obrazovka, typ ani endpoint pro providery | FE: neexistuje; BE: neexistuje / mimo workspace | **Zásadní jádrová mezera:** nulová implementace Settings a provider registry v UI i `api/types.ts`. | `UI-009` |
| **J02** | C | P0 | Bezpečné zadávání klíčů, maskovaný stav, backend secret storage (ne browser storage/URL/logy), CORS/auth/SSRF ochrana, lokální vs. remote režim, ochrana osobních dat | FAIL | `NONE` (implementace chybí); `STATIC`: ověřeno, že v `ui/src/` nejsou žádné klíče ani secrets v storage/URL | FE: neexistuje; BE: neexistuje / neověřitelné | **Zásadní bezpečnostní mezera:** neexistuje formulář ani API pro maskovanou konfiguraci klíčů, SSRF/CORS/auth ani deployment režimy. (Pozitivní: nikde se neukládají tajemství do `localStorage`/`sessionStorage`.) | `UI-009`, `UI-010` |
| **J03** | C+N | P1 | Registr modelů (capabilities, context window, parametry), povolení/zakázání, výběr pro roli/agenta, health check a bezpečný test bez placené inference | FAIL | `NONE`: v `ui/src/` neexistuje (srov. `ui/README.md:106` potvrzující absenci modelů/profilů) | FE: neexistuje; BE: neexistuje / neověřitelné | Chybí registr modelů, výběr modelu pro roli/agenta i health check (`MISSING_TARGET_FEATURE` pro rozšířené UI části; jádrová mezera pro bezpečný test). | `UI-009` |
| **J04** | C | P0 | Routing a fallback dle policy a kvót, limity requestů/tokenů/ceny/času, explicitní povolení cloud/paid, ochrana proti paid overage, rozlišení 0/neznámá cena/vyčerpaná kvóta | FAIL | `NONE`: v `ui/src/` neexistuje (pouze 3 `null` čítače v `Metrics`: `llm_calls`, `llm_tokens`, `llm_latency_ms`) | FE: neexistuje; BE: neexistuje / neověřitelné | **Zásadní jádrová/finanční mezera:** nulová správa budgetu, kvót, cloud/paid opt-in, fallback policy a ochrany před placeným přesahem. | `UI-009` |
| **J05** | C+N | P1 | Výchozí parametry (temperature `0.01`, timeout, solver nastavení), jazyk, appearance, uložení configu bez tajemství, napojení na provider layer | FAIL | `NONE`: žádná obrazovka Settings (`ui/src/i18n/index.ts:9` a `ui/index.html:6` napevno čeština + light) | FE: neexistuje; BE: neexistuje | Chybí Settings pro výchozí parametry (temperature `0.01`, timeout, solver) i přepínače jazyka/vzhledu (`MISSING_TARGET_FEATURE` pro vzhled/jazyk). | `UI-009`, `UI-013` |
| **K01** | C | P0 | Frontend pouze prezentační vrstva, plánovací jádro autoritativní; bez druhého solveru ve FE; validace a permissions na backendu | PARTIAL | `STATIC`: `ui/src/components/Schedule.tsx:2`, `ui/src/screens/CaseScreen.tsx:2`, `ui/src/api/mock/fixture.ts:166-201` | FE: čistý tenký klient (kromě izolovaného mock validátoru); BE: nepřipojeno (`NOT_VERIFIED`) | **Splněno ve FE:** žádný produkční solver ani validátor v UI komponentách, backendové výsledky jsou brány jako autoritativní. **Chybí:** napojení na reálné jádro a ověření server-side validace a oprávnění. | `UI-001`, `UI-010` |
| **K02** | N | P0 | API klient/typy, mapping, error handling, abort/retry, stream/polling s reconnectem, state transitions, persistence, race conditions, izolace mocku | PARTIAL | `STATIC`: `ui/src/api/types.ts`, `ui/src/api/index.ts`, `ui/src/store.ts:44-141`, `ui/src/run/reducer.ts:8-86` | FE: typovaný kontrakt + reducer + izolace mocku; BE: nepřipojeno (`NOT_VERIFIED`) | **Splněno:** čisté `Api` rozhraní, výborný čistý `applyEvent` reducer (dedup/gap/foreign), jasná izolace mocku. **Chybí:** reálný HTTP/SSE adaptér, `AbortController`/retry, automatický reconnect streamu, oprava race condition v `connect()` a error handling v `init()`. | `UI-001`, `UI-002`, `UI-003`, `UI-007` |
| **K03** | N | P1 | Udržovatelnost, oddělení komponent/hooks/services, přístupnost, responzivita, výkon velkého rozvrhu, testovatelnost | PARTIAL | `STATIC`: struktura `ui/src/`, `ui/package.json`, `ui/src/components/Schedule.tsx`, `ui/src/screens/` | FE: velmi čistý kód, dílčí dluhy ve výkonu a stavové izolaci; BE: N/A | **Splněno:** čisté rozdělení složek, silná přístupnost, nulové nadbytečné knihovny. **Chybí:** Error Boundary, memoizace/virtualizace velkého rozvrhu a `Agents`, reset stavů při přepnutí `runId`/`caseId`, konfigurace ESLint/Prettier. | `UI-004`, `UI-008`, `UI-014`, `UI-015` |
| **K04** | C | P0 | Security & privacy: secrets, XSS/injection, bezpečnost importu/exportu, oprávnění, bezpečné logy, server-side validace, anonymizace, cloud consent | PARTIAL | `STATIC`: kompletní revize `ui/src/**/*.ts(x)` (0 `dangerouslySetInnerHTML`/`eval`), `ui/src/App.tsx:14`, `ui/src/i18n/cs/datasets.ts:37,61` | FE: bez XSS a bez ukládání secrets; BE: nepřipojeno (`NOT_VERIFIED`) | **Splněno ve FE:** žádné XSS vektory, bezpečné `encodeURIComponent`, žádné secrets v browseru, označení pseudonymů a neověřeného `data_kind`. **Chybí:** autentizace/RBAC, server-side validace, cloud transfer consent & anonymizace, ochrana CSV exportu proti formula injection (až vznikne CSV), fallback pro non-HTTPS `crypto.subtle`/`randomUUID`. | `UI-009`, `UI-010`, `UI-005` |
| **K05** | N | P1 | Testy kritických user journeys, build/typecheck/lint, stabilita po chybě/reloadu | NOT_VERIFIED | `STATIC`: `ui/package.json:6-11`, `ui/src/run/reducer.test.ts` (4 testy), `ui/src/api/mock/adapter.test.ts` (6 testů) | FE: 10 unit/mock testů existuje v kódu, 0 UI/E2E testů, 0 linter; spuštění = `NOT_VERIFIED` | **Staticky ověřeno:** chybí komponentové/React testy, E2E testy i lint skript. **Neověřeno (`NOT_VERIFIED`):** build (`tsc --noEmit && vite build`) ani `vitest run` nelze spustit bez `ui/node_modules`. | `UI-015` |

---

## 4. Detailní revize jednotlivých obrazovek

### 4.1 Dashboard *(neexistuje)*
- **Stav:** Obrazovka ani route `#/dashboard` v `ui/src/App.tsx` neexistuje (`MISSING_TARGET_FEATURE` pro `B01`, `B02`).
- **Co je jinde:** Část agregací je rozptýlena na `ImportScreen` (počty entit), `MonitorScreen` (přiřazeno/celkem, otevřené případy, metriky běhu), `ResultScreen` (validace, výběr dokončených běhů) a v horní liště (`App.tsx:59-64`: tlačítko na čekající eskalaci). Chybí přehled posledních běhů, dostupnosti providerů, tokenů a nákladů.

### 4.2 Timetable *(neexistuje jako samostatná obrazovka; sdílená komponenta `Schedule.tsx`)*
- **Kde žije:** `ui/src/components/Schedule.tsx` a `ui/src/components/scheduleModel.ts` jsou vloženy do tří obrazovek: náhled existujícího rozvrhu v `ImportScreen.tsx:257`, průběžný rozvrh v `MonitorScreen.tsx:328` a výsledný rozvrh v `ResultScreen.tsx:325`.
- **Co funguje (staticky):**
  - Dynamický kalendář řazený chronologicky dle `start_minute` s automatickými řádky přestávek (`scheduleModel.ts:6-15`) a libovolnou množinou dnů (`scheduleModel.ts:17`).
  - Pohledy `Celý rozvrh`, `Skupina`, `Agent`, `Učitel`, `Místnost` (`Schedule.tsx:22`) + textový filtr.
  - Zřetelné vizuální i textové odlišení potvrzených přiřazení (`potvrzeno`), návrhů agentů (`návrh A:x`, přerušovaný rámeček), konfliktů (`konflikt`), tvrdých zámků (`tvrdý zámek`), interní ochrany (`interní ochrana` + `dočasné povolení přesunu`) a přesunutých událostí (`přesunuto`).
  - Dedikovaný stránkovaný seznam nepřiřazených událostí (`Schedule.tsx:181-196`) a plně klávesnicově přístupný inline detail události s návratem fokusu po Escape/zavření (`Schedule.tsx:34-45,198-253`).
  - Sdílená událost má jeden `event_id` a počítá se jednou (`assignedCount`, `scheduleModel.ts:48`).
- **Co chybí / vady:**
  - Žádné víceperiodové události (`Schedule.tsx:170`, potvrzeno v `ui/README.md:102`).
  - Chybí pohledy `Student`, `Budova`, `Předmět`, kombinované filtry, reset filtrů a vyhledávání podle učitele/místnosti/skupiny (`Schedule.tsx:55-60`).
  - Striktně read-only: chybí drag & drop, formulář ručního návrhu přesunu (`D04`), ovládání zámků (`D05`) i AI asistent (`E01`).
  - Chybí souhrnný počet přesunutých událostí a tabulka rozdílů (`D06`).
  - Výkon: žádná memoizace `items`, `O(periods × days × events)` filtrování v renderu (`Schedule.tsx:170`), bez virtualizace ve výchozím pohledu `all` (`UI-014`).
  - Duplicitní React klíč `key={`${ev.event_id}-${proposalBy ?? 'board'}`}` (`Schedule.tsx:88`), pokud tentýž agent publikuje dva různé návrhy se stejnou událostí; `sel`/`view`/`q` se neresetují při změně `ds` (`UI-004`).

### 4.3 Datasets (`#/datasets` — `ui/src/screens/ImportScreen.tsx`)
- **Co funguje (staticky):**
  - Dropzone pro ZIP a výběr adresáře, blokace importu během aktivního běhu (`locked = isActive(s.run)`), explicitní oddělení demo voliče scénářů (`mock-box`) s pravdivým vysvětlením, že demo obsah souboru nečte.
  - Průběh validace bran `G0–G6` s ikonami a stavy, `IssueTable` (závažnost, zpráva, kód, soubor, JSON Pointer, ID entity) a stažení diagnostického JSON reportu (`ImportScreen.tsx:201-228`).
  - Odmítnutý import zachová předchozí aktivní dataset a jasně o tom informuje (`ImportScreen.tsx:211`).
  - Přehled metadat aktivního datasetu (včetně poctivého popisku „Deklarovaný původ dat (neověřeno)“), počty entit, prohlížeč `Browser` s hledáním a stránkováním a náhled `existing_schedule`.
- **Co je mock:** Celý `importDataset` / `getImport` / `getDataset` běží nad `createMockApi` (`adapter.ts:177-209`); nahrané soubory se vůbec nečtou.
- **Co chybí / vady:**
  - Prázdný drop (např. přetažení textu bez souborů) zavolá `send([])` a spustí `importDataset([])` (`ImportScreen.tsx:152`, `UI-007`).
  - `Browser` nezobrazuje `courses` (přestože jsou v `Dataset`), `events`, `buildings`, `agents`, vybavení, dostupnosti ani cestovní matici (`C03`, `UI-012`).
  - `Browser` filtruje `ds.components` na každém renderu i když je zvolen jiný typ entity, a uvnitř mapování provádí vnořené `ds.events.filter` a `ds.sections.filter` (`ImportScreen.tsx:74,99,115`, `UI-014`).
  - Stránkování `usePaged` neresetuje `limit` při změně vyhledávacího dotazu `q` nebo přepnutí `kind` (`UI-013`).

### 4.4 Planning (`#/planning` — `ConfigScreen.tsx` a `MonitorScreen.tsx`)
Obrazovka `#/planning` dynamicky přepíná mezi `ConfigScreen` (když není aktivní `s.run`) a `MonitorScreen` (když je `s.run` a `s.runDataset` načten).

- **Konfigurace běhu (`ConfigScreen.tsx`):**
  - **Co funguje:** Výběr 3 režimů (`fresh`, `replan`, `validate_existing`) s dynamickým zakázáním dle `caps.modes` a přítomnosti `existing_schedule`; volba plánovače (`multiagent`/`centralized`); validace celočíselného časového rozpočtu vůči `caps.time_budget_s`; checkbox `penalize_changes` jen pro `replan`; živý preflight brány G6 (`api.checkRun`); souhrn před spuštěním; ochrana proti dvojkliku (`starting` + idempotentní `request_id`); zobrazení kontextu navazujícího běhu (`s.draft.parent_run_id`, `parent_case_id`, `feedback_ids`).
  - **Co chybí / vady:**
    - `checkRun` neposílá zvolený `planner`, `time_budget_s`, `penalize_changes` ani `feedback_ids` (`ConfigScreen.tsx:52`, `UI-007`).
    - Pokud `caps.planners` vrátí prázdné pole, `blocked` nekontroluje `!planner` (`ConfigScreen.tsx:67`, `UI-007`).
    - Chybí pokročilé parametry (`F02`: seed, iterace, vyjednávací strategie, limit konfliktů, modely/role, temperature `0.01`) a měkké váhy (`F03`) i rozlišení rule-based vs. LLM-assisted multi-agent (`F01`).
- **Monitoring běhu (`MonitorScreen.tsx`):**
  - **Co funguje:** Horní `runbar` (stav s ikonou, dataset, `run_id`, režim, fáze, živý časovač `Elapsed`), potvrzovací dialog pro `STOP` s řízením fokusu a Escape zavřením, poctivé sdělení že `Pause/Resume` není podporováno, neurčitý `progressbar` bez smyšlených procent, 10 ukazatelů běhu (nehlášené jako `nedostupné`), 4-panelový desktop layout (`agents`, `schedule`, `conflicts`, `timeline`) s degradací na záložky pod `1100px`.
  - **Co je mock:** Přehrávání skriptů ze `scripts.ts` (`decision_source: 'MOCK_REPLAY'`), explicitně označené odznakem `DEMO / MOCK události`.
  - **Co chybí / vady:**
    - Chybí automatický reconnect při ztrátě streamu (`UI-003`).
    - `Agents` přepočítává filtry přes celé `events` pro každého agenta při každém RAF snímku (`MonitorScreen.tsx:43-50`, `UI-014`).
    - `Timeline` při zapnutém `autoScroll` násilně skočí na konec i při manuálním posunu nahoru; chybí filtr podle iterace a reset filtrů (`UI-013`).

### 4.5 Agents *(součást `MonitorScreen.tsx:36-82`, samostatná obrazovka neexistuje)*
- **Co funguje:** Dynamický seznam z `run.agents` a `ds.agents`, zřetelné oddělení arbitra („zvláštní role, nevlastní předměty“), počty vlastněných a konfliktních událostí, rozbalovací detail (zastupovaná skupina, politika, poslední akce, výukové komponenty, otevřené nabídky, historie akcí se `SourceBadge`), korektní prázdný stav pro centralizovaný běh / validaci.
- **Co chybí:** Samostatná obrazovka/graf interakcí (`G01`), rozlišení lokálního solveru vs. LLM u agenta, sdílené read-only události, per-agent tokeny/latence/model (`G02`).

### 4.6 Conflicts a eskalace (`MonitorScreen.tsx:84-113` + `#/planning/case/:case_id` — `CaseScreen.tsx`)
- **Co funguje (jedna z nejsilnějších částí aplikace):**
  - Seznam konfliktů řadí `WAITING_FOR_HUMAN` nahoru a `RESOLVED` dolů (`MonitorScreen.tsx:88`), zobrazuje `case_id`, stav, typ a pravidlo, dotčené události s aktuálním slotem, pokusy a poslední neúspěch.
  - `CaseScreen` přebírá autoritativní `CaseDossier` z backendu: identita, `transfer` detail (k dispozici vs. potřeba minut), tabulka dotčených událostí se zámky, rozlišení ověřených/neověřených faktů a argumentů, seznam `unknowns`, chronologická historie pokusů, `closure` (jasně odlišuje vyčerpání pokusů od důkazu neřešitelnosti!), karty alternativ s před/po tabulkou a stavem ověření.
  - Rozhodovací formulář nabízí **výhradně** `allowed_actions` z backendu (zakázané akce s vysvětlením důvodu), vyžaduje povinný komentář kde je předepsán, resetuje potvrzovací checkbox při změně `board_revision` (`CaseScreen.tsx:49`), odesílá `expected_board_revision` a idempotentní `request_id`, a při `REQUIRES_NEW_RUN` umožňuje připravit navazující běh po ukončení stávajícího.
- **Co chybí / vady:**
  - **Chyba resetu stavu při změně `caseId` (`CaseScreen.tsx:21-46`, `UI-004`):** Přímý přechod z jednoho případu na jiný bez odmontování komponenty neresetuje `dos`, `action`, `altId`, `comment`, `confirmed`, `reply` ani `error`.
  - Vše běží jen nad statickým `labDossier` z `fixture.ts:217-277`; chybí reálná integrace arbitra a případných prioritních metrik (`H02`).

### 4.7 Výsledek a připomínky (`#/result` — `ui/src/screens/ResultScreen.tsx`) *(nalezená obrazovka navíc oproti základnímu seznamu)*
- **Co funguje:**
  - Přepínač dokončených běhů (`#run-pick`), obranná kontrola verdiktu `VALID_COMPLETE` (vyžaduje 0 chybějících, 0 tvrdých porušení a `independent_replay === 'PASSED'`, jinak degraduje na `UNKNOWN` — `ResultScreen.tsx:249-250`), odlišení `validate_existing` bez solveru, rozpad porušení podle pravidel H01–H11 s proklikem z rozvrhu přímo na konkrétní porušení (`#violation-v*`).
  - `FeedbackPanel` umožňuje kliknutím na událost v rozvrhu předvyplnit připomínku (`onFeedback`), zobrazuje automatickou vazbu na `run_id`/`snapshot_id`/`board_revision`, vyžaduje potvrzení strukturované interpretace a teprve poté dovolí vybrat připomínky pro navazující běh (přičemž `NEEDS_NEW_DATASET` je zakázáno s důvodem).
  - Sekce Export s označením neúplného výstupu (`f.incomplete`).
- **Co chybí / vady:**
  - **Kritická stavová chyba (`UI-004`):** `FeedbackPanel` a `Schedule` nemají `key={runId}` — při přepnutí běhu v `#run-pick` zůstává rozpracovaný formulář (včetně `eventIds` z jiného datasetu!) a otevřený detail události z předchozího běhu.
  - **Chyba režimu navazujícího běhu (`ResultScreen.tsx:357`, `UI-004`):** Tlačítko „Připravit nový běh“ přebírá `mode: run.config.mode` — pokud šlo o `validate_existing`, předvyplní znovu `validate_existing`, který připomínky nepoužívá.
  - Chybí CSV export (`UI-005`), počet změn a tabulka diffu (`UI-012`), `reload` má drobný race condition při rychlém přepnutí běhů (`ResultScreen.tsx:216`).

### 4.8 AI assistant *(neexistuje)*
- **Stav:** Samostatný chat/asistent v rozvrhu pro český volný text neexistuje (`E01`, `E03` = `FAIL`). Částečnou náhradou v UI 1.0 je pouze formulář `FeedbackPanel` na `ResultScreen`, který však explicitně odmítá zpracovávat volný text jako instrukci pro model (`result.tsx:82`) a nepodporuje zadání nedostupnosti předmětu/učebny ani `NEEDS_CLARIFICATION` (`UI-011`).

### 4.9 Analytics *(neexistuje)*
- **Stav:** Obrazovka neexistuje (`I02` = `FAIL`, `MISSING_TARGET_FEATURE`). `RunResult.soft_metrics` má připravený datový typ (`types.ts:266`) a jednořádkový výpis v `ResultScreen.tsx:294`, ale v mocku je vždy `null`.

### 4.10 Experiments *(neexistuje)*
- **Stav:** Obrazovka ani kontrakty neexistují (`I03` = `FAIL`, `MISSING_TARGET_FEATURE`).

### 4.11 History *(neexistuje jako samostatná obrazovka; minimální výběr v `ResultScreen.tsx`)*
- **Stav:** Existuje pouze `<select id="run-pick">` nad dokončenými běhy aktuální `sessionStorage` (`ResultScreen.tsx:263-270`). Chybí samostatná obrazovka historie běhů, perzistence po zavření okna/restartu, prohlížení logů/časové osy starších běhů a správa verzí rozvrhu s diffem/návratem (`I04` = `PARTIAL`).

### 4.12 Settings / Provider management *(neexistuje)*
- **Stav:** Kompletně chybí obrazovka, routa, typy, API kontrakty i jakákoli logika pro providery (Ollama, Google AI Studio, OpenRouter, Cloudflare Workers AI, Groq), správu klíčů, registr modelů, health check, budget/kvóty/fallback, výchozí temperature `0.01`, jazyk i tmavý režim (`J01–J05` = `FAIL`, `UI-009`).

---

## 5. User journeys a funkční testy

### 5.1 Build, typecheck, lint a automatizované testy

| Kontrola | Příkaz / konfigurace | Exit code / stav | Souhrn a důkaz |
|---|---|---|---|
| **Instalace závislostí** | `ls ui/node_modules` | `NOT_VERIFIED` (`node_modules` neexistuje) | `ui/node_modules` chybí; `npm install` je pravidly auditu zakázáno (`<isolation_and_safety>`). |
| **Typecheck + Production build** | `npm run build` (`tsc --noEmit && vite build` v `ui/package.json:8`) | `SKIPPED / NOT_VERIFIED` | Nelze spustit bez `node_modules` (`tsc` ani `vite` nejsou lokálně dostupné). |
| **Unit a mock-integrační testy** | `npm test` (`vitest run` v `ui/package.json:10`) | `SKIPPED / NOT_VERIFIED` | Nelze spustit bez `node_modules` (`vitest` není dostupný). Staticky ověřeno: existují 2 testovací soubory s celkem **10 testy** — `ui/src/run/reducer.test.ts` (4 testy: AC02, AC04, AC05, AC10) a `ui/src/api/mock/adapter.test.ts` (6 testů: AC01, AC02, AC03, AC04, AC06, AC07, AC08, AC09, AC11). **Chybí 100 % komponentových React testů i E2E testů.** |
| **Lint / formátování** | *(není definováno v `ui/package.json`)* | `NOT_CONFIGURED` | V `ui/package.json` není žádný `lint` ani `format` skript a v projektu chybí ESLint/Biome/Prettier konfigurace. |
| **Vizuální a responzivní audit v prohlížeči (`1440×900`, `1024×768`)** | Playwright / headless browser | `SKIPPED / NOT_VERIFIED` | Není dostupný Vite dev server (chybí `node_modules`) ani `playwright`. Statická analýza CSS není náhradou za vizuální kontrolu. |

### 5.2 Kritické user journeys (statické ověření kódu vs. nespustitelnost runtime)

Protože nebylo možné spustit dev server ani Vitest, všechny níže uvedené scénáře mají výsledek běhu `NOT_VERIFIED` (dynamicky) doplněný o přesné **statické posouzení** kódu:

| Scénář | Předpoklady | Postup (statická revize kódu) | Očekávaný výsledek | Skutečnost (staticky v kódu) | Stav běhu | Důkaz |
|---|---|---|---|---|---|---|
| **J1: Import validního a nevalidního datasetu** | Real backend nebo izolovaný mock | Revize `ImportScreen.tsx`, `store.ts:97-122`, `adapter.ts:177-205`, `adapter.test.ts:25-37` | Validní aktivuje snapshot; nevalidní zobrazí G0–G6 chyby a zachová předchozí dataset | V mocku funguje přes volič scénářů (`valid`/`rejected`); nahrané soubory se však nečtou; prázdný drop spustí `importDataset([])`. | `NOT_VERIFIED` *(staticky `PARTIAL` nad mockem)* | `ImportScreen.tsx:148-228`, `adapter.ts:177-205` |
| **J2: Přepínání filtrů a detailu rozvrhu** | Načtený dataset / rozvrh | Revize `Schedule.tsx:22-60,198-253`, `scheduleModel.ts` | Přepínání pohledů, vyhledávání, reset filtrů, otevření/zavření detailu klávesnicí | 5 pohledů + hledání + přístupný detail s Escape fungují v kódu; chybí pohledy student/budova/předmět, kombinace a reset filtrů; stav se neresetuje při změně `ds`. | `NOT_VERIFIED` *(staticky `PARTIAL`)* | `Schedule.tsx:22-60,198-253` |
| **J3: Režimy `fresh` / `replan` / `validate_existing`** | Dataset s a bez `existing_schedule` / zámků | Revize `ConfigScreen.tsx`, `adapter.ts:119-135,216-259`, `adapter.test.ts:39-55` | Explicitní výběr, blokace `fresh` se zámky a konfliktních zámků v `replan`, validace bez solveru | V UI + mocku korektně modelováno; `checkRun` ale neposílá `planner`/`budget`; chybí napojení na reálný backend. | `NOT_VERIFIED` *(staticky `PARTIAL` nad mockem)* | `ConfigScreen.tsx:47-111`, `adapter.ts:119-135` |
| **J4: Konflikt a práce se zámky** | Aktivní `replan` / `fresh` běh | Revize `Schedule.tsx:103-107`, `CaseScreen.tsx`, `fixture.ts:273` | Rozlišení tvrdého a interního zámku, zobrazení konfliktu, ruční návrh přesunu / lock toggle | Zobrazení konfliktů a obou typů zámků je čisté; ruční přesun (`D04`) a lock/unlock tlačítka v rozvrhu (`D05`) chybí. | `NOT_VERIFIED` *(staticky `PARTIAL`)* | `Schedule.tsx:2,104-106`, `fixture.ts:273` |
| **J5: Textový požadavek s potvrzením / nejednoznačností** | Otevřený rozvrh / výsledek | Revize `ResultScreen.tsx:21-202`, `adapter.ts:360-399`, `adapter.test.ts:116-129` | Český volný text nedostupnosti -> interpretace -> editace/potvrzení / `NEEDS_CLARIFICATION` | AI chat v rozvrhu chybí; `FeedbackPanel` na `ResultScreen` umí pouze strukturovanou měkkou preferenci + jednoklikové potvrzení (`NEEDS_CLARIFICATION` a editace chybí; mock vše značí `NOT_APPLIED`). | `NOT_VERIFIED` *(staticky `FAIL` pro E01 / `PARTIAL` pro E02)* | `ResultScreen.tsx:21-202`, `result.tsx:82` |
| **J6: Plánování, reload, reconnect, chyba a cancel** | Aktivní běh v `MonitorScreen` | Revize `store.ts:44-94,132`, `MonitorScreen.tsx:219-293`, `reducer.ts`, `reducer.test.ts` | Neblokující stream, potvrzené STOP, obnova po reloadu a výpadku spojení, čistá chyba | STOP + potvrzení + idempotence + `applyEvent` (dedup/gap/foreign) + reload z `sessionStorage` fungují v kódu; chybí auto-reconnect streamu, hrozí race v `connect()` a zamrznutí `init()` při chybě. | `NOT_VERIFIED` *(staticky `PARTIAL`)* | `store.ts:44-94`, `MonitorScreen.tsx:231-293` |
| **J7: Eskalace a lidské rozhodnutí** | Eskalovaný případ `case-02` po 5 pokusech | Revize `CaseScreen.tsx`, `adapter.ts:310-354`, `scripts.ts:146-176`, `adapter.test.ts:57-114` | Zobrazení dossieru, ochrana před `STALE_REVISION` a dvojklikem, schválení `alt-1` -> validní / `alt-2` -> selže ověření / `REQUEST_ALTERNATIVE` -> handoff | Kompletně navrženo a napojeno na mock; zjištěn bug neresetovaného stavu při přepnutí `caseId`; bez reálného backendu. | `NOT_VERIFIED` *(staticky `PARTIAL` nad mockem)* | `CaseScreen.tsx:17-328`, `adapter.ts:310-354` |
| **J8: Export a historie běhů** | Dokončený běh v `ResultScreen` | Revize `ResultScreen.tsx:204-270,368-379`, `ui.tsx:96-101`, `adapter.ts:145-170` | CSV + JSON export s manifestem a označením draftu; perzistentní historie a přepínání | JSON export + manifest + SHA-256 + draft badge existují v mocku; **chybí CSV export**, `download()` synchronně revokuje URL; přepnutí běhu neresetuje `FeedbackPanel`/`Schedule`; bez perzistentní DB historie. | `NOT_VERIFIED` *(staticky `PARTIAL`)* | `ResultScreen.tsx:204-270,368-379`, `ui.tsx:96-101` |
| **J9: Provider config, kvóta a fallback** | Settings / provider vrstva | Kontrola celého `ui/src/` | Konfigurace Ollama/cloud provideru s fake klíčem, health check, kvóta, fallback | **Celá oblast neexistuje** (žádná obrazovka, žádné API metody ani mock). | `SKIPPED` *(funkce neexistuje — `FAIL`)* | `ui/src/App.tsx:12`, `ui/src/api/types.ts` |

---

## 6. Nálezy a rizika

### A. Security a Privacy

#### `UI-009` [BLOCKER] Kompletní absence vrstvy Settings, správy LLM providerů, secrets, kvót, rozpočtu a cloud/privacy policy
- **Související požadavky:** `J01`, `J02`, `J03`, `J04`, `J05`, `K04`, `B02`, `E04`, `F02`
- **Popis:** V aplikaci neexistuje obrazovka Settings ani žádný datový model či API kontrakt pro správu poskytovatelů (Ollama URL, Google AI Studio, OpenRouter, Cloudflare Workers AI, Groq), maskované ukládání API klíčů na backendu, registr modelů, bezpečný health check bez spuštění placené inference, rozpočtové/kvótové limity, fallback policy ani explicitní souhlas s přenosem dat do cloudu.
- **Důkaz:** `ui/src/App.tsx:12` (`NAV` má jen 3 položky), `ui/src/api/types.ts:1-299` (žádné typy pro providery/modely/kvóty/secrets), `ui/README.md:106`.
- **Reprodukce:** Otevřít aplikaci -> v navigaci neexistuje žádná cesta ke konfiguraci providerů, modelů ani kvót.
- **Skutečné vs. očekávané chování:** Skutečné: nulová podpora; metriky `llm_calls`/`llm_tokens`/`llm_latency_ms` jsou vždy `null`. Očekávané: plná server-side řízená správa providerů, maskované secrets, budget guard před voláním, explicitní opt-in pro cloud/paid, výchozí `temperature: 0.01` pro rozhodovací role.
- **Dopad:** Bez této vrstvy nelze bezpečně provozovat multiagentní LLM režim ani chránit uživatele před únikem osobních dat či nechtěnou placenou útratou.
- **Příčina:** Nebylo součástí implementace UI 1.0 prototypu.
- **Návrh opravy:** Definovat backendové API kontrakty (provider CRUD, masked secret status, non-billing health check, model registry, policy/quota limits, usage log) a implementovat samostatnou obrazovku `SettingsScreen` bez ukládání klíčů v prohlížeči.
- **Akceptační test:** Přidání lokální Ollama URL + fake cloud klíče (vrátí jen maskovaný stav, klíč nikdy není v `localStorage`/`sessionStorage`/DOM/exportu); pokus o placený fallback bez opt-in je zablokován; vyčerpaná kvóta zobrazí jednoznačnou chybu.
- **Závislost:** `backend` + `API kontrakt` + `frontend` + `spec`.

#### `UI-010` [HIGH] Absence autentizace, autorizace (RBAC) a závislost Web Crypto / `randomUUID` na Secure Contextu
- **Související požadavky:** `J02`, `K01`, `K04`, `D05`
- **Popis:** Frontend neřeší přihlášení, identitu operátora (`adapter.ts:378` natvrdo vrací `author: 'operátor'`), role ani ochranu před neautorizovaným zásahem při síťovém nasazení. Navíc `store.ts:41` (`crypto.randomUUID()`) a `adapter.ts:24` (`crypto.subtle.digest`) vyžadují prohlížečový Secure Context (`https://` nebo `localhost`) — při spuštění přes LAN HTTP (`http://192.168.x.x:5173`) způsobí pád při startu běhu, odeslání rozhodnutí či importu.
- **Důkaz:** `ui/src/store.ts:41`, `ui/src/api/mock/adapter.ts:24,378`, `ui/README.md:108`.
- **Reprodukce:** Otevřít aplikaci po HTTP na jiné než loopback adrese -> kliknout „Načíst ukázkový dataset“ nebo „Spustit běh“ -> `TypeError: crypto.subtle is undefined` / `crypto.randomUUID is not a function`.
- **Skutečné vs. očekávané chování:** Skutečné: nechráněné volání `crypto.subtle`/`randomUUID`, žádná auth vrstva. Očekávané: jasná podpora auth/RBAC podle deploymentu (lokální single-user vs. remote multi-user) a bezpečný fallback/upozornění pro non-HTTPS kontext.
- **Dopad:** Riziko neoprávněných zásahů do rozvrhu při sdíleném nasazení; pád aplikace na ne-localhost HTTP.
- **Návrh opravy:** Zahrnout auth/session stav do `Capabilities` (např. `auth_mode`, `current_user`, `permissions`), přenášet autorizaci přes `HttpOnly` cookie/backend session (nikoli token v `localStorage`), a u `newId` použít fallback na `crypto.getRandomValues`.
- **Akceptační test:** Při `401/403` z backendu UI zobrazí srozumitelný stav bez ztráty dat; `newId()` funguje i bez `crypto.randomUUID`.
- **Závislost:** `backend` + `frontend` + `spec` (deployment model).

---

### B. Correctness a funkční integrace

#### `UI-001` [BLOCKER] Chybějící reálný backend adaptér — 100 % funkcí běží jen nad in-browser mockem
- **Související požadavky:** `C01`, `C02`, `C04`, `C05`, `D05`, `D07`, `E02`, `E04`, `F01`, `F04`, `H01`, `H02`, `H03`, `I01`, `I04`, `K01`, `K02`
- **Popis:** Jediným registrovaným adaptérem v `ui/src/api/index.ts:9` je `createMockApi`. Neexistuje žádný `fetch`/SSE/WebSocket klient, `importDataset` zcela ignoruje nahrané soubory (`adapter.ts:177-184`), plánování přehrává pevné skripty ze `scripts.ts` a validátor v `fixture.ts:166-201` pokrývá jen 5 z 11 pravidel (chybí dostupnost, vybavení, cestovní časy).
- **Důkaz:** `ui/src/api/index.ts:1-9`, `ui/src/api/mock/adapter.ts:177-205`, `ui/src/api/mock/fixture.ts:166-201`, `ui/README.md:5,83-97`.
- **Reprodukce:** Nahrát libovolný reálný ZIP dataset v `#/datasets` -> aplikace jej nepřečte a vrátí syntetický `cfai-demo-min`.
- **Skutečné vs. očekávané chování:** Skutečné: lokální simulace v `sessionStorage`. Očekávané: přepínatelný HTTP/SSE adaptér napojený na autoritativní backend CampusFlow (přičemž mock režim zůstává izolován pouze pro demo/testy).
- **Dopad:** Aplikaci nelze použít na žádných reálných ani syntetických datech mimo pevně zadrátovaný scénář.
- **Příčina:** UI vzniklo jako samostatný prototyp v oddělené větvi před dohodnutím finálního API kontraktu.
- **Návrh opravy:** Zrevidovat `ui/src/api/types.ts` proti skutečnému backendu (`engine`), implementovat `ui/src/api/http/adapter.ts` (REST + SSE + `AbortController` + auth/error mapping) a volit adaptér explicitně přes build/env konfiguraci (např. `VITE_API_BASE_URL`), nikoli napevno mockem.
- **Akceptační test:** E2E průchod (import reálného datasetu -> G0–G6 -> start run -> živý SSE stream -> nezávislá validace -> export) s `capabilities.mock === false`.
- **Závislost:** `API kontrakt` + `backend` + `frontend`.

#### `UI-002` [HIGH] Neošetřené selhání `init()` a `sessionStorage`/`JSON.parse` trvale zablokují aplikaci v skeleton stavu
- **Související požadavky:** `A02`, `K02`, `K03`
- **Popis:** Při startu aplikace (`main.tsx:7` -> `store.ts:44-60`) nejsou `JSON.parse(sessionStorage.getItem(KEY) ?? '{}')`, `await api.getCapabilities()` ani `await api.listRuns()` ošetřeny `try/catch`. Jakákoli chyba (nedostupný backend, HTTP 500, neplatný JSON v `sessionStorage`, `SecurityError` v přísném anonymním režimu nebo `QuotaExceededError` v `set()` na řádku 36) způsobí neošetřené odmítnutí Promise, `state.ready` zůstane navždy `false` a uživatel vidí pouze nekonečný šedý `<div className="skeleton" />` (`App.tsx:76-77`).
- **Důkaz:** `ui/src/main.tsx:7`, `ui/src/store.ts:36,44-52`, `ui/src/App.tsx:76-77`, `ui/src/api/mock/adapter.ts:43-44`.
- **Reprodukce:** Zapsat nevalidní řetězec do `sessionStorage['cfai.ui']` nebo vrátit HTTP 503 z `GET /capabilities` -> obnovit stránku -> aplikace se nikdy nenačte a nezobrazí chybu ani tlačítko „Zkusit znovu“.
- **Skutečné vs. očekávané chování:** Skutečné: tichá unhandled rejection, permanentní loading skeleton. Očekávané: bezpečné parsování s fallbackem, zobrazení chybového/disconnected stavu (`Notice tone="danger"`) a tlačítko pro opětovné připojení.
- **Dopad:** Úplná nepoužitelnost UI při dočasném výpadku backendu při startu.
- **Příčina:** Chybějící `try/catch` v `init()` a `set()` ve `store.ts`.
- **Návrh opravy:** Obalit `sessionStorage` přístup bezpečným helperem, v `init()` zachytit chybu do `state.initError`, nastavit `ready: true` (nebo dedikovaný stav `bootFailed`) a v `App.tsx` zobrazit chybovou hlášku s akcí `Opakovat`.
- **Akceptační test:** Unit test `init()` s rejectujícím `api.getCapabilities()` a s poškozeným `sessionStorage` ověří, že se vykreslí chybový stav s retry, nikoli nekonečný skeleton.
- **Závislost:** `frontend-only`.

#### `UI-003` [HIGH] Chybějící automatický reconnect streamu, race condition v `connect()` a možná ztráta událostí mezi `getRun` a `getEvents`
- **Související požadavky:** `F04`, `F05`, `K02`
- **Popis:** Ve `store.ts` jsou čtyři související vady správy streamu:
  1. Když `api.subscribe` zavolá `onDisconnect` (`store.ts:69`), nastaví se pouze `connection: 'stale'`. Neexistuje žádný reconnect s backoffem ani manuální tlačítko „Znovu připojit“ — znovu se připojuje pouze při browserové události `window.online` (`store.ts:59`), která se při restartu serveru nebo výpadku SSE vůbec nevyvolá!
  2. `connect()` (`store.ts:63-70`) nemá sekvenční token ani `AbortController`. Souběžná volání (např. při detekci `gap` v `flush()` a současném `online` nebo novém `startRun`) mohou přepsat novější stav starší odpovědí a zanechat aktivní předchozí odběr (leak subscription).
  3. `Promise.all([api.getRun(runId), api.getEvents(runId, 0)])` (`store.ts:66`) volá oba endpointy souběžně. Na reálném běžícím backendu může `getEvents` skončit na `seq=10`, zatímco `getRun` mezitím vrátí `cursor=12` -> události `11` a `12` se do `state.events` nikdy nedostanou, protože `subscribe` začíná až za `cursor=12`.
  4. `connect(runId)` volané z `flush()` při `gap` (`store.ts:86`) a z `online` listeneru (`store.ts:59`) nemá `.catch()` ani limit opakování (hrozí unhandled rejection nebo nekonečná smyčka reconnectů).
- **Důkaz:** `ui/src/store.ts:58-94`.
- **Reprodukce:** Simulovat `onDisconnect()` na aktivním běhu bez odpojení síťové karty -> UI zůstane navždy ve stavu `stale` s blokovanými tlačítky STOP/rozhodnutí. Nebo vrátit `getRun().cursor > max(getEvents().seq)` -> mezera v historii na časové ose.
- **Skutečné vs. očekávané chování:** Skutečné: trvalý `stale` stav, možná ztráta událostí a souběhové přepisy. Očekávané: sekvenční načtení `getRun` -> `getEvents(0..cursor)` (nebo atomický snapshot + doplnění chybějících `seq`), `connectToken`/`AbortController` a řízený reconnect s exponenciálním backoffem + manuálním tlačítkem.
- **Dopad:** Zaseknuté monitorování živého běhu a nekonzistentní auditní časová osa po připojení reálného SSE backendu.
- **Návrh opravy:** Zrušit souběh tokenem/abortem, načíst nejdříve `getRun(runId)` a následně `getEvents(runId, 0)` (případně dotáhnout chybějící do `run.cursor`), doplnit backoff reconnect + tlačítko „Obnovit spojení“ v `App.tsx`/`MonitorScreen.tsx`.
- **Akceptační test:** Unit test `store.ts` pro: výpadek `onDisconnect` -> automatický reconnect; pomalé starší `connect()` ne přepíše novější; `getRun` předbíhající `getEvents` neztratí žádný `seq`.
- **Závislost:** `frontend-only` (sladit se SSE kontraktem).

#### `UI-004` [HIGH] Neresetovaný stav formulářů při přepnutí běhu (`ResultScreen`) nebo případu (`CaseScreen`) a chybný předvyplněný režim navazujícího běhu
- **Související požadavky:** `H03`, `I04`, `K03`, `D03`
- **Popis:**
  1. V `ResultScreen.tsx:325,328` nejsou `<Schedule>` ani `<FeedbackPanel>` opatřeny `key={runId}`. Při přepnutí jiného běhu v `#run-pick` zůstávají v `FeedbackPanel` vyplněné `eventIds`, `target`, `day`, `period`, `room`, `text` a `error` (případně ID z jiného datasetu!) a v `Schedule` zůstává otevřený detail události z předchozího běhu.
  2. V `ResultScreen.tsx:357` tlačítko „Připravit nový běh“ předává `mode: run.config.mode`. Pokud uživatel přidal a potvrdil připomínku nad výsledkem z režimu `validate_existing`, předvyplní se v `ConfigScreen` opět `validate_existing` (který nespouští plánovač ani nevyužívá připomínky!).
  3. V `CaseScreen.tsx:21-46` se při změně prop `caseId` neresetuje `dos`, `action`, `altId`, `comment`, `confirmed`, `reply` ani `error` — po dobu načítání i po něm může zůstat rozpracované rozhodnutí nebo stará odpověď z jiného případu.
- **Důkaz:** `ui/src/screens/ResultScreen.tsx:206-231,325-328,357`, `ui/src/screens/CaseScreen.tsx:21-49`.
- **Reprodukce:** Dokončit běh A (`validate_existing`) a běh B (`fresh`) -> v `ResultScreen` vybrat událost do `FeedbackPanel`, přepnout `#run-pick` na druhý běh -> starý výběr a text zůstanou. U `validate_existing` potvrdit připomínku a kliknout „Připravit nový běh“ -> předvyplní se `validate_existing`.
- **Skutečné vs. očekávané chování:** Skutečné: přenos cizího stavu formuláře napříč běhy/případy a nevhodný předvyplněný režim. Očekávané: čistý reset lokálního stavu při změně `runId`/`caseId` (`key={runId}` / `key={caseId}`), a u navazujícího běhu z připomínek předvyplnit `replan` (existuje-li `existing_schedule`) nebo `fresh`, nikdy `validate_existing`.
- **Dopad:** Riziko odeslání připomínky/rozhodnutí k nesprávnému případu nebo zmatení operátora při přeplánování.
- **Návrh opravy:** Přidat `key={runId}` na `FeedbackPanel` a `Schedule` v `ResultScreen`, `key={caseId}` na `CaseScreen` v `App.tsx:82`, a v `ResultScreen.tsx:357` mapovat `validate_existing` -> `ds.existing_schedule ? 'replan' : 'fresh'`.
- **Akceptační test:** Komponentové testy přepnutí `#run-pick` a změny route `#/planning/case/case-01` -> `case-02`.
- **Závislost:** `frontend-only`.

#### `UI-005` [HIGH] Chybějící CSV export a synchronní `URL.revokeObjectURL` v `download()`
- **Související požadavky:** `D07`, `K04`
- **Popis:** Export nabízí pouze JSON soubory (`schedule.json`, `result_manifest.json`, `report.json`, `validation_report.json`); **CSV export** (explicitní `O/P0` požadavek) zcela chybí. Funkce `download()` v `ui/src/components/ui.tsx:96-101` navíc natvrdo nastavuje MIME typ `application/json` a volá `URL.revokeObjectURL(url)` synchronně ihned po `link.click()`, což může v Safari na macOS/iOS zrušit stahování.
- **Důkaz:** `ui/src/components/ui.tsx:96-101`, `ui/src/api/mock/adapter.ts:145-170`, `ui/src/screens/ResultScreen.tsx:368-379`.
- **Reprodukce:** Otevřít `#/result` -> sekce Export neobsahuje žádný `.csv` soubor.
- **Skutečné vs. očekávané chování:** Skutečné: pouze JSON, fixní MIME, okamžitý revoke. Očekávané: dostupný CSV i JSON export skutečného rozvrhu z backendu (vč. ochrany CSV buněk proti formula injection `=`, `+`, `-`, `@` a UTF-8 BOM/MIME `text/csv;charset=utf-8`), správný MIME typ podle přípony a zpožděné `URL.revokeObjectURL`.
- **Dopad:** Nesplnění základního požadavku `D07` pro práci s rozvrhem v tabulkových nástrojích; riziko nefunkčního stahování v Safari.
- **Návrh opravy:** Rozšířit `ResultFile` o `mime_type` (nebo odvozovat dle přípony), doplnit `schedule.csv` na straně backendu/mocku s neutralizací formula injection a odložit `URL.revokeObjectURL` přes `setTimeout(..., 1000)`.
- **Akceptační test:** Stažení `schedule.csv` i `schedule.json` ověřené pro správný MIME typ, kódování diakritiky, označení draftu u neúplného výsledku a bezpečný escaping buněk začínajících `=`.
- **Závislost:** `backend` + `frontend`.

#### `UI-006` [MEDIUM] Nepodporované víceperiodové události v týdenní mřížce rozvrhu
- **Související požadavky:** `D01`, `C01`
- **Popis:** `Assignment` obsahuje pouze jeden `period_id: number` (`types.ts:32`) a `Schedule.tsx:170` filtruje přesně `it.a.period_id === r.period.period_id`. Výukové bloky delší než 1 perioda (např. 2–3hodinové laboratoře) nelze v mřížce korektně vykreslit ani odlišit jejich trvání.
- **Důkaz:** `ui/src/api/types.ts:29-37`, `ui/src/components/Schedule.tsx:169-172`, `ui/README.md:102`.
- **Reprodukce:** Událost trvající 2 po sobě jdoucí periody nemá v datovém typu pole pro délku/rozsah period a v tabulce se vykreslí jen v jedné buňce.
- **Skutečné vs. očekávané chování:** Skutečné: fixní 1 perioda na událost. Očekávané: podpora `duration_periods` / `period_ids` dle `CampusFlowAI_DATASET_FORMAT_v1.0.md` s odpovídajícím vizuálním rozsahem (`rowSpan` nebo blokem s časem začátku a konce).
- **Dopad:** Zkreslené zobrazení reálných univerzitních rozvrhů s víceslotovými cvičeními/laboratořemi.
- **Návrh opravy:** Po doložení datového kontraktu rozšířit `Assignment`/`PlanEvent` o délku nebo seznam period a upravit mřížku `Schedule.tsx`.
- **Akceptační test:** Unit test + vizuální kontrola 2-periodové události (i přes přestávku, pokud to kalendář dovoluje).
- **Závislost:** `spec` (`CampusFlowAI_DATASET_FORMAT_v1.0.md`) + `backend` + `frontend`.

#### `UI-007` [MEDIUM] Neúplný preflight `checkRun`, chybějící kontrola prázdného `planners` a spuštění importu při prázdném dropu
- **Související požadavky:** `C02`, `F01`, `K02`
- **Popis:**
  1. `ConfigScreen.tsx:52` volá `api.checkRun(snapshotId, { mode, planner: null, time_budget_s: null, penalize_changes: null })`, takže backendová brána G6 nedostává zvolený `planner`, `time_budget_s`, `penalize_changes` ani `feedback_ids`.
  2. `ConfigScreen.tsx:67` v `blocked` nekontroluje `planning && !planner` — při `caps.planners = []` dovolí spustit plánování s `planner: null`.
  3. `ImportScreen.tsx:152,179,180` volá `send([...files])` bez kontroly `files.length > 0`, takže upuštění textu bez souborů (nebo prázdná volba) odešle prázdný `importDataset([])`.
- **Důkaz:** `ui/src/screens/ConfigScreen.tsx:23,52,67`, `ui/src/screens/ImportScreen.tsx:148-153,179-180`.
- **Reprodukce:** Přetáhnout označený text z prohlížeče do dropzone v `#/datasets` -> spustí se import bez souborů.
- **Skutečné vs. očekávané chování:** Očekávané: prázdný výběr/drop se ignoruje (pouze tlačítko „Načíst ukázkový dataset“ smí odeslat prázdný seznam v mocku); `checkRun` dostává aktuální `config`; prázdné `planners` zablokuje start s vysvětlením.
- **Dopad:** Falešné požadavky na reálný backend a pozdní chyby až po kliknutí na „Spustit běh“.
- **Návrh opravy:** Oddělit `sendFiles(files)` (vyžaduje `files.length > 0`) od `sendMockSample()`, předávat plný `config` do `checkRun` (s debounce na `budget`) a přidat kontrolu `planning && !planner` do `blocked`.
- **Akceptační test:** Unit testy na `ConfigScreen` (`planners: []` blokuje start) a `ImportScreen` (drop bez souborů nevolá `api.importDataset`).
- **Závislost:** `frontend-only`.

#### `UI-008` [MEDIUM] Chybí React Error Boundary a `decodeURIComponent` v routeru může shodit celou aplikaci
- **Související požadavky:** `A02`, `K03`
- **Popis:** `App.tsx:23` volá `.map(decodeURIComponent)` nad `location.hash` bez `try/catch`. V `main.tsx` ani `App.tsx` není žádná React Error Boundary — jakákoli renderovací výjimka nebo poškozený hash (např. `#/planning/case/%E0%A4%A`) způsobí úplný pád na bílou obrazovku.
- **Důkaz:** `ui/src/App.tsx:16-24`, `ui/src/main.tsx:8-11`.
- **Reprodukce:** Zadat do adresního řádku `#/planning/case/%` -> `URIError: URI malformed` shodí React strom.
- **Skutečné vs. očekávané chování:** Očekávané: bezpečné dekódování segmentů URL s fallbackem a top-level Error Boundary s možností obnovení pohledu.
- **Dopad:** Ztráta kontextu a bílá obrazovka při neočekávané URL nebo neošetřeném tvaru dat z backendu.
- **Návrh opravy:** Obalit `decodeURIComponent` do helperu `safeDecode` a přidat `ErrorBoundary` v `main.tsx`.
- **Akceptační test:** Render `App` s `location.hash = '#/%'` nevyhodí výjimku a zobrazí bezpečný fallback.
- **Závislost:** `frontend-only`.

---

### C. UX, přístupnost a specifikační rozpory

#### `UI-011` [HIGH] Specifikační rozpor a chybějící AI asistent rozvrhu (český NL vstup nedostupnosti předmětu/učebny)
- **Související požadavky:** `E01`, `E02`, `E03`, `A01`
- **Popis:** Existuje **zásadní rozpor** mezi původními požadavky MVP (`O`: zadání nedostupnosti předmětu nebo učebny v českém volném textu, zobrazení strukturované interpretace s možností editace/zrušení/potvrzení a `NEEDS_CLARIFICATION`, dostupné z rozvrhu) a aktuálním UI 1.0 (`ResultScreen.tsx` + `result.tsx:82`), které AI chat v rozvrhu vůbec nemá a u formuláře připomínek výslovně deklaruje, že volný text není instrukcí pro model a tvrdé změny vstupu (dostupnost učitele/učebny) vyžadují nový dataset mimo aplikaci.
- **Důkaz:** `ui/src/screens/ResultScreen.tsx:21-202`, `ui/src/i18n/cs/result.tsx:82`, `ui/src/api/mock/adapter.ts:381-385`.
- **Reprodukce:** V rozvrhu na `#/planning` ani `#/result` neexistuje chat/NL vstup pro nedostupnost učebny nebo předmětu; odeslání obecného komentáře ve `FeedbackPanel` vrátí `interpretation: null`.
- **Skutečné vs. očekávané chování:** Skutečné: pouze formulář měkkých připomínek na výsledku s 1-tlačítkovým potvrzením (bez editace, bez zrušení, bez `NEEDS_CLARIFICATION`). Očekávané dle `O`: NL panel v kontextu rozvrhu s potvrditelnou a editovatelnou interpretací.
- **Dopad:** Přímý nesoulad s původními požadavky `E01`/`E02`; bez rozhodnutí uživatele nelze určit, zda má UI 1.1 přidat NL vrstvu, nebo zda UI 1.0 záměrně přesunulo tvrdé změny mimo aplikaci.
- **Návrh opravy:** Nejdříve získat **rozhodnutí vlastníka produktu** o rozsahu NL operací (pouze měkké preference vs. i dočasná nedostupnost v replan běhu); poté navrhnout panel asistenta v kontextu rozvrhu s backendovým parserem vracejícím strukturovanou interpretaci, stav `NEEDS_CLARIFICATION` a explicitní tlačítka Upravit / Zrušit / Potvrdit.
- **Akceptační test:** Český dotaz „Učebna Q12 je ve středu odpoledne mimo provoz“ vrátí strukturovaný návrh s ID `R:Q12` a slotem, nejasný dotaz vrátí `NEEDS_CLARIFICATION`, bez potvrzení se nespustí přeplánování.
- **Závislost:** **`rozhodnutí uživatele / spec`** + `backend` + `frontend`.

#### `UI-012` [MEDIUM] Neúplný přehled rozdílů rozvrhu (diff) a chybějící entity v prohlížeči datasetu
- **Související požadavky:** `D06`, `C03`, `I01`
- **Popis:**
  1. V `replan` režimu jsou přesunuté události označeny pouze odznakem `přesunuto` na kartě a řádkem `Referenční stav` v detailu (`Schedule.tsx:107,218`). Chybí souhrnný počet přesunutých událostí, tabulka rozdílů (událost, původní den/perioda/místnost -> nový den/perioda/místnost) a filtr „jen změněné“.
  2. `Browser` v `ImportScreen.tsx:46-138` zobrazuje pouze 5 druhů entit (`components`, `sections`, `groups`, `rooms`, `teachers`). Nezobrazuje `courses` (přestože `ds.courses` již v typu `Dataset` existuje!), `events`, `buildings`, `agents`, kalendář ani chybějící pole kontraktu (vybavení, dostupnosti, cestovní matice).
- **Důkaz:** `ui/src/components/Schedule.tsx:107,218`, `ui/src/screens/ImportScreen.tsx:46-138`, `ui/src/api/types.ts:51-60`.
- **Reprodukce:** Spustit `replan` nad scénářem `existing` -> ve výsledku není nikde uveden celkový počet přesunutých událostí ani seznam rozdílů; v `#/datasets` nelze procházet kurzy, budovy, události ani agenty.
- **Skutečné vs. očekávané chování:** Očekávané: kompaktní panel „Změny proti referenčnímu rozvrhu (N)“ s tabulkou před/po a plné procházení všech entit datasetu s prokliky.
- **Dopad:** Zhoršená auditovatelnost dopadu přeplánování a omezená kontrola vstupního datasetu před spuštěním.
- **Návrh opravy:** Přidat komponentu `ScheduleDiff` (počet změn + tabulka `event_id`, před, po) na `ResultScreen` (a volitelně `MonitorScreen`), a rozšířit `Browser` v `ImportScreen` o `courses`, `events`, `buildings`, `agents`, `calendar` (a další pole po doplnění kontraktu).
- **Akceptační test:** Po `replan` se zobrazí přesný počet přesunutých událostí a jejich seznam před/po; v `Browser` lze vyhledávat všechny entity datasetu.
- **Závislost:** `frontend-only` (pro existující pole `Dataset`), `spec` + `backend` (pro vybavení, dostupnost, cestovní matici).

#### `UI-013` [LOW] Drobné UX/a11y nedostatky: chybějící styl `.badge.info`, agresivní auto-scroll, neresetovaný `usePaged` a absence dark mode / přepínače jazyka
- **Související požadavky:** `A03`, `G03`, `J05`
- **Popis:**
  1. `ui/src/styles.css:115-124` definuje `.badge.ok`, `.badge.warn`, `.badge.danger`, ale **chybí `.badge.info`** — odznaky `tone="info"` (např. `LLM` v `SourceBadge`, `VERIFYING`, `SUBMITTED`, `přesunuto`) tak vizuálně splývají s `neutral`.
  2. `Timeline` (`MonitorScreen.tsx:132-134`) při zapnutém `auto` skočí na konec při každé nové události, i když operátor ručně odscrolloval nahoru.
  3. `usePaged` (`ui/src/components/ui.tsx:76-84`) neresetuje `limit`, když se změní filtrovací dotaz nebo typ entity v `ImportScreen`/`Schedule`.
  4. `index.html:6` a `styles.css:3` uzamykají `color-scheme: light` (bez tmavého režimu) a `i18n/index.ts:9` bez runtime přepínače jazyka (`MISSING_TARGET_FEATURE`).
- **Důkaz:** `ui/src/styles.css:3,115-124`, `ui/src/screens/MonitorScreen.tsx:132-134`, `ui/src/components/ui.tsx:76-84`, `ui/index.html:6`, `ui/src/i18n/index.ts:9`.
- **Dopad:** Nižší čitelnost rozlišení `info` vs. `neutral`, nepohodlné čtení živého logu, absence tmavého režimu a přepínání jazyka.
- **Návrh opravy:** Doplnit tokeny `--info`/`--info-soft` (s kontrastem ≥ 4,5:1) pro `.badge.info`, pozastavit `autoScroll` při scrollu uživatele odspodu, resetovat `usePaged` při změně klíče filtru a v budoucí iteraci doplnit dark theme + runtime locale.
- **Akceptační test:** `.badge.info` je vizuálně odlišen s kontrastem ≥ 4,5:1; odscrollování v `Timeline` nevrací pozici zpět.
- **Závislost:** `frontend-only`.

---

### D. Výkon

#### `UI-014` [MEDIUM] Výkonnostní úzká hrdla na velkých datasetech (`Schedule`, `MonitorScreen.Agents`, `ImportScreen.Browser`)
- **Související požadavky:** `A04`, `D02`, `G01`, `K03`
- **Popis:**
  1. `Schedule.tsx:63-75,158-175` nepřipravuje `Map<slotKey, Item[]>` přes `useMemo`, ale pro každou buňku mřížky (`periody × dny`) znovu lineárně filtruje pole `items` (`O(P × D × E)`), navíc ve výchozím pohledu `all` vykreslí všechny události bez virtualizace či seskupení. Při 2 000+ událostech (reálný rozsah MENDELU) vzniknou tisíce DOM tlačítek a SVG ikon na každém RAF snímku během živého běhu.
  2. `MonitorScreen.tsx:43-50` v `Agents` při každé aktualizaci běhu pro každého agenta skenuje `ds.components`, `ds.events` a celé pole `events` (`O(A × (E + T))`, kde `T` roste s délkou běhu).
  3. `ImportScreen.tsx:58-76,99,115` počítá `comps` i když je aktivní jiný `kind`, a uvnitř mapování komponent lineárně filtruje `ds.events` a `ds.sections`.
- **Důkaz:** `ui/src/components/Schedule.tsx:63-75,83,85,170`, `ui/src/screens/MonitorScreen.tsx:43-50`, `ui/src/screens/ImportScreen.tsx:58-76,99,115`.
- **Reprodukce:** Načíst dataset s 2 000 událostmi a 50 agenty -> při živém proudu událostí dochází ke značnému zatížení hlavního vlákna (ověřeno staticky ze složitosti algoritmu; konkrétní ms v prohlížeči jsou `NOT_VERIFIED`).
- **Skutečné vs. očekávané chování:** Očekávané: předindexování slotů a openCases v `useMemo` (`O(E)`), seskupený nebo výchozí filtrovaný pohled pro velké datasety (např. upozornění / kompaktní režim nad prahovou hodnotou), předpočítané mapy pro `Agents` a `Browser`.
- **Dopad:** Zasekávání UI u reálných univerzitních datasetů při živém monitorování.
- **Návrh opravy:** Změnit `Schedule` na `Map<string, Item[]>` + `Map<Id, ConflictCase[]>` v `useMemo`, přidat kompaktní/seskupený režim pro `all` nad prahem (např. > 150 událostí), memoizovat agregace v `Agents` a `Browser`.
- **Akceptační test:** Benchmark renderu se syntetickým datasetem (2 000 událostí, 30 agentů, 5 000 událostí v timeline) bez poklesu interaktivity.
- **Závislost:** `frontend-only`.

---

### E. Maintainability, testování a dokumentace

#### `UI-015` [HIGH] Neověřený build/testy (chybí `ui/node_modules`) a absence komponentových/E2E testů a linteru
- **Související požadavky:** `K05`, `K03`, `A03`, `D01`
- **Popis:** V aktuálním workspace chybí `ui/node_modules`, takže nebylo možné ověřit `tsc --noEmit`, `vite build` ani `vitest run`. Statická inventura zároveň ukazuje, že existuje pouze 10 unit/mock-adapter testů (`reducer.test.ts` + `adapter.test.ts`), ale **0 testů React komponent/obrazovek**, **0 E2E/Playwright testů** a **žádný linter** (`eslint` / `biome`).
- **Důkaz:** `ui/package.json:6-24`, `ui/src/run/reducer.test.ts`, `ui/src/api/mock/adapter.test.ts`, výstup `ls ui/node_modules` („No such file or directory“).
- **Dopad:** Žádné automatizované zachycení regresí v UI formulářích (např. `UI-004`, `UI-007`), přístupnosti nebo vizuálním rozvržení; neověřená kompilovatelnost na TypeScript `7.0.2` / Vite `8.4.2`.
- **Návrh opravy:** V autorizovaném CI/dev prostředí spustit `npm ci`, `npm run build`, `npm test`, doplnit ESLint + React Testing Library testy pro klíčové obrazovky a Playwright smoke/a11y testy pro `1440×900` a `1024×768`.
- **Akceptační test:** Zelený běh `tsc --noEmit`, `vite build`, `vitest run` (vč. komponentových testů), lintu a E2E smoke testů.
- **Závislost:** `frontend-only` / CI prostředí.

#### `UI-016` [MEDIUM] Chybějící závazné projektové specifikace ve workspace
- **Související požadavky:** `C01`, `C04`, `K02`
- **Popis:** V celém workspace větve `ui` chybí `CampusFlowAI_UI_SPEC_v1.0.md`, `CampusFlowAI_DATASET_FORMAT_v1.0.md`, `CampusFlow_AI_final.md` i backendové kontrakty. `ui/README.md:100` potvrzuje, že `Dataset` v `types.ts` i kódy pravidel `H01–H11` v `fixture.ts` jsou pouze odhady.
- **Důkaz:** `ui/README.md:3,72,100-107`, výpis souborů kořene workspace.
- **Dopad:** Vysoké riziko nesouladu polí, kódů chyb a stavových automatů při integraci s větví `engine` a `format-prepper`.
- **Návrh opravy:** Konsolidovat závazné OpenAPI/JSON Schema kontrakty sdílené mezi `format-prepper`, `engine` a `ui` (ideálně generované TypeScript typy z backend OpenAPI/JSON Schema).
- **Akceptační test:** Smluvní (contract) testy validující odpovědi backendu i fixture proti sdílenému JSON Schema `campusflowai/1.0`.
- **Závislost:** `spec` + `backend` + `frontend`.

---

### F. Cílové feature gaps (mimo aktuální UI 1.0 MVP scope — `MISSING_TARGET_FEATURE`)

#### `UI-017` [MEDIUM] Chybějící cílové obrazovky a rozšířené funkce rozvrhu (`MISSING_TARGET_FEATURE`)
- **Související požadavky:** `A01`, `A02`, `B01`, `B02`, `D02`, `D03`, `D04`, `D05`, `I02`, `I03`, `I04`
- **Popis:** Nejde o regresní vady UI 1.0, nýbrž o neimplementované cílové oblasti konsolidované vize z 12. 12. 2026: Dashboard (`B01–B02`), přepínač projektů (`A02`), samostatný Timetable s pohledy student/budova/předmět, kombinovanými filtry, resetem filtrů, ručním návrhem přesunu (`D04`) a přepínáním zámků (`D05`), Analytics (`I02`), Experiments (`I03`) a plnohodnotná obrazovka History s diffem a návratem verzí (`I04`).
- **Důkaz:** `ui/src/App.tsx:12`, `ui/src/components/Schedule.tsx:2,22`.
- **Návrh opravy:** Plánovat iterativně v roadmapě UI 1.1+ až po napojení reálného backendu a `Settings / Providers` (viz sekce 9).
- **Závislost:** `spec` + `backend` + `frontend`.

#### `UI-018` [MEDIUM] Chybějící rozšířená konfigurace plánovače, detailní agentní/LLM telemetrie a Pause/Resume (`MISSING_TARGET_FEATURE`)
- **Související požadavky:** `F01`, `F02`, `F03`, `F05`, `G01`, `G02`, `G03`
- **Popis:** Konfigurace běhu nabízí pouze `mode`, `planner` (`centralized`/`multiagent`), `time_budget_s` a `penalize_changes`. Chybí rozlišení metod (independent baseline, rule-based vs. LLM-assisted multi-agent), pokročilé parametry (seed, iterace, vyjednávací strategie, arbitr/koalice, limit opakovaných konfliktů, modely/role, `temperature: 0.01`), váhy měkkých cílů, Pause/Resume (které UI poctivě nepředstírá), graf interakcí agentů a detailní per-agent telemetrie (lokální solver state, read-only sdílené události, tokeny/latence/ceny).
- **Důkaz:** `ui/src/screens/ConfigScreen.tsx:17-140`, `ui/src/screens/MonitorScreen.tsx:36-82,289`, `ui/src/api/types.ts:90-151`.
- **Návrh opravy:** Rozšířit `Capabilities`, `RunConfig`, `AgentState` a `Metrics` společně s backendem a vystavit v UI pouze parametry skutečně podporované zvolenou metodou/modelem.
- **Závislost:** `backend` + `API kontrakt` + `frontend`.

---

## 7. API a připravenost backendu

> **Upozornění:** V auditovaném workspace (větev `ui`) není přítomen backendový kód ani OpenAPI specifikace. Níže uvedené endpointy jsou **pouze návrhy v komentářích `ui/src/api/types.ts`**, nikoli ověřený existující backend! Bez přístupu k hlavnímu repozitáři/větvi `engine` nelze ověřit reálné chování serveru.

### 7.1 Mapa navržených a chybějících API operací

| Akce | UI caller | Navržený endpoint / kontrakt (`types.ts`) | Dostupný důkaz | Mock / Real / Unknown | Chybějící kontrakt / mezery | Návrh |
|---|---|---|---|---|---|---|
| Načtení schopností runtime | `store.ts:48` | `GET /capabilities` -> `Capabilities` | `types.ts:92-102,281` | **MOCK** (`real: UNKNOWN`) | Chybí: auth/role, seznam podporovaných metod (`rule-based`/`llm-assisted`/`baseline`), dostupné měkké váhy, podporované export formáty, provider/model/policy capabilities | Rozšířit `Capabilities` a verzovat schéma |
| Import datasetu | `store.ts:116` (`ImportScreen`) | `POST /datasets/import` -> `{ import_id }` | `types.ts:77-86,282` | **MOCK** (`real: UNKNOWN`) | Multipart upload formát (ZIP vs. adresář), max velikost, idempotence, limit chyb | Definovat `multipart/form-data` + podporu `AbortSignal` |
| Stav validace importu | `store.ts:47,98` | `GET /imports/{import_id}` -> `ImportReport` | `types.ts:78-86,283` | **MOCK** (`real: UNKNOWN`) | Polling 250 ms bez backoff/timeoutu; závazný seznam kódů chyb pro brány G0–G5 | Přidat `Retry-After` / backoff a závazný katalog chyb |
| Načtení datasetu | `store.ts:49,67,106`, `ResultScreen.tsx:224` | `GET /datasets/{snapshot_id}` -> `Dataset` | `types.ts:40-63,284` | **MOCK** (`real: UNKNOWN`) | Chybí pole z reálného kontraktu `v1.0` (vybavení, dostupnosti, cestovní matice, kredity, trvání víceperiodových bloků); u velkých datasetů chybí paginace/projekce | Sladit s `CampusFlowAI_DATASET_FORMAT_v1.0.md` |
| Preflight brány G6 | `ConfigScreen.tsx:52` | `checkRun(snapshot_id, config)` *(bez URL cesty v `types.ts`!)* | `types.ts:285`, `ui/README.md:76` | **MOCK** (`real: UNKNOWN`) | Chybí URL (např. `POST /runs/preflight`); UI posílá `planner: null` | Dohodnout `POST /runs/preflight` se všemi poli `RunConfig` |
| Spuštění běhu | `store.ts:126` (`ConfigScreen`) | `POST /runs` -> `{ run_id }` | `types.ts:106-114,286` | **MOCK** (`real: UNKNOWN`) | Idempotence (`Idempotency-Key` vs. `request_id`), chybějící pokročilé parametry (`F02`, `F03`) | Standardizovat `Idempotency-Key` a `409/422` payload s `Issue[]` |
| Seznam běhů | `store.ts:51,93,128` | `listRuns()` *(bez URL cesty v `types.ts`!)* | `types.ts:174,287`, `ui/README.md:77` | **MOCK** (`real: UNKNOWN`) | Chybí URL (`GET /runs`), paginace, filtrování, `dataset_name`, `verdict`, čas ukončení | Přidat `GET /runs?limit=&cursor=` pro History/Dashboard |
| Snapshot běhu | `store.ts:66` | `GET /runs/{run_id}` -> `RunSnapshot` | `types.ts:152-173,288` | **MOCK** (`real: UNKNOWN`) | Chybí explicitní `TIMEOUT` status, `objective`/náklady/kvóty v `Metrics` | Doplnit `TIMEOUT`, `cost_usd`, `quota_status` |
| Historie a živý stream událostí | `store.ts:66,69` | `GET /runs/{run_id}/events?after=`, `subscribe()` (SSE/WS) | `types.ts:178-190,289-291` | **MOCK** (`real: UNKNOWN`) | Chybí závazný katalog typů událostí a jejich payloadů, `Last-Event-ID`, heartbeat, atomická synchronizace `snapshot + events` | Sjednotit SSE protokol (`Last-Event-ID`, heartbeat, `ui-events/1.0` JSON Schema) |
| Řídicí příkazy běhu | `store.ts:132` (`MonitorScreen`) | `POST /runs/{run_id}/commands` (`STOP`) | `types.ts:292` | **MOCK** (`real: UNKNOWN`) | Chybí `PAUSE`/`RESUME` a semantika checkpointu (pokud jádro podporuje) | Ponechat capability-gated; `STOP` s idempotencí |
| Detail konfliktu / dossier | `CaseScreen.tsx:42` | `GET /runs/{run_id}/cases/{case_id}` -> `CaseDossier` | `types.ts:205-221,293` | **MOCK** (`real: UNKNOWN`) | Prioritní metriky arbitra (`H02`), autorizace `APPROVE_UNLOCK` | Doplnit strukturované `priority_metrics` bez vymyšlených skóre |
| Lidské rozhodnutí | `CaseScreen.tsx:81` | `POST /runs/{run_id}/cases/{case_id}/decision` -> `DecisionReply` | `types.ts:222-229,294` | **MOCK** (`real: UNKNOWN`) | HTTP status mapping pro `STALE_REVISION` (`409`), `FORBIDDEN` (`403`), audit actor ze session | Sjednotit `409`/`403` + atomickou odpověď s `board_revision` |
| Připomínky a potvrzení | `ResultScreen.tsx:62,82,216` | `listFeedback`, `POST /runs/{run_id}/feedback`, `confirmFeedback` *(2 ze 3 bez URL cesty)* | `types.ts:233-256,295-297` | **MOCK** (`real: UNKNOWN`) | Chybí `EDIT`/`CANCEL` interpretace, `NEEDS_CLARIFICATION`, NL parser endpoint | Doplnit `GET /runs/{id}/feedback`, `POST .../confirm`, `PATCH/DELETE` dle rozhodnutí `UI-011` |
| Výsledek a export | `ResultScreen.tsx:223` | `GET /runs/{run_id}/result` -> `RunResult` | `types.ts:260-270,298` | **MOCK** (`real: UNKNOWN`) | Vkládání celého obsahu souborů inline do jednoho JSONu se špatně škáluje; chybí `schedule.csv` a `mime_type` | Přidat samostatný download endpoint `GET /runs/{id}/files/{name}` + CSV |
| **Chybějící domény:** Providers/Models/Quotas, Ruční návrh přesunu, AI asistent, Projekty, Analytics, Experiments | *(žádný UI caller)* | **Neexistuje** | `NONE` | **CHYBÍ** | Kompletně chybí kontrakty pro `J01–J05`, `D04–D05`, `E01–E03`, `I02–I03` | Navrhnout po etapách (priorita: `J01–J04` provider/quota API) |

### 7.2 Mapování stavů, chyb, validace, zámků, kvót a arbitráže

- **Stavy běhu vs. solveru vs. verdiktu (dobře odděleno v `types.ts` a `ResultScreen.tsx`):**
  - `RunStatus`: `STARTING | RUNNING | WAITING_FOR_HUMAN | PAUSED | VALIDATING | STOPPING | STOPPED | FINISHED | FAILED` — **chybí `TIMEOUT`**.
  - `solver_status`: `FEASIBLE | OPTIMAL | INFEASIBLE | NO_CANDIDATE | UNKNOWN` — správně oddělen od verdiktu, ignoruje lokální/scoped výsledky (`reducer.ts:37`).
  - `Verdict`: `VALID_COMPLETE | INCOMPLETE | INVALID | UNKNOWN | STOPPED | FAILED | UNRESOLVED_ESCALATION | VALIDATION_REPORT` — `ResultScreen.tsx:249-250` vyžaduje konjunkci `missing === 0 && hard_violations === 0 && independent_replay === 'PASSED'`.
- **Chyby:** `ApiError(code, message, issues)` (`types.ts:274-278`) je připraven, ale v `store.ts:init()` se nezachycuje (`UI-002`).
- **Zámky:** `Assignment.locked` (importovaný tvrdý zámek H11, neměnný během běhu) je jasně oddělen od `Assignment.protected` + `move_permit_agent_id` (interní ochrana).
- **Arbitráž a eskalace:** `ConflictCase.attempts` (`{ used, limit }`), `CaseDossier.closure` (`infeasible_proven`, `solver_state`, `budget_exhausted`), `expected_board_revision` a `DecisionReply.outcome` (`ACCEPTED`, `REJECTED`, `STALE_REVISION`, `FORBIDDEN`, `REQUIRES_NEW_RUN`) tvoří robustní základ kontraktu.
- **Kvóty a rozpočet:** Zatím neexistuje žádný kontrakt kromě jediného `Metrics.budget_remaining_s: number | null`.

---

## 8. Souhrn pokrytí a priorit

### 8.1 Celkový souhrn (47 požadavků: `A01–K05`)

| Metrika / Stav | Počet | Poznámka |
|---|---:|---|
| **PASS** | **0** | Žádný požadavek není plně doložen end-to-end (chybí reálný backend i spuštění testů/buildu) |
| **PARTIAL** | **34** | Doloženo staticky v kódu UI a/nebo mock adaptéru, ale chybí část funkčnosti nebo reálná integrace |
| **FAIL** | **12** | Doložená absence v kódu (z toho 5 čistě `N` `MISSING_TARGET_FEATURE`, 6 `C`/`C+N` převážně Settings/Experiments, 1 `O` se specifikačním rozporem) |
| **NOT_VERIFIED** | **1** | `K05` (testy/build existují v definici, ale bez `node_modules` nelze spustit) |
| **NOT_APPLICABLE** | **0** | — |
| **Celkem** | **47** | `0 + 34 + 12 + 1 + 0 = 47` |

**Odvozené orientační ukazatele (dle metodiky `<evaluation_rules>`):**
- `verified_coverage = (PASS + PARTIAL + FAIL) / (total - NOT_APPLICABLE) = (0 + 34 + 12) / 47 = 46 / 47 ≈ 97,9 %` *(platí výhradně pro **statickou** kontrolu zdrojového kódu; 0 položek bylo ověřeno runtime/E2E a `K05` je `NOT_VERIFIED`)*
- `implementation_score = (PASS + 0.5 * PARTIAL) / (PASS + PARTIAL + FAIL) = (0 + 17) / 46 ≈ 37,0 %` *(jmenovatel = 46 ze 47; neověřené `K05` není úspěch; všech 34 `PARTIAL` položek je bez produkčního backendu)*

### 8.2 Rozpad podle priority (`P0`, `P1`, `P2`)

| Priorita | Celkem | PASS | PARTIAL | FAIL | NOT_VERIFIED | NOT_APPLICABLE | `implementation_score` (nad vyhodnocenými) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **P0** | 25 | 0 | 21 | 4 | 0 | 0 | `10,5 / 25 = 42,0 %` |
| **P1** | 21 | 0 | 13 | 7 | 1 | 0 | `6,5 / 20 = 32,5 %` *(1 NV)* |
| **P2** | 1 | 0 | 0 | 1 | 0 | 0 | `0,0 / 1 = 0,0 %` |
| **Součet** | **47** | **0** | **34** | **12** | **1** | **0** | **`17,0 / 46 = 37,0 %`** |

### 8.3 Rozpad podle původu (`O`, `C`, `N` — bez dvojího započítání)

**Metodika pro smíšené položky:** Pro úplnou transparentnost uvádíme nejdříve přesný rozpad do všech 6 disjunktních skupin (`O`, `O+C`, `O+N`, `C`, `C+N`, `N`) a následně agregaci do 3 disjunktních skupin podle priority původu `O > C > N` (každý požadavek je započten přesně jednou):

| Přesný původ | Celkem | PASS | PARTIAL | FAIL | NOT_VERIFIED |
|---|---:|---:|---:|---:|---:|
| Čisté `O` (`D01, D06, E01, E02`) | 4 | 0 | 3 | 1 | 0 |
| Smíšené `O+C` (`C03`) | 1 | 0 | 1 | 0 | 0 |
| Smíšené `O+N` (`D07`) | 1 | 0 | 1 | 0 | 0 |
| Čisté `C` (`A04, C01, C02, C04, C05, E04, F01, F04, H01, I01, I03, I04, J01, J02, J04, K01, K04`) | 17 | 0 | 13 | 4 | 0 |
| Smíšené `C+N` (`D05, F02, F03, G01, G02, H02, H03, J03, J05`) | 9 | 0 | 7 | 2 | 0 |
| Čisté `N` (`A01, A02, A03, B01, B02, D02, D03, D04, E03, F05, G03, I02, K02, K03, K05`) | 15 | 0 | 9 | 5 | 1 |
| **Součet** | **47** | **0** | **34** | **12** | **1** |

| Agregovaná skupina (disjunktní, priorita `O > C > N`) | Celkem | PASS | PARTIAL | FAIL | NOT_VERIFIED | `implementation_score` |
|---|---:|---:|---:|---:|---:|---:|
| **Původní `O` (vč. `O+C`, `O+N`)** | 6 | 0 | 5 | 1 | 0 | `2,5 / 6 = 41,7 %` |
| **Projektové `C` (vč. `C+N`, bez `O`)** | 26 | 0 | 20 | 6 | 0 | `10,0 / 26 = 38,5 %` |
| **Čistě návrhové `N`** | 15 | 0 | 9 | 5 | 1 | `4,5 / 14 = 32,1 %` *(1 NV)* |
| **Součet** | **47** | **0** | **34** | **12** | **1** | **`17,0 / 46 = 37,0 %`** |

### 8.4 Samostatné seznamy kritických položek

- **P0 blokátory (`FAIL` v P0 nebo nálezy `BLOCKER`):**
  - `UI-001` [BLOCKER]: Absence reálného backend adaptéru (blokuje `C01, C02, C04, C05, E04, F01, F04, H01, I01, K01, K02`).
  - `J01`, `J02`, `J04` [P0 / `FAIL`, `UI-009` BLOCKER]: Kompletní absence správy LLM providerů, secrets, kvót/budgetu a cloud/paid policy.
  - `B01` [P0 / `FAIL`, `MISSING_TARGET_FEATURE`]: Chybí obrazovka Dashboard (blokátor cílové vize, nikoli UI 1.0 MVP).
  - Vysokorizikové `PARTIAL` P0 položky pro MVP: `D07` (chybí CSV export), `D06` (chybí diff tabulka/počet změn), `E02` (chybí NL/editace/`NEEDS_CLARIFICATION`), `A02`/`K02` (zamrznutí `init()` při chybě + chybějící reconnect streamu).
- **Neověřené P0 oblasti (runtime / live integrace):**
  - Ačkoliv žádná P0 položka nemá v matici samostatný status `NOT_VERIFIED` (všechny šlo staticky vyhodnotit v kódu), **všech 21 `PARTIAL` P0 položek má neověřený runtime i neověřenou backend integraci** kvůli absenci `node_modules` a nepřipojenému backendu.
- **Cílové feature gaps mimo UI 1.0 MVP (`MISSING_TARGET_FEATURE`):**
  - Plně chybějící obrazovky/moduly: `B01`, `B02` (Dashboard), `D04` (ruční návrh přesunu), `E03` (rozšířený AI asistent), `I02` (Analytics), `I03` (Experiments), `J03`/`J05` (N části: vzhled/jazyk/registr).
  - Rozšíření na existujících obrazovkách: `A01` (nové sekce navigace), `A02` (projekty), `A03` (dark mode), `D02`/`D03` (další pohledy a atributy), `D05` (lock/unlock na rozvrhu), `F02`/`F03`/`F05` (pokročilá konfigurace, váhy, Pause/Resume), `G01`/`G02`/`G03` (graf agentů, per-agent telemetrie, iterace), `I04` (plná History s rollbackem).

---

## 9. Doporučený backlog UI 1.1+

Iterace jsou seřazeny podle závislostí a rizika do malých samostatně ověřitelných celků (žádný kód nebyl v rámci tohoto auditu měněn):

### Iterace 1 — Rychlé opravy UI a stabilizace stávajícího prototypu (UI 1.0.1, frontend-only)

| Issue / Req | Konkrétní změna | Navrhované soubory / komponenty | Prerequisite | Priorita | Velikost | Acceptance test |
|---|---|---|---|---|---|---|
| `UI-002`, `A02`, `K02` | Bezpečný `sessionStorage` helper, `try/catch` v `init()`, chybový stav + tlačítko „Zkusit znovu“ místo nekonečného skeletonu | `ui/src/store.ts`, `ui/src/App.tsx` | Žádný | P0 | S | Unit test: reject `getCapabilities()` a poškozený JSON v `sessionStorage` zobrazí error notice + funkční retry |
| `UI-008`, `A02`, `K03` | `safeDecode` v `useRoute()` + top-level React `ErrorBoundary` | `ui/src/App.tsx`, `ui/src/main.tsx`, `ui/src/components/ErrorBoundary.tsx` | Žádný | P0 | S | Test: `#/planning/case/%` nezpůsobí pád aplikace; render error zachycen ErrorBoundary |
| `UI-004`, `H03`, `I04` | Přidat `key={runId}` na `FeedbackPanel`/`Schedule`, `key={caseId}` na `CaseScreen`; opravit předvyplněný režim z `validate_existing` | `ui/src/screens/ResultScreen.tsx`, `ui/src/App.tsx` | Žádný | P0 | S | Komponentový test přepnutí `#run-pick` a `caseId` ověří reset formuláře a správný režim |
| `UI-007`, `C02`, `F01` | Ignorovat prázdný drop/výběr souborů; posílat plný `config` do `checkRun`; blokovat start při prázdném `caps.planners` | `ui/src/screens/ImportScreen.tsx`, `ui/src/screens/ConfigScreen.tsx` | Žádný | P0 | S | Unit testy pro drop bez souborů a `caps.planners = []` |
| `UI-005`, `D07` | Přidat MIME detekci a zpožděný `URL.revokeObjectURL` v `download()`; doplnit `schedule.csv` (s formula-injection escapingem) do mocku i UI | `ui/src/components/ui.tsx`, `ui/src/api/types.ts`, `ui/src/api/mock/adapter.ts` | Žádný | P0 | S | Test ověří stažení `schedule.csv` i `schedule.json`, UTF-8 diakritiku a escapování buněk `=SUM(...)` |
| `UI-012`, `D06`, `C03` | Přidat přehled změn `ScheduleDiff` (počet + tabulka před/po) a doplnit `courses`, `events`, `buildings`, `agents` do `Browser` | `ui/src/components/ScheduleDiff.tsx`, `ui/src/screens/ResultScreen.tsx`, `ui/src/screens/ImportScreen.tsx` | Žádný | P0 | M | Test po `replan` ověří přesný počet změn a tabulku rozdílů; `Browser` prohledá všechny entity |
| `UI-013`, `A03`, `G03` | Přidat `.badge.info` (kontrast ≥ 4,5:1), pozastavit `autoScroll` při manuálním scrollu, resetovat `usePaged` při změně filtru | `ui/src/styles.css`, `ui/src/screens/MonitorScreen.tsx`, `ui/src/components/ui.tsx` | Žádný | P1 | S | Vizuální kontrola kontrastu `.badge.info` + test zachování pozice scrollu |
| `UI-014`, `A04`, `K03` | Předindexovat sloty/konflikty v `useMemo` (`O(E)`), memoizovat `Agents` a `Browser`, kompaktní režim `Schedule` pro velké datasety | `ui/src/components/Schedule.tsx`, `ui/src/screens/MonitorScreen.tsx`, `ui/src/screens/ImportScreen.tsx` | Žádný | P1 | M | Syntetický zátěžový test (2 000 událostí, 30 agentů) bez blokování vstupu |
| `UI-015`, `K05` | Ověřit `npm ci && npm run build && npm test`, doplnit ESLint, komponentové testy obrazovek a Playwright smoke/a11y testy (`1440×900`, `1024×768`) | `ui/package.json`, `ui/src/**/*.test.tsx`, `ui/e2e/` | Prostředí s povolenou instalací | P1 | M | Zelený CI pipeline: build + typecheck + lint + unit/component + Playwright |

### Iterace 2 — Integrační práce: reálný backend a robustní stream (UI 1.1)

| Issue / Req | Konkrétní změna | Navrhované soubory / komponenty | Prerequisite | Priorita | Velikost | Acceptance test |
|---|---|---|---|---|---|---|
| `UI-016`, `C01`, `C04` | Sjednotit `types.ts` s `CampusFlowAI_DATASET_FORMAT_v1.0.md` a backend OpenAPI (vč. víceperiodových událostí `UI-006`, `TIMEOUT`, pravidel H01–H11) | `ui/src/api/types.ts`, `ui/src/components/Schedule.tsx` | Dodání specifikací a OpenAPI z `engine` | P0 | M | Contract testy proti JSON Schema `campusflowai/1.0` a reálné fixture |
| `UI-001`, `UI-003`, `K02`, `F04`, `F05` | Implementovat `createHttpApi(baseUrl)` (REST + SSE `EventSource`, `AbortController`, sekvenční `getRun`->`getEvents`, exponenciální backoff reconnect + tlačítko „Obnovit spojení“, explicitní volba mock vs. live) | `ui/src/api/http/adapter.ts`, `ui/src/api/index.ts`, `ui/src/store.ts` | Backend API + SSE z `engine` | P0 | L | E2E průchod nad lokálním backendem s `mock: false`, simulovaný výpadek SSE se zotaví bez reloadu a bez duplicit/mezer |
| `UI-010`, `K04` | Doplnit auth/session integraci podle deploymentu, fallback pro `newId()` bez `crypto.randomUUID` a ošetření `401/403` | `ui/src/store.ts`, `ui/src/api/http/adapter.ts`, `ui/src/App.tsx` | Rozhodnutí o deployment/auth režimu | P0 | M | Test `401/403` + test bez `crypto.randomUUID` |

### Iterace 3 — Bezpečná vrstva Settings, Providers, Models a Quotas (UI 1.2)

| Issue / Req | Konkrétní změna | Navrhované soubory / komponenty | Prerequisite | Priorita | Velikost | Acceptance test |
|---|---|---|---|---|---|---|
| `UI-009`, `J01`, `J02`, `J04` | Obrazovka `SettingsScreen` + backend kontrakty: správa providerů (Ollama URL, cloud adaptéry), maskovaný stav klíčů (backend storage), rozlišení local/free/paid, opt-in pro cloud/paid, budget & quota limity, fallback policy | `ui/src/screens/SettingsScreen.tsx`, `ui/src/api/types.ts`, `ui/src/App.tsx` | Backend provider registry + secret store + budget guard | P0 | L | Klíč nikdy není v browser storage/DOM/exportu; placený fallback bez opt-in selže kontrolovaně; vyčerpaná kvóta zobrazí jasný stav |
| `UI-009`, `J03`, `J05`, `F02`, `F03` | Registr modelů (capabilities, context window, parametry), non-billing health check, mapování rolí/agentů na modely, výchozí `temperature: 0.01`, rozšířená konfigurace plánovače a měkkých vah | `ui/src/screens/SettingsScreen.tsx`, `ui/src/screens/ConfigScreen.tsx` | Backend model registry + `Capabilities` v2 | P1 | L | Health check nespustí placenou inferenci; nepodporovaný parametr modelu je validován před startem |

### Iterace 4 — Větší produktové a UX změny cílové vize (UI 1.3+)

| Issue / Req | Konkrétní změna | Navrhované soubory / komponenty | Prerequisite | Priorita | Velikost | Acceptance test |
|---|---|---|---|---|---|---|
| `UI-011`, `E01`, `E02`, `E03` | Panel AI asistenta v kontextu rozvrhu: český volný text -> strukturovaná interpretace s Edit/Cancel/Confirm + `NEEDS_CLARIFICATION` + validované promítnutí do replan | `ui/src/components/AssistantDrawer.tsx`, `ui/src/api/types.ts` | **Rozhodnutí uživatele o `UI-011`** + backend NL interpreter | P0/P1 | L | Test jednoznačného i nejednoznačného českého zadání; nepodporovaný záměr odmítnut bez halucinace |
| `UI-017`, `B01`, `B02`, `I04` | Obrazovky `DashboardScreen` a `HistoryScreen` (trvalá historie běhů z backendu, logy, diff verzí, auditovatelný návrat k verzi) + přepínač projektů (`A02`) | `ui/src/screens/DashboardScreen.tsx`, `ui/src/screens/HistoryScreen.tsx` | Backend persistence běhů a projektů | P0/P1 | L | Po restartu prohlížeče i serveru je kompletní historie a diff běhů dostupný |
| `UI-017`, `D02`, `D04`, `D05` | Samostatná obrazovka `TimetableScreen`: pohledy student/budova/předmět, kombinované filtry, reset, ruční návrh přesunu (D&D + formulář + backend validace/rollback), lock/unlock | `ui/src/screens/TimetableScreen.tsx`, `ui/src/components/Schedule.tsx` | Backend move-proposal a lock endpoint | P1 | L | Nepřípustný přesun je zamítnut s vysvětlením a vrácen zpět; tvrdý zámek vyžaduje audit |
| `UI-017`, `UI-018`, `G01`, `G02`, `I02`, `A03` | `AnalyticsScreen` (mezery, přesuny, obsazenost, LLM náklady/latence), graf agentů, tmavý režim a runtime přepínač jazyka | `ui/src/screens/AnalyticsScreen.tsx`, `ui/src/components/AgentGraph.tsx`, `ui/src/styles.css` | Backend analytické metriky | P1 | L | Metriky zobrazují jednotky a definice; dark mode splňuje WCAG AA |

### Iterace 5 — Experimentální funkce (UI 2.0)

| Issue / Req | Konkrétní změna | Navrhované soubory / komponenty | Prerequisite | Priorita | Velikost | Acceptance test |
|---|---|---|---|---|---|---|
| `UI-017`, `I03` | Obrazovka `ExperimentsScreen`: experimentální matice (dataset, seed, metoda, model, strategie, replikace), porovnání vč. neúspěchů/timeoutů/skip, export reportů, izolace benchmark witness | `ui/src/screens/ExperimentsScreen.tsx`, `ui/src/api/types.ts` | Backend experiment runner | P2 | L | Porovnání metod na stejném datasetu/limitech bez předání reference solveru |

---

## 10. Otevřené otázky a neověřené oblasti

1. **Chybějící závazné specifikace ve workspace (`UI-016`):** Chybí `CampusFlowAI_UI_SPEC_v1.0.md`, `CampusFlowAI_DATASET_FORMAT_v1.0.md` a backend OpenAPI/SSE dokumentace z větve `engine`. *Ověření v další iteraci:* sloučit nebo zpřístupnit specifikace a spustit contract testy proti `ui/src/api/types.ts`.
2. **Produktové rozhodnutí k rozporu `UI-011` (`E01`/`E02` vs. UI 1.0):** Mají být tvrdé změny vstupu (nedostupnost učebny/předmětu/učitele v konkrétním bloku) zadávány přímo z UI přes NL asistenta s potvrzením (původní návrh 1. 11. 2026), nebo výhradně mimo UI přes přípravnou aplikaci a novou revizi datasetu (současný text UI 1.0 v `result.tsx:82` a `caseDetail.ts:92`)? *Ověření:* explicitní rozhodnutí vlastníka projektu před implementací `AssistantDrawer`.
3. **Skutečný stav backendu (`engine`) a provider vrstvy:** Jaké endpointy, metody plánování (CP-SAT, independent baseline, multi-agent rule-based vs. LLM-assisted), SSE eventy, Pause/Resume checkpointy a provider adaptéry (Ollama, Google AI Studio, OpenRouter, Cloudflare, Groq) jsou v backendu reálně hotové? *Ověření:* audit větve `engine` a sepsání společného OpenAPI/SSE kontraktu.
4. **Deployment a bezpečnostní model (`J02`, `K04`):** Bude CampusFlow AI provozováno primárně lokálně pro jednoho operátora (loopback), nebo jako sdílená univerzitní webová služba vyžadující autentizaci, RBAC, CORS/CSRF, SSRF ochranu a anonymizaci osobních údajů před odesláním do cloud LLM? *Ověření:* bezpečnostní specifikace nasazení.
5. **Neprovedený build, testy a vizuální audit (`UI-015`):** Kompilace na TypeScript `7.0.2` / Vite `8.4.2`, průchod všech 10 Vitest testů a vizuální/responzivní kontrola na `1440×900` a `1024×768` (přetečení mřížky, kontrast, čitelnost, klávesnicová navigace) nebyly ověřeny kvůli absenci `ui/node_modules` a prohlížečového nástroje. *Ověření:* spustit v čistém prostředí s `npm ci`, `npm run build`, `npm test` a Playwrightem.
6. **Víceperiodové události a cestovní matice (`UI-006`, `C03`, `H01`):** Jak přesně kontrakt `campusflowai/1.0` kóduje délku výukového bloku, vybavení místností, časovou dostupnost a `transfer` matici? *Ověření:* ověřit oproti `CampusFlowAI_DATASET_FORMAT_v1.0.md`.

---

## 11. Integrity statement

- **Co bylo čteno:**
  - Vstupní zadání: `ui-review-prompt.md`
  - Projektové soubory a dokumentace: `README.md`, `.gitignore`, `ui/README.md`, `ui/package.json`, `ui/package-lock.json` (řádky 1–80), `ui/tsconfig.json`, `ui/vite.config.ts`, `ui/index.html`
  - Kompletní zdrojový a testovací kód (všech 31 souborů pod `ui/src/`): `main.tsx`, `App.tsx`, `store.ts`, `styles.css`, `api/index.ts`, `api/types.ts`, `api/mock/{adapter.ts,fixture.ts,scripts.ts,adapter.test.ts}`, `run/{reducer.ts,reducer.test.ts}`, `components/{Schedule.tsx,scheduleModel.ts,ui.tsx}`, `screens/{ImportScreen.tsx,ConfigScreen.tsx,MonitorScreen.tsx,CaseScreen.tsx,ResultScreen.tsx}`, `i18n/index.ts` a všech 11 souborů v `i18n/cs/`.
  - Žádné soubory mimo workspace, žádné symlinky, žádné `.env`/secrets/tokeny nebyly čteny.
- **Co bylo spuštěno:**
  - Pouze read-only kontrolní příkazy v sandboxu: `pwd -P`, `ls -la`, `find`, `git rev-parse`, `git status --short`, `git log -n 10`, `git branch -a`, `shasum -a 256`, `which`, `node -v`, `npm -v`.
  - Nebyly instalovány žádné závislosti, nebyly spuštěny žádné build/test/dev server procesy, nebyly spuštěny žádné subagenty ani externí LLM/MCP volání.
- **Co bylo zapsáno:**
  - Jediným trvalým zápisem ve workspace je tento soubor `report-ui-1.md`. Žádné zdrojové soubory, konfigurace, lockfile ani git stav nebyly upraveny. Během auditu nebyly zjištěny žádné souběžné změny jiné instance (kontrolní SHA-256 otisky a `HEAD` zůstaly beze změny).
- **Explicitní prohlášení o rozsahu ověření:**
  - **Statický audit kódu:** **OVĚŘENO** (100 % zdrojových souborů v `ui/src/`).
  - **Build (`tsc --noEmit && vite build`):** **NEOVĚŘENO** (chybí `ui/node_modules`).
  - **Jednotkové / integrační testy (`vitest run`):** **NEOVĚŘENO** (chybí `ui/node_modules`).
  - **Vizuální a dynamický audit v prohlížeči (`1440×900`, `1024×768`):** **NEOVĚŘENO** (chybí `ui/node_modules` a browser test tool).
  - **End-to-end a backend integrace:** **NEOVĚŘENO / NEPŘIPOJENO** (v kódu existuje pouze in-browser mock adaptér a backend není v tomto workspace přítomen).
- **Omezení a kvóta:** Tato revize nepředstírá formální důkaz systémové izolace mimo pozorované příkazy ani bezdopadovost na kvótu účtu (audit využil tuto jednu AGY session).
