// Pure communication edge extractor derived strictly from recorded run events (M09).
import type { Id, RunEvent } from '../api/types';

export interface CommunicationEdge {
  from: Id;
  to: Id;
  count: number;
  kinds: string[];
}

export function extractCommunicationEdges(events: RunEvent[]): CommunicationEdge[] {
  const map = new Map<string, { from: Id; to: Id; count: number; kinds: Set<string> }>();
  const add = (from: Id, to: Id, kind: string) => {
    if (!from || !to || from === to) return;
    const key = `${from}->${to}`;
    const existing = map.get(key);
    if (existing) {
      existing.count += 1;
      existing.kinds.add(kind);
    } else {
      map.set(key, { from, to, count: 1, kinds: new Set([kind]) });
    }
  };

  for (const e of events) {
    const actor = e.actor_id;
    if (!actor) continue;
    if ((e.type === 'OFFER_MADE' || e.type === 'COUNTER_OFFER') && typeof e.payload?.to_agent_id === 'string') {
      add(actor, e.payload.to_agent_id, e.type === 'COUNTER_OFFER' ? 'protinabídka' : 'nabídka');
    } else if (e.type === 'COALITION_INVITE' && Array.isArray(e.payload?.member_agent_ids)) {
      for (const member of e.payload.member_agent_ids) {
        if (typeof member === 'string' && member !== actor) add(actor, member, 'koalice');
      }
    } else if (e.type === 'TRANSACTION_COMMITTED' || e.type === 'TRANSACTION_REJECTED') {
      add(actor, 'coordinator', e.type === 'TRANSACTION_COMMITTED' ? 'transakce' : 'odmítnutá tx');
    } else if (e.type === 'HUMAN_INTERVENTION_REQUIRED') {
      add(actor, 'human', 'eskalace');
    } else if (e.type === 'HUMAN_DECISION' && e.payload?.state === 'APPLIED') {
      add('human', 'coordinator', 'rozhodnutí');
    }
  }

  return [...map.values()]
    .map(v => ({ from: v.from, to: v.to, count: v.count, kinds: [...v.kinds] }))
    .sort((a, b) => b.count - a.count || a.from.localeCompare(b.from));
}
