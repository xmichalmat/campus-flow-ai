# CampusFlow AI — Závěrečný report dokumentace a reprodukovatelnosti

- **Datum:** 13. prosince 2026
- **Aktivní větev / HEAD:** `main` (`24938ef`, shodná s `update/1.5-dataset-editor`)
- **Stav vůči remote (`origin/main`):** lokální `main` je o **11 commitů napřed** před `origin/main` (čeká na kontrolu a push operátorem)
- **Závěrečný stav:** **Dokumentace repozitáře je kompletní, nezávisle ověřená a připravená ke konečné kontrole operátorem v Sourcetree.** *(Nebyl proveden žádný commit ani push; žádný aplikační kód, konfigurace ani závislosti nebyly změněny.)*

---

## 1. Prozkoumané oblasti repozitáře

- **Kořen repozitáře:** `README.md`, `.gitignore`, `setup.sh`, `start.sh`, `pyproject.toml`, `requirements-lock.txt`, `PACKAGING.md`.
- **Konfigurace backendu:** `integration/backend/config.example.toml`, `integration/backend/requirements.txt`.
- **Lokální podklady v `docs/integration/final/`:**
  - `final_final.md` (821 řádků — přečteno kompletně),
  - `campusflow-update-1.5-walkthrough.zip` (3 047 816 B, čisté CRC, `WALKTHROUGH.md` + 23 PNG snímků — ověřena shoda s rozbaleným `docs/integration/update-1.5/WALKTHROUGH.md` a `screenshots/`),
  - `MENDELU_LARGE_campusflow_v1.zip` (27 469 B, čisté CRC).
- **Aplikační implementace:** plánovací jádro `src/campusflow/phase1`–`phase6_8`, kanonický importér a validátor `H01–H11` (`phase6_4/{domain,importer,checker}.py`), HTTP backend (`src/campusflow/http_backend/api.py` — všech 54 živých `/api/v1` tras, `contracts.py`, `settings.py`, `editor.py`, `statistics.py`), Format Prepper (`components/campusflow-data-prep/`), český frontend (`ui/`).
- **Existující dokumentace v repozitáři:** `docs/integration/QUICKSTART.md`, `ui/README.md`, `components/campusflow-data-prep/README.md`, `docs/integration/update-1.5/QUICKSTART.md`, `docs/integration/update-1.5/REPORT.md`, `docs/integration/update-1.5/TEST-RESULTS.md`, `docs/CampusFlowAI_DATASET_FORMAT_v1.0.md`, `docs/backend/{API,ROUTE-MAP}.md`.

---

## 2. Původní stav dokumentace a zjištěné nesrovnalosti

1. Kořenový `README.md` měl sice všech 22 technických sekcí, ale instalace a první spuštění byly až ve druhé polovině dokumentu (sekce 12–13), neobsahoval samostatnou sekci **Download Demonstration Dataset**, **Troubleshooting** ani odkaz na nově dodaný výzkumný souhrn `docs/integration/final/final_final.md`.
2. `ui/README.md` dosud popisoval historický stav **UI 1.1 Mock MVP** („No feature is connected to a real backend, solver, database, or LLM provider“), což bylo v rozporu s integrovanou aplikací Update 1.5.
3. `docs/integration/QUICKSTART.md` obsahoval zastaralé tvrzení z verze 1.0, že role modelů nelze měnit v UI a načítají se jen z TOML při startu, a nezmiňoval Update 1.5 funkce (editor datasetu, tabulky, statistiky, autorizaci hybridních dat).
4. `components/campusflow-data-prep/README.md` obsahoval poznámku o neověřené kompatibilitě s hlavním runtime, ačkoli kompatibilita byla opakovaně ověřena v integraci 1.0 až Update 1.5.
5. Během izolovaného testu spouštění na vlastních portech byla v našem prvním návrhu `docs/INSTALLATION.md` odhalena a opravena chyba syntaxe `[models]` v ukázkovém TOML (backend očekává řetězce `default = "qwen3.5:4b"`, nikoli vnořené tabulky `{ provider = ..., model = ... }`, přesně podle `integration/backend/config.example.toml`).

---

## 3. Provedené dokumentační změny a cílová struktura

- **[README.md](../../../README.md):** Přeorganizován do 22 uživatelsky orientovaných sekcí (Úvod → Klíčové funkce → Náhled aplikace → **Quick Start** → **Stažení demonstračního datasetu** → **Podrobná instalace** → **První plánovací běh (23 kroků)** → Příprava dat z PDF → Editor datasetu → Konfigurace LLM → Architektura → Multiagentní plánování a konflikty → Formát datasetu → Validace a statistiky → HTTP API → Struktura repozitáře → Testování → Výzkumná historie s přímým odkazem na `docs/integration/final/final_final.md` → Bezpečnostní hranice → **Troubleshooting** → Známá omezení → Licence a autorství).
- **[docs/INSTALLATION.md](../../INSTALLATION.md):** Rozšířená instalace pro macOS/Homebrew, popis `setup.sh`, `start.sh`, rozložení lokálního stavu a návod na spuštění druhé izolované instance na vlastních portech.
- **[docs/TROUBLESHOOTING.md](../../TROUBLESHOOTING.md):** Rozšířená příručka řešení problémů se symptomy, diagnostickými příkazy a bezpečnými řešeními bez obcházení omezení.
- **[docs/assets/readme/](../../assets/readme/):** 14 ověřených reálných PNG snímků z Update 1.5 a 1.4 (přihlášení, import a autorizace LARGE, aktivní dataset, nahrání PDF, 12 tabulek, živá extrakce PDF, nastavení Ollama, editor vyučujících/kompetencí/dostupnosti, editor předmětů/učeben, živý monitor plánování, klikací odložení konfliktu, statistiky výsledku + rozbalený detail `H01–H11`, finální týdenní rozvrh).
- **Sjednocené existující dokumenty:** `docs/integration/QUICKSTART.md`, `ui/README.md` a `components/campusflow-data-prep/README.md` nyní odkazují na kanonický kořenový `README.md` a `docs/INSTALLATION.md` při zachování samostatných/historických pokynů tam, kde dávají smysl.
- **Výzkumná historie a průvodce:** `docs/integration/final/final_final.md` zachován beze změny; `README.md` na něj výrazně odkazuje stejně jako na rozbalený ilustrovaný průvodce `docs/integration/update-1.5/WALKTHROUGH.md` (čtenář nemusí stahovat ani rozbalovat ZIP archivy).

---

## 4. Ověření dodaného demonstračního datasetu a stav autorizace publikace

### 4.1 Primární demonstrační dataset `MENDELU_LARGE_campusflow_v1.zip` (v kořeni repozitáře)

- **Umístění pro distribuci:** `MENDELU_LARGE_campusflow_v1.zip` v kořeni repozitáře *(přesná bitová kopie původního `docs/integration/final/MENDELU_LARGE_campusflow_v1.zip` na výslovný pokyn operátora; originál v `docs/integration/final/` zůstal zachován beze změny)*
- **Velikost / ZIP CRC:** `27 469 B`, `zipfile.testzip() == None` (bez chyb)
- **SHA-256:** `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d`
- **Formát / ID / revize / původ:** `campusflowai/1.0`, `MENDELU:LARGE:SEED42:EXPANDED-LECTURE`, revize `1`, období `2026/2027-ZS`, `data_kind: "hybrid"`
- **Fingerprint:** `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`
- **Inventář (12 JSON souborů):** `agents.json`, `buildings.json`, `calendar.json`, `catalog_manifest.json`, `courses.json`, `events.json`, `groups.json`, `provenance.json`, `rooms.json`, `sections.json`, `students.json`, `teachers.json`
- **Ověřené počty entit (`campusflow.phase6_4.importer.validate` → `ACCEPTED`, `issues=()`)**:
  - `4` budovy (`MENDELU:BRNO:Q`, `MENDELU:LEDNICE:A/C/D`), `40` učeben, `36` vyučujících (`T-0001`–`T-0036`), `1 000` studentů (`SYNTHETIC:STUDENT:000001`–`001000`), `20` skupin, `20` agentů (`19` způsobilých vlastníků), `132` předmětových komponent, `194` sekcí, **`268` výukových událostí**, `0` zámků `H11`.
- **Bezpečnostní a publikační stav:**
  - `0` osobních jmen a e-mailů (vyučující pseudonymizovaní `T-0001..T-0036`, studenti syntetičtí `SYNTHETIC:STUDENT:*`), `0` přihlašovacích údajů/klíčů, `0` referenčních rozvrhů či ground truth.
  - Operátor potvrdil, že dataset vychází z veřejně dostupných dat a schválil jeho zařazení do kořene repozitáře. Do `.gitignore` byla přidána výhradně úzká výjimka `!/MENDELU_LARGE_campusflow_v1.zip` (ostatní `*.zip` archivy zůstávají ignorované). Soubor je viditelný pro Git a přímo odkazovaný z kořenového `README.md`.
  - Při importu v aplikaci zůstává zachována plná bezpečnostní kontrola (`data_kind: "hybrid"` → vyžaduje kliknutí na **Povolit lokální zpracování** pro lokální Ollama běh; nepovoluje odeslání externím providerům).

### 4.2 Syntetická alternativa sledovaná v Gitu (`components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip`)

- **Stav v Gitu:** již sledováno v Gitu (`git ls-files` potvrzeno), `data_kind: "synthetic"`, bez publikačních blokací.
- **Velikost / SHA-256:** `6 562 B`, `8bcf655f380b78f475562d1f174ed57849453933b704ecabe45ff07e577f6431`
- **ID / revize / fingerprint:** `DEMO:SEED42:MATCHED` rev. `2`, `5b3b4b3abf1a33d5163fe5b4b1c351f96a746acc70750afd11703c15f9756f10`
- **Počty entit (`ACCEPTED`):** `2` budovy, `13` učeben, `7` vyučujících, `50` studentů, `5` skupin, `5` agentů, `29` komponent, `29` sekcí, **`54` událostí**, `0` zámků.

---

## 5. Výsledky ověření instalace, spuštění a živého plánování (izolovaná reprodukovatelnost)

Ověření proběhlo **13. 12. 2026** na zcela odděleném dočasném stavu (`/var/folders/.../cf-repro-final-*`) a samostatných loopback portech (`18260` backend, `15260` frontend) se zachováním původního stavu `.local/app` operátora:

1. **Prerekvizity (exit 0):** `git 2.54.0`, `Python 3.12.16`, `Node v24.14.0`, `npm 11.9.0`, `ollama 0.40.16` s lokálními modely `qwen3.5:4b` (3,3 GB) a `qwen3.5:9b` (6,6 GB).
2. **Prostředí a build UI (exit 0):**
   - `.venv/bin/python -m pip check` → `No broken requirements found.`
   - `(cd components/campusflow-data-prep && .venv/bin/campusflow-prep doctor)` → všechny klíčové kontroly `true` (`temperature=0.01`, `paid_api_disabled=true`, schémata a prompty nalezeny)
   - `npm --prefix ui run build` → `tsc --noEmit && vite build` **PASS** (`✓ built in 364ms`, `0` chyb)
3. **Spuštění `bash start.sh` (exit 0 při běhu, `130` po čistém `Ctrl-C`/`SIGINT`):**
   - Přes frontend proxy `http://127.0.0.1:15260/api/v1/ready` připraveno za **1,68 s**: `{"ready": true, "storage": "READY", "runtime": "H68_ACTIVE", "model_ready": true, "planning_ready": true, "extraction_ready": true}`.
   - Autentizace pomocí vygenerovaného `decision_maker.token` úspěšná; uložení konfigurace modelů (`qwen3.5:4b` + `qwen3.5:9b`, `local_only: true`) vrátilo revizi `1`.
4. **Živé plánování `MENDELU_LARGE_campusflow_v1.zip` (`H68_ACTIVE`, lokální Ollama `qwen3.5:4b`, `T=0.01`):**
   - Import: `ACCEPTED`, `authorization_status: REQUIRED`.
   - Pokus o spuštění před autorizací správně zablokován: **HTTP `403 {"code":"LOCAL_SIMULATION_GRANT_REQUIRED"}`**.
   - Po udělení lokálního grantu spuštěn živý běh `180fe9c214f242c2a1cafc8ddc39141d`:
     - **Výsledek:** `FINISHED` / `DONE` za **40,31 s** (`92` solverových operací)
     - **Úplnost:** **`268/268` (`100,0 %`)**
     - **Nezávislá validace `H01–H11`:** `valid = true`, **`0` porušení z `21 267` vyhodnocených instancí (`100,0 %`)**
     - **Měkké preference (`Teacher.preferred_periods`):** `138/268` = **`51,5 %`** (`130` porušeno — přesná shoda s `measure_potential = 130`)
     - **Objektivní metriky:** `student_idle = 619 165 min`, `teacher_idle = 13 790 min`, `travel = 240 min`, `unused_booked_seats = 9 063`
     - **Účast LLM a obnova:** `PRODUCT_HYBRID_COMPLETE`, **`20/20` spotřebovaných LLM rozhodnutí** (`19/19` způsobilých vlastníků), `5/12` `LAST_CHANCE_SEARCH` commitů, `24` kvalitativních sond, `0` fallback commitů
     - **Export ZIP:** `11 140 B`, hlavička `X-Content-SHA256` shodná (`ab313af3cfd1...`), obsahuje `constraint-statistics.json`, `quality-report.json`, `result_manifest.json`, `schedule.json`, `validation-report.json`, shoda statistik v exportu s API `true`.
5. **Živé plánování sledovaného syntetického datasetu `campusflow_dataset_v1.zip` (`H68_ACTIVE`, `qwen3.5:4b`, `T=0.01`):**
   - Import `ACCEPTED` bez potřeby hybridního grantu; běh `22ba3697a5bb482c93304b061dea64f5`:
     - **Výsledek:** `FINISHED` / `DONE` za **7,62 s** (`10` operací)
     - **Úplnost:** **`54/54` (`100,0 %`)**
     - **Nezávislá validace `H01–H11`:** `valid = true`, **`0` porušení z `1 288` instancí (`100,0 %`)**
     - **Měkké preference:** `20/54` = **`37,0 %`** (`34` porušeno — přesná shoda s `measure_potential = 34`)
     - **Účast LLM:** `PRODUCT_HYBRID_COMPLETE`, **`5/5` spotřebovaných LLM rozhodnutí** (`5/5` vlastníků), `0` fallbacků
     - **Export ZIP:** `4 167 B`, `X-Content-SHA256` shodná (`b43c4abd0d73...`), všech 5 exportních souborů včetně `constraint-statistics.json` ověřeno.
6. **Ukončení:** Signál `SIGINT` (`Ctrl-C`) bezpečně zastavil oba procesy (`exit code 130`) a dočasný adresář byl smazán.

---

## 6. Ověření odkazů, snímků, Mermaid diagramů, API a tajemství

Automatická kontrola celé dokumentace (`README.md`, `docs/INSTALLATION.md`, `docs/TROUBLESHOOTING.md`, `docs/integration/QUICKSTART.md`, `ui/README.md`, `components/campusflow-data-prep/README.md`) proběhla se stavem **0 chyb**:
- **Nadpisy a kotvy v `README.md`:** 22/22 číslovaných H2 sekcí, všechny interní kotvy platné.
- **Relativní odkazy a PNG snímky:** 100 % relativních odkazů napříč všemi upravenými soubory existuje; všech **14 PNG snímků** v `docs/assets/readme/` má platnou PNG hlavičku a je referencováno v `README.md`.
- **Mermaid diagramy:** 3/3 bloky (`flowchart TB`, `flowchart TD`, `erDiagram`) syntakticky vyvážené bez HTML tagů.
- **Proměnné prostředí a API cesty:** všechny zdokumentované proměnné odpovídají `setup.sh`/`start.sh`; všechny zdokumentované trasy `/api/v1/...` přesně odpovídají 54 živým dekorátorům v `src/campusflow/http_backend/api.py`.
- **Kontrola tajemství a soukromých cest:** `0` nálezů tokenů, API klíčů ani absolutních uživatelských či dočasných cest v žádné z dokumentačních změn.
- **Integrita dodaného datasetu:** SHA-256 `MENDELU_LARGE_campusflow_v1.zip` zůstala beze změny (`06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d`).

---

## 7. Přidané a upravené soubory

| Stav | Soubor | Popis |
|---|---|---|
| Upraveno | `.gitignore` | Úzká výjimka `!/MENDELU_LARGE_campusflow_v1.zip` pro kořenový demonstrační dataset (všechny ostatní `*.zip` zůstávají ignorované) |
| Přidáno | `MENDELU_LARGE_campusflow_v1.zip` | Primární normalizovaný demonstrační dataset (`268` událostí, SHA-256 `06e165ad...`) v kořeni repozitáře |
| Upraveno | `README.md` | Finální kanonický 22sekční `README.md` s Quick Startem, přímým odkazem na `MENDELU_LARGE_campusflow_v1.zip`, instalací, prvním spuštěním, troubleshootingem, odkazy na `final_final.md` a výsledky reprodukovatelnosti |
| Upraveno | `docs/integration/QUICKSTART.md` | Sjednocený český rychlý průvodce pro Update 1.5 |
| Upraveno | `ui/README.md` | Doplněna poznámka o plné integraci Update 1.5 a odkaz na kořenovou dokumentaci |
| Upraveno | `components/campusflow-data-prep/README.md` | Doplněna poznámka o ověřené integraci s hlavním runtime |
| Přidáno | `docs/INSTALLATION.md` | Rozšířený instalační průvodce a nastavení vlastních portů / druhé instance |
| Přidáno | `docs/TROUBLESHOOTING.md` | Rozšířená příručka diagnostiky a bezpečného řešení problémů |
| Přidáno | `docs/assets/readme/` (14 PNG) | Vybrané reálné snímky obrazovky pro `README.md` |
| Přidáno | `docs/integration/final/PROGRESS.md` | Průběžný záznam postupu a verifikace |
| Přidáno | `docs/integration/final/DOCUMENTATION-REPORT.md` | Tento závěrečný report |

---

## 8. Neprovedené kroky, omezení a zbývající kroky k publikaci

### Neprovedené kroky v rámci tohoto dokumentačního úkolu
- **Čistá reinstalace PyPI/npm balíčků v úplně novém klonu z internetu (`setup.sh` od nuly na prázdném disku):** v sandboxovém prostředí nebyl znovu stahován celý PyPI/npm strom ani nové váhy Ollama; místo toho byly ověřeny verze prerekvizit, konzistence `pip check`, `campusflow-prep doctor`, čerstvý produkční build `npm --prefix ui run build` a izolovaný živý běh `start.sh` se dvěma čerstvými plánovacími běhy na dočasném stavu a portech.
- **Testování na Linuxu a Windows:** ověřena byla primární vývojová platforma macOS (Apple Silicon); Linux a Windows jsou v dokumentaci poctivě označeny jako netestované.
- **Opakované spuštění celých pytest/Vitest sad a 113-PDF benchmarku:** v souladu se zadáním nebyly znovu spouštěny historické benchmarky ani plná extrakce 113 PDF; výsledky testovacích sad v sekci 17 jsou poctivě uvedeny jako ověřený výsledek Update 1.5 (`24938ef`).

### Zbývající kroky operátora před publikací (v Sourcetree / Gitu)
1. Zkontrolovat všechny dokumentační změny v Sourcetree (`.gitignore`, `MENDELU_LARGE_campusflow_v1.zip`, `README.md`, `docs/INSTALLATION.md`, `docs/TROUBLESHOOTING.md`, `docs/assets/readme/`, `docs/integration/QUICKSTART.md`, `ui/README.md`, `components/campusflow-data-prep/README.md`, `docs/integration/final/{final_final.md,PROGRESS.md,DOCUMENTATION-REPORT.md}`).
2. Ponechat ostatní archivy (`docs/integration/final/campusflow-update-1.5-walkthrough.zip` a duplikát v `docs/integration/final/MENDELU_LARGE_campusflow_v1.zip`) mimo Git (zůstávají ignorované pravidlem `*.zip`; ilustrovaný průvodce je rozbalený v `docs/integration/update-1.5/WALKTHROUGH.md`).
3. Zvážit přidání kořenového souboru `LICENSE` (v repozitáři zatím chybí).
4. Provést commit a push větve `main` na `origin/main` (nyní `ahead 11` + tyto necommitnuté dokumentační změny), aby čerstvý `git clone` obsahoval kompletní Update 1.5, demonstrační dataset i finální dokumentaci.
