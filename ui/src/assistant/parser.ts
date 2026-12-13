// Deterministic mock assistant parser for Czech demo prompts (M08).
// Explicitly NOT a general NLP engine and NOT a real LLM call. Recognizes only declared patterns
// against the active dataset fixture; anything else returns NEEDS_CLARIFICATION or UNSUPPORTED.

import type { AssistantInterpretation, Dataset, Id } from '../api/types';

export interface AssistantDemoExample {
  id: string;
  label: string;
  prompt: string;
  expectedKind: AssistantInterpretation['kind'];
}

export const ASSISTANT_DEMO_EXAMPLES: AssistantDemoExample[] = [
  {
    id: 'room-unavail',
    label: 'Nedostupnost učebny (tvrdá změna -> NEEDS_NEW_DATASET)',
    prompt: 'Učebna Q12 je ve středu 13:00-14:30 nedostupná',
    expectedKind: 'HARD_UNAVAILABILITY',
  },
  {
    id: 'course-unavail',
    label: 'Nedostupnost předmětu (tvrdá změna -> NEEDS_NEW_DATASET)',
    prompt: 'Předmět Algoritmy nemůže být v pondělí 8:00-9:30',
    expectedKind: 'HARD_UNAVAILABILITY',
  },
  {
    id: 'soft-pref',
    label: 'Měkká preference času (připomínka -> NOT_APPLIED)',
    prompt: 'Preferuji přesun E:X1 na úterý 9:45-11:15',
    expectedKind: 'SOFT_PREFERENCE',
  },
  {
    id: 'ambiguous',
    label: 'Nejednoznačné zadání (-> NEEDS_CLARIFICATION)',
    prompt: 'Přesuň přednášku na jindy',
    expectedKind: 'NEEDS_CLARIFICATION',
  },
];

const DAY_WORDS: [RegExp, number][] = [
  [/pond[ěe]l[íi]/i, 0],
  [/[úu]ter[ýy]/i, 1],
  [/st[řr]ed[auy]/i, 2],
  [/[čc]tvrtek/i, 3],
  [/p[áa]tek/i, 4],
  [/sobot[auy]/i, 5],
  [/ned[ěe]l[ie]/i, 6],
];

function detectDay(text: string, ds: Dataset): number | null {
  for (const [re, day] of DAY_WORDS) {
    if (re.test(text)) {
      return ds.calendar.days.includes(day) ? day : null;
    }
  }
  return null;
}

function detectPeriod(text: string, ds: Dataset): number | null {
  const timeMatch = text.match(/(\d{1,2}):(\d{2})(?:\s*[-–]\s*(\d{1,2}):(\d{2}))?/);
  if (timeMatch) {
    const startMin = Number(timeMatch[1]) * 60 + Number(timeMatch[2]);
    const p = ds.calendar.periods.find(x => x.start_minute === startMin);
    if (p) return p.period_id;
  }
  const periodMatch = text.match(/period[aeyu]\s*(\d+)/i);
  if (periodMatch) {
    const pid = Number(periodMatch[1]);
    if (ds.calendar.periods.some(p => p.period_id === pid)) return pid;
  }
  return null;
}

function norm(s: string): string {
  return s.toLocaleLowerCase('cs').normalize('NFD').replace(/[\u0300-\u036f]/g, '');
}

export function parseMockAssistantQuery(
  text: string,
  ds: Dataset,
  contextEventId?: Id | null,
): AssistantInterpretation {
  const trimmed = text.trim();
  if (!trimmed) {
    return {
      kind: 'NEEDS_CLARIFICATION',
      summary: 'Zadejte prosím konkrétní požadavek nad aktivním datasetem.',
      mock_interpretation: true,
      pattern_id: null,
      clarification_prompt: 'Uveďte konkrétní místnost, předmět nebo ID události a požadovaný den a čas.',
      next_step: 'CLARIFY',
      warnings: ['Mock parser rozpoznává pouze deklarované ukázkové vzory.'],
    };
  }

  const lower = norm(trimmed);
  const day = detectDay(trimmed, ds);
  const periodId = detectPeriod(trimmed, ds);

  // Pattern 1: Ambiguous request (mentions generic "prednasku"/"cviceni"/"jindy" without specific ID/course/room)
  const explicitEvent = ds.events.find(e => trimmed.toUpperCase().includes(e.event_id.toUpperCase()));
  const explicitRoom = ds.rooms.find(
    r =>
      trimmed.toUpperCase().includes(r.room_id.toUpperCase()) ||
      lower.includes(norm(r.name.split(' ')[0])),
  );
  const explicitCourse = ds.courses.find(
    c => trimmed.toUpperCase().includes(c.course_id.toUpperCase()) || lower.includes(norm(c.name)),
  );
  const explicitTeacher = ds.teachers.find(
    tc => trimmed.toUpperCase().includes(tc.teacher_id.toUpperCase()) || lower.includes(norm(tc.name.split(' ').pop() ?? '')),
  );

  // Check unavailability pattern (hard constraint change -> NEEDS_NEW_DATASET)
  const isUnavailability = /nedostupn|nem[ůu][žz]e|mimo provoz|zav[řr]en|nelze/i.test(trimmed);
  if (isUnavailability) {
    if (explicitRoom) {
      if (day == null || periodId == null) {
        return {
          kind: 'NEEDS_CLARIFICATION',
          summary: `Rozpoznána místnost ${explicitRoom.name} (${explicitRoom.room_id}), ale chybí platný den nebo čas z kalendáře datasetu.`,
          mock_interpretation: true,
          pattern_id: 'room-unavailability-incomplete',
          target_type: 'ROOM',
          target_id: explicitRoom.room_id,
          target_label: explicitRoom.name,
          day,
          period_id: periodId,
          clarification_prompt: 'Upřesněte prosím den (např. středa) a čas začátku periody z kalendáře datasetu (např. 13:00-14:30).',
          next_step: 'CLARIFY',
          warnings: ['MOCK INTERPRETATION: nebyl volán žádný jazykový model.'],
        };
      }
      return {
        kind: 'HARD_UNAVAILABILITY',
        summary: `Nedostupnost učebny ${explicitRoom.name} (${explicitRoom.room_id}) v zadaném bloku. Jde o tvrdou změnu vstupních dat.`,
        mock_interpretation: true,
        pattern_id: 'room-unavailability',
        target_type: 'ROOM',
        target_id: explicitRoom.room_id,
        target_label: explicitRoom.name,
        day,
        period_id: periodId,
        room_id: explicitRoom.room_id,
        next_step: 'NEEDS_NEW_DATASET',
        warnings: [
          'MOCK INTERPRETATION: deterministický ukázkový vzor (bez LLM).',
          'Tvrdá nedostupnost nemění aktivní snapshot ani rozvrh — vyžaduje přípravu nové revize datasetu mimo UI (NEEDS_NEW_DATASET).',
        ],
      };
    }

    if (explicitCourse) {
      const comps = ds.components.filter(c => c.course_id === explicitCourse.course_id);
      const evIds = ds.events.filter(e => comps.some(c => c.component_id === e.component_id)).map(e => e.event_id);
      if (day == null || periodId == null) {
        return {
          kind: 'NEEDS_CLARIFICATION',
          summary: `Rozpoznán předmět ${explicitCourse.name} (${explicitCourse.course_id}), ale chybí platný den nebo čas v kalendáři datasetu.`,
          mock_interpretation: true,
          pattern_id: 'course-unavailability-incomplete',
          target_type: 'COURSE',
          target_id: explicitCourse.course_id,
          target_label: explicitCourse.name,
          event_ids: evIds,
          day,
          period_id: periodId,
          clarification_prompt: 'Upřesněte den a časový blok z kalendáře (např. pondělí 8:00-9:30).',
          next_step: 'CLARIFY',
          warnings: ['MOCK INTERPRETATION: deterministický ukázkový vzor (bez LLM).'],
        };
      }
      return {
        kind: 'HARD_UNAVAILABILITY',
        summary: `Nedostupnost předmětu ${explicitCourse.name} (${explicitCourse.course_id}, události: ${evIds.join(', ')}) v zadaném bloku.`,
        mock_interpretation: true,
        pattern_id: 'course-unavailability',
        target_type: 'COURSE',
        target_id: explicitCourse.course_id,
        target_label: explicitCourse.name,
        event_ids: evIds,
        day,
        period_id: periodId,
        next_step: 'NEEDS_NEW_DATASET',
        warnings: [
          'MOCK INTERPRETATION: deterministický ukázkový vzor (bez LLM).',
          'Tvrdé omezení dostupnosti předmětu vyžaduje novou revizi vstupního datasetu (NEEDS_NEW_DATASET).',
        ],
      };
    }

    if (explicitTeacher) {
      return {
        kind: 'HARD_UNAVAILABILITY',
        summary: `Nedostupnost učitele ${explicitTeacher.name} (${explicitTeacher.teacher_id}). Jde o tvrdou změnu vstupních dat.`,
        mock_interpretation: true,
        pattern_id: 'teacher-unavailability',
        target_type: 'TEACHER',
        target_id: explicitTeacher.teacher_id,
        target_label: explicitTeacher.name,
        day,
        period_id: periodId,
        next_step: 'NEEDS_NEW_DATASET',
        warnings: [
          'MOCK INTERPRETATION: deterministický ukázkový vzor (bez LLM).',
          'Dostupnost učitele nelze měnit za běhu v UI — vyžaduje novou revizi datasetu (NEEDS_NEW_DATASET).',
        ],
      };
    }

    return {
      kind: 'NEEDS_CLARIFICATION',
      summary: 'Požadavek na nedostupnost neobsahuje rozpoznatelné ID učebny, předmětu ani učitele z aktivního datasetu.',
      mock_interpretation: true,
      pattern_id: 'unavailability-ambiguous',
      day,
      period_id: periodId,
      clarification_prompt: 'Uveďte přesný název nebo ID (např. učebna Q12, předmět Algoritmy).',
      next_step: 'CLARIFY',
      warnings: ['MOCK INTERPRETATION: nebyla vymyšlena žádná neověřená entita.'],
    };
  }

  // Pattern 2: Soft preference for moving an event to a preferred time or room
  const isSoftPreference = /prefer|rad[ěe]ji|p[řr]esu[ňn]/i.test(trimmed);
  if (isSoftPreference) {
    const targetEvent = explicitEvent ?? (contextEventId ? ds.events.find(e => e.event_id === contextEventId) : undefined);
    if (!targetEvent || (day == null && periodId == null && !explicitRoom)) {
      return {
        kind: 'NEEDS_CLARIFICATION',
        summary: 'Zadání je nejednoznačné: chybí konkrétní událost (např. E:X1) nebo cílový čas/místnost z kalendáře.',
        mock_interpretation: true,
        pattern_id: 'soft-preference-ambiguous',
        target_type: targetEvent ? 'EVENT' : undefined,
        target_id: targetEvent?.event_id,
        event_ids: targetEvent ? [targetEvent.event_id] : undefined,
        day,
        period_id: periodId,
        room_id: explicitRoom?.room_id ?? null,
        clarification_prompt: 'Vyberte konkrétní událost (např. E:X1) a platný den s časem (např. úterý 9:45-11:15) nebo cílovou místnost.',
        next_step: 'CLARIFY',
        warnings: ['MOCK INTERPRETATION: bez jednoznačné události a slotu nelze připravit měkkou preferenci.'],
      };
    }
    const comp = ds.components.find(c => c.component_id === targetEvent.component_id);
    return {
      kind: 'SOFT_PREFERENCE',
      summary: `Měkká preference pro událost ${targetEvent.event_id} (${comp?.name ?? targetEvent.component_id}). Po potvrzení bude uložena jako připomínka (NOT_APPLIED v demo režimu).`,
      mock_interpretation: true,
      pattern_id: 'soft-preference-event',
      target_type: 'EVENT',
      target_id: targetEvent.event_id,
      target_label: comp ? `${targetEvent.event_id} — ${comp.name}` : targetEvent.event_id,
      event_ids: [targetEvent.event_id],
      day,
      period_id: periodId,
      room_id: explicitRoom?.room_id ?? null,
      next_step: 'FEEDBACK_FLOW',
      warnings: [
        'MOCK INTERPRETATION: deterministický ukázkový vzor (bez LLM).',
        'Potvrzení odešle měkkou připomínku do stávajícího toku připomínek; rozvrh se přímo nezmění.',
      ],
    };
  }

  return {
    kind: 'UNSUPPORTED',
    summary: 'Tento požadavek nespadá do podporovaných ukázkových vzorů mock asistenta.',
    mock_interpretation: true,
    pattern_id: null,
    next_step: 'NONE',
    warnings: [
      'MOCK INTERPRETATION: obecný český NLP výklad vyžaduje budoucí backendový interpret.',
      'Zkuste jeden z deklarovaných ukázkových vzorů výše.',
    ],
  };
}
