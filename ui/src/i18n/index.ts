// Localisation layer. Every user-facing string lives in a locale folder (./cs); components read it
// through `t`. This module adds formatting helpers and maps backend codes to labels. Internal
// English code names stay visible in the developer details.
import type { Assignment, Dataset, RunEvent } from '../api/types';
import { cs } from './cs';

// To add a language, create a sibling of ./cs that satisfies `Locale` and select it here.
export type Locale = typeof cs;
export const t: Locale = cs;

export const DAY = t.common.days;
export const DAY_SHORT = t.common.daysShort;
export const NA = t.common.unavailable;

export const fmtMin = (m: number) => `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`;
const timeFormat = new Intl.DateTimeFormat(t.common.locale, { timeStyle: 'medium' });
export const fmtTime = (iso: string) => iso ? timeFormat.format(new Date(iso)) : '';
export const fmtDuration = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

export type LabelGroup = keyof Locale['codes'];
// An unknown code is shown exactly as the backend sent it; a missing value as "unavailable".
export const label = (group: LabelGroup, key: string | null | undefined): string => (key == null ? NA : (t.codes[group] as Record<string, string>)[key] ?? key);
export const keys = (group: LabelGroup) => Object.keys(t.codes[group]);

export function slotText(a: Pick<Assignment, 'day' | 'period_id' | 'room_id'>, ds: Dataset | null): string {
  const p = ds?.calendar.periods.find(x => x.period_id === a.period_id);
  const room = ds?.rooms.find(r => r.room_id === a.room_id)?.name ?? a.room_id;
  return `${DAY_SHORT[a.day] ?? a.day} ${p ? `${fmtMin(p.start_minute)}-${fmtMin(p.end_minute)}` : t.common.period(a.period_id)}, ${room}`;
}

export type Kind = keyof Locale['codes']['kind'];
export type Tone = 'info' | 'ok' | 'warn' | 'danger';
const KIND: Record<string, Kind> = {
  PROPOSAL_PUBLISHED: 'board', TRANSACTION_COMMITTED: 'board', TRANSACTION_REJECTED: 'board',
  CONFLICT_FOUND: 'conflict', CONFLICT_UPDATED: 'conflict', CONFLICT_RESOLVED: 'conflict',
  OFFER_MADE: 'negotiation', OFFER_REJECTED: 'negotiation', COUNTER_OFFER: 'negotiation', OFFER_ACCEPTED: 'negotiation', COALITION_INVITE: 'negotiation',
  ARBITRATION_STARTED: 'arbitration', ARBITRATION_DECISION: 'arbitration',
  SOLVER_REQUESTED: 'solver', SOLVER_RESULT: 'solver',
  HUMAN_INTERVENTION_REQUIRED: 'human', HUMAN_DECISION: 'human',
  AGENT_STATE: 'agent',
};
export const kindOf = (e: RunEvent): Kind => KIND[e.type] ?? 'lifecycle';
export function toneOf(e: RunEvent): Tone {
  if (e.type === 'HUMAN_INTERVENTION_REQUIRED' || (e.type === 'RUN_STATUS' && e.payload.status === 'FAILED')) return 'danger';
  if (e.type === 'CASE_PENDING' || e.payload.status === 'INFEASIBLE' || e.payload.status === 'CONFLICT_ATTEMPT_LIMIT') return 'warn';
  if (e.type === 'LAST_CHANCE_SEARCH' && e.payload.status === 'COMMITTED') return 'ok';
  if (e.payload.status === 'COMMITTED' || e.payload.status === 'FEASIBLE' || e.payload.status === 'SCOPED_FEASIBLE') return 'ok';
  if (['OFFER_REJECTED', 'TRANSACTION_REJECTED', 'CONFLICT_FOUND'].includes(e.type)) return 'warn';
  if (e.type === 'SOLVER_RESULT' && !['FEASIBLE', 'OPTIMAL'].includes(e.payload.solver_status)) return 'warn';
  if (e.type === 'HUMAN_DECISION' && e.payload.state === 'REJECTED') return 'warn';
  if (['TRANSACTION_COMMITTED', 'CONFLICT_RESOLVED', 'OFFER_ACCEPTED'].includes(e.type)) return 'ok';
  return 'info';
}

const LIVE_STAGE_LABELS: Record<string, string> = {
  OWNER_STRATEGY: 'Volba strategie agenta',
  OWNER_SOLVE: 'Plánování výuky vlastníka',
  OWNER_RELAX_SEARCH: 'Rozšíření hledání mimo časovou preferenci',
  COALITION: 'Koaliční hledání s dalšími vlastníky',
  SEMANTIC_COALITION: 'Vyjednávání s jiným vlastníkem',
  PARTIAL_SCOPE: 'Částečné umístění události',
  RESIDUAL_REQUEUED: 'Zbývající události vráceny do fronty',
  CASE_PENDING: 'Konflikt odložen k dalšímu řešení',
  LAST_CHANCE_SEARCH: 'Automatické hledání volných termínů',
  FEASIBILITY_END: 'Dokončení fáze přiřazování',
  QUALITY_STRATEGY: 'Volba strategie optimalizace',
  QUALITY_SOLVE: 'Optimalizace kvality rozvrhu',
  QUALITY_END: 'Dokončení optimalizace kvality',
  CASE_DIAGNOSIS: 'Průzkum možností řešení konfliktu',
  DIAGNOSTIC_PROBE: 'Ověření varianty konfliktu',
  ADVISORY_VOTE: 'Hlas poradního panelu',
  ADVISORY_PANEL: 'Výsledek poradního panelu',
  RECOVERY_ROUND_GRANTED: 'Povoleno další kolo hledání',
  RECOVERY_PROBE: 'Pokus v dalším kole hledání',
  RECOVERY_ROUND_END: 'Konec dalšího kola hledání',
  CASE_CANDIDATE: 'Použití doporučeného řešení',
  MANUAL_SCOPE_DEFERRED: 'Vynechání konfliktní události',
  SCOPED_CONTINUATION_START: 'Pokračování plánování v upraveném rozsahu',
  INTERRUPTED_OPERATION: 'Přerušený pokus po restartu',
};

const LIVE_STATUS_LABELS: Record<string, string> = {
  ACCEPTED: 'Přijato',
  COMMITTED: 'Uloženo do rozvrhu',
  FEASIBLE: 'Vše umístěno',
  SCOPED_FEASIBLE: 'Upravený rozsah dokončen',
  INFEASIBLE: 'V tomto rozsahu nenalezeno řešení',
  UNKNOWN: 'Časový limit pokusu',
  HUMAN_HANDOFF: 'Vyžaduje rozhodnutí uživatele',
  CONFLICT_ATTEMPT_LIMIT: 'Vyčerpány automatické pokusy',
  NO_PROGRESS: 'Beze změny',
  LOCAL_STAGNATION: 'Lokální optimum',
  NOT_APPLICABLE: 'Není potřeba',
  SCOPE_DENIED: 'Bez souhlasu vlastníka',
  CONSENT_DENIED: 'Bez souhlasu dotčené strany',
  READY: 'Připraveno',
  SCOPED_REVIEW: 'Upravený rozsah dokončen',
  RUNNING: 'Probíhá',
  PAUSED: 'Pozastaveno',
  CANCELLED: 'Zastaveno',
  VALID: 'Platný hlas',
  UNANIMOUS: 'Jednomyslná shoda',
  MAJORITY: 'Většinová shoda',
  NO_CONSENSUS: 'Bez shody',
  PANEL_NOT_REQUIRED: 'Panel není potřeba',
  OWNER_LIMIT: 'Limit přesunů vlastníka',
  OPERATION_LIMIT: 'Limit operací',
  WALL_LIMIT: 'Časový limit',
  MOVE_LIMIT: 'Limit přesunů',
  NO_QUALITY_GAIN: 'Bez zlepšení kvality',
  GROUP_FAIRNESS: 'Limit spravedlnosti skupiny',
  INDIVIDUAL_FAIRNESS: 'Limit spravedlnosti účastníka',
};

const CHOICE_LABELS: Record<string, string> = {
  OPEN: 'plná doména',
  EARLY: 'dřívější bloky dne',
  RANKED: 'heuristické pořadí',
};

// Short description of an event and its outcome for the timeline.
export function describe(e: RunEvent, ds: Dataset | null): { text: string; result: string } {
  const p = e.payload;
  const tl = t.timeline;
  if (typeof p.backend_source === 'string') {
    let text = LIVE_STAGE_LABELS[e.type] ?? e.type;
    if (e.type === 'LAST_CHANCE_SEARCH') {
      const phaseLabel = p.phase === 'CONFLICT_CLOSURE' ? 'přesun blokující události' : 'volný termín';
      text = `${text} (${phaseLabel})`;
    }
    const parts: string[] = [];
    if (p.status) parts.push(LIVE_STATUS_LABELS[String(p.status)] ?? String(p.status));
    if (p.choice) parts.push(CHOICE_LABELS[String(p.choice)] ?? String(p.choice));
    if (p.model) parts.push(String(p.model));
    if (typeof p.newly_assigned === 'number' && p.newly_assigned > 0) parts.push(`+${p.newly_assigned} událostí`);
    const dev = p.preference_deviations as { outside_teacher_preferred?: string[]; outside_early_slots?: string[]; relocated_events?: string[] } | undefined;
    if (dev?.outside_teacher_preferred?.length) parts.push(`mimo preferované časy (${dev.outside_teacher_preferred.length})`);
    if (dev?.relocated_events?.length) parts.push(`přesunuto ${dev.relocated_events.length}`);
    return { text, result: parts.join(' · ') };
  }
  const slots = (xs: Assignment[] = []) => xs.map(x => `${x.event_id} (${slotText(x, ds)})`).join('; ');
  const ids = (xs: string[] = []) => xs.join(', ');
  switch (e.type) {
    case 'RUN_STATUS': return { text: tl.runStatus, result: label('runStatus', p.status) };
    case 'PHASE_CHANGED': return { text: tl.phaseChanged, result: label('phase', p.phase) };
    case 'AGENT_STATE': return { text: p.action ?? tl.agentState, result: label('agentState', p.state) };
    case 'SOLVER_REQUESTED': return { text: tl.solverRequested(p.tool ?? tl.solverFallbackName, ids(p.scope_event_ids) || tl.wholeSchedule), result: tl.sent };
    case 'SOLVER_RESULT': return { text: tl.solverResult(ids(p.scope_event_ids) || tl.wholeSchedule), result: label('solverStatus', p.solver_status) };
    case 'PROPOSAL_PUBLISHED': return { text: tl.proposalPublished(slots(p.assignments)), result: tl.proposalNotCommitted };
    case 'TRANSACTION_COMMITTED': return { text: tl.transaction(p.transaction_id, slots(p.assignments)), result: tl.committed(e.board_revision) };
    case 'TRANSACTION_REJECTED': return { text: tl.transactionFor(p.transaction_id, ids(p.event_ids)), result: tl.rejected(p.reason_code) };
    case 'CONFLICT_FOUND': return { text: tl.conflictFound(label('caseType', p.case?.type), ids(p.case?.event_ids)), result: p.case?.rule ?? NA };
    case 'CONFLICT_UPDATED': return { text: p.patch?.last_failure ?? tl.caseUpdated, result: p.patch?.attempts ? tl.attempt(p.patch.attempts.used, p.patch.attempts.limit) : label('caseStatus', p.patch?.status) };
    case 'CONFLICT_RESOLVED': return { text: tl.conflictResolved, result: tl.resolved };
    case 'OFFER_MADE': return { text: tl.offer(p.offer_id, p.to_agent_id, slots(p.assignments)), result: tl.awaitingReply };
    case 'COUNTER_OFFER': return { text: tl.counterOffer(p.offer_id, p.to_agent_id, slots(p.assignments)), result: tl.replaces(p.replaces_offer_id) };
    case 'OFFER_REJECTED': return { text: tl.offerVetoed(p.offer_id, ids(p.event_ids)), result: p.reason_code ?? NA };
    case 'OFFER_ACCEPTED': return { text: tl.offerAccepted(p.offer_id), result: tl.agreement };
    case 'COALITION_INVITE': return { text: tl.coalitionInvite(ids(p.member_agent_ids)), result: tl.coalition };
    case 'ARBITRATION_STARTED': return { text: tl.arbitrationStarted, result: tl.inProgress };
    case 'ARBITRATION_DECISION': return { text: tl.arbitrationDecision, result: p.outcome ?? NA };
    case 'HUMAN_INTERVENTION_REQUIRED': return { text: tl.humanRequired, result: p.reason_code ?? NA };
    case 'HUMAN_DECISION': return { text: tl.humanDecision, result: label('decisionState', p.state) };
    case 'VALIDATION_FINISHED': {
      const v = p.validation;
      return { text: tl.finalValidation, result: v ? tl.validationSummary(v.assigned, v.total, v.hard_violations.length) : NA };
    }
    default: return { text: e.type, result: '' };
  }
}
