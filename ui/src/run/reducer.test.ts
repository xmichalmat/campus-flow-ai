import { expect, test } from 'vitest';
import type { Calendar, RunEvent, RunSnapshot } from '../api/types';
import { rows } from '../components/scheduleModel';
import { applyEvent } from './reducer';

const base: RunSnapshot = {
  run_id: 'run-1', parent_run_id: null, parent_case_id: null, snapshot_id: 's', config: { mode: 'fresh', planner: 'multiagent', time_budget_s: 60, penalize_changes: null },
  mock: true, status: 'RUNNING', phase: null, solver_status: null, started_at: '', finished_at: null, cursor: 0, board_revision: 0,
  board: {}, reference: null, proposals: [], agents: [], conflicts: [],
  metrics: { solver_ops: 0, offers: 0, vetoes: 0, agreements: 0, llm_calls: null, llm_tokens: null, llm_latency_ms: null, budget_remaining_s: null },
  validation: null,
};
const ev = (seq: number, type: string, payload = {}, extra: Partial<RunEvent> = {}): RunEvent => ({
  schema_version: 'ui-events/1.0', run_id: 'run-1', seq, timestamp: '', type, board_revision: 0, actor_id: 'A:1', decision_source: 'MOCK_REPLAY', payload, ...extra,
});
const A = { event_id: 'E:L', day: 0, period_id: 10, room_id: 'R:A101' };

test('a proposal is not committed state and a rejected transaction leaves the board unchanged (AC04)', () => {
  let s = applyEvent(base, ev(1, 'PROPOSAL_PUBLISHED', { proposal_id: 'p1', assignments: [A] })).snapshot;
  expect(s.board).toEqual({});
  expect(s.proposals).toHaveLength(1);
  s = applyEvent(s, ev(2, 'TRANSACTION_REJECTED', { transaction_id: 't1' })).snapshot;
  expect(s.board).toEqual({});
  s = applyEvent(s, ev(3, 'TRANSACTION_COMMITTED', { transaction_id: 't2', assignments: [A] }, { board_revision: 1 })).snapshot;
  expect(s.board['E:L']).toEqual(A);
  expect(s.board_revision).toBe(1);
  expect(s.proposals).toHaveLength(0);
});

test('a duplicate, a gap and a foreign run never cause a double apply (AC05)', () => {
  const offer = ev(1, 'OFFER_MADE');
  const one = applyEvent(base, offer);
  expect(one.status).toBe('applied');
  const dup = applyEvent(one.snapshot, offer);
  expect(dup.status).toBe('duplicate');
  expect(dup.snapshot.metrics.offers).toBe(1);
  expect(applyEvent(one.snapshot, ev(5, 'OFFER_MADE')).status).toBe('gap');
  expect(applyEvent(one.snapshot, ev(2, 'OFFER_MADE', {}, { run_id: 'run-0' })).status).toBe('foreign');
});

test('an unreported counter stays unavailable and a partial solver result is not the status of the run', () => {
  const noOffers = { ...base, metrics: { ...base.metrics, offers: null } };
  expect(applyEvent(noOffers, ev(1, 'OFFER_MADE')).snapshot.metrics.offers).toBeNull();
  const partial = applyEvent(base, ev(1, 'SOLVER_RESULT', { solver_status: 'INFEASIBLE', scope_event_ids: ['E:L'] })).snapshot;
  expect(partial.solver_status).toBeNull();
  expect(applyEvent(partial, ev(2, 'SOLVER_RESULT', { solver_status: 'FEASIBLE' })).snapshot.solver_status).toBe('FEASIBLE');
});

test('the grid orders periods by start_minute and inserts breaks (AC02)', () => {
  const cal: Calendar = { days: [0, 5], periods: [{ period_id: 7, start_minute: 780, end_minute: 870 }, { period_id: 10, start_minute: 480, end_minute: 570 }, { period_id: 35, start_minute: 570, end_minute: 615 }] };
  expect(rows(cal).map(r => (r.kind === 'period' ? r.period.period_id : `break${r.minutes}`))).toEqual([10, 35, 'break165', 7]);
});
