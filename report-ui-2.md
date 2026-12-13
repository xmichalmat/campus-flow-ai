# CampusFlow AI — UI 1.1 Mock MVP implementation report

## 1. Metadata

| Položka | Hodnota |
|---|---|
| **Datum** | 2026-12-12 |
| **Checkout / větev / worktree** | `/Users/xmatonoh/campus-flow-ai`, větev `ui`, jediný worktree (`c10a8e8 [ui]`) |
| **Baseline HEAD -> Final HEAD** | `c10a8e889f9a6b0b83b63e2836514a41dc9c0210` -> `c10a8e889f9a6b0b83b63e2836514a41dc9c0210` (bez `git commit` ani `git push` dle pravidel) |
| **Baseline `git status --short`** | `?? report-ui-1.md`, `?? ui-1.1-mock-implementation-prompt.md`, `?? ui-review-prompt.md` |
| **Final `git status --short`** | Změny výhradně v `ui/` (26 upravených, 20 nových souborů) + nově vytvořený `report-ui-2.md`; `report-ui-1.md`, `ui/package.json` a `ui/package-lock.json` beze změny |
| **Požadovaný / ověřený model a effort** | Požadováno: `Gemini 4 Neon High`, `reasoning_effort: high`. Ověřeno v session: Gemini 4 Neon (High); interní parametr effortu platformy mimo UI volbu není programově čitelný (`UNKNOWN`) |
| **Požadovaná / ověřená temperature AGY** | Požadováno: `0.01`. Ověřeno: `UNSUPPORTED_OR_UNVERIFIED` (runtime neumožňuje session-local nastavení ani čtení sampling temperature; výchozí `decision_temperature: 0.01` uvnitř CampusFlow je oddělená aplikační konfigurace) |
| **Toolchain v prostředí** | Node.js `v24.14.0`, npm `11.9.0`; `ui/node_modules` **chybí** (`tsc`, `vite`, `vitest`, `eslint`, `playwright` nejsou lokálně dostupné) |
| **Vstupy dostupné / chybějící** | Dostupné: `ui-1.1-mock-implementation-prompt.md`, `report-ui-1.md`, `README.md`, `ui/README.md`, `ui/package.json`, `ui/package-lock.json`, celý `ui/src/`. Chybějící: `CampusFlowAI_UI_SPEC_v1.0.md`, `CampusFlowAI_DATASET_FORMAT_v1.0.md`, `UI_REQUIREMENTS.md`, větev `engine` / backend |
| **Souběžné změny a omezení** | Žádné souběžné změny jinou relací nezjištěny. `npm ci --offline` selhalo (`ENOTCACHED`), standardní `npm ci` selhalo kvůli offline sandboxu (bypass sandboxu je pravidly zakázán). Proto jsou `npm run build`, `npm test` a browser smoke `BLOCKED`; doplňkově byla spuštěna přímá Node 24 (`--experimental-transform-types`) verifikace všech čistých TS modulů, `createMockApi` a `createAppStore` (12/12 PASS). |

---

## 2. Executive summary

- **Verdikt:** **`BLOCKED` (implementace všech P0 balíčků `M01–M06` i P1 balíčků `M07–M09` je kódově kompletní, ale přísná brána `READY_MOCK_MVP` nemůže být udělena, protože `ui/node_modules` chybí a `npm run build`, `npm test` i browser smoke jsou blokovány offline sandboxem).**
- **Backend záměrně nepřipojen:** V souladu s rozhodnutím vlastníka nebyl implementován žádný HTTP/SSE klient, reálný solver, databáze ani skutečná LLM/provider volání (`grep` potvrdil 0 síťových volání v `ui/src/`). Produkční `ready` status se neuděluje a `UI-001` zůstává `DEFERRED_BACKEND`.
- **Rozdíl oproti `report-ui-1.md`:**
  - V `report-ui-1.md` mělo UI 1.0 pouze 5 obrazovek (`Import`, `Config`, `Monitor`, `Case`, `Result`), neošetřené selhání `init()`/`sessionStorage`, chybějící reconnect streamu, chybějící CSV export, chybějící diff tabulku, neresetovaný stav formulářů při přepnutí běhu/případu, výkonnostní `O(P×D×E)` smyčku v `Schedule` a zcela chybějící Dashboard, samostatný Timetable, History, Settings, ruční návrhy přesunu, mock asistenta a tmavý režim.
  - V **UI 1.1 Mock MVP** byly všechny tyto frontendové a mockové nedostatky implementovány a čistá logika (`storage`, `crypto`, `csv`, `scheduleDiff`, `scheduleModel`, `reducer`, `store`, `adapter`, `settings/model`, `assistant/parser`, `analytics/metrics`, `analytics/graph`) byla reálně ověřena spuštěním v Node 24 (`12/12` testovacích sad PASS, vč. AC01–AC11 a 2 000-eventové zátěže s `p95 = 4,18 ms`).
- **Pokrytí CoS (38 CoS celkem — `27 P0` + `11 P1`):**
  - **P0 (`M01–M06`, 27 CoS):** `7 PASS_MOCK`, `10 PARTIAL` (logika ověřena v Node 24, DOM/browser část `NOT_VERIFIED`), `7 NOT_VERIFIED` (implementováno v React komponentách, čeká na browser/DOM), `3 BLOCKED` (`M06.1–M06.3`), `0 FAIL`.
  - **P1 (`M07–M09`, 11 CoS):** `2 PASS_MOCK`, `5 PARTIAL`, `4 NOT_VERIFIED`, `0 BLOCKED`, `0 FAIL`.
- **Otevřené blokátory před udělením `READY_MOCK_MVP`:**
  1. Nainstalovat zamčené závislosti (`cd ui && npm ci`) v prostředí s povoleným přístupem k npm registry a spustit `npm run build` (`tsc --noEmit && vite build`) + `npm test` (28 Vitest testů v 7 souborech).
  2. Provést manuální nebo Playwright browser smoke průchod kritických user journeys na `1440×900` a `1024×768` (klávesnice, focus, kontrast light/dark, žádné uncaught exceptions, žádný nechtěný horizontální overflow).

---

## 3. Implementační plán vs. skutečnost (`M01–M09`)

| Balíček | Priorita | Typ změn | Implementovaný stav | Hlavní změněné / přidané soubory | Zachované invarianty / odchylky |
|---|---|---|---|---|---|
| **M01** Robustní start, router, storage a kontext | P0 | bugfix + hardening | **Implementováno** (logika ověřena v Node 24, DOM čeká na browser) | `ui/src/utils/storage.ts`, `ui/src/utils/crypto.ts`, `ui/src/utils/route.ts`, `ui/src/components/ErrorBoundary.tsx`, `ui/src/store.ts`, `ui/src/App.tsx`, `ui/src/main.tsx`, `ui/src/screens/{ImportScreen,ConfigScreen,CaseScreen,ResultScreen}.tsx` | Bez globálního `clear()`, bez `Math.random()` pro crypto, bez falešného SHA-256, `validate_existing` se nikdy nepředvyplní pro feedback replan |
| **M02** Event stream a deterministické demo scénáře | P0 | bugfix + mock-only feature | **Implementováno** (plně ověřeno v Node 24) | `ui/src/store.ts`, `ui/src/api/types.ts`, `ui/src/api/mock/{adapter.ts,fixture.ts,scripts.ts}` | Single active subscription, generační token `connectGen` (během ověřování v Node 24 odhalena a opravena chyba porovnání generace při reconnectu v `scheduleReconnect` a `flush`!), exponenciální backoff `0.5/1/2/4/8 s` (max 5 pokusů), atomický `getRunSnapshotWithHistory`, scénáře `quick-valid`/`disconnect-demo`/`timeout-demo`/`failed-demo`, explicitní reset jen `cfai.ui`+`cfai.mock` |
| **M03** CSV export, `ScheduleDiff` a integrita výsledku | P0 | feature + bugfix | **Implementováno** (čistá logika ověřena v Node 24) | `ui/src/export/csv.ts`, `ui/src/diff/scheduleDiff.ts`, `ui/src/components/ScheduleDiff.tsx`, `ui/src/components/ui.tsx`, `ui/src/api/mock/adapter.ts`, `ui/src/screens/ResultScreen.tsx` | UTF-8 BOM, sanitizace formula injection (i po whitespace/control znacích) bez rozbití typovaných čísel, zpožděné `URL.revokeObjectURL(1000 ms)`, 1 řádek = 1 unikátní fyzická událost, draft status pro neúplné/neplatné výsledky, JSON regresně zachován |
| **M04** Samostatný Timetable a Dataset Browser | P0 | feature + perf fix | **Implementováno** (indexování a 2 000-eventová zátěž ověřeny v Node 24) | `ui/src/screens/TimetableScreen.tsx`, `ui/src/components/{Schedule.tsx,scheduleModel.ts}`, `ui/src/screens/ImportScreen.tsx`, `ui/src/api/mock/fixture.ts` | Sdílená read-only komponenta `Schedule` (žádná kopie kalendáře), pohledy `building`/`course` + podmíněný `student` (aktivní jen s `ds.students`), kombinované průnikové filtry, reset, kompaktní režim nad 150 položek, `Browser` se všemi 10 druhy entit a resetem `usePaged` |
| **M05** Dashboard, History a navigace | P0 | feature | **Implementováno** (staticky ověřeno, DOM čeká na browser) | `ui/src/screens/{DashboardScreen.tsx,HistoryScreen.tsx}`, `ui/src/App.tsx`, `ui/src/api/mock/adapter.ts` | Zachován tok `Datasety -> Plánování -> Výsledek`, přidán `Přehled`, `Rozvrh`, `Historie`, `Nastavení`; otevření záznamu v Historii neodpojí aktivní běh; explicitní sdělení životnosti `sessionStorage` |
| **M06** Testovací brána a regrese | P0 | QA / testy | **Testy napsány (7 souborů / 28 Vitest testů); spuštění `npm test` / `npm run build` / browser `BLOCKED`** | `ui/src/utils/storageAndCrypto.test.ts`, `ui/src/store.test.ts`, `ui/src/export/csvAndDiff.test.ts`, `ui/src/components/scheduleModel.test.ts`, `ui/src/api/mock/ui11Scenarios.test.ts` (původní `reducer.test.ts` a `adapter.test.ts` nedotčeny) | Všechny nové testy běží v čistém Node prostředí Vitestu bez potřeby nových devDependencies/změny lockfile; logika 12/12 sad spuštěna v Node 24 |
| **M07** Settings jako bezpečný mock konfigurátor | P1 | mock-only feature | **Implementováno** (policy + preflight ověřeny v Node 24) | `ui/src/settings/model.ts`, `ui/src/screens/SettingsScreen.tsx`, `ui/src/screens/ConfigScreen.tsx`, `ui/src/api/mock/adapter.ts` | Žádné pole pro skutečný API klíč (jen boolean/enum demo pověření), 0 `fetch` volání, výchozí `temperature: 0.01`, cloud/paid default OFF, paid fallback blokován, neznámá cena/kvóta = `nedostupné` |
| **M08** Ruční návrhy a asistent rozvrhu | P1 | mock-only feature | **Implementováno** (parser + `proposeManualMove` ověřeny v Node 24) | `ui/src/assistant/parser.ts`, `ui/src/components/{ProposalDrawer.tsx,AssistantDrawer.tsx}`, `ui/src/screens/{TimetableScreen.tsx,ResultScreen.tsx}` | Ruční návrh nikdy nemění `board` (jen `ACCEPTED_AS_PROPOSAL`/`REJECTED`/`STALE_REVISION`), zamčená událost -> `HARD_LOCK_FORBIDDEN`; asistent označen `MOCK INTERPRETATION`, tvrdá nedostupnost -> `NEEDS_NEW_DATASET`, měkká preference -> stávající feedback flow (`NOT_APPLIED`) |
| **M09** UX, agentní monitoring a základní analytika | P1 | feature + UX fix | **Implementováno** (analytika + graf hran ověřeny v Node 24, kontrast matematicky ověřen) | `ui/src/analytics/{metrics.ts,graph.ts}`, `ui/src/components/{AnalyticsPanel.tsx,AgentGraph.tsx}`, `ui/src/screens/MonitorScreen.tsx`, `ui/src/theme.ts`, `ui/src/styles.css`, `ui/index.html` | `.badge.info` opraven (kontrast 6,26:1), chytrý auto-scroll v `Timeline` + filtr iterací, light/dark/system téma (všechny dark páry ≥ 6,9:1), Pause/Resume poctivě ponecháno disabled s vysvětlením, `TIMEOUT` oddělen od `FAILED`/`STOPPED` |

---

## 4. CoS traceability table

> **Poznámka k metodice stavů:** `PASS_MOCK` je uděleno **pouze** tam, kde bylo celé kritérium přímo spuštěno a potvrzeno v Node 24 (`verify-pure-ts.mjs` / `verify-adapter-and-store.mjs`). Pokud byla ověřena čistá TS logika, ale část kritéria vyžaduje browser/DOM (např. kliknutí na tlačítko nebo vizuální render), je stav konzervativně **`PARTIAL`** (nikoli `PASS_MOCK`). Čistě UI/DOM kritéria bez spuštěného browseru jsou **`NOT_VERIFIED`**. Toolchain brána bez `node_modules` je **`BLOCKED`**.

| ID | Priorita | Stav | Evidence (`cesta:symbol/řádky` + spuštěný test / výsledek) | Remaining work |
|---|---|---|---|---|
| **M01.1** | P0 | `PARTIAL` | `ui/src/utils/storage.ts:readVersioned,writeVersioned`, `ui/src/store.ts:36,396`, `ui/src/App.tsx:194-203`; Node 24 test `M01.1` PASS (corrupt JSON, unsupported version, QuotaExceededError, unrelated key preserved) | Ověřit zobrazení varovného banneru v prohlížeči |
| **M01.2** | P0 | `PARTIAL` | `ui/src/store.ts:ensureListeners,init,retryInit,dispose`, `ui/src/App.tsx:97-111`; Node 24 test `M01.2` PASS (boot error -> retry ready, `addCount === 2` bez duplicit) | Ověřit kliknutí na tlačítko „Zkusit znovu“ v prohlížeči |
| **M01.3** | P0 | `PARTIAL` | `ui/src/utils/route.ts:safeDecodeSegment,parseHashRoute`, `ui/src/components/ErrorBoundary.tsx`, `ui/src/main.tsx:11-16`; Vitest test napsán v `ui11Scenarios.test.ts:27-31` | Spustit Vitest a ověřit render `ErrorBoundary` v DOM |
| **M01.4** | P0 | `NOT_VERIFIED` | `ui/src/App.tsx:135` (`key`), `ui/src/screens/CaseScreen.tsx:37-47`, `ui/src/screens/ResultScreen.tsx:206-256,374,392` (`key={run.run_id}`, `activeRunIdRef` guard) | Ověřit přepínání běhu A->B a případu A->B v prohlížeči/RTL |
| **M01.5** | P0 | `PARTIAL` | `ui/src/utils/route.ts:followUpModeFor`, `ui/src/screens/ResultScreen.tsx:417`, `ui/src/screens/CaseScreen.tsx:322`; Node 24 AC03 guard PASS (`FRESH_WITH_HARD_LOCKS`); `followUpModeFor` v `ui11Scenarios.test.ts:30-32` | Spustit `ui11Scenarios.test.ts` ve Vitestu a ověřit přechod v prohlížeči |
| **M01.6** | P0 | `PARTIAL` | `ui/src/screens/ImportScreen.tsx:222-243` (`sendFiles` vs `sendSample`), `ui/src/screens/ConfigScreen.tsx:78-167` (plný `config` do `checkRun`, `noPlanner`); Node 24 test `PLANNER_REQUIRED` PASS | Ověřit empty drop a debounce preflight v DOM |
| **M01.7** | P0 | `PASS_MOCK` | `ui/src/utils/crypto.ts:safeRandomId,safeSha256,getCryptoContextWarning`, `ui/src/api/mock/adapter.ts:255-261`; Node 24 test `M01.7` PASS (RFC4122 fallback bez `randomUUID`, `safeSha256` bez `subtle` vrací `ok: false`, reálný SHA-256 v Secure Contextu) | Spustit `storageAndCrypto.test.ts` ve Vitestu |
| **M02.1** | P0 | `PASS_MOCK` | `ui/src/store.ts:scheduleReconnect,manualReconnect`, `ui/src/App.tsx:167-179`; Node 24 test `M02.1` PASS (disconnect bez `online` -> 5× backoff -> `stale` -> `manualReconnect` -> `online`) | Ověřit UI banner a tlačítko „Obnovit spojení“ v prohlížeči |
| **M02.2** | P0 | `PASS_MOCK` | `ui/src/store.ts:connectGen,connectInternal,leaveRun,teardownStream`; Node 24 test `M02.2` PASS + `store.test.ts` (single active subscription, `leaveRun` -> `activeSubs === 0`) | Spustit `store.test.ts` ve Vitestu |
| **M02.3** | P0 | `PASS_MOCK` | `ui/src/store.ts:loadSnapshotAndConsistentHistory,hasSequenceGap,flush`, `ui/src/api/mock/adapter.ts:384-389`; Node 24 testy reduceru + store PASS (`duplicate`/`gap`/`foreign`, nepřekonatelná mezera -> `stale`) | Spustit `store.test.ts` a `reducer.test.ts` ve Vitestu |
| **M02.4** | P0 | `PARTIAL` | `ui/src/api/mock/fixture.ts:DEMO_RUN_SCENARIOS`, `ui/src/api/mock/scripts.ts:runScript`; Node 24 testy PASS pro `quick-valid`, `timeout-demo`, `failed-demo`, `disconnect-demo`, AC04/AC06/AC08 | Ověřit volbu scénářů z `ConfigScreen` v prohlížeči |
| **M02.5** | P0 | `PASS_MOCK` | `ui/src/store.ts:init,resetDemoData`, `ui/src/api/mock/adapter.ts:520-526`; Node 24 test `M02.5` PASS (obnova v session, idempotence, reset maže jen `cfai.*` a zachovává cizí klíče) | Ověřit reload prohlížeče a potvrzovací dialog resetu v DOM |
| **M03.1** | P0 | `PARTIAL` | `ui/src/export/csv.ts:buildScheduleCsv`, `ui/src/api/mock/adapter.ts:242-278`; Node 24 test `M03.1` PASS (BOM, `text/csv;charset=utf-8`, diakritika, 11 unikátních řádků ze snapshotu) | Ověřit skutečné stažení souboru kliknutím v prohlížeči |
| **M03.2** | P0 | `PARTIAL` | `ui/src/export/csv.ts:sanitizeCsvCell`, `ui/src/components/ui.tsx:download,DOWNLOAD_REVOKE_DELAY_MS`; Node 24 test `M03.2` PASS (`=SUM`, `+cmd`, `-cmd`, `@`, whitespace/control znaky, typovaná čísla) | Ověřit odložený `URL.revokeObjectURL` v browser/jsdom testu |
| **M03.3** | P0 | `PASS_MOCK` | `ui/src/diff/scheduleDiff.ts:computeScheduleDiff`; Node 24 test `M03.3` PASS (unchanged=1, moved=3 vč. time+room=1, newly_assigned=1, unassigned=1, sdílený event jednou) | Spustit `csvAndDiff.test.ts` ve Vitestu |
| **M03.4** | P0 | `PASS_MOCK` | `ui/src/diff/scheduleDiff.ts:computeScheduleDiff`, `ui/src/export/csv.ts:buildScheduleCsv`, `ui/src/api/mock/adapter.ts`; Node 24 testy `M03.4` + AC09 JSON regrese PASS | Ověřit zobrazení `ScheduleDiff` bez reference v prohlížeči |
| **M04.1** | P0 | `NOT_VERIFIED` | `ui/src/screens/TimetableScreen.tsx`, `ui/src/App.tsx:19,125` (zdroj existing/active/result, `scheduleKey`, reset drawerů při přepnutí) | Ověřit přepínání zdrojů a deep link z Výsledku v prohlížeči |
| **M04.2** | P0 | `PARTIAL` | `ui/src/components/scheduleModel.ts:inView,buildScheduleIndex`, `ui/src/components/Schedule.tsx:120-237`; Node 24 test `M04.2` PASS (`building`, `course`, `student`, kombinace, unikátní klíče návrhů) | Ověřit UI ovládání filtrů, disabled `Student` bez fixture a reset v prohlížeči |
| **M04.3** | P0 | `NOT_VERIFIED` | `ui/src/components/Schedule.tsx:76-86,158-194,295-360` (Escape/focus návrat, textové odznaky + ikony, `assignedCount` 1× pro sdílený event) | Ověřit klávesnicovou navigaci a focus v prohlížeči |
| **M04.4** | P0 | `NOT_VERIFIED` | `ui/src/screens/ImportScreen.tsx:Browser` (všech 10 entit vč. `courses`, `events`, `buildings`, `agents`, `calendar`, `usePaged` resetKey, `nedostupné` pro chybějící pole) | Ověřit přepínání entit a stránkování v prohlížeči |
| **M04.5** | P0 | `PARTIAL` | `ui/src/api/mock/fixture.ts:buildStressDataset,buildStressTimeline`, `ui/src/components/scheduleModel.ts:COMPACT_THRESHOLD,buildScheduleIndex`; Node 24 stress test PASS (`2000` eventů, `30` agentů, `5000` timeline eventů, index filtr `p95 = 4,18 ms`) | Změřit DOM render/filtr latenci v reálném prohlížeči a ověřit kompaktní rozbalování |
| **M05.1** | P0 | `NOT_VERIFIED` | `ui/src/screens/DashboardScreen.tsx` (CTA bez datasetu, metriky přímo ze `store`, odkazy na detaily, neznámé = `nedostupné`) | Ověřit interaktivní průchod Dashboardem v prohlížeči |
| **M05.2** | P0 | `NOT_VERIFIED` | `ui/src/screens/HistoryScreen.tsx` (seznam běhů, filtry, lokální `detail` state neodpojuje `store.run`, porovnání přes `ScheduleDiff`) | Ověřit se dvěma demo běhy a současně běžícím během v prohlížeči |
| **M05.3** | P0 | `NOT_VERIFIED` | `ui/src/screens/HistoryScreen.tsx:48-84,104-106`, `ui/src/App.tsx:129`; deep link `#/history/:runId`, řízený error pro neznámé ID, upozornění na životnost `sessionStorage` | Ověřit reload a neexistující `runId` v prohlížeči |
| **M06.1** | P0 | `BLOCKED` | `npm ci --offline` -> exit 1 (`ENOTCACHED`); `npm ci` -> exit 1 (offline sandbox). `npm run build` a `npm test` nelze spustit bez `ui/node_modules`. | Spustit `npm ci && npm run build && npm test` mimo offline sandbox |
| **M06.2** | P0 | `BLOCKED` | Napsáno 7 Vitest souborů (28 testů: 10 původních + 18 nových pokrývajících M01–M09), ale `vitest run` je blokován absencí `ui/node_modules` (doplňkově spuštěno 12/12 Node 24 logic sad PASS). | Spustit `npm test` ve Vitestu po `npm ci` |
| **M06.3** | P0 | `BLOCKED` | Žádný dostupný Vite server (`node_modules` chybí) ani Playwright/browser runner; manuální scénář připraven v sekci 6. | Spustit browser smoke (`1440×900` + `1024×768`) po `npm ci` |
| **M07.1** | P1 | `NOT_VERIFIED` | `ui/src/screens/SettingsScreen.tsx`, `ui/src/settings/model.ts:validateProviderProfile,loadDemoSettings,saveDemoSettings` | Ověřit CRUD profilů a reload v prohlížeči |
| **M07.2** | P1 | `PARTIAL` | `ui/src/screens/SettingsScreen.tsx` (0 password/key inputů, jen boolean `credential_state`), `grep` potvrdil 0 `fetch`; Node 24 test `simulateProviderHealthCheck` PASS | Ověřit kliknutí health check a přepínání stavů v prohlížeči |
| **M07.3** | P1 | `PASS_MOCK` | `ui/src/settings/model.ts:createDefaultSettings,evaluateSettingsPolicy`, `ui/src/api/mock/adapter.ts:186-210`; Node 24 testy PASS (`temp=0.01`, cloud/paid OFF, `PAID_FALLBACK_BLOCKED`, `UNSUPPORTED_TEMPERATURE_PARAM`, neznámé = `null`) | Spustit `ui11Scenarios.test.ts` ve Vitestu |
| **M07.4** | P1 | `NOT_VERIFIED` | `ui/src/screens/ConfigScreen.tsx:221-319`, `ui/src/screens/ResultScreen.tsx:331-332` (propis `method_profile`/`seed`, disabled nepodporované volby s důvodem, backend claims `DEFERRED`) | Ověřit konfiguraci a souhrn v prohlížeči |
| **M08.1** | P1 | `PARTIAL` | `ui/src/components/ProposalDrawer.tsx`, `ui/src/api/mock/adapter.ts:456-514`; Node 24 test `proposeManualMove` PASS (`ACCEPTED_AS_PROPOSAL` nemění `board`, `HARD_LOCK_FORBIDDEN`, `STALE_REVISION`) | Ověřit otevření draweru z detailu eventu a klávesnicové ovládání v prohlížeči |
| **M08.2** | P1 | `PARTIAL` | `ui/src/assistant/parser.ts:parseMockAssistantQuery`, `ui/src/components/AssistantDrawer.tsx`; Node 24 test všech 4 vzorů + `UNSUPPORTED` PASS (`NEEDS_NEW_DATASET`, `NEEDS_CLARIFICATION`, `SOFT_PREFERENCE`) | Ověřit editaci a potvrzení v `AssistantDrawer` v prohlížeči |
| **M08.3** | P1 | `PARTIAL` | `ui/src/components/AssistantDrawer.tsx:100-140`, `ui/src/api/mock/adapter.ts:postFeedback,confirmFeedback`; Node 24 feedback flow PASS | Ověřit zrušení a stale-revision guard v `AssistantDrawer` v prohlížeči |
| **M09.1** | P1 | `NOT_VERIFIED` | `ui/src/screens/MonitorScreen.tsx:Timeline` (`atBottom` scroll guard, tlačítko „Zpět na nejnovější“, filtr iterace vč. „Bez iterace“, text search, reset), `ui/src/styles.css:.badge.info` (kontrast 6,26:1) | Ověřit scrollování a vizuální vzhled `.badge.info` v prohlížeči |
| **M09.2** | P1 | `NOT_VERIFIED` | `ui/src/theme.ts`, `ui/src/styles.css:28-49` (dark tokeny, matematicky ověřen kontrast ≥ 6,9:1), `ui/src/App.tsx:58-65,180-191`, `ui/index.html:6` | Ověřit přepínání light/dark/system, reload a a11y v prohlížeči |
| **M09.3** | P1 | `PARTIAL` | `ui/src/analytics/graph.ts:extractCommunicationEdges`, `ui/src/components/AgentGraph.tsx`, `ui/src/screens/MonitorScreen.tsx:Agents`; Node 24 testy AC06/AC08 + `extractCommunicationEdges` PASS | Ověřit SVG graf a přístupný list v prohlížeči |
| **M09.4** | P1 | `PASS_MOCK` | `ui/src/analytics/metrics.ts:computeRunAnalytics`, `ui/src/components/AnalyticsPanel.tsx`; Node 24 testy PASS (`assigned=11`, `hardViolations=0`, `diffMoved=null` vs `1`, `llmCostUsd=null`, `roomSlotOccupancy=11/120`) | Ověřit render `AnalyticsPanel` v Dashboardu a Výsledku |

### Souhrn pokrytí CoS (jmenovatel odděleně pro P0 a P1, žádné DEFERRED v čitateli)

| Skupina | Celkem (jmenovatel) | `PASS_MOCK` | `PARTIAL` | `NOT_VERIFIED` | `BLOCKED` | `FAIL` |
|---|---:|---:|---:|---:|---:|---:|
| **P0 (`M01–M06`)** | **27** | 7 | 10 | 7 | 3 | 0 |
| **P1 (`M07–M09`)** | **11** | 2 | 5 | 4 | 0 | 0 |
| **Celkem (`M01–M09`)** | **38** | **9** | **15** | **11** | **3** | **0** |

---

## 5. Původní audit `UI-001` až `UI-018` — stav pro mock

> **Metodické upozornění:** Skóre z `report-ui-1.md` (audit proti cílovému produkčnímu checklistu `A01–K05`) a CoS pokrytí v tomto reportu (implementace `UI 1.1 Mock MVP`) mají rozdílný rozsah a jmenovatel a nelze je přímo numericky srovnávat. Níže je explicitní mapování každého nálezu z auditu 1:

| Audit ID | Původní závažnost | Stav po UI 1.1 Mock MVP | Vazba na CoS | Vysvětlení a důkaz |
|---|---|---|---|---|
| `UI-001` | BLOCKER | `DEFERRED_BACKEND` | *(mimo mock scope)* | **Nevyřešeno mockem.** Aplikace nadále záměrně používá `createMockApi`; reálný HTTP/SSE adaptér a backend zůstávají odloženy. |
| `UI-002` | HIGH | `PARTIAL_MOCK` | `M01.1`, `M01.2` | Ošetřeno v `utils/storage.ts` a `store.ts` (`bootStatus`, `retryInit`, memory fallback); logika prošla v Node 24, UI banner/retry čeká na browser. |
| `UI-003` | HIGH | `FIXED_MOCK` | `M02.1`, `M02.2`, `M02.3` | Opraveno v `store.ts` (generační token `connectGen`, bounded backoff reconnect, single subscription, `getRunSnapshotWithHistory`); plně ověřeno v Node 24. |
| `UI-004` | HIGH | `NOT_VERIFIED` | `M01.4`, `M01.5` | Opraveno v kódu (`key={runId}`, `key={caseId}`, `CaseScreen` reset, `activeRunIdRef`, `followUpModeFor`); čeká na ověření v prohlížeči/Vitestu. |
| `UI-005` | HIGH | `PARTIAL_MOCK` | `M03.1`, `M03.2` | Přidán `export/csv.ts` (BOM, sanitizace formula injection, 1 řádek/event, `DEMO_DRAFT`) a zpožděný `URL.revokeObjectURL` v `ui.tsx`; CSV logika prošla v Node 24, download v prohlížeči neověřen. |
| `UI-006` | MEDIUM | `DEFERRED_BACKEND` | *(P2 / mimo scope)* | Víceperiodové bloky záměrně nezavedeny bez schváleného datového kontraktu `v1.0`. |
| `UI-007` | MEDIUM | `PARTIAL_MOCK` | `M01.6` | Opraveno v `ImportScreen.tsx` (`sendFiles` ignoruje prázdný výběr), `ConfigScreen.tsx` (plný `config` do `checkRun`, kontrola `noPlanner`) a `adapter.ts` (`PLANNER_REQUIRED`). |
| `UI-008` | MEDIUM | `PARTIAL_MOCK` | `M01.3` | Přidán `safeDecodeSegment` (`utils/route.ts`) a `ErrorBoundary` (`components/ErrorBoundary.tsx`, `main.tsx`). |
| `UI-009` | BLOCKER | `PARTIAL_MOCK` *(backend část `DEFERRED_BACKEND`)* | `M07.1–M07.4` | Prezentační bezpečný mock konfigurátor (`SettingsScreen`, `settings/model.ts`) implementován bez polí pro tajemství a bez sítě; skutečný secret vault, SSRF a reálný budget guard zůstávají `DEFERRED_BACKEND`. |
| `UI-010` | HIGH | `PARTIAL_MOCK` *(auth/RBAC `DEFERRED_BACKEND`)* | `M01.7` | Frontendový pád bez `randomUUID`/`crypto.subtle` vyřešen v `utils/crypto.ts` (ověřeno v Node 24); autentizace a RBAC jsou `DEFERRED_BACKEND`. |
| `UI-011` | HIGH | `PARTIAL_MOCK` *(produktové rozhodnutí `OPEN`)* | `M08.2`, `M08.3` | Konzervativní mock řešení v `AssistantDrawer` + `assistant/parser.ts` (tvrdá nedostupnost -> `NEEDS_NEW_DATASET`, měkká -> feedback flow); finální rozhodnutí o budoucím NL replanningu zůstává otevřené. |
| `UI-012` | MEDIUM | `PARTIAL_MOCK` | `M03.3`, `M03.4`, `M04.4` | Přidán `ScheduleDiff` (ověřeno v Node 24) a kompletní 10-entitní `Browser` v `ImportScreen.tsx`. |
| `UI-013` | LOW | `NOT_VERIFIED` | `M09.1`, `M09.2` | Opraveno `.badge.info`, chytrý auto-scroll v `Timeline`, `usePaged` resetKey a přidán light/dark/system režim; vizuální ověření v prohlížeči čeká na `node_modules`. |
| `UI-014` | MEDIUM | `PARTIAL_MOCK` | `M04.2`, `M04.5` | Memoizované `Map` indexy v `scheduleModel.ts`, `MonitorScreen.Agents` a `ImportScreen.Browser`, kompaktní režim `> 150` položek; Node 24 index `p95 = 4,18 ms` (2 000 eventů), browser DOM render neověřen. |
| `UI-015` | HIGH | `OPEN` *(toolchain `BLOCKED`)* | `M06.1–M06.3` | Napsáno 18 nových Vitest testů (celkem 28), ale `npm run build` a `npm test` stále vyžadují instalaci `ui/node_modules`; linter a Playwright E2E zatím nepřidány. |
| `UI-016` | MEDIUM | `DEFERRED_BACKEND` | *(dokumentováno)* | Závazné specifikace stále chybí ve workspace; všechny nové typy v `api/types.ts` a `ui/README.md` jsou explicitně označeny jako `provisional / mock contract`. |
| `UI-017` | MEDIUM | `PARTIAL_MOCK` *(P2 části `DEFERRED_BACKEND`)* | `M04`, `M05`, `M08`, `M09` | Implementován Dashboard, samostatný Timetable, History, `ProposalDrawer`, `AnalyticsPanel`; P2 (multi-project, Experiments, D&D, produkční rollback) odloženo. |
| `UI-018` | MEDIUM | `PARTIAL_MOCK` *(Pause/Resume engine `DEFERRED_BACKEND`)* | `M07.4`, `M09.1`, `M09.3` | Přidány capability-gated demo volby v `ConfigScreen`, `AgentGraph`, filtr iterací a `TIMEOUT`; Pause/Resume poctivě disabled. |

---

## 6. Nové routes, UX a user journeys

### Nové a rozšířené routes
- `#/dashboard` (nová výchozí route) — přehled datasetu, aktuálního běhu, eskalace, analytiky, posledních běhů a bezpečný reset demo dat.
- `#/datasets` — rozšířený 10-entitní `Browser`, nový demo scénář `with-students`, ochrana prázdného dropu.
- `#/planning` — rozšířená konfigurace (`demo_run_scenarios`, `method_profiles`, `seed`, `max_conflict_attempts`, plný G6 preflight) a v monitoru `AgentGraph`, tlačítko „Simulovat výpadek spojení (DEMO)“, `TIMEOUT` stav a chytrý auto-scroll v `Timeline`.
- `#/timetable` a `#/timetable/:source/:runId` — samostatný rozvrh nad sdílenou komponentou `Schedule` s výběrem zdroje, pohledy `building`/`course`/`student`, kombinovanými filtry, kompaktním režimem a `ProposalDrawer` + `AssistantDrawer`.
- `#/result` a `#/result/:runId` — doplněn `ScheduleDiff`, `AnalyticsPanel`, CSV export (`schedule.csv`), deep link a drawery.
- `#/history` a `#/history/:runId` — seznam běhů relace s filtry, izolované prohlížení historického logu bez odpojení aktivního běhu a kompatibilní srovnání přes `ScheduleDiff`.
- `#/settings` — bezpečný mock konfigurátor providerů, modelů, kvót a politiky bez klíčů a bez sítě.
- Neznámé routes a `#/planning/case/%` — bezpečně dekódovány bez pádu, s kontrolovaným fallbackem a `ErrorBoundary`.

### Připravený manuální browser smoke scénář (k provedení po `npm ci`)
Protože prohlížeč nebylo možné spustit bez `node_modules`, jsou všechny vizuální a klávesnicové průchody `NOT_VERIFIED` (žádné screenshoty nevznikly). Reprodukovatelný smoke postup na `1440×900` a `1024×768`:
1. `cd ui && npm ci && npm run dev -- --host 127.0.0.1 --port 5173`, otevřít `http://127.0.0.1:5173/?mockSpeed=0.1`.
2. **Journey 1 (Happy path + eskalace + export + historie):** Dashboard -> CTA „Načíst ukázkový dataset“ -> `valid` -> Plánování -> `fresh` + `multiagent` -> Monitor -> čekat na `case-02` (5/5) -> Case detail -> schválit `alt-1` -> Výsledek (`VALID_COMPLETE`) -> ověřit `ScheduleDiff` (bez reference), `AnalyticsPanel`, stáhnout `schedule.csv` i `schedule.json` -> Historie -> ověřit záznam běhu i po F5 reloadu.
3. **Journey 2 (Invalid import + replan diff + ruční návrh + asistent):** Datasety -> `existing` -> zkusit `rejected` (předchozí dataset zůstane aktivní) -> Plánování -> `fresh` blokováno (`FRESH_WITH_HARD_LOCKS`) -> přepnout na `replan` -> Výsledek -> ověřit `ScheduleDiff` (1 přesunutý `E:MC2`, 2 nově přiřazené `E:FL`, `E:DL2`) -> otevřít Rozvrh -> z detailu `E:X1` odeslat `ProposalDrawer` (`ACCEPTED_AS_PROPOSAL`, board se nemění) a z `E:L` (`HARD_LOCK_FORBIDDEN`) -> otevřít `AssistantDrawer` a vyzkoušet všechny 4 vzory.
4. **Journey 3 (Disconnect/reconnect + Settings + Dark mode):** Plánování -> `disconnect-demo` -> ověřit banner „Obnovování spojení“ a návrat na „Spojení aktivní“ bez reloadu -> Nastavení -> povolit `OpenRouter` jako fallback při vypnuté placené inferenci -> ověřit blokující hlášku `PAID_FALLBACK_BLOCKED` -> přepnout vzhled `Světlý` / `Tmavý` / `Systém` a zkontrolovat čitelnost, focus ring a absenci horizontálního overflow na `1440×900` a `1024×768`.

---

## 7. Test report

### Baseline vs. finální stav příkazů

| Kontrola | Příkaz | Exit code | Výsledek / počty | Stav |
|---|---|---:|---|---|
| Baseline `npm ci --offline` | `cd ui && npm ci --offline` | 1 | `ENOTCACHED` (`vitest-5.1.2.tgz` není v lokální cache) | `BLOCKED` |
| Baseline `npm ci` (sandbox) | `cd ui && npm ci` | 1 | Síťová instalace blokována sandboxem (bypass zakázán pravidly) | `BLOCKED` |
| Build + strict typecheck | `cd ui && npm run build` (`tsc --noEmit && vite build`) | — | Nespustitelné bez `ui/node_modules` | `BLOCKED` |
| Vitest suite (7 souborů / 28 testů) | `cd ui && npm test` (`vitest run`) | — | Nespustitelné bez `ui/node_modules` (4 `reducer.test.ts` + 6 `adapter.test.ts` + 3 `storageAndCrypto.test.ts` + 5 `store.test.ts` + 3 `csvAndDiff.test.ts` + 2 `scheduleModel.test.ts` + 5 `ui11Scenarios.test.ts`) | `BLOCKED` |
| Browser smoke (`1440×900`, `1024×768`) | Playwright / browser | — | Nedostupný dev server i browser test runner | `BLOCKED / NOT_VERIFIED` |
| Lint | *(není nakonfigurován)* | — | V `ui/package.json` není linter (nepřidáván z důvodu offline blokace instalací) | `NOT_CONFIGURED` |
| **Doplňková kontrola relativních importů** | `node -e ...` přes `ui/src/**/*.{ts,tsx}` | **0** | **56 TS/TSX souborů zkontrolováno, 0 rozbitých relativních importů** | `PASS (static)` |
| **Doplňková kontrola síťových volání** | `grep -rnE '\b(fetch\|XMLHttpRequest\|WebSocket\|EventSource)\s*\(' ui/src` | **0** *(0 shod)* | **0 síťových volání v `ui/src/`** | `PASS (static)` |
| **Doplňková kontrola `git diff --check`** | `git diff --check` | **0** | **0 chyb formátování/konfliktů** | `PASS (static)` |
| **Doplňkový Node 24 běh čisté TS logiky** | `node --experimental-transform-types .../scratch/verify-pure-ts.mjs` (Node `v24.14.0`, macOS) | **0** | **9/9 sad PASS, 0 FAIL** (`storage`, `crypto`, `csv`, `scheduleDiff`, `scheduleModel` + 2 000-event stress, `reducer`, `settings/model`, `assistant/parser`, `analytics/metrics`, `scripts`) | `PASS_MOCK (Node 24 logic)` |
| **Doplňkový Node 24 běh `createMockApi` + `createAppStore`** | `node --experimental-transform-types .../scratch/verify-adapter-and-store.mjs` (Node `v24.14.0`, stub pouze pro `react`/`i18n` JSX) | **0** | **3/3 sad PASS, 0 FAIL** (plná regrese AC01–AC11, `timeout`/`failed`/`quick-valid`, LLM temp preflight, `proposeManualMove`, `store` init/retry, 5× backoff reconnect, `leaveRun`, `resetDemoData`) | `PASS_MOCK (Node 24 logic)` |

### Performance metodika a měření (`M04.5`)
- **Fixture:** `buildStressDataset(2000, 30)` (`2 000` událostí, `30` plánovacích agentů + arbitr, `6` budov, `60` místností, `80` učitelů, `40` skupin, `100` kurzů) + `buildStressTimeline(5000, 30)` (`5 000` timeline událostí).
- **Měření v Node `v24.14.0` (macOS, čistý indexovací algoritmus `buildScheduleIndex`, 20 po sobě jdoucích běhů se střídáním filtrů budovy a textového dotazu):** `p95 = 4,18 ms` (limit `< 200 ms` splněn s rezervou).
- **Omezení:** Jde o měření čistého indexovacího/filtračního algoritmu v Node 24, **nikoli** o měření browserového React DOM renderu — latence DOM vykreslení v prohlížeči zůstává `NOT_VERIFIED` do spuštění v prohlížeči.

### Zachování původních akceptačních scénářů `AC01–AC11`
- `AC01` (validní/odmítnutý import zachová předchozí snapshot): zachováno, logika ověřena v Node 24.
- `AC02` (chronologické řazení period, přestávky, 1× počítání sdíleného eventu): zachováno, ověřeno v Node 24.
- `AC03` (`fresh` blokován zámky, konfliktní zámky blokují `replan`, `validate_existing` bez solveru): zachováno, ověřeno v Node 24.
- `AC04` (`PROPOSAL_PUBLISHED` ≠ `TRANSACTION_COMMITTED`, pořadí vyjednávacích událostí): zachováno, ověřeno v Node 24.
- `AC05` (deduplikace/gap/foreign eventy, obnova po reloadu): zachováno a posíleno o atomický snapshot + backoff reconnect, ověřeno v Node 24.
- `AC06` (`STALE_REVISION`, `FORBIDDEN`, idempotence `request_id`, pokusy 5/5): zachováno, ověřeno v Node 24.
- `AC07` (připomínka nemění rozvrh, explicitní potvrzení, neznámé ID -> chyba): zachováno v `adapter.ts` a `adapter.test.ts`.
- `AC08` (schválení `alt-1` -> `VALID_COMPLETE`; `STOP`/`REQUEST_ALTERNATIVE` -> neplatný výsledek): zachováno, ověřeno v Node 24.
- `AC09` (export `validation_report.json` pro `validate_existing`, `result_manifest.json` se SHA-256 + nově `schedule.csv`): zachováno a rozšířeno, ověřeno v Node 24.
- `AC10` (`DEMO / MOCK` viditelné na všech nových obrazovkách, `nedostupné` pro nehlášené čítače): zachováno ve všech 9 obrazovkách.
- `AC11` (`STOP` a odmítnutí pozdního rozhodnutí po ukončení běhu): zachováno v `adapter.ts` a `adapter.test.ts`.

---

## 8. Budoucí backend handoff

### Provisional mock kontrakty přidané v `ui/src/api/types.ts` (nejsou dohodnutým backend schématem)
1. `Api.getRunSnapshotWithHistory?(run_id)` — atomický návrat `{ snapshot, events }` do `snapshot.cursor` (eliminuje mezeru mezi paralelním `getRun` a `getEvents`).
2. `RunStatus` / `Verdict` rozšířeno o `'TIMEOUT'` (odděleno od `'FAILED'` a `'STOPPED'`).
3. `ResultFile` rozšířeno o volitelné `mime_type` a `draft` + generování `schedule.csv`.
4. `RunSummary` obohaceno o volitelné `planner`, `dataset_name`, `dataset_revision`, `finished_at`, `verdict`.
5. `RunEvent` obohaceno o volitelné `iteration?: number | null`.
6. `Dataset.students?: Student[]` — výhradně volitelná syntetická demo fixture pro podmíněný pohled `Student` (není povinným polem `campusflowai/1.0`).
7. `RunConfig` + `Capabilities` rozšířeny o volitelné demo pole (`method_profile`, `seed`, `max_conflict_attempts`, `provider_profile_id`, `decision_temperature`, `demo_run_scenario`, `soft_weight_controls`).
8. `Api.proposeManualMove?(run_id, ManualProposalRequest)` -> `ManualProposalReply` (`ACCEPTED_AS_PROPOSAL` | `REJECTED` | `STALE_REVISION`).
9. `Api.parseAssistantQuery?(AssistantParseRequest)` -> `AssistantInterpretation` (`HARD_UNAVAILABILITY` | `SOFT_PREFERENCE` | `NEEDS_CLARIFICATION` | `UNSUPPORTED`).
10. `ui/src/settings/model.ts` — pouze prezentační lokální model bez tajemství; při napojení backendu nutno nahradit serverovým provider registry, secret vaultem, SSRF-chráněným health checkem a server-side budget guardem.

### Otevřené otázky pro backend / vlastníka projektu
- **Rozpor `UI-011`:** Zda má budoucí reálný backend podporovat dočasnou nedostupnost učebny/předmětu/učitele přímo v replan běhu přes NL asistenta, nebo zda tvrdé změny zůstanou trvale v externí přípravné aplikaci (`NEEDS_NEW_DATASET`).
- **Kompatibilita s `engine` a `format-prepper`:** Není nijak ověřena (tyto větve nebyly v tomto checkoutu čteny). Před implementací `createHttpApi` je nutné sjednotit OpenAPI/JSON Schema proti `CampusFlowAI_DATASET_FORMAT_v1.0.md` (včetně kódů `H01–H11`, víceperiodových událostí, vybavení a cestovní matice).

---

## 9. Backlog

### Okamžitý další krok pro dokončení `READY_MOCK_MVP` (P0)
1. **Odblokovat a spustit testovací bránu `M06` (P0):** V prostředí s přístupem k npm registry spustit `cd ui && npm ci && npm run build && npm test`. *Akceptační test:* exit 0 pro `tsc --noEmit`, `vite build` i všech 28 Vitest testů v 7 souborech bez úprav strictness.
2. **Browser smoke & a11y ověření (P0/P1):** Spustit `npm run dev -- --host 127.0.0.1 --port 5173` a ověřit manuálně nebo Playwrightem 3 smoke journeys z sekce 6 na `1440×900` a `1024×768` (vč. light/dark přepnutí, klávesnice, Escape/focus, `ProposalDrawer`, `AssistantDrawer`, `Timeline` scroll, `Schedule` kompaktního režimu). *Akceptační test:* 0 uncaught console/page errors, 0 nechtěného horizontálního overflow, 100 % funkcí dostupných klávesnicí.
3. **Doplnit komponentové testy (P1):** Přidat minimální RTL/jsdom nebo Playwright testy pro `M01.4`, `M04.1`, `M05.1–M05.3`, `M07.1`, `M09.1–M09.2` (po schválení devDependencies).

### Odložené položky (`P2 / DEFERRED_BACKEND`)
- Reálný HTTP/REST/SSE adaptér (`createHttpApi`), OpenAPI/JSON Schema sjednocení a smluvní testy proti `engine`.
- Skutečný import ZIP/adresáře a serverová validace `campusflowai/1.0`, víceperiodové bloky, vybavení, dostupnosti a cestovní matice.
- Backendový provider registry, secret vault, SSRF/CORS/CSRF ochrana, autentizace/RBAC, reálný budget/quota guard.
- Trvalá databázová persistence historie, multi-project podpora, experimentální matice (`I03`), benchmark witness izolace, drag & drop přesun v kalendáři, PDF/ICS export, plná vícejazyčná lokalizace, Pause/Resume engine checkpointy.

---

## 10. Integrity statement

- **Spuštěné příkazy:** `pwd -P`, `git rev-parse`, `git branch --show-current`, `git worktree list`, `git status --short`, `git diff --check`, `node -v`, `npm -v`, `cd ui && npm ci --offline` (exit 1 `ENOTCACHED`), `cd ui && npm ci` (exit 1 offline sandbox), kontrola relativních importů a absence síťových volání (`grep`), dva izolované Node 24 logic skripty uložené mimo workspace ve scratch adresáři (`verify-pure-ts.mjs` a `verify-adapter-and-store.mjs`).
- **Změněné a vytvořené soubory:** Výhradně v podstromu `ui/` (zdrojové soubory, testy, `ui/README.md`, `ui/index.html`) a `report-ui-2.md` v kořeni checkoutu. `report-ui-1.md`, `ui/package.json` a `ui/package-lock.json` zůstaly nedotčeny.
- **Dev dependencies a síť:** Nebyly přidány žádné nové závislosti, nebyl proveden žádný bypass sandboxu, žádná globální instalace ani žádné volání externího LLM/providera.
- **Izolace a git:** Nebyl proveden žádný `git commit`, `push`, `checkout`, `merge`, `reset` ani zásah do jiných větví, worktrees či procesů. Žádné dlouhodobé background procesy nezůstaly běžet.
- **Známá omezení a rizika:** Protože `tsc --noEmit`, `vite build` a `vitest run` nemohly být spuštěny bez `ui/node_modules`, existuje zbytkové riziko drobné TS/JSX typové nebo DOM chyby v nově přidaných `.tsx` komponentách až do prvního spuštění `npm ci && npm run build && npm test`.
