# CampusFlow AI — Technická zpráva (Update 1.5)

## 1. Shrnutí cílů a výsledků

Update 1.5 na větvi `update/1.5-dataset-editor` (nad bazí `b37a1c6` / Update 1.4) dodává všechny tři pracovní balíky se zachováním zjednodušeného českého UX z Update 1.4, všech tvrdých omezení `H01–H11`, autorizační politiky pro hybridní data a neměnnosti historických vstupů i rozvrhů:

1. **WP1 — Oprava nahrávání doplňkových rozvrhových tabulek (commit `fa85b06`):** reprodukována a odstraněna všechna selhání při nahrávání vlastních tabulek (ZIP v kořeni i v jedné složce, jednotlivé CSV/JSON soubory, průběžné slučování/nahrazování, atomická ochrana platných tabulek při chybě, okamžitý náhled před sestavením i po něm, zachování klasifikace `hybrid` a jasný 3režimový výběr v UI).
2. **WP2 — Lokální editor datasetů s neměnnými revizemi a kompetencemi vyučujících (commit `060a91c`):** implementován serverově perzistovaný koncept pro roli `decision_maker` s optimistickým zamykáním (`expected_draft_revision`), idempotencí (`request_id`), atomickým vrácením chybných dávek, oddělenou lokální evidencí kompetencí vyučujících mimo striktní `campusflowai/1.0` JSON, bezpečným odebíráním vyučujících s výslovným přeřazením, ochranou zamčených událostí (`H11`) a publikací nových neměnných revizí přes kanonický `importer.validate` + `load`.
3. **WP3 — Pravdivé statistiky omezení ve výsledku a exportu (commit `11e8913`):** implementován deterministický výpočet statistik nad neměnným vstupem, finálním rozvrhem, nezávislou kontrolou `H01–H11` (`validate_schedule`) a `planning.measure()`, včetně zaokrouhlovací pojistky (porušení se nikdy nezaokrouhlí na `100,0 %`), oddělení původního a upraveného rozsahu, exportu `constraint-statistics.json` do výsledného ZIPu a přehledného zobrazení v `ResultScreen`.

---

## 2. WP1 — Diagnostika a oprava rozvrhových tabulek

### Reprodukované příčiny selhání (před opravou na `b37a1c6`)
- `POST /api/v1/preparation/bulk/{job_id}/tables` používal `receive_zip(..., allow_pdfs=False)` s `max_files=1`, takže jednotlivý CSV soubor vracel `422 INVALID_ARCHIVE` a více CSV/JSON souborů `422 MALFORMED_MULTIPART`; UI navíc omezovalo výběr jen na `accept=".zip,application/zip"`.
- `bulk_archive.inventory(z, tables=True)` odmítal jakýkoli adresářový záznam i jednoznačnou kořenovou složku (`422 UNEXPECTED_ARCHIVE_ENTRY`).
- `bulk.table_preview()` a `supplementary_artifact()` četly výhradně post-build archiv, který `campusflow_prep/bulk.py` vytvářel jen v režimu `automatic` — náhled uživatelských tabulek proto vždy selhával (`409 CURRENT_DATASET_UNAVAILABLE` / `GENERATED_TABLES_UNAVAILABLE`).
- Nahrání dílčího ZIPu přepisovalo předchozí platné tabulky bez slučování a bez okamžité validace sloupců/řádků; UI po nahrání vymazalo vstup bez potvrzení i seznamu přijatých tabulek.

### Implementované řešení
- **`src/campusflow/http_backend/bulk_archive.py`:** bezpečná podpora plochých i jednoznačně jednosložkových tabulkových ZIPů (při zachování odmítnutí traversal cest, symlinků, neznámých souborů, kolizí a ZIP bomb), deterministická validace `inspect_table_file` / `inspect_table_directory` (kódování UTF-8, JSON/CSV struktura, povinné sloupce, typy hodnot, formát `den:perioda`) a klasifikátor `supplementary_only_zip` pro jasné nasměrování uživatele (`SUPPLEMENTARY_ZIP_REQUIRES_PREPARATION`).
- **`src/campusflow/http_backend/api.py` & `bulk.py`:** `POST .../tables` přijímá 1 ZIP nebo 1–12 povolených CSV/JSON souborů s atomickým sloučením (`replace=false`) či nahrazením (`replace=true`). Selhání validace vrací `422 INVALID_SUPPLEMENTARY_TABLE` se strukturovanými `issues` (soubor, řádek, pole) a ponechává předchozí platnou generaci tabulek nedotčenou. Přidán endpoint `POST .../tables/remove`, opraven `table_preview` pro okamžitý náhled před i po buildu.
- **`components/campusflow-data-prep/src/campusflow_prep/bulk.py`:** při `ACCEPTED` sestavení balíčku s vlastními tabulkami nyní rovněž vzniká `campusflow_supplementary.zip`, spouští se `check_feasibility` a zachovává se skutečný `data_kind` z `dataset_meta.json` (`hybrid` se nikdy nepřepíše na `synthetic`).
- **`ui/src/components/BulkPanel.tsx` & `ui/src/api/http.ts`:** jasné 3 režimy (`Vlastní rozvrhové tabulky`, `Vytvořit automaticky`, `Doplnit chybějící tabulky`), stavová tabulka všech 12 souborů s počtem řádků, tlačítky `Náhled` a `Odebrat`, stažení šablon a česká diagnostika chyb.

---

## 3. WP2 — Lokální editor datasetů a kompetence vyučujících

### Architektura a datové invarianty
- **Serverový koncept (`src/campusflow/http_backend/editor.py`):** uložen v soukromém adresáři `state/editor-drafts/<draft_id>/draft.json` s plnou perzistencí přes restart. Všechny editační endpointy vyžadují roli `decision_maker` (`403 ROLE_FORBIDDEN` pro `operator` i `observer`).
- **Oddělení skutečných přiřazení a kompetencí:**
  - `Teacher.course_ids` v `teachers.json` zůstává přesným kanonickým inverzním indexem `Course.teacher_id` bez jakýchkoli cizích klíčů ve striktním formátu `campusflowai/1.0`.
  - Kandidátní kompetence („Může vyučovat“) jsou uloženy v typovaném lokálním souboru `state/competencies/<fingerprint>.json` (`campusflow-competencies/1.0`) a exportovatelné přes `GET /api/v1/datasets/{snapshot_id}/competencies`.
  - Při výslovném přeřazení předmětu na jiného vyučujícího backend vyžaduje kompetenci cílového vyučujícího (`422 TEACHER_COMPETENCY_REQUIRED`), nebo její explicitní zápis (`declare_competency: true`), přičemž starší zděděná přiřazení zůstávají platná.
- **Bezpečné operace a neměnné revize:**
  - Podporovány atomické dávky (`update_meta`, `add_teacher`, `update_teacher`, `remove_teacher`, `update_course`, `update_section`, `update_room`, `update_student`, `update_group_availability`) s `expected_draft_revision` (`409 STALE_DRAFT_REVISION`) a `request_id` idempotencí (`409 IDEMPOTENCY_CONFLICT`).
  - Odebrání vyučujícího s přiřazenými předměty je blokováno (`422 TEACHER_HAS_ASSIGNED_COURSES`), dokud nejsou všechny jeho předměty explicitně přeřazeny.
  - Ochrana zamčených rezervací `H11` brání zneplatnění zamčené místnosti, slotu nebo zkrácení bloků (`422 LOCKED_EVENT_PROTECTED`).
  - `POST /api/v1/datasets/drafts/{draft_id}/save` přepočítá SHA-256 digisty v `catalog_manifest.json`, bezpečně aktualizuje `provenance.json`, zvaliduje celý nový ZIP kanonickým `importer.validate` + `load`, zaregistruje jej jako nový neměnný snapshot s vyšším číslem revize a novým otiskem. Pro hybridní datasety se původní lokální oprávnění **nikdy** nepřenáší na novou revizi (`authorization_required: true`).
- **Frontend (`ui/src/screens/DatasetEditorScreen.tsx`):** cesta `#/datasets/edit/<snapshot_id>`, záložky *Vyučující*, *Předměty a sekce*, *Učebny*, *Studenti a skupiny*, vizuální mřížka Den × Perioda pro tvrdou nedostupnost, přepínače měkkých preferovaných period, varování před neuloženými změnami a žádné přepisované potvrzovací fráze.

---

## 4. WP3 — Pravdivé statistiky omezení a export

### Přesná definice výpočtu (`src/campusflow/http_backend/statistics.py`)
- **Identita:** svázáno s `statistics_version: "1.0"`, `run_id`, `dataset_fingerprint`, `dataset_revision`, `scope_fingerprint` a `schedule_digest`.
- **Úplnost:** striktně odděluje původní katalog (`original_assigned / original_total`, `original_complete`) od ponechaného rozsahu při vynechání událostí (`retained_assigned / retained_total`, `retained_complete`, `retained_scope_valid`, `deferred_count`).
- **Tvrdé podmínky (`H01–H11`):** vychází přímo z nezávislého kontroloru `validate_schedule(problem, schedule)` s reprodukovatelným počtem vyhodnocených instancí pro každé pravidlo (`H01–H11`). Zaokrouhlovací funkce `truthful_percentage` zaručuje, že při jakémkoli porušení (`violations > 0`) je procento vždy striktně `< 100.0 %` (nejvýše `99.9 %`).
- **Měkké preference:** vyhodnocuje `Teacher.preferred_periods` na finálním rozvrhu (1 naplánovaná událost = 1 instance; prázdné `preferred_periods` = `not_applicable_events`; vynechané/nenaplánované = `not_evaluated_missing`; při 0 vyhodnocených instancích `null` / `N/A`). Výsledek `violated_instances` je na backendu křížově kontrolován proti `planning.measure(problem, schedule)["potential"][3]`.
- **Export a UI:** `Manager.payload()` ukládá `constraint-statistics.json` do exportního ZIPu a přidává zpětně kompatibilní pole `constraint_statistics` do `ResultView`. `ResultScreen.tsx` v horní části zobrazuje přehledné metriky **Tvrdé podmínky**, **Měkké preference**, **Úplnost rozvrhu** a rozbalitelný detail po pravidlech, porušených preferencích a objektivních metrikách.

---

## 5. Zbývající omezení

- Strukturální změny kalendáře, matice přesunů mezi budovami, přidávání/mazání budov a změna vlastnictví agentů nejsou v lokálním editoru povoleny (označeny jako pouze pro čtení s vysvětlením).
- Pro datasets se stovkami studentů zobrazuje editor na záložce skupin hromadnou správu dostupnosti studijních skupin a vzorek prvních 250 studentů (při zachování úplného uložení všech studentů na backendu).
- Lokální extrakce rozsáhlých archivů PDF (113 sylabů) vyžaduje při sekvenčním zpracování lokálním modelem `qwen3.5:9b` desítky minut (podporuje však pauzu, zrušení a zotavení po restartu).
