// Dashboard screen (M05, M09). Derives every figure strictly from live store/mock state.
// Never fabricates metrics; unknown costs/tokens remain "nedostupné".
import { ArrowRight, CalendarBlank, ClockCounterClockwise, SlidersHorizontal, Trash, UploadSimple, UserFocus } from '@phosphor-icons/react';
import { useMemo, useState } from 'react';
import { caseRoute } from '../App';
import { TERMINAL } from '../api/types';
import { AnalyticsPanel } from '../components/AnalyticsPanel';
import { assignedCount } from '../components/scheduleModel';
import { Badge, Dl, Notice, Panel, val } from '../components/ui';
import { label, t } from '../i18n';
import { loadDemoSettings } from '../settings/model';
import { isActive, resetDemoData, useStore } from '../store';

export function DashboardScreen() {
  const s = useStore();
  const [confirmReset, setConfirmReset] = useState(false);
  const [resetNote, setResetNote] = useState<{ tone: 'ok' | 'danger'; text: string } | null>(null);

  const ds = s.dataset;
  const run = s.run;
  const runDs = s.runDataset;
  const active = isActive(run);
  const waitingCases = active && run ? run.conflicts.filter(c => c.status === 'WAITING_FOR_HUMAN') : [];
  const openConflicts = run ? run.conflicts.filter(c => c.status !== 'RESOLVED') : [];
  const recentRuns = [...s.runs].reverse().slice(0, 5);
  const demoSettings = useMemo(() => loadDemoSettings(), []);
  const enabledProviders = demoSettings.providers.filter(p => p.enabled).length;

  const doReset = async () => {
    setConfirmReset(false);
    const res = await resetDemoData();
    setResetNote({ tone: res.ok ? 'ok' : 'danger', text: res.message });
  };

  return (
    <div className="page">
      <div className="panel-head">
        <h1>{t.app.nav.dashboard}</h1>
        {s.caps?.mock && <Badge tone="warn">{t.app.mockBadge}</Badge>}
      </div>

      {s.caps?.mock && (
        <Notice tone="info">
          Aplikace běží v <strong>demo / mock režimu</strong> bez připojeného backendu, reálného solveru a LLM providerů. Všechny metriky pocházejí z aktuální relace prohlížeče (`sessionStorage`).
        </Notice>
      )}

      {waitingCases.length > 0 && (
        <Notice tone="warn">
          <strong>Čeká na lidské rozhodnutí ({waitingCases.length}).</strong>{' '}
          <a href={`#/${caseRoute(waitingCases[0].case_id)}`}>
            Otevřít případ {waitingCases[0].case_id} <ArrowRight size={14} aria-hidden />
          </a>
        </Notice>
      )}

      {resetNote && <Notice tone={resetNote.tone}>{resetNote.text}</Notice>}

      <div className="split">
        <Panel
          title="Aktivní dataset"
          actions={
            <a className="btn" href="#/datasets">
              <UploadSimple size={16} aria-hidden /> {ds ? 'Správa datasetů' : 'Načíst demo dataset'}
            </a>
          }
        >
          {!ds ? (
            <>
              <p className="empty">Zatím není načten žádný dataset. Začněte importem ukázkového datasetu.</p>
              <div className="actions">
                <a className="btn primary" href="#/datasets">
                  Načíst ukázkový dataset <ArrowRight size={16} aria-hidden />
                </a>
              </div>
            </>
          ) : (
            <>
              <Dl
                items={[
                  ['Název / revize', `${ds.name}, revize ${ds.revision}`],
                  ['ID / snímek', <span className="mono">{ds.dataset_id} / {ds.snapshot_id}</span>],
                  ['Formát / období', <span className="mono">{ds.format_version} · {ds.academic_period}</span>],
                  ['Řešitelnost (deklarovaná)', label('solvability', ds.solvability)],
                  ['Výukové události / komponenty', <span className="num">{ds.counts.events} / {ds.counts.components}</span>],
                  ['Skupiny / studenti / učitelé', <span className="num">{ds.counts.groups} / {ds.counts.students} / {ds.counts.teachers}</span>],
                  ['Budovy / místnosti / agenti', <span className="num">{ds.counts.buildings} / {ds.counts.rooms} / {ds.counts.agents}</span>],
                ]}
              />
              <div className="actions">
                <a className="btn primary" href="#/planning">Přejít na Plánování <ArrowRight size={16} aria-hidden /></a>
                <a className="btn" href="#/timetable"><CalendarBlank size={16} aria-hidden /> Otevřít Rozvrh</a>
              </div>
            </>
          )}
        </Panel>

        <Panel
          title="Aktuální běh a validace"
          actions={
            <a className="btn" href="#/planning">
              {run ? 'Otevřít monitoring' : 'Konfigurovat běh'} <ArrowRight size={16} aria-hidden />
            </a>
          }
        >
          {!run || !runDs ? (
            <p className="empty">Aktuálně neběží žádný plánovací běh. {ds ? 'Můžete spustit nový běh v sekci Plánování.' : ''}</p>
          ) : (
            <>
              <Dl
                items={[
                  ['ID běhu', <span className="mono">{run.run_id}</span>],
                  ['Stav / fáze', <>{label('runStatus', run.status)}{run.phase ? ` (${label('phase', run.phase)})` : ''}</>],
                  ['Režim / plánovač', `${label('mode', run.config.mode)}${run.config.planner ? `, ${label('planner', run.config.planner)}` : ''}`],
                  ['Přiřazeno / celkem', <span className="num">{assignedCount(runDs, run.board)}/{runDs.events.length}</span>],
                  ['Chybějící události', <span className="num">{runDs.events.length - assignedCount(runDs, run.board)}</span>],
                  ['Otevřené konflikty', <span className="num">{openConflicts.length}</span>],
                  ['Nezávislá validace', run.validation ? `${label('replay', run.validation.independent_replay)} (${run.validation.hard_violations.length} tvrdých porušení)` : val(null)],
                  ['Agenti v běhu', <span className="num">{run.agents.length}</span>],
                ]}
              />
              <div className="actions">
                <a className="btn" href="#/planning">Sledovat v Plánování</a>
                {TERMINAL.includes(run.status) && (
                  <a className="btn primary" href={`#/result/${encodeURIComponent(run.run_id)}`}>Zobrazit výsledek</a>
                )}
                {waitingCases.length > 0 && (
                  <a className="btn danger" href={`#/${caseRoute(waitingCases[0].case_id)}`}>
                    <UserFocus size={16} aria-hidden /> Rozhodnout eskalaci
                  </a>
                )}
              </div>
            </>
          )}
        </Panel>
      </div>

      {run && runDs && <AnalyticsPanel ds={runDs} run={run} events={s.events} title="Základní analytika aktuálního běhu" />}

      <div className="split">
        <Panel
          title={`Poslední běhy v relaci (${s.runs.length})`}
          actions={
            <a className="btn" href="#/history">
              <ClockCounterClockwise size={16} aria-hidden /> Celá historie
            </a>
          }
        >
          {recentRuns.length === 0 ? (
            <p className="empty">V této relaci zatím nebyl spuštěn žádný běh.</p>
          ) : (
            <ul className="rows">
              {recentRuns.map(r => (
                <li key={r.run_id}>
                  <p>
                    <span className="mono">{r.run_id}</span>{' '}
                    <Badge tone={r.status === 'FINISHED' ? 'ok' : r.status === 'FAILED' ? 'danger' : 'warn'}>{label('runStatus', r.status)}</Badge>{' '}
                    {label('mode', r.mode)}
                  </p>
                  <p className="small muted">
                    {r.started_at ? new Date(r.started_at).toLocaleString(t.common.locale) : '—'}
                    {r.dataset_name ? ` · ${r.dataset_name} (rev ${r.dataset_revision})` : ''}
                    {r.verdict ? ` · ${label('verdict', r.verdict)}` : ''}
                  </p>
                  <div className="actions">
                    {TERMINAL.includes(r.status) ? (
                      <a className="btn" href={`#/result/${encodeURIComponent(r.run_id)}`}>Výsledek</a>
                    ) : (
                      <a className="btn" href="#/planning">Monitoring</a>
                    )}
                    <a className="btn" href={`#/history/${encodeURIComponent(r.run_id)}`}>Historie a log</a>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        {s.caps?.mock ? (
          <Panel
            title="Demo providery, zdroje a správa relace"
            actions={
              <a className="btn" href="#/settings">
                <SlidersHorizontal size={16} aria-hidden /> Nastavení modelů
              </a>
            }
          >
            <Dl
              items={[
                ['Aktivní demo profily providerů', <span className="num">{enabledProviders}/{demoSettings.providers.length}</span>],
                ['Cloud / placená inference', `${demoSettings.allow_cloud_inference ? 'povoleno (demo)' : 'vypnuto'} / ${demoSettings.allow_paid_inference ? 'povoleno (demo)' : 'vypnuto'}`],
                ['Výchozí teplota rozhodování', <span className="mono">{demoSettings.decision_temperature}</span>],
                ['Skutečná spotřeba tokenů / náklady', val(null)],
              ]}
            />
            <p className="help">
              Historie běhů existuje pouze v paměti / <code>sessionStorage</code> této karty prohlížeče; po zavření karty se neuchovává.
            </p>
            <div className="actions">
              {!confirmReset ? (
                <button type="button" className="btn danger" disabled={active} onClick={() => setConfirmReset(true)}>
                  <Trash size={16} aria-hidden /> Resetovat demo data
                </button>
              ) : (
                <>
                  <span className="help">Vymaže pouze demo data této aplikace (<code>cfai.ui</code> a <code>cfai.mock</code>).</span>
                  <button type="button" className="btn danger" onClick={() => void doReset()}>Potvrdit reset demo dat</button>
                  <button type="button" className="btn" onClick={() => setConfirmReset(false)}>Zrušit</button>
                </>
              )}
            </div>
            {active && <p className="help">Během aktivního běhu nelze demo data resetovat. Nejprve běh zastavte nebo dokončete.</p>}
          </Panel>
        ) : (
          <Panel
            title="Postup práce v CampusFlow"
            actions={
              <a className="btn" href="#/settings">
                <SlidersHorizontal size={16} aria-hidden /> Nastavení modelů
              </a>
            }
          >
            <ol className="plain" style={{ display: 'grid', gap: 8 }}>
              <li><strong>1. Nahrajte dataset</strong> v části <a href="#/datasets">Datasety</a> (hotový ZIP nebo vlastní PDF sylaby).</li>
              <li><strong>2. Zkontrolujte místní model</strong> v části <a href="#/settings">Nastavení</a> (Ollama).</li>
              <li><strong>3. Spusťte plánování</strong> v části <a href="#/planning">Plánování</a> a prohlédněte výsledný rozvrh i export.</li>
            </ol>
            <div className="actions">
              <a className="btn primary" href={ds ? '#/planning' : '#/datasets'}>
                {ds ? 'Pokračovat na Plánování' : 'Nahrát dataset'} <ArrowRight size={16} aria-hidden />
              </a>
            </div>
          </Panel>
        )}
      </div>
    </div>
  );
}
