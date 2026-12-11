# CampusFlowAI UI

Web interface for CampusFlowAI, built to `CampusFlowAI_UI_SPEC_v1.0.md` (UI 1.0). It covers the whole flow: dataset import, run configuration, monitoring, human decision, result, feedback and export.

**Status: working UI prototype on top of a mock backend.** No feature is connected to the real backend yet. What it takes to connect one is described below.

## Running it

You need Node.js 20 or newer.

```bash
cd ui
npm install
npm run dev        # dev server, Vite prints the address (default http://localhost:5173)
npm test           # tests (Vitest)
npm run build      # type check and production build into dist/
```

The mock run scenario takes about 40 seconds. Speed it up with a URL parameter: `http://localhost:5173/?mockSpeed=0.2`.

## Walking through the demo

The interface is in Czech; the labels below are quoted as they appear on screen.

1. **Datasety** (datasets): pick the mock backend response and click "Načíst ukázkový dataset". Four scenarios are available: a valid dataset, a dataset with an existing schedule and hard locks, conflicting hard locks, and a rejected import.
2. **Plánování** (planning): choose a mode and start the run. A multi-agent `fresh` run goes through local proposals, a conflict, a veto, a counter-offer, an agreement, a coalition and arbitration, and ends with an escalation to a human.
3. **Case detail**: "Případ čeká na rozhodnutí" appears in the top bar. Approving alternative `alt-1` leads to a valid complete schedule. `alt-2` fails verification. "Požádat o novou alternativu" stores a handoff and the run ends incomplete.
4. **Výsledek** (result): validation, schedule, feedback, follow-up run and file export.

The mock backend keeps its state in `sessionStorage`, so it survives a page reload. A new browser window starts clean.

## Structure

```
ui/src/
  api/types.ts          data model and the Api interface (proposed integration contract, spec §10)
  api/index.ts          the only place where the adapter is chosen
  api/mock/adapter.ts   in-browser mock backend
  api/mock/fixture.ts   synthetic dataset, mock validator, escalation dossier
  api/mock/scripts.ts   replayed run scenarios (event templates)
  run/reducer.ts        applies a stream event to a snapshot (deduplication, gaps, foreign run)
  store.ts              application state, stream connection, recovery after reload
  i18n/index.ts         active locale `t`, formatting helpers, labels for backend codes
  i18n/cs/              Czech locale, one namespace file per screen or shared area
  components/           Schedule (shared weekly grid), small UI building blocks
  screens/              Import, Config, Monitor, Case, Result
  styles.css            design tokens and styles
```

## Language and translations

Code, comments and this README are in English. The interface is Czech, as the specification requires.

No user-facing text lives in the components. Every string is in `src/i18n/cs/`, grouped by screen (`datasets`, `config`, `monitor`, `schedule`, `caseDetail`, `result`) and shared area (`app`, `common`, `timeline`, `codes`). Components read it through the typed object `t`, for example `t.monitor.run.stop`. Strings with variables are functions, for example `t.timeline.attempt(used, limit)`.

To add a language, copy `src/i18n/cs/` to a new folder, translate the values, type the result as `Locale` and select it in `src/i18n/index.ts`. TypeScript reports every missing or misspelled key. No i18n library is used because the app ships one language; a library such as `react-i18next` becomes worth it once the language has to be switched at runtime.

Backend codes (statuses, phases, rule types) are translated in `codes.ts`. An unknown code is shown exactly as the backend sent it. Texts returned by the mock backend (sample dataset names, dossier arguments, messages) are Czech sample content, not UI strings.

## Visual identity

The palette follows Mendel University in Brno: the university green `#79be15` as the brand colour with dark text on it, a darker green of the same hue for links, focus and active states, and neutral greys. All colours are CSS custom properties at the top of `src/styles.css`. The interface is light only. Every state is shown with an icon and text, never by colour alone.

## Connecting the real backend

The components are not rewritten. It is enough to:

1. Write an implementation of the `Api` interface from [src/api/types.ts](src/api/types.ts), for example `createHttpApi(baseUrl)` over REST and SSE or WebSocket. Each method has the path proposed in spec §10 in its comment.
2. Use it in [src/api/index.ts](src/api/index.ts) instead of `createMockApi`.
3. Return `mock: false` from `getCapabilities()`. The DEMO / MOCK badge and the mock scenario picker then disappear.

`src/api/types.ts` is a **proposed** schema, not an agreed contract. Go through it with the backend before connecting. Compared with the table in spec §10 it adds four operations the UI needs:

| Operation | Why |
|---|---|
| `checkRun(snapshot_id, config)` | gate G6 and blocking issues before the run starts (spec §4) |
| `listRuns()` | choosing an earlier result; the previous result is kept (spec §8.3) |
| `listFeedback(run_id)` | the feedback list with its statuses (spec §8.2) |
| `confirmFeedback(run_id, feedback_id)` | explicit approval of a feedback interpretation (spec §8.2) |

The stream event types (`PROPOSAL_PUBLISHED`, `TRANSACTION_COMMITTED`, `OFFER_REJECTED` and others) and their payloads are a proposal as well. Their full list is the `switch` in [src/run/reducer.ts](src/run/reducer.ts). The UI only shows an unknown event type on the timeline.

## Connected versus mock

| Feature | Status |
|---|---|
| Import, validation gates G0-G6, diagnostic report | mock (the mock does not read the uploaded file) |
| Dataset overview and data browsing | mock (synthetic dataset) |
| Mode preflight, starting a run | mock |
| Event stream, snapshot, recovery after reload | mock (a timer in the browser) |
| Stopping a run | mock |
| Pause and resume | P1, not implemented: there is no control, the monitor only states that the runtime does not support it |
| Escalation dossier, human decision, handoff | mock |
| Feedback and its interpretation | mock (the mock does not evaluate soft preferences, they end as `NOT_APPLIED`) |
| Result, validation, file export | mock (the SHA-256 hash is really computed over the mock data) |
| LLM metrics, tokens, latency, remaining budget, soft objectives | not provided by the backend, the UI shows "nedostupné" (unavailable) |

## Assumptions and open dependencies

- **The data contract `CampusFlowAI_DATASET_FORMAT_v1.0.md` was not available during development.** The mock dataset is therefore not the reference fixture from its §12, only synthetic data. The `Dataset` shape in `types.ts` is an estimate of what the UI needs.
- **Rule codes H01-H11 are illustrative in the mock** (`RULE` in `fixture.ts`). The UI spec only implies H11 = hard lock. The UI just displays the rule code and holds no mapping of its own.
- One event takes one period in the mock. A multi-block event will need a change in the grid.
- Transfer collisions between buildings: the UI can show available and required minutes (`ConflictCase.transfer`), the mock does not generate such a conflict.
- A decision is accepted only while the run waits for it. A stopped or finished run offers no actions; continuing needs a follow-up run.
- The run-level solver status comes only from a `SOLVER_RESULT` without `scope_event_ids`. A scoped result is partial and is shown on the timeline only.
- `Capabilities` carries modes, planners, commands and the time budget. Models, profiles and schemas from the spec §10 table are still to be agreed with the backend.
- The timeline does not show raw event payloads. A redacted detail of solver requests (spec §5.3, P1) needs a list of safe payload keys agreed with the backend first.
- One operator and one active run per session. Authentication, roles and concurrent interventions belong to the backend.
- Monitoring filters and tabs are not in the URL. The URL holds the screen and the open case.

## Acceptance scenarios

All scenarios are verified against the mock backend only. Full integration as defined by the specification requires them to pass with the real backend.

| ID | Where it is verified |
|---|---|
| AC01 | test `adapter.test.ts` (one rejection cause: unknown room ID), manually on the datasets screen. A bad hash and an unknown file have no mock scenario |
| AC02 | tests `reducer.test.ts` (period order, breaks) and `adapter.test.ts` (shared event counted once). The mock calendar has 6 days, non-contiguous period IDs and breaks |
| AC03 | test `adapter.test.ts`, manually in planning with the lock scenarios |
| AC04 | tests `reducer.test.ts` and `adapter.test.ts`, manually in monitoring |
| AC05 | test `reducer.test.ts`, page reload during a run |
| AC06 | test `adapter.test.ts`, manually on the case screen |
| AC07 | test `adapter.test.ts`, manually in the result |
| AC08 | test `adapter.test.ts` |
| AC09 | test `adapter.test.ts`, manual export |
| AC10 | manually: DEMO / MOCK badge in the top bar and on the timeline, unavailable actions disabled with a reason, "nedostupné" metrics. Test `reducer.test.ts` (an unreported counter stays unavailable) |
| AC11 | test `adapter.test.ts` (a stopped run takes no late decision), manually stopping a run |
