# CampusFlow AI — Průvodce ověřením v prohlížeči (Update 1.5)

Tento dokument zaznamenává skutečný end-to-end průchod produkčně sestavenou aplikací **CampusFlow AI (Update 1.5)** v reálném prohlížeči **Google Chrome** (rozlišení `1440×960`, doplňková kontrola šířky `1024×900` bez horizontálního přetečení, `0` chyb v konzoli prohlížeče) napojeným na lokální backend a lokální modely **Ollama** (`qwen3.5:9b` pro čerstvou extrakci PDF, `qwen3.5:4b` pro vícekrokové plánování `H68_ACTIVE`, teplota `0.01`, plně lokálně bez externích přenosů).

> **Poznámka k použitým datům:** Pro ověření příjmu rozsáhlých vstupů byly použity dodané archivy `MENDELU_LARGE_syllabi.zip` (113 PDF) a `MENDELU_LARGE_supplementary.zip` (12 rozvrhových tabulek). Pro čerstvou živou LLM extrakci PDF od nuly (bez použití předpřipravených výsledků) byla použita menší koherentní 2-PDF sada (`MOCK-20875.pdf` a `MOCK-122118.pdf`) s 12 vlastními tabulkami. Živé plánování, editor datasetu a ověření statistik proběhly jak na syntetickém datasetu SMALL (`54` událostí, revize 2 → upravená revize 3), tak na autorizovaném hybridním datasetu `MENDELU_LARGE_campusflow_v1.zip` (`268` událostí).

---

## Krok 1 — Přihlášení pomocí lokálního přístupového souboru

Aplikace vyžaduje autentizaci místním přístupovým souborem `decision_maker.token`. Obsah tokenu se nikde nezobrazuje ani neukládá do trvalého úložiště prohlížeče.

![Přihlášení do CampusFlow](screenshots/01-login.png)

Po výběru tokenu se otevře zjednodušená obrazovka **Datasety** zachovávající čisté uživatelské rozhraní z Update 1.4.

![Autentizovaná obrazovka Datasety](screenshots/02-authenticated-datasets.png)

---

## Krok 2 — Příjem LARGE PDF sylabů (113 PDF) a doplňkových tabulek (WP1)

V rozbalitelné sekci **Příprava vlastního datasetu z PDF nebo ukázkových dat** byl nahrán dodaný archiv `MENDELU_LARGE_syllabi.zip`. Backend bezpečně zaindexoval všech **113 PDF dokumentů** a přehledně zobrazil stav všech 12 chybějících rozvrhových tabulek i tři jasné režimy zdroje tabulek (`Vlastní rozvrhové tabulky`, `Vytvořit automaticky`, `Doplnit chybějící tabulky`).

![Příjem 113 PDF sylabů LARGE](screenshots/03-large-syllabi-intake.png)

Následně byl nahrán dodaný archiv `MENDELU_LARGE_supplementary.zip`. Aplikace okamžitě ověřila všech **12 z 12 tabulek**, zobrazila zelené potvrzení, počty řádků (např. `teachers.csv` 36 řádků, `rooms.csv` 40 řádků, `students.csv` 1 000 řádků), velikosti a tlačítka **Náhled** a **Odebrat** pro každou tabulku.

![Nahraný ZIP doplňkových tabulek LARGE](screenshots/04-large-supplementary-zip-uploaded.png)

Kliknutím na **Náhled** u `teachers.csv` se tabulka zobrazila **ihned před zahájením extrakce i před sestavením datasetu** (původní chyba 409 `CURRENT_DATASET_UNAVAILABLE` je odstraněna).

![Okamžitý náhled tabulky teachers.csv](screenshots/05-large-supplementary-preview.png)

Následně bylo ověřeno nahrání neplatného jednotlivého CSV souboru (`teachers.csv` s neplatným slotem `INVALID-SLOT`): backend požadavek odmítl s diagnostikou chyby (soubor, řádek, sloupec) a **všech 12 dříve nahraných platných tabulek zůstalo nedotčených** (viz zachované zelené potvrzení i původní obsah `teachers.csv` níže). Poté bylo ověřeno i jednotlivé nahrání platného `teachers.csv`.

![Zachování platných tabulek po chybném nahrazení CSV](screenshots/06-invalid-csv-diagnostic-preserved.png)

---

## Krok 3 — Čerstvá živá PDF extrakce lokálním modelem Ollama (`qwen3.5:9b`) a sestavení datasetu

Pro ověření kompletního čerstvého extrakčního toku (nikoli znovupoužití předpřipraveného dema) byla nahrána koherentní dvojice sylabů (`MOCK-20875.pdf`, `MOCK-122118.pdf`) spolu s vlastními 12 rozvrhovými tabulkami a spuštěna živá extrakce.

![Probíhající živá extrakce PDF přes Ollama qwen3.5:9b](screenshots/07-fresh-pdf-extraction-running.png)

Živá extrakce modelem `ollama · qwen3.5:9b` (teplota `0.01`) proběhla za **87 sekund** a oba dokumenty prošly validací (`2/2 zpracováno · 2 hotovo · 0 chyb`). Uživatel si může přímo v rozhraní zobrazit zdrojová zjištění a důkazy extrakce (`course_draft/1.0`) i uložit případné strukturované opravy.

![Kontrola čerstvé extrakce dokumentu #1](screenshots/08-fresh-pdf-extraction-review.png)

Po kliknutí na **Vytvořit a ověřit dataset** byl sestaven nový platný balíček `campusflowai/1.0` (otisk `f8ecbbed8c59...`), ověřen nezávislým řešitelem jako **Řešitelné (`FEASIBLE`, `independent_checker: true`)**, všech 12 tabulek bylo označeno jako `dodáno uživatelem` a dataset byl importován tlačítkem **Použít pro plánování**.

![Sestavený a ověřený dataset z čerstvé extrakce](screenshots/09-fresh-dataset-built-and-imported.png)

---

## Krok 4 — Základní běh SMALL (`54/54`) před úpravou

Pro srovnání a ověření neměnnosti historických běhů byl importován syntetický dataset `DEMO:SEED42:MATCHED` (revize 2, `54` událostí, `7` vyučujících) a proběhl živý běh `H68_ACTIVE` s `qwen3.5:4b` (běh `174972cedabe...`). Výsledek: **Platný úplný rozvrh `54/54`**, **Tvrdé podmínky `100,0 %` (`0` porušení)**, **Měkké preference `37,0 %` (`20/54` splněno)**, 5/5 vlastníků pokryto rozhodnutími LLM.

![Základní výsledek SMALL revize 2 (54/54)](screenshots/10-small-baseline-result.png)

---

## Krok 5 — Lokální editor datasetu, kompetence vyučujících a uložení nové neměnné revize (WP2)

Z obrazovky **Datasety** bylo kliknuto na **Upravit dataset**. Otevřel se lokální editor nad serverově uloženým konceptem (`revize 2 → 3`).

V záložce **Vyučující** byl přidán nový vyučující **`T-U15-NEW`**, byla mu přiřazena kandidátní kompetence **„Může vyučovat“** k předmětu *Základy obrábění dřeva I* (při zachování `0` skutečných přiřazení „Vyučuje“), byla nastavena tvrdá časová nedostupnost (Pondělí P0) v přehledné mřížce Den × Perioda a měkké preferované periody (`P1`, `P2`).

![Editor datasetu — nový vyučující, oddělené kompetence a časová dostupnost](screenshots/11-editor-teachers-and-competencies.png)

V záložce **Předměty a sekce** byl předmět *Základy obrábění dřeva I* přeřazen na způsobilého vyučujícího `T-U15-NEW (kompetentní)` (s kontrolou kompetence a zachováním `distinct_days` i povolených učeben sekce). V záložce **Učebny** byla navíc navýšena kapacita učebny `R:L201` o 2 místa.

![Editor datasetu — přeřazení předmětu na kompetentního vyučujícího a povolené učebny](screenshots/12-editor-course-and-room-constraints.png)

Při pokusu o odebrání vyučujícího `T-0001`, který má stále přiřazené předměty (`Vyučuje` vs. `Kompetence`), editor zablokuje tiché smazání a vyžaduje výslovné přeřazení každého přiřazeného předmětu na jiného vyučujícího.

![Editor datasetu — oddělení „Vyučuje“ a „Kompetence“ při kontrole odebrání vyučujícího](screenshots/13-editor-safe-teacher-removal-warning.png)

Po pojmenování nové revize a kliknutí na **Uložit novou revizi** (bez povinného přepisování potvrzovacích frází) vznikl nový kanonicky ověřený neměnný snapshot **revize #3** s novým otiskem `54cb79d4220d976f22f7fac32f87c1b86f305831fe5500025c51be80bbca870e`, s tlačítky pro okamžité použití pro plánování, stažení ZIPu nové revize i stažení lokálního souboru kompetencí JSON.

![Uložená nová neměnná revize #3](screenshots/14-editor-saved-new-revision.png)

Po kliknutí na **Použít novou revizi pro plánování** je na obrazovce **Datasety** aktivní revize 3 s `8` vyučujícími a tlačítkem **Upravit dataset**.

![Aktivní upravená revize 3 v části Datasety](screenshots/14b-active-edited-dataset.png)

---

## Krok 6 — Nastavení modelů Ollama

Na obrazovce **Nastavení** byly ověřeny dostupné lokální modely Ollama (`6 modelů`: `deepseek-r1:8b`, `qwen3-embedding:8b`, `qwen3.5:4b`, `qwen3.5:9b`, `qwen3:4b`, `sem3-qwen3:4b`), zvolen hlavní model `qwen3.5:4b` a konfigurace byla uložena (`revize 1`).

![Nastavení lokálních modelů Ollama](screenshots/15-settings-ollama-models.png)

---

## Krok 7 — Živé plánování upravené revize 3 (`H68_ACTIVE`, `qwen3.5:4b`)

V části **Plánování** byl spuštěn nový běh nad upraveným datasetem `SMALL Demo — revize 3 (upraveno v editoru 1.5)` (`54` událostí, `13` učeben, `8` vyučujících).

![Spuštění živého plánování upravené revize 3](screenshots/16-live-scheduling-edited-revision.png)

---

## Krok 8 — Výsledek, statistiky splnění podmínek, rozvrh a export (WP3)

Běh `88190d9dd2e8499993330b6dcb6deb41` skončil stavem **Platný úplný rozvrh (`54/54`)**. V horní části obrazovky **Výsledek** jsou zřetelně zobrazeny tři klíčové statistiky:

- **Tvrdé podmínky:** `100,0 %` (`0 porušení`) — nezávislá kontrola `H01–H11`
- **Měkké preference:** `29,6 %` (`16/54 splněno`, `Porušeno: 38`) — vyhodnoceno z `Teacher.preferred_periods` na výsledném rozvrhu
- **Úplnost rozvrhu:** `54/54 (100,0 %)`

![Statistiky splnění podmínek ve výsledku upravené revize 3](screenshots/17-result-constraint-statistics.png)

Po rozbalení podrobností se zobrazí kompletní tabulka pravidel **`H01–H11`** s vyhodnocenými instancemi a procentem plnění (včetně `N/A` pro `H11`, kde nejsou zamčené události), tabulka **porušených měkkých preferencí vyučujících** (včetně nového vyučujícího `T8 (T-U15-NEW)` u předmětu *Základy obrábění dřeva I*, umístěného v pátek P0 mimo preferované `P1, P2`, při plném respektování jeho tvrdé nedostupnosti v pondělí P0!) a objektivní metriky kvality s jednotkami (`Prostoje studentů: 36 450 min`, `Prostoje vyučujících: 2 535 min`, `Přesuny: 0 min`, `Nevyužitá místa: 2 110 míst`).

![Rozbalený detail statistik H01–H11 a porušených preferencí](screenshots/18-result-statistics-drilldown.png)

Výsledný týdenní rozvrh zobrazuje všech `54/54` událostí včetně předmětu *Základy obrábění dřeva I* u vyučujícího `T8` v pátek `8:00–9:15`, místnost `R:M106`. Exportní ZIP (`4 259 B`, SHA-256 `6675fa36...`, shoda s hlavičkou `X-Content-SHA256`) byl stažen a ověřen — obsahuje `constraint-statistics.json`, jehož hodnoty přesně odpovídají UI i `planning.measure()`.

![Výsledný rozvrh upravené revize 3](screenshots/19-timetable-edited-revision.png)

---

## Krok 9 — Živý běh autorizovaného LARGE datasetu (`268/268`) a neměnnost historie

Nakonec byl importován dodaný hybridní dataset `MENDELU_LARGE_campusflow_v1.zip` (`268` událostí, `36` vyučujících, `40` učeben, `1 000` studentů) a lokálně autorizován rozhodovatelem.

![Lokálně autorizovaný hybridní dataset MENDELU LARGE](screenshots/20-large-authorized.png)

Živý běh `H68_ACTIVE` (`90002d9d257a4557a64532030a182e48`) s modelem `qwen3.5:4b` dokončil celý rozvrh v plném rozsahu:
- **Úplnost rozvrhu:** `268/268 (100,0 %)` — platný úplný rozvrh (`DONE`)
- **Tvrdé podmínky:** `100,0 %` (`0 porušení` v nezávislé kontrole `H01–H11`)
- **Měkké preference:** `51,5 %` (`138/268 splněno`, `130` porušeno, 100 % shoda s `planning.measure()[3]`)
- **Aktivita LLM:** `20` rozhodnutí lokálního modelu (`19/19` způsobilých vlastníků pokryto), `5` automatických náhradních umístění, `24` kroků optimalizace kvality, `0` fallback kroků.
- **Exportní ZIP:** `11 137 B`, SHA-256 `e0361732787d7bbc6315d3f8527cba2f801d703e6c5b6f59745d3e48985e200c`, obsahuje ověřený `constraint-statistics.json`.

![Výsledek a statistiky živého běhu MENDELU LARGE (268/268)](screenshots/21-large-result-statistics.png)

V části **Historie** zůstaly zachovány všechny tři běhy včetně původního běhu SMALL revize 2 (`174972cedabe...`), jehož otisk rozvrhu (`58abeb703736...`) se po všech úpravách i po restartu serveru nijak nezměnil.

![Historie běhů potvrzující neměnnost předchozích výsledků](screenshots/22-history-immutability.png)

---

## Zjištěná omezení a poctivé poznámky

- Čerstvá extrakce všech 113 PDF sylabů v `MENDELU_LARGE_syllabi.zip` by při ~43 s na dokument lokálním modelem `qwen3.5:9b` trvala zhruba 80 minut; proto byl v průchodu ověřen jak příjem všech 113 PDF + 12 tabulek LARGE, tak kompletní čerstvá LLM extrakce koherentní 2-PDF sady.
- Všechny měkké preference v kanonickém formátu `campusflowai/1.0` představují `Teacher.preferred_periods` napříč dny; podrobnější denní preference nebo studentské preference nejsou součástí kontraktu v1 a aplikace je proto poctivě nevykazuje ani nevymýšlí.
- Strukturální pole datasetu (`format_version`, `dataset_id`, `data_kind`, časová mřížka kalendáře, matice přesunů mezi budovami, vlastnictví agentů) zůstávají v lokálním editoru pouze pro čtení, aby nemohlo dojít k porušení integrity formátu či nechtěnému přepsání klasifikace hybridních dat.
