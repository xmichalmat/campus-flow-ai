# CampusFlow AI — UI 1.1 Mock MVP: implementační zadání

<task_configuration>
  <model>Gemini 4 Neon High</model>
  <reasoning_effort>high</reasoning_effort>
  <temperature>0.01</temperature>
  <execution_mode>implementation</execution_mode>
  <target_version>UI 1.1 Mock MVP</target_version>
  <runtime>mock_only</runtime>
  <input_report>report-ui-1.md</input_report>
  <output_report>report-ui-2.md</output_report>
  <language>cs-CZ</language>
</task_configuration>

<persona>
Jsi senior frontend engineer (React, TypeScript, Vite), UI/UX designer a QA engineer se zkušenostmi s event-driven UI a plánovacími systémy. Proveď implementaci, nikoliv pouze analýzu nebo návrh. Preferuj malá, ověřitelná rozšíření současného kódu. Změny mají být snadno integrovatelné s budoucím backendem. Buď konzervativní: nehádej výsledky testů, nepředstírej schopnosti solveru ani skutečné LLM volání.

Požadovaná sampling temperature pro tuto AGY relaci je 0.01, pokud ji runtime umožňuje nastavit. Jestliže ji nelze ověřit/nastavit, uveď UNSUPPORTED_OR_UNVERIFIED; neměň globální konfiguraci ani model jiné relace. Konfigurační výchozí temperature 0.01 uvnitř CampusFlow je oddělený požadavek a nepředstavuje nastavení samotné AGY relace.
</persona>

<context>
CampusFlow AI je univerzitní víceagentní plánovací aplikace. Každý agent může mít vlastní lokální CP-SAT solver, pravidla a případně LLM. Koordinátor obsluhuje vyjednávání; arbitr a nezávislý validátor jsou odlišné role. Agent není LLM. Hlavní engine a přípravná aplikace datasetů se vyvíjejí odděleně.

Výchozí UI bylo auditováno ve větvi ui (HEAD při auditu c10a8e8). Zpráva report-ui-1.md popisuje React/TypeScript/Vite, čisté CSS, vlastní hash router, useSyncExternalStore, typovanou českou i18n a in-browser createMockApi nad sessionStorage. Existuje ImportScreen, ConfigScreen, MonitorScreen, CaseScreen, ResultScreen, sdílený read-only Schedule a reducer applyEvent. Audit pouze statický; chyběly node_modules, build ani testy nebyly provedeny. Ověř aktuální stav, neber staré řádky reportu jako aktuální kód.

**Rozhodnutí vlastníka pro tuto iteraci: backend se NEPŘIPOJUJE.** Absence skutečného HTTP/SSE adaptéru, skutečného solveru, LLM providera a serverových bezpečnostních mechanismů není blokátor mock MVP. Cílem je věrohodný, interaktivní, stabilní frontend, nikoliv produkční řešení. Report UI-001 nesmí být označen jako vyřešen implementací mocku.
</context>

<scope_and_isolation>
- Pracuj pouze ve vyhrazeném UI checkoutu. Na začátku ověř pwd -P, git rev-parse --show-toplevel, git branch --show-current, git worktree list, git status --short a HEAD. Ověř, že nejde o stejný pracovní strom jako jiná běžící úloha. Pokud to nelze spolehlivě ověřit, neprováděj rizikové operace a uveď omezení; při zjištěném překryvu se zápisy zastav.
- Zachovej existující změny uživatele; nepřepisuj neznámé změny. Povolené zápisy: UI zdrojové soubory, testy, UI dokumentace, nezbytné UI dev závislosti a lockfile, report-ui-2.md. Zachovej report-ui-1.md. Nezasahuj do engine, format-prepper, ostatních checkoutů, .git konfigurace, jiných AGY relací, MCP či globálního nastavení.
- Žádný git checkout/switch/merge/rebase/reset/clean/stash, push ani commit bez samostatného souhlasu. Žádné automatické killall/pkill; ukončuj pouze vlastní procesy. Při souběžné změně dotčeného souboru práci na něm zastav, neprováděj overwrite.
- Žádná volání skutečných providerů, žádné API klíče, osobní údaje, .env, žádný internetový scraping, MCP či další LLM/subagenti. Žádný skutečný server, databáze nebo řešení OR-Tools. Žádné přímé síťové volání z aplikace mimo vlastní lokální dev assety. Nevystavuj dev server na LAN; 127.0.0.1 a volný port. Neobsazuj existující služby.
- Výjimka pro nástroje vývoje: pokud chybí node_modules, smíš v UI adresáři provést npm ci z existujícího lockfile (nejprve preferuj cache/offline, pak standardní npm registry jen pokud prostředí dovoluje a uživatel schválí případné vyžádané oprávnění). Zkontroluj package scripts a lockfile, nepouštěj nedůvěryhodné příkazy. Žádné globální instalace, sudo, změny registry, bypass sandboxu nebo upgrades existujícího stacku. Dev-only knihovny pro komponentové/browser testy přidej jen pokud nutné, s minimálním lockfile diffem a zdůvodněním. Jestliže instalace není možná, pokračuj v implementaci a testy označ BLOCKED/NOT_VERIFIED. Neobcházej restrikce.
- Nepřidávej produkční HTTP adaptér, autentizaci, RBAC, bezpečné ukládání skutečných klíčů, reálné kvóty, skutečný parser, validátor nebo solver. Backendově závislé funkce označ capability-gated / MOCK / nedostupné. Mock funkčnost není důkaz kompatibility se serverem.
</scope_and_isolation>

<source_of_truth>
1. Toto zadání je normativní pro rozsah UI 1.1 Mock MVP; nepřepisuje budoucí backendový kontrakt.
2. Přečti report-ui-1.md (pokud dostupný), README.md, ui/README.md, package manifest/lockfile, aktuální src a testy. Dohledáš-li v tomto checkoutu UI_SPEC, UI_REQUIREMENTS nebo dataset format v1.0, použij je. Pokud chybí, pokračuj nad současnými UI typy; mezery přiznej a označ nové návrhy jako provisional/mock contract. Nehledej dokumenty v cizích checkoutech ani na internetu. Chybějící report není důvod zastavit nezávislé úkoly, toto zadání je samostatné.
3. Zachovej existující doménové invarianty: immutable vstupní dataset/snapshot, oddělení existing_schedule / board / result / benchmark witness, tvrdé uživatelské zámky vs interní ochrana, proposal vs committed transaction, nezávislá validace vs solver status, missing vs hard violation, explicitní potvrzení, allowed_actions, expected_board_revision, idempotency request_id, feedback NOT_APPLIED dokud se skutečně nezpracuje.
4. Nezaváděj víceperiodové bloky ani nové povinné doménové atributy bez ověřeného kontraktu. V1.0 návrh počítá s typovým týdnem a jedním blokem na event; skutečný API mapping zatím neověřen. Nevymýšlej dostupnost, kapacity, kredity ani zdrojovou cestovní matici, chybí-li data. Explicitně volitelné mock fields/fixtures mohou předvést UX, ale nesmějí být deklarovány jako skutečný importní kontrakt.
5. Rozpor UI-011 řeš pro mock iteraci konzervativně: panel asistenta může připravit návrh změny, ale změny tvrdé dostupnosti předmětu/učebny/učitele skončí jako NEEDS_NEW_DATASET (externí příprava nové revize). Nezmění importovaný snapshot ani board. Měkké preference lze po potvrzení předat do stávajícího feedback toku jako NOT_APPLIED. To není finální produktové rozhodnutí o budoucím NL replanningu; uveď otevřenou otázku v reportu.
</source_of_truth>

<architecture_rules>
Zachovej React + TypeScript strict + Vite + existující CSS tokeny, Phosphor ikony, hash router a i18n. Nepřepisuj aplikaci do jiného frameworku, nezaváděj velký stavový či grafový framework bez prokazatelné potřeby. Rozděl velké komponenty jen smysluplně; udržuj existující API abstraction. Nové simulované operace patří do typed mock adapteru či explicitního demo service, ne do onclick handlerů skrývajících falešný solver. UI komponenty čtou stav, odvozují prezentační metriky a posílají požadavky. Nepoužívej fixtures přímo v prezentačních komponentách. Nezaměňuj mock testovací validaci za skutečnou nezávislou matematickou validaci. V každé nové obrazovce zachovej viditelný kontext DEMO/MOCK. Chybějící data jsou nedostupné, nikoliv nula. Nedoplňuj náhodná čísla. Pro testy používej deterministické fixtures a fake timers tam, kde to dává smysl.
</architecture_rules>

<workflow>
1. Inventura checkoutu, baseline git diff, přečti audit a zdrojové soubory, ověř jednotlivé nálezy. Zjisti dostupnost Node/npm a závislostí. Proveď baseline build a testy, jsou-li dostupné. Zaznamenej předem existující chyby.
2. Vytvoř stručný implementační plán v reportu či interním pracovním kontextu, mapuj každý CoS na modul a test. Nezůstávej u plánu.
3. Implementuj P0 balíčky postupně (stabilita -> mock scénáře -> export/diff -> timetable -> přehled/historie -> testovací brána). Po každém balíčku spusť dostupné cílené testy. Průběžně kontroluj regresi stávajících AC01–AC11 dle UI README.
4. Implementuj P1 balíčky jen po stabilizaci P0. Pokud limit brání dokončení, preferuj hotové end-to-end mock user journeys před rozpracováním všech obrazovek. P2 neimplementuj.
5. Proveď finální typecheck/build/unit+component testy a dostupný browser smoke. Ověř všechny CoS samostatně. Vytvoř report-ui-2.md v kořeni checkoutu, nikoliv pouze odpověď v terminálu. Žádný další nezávislý audit nepředstírej: jde o implementační self-review s důkazy.
</workflow>

<work_packages>

## M01 — Robustní start, router, storage a kontext (P0)
Audit: UI-002, UI-004, UI-007, UI-008, frontendová část UI-010.

- Zavést bezpečný storage helper pro cfai.ui i cfai.mock: ošetřit malformed JSON, nepodporované verze, nedostupnost storage a quota errors; nevolat globální clear; při ztrátě persistence viditelné upozornění a provoz v paměti nebo řízená obnova. Chránit nepoškozené části stavu.
- Init lifecycle loading/ready/error/retry, bez nekonečného skeletonu; bezpečné dekódování hash segmentů, fallback route, Error Boundary a kontrolovaná obnova. Zajistit cleanup listenerů a idempotentní init.
- Izolovat lokální stav formulářů podle runId, caseId, snapshotId a relevantní revision. Staré async odpovědi nesmí přepsat aktuální kontext. Navazující běh z validate_existing připravit v replan (je-li existing_schedule) nebo fresh; respektovat G6 a zámky.
- Prázdný drop/výběr nesmí volat import; explicitní demo tlačítko odděleně. Preflight dostane stejnou kompletní konfiguraci jako start; zneplatnit starý preflight při změně, debounce pokud nutné, ignorovat stale response, blokovat start bez dostupného planneru (kromě validate_existing), při chybě a během ověřování. Přepnutí režimu vyčistí nekompatibilní pole.
- Zkontrolovat crypto.randomUUID/subtle: bezpečný getRandomValues fallback pro ID, pokud dostupný; bez digest jasně zobrazit nepodporovaný kontext a neexportovat smyšlený SHA-256. Nepoužívej Math.random jako náhradu kryptografie. Podporovaný provoz localhost/HTTPS.

**CoS (Conditions of Satisfaction):**
- [ ] M01.1 Poškozený JSON v obou storage keys a simulovaná chyba storage nezpůsobí bílou obrazovku ani trvalý loading; funkční fallback/retry, žádné tiché smazání nesouvisejících dat.
- [ ] M01.2 Reject getCapabilities nebo listRuns zobrazí českou chybu a po úspěšném retry se UI načte; opakovaný retry nepřidá duplicitní listenery.
- [ ] M01.3 Hash #/planning/case/% je bezpečně zpracován; render error zachytí Error Boundary.
- [ ] M01.4 Přepnutí běhu A->B a případu A->B vyčistí starý výběr, formulář, potvrzení a chyby; opožděná odpověď A nemění B.
- [ ] M01.5 Navazující běh z validate_existing nikdy omylem nepoužije validate_existing pro potvrzené feedback; fresh s tvrdým zámkem stále blokováno.
- [ ] M01.6 Empty file drop nevolá import; explicitní demo volba ano. checkRun dostává shodná pole jako startRun; stale preflight ani prázdné planners neumožní start.
- [ ] M01.7 Bez randomUUID nevznikne nekontrolovaná výjimka; pokud chybí secure crypto, zobrazit řízené omezení a nefalšovat hash.

## M02 — Event stream a deterministické demo scénáře (P0)
Audit: UI-003, F04/F05, K02. Neimplementuj HTTP/SSE; oprav frontend lifecycle nad Api.subscribe a rozšiř in-memory mock.

- Single active subscription pro zvolený run; generační token/abort, cleanup při leaveRun, změně runId, terminal state a unmount, ochrana proti starým callbackům. Ošetřit reject všech reconnect cest. Snapshot a historie konzistentní do snapshot.cursor; dohraj následné eventy bez ztráty nebo dvojité aplikace. Pokud mock rozhraní nestačí, doplň explicitní atomický snapshot/cursor nebo backlog replay jako provisional contract a dokumentuj. Nezvyšuj cursor uměle, neignoruj seq gaps.
- Automatický reconnect s omezeným exponenciálním backoffem (např. 0.5/1/2/4/8 s, max 5 pokusů) a manuální retry; bez nutnosti browser online eventu. Stale stav blokuje mutační akce, historie zůstává čitelná. Po vyčerpání retry kontrolovaný stav, ne nekonečné smyčky.
- Zachovej existující scénáře a doplň testovací režimy: úspěšný run, nevalidní import zachovávající dataset, replan s viditelnou změnou, eskalace 5/5 s alternativou/odmítnutím/stale revision, dočasný disconnect/reconnect, timeout/failed/STOP nebo explicitní nedostupnost nepodporovaného stavu. Každý scénář je pojmenovaný DEMO, reproducibilní a generuje smysluplné události v existujícím protokolu. Nezaměňuj vyčerpání pokusů a globální neproveditelnost. Simulované zámky/arbitráž zachovají stávající pravidla.
- Reload v rámci stejné session nesmí spouštět nový run. Není požadováno přežití zavření tabů; jasně dokumentuj životnost mock historie. Přidej bezpečný explicitní reset vlastních demo dat s potvrzením, ne globální storage clear. Žádný reset během aktivního běhu bez jeho řízeného ukončení.

**CoS:**
- [ ] M02.1 Výpadek streamu bez online eventu -> stale/reconnecting -> connected, žádný reload nutný; po 5 neúspěšných pokusech lze opakovat ručně.
- [ ] M02.2 Test souběžných connect A/B a disconnect po leaveRun: staré callbacky ignorovány, max 1 aktivní subscription, žádný uniklý timer.
- [ ] M02.3 Test snapshot cursor=12 a historie do seq=10, duplicate/foreign/gap eventy: historie nakonec obsahuje každý očekávaný seq přesně jednou, board není aplikován dvakrát; nepřekonatelná mezera -> explicitní stale/error, nikoliv falešný úspěch.
- [ ] M02.4 Mock scénáře jsou dostupné z UI, mají viditelné odlišné výsledky a reprodukovatelné přechody; zachovány existující happy path a eskalační tok.
- [ ] M02.5 Reload ve stejné session obnoví správný běh a historii; dvojklik STOP/rozhodnutí nezpůsobí duplicitní účinek; reset pouze vlastních demo dat s potvrzením.

## M03 — CSV export, ScheduleDiff a integrita výsledku (P0)
Audit: UI-005, UI-012, D06/D07/I01.

- Export schedule.csv ze skutečného mock result snapshotu (nikoliv z aktuálních filtrů UI). Zachovat stávající JSON a manifest; MIME podle typu, UTF-8 (CSV BOM pro Excel), korektní escapování delimiterů, uvozovek a multiline; neutralizovat formula injection i po úvodním whitespace/control znacích, tab/CR/LF, =,+,-,@ u nedůvěryhodných textů. JSON zůstává kanonický beze změny. Nepřepisuj typované legitimní numerické hodnoty na text kvůli sanitizaci. Download URL uvolnit až po bezpečné prodlevě, cleanup; žádný okamžitý revoke. Neúplný/invalidní/neověřený výsledek exportovat jen explicitně jako DEMO DRAFT / diagnostiku, ne jako platný rozvrh; manifest nesmí tvrdit neexistující checksum ani validitu. Jedna fyzická událost = jeden řádek na potvrzené přiřazení, missing uvést v reportu, nevkládat falešné sloty.
- Čistá diff funkce porovnává stabilní event_id a den/periodu/místnost proti skutečně dostupné referenci (existing_schedule nebo explicitně kompatibilní baseline téhož datasetu). Kategorie unchanged, moved, newly_assigned, unassigned; odděl chybějící metadata a neporovnatelné revize. Změna více atributů jedné události = jeden moved event. Bez reference N/A, ne 0. Nezaměňuj benchmark witness za replanning reference; nepředávej witness plánovači. Tabulka před/po, počty, filtr jen změněné, proklik detailu, volitelný diff.csv není nutný.

**CoS:**
- [ ] M03.1 CSV i JSON stažitelné, správný MIME, česká diakritika, počet řádků odpovídá unikátním potvrzeným eventům v snapshotu; filtr rozvrhu nemění export.
- [ ] M03.2 Test hodnot s čárkou, uvozovkou, novým řádkem, =SUM(...), +cmd, -cmd, @..., úvodními mezerami/control znaky prokáže bezpečné escapování; objektová URL se zruší s prodlevou.
- [ ] M03.3 Diff fixture obsahující unchanged, room-only, time-only, time+room, nově přiřazený a ztracený event má přesné počty a původní/nový slot; sdílený event se nepočítá dvakrát.
- [ ] M03.4 Bez reference/neslučitelné revize UI vysvětlí nedostupnost; draft export a validita respektují independent_replay a chybějící/porušené eventy. Nezměněné JSON exporty projdou regresními testy.

## M04 — Samostatný Timetable a Dataset Browser (P0)
Audit: UI-012, UI-013, UI-014, UI-017, C03/D01–D03.

- Přidej samostatnou route Timetable s jasným zdrojem: existující rozvrh, aktuální potvrzený board (návrhy viditelně odděleny), nebo vybraný výsledek. Použij sdílený Schedule; žádná kopie kalendáře. Ponech embedded pohledy v Import/Monitor/Result. Jasné prázdné stavy pro chybějící kontext. Dynamické dny/periody/ID a jednotky; bez víceperiodových nových typů.
- Zachovej all/group/agent/teacher/room a přidej building/course; student pouze pokud skutečně dostupné vazby individual student -> section/event v mock view modelu, jinak disabled s vysvětlením, bez domýšlení členství. Pro demo lze dodat explicitní syntetická studentská fixture oddělená od importního kontraktu. Kombinované filtry (např. budova+učitel), textové hledání názvu, ID, room, teacher, group, agent, kurz; reset a zobrazení počtu výsledků. Sémantika intersection filtrů, stabilní řazení, prázdný výsledek. Kontextové prokliky a focus management. Klíče návrhů musí být unikátní i pro více návrhů téhož agenta/eventu; pokud chybí identita návrhu, použij stabilní kombinaci dostupných ID a slotu s explicitní dedup sémantikou.
- Browser doplň courses/events/buildings/agents/calendar z existujících polí, vyhledávání, stránkování, vazby na sekce/room/teacher/ownership, dostupné detaily. Neexistující fields označ nedostupné. Neimportuj reálné soubory; upload stále výslovně nečte obsah a nesmí jej označovat jako skutečně validovaný dataset. U prázdného uploadu žádná akce.
- Výkon: memoizované Map indexy podle slotu a event_id, indexy vztahů pro Browser a Agents; bez filtrování všech eventů v každé buňce. Pro >150 viditelných položek nabídni kompaktní/seskupený režim s počtem a rozbalením/paginací (prahová hodnota zdůvodněná a testovatelná). Žádné tiché oříznutí dat. usePaged reset při změně kontextu/filtru.

**CoS:**
- [ ] M04.1 Timetable route dostupná z navigace a z výsledku; správně identifikuje zdroj, snapshot/revizi, run; přepínání neukazuje cizí detail nebo stale data.
- [ ] M04.2 Building/course a existující pohledy pracují nad fixture s různými ID; kombinace filtrů vrací průnik, reset původní množinu; student dostupný jen s doloženou vazbou nebo srozumitelně disabled.
- [ ] M04.3 Přístupný detail události, Escape a návrat fokusu; potvrzená, navržená, konfliktní, tvrdě zamčená a chráněná událost jsou rozlišitelné textem, nejen barvou. Sdílený event není duplikován.
- [ ] M04.4 Browser umožní prohledat všechny dostupné entity (včetně courses/events/buildings/agents/calendar), resetuje stránkování po změně filtru a nevymýšlí chybějící hodnoty.
- [ ] M04.5 Syntetická zátěžová fixture >=2000 eventů, >=30 agentů, >=5000 timeline eventů ověří korektní počty, omezený počet DOM položek v kompaktním režimu, dostupnost všech přes rozbalení/stránkování; test algoritmu/indexů. Pokud browser dostupný, změř latenci filtru a zaznamenej hardware a metodiku, cílově p95 <=200 ms na testovacím stroji; neprohlašuj výkon za ověřený bez měření.

## M05 — Dashboard, History a navigace (P0)
Audit: UI-017, B01/B02, I04, A01/A02.

- Zachovej stávající základní tok Datasety -> Plánování -> Výsledek, přidej Dashboard, Timetable, History a později Settings, seskup navigaci přehledně. Nepřidávej prázdné top-level sekce jen kvůli checklistu. Dashboard nabízí aktuální dataset/revizi, entity count, stav běhu/validace, assigned/total/missing, otevřené konflikty, agenty, poslední běhy a odkazy, dostupné metriky. Pouze odvozeno ze store/api, ne natvrdo. Pokud nejsou data, CTA pro načtení demo datasetu. Neznámé ceny/tokeny nedostupné, ne nula.
- History: seznam skutečných mock běhů session, datum/id/dataset/mode/planner/status/parent, dostupné filtry; otevření výsledku a historického logu podle runId bez přepisování aktivního běhu. Načítání/error/empty. Pokud srovnání verzí kompatibilní, použij M03 diff; jinak důvod nedostupnosti. Žádný automatický rollback/změna snapshotu, žádné fiktivní záznamy, žádná falešná durable DB. Odkazy/deep links fungují po reloadu ve stejné session, neexistující ID ošetř.

**CoS:**
- [ ] M05.1 Dashboard bez datasetu poskytuje funkční cestu k importu; po importu/změně běhu metriky odpovídají aktuálnímu store; links vedou na správný detail.
- [ ] M05.2 Dva demo běhy odlišného režimu jsou v History s korektním ID, kontextem, stavem a metrikami; otevření starého výsledku/logu neodpojí ani nezmění jiný aktivní běh.
- [ ] M05.3 Po reloadu v téže session historie/deep link funguje; neexistující runId má řízený empty/error; životnost session je uživateli sdělena. Diff používá výhradně kompatibilní snapshoty.

## M06 — Testovací brána a zachování původního toku (P0)
Audit: UI-015. Tento balíček probíhá průběžně, nikoli až po všech funkcích.

- Zachovej a spusť původní testy reduceru/adapteru. Přidej testy pro výše uvedené CoS, včetně komponentových regresí přepínání run/case, prázdného dropu, preflight, exportu, filtrů a error/retry; testy mock API scénářů. Preferuj Vitest a existující tooling; pro React komponenty minimální dev dependencies kompatibilní s lockfile. Pokud browser nástroj dostupný, proveď E2E smoke: import -> config -> monitor -> eskalace -> result -> export -> history; další průchod invalid import/reconnect; test keyboard a 1440x900 + 1024x768. Žádná reálná síť během demo/tests. Jestliže browser není dostupný, přidej reproducibilní test či manuální scénář, označ NOT_VERIFIED; žádný falešný PASS. Lint pouze pokud lze přidat minimálně; typecheck strict a build nevynechat, pokud dostupné.

**CoS:**
- [ ] M06.1 npm run build (tsc --noEmit + vite build dle manifestu) a npm test mají exit 0; všechny původní testy stále procházejí, žádné vypnutí strictness/skip za účelem zeleného výsledku.
- [ ] M06.2 Nové kritické testy mají konkrétní assertions a pokrývají M01–M05; dolož počty, příkazy a výsledky. Pokud toolchain blokován, status BLOCKED, nikoliv PASS.
- [ ] M06.3 Browser smoke uvedených journeys a rozměrů je proveden, nebo explicitně NOT_VERIFIED s důvodem; žádné uncaught exceptions, horizontální overflow mimo záměrný scroll kalendáře, přístupné ovládání klávesnicí. V reportu uvést skutečný prohlížeč/verzi a případná omezení.

## M07 — Settings jako bezpečný mock konfigurátor (P1, až po P0)
Audit: UI-009 (pouze prezentační část), J01–J05, F01–F03.

- Obrazovka Settings: konfigurovatelné demo provider profily (Ollama, Google AI Studio, OpenRouter, Cloudflare Workers AI, Groq), local/free-tier/paid/unknown, enabled/disabled, simulovaný endpoint/status, model registry, default role mappings, timeout, token/request/budget limits, routing/fallback, cloud/paid opt-in default off. Modely a kvóty jsou syntetické fixture, nikoliv tvrzení o aktuální nabídce. Model ID může být uživatelský demo text. U neznámé ceny nedostupné, ne 0. Žádné skutečné API volání, endpoint není nikdy použit pro fetch. Validuj syntaxi a rozsahy, neslibuj SSRF/auth ani skutečnou finanční ochranu. Simulovaný health check, unavailable a quota exhausted jsou zřetelně MOCK. Demo nastavení skutečně ovlivňuje UI/preflight scénář, ne produkční inference.
- Neumožni zadávání reálného tajemství: místo aktivního password pole použij fake credential state (tlačítko Vytvořit/odebrat demo credential, pouze boolean/enum), výslovné varování. Žádná hodnota klíče ve storage, DOM, URL ani exportu. Nečti .env. Persistuj pouze ne-secret demo config ve vlastní verzované storage části (session nebo local dle zdůvodnění). Simulovaný paid fallback bez opt-in blokován, žádné skutečné peníze. Default CampusFlow temperature 0.01, validuj podle deklarované schopnosti mock modelu, unsupported zobraz jako takový.
- V ConfigScreen lze zobrazit další metody/seed/negotiation limit/měkké cíle jen pokud mock adapter deklaruje capability a scénář je konzistentně podporuje. Nepodporované volby disabled s důvodem, ne tichý no-op. Zachovej tvrdá pravidla a G6. Nesmí se zaměňovat experimentální baseline s validním globálním řešením. Parametry bez reálného solveru označ jako demo konfiguraci, ne tvrzení o účinnosti optimalizace.

**CoS:**
- [ ] M07.1 Settings route, demo profil lze přidat/upravit/zakázat, uložit nesekretní config a obnovit po reloadu; chybné hodnoty validovány.
- [ ] M07.2 Žádné skutečné key input/secret storage, health check nemá žádné síťové volání; ukázkové connected/unavailable/quota exhausted se zřetelným MOCK.
- [ ] M07.3 Default temperature 0.01, cloud/paid off; mock policy neumožní paid fallback bez opt-in; neznámá kvóta/cena zůstává unknown, ne 0. Preflight odmítne nepodporovanou nebo nevalidní konfiguraci.
- [ ] M07.4 Podporované demo volby se propíší do konfiguračního souhrnu/metadata běhu; nepodporované volby mají důvod. Všechny backendové bezpečnostní/finanční nároky výslovně DEFERRED.

## M08 — Ruční návrhy a asistent rozvrhu (P1)
Audit: UI-011, UI-017, E01–E03, D04/D05.

- Z Timetable/Result otevři drawer s kontextem dataset/snapshot/run/revision/event. Ruční formulář návrhu přesunu (den/perioda/místnost z aktuálního datasetu) je přístupný klávesnicí; D&D je P2. Ukázat před/po a kontrolu formátu/ID; mock adapter může vrátit deterministic ACCEPTED_AS_PROPOSAL nebo REJECTED s důvodem (např. tvrdý zámek), nikdy COMMITTED bez autoritativního mechanismu. Nepřesouvat board na základě formuláře. Zrušení návrhu nezmění board; stale revision explicitně vyžaduje obnovu. Tvrdé zámky jen číst a připravit požadavek na novou revizi datasetu; interní unlock pouze stávající allowed_actions v CaseScreen. Žádná nová přímá mutace.
- AssistantDrawer: české textové zadání, 3–4 jasně popsané deterministické demo příklady nad fixture; např. nedostupnost učebny/předmětu, nejednoznačné zadání, měkká preference. Nepředstírej obecné NLP; mock parser může rozpoznávat pouze deklarované vzory a jinak vrátit UNSUPPORTED/NEEDS_CLARIFICATION. Strukturovaná interpretace s editací, zrušením, potvrzením, validace stabilních ID a kalendáře, žádná aplikace bez potvrzení. Hard changes -> NEEDS_NEW_DATASET, soft feedback -> NOT_APPLIED/připraveno pro budoucí replan v existujícím flow. Není-li kontext podporován, ukaž důvod, nevytvářej falešný výsledek. Označ MOCK INTERPRETATION a neprezentuj ji jako skutečné LLM rozhodnutí. Žádný chat s reálným providerem.

**CoS:**
- [ ] M08.1 Uživatel otevře návrh z detailu eventu, vybere platný slot, vidí před/po, zruší nebo potvrdí; board před a po zůstává stejný, návrh je zřetelně neaplikovaný. Zamčený event má kontrolovanou chybu/důvod.
- [ ] M08.2 Jednoznačný český demo dotaz na nedostupnost vrací editovatelný typed návrh a po potvrzení NEEDS_NEW_DATASET; žádná změna datasetu ani automatický start. Nejednoznačný a nepodporovaný text mají příslušný stav, nikoli vymyšlené ID.
- [ ] M08.3 Měkký návrh po explicitním potvrzení použije existující feedback flow (NOT_APPLIED); cancel neuloží potvrzený feedback; změna kontextu/stale revision zabrání odeslání cizích dat. Testy všech cest.

## M09 — UX, agentní monitoring a základní analytika (P1)
Audit: UI-013, UI-014, UI-017/018, G01–G03/I02/A03.

- Opravit .badge.info kontrast >=4.5:1 pro běžný text, timeline auto-scroll jen při sledování konce, po manuálním scrollu nevracet pozici, tlačítko návratu na konec; reset a doplnění filtru iterace pokud event ji obsahuje, text search, paginace. Nezamlčet chybějící iteration field.
- Dark/light/system vzhled přes stávající CSS custom properties, uložení nesekretní preference, kontrast, focus, reduced motion; čeština jako jediný požadovaný jazyk, nepřidávat nekompletní falešnou lokalizaci. Zachovej responsivitu desktop-first (1440x900/1024x768 a menší), bez horizontálního přetečení mimo záměrný schedule scroll. Žádné zbytečné animace.
- Rozšířit existující Agents sekci (ne nový framework): dynamický přehled rolí a volitelný jednoduchý SVG/HTML graf komunikace z doložených mock eventů; přístupný list jako ekvivalent. Zobraz agent ownership, solver stav, LLM source/model/tokeny jen pokud dodány, odliš koordinátor/arbitr/validátor, žádné skryté CoT, žádné vymyšlené hrany. Případně explicitně označený statický schematický diagram odliš od telemetrie. Zachovej dobře navržený CaseScreen.
- Základní Analytics panel v Dashboard/Result, nikoliv povinná velká samostatná sekce: assigned/total, missing, hard violations, diff, obsazenost room-slotů pouze pokud známý denominator (definuj: počet obsazených různých room-slotů / počet známých dostupných room-slotů; bez dostupnosti N/A), počty eventů agentů, počty konfliktů/rozhodnutí z mock eventů. Metriky s definicemi/jednotkami, rozliš 0 vs unknown, mock vs live. LLM náklady/latence, soft objectives, přesuny a mezery pouze pokud doložené, jinak nedostupné. Žádný druhý solver nebo vymyšlené grafy.
- Pause/Resume není povinné: pokud se rozhodneš přidat simulaci, musí mock timer skutečně pozastavit/restartovat přesně jednou, s idempotencí a reload semantics; jinak ponech disabled s vysvětlením a STOP. Nepředstírej budoucí engine checkpointy. TIMEOUT oddělen od FAILED/STOPPED jen s konzistentním typem a fixture.

**CoS:**
- [ ] M09.1 Timeline při ručním scrollu nemění pozici novými eventy, návrat na konec funguje; filter/reset/pagination mají korektní výsledky a info badge je rozlišitelný.
- [ ] M09.2 Light/dark/system se správně přepínají, čitelné stavy, focus a textový kontrast >=4.5:1 v obou tématech; preference přežije reload. Browser a11y výsledky dolož nebo NOT_VERIFIED.
- [ ] M09.3 Počet agentů a vazby reagují na fixture; graf/list neprezentuje agenta jako model, nedostupné hodnoty jsou N/A. Zachovány původní case decision testy.
- [ ] M09.4 Analytics counts/denominators ověřené na známé fixture, nulové a neznámé hodnoty se liší; nepřítomné LLM metriky nejsou fiktivně dopočítány.

</work_packages>

<deferred_scope>
P2 / NOT_IN_SCOPE: HTTP/REST/SSE/WebSocket adaptér a OpenAPI sjednocení, reálný import a schema validace, Python/backend/CP-SAT/LLM, skutečný provider registry a secret vault, paid budget guard, auth/RBAC/CORS/CSRF/SSRF, produkční persistence, multi-project, víceperiodové události bez schváleného kontraktu, benchmark witness a experiment runner/UI experimentální matice, pokročilé analytické metriky, drag&drop (formulář nyní), rollback produkční verze, skutečná NL interpretace a tvrdá změna datasetu, PDF/ICS, plný překlad UI. Pause/Resume engine checkpoints zůstávají deferred i pokud existuje simulace. UI-016: zdokumentovat neověřené kontrakty a provisional pole, nikoli vymyslet chybějící backendové schéma. Nevyžaduj dokončení P2 jako podmínku úspěchu mock MVP.
</deferred_scope>

<testing_and_definition_of_done>
- CoS = Conditions of Satisfaction. Každé ID vyhodnoť samostatně v reportu. P0 je povinné; P1 je rozšířený scope k realizaci po P0, nedokončené položky vysvětli a ponech bez částečně rozbitých funkcí. P2 je odložené. Prioritu nezaměňuj se závažností z původního auditu.
- Stav: PASS_MOCK (skutečně spuštěný test/demonstrace splnila kritérium), PARTIAL (část splněna), FAIL (doložený neúspěch), NOT_VERIFIED (existuje, ale runtime neověřen), BLOCKED (závislost či oprávnění brání provedení), DEFERRED (explicitně mimo scope). Statická analýza může být evidence, sama nesmí udělit PASS_MOCK runtime CoS. Žádná položka live backend není PASS_MOCK za mock. Pro každý CoS uveď test/cestu/symbol a skutečný výsledek; nepočítej DEFERRED do MVP score, zveřejni jmenovatel. Nezakrývej chyby jedním procentem.
- Přísná brána: aplikace je READY_MOCK_MVP pouze pokud všechny P0 CoS mají PASS_MOCK, build/testy zelené, kritické user journeys ověřeny v browseru a žádný blocker. Jinak PARTIALLY_READY_MOCK nebo BLOCKED s přesným důvodem. Zvlášť reportuj P1 coverage. Produkční ready status se nikdy neuděluje.
- Regrese: AC01–AC11 dle existující README, import rejection preserves active dataset, fresh locks guard, validate_existing bez solveru, proposal != commit, seq dedup/gap/foreign, hard lock restrictions, stale revision, idempotence, independent replay gate, feedback confirmation, export incomplete flag. Zachovej dostupné testy a doplň mezery. Neodstraňuj kontroly, aby build/test prošel.
- Provoz: ověř npm ci (pokud potřeba a dovoleno), npm run build, npm test, případný lint/E2E, skutečné exit codes a počet passed/failed/skipped. Pro browser test použij lokální server a unikátní port; ukonči vlastní proces po testu. Pro testy používej syntetická data, fake timers, izolované sessionStorage. Pokud chybí browser/deps, zaznamenej přesný příkaz a chybu, nefalšuj runtime výsledek.
- Zkontroluj finální git diff --check, git status --short, změny mimo UI, žádné klíče ani osobní data. Dokumentuj nové route, mock scénáře, spouštění, testy, omezení, připojitelnost API hranice a provisional typy v ui/README.md. Bez commit/push.
</testing_and_definition_of_done>

<report_format>
Vytvoř report-ui-2.md v češtině, Markdown. Uveď skutečné výsledky, ne záměry. Struktura:

# CampusFlow AI — UI 1.1 Mock MVP implementation report
1. Metadata: datum, checkout/branch, baseline/final HEAD a git status, model/effort/temperature požadováno vs ověřeno, toolchain, vstupy dostupné/chybějící, souběžné změny a omezení.
2. Executive summary: READY_MOCK_MVP / PARTIALLY_READY_MOCK / BLOCKED; rozdíl od report-ui-1, P0/P1 pokrytí, nejdůležitější výsledky a otevřené blokátory. Backend záměrně nepřipojen.
3. Implementační plán vs skutečnost: M01–M09, změněné soubory, důvody odchylek, zachované invarianty. Rozlišení bugfix / feature / mock-only.
4. CoS traceability table: ID | priorita | stav | evidence (path:symbol/lines + test command/result) | remaining work. Všechny CoS v zadání, bez vynechání. Souhrn P0/P1 odděleně a jmenovatel. NOT_VERIFIED není PASS.
5. Původní audit UI-001 až UI-018: každý ID, stav pro mock (FIXED_MOCK / PARTIAL_MOCK / DEFERRED_BACKEND / OPEN / NOT_VERIFIED podle důkazů), vazba na CoS; UI-001 nepředstírat vyřešený. Vysvětli rozdíl skóre od původní metodiky, nesrovnávej neporovnatelné.
6. Nové routes, UX a user journeys: scénáře, ovládání a skutečně provedené kroky, loading/error/empty/stale stav, dostupnost a výkon; screenshots jen pokud vznikly bezpečně a v UI testovacím outputu, jinak neuvádět.
7. Test report: baseline vs final; build/typecheck/unit/component/browser/lint, verze, příkazy, exit codes, počty; testovací fixtures, performance metodika a měření, omezení. Přehled zachování AC01–AC11.
8. Budoucí backend handoff: změny typů a provisional mock capabilities/API metod, skutečný vs simulovaný stav, očekávané kontrakty a otevřené otázky včetně UI-011; žádný závěr o neověřené engine kompatibilitě.
9. Backlog: nedokončené P0/P1, odložené P2, konkrétní doporučený další krok s prioritou a akceptačním testem.
10. Integrity statement: příkazy, změněné soubory, dev dependencies, síť pouze autorizovaná npm instalace (pokud byla), žádné provider volání, žádné změny jiných worktrees, vlastní procesy ukončeny, no commit/push; známá omezení a rizika.
</report_format>

<execution_instruction>
Proveď implementaci v aktuálním UI checkoutu. Začni inventurou a baseline testy. Nezůstávej u plánu. Prioritizuj P0, potom P1; nepřipojuj reálný backend. Nežádej rozhodnutí o budoucím kontraktu, které není pro mock implementaci nezbytné. Pokud nástroj nebo oprávnění chybí, pokračuj nezávislými úkoly a jasně zaznamenej blokátor. Výsledkem musí být upravené UI, testy, aktualizované ui/README.md a report-ui-2.md. V závěru vypiš skutečný verdict, dokončené balíčky, přesné příkazy pro spuštění a cestu k reportu.
</execution_instruction>
