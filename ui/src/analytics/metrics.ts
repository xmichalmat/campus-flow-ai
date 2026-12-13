// Basic factual analytics derived strictly from dataset, snapshot, validation, diff and events (M09).
// Never fabricates metrics; explicitly distinguishes 0 from null ("nedostupné").

import type { Dataset, Id, RunEvent, RunSnapshot, Validation } from '../api/types';
import { computeScheduleDiff } from '../diff/scheduleDiff';

export interface AgentEventCount {
  agent_id: Id;
  topic: string;
  role: 'planner' | 'arbiter';
  ownedEvents: number;
  assignedOwnedEvents: number;
  loggedActions: number;
}

export interface RoomSlotOccupancy {
  occupiedDistinctRoomSlots: number;
  knownAvailableRoomSlots: number;
  ratio: number; // 0..1
  definition: string;
}

export interface RunAnalytics {
  assigned: number;
  total: number;
  missing: number;
  hardViolations: number | null; // null if validation has not run
  diffMoved: number | null; // null if no compatible reference
  diffTotalChanged: number | null;
  roomSlotOccupancy: RoomSlotOccupancy | null; // null when denominator is 0/unknown
  agentCounts: AgentEventCount[];
  conflictsFound: number;
  conflictsResolved: number;
  humanDecisions: number;
  // Unprovided metrics remain null ("nedostupné"), never 0:
  llmCalls: number | null;
  llmTokens: number | null;
  llmLatencyMs: number | null;
  llmCostUsd: number | null;
  studentGapsAvg: number | null;
  buildingTransfersCount: number | null;
  mock: boolean;
}

export function computeRunAnalytics(
  ds: Dataset,
  run: RunSnapshot,
  events: RunEvent[],
  validation: Validation | null = run.validation,
): RunAnalytics {
  const uniqueEvents = new Map(ds.events.map(e => [e.event_id, e]));
  const total = uniqueEvents.size;
  let assigned = 0;
  const distinctRoomSlots = new Set<string>();

  for (const ev of uniqueEvents.values()) {
    const a = run.board[ev.event_id];
    if (a) {
      assigned += 1;
      distinctRoomSlots.add(`${a.day}/${a.period_id}/${a.room_id}`);
    }
  }
  const missing = total - assigned;

  const knownAvailableRoomSlots = ds.rooms.length * ds.calendar.days.length * ds.calendar.periods.length;
  const roomSlotOccupancy: RoomSlotOccupancy | null =
    knownAvailableRoomSlots > 0
      ? {
          occupiedDistinctRoomSlots: distinctRoomSlots.size,
          knownAvailableRoomSlots,
          ratio: distinctRoomSlots.size / knownAvailableRoomSlots,
          definition: 'Počet obsazených unikátních kombinací (den × perioda × místnost) dělený součinem známých místností, dnů a period v kalendáři (bez matice nedostupnosti).',
        }
      : null;

  const diff = computeScheduleDiff(ds, run.board, run.reference);

  const compOwner = new Map(ds.components.map(c => [c.component_id, c.owner_agent_id]));
  const actionsByActor = new Map<Id, number>();
  let conflictsFound = 0;
  let conflictsResolved = 0;
  let humanDecisions = 0;

  for (const e of events) {
    if (e.actor_id && e.type !== 'AGENT_STATE') {
      actionsByActor.set(e.actor_id, (actionsByActor.get(e.actor_id) ?? 0) + 1);
    }
    if (e.type === 'CONFLICT_FOUND') conflictsFound += 1;
    if (e.type === 'CONFLICT_RESOLVED') conflictsResolved += 1;
    if (e.type === 'HUMAN_DECISION' && (e.payload?.state === 'APPLIED' || e.payload?.state === 'REJECTED' || e.payload?.state === 'REQUIRES_NEW_RUN')) {
      humanDecisions += 1;
    }
  }

  const agentCounts: AgentEventCount[] = ds.agents.map(ag => {
    let ownedEvents = 0;
    let assignedOwnedEvents = 0;
    if (ag.role !== 'arbiter') {
      for (const ev of uniqueEvents.values()) {
        if (compOwner.get(ev.component_id) === ag.agent_id) {
          ownedEvents += 1;
          if (run.board[ev.event_id]) assignedOwnedEvents += 1;
        }
      }
    }
    return {
      agent_id: ag.agent_id,
      topic: ag.topic,
      role: ag.role,
      ownedEvents,
      assignedOwnedEvents,
      loggedActions: actionsByActor.get(ag.agent_id) ?? 0,
    };
  });

  return {
    assigned,
    total,
    missing,
    hardViolations: validation ? validation.hard_violations.length : null,
    diffMoved: diff.available ? diff.counts.moved : null,
    diffTotalChanged: diff.available ? diff.counts.totalChanged : null,
    roomSlotOccupancy,
    agentCounts,
    conflictsFound,
    conflictsResolved,
    humanDecisions,
    llmCalls: run.metrics.llm_calls,
    llmTokens: run.metrics.llm_tokens,
    llmLatencyMs: run.metrics.llm_latency_ms,
    llmCostUsd: null,
    studentGapsAvg: null,
    buildingTransfersCount: null,
    mock: run.mock,
  };
}
