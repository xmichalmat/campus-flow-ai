# CampusFlow local HTTP API v1

The service runs one Phase 6.8 H68_ACTIVE workload at a time on `127.0.0.1:8000`. It uses local Ollama at `127.0.0.1:11434`, initially with `qwen3.5:4b`. Provider model assignments are host settings. Live requests ask for temperature 0.01. The service uses the dedicated dependency pins in [requirements.txt](../../integration/backend/requirements.txt).

## Launch on macOS

Run from the repository root with Python 3.12 and an existing Ollama installation containing `qwen3.5:4b`.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock.txt -r integration/backend/requirements.txt
ollama list
lsof -nP -iTCP:8000 -sTCP:LISTEN
PYTHONPATH=src .venv/bin/python -m campusflow.http_backend init --state .local/backend
PYTHONPATH=src .venv/bin/python -m campusflow.http_backend serve --state .local/backend --port 8000 --config integration/backend/config.example.toml
```

Use the existing environment if the dependencies are already installed. An empty `lsof` result means the port is free. Start Ollama through the application or `ollama serve` if it is stopped. Health is at `http://127.0.0.1:8000/api/v1/health`, readiness at `/api/v1/ready` and the [OpenAPI document](openapi.json) at `/api/v1/openapi.json`. Readiness returns 503 while required models are unavailable or the persisted catalog store is degraded. Stop the foreground server with Ctrl+C. A shell supervising its own process can send SIGTERM to that PID. Restart with the same state directory, model settings and authorization.

The restricted `--mendelu-grant` startup flag activates the pre-existing local research grant for the exact prepared C01, C02 and C04 fingerprints. It requires the matching original archive and verified prepared catalogs on the host. A changed snapshot requires separate host authorization. The upload cannot issue a grant. For an eligible planning run, the operator explicitly sets `local_simulation: true`. Display the notice returned by the API in that mode.

> Lokální výzkumná simulace — souhlasy agentů jsou simulovány podle experimentální politiky. Výsledný rozvrh nepředstavuje schválený univerzitní rozvrh.

## Local credentials and permissions

`init` provisions private role tokens and a persistent checkpoint HMAC key. The host can share the appropriate role token with an authorized local operator through its normal secure channel. The UI can request it for the current page session and hold it in memory. Add `Authorization: Bearer <token>` to an authenticated request. Keep tokens out of URLs, logs, local/session storage, source, and built frontend assets. The service uses no browser cookies or cross-origin credentials. Its default browser origins are the exact Vite development origins `http://127.0.0.1:5173` and `http://localhost:5173`. Custom origins must still be explicit loopback origin and port pairs.

| Role | Scope |
| --- | --- |
| `observer` | Read model/catalog summaries, run summaries and sanitized events |
| `operator` | Observer access plus imports, dataset/timetable details, runs, pause/resume/cancel, case details and result downloads |
| `decision_maker` | Operator access plus bounded human decisions and preference preview/approval |

Tokens remain valid until rotated. To rotate a role token, stop the server, move its private `<role>.token` to an approved private location if retention is required, rerun `init`, and restart. Preserve the checkpoint key. Jobs are owned by their authenticated role identity, including reads and idempotent retries. The local service does not provide per-user accounts.

## Main requests

All relative routes use prefix `/api/v1`. The [route map](ROUTE-MAP.md) enumerates UI workflows. Import expects one ZIP as multipart field `file`, up to 16 MiB. A valid import performs strict dataset checks and returns its import ID and immutable fingerprint. The import report can say `REJECTED` with issues on a properly formed request. Acceptance and schedule feasibility are separate. Check G6 for the exact run mode via `POST /datasets/{fingerprint}/check-run`.

The examples use a token supplied privately by the host and a synthetic dataset package. An interactive shell can populate the variable with a hidden input, for example `read -rs CAMPUSFLOW_TOKEN` in zsh.

```sh
BASE=http://127.0.0.1:8000/api/v1
curl --fail "$BASE/health"
curl --fail "$BASE/ready"
curl --fail -H "Authorization: Bearer $CAMPUSFLOW_TOKEN" "$BASE/capabilities"
curl --fail -H "Authorization: Bearer $CAMPUSFLOW_TOKEN" \
  -F 'file=@catalog.zip;type=application/zip' "$BASE/datasets/import"
```

`POST /runs` accepts this body with the actual import fingerprint substituted. Optional limits live under `options` and are defined by OpenAPI. `validate_existing` checks the imported schedule as-is without calling Ollama. `fresh` requires no imported hard locks. `replan` requires an imported schedule and starts H68 scheduling with its immutable assignments preserved.

```json
{
  "request_id": "local-request-001",
  "dataset_fingerprint": "<fingerprint>",
  "mode": "fresh",
  "policy": "H68_ACTIVE",
  "local_simulation": true,
  "options": {"seconds": 180, "operations": 64, "calls": 32}
}
```

Long operations return HTTP 202 and a job receipt. Query `GET /jobs/{job_id}`, and monitor the run via `GET /runs/{run_id}` and `GET /runs/{run_id}/schedule`. The latter reads one authenticated committed snapshot. If it comes back at a different cursor or revision from a separate run GET, refresh rather than mixing their data. While planning, it shows the latest independently gated committed board. Display `assigned` and `total` rather than estimating a percentage of work.

`GET /runs/{id}/events?after=0&limit=100` pages monotonic events. The authenticated SSE endpoint is `GET /runs/{id}/events/stream` and accepts the last processed sequence in `Last-Event-ID` or `after`. The four available streams last at most 30 seconds. Reconnect from the received cursor, or fall back to polling. Cursor scope is one run.

A control body has `request_id`, `expected_seq`, `expected_revision` and `action` of `PAUSE`, `RESUME` or `CANCEL`. Submit to `POST /runs/{id}/commands`. Pause and cancel take effect at a cooperative checkpoint. A 202 receipt confirms acceptance, and the final job state records whether the action took effect. Human case actions `DEFER`, `ABORT` and `RESUME` use the same bounds at `POST /runs/{id}/cases/{case_id}/decision`. A resume uses the existing budget and exact captured models. Case advice cannot authorize protected release.

Request IDs are scoped to authenticated identity and route. An exact retry returns the prior receipt including job ID. A changed payload at the same key returns 409. Refresh on `STALE_RUN_REVISION` before issuing a new request ID. `WORKER_BUSY` means no new workload was accepted. Typical error bodies are `{"code":"LOCAL_MODEL_UNAVAILABLE"}` (503) and `{"code":"ROLE_FORBIDDEN"}` (403). Authentication failures are 401, unknown permitted objects 404, oversized payloads 413, schema or unsupported fields 422 and active connection limits 429.

For soft preferences, POST text to `/runs/{id}/feedback/preview` alongside the revision fields. Inspect the completed job result, including `PREVIEW_READY`, `CLARIFY` or a refusal. A separate POST to `/runs/{id}/feedback/approve` with `proposal_id` and a fresh request ID authorizes the exact preview. A completed approval may link a child run while preserving its parent's original result. `MINIMIZE_GROUP_GAP` is the available preference.

Retrieve the checked result at `GET /runs/{id}/result` and its ZIP at `GET /runs/{id}/export`. Verify `X-Content-SHA256` for the whole ZIP and the result manifest for the schedule. An artifact can contain a partial or invalid result. Display publication only when the independent checker reports valid and complete, and retain the mode and hybrid participation label separately.

## Model settings

`GET /settings/providers` and `GET /settings/models` show installed, supported local models and configured role/owner mappings. Edit the host TOML and restart to apply changes to new workloads. The server verifies model identities when resuming an existing run. Use the revisioned settings endpoint below to update provider profiles and role assignments locally. Trusted transport endpoints remain fixed. A host may opt a specific synthetic conflict into the existing peer path with a fingerprint-keyed `peer_preferences` table mapping event IDs to `[day, period]`. The event must exist, the slot must be in the calendar and the event cannot have an immutable lock.

## Persistence and reproduction

The private state contains immutable verified input snapshots, SQLite jobs and catalog indexes, and signed Phase 6.8 checkpoints. Only one process can lease it. SQLite receipts and atomic checkpoint writes commit separately. Restart reconciles effects visible in verified checkpoints, including an already approved preference child. It records unresolved work as `INTERRUPTED` or `NOT_APPLIED` for operator review. It does not automatically retry unknown effects. Corrupt checkpoints cannot be read or exported.

Use a spare loopback port and separate private smoke state. The smoke driver launches and stops its own Uvicorn processes and writes evidence to the path in the driver. To keep the delivered evidence intact, reproduce from an extracted copy of the archive.

```sh
PYTHONPATH=src:tools:integrations/llm_http_templates .venv/bin/python tools/backend_smoke.py \
  --state .local/backend-smoke --port 8010
```

With the previously authorized MENDELU files and grant available locally, append `--mendelu` for C04 and `--c02` for C02. If the first smoke completed the pause and the second process failed to start, rerun with the same state, port, options and `--continue-restart`. The repository evidence contains both that first bind failure and the successful recovery.

Run the separate, synthetic peer-coalition case with `--verify-semantic` and its own private `--state`. The driver generates a fingerprint-bound host setting and records the model's actual negotiation decisions through the API. A peer can veto, and the final board always passes the same scheduling and consent checks.

## Data preparation jobs

Configure `serve --prep-root PATH --prep-cli PATH` to enable `POST /api/v1/preparation/jobs`.
The body selects `prepared` (reuse the bundled audited predictions and import the verified
synthetic dataset) or `live_sample` (extract one bundled illustrative PDF for review).
Use `GET /api/v1/preparation/jobs/{job_id}` to read status and
`POST /api/v1/preparation/jobs/{job_id}/cancel` to cancel before canonical import begins.
The job returns an `import_id` only after a successful import. Job progress is local to this
server process. Dataset snapshots and completed import reports retain the normal backend storage behavior.

Prepared reuse needs no extraction model call. Live extraction reserves the same local
inference slot as scheduling and returns extraction diagnostics without publishing a dataset.

## Update 1.1 · settings and user preparation

- `GET /api/v1/settings/config` reads provider configuration, assignments, revision
  and credential presence. `POST /api/v1/settings/config` requires the decision-maker
  and the last read `expected_revision`. In `secret_updates`, omit or leave a
  credential value blank to preserve it, or send null to explicitly remove it.
  `POST /api/v1/settings/providers/{provider}/test` checks saved metadata without model inference by default.
  The Update 1.2 zero-charge test and dataset policy are described below.
- `POST /api/v1/preparation/bulk?request_id=...` accepts one ZIP with PDFs or repeated multipart `file` fields with PDF documents. Use a single input type per request. The request ID is scoped to the authenticated actor and
  repeated uploads must have the same bytes. `GET /api/v1/preparation/bulk` lists
  that actor's jobs. Add `/{job_id}` to read status and per-document counts.
- `POST /api/v1/preparation/bulk/{job_id}/control` accepts START, PAUSE, RESUME,
  CANCEL and RETRY. Continue only with the same model identity, settings revision
  and prep resources. The job state distinguishes pause-pending and interruption.
- `GET .../{job_id}/documents/{number}` reads the saved draft and validation for
  one document. `POST .../{job_id}/review` submits a draft ID, reason, structured
  edits and optional decision. Review is bound to the current document hash.
- `GET /api/v1/preparation/bulk/templates` downloads blank table headers.
  `POST .../{job_id}/tables` accepts one multipart ZIP of the actual
  supplementary files. `POST .../{job_id}/build` validates and runs the canonical
  importer. `GET .../{job_id}/dataset` downloads the current verified artifact.
  `POST .../{job_id}/use` returns the accepted import and fingerprint.
  `POST .../{job_id}/delete` removes the idle private preparation job.
- Jobs and mutable credentials remain in private local state. Users without a
  matching job role cannot read another role's uploads. A PDF-only upload to
  the normalized importer returns the `SYLLABUS_ZIP_REQUIRES_PREPARATION` diagnostic.

## Update 1.2 · scoped simulation and verification

- `GET /imports/{id}` reports import validity, feasibility and current local simulation permission independently. A hybrid report contains the verified candidate identity, authorization status and any public receipt summary.
- `POST /imports/{id}/local-simulation-grant` requires the decision-maker and JSON `{"fingerprint":"<verified fingerprint>","attested":true}`. The server verifies the immutable import bytes against its own candidate record. This local research authorization lasts 24 hours. An exact completed consent retry returns its receipt. A stale, expired or changed candidate requires new consent on a fresh import. Existing host grants retain their prior scope.
- `POST /imports/{id}/local-simulation-grant/revoke` requires the decision-maker and the issued `grant_id` plus the exact fingerprint. Use the `import_id` from the receipt. Revocation is an idle-write operation. Subsequent run admission and resume check current permission. Completed results remain readable subject to the existing result role checks.
- `POST /preparation/bulk/{id}/build` with no body or `{}` uses all twelve uploaded manual tables. To enable automatic supplementation send `{"automatic":{"approved":true,"synthetic_sources_attested":false,"profile":{}}}`. An empty profile uses LARGE defaults; explicit fields and semantics are documented in the [input contract](../integration/update-1.2/INPUT-CONTRACT.md). Supplied tables are authoritative. The result includes independent feasibility when built automatically.
- `GET /preparation/bulk/{id}/supplementary` downloads the current 12-table ZIP with `X-Content-SHA256`. Append `/{filename}` for a bounded text preview. The normalized package remains separate under `/dataset`. Use the import workflow to authorize a generated hybrid package.
- `POST /settings/providers/{provider}/test` with `{}` refreshes the exact saved model's account and metadata checks. `ZERO_COST_ELIGIBLE` indicates a time-limited OpenRouter receipt. A decision-maker can send `{"synthetic_inference":true,"attested_zero_charge":true}` for the separately guarded fixed server-side prompt. The endpoint freshly verifies eligibility before reserving the only allowed test attempt for that provider in the private state. It accepts no data payload, uses no paid fallback and distinguishes transport, quota, account plan, model, proof and response schema. Evidence for an eligible synthetic test confers no authority to route datasets externally.

## Update 1.3 · conflict recovery and advisory review

`GET /runs/{run_id}/cases/{case_id}` is read-only. It returns the board hash, sequence, revision, linked conflict lineages, round history and remaining run budget. Evidence is valid for one exact board. It contains static compatible placements, observed collisions, bounded native probes, verified witness differences and manual disposition previews. `NO_WITNESS_IN_SEARCHED_SCOPE` describes the tested scope. The service never treats it as a whole-catalogue proof. Previous authenticated, recognized 1.2 checkpoints remain readable and require a new run for execution.

`POST /runs/{run_id}/cases/{case_id}/work` uses the decision-maker credential and the existing asynchronous job journal. The body requires `action`, `request_id`, `expected_seq`, `expected_revision` and `board_hash` from the exact case. Mutation actions require `confirmed: true` and a server-issued `reference_id`. Repeating the same request ID and payload returns the original job. Reusing the ID with a changed body or acting on a stale board is refused. Poll `GET /jobs/{job_id}` or follow the ordinary run event stream.

| Action | Exact reference and effect |
| --- | --- |
| `DIAGNOSE` | Read-only board analysis. Solver reservations and any validated witness are persisted. |
| `ADVISE` | Up to three independent local schema-bound votes on current facts. Advisory only. |
| `START_NEW_ROUND` | Use `evidence.next_round.plan_id`. Grants at most five unsuccessful attempts for the selected linked group using sealed distinct requests and the existing global budget. |
| `CONTINUE_ROUND` | Use `current_round.round_id`. Reuses the remaining authorized requests after interruption. |
| `APPLY_CANDIDATE` | Use the verified `candidate_id`. Replays independent validation and exact owner/subscriber consent before the existing Board commits. |
| `EXCLUDE_FOR_MANUAL_WORK` | Use a preview `proposal_id`, all preview `event_ids` and a non-blank `reason`. Returns `child_run_id` for a signed, read-only scope review. |

Use the existing `/commands` endpoint to stop cooperative case work. Its audited outcome is separate from cancelling the parent H68 run. `DEFER` and `ABORT` remain at `/decision`. An exhausted legacy `RESUME` fails with `RECOVERY_ROUND_AUTHORIZATION_REQUIRED`. Session restarts preserve solver signatures, prior cumulative debits, round receipts and pending commitments. A safe human round never expands the immutable global operation, inference or wall budget. Previously proved identical infeasible searches are excluded. UNKNOWN can qualify only with explicitly listed additional per-probe time within the original run cap.

Scoped child run status `SCOPED_REVIEW` is read-only. `scope_review` in the run, validation and result manifest preserves original/active counts, event IDs, scope fingerprint, unchanged dataset fingerprint, exact consent and parent linkage. The original catalogue completeness and validity flags remain false when required events are deferred. `active_valid` refers to the independently checked retained scope. The child exports an incomplete original schedule and its scope report.
