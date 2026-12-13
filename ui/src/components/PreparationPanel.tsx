import { useEffect, useState } from 'react';
import { live, type PrepJob } from '../api/http';
import { acceptImport, errorText } from '../store';
import { Notice, Panel } from './ui';

export function PreparationPanel({ disabled }: { disabled: boolean }) {
  const [job, setJob] = useState<PrepJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = job?.state === 'RUNNING' || job?.state === 'QUEUED' || job?.state === 'VALIDATING';
  useEffect(() => {
    if (!active || !job) return;
    let mounted = true;
    const poll = setTimeout(async () => {
      try {
        const updated = await live.prepStatus(job.job_id);
        if (!mounted) return;
        setJob(updated);
        if (updated.import_id) await acceptImport(updated.import_id);
      } catch (problem) {
        if (mounted) {
          setError(errorText(problem));
          setJob(null);
        }
      }
    }, 850);
    return () => { mounted = false; clearTimeout(poll); };
  }, [active, job]);

  const start = async (mode: PrepJob['mode']) => {
    setBusy(true);
    setError(null);
    try { setJob(await live.prepare(mode)); }
    catch (problem) { setError(errorText(problem)); }
    finally { setBusy(false); }
  };
  return <Panel title="Příprava demonstračních dat">
    <p className="help">Připravené demo použije ověřené výstupy pro 25 ilustračních PDF a tři ruční opravy. Živá ukázka zpracuje jeden ilustrační dokument pro kontrolu a nevytváří plánovací dataset.</p>
    <div className="actions">
      <button className="btn primary" disabled={disabled || active || busy} onClick={() => void start('prepared')}>Připravit syntetické demo</button>
      <button className="btn" disabled={disabled || active || busy} onClick={() => void start('live_sample')}>Živá extrakce jednoho PDF</button>
      {active && job.state !== 'VALIDATING' && <button className="btn danger" onClick={() => void live.cancelPrep(job.job_id).then(setJob, problem => setError(errorText(problem)))}>Zrušit přípravu</button>}
    </div>
    {error && <Notice tone="danger">{error}</Notice>}
    {job && <p role="status">{job.mode === 'prepared' ? 'Připravená data' : 'Živá extrakce'} · {job.state}{job.outcome ? ` · ${job.outcome}` : ''}</p>}
    {job?.report && <dl className="details">{Object.entries(job.report).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{String(value)}</dd></div>)}</dl>}
  </Panel>;
}
