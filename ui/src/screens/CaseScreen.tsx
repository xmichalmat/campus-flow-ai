// Screen D: conflict detail, escalation dossier and the human decision (spec §7).
// The UI offers only the actions the backend returned for the case and treats nothing as successful before the server replies.
import { ArrowDown, ArrowLeft, ArrowRight, PaperPlaneRight, UserFocus } from '@phosphor-icons/react';
import { useEffect, useRef, useState } from 'react';
import { go } from '../App';
import { api } from '../api';
import { TERMINAL, type CaseDossier, type DecisionAction, type DecisionReply } from '../api/types';
import { Badge, Dev, Dl, ICON, Notice, Panel, TableScroll, val, type Tone } from '../components/ui';
import { label, NA, slotText, t } from '../i18n';
import { errorText, leaveRun, newId, useStore } from '../store';
import { CASE_TONE } from './MonitorScreen';
import { RecoveryCase } from './RecoveryCase';

const REPLY_TONE: Record<DecisionReply['outcome'], 'ok' | 'warn' | 'danger'> = { ACCEPTED: 'ok', REQUIRES_NEW_RUN: 'warn', STALE_REVISION: 'warn', REJECTED: 'danger', FORBIDDEN: 'danger' };
const DECISION_TONE: Record<string, Tone> = { ACCEPTED: 'info', VERIFYING: 'info', APPLIED: 'ok', REJECTED: 'danger', REQUIRES_NEW_RUN: 'warn' };
const VERIFY_TONE: Record<string, Tone> = { VERIFIED: 'ok', UNVERIFIED: 'warn', FAILED: 'danger' };

export function CaseScreen({ caseId }: { caseId: string }) {
  const s = useStore();
  const run = s.run!;
  const ds = s.runDataset!;
  const [dos, setDos] = useState<CaseDossier | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [action, setAction] = useState<DecisionAction | null>(null);
  const [altId, setAltId] = useState('');
  const [comment, setComment] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [sending, setSending] = useState(false);
  const [reply, setReply] = useState<DecisionReply | null>(null);
  const requestId = useRef(newId('decision'));
  const replyRef = useRef<HTMLDivElement>(null);
  // The form can disappear once a decision is taken, so focus moves to the reply.
  useEffect(() => {
    if (reply) replyRef.current?.focus();
  }, [reply]);

  // Reset local form & dossier state whenever caseId or run_id changes (M01.4).
  useEffect(() => {
    setDos(null);
    setError(null);
    setAction(null);
    setAltId('');
    setComment('');
    setConfirmed(false);
    setSending(false);
    setReply(null);
    requestId.current = newId('decision');
  }, [run.run_id, caseId]);

  // The dossier is reloaded on every event of the case and whenever the run status or the board revision changes:
  // the offered actions depend on the run status, which can change after the last event of the case.
  const caseEvents = s.events.filter(e => e.case_id === caseId).length;
  useEffect(() => {
    let live = true;
    api.getCase(run.run_id, caseId).then(d => live && (setDos(d), setError(null)), e => live && setError(errorText(e)));
    return () => {
      live = false;
    };
  }, [run.run_id, caseId, caseEvents, run.status, run.board_revision, tick]);
  // A revision change cancels the confirmation: a decision is never replayed automatically on top of a new state.
  const revision = dos?.board_revision;
  useEffect(() => setConfirmed(false), [revision]);

  const back = <a className="btn" href="#/planning"><ArrowLeft size={16} aria-hidden /> {t.caseDetail.backToMonitoring}</a>;
  if (error && !dos) return <div className="page">{back}<Notice tone="danger">{t.caseDetail.loadFailed(error)}</Notice></div>;
  if (!dos) return <div className="page">{back}<div className="skeleton" role="status" aria-label={t.caseDetail.loading} /></div>;

  if (dos.recovery) return <RecoveryCase key={dos.case.case_id} dossier={dos} dataset={ds}
    onRefresh={() => setTick(n=>n+1)} disconnected={s.connection!=='online'} />;

  const c = dos.case;
  const waiting = c.status === 'WAITING_FOR_HUMAN';
  const runOver = TERMINAL.includes(run.status); // a finished run takes no more decisions
  const actions = [...dos.allowed_actions].sort((a, b) => Number(b.allowed) - Number(a.allowed));
  const canDecide = actions.some(x => x.allowed);
  const act = dos.allowed_actions.find(x => x.action === action);
  const alts = dos.alternatives.filter(x => !x.rejected);
  const chosenAlt = alts.find(x => x.alternative_id === altId);
  const pickAlt = actions.some(x => x.allowed && x.needs_alternative);
  // The reply to the last request, read together with what the backend has done with that decision since.
  const sent = reply && dos.decisions.find(d => d.request_id === reply.request_id);
  const failed = sent?.state === 'REJECTED';
  const stale = s.connection !== 'online';
  const why = stale ? t.caseDetail.decision.blocked.offline
    : !act ? t.caseDetail.decision.blocked.noAction
    : act.needs_alternative && !chosenAlt ? t.caseDetail.decision.blocked.noAlternative
    : act.requires_comment && !comment.trim() ? t.caseDetail.decision.blocked.noComment
    : !confirmed ? t.caseDetail.decision.blocked.notConfirmed
    : sending ? t.caseDetail.decision.blocked.sending
    : null;

  const send = async () => {
    if (why || !act) return;
    setSending(true);
    setReply(null);
    try {
      const r = await api.decide(run.run_id, caseId, {
        request_id: requestId.current, // kept on a failed send, so a retry is idempotent
        expected_board_revision: dos.board_revision,
        action: act.action,
        alternative_id: act.needs_alternative ? altId : undefined,
        comment: comment.trim() || undefined,
      });
      requestId.current = newId('decision');
      setReply(r);
      setConfirmed(false);
      if (r.outcome === 'ACCEPTED' || r.outcome === 'REQUIRES_NEW_RUN') {
        setAction(null);
        setComment('');
      }
      setTick(n => n + 1); // reload the current state of the case
    } catch (e) {
      setError(errorText(e)); // request_id is kept, a retry is idempotent
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="page">
      {back}
      <h1>
        {t.caseDetail.title} <span className="mono">{c.case_id}</span>{' '}
        <Badge tone={CASE_TONE[c.status]} icon={c.status === 'WAITING_FOR_HUMAN' ? <UserFocus {...ICON} /> : undefined}>{label('caseStatus', c.status)}</Badge>
      </h1>
      {dos.reason_code ? (
        <Notice tone={waiting && !runOver ? 'warn' : 'info'}>
          <strong>{waiting && runOver ? t.caseDetail.runEndedUndecided : waiting ? t.caseDetail.humanDecisionRequested : t.caseDetail.humanDecisionWasRequested}.</strong> {dos.summary}
          {canDecide && (
            <p className="notice-action">
              <button type="button" className="btn" onClick={() => document.getElementById('decision')?.focus()}>
                <ArrowDown size={16} aria-hidden /> {t.caseDetail.toDecision}
              </button>
            </p>
          )}
        </Notice>
      ) : (
        <Notice>{dos.summary}</Notice>
      )}

      <div className="split">
        <Panel title={t.caseDetail.identity.title}>
          <Dl
            items={[
              [t.caseDetail.identity.run, <span className="mono">{dos.run_id}</span>],
              [t.caseDetail.identity.boardRevision, <span className="num">{dos.board_revision}</span>],
              [t.caseDetail.identity.conflictType, label('caseType', c.type)],
              [t.caseDetail.identity.rule, <span className="mono">{c.rule}</span>],
              [t.caseDetail.identity.affectedParticipants, <span className="num">{val(c.affected_count)}</span>],
              [t.caseDetail.identity.parties, dos.party_agent_ids.length ? dos.party_agent_ids.join(', ') : val(null)],
              [t.caseDetail.identity.affectedGroups, dos.group_ids.length ? dos.group_ids.map(g => ds.groups.find(x => x.group_id === g)?.name ?? g).join(', ') : val(null)],
              [t.caseDetail.identity.attempts, c.attempts ? <span className="num">{c.attempts.used}/{c.attempts.limit}</span> : val(null)],
              [t.caseDetail.identity.lastFailure, val(c.last_failure)],
              ...(c.transfer ? ([[t.caseDetail.identity.transfer, t.caseDetail.identity.transferDetail(c.transfer.from_building_id, c.transfer.to_building_id, c.transfer.available_min, c.transfer.required_min)]] as [string, string][]) : []),
            ]}
          />
        </Panel>
        <Panel title={t.caseDetail.events.title}>
          <TableScroll>
            <table className="table">
              <thead><tr><th scope="col">{t.caseDetail.events.event}</th><th scope="col">{t.caseDetail.events.component}</th><th scope="col">{t.caseDetail.events.owner}</th><th scope="col">{t.caseDetail.events.committedAssignment}</th></tr></thead>
              <tbody>
                {c.event_ids.map(id => {
                  const comp = ds.components.find(x => x.component_id === ds.events.find(e => e.event_id === id)?.component_id);
                  const a = run.board[id];
                  return (
                    <tr key={id}>
                      <td className="mono">{id}</td>
                      <td>{comp ? [comp.name, comp.activity].filter(Boolean).join(', ') : val(null)}</td>
                      <td className="mono">{comp?.owner_agent_id}</td>
                      <td>{a ? `${slotText(a, ds)}${a.locked ? t.caseDetail.events.hardLockSuffix : ''}` : t.caseDetail.unassigned}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </TableScroll>
        </Panel>
      </div>

      {(dos.facts.length > 0 || dos.arguments.length > 0 || dos.unknowns.length > 0) && (
        <Panel title={t.caseDetail.facts.title}>
          <ul className="plain">
            {dos.facts.map((f, i) => <li key={i}><Badge tone={f.verified ? 'ok' : 'warn'}>{f.verified ? t.caseDetail.facts.verified : t.caseDetail.facts.unverified}</Badge> {f.text}</li>)}
            {dos.arguments.map((a, i) => <li key={`a${i}`}><span className="mono">{a.agent_id}</span> <Badge tone={a.verified ? 'ok' : 'warn'}>{a.verified ? t.caseDetail.facts.verifiedArgument : t.caseDetail.facts.unverifiedArgument}</Badge> {a.text}</li>)}
            {dos.unknowns.map((u, i) => <li key={`u${i}`}><Badge>{t.caseDetail.facts.unknown}</Badge> {u}</li>)}
          </ul>
        </Panel>
      )}

      {dos.history.length > 0 && (
        <Panel title={t.caseDetail.history.title}>
          <ol className="history">
            {dos.history.map((h, i) => <li key={i}>{label('actor', h.actor_id)}: {h.text} <strong>{h.result}</strong></li>)}
          </ol>
          {dos.closure && (
            <>
              <Dl
                items={[
                  [t.caseDetail.history.infeasibleProof, dos.closure.infeasible_proven ? t.caseDetail.history.infeasibleProven : t.caseDetail.history.infeasibleNotProven],
                  [t.caseDetail.history.solverState, val(dos.closure.solver_state && label('solverStatus', dos.closure.solver_state))],
                  [t.caseDetail.history.budgetExhausted, dos.closure.budget_exhausted ? t.caseDetail.history.yes : t.caseDetail.history.no],
                ]}
              />
              <p className="help">{t.caseDetail.history.escalationHelp}</p>
            </>
          )}
        </Panel>
      )}

      {dos.reason_code && (
        <Panel title={t.caseDetail.alternatives.title}>
          {dos.alternatives.length === 0 ? (
            <p className="empty">{t.caseDetail.alternatives.none}</p>
          ) : (
            <ul className="rows">
              {dos.alternatives.map(alt => (
                <li key={alt.alternative_id} className="alt">
                  <p>
                    <span className="mono">{alt.alternative_id}</span> <strong>{alt.title}</strong>{' '}
                    <Badge tone={VERIFY_TONE[alt.verification]}>{label('verification', alt.verification)}</Badge>
                    {alt.rejected && <> <Badge tone="danger">{t.caseDetail.alternatives.rejectedByOperator}</Badge></>}
                  </p>
                  <TableScroll>
                    <table className="table">
                      <thead><tr><th scope="col">{t.caseDetail.alternatives.event}</th><th scope="col">{t.caseDetail.alternatives.before}</th><th scope="col">{t.caseDetail.alternatives.after}</th></tr></thead>
                      <tbody>
                        {alt.changes.map(ch => <tr key={ch.event_id}><td className="mono">{ch.event_id}</td><td>{ch.from ? slotText(ch.from, ds) : t.caseDetail.unassigned}</td><td>{slotText(ch.to, ds)}</td></tr>)}
                      </tbody>
                    </table>
                  </TableScroll>
                  <Dl items={[[t.caseDetail.alternatives.impacts, alt.impacts.join(' ')], [t.caseDetail.alternatives.preconditions, alt.preconditions.join(' ')]]} />
                  {/* The choice sits next to the before/after table it refers to. */}
                  {pickAlt && !alt.rejected && (
                    <label className="check">
                      <input type="radio" name="alt" checked={altId === alt.alternative_id} onChange={() => { setAltId(alt.alternative_id); setConfirmed(false); }} />
                      {t.caseDetail.alternatives.select(alt.alternative_id)}
                    </label>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      )}

      <Panel title={t.caseDetail.decision.title} id="decision">
        {dos.allowed_actions.length === 0 ? (
          <p className="empty">{runOver ? t.caseDetail.decision.runEnded : t.caseDetail.decision.noActions}</p>
        ) : (
          <form onSubmit={e => { e.preventDefault(); void send(); }}>
            <fieldset>
              <legend>{t.caseDetail.decision.offeredActions}</legend>
              {actions.map(x => (
                <label key={x.action} className={`option ${x.allowed ? '' : 'off'}`}>
                  <input type="radio" name="action" checked={action === x.action} disabled={!x.allowed} onChange={() => { setAction(x.action); setConfirmed(false); }} />
                  <span>
                    <strong>{label('action', x.action)}</strong>
                    <span className="help">{t.caseDetail.decision.impact} {x.impact}</span>
                    {!x.allowed && <span className="help">{t.caseDetail.decision.unavailable} {x.reason}</span>}
                  </span>
                </label>
              ))}
            </fieldset>
            {act?.needs_alternative && (
              <p>
                <strong>{t.caseDetail.decision.alternative}:</strong>{' '}
                {chosenAlt ? <><span className="mono">{chosenAlt.alternative_id}</span> {chosenAlt.title} ({label('verification', chosenAlt.verification).toLocaleLowerCase(t.common.lang)})</>
                  : alts.length ? t.caseDetail.decision.chooseAlternativeAbove : t.caseDetail.decision.noAlternative}
              </p>
            )}
            <div className="field">
              <label htmlFor="comment">{act?.requires_comment ? t.caseDetail.decision.commentRequired : t.caseDetail.decision.commentOptional}</label>
              <textarea id="comment" name="comment" autoComplete="off" rows={3} value={comment} onChange={e => setComment(e.target.value)} aria-required={!!act?.requires_comment} aria-describedby="comment-help" />
              <p id="comment-help" className="help">{t.caseDetail.decision.commentHelp}</p>
            </div>
            <label className="check">
              <input type="checkbox" checked={confirmed} disabled={!act} onChange={e => setConfirmed(e.target.checked)} />
              <span>{t.caseDetail.decision.confirm} <span className="num">{dos.board_revision}</span></span>
            </label>
            <div className="actions">
              {/* aria-disabled keeps the button reachable, so the reason next to it can be read from the keyboard. */}
              <button type="submit" className="btn primary" aria-disabled={!!why} aria-describedby="send-why">
                <PaperPlaneRight size={16} aria-hidden /> {t.caseDetail.decision.send}
              </button>
              <span id="send-why" className="help" role="status">{why}</span>
            </div>
            <p className="help">{t.caseDetail.decision.locksHelp}</p>
          </form>
        )}
        <div ref={replyRef} tabIndex={-1}>
          {reply && (
            <Notice tone={failed ? 'danger' : sent?.state === 'ACCEPTED' || sent?.state === 'VERIFYING' ? 'info' : REPLY_TONE[reply.outcome]}>
              {reply.outcome === 'STALE_REVISION' && `${t.caseDetail.decision.staleRevision} `}
              {failed ? t.caseDetail.decision.verificationFailed : reply.message}
              {sent && !failed && <> {t.caseDetail.decision.currentState} <strong>{label('decisionState', sent.state)}</strong>.</>}
            </Notice>
          )}
          {error && dos && <Notice tone="danger">{error}</Notice>}
        </div>
      </Panel>

      {dos.decisions.length > 0 && (
        <Panel title={t.caseDetail.log.title}>
          <ul className="rows">
            {dos.decisions.map(d => (
              <li key={d.request_id}>
                <p>
                  <strong>{label('action', d.action)}</strong>{d.alternative_id && <> <span className="mono">{d.alternative_id}</span></>}{' '}
                  <Badge tone={DECISION_TONE[d.state]}>{label('decisionState', d.state)}</Badge>
                </p>
                <p className="small muted">{t.caseDetail.log.meta(new Date(d.at).toLocaleString(t.common.locale), d.comment ?? t.caseDetail.log.noComment)}</p>
                {d.state === 'REQUIRES_NEW_RUN' && (
                  <>
                    <p className="small">
                      {t.caseDetail.log.handoffBefore} <span className="mono">{d.handoff_id}</span> {t.caseDetail.log.handoffAfter}
                      {!TERMINAL.includes(run.status) && ` ${t.caseDetail.log.newRunAfterThisOne}`}
                    </p>
                    <button
                      type="button"
                      className="btn"
                      disabled={!TERMINAL.includes(run.status)}
                      onClick={() => {
                        const nextMode = run.config.mode === 'validate_existing' ? (ds.existing_schedule ? 'replan' : 'fresh') : run.config.mode;
                        leaveRun({ mode: nextMode, parent_run_id: run.run_id, parent_case_id: c.case_id }, ds);
                        go('planning');
                      }}
                    >
                      {t.caseDetail.log.prepareLinkedRun} <ArrowRight size={16} aria-hidden />
                    </button>
                  </>
                )}
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <Dev
        items={[
          [t.caseDetail.dev.reason, <span className="mono">{dos.reason_code ?? NA}</span>],
          [t.caseDetail.dev.actions, <span className="mono">{dos.allowed_actions.map(x => x.action).join(', ') || NA}</span>],
          [t.caseDetail.dev.decisions, <span className="mono">{dos.decisions.map(d => `${d.action}: ${d.state}`).join(', ') || NA}</span>],
          [t.caseDetail.dev.lastReply, <span className="mono">{reply?.outcome ?? NA}</span>],
        ]}
      />
    </div>
  );
}
