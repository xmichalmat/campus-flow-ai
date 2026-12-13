import { live } from '../api/http';
// Screen C: scheduling monitor (M02, M04, M09). Shows only the state and events from the backend/mock.
import { ArrowDown, ArrowRight, ArrowsClockwise, ChatsCircle, CheckCircle, ClockCountdown, FlagCheckered, Flask, Hourglass, ListChecks, MagnifyingGlass, Pause, Play, Scales, Stop, StopCircle, UserFocus, WifiSlash, XCircle } from '@phosphor-icons/react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { caseRoute } from '../App';
import { TERMINAL, type AgentStateCode, type ConflictCase, type Dataset, type Id, type RunEvent, type RunSnapshot, type RunStatus } from '../api/types';
import { AgentGraph } from '../components/AgentGraph';
import { Schedule } from '../components/Schedule';
import { assignedCount } from '../components/scheduleModel';
import { Badge, Dl, ICON, Notice, Panel, SourceBadge, val, type Tone } from '../components/ui';
import { describe, fmtDuration, fmtTime, keys, kindOf, label, slotText, t, toneOf, type Kind } from '../i18n';
import { errorText, leaveRun, manualReconnect, newId, simulateDisconnect, stopRun, useStore } from '../store';

const STATUS_UI: Record<RunStatus, { tone: Tone; Icon: typeof Hourglass }> = {
  STARTING: { tone: 'neutral', Icon: Hourglass },
  RUNNING: { tone: 'neutral', Icon: Play },
  VALIDATING: { tone: 'neutral', Icon: ListChecks },
  WAITING_FOR_HUMAN: { tone: 'warn', Icon: UserFocus },
  PAUSED: { tone: 'warn', Icon: Pause },
  STOPPING: { tone: 'warn', Icon: Stop },
  STOPPED: { tone: 'warn', Icon: StopCircle },
  FINISHED: { tone: 'neutral', Icon: FlagCheckered },
  FAILED: { tone: 'danger', Icon: XCircle },
  TIMEOUT: { tone: 'warn', Icon: ClockCountdown },
};
const END_TONE = { FINISHED: 'info', STOPPED: 'warn', FAILED: 'danger', TIMEOUT: 'warn' } as const;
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
  const startMs = Date.parse(run.started_at);
  const endMs = run.finished_at ? Date.parse(run.finished_at) : now;
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return <span className="na">{t.common.unavailable}</span>;
  return <span className="mono">{fmtDuration(endMs - startMs)}</span>;
}

function Agents({ run, ds, events }: { run: RunSnapshot; ds: Dataset; events: RunEvent[] }) {
  const txt = t.monitor.agents;

  // Memoized O(A + E + T) pre-indexing replaces nested per-agent linear scans on every RAF tick (M04/M09).
  const indexed = useMemo(() => {
    const infoById = new Map(ds.agents.map(a => [a.agent_id, a]));
    const groupById = new Map(ds.groups.map(g => [g.group_id, g]));
    const compsByAgent = new Map<Id, Dataset['components']>();
    const compOwner = new Map<Id, Id>();
    for (const c of ds.components) {
      compOwner.set(c.component_id, c.owner_agent_id);
      const list = compsByAgent.get(c.owner_agent_id);
      if (list) list.push(c);
      else compsByAgent.set(c.owner_agent_id, [c]);
    }
    const ownedCountByAgent = new Map<Id, number>();
    const eventOwner = new Map<Id, Id>();
    for (const ev of ds.events) {
      const owner = compOwner.get(ev.component_id);
      if (owner) {
        eventOwner.set(ev.event_id, owner);
        ownedCountByAgent.set(owner, (ownedCountByAgent.get(owner) ?? 0) + 1);
      }
    }
    const openConflictsByAgent = new Map<Id, number>();
    for (const c of run.conflicts) {
      if (c.status === 'RESOLVED') continue;
      const hitAgents = new Set<Id>();
      for (const evId of c.event_ids) {
        const owner = eventOwner.get(evId);
        if (owner) hitAgents.add(owner);
      }
      hitAgents.forEach(aid => openConflictsByAgent.set(aid, (openConflictsByAgent.get(aid) ?? 0) + 1));
    }
    const closedOffers = new Set<string>();
    const actsByAgent = new Map<Id, RunEvent[]>();
    const lastSolverByAgent = new Map<Id, string>();
    for (const e of events) {
      if ((e.type === 'OFFER_REJECTED' || e.type === 'OFFER_ACCEPTED') && e.payload?.offer_id) {
        closedOffers.add(String(e.payload.offer_id));
      }
      if (e.actor_id && e.type !== 'AGENT_STATE') {
        const list = actsByAgent.get(e.actor_id);
        if (list) list.push(e);
        else actsByAgent.set(e.actor_id, [e]);
      }
      if (e.type === 'SOLVER_RESULT' && e.actor_id && e.payload?.solver_status) {
        lastSolverByAgent.set(e.actor_id, String(e.payload.solver_status));
      }
    }
    const openOffersByAgent = new Map<Id, RunEvent[]>();
    for (const e of events) {
      if ((e.type === 'OFFER_MADE' || e.type === 'COUNTER_OFFER') && !closedOffers.has(String(e.payload?.offer_id))) {
        const participants = new Set<Id>();
        if (e.actor_id) participants.add(e.actor_id);
        if (typeof e.payload?.to_agent_id === 'string') participants.add(e.payload.to_agent_id);
        participants.forEach(pid => {
          const list = openOffersByAgent.get(pid);
          if (list) list.push(e);
          else openOffersByAgent.set(pid, [e]);
        });
      }
    }
    return { infoById, groupById, compsByAgent, ownedCountByAgent, openConflictsByAgent, actsByAgent, openOffersByAgent, lastSolverByAgent };
  }, [ds, run.conflicts, events]);

  if (!run.agents.length) return <p className="empty">{txt.empty}</p>;

  return (
    <>
      <AgentGraph ds={ds} run={run} events={events} />
      <ul className="rows">
        {run.agents.map(st => {
          const info = indexed.infoById.get(st.agent_id);
          const comps = indexed.compsByAgent.get(st.agent_id) ?? [];
          const ownedCount = indexed.ownedCountByAgent.get(st.agent_id) ?? 0;
          const conflictCount = indexed.openConflictsByAgent.get(st.agent_id) ?? 0;
          const acts = indexed.actsByAgent.get(st.agent_id) ?? [];
          const last = acts[acts.length - 1];
          const offers = indexed.openOffersByAgent.get(st.agent_id) ?? [];
          const lastSolver = indexed.lastSolverByAgent.get(st.agent_id) ?? null;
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
                    <span className="block muted num">{txt.ownedEvents(ownedCount, conflictCount)}</span>
                  )}
                </summary>
                <Dl
                  items={[
                    [txt.representsGroup, info?.group_id ? indexed.groupById.get(info.group_id)?.name ?? info.group_id : txt.noGroup],
                    [txt.modelOrPolicy, val(st.policy)],
                    ['Lokální solver', lastSolver ? label('solverStatus', lastSolver) : val(null)],
                    ['LLM tokeny / model', val(null)],
                    [txt.lastResult, last ? <>{describe(last, ds).text}: {describe(last, ds).result} <SourceBadge source={last.decision_source} /></> : txt.noResultYet],
                    [txt.components, comps.length ? comps.map(c => (c.activity ? `${c.name} (${c.activity})` : c.name)).join(', ') : txt.noComponents],
                    [txt.currentOffers, offers.length ? offers.map(e => txt.offer(e.payload.offer_id, e.actor_id, e.payload.to_agent_id)).join('; ') : txt.noOpenOffers],
                  ]}
                />
                <h3>{txt.history}</h3>
                <ol className="plain small">
                  {acts.slice(-50).map(e => (
                    <li key={e.seq}>
                      <span className="mono">{fmtTime(e.timestamp)}</span> {describe(e, ds).text}: {describe(e, ds).result}
                      {e.decision_source && <> <SourceBadge source={e.decision_source} /></>}
                    </li>
                  ))}
                </ol>
              </details>
            </li>
          );
        })}
      </ul>
    </>
  );
}

function Conflicts({ run, ds }: { run: RunSnapshot; ds: Dataset }) {
  const txt = t.monitor.conflicts;
  const over = TERMINAL.includes(run.status);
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
export function Timeline({ events, ds }: { events: RunEvent[]; ds: Dataset }) {
  const [actor, setActor] = useState('');
  const [kind, setKind] = useState('main');
  const [cs, setCs] = useState('');
  const [tone, setTone] = useState('');
  const [iter, setIter] = useState('');
  const [q, setQ] = useState('');
  const [auto, setAuto] = useState(true);
  const [atBottom, setAtBottom] = useState(true);
  const [limit, setLimit] = useState(PAGE);
  const box = useRef<HTMLOListElement>(null);
  const txt = t.monitor.timeline;

  const actors = useMemo(() => [...new Set(events.map(e => e.actor_id).filter(Boolean))] as string[], [events]);
  const cases = useMemo(() => [...new Set(events.map(e => e.case_id).filter(Boolean))] as string[], [events]);
  const iterations = useMemo(() => {
    const set = new Set<number>();
    let hasMissing = false;
    for (const e of events) {
      if (typeof e.iteration === 'number') set.add(e.iteration);
      else hasMissing = true;
    }
    return { values: [...set].sort((a, b) => a - b), hasMissing };
  }, [events]);

  const needle = q.trim().toLocaleLowerCase(t.common.lang);
  const shown = useMemo(() => {
    return events.filter(e => {
      const k = kindOf(e);
      if (actor && e.actor_id !== actor) return false;
      if (kind !== 'all' && (kind === 'main' ? k === 'agent' : k !== kind)) return false;
      if (cs && e.case_id !== cs) return false;
      if (tone && toneOf(e) !== tone) return false;
      if (iter === '__none__' && e.iteration != null) return false;
      if (iter && iter !== '__none__' && String(e.iteration ?? '') !== iter) return false;
      if (needle) {
        const d = describe(e, ds);
        const hay = `${e.type} ${e.seq} ${e.actor_id ?? ''} ${e.case_id ?? ''} ${d.text} ${d.result}`.toLocaleLowerCase(t.common.lang);
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [events, actor, kind, cs, tone, iter, needle, ds]);

  // Reset pagination when filters change.
  useEffect(() => {
    setLimit(PAGE);
  }, [actor, kind, cs, tone, iter, needle]);

  const page = shown.slice(-limit);
  const newestSeq = page[page.length - 1]?.seq;

  // M09.1: Only auto-scroll if auto is enabled AND the user is currently following the bottom!
  useEffect(() => {
    if (auto && atBottom && box.current) {
      box.current.scrollTop = box.current.scrollHeight;
    }
  }, [auto, atBottom, newestSeq]);

  const handleScroll = () => {
    const el = box.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= 24;
    if (nearBottom !== atBottom) setAtBottom(nearBottom);
  };

  const jumpToBottom = () => {
    if (box.current) {
      box.current.scrollTop = box.current.scrollHeight;
    }
    setAtBottom(true);
  };

  const hasFilters = !!actor || kind !== 'main' || !!cs || !!tone || !!iter || !!needle;
  const resetFilters = () => {
    setActor('');
    setKind('main');
    setCs('');
    setTone('');
    setIter('');
    setQ('');
  };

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
        <div className="field">
          <label htmlFor="tl-iter">{txt.iteration}</label>
          <select id="tl-iter" value={iter} onChange={e => setIter(e.target.value)}>
            <option value="">{txt.allIterations}</option>
            {iterations.values.map(n => <option key={n} value={String(n)}>Iterace {n}</option>)}
            {iterations.hasMissing && <option value="__none__">{txt.iterationMissing}</option>}
          </select>
        </div>
        <div className="field grow">
          <label htmlFor="tl-q">{txt.search}</label>
          <input id="tl-q" type="search" value={q} onChange={e => setQ(e.target.value)} autoComplete="off" spellCheck={false} />
        </div>
      </div>

      <div className="toolbar">
        <label className="check">
          <input type="checkbox" checked={auto} onChange={e => { setAuto(e.target.checked); if (e.target.checked) jumpToBottom(); }} /> {txt.autoScroll}
        </label>
        {auto && !atBottom && (
          <button type="button" className="btn" onClick={jumpToBottom}>
            <ArrowDown size={14} aria-hidden /> {txt.returnToBottom}
          </button>
        )}
        {hasFilters && (
          <button type="button" className="btn" onClick={resetFilters}>
            {txt.resetFilters}
          </button>
        )}
        <span className="toolbar-stat small muted">
          Zobrazeno {page.length} / {shown.length} (celkem {events.length})
        </span>
      </div>

      {auto && !atBottom && <p className="help" role="status">{txt.autoScrollPaused}</p>}

      {shown.length > page.length && (
        <button type="button" className="btn" onClick={() => { if (shown.length - page.length <= PAGE) box.current?.focus({ preventScroll: true }); setLimit(limit + PAGE); }}>
          {txt.showOlder(shown.length - page.length)}
        </button>
      )}
      {page.length === 0 ? (
        <p className="empty">{events.length ? txt.noMatch : txt.noEvents}</p>
      ) : (
        <ol className="timeline" ref={box} tabIndex={0} aria-label={txt.label} onScroll={handleScroll}>
          {page.map(e => {
            const d = describe(e, ds);
            return (
              <li key={e.seq}>
                <details>
                  <summary>
                    {fmtTime(e.timestamp) && <span className="mono">{fmtTime(e.timestamp)}</span>}
                    <strong>{actorName(e.actor_id)}</strong>
                    <span className="tl-text">{d.text}</span>
                    {d.result && <Badge tone={toneOf(e)}>{d.result}</Badge>}
                    {e.decision_source && <SourceBadge source={e.decision_source} />}
                    {e.iteration != null && <Badge tone="neutral">iter {e.iteration}</Badge>}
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

let lastTab = 'schedule';

export function MonitorScreen() {
  const s = useStore();
  const run = s.run!;
  const ds = s.runDataset!;
  const [tab, setTab] = useState(lastTab);
  const [confirmStop, setConfirmStop] = useState(false);
  const [stopSent, setStopSent] = useState(false);
  const [commandBusy, setCommandBusy] = useState(false);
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
  const canStop = !!s.caps?.commands.stop && !terminal && !stopPending && s.connection === 'online' && (run.mock || run.runtimeStatus === 'RUNNING');
  const { tone, Icon } = STATUS_UI[run.status] ?? { tone: 'neutral' as Tone, Icon: Hourglass };

  const asked = useRef(false);
  useEffect(() => {
    if (confirmStop) keepRef.current?.focus();
    else if (asked.current) (stopRef.current && !stopRef.current.disabled ? stopRef.current : actionsRef.current)?.focus();
    asked.current = confirmStop;
  }, [confirmStop]);

  const control = async (action: 'PAUSE' | 'RESUME') => {
    setCommandBusy(true);
    setError(null);
    try { await live.command(run.run_id, action, newId('cmd')); }
    catch (problem) { setError(errorText(problem)); }
    finally { setCommandBusy(false); }
  };

  const stop = async () => {
    setConfirmStop(false);
    if (!canStop) return;
    setError(null);
    setStopSent(true);
    try {
      if (!(await stopRun(stopId.current)).accepted) throw new Error(t.monitor.run.stopRefused);
    } catch (e) {
      setError(errorText(e));
      setStopSent(false);
    }
  };

  const assignedNow = assignedCount(ds, run.board);
  const deferredCount = run.deferred_events?.length ?? 0;
  const activeTotal = ds.events.length - deferredCount;
  const unresolvedCount = Math.max(0, activeTotal - assignedNow);
  const lastChanceCommitted = s.events.filter(e => e.type === 'LAST_CHANCE_SEARCH' && e.payload?.status === 'COMMITTED');
  const lastChanceNewlyAssigned = lastChanceCommitted.reduce((sum, e) => sum + (Number(e.payload?.newly_assigned) || 0), 0);
  const lastChancePrefDevs = lastChanceCommitted.reduce((sum, e) => sum + (Array.isArray(e.payload?.preference_deviations?.outside_teacher_preferred) ? e.payload.preference_deviations.outside_teacher_preferred.length : 0), 0);
  const llmLiveCalls = s.events.filter(e => e.payload?.backend_source === 'MODEL' && e.payload?.status === 'ACCEPTED').length;
  const metricItems: [string, React.ReactNode][] = [
    [t.monitor.metrics.assigned, <span className="num">{assignedNow}/{activeTotal}{deferredCount > 0 ? ` (původně ${ds.events.length})` : ''}</span>],
    ...(unresolvedCount > 0 ? [['Zbývá naplánovat', <span className="num">{unresolvedCount}</span>] as [string, React.ReactNode]] : []),
    ...(deferredCount > 0 ? [['Vynechané (ruční dořešení)', <span className="num">{deferredCount}</span>] as [string, React.ReactNode]] : []),
    [t.monitor.metrics.openCases, <span className="num">{open.length}{byType.length ? ` (${byType.map(([type, count]) => `${label('caseType', type).toLocaleLowerCase(t.common.lang)} ${count}`).join(', ')})` : ''}</span>],
    ...(m.solver_ops != null ? [[t.monitor.metrics.solverOps, <span className="num">{m.solver_ops}</span>] as [string, React.ReactNode]] : []),
    ...((m.llm_calls != null || llmLiveCalls > 0) ? [[t.monitor.metrics.llmCalls, <span className="num">{m.llm_calls ?? llmLiveCalls}</span>] as [string, React.ReactNode]] : []),
    ...(lastChanceNewlyAssigned > 0 ? [['Automatické náhradní umístění', <span className="num">{lastChanceNewlyAssigned}{lastChancePrefDevs > 0 ? ` (${lastChancePrefDevs} mimo preference)` : ''}</span>] as [string, React.ReactNode]] : []),
    ...(m.offers != null ? [[t.monitor.metrics.offers, <span className="num">{m.offers}</span>] as [string, React.ReactNode]] : []),
    ...(m.vetoes != null ? [[t.monitor.metrics.vetoes, <span className="num">{m.vetoes}</span>] as [string, React.ReactNode]] : []),
    ...(m.agreements != null ? [[t.monitor.metrics.agreements, <span className="num">{m.agreements}</span>] as [string, React.ReactNode]] : []),
    ...(m.llm_tokens != null ? [[t.monitor.metrics.tokens, <span className="num">{m.llm_tokens}</span>] as [string, React.ReactNode]] : []),
    ...(m.llm_latency_ms != null ? [[t.monitor.metrics.latency, t.monitor.metrics.milliseconds(m.llm_latency_ms)] as [string, React.ReactNode]] : []),
    ...(m.budget_remaining_s != null ? [[t.monitor.metrics.budgetRemaining, t.monitor.metrics.seconds(m.budget_remaining_s)] as [string, React.ReactNode]] : []),
  ];

  return (
    <div className="page">
      <h1 className="sr-only">{t.monitor.heading}</h1>
      <section className="runbar" aria-label={t.monitor.run.label}>
        <Dl
          items={[
            [t.monitor.run.status, <Badge tone={tone} icon={<Icon {...ICON} />}>{label('runStatus', run.status)}</Badge>],
            [t.monitor.run.dataset, ds.name],
            [t.monitor.run.phase, val(run.phase && label('phase', run.phase))],
            ...(run.started_at ? [[t.monitor.run.elapsed, <Elapsed run={run} />] as [string, React.ReactNode]] : []),
            ...(!run.mock && run.participation?.llm_consumed != null ? [['Rozhodnutí místního modelu', <span className="num">{run.participation.llm_consumed}</span>] as [string, React.ReactNode]] : []),
          ]}
        />
        <div className="actions" ref={actionsRef} tabIndex={-1} onKeyDown={e => e.key === 'Escape' && setConfirmStop(false)}>
          {run.status === 'WAITING_FOR_HUMAN' && open.length > 0 && (
            <a className="btn primary" href={`#/${caseRoute(open[0].case_id)}`}>
              <UserFocus size={16} aria-hidden /> Vyřešit konflikt
            </a>
          )}
          {terminal ? (
            <>
              <a className="btn primary" href={`#/result/${encodeURIComponent(run.run_id)}`}>{t.monitor.run.showResult} <ArrowRight size={16} aria-hidden /></a>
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
              {!run.mock && s.caps?.commands.pause && ['RUNNING', 'PAUSED'].includes(run.status) &&
                <button className="btn" disabled={commandBusy || s.connection !== 'online'} onClick={() => void control(run.status === 'PAUSED' ? 'RESUME' : 'PAUSE')}>
                  {run.status === 'PAUSED' ? 'Obnovit běh' : 'Pozastavit běh'}
                </button>}
              <button type="button" className="btn danger" ref={stopRef} disabled={!canStop} aria-describedby="stop-why" onClick={() => setConfirmStop(true)}>
                <Stop size={16} weight="fill" aria-hidden /> {t.monitor.run.stop}
              </button>
              {run.mock && s.connection === 'online' && (
                <button type="button" className="btn" onClick={() => simulateDisconnect()}>
                  <WifiSlash size={16} aria-hidden /> {t.monitor.run.simulateDisconnect}
                </button>
              )}
            </>
          )}
        </div>
      </section>

      <div aria-live="polite">
        {working && <div className="indeterminate" role="progressbar" aria-label={t.monitor.notices.working} />}
        {lastChanceNewlyAssigned > 0 && (
          <Notice tone="ok">
            Automatické hledání volných termínů umístilo <strong>{lastChanceNewlyAssigned}</strong> zbývajících událostí
            {lastChancePrefDevs > 0 ? ` (z toho ${lastChancePrefDevs} mimo měkké preference vyučujících)` : ''} při zachování všech tvrdých omezení.
          </Notice>
        )}
        {run.status === 'WAITING_FOR_HUMAN' && (
          <Notice tone="warn">
            {t.monitor.notices.waitingForHuman}
            {open.length > 0 && (
              <> <a href={`#/${caseRoute(open[0].case_id)}`}>Otevřít řešení konfliktu</a></>
            )}
          </Notice>
        )}
        {(run.status === 'FINISHED' || run.status === 'STOPPED' || run.status === 'FAILED' || run.status === 'TIMEOUT') && (
          <Notice tone={END_TONE[run.status]}>{t.monitor.notices.ended[run.status]}</Notice>
        )}
        {s.connection === 'reconnecting' && (
          <Notice tone="warn">
            {t.monitor.notices.reconnecting(s.reconnectAttempt, s.reconnectMax)}
          </Notice>
        )}
        {s.connection === 'stale' && (
          <Notice tone="danger">
            <p>{s.reconnectError ?? t.monitor.notices.stale}</p>
            <p className="notice-action">
              <button type="button" className="btn" onClick={() => void manualReconnect()}>
                <ArrowsClockwise size={16} aria-hidden /> {t.app.reconnectAction}
              </button>
            </p>
          </Notice>
        )}
        {error && <Notice tone="danger">{error}</Notice>}
      </div>

      <section className="metrics" aria-label={t.monitor.metrics.label}>
        <Dl items={metricItems} />
      </section>

      <div className="tabs" role="group" aria-label={t.monitor.tabsLabel}>
        {TABS.map(([id, text]) => <button key={id} type="button" className="btn" aria-pressed={tab === id} onClick={() => setTab((lastTab = id))}>{text}</button>)}
      </div>
      <div className="monitor" data-tab={tab}>
        <Panel title={t.monitor.panels.agents} className="p-agents"><Agents run={run} ds={ds} events={s.events} /></Panel>
        <Panel title={t.monitor.panels.schedule(run.board_revision)} className="p-schedule">
          <Schedule key={run.run_id} ds={ds} board={run.board} proposals={run.proposals} reference={run.reference} conflicts={run.conflicts} caseHref={id => `#/${caseRoute(id)}`} />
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
