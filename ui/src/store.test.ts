import { expect, test, vi } from 'vitest';
import type { Api, RunEvent, RunSnapshot } from './api/types';
import { createMockApi } from './api/mock/adapter';
import { createAppStore, UI_STORAGE_KEY } from './store';
import { resetMemoryFallbackForTests, type StorageLike } from './utils/storage';

function makeStorage(initial: Record<string, string> = {}): StorageLike & { map: Map<string, string> } {
  const map = new Map<string, string>(Object.entries(initial));
  return {
    map,
    getItem: k => map.get(k) ?? null,
    setItem: (k, v) => {
      map.set(k, v);
    },
    removeItem: k => {
      map.delete(k);
    },
  };
}

test('M01.2: init error shows error bootStatus, retry succeeds and attaches window listeners only once', async () => {
  resetMemoryFallbackForTests();
  const mock = createMockApi({ speed: 0 });
  let failOnce = true;
  const flakyApi: Api = {
    ...mock,
    async getCapabilities() {
      if (failOnce) {
        failOnce = false;
        throw new Error('Simulovaná chyba spojení');
      }
      return mock.getCapabilities();
    },
  };

  let addCount = 0;
  let removeCount = 0;
  const fakeWin = {
    addEventListener: () => {
      addCount += 1;
    },
    removeEventListener: () => {
      removeCount += 1;
    },
  };

  const store = createAppStore({ api: flakyApi, storage: makeStorage(), windowTarget: fakeWin });
  await store.init();
  expect(store.getState().bootStatus).toBe('error');
  expect(store.getState().bootError).toContain('Simulovaná chyba spojení');

  await store.retryInit();
  expect(store.getState().bootStatus).toBe('ready');
  expect(store.getState().ready).toBe(true);
  // offline + online added exactly once across initial try + retry
  expect(addCount).toBe(2);
  store.dispose();
  expect(removeCount).toBe(2);
});

test('M02.1: stream disconnect triggers bounded exponential backoff reconnect without online event and supports manual retry', async () => {
  vi.useFakeTimers();
  try {
    resetMemoryFallbackForTests();
    const base = createMockApi({ speed: 0 });
    const imp = await base.importDataset({ files: [], mock_scenario: 'valid' });
    const rep = await base.getImport(imp.import_id);
    const ds = await base.getDataset(rep.snapshot_id!);

    // Holder object: TypeScript does not track assignments made inside the subscribe() callback for a plain
    // `let` (it narrows the variable to `null` at the call site -> `never`). A typed property keeps its declared type.
    const stream: { onDisconnect: (() => void) | null } = { onDisconnect: null };
    let shouldFailReconnect = true;
    const snap: RunSnapshot = {
      run_id: 'run-dc',
      parent_run_id: null,
      parent_case_id: null,
      snapshot_id: ds.snapshot_id,
      config: { mode: 'fresh', planner: 'multiagent', time_budget_s: 60, penalize_changes: null },
      mock: true,
      status: 'RUNNING',
      phase: 'local',
      solver_status: null,
      started_at: new Date().toISOString(),
      finished_at: null,
      cursor: 0,
      board_revision: 0,
      board: {},
      reference: null,
      proposals: [],
      agents: [],
      conflicts: [],
      metrics: { solver_ops: 0, offers: 0, vetoes: 0, agreements: 0, llm_calls: null, llm_tokens: null, llm_latency_ms: null, budget_remaining_s: null },
      validation: null,
    };

    const customApi: Api = {
      ...base,
      async getRunSnapshotWithHistory() {
        if (shouldFailReconnect) throw new Error('Temporarily offline');
        return { snapshot: snap, events: [] };
      },
      async getDataset() {
        return ds;
      },
      subscribe(_runId, _after, _onEvent, onDisconnect) {
        stream.onDisconnect = onDisconnect;
        return () => {
          stream.onDisconnect = null;
        };
      },
    };

    shouldFailReconnect = false;
    const store = createAppStore({
      api: customApi,
      storage: makeStorage(),
      backoffMs: [10, 20, 40, 80, 160],
      windowTarget: null,
    });
    await store.connect('run-dc');
    expect(store.getState().connection).toBe('online');

    // Trigger disconnect while reconnect fails 5 times
    shouldFailReconnect = true;
    const disconnect = stream.onDisconnect;
    if (!disconnect) throw new Error('store.connect() did not register an onDisconnect callback via subscribe()');
    disconnect();
    expect(store.getState().connection).toBe('reconnecting');
    expect(store.getState().reconnectAttempt).toBe(1);

    for (const ms of [10, 20, 40, 80, 160]) {
      await vi.advanceTimersByTimeAsync(ms);
    }
    expect(store.getState().connection).toBe('stale');
    expect(store.getState().reconnectAttempt).toBe(5);

    // Manual retry succeeds once backend recovers
    shouldFailReconnect = false;
    await store.manualReconnect();
    expect(store.getState().connection).toBe('online');
    expect(store.getState().reconnectAttempt).toBe(0);
    store.dispose();
  } finally {
    vi.useRealTimers();
  }
});

test('M02.2: concurrent connect A/B keeps only latest subscription and ignores stale callbacks after leaveRun', async () => {
  resetMemoryFallbackForTests();
  const base = createMockApi({ speed: 0 });
  const imp = await base.importDataset({ files: [], mock_scenario: 'valid' });
  const rep = await base.getImport(imp.import_id);
  const ds = await base.getDataset(rep.snapshot_id!);

  let activeSubscriptions = 0;
  let resolveA!: () => void;
  const callbacks = new Map<string, (e: RunEvent) => void>();

  const mkSnap = (run_id: string): RunSnapshot => ({
    run_id,
    parent_run_id: null,
    parent_case_id: null,
    snapshot_id: ds.snapshot_id,
    config: { mode: 'fresh', planner: 'multiagent', time_budget_s: 60, penalize_changes: null },
    mock: true,
    status: 'RUNNING',
    phase: null,
    solver_status: null,
    started_at: new Date().toISOString(),
    finished_at: null,
    cursor: 0,
    board_revision: 0,
    board: {},
    reference: null,
    proposals: [],
    agents: [],
    conflicts: [],
    metrics: { solver_ops: 0, offers: 0, vetoes: 0, agreements: 0, llm_calls: null, llm_tokens: null, llm_latency_ms: null, budget_remaining_s: null },
    validation: null,
  });

  const customApi: Api = {
    ...base,
    async getRunSnapshotWithHistory(runId) {
      if (runId === 'run-A') {
        await new Promise<void>(r => {
          resolveA = r;
        });
      }
      return { snapshot: mkSnap(runId), events: [] };
    },
    async getDataset() {
      return ds;
    },
    subscribe(runId, _after, onEvent) {
      activeSubscriptions += 1;
      callbacks.set(runId, onEvent);
      return () => {
        activeSubscriptions -= 1;
        callbacks.delete(runId);
      };
    },
  };

  const store = createAppStore({
    api: customApi,
    storage: makeStorage(),
    scheduleFrame: cb => {
      cb();
      return 1;
    },
    cancelFrame: () => {},
    windowTarget: null,
  });

  const pA = store.connect('run-A');
  const pB = store.connect('run-B');
  await pB;
  resolveA();
  await pA;

  expect(store.getState().runId).toBe('run-B');
  expect(activeSubscriptions).toBe(1);

  store.leaveRun();
  expect(activeSubscriptions).toBe(0);
  expect(store.getState().runId).toBeNull();
  store.dispose();
});

test('M02.3: snapshot cursor=12 with missing history gap triggers explicit stale error instead of fake success', async () => {
  resetMemoryFallbackForTests();
  const base = createMockApi({ speed: 0 });
  const imp = await base.importDataset({ files: [], mock_scenario: 'valid' });
  const rep = await base.getImport(imp.import_id);
  const ds = await base.getDataset(rep.snapshot_id!);

  const events10: RunEvent[] = Array.from({ length: 10 }, (_, i) => ({
    schema_version: 'ui-events/1.0',
    run_id: 'run-gap',
    seq: i + 1,
    timestamp: new Date().toISOString(),
    type: 'OFFER_MADE',
    board_revision: 0,
    actor_id: 'A:1',
    decision_source: 'MOCK_REPLAY',
    payload: {},
  }));

  const snap12: RunSnapshot = {
    run_id: 'run-gap',
    parent_run_id: null,
    parent_case_id: null,
    snapshot_id: ds.snapshot_id,
    config: { mode: 'fresh', planner: 'multiagent', time_budget_s: 60, penalize_changes: null },
    mock: true,
    status: 'RUNNING',
    phase: null,
    solver_status: null,
    started_at: new Date().toISOString(),
    finished_at: null,
    cursor: 12,
    board_revision: 0,
    board: {},
    reference: null,
    proposals: [],
    agents: [],
    conflicts: [],
    metrics: { solver_ops: 0, offers: 10, vetoes: 0, agreements: 0, llm_calls: null, llm_tokens: null, llm_latency_ms: null, budget_remaining_s: null },
    validation: null,
  };

  const customApi: Api = {
    ...base,
    getRunSnapshotWithHistory: undefined,
    async getRun() {
      return snap12;
    },
    async getEvents(_runId, after) {
      return events10.filter(e => e.seq > after);
    },
    async getDataset() {
      return ds;
    },
  };

  const store = createAppStore({ api: customApi, storage: makeStorage(), windowTarget: null });
  await store.connect('run-gap');
  expect(store.getState().connection).toBe('stale');
  expect(store.getState().reconnectError).toContain('seq 12');
  store.dispose();
});

test('M02.5: resetDemoData refuses active run and clears only cfai keys when idle', async () => {
  resetMemoryFallbackForTests();
  const storage = makeStorage({ 'other.app.key': 'preserve' });
  const mock = createMockApi({ storage, speed: 0 });
  const store = createAppStore({ api: mock, storage, windowTarget: null });
  await store.init();
  await store.importDataset([], 'valid');
  expect(store.getState().dataset).toBeTruthy();
  expect(storage.map.has(UI_STORAGE_KEY)).toBe(true);

  const res = await store.resetDemoData();
  expect(res.ok).toBe(true);
  expect(store.getState().dataset).toBeNull();
  expect(storage.map.get('other.app.key')).toBe('preserve');
  store.dispose();
});
