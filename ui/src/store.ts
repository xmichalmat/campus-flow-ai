// Application state and stream lifecycle (M01, M02).
// Keeps apart: transport connection (online/reconnecting/stale), boot lifecycle (loading/ready/error),
// run lifecycle (run.status), solver status, validation and human cases.
import { useSyncExternalStore } from 'react';
import { api as defaultApi } from './api';
import {
  ApiError,
  TERMINAL,
  type Api,
  type Capabilities,
  type Dataset,
  type Id,
  type ImportReport,
  type RunConfig,
  type RunEvent,
  type RunSnapshot,
  type RunSummary,
} from './api/types';
import { t } from './i18n';
import { applyEvent } from './run/reducer';
import { getCryptoContextWarning, safeRandomId } from './utils/crypto';
import {
  getBrowserSessionStorage,
  readVersioned,
  removeStoredKey,
  subscribeStorageIssue,
  writeVersioned,
  type StorageLike,
} from './utils/storage';

export type ConnectionState = 'online' | 'reconnecting' | 'stale';
export type BootStatus = 'loading' | 'ready' | 'error';

export interface State {
  ready: boolean;
  bootStatus: BootStatus;
  bootError: string | null;
  persistenceWarning: string | null;
  cryptoWarning: string | null;
  caps: Capabilities | null;
  importReport: ImportReport | null;
  importBusy: boolean;
  importError: string | null;
  dataset: Dataset | null; // active dataset; a rejected import does not change it
  runId: Id | null;
  run: RunSnapshot | null;
  runDataset: Dataset | null;
  events: RunEvent[];
  connection: ConnectionState;
  reconnectAttempt: number;
  reconnectMax: number;
  reconnectError: string | null;
  runs: RunSummary[];
  draft: Partial<RunConfig> | null; // prefilled configuration for a follow-up run
}

export const UI_STORAGE_KEY = 'cfai.ui';
const UI_STORAGE_VERSION = 1;
export const RECONNECT_BACKOFF_MS = [500, 1000, 2000, 4000, 8000] as const;

interface SavedUiState {
  snapshot_id?: Id;
  runId?: Id | null;
  draft?: Partial<RunConfig> | null;
  importId?: Id;
}

function migrateLegacyUi(raw: unknown): SavedUiState | null {
  if (!raw || typeof raw !== 'object') return null;
  const o = raw as Record<string, unknown>;
  const out: SavedUiState = {};
  if (typeof o.snapshot_id === 'string') out.snapshot_id = o.snapshot_id;
  if (typeof o.runId === 'string') out.runId = o.runId;
  if (typeof o.importId === 'string') out.importId = o.importId;
  if (o.draft && typeof o.draft === 'object') out.draft = o.draft as Partial<RunConfig>;
  return out;
}

export const errorText = (e: unknown) =>
  e instanceof ApiError ? `${e.message} (${e.code})` : e instanceof Error ? e.message : String(e);
export const newId = (prefix: string) => safeRandomId(prefix);
export const isActive = (run: RunSnapshot | null) => !!run && !TERMINAL.includes(run.status);

export interface StoreDeps {
  api: Api;
  storage?: StorageLike | null;
  backoffMs?: readonly number[];
  scheduleFrame?: (cb: () => void) => number;
  cancelFrame?: (id: number) => void;
  windowTarget?: Pick<Window, 'addEventListener' | 'removeEventListener'> | null;
  navigatorOnline?: () => boolean;
}

export function createAppStore(deps: StoreDeps) {
  const api = deps.api;
  const storage = deps.storage ?? null;
  const backoff = deps.backoffMs ?? RECONNECT_BACKOFF_MS;
  const scheduleFrame =
    deps.scheduleFrame ??
    (typeof requestAnimationFrame === 'function'
      ? (cb: () => void) => requestAnimationFrame(cb)
      : (cb: () => void) => Number(setTimeout(cb, 0)));
  const cancelFrame =
    deps.cancelFrame ??
    (typeof cancelAnimationFrame === 'function'
      ? (id: number) => cancelAnimationFrame(id)
      : (id: number) => clearTimeout(id));
  const win = deps.windowTarget === undefined ? (typeof window !== 'undefined' ? window : null) : deps.windowTarget;
  const isOnline = deps.navigatorOnline ?? (() => (typeof navigator !== 'undefined' ? navigator.onLine : true));

  let state: State = {
    ready: false,
    bootStatus: 'loading',
    bootError: null,
    persistenceWarning: null,
    cryptoWarning: getCryptoContextWarning(),
    caps: null,
    importReport: null,
    importBusy: false,
    importError: null,
    dataset: null,
    runId: null,
    run: null,
    runDataset: null,
    events: [],
    connection: isOnline() ? 'online' : 'stale',
    reconnectAttempt: 0,
    reconnectMax: backoff.length,
    reconnectError: null,
    runs: [],
    draft: null,
  };

  const subs = new Set<() => void>();
  let unsubscribeStream: (() => void) | null = null;
  let refreshTimer: ReturnType<typeof setTimeout> | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let pending: RunEvent[] = [];
  let frameId: number | null = null;
  let connectGen = 0; // monotonic generation token preventing stale async overwrites
  let consecutiveGapReloads = 0;
  let listenersAttached = false;
  let unsubStorageIssue: (() => void) | null = null;
  let initPromise: Promise<void> | null = null;

  const getState = () => state;

  function persist(next: State) {
    const issue = writeVersioned<SavedUiState>(storage, UI_STORAGE_KEY, UI_STORAGE_VERSION, {
      snapshot_id: next.dataset?.snapshot_id,
      runId: next.runId,
      draft: next.draft,
      importId: next.importReport?.import_id,
    });
    if (issue && next.persistenceWarning !== issue.message) {
      state = { ...state, persistenceWarning: issue.message };
    }
  }

  function set(patch: Partial<State>, shouldPersist = true) {
    state = { ...state, ...patch };
    if (shouldPersist) persist(state);
    subs.forEach(f => f());
  }

  function clearReconnectTimer() {
    if (reconnectTimer != null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  function clearPendingFrame() {
    if (frameId != null) {
      cancelFrame(frameId);
      frameId = null;
    }
    pending = [];
  }

  function teardownStream() {
    if (refreshTimer != null) clearTimeout(refreshTimer);
    refreshTimer = null;
    clearReconnectTimer();
    clearPendingFrame();
    unsubscribeStream?.();
    unsubscribeStream = null;
  }

  const onOffline = () => {
    clearReconnectTimer();
    set({ connection: 'stale', reconnectError: 'Prohlížeč hlásí režim offline.' }, false);
  };

  const onOnline = () => {
    if (state.runId) {
      void connect(state.runId).catch(() => {});
    } else {
      set({ connection: 'online', reconnectAttempt: 0, reconnectError: null }, false);
    }
  };

  function ensureListeners() {
    if (listenersAttached) return;
    listenersAttached = true;
    win?.addEventListener('offline', onOffline);
    win?.addEventListener('online', onOnline);
    unsubStorageIssue = subscribeStorageIssue(issue => {
      if (issue) set({ persistenceWarning: issue.message }, false);
    });
  }

  function dispose() {
    connectGen += 1;
    teardownStream();
    if (listenersAttached) {
      win?.removeEventListener('offline', onOffline);
      win?.removeEventListener('online', onOnline);
      listenersAttached = false;
    }
    unsubStorageIssue?.();
    unsubStorageIssue = null;
  }

  function scheduleReconnect(runId: Id, gen: number, attemptIndex = 0) {
    if (gen !== connectGen || state.runId !== runId) return;
    if (state.run && TERMINAL.includes(state.run.status)) {
      teardownStream();
      set({ connection: 'online', reconnectAttempt: 0, reconnectError: null }, false);
      return;
    }
    clearReconnectTimer();
    if (attemptIndex >= backoff.length) {
      set(
        {
          connection: 'stale',
          reconnectAttempt: backoff.length,
          reconnectError: `Spojení se nepodařilo automaticky obnovit ani po ${backoff.length} pokusech. Použijte ruční obnovení.`,
        },
        false,
      );
      return;
    }
    const nextAttempt = attemptIndex + 1;
    set(
      {
        connection: 'reconnecting',
        reconnectAttempt: nextAttempt,
        reconnectError: null,
      },
      false,
    );
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      if (gen !== connectGen || state.runId !== runId) return;
      const expectedGen = connectGen + 1;
      void connectInternal(runId, true).catch(() => {
        if (connectGen !== expectedGen || state.runId !== runId) return;
        scheduleReconnect(runId, expectedGen, attemptIndex + 1);
      });
    }, backoff[attemptIndex]);
  }

  async function loadSnapshotAndConsistentHistory(runId: Id): Promise<{ run: RunSnapshot; events: RunEvent[]; gapUnrecoverable: boolean }> {
    if (api.getRunSnapshotWithHistory) {
      const { snapshot, events } = await api.getRunSnapshotWithHistory(runId);
      const deduped = deduplicateAndSort(events, snapshot.cursor);
      const hasGap = hasSequenceGap(deduped, snapshot.cursor);
      return { run: snapshot, events: deduped, gapUnrecoverable: hasGap };
    }
    // Sequential fallback: getRun first, then getEvents so history is never behind snapshot.cursor.
    const run = await api.getRun(runId);
    let history = await api.getEvents(runId, 0);
    let deduped = deduplicateAndSort(history, run.cursor);
    if (hasSequenceGap(deduped, run.cursor)) {
      // One catch-up fetch in case the backend was still flushing events up to cursor.
      const maxSeq = deduped.length ? deduped[deduped.length - 1].seq : 0;
      const tail = await api.getEvents(runId, maxSeq);
      deduped = deduplicateAndSort([...deduped, ...tail], run.cursor);
    }
    return { run, events: deduped, gapUnrecoverable: hasSequenceGap(deduped, run.cursor) };
  }

  function deduplicateAndSort(events: RunEvent[], maxCursor: number): RunEvent[] {
    const bySeq = new Map<number, RunEvent>();
    for (const e of events) {
      if (e.seq > 0 && e.seq <= maxCursor && !bySeq.has(e.seq)) {
        bySeq.set(e.seq, e);
      }
    }
    return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
  }

  function hasSequenceGap(sorted: RunEvent[], cursor: number): boolean {
    if (cursor === 0) return false;
    if (sorted.length !== cursor) return true;
    for (let i = 0; i < sorted.length; i++) {
      if (sorted[i].seq !== i + 1) return true;
    }
    return false;
  }

  async function connectInternal(runId: Id, isReconnect: boolean): Promise<void> {
    const myGen = ++connectGen;
    teardownStream();

    const { run, events, gapUnrecoverable } = await loadSnapshotAndConsistentHistory(runId);
    if (myGen !== connectGen) return; // superseded by newer connect/leaveRun

    const runDataset =
      state.runDataset?.snapshot_id === run.snapshot_id
        ? state.runDataset
        : await api.getDataset(run.snapshot_id);
    if (myGen !== connectGen) return;

    if (gapUnrecoverable) {
      set({
        runId,
        run,
        runDataset,
        events,
        connection: 'stale',
        reconnectAttempt: 0,
        reconnectError: `Historie událostí pro běh ${runId} je neúplná (mezera do seq ${run.cursor}). Stav může být zastaralý.`,
      });
      return;
    }

    if (!isReconnect) consecutiveGapReloads = 0;

    set({
      runId,
      run,
      runDataset,
      events,
      connection: 'online',
      reconnectAttempt: 0,
      reconnectError: null,
    });

    // No live stream subscription needed for an already terminal run.
    if (TERMINAL.includes(run.status)) {
      return;
    }

    if (!run.mock) {
      // The event stream carries activity. Only the authoritative snapshot carries the committed board.
      const refresh = async () => {
        try {
          const next = await loadSnapshotAndConsistentHistory(runId);
          if (myGen !== connectGen) return;
          if (!next.gapUnrecoverable && next.run.cursor >= (state.run?.cursor ?? 0)) {
            set({ run: next.run, events: next.events }, false);
            if (TERMINAL.includes(next.run.status)) {
              teardownStream();
              const runs = await api.listRuns();
              if (myGen === connectGen) set({ runs }, false);
              return;
            }
          }
        } catch {
          // Streaming remains active while a transient snapshot read fails.
        }
        if (myGen === connectGen) refreshTimer = setTimeout(refresh, 1200);
      };
      refreshTimer = setTimeout(refresh, 1200);
    }

    const unsub = api.subscribe(
      runId,
      run.cursor,
      e => {
        if (myGen !== connectGen) return;
        onEvent(e, myGen);
      },
      () => {
        if (myGen !== connectGen) return;
        unsubscribeStream?.();
        unsubscribeStream = null;
        scheduleReconnect(runId, myGen, 0);
      },
    );
    if (myGen !== connectGen) {
      unsub();
      return;
    }
    unsubscribeStream = unsub;
  }

  async function connect(runId: Id): Promise<void> {
    return connectInternal(runId, false);
  }

  function onEvent(e: RunEvent, gen: number) {
    if (gen !== connectGen) return;
    pending.push(e);
    if (frameId == null) {
      frameId = scheduleFrame(() => flush(gen));
    }
  }

  function flush(gen: number) {
    frameId = null;
    if (gen !== connectGen) {
      pending = [];
      return;
    }
    const batch = pending;
    pending = [];
    let { run } = state;
    const { runId } = state;
    if (!run || !runId) return;

    const applied: RunEvent[] = [];
    for (const e of batch) {
      const r = applyEvent(run, e);
      if (r.status === 'gap') {
        consecutiveGapReloads += 1;
        if (consecutiveGapReloads > 2) {
          teardownStream();
          set(
            {
              connection: 'stale',
              reconnectError: `Opakovaná mezera v sekvenci událostí (očekáváno seq ${run.cursor + 1}, přišlo seq ${e.seq}). Automatická obnova zastavena.`,
            },
            false,
          );
          return;
        }
        const expectedGen = connectGen + 1;
        void connectInternal(runId, true).catch(() => {
          if (connectGen === expectedGen) scheduleReconnect(runId, expectedGen, 0);
        });
        return;
      }
      if (r.status !== 'applied') continue; // duplicate or foreign run
      run = r.snapshot;
      applied.push(e);
    }

    if (!applied.length) return;
    consecutiveGapReloads = 0;

    // Ensure no duplicate seq enters state.events even across reconnect boundaries.
    const existingSeqs = new Set(state.events.map(x => x.seq));
    const fresh = applied.filter(x => !existingSeqs.has(x.seq));
    set({ run, events: [...state.events, ...fresh] });

    if (TERMINAL.includes(run.status)) {
      teardownStream();
      void api.listRuns().then(
        runs => {
          set({ runs }, false);
        },
        () => {},
      );
    }
  }

  async function manualReconnect(): Promise<void> {
    if (!state.runId) {
      set({ connection: 'online', reconnectAttempt: 0, reconnectError: null }, false);
      return;
    }
    const runId = state.runId;
    consecutiveGapReloads = 0;
    set({ connection: 'reconnecting', reconnectAttempt: 1, reconnectError: null }, false);
    try {
      await connectInternal(runId, false);
    } catch (e) {
      set(
        {
          connection: 'stale',
          reconnectAttempt: backoff.length,
          reconnectError: `Ruční obnovení spojení selhalo: ${errorText(e)}`,
        },
        false,
      );
    }
  }

  async function followImport(import_id: Id) {
    let rep = await api.getImport(import_id);
    while (rep.status === 'UPLOADING' || rep.status === 'VALIDATING') {
      set({ importReport: rep });
      await new Promise(r => setTimeout(r, 250));
      rep = await api.getImport(import_id);
    }
    set({ importReport: rep });
    if (rep.status === 'ACCEPTED' && rep.snapshot_id && (!rep.candidate || rep.local_simulation_allowed)) {
      const dataset = await api.getDataset(rep.snapshot_id);
      if (state.run && TERMINAL.includes(state.run.status)) leaveRun();
      set({ dataset, draft: null });
    }
  }

  async function changeLocalSimulation(revoke = false) {
    const rep = state.importReport;
    if (!rep?.candidate || state.importBusy) return;
    set({ importBusy: true, importError: null });
    try {
      if (revoke && api.revokeLocalSimulation && rep.simulation_receipt) {
        await api.revokeLocalSimulation(rep.simulation_receipt.import_id, rep.candidate.fingerprint, rep.simulation_receipt.grant_id);
        if (state.dataset?.snapshot_id === rep.candidate.fingerprint) set({ dataset: null, draft: null });
      } else if (!revoke && api.grantLocalSimulation) {
        await api.grantLocalSimulation(rep.import_id, rep.candidate.fingerprint);
      }
      await followImport(rep.import_id);
    } catch (e) {
      set({ importError: errorText(e) });
    } finally {
      set({ importBusy: false });
    }
  }

  async function init(): Promise<void> {
    if (initPromise) return initPromise;
    ensureListeners();
    set({ bootStatus: 'loading', bootError: null, cryptoWarning: getCryptoContextWarning() }, false);

    const runInit = async () => {
      try {
        const readRes = readVersioned<SavedUiState>(storage, UI_STORAGE_KEY, UI_STORAGE_VERSION, {}, migrateLegacyUi);
        const saved = readRes.value;
        const persistenceWarning = readRes.issue?.message ?? state.persistenceWarning;

        const [caps, runs] = await Promise.all([api.getCapabilities(), api.listRuns()]);
        const rep = saved.importId ? await api.getImport(saved.importId).catch(() => null) : null;
        set({ caps, runs, importReport: rep, persistenceWarning }, false);

        if (saved.snapshot_id) {
          await api.getDataset(saved.snapshot_id).then(
            dataset => {
              if (dataset.data_kind !== 'hybrid' || dataset.local_simulation_allowed !== false) {
                set({ dataset, draft: saved.draft ?? null }, false);
              }
            },
            () => {},
          );
        }
        if (saved.runId) {
          await connect(saved.runId).catch(() => set({ runId: null }, false));
        }
        set({ ready: true, bootStatus: 'ready', bootError: null }, true);

        const unsettled =
          rep &&
          (rep.status === 'UPLOADING' ||
            rep.status === 'VALIDATING' ||
            (rep.status === 'ACCEPTED' && rep.snapshot_id !== saved.snapshot_id && (!rep.candidate || rep.local_simulation_allowed)));
        if (unsettled) {
          set({ importBusy: true }, false);
          void followImport(rep.import_id)
            .catch(e => set({ importError: errorText(e) }, false))
            .finally(() => set({ importBusy: false }, false));
        }
      } catch (e) {
        set(
          {
            ready: false,
            bootStatus: 'error',
            bootError: `Inicializace aplikace selhala: ${errorText(e)}`,
          },
          false,
        );
      } finally {
        initPromise = null;
      }
    };

    initPromise = runInit();
    return initPromise;
  }

  async function retryInit(): Promise<void> {
    initPromise = null;
    return init();
  }

  async function importDataset(files: File[], mock_scenario?: string) {
    set({ importBusy: true, importError: null, importReport: null });
    try {
      await followImport((await api.importDataset({ files, mock_scenario })).import_id);
    } catch (e) {
      set({ importError: errorText(e) });
    } finally {
      set({ importBusy: false });
    }
  }

  async function startRun(config: RunConfig, request_id: string) {
    if (!state.dataset) throw new Error(t.common.noActiveDataset);
    const { run_id } = await api.startRun(state.dataset.snapshot_id, config, request_id);
    await connect(run_id);
    const runs = await api.listRuns().catch(() => state.runs);
    set({ draft: null, runs });
  }

  function stopRun(request_id: string) {
    if (!state.runId) return Promise.reject(new Error('Žádný aktivní běh není vybrán.'));
    return api.sendCommand(state.runId, { command: 'STOP', request_id });
  }

  function leaveRun(draft: Partial<RunConfig> | null = null, dataset: Dataset | null = null) {
    connectGen += 1;
    teardownStream();
    set({
      runId: null,
      run: null,
      runDataset: null,
      events: [],
      draft,
      dataset: dataset ?? state.dataset,
      connection: isOnline() ? 'online' : 'stale',
      reconnectAttempt: 0,
      reconnectError: null,
    });
  }

  async function resetDemoData(): Promise<{ ok: boolean; message: string }> {
    if (isActive(state.run)) {
      return { ok: false, message: 'Nelze resetovat demo data během aktivního běhu. Nejprve běh zastavte nebo dokončete.' };
    }
    connectGen += 1;
    teardownStream();
    await api.resetDemoData?.();
    removeStoredKey(storage, UI_STORAGE_KEY);
    set(
      {
        importReport: null,
        importBusy: false,
        importError: null,
        dataset: null,
        runId: null,
        run: null,
        runDataset: null,
        events: [],
        runs: [],
        draft: null,
        connection: isOnline() ? 'online' : 'stale',
        reconnectAttempt: 0,
        reconnectError: null,
      },
      false,
    );
    return { ok: true, message: 'Ukázková data této relace byla bezpečně vymazána.' };
  }

  function simulateDisconnect() {
    if (state.runId && api.simulateDisconnect) {
      api.simulateDisconnect(state.runId);
    }
  }

  function dismissWarnings() {
    set({ persistenceWarning: null }, false);
  }

  function subscribe(cb: () => void) {
    subs.add(cb);
    return () => {
      subs.delete(cb);
    };
  }

  return {
    getState,
    subscribe,
    init,
    retryInit,
    connect,
    manualReconnect,
    importDataset,
    followImport,
    changeLocalSimulation,
    startRun,
    stopRun,
    leaveRun,
    resetDemoData,
    simulateDisconnect,
    dismissWarnings,
    dispose,
  };
}

const defaultStore = createAppStore({
  api: defaultApi,
  storage: getBrowserSessionStorage(),
});

export const getState = defaultStore.getState;
export const useStore = () => useSyncExternalStore(defaultStore.subscribe, defaultStore.getState);
export const init = defaultStore.init;
export const retryInit = defaultStore.retryInit;
export const connect = defaultStore.connect;
export const manualReconnect = defaultStore.manualReconnect;
export const importDataset = defaultStore.importDataset;
export const startRun = defaultStore.startRun;
export const stopRun = defaultStore.stopRun;
export const leaveRun = defaultStore.leaveRun;
export const resetDemoData = defaultStore.resetDemoData;
export const simulateDisconnect = defaultStore.simulateDisconnect;
export const dismissWarnings = defaultStore.dismissWarnings;

export const acceptImport = defaultStore.followImport;
export const changeLocalSimulation = defaultStore.changeLocalSimulation;
