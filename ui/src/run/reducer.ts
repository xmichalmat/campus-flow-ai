import { TERMINAL, type RunEvent, type RunSnapshot } from '../api/types';

export type ApplyStatus = 'applied' | 'duplicate' | 'gap' | 'foreign';

// Applies one stream event to a snapshot. A pure function shared by the UI and the mock backend.
// duplicate = seq was already applied (ignore), gap = events are missing (reload the snapshot),
// foreign = late event of another run (ignore).
export function applyEvent(s: RunSnapshot, e: RunEvent): { snapshot: RunSnapshot; status: ApplyStatus } {
  if (e.run_id !== s.run_id) return { snapshot: s, status: 'foreign' };
  if (e.seq <= s.cursor) return { snapshot: s, status: 'duplicate' };
  if (e.seq !== s.cursor + 1) return { snapshot: s, status: 'gap' };

  const n: RunSnapshot = { ...s, cursor: e.seq, board_revision: e.board_revision, metrics: { ...s.metrics } };
  const p = e.payload;
  const inc = (k: 'solver_ops' | 'offers' | 'vetoes' | 'agreements') => {
    // A counter the backend does not report stays unavailable; the UI never starts counting on its own.
    if (n.metrics[k] != null) n.metrics[k] = n.metrics[k]! + 1;
  };
  const patchCase = (id: string, patch: object) => (n.conflicts = s.conflicts.map(c => (c.case_id === id ? { ...c, ...patch } : c)));

  switch (e.type) {
    case 'RUN_STATUS':
      n.status = p.status;
      if (TERMINAL.includes(p.status)) n.finished_at = e.timestamp;
      break;
    case 'PHASE_CHANGED':
      n.phase = p.phase;
      break;
    case 'AGENT_STATE':
      n.agents = s.agents.map(a => (a.agent_id === p.agent_id ? { ...a, state: p.state, action: p.action ?? null } : a));
      break;
    case 'SOLVER_REQUESTED':
      inc('solver_ops');
      break;
    case 'SOLVER_RESULT':
      // A result scoped to some events is partial and never becomes the solver status of the whole run.
      if (p.solver_status && !p.scope_event_ids?.length) n.solver_status = p.solver_status;
      break;
    case 'PROPOSAL_PUBLISHED':
      n.proposals = [...s.proposals.filter(x => x.proposal_id !== p.proposal_id), { proposal_id: p.proposal_id, agent_id: e.actor_id ?? '', assignments: p.assignments }];
      break;
    case 'TRANSACTION_COMMITTED': {
      // The only event that changes the committed board. The whole transaction is applied at once.
      const board = { ...s.board };
      const ids = new Set<string>();
      for (const a of p.assignments ?? []) {
        board[a.event_id] = a;
        ids.add(a.event_id);
      }
      n.board = board;
      n.proposals = s.proposals
        .map(x => ({ ...x, assignments: x.assignments.filter(a => !ids.has(a.event_id)) }))
        .filter(x => x.assignments.length);
      break;
    }
    case 'TRANSACTION_REJECTED':
      break; // a failed transaction does not change the committed state
    case 'CONFLICT_FOUND':
      n.conflicts = [...s.conflicts.filter(c => c.case_id !== p.case.case_id), p.case];
      break;
    case 'CONFLICT_UPDATED':
      patchCase(p.case_id, p.patch);
      break;
    case 'CONFLICT_RESOLVED':
      patchCase(p.case_id, { status: 'RESOLVED' });
      break;
    case 'HUMAN_INTERVENTION_REQUIRED':
      patchCase(p.case_id, { status: 'WAITING_FOR_HUMAN', escalated: true });
      break;
    case 'OFFER_MADE':
    case 'COUNTER_OFFER':
      inc('offers');
      break;
    case 'OFFER_REJECTED':
      inc('vetoes');
      break;
    case 'OFFER_ACCEPTED':
      inc('agreements');
      break;
    case 'VALIDATION_FINISHED':
      n.validation = p.validation;
      break;
    // Unknown types are only shown on the timeline.
  }
  return { snapshot: n, status: 'applied' };
}
