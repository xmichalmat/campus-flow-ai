# Ověření CampusFlow AI Update 1.4 · 13. prosince 2026

## Souhrn testovacích sad a buildů

| Ověření | Příkaz | Výsledek |
| --- | --- | --- |
| Engine + HTTP backend + Update 1.4 regrese | `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider -q -rs tests` | **129 passed, 8 skipped** (exit `0`; 8 přeskočeno v `tests/test_data_validator.py` kvůli nedodaným historickým datům starého validátoru) |
| Cílené regrese Update 1.4 (`tests/test_update14.py`) | `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider -q tests/test_update14.py` | **4 passed** (soft preference last-chance, room-blocker conflict closure + veto/protected, dedup + `UNKNOWN` vs `INFEASIBLE`, click-only deferral + skutečné pokračování + řetězené vynechání + restart + export) |
| Format Prepper | `(cd components/campusflow-data-prep && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider -q)` | **49 passed** (exit `0`) |
| Frontend Vitest | `npm --prefix ui test` | **8 files, 33 passed** (exit `0`; včetně 2 nových testů počeštění v `ui/src/i18n/humanize.test.ts`) |
| TypeScript & produkční Vite build | `npm --prefix ui run build` | **PASS** (`tsc --noEmit` bez chyb, `vite build` OK, 384 ms) |
| Živý SMALL demo (Ollama `qwen3.5:4b`) | `POST /api/v1/preparation/jobs` (`mode="prepared"`) + `POST /api/v1/runs` na `127.0.0.1:18140` | **54/54**, `valid=true`, `complete=true`, `PRODUCT_HYBRID_COMPLETE`, `llm_consumed=5`, `fallback_commits=0`, export CRC OK (12 s) |
| Živý MENDELU LARGE v reálném Chrome (Ollama `qwen3.5:4b`) | End-to-end průchod přes `http://127.0.0.1:15241` / `18141` (`walkthrough_runner.mjs` + `walkthrough_part2.mjs`) | **268/268**, `valid=true`, `complete=true`, `PRODUCT_HYBRID_COMPLETE`, `llm_consumed=20` (19/19 vlastníků), `quality_model_guided_probes=24`, `last_chance_attempts=12`, `last_chance_commits=5` (+6 událostí, 2 mimo měkké preference, 2 přesuny), `fallback_commits=0`, export CRC OK (46 s) |
| Živá demonstrace `Vynechat a pokračovat` v Chrome | Syntetická konfliktní úloha `SYN:UPDATE14:CONFLICT-DEMO` (5 událostí, `qwen3.5:4b`) | Rodič `4/5` (`HUMAN_HANDOFF`) → vynechání `event:Algoritmy:1` kliknutím bez textu → potomek **`4/4` v upraveném rozsahu (`4/5` původně, `1` vynechaná)**, `retained_scope_validation.valid=true`, `original complete=false`, export s `deferred-events.json` CRC OK |
| Responzivní kontrola prohlížeče | Viewport `1440×960` a `768×960` v Google Chrome | `horizontalOverflow: false`, `0` JS výjimek |

## Reference a kontrolní součty

- **Vstupní MENDELU LARGE ZIP** (nezměněn, mimo Git):
  - Cesta: `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.4/MENDELU_LARGE_campusflow_v1.zip`
  - Velikost: `27 469` bajtů
  - ZIP SHA-256: `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d`
  - Dataset ID: `MENDELU:LARGE:SEED42:EXPANDED-LECTURE`, revize `1`, `data_kind: hybrid`, formát `campusflowai/1.0`
  - Katalogový otisk: `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`
  - Entity: 4 budovy, 40 učeben, 36 učitelů, 20 skupin, 1 000 studentů, 132 předmětů, 194 sekcí, 268 událostí, 20 agentů
- **Export MENDELU LARGE (`436357d652f044d393277f8e31cfed9f`)**:
  - Velikost: `3 439` bajtů, `unzip -t` OK
  - SHA-256: `393d20ad43da5bb0da0b05c147206a6665b22b44ee1372975aeef22ba1cf698c`
  - Soubory: `quality-report.json`, `result_manifest.json` (`valid=true, complete=true`), `schedule.json`, `validation-report.json` (`violations=[]`)
- **Export syntetického konfliktního potomka (`5a2721eee2e191e475ffe86cae80f7ed`)**:
  - Velikost: `3 431` bajtů, `unzip -t` OK
  - SHA-256: `506e6a2f447bc5e6a482e271a737d9386cf8c4eac46bd80b2b2f03b731aaf12b`
  - Soubory: `deferred-events.json` (`deferred_events=["event:Algoritmy:1"]`, `original_total=5`, `adjusted_total=4`), `result_manifest.json` (`complete=false, retained_scope_validation.valid=true`), `schedule.json`, `validation-report.json`

## Zjištěné a opravené závady během ověření

1. **`Spustit běh` → `Spustit plánování`:** První běh prohlížečového skriptu odhalil starý popisek tlačítka na obrazovce Plánování; sjednoceno v `ui/src/i18n/cs/config.ts`.
2. **`[object Object]` v `AnalyticsPanel.tsx`:** Vizuální kontrola prvního snímku obrazovky Výsledku odhalila předchozí chybu vkládání React elementu `val(null)` do šablonového řetězce; opraveno v `ui/src/components/AnalyticsPanel.tsx` a zkontrolováno na nových snímcích (`hasObjBug: false`).
3. **Jednorázové 404 při přechodu z případu na potomka:** První přechod volal `connect(child)` před `go(...)`, takže `CaseScreen` ještě jednou dotázal starý `caseId` na novém `run_id`; opraveno přehozením pořadí navigace v `ui/src/screens/RecoveryCase.tsx`.
4. **Ochrana běžícího uživatelského serveru (`PID 43441` na `:5173`):** Přidána podpora volitelného `CAMPUSFLOW_BYPASS_LOCK=1` v `start.sh`, aby bylo možné testovat izolovanou instanci souběžně na volných portech (`18141` / `15241`) bez dotyku běžící aplikace operátora.
