// Accessible SVG + list communication graph derived strictly from recorded run events (M09).
// Never invents edges; clearly separates planner agents, coordinator, arbiter and validator.
import { useMemo } from 'react';
import { extractCommunicationEdges } from '../analytics/graph';
import type { Dataset, Id, RunEvent, RunSnapshot } from '../api/types';
import { label } from '../i18n';
import { Badge } from './ui';

export { extractCommunicationEdges };

export function AgentGraph({ ds, run, events }: { ds: Dataset; run: RunSnapshot; events: RunEvent[] }) {
  const edges = useMemo(() => extractCommunicationEdges(events), [events]);

  const nodes = useMemo(() => {
    const list: { id: Id; labelText: string; role: string }[] = [
      { id: 'coordinator', labelText: 'Koordinátor', role: 'protokol' },
      { id: 'validator', labelText: 'Validátor', role: 'ověření' },
      ...ds.agents.map(a => ({
        id: a.agent_id,
        labelText: a.agent_id,
        role: a.role === 'arbiter' ? 'arbitr' : 'agent + lok. solver',
      })),
    ];
    if (events.some(e => e.actor_id === 'human' || e.type === 'HUMAN_INTERVENTION_REQUIRED')) {
      list.push({ id: 'human', labelText: 'Operátor', role: 'lidský zásah' });
    }
    return list;
  }, [ds.agents, events]);

  if (!run.agents.length) return null;

  const W = 520;
  const H = 220;
  const cx = W / 2;
  const cy = H / 2;
  const rx = 190;
  const ry = 76;
  const pos = new Map<Id, { x: number; y: number }>();
  nodes.forEach((n, i) => {
    const angle = (2 * Math.PI * i) / Math.max(1, nodes.length) - Math.PI / 2;
    pos.set(n.id, { x: cx + Math.cos(angle) * rx, y: cy + Math.sin(angle) * ry });
  });

  return (
    <details className="agent-graph">
      <summary>
        Komunikační vazby ze zaznamenaných událostí ({edges.length}) <Badge tone="info">telemetrie</Badge>
      </summary>
      <p className="help">
        Zobrazuje výhradně vazby doložené ze streamu událostí (bez vymyšlených hran). Agent není LLM — plánovací agenti vlastní lokální solver; koordinátor řídí protokol.
      </p>
      {edges.length === 0 ? (
        <p className="empty">Zatím nebyly zaznamenány žádné komunikační hrany mezi aktéry.</p>
      ) : (
        <>
          <svg
            className="graph-svg"
            viewBox={`0 0 ${W} ${H}`}
            role="img"
            aria-label={`Graf zaznamenané komunikace: ${nodes.length} aktérů, ${edges.length} vazeb`}
          >
            {edges.map(ed => {
              const p1 = pos.get(ed.from);
              const p2 = pos.get(ed.to);
              if (!p1 || !p2) return null;
              const mx = (p1.x + p2.x) / 2;
              const my = (p1.y + p2.y) / 2;
              return (
                <g key={`${ed.from}->${ed.to}`}>
                  <line x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} className="graph-edge" />
                  <text x={mx} y={my - 4} textAnchor="middle" className="graph-edge-label">
                    {ed.count}×
                  </text>
                </g>
              );
            })}
            {nodes.map(n => {
              const p = pos.get(n.id)!;
              return (
                <g key={n.id} transform={`translate(${p.x}, ${p.y})`}>
                  <rect x={-52} y={-18} width={104} height={36} rx={6} className="graph-node" />
                  <text x={0} y={-2} textAnchor="middle" className="graph-node-title">{n.labelText}</text>
                  <text x={0} y={12} textAnchor="middle" className="graph-node-role">{n.role}</text>
                </g>
              );
            })}
          </svg>
          <ul className="plain small">
            {edges.map(ed => (
              <li key={`${ed.from}->${ed.to}`}>
                <span className="mono">{label('actor', ed.from)}</span> → <span className="mono">{label('actor', ed.to)}</span>: {ed.count}× ({ed.kinds.join(', ')})
              </li>
            ))}
          </ul>
        </>
      )}
    </details>
  );
}
