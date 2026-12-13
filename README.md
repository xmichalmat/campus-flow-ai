# CampusFlow AI

Lokální demonstrační aplikace pro přípravu výukových dat a hybridní tvorbu rozvrhu.
`ui/` obsahuje české rozhraní, `src/campusflow/` plánovací engine H68_ACTIVE a HTTP backend
a `components/campusflow-data-prep/` samostatné CLI pro přípravu dat. Plánování kombinuje
strategie místního modelu, CP-SAT, kontrolu souhlasu vlastníků a nezávislou validaci rozvrhu.

```sh
bash setup.sh
bash start.sh
```

[Instalace, vlastní sylaby a konfigurace modelů](docs/integration/update-1.1/QUICKSTART.md) ·
[HTTP API](docs/backend/API.md) · [Datový formát](docs/CampusFlowAI_DATASET_FORMAT_v1.0.md) ·
[Zpráva o integraci](docs/integration/INTEGRATION-REPORT.md)

Demo používá syntetická data. Živý backend poslouchá pouze na loopbacku. Podklady pro
přípravu, výpočet a validaci zůstávají na tomto počítači.
