// Mock Schedule Assistant Drawer (M08).
// Explicitly marked MOCK INTERPRETATION: uses deterministic demo patterns over the active dataset,
// NEVER calls any LLM provider, NEVER mutates dataset or board directly.
// Hard availability changes end as NEEDS_NEW_DATASET; soft preferences enter the existing feedback flow (NOT_APPLIED).
import { CheckCircle, Sparkle, X } from '@phosphor-icons/react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { api } from '../api';
import type { AssistantInterpretation, Dataset, Feedback, Id } from '../api/types';
import { ASSISTANT_DEMO_EXAMPLES } from '../assistant/parser';
import { DAY, fmtMin, t } from '../i18n';
import { errorText, newId } from '../store';
import { Badge, Dl, Notice } from './ui';

interface Props {
  open: boolean;
  onClose: () => void;
  ds: Dataset;
  runId: Id | null;
  boardRevision: number;
  contextEventId?: Id | null;
  onFeedbackCreated?: (fb: Feedback) => void;
}

export function AssistantDrawer({ open, onClose, ds, runId, boardRevision, contextEventId, onFeedbackCreated }: Props) {
  const [text, setText] = useState('');
  const [interp, setInterp] = useState<AssistantInterpretation | null>(null);
  const [editDay, setEditDay] = useState('');
  const [editPeriod, setEditPeriod] = useState('');
  const [editRoom, setEditRoom] = useState('');
  const [editEventId, setEditEventId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<{ tone: 'ok' | 'warn' | 'info'; text: string } | null>(null);
  const capturedContext = useRef<{ snapshotId: Id; runId: Id | null; rev: number }>({
    snapshotId: ds.snapshot_id,
    runId,
    rev: boardRevision,
  });
  const panelRef = useRef<HTMLElement>(null);

  // Reset interpretation whenever context changes so stale interpretations cannot be submitted on a new run/revision.
  useEffect(() => {
    setInterp(null);
    setOutcome(null);
    setError(null);
    capturedContext.current = { snapshotId: ds.snapshot_id, runId, rev: boardRevision };
  }, [ds.snapshot_id, runId, boardRevision, contextEventId]);

  useEffect(() => {
    if (open) panelRef.current?.focus();
  }, [open]);

  if (!open) return null;

  const periods = [...ds.calendar.periods].sort((a, b) => a.start_minute - b.start_minute);
  const contextChanged =
    capturedContext.current.snapshotId !== ds.snapshot_id ||
    capturedContext.current.runId !== runId ||
    capturedContext.current.rev !== boardRevision;

  const runParse = async (inputText: string) => {
    if (!api.parseAssistantQuery) return;
    setBusy(true);
    setError(null);
    setOutcome(null);
    capturedContext.current = { snapshotId: ds.snapshot_id, runId, rev: boardRevision };
    try {
      const res = await api.parseAssistantQuery({
        snapshot_id: ds.snapshot_id,
        run_id: runId,
        board_revision: boardRevision,
        text: inputText,
        context_event_id: contextEventId ?? null,
      });
      setInterp(res);
      setEditDay(res.day != null ? String(res.day) : '');
      setEditPeriod(res.period_id != null ? String(res.period_id) : '');
      setEditRoom(res.room_id ?? '');
      setEditEventId(res.event_ids?.[0] ?? contextEventId ?? '');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const confirm = async () => {
    if (!interp) return;
    if (contextChanged) {
      setError('Kontext rozvrhu nebo revize se změnil. Spusťte prosím interpretaci znovu.');
      return;
    }

    if (interp.kind === 'HARD_UNAVAILABILITY') {
      // Conservative UI 1.1 resolution for UI-011: never mutates dataset or board!
      setOutcome({
        tone: 'warn',
        text: 'NEEDS_NEW_DATASET: Požadavek na tvrdou nedostupnost byl zaznamenán pouze jako strukturované doporučení. Aktivní dataset ani rozvrh nebyly změněny — upravte vstupní data v přípravné aplikaci a importujte novou revizi.',
      });
      return;
    }

    if (interp.kind === 'SOFT_PREFERENCE') {
      if (!runId) {
        setError('Uložení měkké preference jako připomínky vyžaduje existující běh (otevřete asistenta z kontextu běhu nebo výsledku).');
        return;
      }
      if (!editEventId || !ds.events.some(e => e.event_id === editEventId)) {
        setError('Vyberte platné ID události z aktivního datasetu.');
        return;
      }
      const hasTime = editDay !== '' && editPeriod !== '';
      const hasRoom = !!editRoom;
      if (!hasTime && !hasRoom) {
        setError('Vyplňte preferovaný den a periodu, nebo preferovanou místnost.');
        return;
      }
      setBusy(true);
      setError(null);
      try {
        const fb = await api.postFeedback(runId, {
          request_id: newId('asst-fb'),
          snapshot_id: ds.snapshot_id,
          board_revision: boardRevision,
          scope: 'EVENTS',
          event_ids: [editEventId],
          type: hasTime ? 'PREFER_TIME' : 'PREFER_ROOM',
          requested: hasTime
            ? { day: Number(editDay), period_id: Number(editPeriod) }
            : { room_id: editRoom },
          text: `${text.trim()} [z mock asistenta]`,
        });
        const confirmed = await api.confirmFeedback(runId, fb.feedback_id);
        onFeedbackCreated?.(confirmed);
        setOutcome({
          tone: 'ok',
          text: `Měkká preference byla uložena do připomínek (${confirmed.feedback_id}, stav: Přijato k přeplánování; v demo režimu končí jako NOT_APPLIED). Rozvrh se nezměnil.`,
        });
        setInterp(null);
      } catch (e) {
        setError(errorText(e));
      } finally {
        setBusy(false);
      }
    }
  };

  return (
    <aside
      ref={panelRef}
      tabIndex={-1}
      className="drawer"
      role="region"
      aria-label="Asistent rozvrhu (MOCK)"
      onKeyDown={e => e.key === 'Escape' && onClose()}
    >
      <header className="panel-head">
        <h2>
          <Sparkle size={16} aria-hidden /> Asistent rozvrhu{' '}
          <Badge tone="warn">MOCK INTERPRETATION</Badge>
        </h2>
        <button type="button" className="btn icon" aria-label="Zavřít asistenta" onClick={onClose}>
          <X size={16} aria-hidden />
        </button>
      </header>

      <Notice tone="info">
        Ukázkový deterministický parser nad aktivním datasetem (bez volání LLM a bez obecného NLP). Tvrdé změny dostupnosti vždy končí stavem <strong>NEEDS_NEW_DATASET</strong> a nemění aktivní snímek ani rozvrh.
      </Notice>

      <Dl
        items={[
          ['Dataset / snímek', <span className="mono">{ds.name} ({ds.snapshot_id})</span>],
          ['Běh / revize', runId ? <span className="mono">{runId} / rev {boardRevision}</span> : 'bez běhu (jen náhled interpretace)'],
          ...(contextEventId ? ([['Kontextová událost', <span className="mono">{contextEventId}</span>]] as [string, ReactNode][]) : []),
        ]}
      />

      <fieldset>
        <legend>Deklarované ukázkové vzory (1 klik)</legend>
        <div className="actions">
          {ASSISTANT_DEMO_EXAMPLES.map(ex => (
            <button
              key={ex.id}
              type="button"
              className="btn"
              onClick={() => {
                setText(ex.prompt);
                void runParse(ex.prompt);
              }}
            >
              {ex.label}
            </button>
          ))}
        </div>
      </fieldset>

      <form
        onSubmit={e => {
          e.preventDefault();
          void runParse(text);
        }}
      >
        <div className="field">
          <label htmlFor="asst-input">Požadavek v češtině</label>
          <textarea
            id="asst-input"
            rows={2}
            value={text}
            onChange={e => setText(e.target.value)}
            placeholder="Např.: Učebna Q12 je ve středu 13:00-14:30 nedostupná"
            autoComplete="off"
          />
        </div>
        <div className="actions">
          <button type="submit" className="btn primary" disabled={busy || !text.trim()}>
            Interpretovat (MOCK)
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setInterp(null);
              setOutcome(null);
              setError(null);
            }}
          >
            Vyčistit
          </button>
        </div>
      </form>

      {error && <Notice tone="danger">{error}</Notice>}
      {outcome && <Notice tone={outcome.tone}>{outcome.text}</Notice>}

      {interp && (
        <section className="panel" aria-label="Strukturovaná interpretace">
          <header className="panel-head">
            <h3>
              Strukturovaná interpretace{' '}
              <Badge tone={interp.kind === 'SOFT_PREFERENCE' ? 'ok' : interp.kind === 'HARD_UNAVAILABILITY' ? 'warn' : 'danger'}>
                {interp.kind}
              </Badge>
            </h3>
            <Badge tone="warn">MOCK INTERPRETATION</Badge>
          </header>

          <p>{interp.summary}</p>
          {interp.clarification_prompt && <Notice tone="warn">{interp.clarification_prompt}</Notice>}
          <ul className="plain small muted">
            {interp.warnings.map((w, i) => <li key={i}>• {w}</li>)}
          </ul>

          {(interp.kind === 'HARD_UNAVAILABILITY' || interp.kind === 'SOFT_PREFERENCE') && (
            <>
              <div className="toolbar">
                {interp.kind === 'SOFT_PREFERENCE' && (
                  <div className="field">
                    <label htmlFor="asst-ev">Událost</label>
                    <select id="asst-ev" value={editEventId} onChange={e => setEditEventId(e.target.value)}>
                      <option value="">Vyberte</option>
                      {ds.events.map(ev => (
                        <option key={ev.event_id} value={ev.event_id}>{ev.event_id}</option>
                      ))}
                    </select>
                  </div>
                )}
                <div className="field">
                  <label htmlFor="asst-day">Den</label>
                  <select id="asst-day" value={editDay} onChange={e => setEditDay(e.target.value)}>
                    <option value="">Nevybráno</option>
                    {ds.calendar.days.map(d => (
                      <option key={d} value={d}>{DAY[d] ?? `Den ${d}`}</option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="asst-period">Perioda</label>
                  <select id="asst-period" value={editPeriod} onChange={e => setEditPeriod(e.target.value)}>
                    <option value="">Nevybráno</option>
                    {periods.map(p => (
                      <option key={p.period_id} value={p.period_id}>
                        {fmtMin(p.start_minute)}-{fmtMin(p.end_minute)}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="asst-room">Místnost</label>
                  <select id="asst-room" value={editRoom} onChange={e => setEditRoom(e.target.value)}>
                    <option value="">Nevybráno</option>
                    {ds.rooms.map(r => (
                      <option key={r.room_id} value={r.room_id}>{r.name}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="actions">
                <button type="button" className="btn primary" disabled={busy} onClick={() => void confirm()}>
                  <CheckCircle size={16} aria-hidden />{' '}
                  {interp.kind === 'HARD_UNAVAILABILITY' ? 'Potvrdit (označit NEEDS_NEW_DATASET)' : 'Potvrdit a uložit měkkou připomínku'}
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setInterp(null);
                    setOutcome({ tone: 'info', text: 'Interpretace zrušena. Nic nebylo uloženo ani změněno.' });
                  }}
                >
                  Zrušit návrh
                </button>
              </div>
            </>
          )}
        </section>
      )}
    </aside>
  );
}
