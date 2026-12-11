// In-browser mock backend. Implements the same `Api` interface as the future real adapter.
// Keeps its state in sessionStorage so it survives a page reload (view recovery, AC05/AC11).
// Texts returned here are Czech on purpose: they stand in for content a backend would send.
import { label } from '../../i18n';
import { applyEvent } from '../../run/reducer';
import {
  ApiError, TERMINAL,
  type Api, type Capabilities, type CaseDossier, type Dataset, type DecisionReply, type Feedback, type GateId, type GateState,
  type Id, type ImportReport, type Issue, type ResultFile, type RunConfig, type RunEvent, type RunResult, type RunSnapshot, type Verdict,
} from '../types';
import { buildDataset, labDossier, REJECT_ISSUES, SCENARIO_LABELS, validate, type ScenarioId } from './fixture';
import { afterDecision, runScript, stopSteps, type Step } from './scripts';

interface ImportRec { started: number; scenario: ScenarioId; file_name: string; hash: string; snapshot_id: Id }
interface RunRec { snapshot: RunSnapshot; log: RunEvent[]; queue: Step[]; dossiers: Record<Id, CaseDossier> }
interface MockState { n: number; imports: Record<Id, ImportRec>; runs: Record<Id, RunRec>; feedback: Feedback[]; replies: Record<string, any> }

type Store = Pick<Storage, 'getItem' | 'setItem'>;
const KEY = 'cfai.mock';
const GATES: GateId[] = ['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6'];
const BACKEND_VERSION = 'mock-0.1';

export async function sha256(text: string): Promise<string> {
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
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
};

export function createMockApi(opts: { storage?: Store; speed?: number } = {}): Api {
  const storage = opts.storage;
  const speed = opts.speed ?? 1;
  const st: MockState = JSON.parse(storage?.getItem(KEY) ?? 'null') ?? { n: 0, imports: {}, runs: {}, feedback: [], replies: {} };
  const save = () => storage?.setItem(KEY, JSON.stringify(st));
  const subs = new Map<Id, Set<(e: RunEvent) => void>>();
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

  function emit(rec: RunRec, step: Step) {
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
    if (e.type === 'RUN_STATUS' && e.payload.status === 'FINISHED')
      st.feedback.forEach(f => {
        if (snap.config.feedback_ids?.includes(f.feedback_id)) Object.assign(f, { status: 'NOT_APPLIED', outcome_reason: 'Demo režim měkké preference nevyhodnocuje. Připomínka je předána, ale nebyla použita.' });
      });
    save();
    subs.get(snap.run_id)?.forEach(cb => cb(e));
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
  Object.values(st.runs).forEach(pump); // continue the replay after a reload

  function preflight(ds: Dataset, cfg: RunConfig): Issue[] {
    const out: Issue[] = [];
    const ex = ds.existing_schedule;
    const locked = ex?.assignments.filter(x => x.locked) ?? [];
    if (!CAPS.modes.includes(cfg.mode)) out.push({ code: 'UNSUPPORTED_MODE', message: 'Systém tento režim nepodporuje.', severity: 'ERROR' });
    if (cfg.mode === 'fresh' && locked.length)
      out.push({ code: 'FRESH_WITH_HARD_LOCKS', message: `Vstup obsahuje tvrdé zámky (${locked.length}). Nový rozvrh s nimi nelze spustit.`, severity: 'ERROR', file: 'existing_schedule.json' });
    if (cfg.mode !== 'fresh' && !ex) out.push({ code: 'EXISTING_SCHEDULE_REQUIRED', message: 'Režim vyžaduje existující rozvrh (existing_schedule.json).', severity: 'ERROR' });
    if (cfg.mode === 'replan')
      locked.forEach((x, i) =>
        locked.slice(i + 1).forEach(y => {
          if (x.day === y.day && x.period_id === y.period_id && x.room_id === y.room_id)
            out.push({ code: 'CONFLICTING_HARD_LOCKS', message: `Tvrdé zámky ${x.event_id} a ${y.event_id} si odporují. Opravte vstup mimo UI a importujte novou revizi.`, severity: 'ERROR', file: 'existing_schedule.json', entity_id: x.event_id });
        }),
      );
    return out;
  }

  // A decision is accepted only while the run itself waits for it and no earlier decision is still being processed.
  const decidable = (rec: RunRec, case_id: Id) =>
    rec.snapshot.status === 'WAITING_FOR_HUMAN' &&
    rec.snapshot.conflicts.find(x => x.case_id === case_id)?.status === 'WAITING_FOR_HUMAN' &&
    !rec.dossiers[case_id]?.decisions.some(x => x.state === 'ACCEPTED' || x.state === 'VERIFYING');

  const boardOf = (ds: Dataset) => Object.fromEntries((ds.existing_schedule?.assignments ?? []).map(x => [x.event_id, x]));

  async function files(snap: RunSnapshot, ds: Dataset, verdict: Verdict, validation: RunResult['validation']): Promise<ResultFile[]> {
    const incomplete = verdict !== 'VALID_COMPLETE';
    const json = (x: unknown) => JSON.stringify(x, null, 2);
    const report = json({ run_id: snap.run_id, mode: snap.config.mode, config: snap.config, verdict, validation, metrics: snap.metrics, mock: true });
    if (snap.config.mode === 'validate_existing') return [{ name: 'validation_report.json', content: report, incomplete: false }];
    const schedule = json({ format_version: ds.format_version, assignments: Object.values(snap.board), unassigned_event_ids: validation.missing_event_ids });
    const manifest = json({
      format_version: ds.format_version,
      run_id: snap.run_id,
      parent_run_id: snap.parent_run_id,
      input_manifest_sha256: ds.manifest_hash,
      schedule_sha256: await sha256(schedule),
      mode: snap.config.mode,
      complete: validation.missing_event_ids.length === 0,
      valid: verdict === 'VALID_COMPLETE',
      backend_version: BACKEND_VERSION,
      git_revision: null,
      created_at: snap.finished_at,
      mock: true,
    });
    return [
      { name: 'schedule.json', content: schedule, incomplete },
      { name: 'result_manifest.json', content: manifest, incomplete },
      { name: 'report.json', content: report, incomplete },
    ];
  }

  return {
    async getCapabilities() {
      return CAPS;
    },

    async importDataset(req) {
      const id = `imp-${++st.n}`;
      const scenario = (SCENARIO_LABELS.find(x => x.id === req.mock_scenario)?.id ?? 'valid') as ScenarioId;
      const hash = await sha256(JSON.stringify(buildDataset(scenario, '', '')));
      st.imports[id] = { started: Date.now(), scenario, file_name: req.files[0]?.name ?? 'ukázkový dataset', hash, snapshot_id: `snap-${id}` };
      save();
      return { import_id: id };
    },

    async getImport(import_id) {
      const imp = st.imports[import_id];
      if (!imp) throw new ApiError('UNKNOWN_IMPORT', `Import ${import_id} neexistuje.`);
      const done = speed ? Math.floor((Date.now() - imp.started) / (320 * speed)) : 7; // number of finished gates
      const failAt = imp.scenario === 'rejected' ? 3 : -1;
      const finished = done >= (failAt >= 0 ? failAt + 1 : 6);
      const gates = GATES.map((gate, i): { gate: GateId; state: GateState } => {
        let state: GateState = i < done ? 'PASSED' : i === done ? 'RUNNING' : 'PENDING';
        if (i === 6) state = 'NOT_EVALUATED'; // G6 only after the mode is chosen
        else if (failAt >= 0 && i === failAt && i < done) state = 'FAILED';
        else if (failAt >= 0 && i > failAt) state = finished ? 'SKIPPED' : 'PENDING';
        else if (i === 5 && state === 'PASSED' && imp.scenario !== 'locked-conflict') state = 'SKIPPED'; // solvability not tested
        return { gate, state };
      });
      const status: ImportReport['status'] = !finished ? 'VALIDATING' : failAt >= 0 ? 'REJECTED' : 'ACCEPTED';
      const issues: Issue[] = !finished ? [] : failAt >= 0 ? REJECT_ISSUES : imp.scenario === 'locked-conflict'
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
      if (st.replies[key]) return st.replies[key]; // idempotent: a double submit does not create two runs
      const ds = dataset(snapshot_id);
      const blocking = preflight(ds, config);
      if (blocking.length) throw new ApiError('RUN_BLOCKED', 'Běh nelze spustit.', blocking);
      const run_id = `run-${String(++st.n).padStart(3, '0')}`;
      const planning = config.mode !== 'validate_existing';
      const multi = planning && config.planner === 'multiagent';
      const n = (x: number | null) => (planning ? x : null);
      const board = config.mode === 'fresh' ? {} : boardOf(ds);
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
          agents: multi ? ds.agents.map(x => ({ agent_id: x.agent_id, state: 'IDLE', action: null, policy: 'Přehrávaný scénář (demo)' })) : [],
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
      return Object.values(st.runs).map(({ snapshot: s }) => ({
        run_id: s.run_id, parent_run_id: s.parent_run_id, parent_case_id: s.parent_case_id, snapshot_id: s.snapshot_id, mode: s.config.mode, status: s.status, started_at: s.started_at,
      }));
    },

    async getRun(run_id) {
      return clone(run(run_id).snapshot);
    },

    async getEvents(run_id, after_seq) {
      return clone(run(run_id).log.filter(e => e.seq > after_seq));
    },

    subscribe(run_id, after_seq, onEvent) {
      const backlog = clone(run(run_id).log.filter(e => e.seq > after_seq));
      let active = true;
      const cb = (e: RunEvent) => active && onEvent(clone(e));
      queueMicrotask(() => backlog.forEach(cb));
      if (!subs.has(run_id)) subs.set(run_id, new Set());
      subs.get(run_id)!.add(cb);
      return () => {
        active = false;
        subs.get(run_id)?.delete(cb);
      };
    },

    async sendCommand(run_id, cmd) {
      const rec = run(run_id);
      if (st.replies[`cmd:${cmd.request_id}`]) return { accepted: true };
      if (TERMINAL.includes(rec.snapshot.status) || rec.snapshot.status === 'STOPPING') throw new ApiError('RUN_NOT_ACTIVE', 'Běh už neběží.');
      st.replies[`cmd:${cmd.request_id}`] = true;
      enqueue(rec, stopSteps(), true);
      return { accepted: true }; // acknowledges the request, not its completion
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
      if (st.replies[key]) return st.replies[key]; // idempotent by request_id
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
        default: // ADD_PREFERENCE, KEEP_OPEN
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
      const complete = validation.missing_event_ids.length === 0;
      const verdict: Verdict =
        snap.status === 'STOPPED' ? 'STOPPED'
        : snap.status === 'FAILED' ? 'FAILED'
        : snap.config.mode === 'validate_existing' ? 'VALIDATION_REPORT'
        : snap.conflicts.some(c => c.escalated && c.status !== 'RESOLVED') ? 'UNRESOLVED_ESCALATION'
        : !complete ? 'INCOMPLETE'
        : validation.hard_violations.length ? 'INVALID'
        : validation.independent_replay === 'PASSED' ? 'VALID_COMPLETE'
        : 'UNKNOWN';
      return { run: clone(snap), verdict, validation, soft_metrics: null, backend_version: BACKEND_VERSION, git_revision: null, files: await files(snap, ds, verdict, validation) };
    },
  };
}
