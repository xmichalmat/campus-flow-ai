// Weekly schedule. The single shared component for the existing schedule preview, live monitoring and the result.
// Read-only: it shows the state from the backend and moves nothing.
import { ArrowsLeftRight, ChatText, CheckCircle, Key, Lock, PencilSimpleLine, ShieldCheck, Warning, X } from '@phosphor-icons/react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import type { Assignment, ConflictCase, Dataset, Id, PlanEvent, Proposal } from '../api/types';
import { DAY, fmtMin, label, slotText, t } from '../i18n';
import { assignedCount, days, index, inView, rows, sameSlot, type View } from './scheduleModel';
import { Badge, Dl, ICON, usePaged } from './ui';

interface Props {
  ds: Dataset;
  board: Record<Id, Assignment>;
  proposals?: Proposal[];
  reference?: Record<Id, Assignment> | null;
  conflicts?: ConflictCase[];
  caseHref?: (case_id: Id) => string; // link to the conflict detail, when available
  onCase?: (case_id: Id) => void; // or an in-page jump to it
  onFeedback?: (event_id: Id) => void;
}
interface Item { ev: PlanEvent; a: Assignment; proposalBy: Id | null }

const VIEWS: [View, string][] = [['all', t.schedule.views.all], ['group', t.schedule.views.group], ['agent', t.schedule.views.agent], ['teacher', t.schedule.views.teacher], ['room', t.schedule.views.room]];

export function Schedule({ ds, board, proposals = [], reference, conflicts = [], caseHref, onCase, onFeedback }: Props) {
  const uid = useId();
  const ix = useMemo(() => index(ds), [ds]);
  const [view, setView] = useState<View>('all');
  const [entity, setEntity] = useState('');
  const [q, setQ] = useState('');
  const [sel, setSel] = useState<Id | null>(null);
  const detailRef = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (sel) detailRef.current?.focus();
  }, [sel]);
  // Selecting the open event again closes its detail. Closing returns focus to where it was opened from.
  const pick = (id: Id, el: HTMLButtonElement) => {
    trigger.current = el;
    setSel(sel === id ? null : id);
  };
  const close = () => {
    setSel(null);
    (trigger.current?.isConnected ? trigger.current : gridRef.current)?.focus();
  };

  const options: [Id, string][] =
    view === 'group' ? ds.groups.map(g => [g.group_id, g.name])
    : view === 'agent' ? ds.agents.filter(x => x.role === 'planner').map(x => [x.agent_id, `${x.agent_id} ${x.topic}`])
    : view === 'teacher' ? ds.teachers.map(x => [x.teacher_id, x.name])
    : view === 'room' ? ds.rooms.map(r => [r.room_id, r.name])
    : [];
  const ent = options.some(o => o[0] === entity) ? entity : options[0]?.[0] ?? '';
  const needle = q.trim().toLocaleLowerCase(t.common.lang);
  const matches = (ev: PlanEvent) => {
    if (!needle) return true;
    const c = ix.components.get(ev.component_id);
    const s = ix.sections.get(ev.section_id);
    return `${c?.name} ${c?.activity ?? ''} ${s?.name} ${ev.event_id} ${ev.section_id}`.toLocaleLowerCase(t.common.lang).includes(needle);
  };
  const openCases = conflicts.filter(c => c.status !== 'RESOLVED');

  const items: Item[] = [];
  for (const ev of ds.events) {
    const a = board[ev.event_id];
    if (a && matches(ev) && inView(ev, a, view, ent, ix)) items.push({ ev, a, proposalBy: null });
  }
  for (const p of proposals)
    for (const a of p.assignments) {
      const ev = ix.events.get(a.event_id);
      if (ev && matches(ev) && inView(ev, a, view, ent, ix)) items.push({ ev, a, proposalBy: p.agent_id });
    }
  const unassigned = ds.events.filter(ev => !board[ev.event_id] && matches(ev) && inView(ev, undefined, view, ent, ix));
  const [chips, moreChips] = usePaged(unassigned); // a fresh run starts with every event unassigned
  const hasProposal = (id: Id) => proposals.some(p => p.assignments.some(a => a.event_id === id));
  const title = (ev: PlanEvent) => {
    const c = ix.components.get(ev.component_id);
    return t.schedule.eventTitle(c?.name ?? ev.component_id, c?.activity ?? t.schedule.activityMissing, ix.sections.get(ev.section_id)?.name ?? ev.section_id);
  };

  const card = ({ ev, a, proposalBy }: Item) => {
    const c = ix.components.get(ev.component_id);
    const p = ds.calendar.periods.find(x => x.period_id === a.period_id);
    const ref = reference?.[ev.event_id];
    const cs = openCases.find(x => x.event_ids.includes(ev.event_id));
    const prio = view === 'group' ? c?.memberships.find(m => m.group_id === ent)?.priority : null;
    return (
      <li key={`${ev.event_id}-${proposalBy ?? 'board'}`}>
        <button type="button" className={`ev ${proposalBy ? 'proposal' : 'committed'} ${cs ? 'conflict' : ''}`} aria-pressed={sel === ev.event_id} onClick={e => pick(ev.event_id, e.currentTarget)}>
          <strong>{c?.name ?? ev.component_id}</strong>
          <span>{c?.activity ? `${c.activity}, ` : ''}{t.schedule.card.section(ix.sections.get(ev.section_id)?.name ?? '')}</span>
          <span>{ix.rooms.get(a.room_id)?.name ?? a.room_id}</span>
          <span>{ev.teacher_ids.map(id => ix.teachers.get(id)?.name ?? id).join(', ')}</span>
          <span className="ev-meta">
            {p && <span className="mono">{fmtMin(p.start_minute)}-{fmtMin(p.end_minute)}</span>}
            <span>{t.schedule.card.ownedBy(c?.owner_agent_id ?? '')}</span>
            {prio && <span>{t.schedule.card.priority(prio)}</span>}
          </span>
          <span className="ev-flags">
            {proposalBy
              ? <Badge tone="warn" icon={<PencilSimpleLine {...ICON} />}>{t.schedule.card.proposalBy(proposalBy)}</Badge>
              : <Badge tone="ok" icon={<CheckCircle {...ICON} />}>{t.schedule.card.committed}</Badge>}
            {cs && <Badge tone="danger" icon={<Warning {...ICON} />}>{t.schedule.card.conflict}</Badge>}
            {a.locked && <Badge icon={<Lock {...ICON} />}>{t.schedule.card.hardLock}</Badge>}
            {a.protected && <Badge icon={<ShieldCheck {...ICON} />}>{t.schedule.card.internalProtection}</Badge>}
            {a.move_permit_agent_id && <Badge tone="warn" icon={<Key {...ICON} />}>{t.schedule.card.movePermit(a.move_permit_agent_id)}</Badge>}
            {!proposalBy && ref && !sameSlot(ref, a) && <Badge tone="info" icon={<ArrowsLeftRight {...ICON} />}>{t.schedule.card.moved}</Badge>}
          </span>
        </button>
      </li>
    );
  };

  const selEv = sel ? ix.events.get(sel) : undefined;
  const dayList = days(ds.calendar);
  const busy = new Set(items.map(it => it.a.day)); // days without events get a narrower column

  return (
    <div className="schedule">
      <div className="toolbar">
        <div className="field">
          <label htmlFor={`${uid}-view`}>{t.schedule.viewLabel}</label>
          <select id={`${uid}-view`} value={view} onChange={e => setView(e.target.value as View)}>
            {VIEWS.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
          </select>
        </div>
        {options.length > 0 && (
          <div className="field">
            <label htmlFor={`${uid}-ent`}>{VIEWS.find(v => v[0] === view)?.[1]}</label>
            <select id={`${uid}-ent`} value={ent} onChange={e => setEntity(e.target.value)}>
              {options.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
            </select>
          </div>
        )}
        <div className="field grow">
          <label htmlFor={`${uid}-q`}>{t.schedule.searchLabel}</label>
          <input id={`${uid}-q`} name="schedule-search" type="search" value={q} onChange={e => setQ(e.target.value)} autoComplete="off" spellCheck={false} />
        </div>
        <p className="toolbar-stat">
          {t.schedule.assignedBefore} <strong className="num">{assignedCount(ds, board)}/{ds.events.length}</strong> {t.schedule.assignedAfter}
        </p>
      </div>

      <div className="grid-scroll" ref={gridRef} tabIndex={0} role="group" aria-label={t.schedule.gridLabel}>
        <table className="grid" style={{ minWidth: 92 + dayList.reduce((w, d) => w + (busy.has(d) ? 132 : 72), 0) }}>
          <caption className="sr-only">{t.schedule.caption}</caption>
          <colgroup>
            <col style={{ width: 92 }} />
            {dayList.map(d => <col key={d} style={busy.has(d) ? undefined : { width: 72 }} />)}
          </colgroup>
          <thead>
            <tr>
              <th scope="col">{t.schedule.time}</th>
              {dayList.map(d => <th key={d} scope="col">{DAY[d] ?? t.schedule.dayFallback(d)}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows(ds.calendar).map(r =>
              r.kind === 'break' ? (
                <tr key={`b${r.start}`} className="break">
                  <td colSpan={dayList.length + 1}>{t.schedule.breakRow(r.minutes)}</td>
                </tr>
              ) : (
                <tr key={r.period.period_id}>
                  <th scope="row">
                    <span className="mono">{fmtMin(r.period.start_minute)}-{fmtMin(r.period.end_minute)}</span>
                    <span className="period-id">{t.common.period(r.period.period_id)}</span>
                  </th>
                  {dayList.map(d => {
                    const cell = items.filter(it => it.a.day === d && it.a.period_id === r.period.period_id);
                    return <td key={d}>{cell.length > 0 && <ul className="cell">{cell.map(card)}</ul>}</td>;
                  })}
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
      {items.length === 0 && <p className="empty">{t.schedule.emptyView}</p>}

      <h3>{t.schedule.unassignedHeading(unassigned.length)}</h3>
      {unassigned.length === 0 ? (
        <p className="muted">{t.schedule.noneInView}</p>
      ) : (
        <ul className="chips">
          {chips.map(ev => (
            <li key={ev.event_id}>
              <button type="button" className="chip" aria-pressed={sel === ev.event_id} onClick={e => pick(ev.event_id, e.currentTarget)}>
                <span className="mono">{ev.event_id}</span> {title(ev)}
                {hasProposal(ev.event_id) && <Badge tone="warn" icon={<PencilSimpleLine {...ICON} />}>{t.schedule.hasProposal}</Badge>}
              </button>
            </li>
          ))}
          {moreChips && <li>{moreChips}</li>}
        </ul>
      )}

      {selEv && (() => {
        const c = ix.components.get(selEv.component_id);
        const s = ix.sections.get(selEv.section_id);
        const a = board[selEv.event_id];
        const ref = reference?.[selEv.event_id];
        const room = a ? ix.rooms.get(a.room_id) : undefined;
        const owner = c ? ix.agents.get(c.owner_agent_id) : undefined;
        const props = proposals.flatMap(p => p.assignments.filter(x => x.event_id === selEv.event_id).map(x => `${p.agent_id}: ${slotText(x, ds)}`));
        const cases = openCases.filter(x => x.event_ids.includes(selEv.event_id));
        const d = t.schedule.detail;
        return (
          <div className="detail" ref={detailRef} tabIndex={-1} role="group" aria-label={t.schedule.detail.label(selEv.event_id)} onKeyDown={e => e.key === 'Escape' && close()}>
            <header className="panel-head">
              <h3><span className="mono">{selEv.event_id}</span> {title(selEv)}</h3>
              <button type="button" className="btn icon" aria-label={t.schedule.detail.close} onClick={close}><X size={16} aria-hidden /></button>
            </header>
            <Dl
              items={[
                [d.committedAssignment, a ? (a.locked ? d.lockedSlot(slotText(a, ds)) : slotText(a, ds)) : d.unassigned],
                ...(a?.protected ? ([[d.protection, a.move_permit_agent_id ? d.protectedWithPermit(a.move_permit_agent_id) : d.protectedNoPermit]] as [string, string][]) : []),
                ...(ref ? ([[d.referenceState, slotText(ref, ds)]] as [string, string][]) : []),
                [d.agentProposals, props.length ? props.join('; ') : d.noProposals],
                [d.owner, owner ? `${owner.agent_id}, ${owner.topic}` : c?.owner_agent_id],
                [d.teacher, selEv.teacher_ids.map(id => ix.teachers.get(id)?.name ?? id).join(', ')],
                [d.enrolledStudents, <span className="num">{s?.enrolled}{room ? d.ofCapacity(room.capacity, room.name) : ''}</span>],
                [d.allowedRooms, s?.allowed_room_ids.length ? s.allowed_room_ids.map(r => ix.rooms.get(r)?.name ?? r).join(', ') : d.noRestriction],
                [d.groupMemberships, (
                  <ul className="plain">
                    {c?.memberships.map(m => <li key={m.group_id}>{ix.groups.get(m.group_id)?.name ?? m.group_id}: {label('priority', m.priority)}</li>)}
                  </ul>
                )],
              ]}
            />
            <div className="actions">
              {cases.map(x =>
                caseHref ? (
                  <a key={x.case_id} className="btn" href={caseHref(x.case_id)}>
                    <Warning size={16} aria-hidden /> {d.conflictDetail(x.case_id)}
                  </a>
                ) : onCase ? (
                  <button key={x.case_id} type="button" className="btn" onClick={() => onCase(x.case_id)}>
                    <Warning size={16} aria-hidden /> {d.violationDetail(label('caseType', x.type), x.rule)}
                  </button>
                ) : (
                  <Badge key={x.case_id} tone="danger" icon={<Warning {...ICON} />}>{d.caseRule(label('caseType', x.type), x.rule)}</Badge>
                ),
              )}
              {onFeedback && (
                <button type="button" className="btn" onClick={() => onFeedback(selEv.event_id)}>
                  <ChatText size={16} aria-hidden /> {d.createFeedback}
                </button>
              )}
            </div>
          </div>
        );
      })()}
    </div>
  );
}
