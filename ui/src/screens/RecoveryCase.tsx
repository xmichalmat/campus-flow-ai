import { useEffect, useRef, useState } from 'react';
import { go } from '../App';
import { api } from '../api';
import type { CaseDossier, CaseWorkAction, CaseWorkInput, Dataset } from '../api/types';
import { Badge, Dl, Notice, Panel, TableScroll } from '../components/ui';
import { connect, errorText, newId } from '../store';

const messages: Record<string, string> = {
  INFEASIBLE: 'V prohledaném rozsahu se nepodařilo najít řešení.',
  UNKNOWN: 'Řešič v daném časovém limitu nerozhodl.',
  WALL_LIMIT: 'Vypršel časový limit běhu.',
  OPERATION_LIMIT: 'Byl vyčerpán rozpočet operací.',
  BOUND: 'Předchozí hledání dosáhlo svého limitu.',
  CONFLICT_ATTEMPT_LIMIT: 'Automatické hledání vyčerpalo pokusy bez nalezení řešení.',
  SCOPE_DENIED: 'Pro tento rozsah chybí souhlas vlastníka.',
  CONSENT_DENIED: 'Některá z dotčených stran změnu neschválila.',
  CANDIDATE_STALE_OR_SCOPE_DENIED: 'Návrh zastaral nebo už není povolen.',
  NO_NEW_LEGAL_STRATEGY: 'Další odlišný povolený pokus není k dispozici.',
  IMMUTABLE_OR_PROTECTED: 'Související událost je zamčená nebo chráněná.',
  ALREADY_DEFERRED: 'Tato sekce již byla vynechána.',
  RETAINED_BOARD_INVALID: 'Po vynechání by zbývající rozvrh porušil tvrdé omezení.',
  SCOPE_LIMIT: 'Rozsah překračuje povolený limit.',
  SEMANTIC_CONSENT_REQUIRED: 'Rozsah vyžaduje zvláštní vyjednávání.',
  VERIFIED_COMPLETE: 'Ověřené úplné řešení',
  VERIFIED_PARTIAL: 'Ověřené částečné řešení',
  COMMITTED: 'Řešení bylo nezávisle ověřeno a uloženo do rozvrhu.',
  READY: 'Možnosti řešení jsou načteny.',
  SCOPED_REVIEW: 'Událost byla vynechána a rozvrh v upraveném rozsahu je připraven.',
  HUMAN_HANDOFF: 'Plánování pokračovalo v upraveném rozsahu, zbývá vyřešit další konflikt.',
  NO_CONSENSUS: 'Poradní panel nedospěl k většinové shodě.',
  MAJORITY: 'Většinové doporučení poradního panelu',
  UNANIMOUS: 'Jednomyslné doporučení poradního panelu',
  PANEL_NOT_REQUIRED: 'Pro jedinou dostupnou možnost se poradní panel nespouští.',
  VALID: 'Platný hlas',
  ABSTAIN: 'Zdržel se',
  INVALID_VOTE: 'Odpověď neprošla kontrolou důkazů.',
  MODEL_UNAVAILABLE: 'Místní model není dostupný.',
  INFERENCE_BUDGET_OR_CANCELLED: 'Hlasování přerušeno nebo vyčerpán rozpočet modelu.',
  EXCLUSION_NOT_ELIGIBLE: 'Tuto skupinu událostí nelze vynechat.',
  EXCLUSION_CONSENT_DENIED: 'Chybí schválení dotčené strany.',
  STALE_CASE_EVIDENCE: 'Stav konfliktu se změnil. Zobrazení bylo obnoveno.',
  CANCELLED: 'Práce na konfliktu byla zastavena.',
  INTERRUPTED: 'Práce byla přerušena. Zarezervovaný pokus zůstává evidován.',
};
const roles: Record<string, string> = {
  ACADEMIC: 'Akademické hledisko',
  IMPACT: 'Dopad na účastníky',
  FAIRNESS: 'Spravedlivé rozložení změn',
};
const describe = (code: string | null | undefined) => (code ? messages[code] ?? code : '');

export function RecoveryCase({ dossier, dataset, onRefresh, disconnected }: {
  dossier: CaseDossier; dataset: Dataset; onRefresh: () => void; disconnected: boolean;
}) {
  const state = dossier.recovery!;
  const packet = state.evidence;
  const [selectedCandidateId, setSelectedCandidateId] = useState<string>('');
  const [selectedExclusionId, setSelectedExclusionId] = useState<string>('');
  const [optionalNote, setOptionalNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ status: string; child?: string } | null>(null);
  const [error, setError] = useState('');
  const request = useRef<{ key: string; id: string } | null>(null);
  const autoDiagnosed = useRef<string | null>(null);
  const deferDialog = useRef<HTMLDialogElement>(null);
  const applyDialog = useRef<HTMLDialogElement>(null);

  const locked = disconnected || state.read_only || busy;

  const eligibleExclusions = (packet?.exclusions ?? []).filter(option => option.eligible);
  // Prefer unresolved (unassigned) conflicting events first for exclusion.
  const orderedExclusions = [...eligibleExclusions].sort(
    (a, b) => a.assigned_events.length - b.assigned_events.length || a.events.length - b.events.length,
  );
  const executableCandidates = (packet?.candidates ?? []).filter(c => c.executable);

  useEffect(() => {
    if (executableCandidates.length > 0 && !executableCandidates.some(c => c.candidate_id === selectedCandidateId)) {
      setSelectedCandidateId(executableCandidates[0].candidate_id);
    }
    if (orderedExclusions.length > 0 && !orderedExclusions.some(x => x.proposal_id === selectedExclusionId)) {
      setSelectedExclusionId(orderedExclusions[0].proposal_id);
    }
  }, [packet?.packet_id, state.board_hash]);

  const send = async (
    action: CaseWorkAction,
    opts?: { reference?: string; events?: string[]; reasonCode?: string; reason?: string },
  ) => {
    if (locked || !api.caseWork) return;
    const body: CaseWorkInput = {
      action,
      expected_seq: state.seq,
      expected_revision: dossier.board_revision,
      board_hash: state.board_hash,
      ...(opts?.reference ? { reference_id: opts.reference, confirmed: true } : {}),
      ...(opts?.events ? { event_ids: opts.events, reason_code: opts.reasonCode ?? 'HUMAN_DEFER_UNRESOLVED_EVENT', reason: (opts.reason ?? '').trim() } : {}),
    };
    const key = JSON.stringify(body);
    if (request.current?.key !== key) request.current = { key, id: newId('case-work') };
    setBusy(true);
    setError('');
    setResult(null);
    try {
      const answer = await api.caseWork(dossier.run_id, dossier.case.case_id, { ...body, request_id: request.current.id });
      request.current = null;
      setOptionalNote('');
      if (action === 'EXCLUDE_FOR_MANUAL_WORK' && answer.child_run_id) {
        await connect(answer.child_run_id);
        if (answer.status === 'SCOPED_REVIEW') {
          go(`result/${encodeURIComponent(answer.child_run_id)}`);
        } else {
          go('planning');
        }
        return;
      }
      setResult({ status: answer.status, child: answer.child_run_id });
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setBusy(false);
      onRefresh();
    }
  };

  // Automatically load conflict options once when opening a pending case without fresh evidence.
  useEffect(() => {
    const sig = `${dossier.run_id}:${dossier.case.case_id}:${state.board_hash}:${state.seq}`;
    if (!packet && !state.read_only && !disconnected && !busy && autoDiagnosed.current !== sig) {
      autoDiagnosed.current = sig;
      void send('DIAGNOSE');
    }
  }, [dossier.run_id, dossier.case.case_id, state.board_hash, state.seq, packet, state.read_only, disconnected]);

  const secondaryAction = async (action: 'DEFER' | 'ABORT') => {
    if (locked) return;
    setBusy(true);
    setError('');
    try {
      const reply = await api.decide(dossier.run_id, dossier.case.case_id, {
        request_id: newId('case-decision'),
        expected_board_revision: dossier.board_revision,
        action,
      });
      setResult({ status: reply.message });
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setBusy(false);
      onRefresh();
    }
  };

  const cancelWork = async () => {
    try { await api.sendCommand(dossier.run_id, { command: 'STOP', request_id: newId('case-stop') }); }
    catch (failure) { setError(errorText(failure)); }
    finally { onRefresh(); }
  };

  const eventLabel = (id: string) => {
    const event = dataset.events.find(e => e.event_id === id);
    return dataset.components.find(c => c.component_id === event?.component_id)?.name ?? id;
  };
  const slot = (assignment: { day: number; period: number; room_id: string } | null) => {
    if (!assignment) return 'Nepřiřazeno';
    const calendar = dataset.calendar.periods.find(p => p.period_id === assignment.period);
    const mins = calendar?.start_minute;
    const start = mins === undefined ? `blok ${assignment.period + 1}` : `${Math.floor(mins / 60)}:${String(mins % 60).padStart(2, '0')}`;
    return `${['po', 'út', 'st', 'čt', 'pá', 'so', 'ne'][assignment.day] ?? `den ${assignment.day}`} ${start}, ${assignment.room_id}`;
  };

  const activeCandidate = executableCandidates.find(c => c.candidate_id === selectedCandidateId) ?? executableCandidates[0] ?? null;
  const activeExclusion = orderedExclusions.find(x => x.proposal_id === selectedExclusionId) ?? orderedExclusions[0] ?? null;
  const canRetry = !!(state.current_round || packet?.next_round) && (state.global_budget.operations ?? 0) > 0;
  const totalStudents = packet?.targets.reduce((acc, item) => acc + (item.students ?? 0), 0) ?? 0;

  return (
    <div className="page">
      <div className="panel-head">
        <a className="btn" href="#/planning">Zpět na průběh</a>
        <div className="actions">
          {(busy || state.work_status) && (
            <button type="button" className="btn" onClick={() => void cancelWork()}>Zastavit hledání</button>
          )}
          <button type="button" className="btn" disabled={busy} onClick={onRefresh}>Obnovit</button>
        </div>
      </div>

      <h1>Konflikt v rozvrhu</h1>

      <Notice tone={state.read_only ? 'info' : 'warn'}>
        {state.read_only ? (
          'Tento konflikt patří k ukončenému nebo předchozímu stavu běhu.'
        ) : (
          <>
            <strong>V dostupných učebnách a termínech se nepodařilo najít řešení</strong> (v prohledaném rozsahu).
            {' '}Automatické hledání volných termínů i mimo preferované časy již proběhlo.
          </>
        )}
      </Notice>

      {error && <Notice tone="danger">{error}</Notice>}
      {result && (
        <Notice tone="ok">
          {describe(result.status)}
          {result.child && (
            <> <a href={`#/result/${encodeURIComponent(result.child)}`}>Otevřít upravený výsledek</a>.</>
          )}
        </Notice>
      )}
      {state.evidence_stale && (
        <Notice tone="warn">
          Stav rozvrhu se změnil.{' '}
          <button type="button" className="btn" disabled={locked} onClick={() => void send('DIAGNOSE')}>
            Znovu načíst možnosti
          </button>
        </Notice>
      )}

      <Panel title="Dotčená výuka">
        <Dl
          items={[
            ['Zbývající nevyřešené události', <span className="num">{dossier.case.event_ids.length}</span>],
            ...(totalStudents > 0 ? [['Dotčení studenti (součet)', <span className="num">{totalStudents}</span>] as [string, unknown]] : []),
            ...(packet?.parties.length ? [['Dotčené strany', packet.parties.join(', ')] as [string, unknown]] : []),
          ] as [string, React.ReactNode][]}
        />
        <ul className="rows">
          {(packet?.targets ?? dossier.case.event_ids.map(event_id => ({
            event_id, name: eventLabel(event_id), owner: '', placements: null as number | null, students: undefined as number | undefined, section: undefined as string | undefined,
          }))).map(item => (
            <li key={item.event_id}>
              <strong>{item.name}</strong>
              {item.section && <span className="muted"> · {item.section}</span>}
              {typeof item.students === 'number' && <span className="muted"> · {item.students} studentů</span>}
              {item.owner && <span className="muted"> · {item.owner}</span>}
            </li>
          ))}
        </ul>
      </Panel>

      {(busy || state.work_status) && !packet && (
        <Panel title="Načítám možnosti řešení…">
          <p role="status">Probíhá ověření dostupných alternativ a možností pokračování.</p>
        </Panel>
      )}

      {!state.read_only && packet && (
        <Panel title="Jak chcete pokračovat?">
          {executableCandidates.length === 0 && (
            <p className="muted">V prohledaném rozsahu nebyla nalezena ověřená automatická alternativa. Můžete událost vynechat pro ruční dořešení a pokračovat v plánování.</p>
          )}

          {activeCandidate && (
            <div className="panel" style={{ background: 'var(--surface-2)' }}>
              <div className="panel-head">
                <strong>Doporučené ověřené řešení</strong>
                <Badge tone="ok">{describe(activeCandidate.kind)}</Badge>
              </div>
              {executableCandidates.length > 1 && (
                <label className="field">
                  Vyberte ověřenou variantu
                  <select value={activeCandidate.candidate_id} onChange={e => setSelectedCandidateId(e.target.value)}>
                    {executableCandidates.map((c, idx) => (
                      <option key={c.candidate_id} value={c.candidate_id}>
                        Varianta {idx + 1}: +{c.newly_assigned} umístěno, {c.moves} přesunů, {c.students} studentů
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <p className="small">
                Nově umístí <strong>{activeCandidate.newly_assigned}</strong> událostí (přesuny: {activeCandidate.moves}, studenti: {activeCandidate.students}, zbývá: {activeCandidate.remaining}).
              </p>
              <TableScroll>
                <table className="table">
                  <thead>
                    <tr><th>Předmět</th><th>Před změnou</th><th>Po změně</th></tr>
                  </thead>
                  <tbody>
                    {activeCandidate.before_after.map(move => (
                      <tr key={move.event_id}>
                        <td>{eventLabel(move.event_id)}</td>
                        <td>{slot(move.before)}</td>
                        <td>{slot(move.after)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableScroll>
            </div>
          )}

          {orderedExclusions.length > 1 && (
            <label className="field">
              Událost / sekce k vynechání
              <select value={activeExclusion?.proposal_id ?? ''} onChange={e => setSelectedExclusionId(e.target.value)}>
                {orderedExclusions.map(option => (
                  <option key={option.proposal_id} value={option.proposal_id}>
                    {option.name} ({option.events.length} {option.events.length === 1 ? 'událost' : 'události'}, {option.students} studentů{option.assigned_events.length ? ' · již přiřazena' : ' · nepřiřazena'})
                  </option>
                ))}
              </select>
            </label>
          )}

          <div className="actions">
            {activeCandidate && (
              <button
                type="button"
                className="btn primary"
                disabled={locked}
                onClick={() => applyDialog.current?.showModal()}
              >
                Použít doporučené řešení
              </button>
            )}

            {activeExclusion ? (
              <button
                type="button"
                className={`btn ${activeCandidate ? '' : 'primary'}`}
                disabled={locked}
                onClick={() => { setOptionalNote(''); deferDialog.current?.showModal(); }}
              >
                Vynechat a pokračovat
              </button>
            ) : (
              <span className="help">Žádnou související událost nelze vynechat (zamčený nebo chráněný rozsah).</span>
            )}

            {canRetry && (
              <button
                type="button"
                className="btn"
                disabled={locked}
                onClick={() => {
                  if (state.current_round) {
                    void send('CONTINUE_ROUND', { reference: state.current_round.round_id });
                  } else if (packet.next_round) {
                    void send('START_NEW_ROUND', { reference: packet.next_round.plan_id });
                  }
                }}
              >
                Zkusit znovu
              </button>
            )}
          </div>

          {!canRetry && (
            <p className="help">
              Další automatické opakování není dostupné ({(state.global_budget.operations ?? 0) <= 0 ? 'vyčerpaný rozpočet operací' : 'všechny povolené varianty v tomto rozsahu již byly ověřeny'}).
            </p>
          )}
        </Panel>
      )}

      {/* Short ordinary confirm dialog for Vynechat a pokračovat — NO typing required! */}
      <dialog ref={deferDialog} aria-labelledby="defer-dialog-title">
        <h2 id="defer-dialog-title">Vynechat konfliktní výuku a pokračovat</h2>
        {activeExclusion && (
          <>
            <p>
              Následující sekce bude vynechána pro ruční dořešení a plánování bude pokračovat v upraveném rozsahu. Původní dataset a původní běh zůstanou beze změny.
            </p>
            <Dl
              items={[
                ['Předmět / sekce', `${activeExclusion.name}${activeExclusion.section ? ` (${activeExclusion.section})` : ''}`],
                ['Počet vynechaných událostí', `${activeExclusion.events.length}`],
                ['Upravený rozsah', `${activeExclusion.assigned}/${activeExclusion.active_total} v upraveném rozsahu (${activeExclusion.required_manual} z ${activeExclusion.original_total} k ručnímu dořešení)`],
                ['Další krok', activeExclusion.will_continue ? `Pokračuje plánování zbývajících ${activeExclusion.remaining_active.length} událostí.` : 'Všechny ostatní události jsou již naplánovány; vznikne finální upravený výsledek.'],
              ]}
            />
            {activeExclusion.events.length > 1 && (
              <p className="small muted">Související události sekce: {activeExclusion.events.join(', ')}</p>
            )}
            <label className="field">
              Poznámka (nepovinné)
              <input
                maxLength={400}
                value={optionalNote}
                placeholder="Volitelná poznámka do záznamu rozhodnutí"
                onChange={e => setOptionalNote(e.target.value)}
              />
            </label>
            <div className="actions">
              <button type="button" className="btn" onClick={() => deferDialog.current?.close()}>Zrušit</button>
              <button
                type="button"
                className="btn primary"
                disabled={locked}
                onClick={() => {
                  deferDialog.current?.close();
                  void send('EXCLUDE_FOR_MANUAL_WORK', {
                    reference: activeExclusion.proposal_id,
                    events: activeExclusion.events,
                    reasonCode: 'HUMAN_DEFER_UNRESOLVED_EVENT',
                    reason: optionalNote,
                  });
                }}
              >
                Vynechat a pokračovat
              </button>
            </div>
          </>
        )}
      </dialog>

      {/* Short ordinary confirm dialog for Použít doporučené řešení — NO typing required! */}
      <dialog ref={applyDialog} aria-labelledby="apply-dialog-title">
        <h2 id="apply-dialog-title">Použít ověřené řešení</h2>
        {activeCandidate && (
          <>
            <p>
              Řešení umístí {activeCandidate.newly_assigned} nových událostí (přesuny: {activeCandidate.moves}, dotčení studenti: {activeCandidate.students}) a bylo nezávisle ověřeno bez tvrdých kolizí.
            </p>
            <div className="actions">
              <button type="button" className="btn" onClick={() => applyDialog.current?.close()}>Zrušit</button>
              <button
                type="button"
                className="btn primary"
                disabled={locked}
                onClick={() => {
                  applyDialog.current?.close();
                  void send('APPLY_CANDIDATE', { reference: activeCandidate.candidate_id });
                }}
              >
                Potvrdit a uložit řešení
              </button>
            </div>
          </>
        )}
      </dialog>

      {packet && (state.panel || (!state.read_only && (executableCandidates.length > 0 || orderedExclusions.length > 1))) && (
        <Panel title="Poradní panel (3 perspektivy)">
          <p className="small muted">
            Tři hodnoticí role (akademická, dopady, spravedlnost) hodnotí stejná ověřená fakta. Doporučení je pouze poradní a samo o sobě nic nemění.
          </p>
          {!state.panel ? (
            <div className="actions">
              <button type="button" className="btn" disabled={locked} onClick={() => void send('ADVISE')}>
                Vyžádat doporučení poradního panelu
              </button>
            </div>
          ) : (
            <>
              <p>
                <strong>{describe(state.panel.status)}</strong>
                {state.panel.recommendation && ` · doporučená volba ${state.panel.recommendation.slice(0, 10)}`}
              </p>
              <ul className="rows">
                {state.panel.votes.map(vote => (
                  <li key={vote.role}>
                    <strong>{roles[vote.role] ?? vote.role}</strong> · {describe(vote.status)}
                    {vote.actual_model && <span className="muted"> ({vote.actual_model})</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </Panel>
      )}

      {!state.read_only && (dossier.allowed_actions.some(a => a.action === 'DEFER' || a.action === 'ABORT')) && (
        <div className="actions">
          {dossier.allowed_actions.some(a => a.action === 'DEFER') && (
            <button type="button" className="btn" disabled={locked} onClick={() => void secondaryAction('DEFER')}>
              Pozastavit
            </button>
          )}
          {dossier.allowed_actions.some(a => a.action === 'ABORT') && (
            <button type="button" className="btn danger" disabled={locked} onClick={() => void secondaryAction('ABORT')}>
              Ukončit plánování
            </button>
          )}
        </div>
      )}

      <Panel title="Podrobnosti">
        <details>
          <summary>Technické údaje konfliktu, revize, rozpočet a záznam pokusů</summary>
          <Dl
            items={[
              ['ID případu', <span className="mono">{dossier.case.case_id}</span>],
              ['Revize rozvrhu', dossier.board_revision],
              ['Otisk stavu', <span className="mono wrap">{state.board_hash}</span>],
              ['Neúspěšné pokusy', dossier.case.attempts?.used ?? 0],
              ['Propojené linie', state.recovery_group.length],
              ['Zbývající rozpočet', `${state.global_budget.operations ?? 0} operací, ${state.global_budget.calls ?? 0} volání modelu, ${Math.floor(state.global_budget.seconds ?? 0)} s`],
            ]}
          />
          {!!packet?.blockers.length && (
            <>
              <h3>Blokující přiřazené události</h3>
              <ul className="plain small">
                {packet.blockers.map(b => (
                  <li key={b.event_id}>{b.name} (<span className="mono">{b.event_id}</span>) · {b.owner} · {b.rules?.join(', ')}{b.locked ? ' · zamčeno' : ''}</li>
                ))}
              </ul>
            </>
          )}
          {!!packet?.attempts.length && (
            <>
              <h3>Záznam sond průzkumu</h3>
              <ul className="plain small">
                {packet.attempts.map((a, i) => (
                  <li key={i}>Revize {a.revision}, {a.scope.length} událostí, limit {a.solver_limit} s · {describe(a.status)}</li>
                ))}
              </ul>
            </>
          )}
          {!!state.round_history.length && (
            <>
              <h3>Kola obnovy</h3>
              <ul className="plain small">
                {state.round_history.map(round => (
                  <li key={round.round_id}>Kolo {round.round_number} · {round.failures}/{round.allowance} neúspěšných pokusů · {round.status}</li>
                ))}
              </ul>
            </>
          )}
          {!!packet?.exclusions.filter(x => !x.eligible).length && (
            <>
              <h3>Události, které nelze vynechat</h3>
              <ul className="plain small">
                {packet.exclusions.filter(x => !x.eligible).map(opt => (
                  <li key={opt.proposal_id}>{opt.name} · {opt.blockers.map(describe).join(' ')}</li>
                ))}
              </ul>
            </>
          )}
          {!!dossier.history.length && (
            <>
              <h3>Historie událostí případu</h3>
              <ol className="plain small">
                {dossier.history.map((item, idx) => (
                  <li key={idx}>{item.text} · {describe(item.result)}</li>
                ))}
              </ol>
            </>
          )}
        </details>
      </Panel>
    </div>
  );
}
