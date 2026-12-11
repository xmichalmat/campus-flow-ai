// Screen A: dataset import, validation gates, overview of the accepted data (spec §3).
import { ArrowRight, CheckCircle, CircleDashed, CircleNotch, DownloadSimple, FolderOpen, MinusCircle, UploadSimple, XCircle } from '@phosphor-icons/react';
import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import type { Dataset, GateState, Issue } from '../api/types';
import { Schedule } from '../components/Schedule';
import { index } from '../components/scheduleModel';
import { Badge, Dl, download, ICON, Notice, Panel, TableScroll, usePaged, type Tone } from '../components/ui';
import { keys, label, t } from '../i18n';
import { importDataset, isActive, useStore } from '../store';

const GATE_UI: Record<GateState, { tone: Tone; Icon: typeof CheckCircle }> = {
  PASSED: { tone: 'ok', Icon: CheckCircle },
  FAILED: { tone: 'danger', Icon: XCircle },
  RUNNING: { tone: 'info', Icon: CircleNotch },
  PENDING: { tone: 'neutral', Icon: CircleDashed },
  SKIPPED: { tone: 'neutral', Icon: MinusCircle },
  NOT_EVALUATED: { tone: 'neutral', Icon: CircleDashed },
};
const SEVERITY_TONE: Record<Issue['severity'], Tone> = { ERROR: 'danger', WARNING: 'warn', INFO: 'info' };

export function IssueTable({ issues }: { issues: Issue[] }) {
  const col = t.datasets.issueColumns;
  return (
    <TableScroll>
      <table className="table">
        <thead>
          <tr><th scope="col">{col.severity}</th><th scope="col">{col.message}</th><th scope="col">{col.code}</th><th scope="col">{col.file}</th><th scope="col">{col.pointer}</th><th scope="col">{col.entityId}</th></tr>
        </thead>
        <tbody>
          {issues.map((x, i) => (
            <tr key={i}>
              <td><Badge tone={SEVERITY_TONE[x.severity]}>{label('severity', x.severity)}</Badge></td>
              <td>{x.message}</td>
              <td className="mono">{x.code}</td>
              <td className="mono">{x.file ?? ''}</td>
              <td className="mono">{x.pointer ?? ''}</td>
              <td className="mono">{x.entity_id ?? ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

type EntityKind = 'components' | 'sections' | 'groups' | 'rooms' | 'teachers';
const ENTITY: EntityKind[] = ['components', 'sections', 'groups', 'rooms', 'teachers'];

function Browser({ ds }: { ds: Dataset }) {
  const ix = useMemo(() => index(ds), [ds]);
  const [kind, setKind] = useState<EntityKind>('components');
  const [q, setQ] = useState('');
  const tx = t.datasets;
  const col = tx.columns;
  const hit = (...xs: (string | null | undefined)[]) => xs.join(' ').toLocaleLowerCase(t.common.lang).includes(q.trim().toLocaleLowerCase(t.common.lang));
  let head: string[] = [];
  let body: (string | number)[][] = [];
  if (kind === 'sections') {
    head = [col.id, col.component, col.section, col.enrolled, col.allowedRooms];
    body = ds.sections.filter(x => hit(x.section_id, x.name, ix.components.get(x.component_id)?.name, ...x.allowed_room_ids.map(r => ix.rooms.get(r)?.name))).map(x => {
      const c = ix.components.get(x.component_id);
      return [x.section_id, [c?.name, c?.activity].filter(Boolean).join(', '), x.name, x.enrolled, x.allowed_room_ids.join(', ') || tx.noRoomRestriction];
    });
  } else if (kind === 'groups') {
    head = [col.id, col.name, col.students];
    body = ds.groups.filter(x => hit(x.group_id, x.name)).map(x => [x.group_id, x.name, x.student_count]);
  } else if (kind === 'rooms') {
    head = [col.id, col.name, col.building, col.capacity];
    body = ds.rooms.filter(x => hit(x.room_id, x.name, ix.buildings.get(x.building_id)?.name)).map(x => [x.room_id, x.name, ix.buildings.get(x.building_id)?.name ?? x.building_id, x.capacity]);
  } else if (kind === 'teachers') {
    head = [col.id, col.teacherName];
    body = ds.teachers.filter(x => hit(x.teacher_id, x.name)).map(x => [x.teacher_id, x.name]);
  }
  const comps = ds.components.filter(c =>
    hit(c.component_id, c.name, c.activity, c.owner_agent_id, ix.agents.get(c.owner_agent_id)?.topic, ...c.teacher_ids.map(id => ix.teachers.get(id)?.name), ...c.memberships.map(m => ix.groups.get(m.group_id)?.name)),
  );
  const empty = kind === 'components' ? comps.length === 0 : body.length === 0;
  const [compPage, moreComps] = usePaged(comps);
  const [bodyPage, moreRows] = usePaged(body);

  return (
    <Panel title={tx.browserTitle}>
      <div className="toolbar">
        <div className="field">
          <label htmlFor="ent-kind">{tx.entityType}</label>
          <select id="ent-kind" value={kind} onChange={e => setKind(e.target.value as EntityKind)}>
            {ENTITY.map(k => <option key={k} value={k}>{tx.entityKinds[k]}</option>)}
          </select>
        </div>
        <div className="field grow">
          <label htmlFor="ent-q">{tx.searchLabel}</label>
          <input id="ent-q" name="entity-search" type="search" value={q} onChange={e => setQ(e.target.value)} autoComplete="off" spellCheck={false} />
        </div>
      </div>
      {empty && <p className="empty">{tx.noSearchMatch}</p>}
      {kind === 'components' ? (
        <ul className="rows">
          {compPage.map(c => {
            const evs = ds.events.filter(e => e.component_id === c.component_id);
            return (
              <li key={c.component_id}>
                <details>
                  <summary>
                    <span className="mono">{c.component_id}</span>
                    <strong>{c.name}</strong>
                    <span>{c.activity ?? tx.activityMissing}</span>
                    <span className="muted">{tx.ownerAndBlocks(c.owner_agent_id, evs.length)}</span>
                  </summary>
                  <Dl
                    items={[
                      [tx.owner, `${c.owner_agent_id}, ${ix.agents.get(c.owner_agent_id)?.topic ?? ''}`],
                      [tx.teachers, c.teacher_ids.map(id => ix.teachers.get(id)?.name ?? id).join(', ')],
                      [tx.blockCount, evs.length],
                      [tx.groupMemberships, c.memberships.map(m => `${ix.groups.get(m.group_id)?.name ?? m.group_id}: ${m.priority}`).join('; ')],
                      [tx.sectionsEnrolled, ds.sections.filter(x => x.component_id === c.component_id).map(x => `${x.name}: ${x.enrolled}`).join('; ')],
                    ]}
                  />
                </details>
              </li>
            );
          })}
        </ul>
      ) : (
        !empty && (
          <TableScroll>
            <table className="table">
              <thead><tr>{head.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
              <tbody>
                {bodyPage.map(r => <tr key={r[0]}>{r.map((c, i) => <td key={i} className={i === 0 ? 'mono' : typeof c === 'number' ? 'num' : ''}>{c}</td>)}</tr>)}
              </tbody>
            </table>
          </TableScroll>
        )
      )}
      {kind === 'components' ? moreComps : moreRows}
    </Panel>
  );
}

export function ImportScreen() {
  const s = useStore();
  const [scenario, setScenario] = useState('valid');
  const [over, setOver] = useState(false);
  const zipRef = useRef<HTMLInputElement>(null);
  const dirRef = useRef<HTMLInputElement>(null);
  const locked = isActive(s.run);
  const busy = s.importBusy || locked;
  const send = (files: File[]) => !busy && void importDataset(files, s.caps?.mock ? scenario : undefined);
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    send([...e.dataTransfer.files]);
  };
  const rep = s.importReport;
  const ds = s.dataset;
  const ex = ds?.existing_schedule;
  const tx = t.datasets;
  // When the import settles, focus moves to its report so the outcome is not missed.
  const wasBusy = useRef(false);
  useEffect(() => {
    if (wasBusy.current && !s.importBusy) document.getElementById('import-report')?.focus();
    wasBusy.current = s.importBusy;
  }, [s.importBusy]);

  return (
    <div className="page">
      <h1>{tx.title}</h1>
      <Panel title={tx.importTitle}>
        <div className={`dropzone ${over ? 'over' : ''}`} onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}>
          <p>{tx.dropHintBefore}<span className="mono">campusflowai/1.0</span>{tx.dropHintAfter}</p>
          <div className="actions">
            <button type="button" className={`btn ${ds ? '' : 'primary'}`} disabled={busy} onClick={() => zipRef.current?.click()}>
              <UploadSimple size={16} aria-hidden /> {tx.chooseZip}
            </button>
            <button type="button" className="btn" disabled={busy} onClick={() => dirRef.current?.click()}>
              <FolderOpen size={16} aria-hidden /> {tx.chooseDirectory}
            </button>
          </div>
          <input ref={zipRef} type="file" accept=".zip,application/zip" hidden onChange={e => { send([...(e.target.files ?? [])]); e.target.value = ''; }} />
          <input ref={dirRef} type="file" hidden multiple {...{ webkitdirectory: '' }} onChange={e => { send([...(e.target.files ?? [])]); e.target.value = ''; }} />
          {locked && <p className="muted">{tx.importLocked}</p>}
        </div>
        {s.caps?.mock_scenarios && (
          <fieldset className="mock-box">
            <legend><Badge tone="warn">{t.app.mockBadge}</Badge> {tx.mockResponse}</legend>
            <p className="muted">{tx.mockHelp}</p>
            {s.caps.mock_scenarios.map(x => (
              <label key={x.id} className="check">
                <input type="radio" name="scenario" value={x.id} checked={scenario === x.id} onChange={() => setScenario(x.id)} />
                {x.label}
              </label>
            ))}
            <button type="button" className="btn" disabled={busy} onClick={() => send([])}>{tx.loadSample}</button>
          </fieldset>
        )}
      </Panel>

      {s.importError && <Notice tone="danger">{tx.importFailed(s.importError)}</Notice>}
      {s.importBusy && !rep && <Notice><strong>{label('importStatus', 'UPLOADING')}.</strong> {tx.inProgress}</Notice>}

      {rep && (
        <Panel
          id="import-report"
          describedBy="import-outcome" // read out together with the title when focus lands here
          title={tx.validationTitle(rep.file_name)}
          actions={<button type="button" className="btn" onClick={() => download(`import_report_${rep.import_id}.json`, JSON.stringify(rep, null, 2))}><DownloadSimple size={16} aria-hidden /> {tx.diagnosticReport}</button>}
        >
          <div id="import-outcome">
            <Notice tone={rep.status === 'REJECTED' ? 'danger' : rep.status === 'ACCEPTED' ? 'ok' : 'info'}>
              <strong>{label('importStatus', rep.status)}.</strong>{' '}
              {rep.status === 'REJECTED' ? tx.rejected(ds ? tx.previousStaysActive(ds.name, ds.revision) : tx.noneActive) : rep.status === 'ACCEPTED' ? tx.accepted : tx.inProgress}
            </Notice>
          </div>
          <ol className="gates">
            {rep.gates.map(g => {
              const { tone, Icon } = GATE_UI[g.state];
              return (
                <li key={g.gate}>
                  <span className="mono">{g.gate}</span>
                  <span>{label('gate', g.gate)}</span>
                  <Badge tone={tone} icon={<Icon {...ICON} />}>{label('gateState', g.state)}</Badge>
                </li>
              );
            })}
          </ol>
          {rep.issues.length > 0 && <IssueTable issues={rep.issues} />}
        </Panel>
      )}

      {!ds ? (
        !rep && <p className="empty">{tx.noDataset(!!s.caps?.mock)}</p>
      ) : (
        <>
          <Panel title={tx.activeTitle} actions={<a className="btn primary" href="#/planning">{tx.continueToPlanning} <ArrowRight size={16} aria-hidden /></a>}>
            <Dl
              items={[
                [tx.name, ds.name],
                [tx.datasetId, <span className="mono">{ds.dataset_id}</span>],
                [tx.revision, ds.revision],
                [tx.formatVersion, <span className="mono">{ds.format_version}</span>],
                [tx.academicPeriod, ds.academic_period],
                [tx.declaredDataKind, <span className="mono">{ds.data_kind}</span>],
                [tx.manifestHash, <span className="mono wrap">{ds.manifest_hash}</span>],
                [tx.solvability, label('solvability', ds.solvability)],
                [tx.existingSchedule, ex ? tx.existingSummary(ex.assignments.length, ex.unassigned_event_ids.length, ex.assignments.filter(a => a.locked).length) : tx.noExistingSchedule],
              ]}
            />
            <ul className="counts">
              {keys('count').map(k => (
                <li key={k}><span className="num">{ds.counts[k as keyof Dataset['counts']]}</span> {label('count', k)}</li>
              ))}
            </ul>
          </Panel>
          <Browser ds={ds} />
          {ex && (
            <Panel title={tx.existingPreviewTitle}>
              <Schedule ds={ds} board={Object.fromEntries(ex.assignments.map(a => [a.event_id, a]))} />
            </Panel>
          )}
        </>
      )}
    </div>
  );
}
