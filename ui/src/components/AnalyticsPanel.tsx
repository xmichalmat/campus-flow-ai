// Basic factual Analytics panel (M09). Used inside Dashboard and Result screens.
// Strictly derived from dataset/snapshot/events/validation; distinguishes 0 vs "nedostupné".
import { useMemo } from 'react';
import type { Dataset, RunEvent, RunSnapshot, Validation } from '../api/types';
import { computeRunAnalytics } from '../analytics/metrics';
import { t } from '../i18n';
import { Badge, Dl, Panel, TableScroll } from './ui';

interface Props {
  ds: Dataset;
  run: RunSnapshot;
  events: RunEvent[];
  validation?: Validation | null;
  title?: string;
}

export function AnalyticsPanel({ ds, run, events, validation, title = 'Základní analytika běhu' }: Props) {
  const a = useMemo(() => computeRunAnalytics(ds, run, events, validation ?? run.validation), [ds, run, events, validation]);

  return (
    <Panel title={title} actions={a.mock ? <Badge tone="warn">{t.app.mockBadge}</Badge> : undefined}>
      <Dl
        items={[
          ['Přiřazeno / celkem událostí', <span className="num">{a.assigned}/{a.total}</span>],
          ...(a.missing > 0 ? [['Chybějící události', <span className="num">{a.missing}</span>] as [string, React.ReactNode]] : []),
          ...(a.hardViolations != null ? [['Tvrdá porušení (validace)', <span className="num">{a.hardViolations}</span>] as [string, React.ReactNode]] : []),
          ...(a.diffMoved != null ? [['Přesunuto proti referenci', <span className="num">{a.diffMoved}</span>] as [string, React.ReactNode]] : []),
          ...(a.roomSlotOccupancy ? [[
            'Obsazenost učeben',
            <span className="num" title={a.roomSlotOccupancy.definition}>
              {a.roomSlotOccupancy.occupiedDistinctRoomSlots}/{a.roomSlotOccupancy.knownAvailableRoomSlots} (
              {(a.roomSlotOccupancy.ratio * 100).toFixed(1)} %)
            </span>,
          ] as [string, React.ReactNode]] : []),
          ...(a.llmCalls != null ? [['Volání místního LLM', <span className="num">{a.llmCalls}</span>] as [string, React.ReactNode]] : []),
          ...(a.llmTokens != null ? [['Tokeny LLM', <span className="num">{a.llmTokens}</span>] as [string, React.ReactNode]] : []),
          ...(a.llmLatencyMs != null ? [['Latence LLM', <span className="num">{a.llmLatencyMs} ms</span>] as [string, React.ReactNode]] : []),
          ...(a.llmCostUsd != null ? [['Náklady LLM (USD)', <span className="num">{a.llmCostUsd}</span>] as [string, React.ReactNode]] : []),
          ...(a.studentGapsAvg != null ? [['Průměrné mezery studentů', <span className="num">{a.studentGapsAvg}</span>] as [string, React.ReactNode]] : []),
        ]}
      />
      {a.roomSlotOccupancy && <p className="help">Definice obsazenosti: {a.roomSlotOccupancy.definition}</p>}

      {a.agentCounts.length > 0 && (
        <>
          <h3>Rozpad událostí podle agentů</h3>
          <TableScroll>
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Agent</th>
                  <th scope="col">Role</th>
                  <th scope="col">Zaměření</th>
                  <th scope="col">Vlastněné události</th>
                  <th scope="col">Přiřazené</th>
                  <th scope="col">Akce v logu</th>
                </tr>
              </thead>
              <tbody>
                {a.agentCounts.map(ag => (
                  <tr key={ag.agent_id}>
                    <td className="mono">{ag.agent_id}</td>
                    <td>{ag.role === 'arbiter' ? 'Nezávislý arbitr' : 'Plánovací agent'}</td>
                    <td>{ag.topic}</td>
                    <td className="num">{ag.role === 'arbiter' ? '0 (nevlastní)' : ag.ownedEvents}</td>
                    <td className="num">{ag.role === 'arbiter' ? '0' : ag.assignedOwnedEvents}</td>
                    <td className="num">{ag.loggedActions}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
        </>
      )}
    </Panel>
  );
}
