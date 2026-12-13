// In-browser mock backend (UI 1.1 Mock MVP). Implements the `Api` interface.
// Keeps state in versioned safe storage (cfai.mock) so it survives a page reload in the same tab.
// Texts returned here are Czech on purpose: they stand in for content a future backend would send.
import { parseMockAssistantQuery } from '../../assistant/parser';
import { buildScheduleCsv, CSV_MIME } from '../../export/csv';
import { label } from '../../i18n';
import { applyEvent } from '../../run/reducer';
import { evaluateSettingsPolicy, loadDemoSettings } from '../../settings/model';
import { safeSha256 } from '../../utils/crypto';
import { readVersioned, removeStoredKey, writeVersioned, type StorageLike } from '../../utils/storage';
import {
  ApiError, TERMINAL,
  type Api, type Capabilities, type CaseDossier, type Dataset, type DecisionReply, type Feedback, type GateId, type GateState,
  type Id, type ImportReport, type Issue, type ManualProposalReply, type ManualProposalRequest, type ResultFile,
  type RunConfig, type RunEvent, type RunResult, type RunSnapshot, type Verdict,
} from '../types';
import { buildDataset, DEMO_RUN_SCENARIOS, labDossier, REJECT_ISSUES, SCENARIO_LABELS, validate, type ScenarioId } from './fixture';
import { afterDecision, runScript, stopSteps, type Step } from './scripts';

interface ImportRec { started: number; scenario: ScenarioId; file_name: string; hash: string; hash_available: boolean; snapshot_id: Id }
interface RunRec { snapshot: RunSnapshot; log: RunEvent[]; queue: Step[]; dossiers: Record<Id, CaseDossier> }
interface MockState { n: number; imports: Record<Id, ImportRec>; runs: Record<Id, RunRec>; feedback: Feedback[]; replies: Record<string, any> }

type Store = StorageLike;
export const MOCK_STORAGE_KEY = 'cfai.mock';
const MOCK_STORAGE_VERSION = 1;
const GATES: GateId[] = ['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6'];
const BACKEND_VERSION = 'mock-1.1';

export async function sha256(text: string): Promise<string> {
  const res = await safeSha256(text);
  if (!res.ok) throw new Error(res.reason);
  return res.hash;
}

const CAPS: Capabilities = {
  backend_version: BACKEND_VERSION,
  git_revision: null,
  mock: true,
  modes: ['fresh', 'replan', 'validate_existing'],
  planners: ['multiagent', 'centralized'],
  commands: { stop: true, pause: false },
  penalize_changes: true,
  time_budget_s: { min: 10, max: 3600, default: 120 },
  mock_scenarios: SCENARIO_LABELS,
  demo_run_scenarios: DEMO_RUN_SCENARIOS,
  method_profiles: [
    { id: 'multiagent-rule-demo', label: 'Víceagentní pravidlový (DEMO)', supported: true },
    { id: 'multiagent-llm-demo', label: 'Víceagentní LLM-asistovaný (DEMO konfigurace)', supported: true },
    { id: 'centralized-cpsat-demo', label: 'Centralizovaný CP-SAT (DEMO)', supported: true },
    { id: 'independent-baseline', label: 'Nezávislá baseline (nepodporováno v mocku)', supported: false, reason: 'Vyžaduje skutečný benchmarkový engine mimo mock režim.' },
  ],
  soft_weight_controls: [
    { id: 'travel', label: 'Penalizace přesunů mezi budovami', supported: false, reason: 'Cestovní matice není součástí aktuálního demo datasetu.' },
    { id: 'gaps', label: 'Minimalizace mezer v rozvrhu', supported: false, reason: 'Demo přehrávání neoptimalizuje mezery v rozvrhu.' },
  ],
  supports_seed: true,
  supports_conflict_limit: true,
  supports_manual_proposal: true,
  supports_assistant_mock: true,
};

function emptyState(): MockState {
  return { n: 0, imports: {}, runs: {}, feedback: [], replies: {} };
}

function migrateLegacyMockState(raw: unknown): MockState | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Partial<MockState>;
  if (typeof obj.n === 'number' && obj.imports && obj.runs && Array.isArray(obj.feedback) && obj.replies) {
    return { n: obj.n, imports: obj.imports, runs: obj.runs, feedback: obj.feedback, replies: obj.replies };
  }
  return null;
}

interface SubscriptionEntry {
  onEvent: (e: RunEvent) => void;
  onDisconnect: () => void;
}

export function createMockApi(opts: { storage?: Store | null; speed?: number; crypto?: Crypto } = {}): Api {
  const storage = opts.storage ?? null;
  const speed = opts.speed ?? 1;
  const cryptoObj = opts.crypto;

  const loaded = readVersioned<MockState>(storage, MOCK_STORAGE_KEY, MOCK_STORAGE_VERSION, emptyState(), migrateLegacyMockState);
  let st: MockState = loaded.value;
  const save = () => writeVersioned(storage, MOCK_STORAGE_KEY, MOCK_STORAGE_VERSION, st);

  const subs = new Map<Id, Set<SubscriptionEntry>>();
  const timers = new Map<Id, ReturnType<typeof setTimeout>>();
  const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

  const dataset = (snapshot_id: Id): Dataset => {
    const imp = Object.values(st.imports).find(i => i.snapshot_id === snapshot_id);
    if (!imp) throw new ApiError('UNKNOWN_SNAPSHOT', `Snapshot ${snapshot_id} neexistuje.`);
    return buildDataset(imp.scenario, imp.snapshot_id, imp.hash);
  };
  const run = (run_id: Id): RunRec => {
    const r = st.runs[run_id];
    if (!r) throw new ApiError('UNKNOWN_RUN', `Běh ${run_id} neexistuje.`);
    return r;
  };

  function computeVerdict(snap: RunSnapshot, validation: RunResult['validation']): Verdict {
    const complete = validation.missing_event_ids.length === 0;
    if (snap.status === 'STOPPED') return 'STOPPED';
    if (snap.status === 'TIMEOUT') return 'TIMEOUT';
    if (snap.status === 'FAILED') return 'FAILED';
    if (snap.config.mode === 'validate_existing') return 'VALIDATION_REPORT';
    if (snap.conflicts.some(c => c.escalated && c.status !== 'RESOLVED')) return 'UNRESOLVED_ESCALATION';
    if (!complete) return 'INCOMPLETE';
    if (validation.hard_violations.length) return 'INVALID';
    if (validation.independent_replay === 'PASSED') return 'VALID_COMPLETE';
    return 'UNKNOWN';
  }

  function triggerDisconnect(run_id: Id) {
    const entries = [...(subs.get(run_id) ?? [])];
    entries.forEach(entry => entry.onDisconnect());
  }

  function emit(rec: RunRec, step: Step) {
    if (step.type === '@DISCONNECT') {
      triggerDisconnect(rec.snapshot.run_id);
      return;
    }
    const { bump, delay, ...rest } = step;
    const snap = rec.snapshot;
    const e: RunEvent = {
      schema_version: 'ui-events/1.0',
      run_id: snap.run_id,
      seq: snap.cursor + 1,
      timestamp: new Date().toISOString(),
      board_revision: snap.board_revision + (bump ? 1 : 0),
      ...rest,
    };
    if (e.type === '@VALIDATE') {
      e.type = 'VALIDATION_FINISHED';
      e.payload = { validation: validate(dataset(snap.snapshot_id), snap.board, 'PASSED') };
    }
    rec.snapshot = applyEvent(snap, e).snapshot;
    rec.log.push(e);
    // Backend-side effects: the escalation dossier and the decision state.
    const c = rec.snapshot.conflicts.find(x => x.case_id === e.case_id);
    if (e.type === 'HUMAN_INTERVENTION_REQUIRED' && c) rec.dossiers[c.case_id] = labDossier(snap.run_id, c, e.board_revision);
    const dos = e.case_id ? rec.dossiers[e.case_id] : undefined;
    if (e.type === 'HUMAN_DECISION' && dos) {
      const d = dos.decisions.find(x => x.request_id === e.payload.request_id);
      if (d) d.state = e.payload.state;
      if (d && e.payload.state === 'REJECTED') dos.alternatives.forEach(alt => alt.alternative_id === d.alternative_id && (alt.verification = 'FAILED'));
    }
    if (e.type === 'RUN_STATUS' && TERMINAL.includes(e.payload.status)) {
      if (e.payload.status === 'FINISHED') {
        st.feedback.forEach(f => {
          if (snap.config.feedback_ids?.includes(f.feedback_id)) {
            Object.assign(f, { status: 'NOT_APPLIED', outcome_reason: 'Demo režim měkké preference nevyhodnocuje. Připomínka je předána, ale nebyla použita.' });
          }
        });
      }
    }
    save();
    subs.get(snap.run_id)?.forEach(entry => entry.onEvent(clone(e)));
  }

  function pump(rec: RunRec) {
    const id = rec.snapshot.run_id;
    if (timers.has(id) || !rec.queue.length) return;
    timers.set(
      id,
      setTimeout(() => {
        timers.delete(id);
        const step = rec.queue.shift();
        if (step) emit(rec, step);
        pump(rec);
      }, (rec.queue[0].delay ?? 650) * speed),
    );
  }
  const enqueue = (rec: RunRec, steps: Step[], replace = false) => {
    if (replace) {
      clearTimeout(timers.get(rec.snapshot.run_id));
      timers.delete(rec.snapshot.run_id);
      rec.queue = [];
    }
    rec.queue.push(...steps);
    save();
    pump(rec);
  };
  Object.values(st.runs).forEach(pump); // continue replay after a reload in the same session

  function preflight(ds: Dataset, cfg: RunConfig): Issue[] {
    const out: Issue[] = [];
    const ex = ds.existing_schedule;
    const locked = ex?.assignments.filter(x => x.locked) ?? [];
    if (!CAPS.modes.includes(cfg.mode)) out.push({ code: 'UNSUPPORTED_MODE', message: 'Systém tento režim nepodporuje.', severity: 'ERROR' });
    if (cfg.mode !== 'validate_existing' && !cfg.planner) {
      out.push({ code: 'PLANNER_REQUIRED', message: 'Pro plánování musí být vybrán podporovaný plánovač.', severity: 'ERROR' });
    }
    if (cfg.mode !== 'validate_existing' && cfg.planner && !CAPS.planners.includes(cfg.planner)) {
      out.push({ code: 'UNSUPPORTED_PLANNER', message: `Plánovač ${cfg.planner} není podporován.`, severity: 'ERROR' });
    }
    if (cfg.mode !== 'validate_existing' && cfg.time_budget_s != null && CAPS.time_budget_s) {
      if (!Number.isInteger(cfg.time_budget_s) || cfg.time_budget_s < CAPS.time_budget_s.min || cfg.time_budget_s > CAPS.time_budget_s.max) {
        out.push({
          code: 'INVALID_TIME_BUDGET',
          message: `Časový rozpočet musí být celé číslo v rozsahu ${CAPS.time_budget_s.min}–${CAPS.time_budget_s.max} s.`,
          severity: 'ERROR',
        });
      }
    }
    if (cfg.seed != null && (!Number.isInteger(cfg.seed) || cfg.seed < 0 || cfg.seed > 2147483647)) {
      out.push({ code: 'INVALID_SEED', message: 'Seed musí být nezáporné celé číslo.', severity: 'ERROR' });
    }
    if (cfg.max_conflict_attempts != null && (!Number.isInteger(cfg.max_conflict_attempts) || cfg.max_conflict_attempts < 1 || cfg.max_conflict_attempts > 20)) {
      out.push({ code: 'INVALID_CONFLICT_LIMIT', message: 'Limit opakovaných konfliktů musí být v rozsahu 1–20.', severity: 'ERROR' });
    }
    if (cfg.method_profile) {
      const mp = CAPS.method_profiles?.find(x => x.id === cfg.method_profile);
      if (mp && !mp.supported) {
        out.push({ code: 'UNSUPPORTED_METHOD_PROFILE', message: mp.reason ?? 'Vybraný profil metody není v mock režimu podporován.', severity: 'ERROR' });
      }
      if (cfg.method_profile === 'multiagent-llm-demo') {
        const settings = loadDemoSettings(storage);
        const policyIssues = evaluateSettingsPolicy(settings, {
          providerId: cfg.provider_profile_id ?? undefined,
          temperature: cfg.decision_temperature ?? settings.decision_temperature,
          requiresLlm: true,
        });
        for (const pi of policyIssues) {
          if (pi.severity === 'ERROR') {
            out.push({ code: pi.code, message: pi.message, severity: 'ERROR' });
          }
        }
      }
    }
    if (cfg.mode === 'fresh' && locked.length) {
      out.push({ code: 'FRESH_WITH_HARD_LOCKS', message: `Vstup obsahuje tvrdé zámky (${locked.length}). Nový rozvrh s nimi nelze spustit.`, severity: 'ERROR', file: 'existing_schedule.json' });
    }
    if (cfg.mode !== 'fresh' && !ex) {
      out.push({ code: 'EXISTING_SCHEDULE_REQUIRED', message: 'Režim vyžaduje existující rozvrh (existing_schedule.json).', severity: 'ERROR' });
    }
    if (cfg.mode === 'replan') {
      locked.forEach((x, i) =>
        locked.slice(i + 1).forEach(y => {
          if (x.day === y.day && x.period_id === y.period_id && x.room_id === y.room_id) {
            out.push({ code: 'CONFLICTING_HARD_LOCKS', message: `Tvrdé zámky ${x.event_id} a ${y.event_id} si odporují. Opravte vstup mimo UI a importujte novou revizi.`, severity: 'ERROR', file: 'existing_schedule.json', entity_id: x.event_id });
          }
        }),
      );
    }
    return out;
  }

  const decidable = (rec: RunRec, case_id: Id) =>
    rec.snapshot.status === 'WAITING_FOR_HUMAN' &&
    rec.snapshot.conflicts.find(x => x.case_id === case_id)?.status === 'WAITING_FOR_HUMAN' &&
    !rec.dossiers[case_id]?.decisions.some(x => x.state === 'ACCEPTED' || x.state === 'VERIFYING');

  const boardOf = (ds: Dataset) => Object.fromEntries((ds.existing_schedule?.assignments ?? []).map(x => [x.event_id, x]));

  async function files(snap: RunSnapshot, ds: Dataset, verdict: Verdict, validation: RunResult['validation']): Promise<ResultFile[]> {
    const incomplete = verdict !== 'VALID_COMPLETE';
    const json = (x: unknown) => JSON.stringify(x, null, 2);
    const report = json({ run_id: snap.run_id, mode: snap.config.mode, config: snap.config, verdict, validation, metrics: snap.metrics, mock: true });
    if (snap.config.mode === 'validate_existing') {
      return [{ name: 'validation_report.json', content: report, incomplete: false, mime_type: 'application/json;charset=utf-8', draft: false }];
    }
    const schedule = json({ format_version: ds.format_version, assignments: Object.values(snap.board), unassigned_event_ids: validation.missing_event_ids });
    const csv = buildScheduleCsv(ds, snap.board, { verdict, validation, mock: true });
    const hashRes = await safeSha256(schedule, cryptoObj);
    const imp = Object.values(st.imports).find(i => i.snapshot_id === snap.snapshot_id);
    const manifest = json({
      format_version: ds.format_version,
      run_id: snap.run_id,
      parent_run_id: snap.parent_run_id,
      input_manifest_sha256: imp && !imp.hash_available ? null : ds.manifest_hash,
      schedule_sha256: hashRes.ok ? hashRes.hash : null,
      checksum_status: hashRes.ok ? 'COMPUTED' : 'UNAVAILABLE_INSECURE_CONTEXT',
      mode: snap.config.mode,
      complete: validation.missing_event_ids.length === 0,
      valid: verdict === 'VALID_COMPLETE' && validation.independent_replay === 'PASSED' && validation.hard_violations.length === 0 && validation.missing_event_ids.length === 0,
      draft: incomplete,
      backend_version: BACKEND_VERSION,
      git_revision: null,
      created_at: snap.finished_at,
      mock: true,
    });
    return [
      { name: 'schedule.csv', content: csv.content, incomplete, mime_type: CSV_MIME, draft: csv.isDraft },
      { name: 'schedule.json', content: schedule, incomplete, mime_type: 'application/json;charset=utf-8', draft: incomplete },
      { name: 'result_manifest.json', content: manifest, incomplete, mime_type: 'application/json;charset=utf-8', draft: incomplete },
      { name: 'report.json', content: report, incomplete, mime_type: 'application/json;charset=utf-8', draft: incomplete },
    ];
  }

  return {
    async getCapabilities() {
      return CAPS;
    },

    async importDataset(req) {
      const id = `imp-${++st.n}`;
      const scenario = (SCENARIO_LABELS.find(x => x.id === req.mock_scenario)?.id ?? 'valid') as ScenarioId;
      const hashRes = await safeSha256(JSON.stringify(buildDataset(scenario, '', '')), cryptoObj);
      const hash = hashRes.ok ? hashRes.hash : 'SHA256_NEDOSTUPNY_NEZABEZPECENY_KONTEXT';
      st.imports[id] = {
        started: Date.now(),
        scenario,
        file_name: req.files[0]?.name ?? 'ukázkový dataset',
        hash,
        hash_available: hashRes.ok,
        snapshot_id: `snap-${id}`,
      };
      save();
      return { import_id: id };
    },

    async getImport(import_id) {
      const imp = st.imports[import_id];
      if (!imp) throw new ApiError('UNKNOWN_IMPORT', `Import ${import_id} neexistuje.`);
      const done = speed ? Math.floor((Date.now() - imp.started) / (320 * speed)) : 7;
      const failAt = imp.scenario === 'rejected' ? 3 : -1;
      const finished = done >= (failAt >= 0 ? failAt + 1 : 6);
      const gates = GATES.map((gate, i): { gate: GateId; state: GateState } => {
        let state: GateState = i < done ? 'PASSED' : i === done ? 'RUNNING' : 'PENDING';
        if (i === 6) state = 'NOT_EVALUATED';
        else if (failAt >= 0 && i === failAt && i < done) state = 'FAILED';
        else if (failAt >= 0 && i > failAt) state = finished ? 'SKIPPED' : 'PENDING';
        else if (i === 5 && state === 'PASSED' && imp.scenario !== 'locked-conflict') state = 'SKIPPED';
        return { gate, state };
      });
      const status: ImportReport['status'] = !finished ? 'VALIDATING' : failAt >= 0 ? 'REJECTED' : 'ACCEPTED';
      const issues: Issue[] = !finished
        ? []
        : failAt >= 0
          ? REJECT_ISSUES
          : imp.scenario === 'locked-conflict'
            ? [{ code: 'CONFLICTING_HARD_LOCKS', message: 'Tvrdé zámky E:L a E:M obsazují stejnou místnost ve stejném čase. Přeplánování je prokazatelně neřešitelné.', severity: 'WARNING', file: 'existing_schedule.json', entity_id: 'E:L' }]
            : [];
      return { import_id, file_name: imp.file_name, status, gates, issues, snapshot_id: status === 'ACCEPTED' ? imp.snapshot_id : null, mock: true };
    },

    async getDataset(snapshot_id) {
      return dataset(snapshot_id);
    },

    async checkRun(snapshot_id, config) {
      const blocking = preflight(dataset(snapshot_id), config);
      return { g6: blocking.length ? 'FAILED' : 'PASSED', blocking };
    },

    async startRun(snapshot_id, config, request_id) {
      const key = `run:${request_id}`;
      if (st.replies[key]) return st.replies[key];
      const ds = dataset(snapshot_id);
      const blocking = preflight(ds, config);
      if (blocking.length) throw new ApiError('RUN_BLOCKED', 'Běh nelze spustit.', blocking);
      const run_id = `run-${String(++st.n).padStart(3, '0')}`;
      const planning = config.mode !== 'validate_existing';
      const multi = planning && config.planner === 'multiagent';
      const n = (x: number | null) => (planning ? x : null);
      const board = config.mode === 'fresh' ? {} : boardOf(ds);
      const policyLabel =
        config.method_profile === 'multiagent-llm-demo'
          ? 'LLM-asistovaný profil (DEMO konfigurace, bez reálné inference)'
          : 'Přehrávaný scénář (demo)';
      const rec: RunRec = {
        snapshot: {
          run_id,
          parent_run_id: config.parent_run_id ?? null,
          parent_case_id: config.parent_case_id ?? null,
          snapshot_id,
          config,
          mock: true,
          status: 'STARTING',
          phase: null,
          solver_status: null,
          started_at: new Date().toISOString(),
          finished_at: null,
          cursor: 0,
          board_revision: 0,
          board,
          reference: config.mode === 'replan' ? board : null,
          proposals: [],
          agents: multi ? ds.agents.map(x => ({ agent_id: x.agent_id, state: 'IDLE', action: null, policy: policyLabel })) : [],
          conflicts: [],
          metrics: { solver_ops: n(0), offers: multi ? 0 : null, vetoes: multi ? 0 : null, agreements: multi ? 0 : null, llm_calls: null, llm_tokens: null, llm_latency_ms: null, budget_remaining_s: null },
          validation: null,
        },
        log: [],
        queue: runScript(ds, config),
        dossiers: {},
      };
      st.runs[run_id] = rec;
      st.replies[key] = { run_id };
      save();
      pump(rec);
      return { run_id };
    },

    async listRuns() {
      return Object.values(st.runs).map(({ snapshot: s }) => {
        let dsName: string | undefined;
        let dsRev: number | undefined;
        let verdict: Verdict | null = null;
        try {
          const ds = dataset(s.snapshot_id);
          dsName = ds.name;
          dsRev = ds.revision;
          if (TERMINAL.includes(s.status)) {
            const v = s.validation ?? validate(ds, s.board, 'NOT_RUN');
            verdict = computeVerdict(s, v);
          }
        } catch {
          // Keep summary resilient if snapshot metadata is unavailable.
        }
        return {
          run_id: s.run_id,
          parent_run_id: s.parent_run_id,
          parent_case_id: s.parent_case_id,
          snapshot_id: s.snapshot_id,
          mode: s.config.mode,
          planner: s.config.planner,
          status: s.status,
          started_at: s.started_at,
          finished_at: s.finished_at,
          dataset_name: dsName,
          dataset_revision: dsRev,
          verdict,
        };
      });
    },

    async getRun(run_id) {
      return clone(run(run_id).snapshot);
    },

    async getEvents(run_id, after_seq) {
      return clone(run(run_id).log.filter(e => e.seq > after_seq));
    },

    async getRunSnapshotWithHistory(run_id) {
      const rec = run(run_id);
      const snapshot = clone(rec.snapshot);
      const events = clone(rec.log.filter(e => e.seq <= snapshot.cursor));
      return { snapshot, events };
    },

    subscribe(run_id, after_seq, onEvent, onDisconnect) {
      const backlog = clone(run(run_id).log.filter(e => e.seq > after_seq));
      let active = true;
      const entry: SubscriptionEntry = {
        onEvent: (e: RunEvent) => active && onEvent(clone(e)),
        onDisconnect: () => active && onDisconnect(),
      };
      queueMicrotask(() => backlog.forEach(entry.onEvent));
      if (!subs.has(run_id)) subs.set(run_id, new Set());
      subs.get(run_id)!.add(entry);
      return () => {
        active = false;
        subs.get(run_id)?.delete(entry);
      };
    },

    simulateDisconnect(run_id) {
      triggerDisconnect(run_id);
    },

    async sendCommand(run_id, cmd) {
      const rec = run(run_id);
      if (st.replies[`cmd:${cmd.request_id}`]) return { accepted: true };
      if (TERMINAL.includes(rec.snapshot.status) || rec.snapshot.status === 'STOPPING') throw new ApiError('RUN_NOT_ACTIVE', 'Běh už neběží.');
      st.replies[`cmd:${cmd.request_id}`] = true;
      enqueue(rec, stopSteps(), true);
      return { accepted: true };
    },

    async getCase(run_id, case_id) {
      const rec = run(run_id);
      const c = rec.snapshot.conflicts.find(x => x.case_id === case_id);
      if (!c) throw new ApiError('UNKNOWN_CASE', `Případ ${case_id} neexistuje.`);
      const dos = rec.dossiers[case_id];
      if (dos) return clone({ ...dos, case: c, board_revision: rec.snapshot.board_revision, allowed_actions: decidable(rec, case_id) ? dos.allowed_actions : [] });
      return {
        case: clone(c), run_id, board_revision: rec.snapshot.board_revision, reason_code: null,
        summary: 'Případ řeší plánovač. Lidské rozhodnutí zatím není vyžadováno.',
        party_agent_ids: [], group_ids: [], facts: [], unknowns: [], arguments: [], history: [], closure: null, alternatives: [], allowed_actions: [], decisions: [],
      };
    },

    async decide(run_id, case_id, d) {
      const key = `decision:${d.request_id}`;
      if (st.replies[key]) return st.replies[key];
      const rec = run(run_id);
      const snap = rec.snapshot;
      const dos = rec.dossiers[case_id];
      const reply = (outcome: DecisionReply['outcome'], message: string, extra: Partial<DecisionReply> = {}): DecisionReply => {
        const r = { request_id: d.request_id, outcome, message, board_revision: snap.board_revision, ...extra };
        st.replies[key] = r;
        save();
        return r;
      };
      if (TERMINAL.includes(snap.status)) return reply('REJECTED', 'Běh už skončil, rozhodnutí nelze přijmout. Připravte navazující běh.');
      if (!dos || !decidable(rec, case_id)) return reply('REJECTED', 'Případ teď není otevřen pro lidské rozhodnutí.');
      if (d.expected_board_revision !== snap.board_revision) return reply('STALE_REVISION', `Revize rozvrhu se změnila (očekávána ${d.expected_board_revision}, aktuální ${snap.board_revision}).`);
      const act = dos.allowed_actions.find(x => x.action === d.action);
      if (!act?.allowed) return reply('FORBIDDEN', act?.reason ?? 'Akce není v tomto případu nabízena.');
      if (act.requires_comment && !d.comment?.trim()) return reply('REJECTED', 'U této akce je komentář povinný.');
      const alt = dos.alternatives.find(x => x.alternative_id === d.alternative_id);
      if (act.needs_alternative && (!alt || alt.rejected)) return reply('REJECTED', 'Neznámá nebo již odmítnutá alternativa.');

      const decision: CaseDossier['decisions'][number] = { request_id: d.request_id, action: d.action, alternative_id: d.alternative_id, comment: d.comment, at: new Date().toISOString(), state: 'ACCEPTED' };
      dos.decisions.push(decision);
      dos.history.push({ actor_id: 'human', text: `Lidské rozhodnutí: ${label('action', d.action)}${alt ? ` (${alt.alternative_id})` : ''}.`, result: d.comment?.trim() || 'Bez komentáře' });
      switch (d.action) {
        case 'APPROVE_ALTERNATIVE':
          enqueue(rec, afterDecision(alt!.verification === 'VERIFIED' ? 'approve-verified' : 'approve-unverified', d.request_id));
          return reply('ACCEPTED', 'Rozhodnutí přijato k ověření.');
        case 'REJECT_ALTERNATIVE':
          alt!.rejected = true;
          decision.state = 'APPLIED';
          return reply('ACCEPTED', 'Alternativa je označena jako odmítnutá. Případ zůstává otevřený.');
        case 'REQUEST_ALTERNATIVE':
          decision.handoff_id = `handoff-${++st.n}`;
          enqueue(rec, afterDecision('new-run', d.request_id));
          return reply('REQUIRES_NEW_RUN', 'Nová alternativa vyžaduje nový běh. Rozhodnutí je uloženo jako předání.', { handoff_id: decision.handoff_id });
        case 'TERMINATE_RUN':
          decision.state = 'APPLIED';
          enqueue(rec, stopSteps(), true);
          return reply('ACCEPTED', 'Běh se zastavuje.');
        default:
          decision.state = 'APPLIED';
          return reply('ACCEPTED', 'Uloženo k případu. Rozvrh se nemění.');
      }
    },

    async listFeedback(run_id) {
      return clone(st.feedback.filter(f => f.run_id === run_id));
    },

    async postFeedback(run_id, req) {
      const key = `feedback:${req.request_id}`;
      if (st.replies[key]) return st.replies[key];
      const ds = dataset(run(run_id).snapshot.snapshot_id);
      const unknown = req.event_ids.find(id => !ds.events.some(e => e.event_id === id));
      if (unknown) throw new ApiError('UNKNOWN_EVENT_ID', `Událost ${unknown} v datasetu není.`);
      const targets = { GROUP: ds.groups.map(x => x.group_id), TEACHER: ds.teachers.map(x => x.teacher_id), ROOM: ds.rooms.map(x => x.room_id), SCHEDULE: null, EVENTS: null }[req.scope];
      if (targets && !targets.includes(req.target_id ?? '')) throw new ApiError('UNKNOWN_TARGET_ID', 'Cíl připomínky v datasetu není.');
      const r = req.requested ?? {};
      if (r.day != null && !ds.calendar.days.includes(r.day)) throw new ApiError('UNKNOWN_DAY', 'Požadovaný den v kalendáři není.');
      if (r.period_id != null && !ds.calendar.periods.some(p => p.period_id === r.period_id)) throw new ApiError('UNKNOWN_PERIOD', 'Požadovaná perioda v kalendáři není.');
      if (r.room_id != null && !ds.rooms.some(x => x.room_id === r.room_id)) throw new ApiError('UNKNOWN_ROOM_ID', 'Požadovaná místnost v datasetu není.');
      const structured = req.type !== 'COMMENT' && (req.type === 'REVIEW_CONFLICT' || req.event_ids.length > 0);
      const { request_id, ...rest } = req;
      const f: Feedback = {
        ...rest,
        feedback_id: `fb-${++st.n}`,
        run_id,
        author: 'operátor',
        created_at: new Date().toISOString(),
        status: 'SUBMITTED',
        interpretation: !structured ? null : req.type === 'REVIEW_CONFLICT'
          ? { kind: 'DIAGNOSTIC_QUERY', text: `Diagnostický dotaz: přezkoumat konflikty${req.event_ids.length ? ` událostí ${req.event_ids.join(', ')}` : req.target_id ? ` pro ${req.target_id}` : ' v celém rozvrhu'}.`, confirmed: false }
          : { kind: 'SOFT_PREFERENCE', text: `Měkká preference pro ${req.event_ids.join(', ')}: ${req.type}${r.day != null ? `, den ${r.day}, perioda ${r.period_id}` : ''}${r.room_id ? `, místnost ${r.room_id}` : ''}. Nejde o tvrdé omezení.`, confirmed: false },
        outcome_reason: structured ? null : 'Volný text je uložen k posouzení člověkem. Systém jej nepřevádí na strukturovaný požadavek.',
      };
      st.feedback.push(f);
      st.replies[key] = f;
      save();
      return clone(f);
    },

    async confirmFeedback(run_id, feedback_id) {
      const f = st.feedback.find(x => x.run_id === run_id && x.feedback_id === feedback_id);
      if (!f?.interpretation) throw new ApiError('NOT_CONFIRMABLE', 'Připomínka nemá interpretaci ke schválení.');
      f.interpretation.confirmed = true;
      f.status = 'ACCEPTED_FOR_REPLAN';
      save();
      return clone(f);
    },

    async getResult(run_id) {
      const snap = run(run_id).snapshot;
      if (!TERMINAL.includes(snap.status)) throw new ApiError('RESULT_NOT_READY', 'Běh ještě neskončil.');
      const ds = dataset(snap.snapshot_id);
      const validation = snap.validation ?? validate(ds, snap.board, 'NOT_RUN');
      const verdict = computeVerdict(snap, validation);
      return { run: clone(snap), verdict, validation, soft_metrics: null, backend_version: BACKEND_VERSION, git_revision: null, files: await files(snap, ds, verdict, validation) };
    },

    async proposeManualMove(run_id: Id, req: ManualProposalRequest): Promise<ManualProposalReply> {
      const key = `proposal:${req.request_id}`;
      if (st.replies[key]) return st.replies[key];
      const rec = run(run_id);
      const snap = rec.snapshot;
      const ds = dataset(snap.snapshot_id);
      const reply = (res: Omit<ManualProposalReply, 'request_id' | 'board_revision' | 'mock'>): ManualProposalReply => {
        const out: ManualProposalReply = { request_id: req.request_id, board_revision: snap.board_revision, mock: true, ...res };
        st.replies[key] = out;
        save();
        return out;
      };

      if (req.snapshot_id !== snap.snapshot_id) {
        return reply({ outcome: 'REJECTED', code: 'SNAPSHOT_MISMATCH', message: 'Návrh přesunu odkazuje na jiný snímek dat než vybraný běh.' });
      }
      if (req.expected_board_revision !== snap.board_revision) {
        return reply({
          outcome: 'STALE_REVISION',
          code: 'STALE_REVISION',
          message: `Revize rozvrhu se změnila (očekávána ${req.expected_board_revision}, aktuální ${snap.board_revision}). Obnovte kontext před odesláním návrhu.`,
        });
      }
      const ev = ds.events.find(e => e.event_id === req.event_id);
      if (!ev) return reply({ outcome: 'REJECTED', code: 'UNKNOWN_EVENT_ID', message: `Událost ${req.event_id} v datasetu neexistuje.` });
      const current = snap.board[req.event_id];
      if (current?.locked) {
        return reply({
          outcome: 'REJECTED',
          code: 'HARD_LOCK_FORBIDDEN',
          requires_new_dataset: true,
          message: `Událost ${req.event_id} má importovaný tvrdý zámek (H11). Nelze ji přesunout z UI — připravte novou revizi vstupního datasetu.`,
        });
      }
      if (!ds.calendar.days.includes(req.day)) {
        return reply({ outcome: 'REJECTED', code: 'UNKNOWN_DAY', message: `Den ${req.day} není v kalendáři datasetu.` });
      }
      if (!ds.calendar.periods.some(p => p.period_id === req.period_id)) {
        return reply({ outcome: 'REJECTED', code: 'UNKNOWN_PERIOD', message: `Perioda ${req.period_id} není v kalendáři datasetu.` });
      }
      const room = ds.rooms.find(r => r.room_id === req.room_id);
      if (!room) {
        return reply({ outcome: 'REJECTED', code: 'UNKNOWN_ROOM_ID', message: `Místnost ${req.room_id} v datasetu neexistuje.` });
      }
      const sec = ds.sections.find(s => s.section_id === ev.section_id);
      if (sec && sec.enrolled > room.capacity) {
        return reply({
          outcome: 'REJECTED',
          code: 'CAPACITY_EXCEEDED',
          message: `Místnost ${room.name} má kapacitu ${room.capacity}, ale sekce má ${sec.enrolled} zapsaných studentů.`,
        });
      }
      if (sec && sec.allowed_room_ids.length > 0 && !sec.allowed_room_ids.includes(room.room_id)) {
        return reply({
          outcome: 'REJECTED',
          code: 'ROOM_NOT_ALLOWED',
          message: `Místnost ${room.name} není mezi povolenými místnostmi sekce ${sec.section_id}.`,
        });
      }
      // IMPORTANT: Manual move is NEVER committed to snap.board directly!
      const proposal_id = `manual-prop-${++st.n}`;
      return reply({
        outcome: 'ACCEPTED_AS_PROPOSAL',
        proposal_id,
        message: `Návrh ${proposal_id} byl zaznamenán jako neaplikovaný návrh (MOCK). Potvrzený rozvrh se nezměnil — k aplikaci je nutná autoritativní validace/přeplánování.`,
      });
    },

    async parseAssistantQuery(req) {
      const ds = dataset(req.snapshot_id);
      return parseMockAssistantQuery(req.text, ds, req.context_event_id);
    },

    async resetDemoData() {
      timers.forEach(t => clearTimeout(t));
      timers.clear();
      subs.clear();
      st = emptyState();
      removeStoredKey(storage, MOCK_STORAGE_KEY);
    },
  };
}
