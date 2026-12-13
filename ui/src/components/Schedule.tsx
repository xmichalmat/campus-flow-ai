// Weekly schedule (M04). Single shared component for existing schedule preview, live monitoring,
// standalone Timetable and Result screen. Strictly read-only: never mutates the committed board.
import { ArrowsLeftRight, ChatText, CheckCircle, Key, Lock, PencilSimpleLine, ShieldCheck, Sparkle, Warning, X } from '@phosphor-icons/react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import type { Assignment, ConflictCase, Dataset, Id, PlanEvent, Proposal } from '../api/types';
import { DAY, fmtMin, label, slotText, t } from '../i18n';
import {
  assignedCount,
  buildScheduleIndex,
  COMPACT_THRESHOLD,
  days,
  index,
  rows,
  sameSlot,
  slotKey,
  type ScheduleItem,
  type View,
} from './scheduleModel';
import { Badge, Dl, ICON, Notice, usePaged } from './ui';

interface Props {
  ds: Dataset;
  board: Record<Id, Assignment>;
  proposals?: Proposal[];
  reference?: Record<Id, Assignment> | null;
  conflicts?: ConflictCase[];
  caseHref?: (case_id: Id) => string; // link to the conflict detail, when available
  onCase?: (case_id: Id) => void; // or an in-page jump to it
  onFeedback?: (event_id: Id) => void;
  onProposeMove?: (event_id: Id) => void;
  onOpenAssistant?: (event_id: Id) => void;
  selectedEventId?: Id | null; // optional external jump-to-event selection
}

const VIEWS: [View, string][] = [
  ['all', t.schedule.views.all],
  ['group', t.schedule.views.group],
  ['student', t.schedule.views.student],
  ['agent', t.schedule.views.agent],
  ['teacher', t.schedule.views.teacher],
  ['room', t.schedule.views.room],
  ['building', t.schedule.views.building],
  ['course', t.schedule.views.course],
];

export function Schedule({
  ds,
  board,
  proposals = [],
  reference,
  conflicts = [],
  caseHref,
  onCase,
  onFeedback,
  onProposeMove,
  onOpenAssistant,
  selectedEventId,
}: Props) {
  const uid = useId();
  const ix = useMemo(() => index(ds), [ds]);
  const [view, setView] = useState<View>('all');
  const [entity, setEntity] = useState('');
  const [buildingId, setBuildingId] = useState('');
  const [teacherId, setTeacherId] = useState('');
  const [agentId, setAgentId] = useState('');
  const [conflictsOnly, setConflictsOnly] = useState(false);
  const [movedOnly, setMovedOnly] = useState(false);
  const [q, setQ] = useState('');
  const [sel, setSel] = useState<Id | null>(null);
  const [forceFull, setForceFull] = useState(false);
  const [expandedCells, setExpandedCells] = useState<Record<string, boolean>>({});
  const detailRef = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);

  const hasStudents = !!(ds.students && ds.students.length > 0);

  // Reset local selection/filters cleanly when the dataset snapshot changes (M01/M04).
  useEffect(() => {
    setSel(null);
    setExpandedCells({});
    setForceFull(false);
    if (!hasStudents && view === 'student') setView('all');
  }, [ds.snapshot_id, hasStudents]);

  // Allow external diff/link jumps to open a specific event detail.
  useEffect(() => {
    if (selectedEventId && ix.events.has(selectedEventId)) {
      setSel(selectedEventId);
    }
  }, [selectedEventId, ix.events]);

  useEffect(() => {
    if (sel) detailRef.current?.focus();
  }, [sel]);

  const pick = (id: Id, el: HTMLButtonElement) => {
    trigger.current = el;
    setSel(sel === id ? null : id);
  };
  const close = () => {
    setSel(null);
    (trigger.current?.isConnected ? trigger.current : gridRef.current)?.focus();
  };

  const options: [Id, string][] = useMemo(() => {
    switch (view) {
      case 'group':
        return ds.groups.map(g => [g.group_id, g.name]);
      case 'student':
        return (ds.students ?? []).map(st => [st.student_id, `${st.name} (${st.student_id})`]);
      case 'agent':
        return ds.agents.filter(x => x.role === 'planner').map(x => [x.agent_id, `${x.agent_id} ${x.topic}`]);
      case 'teacher':
        return ds.teachers.map(x => [x.teacher_id, x.name]);
      case 'room':
        return ds.rooms.map(r => [r.room_id, r.name]);
      case 'building':
        return ds.buildings.map(b => [b.building_id, b.name]);
      case 'course':
        return ds.courses.map(c => [c.course_id, `${c.name} (${c.course_id})`]);
      default:
        return [];
    }
  }, [ds, view]);

  const ent = options.some(o => o[0] === entity) ? entity : options[0]?.[0] ?? '';

  const indexed = useMemo(
    () =>
      buildScheduleIndex(
        ds,
        board,
        proposals,
        reference,
        conflicts,
        { view, entity: ent, buildingId, teacherId, agentId, conflictsOnly, movedOnly, query: q, lang: t.common.lang },
        ix,
      ),
    [ds, board, proposals, reference, conflicts, view, ent, buildingId, teacherId, agentId, conflictsOnly, movedOnly, q, ix],
  );

  const filterKey = `${ds.snapshot_id}|${view}|${ent}|${buildingId}|${teacherId}|${agentId}|${conflictsOnly}|${movedOnly}|${q}`;
  const [chips, moreChips] = usePaged(indexed.unassigned, 100, filterKey);

  const hasActiveFilters =
    view !== 'all' || !!buildingId || !!teacherId || !!agentId || conflictsOnly || movedOnly || !!q.trim();

  const resetFilters = () => {
    setView('all');
    setEntity('');
    setBuildingId('');
    setTeacherId('');
    setAgentId('');
    setConflictsOnly(false);
    setMovedOnly(false);
    setQ('');
    setExpandedCells({});
  };

  const compactActive = indexed.items.length > COMPACT_THRESHOLD && !forceFull;

  const title = (ev: PlanEvent) => {
    const c = ix.components.get(ev.component_id);
    return t.schedule.eventTitle(c?.name ?? ev.component_id, c?.activity ?? t.schedule.activityMissing, ix.sections.get(ev.section_id)?.name ?? ev.section_id);
  };

  const card = ({ key, ev, a, proposalBy }: ScheduleItem) => {
    const c = ix.components.get(ev.component_id);
    const p = ix.periods.get(a.period_id);
    const ref = reference?.[ev.event_id];
    const cs = indexed.openCasesByEvent.get(ev.event_id)?.[0];
    const prio = view === 'group' ? c?.memberships.find(m => m.group_id === ent)?.priority : null;
    const roomName = ix.rooms.get(a.room_id)?.name ?? a.room_id;
    const groupNames = ev.group_ids.map(gid => ix.groups.get(gid)?.name ?? gid).join(', ');
    return (
      <li key={key}>
        <button
          type="button"
          className={`ev ${proposalBy ? 'proposal' : 'committed'} ${cs ? 'conflict' : ''}`}
          aria-pressed={sel === ev.event_id}
          onClick={e => pick(ev.event_id, e.currentTarget)}
        >
          <strong>{c?.name ?? ev.component_id}</strong>
          <span>{c?.activity ? `${c.activity}, ` : ''}{t.schedule.card.section(ix.sections.get(ev.section_id)?.name ?? '')}</span>
          <span>{roomName}</span>
          <span>{ev.teacher_ids.map(id => ix.teachers.get(id)?.name ?? id).join(', ')}</span>
          {groupNames && <span className="muted">{groupNames}</span>}
          <span className="ev-meta">
            {p && <span className="mono">{fmtMin(p.start_minute)}-{fmtMin(p.end_minute)}</span>}
            <span>{t.schedule.card.ownedBy(c?.owner_agent_id ?? '')}</span>
            {prio && <span>{t.schedule.card.priority(prio)}</span>}
          </span>
          <span className="ev-flags">
            {proposalBy ? (
              <Badge tone="warn" icon={<PencilSimpleLine {...ICON} />}>{t.schedule.card.proposalBy(proposalBy)}</Badge>
            ) : (
              <Badge tone="ok" icon={<CheckCircle {...ICON} />}>{t.schedule.card.committed}</Badge>
            )}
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
  const dayList = useMemo(() => days(ds.calendar), [ds.calendar]);
  const gridRows = useMemo(() => rows(ds.calendar), [ds.calendar]);
  const totalAssigned = useMemo(() => assignedCount(ds, board), [ds, board]);
  const plannerAgents = useMemo(() => ds.agents.filter(x => x.role === 'planner'), [ds.agents]);

  return (
    <div className="schedule">
      <div className="toolbar">
        <div className="field">
          <label htmlFor={`${uid}-view`}>{t.schedule.viewLabel}</label>
          <select id={`${uid}-view`} value={view} onChange={e => setView(e.target.value as View)}>
            {VIEWS.map(([v, text]) => (
              <option key={v} value={v} disabled={v === 'student' && !hasStudents}>
                {v === 'student' && !hasStudents ? `${text} (nedostupné)` : text}
              </option>
            ))}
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
        <div className="field">
          <label htmlFor={`${uid}-bldg`}>{t.schedule.secondaryFilters.building}</label>
          <select id={`${uid}-bldg`} value={buildingId} onChange={e => setBuildingId(e.target.value)}>
            <option value="">{t.schedule.secondaryFilters.allOption}</option>
            {ds.buildings.map(b => <option key={b.building_id} value={b.building_id}>{b.name}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${uid}-tchr`}>{t.schedule.secondaryFilters.teacher}</label>
          <select id={`${uid}-tchr`} value={teacherId} onChange={e => setTeacherId(e.target.value)}>
            <option value="">{t.schedule.secondaryFilters.allOption}</option>
            {ds.teachers.map(tc => <option key={tc.teacher_id} value={tc.teacher_id}>{tc.name}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${uid}-ag`}>{t.schedule.secondaryFilters.agent}</label>
          <select id={`${uid}-ag`} value={agentId} onChange={e => setAgentId(e.target.value)}>
            <option value="">{t.schedule.secondaryFilters.allOption}</option>
            {plannerAgents.map(ag => <option key={ag.agent_id} value={ag.agent_id}>{ag.agent_id} {ag.topic}</option>)}
          </select>
        </div>
        <div className="field grow">
          <label htmlFor={`${uid}-q`}>{t.schedule.searchLabel}</label>
          <input id={`${uid}-q`} name="schedule-search" type="search" value={q} onChange={e => setQ(e.target.value)} autoComplete="off" spellCheck={false} />
        </div>
      </div>

      <div className="toolbar">
        {conflicts.length > 0 && (
          <label className="check">
            <input type="checkbox" checked={conflictsOnly} onChange={e => setConflictsOnly(e.target.checked)} /> {t.schedule.secondaryFilters.conflictsOnly}
          </label>
        )}
        {reference && (
          <label className="check">
            <input type="checkbox" checked={movedOnly} onChange={e => setMovedOnly(e.target.checked)} /> {t.schedule.secondaryFilters.movedOnly}
          </label>
        )}
        {hasActiveFilters && (
          <button type="button" className="btn" onClick={resetFilters}>
            {t.schedule.resetFilters}
          </button>
        )}
        <p className="toolbar-stat small muted">
          {t.schedule.shownCount(indexed.items.length, indexed.totalAvailableItems)} ·{' '}
          {t.schedule.assignedBefore} <strong className="num">{totalAssigned}/{ds.events.length}</strong> {t.schedule.assignedAfter}
        </p>
      </div>

      {!hasStudents && <p className="help">{t.schedule.studentUnavailable}</p>}

      {indexed.items.length > COMPACT_THRESHOLD && (
        <Notice tone="info">
          <p>{t.schedule.compactNotice(indexed.items.length, COMPACT_THRESHOLD)}</p>
          <p className="notice-action">
            <button type="button" className="btn" onClick={() => setForceFull(v => !v)}>
              {compactActive ? t.schedule.compactToggleFull : t.schedule.compactToggleCompact}
            </button>
          </p>
        </Notice>
      )}

      <div className="grid-scroll" ref={gridRef} tabIndex={0} role="group" aria-label={t.schedule.gridLabel}>
        <table className="grid" style={{ minWidth: 92 + dayList.reduce((w, d) => w + (indexed.busyDays.has(d) ? 132 : 72), 0) }}>
          <caption className="sr-only">{t.schedule.caption}</caption>
          <colgroup>
            <col style={{ width: 92 }} />
            {dayList.map(d => <col key={d} style={indexed.busyDays.has(d) ? undefined : { width: 72 }} />)}
          </colgroup>
          <thead>
            <tr>
              <th scope="col">{t.schedule.time}</th>
              {dayList.map(d => <th key={d} scope="col">{DAY[d] ?? t.schedule.dayFallback(d)}</th>)}
            </tr>
          </thead>
          <tbody>
            {gridRows.map(r =>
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
                    const sk = slotKey(d, r.period.period_id);
                    const cell = indexed.bySlot.get(sk) ?? [];
                    if (cell.length === 0) return <td key={d} />;
                    const cellExpanded = !!expandedCells[sk];
                    if (compactActive && !cellExpanded && cell.length > 2) {
                      const conflictInCell = cell.filter(it => indexed.openCasesByEvent.has(it.ev.event_id)).length;
                      return (
                        <td key={d}>
                          <button
                            type="button"
                            className="ev compact-group"
                            aria-expanded={false}
                            onClick={() => setExpandedCells(prev => ({ ...prev, [sk]: true }))}
                          >
                            <strong>{t.schedule.compactCellSummary(cell.length)}</strong>
                            {conflictInCell > 0 && <Badge tone="danger" icon={<Warning {...ICON} />}>konflikty: {conflictInCell}</Badge>}
                          </button>
                        </td>
                      );
                    }
                    return (
                      <td key={d}>
                        <ul className="cell">{cell.map(card)}</ul>
                      </td>
                    );
                  })}
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
      {indexed.items.length === 0 && <p className="empty">{t.schedule.emptyView}</p>}

      <h3>{t.schedule.unassignedHeading(indexed.unassigned.length)}</h3>
      {indexed.unassigned.length === 0 ? (
        <p className="muted">{t.schedule.noneInView}</p>
      ) : (
        <ul className="chips">
          {chips.map(ev => (
            <li key={ev.event_id}>
              <button type="button" className="chip" aria-pressed={sel === ev.event_id} onClick={e => pick(ev.event_id, e.currentTarget)}>
                <span className="mono">{ev.event_id}</span> {title(ev)}
                {indexed.proposalByEvent.has(ev.event_id) && <Badge tone="warn" icon={<PencilSimpleLine {...ICON} />}>{t.schedule.hasProposal}</Badge>}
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
        const building = room ? ix.buildings.get(room.building_id) : undefined;
        const owner = c ? ix.agents.get(c.owner_agent_id) : undefined;
        const props = proposals.flatMap(p => p.assignments.filter(x => x.event_id === selEv.event_id).map(x => `${p.agent_id}: ${slotText(x, ds)}`));
        const cases = indexed.openCasesByEvent.get(selEv.event_id) ?? [];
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
                ...(building ? ([[t.datasets.columns.building, building.name]] as [string, string][]) : []),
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
              {onProposeMove && (
                <button type="button" className="btn" onClick={() => onProposeMove(selEv.event_id)}>
                  <PencilSimpleLine size={16} aria-hidden /> {d.proposeMove}
                </button>
              )}
              {onOpenAssistant && (
                <button type="button" className="btn" onClick={() => onOpenAssistant(selEv.event_id)}>
                  <Sparkle size={16} aria-hidden /> {d.openAssistant}
                </button>
              )}
            </div>
          </div>
        );
      })()}
    </div>
  );
}
