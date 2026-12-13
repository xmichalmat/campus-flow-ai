# CampusFlow UI handoff

The separate `campus-flow-ai/ui` checkout uses the `Api` interface in `src/api/types.ts`. Selection occurs in `src/api/index.ts`, currently through `createMockApi`. The real local API is `http://127.0.0.1:8000/api/v1`. Its request and response DTOs are defined by the [OpenAPI document](openapi.json). The existing UI checkout was read for this handoff. No files in it were edited.

## Adapter mapping

| UI method or view | Transport and mapping |
| --- | --- |
| `getCapabilities` | Read `/capabilities`. Set `mock: false`; offer UI planner `multiagent` only. Map `CANCEL` to stop. Use the actual `facade_version`, `facade_source` and notice. |
| `importDataset`, `getImport` | Upload one `FormData` field `file` to `/datasets/import`; keep the original file name client-side. Read `/imports/{id}`; map `import_status` and `fingerprint` to status and snapshot_id. Surface reported issues. Leave per-gate state `NOT_EVALUATED` where no check is specifically reported. |
| `getDataset` | Map `dataset_revision` to revision, `snapshot_id` to manifest_hash, `{days, periods}` to calendar and flatten each `timetable_entities` dictionary with the corresponding key as ID. Map the period field in examples below. |
| `checkRun` | POST `{mode, local_simulation}` to `/datasets/{id}/check-run`. Map blocker codes to UI error text. G6 covers admission and does not prove feasibility. |
| `startRun`, `listRuns` | POST `/runs` with a stable request ID, explicit local simulation, dataset fingerprint, mode and bounded options. Use `run_id` and keep `job_id`. List via `GET /runs`. |
| `getRun` | Use `/runs/{id}` for counters/status and `/runs/{id}/schedule` for the committed board. Only combine frames with equal run ID, `seq` and `revision`. Map them to cursor and board_revision. Use `configured_options` for configuration shown for that run. |
| `getEvents`, `subscribe` | Use the event page or authenticated fetch SSE. Preserve source, stage and sequence in the display. H68 events are evidence about operations. Refresh the board to display assignments. |
| `sendCommand` | Map UI `STOP` to `CANCEL`; send latest seq and revision and track the job. A 202 acknowledgement may be followed by `NOT_APPLIED`. |
| `getCase`, `decide` | Read `/runs/{id}/cases/{case_id}`; display exact affected event IDs and remaining attempts. Decision-maker may send `DEFER`, `ABORT` or `RESUME`. Disable mock manual-move or release actions. |
| Feedback | Map preview and explicit approval to separate POSTs and poll their jobs. There is no separate backend list of mock feedback messages. Keep the UI list for the current session or link recent jobs from client state. Read the resulting child via its run ID. |
| `getResult` | Use `/result` for validation/quality and `/export` for ZIP. Present completeness, validity, mode and participation as independent fields. |
| Settings | Display the read-only backend Ollama status and captured model assignment. The existing `src/settings/model.ts` demo provider options are not runtime settings. |

Safe timetable entities use snapshot-local aliases for teachers (`T1` etc.) and owners (`O1` etc.). Event IDs, section IDs, group IDs and room IDs come from that snapshot. For the existing component-oriented UI, use each normalized course record as a component and link the component/section/event through `course_id`. Course records include `parent_course_id` where applicable. Use the section or room ID as a label when a separate display name is absent. The detail endpoint omits individual student records and supplies group and section counts. Disable the individual student timetable view when records are absent.

## Progress and results

| Raw status | UI state |
| --- | --- |
| `READY` | `STARTING` |
| `RUNNING` | `RUNNING` |
| `PAUSED_PENDING` | `RUNNING` with pause pending |
| `PAUSED` | `PAUSED` |
| `CANCELLED_PENDING` | `STOPPING` |
| `CANCELLED` | `STOPPED` |
| `HUMAN_HANDOFF` | `WAITING_FOR_HUMAN` |
| `DONE` | `FINISHED` with the actual completeness, validity and hybrid classification |
| `VALIDATED_EXISTING` | `FINISHED` labelled validation-only |
| `INTERRUPTED` | Recoverable interruption, displayed separately from an ordinary pause |
| `FAILED`, `EXISTING_SCHEDULE_REQUIRED` | `FAILED` with backend reason |

The UI mock requires `started_at` and several optional metrics that the frozen events do not record. Make unavailable values nullable for the real adapter. The live event carries `seq`, `stage`, `source`, `revision`, actor alias when present and allowlisted structured fields. Only model-produced events with evidence of consumption should be described as used model decisions. Display `HYBRID_DEGRADED` when the runtime used a fallback and leave causal gains unknown if not measured. Approved preference children may have zero planning events because they result from a separately logged preview/approval. Use the controls and receipts to show provenance.

For `SEMANTIC_COALITION`, the event source is host orchestration. The `data.negotiation` array carries each round's reported source, choice and offer hash when available. `COMMITTED` is the recorded outcome after the separate consent and exact solver checks. An offer hash or proposal by itself does not change the board.

Fetch SSE with an authorization header. Native browser `EventSource` cannot attach that header. The adapter can parse `id:` and `data:` from the stream and persist the last applied sequence in component state. Each reconnection uses the same run ID and the last accepted cursor. Never apply the same event twice. Capabilities and result labels remain usable with polling alone.

```ts
type AssignmentDto = { event_id: string; day: number; period: number; room_id: string };
type ScheduleDto = {
  run_id: string; seq: number; revision: number; valid: boolean;
  complete: boolean; partial: boolean; publishes_result: boolean;
  assignments: AssignmentDto[];
};
type RevisionDto = { request_id: string; expected_seq: number; expected_revision: number };

function board(snapshot: ScheduleDto) {
  return Object.fromEntries(snapshot.assignments.map(({ period, ...assignment }) =>
    [assignment.event_id, { ...assignment, period_id: period }]));
}

function revision(snapshot: ScheduleDto): RevisionDto {
  return {
    request_id: crypto.randomUUID(),
    expected_seq: snapshot.seq,
    expected_revision: snapshot.revision,
  };
}
```

Keep the original request body for a network retry. A stale request requires fetching the current snapshot before renewed user action. Keep credentials in memory, use the actual backend origin and show the Czech simulation notice returned by the API before starting local simulated planning. Hide mock profiles, central planning, provider editing, manual schedule mutation, protected release, arbitrary weights, seed and arbitration-budget overrides. Replanning and validation-only availability come from G6. Multi-user sessions and institutional authorization remain outside this local integration.
