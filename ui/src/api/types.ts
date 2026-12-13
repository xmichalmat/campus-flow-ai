// Proposed UI <-> backend integration contract (UI spec §10). It does not describe existing endpoints.
// A real adapter implements the `Api` interface below; the components are not rewritten when it is connected.

export type Id = string;

// ---------- Dataset (GET /datasets/{snapshot_id}) ----------

export interface Period { period_id: number; start_minute: number; end_minute: number }
export interface Calendar { days: number[]; periods: Period[] } // day 0 = Monday ... 6 = Sunday
export interface Building { building_id: Id; name: string }
export interface Room { room_id: Id; name: string; building_id: Id; capacity: number }
export interface Teacher { teacher_id: Id; name: string }
export interface Group { group_id: Id; name: string; student_count: number }
// Provisional synthetic demo fixture only (not a mandatory field of campusflowai/1.0 import contract).
export interface Student { student_id: Id; name: string; group_id: Id; section_ids: Id[] }
export interface Agent { agent_id: Id; topic: string; group_id: Id | null; role: 'planner' | 'arbiter' }
export interface Course { course_id: Id; name: string; parent_course_id: Id | null }
export type Priority = 'P' | 'PV' | 'V';
export interface Component {
  component_id: Id;
  course_id: Id;
  name: string;
  activity: string | null;
  owner_agent_id: Id;
  teacher_ids: Id[];
  memberships: { group_id: Id; priority: Priority }[];
}
export interface Section { section_id: Id; component_id: Id; name: string; enrolled: number; allowed_room_ids: Id[] }
// A required teaching block. It is not a schedule.
export interface PlanEvent { event_id: Id; section_id: Id; component_id: Id; teacher_ids: Id[]; group_ids: Id[] }
export interface Assignment {
  event_id: Id;
  day: number;
  period_id: number;
  room_id: Id;
  locked?: boolean; // imported hard lock (contract §7.1, H11)
  protected?: boolean; // internal PROTECTED reservation, only if the backend provides it
  move_permit_agent_id?: Id | null; // agent holding a temporary permission to move a PROTECTED reservation
}
export type Solvability = 'NOT_TESTED' | 'FEASIBLE' | 'INFEASIBLE' | 'UNKNOWN';

export interface Dataset {
  snapshot_id: Id;
  name: string;
  dataset_id: string;
  revision: number;
  format_version: string;
  academic_period: string;
  data_kind: string;
  manifest_hash: string;
  local_simulation_allowed?: boolean;
  solvability: Solvability;
  counts: Record<'events' | 'components' | 'sections' | 'groups' | 'students' | 'teachers' | 'agents' | 'buildings' | 'rooms', number>;
  calendar: Calendar;
  buildings: Building[];
  rooms: Room[];
  teachers: Teacher[];
  groups: Group[];
  students?: Student[]; // optional synthetic demo fixture; absent = individual student view unavailable
  agents: Agent[];
  courses: Course[];
  components: Component[];
  sections: Section[];
  events: PlanEvent[];
  existing_schedule: { assignments: Assignment[]; unassigned_event_ids: Id[] } | null;
  mock: boolean;
}

// ---------- Import (POST /datasets/import, GET /imports/{import_id}) ----------

export type GateId = 'G0' | 'G1' | 'G2' | 'G3' | 'G4' | 'G5' | 'G6';
export type GateState = 'PENDING' | 'RUNNING' | 'PASSED' | 'FAILED' | 'SKIPPED' | 'NOT_EVALUATED';
export interface Issue {
  gate?: GateId;
  code: string;
  message: string;
  severity: 'ERROR' | 'WARNING' | 'INFO';
  file?: string;
  pointer?: string; // JSON Pointer
  entity_id?: Id;
}
export interface ImportRequest { files: File[]; mock_scenario?: string }
export interface SimulationCandidate {
  fingerprint: string; dataset_id: string; name: string; revision: number;
  data_kind: 'hybrid'; purpose: string; scope: 'local-only';
}

export interface SimulationReceipt {
  grant_id: Id; import_id: Id; authorized_by: string;
  authorized_at: string; expires_at: string; revoked_at: string | null;
}

export interface ImportReport {
  local_simulation_allowed?: boolean;
  candidate?: SimulationCandidate | null;
  simulation_receipt?: SimulationReceipt | null;
  authorization_status?: 'REQUIRED' | 'AUTHORIZED' | 'EXPIRED' | 'REVOKED' | null;
  import_id: Id;
  file_name: string;
  status: 'UPLOADING' | 'VALIDATING' | 'ACCEPTED' | 'REJECTED';
  gates: { gate: GateId; state: GateState }[];
  issues: Issue[];
  snapshot_id: Id | null;
  mock: boolean;
}

// ---------- Runtime capabilities (GET /capabilities) ----------

export type Mode = 'fresh' | 'replan' | 'validate_existing';
export type Planner = 'centralized' | 'multiagent';
export interface Capabilities {
  backend_version: string;
  git_revision: string | null;
  mock: boolean;
  modes: Mode[];
  planners: Planner[];
  commands: { stop: boolean; pause: boolean };
  penalize_changes: boolean;
  time_budget_s?: { min: number; max: number; default: number }; // absent = the runtime has no time budget setting
  mock_scenarios?: { id: string; label: string }[];
  // Provisional UI 1.1 mock capabilities (not an agreed backend contract yet).
  demo_run_scenarios?: { id: string; label: string; description: string }[];
  method_profiles?: { id: string; label: string; supported: boolean; reason?: string }[];
  soft_weight_controls?: { id: 'travel' | 'gaps'; label: string; supported: boolean; reason?: string }[];
  supports_seed?: boolean;
  supports_conflict_limit?: boolean;
  supports_manual_proposal?: boolean;
  supports_assistant_mock?: boolean;
  runtimeNotice?: string;
}

// ---------- Run (POST /runs, GET /runs/{run_id}) ----------

export interface RunConfig {
  mode: Mode;
  planner: Planner | null;
  time_budget_s: number | null;
  penalize_changes: boolean | null;
  parent_run_id?: Id | null;
  parent_case_id?: Id | null;
  feedback_ids?: Id[];
  // Provisional UI 1.1 mock parameters (clearly marked as demo configuration).
  seed?: number | null;
  max_conflict_attempts?: number | null;
  method_profile?: string | null;
  soft_weights?: { travel?: number; gaps?: number } | null;
  provider_profile_id?: string | null;
  decision_temperature?: number | null;
  demo_run_scenario?: string | null;
}
export type RunStatus = 'STARTING' | 'RUNNING' | 'WAITING_FOR_HUMAN' | 'PAUSED' | 'VALIDATING' | 'STOPPING' | 'STOPPED' | 'FINISHED' | 'FAILED' | 'TIMEOUT';
export const TERMINAL: RunStatus[] = ['STOPPED', 'FINISHED', 'FAILED', 'TIMEOUT'];
export type AgentStateCode = 'IDLE' | 'LOCAL_SEARCH' | 'NEGOTIATING' | 'WAITING_REPLY' | 'ARBITRATION' | 'DONE' | 'ERROR';
export interface AgentState { agent_id: Id; state: AgentStateCode; action: string | null; policy: string | null }
export interface Proposal { proposal_id: Id; agent_id: Id; assignments: Assignment[] }
export type CaseStatus = 'OPEN' | 'NEGOTIATING' | 'ARBITRATION' | 'WAITING_FOR_HUMAN' | 'VERIFYING' | 'RESOLVED';
export interface ConflictCase {
  case_id: Id;
  type: string; // room | teacher | student | availability | capacity | equipment | transfer | lock | ...
  rule: string; // H01-H11 as defined by the data contract
  status: CaseStatus;
  escalated: boolean;
  event_ids: Id[];
  affected_count: number | null;
  last_failure: string | null;
  attempts: { used: number; limit: number } | null;
  transfer?: { from_building_id: Id; to_building_id: Id; available_min: number; required_min: number };
}
export interface Violation { rule: string; type: string; event_ids: Id[]; message: string }
export interface Validation {
  total: number;
  assigned: number;
  missing_event_ids: Id[];
  hard_violations: Violation[];
  by_rule: Record<string, number>;
  independent_replay: 'PASSED' | 'FAILED' | 'NOT_RUN';
}
export interface Metrics {
  solver_ops: number | null;
  offers: number | null;
  vetoes: number | null;
  agreements: number | null;
  llm_calls: number | null;
  llm_tokens: number | null;
  llm_latency_ms: number | null;
  budget_remaining_s: number | null;
}
export interface Participation {
  status?: string;
  llm_attempted?: number;
  llm_consumed?: number;
  llm_affected_commits?: number;
  quality_model_guided_probes?: number;
  fallback_commits?: number;
  deterministic_commits?: number;
  last_chance_attempts?: number;
  last_chance_commits?: number;
}

export interface RunSnapshot {
  run_id: Id;
  parent_run_id: Id | null;
  parent_case_id: Id | null;
  active_child_run_id?: Id | null;
  deferred_events?: Id[];
  scope_review?: ScopeReview | null;
  snapshot_id: Id;
  config: RunConfig;
  mock: boolean;
  status: RunStatus;
  runtimeStatus?: string;
  participation?: Participation | null;
  phase: string | null;
  solver_status: string | null;
  started_at: string;
  finished_at: string | null;
  cursor: number; // seq of the last applied event
  board_revision: number;
  board: Record<Id, Assignment>; // committed state of the shared board
  reference: Record<Id, Assignment> | null; // reference state for "moved" (the existing schedule in replan)
  proposals: Proposal[]; // proposals, never committed reservations
  agents: AgentState[];
  conflicts: ConflictCase[];
  metrics: Metrics;
  validation: Validation | null;
}
export interface RunSummary {
  run_id: Id;
  parent_run_id: Id | null;
  parent_case_id: Id | null;
  snapshot_id: Id;
  mode: Mode;
  status: RunStatus;
  started_at: string;
  // Provisional enrichment for History & Dashboard.
  planner?: Planner | null;
  dataset_name?: string;
  dataset_revision?: number;
  finished_at?: string | null;
  verdict?: Verdict | null;
}

// ---------- Events (GET /runs/{run_id}/events) ----------

export type DecisionSource = 'LLM' | 'DETERMINISTIC' | 'FORCED' | 'FALLBACK' | 'MOCK_REPLAY' | 'HUMAN' | 'SYSTEM';
export interface RunEvent {
  schema_version: 'ui-events/1.0';
  run_id: Id;
  seq: number; // monotonic within a run
  timestamp: string;
  type: string;
  board_revision: number;
  actor_id: Id | null;
  decision_source: DecisionSource | null;
  case_id?: Id | null;
  iteration?: number | null; // optional negotiation/solver iteration when reported by backend
  payload: Record<string, any>;
}

// ---------- Escalation and human decision ----------

export type DecisionAction = 'DEFER' | 'ABORT' | 'RESUME' | 'APPROVE_ALTERNATIVE' | 'REJECT_ALTERNATIVE' | 'REQUEST_ALTERNATIVE' | 'ADD_PREFERENCE' | 'KEEP_OPEN' | 'TERMINATE_RUN' | 'APPROVE_UNLOCK';
export type DecisionState = 'ACCEPTED' | 'VERIFYING' | 'APPLIED' | 'REJECTED' | 'REQUIRES_NEW_RUN';
export interface Alternative {
  alternative_id: Id;
  title: string;
  changes: { event_id: Id; from: Assignment | null; to: Assignment }[];
  impacts: string[];
  preconditions: string[];
  verification: 'VERIFIED' | 'UNVERIFIED' | 'FAILED';
  rejected?: boolean;
}
export type CaseWorkAction = 'DIAGNOSE' | 'ADVISE' | 'START_NEW_ROUND' | 'CONTINUE_ROUND' | 'APPLY_CANDIDATE' | 'EXCLUDE_FOR_MANUAL_WORK';
export interface CaseWorkInput {
  action: CaseWorkAction; expected_seq: number; expected_revision: number; board_hash: string;
  reference_id?: string; confirmed?: boolean; event_ids?: string[]; reason_code?: string; reason?: string; request_id?: string;
}
interface RecoveryAssignment { event_id: string; day: number; period: number; room_id: string }
interface RecoveryEvent { event_id: string; name: string; owner: string; placements: number; locked: boolean; rules?: string[]; section?: string; students?: number; teachers?: number }
interface RecoveryRound { round_id: string; round_number: number; allowance: number; failures: number; status: string }
export interface RetainedScopeValidation {
  valid: boolean;
  complete_in_adjusted_scope: boolean;
  hard_violations: { rule: string; events: string[]; detail: string }[];
  missing_active_events: string[];
  deferred_events: string[];
  original_total: number;
  adjusted_total: number;
  assigned: number;
}
export interface DeferralStep {
  step: number;
  parent_run_id: Id;
  source_board_hash: string;
  source_revision: number;
  section: string;
  name: string;
  events: string[];
  assigned_events: string[];
  reason_code?: string | null;
  reason?: string;
}
export interface ScopeReview {
  original_total: number; active_total: number; assigned: number; required_manual: number; active_valid: boolean;
  active_complete?: boolean; original_complete?: boolean;
  continued_scheduling?: boolean; newly_scheduled_after_deferral?: number;
  events: string[]; step_events?: string[]; remaining_active: string[]; parent_run_id: Id; root_run_id?: Id;
  scope_fingerprint?: string;
  deferral_history?: DeferralStep[];
  retained_validation?: RetainedScopeValidation;
}
export interface RecoveryEvidence {
  packet_id: string; targets: RecoveryEvent[]; blockers: RecoveryEvent[]; parties: string[];
  attempts: { status: string; scope: string[]; revision: number; solver_limit: number }[];
  candidates: { candidate_id: string; kind: string; newly_assigned: number; remaining: number; moves: number;
    students: number; teachers: number; gap_delta: number; travel_delta: number; required_owners: string[]; executable: boolean;
    before_after: { event_id: string; before: RecoveryAssignment | null; after: RecoveryAssignment }[] }[];
  exclusions: (Omit<ScopeReview, 'parent_run_id'> & { proposal_id: string; name: string; section?: string; owner: string;
    cumulative_deferred?: string[]; will_continue?: boolean;
    assigned_events: string[]; eligible: boolean; blockers: string[]; students: number; teachers?: number; required_owners: string[] })[];
  next_round: { plan_id: string; scopes: { scope: string[]; avoid: [number,number][]; seconds: number }[] } | null;
}
export interface CaseRecovery {
  seq: number; board_hash: string; recovery_group: string[]; round_history: RecoveryRound[]; current_round: RecoveryRound | null;
  global_budget: { operations?: number; calls?: number; seconds?: number }; work_status: string | null;
  read_only: boolean; evidence: RecoveryEvidence | null; evidence_stale: boolean;
  panel: { status: string; recommendation: string | null; baseline: string; differs_from_baseline?: boolean;
    evidence?: Record<string, { metric: string; value: unknown }>;
    votes: { role: string; status: string; configured_model?: string; actual_model?: string; candidate_id?: string; supporting_fact_ids?: string[] }[] } | null;
}

export interface CaseDossier {
  recovery?: CaseRecovery;
  case: ConflictCase;
  run_id: Id;
  board_revision: number;
  reason_code: string | null; // e.g. HUMAN_INTERVENTION_REQUIRED
  summary: string;
  party_agent_ids: Id[];
  group_ids: Id[];
  facts: { text: string; verified: boolean }[];
  unknowns: string[];
  arguments: { agent_id: Id; text: string; verified: boolean }[];
  history: { actor_id: Id; text: string; result: string }[];
  closure: { infeasible_proven: boolean; solver_state: string | null; budget_exhausted: boolean } | null;
  alternatives: Alternative[];
  allowed_actions: { action: DecisionAction; allowed: boolean; reason?: string; requires_comment?: boolean; needs_alternative?: boolean; impact: string }[];
  decisions: { request_id: string; action: DecisionAction; alternative_id?: Id; comment?: string; at: string; state: DecisionState; handoff_id?: Id }[];
}
export interface DecisionRequest { request_id: string; expected_board_revision: number; action: DecisionAction; alternative_id?: Id; comment?: string }
export interface DecisionReply {
  request_id: string;
  outcome: 'ACCEPTED' | 'REJECTED' | 'STALE_REVISION' | 'FORBIDDEN' | 'REQUIRES_NEW_RUN';
  message: string;
  board_revision: number;
  handoff_id?: Id;
}

// ---------- Feedback ----------

export type FeedbackType = 'COMMENT' | 'PREFER_TIME' | 'PREFER_ROOM' | 'KEEP_ASSIGNMENT' | 'REVIEW_CONFLICT';
export type FeedbackStatus = 'DRAFT' | 'SUBMITTED' | 'ACCEPTED_FOR_REPLAN' | 'REJECTED' | 'APPLIED' | 'NOT_APPLIED';
export type FeedbackScope = 'SCHEDULE' | 'EVENTS' | 'GROUP' | 'TEACHER' | 'ROOM';
export interface FeedbackRequest {
  request_id: string;
  snapshot_id: Id;
  board_revision: number;
  scope: FeedbackScope;
  target_id?: Id; // the group, teacher or room when the scope names one
  event_ids: Id[];
  type: FeedbackType;
  requested?: { day?: number; period_id?: number; room_id?: Id };
  text: string;
}
export interface Feedback extends Omit<FeedbackRequest, 'request_id'> {
  feedback_id: Id;
  run_id: Id;
  author: string;
  created_at: string;
  status: FeedbackStatus;
  // Structured interpretation from the backend. Valid only after explicit confirmation by the user.
  interpretation: { kind: 'SOFT_PREFERENCE' | 'DIAGNOSTIC_QUERY' | 'NEEDS_NEW_DATASET'; text: string; confirmed: boolean } | null;
  outcome_reason: string | null;
}

// ---------- Result (GET /runs/{run_id}/result) ----------

export type Verdict = 'VALID_COMPLETE' | 'INCOMPLETE' | 'INVALID' | 'UNKNOWN' | 'STOPPED' | 'FAILED' | 'TIMEOUT' | 'UNRESOLVED_ESCALATION' | 'VALIDATION_REPORT';
export interface ResultFile { name: string; content: string; incomplete: boolean; mime_type?: string; draft?: boolean }
export interface HardRuleStat {
  rule: string;
  label: string;
  evaluated_instances: number;
  satisfied_instances: number;
  violated_instances: number;
  checker_violations: number;
  full_catalog_checker_violations: number;
  compliance_percentage: number | null;
  applicable: boolean;
  violations: { events: string[]; detail: string }[];
}
export interface TeacherPrefStat {
  teacher_id: string;
  teacher_alias: string;
  preferred_periods: number[];
  evaluated: number;
  satisfied: number;
  violated: number;
  not_applicable: number;
  not_evaluated_missing: number;
  satisfaction_percentage: number | null;
}
export interface ViolatedPreferenceEvent {
  event_id: string;
  course_id: string;
  course_name: string;
  section_id: string;
  teacher_id: string;
  teacher_alias: string;
  day: number;
  period: number;
  room_id: string;
  preferred_periods: number[];
}
export interface ConstraintStatistics {
  statistics_version: string;
  run_id: string;
  dataset_fingerprint: string;
  dataset_revision: number;
  scope_fingerprint: string | null;
  schedule_digest: string;
  completeness: {
    original_total: number;
    original_assigned: number;
    original_complete: boolean;
    original_percentage: number | null;
    retained_total: number;
    retained_assigned: number;
    retained_complete: boolean;
    retained_percentage: number | null;
    retained_scope_valid: boolean;
    deferred_count: number;
    deferred_events: string[];
    unscheduled_active_count: number;
    unscheduled_active_events: string[];
    duplicate_or_invalid_count: number;
    has_deferred: boolean;
  };
  hard_constraints: {
    scope: 'full_catalog' | 'retained_scope';
    independent_checker_valid: boolean;
    full_catalog_valid: boolean;
    active_checker_violations: number;
    retained_scope_checker_violations: number;
    full_catalog_checker_violations: number;
    evaluated_instances: number;
    satisfied_instances: number;
    violated_instances: number;
    compliance_percentage: number | null;
    by_rule: HardRuleStat[];
  };
  soft_preferences: {
    definition: string;
    applicable: boolean;
    evaluated_instances: number;
    satisfied_instances: number;
    violated_instances: number;
    not_applicable_events: number;
    not_evaluated_missing: number;
    not_evaluated_deferred: number;
    not_evaluated_unscheduled_active: number;
    satisfaction_percentage: number | null;
    measure_potential_preference_violations: number;
    by_teacher: TeacherPrefStat[];
    violated_events: ViolatedPreferenceEvent[];
  };
  objective_metrics: {
    student_idle_minutes: { value: number; unit: string };
    teacher_idle_minutes: { value: number; unit: string };
    total_travel_minutes: { value: number; unit: string };
    teacher_preference_violations: { value: number; unit: string };
    unused_booked_seats: { value: number; unit: string };
  };
}

export interface RunResult {
  run: RunSnapshot;
  verdict: Verdict;
  validation: Validation;
  soft_metrics: { name: string; value: number; unit: string; definition: string }[] | null;
  backend_version: string;
  git_revision: string | null;
  files: ResultFile[];
  exportAvailable?: boolean;
  qualityReport?: Record<string, unknown> | null;
  constraintStatistics?: ConstraintStatistics | null;
  scopeReview?: ScopeReview | null;
  retainedScopeValidation?: RetainedScopeValidation | null;
}

// ---------- Provisional UI 1.1 mock extensions (manual move proposal & assistant mock) ----------

export interface ManualProposalRequest {
  request_id: string;
  snapshot_id: Id;
  expected_board_revision: number;
  event_id: Id;
  day: number;
  period_id: number;
  room_id: Id;
  reason?: string;
}

export interface ManualProposalReply {
  request_id: string;
  outcome: 'ACCEPTED_AS_PROPOSAL' | 'REJECTED' | 'STALE_REVISION';
  proposal_id?: Id;
  message: string;
  code?: string;
  board_revision: number;
  requires_new_dataset?: boolean;
  mock: true;
}

export type AssistantKind = 'HARD_UNAVAILABILITY' | 'SOFT_PREFERENCE' | 'NEEDS_CLARIFICATION' | 'UNSUPPORTED';

export interface AssistantParseRequest {
  snapshot_id: Id;
  run_id?: Id | null;
  board_revision?: number | null;
  text: string;
  context_event_id?: Id | null;
}

export interface AssistantInterpretation {
  kind: AssistantKind;
  summary: string;
  mock_interpretation: true;
  pattern_id: string | null;
  target_type?: 'ROOM' | 'COURSE' | 'EVENT' | 'TEACHER';
  target_id?: Id;
  target_label?: string;
  event_ids?: Id[];
  day?: number | null;
  period_id?: number | null;
  room_id?: Id | null;
  clarification_prompt?: string;
  next_step: 'NEEDS_NEW_DATASET' | 'FEEDBACK_FLOW' | 'CLARIFY' | 'NONE';
  warnings: string[];
}

// ---------- Adapter interface ----------

export class ApiError extends Error {
  constructor(public code: string, message: string, public issues: Issue[] = []) {
    super(message);
  }
}

export interface Api {
  getCapabilities(): Promise<Capabilities>; // GET /capabilities
  importDataset(req: ImportRequest): Promise<{ import_id: Id }>; // POST /datasets/import
  grantLocalSimulation?(import_id: Id, fingerprint: string): Promise<void>;
  revokeLocalSimulation?(import_id: Id, fingerprint: string, grantId: Id): Promise<void>;
  getImport(import_id: Id): Promise<ImportReport>; // GET /imports/{import_id}
  getDataset(snapshot_id: Id): Promise<Dataset>; // GET /datasets/{snapshot_id}
  checkRun(snapshot_id: Id, config: RunConfig): Promise<{ g6: GateState; blocking: Issue[] }>; // gate G6 after the mode is chosen
  startRun(snapshot_id: Id, config: RunConfig, request_id: string): Promise<{ run_id: Id }>; // POST /runs
  listRuns(): Promise<RunSummary[]>;
  getRun(run_id: Id): Promise<RunSnapshot>; // GET /runs/{run_id}
  getEvents(run_id: Id, after_seq: number): Promise<RunEvent[]>; // GET /runs/{run_id}/events?after=
  // Provisional atomic snapshot + history up to snapshot.cursor to prevent gaps between parallel requests.
  getRunSnapshotWithHistory?(run_id: Id): Promise<{ snapshot: RunSnapshot; events: RunEvent[] }>;
  // Live stream after the given cursor. Returns an unsubscribe function.
  subscribe(run_id: Id, after_seq: number, onEvent: (e: RunEvent) => void, onDisconnect: () => void): () => void;
  sendCommand(run_id: Id, cmd: { command: 'STOP'; request_id: string }): Promise<{ accepted: boolean }>; // POST /runs/{run_id}/commands
  caseWork?(run_id: Id, case_id: Id, input: CaseWorkInput & { request_id: string }): Promise<{ status: string; child_run_id?: Id }>;
  getCase(run_id: Id, case_id: Id): Promise<CaseDossier>; // GET /runs/{run_id}/cases/{case_id}
  decide(run_id: Id, case_id: Id, req: DecisionRequest): Promise<DecisionReply>; // POST .../decision
  listFeedback(run_id: Id): Promise<Feedback[]>;
  postFeedback(run_id: Id, req: FeedbackRequest): Promise<Feedback>; // POST /runs/{run_id}/feedback
  confirmFeedback(run_id: Id, feedback_id: Id): Promise<Feedback>; // confirm the interpretation
  getResult(run_id: Id): Promise<RunResult>; // GET /runs/{run_id}/result
  // Provisional mock-only utilities & UI 1.1 demo flows:
  resetDemoData?(): Promise<void>;
  simulateDisconnect?(run_id: Id): void;
  proposeManualMove?(run_id: Id, req: ManualProposalRequest): Promise<ManualProposalReply>;
  parseAssistantQuery?(req: AssistantParseRequest): Promise<AssistantInterpretation>;
}
