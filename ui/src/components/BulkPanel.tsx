import { useEffect, useRef, useState } from 'react';
import { bulk, type BulkAction, type BulkJob, type DocumentReview } from '../api/http';
import { acceptImport, errorText } from '../store';
import { Notice, Panel } from './ui';

const LABELS: Record<string, string> = {
  INVENTORIED: 'Inventář připraven', RUNNING: 'Probíhá živá extrakce', PAUSE_PENDING: 'Čeká na dokončení dokumentu',
  PAUSED: 'Pozastaveno', INTERRUPTED: 'Přerušeno', CANCELLED: 'Zrušeno', REVIEW: 'Připraveno ke kontrole',
  BUILDING: 'Vytváří se dataset', DATASET_READY: 'Dataset ověřen a připraven', FAILED: 'Extrakce selhala',
  ACCEPTED: 'Zpracováno', NEEDS_OCR: 'Chybí textová vrstva, vyžaduje OCR', INVALID_PDF: 'Neplatný PDF soubor',
  PENDING: 'Čeká', DUPLICATE: 'Shodný soubor', APPLYING_REVIEW: 'Ukládá se kontrola',
};
const ERRORS: Record<string, string> = {
  MISSING_SUPPLEMENTARY_TABLES: 'Nejdřív doplňte požadované tabulky.',
  EXTRACTION_INCOMPLETE: 'Extrakce ještě není úplná. Zkontrolujte neúspěšné dokumenty.',
  DRAFT_REVIEW_REQUIRED: 'Před exportem zkontrolujte nebo opravte označený záznam.',
  INVALID_OR_STALE_CORRECTION: 'Oprava neodpovídá aktuálnímu záznamu nebo kontraktu.',
  PREPARATION_CONFIGURATION_CHANGED: 'Model, konfigurace nebo zdroje parseru se změnily. Založte novou úlohu.',
  UNSAFE_ARCHIVE_PATH: 'ZIP obsahuje nepovolenou cestu.',
  ARCHIVE_PATH_COLLISION: 'ZIP obsahuje kolidující názvy.',
  UNEXPECTED_ARCHIVE_ENTRY: 'Obsah ZIPu neodpovídá účelu nahrávání.',
  ARCHIVE_EXPANSION_LIMIT: 'ZIP po rozbalení překračuje limity.',
  PDF_EXTRACTION_MODEL_UNAVAILABLE: 'V Nastavení ověřte dostupnost modelu pro extrakci PDF.',
};
const label = (state: string) => LABELS[state] ?? 'Stav není dostupný';
const isActive = (state: string) => ['RUNNING', 'PAUSE_PENDING', 'BUILDING', 'APPLYING_REVIEW'].includes(state);

function download(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function BulkPanel({ disabled }: { disabled: boolean }) {
  const [job, setJob] = useState<BulkJob | null>(null);
  const [recent, setRecent] = useState<Omit<BulkJob, 'documents'>[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [review, setReview] = useState<{ number: number; data: DocumentReview } | null>(null);
  const [draft, setDraft] = useState('');
  const [reason, setReason] = useState('');
  const [edits, setEdits] = useState('');
  const [decision, setDecision] = useState('approve');
  const currentUpload = useRef<{ file: File; requestId: string } | null>(null);
  const lastId = useRef<string | null>(null);

  const refreshList = () => bulk.list().then(setRecent, () => {});
  useEffect(() => { void refreshList(); }, []);
  const select = (value: BulkJob) => {
    lastId.current = value.job_id;
    setJob(value);
  };
  const problem = (e: unknown) => {
    const code = e && typeof e === 'object' && 'code' in e ? String(e.code) : '';
    setError(ERRORS[code] ?? errorText(e));
  };
  const action = async (execute: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await execute(); }
    catch (e) { problem(e); }
    finally { setBusy(false); }
  };
  useEffect(() => {
    if (!job || !isActive(job.state)) return;
    let disposed = false;
    const timer = setTimeout(() => {
      void bulk.status(job.job_id).then(value => {
        if (!disposed && lastId.current === job.job_id) setJob(value);
      }, e => { if (!disposed) problem(e); });
    }, 850);
    return () => { disposed = true; clearTimeout(timer); };
  }, [job]);

  const upload = (file: File) => void action(async () => {
    if (file.size > 16 * 1024 * 1024) throw new Error('ZIP může mít nejvýše 16 MiB.');
    const previous = currentUpload.current;
    const requestId = previous?.file === file ? previous.requestId : crypto.randomUUID();
    currentUpload.current = { file, requestId };
    select(await bulk.upload(file, requestId));
    currentUpload.current = null;
    setReview(null);
    void refreshList();
  });
  const control = (command: BulkAction) => job && void action(async () => select(await bulk.control(job.job_id, command)));
  const inspect = (number: number) => job && void action(async () => {
    const data = await bulk.document(job.job_id, number);
    setReview({ number, data }); setDraft(data.drafts[0]?.draft_id ?? ''); setReason(''); setEdits('');
  });

  return <Panel title="Vytvořit vlastní dataset">
    <p>Nahrajte ZIP se sylaby PDF. Vnořené složky jsou povolené. Limit je 16 MiB a 256 dokumentů.
      Dokumenty zpracovává místní model. Plánovací dataset vyžaduje samostatné rozvrhové tabulky.</p>
    <div className="toolbar">
      <label className="field">ZIP se sylaby<input type="file" accept=".zip,application/zip" disabled={busy || disabled}
        onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) upload(file); }} /></label>
      {recent.length > 0 && <label className="field">Dřívější úloha<select value={job?.job_id ?? ''}
        onChange={event => { const id = event.target.value; if (id) void action(async () => { select(await bulk.status(id)); setReview(null); }); }}>
        <option value="">Vyberte úlohu</option>
        {recent.map(row => <option key={row.job_id} value={row.job_id}>
          {new Date(row.created_at * 1000).toLocaleString('cs')} · {row.counts.discovered} PDF · {label(row.state)}
        </option>)}
      </select></label>}
    </div>
    {error && <Notice tone="danger">{error}</Notice>}
    {job && <>
      <p role="status"><strong>{label(job.state)}</strong> · {job.counts.processed}/{job.counts.discovered} zpracováno · {job.counts.accepted} hotovo · {job.counts.review} ke kontrole · {job.counts.failed} chyb · {job.counts.duplicates} duplicit · {Math.round(job.elapsed_seconds)} s</p>
      {job.runtime && <p>{job.runtime.provider} · {job.runtime.model} · revize nastavení {job.runtime.settings_revision}</p>}
      <div className="actions">
        {job.state === 'INVENTORIED' && <button className="btn primary" disabled={busy || disabled} onClick={() => control('START')}>Spustit živou extrakci</button>}
        {job.state === 'RUNNING' && <button className="btn" disabled={busy} onClick={() => control('PAUSE')}>Pozastavit po dokumentu</button>}
        {['RUNNING','PAUSE_PENDING'].includes(job.state) && <button className="btn danger" disabled={busy} onClick={() => control('CANCEL')}>Zrušit extrakci</button>}
        {['PAUSED','INTERRUPTED','CANCELLED'].includes(job.state) && <button className="btn" disabled={busy || disabled} onClick={() => control('RESUME')}>Pokračovat v extrakci</button>}
        {job.documents.some(row => row.state === 'FAILED' && row.attempts < 2) && !isActive(job.state) &&
          <button className="btn" disabled={busy || disabled} onClick={() => control('RETRY')}>Zkusit neúspěšné dokumenty znovu</button>}
      </div>
      <details>
        <summary>Inventář a kontrola dokumentů</summary>
        <ul className="rows">{job.documents.map(doc => <li key={doc.number}>
          <strong>{doc.name}</strong> · {label(doc.state)}{doc.duplicate_of && ` · shoda s #${doc.duplicate_of}`}
          <span className="help mono wrap"> SHA-256 {doc.sha256}</span>
          {['ACCEPTED','REVIEW'].includes(doc.state) && <button className="btn" disabled={busy} onClick={() => inspect(doc.number)}>Zobrazit extrakci</button>}
        </li>)}</ul>
      </details>
      {review && <details open>
        <summary>Zdrojová zjištění, validace a opravy dokumentu #{review.number}</summary>
        <pre className="wrap">{JSON.stringify(review.data, null, 2)}</pre>
        <button className="btn" onClick={() => download('extrakce.json', new Blob([JSON.stringify(review.data)], { type: 'application/json' }))}>Stáhnout zjištění</button>
        {review.data.drafts.length > 0 && <form onSubmit={event => {
          event.preventDefault();
          void action(async () => {
            const values: unknown = edits.trim() ? JSON.parse(edits) : [];
            if (!Array.isArray(values)) throw new Error('Úpravy zadejte jako pole JSON.');
            select(await bulk.review(job.job_id, { document_number: review.number, draft_id: draft, reason, edits: values, decision }));
            const data = await bulk.document(job.job_id, review.number);
            setReview({ number: review.number, data }); setReason(''); setEdits('');
          });
        }}>
          <label className="field">Záznam<select value={draft} onChange={event => setDraft(event.target.value)}>
            {review.data.drafts.map(row => <option key={row.draft_id} value={row.draft_id}>{row.draft_id}</option>)}
          </select></label>
          <label className="field">Odůvodnění kontroly<input required maxLength={500} value={reason} onChange={event => setReason(event.target.value)} /></label>
          <label className="field">Strukturované úpravy (JSON)<textarea value={edits} onChange={event => setEdits(event.target.value)}
            placeholder='[{"field_path":"credits","value":4}]' /></label>
          <label className="field">Rozhodnutí<select value={decision} onChange={event => setDecision(event.target.value)}>
            <option value="approve">Schválit</option><option value="needs_review">Vrátit ke kontrole</option><option value="reject">Odmítnout</option>
          </select></label>
          <button className="btn" disabled={busy || isActive(job.state)}>Uložit kontrolu</button>
        </form>}
      </details>}
      <h3>Rozvrhové tabulky</h3>
      <p>Doplňte oprávněná vlastní data. Syntetické tabulky musí být zřetelně označené. Aplikace sama nevytváří studenty, místnosti ani dostupnost.</p>
      {job.missing_tables.length > 0 && <p>Chybí {job.missing_tables.join(', ')}.</p>}
      <div className="toolbar">
        <label className="field">ZIP doplňkových tabulek<input type="file" accept=".zip,application/zip"
          disabled={busy || isActive(job.state)}
          onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void action(async () => select(await bulk.tables(job.job_id, file))); }} /></label>
        <button className="btn" disabled={busy} onClick={() => void action(async () => download('sablony-rozvrhu.zip', await bulk.templates()))}>Stáhnout šablony</button>
      </div>
      {job.issues.length > 0 && <ul>{job.issues.map((issue, index) => <li key={index}>
        {ERRORS[issue.code] ?? issue.code}{issue.file ? ` · ${issue.file}` : ''}{issue.row ? ` · řádek ${issue.row}` : ''}
      </li>)}</ul>}
      <div className="actions">
        <button className="btn" disabled={busy || isActive(job.state) || job.missing_tables.length > 0}
          onClick={() => void action(async () => select(await bulk.build(job.job_id)))}>Vytvořit a ověřit dataset</button>
        {job.fingerprint && <>
          <button className="btn" disabled={busy} onClick={() => void action(async () => download('campusflow_dataset_v1.zip', await bulk.download(job.job_id)))}>Stáhnout dataset ZIP</button>
          <button className="btn primary" disabled={busy || disabled} onClick={() => void action(async () => acceptImport((await bulk.use(job.job_id)).import_id))}>Použít pro plánování</button>
        </>}
        {!isActive(job.state) && <button className="btn danger" disabled={busy} onClick={() => {
          if (window.confirm('Trvale odstranit zdrojová PDF, extrakce a soubory této úlohy? Již importovaný dataset zůstane.')) {
            void action(async () => { await bulk.remove(job.job_id); lastId.current = null; setJob(null); setReview(null); await refreshList(); });
          }
        }}>Odstranit místní úlohu</button>}
      </div>
    </>}
  </Panel>;
}
