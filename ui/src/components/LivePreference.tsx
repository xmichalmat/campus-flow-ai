import { useState } from 'react';
import { live } from '../api/http';
import { errorText } from '../store';
import { Notice, Panel } from './ui';

export function LivePreference({ runId }: { runId: string }) {
  const [text, setText] = useState('');
  const [proposal, setProposal] = useState<Record<string, unknown> | null>(null);
  const [child, setChild] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const item = proposal?.proposal;
  const proposalId = item && typeof item === 'object' && 'proposal' in item && typeof item.proposal === 'string'
    ? item.proposal : null;
  const act = async (approve: boolean) => {
    setBusy(true);
    setError(null);
    try {
      if (approve && proposalId) {
        const reply = await live.approve(runId, proposalId);
        setChild(reply.child_run_id ?? null);
        if (!reply.child_run_id) setError(reply.outcome ?? 'Backend nevytvořil navazující běh.');
        setProposal(null);
      } else {
        const reply = await live.preview(runId, text);
        setProposal(reply.result ?? { outcome: reply.outcome });
      }
    } catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  };
  return <Panel title="Měkká preference">
    <p className="help">Backend podporuje omezení mezer konkrétní skupiny. Před schválením zobrazí návrh. Schválený návrh může vytvořit samostatný navazující běh.</p>
    <label htmlFor="live-preference">Zadání preference</label>
    <input id="live-preference" value={text} maxLength={400} onChange={event => {
      setText(event.target.value); setProposal(null); setChild(null);
    }} />
    <div className="actions">
      <button className="btn" disabled={busy || !text.trim()} onClick={() => void act(false)}>Zobrazit návrh</button>
      {proposalId && <button className="btn primary" disabled={busy} onClick={() => void act(true)}>Schválit návrh</button>}
    </div>
    {error && <Notice tone="danger">{error}</Notice>}
    {proposal && <pre className="wrap">{JSON.stringify(proposal, null, 2)}</pre>}
    {child && <a href={`#/result/${encodeURIComponent(child)}`}>Otevřít navazující výsledek</a>}
  </Panel>;
}
