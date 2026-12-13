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
import { Badge, Dev, Dl, download, Notice, Panel, TableScroll, usePaged, val, type Tone } from '../components/ui';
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

  const scope = res.scopeReview;
  const retained = res.retainedScopeValidation ?? scope?.retained_validation ?? null;
  const nonH01Violations = v.hard_violations.filter(item => item.rule !== 'H01');
  const stats = res.constraintStatistics ?? null;
  const fmtPct = (value: number | null | undefined) => (value == null ? 'N/A' : `${value.toFixed(1).replace('.', ',')} %`);

  return (
    <div className="page">
      <div className="panel-head">
        <h1>{t.result.title}</h1>
        <div className="actions">
          <a className="btn primary" href={`#/timetable/result/${encodeURIComponent(run.run_id)}`}>
            <CalendarBlank size={16} aria-hidden /> {t.result.openInTimetable}
          </a>
          {res.exportAvailable && (
            <button type="button" className="btn" onClick={() => void downloadZip()}>
              <DownloadSimple size={16} aria-hidden /> Stáhnout export (ZIP)
            </button>
          )}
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

      {scope && (
        <Notice tone={retained?.valid ? 'warn' : 'danger'}>
          <div>
            <strong>
              Upravený rozsah: {scope.assigned}/{scope.active_total} v upraveném rozsahu · {scope.assigned}/{scope.original_total} původně · {scope.required_manual} k ručnímu dořešení.
            </strong>{' '}
            Původní katalog není úplný (úplnost původního rozsahu: ne).
            {scope.continued_scheduling && typeof scope.newly_scheduled_after_deferral === 'number' && (
              <> Po vynechání pokračovalo plánování a nově umístilo {scope.newly_scheduled_after_deferral} událostí.</>
            )}
            {' '}<a href={`#/result/${encodeURIComponent(scope.parent_run_id)}`}>Otevřít původní běh</a>
            <details style={{ marginTop: 6 }}>
              <summary>Vynechané události k ručnímu dořešení ({scope.events.length})</summary>
              <ul className="plain small" style={{ marginTop: 4 }}>
                {scope.events.map(event => <li key={event} className="mono">{event}</li>)}
              </ul>
            </details>
          </div>
        </Notice>
      )}

      {done.length > 1 && (
        <div className="field">
          <label htmlFor="run-pick">{t.result.runPicker}</label>
          <select id="run-pick" value={runId} onChange={e => setPicked(e.target.value)}>
            {done.map(r => <option key={r.run_id} value={r.run_id}>{r.run_id}, {label('mode', r.mode)}, {label('runStatus', r.status)}{r.parent_run_id ? t.result.followsRun(r.parent_run_id) : ''}</option>)}
          </select>
        </div>
      )}

      {!scope && (
        <Notice tone={tone}>
          <strong>{label('verdict', verdict)}.</strong>{' '}
          {valid ? t.result.verdict.valid
            : validateOnly ? t.result.verdict.validationOnly(v.hard_violations.length, v.missing_event_ids.length)
            : t.result.verdict.notValid}
        </Notice>
      )}

      {stats && (
        <Panel title="Statistiky splnění podmínek a preferencí">
          <div className="split" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))' }}>
            <div>
              <h3>Tvrdé podmínky</h3>
              <p>
                <Badge tone={stats.hard_constraints.independent_checker_valid ? 'ok' : 'danger'}>
                  {fmtPct(stats.hard_constraints.compliance_percentage)}
                </Badge>{' '}
                <strong>{stats.hard_constraints.active_checker_violations} porušení</strong>
              </p>
              <p className="help">
                {stats.completeness.has_deferred
                  ? 'Vyhodnoceno nezávislou kontrolou v ponechaném rozsahu (H02–H11 a aktivní události).'
                  : 'Vyhodnoceno nezávislou kontrolou pravidel H01–H11 nad celým katalogem.'}
              </p>
            </div>
            <div>
              <h3>Měkké preference</h3>
              <p>
                <Badge tone={!stats.soft_preferences.applicable ? 'neutral' : stats.soft_preferences.violated_instances === 0 ? 'ok' : 'info'}>
                  {fmtPct(stats.soft_preferences.satisfaction_percentage)}
                </Badge>{' '}
                <strong>
                  {stats.soft_preferences.applicable
                    ? `${stats.soft_preferences.satisfied_instances}/${stats.soft_preferences.evaluated_instances} splněno`
                    : 'N/A (žádné zadané preference)'}
                </strong>
              </p>
              <p className="help">
                Preference časových period vyučujících ve výsledném rozvrhu.
                {stats.soft_preferences.violated_instances > 0 && ` Porušeno: ${stats.soft_preferences.violated_instances}.`}
                {stats.soft_preferences.not_applicable_events > 0 && ` Bez preference: ${stats.soft_preferences.not_applicable_events}.`}
                {stats.soft_preferences.not_evaluated_missing > 0 && ` Nevyhodnoceno (nenaplánováno/vynecháno): ${stats.soft_preferences.not_evaluated_missing}.`}
              </p>
            </div>
            <div>
              <h3>Úplnost rozvrhu</h3>
              <p>
                <Badge tone={stats.completeness.original_complete ? 'ok' : stats.completeness.retained_complete ? 'warn' : 'danger'}>
                  {stats.completeness.has_deferred
                    ? `${stats.completeness.retained_assigned}/${stats.completeness.retained_total} v upraveném rozsahu`
                    : `${stats.completeness.original_assigned}/${stats.completeness.original_total} (${fmtPct(stats.completeness.original_percentage)})`}
                </Badge>
              </p>
              <p className="help">
                {stats.completeness.has_deferred
                  ? `Původní katalog: ${stats.completeness.original_assigned}/${stats.completeness.original_total} (${fmtPct(stats.completeness.original_percentage)}) · vynecháno k ručnímu dořešení: ${stats.completeness.deferred_count}.`
                  : stats.completeness.original_complete
                    ? 'Všechny události původního katalogu jsou umístěny.'
                    : `Chybí umístit ${stats.completeness.unscheduled_active_count} událostí.`}
              </p>
            </div>
          </div>

          <details style={{ marginTop: 12 }}>
            <summary>Podrobnosti statistik (pravidla H01–H11, porušené měkké preference a metriky kvality)</summary>
            <div style={{ display: 'grid', gap: 16, marginTop: 12 }}>
              <div>
                <h4>Tvrdé podmínky podle pravidel (H01–H11)</h4>
                <TableScroll>
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Pravidlo</th>
                        <th>Popis</th>
                        <th>Vyhodnoceno</th>
                        <th>Splněno</th>
                        <th>Porušení</th>
                        <th>Plnění</th>
                      </tr>
                    </thead>
                    <tbody>
                      {stats.hard_constraints.by_rule.map(row => (
                        <tr key={row.rule}>
                          <td className="mono">{row.rule}</td>
                          <td>{row.label}</td>
                          <td className="num">{row.applicable ? row.evaluated_instances : 'N/A'}</td>
                          <td className="num">{row.applicable ? row.satisfied_instances : 'N/A'}</td>
                          <td className="num">{row.checker_violations}</td>
                          <td className="num">{fmtPct(row.compliance_percentage)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableScroll>
              </div>

              <div>
                <h4>Porušené měkké preference vyučujících ({stats.soft_preferences.violated_events.length})</h4>
                {stats.soft_preferences.violated_events.length === 0 ? (
                  <p className="muted">Žádné porušené preference vyučujících ve výsledném rozvrhu.</p>
                ) : (
                  <TableScroll>
                    <table className="table">
                      <thead>
                        <tr>
                          <th>Událost</th>
                          <th>Předmět</th>
                          <th>Vyučující</th>
                          <th>Umístěno</th>
                          <th>Preferované periody</th>
                        </tr>
                      </thead>
                      <tbody>
                        {stats.soft_preferences.violated_events.slice(0, 100).map(item => (
                          <tr key={item.event_id}>
                            <td className="mono">{item.event_id}</td>
                            <td>{item.course_name}</td>
                            <td className="mono">{item.teacher_alias} ({item.teacher_id})</td>
                            <td>{DAY[item.day] ?? `Den ${item.day}`}, P{item.period} · {item.room_id}</td>
                            <td className="mono">{item.preferred_periods.map(p => `P${p}`).join(', ')}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </TableScroll>
                )}
              </div>

              <div>
                <h4>Objektivní metriky kvality rozvrhu</h4>
                <Dl items={[
                  ['Prostoje studentů', `${stats.objective_metrics.student_idle_minutes.value} min`],
                  ['Prostoje vyučujících', `${stats.objective_metrics.teacher_idle_minutes.value} min`],
                  ['Přesuny mezi budovami', `${stats.objective_metrics.total_travel_minutes.value} min`],
                  ['Události mimo preferované periody vyučujících', `${stats.objective_metrics.teacher_preference_violations.value} událostí`],
                  ['Nevyužitá místa v učebnách', `${stats.objective_metrics.unused_booked_seats.value} míst`],
                ]} />
              </div>
            </div>
          </details>
        </Panel>
      )}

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
              [t.result.summary.dataset, ds.name],
              [t.result.summary.mode, label('mode', run.config.mode)],
              [t.result.summary.runStatus, label('runStatus', run.status)],
              ...(run.parent_run_id ? [[t.result.summary.parentRun, <a href={`#/result/${encodeURIComponent(run.parent_run_id)}`} className="mono">{run.parent_run_id}</a>] as [string, ReactNode]] : []),
              ...(run.participation ? [
                ['Rozhodnutí místního modelu (LLM)', <span className="num">{run.participation.llm_consumed ?? 0}</span>],
                ...(typeof run.participation.last_chance_commits === 'number' && run.participation.last_chance_commits > 0
                  ? [['Automatické náhradní umístění', <span className="num">{run.participation.last_chance_commits}</span>] as [string, ReactNode]]
                  : []),
                ['Kroky optimalizace kvality', <span className="num">{run.participation.quality_model_guided_probes ?? 0}</span>],
                ['Náhradní fallback kroky', <span className="num">{run.participation.fallback_commits ?? 0}</span>],
              ] as [string, ReactNode][] : []),
            ]}
          />
          <details>
            <summary>Podrobnosti běhu (ID, snímek, verze)</summary>
            <Dl
              items={[
                [t.result.summary.runId, <span className="mono">{run.run_id}</span>],
                [t.result.summary.snapshot, <span className="mono wrap">{run.snapshot_id}</span>],
                [t.result.summary.timeBudget, run.config.time_budget_s == null ? t.result.summary.notUsed : t.result.summary.seconds(run.config.time_budget_s)],
                ...(run.participation?.status ? [['Klasifikace účasti modelu', <span className="mono">{run.participation.status}</span>] as [string, ReactNode]] : []),
                [t.result.summary.backendVersion, <span className="mono">{res.backend_version}</span>],
              ]}
            />
          </details>
        </Panel>
        <Panel title={t.result.validation.title}>
          <Dl
            items={[
              ...(scope ? [
                ['Upravený rozsah (přiřazeno / aktivní)', <span className="num">{scope.assigned}/{scope.active_total}</span>],
                ['Původní katalog (přiřazeno / původně)', <span className="num">{v.assigned}/{v.total}</span>],
                ['Vynechané k ručnímu dořešení', <span className="num">{scope.required_manual}</span>],
                ['Nezávislá kontrola upraveného rozsahu', <Badge tone={retained?.valid ? 'ok' : 'danger'}>{retained?.valid ? 'Platné bez tvrdých porušení' : 'Nesplněno'}</Badge>],
                ['Tvrdá porušení v ponechaném rozvrhu (H02–H11)', <span className="num">{retained ? retained.hard_violations.length : nonH01Violations.length}</span>],
                ['Úplnost původního katalogu', <Badge tone="warn">Neúplné (vynechané události)</Badge>],
              ] as [string, ReactNode][] : [
                [t.result.validation.assigned, <span className="num">{v.assigned}/{v.total}</span>],
                [t.result.validation.hardViolationsTotal, <span className="num">{v.hard_violations.length}</span>],
                [t.result.validation.independentReplay, <Badge tone={v.independent_replay === 'PASSED' ? 'ok' : 'danger'}>{label('replay', v.independent_replay)}</Badge>],
              ] as [string, ReactNode][]),
            ]}
          />
          {!scope && v.missing_event_ids.length > 0 && (
            <details>
              <summary>Chybějící události ({v.missing_event_ids.length})</summary>
              <p className="mono small wrap" style={{ marginTop: 6 }}>{v.missing_event_ids.join(', ')}</p>
            </details>
          )}
          {Object.keys(v.by_rule).length > 0 && (
            <details>
              <summary>Rozpis hlášení kontroly podle pravidel</summary>
              <ul className="counts" style={{ marginTop: 6 }}>
                {Object.entries(v.by_rule).map(([rule, n]) => <li key={rule}><span className="mono">{rule}</span> <span className="num">{n}</span></li>)}
              </ul>
              {v.hard_violations.length > 0 && (
                <ul className="plain small" style={{ marginTop: 6 }}>
                  {v.hard_violations.map((x, i) => <li key={i} id={`violation-v${i}`} tabIndex={-1}><span className="mono">{x.rule}</span> {label('caseType', x.type)}: <span className="mono">{x.event_ids.join(', ')}</span>. {x.message}</li>)}
                </ul>
              )}
            </details>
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
