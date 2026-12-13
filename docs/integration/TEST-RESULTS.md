# Výsledky ověření

## Instalace a regrese

Použito bylo macOS, Python 3.12.16, Node 24.14 a npm 11.9. Závislosti
byly převzaty do dočasných prostředí z již dostupných instalací. Instalace
enginu vytvořila skutečný wheel a instalace Format Prepper ověřila editable
vstup. Balíčkový index nebyl kontaktován.

| Kontrola | Příkaz nebo ekvivalent | Kód | Výsledek |
| --- | --- | --- | --- |
| Engine a HTTP backend | `pip install --no-deps --no-build-isolation .`, `pip check` | 0 | Verze obou seznamů připnutých závislostí souhlasily. |
| Engine a backend regrese | `PYTHONPATH="$PWD/src" python -P -m pytest -q -p no:cacheprovider --basetemp "$JOB/engine"` | 0 | 99 prošlo, 8 přeskočeno bez soukromého katalogu; 1 varování. |
| Format Prepper instalace | `PIP_NO_INDEX=1 python -m pip install --no-build-isolation -e '.[dev]'` | 0 | `1.0.0.dev0`, modul z integračního checkoutu. |
| Format Prepper regrese | `python -I -m pytest -o addopts= -q -p no:cacheprovider --basetemp "$JOB/prep"` | 0 | 46 prošlo. |
| Frontend instalace | `npm ci --offline --no-audit --no-fund` | 0 | Instalace z lockfilu. |
| Frontend build | `npm --prefix ui run build` | 0 | Produkční build, upozornění na velikost balíku. |
| Frontend regrese | `npm --prefix ui test` | 0 | 7 souborů, 31 testů prošlo. |
| Finální start a shutdown | `bash start.sh` v integračním checkoutu, dočasný stav, dva lokální porty | 0 pro scénář | Health přes proxy, skutečný Chrome, řízené ukončení zavřelo oba porty. |

Dva nové testy přípravy ověřily přístup k vlastní úloze, publikování až po
kanonickém importu a uvolnění jediného slotu při zrušení procesu.

## Živé HTTP a Chrome

| Trasy | Výsledek |
| --- | --- |
| `GET /health`, `GET /ready`, `GET /capabilities`, `GET /settings/models` | Správný payload a modelové role `qwen3.5:4b`. Bez tokenu 401. Nepovolený Origin 403. |
| `POST /datasets/import`, `GET /imports/{id}`, `GET /datasets`, `GET /datasets/{id}`, `POST /datasets/{id}/check-run` | Přímý a připravený syntetický ZIP přijaty. Neplatný payload importu odmítnut. |
| `POST /preparation/jobs`, `GET /preparation/jobs/{id}` | Reálný samostatný CLI proces, ověřené opětovné použití výstupů, 25 PDF, 3 opravy. |
| `POST /runs`, `GET /runs`, `GET /runs/{id}`, `GET /jobs/{id}` | Běh vznikl z Chrome, stav byl čitelný během plánování. Neexistující ID vrátilo 404. |
| `GET /runs/{id}/events`, `GET /runs/{id}/events/stream`, `GET /runs/{id}/schedule` | Souvislá historie 17 událostí, autentizovaný SSE a skutečná tabule. |
| `GET /runs/{id}/result`, `GET /runs/{id}/export` | Nezávislá validace, skutečný report kvality, kontrola CRC a SHA-256, stažení v Chrome. |
| `POST /runs/{id}/commands`, `POST /runs/{id}/feedback/preview`, `POST /runs/{id}/feedback/approve` | Po omezeném opakování zastaralé revize pauza, obnova a zrušení prošly. Preference nakonec vytvořila platný navazující běh. |

Živě se nevyvolaly konfliktní lidské zásahy, havarijní obnova po pádu, výpadek
streamu ani čerstvá extrakce PDF. Existující offline regresní sada obsahuje
testy handoffu a obnovy. Prohlížeč byl čistý po očekávaném úvodním odmítnutí
auth požadavků bez tokenu. Screenshoty a sanitizované výstupy jsou v archivu
důkazů. Reporty nepoužívají historický rozvrh jako náhradu nového běhu.
