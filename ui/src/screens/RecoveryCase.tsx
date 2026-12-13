import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { CaseDossier, CaseWorkAction, CaseWorkInput, Dataset } from '../api/types';
import { Dl, Notice, Panel, TableScroll } from '../components/ui';
import { errorText, newId } from '../store';

const messages: Record<string, string> = {
  INFEASIBLE: 'Řešič prokázal neřešitelnost v uvedeném rozsahu.',
  UNKNOWN: 'Řešič v daném limitu nerozhodl.', WALL_LIMIT: 'Vypršel časový limit.', OPERATION_LIMIT: 'Byl vyčerpán limit operací.',
  BOUND: 'Předchozí hledání dosáhlo svého limitu.', CONFLICT_ATTEMPT_LIMIT: 'Automatické kolo vyčerpalo pokusy.',
  SCOPE_DENIED: 'Pro rozsah chybí přesný souhlas vlastníka.', CONSENT_DENIED: 'Některá z dotčených stran změnu neschválila.',
  CANDIDATE_STALE_OR_SCOPE_DENIED: 'Návrh zastaral nebo jeho rozsah už není povolen.',
  NO_NEW_LEGAL_STRATEGY: 'Pro toto kolo už nejsou k dispozici další odlišné povolené pokusy.',
  IMMUTABLE_OR_PROTECTED: 'Závislá událost je zamčená nebo chráněná.',
  RETAINED_BOARD_INVALID: 'Po odložení by zbývající plán porušil tvrdé omezení.',
  SCOPE_LIMIT: 'Rozsah překračuje povolený limit.', SEMANTIC_CONSENT_REQUIRED: 'Rozsah podléhá zvláštnímu vyjednávání.',
  VERIFIED_COMPLETE: 'Ověřený úplný návrh', VERIFIED_PARTIAL: 'Ověřený částečný návrh',
  COMMITTED: 'Návrh byl nezávisle ověřen a zapsán s přesnými souhlasy.',
  READY: 'Průzkum je připravený.', SCOPED_REVIEW: 'Vznikl navázaný výstup pro ruční dořešení.',
  NO_CONSENSUS: 'Panel nedospěl k většinové shodě.', MAJORITY: 'Většinové doporučení', UNANIMOUS: 'Jednomyslné doporučení',
  PANEL_NOT_REQUIRED: 'Pro jednu dostupnou cestu se panel nespouští.',
  VALID: 'Platný hlas', ABSTAIN: 'Zdržel se', INVALID_VOTE: 'Odpověď neprošla kontrolou důkazů.',
  MODEL_UNAVAILABLE: 'Místní model není dostupný.', INFERENCE_BUDGET_OR_CANCELLED: 'Hlasování přerušeno nebo vyčerpán rozpočet modelu.',
  EXCLUSION_NOT_ELIGIBLE: 'Tuto skupinu událostí nelze odložit.', EXCLUSION_CONSENT_DENIED: 'Chybí schválení dotčené strany.',
  STALE_CASE_EVIDENCE: 'Případ se mezitím změnil. Obnovte jeho stav.', CANCELLED: 'Práce na případu byla zastavena.',
  INTERRUPTED: 'Práce byla přerušena. Zarezervovaný pokus zůstává evidován.',
};
const roles: Record<string, string> = { ACADEMIC: 'Akademická hlediska', IMPACT: 'Dopady na účastníky', FAIRNESS: 'Spravedlivé rozložení změn' };
const describe = (code: string | null | undefined) => code ? messages[code] ?? code : '';

export function RecoveryCase({ dossier, dataset, onRefresh, disconnected }: {
  dossier: CaseDossier; dataset: Dataset; onRefresh: () => void; disconnected: boolean;
}) {
  const state = dossier.recovery!;
  const packet = state.evidence;
  const [picked, setPicked] = useState<{ action: CaseWorkAction; ref: string; events?: string[] } | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ status: string; child?: string } | null>(null);
  const [error, setError] = useState('');
  const request = useRef<{ key: string; id: string } | null>(null);
  useEffect(() => { setPicked(null); setConfirmed(false); }, [state.board_hash, state.seq, packet?.packet_id]);
  const locked = disconnected || state.read_only || busy;
  const name = (id: string) => {
    const event=dataset.events.find(e => e.event_id===id);
    return dataset.components.find(c => c.component_id===event?.component_id)?.name ?? id;
  };
  const slot = (assignment: { day: number; period: number; room_id: string } | null) => {
    if (!assignment) return 'Nepřiřazeno';
    const calendar=dataset.calendar.periods.find(p=>p.period_id===assignment.period);
    const mins=calendar?.start_minute;
    const start=mins===undefined ? `blok ${assignment.period+1}` : `${Math.floor(mins/60)}:${String(mins%60).padStart(2,'0')}`;
    return `${['po','út','st','čt','pá','so','ne'][assignment.day] ?? `den ${assignment.day}`} ${start}, ${assignment.room_id}`;
  };
  const send = async (action: CaseWorkAction, reference?: string, events?: string[]) => {
    if (locked || !api.caseWork) return;
    const body: CaseWorkInput = { action, expected_seq:state.seq, expected_revision:dossier.board_revision,
      board_hash:state.board_hash, ...(reference ? { reference_id:reference, confirmed:true } : {}),
      ...(events ? { event_ids:events, reason:reason.trim() } : {}) };
    const key=JSON.stringify(body);
    if (request.current?.key!==key) request.current={key,id:newId('case-work')};
    setBusy(true);setError('');setResult(null);
    try {
      const answer=await api.caseWork(dossier.run_id,dossier.case.case_id,{...body,request_id:request.current.id});
      setResult({ status:answer.status, child:answer.child_run_id });
      request.current=null;setConfirmed(false);setPicked(null);
    } catch (failure) { setError(errorText(failure)); }
    finally { setBusy(false);onRefresh(); }
  };
  const change = async (action: 'DEFER' | 'ABORT') => {
    if (locked || !confirmed) return;
    setBusy(true);setError('');
    try {
      const reply=await api.decide(dossier.run_id,dossier.case.case_id,{request_id:newId('case-decision'),
        expected_board_revision:dossier.board_revision,action});
      setResult({status:reply.message});setConfirmed(false);
    } catch (failure) { setError(errorText(failure)); }
    finally { setBusy(false);onRefresh(); }
  };
  const cancel = async () => {
    try { await api.sendCommand(dossier.run_id,{command:'STOP',request_id:newId('case-stop')}); }
    catch (failure) { setError(errorText(failure)); }
    finally { onRefresh(); }
  };
  const select = (action: CaseWorkAction, ref: string, events?: string[]) => {
    setPicked({action,ref,events});setConfirmed(false);setReason('');
    document.getElementById('case-confirmation')?.focus();
  };
  return <div className="page">
    <a className="btn" href="#/planning">Zpět k běhu</a>
    <h1>Řešení konfliktu</h1>
    <Notice tone="warn">{state.read_only ? 'Případ patří k ukončenému běhu nebo k předchozí verzi rozvrhu.' :
      describe(dossier.reason_code) || 'Rozvrh čeká na rozhodnutí.'}</Notice>
    <Panel title="Rozsah konfliktu">
      <Dl items={[
        ['Revize rozvrhu', dossier.board_revision], ['Nevyřešené události', dossier.case.event_ids.length],
        ['Neúspěšné pokusy celkem', dossier.case.attempts?.used ?? 0], ['Propojené linie', state.recovery_group.length],
        ['Zbývající rozpočet běhu', `${state.global_budget.operations ?? 0} operací, ${state.global_budget.calls ?? 0} volání modelu, ${Math.floor(state.global_budget.seconds ?? 0)} s`],
        ['Dotčení vlastníci', packet?.parties.join(', ') || 'Zjišťují se průzkumem'],
      ]} />
      <ul>{(packet?.targets ?? dossier.case.event_ids.map(event_id=>({event_id,name:name(event_id),owner:'',placements:null}))).map(e=><li key={e.event_id}>
        <strong>{e.name}</strong> · <code>{e.event_id}</code>{e.owner && ` · ${e.owner}`}{e.placements!==null && ` · ${e.placements} staticky kompatibilních umístění`}
      </li>)}</ul>
      {!!packet?.blockers.length && <details><summary>Přiřazené události s doloženou kolizí</summary><ul>
        {packet.blockers.map(e=><li key={e.event_id}>{e.name} · {e.owner} · {e.rules?.join(', ')}{e.locked && ' · zamčeno'}</li>)}
      </ul></details>}
    </Panel>
    {error && <Notice tone="danger">{error}</Notice>}
    {result && <Notice tone="info">{describe(result.status)}{result.child && <> <a href={`#/result/${encodeURIComponent(result.child)}`}>Otevřít výstup v upraveném rozsahu</a>.</>}</Notice>}
    {state.evidence_stale && <Notice tone="warn">Dřívější průzkum zastaral. Obnovte jej nad aktuální revizí.</Notice>}
    <Panel title="Průzkum a kola obnovy">
      <div className="actions">
        <button type="button" className="btn primary" disabled={locked} onClick={()=>void send('DIAGNOSE')}>Prozkoumat alternativy</button>
        {(busy || state.work_status) && <button type="button" className="btn" onClick={()=>void cancel()}>Zastavit práci na případu</button>}
        <button type="button" className="btn" onClick={onRefresh}>Obnovit stav</button>
      </div>
      {(busy || state.work_status) && <p role="status">Probíhá omezená práce na případu.</p>}
      {!!state.round_history.length && <ul>{state.round_history.map(round=><li key={round.round_id}>Kolo {round.round_number} · {round.failures}/{round.allowance} neúspěšných pokusů · {round.status==='OPEN'?'otevřené':round.status==='COMMITTED'?'se zápisem':'uzavřené'}</li>)}</ul>}
      {state.current_round ? <button className="btn" type="button" disabled={locked} onClick={()=>select('CONTINUE_ROUND',state.current_round!.round_id)}>Pokračovat ve schváleném kole</button>
        : packet?.next_round ? <><p>Ověřený plán hledání zahrnuje {packet.next_round.scopes.length} odlišných rozsahů nebo omezení hledání.</p>
          <details><summary>Rozsahy a limity nového kola</summary><ol>{packet.next_round.scopes.map((plan,index)=><li key={index}>{plan.scope.map(name).join(', ')} · {plan.seconds} s na pokus{plan.avoid.length>0 && ` · vyloučené sloty pro tento průzkum ${plan.avoid.map(s=>s.join('/')).join(', ')}`}</li>)}</ol></details>
          <button type="button" className="btn" disabled={locked} onClick={()=>select('START_NEW_ROUND',packet.next_round!.plan_id)}>Povolit dalších nejvýše 5 neúspěšných pokusů</button></>
          : packet && <p>V aktuálním rozsahu a rozpočtu chybí nový povolený plán. Zkontrolujte výstup průzkumu nebo možnosti ručního dořešení.</p>}
      {!!dossier.history.length && <details><summary>Historie pokusů a rozhodnutí</summary><ol>{dossier.history.map((item,index)=><li key={index}>{item.text} · {describe(item.result)}</li>)}</ol></details>}
      {!!packet?.attempts.length && <details><summary>Záznam omezeného průzkumu</summary><ul>{packet.attempts.map((a,i)=><li key={i}>Revize {a.revision}, {a.scope.length} událostí, limit {a.solver_limit} s · {describe(a.status)}</li>)}</ul></details>}
    </Panel>
    {packet && <>
      <Panel title="Ověřené alternativy">
        {packet.candidates.length===0 && <p>V prohledaném rozsahu nebyla nalezena ověřená alternativa. Zkontrolujte záznam průzkumu, dostupné kolo nebo ruční dořešení.</p>}
        {packet.candidates.map((candidate,index)=><section key={candidate.candidate_id}>
          <h3>{index+1}. {describe(candidate.kind)}</h3>
          <p>Nově přiřazeno {candidate.newly_assigned} · Zbývá {candidate.remaining} · Přesuny {candidate.moves} · Dotčení studenti {candidate.students} · Vyučující {candidate.teachers}</p>
          <p>Změna prostojů {candidate.gap_delta} min · Změna přesunů mezi budovami {candidate.travel_delta} min · Souhlas při použití vyžadují {candidate.required_owners.join(', ')}</p>
          <TableScroll><table className="table"><thead><tr><th>Událost</th><th>Před změnou</th><th>Po změně</th></tr></thead><tbody>
            {candidate.before_after.map(move=><tr key={move.event_id}><td>{name(move.event_id)}<br/><code>{move.event_id}</code></td><td>{slot(move.before)}</td><td>{slot(move.after)}</td></tr>)}
          </tbody></table></TableScroll>
          <button type="button" className="btn" disabled={locked || !candidate.executable} onClick={()=>select('APPLY_CANDIDATE',candidate.candidate_id)}>Zvolit tento návrh</button>
        </section>)}
      </Panel>
      <Panel title="Ruční dořešení v upraveném rozsahu">
        <p>Odložení zapíše přesné události do samostatného výstupu k ručnímu dořešení. Původní dataset a jeho požadavky zůstávají zachované.</p>
        {packet.exclusions.map(option=><details key={option.proposal_id}>
          <summary>{option.name} · {option.owner} · {option.events.length} událostí{!option.eligible && ' · nelze odložit'}</summary>
          <ul>{option.events.map(event=><li key={event}><code>{event}</code> · {option.assigned_events.includes(event)?'přiřazena':'nepřiřazena'}</li>)}</ul>
          <p>{option.assigned}/{option.active_total} v upraveném rozsahu · {option.required_manual} z {option.original_total} k ručnímu dořešení · {option.students} studentů · souhlasy {option.required_owners.join(', ')}</p>
          {option.blockers.length>0 && <p>{option.blockers.map(describe).join(' ')}</p>}
          <button type="button" className="btn" disabled={locked || !option.eligible}
            onClick={()=>select('EXCLUDE_FOR_MANUAL_WORK',option.proposal_id,option.events)}>Zvolit přesný rozsah</button>
        </details>)}
      </Panel>
      <Panel title="Nestranný poradní panel">
        <p>Tři hodnoticí role pracují se stejnými ověřenými fakty. Mohou používat stejný místní model. Doporučení podléhá rozhodnutí člověka a souhlasům dotčených stran.</p>
        <button type="button" className="btn" disabled={locked || !!state.panel} onClick={()=>void send('ADVISE')}>Vyžádat místní poradní panel</button>
        {state.panel && <>
          <p><strong>{describe(state.panel.status)}</strong>{state.panel.recommendation && ` · volba ${state.panel.recommendation.slice(0,12)}`}</p>
          {state.panel.differs_from_baseline && <p>Deterministické porovnání upřednostnilo volbu {state.panel.baseline.slice(0,12)} podle zbývajících událostí, dopadů a doložených přemístění.</p>}
          <ul>{state.panel.votes.map(vote=><li key={vote.role}><strong>{roles[vote.role] ?? vote.role}</strong> · {describe(vote.status)}
            {vote.configured_model && ` · nastavený ${vote.configured_model}`}{vote.actual_model && ` · skutečný ${vote.actual_model}`}{vote.candidate_id && ` · ${vote.candidate_id.slice(0,12)}`}
            {!!vote.supporting_fact_ids?.length && <ul>{vote.supporting_fact_ids.map(key=><li key={key}>{state.panel?.evidence?.[key]?.metric ?? key} · {JSON.stringify(state.panel?.evidence?.[key]?.value)}</li>)}</ul>}
          </li>)}</ul>
        </>}
      </Panel>
    </>}
    {!state.read_only && <Panel id="case-confirmation" title="Potvrzení rozhodnutí">
      {picked && <p>Vybraná akce · {picked.action==='START_NEW_ROUND'?'Dalších nejvýše pět neúspěšných pokusů':picked.action==='CONTINUE_ROUND'?'Využít zbývající příděl kola':picked.action==='APPLY_CANDIDATE'?'Použít ověřenou alternativu':'Odložit vybrané události do ručního dořešení'}.</p>}
      {!!picked?.events && <label className="field">Důvod odložení<input required maxLength={400} value={reason} onChange={event=>setReason(event.target.value)} /></label>}
      <label className="check"><input type="checkbox" checked={confirmed} onChange={event=>setConfirmed(event.target.checked)} /> Potvrzuji uvedený dopad pro revizi {dossier.board_revision}.</label>
      <div className="actions">
        {picked ? <>
          <button className="btn primary" type="button" disabled={locked || !confirmed || (!!picked.events && !reason.trim())}
            onClick={()=>void send(picked.action,picked.ref,picked.events)}>Potvrdit vybranou akci</button>
          <button className="btn" type="button" onClick={()=>{setPicked(null);setConfirmed(false);}}>Zrušit výběr</button>
        </> : <>
          {dossier.allowed_actions.some(a=>a.action==='DEFER') && <button className="btn" type="button" disabled={locked || !confirmed} onClick={()=>void change('DEFER')}>Odložit případ</button>}
          {dossier.allowed_actions.some(a=>a.action==='ABORT') && <button className="btn" type="button" disabled={locked || !confirmed} onClick={()=>void change('ABORT')}>Ukončit běh</button>}
        </>}
      </div>
    </Panel>}
  </div>;
}
