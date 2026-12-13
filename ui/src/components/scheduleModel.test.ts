import { expect, test } from 'vitest';
import { buildDataset, buildStressDataset, buildStressTimeline, FINAL } from '../api/mock/fixture';
import { buildScheduleIndex, COMPACT_THRESHOLD, index } from './scheduleModel';

test('M04.2 & M04.3: building, course, student views, combined intersection filters and unique proposal keys', () => {
  const ds = buildDataset('with-students', 'snap-st', 'h');
  const ix = index(ds);

  // Building filter: Pavilon Q (B:Q has rooms R:Q12 and R:Q30)
  const bldgView = buildScheduleIndex(
    ds,
    FINAL,
    [],
    null,
    [],
    { view: 'building', entity: 'B:Q', buildingId: '', teacherId: '', agentId: '', conflictsOnly: false, movedOnly: false, query: '' },
    ix,
  );
  expect(bldgView.items.length).toBeGreaterThan(0);
  expect(bldgView.items.every(it => ix.rooms.get(it.a.room_id)?.building_id === 'B:Q')).toBe(true);

  // Course filter: C:ALG
  const courseView = buildScheduleIndex(
    ds,
    FINAL,
    [],
    null,
    [],
    { view: 'course', entity: 'C:ALG', buildingId: '', teacherId: '', agentId: '', conflictsOnly: false, movedOnly: false, query: '' },
    ix,
  );
  expect(courseView.items.map(it => it.ev.event_id).sort()).toEqual(['E:L', 'E:X1', 'E:X2']);

  // Student view using explicit synthetic students fixture
  const studentView = buildScheduleIndex(
    ds,
    FINAL,
    [],
    null,
    [],
    { view: 'student', entity: 'ST:03', buildingId: '', teacherId: '', agentId: '', conflictsOnly: false, movedOnly: false, query: '' },
    ix,
  );
  expect(studentView.items.map(it => it.ev.event_id).sort()).toEqual(['E:D', 'E:DL1']);

  // Combined intersection filter: Building B:Q + Teacher T:4
  const combo = buildScheduleIndex(
    ds,
    FINAL,
    [],
    null,
    [],
    { view: 'all', entity: '', buildingId: 'B:Q', teacherId: 'T:4', agentId: '', conflictsOnly: false, movedOnly: false, query: '' },
    ix,
  );
  expect(combo.items.every(it => ix.rooms.get(it.a.room_id)?.building_id === 'B:Q' && it.ev.teacher_ids.includes('T:4'))).toBe(true);

  // Multiple proposals by same agent for same event get unique keys
  const propRes = buildScheduleIndex(
    ds,
    {},
    [
      { proposal_id: 'p1', agent_id: 'A:1', assignments: [FINAL['E:L']] },
      { proposal_id: 'p2', agent_id: 'A:1', assignments: [FINAL['E:L']] },
    ],
    null,
    [],
    { view: 'all', entity: '', buildingId: '', teacherId: '', agentId: '', conflictsOnly: false, movedOnly: false, query: '' },
    ix,
  );
  const keys = propRes.items.map(it => it.key);
  expect(new Set(keys).size).toBe(2);
});

test('M04.5: stress fixture >=2000 events, >=30 agents, >=5000 timeline events builds indexed slot map accurately', () => {
  const { dataset, board } = buildStressDataset(2000, 30);
  const timeline = buildStressTimeline(5000, 30);

  expect(dataset.events.length).toBe(2000);
  expect(dataset.agents.filter(a => a.role === 'planner').length).toBe(30);
  expect(timeline.length).toBe(5000);

  const ix = index(dataset);
  const indexed = buildScheduleIndex(
    dataset,
    board,
    [],
    null,
    [],
    { view: 'all', entity: '', buildingId: '', teacherId: '', agentId: '', conflictsOnly: false, movedOnly: false, query: '' },
    ix,
  );

  expect(indexed.items.length).toBe(2000);
  expect(indexed.items.length).toBeGreaterThan(COMPACT_THRESHOLD);
  // Every item is indexed into a slot cell without dropping any data
  let totalInCells = 0;
  indexed.bySlot.forEach(list => {
    totalInCells += list.length;
  });
  expect(totalInCells).toBe(2000);
});
