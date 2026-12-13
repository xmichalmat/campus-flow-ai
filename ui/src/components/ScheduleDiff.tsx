// Schedule diff presentation panel (M03). Shows counts, changed-only filter and before/after table.
import { ArrowsLeftRight } from '@phosphor-icons/react';
import { useMemo, useState } from 'react';
import type { Assignment, Dataset, Id } from '../api/types';
import { computeScheduleDiff, type DiffCategory, type DiffMeta } from '../diff/scheduleDiff';
import { slotText } from '../i18n';
import { Badge, Dl, ICON, Notice, Panel, TableScroll, type Tone } from './ui';

interface Props {
  ds: Dataset;
  board: Record<Id, Assignment>;
  reference: Record<Id, Assignment> | null | undefined;
  meta?: DiffMeta;
  onSelectEvent?: (event_id: Id) => void;
  title?: string;
}

const CAT_LABEL: Record<DiffCategory, { text: string; tone: Tone }> = {
  unchanged: { text: 'Beze změny', tone: 'neutral' },
  moved: { text: 'Přesunuto', tone: 'info' },
  newly_assigned: { text: 'Nově přiřazeno', tone: 'ok' },
  unassigned: { text: 'Odebráno přiřazení', tone: 'danger' },
  still_unassigned: { text: 'Stále nepřiřazeno', tone: 'warn' },
};

export function ScheduleDiff({ ds, board, reference, meta, onSelectEvent, title = 'Rozdíly oproti referenčnímu rozvrhu' }: Props) {
  const [changedOnly, setChangedOnly] = useState(true);
  const diff = useMemo(() => computeScheduleDiff(ds, board, reference, meta), [ds, board, reference, meta]);
  const compById = useMemo(() => new Map(ds.components.map(c => [c.component_id, c])), [ds.components]);
  const evById = useMemo(() => new Map(ds.events.map(e => [e.event_id, e])), [ds.events]);

  if (!diff.available) {
    return (
      <Panel title={title}>
        <Notice tone="info">{diff.message}</Notice>
      </Panel>
    );
  }

  const shown = changedOnly ? diff.changedEntries : diff.entries;

  return (
    <Panel title={`${title} (${diff.counts.totalChanged})`}>
      <Dl
        items={[
          ['Referenční základ', diff.referenceLabel],
          ['Změněno celkem', <span className="num">{diff.counts.totalChanged}</span>],
          ['Přesunuto', <span className="num">{diff.counts.moved}</span>],
          ['Nově přiřazeno', <span className="num">{diff.counts.newly_assigned}</span>],
          ['Odebráno přiřazení', <span className="num">{diff.counts.unassigned}</span>],
          ['Beze změny', <span className="num">{diff.counts.unchanged}</span>],
        ]}
      />
      {(diff.unknownBoardEventIds.length > 0 || diff.unknownReferenceEventIds.length > 0) && (
        <Notice tone="warn">
          Nalezena neznámá ID událostí mimo aktuální dataset (board: {diff.unknownBoardEventIds.length}, reference: {diff.unknownReferenceEventIds.length}).
        </Notice>
      )}
      <label className="check">
        <input type="checkbox" checked={changedOnly} onChange={e => setChangedOnly(e.target.checked)} />
        Zobrazit pouze změněné události ({diff.changedEntries.length})
      </label>
      {shown.length === 0 ? (
        <p className="empty">Žádné rozdíly k zobrazení.</p>
      ) : (
        <TableScroll>
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Událost</th>
                <th scope="col">Komponenta</th>
                <th scope="col">Stav</th>
                <th scope="col">Původní slot</th>
                <th scope="col">Nový slot</th>
                {onSelectEvent && <th scope="col">Detail</th>}
              </tr>
            </thead>
            <tbody>
              {shown.map(entry => {
                const ev = evById.get(entry.event_id);
                const comp = ev ? compById.get(ev.component_id) : undefined;
                const badge = CAT_LABEL[entry.category];
                return (
                  <tr key={entry.event_id}>
                    <td className="mono">{entry.event_id}</td>
                    <td>{comp ? [comp.name, comp.activity].filter(Boolean).join(', ') : 'nedostupné'}</td>
                    <td>
                      <Badge tone={badge.tone} icon={entry.category === 'moved' ? <ArrowsLeftRight {...ICON} /> : undefined}>
                        {badge.text}
                      </Badge>
                      {entry.category === 'moved' && (
                        <span className="small muted block">
                          {[entry.timeChanged ? 'čas' : null, entry.roomChanged ? 'místnost' : null].filter(Boolean).join(' + ')}
                        </span>
                      )}
                    </td>
                    <td>{entry.from ? slotText(entry.from, ds) : 'Nepřiřazeno'}</td>
                    <td>{entry.to ? slotText(entry.to, ds) : 'Nepřiřazeno'}</td>
                    {onSelectEvent && (
                      <td>
                        <button type="button" className="btn" onClick={() => onSelectEvent(entry.event_id)}>
                          Zobrazit
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableScroll>
      )}
    </Panel>
  );
}
