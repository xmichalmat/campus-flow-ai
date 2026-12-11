import type { Assignment, Calendar, Dataset, Id, Period, PlanEvent } from '../api/types';

export type Row = { kind: 'period'; period: Period } | { kind: 'break'; start: number; minutes: number };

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

export type View = 'all' | 'group' | 'agent' | 'teacher' | 'room';

export function index(ds: Dataset) {
  const by = <T, K extends keyof T>(xs: T[], k: K) => new Map(xs.map(x => [x[k] as unknown as Id, x]));
  return {
    components: by(ds.components, 'component_id'),
    sections: by(ds.sections, 'section_id'),
    rooms: by(ds.rooms, 'room_id'),
    teachers: by(ds.teachers, 'teacher_id'),
    groups: by(ds.groups, 'group_id'),
    agents: by(ds.agents, 'agent_id'),
    events: by(ds.events, 'event_id'),
    buildings: by(ds.buildings, 'building_id'),
  };
}
export type Index = ReturnType<typeof index>;

// Does the event (optionally with the given assignment) belong to the selected view?
export function inView(ev: PlanEvent, a: Assignment | undefined, view: View, entity: Id, ix: Index): boolean {
  switch (view) {
    case 'group': return ev.group_ids.includes(entity);
    case 'agent': return ix.components.get(ev.component_id)?.owner_agent_id === entity;
    case 'teacher': return ev.teacher_ids.includes(entity);
    case 'room': return a ? a.room_id === entity : !!ix.sections.get(ev.section_id)?.allowed_room_ids.includes(entity);
    default: return true;
  }
}

// Global number of assigned events. A shared lecture has one event_id and is counted once.
export const assignedCount = (ds: Dataset, board: Record<Id, Assignment>) => ds.events.filter(e => board[e.event_id]).length;

export const sameSlot = (a: Assignment, b: Assignment) => a.day === b.day && a.period_id === b.period_id && a.room_id === b.room_id;
