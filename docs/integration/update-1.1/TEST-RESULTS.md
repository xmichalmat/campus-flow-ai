# Update 1.1 · výsledky ověření

## Automatizované sady

macOS, Python 3.12, Node.js 24.14.0. Použita byla existující oddělená prostředí
a checkout `update/1.1-user-data-llm`. Živé testy používaly nový privátní stav
pod `.local/update-1.1-verification/`. Vstupní `.local/app` ani stávající
preview nebyly použity.

| Příkaz nebo ekvivalent | Kód | Pozorování |
| --- | --- | --- |
| `PYTHONPATH=src .venv/bin/python -P -m pytest -q -p no:cacheprovider --basetemp "$JOB/engine"` | 0 | 106 prošlo, 8 přeskočeno bez soukromého referenčního katalogu, jedno převzaté varování Starlette. |
| `cd components/campusflow-data-prep && .venv/bin/python -m pytest -o addopts= -q -p no:cacheprovider --basetemp "$JOB/prep"` | 0 | 46 prošlo. |
| `cd ui && node_modules/.bin/tsc --noEmit && npm test` | 0 | 31 prošlo v 7 souborech. |
| `cd ui && node_modules/.bin/vite build --outDir "$JOB/dist"` | 0 | Produkční sestavení. Varování o velikosti balíku. |

Výchozí stav prošel 99 testy enginu/backendu, 46 testy parseru a 31 testy UI.
První M3 běh narazil na regresní fixture odkazující na odstraněný tvar žurnálu.
Fixture nyní vytváří aktuální binding a opakovaný test prošel. Při prvním
živém schválení draftu backend vrátil 422, protože skutečné ID obsahuje
dvojtečku. Opravený kontrakt a kontrola přesného ID umožnily po restartu dokončit
kontrolu bez opakování extrakce.

## Skutečné HTTP a browser

- Skutečný soukromý ZIP, 4 766 838 B a 113 PDF, prošel inventářem a kontrolou
  CRC. Normalizovaný import vrátil diagnostiku směrující do přípravy. Pro tento
  soukromý vstup proběhl pouze inventář, žádné zpracování modelu.
- Dva oddělené syntetické PDF dokumenty zpracoval místní Ollama `qwen3.5:9b`
  za přibližně 96 sekund. HTTP průběh ukázal oba dokumenty jednotlivě. Schválení
  a příslušné syntetické tabulky vedly k novému přijatému kanonickému ZIPu.
  H68 s `qwen3.5:4b` použil dva modelové kroky a vytvořil 4/4 přiřazení.
  Nezávislá kontrola prošla bez chybějících událostí a tvrdých porušení.
- Původní připravené demo znovu přehrálo 25 uložených extrakcí a tři korekce.
  Manifest zůstal shodný. Nový místní běh H68 plánoval všech 54 událostí
  s pěti použitými modelovými rozhodnutími přes pět vlastníků, bez fallback
  commitů a tvrdých porušení. Nezávislá kontrola, SSE, export, CRC a SHA-256 prošly.
- Chrome ověřil autentizaci, pět karet, místní metadata, uložení a nové načtení
  nastavení, vlastní upload, načtení dokončeného kandidáta, aktivaci, rozvrh,
  validaci a načtení exportu. Dva očekávané 401 před autentizací. Žádné
  neočekávané chyby konzole nebo sítě. Extrakce, ruční schválení, tabulky a
  spuštění plánu byly součástí navazujícího živého HTTP ověření. Browserový
  průchod je využil bez opakování stejné inference.
- `start.sh` byl ověřen z odděleného Vite projektu. Výchozí port byl obsazený
  a druhý pokus respektoval Vite lock stávajícího projektu. Po úpravě
  testovacích cest běžely služby na zvolených volných portech. Po řízeném
  zastavení byly oba porty uzavřené. Stávající proces nebyl zastaven.

## Testy ochrany a poskytovatelů

Regression pokrývá odmítnutí úniku souborů z ZIPu, kolize názvů, symlinky,
archivní typy, idempotenci, neplatný PDF, cizí role, chybějící tabulky a
diagnostiku. Testovací CLI pokrývá pauzu, obnovu po restartu z pauzy, zrušení
uprostřed druhého dokumentu, zachování prvního a vyčerpání pokusů. Selhání
provideru je simulované fixture; účast v živých plánech má samostatnou evidenci.
Vzdálená GET metadata byla ověřená přes HTTP fixtures pro čtyři poskytovatele.
Úspěch metadata testu nikdy neoznačuje skutečnou inferenci. V této práci
nevznikly žádné skutečné cloudové API požadavky ani externí náklady.
