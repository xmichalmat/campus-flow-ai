// Pure RFC-4180 CSV export for a committed schedule snapshot (M03).
// Always derives from the authoritative snapshot board (never UI filters), exports 1 row per unique
// committed physical event, includes UTF-8 BOM for Excel, and neutralizes CSV formula injection on
// untrusted text cells (even after leading whitespace/control chars) without mangling typed numbers.

import type { Assignment, Dataset, Id, Validation, Verdict } from '../api/types';

export const CSV_BOM = '\uFEFF';
export const CSV_MIME = 'text/csv;charset=utf-8';

const FORMULA_TRIGGER_RE = /^[\s\u0000-\u001f]*[=+\-@]|^[\t\r\n]/;

/**
 * Neutralizes spreadsheet formula injection on string cells while keeping typed finite numbers
 * untouched. Leading spaces/tabs/control chars before =, +, -, @ are still neutralized.
 */
export function sanitizeCsvCell(value: string | number | boolean | null | undefined): string {
  if (value == null) return '';
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : '';
  if (typeof value === 'boolean') return value ? 'true' : 'false';

  let text = String(value);
  if (FORMULA_TRIGGER_RE.test(text)) {
    text = `'${text}`;
  }
  if (/[",\r\n]/.test(text)) {
    return `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

const DAY_CODES = ['Po', 'Út', 'St', 'Čt', 'Pá', 'So', 'Ne'];

function fmtMin(m: number): string {
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`;
}

export interface CsvExportOptions {
  verdict: Verdict;
  validation: Validation;
  mock?: boolean;
}

export interface CsvExportResult {
  content: string;
  rowCount: number;
  isDraft: boolean;
  mimeType: string;
}

export function buildScheduleCsv(
  ds: Dataset,
  board: Record<Id, Assignment>,
  opts: CsvExportOptions,
): CsvExportResult {
  const isValidComplete =
    opts.verdict === 'VALID_COMPLETE' &&
    opts.validation.missing_event_ids.length === 0 &&
    opts.validation.hard_violations.length === 0 &&
    opts.validation.independent_replay === 'PASSED';
  const isDraft = !isValidComplete;
  const outputStatus = opts.mock
    ? isDraft
      ? 'DEMO_DRAFT'
      : 'DEMO_VALID_COMPLETE'
    : isDraft
      ? 'DRAFT'
      : 'VALID_COMPLETE';

  const compById = new Map(ds.components.map(c => [c.component_id, c]));
  const secById = new Map(ds.sections.map(s => [s.section_id, s]));
  const roomById = new Map(ds.rooms.map(r => [r.room_id, r]));
  const buildingById = new Map(ds.buildings.map(b => [b.building_id, b]));
  const teacherById = new Map(ds.teachers.map(t => [t.teacher_id, t]));
  const groupById = new Map(ds.groups.map(g => [g.group_id, g]));
  const periodById = new Map(ds.calendar.periods.map(p => [p.period_id, p]));

  const headers = [
    'event_id',
    'course_id',
    'component_id',
    'component_name',
    'activity',
    'section_id',
    'section_name',
    'enrolled',
    'day',
    'day_label',
    'period_id',
    'time_range',
    'room_id',
    'room_name',
    'building_id',
    'building_name',
    'room_capacity',
    'teacher_ids',
    'teacher_names',
    'group_ids',
    'group_names',
    'owner_agent_id',
    'locked',
    'protected',
    'export_status',
  ];

  const seen = new Set<Id>();
  const rows: string[] = [headers.map(sanitizeCsvCell).join(',')];
  let rowCount = 0;

  // Iterate over unique physical events in the dataset (1 physical event = 1 row if committed).
  for (const ev of ds.events) {
    if (seen.has(ev.event_id)) continue;
    seen.add(ev.event_id);
    const a = board[ev.event_id];
    if (!a) continue; // Unassigned/missing events are never given fabricated slots.

    const comp = compById.get(ev.component_id);
    const sec = secById.get(ev.section_id);
    const room = roomById.get(a.room_id);
    const building = room ? buildingById.get(room.building_id) : undefined;
    const period = periodById.get(a.period_id);

    const cells: (string | number | boolean | null | undefined)[] = [
      ev.event_id,
      comp?.course_id ?? '',
      ev.component_id,
      comp?.name ?? '',
      comp?.activity ?? '',
      ev.section_id,
      sec?.name ?? '',
      sec?.enrolled ?? null,
      a.day,
      DAY_CODES[a.day] ?? `Den ${a.day}`,
      a.period_id,
      period ? `${fmtMin(period.start_minute)}-${fmtMin(period.end_minute)}` : '',
      a.room_id,
      room?.name ?? '',
      room?.building_id ?? '',
      building?.name ?? '',
      room?.capacity ?? null,
      ev.teacher_ids.join(';'),
      ev.teacher_ids.map(id => teacherById.get(id)?.name ?? id).join('; '),
      ev.group_ids.join(';'),
      ev.group_ids.map(id => groupById.get(id)?.name ?? id).join('; '),
      comp?.owner_agent_id ?? '',
      Boolean(a.locked),
      Boolean(a.protected),
      outputStatus,
    ];
    rows.push(cells.map(sanitizeCsvCell).join(','));
    rowCount += 1;
  }

  return {
    content: CSV_BOM + rows.join('\r\n') + '\r\n',
    rowCount,
    isDraft,
    mimeType: CSV_MIME,
  };
}
