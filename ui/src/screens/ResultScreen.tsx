import { live } from '../api/http';
import { LivePreference } from '../components/LivePreference';
// Screen E: result, validation, diff, analytics, feedback, follow-up run, drawers and export (M01, M03, M05, M08, M09).
import { ArrowRight, CalendarBlank, DownloadSimple, Sparkle } from '@phosphor-icons/react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { go } from '../App';
import { api } from '../api';
import { TERMINAL, type ConflictCase, type Dataset, type Feedback, type FeedbackScope, type FeedbackType, type Id, type RunEvent, type RunResult, type Verdict } from '../api/types';
import { AnalyticsPanel } from '../components/AnalyticsPanel';
import { AssistantDrawer } from '../components/AssistantDrawer';
import { ProposalDrawer } from '../components/ProposalDrawer';
import { Schedule } from '../components/Schedule';
import { ScheduleDiff } from '../components/ScheduleDiff';
import { Badge, Dev, Dl, download, Notice, Panel, usePaged, val, type Tone } from '../components/ui';
import { DAY, fmtDuration, fmtMin, keys, label, NA, slotText, t } from '../i18n';
import { errorText, isActive, leaveRun, newId, useStore } from '../store';
import { followUpModeFor } from '../utils/route';

export { followUpModeFor };

const VERDICT_TONE: Record<Verdict, 'ok' | 'warn' | 'danger' | 'info'> = {
  VALID_COMPLETE: 'ok',
  VALIDATION_REPORT: 'info',
  INCOMPLETE: 'warn',
  UNKNOWN: 'warn',
  STOPPED: 'warn',
  TIMEOUT: 'warn',
  UNRESOLVED_ESCALATION: 'warn',
  INVALID: 'danger',
  FAILED: 'danger',
};
const FB_TONE: Record<Feedback['status'], Tone> = { DRAFT: 'neutral', SUBMITTED: 'info', ACCEPTED_FOR_REPLAN: 'ok', REJECTED: 'danger', APPLIED: 'ok', NOT_APPLIED: 'warn' };
const STRUCTURED: FeedbackType[] = ['PREFER_TIME', 'PREFER_ROOM', 'KEEP_ASSIGNMENT'];
const targetsOf = (ds: Dataset, scope: FeedbackScope): [Id, string][] =>
  scope === 'GROUP' ? ds.groups.map(x => [x.group_id, x.name]) : scope === 'TEACHER' ? ds.teachers.map(x => [x.teacher_id, x.name]) : scope === 'ROOM' ? ds.rooms.map(x => [x.room_id, x.name]) : [];

function FeedbackPanel({ res, ds, list, reload, preset }: { res: RunResult; ds: Dataset; list: Feedback[]; reload: () => void; preset: { event: Id; n: number } | null }) {
  const [scope, setScope] = useState<FeedbackScope>('SCHEDULE');
  const [target, setTarget] = useState('');
  const [eventIds, setEventIds] = useState<Id[]>([]);
  const [type, setType] = useState<FeedbackType>('COMMENT');
  const [day, setDay] = useState('');
  const [period, setPeriod] = useState('');
  const [room, setRoom] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const requestId = useRef(newId('feedback'));
  const run = res.run;

  useEffect(() => {
    if (!preset) return;
    setScope('EVENTS');
    setEventIds([preset.event]);
    textRef.current?.focus();
  }, [preset]);

  const ids = scope === 'EVENTS' ? eventIds : [];
  const targets = targetsOf(ds, scope);
  const [eventPage, moreEvents] = usePaged(ds.events, 100, ds.snapshot_id);
  const stale = useStore().connection !== 'online';
  const problem = stale ? t.result.feedback.blocked.offline
    : !text.trim() ? t.result.feedback.blocked.noReason
    : scope === 'EVENTS' && !ids.length ? t.result.feedback.blocked.noEvent
    : targets.length && !targets.some(x => x[0] === target) ? t.result.feedback.blocked.noTarget
    : STRUCTURED.includes(type) && !ids.length ? t.result.feedback.blocked.needsEvent
    : type === 'PREFER_TIME' && (!day || !period) ? t.result.feedback.blocked.noTime
    : type === 'PREFER_ROOM' && !room ? t.result.feedback.blocked.noRoom
    : null;

  const submit = async () => {
    if (problem || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.postFeedback(run.run_id, {
        request_id: requestId.current,
        snapshot_id: run.snapshot_id,
        board_revision: run.board_revision,
        scope,
        target_id: targets.length ? target : undefined,
        event_ids: ids,
        type,
        requested: type === 'PREFER_TIME' ? { day: Number(day), period_id: Number(period) } : type === 'PREFER_ROOM' ? { room_id: room } : undefined,
        text: text.trim(),
      });
      requestId.current = newId('feedback');
      setText('');
      reload();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const confirm = (id: Id) => !stale && api.confirmFeedback(run.run_id, id).then(reload, e => setError(errorText(e)));
  const periods = [...ds.calendar.periods].sort((a, b) => a.start_minute - b.start_minute);

  return (
    <Panel title={t.result.feedback.title}>
      <div className="split">
        <form onSubmit={e => { e.preventDefault(); void submit(); }}>
          <p className="help">
            {t.result.feedback.binding(<span className="mono">{run.run_id}</span>, <span className="mono">{run.snapshot_id}</span>, <span className="num">{run.board_revision}</span>)}
          </p>
          <div className="toolbar">
            <div className="field">
              <label htmlFor="fb-scope">{t.result.feedback.target}</label>
              <select id="fb-scope" value={scope} onChange={e => { setScope(e.target.value as FeedbackScope); setTarget(''); }}>
                {keys('feedbackScope').map(k => <option key={k} value={k}>{label('feedbackScope', k)}</option>)}
              </select>
            </div>
            {targets.length > 0 && (
              <div className="field">
                <label htmlFor="fb-target">{label('feedbackScope', scope)}</label>
                <select id="fb-target" value={target} onChange={e => setTarget(e.target.value)}>
                  <option value="">{t.result.feedback.choose}</option>
                  {targets.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                </select>
              </div>
            )}
          </div>
          {scope === 'EVENTS' && (
            <fieldset>
              <legend>{t.result.feedback.events}</legend>
              <div className="pick">
                {[...eventPage, ...ds.events.slice(eventPage.length).filter(ev => eventIds.includes(ev.event_id))].map(ev => {
                  const c = ds.components.find(x => x.component_id === ev.component_id);
                  return (
                    <label key={ev.event_id} className="check">
                      <input type="checkbox" checked={eventIds.includes(ev.event_id)} onChange={e => setEventIds(e.target.checked ? [...eventIds, ev.event_id] : eventIds.filter(x => x !== ev.event_id))} />
                      <span className="mono">{ev.event_id}</span> {[c?.name, c?.activity].filter(Boolean).join(', ')}
                    </label>
                  );
                })}
                {moreEvents}
              </div>
            </fieldset>
          )}
          <div className="field">
            <label htmlFor="fb-type">{t.result.feedback.type}</label>
            <select id="fb-type" value={type} onChange={e => setType(e.target.value as FeedbackType)}>
              {keys('feedbackType').map(k => <option key={k} value={k}>{label('feedbackType', k)}</option>)}
            </select>
          </div>
          {type === 'PREFER_TIME' && (
            <div className="toolbar">
              <div className="field">
                <label htmlFor="fb-day">{t.result.feedback.preferredDay}</label>
                <select id="fb-day" value={day} onChange={e => setDay(e.target.value)}>
                  <option value="">{t.result.feedback.choose}</option>
                  {ds.calendar.days.map(d => <option key={d} value={d}>{DAY[d]}</option>)}
                </select>
              </div>
              <div className="field">
                <label htmlFor="fb-period">{t.result.feedback.preferredPeriod}</label>
                <select id="fb-period" value={period} onChange={e => setPeriod(e.target.value)}>
                  <option value="">{t.result.feedback.choose}</option>
                  {periods.map(p => <option key={p.period_id} value={p.period_id}>{fmtMin(p.start_minute)}-{fmtMin(p.end_minute)}</option>)}
                </select>
              </div>
            </div>
          )}
          {type === 'PREFER_ROOM' && (
            <div className="field">
              <label htmlFor="fb-room">{t.result.feedback.preferredRoom}</label>
              <select id="fb-room" value={room} onChange={e => setRoom(e.target.value)}>
                <option value="">{t.result.feedback.choose}</option>
                {ds.rooms.map(r => <option key={r.room_id} value={r.room_id}>{r.name}</option>)}
              </select>
            </div>
          )}
          <div className="field">
            <label htmlFor="fb-text">{t.result.feedback.reason}</label>
            <textarea id="fb-text" name="feedback-text" autoComplete="off" ref={textRef} rows={3} value={text} onChange={e => setText(e.target.value)} aria-required aria-describedby="fb-help" />
            <p id="fb-help" className="help">{t.result.feedback.reasonHelp}</p>
          </div>
          <div className="actions">
            <button type="submit" className="btn primary" aria-disabled={!!problem || busy} aria-describedby="fb-why">{t.result.feedback.submit}</button>
            <span id="fb-why" className="help" role="status">{problem}</span>
          </div>
          {error && <Notice tone="danger">{error}</Notice>}
        </form>

        <div aria-live="polite">
          {list.length === 0 ? (
            <p className="empty">{t.result.feedback.none}</p>
          ) : (
            <ul className="rows">
              {list.map(f => (
                <li key={f.feedback_id}>
                  <p>
                    <span className="mono">{f.feedback_id}</span> <Badge tone={FB_TONE[f.status]}>{label('feedbackStatus', f.status)}</Badge> {label('feedbackType', f.type)}
                  </p>
                  <p className="small muted">
                    {t.result.feedback.meta(f.author, new Date(f.created_at).toLocaleString(t.common.locale), f.board_revision, f.event_ids.length ? f.event_ids.join(', ') : f.target_id ? `${label('feedbackScope', f.scope).toLocaleLowerCase(t.common.lang)} ${targetsOf(ds, f.scope).find(x => x[0] === f.target_id)?.[1] ?? f.target_id}` : t.result.feedback.wholeScheduleTarget)}
                    {f.requested?.day != null && f.requested.period_id != null && t.result.feedback.requestedSlot(slotText({ day: f.requested.day, period_id: f.requested.period_id, room_id: '' }, ds).replace(/, $/, ''))}
                    {f.requested?.room_id && t.result.feedback.requestedRoom(ds.rooms.find(r => r.room_id === f.requested?.room_id)?.name)}
                  </p>
                  <p className="quote">{f.text}</p>
                  {f.interpretation && (
                    <p className="small">
                      {t.result.feedback.interpretation(label('interpretation', f.interpretation.kind), f.interpretation.text)}{' '}
                      {f.interpretation.confirmed ? <Badge tone="ok">{t.result.feedback.approvedByOperator}</Badge> : <button type="button" className="btn" aria-disabled={stale} aria-describedby={stale ? 'fb-why' : undefined} onClick={() => void confirm(f.feedback_id)}>{t.result.feedback.approveInterpretation}</button>}
                    </p>
                  )}
                  {f.outcome_reason && <p className="small muted">{f.outcome_reason}</p>}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Panel>
  );
}

export function ResultScreen({ initialRunId }: { initialRunId?: Id }) {
  const s = useStore();
  const done = s.runs.filter(r => TERMINAL.includes(r.status));
  const [picked, setPicked] = useState<Id | null>(initialRunId ?? null);

  useEffect(() => {
    if (initialRunId) setPicked(initialRunId);
  }, [initialRunId]);

  const runId = picked ?? (s.run && TERMINAL.includes(s.run.status) ? s.run.run_id : done[done.length - 1]?.run_id) ?? null;
  const [res, setRes] = useState<RunResult | null>(null);
  const [ds, setDs] = useState<Dataset | null>(null);
  const [runEvents, setRunEvents] = useState<RunEvent[]>([]);
  const [list, setList] = useState<Feedback[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Id[]>([]);
  const [preset, setPreset] = useState<{ event: Id; n: number } | null>(null);
  const [selectedEventId, setSelectedEventId] = useState<Id | null>(null);
  const [proposalEventId, setProposalEventId] = useState<Id | null>(null);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [assistantEventId, setAssistantEventId] = useState<Id | null>(null);
  const activeRunIdRef = useRef<Id | null>(runId);
  activeRunIdRef.current = runId;

  // Guarded reload prevents a late response from an older runId from overwriting the active runId (M01.4).
  const reload = () => {
    const target = activeRunIdRef.current;
    if (!target) return;
    api.listFeedback(target).then(
      f => {
        if (activeRunIdRef.current === target) setList(f);
      },
      e => {
        if (activeRunIdRef.current === target) setError(errorText(e));
      },
    );
  };

  useEffect(() => {
    setRes(null);
    setDs(null);
    setRunEvents([]);
    setList([]);
    setChosen([]);
    setPreset(null);
    setSelectedEventId(null);
    setProposalEventId(null);
    setAssistantOpen(false);
    setError(null);
    if (!runId) return;
    let live = true;
    (async () => {
      const r = await api.getResult(runId);
      const [d, f, evs] = await Promise.all([api.getDataset(r.run.snapshot_id), api.listFeedback(runId), api.getEvents(runId, 0)]);
      if (live) {
        setRes(r);
        setDs(d);
        setList(f);
        setRunEvents(evs);
        setError(null);
      }
    })().catch(e => live && setError(errorText(e)));
    return () => {
      live = false;
    };
  }, [runId]);

  if (!runId) {
    return (
      <div className="page">
        <h1>{t.result.title}</h1>
        <p className="empty">
          {isActive(s.run) ? t.result.runNotFinished(<span className="mono">{s.run?.run_id}</span>, <a href="#/planning">{t.result.planningLink}</a>) : t.result.noRunFinished(<a href="#/planning">{t.result.planningLink}</a>)}
        </p>
      </div>
    );
  }
  if (error && !res) {
    return (
      <div className="page">
        <h1>{t.result.title}</h1>
        <Notice tone="danger">{t.result.loadFailed(error)}</Notice>
        <div className="actions">
          <a className="btn" href="#/history">Zpět do Historie</a>
          <a className="btn" href="#/planning">Přejít na Plánování</a>
        </div>
      </div>
    );
  }
  if (!res || !ds) return <div className="page"><h1>{t.result.title}</h1><div className="skeleton" role="status" aria-label={t.result.loading} /></div>;

  const run = res.run;
  const v = res.validation;
  const validateOnly = run.config.mode === 'validate_existing';
  // The "valid complete schedule" label requires a complete assignment, zero hard violations and a passed independent replay.
  const valid = res.verdict === 'VALID_COMPLETE' && v.missing_event_ids.length === 0 && v.hard_violations.length === 0 && v.independent_replay === 'PASSED';
  const verdict: Verdict = res.verdict === 'VALID_COMPLETE' && !valid ? 'UNKNOWN' : res.verdict;
  const marks: ConflictCase[] = v.hard_violations.map((x, i) => ({ case_id: `v${i}`, type: x.type, rule: x.rule, status: 'OPEN', escalated: false, event_ids: x.event_ids, affected_count: null, last_failure: null, attempts: null }));
  const ready = list.filter(f => f.status === 'ACCEPTED_FOR_REPLAN');
  const usable = ready.filter(f => f.interpretation?.kind !== 'NEEDS_NEW_DATASET');
  const busyRun = isActive(s.run);
  const clean = v.hard_violations.length === 0 && v.missing_event_ids.length === 0;
  const tone = !validateOnly ? VERDICT_TONE[verdict] : v.hard_violations.length ? 'danger' : !clean ? 'warn' : v.independent_replay === 'PASSED' ? 'ok' : 'info';
  const downloadZip = async () => {
    try {
      const file = await live.export(run.run_id);
      const url = URL.createObjectURL(file);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'campusflow-result.zip';
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (problem) { setError(errorText(problem)); }
  };
  const toViolation = (caseId: Id) => document.getElementById(`violation-${caseId}`)?.focus();

  return (
    <div className="page">
      <div className="panel-head">
        <h1>{t.result.title}</h1>
        <div className="actions">
          <a className="btn" href={`#/timetable/result/${encodeURIComponent(run.run_id)}`}>
            <CalendarBlank size={16} aria-hidden /> {t.result.openInTimetable}
          </a>
          {run.mock && <button
            type="button"
            className="btn"
            onClick={() => {
              setAssistantEventId(null);
              setAssistantOpen(true);
            }}
          >
            <Sparkle size={16} aria-hidden /> {t.result.openAssistant}
          </button>}
        </div>
      </div>

      {res.scopeReview && <Notice tone="warn">Upravený rozsah · {res.scopeReview.assigned}/{res.scopeReview.active_total} přiřazeno.
        {' '}{res.scopeReview.required_manual} z {res.scopeReview.original_total} původních událostí vyžaduje ruční dořešení.
        <details><summary>Události k ručnímu dořešení</summary><ul>{res.scopeReview.events.map(event => <li key={event}>{event}</li>)}</ul></details>
        <a href={`#/result/${encodeURIComponent(res.scopeReview.parent_run_id)}`}>Původní běh</a>
      </Notice>}

      {done.length > 1 && (
        <div className="field">
          <label htmlFor="run-pick">{t.result.runPicker}</label>
          <select id="run-pick" value={runId} onChange={e => setPicked(e.target.value)}>
            {done.map(r => <option key={r.run_id} value={r.run_id}>{r.run_id}, {label('mode', r.mode)}, {label('runStatus', r.status)}{r.parent_run_id ? t.result.followsRun(r.parent_run_id) : ''}</option>)}
          </select>
        </div>
      )}

      <Notice tone={tone}>
        <strong>{label('verdict', verdict)}.</strong>{' '}
        {valid ? t.result.verdict.valid
          : validateOnly ? t.result.verdict.validationOnly(v.hard_violations.length, v.missing_event_ids.length)
          : t.result.verdict.notValid}
      </Notice>

      <ProposalDrawer
        open={!!proposalEventId}
        onClose={() => setProposalEventId(null)}
        ds={ds}
        runId={run.run_id}
        boardRevision={run.board_revision}
        board={run.board}
        eventId={proposalEventId}
      />

      <AssistantDrawer
        open={assistantOpen}
        onClose={() => setAssistantOpen(false)}
        ds={ds}
        runId={run.run_id}
        boardRevision={run.board_revision}
        contextEventId={assistantEventId}
        onFeedbackCreated={() => reload()}
      />

      <div className="split">
        <Panel title={t.result.summary.title}>
          <Dl
            items={[
              [t.result.summary.runId, <span className="mono">{run.run_id}</span>],
              [t.result.summary.parentRun, run.parent_run_id ? <span className="mono">{run.parent_run_id}{run.parent_case_id ? t.result.summary.parentCase(run.parent_case_id) : ''}</span> : t.result.summary.noParentRun],
              [t.result.summary.dataset, t.result.summary.datasetRevision(ds.name, ds.revision)],
              [t.result.summary.snapshot, <span className="mono">{run.snapshot_id}</span>],
              [t.result.summary.mode, label('mode', run.config.mode)],
              [t.result.summary.planner, run.config.planner ? label('planner', run.config.planner) : t.result.summary.notUsed],
              [t.result.summary.timeBudget, run.config.time_budget_s == null ? t.result.summary.notUsed : t.result.summary.seconds(run.config.time_budget_s)],
              [t.result.summary.penalization, run.config.penalize_changes == null ? t.result.summary.notUsed : run.config.penalize_changes ? t.result.summary.yes : t.result.summary.no],
              ...(run.config.method_profile ? ([['Profil metody', <span className="mono">{run.config.method_profile}</span>]] as [string, ReactNode][]) : []),
              ...(run.config.seed != null ? ([['Seed', <span className="num">{run.config.seed}</span>]] as [string, ReactNode][]) : []),
              [t.result.summary.feedbackPassed, run.config.feedback_ids?.length ? <span className="mono">{run.config.feedback_ids.join(', ')}</span> : t.result.summary.noFeedback],
              [t.result.summary.runStatus, label('runStatus', run.status)],
              ...(run.participation ? [
                ['Hybridní účast', val(run.participation.status)],
                ['Použitá rozhodnutí modelu', val(run.participation.llm_consumed)],
                ['Modelové kroky kvality', val(run.participation.quality_model_guided_probes)],
                ['Potvrzené kroky fallbacku', val(run.participation.fallback_commits)],
              ] as [string, ReactNode][] : []),
              [t.result.summary.solverStatus, validateOnly ? t.result.summary.noSolver : <>{val(run.solver_status && label('solverStatus', run.solver_status))} {t.result.summary.solverStatusNote}</>],
              [t.result.summary.duration, run.finished_at ? <span className="mono">{fmtDuration(Date.parse(run.finished_at) - Date.parse(run.started_at))}</span> : val(null)],
              [t.result.summary.softMetrics, res.soft_metrics ? res.soft_metrics.map(m => `${m.name}: ${m.value}${m.unit ? ` ${m.unit}` : ''}${m.definition ? ` (${m.definition})` : ''}`).join('; ') : val(null)],
              [t.result.summary.backendVersion, <span className="mono">{res.backend_version}</span>],
              [t.result.summary.gitRevision, <span className="mono">{val(res.git_revision)}</span>],
            ]}
          />
        </Panel>
        <Panel title={t.result.validation.title}>
          <Dl
            items={[
              [t.result.validation.assigned, <span className="num">{v.assigned}/{v.total}</span>],
              [t.result.validation.missing, v.missing_event_ids.length ? <span className="mono">{v.missing_event_ids.join(', ')}</span> : t.result.validation.noneMissing],
              [t.result.validation.hardViolationsTotal, <span className="num">{v.hard_violations.length}</span>],
              [t.result.validation.independentReplay, label('replay', v.independent_replay)],
            ]}
          />
          {Object.keys(v.by_rule).length > 0 && (
            <>
              <h3>{t.result.validation.byRule}</h3>
              <ul className="counts">
                {Object.entries(v.by_rule).map(([rule, n]) => <li key={rule}><span className="mono">{rule}</span> <span className="num">{n}</span></li>)}
              </ul>
            </>
          )}
          {v.hard_violations.length > 0 && (
            <>
              <h3>{t.result.validation.collisions}</h3>
              <ul className="plain small">
                {v.hard_violations.map((x, i) => <li key={i} id={`violation-v${i}`} tabIndex={-1}><span className="mono">{x.rule}</span> {label('caseType', x.type)}: <span className="mono">{x.event_ids.join(', ')}</span>. {x.message}</li>)}
              </ul>
            </>
          )}
        </Panel>
      </div>

      <ScheduleDiff
        key={`diff-${run.run_id}`}
        ds={ds}
        board={run.board}
        reference={run.reference}
        meta={{ referenceLabel: 'Existující rozvrh (výchozí stav přeplánování)', referenceSnapshotId: run.snapshot_id }}
        onSelectEvent={evId => setSelectedEventId(evId)}
      />

      <AnalyticsPanel key={`analytics-${run.run_id}`} ds={ds} run={run} events={runEvents} validation={v} />

      <Panel title={validateOnly ? t.result.checkedSchedule : t.result.finalSchedule}>
        <Schedule
          key={run.run_id}
          ds={ds}
          board={run.board}
          reference={run.reference}
          conflicts={marks}
          onCase={toViolation}
          onFeedback={run.mock ? event => setPreset({ event, n: (preset?.n ?? 0) + 1 }) : undefined}
          onProposeMove={run.mock ? evId => setProposalEventId(evId) : undefined}
          onOpenAssistant={run.mock ? evId => {
            setAssistantEventId(evId);
            setAssistantOpen(true);
          } : undefined}
          selectedEventId={selectedEventId}
        />
      </Panel>

      {!run.mock && <LivePreference key={run.run_id} runId={run.run_id} />}
      {run.mock && <><FeedbackPanel key={run.run_id} res={res} ds={ds} list={list} reload={() => void reload()} preset={preset} />

      <Panel title={t.result.replan.title}>
        {ready.length === 0 ? (
          <p className="empty">{t.result.replan.none}</p>
        ) : (
          <>
            <fieldset>
              <legend>{t.result.replan.feedbackForNewRun}</legend>
              {ready.map(f => {
                const off = f.interpretation?.kind === 'NEEDS_NEW_DATASET';
                return (
                  <label key={f.feedback_id} className={`option ${off ? 'off' : ''}`}>
                    <input type="checkbox" disabled={off} checked={chosen.includes(f.feedback_id)} onChange={e => setChosen(e.target.checked ? [...chosen, f.feedback_id] : chosen.filter(x => x !== f.feedback_id))} />
                    <span>
                      <span className="mono">{f.feedback_id}</span> <strong>{label('interpretation', f.interpretation?.kind)}</strong>
                      <span className="help">{f.interpretation?.text}</span>
                      {off && <span className="help">{t.result.replan.needsNewDataset}</span>}
                    </span>
                  </label>
                );
              })}
            </fieldset>
            <div className="actions">
              <button
                type="button"
                className="btn primary"
                disabled={busyRun || !chosen.some(id => usable.some(f => f.feedback_id === id))}
                aria-describedby="replan-why"
                onClick={() => {
                  const nextMode = followUpModeFor(run.config.mode, !!ds.existing_schedule);
                  leaveRun({ mode: nextMode, parent_run_id: run.run_id, feedback_ids: chosen }, ds);
                  go('planning');
                }}
              >
                {t.result.replan.prepare} <ArrowRight size={16} aria-hidden />
              </button>
              <span id="replan-why" className="help">{busyRun ? t.result.replan.otherRunActive : chosen.length ? t.result.replan.confirmInPlanning : t.result.replan.chooseFeedback}</span>
            </div>
          </>
        )}
        <p className="help">{t.result.replan.help}</p>
      </Panel>

      </>}
      <Panel title={t.result.export.title}>
        {res.exportAvailable && <button className="btn primary" onClick={() => void downloadZip()}>Stáhnout výsledek ZIP</button>}
        {!run.mock && res.qualityReport && <details><summary>Metriky kvality z backendu</summary><pre className="wrap">{JSON.stringify(res.qualityReport, null, 2)}</pre></details>}
        <ul className="rows">
          {res.files.map(f => (
            <li key={f.name} className="file">
              <span className="mono">{f.name}</span>
              {(f.incomplete || f.draft) && <Badge tone="warn">{t.result.export.incomplete}</Badge>}
              <button type="button" className="btn" aria-label={`${t.result.export.download} ${f.name}`} onClick={() => download(f.name, f.content, f.mime_type)}>
                <DownloadSimple size={16} aria-hidden /> {t.result.export.download}
              </button>
            </li>
          ))}
        </ul>
        <p className="help">{t.result.export.help}</p>
      </Panel>

      <Dev
        items={[
          [t.result.dev.verdict, <span className="mono">{res.verdict}</span>],
          [t.result.dev.runStatus, <span className="mono">{run.status}</span>],
          [t.result.dev.solverStatus, <span className="mono">{run.solver_status ?? NA}</span>],
          [t.result.dev.mode, <span className="mono">{run.config.mode}</span>],
        ]}
      />
    </div>
  );
}
