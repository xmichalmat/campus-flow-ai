import type { Assignment, Calendar, ConflictCase, Dataset, Id, Period, PlanEvent, Proposal } from '../api/types';

export type Row = { kind: 'period'; period: Period } | { kind: 'break'; start: number; minutes: number };

// Above this visible item count, Schedule switches to compact per-cell grouping by default
// so large university datasets (>=2000 events) keep bounded DOM size without hiding data.
export const COMPACT_THRESHOLD = 150;

// Grid rows in chronological order by start_minute (not by period ID), including breaks.
export function rows(cal: Calendar): Row[] {
  const ps = [...cal.periods].sort((a, b) => a.start_minute - b.start_minute);
  const out: Row[] = [];
  ps.forEach((p, i) => {
    const prev = ps[i - 1];
    if (prev && p.start_minute > prev.end_minute) out.push({ kind: 'break', start: prev.end_minute, minutes: p.start_minute - prev.end_minute });
    out.push({ kind: 'period', period: p });
  });
  return out;
}

export const days = (cal: Calendar) => [...new Set(cal.days)].sort((a, b) => a - b);

export type View = 'all' | 'group' | 'student' | 'agent' | 'teacher' | 'room' | 'building' | 'course';

export function index(ds: Dataset) {
  const by = <T, K extends keyof T>(xs: T[], k: K) => new Map(xs.map(x => [x[k] as unknown as Id, x]));
  const eventsByComponent = new Map<Id, PlanEvent[]>();
  for (const ev of ds.events) {
    const list = eventsByComponent.get(ev.component_id);
    if (list) list.push(ev);
    else eventsByComponent.set(ev.component_id, [ev]);
  }
  const sectionsByComponent = new Map<Id, Dataset['sections']>();
  for (const sec of ds.sections) {
    const list = sectionsByComponent.get(sec.component_id);
    if (list) list.push(sec);
    else sectionsByComponent.set(sec.component_id, [sec]);
  }
  const periods = new Map(ds.calendar.periods.map(p => [p.period_id, p]));
  return {
    courses: by(ds.courses, 'course_id'),
    components: by(ds.components, 'component_id'),
    sections: by(ds.sections, 'section_id'),
    rooms: by(ds.rooms, 'room_id'),
    teachers: by(ds.teachers, 'teacher_id'),
    groups: by(ds.groups, 'group_id'),
    students: by(ds.students ?? [], 'student_id'),
    agents: by(ds.agents, 'agent_id'),
    events: by(ds.events, 'event_id'),
    buildings: by(ds.buildings, 'building_id'),
    periods,
    eventsByComponent,
    sectionsByComponent,
  };
}
export type Index = ReturnType<typeof index>;

// Does the event (optionally with the given assignment) belong to the selected view?
export function inView(ev: PlanEvent, a: Assignment | undefined, view: View, entity: Id, ix: Index): boolean {
  switch (view) {
    case 'group':
      return ev.group_ids.includes(entity);
    case 'student': {
      const st = ix.students.get(entity);
      return !!st && st.section_ids.includes(ev.section_id);
    }
    case 'agent':
      return ix.components.get(ev.component_id)?.owner_agent_id === entity;
    case 'teacher':
      return ev.teacher_ids.includes(entity);
    case 'room':
      return a ? a.room_id === entity : !!ix.sections.get(ev.section_id)?.allowed_room_ids.includes(entity);
    case 'building': {
      if (a) return ix.rooms.get(a.room_id)?.building_id === entity;
      const allowed = ix.sections.get(ev.section_id)?.allowed_room_ids ?? [];
      return allowed.some(rid => ix.rooms.get(rid)?.building_id === entity);
    }
    case 'course':
      return ix.components.get(ev.component_id)?.course_id === entity;
    default:
      return true;
  }
}

export interface ScheduleFilters {
  view: View;
  entity: Id;
  buildingId: Id;
  teacherId: Id;
  agentId: Id;
  conflictsOnly: boolean;
  movedOnly: boolean;
  query: string;
  lang?: string;
}

export interface ScheduleItem {
  key: string;
  ev: PlanEvent;
  a: Assignment;
  proposalId: Id | null;
  proposalBy: Id | null;
}

export interface ScheduleIndexedView {
  items: ScheduleItem[];
  totalAvailableItems: number;
  unassigned: PlanEvent[];
  bySlot: Map<string, ScheduleItem[]>;
  busyDays: Set<number>;
  openCasesByEvent: Map<Id, ConflictCase[]>;
  proposalByEvent: Set<Id>;
}

export const slotKey = (day: number, periodId: number) => `${day}/${periodId}`;

// Global number of assigned events. A shared lecture has one event_id and is counted once.
export const assignedCount = (ds: Dataset, board: Record<Id, Assignment>) => {
  const seen = new Set<Id>();
  let count = 0;
  for (const e of ds.events) {
    if (seen.has(e.event_id)) continue;
    seen.add(e.event_id);
    if (board[e.event_id]) count += 1;
  }
  return count;
};

export const sameSlot = (a: Assignment, b: Assignment) => a.day === b.day && a.period_id === b.period_id && a.room_id === b.room_id;

/**
 * Pure O(E) filter & slot-index builder for Schedule.
 * Supports intersection of primary view + secondary filters + full-field text search,
 * guarantees unique keys across multiple proposals of the same agent/event, and avoids
 * scanning all items per grid cell.
 */
export function buildScheduleIndex(
  ds: Dataset,
  board: Record<Id, Assignment>,
  proposals: Proposal[],
  reference: Record<Id, Assignment> | null | undefined,
  conflicts: ConflictCase[],
  filters: ScheduleFilters,
  ix: Index,
): ScheduleIndexedView {
  const lang = filters.lang ?? 'cs';
  const needle = filters.query.trim().toLocaleLowerCase(lang);

  const openCasesByEvent = new Map<Id, ConflictCase[]>();
  for (const c of conflicts) {
    if (c.status === 'RESOLVED') continue;
    for (const evId of c.event_ids) {
      const list = openCasesByEvent.get(evId);
      if (list) list.push(c);
      else openCasesByEvent.set(evId, [c]);
    }
  }

  const proposalByEvent = new Set<Id>();
  for (const p of proposals) {
    for (const a of p.assignments) proposalByEvent.add(a.event_id);
  }

  const matchesSearch = (ev: PlanEvent, a: Assignment | undefined): boolean => {
    if (!needle) return true;
    const c = ix.components.get(ev.component_id);
    const course = c ? ix.courses.get(c.course_id) : undefined;
    const s = ix.sections.get(ev.section_id);
    const room = a ? ix.rooms.get(a.room_id) : undefined;
    const building = room ? ix.buildings.get(room.building_id) : undefined;
    const owner = c ? ix.agents.get(c.owner_agent_id) : undefined;
    const teachers = ev.teacher_ids.map(id => `${id} ${ix.teachers.get(id)?.name ?? ''}`).join(' ');
    const groups = ev.group_ids.map(id => `${id} ${ix.groups.get(id)?.name ?? ''}`).join(' ');
    const hay = [
      ev.event_id,
      ev.section_id,
      ev.component_id,
      c?.course_id,
      course?.name,
      c?.name,
      c?.activity,
      s?.name,
      room?.room_id,
      room?.name,
      building?.building_id,
      building?.name,
      owner?.agent_id,
      owner?.topic,
      teachers,
      groups,
    ]
      .filter(Boolean)
      .join(' ')
      .toLocaleLowerCase(lang);
    return hay.includes(needle);
  };

  const matchesSecondary = (ev: PlanEvent, a: Assignment | undefined, isProposal: boolean): boolean => {
    if (filters.buildingId) {
      if (a) {
        if (ix.rooms.get(a.room_id)?.building_id !== filters.buildingId) return false;
      } else {
        const allowed = ix.sections.get(ev.section_id)?.allowed_room_ids ?? [];
        if (!allowed.some(rid => ix.rooms.get(rid)?.building_id === filters.buildingId)) return false;
      }
    }
    if (filters.teacherId && !ev.teacher_ids.includes(filters.teacherId)) return false;
    if (filters.agentId && ix.components.get(ev.component_id)?.owner_agent_id !== filters.agentId) return false;
    if (filters.conflictsOnly && !openCasesByEvent.has(ev.event_id)) return false;
    if (filters.movedOnly) {
      if (isProposal || !a || !reference) return false;
      const ref = reference[ev.event_id];
      if (!ref || sameSlot(ref, a)) return false;
    }
    return true;
  };

  const items: ScheduleItem[] = [];
  const unassigned: PlanEvent[] = [];
  let totalAvailableItems = 0;

  const seenEvents = new Set<Id>();
  for (const ev of ds.events) {
    if (seenEvents.has(ev.event_id)) continue;
    seenEvents.add(ev.event_id);
    const a = board[ev.event_id];
    if (a) {
      totalAvailableItems += 1;
      if (inView(ev, a, filters.view, filters.entity, ix) && matchesSecondary(ev, a, false) && matchesSearch(ev, a)) {
        items.push({ key: `board:${ev.event_id}`, ev, a, proposalId: null, proposalBy: null });
      }
    } else if (
      inView(ev, undefined, filters.view, filters.entity, ix) &&
      matchesSecondary(ev, undefined, false) &&
      matchesSearch(ev, undefined)
    ) {
      unassigned.push(ev);
    }
  }

  // Unique key per proposal entry even when the same agent submits multiple proposals for the same event.
  const seenProposalKeys = new Set<string>();
  for (const p of proposals) {
    for (const a of p.assignments) {
      const ev = ix.events.get(a.event_id);
      if (!ev) continue;
      totalAvailableItems += 1;
      const baseKey = `prop:${p.proposal_id || p.agent_id}:${ev.event_id}:${a.day}:${a.period_id}:${a.room_id}`;
      let uniqueKey = baseKey;
      let dup = 1;
      while (seenProposalKeys.has(uniqueKey)) {
        uniqueKey = `${baseKey}#${dup++}`;
      }
      seenProposalKeys.add(uniqueKey);
      if (inView(ev, a, filters.view, filters.entity, ix) && matchesSecondary(ev, a, true) && matchesSearch(ev, a)) {
        items.push({ key: uniqueKey, ev, a, proposalId: p.proposal_id, proposalBy: p.agent_id });
      }
    }
  }

  // Stable deterministic ordering inside cells: committed before proposals, then event_id.
  items.sort((x, y) => Number(!!x.proposalBy) - Number(!!y.proposalBy) || x.ev.event_id.localeCompare(y.ev.event_id, lang));

  const bySlot = new Map<string, ScheduleItem[]>();
  const busyDays = new Set<number>();
  for (const it of items) {
    busyDays.add(it.a.day);
    const k = slotKey(it.a.day, it.a.period_id);
    const list = bySlot.get(k);
    if (list) list.push(it);
    else bySlot.set(k, [it]);
  }

  return {
    items,
    totalAvailableItems,
    unassigned,
    bySlot,
    busyDays,
    openCasesByEvent,
    proposalByEvent,
  };
}
