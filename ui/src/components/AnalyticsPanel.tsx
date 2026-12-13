// Basic factual Analytics panel (M09). Used inside Dashboard and Result screens.
// Strictly derived from dataset/snapshot/events/validation; distinguishes 0 vs "nedostupné".
import { useMemo } from 'react';
import type { Dataset, RunEvent, RunSnapshot, Validation } from '../api/types';
import { computeRunAnalytics } from '../analytics/metrics';
import { t } from '../i18n';
import { Badge, Dl, Panel, TableScroll, val } from './ui';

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
          ['Chybějící události', <span className="num">{a.missing}</span>],
          ['Tvrdá porušení (validace)', <span className="num">{val(a.hardViolations)}</span>],
          ['Přesunuto proti referenci', <span className="num">{val(a.diffMoved)}</span>],
          [
            'Obsazenost room-slotů',
            a.roomSlotOccupancy ? (
              <span className="num" title={a.roomSlotOccupancy.definition}>
                {a.roomSlotOccupancy.occupiedDistinctRoomSlots}/{a.roomSlotOccupancy.knownAvailableRoomSlots} (
                {(a.roomSlotOccupancy.ratio * 100).toFixed(1)} %)
              </span>
            ) : (
              val(null)
            ),
          ],
          ['Nalezené / vyřešené konflikty (z událostí)', <span className="num">{a.conflictsFound} / {a.conflictsResolved}</span>],
          ['Zaznamenaná lidská rozhodnutí', <span className="num">{a.humanDecisions}</span>],
          ['Volání LLM / tokeny / latence', a.llmCalls == null && a.llmTokens == null ? val(null) : `${val(a.llmCalls)} / ${val(a.llmTokens)} / ${val(a.llmLatencyMs)}`],
          ['Náklady LLM (USD)', val(a.llmCostUsd)],
          ['Průměrné mezery studentů / přesuny budov', val(a.studentGapsAvg)],
        ]}
      />
      {a.roomSlotOccupancy && <p className="help">Definice obsazenosti: {a.roomSlotOccupancy.definition}</p>}
      <p className="help">Nehlášené LLM náklady, mezery a přesuny mezi budovami jsou zobrazeny jako „nedostupné“ (nikoli nula).</p>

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
