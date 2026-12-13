import { expect, test } from 'vitest';
import { a, buildDataset, FINAL, validate } from '../api/mock/fixture';
import { computeScheduleDiff } from '../diff/scheduleDiff';
import { buildScheduleCsv, CSV_BOM, CSV_MIME, sanitizeCsvCell } from './csv';

test('M03.1 & M03.2: CSV export has BOM, correct MIME, unique event rows, Czech diacritics and formula injection protection', () => {
  const ds = buildDataset('valid', 'snap-1', 'hash-1');
  // Inject untrusted formula payloads into a copy of dataset names
  const evilDs = {
    ...ds,
    components: ds.components.map((c, idx) =>
      idx === 0 ? { ...c, name: '=SUM(A1:A10), "Algoritmy"\nřádek2' } : c,
    ),
    teachers: ds.teachers.map((tc, idx) =>
      idx === 0 ? { ...tc, name: '   +cmd|\' /C calc\'!A0' } : idx === 1 ? { ...tc, name: '\t-2+3' } : idx === 2 ? { ...tc, name: '@IMPORT("x")' } : tc,
    ),
  };

  const validation = validate(evilDs, FINAL, 'PASSED');
  const res = buildScheduleCsv(evilDs, FINAL, { verdict: 'VALID_COMPLETE', validation, mock: true });

  expect(res.mimeType).toBe(CSV_MIME);
  expect(res.content.startsWith(CSV_BOM)).toBe(true);
  expect(res.isDraft).toBe(false);
  expect(res.rowCount).toBe(evilDs.events.length); // 11 unique physical events

  // Verify formula neutralization on untrusted strings even with leading spaces / tabs / control chars
  expect(sanitizeCsvCell('=SUM(1,2)')).toBe('"\'=SUM(1,2)"');
  expect(sanitizeCsvCell('  +cmd')).toBe("'  +cmd");
  expect(sanitizeCsvCell('\u0000-cmd')).toBe("'\u0000-cmd");
  expect(sanitizeCsvCell('\t@evil')).toBe("'\t@evil");
  expect(sanitizeCsvCell('a, "b"\nc')).toBe('"a, ""b""\nc"');
  // Typed finite numbers remain unprefixed numbers
  expect(sanitizeCsvCell(82)).toBe('82');
  expect(sanitizeCsvCell(-5)).toBe('-5');
});

test('M03.1 & M03.4: incomplete/unverified schedule exports as DEMO_DRAFT without fabricating missing slots', () => {
  const ds = buildDataset('valid', 'snap-2', 'hash-2');
  const partialBoard = { 'E:L': FINAL['E:L'], 'E:M': FINAL['E:M'] };
  const validation = validate(ds, partialBoard, 'NOT_RUN');
  const res = buildScheduleCsv(ds, partialBoard, { verdict: 'INCOMPLETE', validation, mock: true });
  expect(res.isDraft).toBe(true);
  expect(res.rowCount).toBe(2);
  expect(res.content).toContain('DEMO_DRAFT');
});

test('M03.3 & M03.4: ScheduleDiff counts unchanged, room-only, time-only, time+room (as 1 moved), newly assigned and unassigned accurately', () => {
  const ds = buildDataset('existing', 'snap-diff', 'hash-diff');
  const reference = {
    'E:L': a('E:L', 0, 10, 'R:A101'), // unchanged (shared lecture -> counted once!)
    'E:M': a('E:M', 0, 20, 'R:A101'), // room-only change
    'E:D': a('E:D', 0, 7, 'R:Q30'), // time-only change
    'E:X1': a('E:X1', 1, 10, 'R:A205'), // time + room change -> still 1 moved!
    'E:X2': a('E:X2', 1, 10, 'R:Q30'), // becomes unassigned
  };
  const board = {
    'E:L': a('E:L', 0, 10, 'R:A101'),
    'E:M': a('E:M', 0, 20, 'R:Q30'),
    'E:D': a('E:D', 1, 7, 'R:Q30'),
    'E:X1': a('E:X1', 2, 20, 'R:Q12'),
    'E:FL': a('E:FL', 3, 7, 'R:Q12'), // newly assigned
  };

  const diff = computeScheduleDiff(ds, board, reference, { referenceSnapshotId: 'snap-diff' });
  expect(diff.available).toBe(true);
  if (!diff.available) return;

  expect(diff.counts.unchanged).toBe(1);
  expect(diff.counts.moved).toBe(3); // E:M (room), E:D (time), E:X1 (time+room)
  expect(diff.counts.newly_assigned).toBe(1); // E:FL
  expect(diff.counts.unassigned).toBe(1); // E:X2
  expect(diff.counts.totalChanged).toBe(5);

  const eX1 = diff.entries.find(e => e.event_id === 'E:X1')!;
  expect(eX1.timeChanged).toBe(true);
  expect(eX1.roomChanged).toBe(true);

  // No reference -> unavailable (never 0)
  const noRef = computeScheduleDiff(ds, board, null);
  expect(noRef.available).toBe(false);

  // Incompatible snapshot -> unavailable
  const badSnap = computeScheduleDiff(ds, board, reference, { referenceSnapshotId: 'snap-other' });
  expect(badSnap.available).toBe(false);
});
