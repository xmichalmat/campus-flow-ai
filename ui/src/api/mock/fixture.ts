// Synthetic sample dataset for the mock backend. It is not the reference fixture from §12 of the
// data contract (not in the repo yet), only data of the same shape for UI development.
// Names and texts are Czech sample content, the same way a real dataset would be.
import type { Assignment, CaseDossier, ConflictCase, Dataset, Id, Issue, RunEvent, Student, Validation, Violation } from '../types';

export type ScenarioId = 'valid' | 'existing' | 'locked-conflict' | 'rejected' | 'with-students';
export const SCENARIO_LABELS: { id: ScenarioId; label: string }[] = [
  { id: 'valid', label: 'Validní dataset bez existujícího rozvrhu' },
  { id: 'existing', label: 'Validní dataset s existujícím rozvrhem a tvrdými zámky' },
  { id: 'locked-conflict', label: 'Existující rozvrh s konfliktními tvrdými zámky' },
  { id: 'rejected', label: 'Odmítnutý import (neznámé ID místnosti)' },
  { id: 'with-students', label: 'Validní dataset + syntetická vazba studentů (demo pohled Student)' },
];

export const DEMO_RUN_SCENARIOS: { id: string; label: string; description: string }[] = [
  { id: 'default', label: 'Výchozí scénář (eskalace 5/5 v multi-agent fresh)', description: 'Standardní ukázkový průběh: návrhy, konflikt, vyjednávání, arbitráž a lidská eskalace (nebo replan/centralized dle režimu).' },
  { id: 'quick-valid', label: 'Úspěšný běh bez eskalace (DEMO)', description: 'Rychlý deterministický průběh vedoucí k platnému úplnému rozvrhu bez nutnosti lidského zásahu.' },
  { id: 'disconnect-demo', label: 'Dočasný výpadek a reconnect streamu (DEMO)', description: 'Během plánování simuluje ztrátu spojení a následné automatické obnovení bez ztráty událostí.' },
  { id: 'timeout-demo', label: 'Vyčerpání časového limitu — TIMEOUT (DEMO)', description: 'Simuluje vyčerpání časového rozpočtu před dokončením (neúplný výsledek, není důkaz neřešitelnosti).' },
  { id: 'failed-demo', label: 'Chyba běhu — FAILED (DEMO)', description: 'Simuluje selhání běhu s částečně potvrzeným stavem (výsledek není platný).' },
];

export const a = (event_id: Id, day: number, period_id: number, room_id: Id, locked?: boolean): Assignment =>
  locked ? { event_id, day, period_id, room_id, locked } : { event_id, day, period_id, room_id };

// The valid target schedule the scenarios converge to.
export const FINAL: Record<Id, Assignment> = Object.fromEntries(
  [
    a('E:L', 0, 10, 'R:A101'),
    a('E:M', 0, 20, 'R:A101'),
    a('E:D', 0, 7, 'R:Q30'),
    a('E:X1', 1, 10, 'R:A205'),
    a('E:X2', 1, 10, 'R:Q30'),
    a('E:MC1', 1, 20, 'R:A101'),
    a('E:MC2', 2, 10, 'R:Q30'),
    a('E:F', 2, 20, 'R:A101'),
    a('E:DL1', 2, 7, 'R:Q12'),
    a('E:DL2', 3, 10, 'R:Q12'),
    a('E:FL', 3, 7, 'R:Q12'),
  ].map(x => [x.event_id, x]),
);

const existing = (conflictingLocks: boolean) => ({
  assignments: [
    a('E:L', 0, 10, 'R:A101', true),
    conflictingLocks ? a('E:M', 0, 10, 'R:A101', true) : a('E:M', 0, 20, 'R:A101', true),
    a('E:D', 0, 7, 'R:Q30', true),
    FINAL['E:X1'],
    FINAL['E:X2'],
    FINAL['E:MC1'],
    a('E:MC2', 2, 20, 'R:A101'), // collides with E:F
    FINAL['E:F'],
    FINAL['E:DL1'],
  ],
  unassigned_event_ids: ['E:FL', 'E:DL2'],
});

export const REJECT_ISSUES: Issue[] = [
  { code: 'UNKNOWN_ROOM_ID', message: 'Sekce odkazuje na místnost, která není v rooms.json.', severity: 'ERROR', file: 'sections.json', pointer: '/0/allowed_room_ids/0', entity_id: 'S:ALG-P' },
  { code: 'PROVENANCE_MISSING', message: 'Volitelný soubor provenance.json chybí. Nejde o chybu.', severity: 'INFO', file: 'provenance.json' },
];

export function buildDataset(scenario: ScenarioId, snapshot_id: Id, manifest_hash: string): Dataset {
  const comp = (component_id: Id, course_id: Id, name: string, activity: string, owner_agent_id: Id, teacher_ids: Id[], memberships: [Id, 'P' | 'PV' | 'V'][]) => ({
    component_id, course_id, name, activity, owner_agent_id, teacher_ids,
    memberships: memberships.map(([group_id, priority]) => ({ group_id, priority })),
  });
  const components = [
    comp('K:ALG-P', 'C:ALG', 'Algoritmy', 'přednáška', 'A:1', ['T:1'], [['G:1', 'P'], ['G:2', 'PV']]),
    comp('K:ALG-C', 'C:ALG', 'Algoritmy', 'cvičení', 'A:1', ['T:2', 'T:4'], [['G:1', 'P']]),
    comp('K:MAT-P', 'C:MAT', 'Matematika', 'přednáška', 'A:2', ['T:3'], [['G:1', 'P'], ['G:2', 'P']]),
    comp('K:MAT-C', 'C:MAT', 'Matematika', 'cvičení', 'A:2', ['T:3'], [['G:1', 'P'], ['G:2', 'P']]),
    comp('K:FYZ-P', 'C:FYZ', 'Fyzika', 'přednáška', 'A:2', ['T:1'], [['G:2', 'P']]),
    comp('K:FYZ-L', 'C:FYZ', 'Fyzika', 'laboratoř', 'A:2', ['T:2'], [['G:2', 'P']]),
    comp('K:DB-P', 'C:DB', 'Databáze', 'přednáška', 'A:3', ['T:4'], [['G:3', 'P'], ['G:1', 'V']]),
    comp('K:DB-L', 'C:DB', 'Databáze', 'laboratoř', 'A:3', ['T:4'], [['G:3', 'P']]),
  ];
  // [event, section, component, section name, enrolled, teacher, groups, allowed rooms]
  const rows: [Id, Id, Id, string, number, Id, Id[], Id[]][] = [
    ['E:L', 'S:ALG-P', 'K:ALG-P', 'P1', 82, 'T:1', ['G:1', 'G:2'], ['R:A101']],
    ['E:X1', 'S:ALG-C1', 'K:ALG-C', 'C1', 23, 'T:2', ['G:1'], []],
    ['E:X2', 'S:ALG-C2', 'K:ALG-C', 'C2', 25, 'T:4', ['G:1'], []],
    ['E:M', 'S:MAT-P', 'K:MAT-P', 'P1', 84, 'T:3', ['G:1', 'G:2'], ['R:A101']],
    ['E:MC1', 'S:MAT-C1', 'K:MAT-C', 'C1', 48, 'T:3', ['G:1'], []],
    ['E:MC2', 'S:MAT-C2', 'K:MAT-C', 'C2', 36, 'T:3', ['G:2'], []],
    ['E:F', 'S:FYZ-P', 'K:FYZ-P', 'P1', 35, 'T:1', ['G:2'], []],
    ['E:FL', 'S:FYZ-L', 'K:FYZ-L', 'L1', 34, 'T:2', ['G:2'], ['R:Q12']],
    ['E:D', 'S:DB-P', 'K:DB-P', 'P1', 37, 'T:4', ['G:3', 'G:1'], []],
    ['E:DL1', 'S:DB-L1', 'K:DB-L', 'L1', 15, 'T:4', ['G:3'], ['R:Q12']],
    ['E:DL2', 'S:DB-L2', 'K:DB-L', 'L2', 14, 'T:4', ['G:3'], ['R:Q12']],
  ];
  const groups = [
    { group_id: 'G:1', name: '1. ročník Informatika', student_count: 48 },
    { group_id: 'G:2', name: '1. ročník Kybernetika', student_count: 36 },
    { group_id: 'G:3', name: '2. ročník Informatika', student_count: 29 },
  ];
  const syntheticStudents: Student[] | undefined =
    scenario === 'with-students'
      ? [
          { student_id: 'ST:01', name: 'Nováková Petra (demo)', group_id: 'G:1', section_ids: ['S:ALG-P', 'S:ALG-C1', 'S:MAT-P', 'S:MAT-C1'] },
          { student_id: 'ST:02', name: 'Dvořák Lukáš (demo)', group_id: 'G:2', section_ids: ['S:ALG-P', 'S:MAT-P', 'S:MAT-C2', 'S:FYZ-P', 'S:FYZ-L'] },
          { student_id: 'ST:03', name: 'Kučerová Eva (demo)', group_id: 'G:3', section_ids: ['S:DB-P', 'S:DB-L1'] },
        ]
      : undefined;
  const ds: Dataset = {
    snapshot_id,
    name: scenario === 'with-students' ? 'Ukázkový dataset se studenty (syntetický)' : 'Ukázkový dataset (syntetický)',
    dataset_id: 'cfai-demo-min',
    revision: scenario === 'valid' ? 1 : scenario === 'existing' ? 2 : scenario === 'with-students' ? 4 : 3,
    format_version: 'campusflowai/1.0',
    academic_period: '2026/2027 ZS',
    data_kind: 'synthetic',
    manifest_hash,
    solvability: scenario === 'locked-conflict' ? 'INFEASIBLE' : 'NOT_TESTED',
    counts: {} as Dataset['counts'],
    // On purpose: 6 days, non-contiguous period IDs out of chronological order, varied lengths, breaks.
    calendar: {
      days: [0, 1, 2, 3, 4, 5],
      periods: [
        { period_id: 7, start_minute: 780, end_minute: 870 },
        { period_id: 10, start_minute: 480, end_minute: 570 },
        { period_id: 20, start_minute: 585, end_minute: 675 },
        { period_id: 35, start_minute: 690, end_minute: 735 },
        { period_id: 40, start_minute: 885, end_minute: 975 },
      ],
    },
    buildings: [
      { building_id: 'B:A', name: 'Budova A' },
      { building_id: 'B:Q', name: 'Pavilon Q' },
    ],
    rooms: [
      { room_id: 'R:A101', name: 'A101', building_id: 'B:A', capacity: 120 },
      { room_id: 'R:A205', name: 'A205', building_id: 'B:A', capacity: 30 },
      { room_id: 'R:Q12', name: 'Q12 (laboratoř)', building_id: 'B:Q', capacity: 36 },
      { room_id: 'R:Q30', name: 'Q30', building_id: 'B:Q', capacity: 40 },
    ],
    teachers: [
      { teacher_id: 'T:1', name: 'doc. Havlíková' },
      { teacher_id: 'T:2', name: 'Ing. Brabec' },
      { teacher_id: 'T:3', name: 'dr. Šustr' },
      { teacher_id: 'T:4', name: 'Mgr. Lánská' },
    ],
    groups,
    ...(syntheticStudents ? { students: syntheticStudents } : {}),
    agents: [
      { agent_id: 'A:1', topic: 'Informatika, 1. ročník', group_id: 'G:1', role: 'planner' },
      { agent_id: 'A:2', topic: 'Kybernetika, 1. ročník', group_id: 'G:2', role: 'planner' },
      { agent_id: 'A:3', topic: 'Informatika, 2. ročník', group_id: 'G:3', role: 'planner' },
      { agent_id: 'ARB', topic: 'Nezávislý arbitr', group_id: null, role: 'arbiter' },
    ],
    courses: [
      { course_id: 'C:ALG', name: 'Algoritmy', parent_course_id: null },
      { course_id: 'C:MAT', name: 'Matematika', parent_course_id: null },
      { course_id: 'C:FYZ', name: 'Fyzika', parent_course_id: null },
      { course_id: 'C:DB', name: 'Databáze', parent_course_id: null },
    ],
    components,
    sections: rows.map(([, section_id, component_id, name, enrolled, , , allowed_room_ids]) => ({ section_id, component_id, name, enrolled, allowed_room_ids })),
    events: rows.map(([event_id, section_id, component_id, , , teacher, group_ids]) => ({ event_id, section_id, component_id, teacher_ids: [teacher], group_ids })),
    existing_schedule: scenario === 'valid' || scenario === 'with-students' ? null : existing(scenario === 'locked-conflict'),
    mock: true,
  };
  ds.counts = {
    events: ds.events.length,
    components: components.length,
    sections: ds.sections.length,
    groups: groups.length,
    students: groups.reduce((n, g) => n + g.student_count, 0),
    teachers: ds.teachers.length,
    agents: ds.agents.length,
    buildings: ds.buildings.length,
    rooms: ds.rooms.length,
  };
  return ds;
}

// Rule codes in the mock are ILLUSTRATIVE. The binding H01-H11 mapping is defined by the data
// contract; the UI spec only implies H11 = hard lock.
export const RULE = { room: 'H01', teacher: 'H02', student: 'H03', capacity: 'H05', lock: 'H11' } as const;

const slot = (x: Assignment) => `${x.day}/${x.period_id}`;

// Simplified validator of the mock backend. The UI has no validator of its own.
export function validate(ds: Dataset, board: Record<Id, Assignment>, replay: Validation['independent_replay']): Validation {
  const v: Violation[] = [];
  const placed = ds.events.filter(e => board[e.event_id]);
  const rooms = new Map(ds.rooms.map(r => [r.room_id, r]));
  const sections = new Map(ds.sections.map(s => [s.section_id, s]));
  for (let i = 0; i < placed.length; i++) {
    const e1 = placed[i];
    const a1 = board[e1.event_id];
    const enrolled = sections.get(e1.section_id)!.enrolled;
    const cap = rooms.get(a1.room_id)?.capacity ?? 0;
    if (enrolled > cap) v.push({ rule: RULE.capacity, type: 'capacity', event_ids: [e1.event_id], message: `Zapsáno ${enrolled} studentů, kapacita místnosti ${cap}.` });
    for (const e2 of placed.slice(i + 1)) {
      const a2 = board[e2.event_id];
      if (slot(a1) !== slot(a2)) continue;
      const ids = [e1.event_id, e2.event_id];
      if (a1.room_id === a2.room_id) {
        v.push({ rule: RULE.room, type: 'room', event_ids: ids, message: `Dvě události ve stejné místnosti ${a1.room_id} ve stejném čase.` });
        if (a1.locked && a2.locked) v.push({ rule: RULE.lock, type: 'lock', event_ids: ids, message: 'Dva tvrdé zámky si vzájemně odporují.' });
      }
      if (e1.teacher_ids.some(t => e2.teacher_ids.includes(t))) v.push({ rule: RULE.teacher, type: 'teacher', event_ids: ids, message: 'Stejný učitel ve dvou událostech současně.' });
      // Parallel sections of the same component are not individual student collisions.
      if (e1.component_id !== e2.component_id && e1.group_ids.some(g => e2.group_ids.includes(g))) v.push({ rule: RULE.student, type: 'student', event_ids: ids, message: 'Studenti stejné skupiny ve dvou událostech současně.' });
    }
  }
  const by_rule: Record<string, number> = {};
  for (let i = 1; i <= 11; i++) by_rule[`H${String(i).padStart(2, '0')}`] = 0;
  v.forEach(x => by_rule[x.rule]++);
  return {
    total: ds.events.length,
    assigned: placed.length,
    missing_event_ids: ds.events.filter(e => !board[e.event_id]).map(e => e.event_id),
    hard_violations: v,
    by_rule,
    independent_replay: replay,
  };
}

export const CASE_ROOM_LM: ConflictCase = {
  case_id: 'case-01', type: 'room', rule: RULE.room, status: 'NEGOTIATING', escalated: false,
  event_ids: ['E:L', 'E:M'], affected_count: 84, last_failure: null, attempts: null,
};
export const CASE_LAB: ConflictCase = {
  case_id: 'case-02', type: 'room', rule: RULE.room, status: 'NEGOTIATING', escalated: false,
  event_ids: ['E:FL', 'E:DL1'], affected_count: 49, last_failure: null, attempts: { used: 0, limit: 5 },
};
export const CASE_REPLAN: ConflictCase = {
  case_id: 'case-r1', type: 'room', rule: RULE.room, status: 'OPEN', escalated: false,
  event_ids: ['E:MC2', 'E:F'], affected_count: 36, last_failure: null, attempts: null,
};

// Dossier of the escalated case case-02 (laboratory Q12).
export function labDossier(run_id: Id, c: ConflictCase, board_revision: number): CaseDossier {
  return {
    case: c,
    run_id,
    board_revision,
    reason_code: 'HUMAN_INTERVENTION_REQUIRED',
    summary: 'Laboratoř Fyziky (E:FL) a laboratoř Databází (E:DL1) vyžadují stejnou místnost Q12 ve středu 13:00-14:30. Agenti vyčerpali povolený počet pokusů bez dohody.',
    party_agent_ids: ['A:2', 'A:3', 'ARB'],
    group_ids: ['G:2', 'G:3'],
    facts: [
      { text: 'E:DL1 je potvrzena ve středu 13:00-14:30 v Q12 (revize rozvrhu 1).', verified: true },
      { text: 'E:FL i E:DL1 mají jedinou povolenou místnost: Q12.', verified: true },
      { text: 'Volný termín Q12 ve čtvrtek 13:00-14:30 nekoliduje s žádnou potvrzenou událostí.', verified: true },
    ],
    unknowns: ['Dostupnost Mgr. Lánské v sobotu není v datasetu uvedena.', 'Kreditová váha (ECTS) předmětů není součástí kontraktu 1.0.'],
    arguments: [
      { agent_id: 'A:2', text: 'Skupina G:2 preferuje laboratoře dopoledne nebo ve středu. Čtvrteční odpoledne je mimo měkkou preferenci.', verified: true },
      { agent_id: 'A:3', text: 'E:DL1 je již potvrzena a další přesun by překročil limit ústupků agenta A:3.', verified: true },
      { agent_id: 'ARB', text: 'Arbitr nemá oprávnění přehlasovat měkkou preferenci ani limit ústupků.', verified: true },
    ],
    history: [
      { actor_id: 'A:2', text: 'Nabídka offer-03: přesun E:DL1 na čtvrtek 13:00-14:30.', result: 'Veto A:3 (CONCESSION_LIMIT)' },
      { actor_id: 'A:3', text: 'Protinabídka offer-04: E:FL na čtvrtek 13:00-14:30.', result: 'Veto A:2 (PREFERENCE_VIOLATION)' },
      { actor_id: 'A:2', text: 'Požadavek na CP-SAT: jiný termín E:FL v preferovaném okně.', result: 'Žádný kandidát (NO_CANDIDATE)' },
      { actor_id: 'ARB', text: 'Nabídka offer-05: E:DL1 na sobotu 8:00-9:30, E:FL na středu 13:00-14:30.', result: 'Veto A:3 (CONCESSION_LIMIT)' },
      { actor_id: 'ARB', text: 'Rozhodnutí arbitra.', result: 'Bez oprávnění rozhodnout (NO_AUTHORITY)' },
    ],
    closure: { infeasible_proven: false, solver_state: 'UNKNOWN', budget_exhausted: false },
    alternatives: [
      {
        alternative_id: 'alt-1',
        title: 'E:FL ve čtvrtek 13:00-14:30 v Q12',
        changes: [{ event_id: 'E:FL', from: null, to: FINAL['E:FL'] }],
        impacts: ['Skupina G:2 bude mít laboratoř ve čtvrtek odpoledne, mimo svou měkkou preferenci.', 'Žádná potvrzená událost se nepřesouvá.'],
        preconditions: ['Ing. Brabec je ve čtvrtek 13:00-14:30 dostupný.'],
        verification: 'VERIFIED',
      },
      {
        alternative_id: 'alt-2',
        title: 'E:DL1 na sobotu 8:00-9:30, E:FL na středu 13:00-14:30',
        changes: [
          { event_id: 'E:DL1', from: FINAL['E:DL1'], to: a('E:DL1', 5, 10, 'R:Q12') },
          { event_id: 'E:FL', from: null, to: a('E:FL', 2, 7, 'R:Q12') },
        ],
        impacts: ['Skupina G:3 získá sobotní výuku.', 'Přesouvá se potvrzená událost E:DL1.'],
        preconditions: ['Dostupnost Mgr. Lánské v sobotu (neověřeno).'],
        verification: 'UNVERIFIED',
      },
    ],
    allowed_actions: [
      { action: 'APPROVE_ALTERNATIVE', allowed: true, needs_alternative: true, impact: 'Systém alternativu ověří a při úspěchu ji potvrdí.' },
      { action: 'REJECT_ALTERNATIVE', allowed: true, needs_alternative: true, requires_comment: true, impact: 'Alternativa se označí jako odmítnutá. Případ zůstane otevřený.' },
      { action: 'REQUEST_ALTERNATIVE', allowed: true, impact: 'Hledání nové alternativy vyžaduje nový běh. Rozhodnutí se uloží jako předání a tento běh skončí neúplný.' },
      { action: 'ADD_PREFERENCE', allowed: true, requires_comment: true, impact: 'Upřesnění se uloží k případu. Rozvrh se nemění.' },
      { action: 'KEEP_OPEN', allowed: true, impact: 'Nic se nezmění. Běh dál čeká na rozhodnutí.' },
      { action: 'TERMINATE_RUN', allowed: true, impact: 'Běh se zastaví. Výsledek bude neúplný a nebude označen jako platný.' },
      { action: 'APPROVE_UNLOCK', allowed: false, reason: 'Chybí doložená delegace oprávnění. Importovaný tvrdý zámek navíc v probíhajícím běhu uvolnit nelze.', impact: 'Dočasné odemčení interní ochrany.' },
    ],
    decisions: [],
  };
}

// Synthetic load/stress dataset & timeline generator for M04.5 performance verification (>=2000 events, >=30 agents, >=5000 timeline events).
export function buildStressDataset(eventCount = 2000, agentCount = 30): { dataset: Dataset; board: Record<Id, Assignment> } {
  const days = [0, 1, 2, 3, 4, 5];
  const periods = [
    { period_id: 10, start_minute: 480, end_minute: 570 },
    { period_id: 20, start_minute: 585, end_minute: 675 },
    { period_id: 30, start_minute: 690, end_minute: 780 },
    { period_id: 40, start_minute: 795, end_minute: 885 },
    { period_id: 50, start_minute: 900, end_minute: 990 },
    { period_id: 60, start_minute: 1005, end_minute: 1095 },
  ];
  const buildings = Array.from({ length: 6 }, (_, i) => ({ building_id: `B:${i + 1}`, name: `Budova ${String.fromCharCode(65 + i)}` }));
  const rooms = Array.from({ length: 60 }, (_, i) => ({
    room_id: `R:${i + 1}`,
    name: `${String.fromCharCode(65 + (i % 6))}${101 + i}`,
    building_id: `B:${(i % 6) + 1}`,
    capacity: 30 + (i % 4) * 30,
  }));
  const teachers = Array.from({ length: 80 }, (_, i) => ({ teacher_id: `T:${i + 1}`, name: `Učitel ${i + 1}` }));
  const groups = Array.from({ length: 40 }, (_, i) => ({ group_id: `G:${i + 1}`, name: `Skupina ${i + 1}`, student_count: 25 + (i % 20) }));
  const agents = [
    ...Array.from({ length: agentCount }, (_, i) => ({
      agent_id: `A:${i + 1}`,
      topic: `Obor ${i + 1}`,
      group_id: `G:${(i % groups.length) + 1}`,
      role: 'planner' as const,
    })),
    { agent_id: 'ARB', topic: 'Nezávislý arbitr', group_id: null, role: 'arbiter' as const },
  ];
  const courseCount = 100;
  const courses = Array.from({ length: courseCount }, (_, i) => ({ course_id: `C:${i + 1}`, name: `Předmět ${i + 1}`, parent_course_id: null }));
  const components = Array.from({ length: 200 }, (_, i) => ({
    component_id: `K:${i + 1}`,
    course_id: `C:${(i % courseCount) + 1}`,
    name: `Předmět ${(i % courseCount) + 1}`,
    activity: i % 2 === 0 ? 'přednáška' : 'cvičení',
    owner_agent_id: `A:${(i % agentCount) + 1}`,
    teacher_ids: [`T:${(i % teachers.length) + 1}`],
    memberships: [{ group_id: `G:${(i % groups.length) + 1}`, priority: 'P' as const }],
  }));
  const sections = Array.from({ length: eventCount }, (_, i) => ({
    section_id: `S:${i + 1}`,
    component_id: `K:${(i % components.length) + 1}`,
    name: `S${(i % 10) + 1}`,
    enrolled: 24,
    allowed_room_ids: [] as Id[],
  }));
  const events = Array.from({ length: eventCount }, (_, i) => ({
    event_id: `E:${i + 1}`,
    section_id: `S:${i + 1}`,
    component_id: `K:${(i % components.length) + 1}`,
    teacher_ids: [`T:${(i % teachers.length) + 1}`],
    group_ids: [`G:${(i % groups.length) + 1}`],
  }));
  const board: Record<Id, Assignment> = {};
  for (let i = 0; i < eventCount; i++) {
    board[`E:${i + 1}`] = {
      event_id: `E:${i + 1}`,
      day: days[i % days.length],
      period_id: periods[Math.floor(i / days.length) % periods.length].period_id,
      room_id: rooms[Math.floor(i / (days.length * periods.length)) % rooms.length].room_id,
    };
  }
  const dataset: Dataset = {
    snapshot_id: 'snap-stress',
    name: `Syntetický zátěžový dataset (${eventCount} událostí)`,
    dataset_id: 'cfai-stress',
    revision: 1,
    format_version: 'campusflowai/1.0',
    academic_period: '2026/2027 ZS',
    data_kind: 'synthetic',
    manifest_hash: 'stress-fixture-no-hash',
    solvability: 'NOT_TESTED',
    counts: {
      events: events.length,
      components: components.length,
      sections: sections.length,
      groups: groups.length,
      students: groups.reduce((acc, g) => acc + g.student_count, 0),
      teachers: teachers.length,
      agents: agents.length,
      buildings: buildings.length,
      rooms: rooms.length,
    },
    calendar: { days, periods },
    buildings,
    rooms,
    teachers,
    groups,
    agents,
    courses,
    components,
    sections,
    events,
    existing_schedule: null,
    mock: true,
  };
  return { dataset, board };
}

export function buildStressTimeline(count = 5000, agentCount = 30): RunEvent[] {
  const baseMs = Date.parse('2026-12-12T10:00:00.000Z');
  return Array.from({ length: count }, (_, i) => ({
    schema_version: 'ui-events/1.0',
    run_id: 'run-stress',
    seq: i + 1,
    timestamp: new Date(baseMs + i * 100).toISOString(),
    type: i % 5 === 0 ? 'OFFER_MADE' : i % 5 === 1 ? 'OFFER_REJECTED' : i % 5 === 2 ? 'SOLVER_REQUESTED' : i % 5 === 3 ? 'SOLVER_RESULT' : 'AGENT_STATE',
    board_revision: Math.floor(i / 50),
    actor_id: `A:${(i % agentCount) + 1}`,
    decision_source: 'MOCK_REPLAY',
    case_id: i % 10 === 0 ? `case-${(i % 20) + 1}` : null,
    iteration: Math.floor(i / 100) + 1,
    payload:
      i % 5 === 0
        ? { offer_id: `o-${i}`, to_agent_id: `A:${((i + 1) % agentCount) + 1}`, assignments: [] }
        : i % 5 === 1
          ? { offer_id: `o-${i - 1}`, event_ids: [`E:${(i % 2000) + 1}`], reason_code: 'PREFERENCE_VIOLATION' }
          : i % 5 === 2
            ? { tool: 'CP-SAT', scope_event_ids: [`E:${(i % 2000) + 1}`] }
            : i % 5 === 3
              ? { solver_status: 'FEASIBLE', scope_event_ids: [`E:${(i % 2000) + 1}`] }
              : { agent_id: `A:${(i % agentCount) + 1}`, state: 'NEGOTIATING', action: 'Vyjednává' },
  }));
}
