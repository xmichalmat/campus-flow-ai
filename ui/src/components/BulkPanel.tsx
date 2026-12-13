import { useEffect, useRef, useState } from 'react';
import { bulk, type BulkAction, type BulkJob, type DocumentReview, type SupplementProfile, type UploadedTable } from '../api/http';
import { ApiError, type Issue } from '../api/types';
import { acceptImport, errorText } from '../store';
import { Badge, Notice, Panel } from './ui';

type TableMode = 'own' | 'auto' | 'fill';

const EXPECTED_TABLES = [
  'dataset_meta.json', 'academic_calendar.json', 'buildings.csv', 'building_travel.csv', 'rooms.csv',
  'teachers.csv', 'groups.csv', 'agents.csv', 'students.csv', 'study_plans.csv', 'sections.csv',
  'planning_ownership.csv',
] as const;

const LABELS: Record<string, string> = {
  INVENTORIED: 'Inventář připraven', RUNNING: 'Probíhá živá extrakce', PAUSE_PENDING: 'Čeká na dokončení dokumentu',
  PAUSED: 'Pozastaveno', INTERRUPTED: 'Přerušeno', CANCELLED: 'Zrušeno', REVIEW: 'Připraveno ke kontrole',
  BUILDING: 'Vytváří se dataset', DATASET_READY: 'Dataset ověřen a připraven', FAILED: 'Extrakce selhala',
  ACCEPTED: 'Zpracováno', NEEDS_OCR: 'Chybí textová vrstva, vyžaduje OCR', INVALID_PDF: 'Neplatný PDF soubor',
  PENDING: 'Čeká', DUPLICATE: 'Shodný soubor', APPLYING_REVIEW: 'Ukládá se kontrola',
};
const ERRORS: Record<string, string> = {
  MISSING_SUPPLEMENTARY_TABLES: 'Nejdřív nahrajte všechny požadované rozvrhové tabulky nebo zvolte jejich automatické doplnění.',
  EXTRACTION_INCOMPLETE: 'Extrakce ještě není úplná. Dokončete nebo zkontrolujte neúspěšné dokumenty.',
  DRAFT_REVIEW_REQUIRED: 'Před exportem zkontrolujte nebo opravte označený záznam.',
  INVALID_OR_STALE_CORRECTION: 'Oprava neodpovídá aktuálnímu záznamu nebo kontraktu.',
  PREPARATION_CONFIGURATION_CHANGED: 'Model, konfigurace nebo zdroje parseru se změnily. Založte novou úlohu.',
  UNSAFE_ARCHIVE_PATH: 'Soubor nebo ZIP obsahuje nepovolenou cestu.',
  ARCHIVE_PATH_COLLISION: 'Nahrávané soubory nebo ZIP obsahují kolidující názvy.',
  UNEXPECTED_ARCHIVE_ENTRY: 'Nahraný soubor nebo položka v ZIPu nepatří mezi 12 podporovaných rozvrhových tabulek.',
  ARCHIVE_EXPANSION_LIMIT: 'ZIP po rozbalení překračuje povolené limity.',
  INVALID_ARCHIVE: 'ZIP archiv je poškozený nebo nečitelný.',
  INVALID_SUPPLEMENTARY_TABLE: 'Nahraná rozvrhová tabulka obsahuje chybu formátu. Dříve nahrané platné tabulky zůstaly zachovány.',
  INVALID_ENCODING: 'Soubor není v kódování UTF-8.',
  INVALID_JSON: 'Neplatná struktura JSON.',
  INVALID_CSV: 'Neplatný formát CSV.',
  EMPTY_CSV: 'CSV soubor je prázdný nebo nemá hlavičku.',
  MISSING_REQUIRED_COLUMN: 'Chybí povinný sloupec.',
  MISSING_REQUIRED_FIELD: 'Chybí povinná hodnota.',
  MISSING_ID: 'Chybí identifikátor řádku.',
  INVALID_ENUM: 'Nepovolená hodnota výčtu.',
  INVALID_VALUE: 'Neplatná hodnota pole.',
  INVALID_SLOT: 'Neplatný časový slot (očekává se formát den:perioda, např. 0:2).',
  INVALID_CALENDAR: 'Neplatný rozvrhový kalendář (zkontrolujte days a periods).',
  PDF_EXTRACTION_MODEL_UNAVAILABLE: 'V Nastavení ověřte dostupnost modelu pro extrakci PDF.',
  SYNTHETIC_SUPPLEMENTATION_APPROVAL_REQUIRED: 'Nejdřív potvrďte povolení automatického doplnění pro simulaci.',
  SUPPLEMENT_FACT_REVIEW_REQUIRED: 'Ověřte uvedené zjištění proti zdrojovému PDF a zaznamenejte opravu.',
  SUPPLEMENT_DURATION_CALENDAR_MISMATCH: 'Délka výuky neodpovídá zvolenému bloku. Upravte profil nebo zkontrolujte jednotky ve zdroji.',
  SUPPLEMENT_NO_COMPATIBLE_ROOM: 'Pro sekci chybí vhodná místnost. Zkontrolujte kapacitu, vybavení nebo přiložené místnosti.',
  SUPPLEMENT_METADATA_CLASSIFICATION_CONFLICT: 'Upravená metadata musí zachovat doloženou klasifikaci a údaje o původu.',
  INVALID_SUPPLEMENT_PROFILE_OR_TABLES: 'Zkontrolujte rozsahy profilu a formát dodaných tabulek. Každá skupina má jednoho vlastníka.',
  SUPPLEMENT_ENROLLMENT_PROFILE_MISMATCH: 'Profil nemá dost účastníků pro doložené počty studentů nebo paralelních sekcí.',
  SUPPLEMENT_ONE_TEACHER_REQUIRED: 'Při kontrole záznamu určete jednoho odpovědného vyučujícího.',
  SUPPLEMENT_UNSUPPORTED_EQUIPMENT_REVIEW: 'Při kontrole převeďte doložený požadavek na podporované vybavení nebo doplňte způsobilé místnosti.',
};
const LARGE: SupplementProfile = { seed: 42, students: 1000, groups: 20, owners: 20, rooms: 40, buildings: 4, days: 5, slots: 6, minutes: 75 };
const SMALL: SupplementProfile = { ...LARGE, students: 36, groups: 3, owners: 3, rooms: 8, buildings: 2 };
const PROFILE_FIELDS: [keyof SupplementProfile, string, number, number][] = [
  ['seed', 'Semínko', 0, 2147483647], ['students', 'Studenti', 1, 4000], ['groups', 'Skupiny a vlastníci', 1, 80],
  ['rooms', 'Místnosti', 1, 200], ['buildings', 'Budovy', 1, 20], ['days', 'Dny', 1, 7],
  ['slots', 'Bloky za den', 1, 12], ['minutes', 'Minut v bloku', 15, 180],
];
const FEASIBILITY: Record<string, string> = { FEASIBLE: 'Řešitelné', INFEASIBLE: 'Prokázaná neřešitelnost', UNKNOWN: 'Řešitelnost zatím nepotvrzená' };
const TABLE_SOURCE: Record<string, string> = { generated: 'vygenerováno', supplied: 'dodáno uživatelem', derived: 'odvozeno ze zjištění a profilu' };
const DATA_KIND_LABEL: Record<string, string> = { hybrid: 'hybridní', synthetic: 'syntetický', real: 'reálný' };
const label = (state: string) => LABELS[state] ?? 'Stav není dostupný';
const isActive = (state: string) => ['RUNNING', 'PAUSE_PENDING', 'BUILDING', 'APPLYING_REVIEW'].includes(state);

function download(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function formatIssue(issue: { code: string; file?: string; row?: number; field?: string; pointer?: string; draft_id?: string; component_id?: string }) {
  const parts = [ERRORS[issue.code] ?? issue.code];
  if (issue.file) parts.push(issue.file);
  if (issue.row) parts.push(`řádek ${issue.row}`);
  if (issue.field) parts.push(`sloupec ${issue.field}`);
  else if (issue.pointer) parts.push(issue.pointer);
  if (issue.draft_id) parts.push(issue.draft_id);
  if (issue.component_id) parts.push(issue.component_id);
  return parts.join(' · ');
}

export function BulkPanel({ disabled }: { disabled: boolean }) {
  const [job, setJob] = useState<BulkJob | null>(null);
  const [recent, setRecent] = useState<Omit<BulkJob, 'documents'>[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorIssues, setErrorIssues] = useState<Issue[]>([]);
  const [tableNotice, setTableNotice] = useState<string | null>(null);
  const [review, setReview] = useState<{ number: number; data: DocumentReview } | null>(null);
  const [draft, setDraft] = useState('');
  const [reason, setReason] = useState('');
  const [edits, setEdits] = useState('');
  const [decision, setDecision] = useState('approve');
  const [tableMode, setTableMode] = useState<TableMode>('own');
  const [approved, setApproved] = useState(false);
  const [syntheticSources, setSyntheticSources] = useState(false);
  const [profile, setProfile] = useState<SupplementProfile>(SMALL);
  const [preview, setPreview] = useState<{ name: string; text: string; truncated: boolean } | null>(null);
  const currentUpload = useRef<{ files: File[]; requestId: string } | null>(null);
  const lastId = useRef<string | null>(null);

  const refreshList = () => bulk.list().then(setRecent, () => {});
  useEffect(() => { void refreshList(); }, []);

  const select = (value: BulkJob) => {
    const uploadedCount = value.uploaded_tables?.length ?? (EXPECTED_TABLES.length - value.missing_tables.length);
    if (lastId.current !== value.job_id) {
      setProfile(value.supplement?.profile ?? (value.counts.discovered <= 5 ? SMALL : LARGE));
      if (value.supplement?.profile) {
        setTableMode(uploadedCount > 0 ? 'fill' : 'auto');
      } else {
        setTableMode('own');
      }
      setApproved(false);
      setSyntheticSources(false);
      setPreview(null);
      setTableNotice(null);
    } else if (value.fingerprint !== job?.fingerprint) {
      setPreview(null);
    }
    lastId.current = value.job_id;
    setJob(value);
  };

  const problem = (e: unknown) => {
    const code = e && typeof e === 'object' && 'code' in e ? String(e.code) : '';
    setError(ERRORS[code] ?? errorText(e));
    setErrorIssues(e instanceof ApiError ? e.issues : []);
  };
  const action = async (execute: () => Promise<unknown>) => {
    setBusy(true); setError(null); setErrorIssues([]);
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

  const upload = (files: File[]) => void action(async () => {
    if (files.reduce((sum, file) => sum + file.size, 0) > 16 * 1024 * 1024) throw new Error('Vstupní soubory mohou mít dohromady nejvýše 16 MiB.');
    const previous = currentUpload.current;
    const same = previous?.files.length === files.length && files.every((file, i) => previous.files[i] === file);
    const requestId = same ? previous.requestId : crypto.randomUUID();
    currentUpload.current = { files, requestId };
    select(await bulk.upload(files, requestId));
    currentUpload.current = null;
    setReview(null);
    void refreshList();
  });

  const uploadTables = (files: File[], replace = false) => {
    if (!job || !files.length) return;
    void action(async () => {
      if (files.reduce((sum, file) => sum + file.size, 0) > 16 * 1024 * 1024) {
        throw new Error('Rozvrhové tabulky mohou mít dohromady nejvýše 16 MiB.');
      }
      const updated = await bulk.tables(job.job_id, files, replace);
      select(updated);
      const count = updated.uploaded_tables?.length ?? (EXPECTED_TABLES.length - updated.missing_tables.length);
      const fileLabel = files.length === 1 ? files[0].name : `${files.length} souborů`;
      setTableNotice(`Nahráno (${fileLabel}). Celkem připraveno ${count} z ${EXPECTED_TABLES.length} tabulek.`);
      if (tableMode === 'auto') setTableMode(updated.missing_tables.length === 0 ? 'own' : 'fill');
    });
  };

  const removeTables = (names: string[] = []) => {
    if (!job) return;
    void action(async () => {
      const updated = await bulk.removeTables(job.job_id, names);
      select(updated);
      setPreview(prev => (prev && (names.length === 0 || names.includes(prev.name)) ? null : prev));
      setTableNotice(names.length === 0 ? 'Všechny nahrané rozvrhové tabulky byly odebrány.' : `Tabulka ${names.join(', ')} byla odebrána.`);
    });
  };

  const control = (command: BulkAction) => job && void action(async () => select(await bulk.control(job.job_id, command)));
  const inspect = (number: number) => job && void action(async () => {
    const data = await bulk.document(job.job_id, number);
    setReview({ number, data }); setDraft(data.drafts[0]?.draft_id ?? ''); setReason(''); setEdits('');
  });

  const uploadedByName = new Map<string, UploadedTable>((job?.uploaded_tables ?? []).map(item => [item.name, item]));
  const uploadedCount = job ? (job.uploaded_tables?.length ?? (EXPECTED_TABLES.length - job.missing_tables.length)) : 0;
  const usesProfile = tableMode === 'auto' || tableMode === 'fill';
  const profileInvalid = PROFILE_FIELDS.some(([key, , min, max]) => !Number.isInteger(profile[key]) || profile[key] < min || profile[key] > max);
  const canBuild = !!job && !busy && !isActive(job.state) && ['REVIEW', 'DATASET_READY'].includes(job.state)
    && (usesProfile ? approved && !profileInvalid : job.missing_tables.length === 0);

  return <Panel title="Vytvořit vlastní dataset z PDF a tabulek">
    <p>1. Nahrajte sylaby PDF (nebo jeden ZIP). 2. Přiložte vlastní rozvrhové tabulky (ZIP nebo jednotlivé CSV/JSON soubory), nebo zvolte automatické doplnění. 3. Spusťte místní extrakci a sestavte dataset.</p>
    <div className="toolbar">
      <label className="field">Sylaby PDF nebo ZIP<input type="file" multiple accept=".zip,.pdf,application/zip,application/pdf" disabled={busy || disabled}
        onChange={event => { const files = Array.from(event.target.files ?? []); event.target.value = ''; if (files.length) upload(files); }} /></label>
      {recent.length > 0 && <label className="field">Dřívější úloha<select value={job?.job_id ?? ''}
        onChange={event => { const id = event.target.value; if (id) void action(async () => { select(await bulk.status(id)); setReview(null); }); }}>
        <option value="">Vyberte úlohu</option>
        {recent.map(row => <option key={row.job_id} value={row.job_id}>
          {new Date(row.created_at * 1000).toLocaleString('cs')} · {row.counts.discovered} PDF · {label(row.state)}
        </option>)}
      </select></label>}
    </div>
    {error && <Notice tone="danger">
      <div>{error}</div>
      {errorIssues.length > 0 && <ul style={{ marginTop: 6 }}>{errorIssues.map((iss, i) => <li key={i}>{formatIssue(iss)}</li>)}</ul>}
    </Notice>}
    {job && <>
      <p role="status"><strong>{label(job.state)}</strong> · {job.counts.processed}/{job.counts.discovered} zpracováno · {job.counts.accepted} hotovo · {job.counts.review} ke kontrole · {job.counts.failed} chyb · {job.counts.duplicates} duplicit · {Math.round(job.elapsed_seconds)} s</p>
      {job.runtime && <p>{job.runtime.provider} · {job.runtime.model} · revize nastavení {job.runtime.settings_revision}</p>}
      <div className="actions">
        {job.state === 'INVENTORIED' && <button type="button" className="btn primary" disabled={busy || disabled} onClick={() => control('START')}>Spustit živou extrakci</button>}
        {job.state === 'RUNNING' && <button type="button" className="btn" disabled={busy} onClick={() => control('PAUSE')}>Pozastavit po dokumentu</button>}
        {['RUNNING','PAUSE_PENDING'].includes(job.state) && <button type="button" className="btn danger" disabled={busy} onClick={() => control('CANCEL')}>Zrušit extrakci</button>}
        {['PAUSED','INTERRUPTED','CANCELLED'].includes(job.state) && <button type="button" className="btn" disabled={busy || disabled} onClick={() => control('RESUME')}>Pokračovat v extrakci</button>}
        {job.documents.some(row => row.state === 'FAILED' && row.attempts < 2) && !isActive(job.state) &&
          <button type="button" className="btn" disabled={busy || disabled} onClick={() => control('RETRY')}>Zkusit neúspěšné dokumenty znovu</button>}
      </div>
      <details>
        <summary>Inventář a kontrola dokumentů ({job.counts.discovered} PDF)</summary>
        <ul className="rows">{job.documents.map(doc => <li key={doc.number}>
          <strong>{doc.name}</strong> · {label(doc.state)}{doc.duplicate_of && ` · shoda s #${doc.duplicate_of}`}
          <span className="help mono wrap"> SHA-256 {doc.sha256}</span>
          {['ACCEPTED','REVIEW'].includes(doc.state) && <button type="button" className="btn" disabled={busy} onClick={() => inspect(doc.number)}>Zobrazit extrakci</button>}
        </li>)}</ul>
      </details>
      {review && <details open>
        <summary>Zdrojová zjištění, validace a opravy dokumentu #{review.number}</summary>
        <pre className="wrap">{JSON.stringify(review.data, null, 2)}</pre>
        <button type="button" className="btn" onClick={() => download('extrakce.json', new Blob([JSON.stringify(review.data)], { type: 'application/json' }))}>Stáhnout zjištění</button>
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
          <button type="submit" className="btn" disabled={busy || isActive(job.state)}>Uložit kontrolu</button>
        </form>}
      </details>}

      <h3>Rozvrhové tabulky ({uploadedCount}/{EXPECTED_TABLES.length} nahráno)</h3>
      <fieldset>
        <legend>Zdroj rozvrhových tabulek</legend>
        <div className="actions">
          <label className="check">
            <input type="radio" name="table-mode" checked={tableMode === 'own'} onChange={() => { setTableMode('own'); setApproved(false); }} />
            Vlastní rozvrhové tabulky
          </label>
          <label className="check">
            <input type="radio" name="table-mode" checked={tableMode === 'auto'} onChange={() => { setTableMode('auto'); setApproved(false); }} />
            Vytvořit automaticky
          </label>
          <label className="check">
            <input type="radio" name="table-mode" checked={tableMode === 'fill'} onChange={() => { setTableMode('fill'); setApproved(false); }} />
            Doplnit chybějící tabulky
          </label>
        </div>
      </fieldset>

      {tableNotice && <Notice tone="ok">{tableNotice}</Notice>}

      {tableMode !== 'auto' && <>
        <div className="toolbar">
          <label className="field">
            ZIP nebo jednotlivé soubory tabulek (CSV / JSON)
            <input type="file" multiple accept=".zip,.csv,.json,application/zip,text/csv,application/json"
              disabled={busy || isActive(job.state)}
              onChange={event => {
                const files = Array.from(event.target.files ?? []);
                event.target.value = '';
                if (files.length) uploadTables(files, false);
              }} />
          </label>
          <button type="button" className="btn" disabled={busy} onClick={() => void action(async () => download('sablony-rozvrhu.zip', await bulk.templates()))}>Stáhnout šablony</button>
          {uploadedCount > 0 && <button type="button" className="btn danger" disabled={busy || isActive(job.state)} onClick={() => removeTables([])}>Odebrat všechny tabulky</button>}
        </div>
        <p className="help">Můžete nahrát jeden ZIP archiv (s tabulkami v kořeni nebo v jedné složce) nebo libovolný počet jednotlivých souborů CSV/JSON. Nový soubor nahradí pouze shodnou tabulku; při chybě zůstanou dříve nahrané platné tabulky zachovány.</p>

        <details open={uploadedCount > 0}>
          <summary>Stav 12 rozvrhových tabulek ({uploadedCount} nahráno, {job.missing_tables.length} chybí)</summary>
          <ul className="rows">
            {EXPECTED_TABLES.map(name => {
              const item = uploadedByName.get(name);
              return <li key={name}>
                <span className="mono">{name}</span>{' '}
                {item ? <>
                  <Badge tone="ok">Nahráno</Badge>{' '}
                  <span className="muted">
                    {item.rows !== null ? `${item.rows} řádků · ` : ''}{Math.max(1, Math.round(item.bytes / 1024))} KiB
                  </span>{' '}
                  <button type="button" className="btn" disabled={busy} onClick={() => void action(async () => setPreview(await bulk.previewTable(job.job_id, name)))}>Náhled</button>{' '}
                  <button type="button" className="btn" disabled={busy || isActive(job.state)} onClick={() => removeTables([name])}>Odebrat</button>
                </> : <Badge tone={tableMode === 'own' ? 'warn' : 'neutral'}>{tableMode === 'fill' ? 'Doplní se automaticky' : 'Chybí'}</Badge>}
              </li>;
            })}
          </ul>
        </details>
      </>}

      {tableMode === 'own' && job.missing_tables.length > 0 && (
        <Notice tone="warn">Pro vlastní tabulky ještě chybí ({job.missing_tables.length}): {job.missing_tables.join(', ')}.</Notice>
      )}
      {tableMode === 'own' && job.missing_tables.length === 0 && (
        <Notice tone="ok">Všech 12 vlastních rozvrhových tabulek je připraveno a ověřeno.</Notice>
      )}

      {usesProfile && <fieldset>
        <legend>Profil automatického doplnění ({tableMode === 'auto' ? 'všech 12 tabulek' : `chybějících ${job.missing_tables.length} tabulek`})</legend>
        <div className="actions">
          <button type="button" className="btn" onClick={() => setProfile(SMALL)}>Malý profil</button>
          <button type="button" className="btn" onClick={() => setProfile(LARGE)}>Profil LARGE</button>
        </div>
        <div className="toolbar">{PROFILE_FIELDS.map(([key, title, min, max]) => <label className="field" key={key}>{title}
          <input type="number" min={min} max={max} step={1} value={Number.isFinite(profile[key]) ? profile[key] : ''}
            onChange={event => { const value = event.target.valueAsNumber;
              setProfile(previous => ({ ...previous, [key]: value, ...(key === 'groups' ? { owners: value } : {}) })); }} />
        </label>)}</div>
        <p>Profil vytváří ukázkové kohorty, zdroje, priority, přestávky a časy přesunů. Vygenerovaná dostupnost je bez omezení.
          Dodané vlastní tabulky zůstávají závazné. Chybějící zjištění ze sylabů doplňte při kontrole.</p>
        <label className="check"><input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} />
          Povoluji syntetické doplnění. Vygenerované údaje představují simulaci a nepopisují skutečné univerzitní studenty ani zdroje.
        </label>
        <label className="check"><input type="checkbox" checked={syntheticSources} onChange={event => setSyntheticSources(event.target.checked)} />
          Potvrzuji, že všechny zdrojové sylaby jsou výhradně fiktivní. Při nejasném původu ponechte políčko prázdné.
        </label>
      </fieldset>}

      {preview && <section style={{ marginTop: 8 }}>
        <div className="actions" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <h4>Náhled tabulky: <span className="mono">{preview.name}</span></h4>
          <button type="button" className="btn" onClick={() => setPreview(null)}>Zavřít náhled</button>
        </div>
        <pre className="wrap">{preview.text}</pre>
        {preview.truncated && <p className="help">Náhled je omezen na prvních 16 KiB. Celou tabulku najdete v archivu.</p>}
      </section>}

      {job.issues.length > 0 && <Notice tone="danger">
        <strong>Problémy při sestavení datasetu:</strong>
        <ul>{job.issues.map((issue, index) => <li key={index}>{formatIssue(issue)}</li>)}</ul>
      </Notice>}

      {job.supplement && <details open>
        <summary>Přehled 12 tabulek a výsledek sestavení</summary>
        <p>{job.supplement.courses} předmětů · {job.supplement.components} komponent · {job.supplement.sections} paralelek · {job.supplement.events} událostí · druh dat: {DATA_KIND_LABEL[job.supplement.kind] ?? job.supplement.kind}</p>
        <p>{FEASIBILITY[job.feasibility?.status ?? ''] ?? 'Řešitelnost zatím nepotvrzená'}{job.feasibility?.independent_checker && ' · řešení prošlo nezávislou kontrolou'}</p>
        {Object.entries(job.supplement.optional_columns_assumed ?? {}).map(([file, fields]) => <p key={file}>
          {file} · chybějící volitelné sloupce používají prázdné omezení dostupnosti nebo žádné vybavení ({fields.join(', ')}).
        </p>)}
        <ul className="rows">{Object.entries(job.supplement.tables).map(([name, source]) => <li key={name}>
          <button type="button" className="btn" disabled={busy} onClick={() => void action(async () => setPreview(await bulk.previewTable(job.job_id, name)))}>{name}</button>
          {' '}{TABLE_SOURCE[source] ?? source}
        </li>)}</ul>
        <button type="button" className="btn" disabled={busy} onClick={() => void action(async () => download('campusflow_supplementary.zip', await bulk.supplementary(job.job_id)))}>Stáhnout 12 rozvrhových tabulek</button>
      </details>}

      <div className="actions">
        <button type="button" className="btn primary" disabled={!canBuild}
          onClick={() => void action(async () => {
            if (tableMode === 'auto' && uploadedCount > 0) {
              await bulk.removeTables(job.job_id, []);
            }
            select(await bulk.build(job.job_id, usesProfile ? {
              approved, synthetic_sources_attested: syntheticSources, profile,
            } : undefined));
          })}>Vytvořit a ověřit dataset</button>
        {job.fingerprint && <>
          <button type="button" className="btn" disabled={busy} onClick={() => void action(async () => download('campusflow_dataset_v1.zip', await bulk.download(job.job_id)))}>Stáhnout dataset ZIP</button>
          <button type="button" className="btn primary" disabled={busy || disabled} onClick={() => void action(async () => acceptImport((await bulk.use(job.job_id)).import_id))}>Použít pro plánování</button>
        </>}
        {!isActive(job.state) && <button type="button" className="btn danger" disabled={busy} onClick={() => {
          if (window.confirm('Trvale odstranit zdrojová PDF, extrakce a soubory této úlohy? Již importovaný dataset zůstane.')) {
            void action(async () => { await bulk.remove(job.job_id); lastId.current = null; setJob(null); setReview(null); setPreview(null); setTableNotice(null); await refreshList(); });
          }
        }}>Odstranit místní úlohu</button>}
      </div>
    </>}
  </Panel>;
}
