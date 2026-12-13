import { ApiError, type Api, type Assignment, type CaseDossier, type CaseRecovery, type ConstraintStatistics, type ScopeReview, type RetainedScopeValidation, type DecisionAction, type Dataset,
  type Issue, type Mode, type Participation, type RunEvent, type RunSnapshot, type RunStatus, type RunResult } from './types';

interface ModelSettings {
  provider: string;
  available: string[];
  assignments: Record<string, string>;
  requested_temperature: number;
  local_only: boolean;
  ready: boolean;
}

export type ProviderId = 'ollama' | 'openrouter' | 'cloudflare' | 'gemini' | 'groq';
export type ModelRole = 'default' | 'QUALITY_STRATEGY' | 'PEER' | 'PREFERENCE' | 'PDF_EXTRACTION';
export interface ProviderProfile {
  enabled: boolean; model: string; account_id: string | null; base_url: string | null;
}
export interface ModelSelection { provider: ProviderId; model: string | null }
export interface ProviderConfig {
  revision: number; local_only: boolean;
  providers: Record<ProviderId, ProviderProfile>;
  assignments: Record<ModelRole, ModelSelection>;
  owner_overrides: Record<string, Record<string, ModelSelection>>;
  credentials: Record<ProviderId, boolean>;
  available_local_models: string[];
  requested_temperature: number;
}
export interface ProviderCheck {
  status: string; models: string[]; missing: string[];
  metadata_checked: boolean; inference_verified: boolean;
  model: string | null; plan: string | null; verified_at: string | null; expires_at: string | null;
  sources: string[]; next_step: string | null; remaining_requests: number | null;
  synthetic_probe_used: boolean; actual_model: string | null; total_tokens: number | null; reported_cost_usd: number | null;
}

export interface BulkDocument {
  number: number; name: string; sha256: string; state: string; bytes: number;
  attempts: number; duplicate_of: number | null; problem: string | null;
}
export interface SupplementProfile {
  seed: number; students: number; groups: number; owners: number; rooms: number;
  buildings: number; days: number; slots: number; minutes: number;
}
export interface AutomaticSupplement {
  approved: boolean; synthetic_sources_attested: boolean; profile: SupplementProfile;
}
export interface UploadedTable {
  name: string; bytes: number; sha256: string; rows: number | null; columns: string[]; optional_missing?: string[];
}
export interface TableDiagnostic {
  code: string; file?: string; row?: number; field?: string; message?: string; draft_id?: string; component_id?: string;
}
export interface BulkJob {
  job_id: string; state: string; created_at: number; elapsed_seconds: number;
  documents: BulkDocument[];
  counts: Record<'discovered' | 'processed' | 'accepted' | 'review' | 'failed' | 'duplicates', number>;
  runtime: { provider: string; model: string; settings_revision: number } | null;
  missing_tables: string[];
  uploaded_tables?: UploadedTable[];
  table_issues?: TableDiagnostic[];
  fingerprint: string | null;
  supplement?: { kind: string; profile: SupplementProfile | null; tables: Record<string, string>;
    optional_columns_assumed?: Record<string, string[]>;
    courses: number; components: number; sections: number; events: number } | null;
  feasibility?: { status: string; events: number; independent_checker: boolean } | null;
  issues: TableDiagnostic[];
}
export type BulkAction = 'START' | 'PAUSE' | 'RESUME' | 'CANCEL' | 'RETRY';
export interface DraftReview {
  draft_id: string; source_filename?: string; review_status?: string;
}
export interface DocumentReview { drafts: DraftReview[]; validation: unknown[] }

interface WireAssignment extends Omit<Assignment, 'period_id'> { period: number }
interface WireRun {
  run_id: string; parent_run_id: string | null; active_child_run_id?: string | null;
  deferred_events?: string[];
  dataset_fingerprint: string; mode: Mode;
  raw_status: string; termination: string | null; seq: number; revision: number;
  complete: boolean; valid: boolean; total: number; assigned: number; operations: number;
  configured_options: { seconds: number };
  participation: Participation | null;
  scope_review?: ScopeReview | null;
  open_cases: { case_id: string; remaining: number; failed_attempts: number }[];
}
interface WireBoard {
  run_id: string; seq: number; revision: number; assignments: WireAssignment[];
}
interface WireEvent {
  run_id: string; seq: number; stage: string; source: string; revision: number;
  actor: string | null; data: RunEvent['payload'];
}
interface EventPage { events: WireEvent[]; next_cursor: number; last_seq: number }
interface WireDataset {
  snapshot_id: string; name: string; dataset_id: string; dataset_revision: number;
  format_version: string; academic_period: string; data_kind: string; local_simulation_allowed: boolean;
  counts: Omit<Dataset['counts'], 'components'> & { courses: number };
  days: number[];
  periods: { period: number; start_minute: number; end_minute: number }[];
  existing_schedule: { assignments: WireAssignment[]; unassigned_event_ids: string[] } | null;
  timetable_entities: {
    buildings: Record<string, Omit<Dataset['buildings'][number], 'building_id'>>;
    rooms: Record<string, Omit<Dataset['rooms'][number], 'room_id' | 'name'>>;
    teachers: Record<string, Omit<Dataset['teachers'][number], 'teacher_id'>>;
    groups: Record<string, Omit<Dataset['groups'][number], 'group_id'>>;
    agents: Record<string, Omit<Dataset['agents'][number], 'agent_id'>>;
    courses: Record<string, Omit<Dataset['components'][number], 'component_id' | 'course_id'> & { parent_course_id: string | null }>;
    sections: Record<string, Omit<Dataset['sections'][number], 'section_id' | 'component_id' | 'name'> & { course_id: string }>;
    events: Record<string, Omit<Dataset['events'][number], 'event_id' | 'component_id'> & { course_id: string }>;
  };
}
interface WireCase extends CaseRecovery {
  case_id: string; run_id: string; revision: number; reason: string | null;
  unassigned_event_ids: string[]; failed_attempts: number; remaining_attempts: number; legal_actions: string[];
  history: { seq: number; stage: string; status: string | null; source?: string }[];
}
interface Job {
  job_id: string; run_id: string | null; state: string; outcome?: string;
  result?: Record<string, unknown>; child_run_id?: string | null;
}
export interface PrepJob {
  job_id: string; mode: 'prepared' | 'live_sample'; state: 'QUEUED' | 'RUNNING' | 'VALIDATING' | 'COMPLETED' | 'FAILED' | 'CANCELLED';
  outcome: string | null; import_id: string | null; report: Record<string, unknown> | null;
}

let token = '';
export function setLocalToken(value: string) { token = value.trim(); }
export function hasLocalToken() { return !!token; }

async function request(path: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const response = await fetch(`/api/v1${path}`, { ...init, headers, cache: 'no-store', credentials: 'omit', redirect: 'error' });
  if (!response.ok) {
    const body = await response.json().catch(() => ({})) as { code?: string; issues?: TableDiagnostic[] };
    const code = body.code ?? `HTTP_${response.status}`;
    const rawIssues = Array.isArray(body.issues) ? body.issues.map(item => ({
      code: item.code,
      message: item.message ?? item.code,
      severity: 'ERROR' as const,
      file: item.file,
      pointer: item.row ? `řádek ${item.row}${item.field ? `, sloupec ${item.field}` : ''}` : item.field,
    })) : [];
    throw new ApiError(code, requestReasons[code] ?? 'Backend požadavek odmítl.', rawIssues);
  }
  return response;
}
async function json<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json() as Promise<T>;
}
const post = (body: object): RequestInit => ({
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});
const id = encodeURIComponent;
const runPath = (rid: string) => `/runs/${id(rid)}`;
const pause = (delay: number) => new Promise<void>(resolve => setTimeout(resolve, delay));
const convert = ({ period, ...row }: WireAssignment): Assignment => ({ ...row, period_id: period });
const board = (rows: WireAssignment[]) => Object.fromEntries(rows.map(row => [row.event_id, convert(row)]));

const statuses: Record<string, RunStatus> = {
  READY: 'STARTING', RUNNING: 'RUNNING', PAUSE_PENDING: 'RUNNING', PAUSED_PENDING: 'RUNNING',
  PAUSED: 'PAUSED', CANCEL_PENDING: 'STOPPING', CANCELLED_PENDING: 'STOPPING',
  CANCELLED: 'STOPPED', HUMAN_HANDOFF: 'WAITING_FOR_HUMAN', DONE: 'FINISHED',
  VALIDATED_EXISTING: 'FINISHED', SCOPED_REVIEW: 'FINISHED', INTERRUPTED: 'PAUSED', FAILED: 'FAILED', EXISTING_SCHEDULE_REQUIRED: 'FAILED',
};
const status = (row: WireRun) => statuses[row.raw_status] ?? 'FAILED';
const entries = <Value, Output>(values: Record<string, Value>, map: (key: string, item: Value) => Output) =>
  Object.entries(values).map(([key, item]) => map(key, item));

function mapDataset(row: WireDataset): Dataset {
  const e = row.timetable_entities;
  return {
    snapshot_id: row.snapshot_id, dataset_id: row.dataset_id, name: row.name, revision: row.dataset_revision,
    format_version: row.format_version, academic_period: row.academic_period, data_kind: row.data_kind,
    manifest_hash: row.snapshot_id, local_simulation_allowed: row.local_simulation_allowed, solvability: 'NOT_TESTED', mock: false,
    counts: { ...row.counts, components: row.counts.courses },
    calendar: { days: row.days, periods: row.periods.map(({ period, ...slot }) => ({ ...slot, period_id: period })) },
    buildings: entries(e.buildings, (building_id, item) => ({ building_id, ...item })),
    teachers: entries(e.teachers, (teacher_id, item) => ({ teacher_id, ...item })),
    groups: entries(e.groups, (group_id, item) => ({ group_id, ...item })),
    rooms: entries(e.rooms, (room_id, item) => ({ room_id, name: room_id, ...item })),
    agents: entries(e.agents, (agent_id, item) => ({ agent_id, ...item })),
    courses: entries(e.courses, (course_id, { name, parent_course_id }) => ({ course_id, name, parent_course_id })),
    components: entries(e.courses, (course_id, item) => ({ ...item, component_id: course_id, course_id })),
    sections: entries(e.sections, (section_id, { course_id, ...item }) => ({ ...item, section_id, name: section_id, component_id: course_id })),
    events: entries(e.events, (event_id, { course_id, ...item }) => ({ ...item, event_id, component_id: course_id })),
    existing_schedule: row.existing_schedule && { ...row.existing_schedule, assignments: row.existing_schedule.assignments.map(convert) },
  };
}

function snapshot(row: WireRun, schedule: WireBoard, dataset: Dataset): RunSnapshot {
  return {
    run_id: row.run_id, parent_run_id: row.parent_run_id, parent_case_id: null,
    active_child_run_id: row.active_child_run_id ?? null,
    deferred_events: row.deferred_events ?? [],
    scope_review: row.scope_review ?? null,
    snapshot_id: row.dataset_fingerprint,
    config: { mode: row.mode, planner: row.mode === 'validate_existing' ? null : 'multiagent',
      time_budget_s: row.configured_options.seconds, penalize_changes: null },
    status: status(row), runtimeStatus: row.raw_status, participation: row.participation, mock: false,
    started_at: '', finished_at: null, phase: row.raw_status, solver_status: row.termination,
    cursor: row.seq, board_revision: row.revision, board: board(schedule.assignments),
    reference: dataset.existing_schedule && Object.fromEntries(dataset.existing_schedule.assignments.map(r => [r.event_id, r])),
    agents: [], proposals: [], validation: null,
    conflicts: row.open_cases.map(c => ({
      case_id: c.case_id, type: 'HUMAN_HANDOFF', rule: '—', status: 'WAITING_FOR_HUMAN', escalated: true, event_ids: [],
      affected_count: c.remaining, last_failure: null, attempts: null,
    })),
    metrics: { solver_ops: row.operations, offers: null, vetoes: null, agreements: null,
      llm_calls: row.participation?.llm_attempted ?? null, llm_tokens: null, llm_latency_ms: null, budget_remaining_s: null },
  };
}

function mapEvent(row: WireEvent): RunEvent {
  const source = row.source === 'MODEL' && row.data.consumed ? 'LLM'
    : row.source === 'FALLBACK' ? 'FALLBACK'
    : row.source === 'DETERMINISTIC' ? 'DETERMINISTIC'
    : row.source === 'HUMAN' ? 'HUMAN' : 'SYSTEM';
  return {
    schema_version: 'ui-events/1.0', run_id: row.run_id, seq: row.seq, timestamp: '',
    type: row.stage, board_revision: row.revision, actor_id: row.actor, decision_source: source,
    payload: { ...row.data, backend_source: row.source, stage: row.stage },
  };
}

async function eventHistory(rid: string, after: number, signal?: AbortSignal) {
  const events: RunEvent[] = [];
  let cursor = after;
  let end: number | undefined;
  do {
    const page: EventPage = await json(`${runPath(rid)}/events?after=${cursor}`, { signal });
    end ??= page.last_seq;
    if (page.next_cursor === cursor && cursor < end) throw new ApiError('EVENT_GAP', 'Neúplná historie událostí.');
    events.push(...page.events.filter(e => e.seq <= end!).map(mapEvent));
    cursor = page.next_cursor;
  } while (cursor < end);
  return events;
}

async function serveEvents(rid: string, after: number, signal: AbortSignal, emit: (e: RunEvent) => void) {
  let cursor = after;
  const deliver = (event: RunEvent) => {
    if (event.run_id !== rid || event.seq <= cursor) return;
    if (event.seq !== cursor + 1) throw new ApiError('EVENT_GAP', 'Mezera v historii událostí.');
    cursor = event.seq;
    emit(event);
  };
  while (!signal.aborted) {
    try {
      const response = await request(`${runPath(rid)}/events/stream?after=${cursor}`, {
        headers: { 'Last-Event-ID': String(cursor) }, signal,
      });
      if (!response.body) throw new Error('Empty event stream');
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      try {
        let buffer = '';
        while (!signal.aborted) {
          const part = await reader.read();
          if (part.done) break;
          buffer += part.value;
          const frames = buffer.split('\n\n');
          buffer = frames.pop() ?? '';
          for (const frame of frames) {
            const data = frame.split('\n').filter(line => line.startsWith('data: ')).map(line => line.slice(6)).join('\n');
            if (data) deliver(mapEvent(JSON.parse(data) as WireEvent));
          }
        }
      } finally {
        await reader.cancel().catch(() => {});
        reader.releaseLock();
      }
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof ApiError && error.code === 'AUTHENTICATION_REQUIRED') throw error;
      for (let attempt = 0; attempt < 4 && !signal.aborted; attempt++) {
        (await eventHistory(rid, cursor, signal)).forEach(deliver);
        await pause(900);
      }
    }
  }
}

async function revision(rid: string, request_id: string) {
  const row = await json<WireRun>(runPath(rid));
  return { request_id, expected_seq: row.seq, expected_revision: row.revision };
}
async function complete(job: Job, polls = 120) {
  for (let i = 0; i < polls; i++) {
    if (job.state === 'COMPLETED') return job;
    if (!['ACCEPTED', 'RUNNING', 'PENDING'].includes(job.state)) {
      const code=job.outcome ?? job.state;
      throw new ApiError(code, requestReasons[code] ?? 'Backend akci neprovedl.');
    }
    await pause(500);
    job = await json<Job>(`/jobs/${id(job.job_id)}`);
  }
  throw new ApiError('JOB_STILL_RUNNING', 'Backend zatím požadavek nedokončil.');
}

const bulkPath = (job: string) => `/preparation/bulk/${id(job)}`;
export const bulk = {
  list: () => json<Omit<BulkJob, 'documents'>[]>('/preparation/bulk'),
  upload: (files: File[], requestId: string) => {
    const form = new FormData();
    files.forEach(file => form.append('file', file));
    return json<BulkJob>(`/preparation/bulk?request_id=${id(requestId)}`, { method: 'POST', body: form });
  },
  status: (job: string) => json<BulkJob>(bulkPath(job)),
  control: (job: string, action: BulkAction) => json<BulkJob>(`${bulkPath(job)}/control`, post({ action })),
  tables: (job: string, files: File[], replace = false) => {
    const form = new FormData();
    files.forEach(file => form.append('file', file));
    return json<BulkJob>(`${bulkPath(job)}/tables${replace ? '?replace=true' : ''}`, { method: 'POST', body: form });
  },
  removeTables: (job: string, names: string[] = []) => json<BulkJob>(`${bulkPath(job)}/tables/remove`, post({ names })),
  document: (job: string, number: number) => json<DocumentReview>(`${bulkPath(job)}/documents/${number}`),
  review: (job: string, body: { document_number: number; draft_id: string; reason: string; edits: object[]; decision: string }) =>
    json<BulkJob>(`${bulkPath(job)}/review`, post(body)),
  build: (job: string, automatic?: AutomaticSupplement) => json<BulkJob>(`${bulkPath(job)}/build`, post({ automatic })),
  supplementary: async (job: string) => (await request(`${bulkPath(job)}/supplementary`)).blob(),
  previewTable: (job: string, name: string) => json<{ name: string; text: string; truncated: boolean }>(
    `${bulkPath(job)}/supplementary/${id(name)}`),
  use: (job: string) => json<{ import_id: string; fingerprint: string }>(`${bulkPath(job)}/use`, post({})),
  download: async (job: string) => (await request(`${bulkPath(job)}/dataset`)).blob(),
  templates: async () => (await request('/preparation/bulk/templates')).blob(),
  remove: (job: string) => request(`${bulkPath(job)}/delete`, post({})),
};

export interface EditorSlot { day: number; period: number }
export interface EditorTeacher {
  teacher_id: string;
  assigned_course_ids: string[];
  competent_course_ids: string[];
  unavailable_slots: EditorSlot[];
  preferred_periods: number[];
}
export interface EditorRoom {
  room_id: string;
  building_id: string;
  room_type: 'BASIC' | 'COMPUTER' | 'CHEMISTRY' | 'ELECTRO';
  capacity: number;
  equipment: {
    pc_count: number;
    chemistry_count: number;
    electro_count: number;
    isolated_circuit: boolean;
    board: 'NONE' | 'WHITEBOARD' | 'SMART';
  };
  unavailable_slots: EditorSlot[];
}
export interface EditorCourse {
  course_id: string;
  name: string;
  owner_agent_id: string;
  teacher_id: string;
  room_type: 'BASIC' | 'COMPUTER' | 'CHEMISTRY' | 'ELECTRO';
  blocks_per_section: number;
  distinct_days: boolean;
  parent_course_id: string | null;
  activity_type: string | null;
  section_ids: string[];
  event_count: number;
  has_locked_events: boolean;
}
export interface EditorSection {
  section_id: string;
  course_id: string;
  group_ids: string[];
  allowed_room_ids: string[];
  enrolled: number;
  event_count: number;
  locked_room_ids: string[];
}
export interface EditorGroup {
  group_id: string;
  name: string;
  student_count: number;
  common_unavailable_slots: EditorSlot[];
}
export interface EditorStudent {
  student_id: string;
  group_id: string;
  enrolled_section_ids: string[];
  unavailable_slots: EditorSlot[];
}
export interface EditorDraft {
  draft_id: string;
  base_fingerprint: string;
  base_revision: number;
  draft_revision: number;
  status: string;
  manifest: {
    format_version: string;
    dataset_id: string;
    revision: number;
    name: string;
    academic_period: string;
    data_kind: string;
  };
  calendar: { days: number[]; periods: { period: number; start_minute: number; end_minute: number }[] };
  counts: Record<string, number>;
  buildings: { building_id: string; dominant_type: string; travel_minutes: Record<string, number> }[];
  rooms: EditorRoom[];
  teachers: EditorTeacher[];
  courses: EditorCourse[];
  sections: EditorSection[];
  groups: EditorGroup[];
  students_sample: EditorStudent[];
  students_total: number;
  agents: { agent_id: string; group_id: string; home_building_id: string; theme: string }[];
  change_log: string[];
  published_fingerprint: string | null;
  published_import_id: string | null;
  read_only_notes: string[];
}
export interface EditorDraftSummary {
  draft_id: string;
  base_fingerprint: string;
  dataset_id: string;
  name: string;
  base_revision: number;
  target_revision: number;
  data_kind: string;
  draft_revision: number;
  status: string;
  updated_at: number;
  published_fingerprint: string | null;
  published_import_id: string | null;
  changes_count: number;
}
export interface EditorSaveResult {
  draft_id: string;
  import_id: string;
  fingerprint: string;
  base_fingerprint: string;
  dataset_id: string;
  name: string;
  revision: number;
  data_kind: string;
  local_simulation_allowed: boolean;
  authorization_required: boolean;
  changes_count: number;
  changes: string[];
}

export const datasetEditor = {
  listDrafts: () => json<EditorDraftSummary[]>('/datasets/drafts'),
  createDraft: (snapshotId: string) => json<EditorDraft>(`/datasets/${id(snapshotId)}/drafts`, { method: 'POST' }),
  getDraft: (draftId: string) => json<EditorDraft>(`/datasets/drafts/${id(draftId)}`),
  mutate: (draftId: string, expected_draft_revision: number, operations: object[], request_id = crypto.randomUUID()) =>
    json<EditorDraft>(`/datasets/drafts/${id(draftId)}/mutate`, post({ request_id, expected_draft_revision, operations })),
  save: (draftId: string, body: { expected_draft_revision: number; name?: string; academic_period?: string; revision?: number; request_id?: string }) =>
    json<EditorSaveResult>(`/datasets/drafts/${id(draftId)}/save`, post({ request_id: body.request_id ?? crypto.randomUUID(), ...body })),
  discard: (draftId: string) => request(`/datasets/drafts/${id(draftId)}/discard`, { method: 'POST' }),
  exportZip: async (snapshotId: string) => (await request(`/datasets/${id(snapshotId)}/export`)).blob(),
  exportCompetencies: (snapshotId: string) => json<Record<string, unknown>>(`/datasets/${id(snapshotId)}/competencies`),
};

export const live = {
  models: () => json<ModelSettings>('/settings/models'),
  providerConfig: () => json<ProviderConfig>('/settings/config'),
  saveProviderConfig: ({revision, local_only, providers, assignments, owner_overrides}: ProviderConfig,
    secret_updates: Partial<Record<ProviderId, string | null>>) =>
    json<ProviderConfig>('/settings/config', post({
      expected_revision: revision, local_only, providers, assignments, owner_overrides, secret_updates,
    })),
  testProvider: (provider: ProviderId, syntheticInference = false) => json<ProviderCheck>(`/settings/providers/${id(provider)}/test`,
    post(syntheticInference ? { synthetic_inference: true, attested_zero_charge: true } : {})),
  ready: async () => {
    try { return await json<{ ready: boolean }>('/ready'); }
    catch (error) { if (error instanceof ApiError && error.code === 'HTTP_503') return { ready: false }; throw error; }
  },
  prepare: (mode: PrepJob['mode']) => json<PrepJob>('/preparation/jobs', post({ mode })),
  prepStatus: (jobId: string) => json<PrepJob>(`/preparation/jobs/${id(jobId)}`),
  cancelPrep: (jobId: string) => json<PrepJob>(`/preparation/jobs/${id(jobId)}/cancel`, { method: 'POST' }),
  command: async (rid: string, action: 'PAUSE' | 'RESUME' | 'CANCEL', requestId: string) => {
    let job: Job;
    for (let attempt = 0; ; attempt++) {
      try {
        job = await json<Job>(`${runPath(rid)}/commands`, post({ ...await revision(rid, requestId), action }));
        break;
      } catch (problem) {
        // Only a rejected, stale precondition may be retried. Never retry an ambiguous admission.
        if (attempt === 4 || !(problem instanceof ApiError) || problem.code !== 'STALE_RUN_REVISION') throw problem;
      }
    }
    return complete(job);
  },
  preview: async (rid: string, text: string) => complete(await json<Job>(`${runPath(rid)}/feedback/preview`,
    post({ ...await revision(rid, crypto.randomUUID()), text }))),
  approve: async (rid: string, proposal_id: string) => complete(await json<Job>(`${runPath(rid)}/feedback/approve`,
    post({ ...await revision(rid, crypto.randomUUID()), proposal_id }))),
  export: async (rid: string) => {
    const response = await request(`${runPath(rid)}/export`);
    const bytes = await response.arrayBuffer();
    const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))].map(x => x.toString(16).padStart(2, '0')).join('');
    if (hash !== response.headers.get('X-Content-SHA256')) throw new ApiError('EXPORT_HASH_MISMATCH', 'Kontrolní součet exportu nesouhlasí.');
    return new Blob([bytes], { type: 'application/zip' });
  },
};

const imports = new Map<string, string>();
const datasets = new Map<string, Dataset>();
let version = '—';
const requestReasons: Record<string, string> = {
  AUTHENTICATION_REQUIRED: 'Připojte místní přístupový token.',
  FREE_TIER_UNVERIFIED: 'V Nastavení ověřte nulovou cenu a dostupnost přesného modelu uloženého pro tuto roli.',
  EXTERNAL_DATA_AUTHORIZATION_REQUIRED: 'Ověření připojení povoluje pouze test s fiktivním obsahem. Pro plánování zvolte místní model.',
  ROLE_FORBIDDEN: 'Tuto akci může provést místní rozhodovatel. V Nastavení použijte jeho přístupový soubor.',
  STALE_CASE_EVIDENCE: 'Případ se mezitím změnil. Obnovte průzkum a znovu zkontrolujte rozsah.',
  CASE_DIAGNOSIS_REQUIRED: 'Nejdřív spusťte průzkum nad aktuální revizí rozvrhu.',
  RECOVERY_ROUND_AUTHORIZATION_REQUIRED: 'Automatické kolo vyčerpalo pokusy. V detailu případu povolte konkrétní nové kolo.',
  NO_NEW_LEGAL_STRATEGY: 'V aktuálním rozsahu a rozpočtu chybí další povolená varianta hledání.',
  STALE_RECOVERY_PLAN: 'Plán kola už není platný. Obnovte průzkum.',
  EXCLUSION_SCOPE_MISMATCH: 'Potvrďte celý přesný rozsah v náhledu ručního dořešení.',
  EXCLUSION_CONSENT_DENIED: 'Odložení vyžaduje souhlas všech dotčených stran.',
  LOCAL_MODEL_UNAVAILABLE: 'Zvolený místní model v Ollama není dostupný. Zkontrolujte nastavení modelů.',
  PROVIDER_DISABLED: 'Vybraný poskytovatel je vypnutý. Povolte jej v Nastavení.',
  WORKER_BUSY: 'Aplikace právě zpracovává jiný běh nebo přípravu dat. Počkejte na dokončení.',
  DATASET_MODE_INCOMPATIBLE: 'Zvolený režim plánování neodpovídá tomuto datasetu (např. přeplánování vyžaduje výchozí rozvrh).',
  EXISTING_SCHEDULE_REQUIRED: 'Tento režim vyžaduje výchozí rozvrh v datasetu.',
  ALREADY_DEFERRED: 'Tato sekce už byla vynechána v předchozím kroku.',
  LOCAL_SIMULATION_GRANT_REQUIRED: 'V části Datasety musí místní rozhodovatel povolit lokální zpracování tohoto hybridního datasetu.',
  SIMULATION_CANDIDATE_STALE: 'Potvrzení vypršelo, bylo odebráno nebo kandidáta nahradil novější import. Nahrajte ZIP znovu.',
  SIMULATION_CANDIDATE_MISMATCH: 'Import už neodpovídá ověřenému otisku. Nahrajte správný ZIP znovu.',
  SIMULATION_ATTESTATION_REQUIRED: 'Potvrďte, že máte oprávnění k lokální výzkumné simulaci.',
  SIMULATION_ALREADY_AUTHORIZED: 'Pro tento otisk už platí místní oprávnění. Obnovte stav importu.',
  SIMULATION_RECEIPT_MISMATCH: 'Toto oprávnění se změnilo. Obnovte stav importu.',
  TEACHER_HAS_ASSIGNED_COURSES: 'Vyučující má stále přiřazené předměty. Nejdříve je přeřaďte jinému způsobilému vyučujícímu.',
  TEACHER_COMPETENCY_REQUIRED: 'Zvolený vyučující nemá pro tento předmět zapsanou kompetenci. Nejprve mu přidejte kompetenci nebo povolte její zápis.',
  DUPLICATE_TEACHER_ID: 'Vyučující s tímto identifikátorem už existuje.',
  INVALID_TEACHER_ID: 'Identifikátor vyučujícího může obsahovat pouze písmena, číslice a znaky . _ : - (bez mezer).',
  LAST_TEACHER_REQUIRED: 'V datasetu musí zůstat alespoň jeden vyučující.',
  STALE_DRAFT_REVISION: 'Koncept datasetu byl mezitím změněn. Obnovte editor.',
  LOCKED_EVENT_PROTECTED: 'Tato změna zasahuje do zamčené rezervace výchozího rozvrhu a nelze ji provést.',
  INCOMPATIBLE_ROOM_TYPE: 'Vybraná učebna má jiný typ než vyžaduje předmět.',
  ALLOWED_ROOMS_REQUIRED: 'Sekce musí mít alespoň jednu povolenou učebnu.',
  REVISION_MUST_INCREMENT: 'Číslo nové revize musí být vyšší než původní revize.',
  NO_EFFECTIVE_CHANGES: 'Koncept neobsahuje žádné účinné změny oproti původní revizi.',
  CANONICAL_VALIDATION_FAILED: 'Nová revize neprošla kanonickou validací datasetu.',
};
const importReasons: Record<string, string> = {
  ...requestReasons,
  SYLLABUS_ZIP_REQUIRES_PREPARATION: 'ZIP obsahuje sylaby PDF. Nahrajte jej v části Příprava vlastního datasetu z PDF.',
  SUPPLEMENTARY_ZIP_REQUIRES_PREPARATION: 'ZIP obsahuje doplňkové rozvrhové tabulky. Nahrajte jej v části Příprava vlastního datasetu z PDF k vybrané úloze.',
  INVALID_SUPPLEMENTARY_TABLE: 'Nahraná rozvrhová tabulka obsahuje chybu formátu nebo chybějící sloupce. Dříve nahrané platné tabulky zůstaly zachovány.',
  PACKAGE_INVENTORY: 'Obsah ZIPu neodpovídá formátu. Zkontrolujte názvy povinných JSON souborů.',
  MISSING_FILE: 'V ZIPu chybí povinný soubor. Doplňte jej podle specifikace datasetu.',
  HASH_MISMATCH: 'Kontrolní součet nesouhlasí s manifestem. Znovu vytvořte export včetně manifestu.',
  UNKNOWN_REFERENCE: 'Záznam odkazuje na neznámou položku. Opravte uvedenou vazbu v datech.',
  UNSUPPORTED_VERSION: 'Použijte kanonický formát campusflowai/1.0.',
};
const issues = (rows: { code: string; gate?: Issue['gate']; message?: string; severity?: Issue['severity']; file?: string; pointer?: string }[]): Issue[] =>
  rows.map(row => ({ ...row, message: row.message ?? importReasons[row.code] ?? `Opravte označenou položku podle datového kontraktu (${row.code}).`, severity: row.severity ?? 'ERROR' }));
const unsupported = async (): Promise<never> => { throw new ApiError('UNSUPPORTED', 'Tato operace není dostupná v místním API.'); };

export const httpApi: Api = {
  async getCapabilities() {
    const c = await json<{ facade_version: string; facade_source: string; modes: Mode[]; commands: string[]; notice: string }>('/capabilities');
    version = c.facade_version;
    return { backend_version: version, git_revision: null, mock: false, modes: c.modes,
      planners: ['multiagent'], commands: { stop: c.commands.includes('CANCEL'), pause: c.commands.includes('PAUSE') },
      penalize_changes: false, time_budget_s: { min: 1, max: 900, default: 540 }, runtimeNotice: c.notice };
  },
  async importDataset({ files }) {
    if (files.length !== 1) throw new ApiError('ZIP_MULTIPART_REQUIRED', 'Vyberte jeden soubor ZIP.');
    const form = new FormData();
    form.append('file', files[0]);
    const row = await json<{ import_id: string }>('/datasets/import', { method: 'POST', body: form });
    imports.set(row.import_id, files[0].name);
    return row;
  },
  async grantLocalSimulation(importId, fingerprint) {
    await json(`/imports/${id(importId)}/local-simulation-grant`, post({ fingerprint, attested: true }));
  },
  async revokeLocalSimulation(importId, fingerprint, grant_id) {
    await json(`/imports/${id(importId)}/local-simulation-grant/revoke`, post({ fingerprint, grant_id }));
  },
  async getImport(importId) {
    const row = await json<{ import_id: string; import_status: 'ACCEPTED' | 'REJECTED'; fingerprint: string | null;
      issues: Parameters<typeof issues>[0] } & Pick<Awaited<ReturnType<Api['getImport']>>,
        'local_simulation_allowed' | 'candidate' | 'simulation_receipt' | 'authorization_status'>>(`/imports/${id(importId)}`);
    if (row.fingerprint) datasets.delete(row.fingerprint);
    return { import_id: row.import_id, file_name: imports.get(row.import_id) ?? 'CampusFlow ZIP', status: row.import_status,
      gates: (['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6'] as const).map(gate => ({ gate,
        state: row.issues.some(issue => issue.gate === gate) ? 'FAILED'
          : row.import_status === 'ACCEPTED' && gate <= 'G3' ? 'PASSED' : 'NOT_EVALUATED',
      })),
      issues: issues(row.issues), snapshot_id: row.fingerprint, mock: false,
      local_simulation_allowed: row.local_simulation_allowed, candidate: row.candidate,
      simulation_receipt: row.simulation_receipt, authorization_status: row.authorization_status };
  },
  async getDataset(fingerprint) {
    const existing = datasets.get(fingerprint);
    if (existing) return existing;
    const value = mapDataset(await json<WireDataset>(`/datasets/${id(fingerprint)}`));
    datasets.set(fingerprint, value);
    return value;
  },
  async checkRun(fingerprint, config) {
    const row = await json<{ g6: 'PASSED' | 'FAILED'; blocking: Parameters<typeof issues>[0] }>(
      `/datasets/${id(fingerprint)}/check-run`, post({ mode: config.mode, local_simulation: config.mode !== 'validate_existing' }),
    );
    return { g6: row.g6, blocking: issues(row.blocking) };
  },
  async startRun(fingerprint, config, request_id) {
    const row = await json<Job>('/runs', post({
      request_id, dataset_fingerprint: fingerprint, mode: config.mode, policy: 'H68_ACTIVE',
      local_simulation: config.mode !== 'validate_existing',
      options: { seconds: config.time_budget_s ?? 540, operations: 96, quality_seconds: 90, last_chance: true },
    }));
    if (!row.run_id) throw new ApiError('NO_RUN_ID', 'Backend nevrátil identifikátor běhu.');
    return { run_id: row.run_id };
  },
  async listRuns() {
    return (await json<WireRun[]>('/runs')).map(row => ({
      run_id: row.run_id, parent_run_id: row.parent_run_id, parent_case_id: null, snapshot_id: row.dataset_fingerprint,
      mode: row.mode, status: status(row), started_at: '', planner: row.mode === 'validate_existing' ? null : 'multiagent',
      verdict: row.complete && row.valid ? 'VALID_COMPLETE' : null,
    }));
  },
  async getRun(rid) {
    for (let attempt = 0; attempt < 12; attempt++) {
      const row = await json<WireRun>(runPath(rid));
      const schedule = await json<WireBoard>(`${runPath(rid)}/schedule`);
      if (row.run_id === schedule.run_id && row.seq === schedule.seq && row.revision === schedule.revision) {
        return snapshot(row, schedule, await httpApi.getDataset(row.dataset_fingerprint));
      }
    }
    throw new ApiError('SNAPSHOT_INCONSISTENT', 'Stav běhu se mění. Zkuste obnovení.');
  },
  getEvents: eventHistory,
  subscribe(rid, after, emit, onDisconnect) {
    const controller = new AbortController();
    void serveEvents(rid, after, controller.signal, emit).catch(() => {
      if (!controller.signal.aborted) onDisconnect();
    });
    return () => controller.abort();
  },
  async sendCommand(rid, cmd) {
    await live.command(rid, 'CANCEL', cmd.request_id);
    return { accepted: true };
  },
  async getCase(rid, caseId) {
    const c = await json<WireCase>(`${runPath(rid)}/cases/${id(caseId)}`);
    return {
      recovery: c.board_hash ? c : undefined,
      run_id: rid, board_revision: c.revision, reason_code: c.reason, summary: c.reason ?? 'Běh čeká na rozhodnutí.',
      case: { case_id: c.case_id, status: 'WAITING_FOR_HUMAN', escalated: true, type: 'HUMAN_HANDOFF', rule: '—',
        event_ids: c.unassigned_event_ids, affected_count: c.unassigned_event_ids.length, last_failure: null,
        attempts: { used: c.failed_attempts, limit: c.failed_attempts+c.remaining_attempts } },
      party_agent_ids: [], group_ids: [], facts: [], unknowns: [], arguments: [], closure: null,
      history: c.history.map(item => ({ actor_id: 'coordinator', text: `#${item.seq} · ${item.stage}${item.source ? ` · ${item.source}` : ''}`, result: item.status ?? '—' })),
      alternatives: [], decisions: [],
      allowed_actions: c.legal_actions.map(action => ({ action: action as DecisionAction, allowed: true, impact: action })),
    } satisfies CaseDossier;
  },
  async caseWork(rid, caseId, body) {
    const job=await complete(await json<Job>(`${runPath(rid)}/cases/${id(caseId)}/work`,post(body)),240);
    return { status:job.outcome ?? 'READY', child_run_id:job.child_run_id ?? undefined };
  },
  async decide(rid, caseId, req) {
    if (!['DEFER', 'ABORT', 'RESUME'].includes(req.action)) return unsupported();
    const path = `${runPath(rid)}/cases/${id(caseId)}`;
    const current = await json<WireCase>(path);
    if (current.revision !== req.expected_board_revision) return {
      request_id: req.request_id, outcome: 'STALE_REVISION', message: 'Případ byl mezitím změněn.', board_revision: current.revision,
    };
    await complete(await json<Job>(`${path}/decision`, post({ request_id: req.request_id,
      expected_seq: current.seq, expected_revision: current.revision, action: req.action })));
    return { request_id: req.request_id, outcome: 'ACCEPTED', message: 'Backend rozhodnutí zpracoval.', board_revision: current.revision };
  },
  listFeedback: async () => [],
  postFeedback: unsupported,
  confirmFeedback: unsupported,
  async getResult(rid) {
    const data = await json<{ run: WireRun; validation: { complete: boolean; valid: boolean; missing: string[];
      violations: { rule: string; events: string[]; detail: string }[];
      retained_scope_validation?: RetainedScopeValidation | null };
      quality: Record<string, unknown> | null;
      constraint_statistics?: ConstraintStatistics | null;
      export_available: boolean }>(`${runPath(rid)}/result`);
    const run = await httpApi.getRun(rid);
    const v = data.validation;
    const validation: RunResult['validation'] = {
      total: data.run.total, assigned: data.run.assigned, missing_event_ids: v.missing,
      hard_violations: v.violations.map(item => ({ ...item, type: item.rule, event_ids: item.events, message: item.detail })),
      by_rule: {}, independent_replay: v.valid ? 'PASSED' : 'FAILED',
    };
    for (const item of validation.hard_violations) validation.by_rule[item.rule] = (validation.by_rule[item.rule] ?? 0) + 1;
    return {
      run, validation, verdict: run.config.mode === 'validate_existing' ? 'VALIDATION_REPORT' : v.valid && v.complete
        ? 'VALID_COMPLETE' : !v.complete ? 'INCOMPLETE' : 'INVALID',
      soft_metrics: data.quality ? Object.entries(data.quality).filter((entry): entry is [string, number] => typeof entry[1] === 'number')
        .map(([name, value]) => ({ name, value, unit: '', definition: '' })) : null,
      backend_version: version, git_revision: null, files: [], exportAvailable: data.export_available,
      qualityReport: data.quality, constraintStatistics: data.constraint_statistics ?? null,
      scopeReview: data.run.scope_review,
      retainedScopeValidation: v.retained_scope_validation ?? data.run.scope_review?.retained_validation ?? null,
    };
  },
};
