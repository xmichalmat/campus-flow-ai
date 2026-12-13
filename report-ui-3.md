# CampusFlow AI — UI 1.1.1 Stabilization Report

## 1. Metadata

| Položka | Hodnota |
|---|---|
| **Datum** | 2026-12-12 |
| **Pracovní adresář** | `/Users/xmatonoh/campus-flow-ai` (UI podstrom: `ui/`) |
| **Git větev** | `ui` |
| **HEAD** | `c10a8e889f9a6b0b83b63e2836514a41dc9c0210` (bez `git commit` ani `git push`) |
| **Počáteční `git status --short`** | 50 položek (26 upravených souborů v `ui/` + 24 nesledovaných položek: `report-ui-1.md`, `report-ui-2.md`, prompt soubory a nové moduly/testy z UI 1.1) |
| **Finální `git status --short`** | Stejných 50 položek + nově vytvořený `report-ui-3.md` (celkem 51 položek; upraveny pouze 4 soubory v rámci stabilizace UI 1.1.1, žádné soubory mimo `ui/` kromě `report-ui-3.md`) |
| **Node.js / npm** | `v24.14.0` / `11.9.0` |
| **Požadovaný hlavní model** | Původně `Claude Sonnet 5.5 (Thinking)`; po vyčerpání kvóty přepnuto runtime overridem na `Gemini 4 Neon High` |
| **Skutečně ověřený hlavní model** | Fáze 0–5: Claude Sonnet 5.5 (High); Fáze 5–9 (převzetí a dokončení): Gemini 4 Neon (High) |
| **Požadovaný / ověřený reasoning effort** | Požadováno: `high`. Ověřeno v session výběru modelu: `High` (interní parametr effortu platformy není programově čitelný: `UNKNOWN`) |
| **Runtime temperature hlavního modelu** | Původně `runtime_default` (Claude), po handoffu požadováno `0.01` (Gemini). Skutečně ověřená hodnota: `UNKNOWN` / `UNSUPPORTED_OR_UNVERIFIED` (platforma neumožňuje číst ani lokálně nastavit sampling temperature v relaci) |
| **Dostupnost `einfra-mcp`** | **Dostupný a funkční** (`health_check`: `status: ok`, `version: 1.0.0`, `upstream_connectivity: verified`, `concurrency_available: 3`); nástroje `ask_agent`/`ask_agents` nevystavují argument `temperature`, gateway sama předává `requested_temperature: 0.0` |

---

## 2. Executive summary

- **Počáteční stav:** Na baseline po `npm ci` (nainstalováno vlastníkem projektu) padal production build s 1 chybou TypeScript strict (`TS2349` v `ui/src/store.test.ts:124`) a `npm test` hlásil 3 selhávající testy z 28 (`2 failed | 5 passed` testovacích souborů): 2 testy v `ui/src/api/mock/adapter.test.ts` (`AC08/AC11` a `AC07` — timeout při čekání na `WAITING_FOR_HUMAN`) a 1 test v `ui/src/api/mock/ui11Scenarios.test.ts` (`M09.3 & M09.4` — `edges.length` rovno `0`).
- **Identifikované skutečné příčiny:**
  - **BUG-001:** Control-flow narrowing TypeScriptu zúžil lokální `let disconnectHandler: (() => void) | null = null` na typ `null`, protože k přiřazení dochází až uvnitř callbacku `subscribe(...)` — volání `disconnectHandler?.()` proto mělo typ `never`.
  - **BUG-002:** Modulový `const memoryFallback = new Map<string, string>()` v `ui/src/utils/storage.ts` byl bezpodmínečně zapisován i čten při `storage === null`. Dvě bezúložišťové instance `createMockApi({ speed: 0 })` tak sdílely stav `cfai.mock` a idempotency klíč `run:r1`, takže druhé volání `escalated()` vracelo již zastavený/dokončený běh z předchozí instance místo nového eskalačního běhu.
  - **BUG-003:** Chybný předpoklad testu — scénář `quick-valid` neobsahuje žádnou meziagentní komunikaci (agenti řeší pouze lokálně a koordinátor sám commituje `tx-q1`, přičemž self-edge `coordinator -> coordinator` se správně ignoruje). Funkce `extractCommunicationEdges` pracuje korektně a nevymýšlí fiktivní hrany.
- **Provedené opravy:** Minimální lokální opravy ve 4 souborech (`ui/src/store.test.ts`, `ui/src/utils/storage.ts`, `ui/src/utils/storageAndCrypto.test.ts`, `ui/src/api/mock/ui11Scenarios.test.ts`), přidány 3 cílené regresní testy (celkem 31 testů). Žádné změny UI komponent, CSS, datových kontraktů ani závislostí.
- **Skutečné výsledky:** Finální `npm run build` (`tsc --noEmit && vite build`, `strict: true`) skončil s exit code `0` (`364 ms`). Všech **5 po sobě jdoucích nezávislých běhů `npm test`** prošlo s exit code `0` (`7/7` souborů, `31/31` testů, `0` failed, `0` skipped, doba `650–696 ms`). Nezávislá externí revize (Agent D, `mistral-medium-3.5`) vydala doporučení **`ACCEPT`**.
- **Zbývající omezení:** Automatizovaný browser smoke test je `NOT_VERIFIED` (v prostředí není nainstalován Playwright, Chromium ani Chrome); reálný backend a LLM providery zůstávají záměrně nepřipojeny.
- **Finální verdikt:** **`READY_MOCK_MVP`**.

---

## 3. Baseline verification

| Kontrola | Výsledek vlastníka | Reprodukovaný výsledek | Evidence |
|---|---|---|---|
| **Installation** | PASS (`46` balíčků, `0` zranitelností) | Ověřena přítomnost `ui/node_modules` (`38` top-level adresářů v `ui/node_modules`, binárky `tsc`, `vite`, `vitest`) | `ls ui/node_modules \| wc -l` -> `38`, `ls ui/node_modules/.bin` |
| **Typecheck (`tsc --noEmit`)** | FAIL (`1` chyba `TS2349` na `src/store.test.ts:124`) | **Reprodukováno 1:1:** `src/store.test.ts(124,5): error TS2349: This expression is not callable. Type 'never' has no call signatures.` | `cd ui && npm run build` (Fáze 1) |
| **Production build** | FAIL (zastaveno na `tsc --noEmit`) | **Reprodukováno 1:1** (zastaveno na `tsc --noEmit` před `vite build`) | `cd ui && npm run build` |
| **Vitest (celá sada)** | FAIL (`2 failed \| 5 passed (7)`, `3 failed \| 25 passed (28)`, `10.37s`) | **Reprodukováno 1:1:** `2 failed \| 5 passed (7)`, `3 failed \| 25 passed (28)`, `9.75s` — přesně stejné 3 testy (`AC08/AC11`, `AC07`, `M09.3 & M09.4`) | `cd ui && npx vitest run` (task-197) |
| **Development server** | PASS (`http://127.0.0.1:5173/`) | Nespouštěno znovu (respektován případný běžící dev server vlastníka; `vite build` ověřil bundling všech 4 604 modulů) | `npm run build` |

### Izolované vs. celosouborové spuštění BUG-002 (Fáze 1)

| Testovací spuštění | Výsledek | Doba | Pozorování |
|---|---|---:|---|
| `npx vitest run src/api/mock/adapter.test.ts -t "AC08/AC11"` (izolovaně) | **FAIL** (`the run did not reach WAITING_FOR_HUMAN`) | `4949 ms` | Test sám volá `escalated()` **dvakrát** (instance `a` a `b`) — druhá instance selhala i v izolaci! |
| `npx vitest run src/api/mock/adapter.test.ts -t "AC07"` (izolovaně) | **PASS** (`1 passed \| 5 skipped`) | `83 ms` | Test volá `escalated()` jen **jednou** — v čistém procesu prošel! |
| `npx vitest run src/api/mock/adapter.test.ts` (celý soubor) | **FAIL** (`4 passed \| 2 failed`: `AC08/AC11` `4919 ms`, `AC07` `4840 ms`) | `9536 ms` | Potvrdilo únik sdíleného stavu napříč instancemi `createMockApi({ speed: 0 })`! |

---

## 4. Root cause analysis

### BUG-001 — TypeScript `TS2349` v `ui/src/store.test.ts:124`

- **Příznak:** `src/store.test.ts(124,5): error TS2349: This expression is not callable. Type 'never' has no call signatures.` na výrazu `disconnectHandler?.();`.
- **Reprodukce:** `cd ui && npm run build` (před opravou).
- **Zvažované hypotézy:**
  1. TypeScript control-flow analýza nesleduje mutace lokální `let` proměnné uvnitř předaného callbacku (`subscribe`), proto zúží typ na inicializovanou hodnotu `null`.
  2. Nesprávný typ parametru `onDisconnect` v `Api.subscribe`.
- **Vyvrácené hypotézy:** Hypotéza č. 2 — `Api.subscribe` v `ui/src/api/types.ts` má správný typ `onDisconnect: () => void`.
- **Skutečná příčina:** Potvrzena hypotéza č. 1. Proměnná `let disconnectHandler: (() => void) | null = null;` nebyla nikdy přímo přepsána v hlavním těle testu (pouze uvnitř metody `customApi.subscribe(...)`). Kompilátor TypeScript (strict mode) ji v bodě volání zúžil na `null`, takže po optional chainingu `?.` zbyl typ `never`.
- **Důkazy:** Výpis `ui/src/store.test.ts:70,104-109,124` a výstup `tsc --noEmit`.
- **Provedená oprava:** Nahrazení lokální `let` proměnné typovaným držákem `const stream: { onDisconnect: (() => void) | null } = { onDisconnect: null };` (vlastnosti objektů TypeScript při volání funkcí nezúžuje na `null`) a nahrazení `disconnectHandler?.()` explicitní kontrolou:
  ```ts
  const disconnect = stream.onDisconnect;
  if (!disconnect) throw new Error('store.connect() did not register an onDisconnect callback via subscribe()');
  disconnect();
  ```
  Test je tak dokonce přísnější — selhal by i kdyby `store.connect()` callback nezaregistroval.
- **Změněné soubory:** `ui/src/store.test.ts`.
- **Regresní test:** Stávající test `M02.1` v `ui/src/store.test.ts` (nyní s explicitní guard kontrolou registrace `onDisconnect`).
- **Výsledek ověření:** `npx tsc --noEmit` exit `0`; `ui/src/store.test.ts` 5/5 PASS (ve všech 5 finálních bězích).
- **Zbývající rizika:** Žádná.

### BUG-002 — Mock plánování nedosáhne `WAITING_FOR_HUMAN` v `adapter.test.ts`

- **Příznak:** Testy `AC08/AC11` a `AC07` v `ui/src/api/mock/adapter.test.ts` selhávaly přibližně po 4,7–4,9 s s chybou `Error: the run did not reach WAITING_FOR_HUMAN` v helperu `until()` / `escalated()`.
- **Reprodukce:** `cd ui && npx vitest run src/api/mock/adapter.test.ts` (celý soubor i izolovaný `AC08/AC11`).
- **Zvažované hypotézy:**
  1. Sdílený stav napříč instancemi `createMockApi({ speed: 0 })` přes modulovou proměnnou.
  2. Neukončené časovače předchozího běhu.
  3. Změna výchozího demo scénáře nebo stavového automatu.
  4. Nedeterministické časování (příliš nízký počet iterací `until()`).
- **Vyvrácené hypotézy:** Hypotézy 2, 3 a 4 — `AC07` v izolaci prošel za `83 ms` a `AC06` i `AC04/AC08` dosáhly `WAITING_FOR_HUMAN` za `24–80 ms`.
- **Skutečná příčina:** Potvrzena hypotéza č. 1 s přímým diagnostickým důkazem. V `ui/src/utils/storage.ts` existovala **modulová globální mapa** `const memoryFallback = new Map<string, string>()`. Funkce `writeVersioned` do ní zapisovala **vždy** (i když `storage === null`), a `readVersioned` z ní při `storage === null` četla. Každé volání `createMockApi({ speed: 0 })` (bez argumentu `storage`) tak načetlo stav `cfai.mock` předchozí instance! Protože `escalated()` pokaždé volalo `startRun(..., 'r1')` se stejným idempotency klíčem `'r1'`, druhá instance v `AC08/AC11` (a následně `AC07`) obdržela přes `st.replies['run:r1']` původní již zastavený (`STOPPED`) běh a čekala marně na `WAITING_FOR_HUMAN`.
- **Důkazy:**
  - Izolované testy: `AC07` sám PASS (`83 ms`), `AC08/AC11` (volá `escalated()` 2×) FAIL (`4949 ms`).
  - Dočasný diagnostický test (`tmpdiag.test.ts`, po ověření smazán): dvě nezávislé instance `createMockApi({ speed: 0 })` hlásily `DIAG runsInB= [ 'run-002' ] r1= { run_id: 'run-002' } r2= { run_id: 'run-002' }`!
- **Provedená oprava:** V `ui/src/utils/storage.ts` nahrazena globální `Map` za `let memoryByStorage = new WeakMap<object, Map<string, string>>()`. Pro `storage == null` funkce `readVersioned` vždy vrací `{ value: fallback, issue: null }` a `writeVersioned`/`removeStoredKey` nezapisují do žádného sdíleného úložiště (každý bezúložišťový spotřebitel drží stav pouze ve vlastní uzávěře). Pro konkrétní `storage` objekt je in-memory zrcadlo izolováno pouze pro tento objekt.
- **Změněné soubory:** `ui/src/utils/storage.ts`, `ui/src/utils/storageAndCrypto.test.ts`, `ui/src/api/mock/ui11Scenarios.test.ts`.
- **Regresní test:**
  1. `BUG-002 regression: in-memory mirror is scoped per storage object and never shared with storage-less consumers` (`ui/src/utils/storageAndCrypto.test.ts`).
  2. `BUG-002 regression: storage-less mock instances are isolated (no shared state, idempotency keys or runs)` (`ui/src/api/mock/ui11Scenarios.test.ts`).
- **Výsledek ověření:** `adapter.test.ts` 6/6 PASS (`457–493 ms`), oba nové regresní testy PASS ve všech 5 finálních bězích.
- **Zbývající rizika:** Minimální; `WeakMap` vyžaduje referenčně stabilní `storage` objekt (což `sessionStorage` i testovací mock objekty splňují).

### BUG-003 — Graf komunikace agentů v `ui/src/api/mock/ui11Scenarios.test.ts:201`

- **Příznak:** Test `M09.3 & M09.4: communication graph edges and analytics counts/denominators distinguish 0 vs null` selhával na `expect(edges.length).toBeGreaterThan(0)` s `AssertionError: expected 0 to be greater than 0`.
- **Reprodukce:** `cd ui && npx vitest run src/api/mock/ui11Scenarios.test.ts` (před opravou).
- **Zvažované hypotézy:**
  1. Chyba v extrakci hran ve funkci `extractCommunicationEdges` (`ui/src/analytics/graph.ts`).
  2. Chybně zvolený demo scénář v testu (`quick-valid` neobsahuje žádné komunikační události mezi aktéry).
  3. Souvislost s BUG-002 (únik stavu do `ui11Scenarios.test.ts`).
- **Vyvrácené hypotézy:** Hypotézy 1 a 3 — test selhával i po opravě BUG-002 (`ui11Scenarios.test.ts`: 4/5 -> 1 selhání na řádku 201) a `extractCommunicationEdges` správně zpracovává `OFFER_MADE`, `COUNTER_OFFER`, `COALITION_INVITE`, `TRANSACTION_COMMITTED`/`REJECTED`, `HUMAN_INTERVENTION_REQUIRED` a `HUMAN_DECISION`.
- **Skutečná příčina:** Potvrzena hypotéza č. 2. Scénář `quick-valid` v `ui/src/api/mock/scripts.ts` obsahuje pouze lokální řešení jednotlivých agentů (`SOLVER_REQUESTED`/`SOLVER_RESULT`), stavové přechody a jediný commit provedený přímo aktérem `coordinator` (`commit('coordinator', 'tx-q1', all)`), pro který `add('coordinator', 'coordinator', ...)` správně odfiltruje self-edge (`from === to`). Scénář tedy skutečně nemá žádnou evidovanou komunikaci a prázdný graf `[]` je jediným korektním výstupem podle doménového invariantu (žádné fiktivní hrany).
- **Důkazy:** Kód `quickValid()` v `ui/src/api/mock/scripts.ts:36-57` a `extractCommunicationEdges()` v `ui/src/analytics/graph.ts:10-42`.
- **Provedená oprava:**
  - V testu `M09.3 & M09.4` (nad `quick-valid`) nahrazena chybná assertion za `expect(extractCommunicationEdges(events)).toEqual([])` (pozitivní ověření invariantu prázdného grafu při absenci komunikace; všechny analytické assertions pro `M09.4` zůstaly beze změny).
  - Přidán samostatný pozitivní regresní test `M09.3: communication graph contains exactly the edges evidenced by recorded events of the default escalation scenario` nad výchozím eskalačním scénářem (`WAITING_FOR_HUMAN`), který ověřuje všechny přesné směrované hrany (`A:1->A:2`, `A:2->A:1`, `A:3->A:2`, `ARB->A:3`, `A:2->A:3` s `count: 2` a `['koalice', 'nabídka']`, `A:2->ARB`, `coordinator->human`), rovnost součtu počtů hran s počtem kvalifikujících událostí, absenci hran od `solver`/`validator` i `extractCommunicationEdges([]) === []`.
- **Změněné soubory:** `ui/src/api/mock/ui11Scenarios.test.ts` (produkční kód `ui/src/analytics/graph.ts` nebylo nutné měnit).
- **Regresní test:** Oba testy (prázdný graf pro `quick-valid` a `[]`, přesné hrany pro default eskalační scénář) v `ui/src/api/mock/ui11Scenarios.test.ts`.
- **Výsledek ověření:** `ui11Scenarios.test.ts` 7/7 PASS ve všech 5 finálních bězích.
- **Zbývající rizika:** Žádná.

*Poznámka k vazbě mezi defekty:* BUG-001, BUG-002 a BUG-003 byly navzájem nezávislé; oprava BUG-002 neodstranila BUG-003 (ověřeno cíleným během testů po opravě BUG-001 a BUG-002).

---

## 5. Multi-agent orchestration and e-INFRA usage

### MCP discovery
- **Server:** `einfra` (funkční, `health_check` -> `status: ok`, `version: 1.0.0`, `upstream_connectivity: verified`, `concurrency_available: 3`, limity: `30` req/h, `250 000` tokenů/den, max `3` souběžné požadavky).
- **Objevené nástroje:** `health_check`, `list_models`, `get_model_info`, `get_usage`, `ask_agent`, `ask_agents`.
- **Schéma parametrů:** `ask_agent` / `ask_agents` přijímají `model_id`, `role`, `task`, `context`, `max_output_tokens` (parametr `temperature` není součástí schématu nástroje; gateway sama požaduje `requested_temperature: 0.0`).
- **Dostupné modely zjištěné přes `list_models` (37 modelů):** mj. `kimi` (`Kimi-K3.1-Pro`, `inference_verified: true`, kontext `1 048 576`), `kimi-k3`, `kimi-k3.1-pro`, `coder` (`Qwen3.8-Flash-Next-FP8`, kontext `262 144`), `qwen3.8-27b` (`Qwen3.8-27B-FP8`), `mistral-medium-3.5` (`Mistral-Medium-3.5-128B`, kontext `262 144`), `deepseek*`, `glm*`, `gemma4`, `gpt-oss-120b`.
- **Omezení:** U reasoning modelů (`kimi`, `coder`) vracela brána při našem volání `empty_response` nebo `deadline_exceeded` (120 s); non-reasoning model `mistral-medium-3.5` odpověděl korektně za `16,5 s`.

### External calls

| Call ID | Agent | Model ID | Úloha | Temperature (požadovaná bránou) | Latence | Token usage (in / out) | Stav |
|---|---|---|---|---|---:|---|---|
| `cd24179c…` | A | `kimi` | Analýza BUG-001 (v batch `ask_agents`) | `0.0` (gateway) | `96 471 ms` | `null / null` | `error` (`empty_response`) |
| `39e8aa06…` | B | `kimi` | Analýza BUG-002 (v batch `ask_agents`) | `0.0` (gateway) | `120 003 ms` | `null / null` | `error` (`deadline_exceeded`) |
| `6a1e2927…` | C | `kimi` | Analýza BUG-003 (v batch `ask_agents`) | `0.0` (gateway) | `120 002 ms` | `null / null` | `error` (`deadline_exceeded`) |
| `e45ad35c…` | D | `coder` | Závěrečná nezávislá revize | `0.0` (gateway) | `20 070 ms` | `null / null` | `error` (`empty_response`) |
| `86eac4f6…` | D | `mistral-medium-3.5` | Závěrečná nezávislá revize (fallback model) | `0.0` (gateway) | `16 480 ms` | `1 131 / 488` | **`ok` (`stop`)** |

### Agent contributions

| Agent | Doporučení | Přijato / upraveno / odmítnuto | Zdůvodnění | Skutečný přínos |
|---|---|---|---|---|
| A (`kimi`) | Žádný výstup (`empty_response`) | N/A | Brána nevrátila text odpovědi; analýzu provedl lokálně orchestrátor | Žádný (selhání upstreamu) |
| B (`kimi`) | Žádný výstup (`deadline_exceeded`) | N/A | Timeout 120 s; příčinu potvrdil lokální diagnostický test orchestrátora | Žádný (selhání upstreamu) |
| C (`kimi`) | Žádný výstup (`deadline_exceeded`) | N/A | Timeout 120 s; příčinu potvrdil lokální rozbor `scripts.ts` a `graph.ts` | Žádný (selhání upstreamu) |
| D (`coder` -> `mistral-medium-3.5`) | **`ACCEPT`** (confidence `HIGH`): potvrdil korektnost všech 3 oprav, absenci oslabených assertions, zachování strict mode i absenci nových race conditions; upozornil na předpoklad stability reference `storage` u `WeakMap` | **Přijato** (nezávisle potvrzeno proti kódu a 5× běhům testů) | Všechny závěry odpovídají reálnému diffu a výstupům `tsc`/`vitest` | Nezávislá kontrola minimality, typové bezpečnosti a invariantů před finální 5-běhovou bránou |

### Usage summary
- **Počet discovery / neinferečních požadavků:** `9` (`list_models` 1×, `health_check` 1×, `get_model_info` 4× [`kimi`, `coder`, `qwen3.8-27b`, `mistral-medium-3.5`], `get_usage` 3×).
- **Počet inferenčních požadavků v této iteraci:** `5` (limit `8` dodržen; `3` v batchi A/B/C + `2` pro D).
- **Úspěšné / neúspěšné inference:** `1` úspěšná (`mistral-medium-3.5`), `4` neúspěšné (`3× kimi`, `1× coder`; `0` automatických retry stejného modelu).
- **Doplňující konzultace:** `0` (nebylo potřeba, příčiny byly jednoznačně doloženy lokálními důkazy).
- **Skutečně použité modely:** `kimi`, `coder`, `mistral-medium-3.5`.
- **Naměřená token usage (úspěšné volání této iterace):** `1 131` input / `488` output tokenů (`mistral-medium-3.5`); u 4 neúspěšných volání gateway hlásila `null`.
- **Process-local gateway usage před -> po iteraci (`scope: gateway_process`):**
  - Před: `requests: 10`, `successful_requests: 3`, `failed_requests: 7`, `daily_local_charge: 26929`.
  - Po: `requests: 17`, `successful_requests: 6`, `failed_requests: 11`, `daily_local_charge: 51933`. *(Pozn.: `gateway_process` agreguje všechny relace připojené ke stejnému MCP procesu, proto se celkový rozdíl +7 může částečně lišit od našich 5 volání.)*
- **Cena / úspora tokenů:** `UNKNOWN` (neodhadováno).

---

## 6. Build and test results

### Final build

| Kontrola | Příkaz | Exit code | Stav |
|---|---|---:|---|
| TypeScript strict typecheck | `cd ui && npx tsc --noEmit` (součást `npm run build`) | `0` | **PASS** |
| Production build | `cd ui && npm run build` (`tsc --noEmit && vite build`) | `0` | **PASS** (`4604` modulů, `dist/` za `364 ms`) |
| Vitest (finální stav) | `cd ui && npm test` (`vitest run`) | `0` | **PASS** (`7/7` souborů, `31/31` testů) |

### Repeated test runs (5 po sobě jdoucích nezávislých běhů nad stejným finálním kódem)

| Run | Passed files | Failed files | Passed tests | Failed tests | Skipped tests | Duration | Exit code |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 7 | 0 | 31 | 0 | 0 | `692 ms` | `0` |
| 2 | 7 | 0 | 31 | 0 | 0 | `671 ms` | `0` |
| 3 | 7 | 0 | 31 | 0 | 0 | `696 ms` | `0` |
| 4 | 7 | 0 | 31 | 0 | 0 | `650 ms` | `0` |
| 5 | 7 | 0 | 31 | 0 | 0 | `691 ms` | `0` |

*Předchozí neúspěšná série:* Žádná po dokončení oprav; jediným mezikrokem byl kontrolní běh po opravě BUG-001+BUG-002 (před opravou BUG-003), který dle očekávání vrátil `6 passed | 1 failed` (`27 passed | 1 failed` — zbývající BUG-003).

### Regression coverage
- **Zachování původních 28 testů:** Všech 28 testů v 7 souborech (`reducer.test.ts` 4, `adapter.test.ts` 6, `storageAndCrypto.test.ts` 3, `store.test.ts` 5, `csvAndDiff.test.ts` 3, `scheduleModel.test.ts` 2, `ui11Scenarios.test.ts` 5) je zachováno a prochází.
- **Úpravy původních testů (2 místa, technicky zdůvodněné):**
  1. `ui/src/store.test.ts` (`M02.1`): typovaný držák `stream.onDisconnect` + silnější kontrola `if (!disconnect) throw ...` místo `disconnectHandler?.()`.
  2. `ui/src/api/mock/ui11Scenarios.test.ts` (`M09.3 & M09.4`): opravena chybná assertion nad bezkomunikačním scénářem `quick-valid` na `expect(extractCommunicationEdges(events)).toEqual([])` a doplněn dedikovaný pozitivní test komunikace nad výchozím eskalačním scénářem.
- **Nové regresní testy (+3, celkem 31):**
  1. `BUG-002 regression: in-memory mirror is scoped per storage object and never shared with storage-less consumers` (`storageAndCrypto.test.ts`).
  2. `BUG-002 regression: storage-less mock instances are isolated` (`ui11Scenarios.test.ts`).
  3. `M09.3: communication graph contains exactly the edges evidenced by recorded events of the default escalation scenario` (`ui11Scenarios.test.ts`).
- **Zachování AC01–AC11:** Všechny testy v `reducer.test.ts` a `adapter.test.ts` (AC01–AC11) prošly beze změny jediné řádky.

### Browser smoke
- **Stav:** **`NOT_VERIFIED`**.
- **Příčina:** V prostředí není nainstalován Playwright, Chromium ani Google Chrome (`which playwright chromium google-chrome` nenašel žádnou binárku; `ui/node_modules/.bin` obsahuje pouze `tsc`, `vite`, `vitest`, `rolldown`, `nanoid`, `why-is-node-running`).
- **Poznámka:** Dřívější manuální proklikání aplikace vlastníkem projektu na `http://127.0.0.1:5173/` není vydáváno za námi provedený automatizovaný browser smoke test. V rámci UI 1.1.1 nebyly upraveny žádné React komponenty ani CSS styly.

---

## 7. CoS traceability matrix

| ID | Popis | Stav | Evidence | Zbývající práce |
|---|---|---|---|---|
| **ST01** | TypeScript strict typecheck | **PASS** | `cd ui && npx tsc --noEmit` (i jako součást finálního `npm run build`): exit `0`, `0` chyb, `ui/tsconfig.json` (`strict: true`) beze změny | Žádná |
| **ST02** | Production build | **PASS** | Finální `cd ui && npm run build`: exit `0`, `dist/index.html` + `dist/assets/*` sestaveny za `364 ms` | Žádná |
| **ST03** | Original tests (28 + nové) | **PASS** | `cd ui && npm test`: `7/7` souborů, `31/31` testů (všech 28 původních + 3 nové regresní), `0` failed, `0` skipped | Žádná |
| **ST04** | 5 po sobě jdoucích kompletních běhů | **PASS** | 5 nezávislých procesů `npm test` nad totožným finálním kódem: Run 1–5 všechny exit `0`, `7/7` souborů, `31/31` testů (`650–696 ms`) | Žádná |
| **ST05** | Deterministická eskalace do `WAITING_FOR_HUMAN` | **PASS** | `adapter.test.ts` (AC06, AC04/AC08, AC08/AC11, AC07) + nový izolační test v `ui11Scenarios.test.ts` prošly ve všech 5 bězích; opraven únik sdílené paměti v `ui/src/utils/storage.ts` | Žádná |
| **ST06** | Graf komunikace dle evidovaných událostí | **PASS** | `ui11Scenarios.test.ts`: prázdný graf pro `quick-valid` a `[]`; přesné hrany a počty pro `default` eskalační scénář; analytika nadále rozlišuje `0` vs `null` | Žádná |
| **ST07** | Integrita testů, typů a invariantů | **PASS** | `grep` potvrdil `0` `@ts-ignore`, `0` `@ts-expect-error`, `0` `test.skip`, `0` `test.only`; `tsconfig.json` beze změny; `store.test.ts` zpřísněn; Agent D review `ACCEPT` | Žádná |
| **ST08** | Zachování Mock MVP, vzhledu UI a izolace backendu | **PASS** | Žádné UI komponenty ani CSS nezměněny v UI 1.1.1; `0` síťových volání (`fetch`/`XHR`/`WS`/`SSE`) v `ui/src/`; `package.json`/`package-lock.json` beze změny | Žádná |
| **ST09** | Úplný `report-ui-3.md` s důkazy | **PASS** | Tento soubor `report-ui-3.md` obsahuje všechny požadované sekce 1–11 + Model Handoff, `report-ui-1.md` a `report-ui-2.md` nebyly přepsány | Žádná |

**Souhrn CoS (`ST01–ST09`):** `9 PASS`, `0 PARTIAL`, `0 FAIL`, `0 BLOCKED`, `0 NOT_VERIFIED`.

---

## 8. Changed files

### A. Změny provedené výhradně v této stabilizační iteraci (UI 1.1.1)

| Soubor | Typ změny | Důvod | Vazba na defekt | Vazba na CoS |
|---|---|---|---|---|
| `ui/src/store.test.ts` | Úprava testu (typová bezpečnost) | Nahrazení `let disconnectHandler` typovaným držákem `stream.onDisconnect` + explicitní kontrola registrace | BUG-001 | ST01, ST02, ST03, ST07 |
| `ui/src/utils/storage.ts` | Oprava produkčního kódu | Nahrazení sdílené modulové `Map` za `WeakMap<object, Map>` na úroveň konkrétní instance `storage`; bezúložišťové instance nesdílejí stav | BUG-002 | ST03, ST04, ST05, ST08 |
| `ui/src/utils/storageAndCrypto.test.ts` | Nový regresní test | Ověření izolace `WeakMap` zrcadla per-storage a izolace při `storage === null` | BUG-002 | ST03, ST05, ST07 |
| `ui/src/api/mock/ui11Scenarios.test.ts` | Oprava testu + 2 nové regresní testy | Oprava assertion prázdného grafu pro `quick-valid`, přidání pozitivního testu přesných hran pro `default` eskalační scénář a testu izolace dvou bezúložišťových `createMockApi` instancí | BUG-002, BUG-003 | ST03, ST05, ST06, ST07 |
| `report-ui-3.md` | Nový report | Závěrečná zpráva stabilizační iterace UI 1.1.1 včetně Model Handoff | — | ST09 |

### B. Již existující necommitnuté změny z předchozí iterace UI 1.1 (zachovány beze změny)
Všech ostatních 26 upravených a 20 nových souborů pod `ui/` (Dashboard, Timetable, History, Settings, CSV export, ScheduleDiff, ProposalDrawer, AssistantDrawer, AnalyticsPanel, AgentGraph, tmavý režim, `ui/README.md`) i předchozí reporty `report-ui-1.md` a `report-ui-2.md` byly zachovány beze změny.

---

## 9. Remaining limitations

- **Automatizovaný browser smoke (`NOT_VERIFIED`):** V prostředí chybí Playwright/Chromium/Chrome; vizuální kontrola zůstává opřena o předchozí manuální odsouhlasení vlastníkem projektu (v UI 1.1.1 nebyl změněn žádný renderovací ani CSS kód).
- **MCP dostupnost některých reasoning modelů:** Modely `kimi` a `coder` v této relaci selhaly na `empty_response` / `deadline_exceeded` (120 s); nezávislá revize byla úspěšně provedena přes `mistral-medium-3.5`.
- **Statistický charakter 5-běhové brány:** Pět po sobě jdoucích úspěšných běhů potvrzuje praktickou stabilitu testovací sady, nikoli formální matematický důkaz absence všech myslitelných race conditions.
- **Záměrně odložená produkční/backendová integrace:** Skutečný HTTP/SSE klient, serverová validace `campusflowai/1.0`, OR-Tools CP-SAT engine, produkční LLM provider/secret vault, autentizace/RBAC a trvalá DB historie zůstávají mimo rozsah Mock MVP (bude řešeno při budoucí integraci).
- **Bundle chunk warning:** Vite při buildu hlásí upozornění na velikost JS chunku `612,64 kB` (`174,81 kB` gzip) — nejde o chybu a optimalizace code-splittingem je mimo rozsah stabilizační iterace.

---

## 10. Final verdict

### **READY_MOCK_MVP**

**Technické zdůvodnění:**
Všech devět povinných kritérií **ST01–ST09** získalo stav **`PASS`**:
- TypeScript strict typecheck (`tsc --noEmit`) i Vite production build (`npm run build`) procházejí bez chyb s exit code `0`.
- Všechny 3 známé skupiny defektů (`BUG-001`, `BUG-002`, `BUG-003`) měly jednoznačně doloženou kořenovou příčinu a byly odstraněny minimálními lokálními opravami bez jakéhokoli oslabení typové kontroly, testů či doménových invariantů.
- Všech 31 automatizovaných testů (28 původních vč. AC01–AC11 + 3 nové regresní testy) prošlo v **5 po sobě jdoucích nezávislých bězích** (`0` selhání, `0` skipped, doba `650–696 ms`).
- Nezávislá externí code review (Agent D, `mistral-medium-3.5`) potvrdila **`ACCEPT`**.
- Nebyly provedeny žádné změny UI komponent, stylů, závislostí ani napojení backendu; mock architektura a uživatelsky odsouhlasený vzhled zůstaly plně zachovány. Automatizovaný browser smoke je explicitně evidován jako `NOT_VERIFIED` z důvodu absence browser runneru v prostředí, přičemž tato stabilizační iterace neměnila žádnou UI komponentu ani CSS.

---

## 11. Integrity statement

- **Co bylo čteno:** Kompletní historie relace, `ui/src/store.test.ts`, `ui/src/utils/storage.ts`, `ui/src/api/mock/ui11Scenarios.test.ts`, schémata MCP nástrojů `einfra` (`instructions.md`, `*.json`).
- **Co bylo změněno:** Pouze `ui/src/store.test.ts`, `ui/src/utils/storage.ts`, `ui/src/utils/storageAndCrypto.test.ts`, `ui/src/api/mock/ui11Scenarios.test.ts` a nově vytvořený `report-ui-3.md` (dočasný diagnostický soubor `ui/src/tmpdiag.test.ts` byl odstraněn ihned po potvrzení BUG-002).
- **Spuštěné příkazy:** Baseline `npm run build`, baseline `npx vitest run`, izolované `vitest` běhy pro `AC08/AC11` a `AC07`, diagnostický `vitest` běh `tmpdiag.test.ts`, kontrolní `tsc --noEmit` + `vitest run`, finální `npm run build`, 5 po sobě jdoucích procesů `npm test`, `git diff --check`, `git status --short`, kontrolní `grep` bez síťových volání a zakázaných direktiv.
- **Provedené vs. neprovedené testy:** Provedeny `tsc --noEmit`, `vite build`, 5× kompletní `vitest run` (31/31 testů). Neproveden automatizovaný browser smoke (`NOT_VERIFIED` — chybí Playwright/Chromium/Chrome).
- **Externí modely:** Použit `einfra-mcp` — celkem 5 inferencí z limitu 8 (`3× kimi` selhaly, `1× coder` selhal, `1× mistral-medium-3.5` úspěšná revize `ACCEPT`). Žádná volání externích providerů v aplikačním kódu.
- **Závislosti a strictness:** `ui/package.json`, `ui/package-lock.json` i `ui/tsconfig.json` (`strict: true`) zůstaly 100 % nedotčeny.
- **Git, backend a procesy:** Nebyly provedeny žádné nepovolené git operace (`commit`, `push`, `reset`, `checkout`, `merge`, `clean`); reálný backend nebyl připojen; nebyl ukončen žádný cizí proces (včetně případného dev serveru vlastníka) a nezůstaly běžet žádné vlastní pomocné procesy.
- **Odchylky od zadání:** Řízené převzetí hlavního modelu z Claude Sonnet na Gemini 4 Neon (High) na základě explicitního `<runtime_override>` uživatele po vyčerpání kvóty Claude Sonnet (viz sekce 12).

---

## 12. Model Handoff

| Položka | Hodnota |
|---|---|
| **Původní hlavní model** | Claude Sonnet 5.5 (High) |
| **Nástupnický hlavní model** | Gemini 4 Neon (High) |
| **Důvod přepnutí** | Vyčerpání dostupné kvóty původního modelu (explicitní `<runtime_override>` od uživatele) |
| **Stav implementace v okamžiku převzetí** | Dokončeny Fáze 0–4 a první `npm run build` ve Fázi 5 (exit `0`, `930 ms`). Všechny 3 opravy (`BUG-001`, `BUG-002`, `BUG-003`) i 3 nové regresní testy již byly zapsány na disku; zbývalo ověřit kompletní `npm test` (31 testů), provést Fázi 6 (nezávislá revize Agent D), Fázi 7 (finální build + 5 nezávislých běhů `npm test`), Fázi 8 (integrita + `get_usage`) a Fázi 9 (`report-ui-3.md`). |
| **Změny provedené předchozím modelem (Claude Sonnet)** | Baseline reprodukce, MCP discovery (`list_models`, `get_usage`, `health_check`, `get_model_info(kimi)`), paralelní volání `ask_agents` (A/B/C na `kimi`), diagnostika BUG-002 (`tmpdiag.test.ts` + úklid), opravy v `ui/src/store.test.ts`, `ui/src/utils/storage.ts`, `ui/src/utils/storageAndCrypto.test.ts` a `ui/src/api/mock/ui11Scenarios.test.ts`, úspěšný `npm run build`. |
| **Změny provedené nástupnickým modelem (Gemini Neon High)** | Žádné další změny zdrojového kódu UI nebyly nutné (všechny opravy Claude Sonnet byly ověřeny jako správné a čisté); proveden plný build + `npm test` (31/31 PASS), MCP discovery pro Agenta D (`coder`, `qwen3.8-27b`, `mistral-medium-3.5`), nezávislá revize Agent D (`mistral-medium-3.5` -> `ACCEPT`), finální `npm run build`, série 5 nezávislých běhů `npm test`, kontroly integrity a vypracování `report-ui-3.md`. |
| **Převzaté výsledky externích konzultací** | 3 neúspěšné inference z batch volání Claude Sonnet na `kimi` (`A-BUG001`: `empty_response`, `B-BUG002`: `deadline_exceeded`, `C-BUG003`: `deadline_exceeded`) započteny do sdíleného rozpočtu (3/8); doplněny 2 volání pro Agenta D (`coder` selhal `empty_response`, `mistral-medium-3.5` úspěšně vrátil `ACCEPT`) -> celkem 5/8 inferencí. |
| **Zbývající práce v okamžiku převzetí -> po dokončení** | Veškerá zbývající práce Fází 5–9 byla dokončena. |
| **Ztráta kontextu** | **Žádná** — nástupnický model převzal plnou nepřerušenou historii konverzace včetně všech výstupů příkazů a MCP volání. |
| **Finální výsledky ověření** | `npm run build`: exit `0` (`364 ms`); `npm test` 5× po sobě: vždy `7/7` souborů, `31/31` testů, `0` failed, `0` skipped, exit `0`; `git diff --check`: exit `0`; Agent D (`mistral-medium-3.5`): `ACCEPT`; verdikt: **`READY_MOCK_MVP`**. |
