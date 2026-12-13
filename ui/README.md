# CampusFlowAI Web UI

> **Integrated application notice (Update 1.5):** This directory is the integrated Czech React 19 + TypeScript + Vite frontend of **CampusFlow AI**, connected to the real local FastAPI/SSE backend, OR-Tools CP-SAT hybrid engine (`H68_ACTIVE`), Format Prepper pipeline, Dataset Editor, and constraint statistics.
>
> To install and run the complete application, use the repository root scripts (`PYTHON_BIN=python3.12 bash setup.sh` and `bash start.sh`) documented in the canonical root [README.md](../README.md) and [docs/INSTALLATION.md](../docs/INSTALLATION.md).
>
> For frontend-only unit tests and production builds:
> ```bash
> npm --prefix ui test -- --run
> npm --prefix ui run build
> ```
>
> The section below is preserved as historical/standalone developer documentation for the isolated in-browser mock mode (`?mock=1` in dev mode, never used in the production runtime).

---

## Historical Standalone Reference: UI 1.1 Mock MVP

Web interface for CampusFlowAI, originally built to `CampusFlowAI_UI_SPEC_v1.0.md` (UI 1.0) and extended in **UI 1.1 Mock MVP** with Dashboard, standalone Timetable, History, safe mock Settings, CSV export, ScheduleDiff, manual move proposals, mock Schedule Assistant, light/dark/system themes, and resilient stream/storage lifecycle.

**Status: interactive UI 1.1 prototype running exclusively on top of an in-browser mock backend.** No feature is connected to a real backend, solver (OR-Tools CP-SAT), database, or LLM provider. Zero network inference calls are made.

## Running it

You need Node.js 20 or newer.

```bash
cd ui
npm ci             # install locked dependencies from package-lock.json
npm run dev        # local dev server (default http://127.0.0.1:5173)
npm test           # Vitest suite (7 test files covering AC01–AC11 and UI 1.1 M01–M09)
npm run build      # strict TypeScript type check (tsc --noEmit) and production Vite build
```

Speed up mock run replay with `?mockSpeed=0.2` (default `1`).

## Routes and screens

| Route | Screen | Purpose |
|---|---|---|
| `#/dashboard` (default) | `DashboardScreen` | Active dataset/run summary, validation status, escalation CTA, recent session runs, basic analytics, safe demo data reset |
| `#/datasets` | `ImportScreen` | Upload/demo scenario selector, gates G0–G6, diagnostic report, read-only entity browser (all 10 entity kinds incl. courses, events, buildings, agents, calendar), existing schedule preview |
| `#/planning` | `ConfigScreen` / `MonitorScreen` | Run configuration + full-config G6 preflight + demo scenarios (`quick-valid`, `disconnect-demo`, `timeout-demo`, `failed-demo`), or live monitoring with agents, SVG communication graph, schedule, conflicts, smart-scroll timeline |
| `#/planning/case/:caseId` | `CaseScreen` | Escalation dossier, verified/unverified facts, alternatives diff, backend-gated `allowed_actions`, optimistic concurrency (`expected_board_revision`) |
| `#/timetable` (`#/timetable/:source/:runId`) | `TimetableScreen` | Standalone weekly timetable over existing schedule, active run board, or finished result; 8 views (`all`, `group`, `student` when fixture present, `agent`, `teacher`, `room`, `building`, `course`), combined filters, compact mode (>150 items), `ProposalDrawer`, `AssistantDrawer` |
| `#/result` (`#/result/:runId`) | `ResultScreen` | Verdict & independent validation, `ScheduleDiff`, `AnalyticsPanel`, final schedule, feedback + confirmation, follow-up run preparation, JSON + CSV export |
| `#/history` (`#/history/:runId`) | `HistoryScreen` | Session runs list with filters, read-only historical log viewer (does not detach active run), compatible snapshot comparison via `ScheduleDiff` |
| `#/settings` | `SettingsScreen` | Safe mock provider/model/policy configurator (Ollama, Google AI Studio, OpenRouter, Cloudflare Workers AI, Groq); fake boolean credential toggle only (zero key inputs, zero network calls), default `temperature: 0.01`, cloud/paid opt-in default OFF |

## Demo scenarios

**Import scenarios (`#/datasets`):**
1. Valid dataset without existing schedule (`valid`)
2. Valid dataset with existing schedule and hard locks (`existing`)
3. Existing schedule with conflicting hard locks (`locked-conflict`)
4. Rejected import — unknown room ID (`rejected`)
5. Valid dataset with synthetic student-to-section fixture (`with-students` — enables `Student` view in `Timetable`)

**Run scenarios (`#/planning`):**
- `default`: Original AC04/AC06/AC08 multi-agent scenario (local proposals, conflict, veto, counter-offer, agreement, coalition, arbitration, 5/5 escalation to human)
- `quick-valid`: Fast deterministic path to `VALID_COMPLETE`
- `disconnect-demo`: Simulates a transient stream drop mid-run to verify bounded exponential backoff reconnect (`0.5/1/2/4/8 s`, max 5 attempts) and manual reconnect
- `timeout-demo`: Simulates `TIMEOUT` terminal verdict (distinct from `FAILED` and `STOPPED`)
- `failed-demo`: Simulates `FAILED` terminal run with partial committed board

## Storage and session lifetime

- Demo state is stored in browser `sessionStorage` under versioned keys `cfai.ui`, `cfai.mock`, and `cfai.settings` (theme preference in `cfai.theme`).
- **Session lifetime:** Mock history survives page reloads in the same browser tab, **not** closing the tab or restarting the browser. This is not a durable backend database.
- Corrupted JSON, unsupported versions, or `QuotaExceededError` fall back safely to in-memory operation with a visible warning banner and never call global `storage.clear()`.
- Dashboard offers an explicit **Resetovat demo data** button (with confirmation, blocked during active runs) that removes only `cfai.ui` and `cfai.mock`.

## Structure

```
ui/src/
  api/types.ts                  data model and Api interface (proposed + provisional UI 1.1 mock contract)
  api/index.ts                  single adapter selection point (currently createMockApi)
  api/mock/adapter.ts           in-browser mock backend
  api/mock/fixture.ts           synthetic datasets, mock validator, escalation dossier, 2000-event stress generator
  api/mock/scripts.ts           deterministic replayed run scenarios
  analytics/metrics.ts          pure factual run analytics (0 vs null "nedostupné")
  analytics/graph.ts            pure communication edge extractor from recorded events
  assistant/parser.ts           deterministic Czech mock pattern parser (no LLM, no general NLP)
  diff/scheduleDiff.ts          pure schedule diff engine (unchanged / moved / newly_assigned / unassigned)
  export/csv.ts                 pure RFC-4180 CSV exporter with UTF-8 BOM & formula-injection neutralization
  run/reducer.ts                pure stream event reducer (deduplication, gaps, foreign run)
  settings/model.ts             safe mock provider/model/policy model (zero secrets, zero network)
  utils/storage.ts              safe versioned storage wrapper with memory fallback
  utils/crypto.ts               safeRandomId & safeSha256 (never fabricates SHA-256 without Web Crypto)
  utils/route.ts                safe hash decoding & follow-up mode helper
  theme.ts                      light / dark / system theme persistence
  store.ts                      application store, boot error/retry, stream generation token & backoff reconnect
  components/                   Schedule, ScheduleDiff, AnalyticsPanel, AgentGraph, ProposalDrawer, AssistantDrawer, ErrorBoundary, ui
  screens/                      Dashboard, Import, Config, Monitor, Case, Timetable, Result, History, Settings
  i18n/                         typed Czech locale (src/i18n/cs/)
  styles.css                    design tokens (light + dark WCAG AA contrast) and layout rules
```

## Connecting a real backend (deferred from UI 1.1 Mock MVP)

All backend integration remains intentionally deferred. To connect a real backend later:

1. Agree on the OpenAPI + SSE schema against `ui/src/api/types.ts` (note that `getRunSnapshotWithHistory`, `proposeManualMove`, `parseAssistantQuery`, `RunConfig` demo fields, and `Dataset.students` are **provisional mock contracts**, not confirmed backend schemas).
2. Implement `createHttpApi(baseUrl)` conforming to `Api` and wire it in `ui/src/api/index.ts`.
3. Return `mock: false` from `GET /capabilities` so `DEMO / MOCK` badges and demo scenario selectors disappear.
4. Replace mock `SettingsScreen` persistence/health checks with backend secret storage, SSRF-protected health endpoints, real budget guards, and auth/RBAC according to the deployment model.

## Connected versus mock

| Feature | Status |
|---|---|
| Import, gates G0–G6, diagnostic report | mock (uploaded file contents are not read) |
| Dataset browser & existing schedule preview | mock (synthetic dataset; unavailable fields shown as `nedostupné`) |
| Run config, full-config preflight, demo scenarios | mock |
| Event stream, atomic snapshot+history, backoff reconnect | mock (in-browser timer + `simulateDisconnect`) |
| Pause and resume | not implemented (disabled with explicit explanation) |
| Escalation dossier, human decision, handoff | mock |
| ScheduleDiff, CSV export (BOM + formula neutralization), JSON + SHA-256 manifest | mock data (CSV/diff/SHA-256 logic runs deterministically in browser; SHA-256 omitted outside Secure Context) |
| Manual move proposal (`ProposalDrawer`) | mock (`ACCEPTED_AS_PROPOSAL` / `REJECTED` / `STALE_REVISION`; never mutates board) |
| Schedule Assistant (`AssistantDrawer`) | mock (`MOCK INTERPRETATION` over 4 declared Czech patterns; hard changes -> `NEEDS_NEW_DATASET`, soft -> existing feedback flow) |
| Settings (providers, models, quotas, temperature `0.01`) | mock presentation only (zero real keys, zero network calls) |
| Basic analytics & communication graph | derived strictly from mock snapshot & recorded events; unreported LLM costs/metrics stay `nedostupné` |

## Acceptance scenarios and test suites

| Suite | Scope |
|---|---|
| `src/run/reducer.test.ts` | AC02, AC04, AC05, AC10 (proposals vs commits, dedup/gap/foreign, calendar ordering) |
| `src/api/mock/adapter.test.ts` | AC01–AC11 core mock regression suite |
| `src/utils/storageAndCrypto.test.ts` | M01.1, M01.7 (corrupt JSON, schema version, quota fallback, `safeRandomId`, `safeSha256`) |
| `src/store.test.ts` | M01.2, M02.1, M02.2, M02.3, M02.5 (boot retry, listener cleanup, backoff reconnect, concurrent connect, gap error, demo reset) |
| `src/export/csvAndDiff.test.ts` | M03.1–M03.4 (CSV BOM/MIME/formula injection/draft, ScheduleDiff categories & shared event counting) |
| `src/components/scheduleModel.test.ts` | M04.2, M04.3, M04.5 (views, combined filters, unique proposal keys, 2000-event/30-agent/5000-timeline stress test) |
| `src/api/mock/ui11Scenarios.test.ts` | M01.3, M01.5, M01.6, M02.4, M07, M08, M09 (safe hash decode, follow-up mode, demo scenarios, settings policy, manual proposal, assistant parser, analytics & graph) |
