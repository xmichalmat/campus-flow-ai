// Screen B: configuration and explicit start of a run (spec §4).
import { Play } from '@phosphor-icons/react';
import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { ApiError, type GateState, type Issue, type Mode, type Planner, type RunConfig } from '../api/types';
import { Badge, Dev, Dl, Notice, Panel } from '../components/ui';
import { label, t } from '../i18n';
import { errorText, newId, startRun, useStore } from '../store';
import { IssueTable } from './ImportScreen';

const MODES: { mode: Mode; needsExisting: boolean }[] = [
  { mode: 'fresh', needsExisting: false },
  { mode: 'replan', needsExisting: true },
  { mode: 'validate_existing', needsExisting: true },
];

export function ConfigScreen() {
  const s = useStore();
  const tx = t.config;
  const ds = s.dataset;
  const caps = s.caps;
  const [mode, setMode] = useState<Mode | null>(s.draft?.mode ?? null);
  const [planner, setPlanner] = useState<Planner | null>(caps?.planners[0] ?? null);
  const [budget, setBudget] = useState(String(caps?.time_budget_s?.default ?? ''));
  const [penalize, setPenalize] = useState(true);
  const [check, setCheck] = useState<{ g6: GateState; blocking: Issue[] } | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef(newId('run'));

  const planning = mode !== null && mode !== 'validate_existing';
  const budgetNum = Number(budget);
  const lim = caps?.time_budget_s;
  const budgetError = planning && lim && (!Number.isInteger(budgetNum) || budgetNum < lim.min || budgetNum > lim.max) ? tx.budgetRange(lim.min, lim.max) : null;
  const config: RunConfig | null = mode && {
    mode,
    planner: planning ? planner : null,
    time_budget_s: planning && lim ? budgetNum : null,
    penalize_changes: mode === 'replan' && caps?.penalize_changes ? penalize : null,
    parent_run_id: s.draft?.parent_run_id ?? null,
    parent_case_id: s.draft?.parent_case_id ?? null,
    feedback_ids: s.draft?.feedback_ids ?? [],
  };

  // Gate G6 (runtime and mode) is evaluated on the backend only after a mode is selected.
  const snapshotId = ds?.snapshot_id;
  useEffect(() => {
    setCheck(null);
    setError(null);
    if (!snapshotId || !mode) return;
    let live = true;
    api.checkRun(snapshotId, { mode, planner: null, time_budget_s: null, penalize_changes: null }).then(r => live && setCheck(r), e => live && setError(errorText(e)));
    return () => {
      live = false;
    };
  }, [snapshotId, mode]);

  if (!ds || !caps)
    return (
      <div className="page">
        <h1>{tx.title}</h1>
        <p className="empty">{tx.needsDatasetBefore}<a href="#/datasets">{tx.importLink}</a>{tx.needsDatasetAfter}</p>
      </div>
    );

  const stale = s.connection === 'stale'; // nothing is sent over a lost connection
  const blocked = stale || !config || !check || check.blocking.length > 0 || !!budgetError || starting;
  const why = stale ? tx.blockedReason.offline : !mode ? tx.blockedReason.noMode : !check ? (error ? tx.blockedReason.checkFailed : tx.blockedReason.checking) : check.blocking.length ? tx.blockedReason.issues : budgetError ? tx.blockedReason.budget : starting ? tx.blockedReason.starting : null;

  const start = async () => {
    if (blocked || !config) return;
    setStarting(true); // prevents a double start; the backend also deduplicates by request_id
    setError(null);
    try {
      await startRun(config, requestId.current);
    } catch (e) {
      if (e instanceof ApiError && e.issues.length) setCheck({ g6: 'FAILED', blocking: e.issues });
      setError(errorText(e));
      requestId.current = newId('run');
      setStarting(false);
    }
  };

  return (
    <div className="page">
      <h1>{tx.title}</h1>
      {s.draft?.parent_run_id && (
        <Notice>
          {tx.followUp.run}<span className="mono">{s.draft.parent_run_id}</span>
          {s.draft.parent_case_id && <>{tx.followUp.andCase}<span className="mono">{s.draft.parent_case_id}</span></>}
          {s.draft.feedback_ids?.length ? tx.followUp.feedback(s.draft.feedback_ids.join(', ')) : ''}{tx.followUp.end}
        </Notice>
      )}
      <div className="split">
        <Panel title={tx.configTitle}>
          <fieldset>
            <legend>{tx.mode}</legend>
            {MODES.map(m => {
              const off = !caps.modes.includes(m.mode) ? tx.modeNotOffered : m.needsExisting && !ds.existing_schedule ? tx.noExistingSchedule : null;
              return (
                <label key={m.mode} className={`option ${off ? 'off' : ''}`}>
                  <input type="radio" name="mode" value={m.mode} checked={mode === m.mode} disabled={!!off} onChange={() => setMode(m.mode)} />
                  <span>
                    <strong>{label('mode', m.mode)}</strong>
                    <span className="help">{tx.modeHelp[m.mode]}</span>
                    {off && <span className="help">{tx.unavailable(off)}</span>}
                  </span>
                </label>
              );
            })}
          </fieldset>

          {planning && (
            <>
              {caps.planners.length > 0 && (
                <fieldset>
                  <legend>{tx.planner}</legend>
                  {caps.planners.map(p => (
                    <label key={p} className="check">
                      <input type="radio" name="planner" checked={planner === p} onChange={() => setPlanner(p)} /> {label('planner', p)}
                    </label>
                  ))}
                </fieldset>
              )}
              {lim && (
                <div className="field">
                  <label htmlFor="budget">{tx.budgetLabel}</label>
                  <input id="budget" name="time-budget" type="number" inputMode="numeric" min={lim.min} max={lim.max} value={budget} onChange={e => setBudget(e.target.value)} aria-invalid={!!budgetError} aria-describedby="budget-help" autoComplete="off" />
                  <p id="budget-help" className={budgetError ? 'error' : 'help'}>{budgetError ?? tx.budgetHelp}</p>
                </div>
              )}
              {mode === 'replan' && caps.penalize_changes && (
                <label className="check">
                  <input type="checkbox" checked={penalize} onChange={e => setPenalize(e.target.checked)} /> {tx.penalizeChanges}
                </label>
              )}
            </>
          )}
          <Dev items={[[tx.mode, <span className="mono">{caps.modes.join(', ')}</span>]]} />
        </Panel>

        <Panel title={tx.summaryTitle}>
          <Dl
            items={[
              [tx.dataset, tx.datasetRevision(ds.name, ds.revision)],
              [tx.snapshot, <span className="mono">{ds.snapshot_id}</span>],
              [tx.manifestHash, <span className="mono wrap">{ds.manifest_hash}</span>],
              [tx.mode, mode ? label('mode', mode) : tx.modeNotSelected],
              [tx.planner, planning ? label('planner', planner) : tx.notUsed],
              [tx.budget, !planning || !lim ? tx.notUsed : budgetError ? tx.budgetInvalid : tx.seconds(budgetNum)],
              [tx.penalization, config?.penalize_changes == null ? tx.notUsed : config.penalize_changes ? tx.yes : tx.no],
              [tx.gateG6, mode ? <Badge tone={check?.g6 === 'PASSED' ? 'ok' : check?.g6 === 'FAILED' ? 'danger' : 'neutral'}>{label('gateState', check?.g6 ?? 'RUNNING')}</Badge> : label('gateState', 'NOT_EVALUATED')],
            ]}
          />
          <div aria-live="polite">
            {check && check.blocking.length > 0 && (
              <>
                <Notice tone="danger">{tx.cannotStart}</Notice>
                <IssueTable issues={check.blocking} />
              </>
            )}
            {error && <Notice tone="danger">{error}</Notice>}
          </div>
          <div className="actions">
            <button type="button" className="btn primary" aria-disabled={blocked} aria-describedby="start-why" onClick={start}>
              <Play size={16} weight="fill" aria-hidden /> {starting ? tx.starting : tx.startRun}
            </button>
            <span id="start-why" className="help" role="status">{why}</span>
          </div>
        </Panel>
      </div>
    </div>
  );
}
