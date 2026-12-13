import { ArrowLeft, CheckCircle, DownloadSimple, FloppyDisk, Plus, Trash, Warning } from '@phosphor-icons/react';
import { useEffect, useMemo, useState } from 'react';
import {
  datasetEditor,
  type EditorCourse,
  type EditorDraft,
  type EditorRoom,
  type EditorSaveResult,
  type EditorSection,
  type EditorSlot,
  type EditorTeacher,
} from '../api/http';
import { ApiError } from '../api/types';
import { go } from '../App';
import { Badge, Dl, download, Notice, Panel, TableScroll } from '../components/ui';
import { DAY, fmtMin } from '../i18n';
import { acceptImport, errorText } from '../store';

type EditorTab = 'teachers' | 'courses' | 'rooms' | 'groups';

const ROOM_TYPES = ['BASIC', 'COMPUTER', 'CHEMISTRY', 'ELECTRO'] as const;
const BOARDS = ['NONE', 'WHITEBOARD', 'SMART'] as const;

function slotKey(s: EditorSlot) {
  return `${s.day}:${s.period}`;
}

function toggleSlot(list: EditorSlot[], day: number, period: number): EditorSlot[] {
  const key = `${day}:${period}`;
  const exists = list.some(s => slotKey(s) === key);
  const next = exists ? list.filter(s => slotKey(s) !== key) : [...list, { day, period }];
  return next.sort((a, b) => a.day - b.day || a.period - b.period);
}

function SlotGrid({
  calendar,
  unavailable,
  disabled,
  onToggle,
}: {
  calendar: EditorDraft['calendar'];
  unavailable: EditorSlot[];
  disabled?: boolean;
  onToggle: (day: number, period: number) => void;
}) {
  const blocked = useMemo(() => new Set(unavailable.map(slotKey)), [unavailable]);
  return (
    <TableScroll>
      <table className="table">
        <thead>
          <tr>
            <th>Den / Perioda</th>
            {calendar.periods.map(p => (
              <th key={p.period}>
                P{p.period}
                <div className="muted" style={{ fontWeight: 400, fontSize: '0.8em' }}>
                  {fmtMin(p.start_minute)}–{fmtMin(p.end_minute)}
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {calendar.days.map(day => (
            <tr key={day}>
              <td><strong>{DAY[day] ?? `Den ${day}`}</strong></td>
              {calendar.periods.map(p => {
                const isBlocked = blocked.has(`${day}:${p.period}`);
                return (
                  <td key={p.period} style={{ textAlign: 'center' }}>
                    <button
                      type="button"
                      className={`btn ${isBlocked ? 'danger' : ''}`}
                      style={{ minWidth: 86, padding: '4px 8px', fontSize: '0.85em' }}
                      disabled={disabled}
                      aria-pressed={isBlocked}
                      onClick={() => onToggle(day, p.period)}
                    >
                      {isBlocked ? 'Nedostupný' : 'Volno'}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

export function DatasetEditorScreen({ snapshotId }: { snapshotId: string }) {
  const [draft, setDraft] = useState<EditorDraft | null>(null);
  const [tab, setTab] = useState<EditorTab>('teachers');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [saveResult, setSaveResult] = useState<EditorSaveResult | null>(null);

  // Meta fields for saving new revision
  const [revName, setRevName] = useState('');
  const [revPeriod, setRevPeriod] = useState('');

  // Teacher tab state
  const [teacherQuery, setTeacherQuery] = useState('');
  const [selectedTeacherId, setSelectedTeacherId] = useState<string>('');
  const [newTeacherId, setNewTeacherId] = useState('');
  const [newTeacherComps, setNewTeacherComps] = useState<string[]>([]);
  const [showAddTeacher, setShowAddTeacher] = useState(false);
  const [editUnavail, setEditUnavail] = useState<EditorSlot[]>([]);
  const [editPreferred, setEditPreferred] = useState<number[]>([]);
  const [editCompetencies, setEditCompetencies] = useState<string[]>([]);
  const [compSearch, setCompSearch] = useState('');
  const [reassignMap, setReassignMap] = useState<Record<string, string>>({});
  const [declareOnReassign, setDeclareOnReassign] = useState(true);
  const [showRemovePanel, setShowRemovePanel] = useState(false);

  // Courses tab state
  const [courseQuery, setCourseQuery] = useState('');
  const [selectedCourseId, setSelectedCourseId] = useState<string>('');
  const [courseTeacher, setCourseTeacher] = useState('');
  const [courseDeclareComp, setCourseDeclareComp] = useState(false);
  const [courseDistinct, setCourseDistinct] = useState(true);
  const [courseBlocks, setCourseBlocks] = useState(1);
  const [sectionRooms, setSectionRooms] = useState<Record<string, string[]>>({});

  // Rooms tab state
  const [roomQuery, setRoomQuery] = useState('');
  const [selectedRoomId, setSelectedRoomId] = useState<string>('');
  const [roomCap, setRoomCap] = useState(20);
  const [roomType, setRoomType] = useState<EditorRoom['room_type']>('BASIC');
  const [roomEq, setRoomEq] = useState<EditorRoom['equipment']>({
    pc_count: 0, chemistry_count: 0, electro_count: 0, isolated_circuit: false, board: 'WHITEBOARD',
  });
  const [roomUnavail, setRoomUnavail] = useState<EditorSlot[]>([]);

  // Groups tab state
  const [selectedGroupId, setSelectedGroupId] = useState<string>('');
  const [groupUnavail, setGroupUnavail] = useState<EditorSlot[]>([]);

  const loadIntoState = (d: EditorDraft) => {
    setDraft(d);
    setRevName(d.manifest.name);
    setRevPeriod(d.manifest.academic_period);
    if (!selectedTeacherId || !d.teachers.some(t => t.teacher_id === selectedTeacherId)) {
      setSelectedTeacherId(d.teachers[0]?.teacher_id ?? '');
    }
    if (!selectedCourseId || !d.courses.some(c => c.course_id === selectedCourseId)) {
      setSelectedCourseId(d.courses[0]?.course_id ?? '');
    }
    if (!selectedRoomId || !d.rooms.some(r => r.room_id === selectedRoomId)) {
      setSelectedRoomId(d.rooms[0]?.room_id ?? '');
    }
    if (!selectedGroupId || !d.groups.some(g => g.group_id === selectedGroupId)) {
      setSelectedGroupId(d.groups[0]?.group_id ?? '');
    }
  };

  useEffect(() => {
    let active = true;
    setBusy(true);
    setError(null);
    void (async () => {
      try {
        const openList = await datasetEditor.listDrafts();
        const existing = openList.find(d => d.base_fingerprint === snapshotId && d.status === 'OPEN');
        const loaded = existing
          ? await datasetEditor.getDraft(existing.draft_id)
          : await datasetEditor.createDraft(snapshotId);
        if (active) loadIntoState(loaded);
      } catch (e) {
        if (active) setError(errorText(e));
      } finally {
        if (active) setBusy(false);
      }
    })();
    return () => { active = false; };
  }, [snapshotId]);

  const selectedTeacher: EditorTeacher | undefined = useMemo(
    () => draft?.teachers.find(t => t.teacher_id === selectedTeacherId),
    [draft, selectedTeacherId],
  );
  const selectedCourse: EditorCourse | undefined = useMemo(
    () => draft?.courses.find(c => c.course_id === selectedCourseId),
    [draft, selectedCourseId],
  );
  const selectedRoom: EditorRoom | undefined = useMemo(
    () => draft?.rooms.find(r => r.room_id === selectedRoomId),
    [draft, selectedRoomId],
  );
  const selectedGroup = useMemo(
    () => draft?.groups.find(g => g.group_id === selectedGroupId),
    [draft, selectedGroupId],
  );

  useEffect(() => {
    if (!selectedTeacher) return;
    setEditUnavail(selectedTeacher.unavailable_slots);
    setEditPreferred(selectedTeacher.preferred_periods);
    setEditCompetencies(selectedTeacher.competent_course_ids);
    setShowRemovePanel(false);
    setReassignMap({});
  }, [selectedTeacher?.teacher_id, draft?.draft_revision]);

  useEffect(() => {
    if (!selectedCourse || !draft) return;
    setCourseTeacher(selectedCourse.teacher_id);
    setCourseDeclareComp(false);
    setCourseDistinct(selectedCourse.distinct_days);
    setCourseBlocks(selectedCourse.blocks_per_section);
    const secs = draft.sections.filter(s => s.course_id === selectedCourse.course_id);
    setSectionRooms(Object.fromEntries(secs.map(s => [s.section_id, [...s.allowed_room_ids]])));
  }, [selectedCourse?.course_id, draft?.draft_revision]);

  useEffect(() => {
    if (!selectedRoom) return;
    setRoomCap(selectedRoom.capacity);
    setRoomType(selectedRoom.room_type);
    setRoomEq({ ...selectedRoom.equipment });
    setRoomUnavail(selectedRoom.unavailable_slots);
  }, [selectedRoom?.room_id, draft?.draft_revision]);

  useEffect(() => {
    if (!selectedGroup) return;
    setGroupUnavail(selectedGroup.common_unavailable_slots);
  }, [selectedGroup?.group_id, draft?.draft_revision]);

  // Warn before browser refresh/unload when draft has unsaved changes
  const hasUnsaved = !!draft && draft.status === 'OPEN' && draft.change_log.length > 0 && !saveResult;
  useEffect(() => {
    if (!hasUnsaved) return;
    const handler = (ev: BeforeUnloadEvent) => {
      ev.preventDefault();
      ev.returnValue = '';
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [hasUnsaved]);

  const runMutation = async (operations: object[], successText: string) => {
    if (!draft) return;
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      const updated = await datasetEditor.mutate(draft.draft_id, draft.draft_revision, operations);
      loadIntoState(updated);
      setStatusMsg(successText);
    } catch (e) {
      const detail = e instanceof ApiError && e.issues.length > 0
        ? ` (${e.issues.map(i => [i.file, i.pointer, i.code].filter(Boolean).join(': ')).join('; ')})`
        : '';
      setError(errorText(e) + detail);
    } finally {
      setBusy(false);
    }
  };

  const handleSaveRevision = async () => {
    if (!draft) return;
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await datasetEditor.save(draft.draft_id, {
        expected_draft_revision: draft.draft_revision,
        name: revName.trim() || undefined,
        academic_period: revPeriod.trim() || undefined,
      });
      setSaveResult(res);
      const refreshed = await datasetEditor.getDraft(draft.draft_id);
      loadIntoState(refreshed);
      setStatusMsg(`Nová neměnná revize #${res.revision} byla ověřena a uložena.`);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDiscard = async () => {
    if (!draft) return;
    if (draft.change_log.length > 0 && !window.confirm('Zahodit rozpracované úpravy konceptu? Původní dataset zůstane beze změny.')) return;
    setBusy(true);
    setError(null);
    try {
      await datasetEditor.discard(draft.draft_id);
      go('datasets');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const handleBack = () => {
    if (hasUnsaved && !window.confirm('Koncept má neuložené změny (zůstanou uložené jako rozpracovaný koncept). Opravdu se vrátit na Datasety?')) return;
    go('datasets');
  };

  const courseById = useMemo(() => new Map((draft?.courses ?? []).map(c => [c.course_id, c])), [draft]);

  const filteredTeachers = useMemo(() => {
    const q = teacherQuery.trim().toLocaleLowerCase('cs');
    return (draft?.teachers ?? []).filter(t =>
      !q || t.teacher_id.toLocaleLowerCase('cs').includes(q)
      || t.assigned_course_ids.some(cid => (courseById.get(cid)?.name ?? cid).toLocaleLowerCase('cs').includes(q)),
    );
  }, [draft, teacherQuery, courseById]);

  const filteredCourses = useMemo(() => {
    const q = courseQuery.trim().toLocaleLowerCase('cs');
    return (draft?.courses ?? []).filter(c =>
      !q || c.course_id.toLocaleLowerCase('cs').includes(q)
      || c.name.toLocaleLowerCase('cs').includes(q)
      || c.teacher_id.toLocaleLowerCase('cs').includes(q),
    );
  }, [draft, courseQuery]);

  const filteredRooms = useMemo(() => {
    const q = roomQuery.trim().toLocaleLowerCase('cs');
    return (draft?.rooms ?? []).filter(r =>
      !q || r.room_id.toLocaleLowerCase('cs').includes(q)
      || r.building_id.toLocaleLowerCase('cs').includes(q)
      || r.room_type.toLocaleLowerCase('cs').includes(q),
    );
  }, [draft, roomQuery]);

  if (!draft && busy) {
    return <div className="page"><p>Načítám editor datasetu…</p></div>;
  }

  return (
    <div className="page">
      <div className="actions" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
        <h1>Editor datasetu</h1>
        <button type="button" className="btn" onClick={handleBack}>
          <ArrowLeft size={16} aria-hidden /> Zpět na Datasety
        </button>
      </div>

      {error && <Notice tone="danger">{error}</Notice>}
      {statusMsg && <Notice tone="ok">{statusMsg}</Notice>}

      {saveResult && (
        <Panel title="Nová revize datasetu je uložena">
          <Notice tone="ok">
            <CheckCircle size={16} aria-hidden /> Vytvořena nová neměnná revize <strong>#{saveResult.revision}</strong> ({saveResult.name}).
            Původní revize i historické běhy zůstaly nedotčeny.
          </Notice>
          <Dl items={[
            ['ID datasetu', <span className="mono">{saveResult.dataset_id}</span>],
            ['Nový ověřený otisk', <span className="mono wrap">{saveResult.fingerprint}</span>],
            ['Druh dat', saveResult.data_kind === 'hybrid' ? 'Hybridní (vyžaduje samostatné lokální oprávnění)' : saveResult.data_kind],
            ['Počet zapsaných změn', saveResult.changes_count],
          ]} />
          {saveResult.authorization_required && (
            <Notice tone="warn">
              Nová revize hybridního datasetu má nový otisk. Po přepnutí na tuto revizi potvrďte lokální oprávnění v části Datasety.
            </Notice>
          )}
          <div className="actions">
            <button
              type="button"
              className="btn primary"
              disabled={busy}
              onClick={() => void acceptImport(saveResult.import_id).then(() => go('datasets'))}
            >
              Použít novou revizi pro plánování
            </button>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => void datasetEditor.exportZip(saveResult.fingerprint).then(blob => {
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `campusflow_${saveResult.dataset_id}_rev${saveResult.revision}.zip`;
                a.click();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
              })}
            >
              <DownloadSimple size={16} aria-hidden /> Stáhnout ZIP nové revize
            </button>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => void datasetEditor.exportCompetencies(saveResult.fingerprint).then(data =>
                download(`competencies_rev${saveResult.revision}.json`, JSON.stringify(data, null, 2), 'application/json;charset=utf-8'),
              )}
            >
              <DownloadSimple size={16} aria-hidden /> Stáhnout kompetence (JSON)
            </button>
          </div>
        </Panel>
      )}

      {draft && (
        <>
          <Panel
            title={`${draft.manifest.name} (revize ${draft.base_revision} → ${draft.manifest.revision})`}
            actions={
              <div className="actions">
                <Badge tone={draft.change_log.length > 0 ? 'warn' : 'neutral'}>
                  {draft.change_log.length} neuložených změn v konceptu
                </Badge>
                {draft.status === 'OPEN' && (
                  <>
                    <button type="button" className="btn danger" disabled={busy} onClick={() => void handleDiscard()}>
                      Zahodit koncept
                    </button>
                    <button type="button" className="btn primary" disabled={busy} onClick={() => void handleSaveRevision()}>
                      <FloppyDisk size={16} aria-hidden /> Uložit novou revizi
                    </button>
                  </>
                )}
              </div>
            }
          >
            <div className="toolbar">
              <label className="field grow">
                Název nové revize
                <input
                  value={revName}
                  disabled={busy || draft.status !== 'OPEN'}
                  onChange={e => setRevName(e.target.value)}
                />
              </label>
              <label className="field">
                Akademické období
                <input
                  value={revPeriod}
                  disabled={busy || draft.status !== 'OPEN'}
                  onChange={e => setRevPeriod(e.target.value)}
                />
              </label>
            </div>
            <p className="help">
              Úpravy se ukládají do lokálního konceptu a až kliknutím na „Uložit novou revizi“ vznikne nový ověřený neměnný snapshot.
              Původní ZIP, předchozí revize ani dřívější rozvrhy se nikdy nemění.
            </p>
            {draft.change_log.length > 0 && (
              <details>
                <summary>Přehled změn v konceptu ({draft.change_log.length})</summary>
                <ul className="rows">{draft.change_log.map((item, idx) => <li key={idx}>{item}</li>)}</ul>
              </details>
            )}
          </Panel>

          <div className="actions" role="tablist" aria-label="Sekce editoru datasetu">
            <button type="button" role="tab" aria-selected={tab === 'teachers'} className={`btn ${tab === 'teachers' ? 'primary' : ''}`} onClick={() => setTab('teachers')}>
              Vyučující ({draft.teachers.length})
            </button>
            <button type="button" role="tab" aria-selected={tab === 'courses'} className={`btn ${tab === 'courses' ? 'primary' : ''}`} onClick={() => setTab('courses')}>
              Předměty a sekce ({draft.courses.length})
            </button>
            <button type="button" role="tab" aria-selected={tab === 'rooms'} className={`btn ${tab === 'rooms' ? 'primary' : ''}`} onClick={() => setTab('rooms')}>
              Učebny ({draft.rooms.length})
            </button>
            <button type="button" role="tab" aria-selected={tab === 'groups'} className={`btn ${tab === 'groups' ? 'primary' : ''}`} onClick={() => setTab('groups')}>
              Studenti a skupiny ({draft.groups.length})
            </button>
          </div>

          {tab === 'teachers' && (
            <Panel
              title="Vyučující, kompetence a časová dostupnost"
              actions={
                draft.status === 'OPEN' && (
                  <button type="button" className="btn primary" disabled={busy} onClick={() => setShowAddTeacher(v => !v)}>
                    <Plus size={16} aria-hidden /> Přidat vyučujícího
                  </button>
                )
              }
            >
              {showAddTeacher && draft.status === 'OPEN' && (
                <fieldset style={{ marginBottom: 16 }}>
                  <legend>Nový vyučující</legend>
                  <div className="toolbar">
                    <label className="field">
                      Identifikátor vyučujícího (např. T-NEW-01)
                      <input value={newTeacherId} onChange={e => setNewTeacherId(e.target.value)} placeholder="T-NEW-01" />
                    </label>
                  </div>
                  <p className="help">Volitelně vyberte kompetence („může vyučovat“):</p>
                  <div style={{ maxHeight: 150, overflowY: 'auto', display: 'grid', gap: 4, marginBottom: 8 }}>
                    {draft.courses.slice(0, 40).map(c => (
                      <label key={c.course_id} className="check">
                        <input
                          type="checkbox"
                          checked={newTeacherComps.includes(c.course_id)}
                          onChange={e => setNewTeacherComps(prev => e.target.checked ? [...prev, c.course_id] : prev.filter(x => x !== c.course_id))}
                        />
                        <span>{c.name} <span className="mono muted">({c.course_id})</span></span>
                      </label>
                    ))}
                  </div>
                  <div className="actions">
                    <button
                      type="button"
                      className="btn primary"
                      disabled={busy || !newTeacherId.trim()}
                      onClick={() => {
                        const tid = newTeacherId.trim();
                        void runMutation(
                          [{ op: 'add_teacher', teacher_id: tid, unavailable_slots: [], preferred_periods: [], competent_course_ids: newTeacherComps }],
                          `Vyučující ${tid} byl přidán.`,
                        ).then(() => {
                          setSelectedTeacherId(tid);
                          setNewTeacherId('');
                          setNewTeacherComps([]);
                          setShowAddTeacher(false);
                        });
                      }}
                    >
                      Uložit nového vyučujícího
                    </button>
                    <button type="button" className="btn" onClick={() => setShowAddTeacher(false)}>Zrušit</button>
                  </div>
                </fieldset>
              )}

              <div className="toolbar">
                <label className="field grow">
                  Vyhledat vyučujícího nebo předmět
                  <input type="search" value={teacherQuery} onChange={e => setTeacherQuery(e.target.value)} placeholder="ID vyučujícího nebo název předmětu…" />
                </label>
                <label className="field grow">
                  Vybraný vyučující
                  <select value={selectedTeacherId} onChange={e => setSelectedTeacherId(e.target.value)}>
                    {filteredTeachers.map(t => (
                      <option key={t.teacher_id} value={t.teacher_id}>
                        {t.teacher_id} · vyučuje {t.assigned_course_ids.length} · kompetence {t.competent_course_ids.length} · zakázáno {t.unavailable_slots.length}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              {selectedTeacher && (
                <div style={{ display: 'grid', gap: 16, marginTop: 12 }}>
                  <div>
                    <h3>Skutečná přiřazení výuky („Vyučuje“ — {selectedTeacher.assigned_course_ids.length})</h3>
                    {selectedTeacher.assigned_course_ids.length === 0 ? (
                      <p className="muted">Tento vyučující aktuálně nevyučuje žádný předmět/komponentu.</p>
                    ) : (
                      <ul className="rows">
                        {selectedTeacher.assigned_course_ids.map(cid => {
                          const c = courseById.get(cid);
                          return (
                            <li key={cid}>
                              <strong>{c?.name ?? cid}</strong>{' '}
                              <span className="mono muted">{cid}</span>{' '}
                              <Badge tone="info">{c?.activity_type ?? 'komponenta'}</Badge>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>

                  <div>
                    <h3>Kompetence („Může vyučovat“ — {editCompetencies.length})</h3>
                    <p className="help">Kompetence určují, které předměty může vyučující převzít při přeřazení. Nezmění skutečná přiřazení výuky.</p>
                    <label className="field" style={{ maxWidth: 420 }}>
                      Filtrovat předměty
                      <input type="search" value={compSearch} onChange={e => setCompSearch(e.target.value)} placeholder="Název nebo ID předmětu…" />
                    </label>
                    <div style={{ maxHeight: 190, overflowY: 'auto', display: 'grid', gap: 4, margin: '8px 0' }}>
                      {draft.courses
                        .filter(c => !compSearch.trim() || c.name.toLocaleLowerCase('cs').includes(compSearch.trim().toLocaleLowerCase('cs')) || c.course_id.toLocaleLowerCase('cs').includes(compSearch.trim().toLocaleLowerCase('cs')))
                        .map(c => (
                          <label key={c.course_id} className="check">
                            <input
                              type="checkbox"
                              disabled={busy || draft.status !== 'OPEN'}
                              checked={editCompetencies.includes(c.course_id)}
                              onChange={e => setEditCompetencies(prev => e.target.checked ? [...prev, c.course_id] : prev.filter(x => x !== c.course_id))}
                            />
                            <span>
                              {c.name} <span className="mono muted">({c.course_id})</span>
                              {selectedTeacher.assigned_course_ids.includes(c.course_id) && <> <Badge tone="ok">Vyučuje</Badge></>}
                            </span>
                          </label>
                        ))}
                    </div>
                    <button
                      type="button"
                      className="btn"
                      disabled={busy || draft.status !== 'OPEN'}
                      onClick={() => void runMutation(
                        [{ op: 'update_teacher', teacher_id: selectedTeacher.teacher_id, competent_course_ids: editCompetencies }],
                        `Kompetence vyučujícího ${selectedTeacher.teacher_id} byly uloženy.`,
                      )}
                    >
                      Uložit kompetence
                    </button>
                  </div>

                  <div>
                    <h3>Časová dostupnost — tvrdá podmínka (H08, zakázané sloty: {editUnavail.length})</h3>
                    <p className="help">Kliknutím na buňku označíte časový blok, kdy vyučující nemůže učit.</p>
                    <SlotGrid
                      calendar={draft.calendar}
                      unavailable={editUnavail}
                      disabled={busy || draft.status !== 'OPEN'}
                      onToggle={(day, period) => setEditUnavail(prev => toggleSlot(prev, day, period))}
                    />
                  </div>

                  <div>
                    <h3>Preferované periody — měkká preference napříč dny</h3>
                    <p className="help">Označte časové periody, které vyučující upřednostňuje (prázdný výběr = bez preference).</p>
                    <div className="actions">
                      {draft.calendar.periods.map(p => {
                        const active = editPreferred.includes(p.period);
                        return (
                          <button
                            key={p.period}
                            type="button"
                            className={`btn ${active ? 'primary' : ''}`}
                            disabled={busy || draft.status !== 'OPEN'}
                            aria-pressed={active}
                            onClick={() => setEditPreferred(prev => active ? prev.filter(x => x !== p.period) : [...prev, p.period].sort((a, b) => a - b))}
                          >
                            P{p.period} ({fmtMin(p.start_minute)}–{fmtMin(p.end_minute)})
                          </button>
                        );
                      })}
                    </div>
                    <div className="actions" style={{ marginTop: 10 }}>
                      <button
                        type="button"
                        className="btn primary"
                        disabled={busy || draft.status !== 'OPEN'}
                        onClick={() => void runMutation(
                          [{
                            op: 'update_teacher',
                            teacher_id: selectedTeacher.teacher_id,
                            unavailable_slots: editUnavail,
                            preferred_periods: editPreferred,
                            competent_course_ids: editCompetencies,
                          }],
                          `Dostupnost, preference a kompetence vyučujícího ${selectedTeacher.teacher_id} byly uloženy.`,
                        )}
                      >
                        Uložit dostupnost a preference vyučujícího
                      </button>
                      <button
                        type="button"
                        className="btn danger"
                        disabled={busy || draft.status !== 'OPEN' || draft.teachers.length <= 1}
                        onClick={() => {
                          if (selectedTeacher.assigned_course_ids.length === 0) {
                            void runMutation(
                              [{ op: 'remove_teacher', teacher_id: selectedTeacher.teacher_id }],
                              `Vyučující ${selectedTeacher.teacher_id} byl odebrán.`,
                            );
                          } else {
                            setShowRemovePanel(true);
                          }
                        }}
                      >
                        <Trash size={16} aria-hidden /> Odebrat vyučujícího
                      </button>
                    </div>
                  </div>

                  {showRemovePanel && selectedTeacher.assigned_course_ids.length > 0 && (
                    <Notice tone="warn">
                      <p>
                        <Warning size={16} aria-hidden /> <strong>Vyučující {selectedTeacher.teacher_id} má přiřazeno {selectedTeacher.assigned_course_ids.length} předmětů.</strong>{' '}
                        Nelze jej odebrat bez výslovného přeřazení každého předmětu na jiného vyučujícího (žádné tiché mazání kurzů).
                      </p>
                      <div style={{ display: 'grid', gap: 8, marginTop: 8 }}>
                        {selectedTeacher.assigned_course_ids.map(cid => {
                          const c = courseById.get(cid);
                          const others = draft.teachers.filter(t => t.teacher_id !== selectedTeacher.teacher_id);
                          const competent = others.filter(t => t.competent_course_ids.includes(cid));
                          const rest = others.filter(t => !t.competent_course_ids.includes(cid));
                          return (
                            <label key={cid} className="field">
                              <span>{c?.name ?? cid} <span className="mono muted">({cid})</span></span>
                              <select
                                value={reassignMap[cid] ?? ''}
                                onChange={e => setReassignMap(prev => ({ ...prev, [cid]: e.target.value }))}
                              >
                                <option value="">— Vyberte nového vyučujícího —</option>
                                {competent.length > 0 && (
                                  <optgroup label="Způsobilí (mají kompetenci)">
                                    {competent.map(t => <option key={t.teacher_id} value={t.teacher_id}>{t.teacher_id} (kompetentní)</option>)}
                                  </optgroup>
                                )}
                                {rest.length > 0 && (
                                  <optgroup label="Ostatní vyučující">
                                    {rest.map(t => <option key={t.teacher_id} value={t.teacher_id}>{t.teacher_id}</option>)}
                                  </optgroup>
                                )}
                              </select>
                            </label>
                          );
                        })}
                        <label className="check">
                          <input type="checkbox" checked={declareOnReassign} onChange={e => setDeclareOnReassign(e.target.checked)} />
                          Automaticky zapsat kompetenci novému vyučujícímu, pokud ji zatím nemá
                        </label>
                        <div className="actions">
                          <button
                            type="button"
                            className="btn danger"
                            disabled={busy || selectedTeacher.assigned_course_ids.some(cid => !reassignMap[cid])}
                            onClick={() => void runMutation(
                              [{
                                op: 'remove_teacher',
                                teacher_id: selectedTeacher.teacher_id,
                                reassignments: reassignMap,
                                declare_competencies: declareOnReassign,
                              }],
                              `Předměty byly přeřazeny a vyučující ${selectedTeacher.teacher_id} byl odebrán.`,
                            )}
                          >
                            Přeřadit předměty a odebrat vyučujícího
                          </button>
                          <button type="button" className="btn" onClick={() => setShowRemovePanel(false)}>Zrušit</button>
                        </div>
                      </div>
                    </Notice>
                  )}
                </div>
              )}
            </Panel>
          )}

          {tab === 'courses' && (
            <Panel title="Předměty, přiřazení vyučující a povolené učebny sekcí">
              <div className="toolbar">
                <label className="field grow">
                  Vyhledat předmět
                  <input type="search" value={courseQuery} onChange={e => setCourseQuery(e.target.value)} placeholder="Název, ID nebo vyučující…" />
                </label>
                <label className="field grow">
                  Vybraný předmět / komponenta
                  <select value={selectedCourseId} onChange={e => setSelectedCourseId(e.target.value)}>
                    {filteredCourses.map(c => (
                      <option key={c.course_id} value={c.course_id}>
                        {c.name} ({c.activity_type ?? 'komponenta'}) · {c.teacher_id} · {c.room_type}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              {selectedCourse && (
                <div style={{ display: 'grid', gap: 16, marginTop: 12 }}>
                  <Dl items={[
                    ['ID komponenty', <span className="mono">{selectedCourse.course_id}</span>],
                    ['Požadovaný typ učebny', selectedCourse.room_type],
                    ['Vlastník (agent)', <span className="mono">{selectedCourse.owner_agent_id}</span>],
                    ['Počet událostí', selectedCourse.event_count],
                  ]} />
                  <div className="toolbar">
                    <label className="field grow">
                      Přiřazený vyučující („Vyučuje“)
                      <select
                        value={courseTeacher}
                        disabled={busy || draft.status !== 'OPEN'}
                        onChange={e => setCourseTeacher(e.target.value)}
                      >
                        {draft.teachers.map(t => (
                          <option key={t.teacher_id} value={t.teacher_id}>
                            {t.teacher_id}{t.competent_course_ids.includes(selectedCourse.course_id) ? ' (kompetentní)' : ' (bez zapsané kompetence)'}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="field">
                      Bloků týdně na paralelku
                      <input
                        type="number"
                        min={1}
                        max={14}
                        value={courseBlocks}
                        disabled={busy || draft.status !== 'OPEN'}
                        onChange={e => setCourseBlocks(e.target.valueAsNumber || 1)}
                      />
                    </label>
                  </div>
                  {courseTeacher !== selectedCourse.teacher_id &&
                    !draft.teachers.find(t => t.teacher_id === courseTeacher)?.competent_course_ids.includes(selectedCourse.course_id) && (
                      <label className="check">
                        <input type="checkbox" checked={courseDeclareComp} onChange={e => setCourseDeclareComp(e.target.checked)} />
                        Výslovně zapsat kompetenci vyučujícímu {courseTeacher} pro tento předmět
                      </label>
                    )}
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={courseDistinct}
                      disabled={busy || draft.status !== 'OPEN'}
                      onChange={e => setCourseDistinct(e.target.checked)}
                    />
                    Vyžadovat různé dny v týdnu pro více bloků téže paralelky (H09)
                  </label>
                  <div>
                    <button
                      type="button"
                      className="btn primary"
                      disabled={busy || draft.status !== 'OPEN'}
                      onClick={() => void runMutation(
                        [{
                          op: 'update_course',
                          course_id: selectedCourse.course_id,
                          teacher_id: courseTeacher,
                          declare_competency: courseDeclareComp,
                          distinct_days: courseDistinct,
                          blocks_per_section: courseBlocks,
                        }],
                        `Omezení předmětu ${selectedCourse.name} byla uložena.`,
                      )}
                    >
                      Uložit omezení předmětu
                    </button>
                  </div>

                  <h3>Sekce (paralelky) a povolené učebny (typ {selectedCourse.room_type})</h3>
                  {draft.sections
                    .filter((s: EditorSection) => s.course_id === selectedCourse.course_id)
                    .map(sec => {
                      const eligibleRooms = draft.rooms.filter(r => r.room_type === selectedCourse.room_type);
                      const chosen = sectionRooms[sec.section_id] ?? sec.allowed_room_ids;
                      return (
                        <fieldset key={sec.section_id}>
                          <legend>
                            <span className="mono">{sec.section_id}</span> · zapsáno {sec.enrolled} studentů · povoleno {chosen.length} učeben
                          </legend>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
                            {eligibleRooms.map(r => {
                              const checked = chosen.includes(r.room_id);
                              const locked = sec.locked_room_ids.includes(r.room_id);
                              return (
                                <label key={r.room_id} className="check" style={{ minWidth: 210 }}>
                                  <input
                                    type="checkbox"
                                    disabled={busy || draft.status !== 'OPEN' || locked}
                                    checked={checked}
                                    onChange={e => setSectionRooms(prev => {
                                      const cur = prev[sec.section_id] ?? sec.allowed_room_ids;
                                      const next = e.target.checked ? [...cur, r.room_id] : cur.filter(x => x !== r.room_id);
                                      return { ...prev, [sec.section_id]: next };
                                    })}
                                  />
                                  <span>{r.room_id} (kap. {r.capacity}){locked ? ' 🔒' : ''}</span>
                                </label>
                              );
                            })}
                          </div>
                          <button
                            type="button"
                            className="btn"
                            disabled={busy || draft.status !== 'OPEN' || chosen.length === 0}
                            onClick={() => void runMutation(
                              [{ op: 'update_section', section_id: sec.section_id, allowed_room_ids: chosen }],
                              `Povolené učebny sekce ${sec.section_id} byly uloženy.`,
                            )}
                          >
                            Uložit učebny sekce
                          </button>
                        </fieldset>
                      );
                    })}
                </div>
              )}
            </Panel>
          )}

          {tab === 'rooms' && (
            <Panel title="Učebny — kapacita, typ, vybavení a dostupnost">
              <div className="toolbar">
                <label className="field grow">
                  Vyhledat učebnu
                  <input type="search" value={roomQuery} onChange={e => setRoomQuery(e.target.value)} placeholder="ID učebny, budova nebo typ…" />
                </label>
                <label className="field grow">
                  Vybraná učebna
                  <select value={selectedRoomId} onChange={e => setSelectedRoomId(e.target.value)}>
                    {filteredRooms.map(r => (
                      <option key={r.room_id} value={r.room_id}>
                        {r.room_id} · {r.building_id} · {r.room_type} · kap. {r.capacity}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {selectedRoom && (
                <div style={{ display: 'grid', gap: 14, marginTop: 12 }}>
                  <div className="toolbar">
                    <label className="field">
                      Kapacita (míst)
                      <input type="number" min={1} max={10000} value={roomCap} disabled={busy || draft.status !== 'OPEN'} onChange={e => setRoomCap(e.target.valueAsNumber || 1)} />
                    </label>
                    <label className="field">
                      Typ učebny
                      <select value={roomType} disabled={busy || draft.status !== 'OPEN'} onChange={e => setRoomType(e.target.value as EditorRoom['room_type'])}>
                        {ROOM_TYPES.map(rt => <option key={rt} value={rt}>{rt}</option>)}
                      </select>
                    </label>
                    <label className="field">
                      Tabule
                      <select value={roomEq.board} disabled={busy || draft.status !== 'OPEN'} onChange={e => setRoomEq(prev => ({ ...prev, board: e.target.value as EditorRoom['equipment']['board'] }))}>
                        {BOARDS.map(b => <option key={b} value={b}>{b}</option>)}
                      </select>
                    </label>
                  </div>
                  <div className="toolbar">
                    <label className="field">
                      Počítače (PC)
                      <input type="number" min={0} value={roomEq.pc_count} disabled={busy || draft.status !== 'OPEN'} onChange={e => setRoomEq(prev => ({ ...prev, pc_count: Math.max(0, e.target.valueAsNumber || 0) }))} />
                    </label>
                    <label className="field">
                      Chemie (pracoviště)
                      <input type="number" min={0} value={roomEq.chemistry_count} disabled={busy || draft.status !== 'OPEN'} onChange={e => setRoomEq(prev => ({ ...prev, chemistry_count: Math.max(0, e.target.valueAsNumber || 0) }))} />
                    </label>
                    <label className="field">
                      Elektro (pracoviště)
                      <input type="number" min={0} value={roomEq.electro_count} disabled={busy || draft.status !== 'OPEN'} onChange={e => setRoomEq(prev => ({ ...prev, electro_count: Math.max(0, e.target.valueAsNumber || 0) }))} />
                    </label>
                  </div>
                  <label className="check">
                    <input type="checkbox" checked={roomEq.isolated_circuit} disabled={busy || draft.status !== 'OPEN'} onChange={e => setRoomEq(prev => ({ ...prev, isolated_circuit: e.target.checked }))} />
                    Oddělený elektrický okruh (isolated_circuit)
                  </label>
                  <h3>Časová dostupnost učebny (zakázané sloty: {roomUnavail.length})</h3>
                  <SlotGrid
                    calendar={draft.calendar}
                    unavailable={roomUnavail}
                    disabled={busy || draft.status !== 'OPEN'}
                    onToggle={(day, period) => setRoomUnavail(prev => toggleSlot(prev, day, period))}
                  />
                  <div>
                    <button
                      type="button"
                      className="btn primary"
                      disabled={busy || draft.status !== 'OPEN'}
                      onClick={() => void runMutation(
                        [{
                          op: 'update_room',
                          room_id: selectedRoom.room_id,
                          capacity: roomCap,
                          room_type: roomType,
                          equipment: roomEq,
                          unavailable_slots: roomUnavail,
                        }],
                        `Nastavení učebny ${selectedRoom.room_id} bylo uloženo.`,
                      )}
                    >
                      Uložit učebnu
                    </button>
                  </div>
                </div>
              )}
            </Panel>
          )}

          {tab === 'groups' && (
            <Panel title="Studijní skupiny, studenti a strukturální omezení">
              <div className="toolbar">
                <label className="field grow">
                  Vybraná studijní skupina
                  <select value={selectedGroupId} onChange={e => setSelectedGroupId(e.target.value)}>
                    {draft.groups.map(g => (
                      <option key={g.group_id} value={g.group_id}>
                        {g.name} ({g.group_id}) · {g.student_count} studentů
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {selectedGroup && (
                <div style={{ display: 'grid', gap: 12, marginTop: 12 }}>
                  <h3>Společná časová nedostupnost skupiny {selectedGroup.name}</h3>
                  <p className="help">Nastaví zakázané časové sloty všem {selectedGroup.student_count} studentům této skupiny.</p>
                  <SlotGrid
                    calendar={draft.calendar}
                    unavailable={groupUnavail}
                    disabled={busy || draft.status !== 'OPEN'}
                    onToggle={(day, period) => setGroupUnavail(prev => toggleSlot(prev, day, period))}
                  />
                  <div>
                    <button
                      type="button"
                      className="btn primary"
                      disabled={busy || draft.status !== 'OPEN'}
                      onClick={() => void runMutation(
                        [{ op: 'update_group_availability', group_id: selectedGroup.group_id, unavailable_slots: groupUnavail }],
                        `Dostupnost studijní skupiny ${selectedGroup.name} byla uložena.`,
                      )}
                    >
                      Uložit dostupnost skupiny
                    </button>
                  </div>
                </div>
              )}
              <details style={{ marginTop: 16 }}>
                <summary>Strukturální pole pouze pro čtení (kalendář, budovy, agenti, formát)</summary>
                <ul className="rows" style={{ marginTop: 8 }}>
                  {draft.read_only_notes.map((note, idx) => <li key={idx}>{note}</li>)}
                </ul>
                <Dl items={[
                  ['Formát', <span className="mono">{draft.manifest.format_version}</span>],
                  ['ID datasetu', <span className="mono">{draft.manifest.dataset_id}</span>],
                  ['Druh dat', draft.manifest.data_kind],
                  ['Budovy', draft.buildings.map(b => b.building_id).join(', ')],
                  ['Agenti', draft.agents.length],
                  ['Celkem studentů', draft.students_total],
                ]} />
              </details>
            </Panel>
          )}
        </>
      )}
    </div>
  );
}
