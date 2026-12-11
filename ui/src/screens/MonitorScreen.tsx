// Screen C: scheduling monitor (spec §5). Shows only the state and events from the backend.
import { ArrowRight, ChatsCircle, CheckCircle, ClockCountdown, FlagCheckered, Flask, Hourglass, ListChecks, MagnifyingGlass, Pause, Play, Scales, Stop, StopCircle, UserFocus, XCircle } from '@phosphor-icons/react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { caseRoute } from '../App';
import { TERMINAL, type AgentStateCode, type ConflictCase, type Dataset, type RunEvent, type RunSnapshot, type RunStatus } from '../api/types';
import { Schedule } from '../components/Schedule';
import { assignedCount } from '../components/scheduleModel';
import { Badge, Dl, ICON, Notice, Panel, SourceBadge, val, type Tone } from '../components/ui';
import { describe, fmtDuration, fmtTime, keys, kindOf, label, slotText, t, toneOf, type Kind } from '../i18n';
import { errorText, leaveRun, newId, stopRun, useStore } from '../store';

// Every run status has its own icon; FINISHED stays neutral because a finished run is not necessarily a valid schedule.
const STATUS_UI: Record<RunStatus, { tone: Tone; Icon: typeof Hourglass }> = {
  STARTING: { tone: 'neutral', Icon: Hourglass }, RUNNING: { tone: 'neutral', Icon: Play }, VALIDATING: { tone: 'neutral', Icon: ListChecks },
  WAITING_FOR_HUMAN: { tone: 'warn', Icon: UserFocus }, PAUSED: { tone: 'warn', Icon: Pause }, STOPPING: { tone: 'warn', Icon: Stop },
  STOPPED: { tone: 'warn', Icon: StopCircle }, FINISHED: { tone: 'neutral', Icon: FlagCheckered }, FAILED: { tone: 'danger', Icon: XCircle },
};
const END_TONE = { FINISHED: 'info', STOPPED: 'warn', FAILED: 'danger' } as const;
const AGENT_ICON: Record<AgentStateCode, typeof Hourglass> = {
  IDLE: Hourglass, LOCAL_SEARCH: MagnifyingGlass, NEGOTIATING: ChatsCircle, WAITING_REPLY: ClockCountdown, ARBITRATION: Scales, DONE: CheckCircle, ERROR: XCircle,
};
export const CASE_TONE: Record<ConflictCase['status'], Tone> = { OPEN: 'danger', NEGOTIATING: 'warn', ARBITRATION: 'warn', WAITING_FOR_HUMAN: 'danger', VERIFYING: 'info', RESOLVED: 'ok' };
const actorName = (id: string | null) => (id ? label('actor', id) : t.monitor.systemActor);

function Elapsed({ run }: { run: RunSnapshot }) {
  const [now, setNow] = useState(Date.now());
  const done = !!run.finished_at;
  useEffect(() => {
    if (done) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [done]);
  return <span className="mono">{fmtDuration((run.finished_at ? Date.parse(run.finished_at) : now) - Date.parse(run.started_at))}</span>;
}

function Agents({ run, ds, events }: { run: RunSnapshot; ds: Dataset; events: RunEvent[] }) {
  const txt = t.monitor.agents;
  if (!run.agents.length) return <p className="empty">{txt.empty}</p>;
  const open = run.conflicts.filter(c => c.status !== 'RESOLVED');
  const closed = new Set(events.filter(e => e.type === 'OFFER_REJECTED' || e.type === 'OFFER_ACCEPTED').map(e => e.payload.offer_id));
  return (
    <ul className="rows">
      {run.agents.map(st => {
        const info = ds.agents.find(x => x.agent_id === st.agent_id);
        const comps = ds.components.filter(c => c.owner_agent_id === st.agent_id);
        const owned = ds.events.filter(e => comps.some(c => c.component_id === e.component_id)).map(e => e.event_id);
        const acts = events.filter(e => e.actor_id === st.agent_id && e.type !== 'AGENT_STATE');
        const last = acts[acts.length - 1];
        const offers = events.filter(e => (e.type === 'OFFER_MADE' || e.type === 'COUNTER_OFFER') && !closed.has(e.payload.offer_id) && (e.actor_id === st.agent_id || e.payload.to_agent_id === st.agent_id));
        const I = AGENT_ICON[st.state] ?? Hourglass;
        return (
          <li key={st.agent_id}>
            <details>
              <summary>
                <span className="mono">{st.agent_id}</span>
                <Badge tone={st.state === 'ERROR' ? 'danger' : st.state === 'DONE' ? 'ok' : 'neutral'} icon={<I {...ICON} />}>{label('agentState', st.state)}</Badge>
                <span className="block">{info?.topic}{info?.role === 'arbiter' ? ` ${txt.arbiterNote}` : ''}</span>
                {st.action && <span className="block muted">{st.action}</span>}
                {info?.role !== 'arbiter' && (
                  <span className="block muted num">{txt.ownedEvents(owned.length, open.filter(c => c.event_ids.some(id => owned.includes(id))).length)}</span>
                )}
              </summary>
              <Dl
                items={[
                  [txt.representsGroup, info?.group_id ? ds.groups.find(g => g.group_id === info.group_id)?.name ?? info.group_id : txt.noGroup],
                  [txt.modelOrPolicy, val(st.policy)],
                  [txt.lastResult, last ? <>{describe(last, ds).text}: {describe(last, ds).result} <SourceBadge source={last.decision_source} /></> : txt.noResultYet],
                  [txt.components, comps.length ? comps.map(c => (c.activity ? `${c.name} (${c.activity})` : c.name)).join(', ') : txt.noComponents],
                  [txt.currentOffers, offers.length ? offers.map(e => txt.offer(e.payload.offer_id, e.actor_id, e.payload.to_agent_id)).join('; ') : txt.noOpenOffers],
                ]}
              />
              <h3>{txt.history}</h3>
              <ol className="plain small">
                {acts.map(e => <li key={e.seq}><span className="mono">{fmtTime(e.timestamp)}</span> {describe(e, ds).text}: {describe(e, ds).result}{e.decision_source && <> <SourceBadge source={e.decision_source} /></>}</li>)}
              </ol>
            </details>
          </li>
        );
      })}
    </ul>
  );
}

function Conflicts({ run, ds }: { run: RunSnapshot; ds: Dataset }) {
  const txt = t.monitor.conflicts;
  const over = TERMINAL.includes(run.status); // a finished run takes no more decisions
  if (!run.conflicts.length) return <p className="empty">{txt.empty}</p>;
  const order = [...run.conflicts].sort((a, b) => Number(b.status === 'WAITING_FOR_HUMAN') - Number(a.status === 'WAITING_FOR_HUMAN') || Number(a.status === 'RESOLVED') - Number(b.status === 'RESOLVED'));
  return (
    <ul className="rows">
      {order.map(c => {
        const decide = c.status === 'WAITING_FOR_HUMAN' && !over;
        return (
        <li key={c.case_id} className="case">
          <p>
            <span className="mono">{c.case_id}</span>{' '}
            <Badge tone={CASE_TONE[c.status]} icon={c.status === 'WAITING_FOR_HUMAN' ? <UserFocus {...ICON} /> : undefined}>{label('caseStatus', c.status)}</Badge>
          </p>
          <p>{txt.caseRule(label('caseType', c.type), <span className="mono">{c.rule}</span>)}</p>
          <ul className="plain small">
            {c.event_ids.map(id => <li key={id}><span className="mono">{id}</span> {run.board[id] ? slotText(run.board[id], ds) : txt.unassigned}</li>)}
          </ul>
          {c.attempts && <p className="small num">{txt.attempts(c.attempts.used, c.attempts.limit)}</p>}
          {c.last_failure && <p className="small muted">{txt.lastFailure(c.last_failure)}</p>}
          <a className={`btn ${decide ? 'primary' : ''}`} href={`#/${caseRoute(c.case_id)}`} aria-label={`${decide ? txt.decide : txt.caseDetail} ${c.case_id}`}>
            {decide ? txt.decide : txt.caseDetail} <ArrowRight size={16} aria-hidden />
          </a>
        </li>
        );
      })}
    </ul>
  );
}

const PAGE = 150;
function Timeline({ events, ds }: { events: RunEvent[]; ds: Dataset }) {
  const [actor, setActor] = useState('');
  const [kind, setKind] = useState('main');
  const [cs, setCs] = useState('');
  const [tone, setTone] = useState('');
  const [auto, setAuto] = useState(true);
  const [limit, setLimit] = useState(PAGE);
  const box = useRef<HTMLOListElement>(null);
  const txt = t.monitor.timeline;
  const actors = useMemo(() => [...new Set(events.map(e => e.actor_id).filter(Boolean))] as string[], [events]);
  const cases = useMemo(() => [...new Set(events.map(e => e.case_id).filter(Boolean))] as string[], [events]);
  const shown = events.filter(e => {
    const k = kindOf(e);
    return (!actor || e.actor_id === actor) && (kind === 'all' || (kind === 'main' ? k !== 'agent' : k === kind)) && (!cs || e.case_id === cs) && (!tone || toneOf(e) === tone);
  });
  const page = shown.slice(-limit);
  useEffect(() => {
    if (auto && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [auto, page[page.length - 1]?.seq]); // the newest event, not the count: a full page keeps its length

  return (
    <>
      <div className="toolbar">
        <div className="field">
          <label htmlFor="tl-actor">{txt.actor}</label>
          <select id="tl-actor" value={actor} onChange={e => setActor(e.target.value)}>
            <option value="">{txt.allActors}</option>
            {actors.map(a => <option key={a} value={a}>{actorName(a)}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="tl-kind">{txt.kind}</label>
          <select id="tl-kind" value={kind} onChange={e => setKind(e.target.value)}>
            <option value="main">{txt.kindMain}</option>
            <option value="all">{txt.kindAll}</option>
            {keys('kind').map(k => <option key={k} value={k}>{label('kind', k as Kind)}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="tl-case">{txt.case}</label>
          <select id="tl-case" value={cs} onChange={e => setCs(e.target.value)}>
            <option value="">{txt.allCases}</option>
            {cases.map(c => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="tl-tone">{txt.severity}</label>
          <select id="tl-tone" value={tone} onChange={e => setTone(e.target.value)}>
            <option value="">{txt.allSeverities}</option>
            <option value="danger">{txt.tones.danger}</option>
            <option value="warn">{txt.tones.warn}</option>
            <option value="ok">{txt.tones.ok}</option>
            <option value="info">{txt.tones.info}</option>
          </select>
        </div>
        <label className="check">
          <input type="checkbox" checked={auto} onChange={e => setAuto(e.target.checked)} /> {txt.autoScroll}
        </label>
      </div>
      {shown.length > page.length && (
        <button type="button" className="btn" onClick={() => { if (shown.length - page.length <= PAGE) box.current?.focus({ preventScroll: true }); setLimit(limit + PAGE); }}>{txt.showOlder(shown.length - page.length)}</button>
      )}
      {page.length === 0 ? (
        <p className="empty">{events.length ? txt.noMatch : txt.noEvents}</p>
      ) : (
        <ol className="timeline" ref={box} tabIndex={0} aria-label={txt.label}>
          {page.map(e => {
            const d = describe(e, ds);
            return (
              <li key={e.seq}>
                <details>
                  <summary>
                    <span className="mono">{fmtTime(e.timestamp)}</span>
                    <strong>{actorName(e.actor_id)}</strong>
                    <span className="tl-text">{d.text}</span>
                    {d.result && <Badge tone={toneOf(e)}>{d.result}</Badge>}
                    {e.decision_source && <SourceBadge source={e.decision_source} />}
                    {e.case_id && <span className="mono muted">{e.case_id}</span>}
                    <span className="mono muted">{txt.revision(e.board_revision)}</span>
                  </summary>
                  <p className="small">
                    {txt.eventMeta(<span className="mono">{e.type}</span>, <span className="mono">{e.seq}</span>, <SourceBadge source={e.decision_source} />)}
                    {e.case_id && <> <a href={`#/${caseRoute(e.case_id)}`}>{txt.openCase(e.case_id)}</a></>}
                  </p>
                </details>
              </li>
            );
          })}
        </ol>
      )}
    </>
  );
}

const TABS: [string, string][] = [['schedule', t.monitor.tabs.schedule], ['agents', t.monitor.tabs.agents], ['conflicts', t.monitor.tabs.conflicts], ['timeline', t.monitor.tabs.timeline]];

let lastTab = 'schedule'; // the phone tab survives a visit to a case detail

export function MonitorScreen() {
  const s = useStore();
  const run = s.run!;
  const ds = s.runDataset!;
  const [tab, setTab] = useState(lastTab);
  const [confirmStop, setConfirmStop] = useState(false);
  const [stopSent, setStopSent] = useState(false); // stop was requested; the status itself changes only when the backend says so
  const [error, setError] = useState<string | null>(null);
  const stopId = useRef(newId('cmd'));
  const stopRef = useRef<HTMLButtonElement>(null);
  const keepRef = useRef<HTMLButtonElement>(null);
  const actionsRef = useRef<HTMLDivElement>(null);
  const terminal = TERMINAL.includes(run.status);
  const working = ['STARTING', 'RUNNING', 'VALIDATING', 'STOPPING'].includes(run.status);
  const open = run.conflicts.filter(c => c.status !== 'RESOLVED');
  const byType = Object.entries(open.reduce<Record<string, number>>((m, c) => ({ ...m, [c.type]: (m[c.type] ?? 0) + 1 }), {}));
  const m = run.metrics;
  const stopPending = stopSent || run.status === 'STOPPING';
  const canStop = !!s.caps?.commands.stop && !terminal && !stopPending && s.connection === 'online';
  const { tone, Icon } = STATUS_UI[run.status] ?? { tone: 'neutral' as Tone, Icon: Hourglass };

  // Focus follows the stop dialogue: to the safe choice when it opens, back to the stop control when it closes.
  const asked = useRef(false);
  useEffect(() => {
    if (confirmStop) keepRef.current?.focus();
    else if (asked.current) (stopRef.current && !stopRef.current.disabled ? stopRef.current : actionsRef.current)?.focus();
    asked.current = confirmStop;
  }, [confirmStop]);

  const stop = async () => {
    setConfirmStop(false);
    if (!canStop) return; // the connection can drop while the confirmation is open
    setError(null);
    setStopSent(true);
    try {
      if (!(await stopRun(stopId.current)).accepted) throw new Error(t.monitor.run.stopRefused);
    } catch (e) {
      setError(errorText(e)); // the request_id is kept, a retry is idempotent
      setStopSent(false);
    }
  };

  return (
    <div className="page">
      <h1 className="sr-only">{t.monitor.heading}</h1>
      <section className="runbar" aria-label={t.monitor.run.label}>
        <Dl
          items={[
            [t.monitor.run.status, <Badge tone={tone} icon={<Icon {...ICON} />}>{label('runStatus', run.status)}</Badge>],
            [t.monitor.run.dataset, t.monitor.run.datasetValue(ds.name, ds.revision)],
            [t.monitor.run.runId, <span className="mono">{run.run_id}</span>],
            [t.monitor.run.mode, `${label('mode', run.config.mode)}${run.config.planner ? `, ${label('planner', run.config.planner).toLocaleLowerCase(t.common.lang)}` : ''}`],
            [t.monitor.run.phase, val(run.phase && label('phase', run.phase))],
            [t.monitor.run.elapsed, <Elapsed run={run} />],
          ]}
        />
        <div className="actions" ref={actionsRef} tabIndex={-1} onKeyDown={e => e.key === 'Escape' && setConfirmStop(false)}>
          {terminal ? (
            <>
              <a className="btn primary" href="#/result">{t.monitor.run.showResult} <ArrowRight size={16} aria-hidden /></a>
              <button type="button" className="btn" onClick={() => leaveRun()}>{t.monitor.run.newConfig}</button>
            </>
          ) : confirmStop ? (
            <>
              <span id="stop-warning" className="help">{t.monitor.run.stopWarning}</span>
              <button type="button" className="btn danger" aria-describedby="stop-warning" onClick={stop}>{t.monitor.run.confirmStop}</button>
              <button type="button" className="btn" ref={keepRef} aria-describedby="stop-warning" onClick={() => setConfirmStop(false)}>{t.monitor.run.continueRun}</button>
            </>
          ) : (
            <>
              <button type="button" className="btn danger" ref={stopRef} disabled={!canStop} aria-describedby="stop-why" onClick={() => setConfirmStop(true)}>
                <Stop size={16} weight="fill" aria-hidden /> {t.monitor.run.stop}
              </button>
              <span id="stop-why" className="help" role="status">
                {!s.caps?.commands.stop ? t.monitor.run.stopUnsupported : s.connection === 'stale' ? t.monitor.run.stopOffline : stopPending ? t.monitor.run.stopPending : ''}
                {!s.caps?.commands.pause && ` ${t.monitor.run.pauseUnsupported}`}
              </span>
            </>
          )}
        </div>
      </section>

      <div aria-live="polite">
        {working && <div className="indeterminate" role="progressbar" aria-label={t.monitor.notices.working} />}
        {run.status === 'WAITING_FOR_HUMAN' && <Notice tone="warn">{t.monitor.notices.waitingForHuman}</Notice>}
        {(run.status === 'FINISHED' || run.status === 'STOPPED' || run.status === 'FAILED') && <Notice tone={END_TONE[run.status]}>{t.monitor.notices.ended[run.status]}</Notice>}
        {s.connection === 'stale' && <Notice tone="danger">{t.monitor.notices.stale}</Notice>}
        {error && <Notice tone="danger">{error}</Notice>}
      </div>

      <section className="metrics" aria-label={t.monitor.metrics.label}>
        <Dl
          items={[
            [t.monitor.metrics.assigned, <span className="num">{assignedCount(ds, run.board)}/{ds.events.length}</span>],
            [t.monitor.metrics.openCases, <span className="num">{open.length}{byType.length ? ` (${byType.map(([type, count]) => `${label('caseType', type).toLocaleLowerCase(t.common.lang)} ${count}`).join(', ')})` : ''}</span>],
            [t.monitor.metrics.solverOps, <span className="num">{val(m.solver_ops)}</span>],
            [t.monitor.metrics.offers, <span className="num">{val(m.offers)}</span>],
            [t.monitor.metrics.vetoes, <span className="num">{val(m.vetoes)}</span>],
            [t.monitor.metrics.agreements, <span className="num">{val(m.agreements)}</span>],
            [t.monitor.metrics.llmCalls, <span className="num">{val(m.llm_calls)}</span>],
            [t.monitor.metrics.tokens, <span className="num">{val(m.llm_tokens)}</span>],
            [t.monitor.metrics.latency, val(m.llm_latency_ms == null ? null : t.monitor.metrics.milliseconds(m.llm_latency_ms))],
            [t.monitor.metrics.budgetRemaining, val(m.budget_remaining_s == null ? null : t.monitor.metrics.seconds(m.budget_remaining_s))],
          ]}
        />
        <p className="help">{t.monitor.metrics.help}</p>
      </section>

      <div className="tabs" role="group" aria-label={t.monitor.tabsLabel}>
        {TABS.map(([id, text]) => <button key={id} type="button" className="btn" aria-pressed={tab === id} onClick={() => setTab((lastTab = id))}>{text}</button>)}
      </div>
      <div className="monitor" data-tab={tab}>
        <Panel title={t.monitor.panels.agents} className="p-agents"><Agents run={run} ds={ds} events={s.events} /></Panel>
        <Panel title={t.monitor.panels.schedule(run.board_revision)} className="p-schedule">
          <Schedule ds={ds} board={run.board} proposals={run.proposals} reference={run.reference} conflicts={run.conflicts} caseHref={id => `#/${caseRoute(id)}`} />
        </Panel>
        <Panel title={t.monitor.panels.conflicts} className="p-conflicts"><Conflicts run={run} ds={ds} /></Panel>
        <Panel
          title={t.monitor.panels.timeline}
          className="p-timeline"
          actions={run.mock && <Badge tone="warn" icon={<Flask {...ICON} />} title={t.monitor.notices.mock}>{t.monitor.notices.mockShort}</Badge>}
        >
          <Timeline events={s.events} ds={ds} />
        </Panel>
      </div>
    </div>
  );
}
