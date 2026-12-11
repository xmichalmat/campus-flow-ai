// Application state. Keeps apart: the transport connection (connection), the run lifecycle
// (run.status), solver status, validation and human cases (all inside the backend's run snapshot).
import { useSyncExternalStore } from 'react';
import { api } from './api';
import { ApiError, TERMINAL, type Capabilities, type Dataset, type Id, type ImportReport, type RunConfig, type RunEvent, type RunSnapshot, type RunSummary } from './api/types';
import { t } from './i18n';
import { applyEvent } from './run/reducer';

export interface State {
  ready: boolean;
  caps: Capabilities | null;
  importReport: ImportReport | null;
  importBusy: boolean;
  importError: string | null;
  dataset: Dataset | null; // active dataset; a rejected import does not change it
  runId: Id | null;
  run: RunSnapshot | null;
  runDataset: Dataset | null;
  events: RunEvent[];
  connection: 'online' | 'stale';
  runs: RunSummary[];
  draft: Partial<RunConfig> | null; // prefilled configuration for a follow-up run
}

const KEY = 'cfai.ui';
let state: State = {
  ready: false, caps: null, importReport: null, importBusy: false, importError: null, dataset: null,
  runId: null, run: null, runDataset: null, events: [], connection: navigator.onLine ? 'online' : 'stale', runs: [], draft: null,
};
const subs = new Set<() => void>();
let unsubscribe: (() => void) | null = null;

export const getState = () => state;
function set(patch: Partial<State>) {
  state = { ...state, ...patch };
  sessionStorage.setItem(KEY, JSON.stringify({ snapshot_id: state.dataset?.snapshot_id, runId: state.runId, draft: state.draft, importId: state.importReport?.import_id }));
  subs.forEach(f => f());
}
export const useStore = () => useSyncExternalStore(cb => (subs.add(cb), () => subs.delete(cb)), getState);
export const errorText = (e: unknown) => (e instanceof ApiError ? `${e.message} (${e.code})` : e instanceof Error ? e.message : String(e));
export const newId = (prefix: string) => `${prefix}-${crypto.randomUUID()}`;
export const isActive = (run: RunSnapshot | null) => !!run && !TERMINAL.includes(run.status);

export async function init() {
  const saved = JSON.parse(sessionStorage.getItem(KEY) ?? '{}');
  // After a reload, restore the view from the authoritative backend state.
  const rep = saved.importId ? await api.getImport(saved.importId).catch(() => null) : null;
  set({ caps: await api.getCapabilities(), importReport: rep });
  if (saved.snapshot_id) await api.getDataset(saved.snapshot_id).then(dataset => set({ dataset, draft: saved.draft ?? null }), () => {});
  if (saved.runId) await connect(saved.runId).catch(() => set({ runId: null }));
  set({ ready: true, runs: await api.listRuns() });
  // An import that was still running, or was accepted while the page was away, is followed to its end.
  const unsettled = rep && (rep.status === 'UPLOADING' || rep.status === 'VALIDATING' || (rep.status === 'ACCEPTED' && rep.snapshot_id !== saved.snapshot_id));
  if (unsettled) {
    set({ importBusy: true });
    void followImport(rep.import_id).catch(e => set({ importError: errorText(e) })).finally(() => set({ importBusy: false }));
  }
  window.addEventListener('offline', () => set({ connection: 'stale' }));
  window.addEventListener('online', () => (state.runId ? void connect(state.runId) : set({ connection: 'online' })));
}

// Loads the snapshot and the available history, then continues with the stream from the cursor.
export async function connect(runId: Id) {
  unsubscribe?.();
  pending = [];
  const [run, history] = await Promise.all([api.getRun(runId), api.getEvents(runId, 0)]);
  const runDataset = state.runDataset?.snapshot_id === run.snapshot_id ? state.runDataset : await api.getDataset(run.snapshot_id);
  set({ runId, run, runDataset, events: history.filter(e => e.seq <= run.cursor), connection: 'online' });
  unsubscribe = api.subscribe(runId, run.cursor, onEvent, () => set({ connection: 'stale' }));
}

// Events are applied once per animation frame: a burst redraws the schedule once, the history keeps every event.
let pending: RunEvent[] = [];
function onEvent(e: RunEvent) {
  if (pending.push(e) === 1) requestAnimationFrame(flush);
}
function flush() {
  const batch = pending;
  pending = [];
  let { run } = state;
  const { runId } = state;
  if (!run || !runId) return;
  const applied: RunEvent[] = [];
  for (const e of batch) {
    const r = applyEvent(run, e);
    if (r.status === 'gap') return void connect(runId); // gap in the sequence: reload the snapshot
    if (r.status !== 'applied') continue; // duplicate or a late event of an old run
    run = r.snapshot;
    applied.push(e);
  }
  if (!applied.length) return;
  set({ run, events: [...state.events, ...applied] });
  if (TERMINAL.includes(run.status)) void api.listRuns().then(runs => set({ runs }));
}

// Polls an import until the backend settles it. The active dataset changes only on ACCEPTED confirmed by the backend.
async function followImport(import_id: Id) {
  let rep = await api.getImport(import_id);
  while (rep.status === 'UPLOADING' || rep.status === 'VALIDATING') {
    set({ importReport: rep });
    await new Promise(r => setTimeout(r, 250));
    rep = await api.getImport(import_id);
  }
  set({ importReport: rep });
  if (rep.status === 'ACCEPTED' && rep.snapshot_id) {
    const dataset = await api.getDataset(rep.snapshot_id);
    // A finished run of the previous dataset no longer occupies the planning screen; it stays in the results.
    if (state.run && TERMINAL.includes(state.run.status)) leaveRun();
    set({ dataset, draft: null });
  }
}

export async function importDataset(files: File[], mock_scenario?: string) {
  set({ importBusy: true, importError: null, importReport: null });
  try {
    await followImport((await api.importDataset({ files, mock_scenario })).import_id);
  } catch (e) {
    set({ importError: errorText(e) });
  } finally {
    set({ importBusy: false });
  }
}

export async function startRun(config: RunConfig, request_id: string) {
  if (!state.dataset) throw new Error(t.common.noActiveDataset);
  const { run_id } = await api.startRun(state.dataset.snapshot_id, config, request_id);
  await connect(run_id);
  set({ draft: null, runs: await api.listRuns() });
}

// The caller keeps one request_id per stop request, so a retry is idempotent.
export const stopRun = (request_id: string) => api.sendCommand(state.runId!, { command: 'STOP', request_id });

// Leaves the view of a finished run and returns to the configuration. The run stays on the backend.
// A follow-up run (draft) uses the same snapshot as its parent run.
export function leaveRun(draft: Partial<RunConfig> | null = null, dataset: Dataset | null = null) {
  unsubscribe?.();
  unsubscribe = null;
  pending = [];
  set({ runId: null, run: null, runDataset: null, events: [], draft, dataset: dataset ?? state.dataset });
}
