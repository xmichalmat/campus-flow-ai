import { expect, test } from 'vitest';
import { extractCommunicationEdges } from '../../analytics/graph';
import { computeRunAnalytics } from '../../analytics/metrics';
import { parseMockAssistantQuery } from '../../assistant/parser';
import { createDefaultSettings, evaluateSettingsPolicy, saveDemoSettings, simulateProviderHealthCheck } from '../../settings/model';
import { followUpModeFor, parseHashRoute } from '../../utils/route';
import { TERMINAL, type RunConfig } from '../types';
import { createMockApi } from './adapter';
import { buildDataset } from './fixture';

const baseCfg = (overrides: Partial<RunConfig> = {}): RunConfig => ({
  mode: 'fresh',
  planner: 'multiagent',
  time_budget_s: 60,
  penalize_changes: null,
  ...overrides,
});

async function waitTerminal(api: ReturnType<typeof createMockApi>, runId: string) {
  for (let i = 0; i < 2000; i++) {
    const r = await api.getRun(runId);
    if (TERMINAL.includes(r.status)) return r;
    await new Promise(res => setTimeout(res, 2));
  }
  throw new Error('Timed out waiting for terminal run status');
}

async function waitStatus(api: ReturnType<typeof createMockApi>, runId: string, status: string) {
  for (let i = 0; i < 2000; i++) {
    const r = await api.getRun(runId);
    if (r.status === status) return r;
    await new Promise(res => setTimeout(res, 2));
  }
  throw new Error(`Timed out waiting for run status ${status}`);
}

test('M01.3 & M01.5: malformed hash decoding does not throw; follow-up mode from validate_existing never stays validate_existing', () => {
  expect(parseHashRoute('#/planning/case/%')).toEqual(['planning', 'case', '%']);
  expect(parseHashRoute('')).toEqual(['dashboard']);
  expect(followUpModeFor('validate_existing', true)).toBe('replan');
  expect(followUpModeFor('validate_existing', false)).toBe('fresh');
  expect(followUpModeFor('replan', true)).toBe('replan');
});

test('M01.6 & M02.4: preflight validates planner & demo scenarios (quick-valid, timeout-demo, failed-demo)', async () => {
  const api = createMockApi({ speed: 0 });
  const imp = await api.importDataset({ files: [], mock_scenario: 'valid' });
  const rep = await api.getImport(imp.import_id);
  const snapId = rep.snapshot_id!;

  // Missing planner blocks fresh run in preflight
  const noPlanner = await api.checkRun(snapId, baseCfg({ planner: null }));
  expect(noPlanner.g6).toBe('FAILED');
  expect(noPlanner.blocking.some(i => i.code === 'PLANNER_REQUIRED')).toBe(true);

  // quick-valid reaches VALID_COMPLETE + exports schedule.csv
  const q = await api.startRun(snapId, baseCfg({ demo_run_scenario: 'quick-valid' }), 'q-1');
  await waitTerminal(api, q.run_id);
  const qRes = await api.getResult(q.run_id);
  expect(qRes.verdict).toBe('VALID_COMPLETE');
  expect(qRes.files.some(f => f.name === 'schedule.csv')).toBe(true);

  // timeout-demo reaches TIMEOUT verdict (distinct from FAILED/STOPPED)
  const to = await api.startRun(snapId, baseCfg({ demo_run_scenario: 'timeout-demo' }), 'to-1');
  await waitTerminal(api, to.run_id);
  const toRes = await api.getResult(to.run_id);
  expect(toRes.verdict).toBe('TIMEOUT');
  expect(toRes.files.find(f => f.name === 'schedule.csv')?.draft).toBe(true);

  // failed-demo reaches FAILED verdict
  const fl = await api.startRun(snapId, baseCfg({ demo_run_scenario: 'failed-demo' }), 'fl-1');
  await waitTerminal(api, fl.run_id);
  const flRes = await api.getResult(fl.run_id);
  expect(flRes.verdict).toBe('FAILED');
});

test('M07.1–M07.4: demo provider policy defaults to temp 0.01, blocks paid fallback without opt-in and checks temperature capability', async () => {
  const def = createDefaultSettings();
  expect(def.decision_temperature).toBe(0.01);
  expect(def.allow_cloud_inference).toBe(false);
  expect(def.allow_paid_inference).toBe(false);

  // Paid fallback without opt-in produces error
  const withPaidFallback = { ...def, fallback_provider_id: 'prov-openrouter' };
  const issues = evaluateSettingsPolicy(withPaidFallback, { requiresLlm: false });
  expect(issues.some(i => i.code === 'PAID_FALLBACK_BLOCKED')).toBe(true);

  // Unsupported temperature model rejected in LLM preflight
  const storageMap = new Map<string, string>();
  const storage = {
    getItem: (k: string) => storageMap.get(k) ?? null,
    setItem: (k: string, v: string) => void storageMap.set(k, v),
  };
  const badTempSettings = {
    ...def,
    allow_cloud_inference: true,
    allow_paid_inference: true,
    providers: def.providers.map(p =>
      p.id === 'prov-openrouter' ? { ...p, credential_state: 'DEMO_PRESENT' as const, simulated_health: 'CONNECTED' as const } : p,
    ),
    role_mappings: {
      ...def.role_mappings,
      planner_agent: { provider_id: 'prov-openrouter', model_id: 'demo-reasoning-pro' },
    },
  };
  saveDemoSettings(badTempSettings, storage);
  const api = createMockApi({ storage, speed: 0 });
  const imp = await api.importDataset({ files: [], mock_scenario: 'valid' });
  const rep = await api.getImport(imp.import_id);
  const check = await api.checkRun(rep.snapshot_id!, baseCfg({ method_profile: 'multiagent-llm-demo', decision_temperature: 0.01 }));
  expect(check.g6).toBe('FAILED');
  expect(check.blocking.some(i => i.code === 'UNSUPPORTED_TEMPERATURE_PARAM')).toBe(true);

  // Simulated health check runs with zero network
  const hc = simulateProviderHealthCheck(def.providers.find(p => p.id === 'prov-cloudflare')!);
  expect(hc.status).toBe('UNAVAILABLE'); // disabled by default
});

test('M08.1–M08.3: manual move proposal never mutates board, blocks hard lock & stale revision; mock assistant parses all 4 patterns', async () => {
  const api = createMockApi({ speed: 0 });
  const imp = await api.importDataset({ files: [], mock_scenario: 'existing' });
  const rep = await api.getImport(imp.import_id);
  const snapId = rep.snapshot_id!;
  const runStart = await api.startRun(snapId, baseCfg({ mode: 'replan' }), 'rep-1');
  await waitTerminal(api, runStart.run_id);
  const beforeRun = await api.getRun(runStart.run_id);

  // Valid unlocked event -> ACCEPTED_AS_PROPOSAL, board unchanged!
  const okProp = await api.proposeManualMove!(runStart.run_id, {
    request_id: 'mp-1',
    snapshot_id: snapId,
    expected_board_revision: beforeRun.board_revision,
    event_id: 'E:X1',
    day: 4,
    period_id: 10,
    room_id: 'R:Q30',
  });
  expect(okProp.outcome).toBe('ACCEPTED_AS_PROPOSAL');
  expect((await api.getRun(runStart.run_id)).board).toEqual(beforeRun.board);

  // Hard-locked event (E:L) -> REJECTED with requires_new_dataset
  const lockedProp = await api.proposeManualMove!(runStart.run_id, {
    request_id: 'mp-2',
    snapshot_id: snapId,
    expected_board_revision: beforeRun.board_revision,
    event_id: 'E:L',
    day: 4,
    period_id: 10,
    room_id: 'R:A101',
  });
  expect(lockedProp.outcome).toBe('REJECTED');
  expect(lockedProp.code).toBe('HARD_LOCK_FORBIDDEN');
  expect(lockedProp.requires_new_dataset).toBe(true);

  // Stale revision -> STALE_REVISION
  const staleProp = await api.proposeManualMove!(runStart.run_id, {
    request_id: 'mp-3',
    snapshot_id: snapId,
    expected_board_revision: beforeRun.board_revision - 1,
    event_id: 'E:X1',
    day: 4,
    period_id: 10,
    room_id: 'R:Q30',
  });
  expect(staleProp.outcome).toBe('STALE_REVISION');

  // Assistant mock parser patterns
  const ds = buildDataset('valid', snapId, 'h');
  const roomUnavail = parseMockAssistantQuery('Učebna Q12 je ve středu 13:00-14:30 nedostupná', ds);
  expect(roomUnavail.kind).toBe('HARD_UNAVAILABILITY');
  expect(roomUnavail.next_step).toBe('NEEDS_NEW_DATASET');

  const courseUnavail = parseMockAssistantQuery('Předmět Algoritmy nemůže být v pondělí 8:00-9:30', ds);
  expect(courseUnavail.kind).toBe('HARD_UNAVAILABILITY');
  expect(courseUnavail.next_step).toBe('NEEDS_NEW_DATASET');

  const softPref = parseMockAssistantQuery('Preferuji přesun E:X1 na úterý 9:45-11:15', ds);
  expect(softPref.kind).toBe('SOFT_PREFERENCE');
  expect(softPref.next_step).toBe('FEEDBACK_FLOW');

  const ambiguous = parseMockAssistantQuery('Přesuň přednášku na jindy', ds);
  expect(ambiguous.kind).toBe('NEEDS_CLARIFICATION');

  const unsupported = parseMockAssistantQuery('Vygeneruj úplně nový rozvrh přes GPT', ds);
  expect(unsupported.kind).toBe('UNSUPPORTED');
});

test('M09.3 & M09.4: communication graph edges and analytics counts/denominators distinguish 0 vs null', async () => {
  const api = createMockApi({ speed: 0 });
  const imp = await api.importDataset({ files: [], mock_scenario: 'valid' });
  const rep = await api.getImport(imp.import_id);
  const snapId = rep.snapshot_id!;
  const run = await api.startRun(snapId, baseCfg({ demo_run_scenario: 'quick-valid' }), 'an-1');
  await waitTerminal(api, run.run_id);
  const snap = await api.getRun(run.run_id);
  const events = await api.getEvents(run.run_id, 0);
  const ds = await api.getDataset(snapId);

  const analytics = computeRunAnalytics(ds, snap, events);
  expect(analytics.assigned).toBe(11);
  expect(analytics.total).toBe(11);
  expect(analytics.missing).toBe(0);
  expect(analytics.hardViolations).toBe(0);
  expect(analytics.diffMoved).toBeNull(); // fresh has no reference
  expect(analytics.llmCostUsd).toBeNull(); // unknown != 0
  expect(analytics.roomSlotOccupancy?.knownAvailableRoomSlots).toBe(4 * 6 * 5); // 4 rooms * 6 days * 5 periods = 120
  expect(analytics.roomSlotOccupancy?.occupiedDistinctRoomSlots).toBe(11);

  // The 'quick-valid' scenario has NO agent-to-agent communication: agents only solve locally and the
  // coordinator itself commits the transaction (self-edges are ignored). The graph must therefore stay empty.
  expect(extractCommunicationEdges(events)).toEqual([]);
});

test('M09.3: communication graph contains exactly the edges evidenced by recorded events of the default escalation scenario', async () => {
  const api = createMockApi({ speed: 0 });
  const imp = await api.importDataset({ files: [], mock_scenario: 'valid' });
  const rep = await api.getImport(imp.import_id);
  const run = await api.startRun(rep.snapshot_id!, baseCfg(), 'graph-1'); // default multi-agent escalation scenario
  await waitStatus(api, run.run_id, 'WAITING_FOR_HUMAN');
  const events = await api.getEvents(run.run_id, 0);
  const edges = extractCommunicationEdges(events);
  const edge = (from: string, to: string) => edges.find(e => e.from === from && e.to === to);

  // Negotiation: offer-01 A:1 -> A:2, counter-offer-02 A:2 -> A:1, offer-03 A:2 -> A:3, counter-offer-04 A:3 -> A:2, arbiter offer-05 ARB -> A:3.
  expect(edge('A:1', 'A:2')).toMatchObject({ count: 1, kinds: ['nabídka'] });
  expect(edge('A:2', 'A:1')).toMatchObject({ count: 1, kinds: ['protinabídka'] });
  expect(edge('A:3', 'A:2')).toMatchObject({ count: 1, kinds: ['protinabídka'] });
  expect(edge('ARB', 'A:3')).toMatchObject({ count: 1, kinds: ['nabídka'] });
  // Coalition invite A:2 -> {A:3, ARB} in addition to offer-03 A:2 -> A:3.
  expect(edge('A:2', 'A:3')).toMatchObject({ count: 2 });
  expect(edge('A:2', 'A:3')?.kinds.sort()).toEqual(['koalice', 'nabídka']);
  expect(edge('A:2', 'ARB')).toMatchObject({ count: 1, kinds: ['koalice'] });
  // Escalation: the coordinator raised HUMAN_INTERVENTION_REQUIRED; no human decision exists yet.
  expect(edge('coordinator', 'human')).toMatchObject({ count: 1, kinds: ['eskalace'] });
  expect(edge('human', 'coordinator')).toBeUndefined();

  // Every edge is backed by recorded events: the sum of counts equals the number of qualifying events.
  const qualifying = events.filter(e => {
    if (!e.actor_id) return false;
    if (e.type === 'OFFER_MADE' || e.type === 'COUNTER_OFFER') return typeof e.payload.to_agent_id === 'string' && e.payload.to_agent_id !== e.actor_id;
    if (e.type === 'COALITION_INVITE') return true;
    if (e.type === 'TRANSACTION_COMMITTED' || e.type === 'TRANSACTION_REJECTED') return e.actor_id !== 'coordinator';
    if (e.type === 'HUMAN_INTERVENTION_REQUIRED') return true;
    return false;
  });
  const coalitionTargets = events.filter(e => e.type === 'COALITION_INVITE').reduce((n, e) => n + (e.payload.member_agent_ids as string[]).filter(m => m !== e.actor_id).length, 0);
  const nonCoalition = qualifying.filter(e => e.type !== 'COALITION_INVITE').length;
  expect(edges.reduce((n, e) => n + e.count, 0)).toBe(nonCoalition + coalitionTargets);

  // No edge originates from solver/validator.
  expect(edges.some(e => e.from === 'solver' || e.from === 'validator')).toBe(false);
  // No events -> no edges.
  expect(extractCommunicationEdges([])).toEqual([]);
});

test('BUG-002 regression: storage-less mock instances are isolated (no shared state, idempotency keys or runs)', async () => {
  const a = createMockApi({ speed: 0 });
  const impA = await a.importDataset({ files: [], mock_scenario: 'valid' });
  const repA = await a.getImport(impA.import_id);
  const runA = await a.startRun(repA.snapshot_id!, baseCfg(), 'shared-request-id');

  const b = createMockApi({ speed: 0 });
  expect(await b.listRuns()).toEqual([]);
  const impB = await b.importDataset({ files: [], mock_scenario: 'valid' });
  const repB = await b.getImport(impB.import_id);
  const runB = await b.startRun(repB.snapshot_id!, baseCfg(), 'shared-request-id'); // same request_id must NOT be deduplicated across instances
  expect(await b.listRuns()).toHaveLength(1);
  expect(runB.run_id).toBe(runA.run_id); // both instances count from 1, independently
  await waitStatus(a, runA.run_id, 'WAITING_FOR_HUMAN');
  await waitStatus(b, runB.run_id, 'WAITING_FOR_HUMAN');
});
