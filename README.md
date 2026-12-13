# CampusFlow AI engine and local HTTP backend

Single-machine local research simulation; not an institutional production service. H68_ACTIVE combines CP-SAT with local LLM-driven planning, validation, checkpointing and human handoff. See [API guide](docs/backend/API.md), [route map](docs/backend/ROUTE-MAP.md), [UI integration](docs/backend/UI-INTEGRATION.md), [dataset format](docs/CampusFlowAI_DATASET_FORMAT_v1.0.md), and [packaging report](PACKAGING.md).

## Installation and launch

Requires Python 3.12 and Ollama with `qwen3.5:4b` for live hybrid scheduling. Install and start Ollama separately and pull that model. From this directory:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock.txt -r integration/backend/requirements.txt
.venv/bin/python -m pip install --no-deps .
ollama list
.venv/bin/python -m campusflow.http_backend init --state .local/backend
.venv/bin/python -m campusflow.http_backend serve --state .local/backend --port 8000 --config integration/backend/config.example.toml
```

The initialization creates local tokens and a checkpoint key; protect that directory. API binds loopback and has one worker. Readiness reports missing models; live inference is required for genuine hybrid participation. Modify the safe example TOML locally to configure roles. This package excludes institutional datasets and their host grants; `--mendelu-grant` requires separately authorized original files. `experimental/phase6.4/demo` is a synthetic fixture; the generator is `campusflow.phase6_4.synthetic`. The smoke driver requires a running Ollama model and creates `report-evidence-backend-integration/` before use; it writes private results there and in its state directory. See the API guide for limitations and authenticated requests.
