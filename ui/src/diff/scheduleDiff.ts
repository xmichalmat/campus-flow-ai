// Pure schedule diff engine (M03). Compares committed board assignments against a compatible
// reference schedule by stable event_id (day, period_id, room_id). Shared events are counted once.

import type { Assignment, Dataset, Id } from '../api/types';

export type DiffCategory = 'unchanged' | 'moved' | 'newly_assigned' | 'unassigned' | 'still_unassigned';

export interface DiffEntry {
  event_id: Id;
  category: DiffCategory;
  from: Assignment | null;
  to: Assignment | null;
  timeChanged: boolean;
  roomChanged: boolean;
}

export interface DiffCounts {
  unchanged: number;
  moved: number;
  newly_assigned: number;
  unassigned: number;
  still_unassigned: number;
  totalChanged: number;
  totalEvents: number;
}

export type ScheduleDiffResult =
  | {
      available: true;
      referenceLabel: string;
      entries: DiffEntry[];
      changedEntries: DiffEntry[];
      counts: DiffCounts;
      unknownBoardEventIds: Id[];
      unknownReferenceEventIds: Id[];
    }
  | {
      available: false;
      reason: 'NO_REFERENCE' | 'INCOMPATIBLE_SNAPSHOT';
      message: string;
    };

export interface DiffMeta {
  referenceLabel?: string;
  referenceSnapshotId?: Id | null;
  referenceDatasetId?: string | null;
}

export function computeScheduleDiff(
  ds: Dataset,
  board: Record<Id, Assignment>,
  reference: Record<Id, Assignment> | null | undefined,
  meta: DiffMeta = {},
): ScheduleDiffResult {
  if (!reference) {
    return {
      available: false,
      reason: 'NO_REFERENCE',
      message: 'K tomuto běhu není k dispozici referenční rozvrh (např. režim Nový rozvrh bez výchozího rozvrhu). Počet změn nelze určit.',
    };
  }

  if (meta.referenceSnapshotId && meta.referenceSnapshotId !== ds.snapshot_id) {
    return {
      available: false,
      reason: 'INCOMPATIBLE_SNAPSHOT',
      message: `Porovnání není možné: referenční rozvrh pochází z jiného snímku dat (${meta.referenceSnapshotId} vs. ${ds.snapshot_id}).`,
    };
  }

  if (meta.referenceDatasetId && meta.referenceDatasetId !== ds.dataset_id) {
    return {
      available: false,
      reason: 'INCOMPATIBLE_SNAPSHOT',
      message: `Porovnání není možné: referenční rozvrh patří k jinému datasetu (${meta.referenceDatasetId} vs. ${ds.dataset_id}).`,
    };
  }

  const knownIds = new Set<Id>();
  const entries: DiffEntry[] = [];
  const counts: DiffCounts = {
    unchanged: 0,
    moved: 0,
    newly_assigned: 0,
    unassigned: 0,
    still_unassigned: 0,
    totalChanged: 0,
    totalEvents: 0,
  };

  for (const ev of ds.events) {
    if (knownIds.has(ev.event_id)) continue; // Shared event counted once.
    knownIds.add(ev.event_id);
    counts.totalEvents += 1;

    const from = reference[ev.event_id] ?? null;
    const to = board[ev.event_id] ?? null;

    if (!from && !to) {
      counts.still_unassigned += 1;
      entries.push({ event_id: ev.event_id, category: 'still_unassigned', from: null, to: null, timeChanged: false, roomChanged: false });
      continue;
    }
    if (!from && to) {
      counts.newly_assigned += 1;
      counts.totalChanged += 1;
      entries.push({ event_id: ev.event_id, category: 'newly_assigned', from: null, to, timeChanged: true, roomChanged: true });
      continue;
    }
    if (from && !to) {
      counts.unassigned += 1;
      counts.totalChanged += 1;
      entries.push({ event_id: ev.event_id, category: 'unassigned', from, to: null, timeChanged: true, roomChanged: true });
      continue;
    }

    const timeChanged = from!.day !== to!.day || from!.period_id !== to!.period_id;
    const roomChanged = from!.room_id !== to!.room_id;
    if (timeChanged || roomChanged) {
      // Changing both time and room on one event counts as ONE moved event.
      counts.moved += 1;
      counts.totalChanged += 1;
      entries.push({ event_id: ev.event_id, category: 'moved', from, to, timeChanged, roomChanged });
    } else {
      counts.unchanged += 1;
      entries.push({ event_id: ev.event_id, category: 'unchanged', from, to, timeChanged: false, roomChanged: false });
    }
  }

  const unknownBoardEventIds = Object.keys(board).filter(id => !knownIds.has(id));
  const unknownReferenceEventIds = Object.keys(reference).filter(id => !knownIds.has(id));
  const changedEntries = entries.filter(e => e.category !== 'unchanged' && e.category !== 'still_unassigned');

  return {
    available: true,
    referenceLabel: meta.referenceLabel ?? 'Referenční rozvrh',
    entries,
    changedEntries,
    counts,
    unknownBoardEventIds,
    unknownReferenceEventIds,
  };
}
