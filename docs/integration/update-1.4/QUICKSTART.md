# CampusFlow AI Update 1.4 — Rychlý návod ke spuštění a nasazení

## 1. Spuštění izolované zkušební instance (bez zásahu do běžící aplikace na `:8000` / `:5173`)

```bash
cd /Users/xmatonoh/campus-flow-ai
git status   # ověřte větev update/1.4-simple-ux

# Vytvoření konfiguračního souboru pro vlastní volné porty
cat > /tmp/campusflow-u14-test.toml <<'EOF'
origins = ["http://127.0.0.1:15241", "http://localhost:15241"]

[models]
default = "qwen3.5:4b"
QUALITY_STRATEGY = "qwen3.5:4b"
PREFERENCE = "qwen3.5:4b"
PEER = "qwen3.5:4b"
EOF

# Spuštění izolované instance (nezastavuje stávající server na :5173)
CAMPUSFLOW_BYPASS_LOCK=1 \
CAMPUSFLOW_BACKEND_PORT=18141 \
CAMPUSFLOW_FRONTEND_PORT=15241 \
CAMPUSFLOW_STATE=/tmp/campusflow-u14-state \
CAMPUSFLOW_CONFIG=/tmp/campusflow-u14-test.toml \
bash start.sh
```

Po spuštění otevřete vytištěnou adresu `http://127.0.0.1:15241/#/datasets` a přihlaste se místním souborem `/tmp/campusflow-u14-state/decision_maker.token`.

## 2. Bezpečné nasazení do hlavní větve `main`

Až zastavíte případný stávající server běžící z `main` (`:8000` / `:5173`):

```bash
cd /Users/xmatonoh/campus-flow-ai
git checkout main
git merge --ff-only update/1.4-simple-ux
bash setup.sh
bash start.sh
```

- Nové plánování nad `MENDELU_LARGE_campusflow_v1.zip` automaticky použije novou fázi `LAST_CHANCE_SEARCH` a výchozí rozpočet `96` operací.
- Starší běhy z Update 1.3 zůstávají přístupné v Historii pouze pro čtení (`LEGACY_READ_SOURCES`).

## 3. Spuštění ověřovacích testů

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider -q -rs tests
(cd components/campusflow-data-prep && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" .venv/bin/python -P -m pytest -p no:cacheprovider -q)
npm --prefix ui test
npm --prefix ui run build
```
