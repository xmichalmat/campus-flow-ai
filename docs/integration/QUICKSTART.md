# Spuštění CampusFlow AI (Rychlý průvodce — Update 1.5)

> **Hlavní dokumentace:** Kompletní anglická dokumentace, podrobná instalace a řešení problémů jsou v kořenovém [README.md](../../README.md), [docs/INSTALLATION.md](../INSTALLATION.md) a [docs/TROUBLESHOOTING.md](../TROUBLESHOOTING.md). Pro ilustrovaný průchod aplikací Update 1.5 viz [docs/integration/update-1.5/WALKTHROUGH.md](update-1.5/WALKTHROUGH.md).

## 1. Požadavky a instalace

Potřebujete Git, **Python 3.12+**, **Node.js 22+**, `npm`, `curl` a běžící lokální **Ollama** (`http://127.0.0.1:11434`).
Pro běžné plánování stačí model `qwen3.5:4b`. Model `qwen3.5:9b` je volitelný a vyžaduje se pouze pro čerstvou extrakci PDF sylabů.

```bash
# 1. Stažení lokálního plánovacího modelu (jednorázově)
ollama pull qwen3.5:4b
ollama list

# 2. Instalace prostředí (.venv, Format Prepper .venv) a build UI (jednorázově nebo po aktualizaci kódu)
PYTHON_BIN=python3.12 bash setup.sh

# 3. Spuštění aplikace (při každém spuštění)
bash start.sh
```

## 2. Přihlášení a první plánování

1. Otevřete adresu vypsanou skriptem `start.sh` (výchozí `http://127.0.0.1:5173`).
2. V obrazovce **Přihlášení do CampusFlow** vyberte soubor `.local/app/decision_maker.token` (na macOS zobrazíte skrytou složku `.local` zkratkou **`Cmd + Shift + .`**). Token se drží pouze v paměti prohlížeče; po obnově stránky jej vyberte znovu.
3. V sekci **Datasety** klikněte na **Vybrat ZIP** a nahrajte normalizovaný dataset **bez rozbalování**:
   - **Hlavní demonstrační dataset (v kořeni repozitáře):** `MENDELU_LARGE_campusflow_v1.zip` (268 událostí) — po importu potvrďte tlačítkem **Povolit lokální zpracování** (lokální souhlas na 24 hodin, nepovoluje externí cloud).
   - **Menší syntetický demo dataset:** `components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip` (54 událostí, bez nutnosti lokálního hybridního souhlasu).
   - Volitelně lze dataset upravit v **Datasety → Upravit dataset** (nová neměnná revize) nebo připravit vlastní dataset z PDF a 12 tabulek v rozbalitelné sekci přípravy dat.
4. V sekci **Nastavení** ověřte nalezené lokální modely Ollama, vyberte `qwen3.5:4b` jako **Hlavní model pro plánování** a klikněte na **Uložit nastavení**.
5. V sekci **Plánování** potvrďte stav **Připraveno ke spuštění** a klikněte na **Spustit plánování**.
6. Po dokončení zkontrolujte obrazovku **Výsledek** (**Tvrdé podmínky** `H01–H11`, **Měkké preference**, **Úplnost rozvrhu** a rozbalitelné **Podrobnosti statistik**), prohlédněte týdenní mřížku v **Rozvrh** a klikněte na **Stáhnout export (ZIP)** (obsahuje i `constraint-statistics.json`).

## 3. Ukončení a vlastní porty

Aplikaci ukončete zkratkou **`Ctrl-C`** v terminálu. Stav, importované datasety, revize, nastavení modelů a historie běhů zůstanou zachovány v `.local/app/`. Pro vlastní porty nebo druhou izolovanou instanci viz [docs/INSTALLATION.md](../INSTALLATION.md#5-running-on-custom-ports-or-a-second-isolated-instance).
