// History screen (M05). Lists mock runs from the current browser session, allows inspecting
// historical logs and compatible diffs WITHOUT detaching or mutating any active run in store.
import { ArrowRight, CalendarBlank } from '@phosphor-icons/react';
import { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { go } from '../App';
import { TERMINAL, type Dataset, type Id, type Mode, type RunEvent, type RunResult, type RunSnapshot, type RunStatus } from '../api/types';
import { ScheduleDiff } from '../components/ScheduleDiff';
import { Badge, Dl, Notice, Panel, TableScroll, val } from '../components/ui';
import { label, t } from '../i18n';
import { connect, errorText, isActive, useStore } from '../store';
import { Timeline } from './MonitorScreen';

export function HistoryScreen({ initialRunId }: { initialRunId?: Id }) {
  const s = useStore();
  const [modeFilter, setModeFilter] = useState<Mode | ''>('');
  const [statusFilter, setStatusFilter] = useState<RunStatus | ''>('');
  const [q, setQ] = useState('');
  const [inspectedId, setInspectedId] = useState<Id | null>(initialRunId ?? null);
  const [compareBaselineId, setCompareBaselineId] = useState<Id>('');
  const [detail, setDetail] = useState<{
    run: RunSnapshot;
    ds: Dataset;
    events: RunEvent[];
    result: RunResult | null;
  } | null>(null);
  const [baselineSnap, setBaselineSnap] = useState<RunSnapshot | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialRunId) setInspectedId(initialRunId);
  }, [initialRunId]);

  const filteredRuns = useMemo(() => {
    const needle = q.trim().toLocaleLowerCase(t.common.lang);
    return [...s.runs]
      .reverse()
      .filter(r => {
        if (modeFilter && r.mode !== modeFilter) return false;
        if (statusFilter && r.status !== statusFilter) return false;
        if (needle) {
          const hay = `${r.run_id} ${r.snapshot_id} ${r.dataset_name ?? ''} ${r.mode} ${r.status} ${r.parent_run_id ?? ''}`.toLocaleLowerCase(t.common.lang);
          if (!hay.includes(needle)) return false;
        }
        return true;
      });
  }, [s.runs, modeFilter, statusFilter, q]);

  // Load historical run + events in local screen state — NEVER touches store.run or active subscription!
  useEffect(() => {
    setDetail(null);
    setBaselineSnap(null);
    setCompareBaselineId('');
    setError(null);
    if (!inspectedId) {
      setLoading(false);
      return;
    }
    let live = true;
    setLoading(true);
    (async () => {
      const run = await api.getRun(inspectedId);
      const [ds, events] = await Promise.all([api.getDataset(run.snapshot_id), api.getEvents(inspectedId, 0)]);
      let result: RunResult | null = null;
      if (TERMINAL.includes(run.status)) {
        result = await api.getResult(inspectedId).catch(() => null);
      }
      if (live) {
        setDetail({ run, ds, events, result });
        setLoading(false);
      }
    })().catch(e => {
      if (live) {
        setError(errorText(e));
        setLoading(false);
      }
    });
    return () => {
      live = false;
    };
  }, [inspectedId]);

  useEffect(() => {
    if (!compareBaselineId) {
      setBaselineSnap(null);
      return;
    }
    let live = true;
    api.getRun(compareBaselineId).then(
      snap => {
        if (live) setBaselineSnap(snap);
      },
      () => {
        if (live) setBaselineSnap(null);
      },
    );
    return () => {
      live = false;
    };
  }, [compareBaselineId]);

  const otherRuns = s.runs.filter(r => r.run_id !== inspectedId);

  return (
    <div className="page">
      <div className="panel-head">
        <h1>{t.app.nav.history}</h1>
        {s.caps?.mock && <Badge tone="warn">{t.app.mockBadge}</Badge>}
      </div>

      <Notice tone="info">
        Historie zobrazuje běhy aktuální relace prohlížeče (<code>sessionStorage</code>) — nejde o trvalou serverovou databázi. Otevření historického záznamu nijak neovlivní ani neodpojí případný běžící aktivní běh.
      </Notice>

      <Panel title={`Běhy v aktuální relaci (${filteredRuns.length}/${s.runs.length})`}>
        <div className="toolbar">
          <div className="field">
            <label htmlFor="hist-mode">Režim</label>
            <select id="hist-mode" value={modeFilter} onChange={e => setModeFilter(e.target.value as Mode | '')}>
              <option value="">Všechny</option>
              <option value="fresh">{label('mode', 'fresh')}</option>
              <option value="replan">{label('mode', 'replan')}</option>
              <option value="validate_existing">{label('mode', 'validate_existing')}</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="hist-status">Stav</label>
            <select id="hist-status" value={statusFilter} onChange={e => setStatusFilter(e.target.value as RunStatus | '')}>
              <option value="">Všechny</option>
              {(['RUNNING', 'WAITING_FOR_HUMAN', 'FINISHED', 'STOPPED', 'TIMEOUT', 'FAILED'] as RunStatus[]).map(st => (
                <option key={st} value={st}>{label('runStatus', st)}</option>
              ))}
            </select>
          </div>
          <div className="field grow">
            <label htmlFor="hist-q">Hledat (ID běhu, dataset, snímek)</label>
            <input id="hist-q" type="search" value={q} onChange={e => setQ(e.target.value)} autoComplete="off" spellCheck={false} />
          </div>
          {(modeFilter || statusFilter || q) && (
            <button type="button" className="btn" onClick={() => { setModeFilter(''); setStatusFilter(''); setQ(''); }}>
              Resetovat filtry
            </button>
          )}
        </div>

        {filteredRuns.length === 0 ? (
          <p className="empty">
            {s.runs.length === 0 ? 'V této relaci zatím nejsou žádné běhy. Spusťte běh v sekci Plánování.' : 'Filtru neodpovídá žádný běh.'}
          </p>
        ) : (
          <TableScroll>
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">ID běhu</th>
                  <th scope="col">Zahájeno</th>
                  <th scope="col">Dataset</th>
                  <th scope="col">Režim / plánovač</th>
                  <th scope="col">Stav / verdikt</th>
                  <th scope="col">Rodičovský běh</th>
                  <th scope="col">Akce</th>
                </tr>
              </thead>
              <tbody>
                {filteredRuns.map(r => (
                  <tr key={r.run_id}>
                    <td className="mono">{r.run_id}</td>
                    <td className="small">{r.started_at ? new Date(r.started_at).toLocaleString(t.common.locale) : '—'}</td>
                    <td>{r.dataset_name ? `${r.dataset_name} (rev ${r.dataset_revision})` : <span className="mono">{r.snapshot_id}</span>}</td>
                    <td>
                      {label('mode', r.mode)}
                      {r.planner ? `, ${label('planner', r.planner)}` : ''}
                    </td>
                    <td>
                      <Badge tone={r.status === 'FINISHED' ? 'ok' : r.status === 'FAILED' ? 'danger' : 'warn'}>
                        {label('runStatus', r.status)}
                      </Badge>
                      {r.verdict && <span className="small block muted">{label('verdict', r.verdict)}</span>}
                    </td>
                    <td className="mono">{r.parent_run_id ?? '—'}</td>
                    <td>
                      <div className="actions">
                        <button
                          type="button"
                          className={`btn ${inspectedId === r.run_id ? 'primary' : ''}`}
                          onClick={() => setInspectedId(r.run_id)}
                        >
                          Log a detail
                        </button>
                        {r.status==='WAITING_FOR_HUMAN' && <button type="button" className="btn"
                          disabled={isActive(s.run) && s.run?.run_id!==r.run_id}
                          onClick={() => void connect(r.run_id).then(() => go('planning'), e => setError(errorText(e)))}>
                          Otevřít čekající běh
                        </button>}
                        {TERMINAL.includes(r.status) && (
                          <a className="btn" href={`#/result/${encodeURIComponent(r.run_id)}`}>
                            Výsledek <ArrowRight size={14} aria-hidden />
                          </a>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
        )}
      </Panel>

      {loading && <div className="skeleton" role="status" aria-label="Načítání historického běhu…" />}
      {error && (
        <Notice tone="danger">
          Historický záznam <span className="mono">{inspectedId}</span> se nepodařilo načíst: {error}
        </Notice>
      )}

      {detail && (
        <>
          <Panel
            title={`Detail historického běhu ${detail.run.run_id}`}
            actions={
              <div className="actions">
                {TERMINAL.includes(detail.run.status) && (
                  <>
                    <a className="btn primary" href={`#/result/${encodeURIComponent(detail.run.run_id)}`}>Otevřít výsledek</a>
                    <a className="btn" href={`#/timetable/result/${encodeURIComponent(detail.run.run_id)}`}>
                      <CalendarBlank size={16} aria-hidden /> Otevřít v Rozvrhu
                    </a>
                  </>
                )}
              </div>
            }
          >
            <Dl
              items={[
                ['ID běhu', <span className="mono">{detail.run.run_id}</span>],
                ['Dataset / snímek', `${detail.ds.name}, revize ${detail.ds.revision} (${detail.run.snapshot_id})`],
                ['Stav / verdikt', `${label('runStatus', detail.run.status)}${detail.result ? ` · ${label('verdict', detail.result.verdict)}` : ''}`],
                ['Režim / plánovač', `${label('mode', detail.run.config.mode)}${detail.run.config.planner ? `, ${label('planner', detail.run.config.planner)}` : ''}`],
                ['Revize rozvrhu / událostí', <span className="num">rev {detail.run.board_revision} · {detail.events.length} událostí</span>],
                ['Software / revize', detail.result ? `${detail.result.backend_version} / ${val(detail.result.git_revision)}` : val(null)],
              ]}
            />

            {otherRuns.length > 0 && (
              <div className="field">
                <label htmlFor="hist-compare">Porovnat proti jinému běhu v relaci (pouze kompatibilní snímky)</label>
                <select id="hist-compare" value={compareBaselineId} onChange={e => setCompareBaselineId(e.target.value)}>
                  <option value="">Porovnat proti vlastní referenci běhu (pokud existuje)</option>
                  {otherRuns.map(r => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.run_id} — {label('mode', r.mode)}, snímek {r.snapshot_id}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </Panel>

          <ScheduleDiff
            key={`hist-diff-${detail.run.run_id}-${compareBaselineId}`}
            ds={detail.ds}
            board={detail.run.board}
            reference={baselineSnap ? baselineSnap.board : detail.run.reference}
            meta={
              baselineSnap
                ? {
                    referenceLabel: `Běh ${baselineSnap.run_id} (snímek ${baselineSnap.snapshot_id})`,
                    referenceSnapshotId: baselineSnap.snapshot_id,
                  }
                : {
                    referenceLabel: 'Výchozí referenční rozvrh běhu',
                    referenceSnapshotId: detail.run.snapshot_id,
                  }
            }
          />

          <Panel title={`Historická časová osa (${detail.events.length} událostí)`}>
            <Timeline events={detail.events} ds={detail.ds} />
          </Panel>
        </>
      )}
    </div>
  );
}
