# CampusFlow AI — Výsledky testů a ověření (Update 1.5)

Datum ověření: 2026-12-13  
Větev: `update/1.5-dataset-editor` (nad bazí `b37a1c6`)  
Prostředí: macOS, Python 3.12.16 (`.venv`), Node v24.14.0, Vite 8.4.2, Ollama (`qwen3.5:4b`, `qwen3.5:9b`), Google Chrome headless CDP.

---

## 1. Automatizované testovací sady a produkční build

| Sada | Příkaz | Výsledek | Poznámka |
|---|---|---|---|
| Backend & plánovací jádro | `.venv/bin/pytest -q tests/` | **139 passed, 8 skipped, 0 failed** (12.30 s) | 8 přeskočených jsou standardní volitelné testy vyžadující externí/zamčené Phase 6.5 prostředí |
| Nové WP1 testy (tabulky) | `.venv/bin/pytest -q tests/test_update_bulk.py tests/test_update15_tables.py` | **7 passed, 0 failed** (3.93 s) | Obsahuje reálné `MENDELU_LARGE_syllabi.zip` + `MENDELU_LARGE_supplementary.zip`, jednosložkový ZIP, jednotlivé CSV/JSON, zachování platných tabulek při chybě, bezpečnostní testy i živý `campusflow-prep bulk-build` se zachováním `hybrid` |
| Nové WP2 testy (editor) | `.venv/bin/pytest -q tests/test_update15_editor.py` | **2 passed, 0 failed** (2.57 s) | Role `decision_maker`/403, kompetence mimo v1 JSON, atomický rollback, idempotence, bezpečné odebrání vyučujícího, ochrana `H11` zámků, kanonická validace nové revize, samostatná autorizace hybridní revize 2 |
| Nové WP3 testy (statistiky) | `.venv/bin/pytest -q tests/test_update15_statistics.py` | **4 passed, 0 failed** (0.74 s) | Přesné `2/3 = 66.7 %` + N/A + vynechaná událost, 0 preferencí = N/A, `99.9 %` pojistka, `H05` + `H08` porušení, shoda `/result`, `constraint-statistics.json` v ZIPu i po restartu |
| Format Prepper komponenta | `cd components/campusflow-data-prep && .venv/bin/pytest -q tests/` | **49 passed, 0 failed** | Plná regrese bez porušení |
| Frontend jednotkové testy | `npm --prefix ui test -- --run` | **8 files / 33 passed, 0 failed** (877 ms) | Plná regrese UI |
| Produkční build UI | `npm --prefix ui run build` | **PASS** (352 ms) | `tsc --noEmit` + `vite build`, 0 chyb |

---

## 2. Živé integrační ověření (Ollama + reálná aplikace `start.sh` + Google Chrome)

Izolovaný server: `http://127.0.0.1:15251` (backend `18151`), `CAMPUSFLOW_BYPASS_LOCK=1`.

### 2.1 Příjem LARGE archivů a čerstvá živá PDF extrakce
- **LARGE příjem:** `MENDELU_LARGE_syllabi.zip` (113 PDF) + `MENDELU_LARGE_supplementary.zip` (12 tabulek) nahrány přes prohlížeč, okamžitý náhled `teachers.csv` funkční před extrakcí i před sestavením; chybné jednotlivé CSV odmítnuto s českou diagnostikou bez poškození 12 platných tabulek.
- **Čerstvá živá 2-PDF extrakce (`f5609d3d551190ad8e0bc4f58080331d`):**
  - Model: `ollama · qwen3.5:9b` (`56671c2ab938...`, teplota `0.01`)
  - Doba trvání: **87 s**
  - Výsledek: `2/2 zpracováno`, `2 ACCEPTED`, `0 review`, `0 failed`
  - Sestavený dataset: otisk `f8ecbbed8c5924098f8f80477a6c6c23ddb259bbc5a2a64f1494e6e1961eec62`, všech 12 tabulek `supplied`, nezávislá řešitelnost `FEASIBLE` (`independent_checker: true`, 4 události).

### 2.2 Živé plánovací běhy `H68_ACTIVE` (`ollama · qwen3.5:4b`, teplota `0.01`)

| Běh | Dataset | Stav | Úplnost | Tvrdé podmínky (H01–H11) | Měkké preference (`Teacher.preferred_periods`) | Aktivita LLM | Export ZIP |
|---|---|---|---|---|---|---|---|
| `174972cedabe...` | SMALL baseline (`DEMO:SEED42:MATCHED` rev 2) | `DONE` | `54/54` (`100,0 %`) | `100,0 %` (`0` porušení) | `37,0 %` (`20/54` splněno, `34` porušeno) | `5` LLM rozhodnutí (5/5 vlastníků), `0` fallback | Ověřeno |
| `88190d9dd2e8...` | SMALL upravený v editoru (`rev 3`, 8 učitelů, `T-U15-NEW`) | `DONE` | `54/54` (`100,0 %`) | `100,0 %` (`0` porušení) | `29,6 %` (`16/54` splněno, `38` porušeno) | `5` LLM rozhodnutí (5/5 vlastníků), `0` fallback | `4 259 B`, SHA-256 `6675fa36...`, `constraint-statistics.json` shodný s UI i `measure()` |
| `90002d9d257a...` | `MENDELU LARGE` (autorizovaný `hybrid`, rev 1) | `DONE` | `268/268` (`100,0 %`) | `100,0 %` (`0` porušení) | `51,5 %` (`138/268` splněno, `130` porušeno) | `20` LLM rozhodnutí (19/19 způsobilých vlastníků), `5` last-chance, `24` quality probes, `0` fallback | `11 137 B`, SHA-256 `e0361732...`, `constraint-statistics.json` shodný s UI i `measure()` |

### 2.3 Doplňkové kontroly v prohlížeči a po restartu
- **Konzole prohlížeče:** `0` JS/console chyb napříč celým průchodem.
- **Užší rozlišení (`1024×900`):** `horizontal_overflow: false` (bez horizontálního přetečení).
- **Neměnnost historie:** původní běh SMALL rev 2 (`174972cedabe...`) si před i po všech úpravách revize 3 i po běhu LARGE zachoval identický otisk rozvrhu `58abeb703736bb320e573fc766d508681bc12cc8d2816fe23c0cdbe620645192`.
- **Persistence po restartu serveru:** po zastavení a novém spuštění `start.sh` nad stejným adresářem stavu zůstaly zachovány všechny `4` datasety i všechny `3` historické běhy a nastavení modelů.
