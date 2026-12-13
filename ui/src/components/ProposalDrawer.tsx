// Manual move proposal drawer (M08). Strictly read-only with respect to the committed board:
// submits a typed proposal to the mock adapter and displays ACCEPTED_AS_PROPOSAL / REJECTED / STALE_REVISION.
import { PaperPlaneRight, X } from '@phosphor-icons/react';
import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { Assignment, Dataset, Id, ManualProposalReply } from '../api/types';
import { DAY, fmtMin, slotText, t } from '../i18n';
import { errorText, newId } from '../store';
import { Badge, Dl, Notice } from './ui';

interface Props {
  open: boolean;
  onClose: () => void;
  ds: Dataset;
  runId: Id | null;
  boardRevision: number;
  board: Record<Id, Assignment>;
  eventId: Id | null;
  onRefreshContext?: () => void;
}

export function ProposalDrawer({ open, onClose, ds, runId, boardRevision, board, eventId, onRefreshContext }: Props) {
  const [day, setDay] = useState('');
  const [periodId, setPeriodId] = useState('');
  const [roomId, setRoomId] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState<ManualProposalReply | null>(null);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef(newId('proposal'));
  const panelRef = useRef<HTMLElement>(null);

  const current = eventId ? board[eventId] : undefined;
  const ev = eventId ? ds.events.find(e => e.event_id === eventId) : undefined;
  const comp = ev ? ds.components.find(c => c.component_id === ev.component_id) : undefined;
  const sec = ev ? ds.sections.find(s => s.section_id === ev.section_id) : undefined;

  // Reset form cleanly whenever context (eventId, runId, snapshot, revision) changes.
  useEffect(() => {
    if (!open || !eventId) return;
    setDay(current ? String(current.day) : String(ds.calendar.days[0] ?? ''));
    setPeriodId(current ? String(current.period_id) : String(ds.calendar.periods[0]?.period_id ?? ''));
    setRoomId(current ? current.room_id : (sec?.allowed_room_ids[0] ?? ds.rooms[0]?.room_id ?? ''));
    setReason('');
    setReply(null);
    setError(null);
    requestId.current = newId('proposal');
    panelRef.current?.focus();
  }, [open, eventId, runId, ds.snapshot_id, boardRevision]);

  if (!open || !eventId || !ev) return null;

  const periods = [...ds.calendar.periods].sort((a, b) => a.start_minute - b.start_minute);
  const proposedSlot =
    day !== '' && periodId !== '' && roomId
      ? { day: Number(day), period_id: Number(periodId), room_id: roomId }
      : null;
  const unchanged =
    !!current &&
    !!proposedSlot &&
    current.day === proposedSlot.day &&
    current.period_id === proposedSlot.period_id &&
    current.room_id === proposedSlot.room_id;

  const blocked =
    !runId
      ? 'Ruční návrh přesunu vyžaduje kontext běhu (např. aktivní běh nebo dokončený výsledek).'
      : !proposedSlot
        ? 'Vyberte den, periodu a místnost z kalendáře datasetu.'
        : unchanged
          ? 'Cílový slot je shodný se stávajícím přiřazením.'
          : busy
            ? 'Odesílám návrh…'
            : null;

  const submit = async () => {
    if (blocked || !runId || !proposedSlot || !api.proposeManualMove) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.proposeManualMove(runId, {
        request_id: requestId.current,
        snapshot_id: ds.snapshot_id,
        expected_board_revision: boardRevision,
        event_id: eventId,
        day: proposedSlot.day,
        period_id: proposedSlot.period_id,
        room_id: proposedSlot.room_id,
        reason: reason.trim() || undefined,
      });
      setReply(res);
      requestId.current = newId('proposal');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <aside
      ref={panelRef}
      tabIndex={-1}
      className="drawer"
      role="region"
      aria-label={`Ruční návrh přesunu pro ${eventId}`}
      onKeyDown={e => e.key === 'Escape' && onClose()}
    >
      <header className="panel-head">
        <h2>
          Ruční návrh přesunu <span className="mono">{eventId}</span>{' '}
          <Badge tone="warn">{t.app.mockBadge}</Badge>
        </h2>
        <button type="button" className="btn icon" aria-label="Zavřít návrh přesunu" onClick={onClose}>
          <X size={16} aria-hidden />
        </button>
      </header>

      <Notice tone="info">
        Formulář nikdy nepřepisuje potvrzený rozvrh přímo. Výsledkem je pouze neaplikovaný návrh nebo zamítnutí s důvodem (backend je autoritou).
      </Notice>

      <Dl
        items={[
          ['Dataset / snímek', <span className="mono">{ds.name} ({ds.snapshot_id})</span>],
          ['Běh / revize rozvrhu', runId ? <span className="mono">{runId} / rev {boardRevision}</span> : 'bez kontextu běhu'],
          ['Událost', `${comp?.name ?? eventId}${comp?.activity ? `, ${comp.activity}` : ''}, sekce ${sec?.name ?? ev.section_id}`],
          ['Před (aktuální potvrzený stav)', current ? `${slotText(current, ds)}${current.locked ? ' (tvrdý zámek)' : ''}` : 'Nepřiřazeno'],
          ['Po (navrhovaný slot)', proposedSlot ? slotText(proposedSlot, ds) : 'Nevybráno'],
        ]}
      />

      {current?.locked && (
        <Notice tone="warn">
          Událost <strong>{eventId}</strong> má importovaný <strong>tvrdý zámek (H11)</strong>. Odeslání návrhu bude kontrolovaně zamítnuto — změna tvrdého zámku vyžaduje novou revizi vstupního datasetu mimo UI.
        </Notice>
      )}

      <form
        onSubmit={e => {
          e.preventDefault();
          void submit();
        }}
      >
        <div className="toolbar">
          <div className="field">
            <label htmlFor="prop-day">Cílový den</label>
            <select id="prop-day" value={day} onChange={e => setDay(e.target.value)}>
              {ds.calendar.days.map(d => (
                <option key={d} value={d}>{DAY[d] ?? `Den ${d}`}</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="prop-period">Cílová perioda</label>
            <select id="prop-period" value={periodId} onChange={e => setPeriodId(e.target.value)}>
              {periods.map(p => (
                <option key={p.period_id} value={p.period_id}>
                  {fmtMin(p.start_minute)}-{fmtMin(p.end_minute)} (perioda {p.period_id})
                </option>
              ))}
            </select>
          </div>
          <div className="field grow">
            <label htmlFor="prop-room">Cílová místnost</label>
            <select id="prop-room" value={roomId} onChange={e => setRoomId(e.target.value)}>
              {ds.rooms.map(r => (
                <option key={r.room_id} value={r.room_id}>
                  {r.name} (kapacita {r.capacity})
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="field">
          <label htmlFor="prop-reason">Odůvodnění návrhu (nepovinné)</label>
          <textarea id="prop-reason" rows={2} value={reason} onChange={e => setReason(e.target.value)} autoComplete="off" />
        </div>

        <div className="actions">
          <button type="submit" className="btn primary" aria-disabled={!!blocked} aria-describedby="prop-why">
            <PaperPlaneRight size={16} aria-hidden /> Odeslat návrh přesunu (MOCK)
          </button>
          <button type="button" className="btn" onClick={onClose}>Zrušit</button>
          <span id="prop-why" className="help" role="status">{blocked}</span>
        </div>
      </form>

      {error && <Notice tone="danger">{error}</Notice>}
      {reply && (
        <Notice tone={reply.outcome === 'ACCEPTED_AS_PROPOSAL' ? 'ok' : reply.outcome === 'STALE_REVISION' ? 'warn' : 'danger'}>
          <strong>{reply.outcome}.</strong> {reply.message}
          {reply.outcome === 'STALE_REVISION' && onRefreshContext && (
            <p className="notice-action">
              <button type="button" className="btn" onClick={onRefreshContext}>Obnovit kontext rozvrhu</button>
            </p>
          )}
        </Notice>
      )}
    </aside>
  );
}
