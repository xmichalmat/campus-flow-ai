// Replayed scenarios of the mock backend. Each step is an event template; the adapter fills in seq,
// time and revision. This is not a real computation: every step carries decision_source MOCK_REPLAY.
import type { Dataset, DecisionSource, Id, RunConfig } from '../types';
import { a, CASE_LAB, CASE_REPLAN, CASE_ROOM_LM, FINAL } from './fixture';

export interface Step {
  type: string; // '@VALIDATE' = adapter validates board, '@DISCONNECT' = adapter simulates transient disconnect
  actor_id: Id | null;
  payload: Record<string, any>;
  decision_source: DecisionSource;
  case_id?: Id;
  iteration?: number | null;
  bump?: boolean; // committed transaction: board_revision + 1
  delay?: number; // ms before emitting
}

const s = (type: string, actor_id: Id | null, payload: Record<string, any> = {}, extra: Partial<Step> = {}): Step => ({ type, actor_id, payload, decision_source: 'MOCK_REPLAY', ...extra });
const status = (st: string): Step => s('RUN_STATUS', 'coordinator', { status: st }, { delay: 200 });
const phase = (p: string): Step => s('PHASE_CHANGED', 'coordinator', { phase: p }, { delay: 200 });
const agent = (agent_id: Id, state: string, action: string | null = null): Step => s('AGENT_STATE', agent_id, { agent_id, state, action }, { delay: 80 });
const pick = (...ids: Id[]) => ids.map(id => FINAL[id]);
const solve = (actor: Id, solver_status: string, scope: Id[], case_id?: Id): Step[] => [
  s('SOLVER_REQUESTED', actor, { tool: 'CP-SAT', scope_event_ids: scope }, { case_id }),
  s('SOLVER_RESULT', actor, { solver_status, scope_event_ids: scope }, { case_id, delay: 900 }),
];
const commit = (actor: Id, transaction_id: Id, ids: Id[], case_id?: Id): Step => s('TRANSACTION_COMMITTED', actor, { transaction_id, assignments: pick(...ids) }, { bump: true, case_id });
const VALIDATE: Step = s('@VALIDATE', 'validator', {}, { delay: 1200 });
const finish: Step[] = [phase('validation'), status('VALIDATING'), VALIDATE, status('FINISHED')];

export function runScript(ds: Dataset, cfg: RunConfig): Step[] {
  if (cfg.mode === 'validate_existing') return [status('VALIDATING'), VALIDATE, status('FINISHED')];
  if (cfg.demo_run_scenario === 'timeout-demo') return timeoutDemo();
  if (cfg.demo_run_scenario === 'failed-demo') return failedDemo();
  if (cfg.demo_run_scenario === 'quick-valid') return quickValid(ds);
  if (cfg.demo_run_scenario === 'disconnect-demo') return disconnectDemo(ds);
  if (cfg.mode === 'replan') return replan(cfg);
  return cfg.planner === 'centralized' ? centralized(ds) : multiagent();
}

function quickValid(ds: Dataset): Step[] {
  const all = ds.events.map(e => e.event_id);
  return [
    status('RUNNING'),
    phase('init'),
    phase('local'),
    agent('A:1', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    agent('A:2', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    agent('A:3', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    ...solve('A:1', 'FEASIBLE', ['E:L', 'E:X1', 'E:X2']),
    ...solve('A:2', 'FEASIBLE', ['E:M', 'E:MC1', 'E:MC2', 'E:F', 'E:FL']),
    ...solve('A:3', 'FEASIBLE', ['E:D', 'E:DL1', 'E:DL2']),
    commit('coordinator', 'tx-q1', all),
    agent('A:1', 'DONE'),
    agent('A:2', 'DONE'),
    agent('A:3', 'DONE'),
    agent('ARB', 'DONE'),
    ...finish,
  ];
}

function disconnectDemo(ds: Dataset): Step[] {
  const all = ds.events.map(e => e.event_id);
  return [
    status('RUNNING'),
    phase('init'),
    phase('local'),
    agent('A:1', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    ...solve('A:1', 'FEASIBLE', ['E:L', 'E:X1', 'E:X2']),
    commit('A:1', 'tx-d1', ['E:L', 'E:X1', 'E:X2']),
    s('@DISCONNECT', 'coordinator', { reason: 'TRANSIENT_DEMO_DROP' }, { delay: 300 }),
    agent('A:2', 'LOCAL_SEARCH', 'Pokračuje po zotavení spojení'),
    ...solve('A:2', 'FEASIBLE', ['E:M', 'E:MC1', 'E:MC2', 'E:F', 'E:FL']),
    commit('A:2', 'tx-d2', ['E:M', 'E:MC1', 'E:MC2', 'E:F', 'E:FL']),
    ...solve('A:3', 'FEASIBLE', ['E:D', 'E:DL1', 'E:DL2']),
    commit('A:3', 'tx-d3', all.filter(id => id.startsWith('E:D'))),
    agent('A:1', 'DONE'),
    agent('A:2', 'DONE'),
    agent('A:3', 'DONE'),
    ...finish,
  ];
}

function timeoutDemo(): Step[] {
  return [
    status('RUNNING'),
    phase('init'),
    phase('local'),
    agent('A:1', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    ...solve('A:1', 'FEASIBLE', ['E:L', 'E:X1', 'E:X2']),
    commit('A:1', 'tx-t1', ['E:L', 'E:X1', 'E:X2']),
    agent('A:2', 'LOCAL_SEARCH', 'Hledá řešení v časovém rozpočtu'),
    s('SOLVER_REQUESTED', 'A:2', { tool: 'CP-SAT', scope_event_ids: ['E:M', 'E:FL'] }, { iteration: 1 }),
    s('SOLVER_RESULT', 'A:2', { solver_status: 'UNKNOWN', scope_event_ids: ['E:M', 'E:FL'] }, { iteration: 1, delay: 500 }),
    status('TIMEOUT'),
  ];
}

function failedDemo(): Step[] {
  return [
    status('RUNNING'),
    phase('init'),
    phase('local'),
    agent('A:1', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    commit('A:1', 'tx-f1', ['E:L']),
    agent('A:2', 'ERROR', 'Simulovaná chyba běhu (DEMO)'),
    status('FAILED'),
  ];
}

function centralized(ds: Dataset): Step[] {
  const all = ds.events.map(e => e.event_id);
  return [
    status('RUNNING'),
    phase('init'),
    phase('solving'),
    ...solve('solver', 'FEASIBLE', []), // no scope: the result covers the whole schedule
    commit('solver', 'tx-01', all),
    ...finish,
  ];
}

function replan(cfg: RunConfig): Step[] {
  const multi = cfg.planner === 'multiagent';
  const c = CASE_REPLAN.case_id;
  return [
    status('RUNNING'),
    phase('init'),
    s('CONFLICT_FOUND', 'validator', { case: CASE_REPLAN }, { case_id: c }),
    phase(multi ? 'conflicts' : 'solving'),
    ...(multi
      ? [
          agent('A:2', 'LOCAL_SEARCH', 'Hledá nový termín pro E:MC2 a E:FL'),
          ...solve('A:2', 'FEASIBLE', ['E:MC2', 'E:FL'], c),
          s('PROPOSAL_PUBLISHED', 'A:2', { proposal_id: 'prop-A2-1', assignments: pick('E:MC2', 'E:FL') }),
          commit('A:2', 'tx-01', ['E:MC2', 'E:FL'], c),
          agent('A:2', 'DONE'),
          agent('A:3', 'LOCAL_SEARCH', 'Hledá termín pro E:DL2'),
          ...solve('A:3', 'FEASIBLE', ['E:DL2']),
          commit('A:3', 'tx-02', ['E:DL2']),
          agent('A:3', 'DONE'),
          agent('A:1', 'DONE'),
        ]
      : [...solve('solver', 'FEASIBLE', ['E:MC2', 'E:FL', 'E:DL2'], c), commit('solver', 'tx-01', ['E:MC2', 'E:FL', 'E:DL2'], c)]),
    s('CONFLICT_RESOLVED', 'validator', { case_id: c }, { case_id: c }),
    ...finish,
  ];
}

function multiagent(): Step[] {
  const c1 = CASE_ROOM_LM.case_id;
  const c2 = CASE_LAB.case_id;
  const attempt = (used: number, last_failure: string): Step => s('CONFLICT_UPDATED', 'coordinator', { case_id: c2, patch: { attempts: { used, limit: 5 }, last_failure } }, { case_id: c2, delay: 150 });
  return [
    status('RUNNING'),
    phase('init'),
    phase('local'),
    agent('A:1', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    agent('A:2', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    agent('A:3', 'LOCAL_SEARCH', 'Sestavuje lokální návrh'),
    ...solve('A:3', 'FEASIBLE', ['E:D', 'E:DL1', 'E:DL2']),
    s('PROPOSAL_PUBLISHED', 'A:3', { proposal_id: 'prop-A3-1', assignments: pick('E:D', 'E:DL1', 'E:DL2') }),
    ...solve('A:1', 'FEASIBLE', ['E:L', 'E:X1', 'E:X2']),
    s('PROPOSAL_PUBLISHED', 'A:1', { proposal_id: 'prop-A1-1', assignments: pick('E:L', 'E:X1', 'E:X2') }),
    ...solve('A:2', 'FEASIBLE', ['E:M', 'E:MC1', 'E:MC2', 'E:F', 'E:FL']),
    s('PROPOSAL_PUBLISHED', 'A:2', {
      proposal_id: 'prop-A2-1',
      assignments: [a('E:M', 0, 10, 'R:A101'), ...pick('E:MC1', 'E:MC2', 'E:F'), a('E:FL', 2, 7, 'R:Q12')],
    }),
    commit('A:3', 'tx-01', ['E:D', 'E:DL1', 'E:DL2']),
    agent('A:3', 'IDLE'),
    commit('A:1', 'tx-02', ['E:L', 'E:X1', 'E:X2']),
    s('TRANSACTION_REJECTED', 'A:2', { transaction_id: 'tx-03', reason_code: 'BOARD_CONFLICT', event_ids: ['E:M', 'E:FL'] }),
    phase('conflicts'),
    s('CONFLICT_FOUND', 'validator', { case: CASE_ROOM_LM }, { case_id: c1 }),
    s('CONFLICT_FOUND', 'validator', { case: CASE_LAB }, { case_id: c2 }),
    commit('A:2', 'tx-04', ['E:MC1', 'E:MC2', 'E:F']),

    // case-01: offer, veto, counter-offer, agreement
    agent('A:1', 'NEGOTIATING', 'Vyjednává o místnosti A101'),
    agent('A:2', 'NEGOTIATING', 'Vyjednává o místnosti A101'),
    s('OFFER_MADE', 'A:1', { offer_id: 'offer-01', to_agent_id: 'A:2', assignments: [a('E:M', 1, 10, 'R:A101')] }, { case_id: c1, iteration: 1 }),
    agent('A:1', 'WAITING_REPLY', 'Čeká na odpověď A:2'),
    s('OFFER_REJECTED', 'A:2', { offer_id: 'offer-01', event_ids: ['E:M', 'E:X1'], reason_code: 'STUDENT_CONFLICT' }, { case_id: c1, iteration: 1 }),
    ...solve('A:2', 'FEASIBLE', ['E:M'], c1),
    s('COUNTER_OFFER', 'A:2', { offer_id: 'offer-02', replaces_offer_id: 'offer-01', to_agent_id: 'A:1', assignments: pick('E:M') }, { case_id: c1, iteration: 2 }),
    s('OFFER_ACCEPTED', 'A:1', { offer_id: 'offer-02' }, { case_id: c1, iteration: 2 }),
    commit('A:2', 'tx-05', ['E:M'], c1),
    s('CONFLICT_RESOLVED', 'validator', { case_id: c1 }, { case_id: c1, iteration: 2 }),
    agent('A:1', 'DONE'),

    // case-02: five failed attempts, coalition, arbitration, escalation
    agent('A:2', 'NEGOTIATING', 'Vyjednává o laboratoři Q12'),
    agent('A:3', 'NEGOTIATING', 'Vyjednává o laboratoři Q12'),
    s('OFFER_MADE', 'A:2', { offer_id: 'offer-03', to_agent_id: 'A:3', assignments: [a('E:DL1', 3, 7, 'R:Q12')] }, { case_id: c2, iteration: 1 }),
    s('OFFER_REJECTED', 'A:3', { offer_id: 'offer-03', event_ids: ['E:DL1'], reason_code: 'CONCESSION_LIMIT' }, { case_id: c2, iteration: 1 }),
    attempt(1, 'Veto A:3: CONCESSION_LIMIT'),
    s('COUNTER_OFFER', 'A:3', { offer_id: 'offer-04', replaces_offer_id: 'offer-03', to_agent_id: 'A:2', assignments: pick('E:FL') }, { case_id: c2, iteration: 2 }),
    s('OFFER_REJECTED', 'A:2', { offer_id: 'offer-04', event_ids: ['E:FL'], reason_code: 'PREFERENCE_VIOLATION' }, { case_id: c2, iteration: 2 }),
    attempt(2, 'Veto A:2: PREFERENCE_VIOLATION'),
    ...solve('A:2', 'NO_CANDIDATE', ['E:FL'], c2),
    attempt(3, 'CP-SAT: žádný kandidát v preferovaném okně'),
    s('COALITION_INVITE', 'A:2', { member_agent_ids: ['A:2', 'A:3', 'ARB'] }, { case_id: c2, iteration: 3 }),
    phase('arbitration'),
    s('CONFLICT_UPDATED', 'coordinator', { case_id: c2, patch: { status: 'ARBITRATION' } }, { case_id: c2, delay: 150, iteration: 3 }),
    agent('ARB', 'ARBITRATION', 'Posuzuje případ case-02'),
    s('ARBITRATION_STARTED', 'ARB', {}, { case_id: c2, iteration: 4 }),
    s('OFFER_MADE', 'ARB', { offer_id: 'offer-05', to_agent_id: 'A:3', assignments: [a('E:DL1', 5, 10, 'R:Q12'), a('E:FL', 2, 7, 'R:Q12')] }, { case_id: c2, iteration: 4 }),
    s('OFFER_REJECTED', 'A:3', { offer_id: 'offer-05', event_ids: ['E:DL1'], reason_code: 'CONCESSION_LIMIT' }, { case_id: c2, iteration: 4 }),
    attempt(4, 'Veto A:3: CONCESSION_LIMIT'),
    s('ARBITRATION_DECISION', 'ARB', { outcome: 'NO_AUTHORITY' }, { case_id: c2, iteration: 5 }),
    attempt(5, 'Arbitr: bez oprávnění rozhodnout'),
    agent('ARB', 'IDLE'),
    agent('A:2', 'WAITING_REPLY', 'Čeká na lidské rozhodnutí'),
    agent('A:3', 'WAITING_REPLY', 'Čeká na lidské rozhodnutí'),
    s('HUMAN_INTERVENTION_REQUIRED', 'coordinator', { case_id: c2, reason_code: 'ATTEMPT_LIMIT_REACHED' }, { case_id: c2 }),
    status('WAITING_FOR_HUMAN'),
  ];
}

// Continuation after the human decision on case-02.
export function afterDecision(kind: 'approve-verified' | 'approve-unverified' | 'new-run', request_id: string): Step[] {
  const c = CASE_LAB.case_id;
  const dec = (state: string, extra: Record<string, any> = {}): Step => s('HUMAN_DECISION', 'human', { case_id: c, request_id, state, ...extra }, { case_id: c, decision_source: 'HUMAN', delay: 300 });
  const verifying: Step[] = [
    dec('ACCEPTED'),
    status('RUNNING'),
    s('CONFLICT_UPDATED', 'coordinator', { case_id: c, patch: { status: 'VERIFYING' } }, { case_id: c, delay: 150 }),
    dec('VERIFYING'),
  ];
  if (kind === 'approve-verified')
    return [
      ...verifying,
      ...solve('validator', 'FEASIBLE', ['E:FL'], c),
      commit('A:2', 'tx-06', ['E:FL'], c),
      dec('APPLIED'),
      s('CONFLICT_RESOLVED', 'validator', { case_id: c }, { case_id: c }),
      agent('A:2', 'DONE'),
      agent('A:3', 'DONE'),
      agent('ARB', 'DONE'),
      ...finish,
    ];
  if (kind === 'approve-unverified')
    return [
      ...verifying,
      ...solve('validator', 'INFEASIBLE', ['E:DL1', 'E:FL'], c),
      dec('REJECTED', { reason_code: 'VERIFICATION_FAILED' }),
      s('CONFLICT_UPDATED', 'coordinator', { case_id: c, patch: { status: 'WAITING_FOR_HUMAN', last_failure: 'Ověření alternativy alt-2 selhalo' } }, { case_id: c, delay: 150 }),
      status('WAITING_FOR_HUMAN'),
    ];
  return [dec('REQUIRES_NEW_RUN'), ...finish];
}

export const stopSteps = (): Step[] => [
  { ...status('STOPPING'), delay: 0, actor_id: 'human', decision_source: 'HUMAN' },
  { ...status('STOPPED'), delay: 900 },
];
