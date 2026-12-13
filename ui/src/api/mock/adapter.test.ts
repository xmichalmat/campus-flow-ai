// Integration tests against the mock adapter. The same scenarios should pass with the real backend.
import { expect, test } from 'vitest';
import { assignedCount } from '../../components/scheduleModel';
import { ApiError, TERMINAL, type Api, type Mode, type RunConfig, type RunStatus } from '../types';
import { createMockApi } from './adapter';

const cfg = (mode: Mode, planner: RunConfig['planner'] = 'multiagent'): RunConfig => ({ mode, planner, time_budget_s: 60, penalize_changes: null });
const importAs = async (api: Api, scenario: string) => api.getImport((await api.importDataset({ files: [], mock_scenario: scenario })).import_id);
async function until(api: Api, run_id: string, ...statuses: RunStatus[]) {
  for (let i = 0; i < 2000; i++) {
    const run = await api.getRun(run_id);
    if (statuses.includes(run.status)) return run;
    await new Promise(r => setTimeout(r, 2));
  }
  throw new Error(`the run did not reach ${statuses}`);
}
async function escalated() {
  const api = createMockApi({ speed: 0 });
  const rep = await importAs(api, 'valid');
  const { run_id } = await api.startRun(rep.snapshot_id!, cfg('fresh'), 'r1');
  const run = await until(api, run_id, 'WAITING_FOR_HUMAN');
  return { api, run_id, run };
}

test('AC01/AC02: a valid import has matching counts, a rejected one creates no snapshot', async () => {
  const api = createMockApi({ speed: 0 });
  const ok = await importAs(api, 'valid');
  expect(ok.status).toBe('ACCEPTED');
  const ds = await api.getDataset(ok.snapshot_id!);
  expect(ds.counts.events).toBe(ds.events.length);
  expect(ds.counts.students).toBe(113);
  const bad = await importAs(api, 'rejected');
  expect(bad.status).toBe('REJECTED');
  expect(bad.snapshot_id).toBeNull();
  expect(bad.issues[0]).toMatchObject({ code: 'UNKNOWN_ROOM_ID', file: 'sections.json', pointer: '/0/allowed_room_ids/0' });
  await expect(api.getDataset(ok.snapshot_id!)).resolves.toBeTruthy(); // the previous snapshot is untouched
});

test('AC03: hard locks block fresh, conflicting locks block replan, validation has no solver status', async () => {
  const api = createMockApi({ speed: 0 });
  const ex = (await importAs(api, 'existing')).snapshot_id!;
  expect((await api.checkRun(ex, cfg('fresh'))).blocking[0].code).toBe('FRESH_WITH_HARD_LOCKS');
  await expect(api.startRun(ex, cfg('fresh'), 'x')).rejects.toBeInstanceOf(ApiError);
  expect((await api.checkRun(ex, cfg('replan'))).blocking).toEqual([]);
  const bad = (await importAs(api, 'locked-conflict')).snapshot_id!;
  expect((await api.checkRun(bad, cfg('replan'))).blocking[0].code).toBe('CONFLICTING_HARD_LOCKS');

  const { run_id } = await api.startRun(ex, cfg('validate_existing', null), 'v1');
  await until(api, run_id, ...TERMINAL);
  const res = await api.getResult(run_id);
  expect(res.verdict).toBe('VALIDATION_REPORT');
  expect(res.run.solver_status).toBeNull();
  expect(res.validation.hard_violations.length).toBeGreaterThan(0);
  expect(res.files.map(f => f.name)).toEqual(['validation_report.json']); // AC09
});

test('AC06: stale revision, forbidden action and repeated request_id', async () => {
  const { api, run_id, run } = await escalated();
  const dos = await api.getCase(run_id, 'case-02');
  expect(dos.case.attempts).toEqual({ used: 5, limit: 5 });
  expect(dos.arguments.length).toBeGreaterThan(0);
  const rev = run.board_revision;
  expect((await api.decide(run_id, 'case-02', { request_id: 'd1', expected_board_revision: rev - 1, action: 'KEEP_OPEN' })).outcome).toBe('STALE_REVISION');
  expect((await api.decide(run_id, 'case-02', { request_id: 'd2', expected_board_revision: rev, action: 'APPROVE_UNLOCK' })).outcome).toBe('FORBIDDEN');
  const first = await api.decide(run_id, 'case-02', { request_id: 'd3', expected_board_revision: rev, action: 'ADD_PREFERENCE', comment: 'Raději dopoledne.' });
  const again = await api.decide(run_id, 'case-02', { request_id: 'd3', expected_board_revision: rev, action: 'ADD_PREFERENCE', comment: 'Raději dopoledne.' });
  expect(again).toEqual(first);
  expect((await api.getCase(run_id, 'case-02')).decisions).toHaveLength(1);
});

test('AC04/AC08: an approved verified alternative leads to a valid complete schedule', async () => {
  const { api, run_id, run } = await escalated();
  const types = (await api.getEvents(run_id, 0)).map(e => e.type);
  const order = ['PROPOSAL_PUBLISHED', 'CONFLICT_FOUND', 'OFFER_REJECTED', 'COUNTER_OFFER', 'TRANSACTION_COMMITTED'].map(t => types.lastIndexOf(t));
  expect(types.indexOf('PROPOSAL_PUBLISHED')).toBeLessThan(types.indexOf('CONFLICT_FOUND'));
  expect(order.every(i => i >= 0)).toBe(true);
  expect(run.board['E:FL']).toBeUndefined(); // the E:FL proposal is not committed
  const ds = await api.getDataset(run.snapshot_id);
  expect(assignedCount(ds, run.board)).toBe(10); // a shared lecture is counted once

  const r = await api.decide(run_id, 'case-02', { request_id: 'ok', expected_board_revision: run.board_revision, action: 'APPROVE_ALTERNATIVE', alternative_id: 'alt-1' });
  expect(r.outcome).toBe('ACCEPTED');
  await until(api, run_id, 'FINISHED');
  const res = await api.getResult(run_id);
  expect(res.verdict).toBe('VALID_COMPLETE');
  expect(res.validation).toMatchObject({ assigned: 11, missing_event_ids: [], hard_violations: [], independent_replay: 'PASSED' });
  const manifest = JSON.parse(res.files.find(f => f.name === 'result_manifest.json')!.content);
  expect(manifest.input_manifest_sha256).toBe(ds.manifest_hash); // AC09
  expect(manifest.schedule_sha256).toMatch(/^[0-9a-f]{64}$/);
});

test('AC08/AC11: a stopped run and a handoff to a new run are not a valid result', async () => {
  const a = await escalated();
  await a.api.sendCommand(a.run_id, { command: 'STOP', request_id: 'c1' });
  await until(a.api, a.run_id, 'STOPPED');
  const stopped = await a.api.getResult(a.run_id);
  expect(stopped.verdict).toBe('STOPPED');
  expect(Object.keys(stopped.run.board)).toHaveLength(10); // the last snapshot is kept
  // A finished run takes no more decisions: nothing is offered, a late approval is refused and the run stays stopped.
  expect((await a.api.getCase(a.run_id, 'case-02')).allowed_actions).toEqual([]);
  const late = await a.api.decide(a.run_id, 'case-02', { request_id: 'late', expected_board_revision: stopped.run.board_revision, action: 'APPROVE_ALTERNATIVE', alternative_id: 'alt-1' });
  expect(late.outcome).toBe('REJECTED');
  await new Promise(r => setTimeout(r, 20));
  expect((await a.api.getResult(a.run_id)).verdict).toBe('STOPPED');

  const b = await escalated();
  const r = await b.api.decide(b.run_id, 'case-02', { request_id: 'h', expected_board_revision: b.run.board_revision, action: 'REQUEST_ALTERNATIVE' });
  expect(r).toMatchObject({ outcome: 'REQUIRES_NEW_RUN' });
  expect(r.handoff_id).toBeTruthy();
  // While the handoff is being processed a second decision is not accepted.
  expect((await b.api.decide(b.run_id, 'case-02', { request_id: 'h2', expected_board_revision: b.run.board_revision, action: 'APPROVE_ALTERNATIVE', alternative_id: 'alt-1' })).outcome).toBe('REJECTED');
  await until(b.api, b.run_id, 'FINISHED');
  expect((await b.api.getResult(b.run_id)).verdict).toBe('UNRESOLVED_ESCALATION');
});

test('AC07: feedback does not change the schedule and an unknown event returns an explicit error', async () => {
  const { api, run_id, run } = await escalated();
  const req = { request_id: 'f1', snapshot_id: run.snapshot_id, board_revision: run.board_revision, scope: 'EVENTS' as const, event_ids: ['E:X1'], type: 'PREFER_TIME' as const, requested: { day: 1, period_id: 20 }, text: 'Raději později.' };
  const f = await api.postFeedback(run_id, req);
  expect(f.status).toBe('SUBMITTED');
  expect(f.interpretation).toMatchObject({ kind: 'SOFT_PREFERENCE', confirmed: false });
  expect((await api.confirmFeedback(run_id, f.feedback_id)).status).toBe('ACCEPTED_FOR_REPLAN');
  expect((await api.getRun(run_id)).board).toEqual(run.board);
  await expect(api.postFeedback(run_id, { ...req, request_id: 'f2', event_ids: ['E:NEEXISTUJE'] })).rejects.toMatchObject({ code: 'UNKNOWN_EVENT_ID' });
  // Feedback can also target a group, teacher or room; an unknown target is an explicit error.
  const group = { request_id: 'f3', snapshot_id: run.snapshot_id, board_revision: run.board_revision, scope: 'GROUP' as const, target_id: 'G:2', event_ids: [], type: 'COMMENT' as const, text: 'Pozdní výuka.' };
  expect((await api.postFeedback(run_id, group)).target_id).toBe('G:2');
  await expect(api.postFeedback(run_id, { ...group, request_id: 'f4', target_id: 'G:NEEXISTUJE' })).rejects.toMatchObject({ code: 'UNKNOWN_TARGET_ID' });
});
