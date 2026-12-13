import { BulkPanel } from '../components/BulkPanel';
import { PreparationPanel } from '../components/PreparationPanel';
// Screen A: dataset import, validation gates, read-only entity browser and existing schedule preview (M01, M04).
import { ArrowRight, CheckCircle, CircleDashed, CircleNotch, DownloadSimple, FolderOpen, MinusCircle, UploadSimple, XCircle } from '@phosphor-icons/react';
import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import type { Dataset, GateState, Issue } from '../api/types';
import { Schedule } from '../components/Schedule';
import { days, index, rows } from '../components/scheduleModel';
import { Badge, Dl, download, ICON, Notice, Panel, TableScroll, usePaged, val, type Tone } from '../components/ui';
import { DAY, fmtMin, keys, label, t } from '../i18n';
import { changeLocalSimulation, importDataset, isActive, useStore } from '../store';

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

type EntityKind = 'components' | 'courses' | 'sections' | 'events' | 'groups' | 'buildings' | 'rooms' | 'teachers' | 'agents' | 'calendar';
const ENTITY: EntityKind[] = ['components', 'courses', 'sections', 'events', 'groups', 'buildings', 'rooms', 'teachers', 'agents', 'calendar'];

export function Browser({ ds }: { ds: Dataset }) {
  const ix = useMemo(() => index(ds), [ds]);
  const [kind, setKind] = useState<EntityKind>('components');
  const [q, setQ] = useState('');
  const tx = t.datasets;
  const col = tx.columns;
  const needle = q.trim().toLocaleLowerCase(t.common.lang);

  const filteredComponents = useMemo(() => {
    if (kind !== 'components') return [];
    const hit = (...xs: (string | null | undefined)[]) =>
      !needle || xs.join(' ').toLocaleLowerCase(t.common.lang).includes(needle);
    return ds.components.filter(c =>
      hit(
        c.component_id,
        c.course_id,
        ix.courses.get(c.course_id)?.name,
        c.name,
        c.activity,
        c.owner_agent_id,
        ix.agents.get(c.owner_agent_id)?.topic,
        ...c.teacher_ids.map(id => ix.teachers.get(id)?.name),
        ...c.memberships.map(m => ix.groups.get(m.group_id)?.name),
      ),
    );
  }, [ds.components, ix, kind, needle]);

  const tableData = useMemo(() => {
    if (kind === 'components') return { head: [] as string[], body: [] as (string | number)[][] };
    const hit = (...xs: (string | number | null | undefined)[]) =>
      !needle || xs.join(' ').toLocaleLowerCase(t.common.lang).includes(needle);

    if (kind === 'courses') {
      return {
        head: [col.id, col.name, col.parentCourse, col.component],
        body: ds.courses
          .filter(c => hit(c.course_id, c.name, c.parent_course_id))
          .map(c => [
            c.course_id,
            c.name,
            c.parent_course_id ?? '—',
            ds.components.filter(k => k.course_id === c.course_id).length,
          ]),
      };
    }
    if (kind === 'sections') {
      return {
        head: [col.id, col.component, col.section, col.enrolled, col.allowedRooms],
        body: ds.sections
          .filter(x => hit(x.section_id, x.name, ix.components.get(x.component_id)?.name, ...x.allowed_room_ids.map(r => ix.rooms.get(r)?.name)))
          .map(x => {
            const c = ix.components.get(x.component_id);
            return [x.section_id, [c?.name, c?.activity].filter(Boolean).join(', '), x.name, x.enrolled, x.allowed_room_ids.map(r => ix.rooms.get(r)?.name ?? r).join(', ') || tx.noRoomRestriction];
          }),
      };
    }
    if (kind === 'events') {
      return {
        head: [col.id, col.component, col.section, col.teachers, col.groups, col.owner],
        body: ds.events
          .filter(ev => {
            const c = ix.components.get(ev.component_id);
            const s = ix.sections.get(ev.section_id);
            return hit(
              ev.event_id,
              ev.section_id,
              s?.name,
              c?.name,
              c?.activity,
              c?.owner_agent_id,
              ...ev.teacher_ids.map(id => ix.teachers.get(id)?.name),
              ...ev.group_ids.map(id => ix.groups.get(id)?.name),
            );
          })
          .map(ev => {
            const c = ix.components.get(ev.component_id);
            const s = ix.sections.get(ev.section_id);
            return [
              ev.event_id,
              [c?.name, c?.activity].filter(Boolean).join(', ') || ev.component_id,
              s?.name ?? ev.section_id,
              ev.teacher_ids.map(id => ix.teachers.get(id)?.name ?? id).join(', '),
              ev.group_ids.map(id => ix.groups.get(id)?.name ?? id).join(', '),
              c?.owner_agent_id ?? 'nedostupné',
            ];
          }),
      };
    }
    if (kind === 'groups') {
      return {
        head: [col.id, col.name, col.students],
        body: ds.groups.filter(x => hit(x.group_id, x.name)).map(x => [x.group_id, x.name, x.student_count]),
      };
    }
    if (kind === 'buildings') {
      return {
        head: [col.id, col.name, tx.entityKinds.rooms],
        body: ds.buildings
          .filter(b => hit(b.building_id, b.name))
          .map(b => [b.building_id, b.name, ds.rooms.filter(r => r.building_id === b.building_id).length]),
      };
    }
    if (kind === 'rooms') {
      return {
        head: [col.id, col.name, col.building, col.capacity, col.equipment, col.availability],
        body: ds.rooms
          .filter(x => hit(x.room_id, x.name, ix.buildings.get(x.building_id)?.name))
          .map(x => [x.room_id, x.name, ix.buildings.get(x.building_id)?.name ?? x.building_id, x.capacity, t.common.unavailable, t.common.unavailable]),
      };
    }
    if (kind === 'teachers') {
      return {
        head: [col.id, col.teacherName, col.availability],
        body: ds.teachers.filter(x => hit(x.teacher_id, x.name)).map(x => [x.teacher_id, x.name, t.common.unavailable]),
      };
    }
    if (kind === 'agents') {
      return {
        head: [col.id, col.role, col.topic, col.representedGroup],
        body: ds.agents
          .filter(a => hit(a.agent_id, a.role, a.topic, a.group_id ? ix.groups.get(a.group_id)?.name : ''))
          .map(a => [
            a.agent_id,
            a.role === 'arbiter' ? 'Nezávislý arbitr' : 'Plánovací agent',
            a.topic,
            a.group_id ? ix.groups.get(a.group_id)?.name ?? a.group_id : '—',
          ]),
      };
    }
    // calendar
    const calRows = rows(ds.calendar).filter(r => r.kind === 'period');
    return {
      head: [col.periodId, col.timeRange, col.durationMin],
      body: calRows
        .filter(r => hit(r.period.period_id, `${fmtMin(r.period.start_minute)}-${fmtMin(r.period.end_minute)}`))
        .map(r => [
          r.period.period_id,
          `${fmtMin(r.period.start_minute)}-${fmtMin(r.period.end_minute)}`,
          r.period.end_minute - r.period.start_minute,
        ]),
    };
  }, [ds, ix, kind, needle, col, tx]);

  const resetKey = `${ds.snapshot_id}|${kind}|${needle}`;
  const [compPage, moreComps] = usePaged(filteredComponents, 100, resetKey);
  const [bodyPage, moreRows] = usePaged(tableData.body, 100, resetKey);
  const empty = kind === 'components' ? filteredComponents.length === 0 : tableData.body.length === 0;
  const calDays = useMemo(() => days(ds.calendar), [ds.calendar]);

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

      {kind === 'calendar' && (
        <Dl
          items={[
            [tx.calendarDaysLabel, calDays.map(d => DAY[d] ?? `Den ${d}`).join(', ')],
            ['Počet period', ds.calendar.periods.length],
            ['Cestovní matice', val(null)],
          ]}
        />
      )}

      {empty && <p className="empty">{tx.noSearchMatch}</p>}
      {kind === 'components' ? (
        <ul className="rows">
          {compPage.map(c => {
            const evs = ix.eventsByComponent.get(c.component_id) ?? [];
            const secs = ix.sectionsByComponent.get(c.component_id) ?? [];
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
                      [tx.sectionsEnrolled, secs.map(x => `${x.name}: ${x.enrolled}`).join('; ')],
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
              <thead><tr>{tableData.head.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
              <tbody>
                {bodyPage.map((r, idx) => (
                  <tr key={`${r[0]}-${idx}`}>
                    {r.map((c, i) => (
                      <td key={i} className={i === 0 ? 'mono' : typeof c === 'number' ? 'num' : c === t.common.unavailable ? 'na' : ''}>
                        {c}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
        )
      )}
      {kind === 'components' ? moreComps : moreRows}
      <p className="help">{tx.calendarNote}</p>
    </Panel>
  );
}

function SimulationAuthorization({ candidate, receipt, status, busy }: {
  candidate: NonNullable<NonNullable<ReturnType<typeof useStore>['importReport']>['candidate']>;
  receipt: NonNullable<ReturnType<typeof useStore>['importReport']>['simulation_receipt'];
  status: NonNullable<ReturnType<typeof useStore>['importReport']>['authorization_status'];
  busy: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [attested, setAttested] = useState(false);
  const expired = status === 'EXPIRED' || status === 'REVOKED';
  return <>
    {status === 'AUTHORIZED' && receipt ? <Notice tone="ok">
      Lokální oprávnění platí do {new Date(receipt.expires_at).toLocaleString('cs-CZ')}.
      {' '}<button type="button" className="btn" disabled={busy} onClick={() => void changeLocalSimulation(true)}>Odebrat lokální oprávnění</button>
    </Notice> : <Notice tone="warn">
      {expired ? 'Lokální oprávnění vypršelo nebo bylo odebráno. Pro nový souhlas nahrajte ZIP znovu.' :
        'Hybridní dataset čeká na výslovný souhlas místního rozhodovatele.'}
      {!expired && <> <button type="button" className="btn" disabled={busy} onClick={() => { setAttested(false); dialog.current?.showModal(); }}>
        Povolit lokální zpracování
      </button></>}
    </Notice>}
    <dialog ref={dialog} aria-labelledby="local-simulation-title" onClose={() => setAttested(false)}>
      <h2 id="local-simulation-title">Povolit lokální zpracování</h2>
      <Dl items={[
        ['Název', candidate.name], ['Druh dat', candidate.data_kind], ['ID datasetu', candidate.dataset_id],
        ['Revize', candidate.revision], ['Ověřený otisk', <span className="mono wrap">{candidate.fingerprint}</span>],
        ['Účel a rozsah', 'Lokální výzkumná simulace tohoto datasetu na tomto počítači po dobu 24 hodin'],
      ]} />
      <p>Souhlasy agentů jsou simulované. Institucionální schválení, zpracování externím poskytovatelem a chráněné zveřejnění vyžadují vlastní oprávnění.</p>
      <label className="check"><input type="checkbox" checked={attested} onChange={event => setAttested(event.target.checked)} />
        Potvrzuji, že mám oprávnění k této lokální výzkumné simulaci a povoluji ji.
      </label>
      <div className="actions">
        <button type="button" className="btn" onClick={() => dialog.current?.close()}>Zrušit</button>
        <button type="button" className="btn primary" disabled={!attested || busy} onClick={() => {
          dialog.current?.close();
          void changeLocalSimulation();
        }}>Potvrdit lokální oprávnění</button>
      </div>
    </dialog>
  </>;
}

export function ImportScreen() {
  const s = useStore();
  const [scenario, setScenario] = useState('valid');
  const [over, setOver] = useState(false);
  const [emptyDropNote, setEmptyDropNote] = useState<string | null>(null);
  const zipRef = useRef<HTMLInputElement>(null);
  const dirRef = useRef<HTMLInputElement>(null);
  const locked = isActive(s.run);
  const busy = s.importBusy || locked;

  // M01.6: real file drop/picker MUST ignore empty selections and never trigger spurious import calls.
  const sendFiles = (files: File[]) => {
    if (busy) return;
    if (files.length === 0) {
      setEmptyDropNote(t.datasets.emptyFileDropIgnored);
      return;
    }
    setEmptyDropNote(null);
    void importDataset(files, s.caps?.mock ? scenario : undefined);
  };

  // Explicit demo sample button separated from file upload.
  const sendSample = () => {
    if (busy) return;
    setEmptyDropNote(null);
    void importDataset([], s.caps?.mock ? scenario : undefined);
  };

  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    sendFiles([...e.dataTransfer.files]);
  };
  const rep = s.importReport;
  const ds = s.dataset;
  const ex = ds?.existing_schedule;
  const tx = t.datasets;
  const wasBusy = useRef(false);
  useEffect(() => {
    if (wasBusy.current && !s.importBusy) document.getElementById('import-report')?.focus();
    wasBusy.current = s.importBusy;
  }, [s.importBusy]);

  return (
    <div className="page">
      <h1>{tx.title}</h1>
      <Panel title="Import hotového datasetu (ZIP)">
        <div className={`dropzone ${over ? 'over' : ''}`} onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}>
          <p>{tx.dropHintBefore}<span className="mono">campusflowai/1.0</span>{tx.dropHintAfter}</p>
          <div className="actions">
            <button type="button" className={`btn ${ds ? '' : 'primary'}`} disabled={busy} onClick={() => zipRef.current?.click()}>
              <UploadSimple size={16} aria-hidden /> {tx.chooseZip}
            </button>
            {s.caps?.mock && <button type="button" className="btn" disabled={busy} onClick={() => dirRef.current?.click()}>
              <FolderOpen size={16} aria-hidden /> {tx.chooseDirectory}
            </button>}
          </div>
          <input ref={zipRef} type="file" accept=".zip,application/zip" hidden onChange={e => { sendFiles([...(e.target.files ?? [])]); e.target.value = ''; }} />
          <input ref={dirRef} type="file" hidden multiple {...{ webkitdirectory: '' }} onChange={e => { sendFiles([...(e.target.files ?? [])]); e.target.value = ''; }} />
          {locked && <p className="muted">{tx.importLocked}</p>}
          {emptyDropNote && <p className="help" role="status">{emptyDropNote}</p>}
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
            <button type="button" className="btn" disabled={busy} onClick={sendSample}>{tx.loadSample}</button>
          </fieldset>
        )}
      </Panel>

      {s.importError && <Notice tone="danger">{tx.importFailed(s.importError)}</Notice>}
      {s.importBusy && !rep && <Notice><strong>{label('importStatus', 'UPLOADING')}.</strong> {tx.inProgress}</Notice>}

      {rep && (
        <Panel
          id="import-report"
          describedBy="import-outcome"
          title={tx.validationTitle(rep.file_name)}
          actions={<button type="button" className="btn" onClick={() => download(`import_report_${rep.import_id}.json`, JSON.stringify(rep, null, 2), 'application/json;charset=utf-8')}><DownloadSimple size={16} aria-hidden /> {tx.diagnosticReport}</button>}
        >
          <div id="import-outcome">
            <Notice tone={rep.status === 'REJECTED' ? 'danger' : rep.status === 'ACCEPTED' ? 'ok' : 'info'}>
              <strong>{label('importStatus', rep.status)}.</strong>{' '}
              {rep.status === 'REJECTED' ? tx.rejected(ds ? tx.previousStaysActive(ds.name, ds.revision) : tx.noneActive)
                : rep.candidate && !rep.local_simulation_allowed ? 'Dataset je ověřený. Pro spuštění lokálního plánování potvrďte oprávnění níže.'
                : rep.status === 'ACCEPTED' ? tx.accepted : tx.inProgress}
            </Notice>
          </div>
          {rep.candidate && (!rep.local_simulation_allowed || rep.simulation_receipt) && <SimulationAuthorization
            key={rep.import_id} candidate={rep.candidate} receipt={rep.simulation_receipt} status={rep.authorization_status} busy={busy} />}
          {rep.status === 'REJECTED' ? (
            <>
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
            </>
          ) : (
            <details>
              <summary>Podrobnosti kontroly datasetu ({rep.gates.filter(g => g.state === 'PASSED').length} bran ověřeno)</summary>
              <ol className="gates" style={{ marginTop: 8 }}>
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
            </details>
          )}
        </Panel>
      )}

      {!ds ? (
        !rep && <p className="empty">{tx.noDataset(!!s.caps?.mock)}</p>
      ) : (
        <>
          <Panel
            title={tx.activeTitle}
            actions={
              <div className="actions">
                {!s.caps?.mock && (
                  <a className="btn" href={`#/datasets/edit/${encodeURIComponent(ds.snapshot_id)}`}>Upravit dataset</a>
                )}
                <a className="btn" href="#/settings">Nastavení modelů</a>
                <a className="btn primary" href="#/planning">{tx.continueToPlanning} <ArrowRight size={16} aria-hidden /></a>
              </div>
            }
          >
            <Dl
              items={[
                [tx.name, ds.name],
                [tx.academicPeriod, ds.academic_period],
                [tx.declaredDataKind, ds.data_kind === 'hybrid' ? 'Hybridní (lokální zpracování)' : ds.data_kind === 'synthetic' ? 'Syntetický' : ds.data_kind],
                ...(ex ? [[tx.existingSchedule, tx.existingSummary(ex.assignments.length, ex.unassigned_event_ids.length, ex.assignments.filter(a => a.locked).length)] as [string, string]] : []),
              ]}
            />
            <ul className="counts">
              {keys('count').map(k => (
                <li key={k}><span className="num">{ds.counts[k as keyof Dataset['counts']]}</span> {label('count', k)}</li>
              ))}
            </ul>
            <details>
              <summary>Technické údaje datasetu (ID, revize, formát, otisk)</summary>
              <Dl
                items={[
                  [tx.datasetId, <span className="mono">{ds.dataset_id}</span>],
                  [tx.revision, ds.revision],
                  [tx.formatVersion, <span className="mono">{ds.format_version}</span>],
                  [tx.manifestHash, <span className="mono wrap">{ds.manifest_hash}</span>],
                  [tx.solvability, label('solvability', ds.solvability)],
                ]}
              />
            </details>
          </Panel>
          <Panel title="Prohlížeč entit a výchozí rozvrh">
            <details>
              <summary>Otevřít prohlížeč předmětů, sekcí, učeben a vyučujících</summary>
              <div style={{ marginTop: 12 }}>
                <Browser ds={ds} />
              </div>
            </details>
            {ex && (
              <details>
                <summary>{tx.existingPreviewTitle}</summary>
                <div style={{ marginTop: 12 }}>
                  <Schedule key={ds.snapshot_id} ds={ds} board={Object.fromEntries(ex.assignments.map(a => [a.event_id, a]))} />
                </div>
              </details>
            )}
          </Panel>
        </>
      )}

      <Panel title="Příprava vlastního datasetu z PDF nebo ukázkových dat">
        <details>
          <summary>Vytvořit dataset z vlastních PDF sylabů nebo načíst připravený ukázkový dataset</summary>
          <div style={{ display: 'grid', gap: 16, marginTop: 12 }}>
            <BulkPanel disabled={busy} />
            {!s.caps?.mock && <PreparationPanel disabled={busy} />}
          </div>
        </details>
      </Panel>
    </div>
  );
}
