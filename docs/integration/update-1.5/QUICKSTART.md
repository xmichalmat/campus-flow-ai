# CampusFlow AI — Rychlý průvodce (Update 1.5)

## 1. Požadavky a spuštění

1. Ujistěte se, že běží lokální **Ollama** (`http://127.0.0.1:11434`) s nainstalovanými lokálními modely (`qwen3.5:4b` pro plánování, `qwen3.5:9b` pro extrakci PDF):
   ```bash
   ollama list
   ```
2. Sestavte frontend (pokud jste právě přepli na větev `update/1.5-dataset-editor`):
   ```bash
   npm --prefix ui run build
   ```
3. Spusťte aplikaci:
   ```bash
   bash start.sh
   ```
   *(Pokud na stroji již běží jiná instance na výchozích portech, použijte volné porty a `CAMPUSFLOW_BYPASS_LOCK=1`, např. `CAMPUSFLOW_BACKEND_PORT=18151 CAMPUSFLOW_FRONTEND_PORT=15251 CAMPUSFLOW_STATE=/tmp/cf-state CAMPUSFLOW_BYPASS_LOCK=1 bash start.sh`.)*
4. Otevřete vypsanou adresu v prohlížeči a přihlaste se místním přístupovým souborem `decision_maker.token`.

---

## 2. Příprava datasetu z PDF a vlastních rozvrhových tabulek (WP1)

1. V sekci **Datasety** rozbalte **Příprava vlastního datasetu z PDF nebo ukázkových dat**.
2. Nahrajte sylaby PDF (jednotlivě nebo jako ZIP).
3. V části **Rozvrhové tabulky** zvolte režim:
   - **Vlastní rozvrhové tabulky** — nahrajte ZIP (soubory v kořeni nebo v jedné složce) nebo libovolný počet jednotlivých souborů CSV/JSON; každá nahraná tabulka má okamžitý **Náhled** i tlačítko **Odebrat**. Při chybném souboru zůstanou dříve nahrané platné tabulky zachovány.
   - **Vytvořit automaticky** — vygeneruje všech 12 tabulek ze zvoleného profilu (vyžaduje potvrzení simulace).
   - **Doplnit chybějící tabulky** — zachová nahrané vlastní tabulky a doplní jen zbývající.
4. Spusťte **Spustit živou extrakci**, zkontrolujte extrahované záznamy a klikněte na **Vytvořit a ověřit dataset** → **Použít pro plánování**.

---

## 3. Lokální úprava datasetu a kompetencí vyučujících (WP2)

1. U aktivního datasetu v sekci **Datasety** klikněte na **Upravit dataset** (vyžaduje roli `decision_maker`).
2. Upravujte v přehledných záložkách:
   - **Vyučující:** přidání/odebrání vyučujícího, oddělená evidence skutečných přiřazení (**Vyučuje**) vs. kandidátních kompetencí (**Může vyučovat**), klikací mřížka tvrdé nedostupnosti (**Den × Perioda**) a přepínače měkkých preferovaných period.
   - **Předměty a sekce:** přeřazení vyučujícího (s kontrolou kompetence), `distinct_days`, `blocks_per_section` a povolené učebny sekcí.
   - **Učebny:** kapacita, typ, vybavení a časová nedostupnost.
   - **Studenti a skupiny:** dostupnost studijních skupin a přehled neměnných strukturálních polí.
3. Klikněte na **Uložit novou revizi**. Vznikne nový kanonicky ověřený neměnný snapshot (původní revize ani předchozí běhy se nemění; u hybridních dat vyžaduje nová revize samostatné lokální oprávnění).

---

## 4. Statistiky omezení a export (WP3)

Po dokončení plánování otevřete obrazovku **Výsledek**:
- Nahoře vidíte přehledné metriky **Tvrdé podmínky** (`H01–H11`), **Měkké preference** (`Teacher.preferred_periods`) a **Úplnost rozvrhu** (včetně oddělení původního a upraveného rozsahu při vynechání událostí).
- Rozbalením **Podrobnosti statistik** zobrazíte tabulku po pravidlech `H01–H11`, seznam porušených preferencí vyučujících a objektivní metriky kvality.
- Tlačítko **Stáhnout export (ZIP)** uloží kompletní archiv výsledku včetně souboru `constraint-statistics.json`.

---

## 5. Spuštění ověřovacích testů

```bash
.venv/bin/pytest -q tests/
(cd components/campusflow-data-prep && .venv/bin/pytest -q tests/)
npm --prefix ui test -- --run
npm --prefix ui run build
```
