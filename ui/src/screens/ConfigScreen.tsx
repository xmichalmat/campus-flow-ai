// Screen B: configuration and explicit start of a run (M01, M02, M07).
import { Play } from '@phosphor-icons/react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { live } from '../api/http';
import { ApiError, type GateState, type Issue, type Mode, type Planner, type RunConfig } from '../api/types';
import { Badge, Dev, Dl, Notice, Panel } from '../components/ui';
import { label, t } from '../i18n';
import { loadDemoSettings } from '../settings/model';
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
  const defaultMode: Mode | null = useMemo(() => {
    if (s.draft?.mode) return s.draft.mode;
    if (!ds || !caps) return null;
    const hasLocks = !!ds.existing_schedule?.assignments.some(a => a.locked);
    if (hasLocks && caps.modes.includes('replan') && ds.existing_schedule) return 'replan';
    if (!hasLocks && caps.modes.includes('fresh')) return 'fresh';
    if (ds.existing_schedule && caps.modes.includes('replan')) return 'replan';
    return caps.modes[0] ?? null;
  }, [s.draft?.mode, ds?.snapshot_id, caps]);

  const [mode, setMode] = useState<Mode | null>(defaultMode);
  const [liveModel, setLiveModel] = useState<{ model: string; ready: boolean } | null>(null);

  useEffect(() => {
    setMode(current => current ?? defaultMode);
  }, [defaultMode]);

  useEffect(() => {
    if (!caps || caps.mock) return;
    let active = true;
    live.models().then(
      m => active && setLiveModel({ model: m.assignments.default ?? '—', ready: m.ready }),
      () => {},
    );
    return () => { active = false; };
  }, [caps]);
  const [planner, setPlanner] = useState<Planner | null>(caps?.planners[0] ?? null);
  const [budget, setBudget] = useState(String(caps?.time_budget_s?.default ?? ''));
  const [penalize, setPenalize] = useState(true);
  const [demoScenario, setDemoScenario] = useState('default');
  const [methodProfile, setMethodProfile] = useState('multiagent-rule-demo');
  const [seedText, setSeedText] = useState('');
  const [conflictLimitText, setConflictLimitText] = useState('5');
  const [check, setCheck] = useState<{ g6: GateState; blocking: Issue[] } | null>(null);
  const [checking, setChecking] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef(newId('run'));

  const demoSettings = useMemo(() => loadDemoSettings(), [methodProfile, mode]);

  // Reset incompatible selections cleanly whenever mode changes (M01.6).
  const selectMode = (nextMode: Mode) => {
    setMode(nextMode);
    if (nextMode === 'validate_existing') {
      setDemoScenario('default');
    } else if (!planner && caps?.planners.length) {
      setPlanner(caps.planners[0]);
    }
  };

  // Keep planner and method profile aligned.
  const selectPlanner = (p: Planner) => {
    setPlanner(p);
    if (p === 'centralized') setMethodProfile('centralized-cpsat-demo');
    else if (methodProfile === 'centralized-cpsat-demo') setMethodProfile('multiagent-rule-demo');
  };

  const planning = mode !== null && mode !== 'validate_existing';
  const budgetNum = Number(budget);
  const lim = caps?.time_budget_s;
  const budgetError =
    planning && lim && (budget.trim() === '' || !Number.isInteger(budgetNum) || budgetNum < lim.min || budgetNum > lim.max)
      ? tx.budgetRange(lim.min, lim.max)
      : null;

  const seedTrim = seedText.trim();
  const seedVal = seedTrim === '' ? null : Number(seedTrim);
  const seedError =
    planning && caps?.supports_seed && seedVal != null && (!Number.isInteger(seedVal) || seedVal < 0)
      ? 'Seed musí být nezáporné celé číslo.'
      : null;

  const limitTrim = conflictLimitText.trim();
  const limitVal = limitTrim === '' ? null : Number(limitTrim);
  const limitError =
    planning && caps?.supports_conflict_limit && limitVal != null && (!Number.isInteger(limitVal) || limitVal < 1 || limitVal > 20)
      ? 'Limit musí být celé číslo 1–20.'
      : null;

  const config: RunConfig | null = useMemo(() => {
    if (!mode) return null;
    const isLlmProfile = planning && methodProfile === 'multiagent-llm-demo';
    return {
      mode,
      planner: planning ? planner : null,
      time_budget_s: planning && lim && !budgetError ? budgetNum : null,
      penalize_changes: mode === 'replan' && caps?.penalize_changes ? penalize : null,
      parent_run_id: s.draft?.parent_run_id ?? null,
      parent_case_id: s.draft?.parent_case_id ?? null,
      feedback_ids: s.draft?.feedback_ids ?? [],
      seed: planning && caps?.supports_seed && !seedError ? seedVal : null,
      max_conflict_attempts: planning && caps?.supports_conflict_limit && !limitError ? limitVal : null,
      method_profile: planning ? methodProfile : null,
      provider_profile_id: isLlmProfile ? demoSettings.role_mappings.planner_agent.provider_id : null,
      decision_temperature: isLlmProfile ? demoSettings.decision_temperature : null,
      demo_run_scenario: planning && caps?.mock ? demoScenario : null,
    };
  }, [
    mode,
    planning,
    planner,
    lim,
    budgetError,
    budgetNum,
    caps,
    penalize,
    s.draft,
    seedError,
    seedVal,
    limitError,
    limitVal,
    methodProfile,
    demoSettings,
    demoScenario,
  ]);

  // Gate G6 receives the EXACT same full RunConfig as startRun, invalidates immediately on change,
  // debounces numeric edits and ignores stale async responses (M01.6).
  const snapshotId = ds?.snapshot_id;
  const configKey = JSON.stringify(config);
  useEffect(() => {
    setCheck(null);
    setError(null);
    if (!snapshotId || !config) {
      setChecking(false);
      return;
    }
    let live = true;
    setChecking(true);
    const timer = setTimeout(() => {
      api.checkRun(snapshotId, config).then(
        r => {
          if (!live) return;
          setCheck(r);
          setChecking(false);
        },
        e => {
          if (!live) return;
          setError(errorText(e));
          setChecking(false);
        },
      );
    }, 100);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [snapshotId, configKey]);

  if (!ds || !caps) {
    return (
      <div className="page">
        <h1>{tx.title}</h1>

        <p className="empty">
          {tx.needsDatasetBefore}
          <a href="#/datasets">{tx.importLink}</a>
          {tx.needsDatasetAfter}
        </p>
      </div>
    );
  }

  const noPlanner = planning && (!planner || !caps.planners.includes(planner));
  const offline = s.connection !== 'online';
  const blocked =
    offline ||
    !config ||
    noPlanner ||
    checking ||
    !check ||
    check.g6 !== 'PASSED' ||
    check.blocking.length > 0 ||
    !!budgetError ||
    !!seedError ||
    !!limitError ||
    starting;

  const why = offline
    ? tx.blockedReason.offline
    : !mode
      ? tx.blockedReason.noMode
      : noPlanner
        ? tx.blockedReason.noPlanner
        : budgetError
          ? tx.blockedReason.budget
          : seedError ?? limitError ?? (checking || !check ? (error ? tx.blockedReason.checkFailed : tx.blockedReason.checking) : check.blocking.length ? tx.blockedReason.issues : starting ? tx.blockedReason.starting : null);

  const start = async () => {
    if (blocked || !config) return;
    setStarting(true);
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
          {tx.followUp.run}
          <span className="mono">{s.draft.parent_run_id}</span>
          {s.draft.parent_case_id && (
            <>
              {tx.followUp.andCase}
              <span className="mono">{s.draft.parent_case_id}</span>
            </>
          )}
          {s.draft.feedback_ids?.length ? tx.followUp.feedback(s.draft.feedback_ids.join(', ')) : ''}
          {tx.followUp.end}
        </Notice>
      )}

      <Panel
        title="Připraveno k plánování"
        actions={<a className="btn" href="#/settings">Změnit model</a>}
      >
        <Dl
          items={[
            [tx.dataset, `${ds.name} (${ds.counts.events} událostí, ${ds.counts.rooms} učeben, ${ds.counts.teachers} vyučujících)`],
            ...(!caps.mock && liveModel ? [['Aktivní místní model (Ollama)', <><span className="mono">{liveModel.model}</span>{' '}<Badge tone={liveModel.ready ? 'ok' : 'warn'}>{liveModel.ready ? 'Připraveno' : 'Nedostupný'}</Badge></>] as [string, React.ReactNode]] : []),
            [tx.mode, mode ? label('mode', mode) : tx.modeNotSelected],
            ['Stav připravenosti', mode ? <Badge tone={check?.g6 === 'PASSED' ? 'ok' : check?.g6 === 'FAILED' ? 'danger' : 'neutral'}>{check?.g6 === 'PASSED' ? 'Připraveno ke spuštění' : label('gateState', checking ? 'RUNNING' : (check?.g6 ?? 'RUNNING'))}</Badge> : label('gateState', 'NOT_EVALUATED')],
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
        {caps.runtimeNotice && <p className="small muted">{caps.runtimeNotice}</p>}
      </Panel>

      <Panel title="Pokročilé nastavení běhu">
        <details>
          <summary>Režim plánování, časový limit a technické parametry</summary>
          <div style={{ display: 'grid', gap: 16, marginTop: 12 }}>
            <fieldset>
              <legend>{tx.mode}</legend>
              {MODES.map(m => {
                const off = !caps.modes.includes(m.mode) ? tx.modeNotOffered : m.needsExisting && !ds.existing_schedule ? tx.noExistingSchedule : null;
                return (
                  <label key={m.mode} className={`option ${off ? 'off' : ''}`}>
                    <input type="radio" name="mode" value={m.mode} checked={mode === m.mode} disabled={!!off} onChange={() => selectMode(m.mode)} />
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
                {caps.planners.length > 1 && (
                  <fieldset>
                    <legend>{tx.planner}</legend>
                    {caps.planners.map(p => (
                      <label key={p} className="check">
                        <input type="radio" name="planner" checked={planner === p} onChange={() => selectPlanner(p)} /> {label('planner', p)}
                      </label>
                    ))}
                  </fieldset>
                )}

                {caps.method_profiles && caps.method_profiles.length > 0 && (
                  <fieldset>
                    <legend>{tx.methodProfile}</legend>
                    {caps.method_profiles.map(mp => (
                      <label key={mp.id} className={`option ${mp.supported ? '' : 'off'}`}>
                        <input
                          type="radio"
                          name="method-profile"
                          value={mp.id}
                          disabled={!mp.supported}
                          checked={methodProfile === mp.id}
                          onChange={() => {
                            setMethodProfile(mp.id);
                            if (mp.id === 'centralized-cpsat-demo') setPlanner('centralized');
                            else setPlanner('multiagent');
                          }}
                        />
                        <span>
                          <strong>{mp.label}</strong>
                          {!mp.supported && mp.reason && <span className="help">{tx.unavailable(mp.reason)}</span>}
                        </span>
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

                <div className="toolbar">
                  {caps.supports_seed && (
                    <div className="field">
                      <label htmlFor="cfg-seed">{tx.seedLabel}</label>
                      <input id="cfg-seed" type="number" inputMode="numeric" min={0} value={seedText} onChange={e => setSeedText(e.target.value)} aria-invalid={!!seedError} autoComplete="off" />
                      <p className={seedError ? 'error' : 'help'}>{seedError ?? tx.seedHelp}</p>
                    </div>
                  )}
                  {caps.supports_conflict_limit && (
                    <div className="field">
                      <label htmlFor="cfg-limit">{tx.conflictLimitLabel}</label>
                      <input id="cfg-limit" type="number" inputMode="numeric" min={1} max={20} value={conflictLimitText} onChange={e => setConflictLimitText(e.target.value)} aria-invalid={!!limitError} autoComplete="off" />
                      {limitError && <p className="error">{limitError}</p>}
                    </div>
                  )}
                </div>

                {mode === 'replan' && caps.penalize_changes && (
                  <label className="check">
                    <input type="checkbox" checked={penalize} onChange={e => setPenalize(e.target.checked)} /> {tx.penalizeChanges}
                  </label>
                )}

                {caps.mock && caps.demo_run_scenarios && (
                  <fieldset className="mock-box">
                    <legend><Badge tone="warn">{t.app.mockBadge}</Badge> {tx.demoScenario}</legend>
                    {caps.demo_run_scenarios.map(sc => (
                      <label key={sc.id} className="option">
                        <input type="radio" name="demo-run-scenario" value={sc.id} checked={demoScenario === sc.id} onChange={() => setDemoScenario(sc.id)} />
                        <span>
                          <strong>{sc.label}</strong>
                          <span className="help">{sc.description}</span>
                        </span>
                      </label>
                    ))}
                  </fieldset>
                )}
              </>
            )}

            <Dl
              items={[
                [tx.snapshot, <span className="mono wrap">{ds.snapshot_id}</span>],
                [tx.budget, !planning || !lim ? tx.notUsed : budgetError ? tx.budgetInvalid : tx.seconds(budgetNum)],
              ]}
            />
          </div>
        </details>
      </Panel>
    </div>
  );
}
