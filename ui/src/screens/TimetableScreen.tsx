// Standalone Timetable screen (M04, M08).
// Uses the single shared Schedule component with explicit source selection (existing_schedule,
// live committed board, or finished result run) plus ProposalDrawer and AssistantDrawer.
import { ArrowRight, Sparkle } from '@phosphor-icons/react';
import { useEffect, useState } from 'react';
import { caseRoute } from '../App';
import { api } from '../api';
import { TERMINAL, type Assignment, type ConflictCase, type Dataset, type Id, type Proposal, type RunResult } from '../api/types';
import { AssistantDrawer } from '../components/AssistantDrawer';
import { ProposalDrawer } from '../components/ProposalDrawer';
import { Schedule } from '../components/Schedule';
import { Badge, Dl, Notice, Panel } from '../components/ui';
import { label, t } from '../i18n';
import { errorText, useStore } from '../store';

type SourceKind = 'active' | 'existing' | 'result';

interface Props {
  initialSource?: string;
  initialRunId?: Id;
}

export function TimetableScreen({ initialSource, initialRunId }: Props) {
  const s = useStore();
  const doneRuns = s.runs.filter(r => TERMINAL.includes(r.status));
  const [source, setSource] = useState<SourceKind>(() => {
    if (initialSource === 'result' && initialRunId) return 'result';
    if (initialSource === 'existing') return 'existing';
    if (s.run && s.runDataset) return 'active';
    if (doneRuns.length > 0) return 'result';
    return 'existing';
  });
  const [selectedRunId, setSelectedRunId] = useState<Id>(
    initialRunId ?? doneRuns[doneRuns.length - 1]?.run_id ?? '',
  );
  const [loadedResult, setLoadedResult] = useState<{ res: RunResult; ds: Dataset } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [proposalEventId, setProposalEventId] = useState<Id | null>(null);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [assistantEventId, setAssistantEventId] = useState<Id | null>(null);

  // Sync deep-link props when navigating from ResultScreen / HistoryScreen.
  useEffect(() => {
    if (initialSource === 'result' && initialRunId) {
      setSource('result');
      setSelectedRunId(initialRunId);
    } else if (initialSource === 'existing') {
      setSource('existing');
    } else if (initialSource === 'active') {
      setSource('active');
    }
  }, [initialSource, initialRunId]);

  // Clear open drawers when source or run changes so stale event details never leak across contexts (M04.1).
  useEffect(() => {
    setProposalEventId(null);
    setAssistantOpen(false);
    setAssistantEventId(null);
  }, [source, selectedRunId, s.runId, s.dataset?.snapshot_id]);

  // Load finished run result when source === 'result'.
  useEffect(() => {
    if (source !== 'result') {
      setLoadedResult(null);
      setError(null);
      setLoading(false);
      return;
    }
    const targetId = selectedRunId || doneRuns[doneRuns.length - 1]?.run_id;
    if (!targetId) {
      setLoadedResult(null);
      setError(null);
      setLoading(false);
      return;
    }
    let live = true;
    setLoading(true);
    setError(null);
    (async () => {
      const res = await api.getResult(targetId);
      const ds = await api.getDataset(res.run.snapshot_id);
      if (live) {
        setLoadedResult({ res, ds });
        setLoading(false);
      }
    })().catch(e => {
      if (live) {
        setLoadedResult(null);
        setError(errorText(e));
        setLoading(false);
      }
    });
    return () => {
      live = false;
    };
  }, [source, selectedRunId, doneRuns.length]);

  let viewDs: Dataset | null = null;
  let viewBoard: Record<Id, Assignment> = {};
  let viewProposals: Proposal[] = [];
  let viewRef: Record<Id, Assignment> | null = null;
  let viewConflicts: ConflictCase[] = [];
  let viewRunId: Id | null = null;
  let viewRevision = 0;
  let sourceSummary = '';
  let scheduleKey = 'empty';

  if (source === 'active' && s.run && s.runDataset) {
    viewDs = s.runDataset;
    viewBoard = s.run.board;
    viewProposals = s.run.proposals;
    viewRef = s.run.reference;
    viewConflicts = s.run.conflicts;
    viewRunId = s.run.run_id;
    viewRevision = s.run.board_revision;
    sourceSummary = `Aktivní běh ${s.run.run_id} (${label('runStatus', s.run.status)}, potvrzená revize ${s.run.board_revision}; návrhy agentů jsou odděleny)`;
    scheduleKey = `active:${s.run.run_id}:${s.runDataset.snapshot_id}`;
  } else if (source === 'existing' && s.dataset?.existing_schedule) {
    viewDs = s.dataset;
    viewBoard = Object.fromEntries(s.dataset.existing_schedule.assignments.map(a => [a.event_id, a]));
    sourceSummary = `Existující rozvrh ze vstupního datasetu ${s.dataset.name} (revize ${s.dataset.revision}, jen pro čtení)`;
    scheduleKey = `existing:${s.dataset.snapshot_id}`;
  } else if (source === 'result' && loadedResult) {
    viewDs = loadedResult.ds;
    viewBoard = loadedResult.res.run.board;
    viewRef = loadedResult.res.run.reference;
    viewConflicts = loadedResult.res.validation.hard_violations.map((x, i) => ({
      case_id: `v${i}`,
      type: x.type,
      rule: x.rule,
      status: 'OPEN',
      escalated: false,
      event_ids: x.event_ids,
      affected_count: null,
      last_failure: null,
      attempts: null,
    }));
    viewRunId = loadedResult.res.run.run_id;
    viewRevision = loadedResult.res.run.board_revision;
    sourceSummary = `Výsledek běhu ${loadedResult.res.run.run_id} (${label('verdict', loadedResult.res.verdict)}, revize ${loadedResult.res.run.board_revision})`;
    scheduleKey = `result:${loadedResult.res.run.run_id}:${loadedResult.ds.snapshot_id}`;
  }

  return (
    <div className="page">
      <div className="panel-head">
        <h1>{t.app.nav.timetable}</h1>
        <div className="actions">
          {s.caps?.mock && <Badge tone="warn">{t.app.mockBadge}</Badge>}
          {viewDs && s.caps?.mock && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                setAssistantEventId(null);
                setAssistantOpen(true);
              }}
            >
              <Sparkle size={16} aria-hidden /> Asistent rozvrhu (MOCK)
            </button>
          )}
        </div>
      </div>

      <Panel title="Zdroj zobrazeného rozvrhu">
        <div className="toolbar">
          <div className="field">
            <label htmlFor="tt-source">Zdroj</label>
            <select id="tt-source" value={source} onChange={e => setSource(e.target.value as SourceKind)}>
              <option value="active" disabled={!s.run || !s.runDataset}>
                Aktivní / sledovaný běh {!s.run ? '(žádný)' : `(${s.run.run_id})`}
              </option>
              <option value="result" disabled={doneRuns.length === 0}>
                Dokončený výsledek {doneRuns.length === 0 ? '(žádný)' : `(${doneRuns.length})`}
              </option>
              <option value="existing" disabled={!s.dataset?.existing_schedule}>
                Existující rozvrh z datasetu {!s.dataset?.existing_schedule ? '(nedostupný)' : ''}
              </option>
            </select>
          </div>
          {source === 'result' && doneRuns.length > 0 && (
            <div className="field grow">
              <label htmlFor="tt-run">Vybraný dokončený běh</label>
              <select
                id="tt-run"
                value={selectedRunId || doneRuns[doneRuns.length - 1]?.run_id || ''}
                onChange={e => setSelectedRunId(e.target.value)}
              >
                {doneRuns.map(r => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} — {label('mode', r.mode)}, {label('runStatus', r.status)}
                    {r.verdict ? ` (${label('verdict', r.verdict)})` : ''}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {viewDs && (
          <Dl
            items={[
              ['Zdroj', sourceSummary],
              ['Dataset / revize', `${viewDs.name}, revize ${viewDs.revision}`],
              ['Snímek dat', <span className="mono">{viewDs.snapshot_id}</span>],
              ['Běh', viewRunId ? <span className="mono">{viewRunId}</span> : 'Bez běhu (náhled vstupu)'],
            ]}
          />
        )}
      </Panel>

      {loading && <div className="skeleton" role="status" aria-label="Načítání rozvrhu…" />}
      {error && <Notice tone="danger">Nepodařilo se načíst zvolený rozvrh: {error}</Notice>}

      {!loading && !error && !viewDs && (
        <Panel title="Žádný rozvrh k zobrazení">
          <p className="empty">
            Pro vybraný zdroj není k dispozici rozvrh. Načtěte dataset (případně s existujícím rozvrhem) nebo spusťte plánovací běh.
          </p>
          <div className="actions">
            <a className="btn primary" href="#/datasets">
              Importovat / načíst dataset <ArrowRight size={16} aria-hidden />
            </a>
            <a className="btn" href="#/planning">Přejít na Plánování</a>
          </div>
        </Panel>
      )}

      {viewDs && (
        <>
          <ProposalDrawer
            open={!!proposalEventId}
            onClose={() => setProposalEventId(null)}
            ds={viewDs}
            runId={viewRunId}
            boardRevision={viewRevision}
            board={viewBoard}
            eventId={proposalEventId}
          />
          <AssistantDrawer
            open={assistantOpen}
            onClose={() => setAssistantOpen(false)}
            ds={viewDs}
            runId={viewRunId}
            boardRevision={viewRevision}
            contextEventId={assistantEventId}
          />
          <Panel title="Týdenní rozvrh">
            <Schedule
              key={scheduleKey}
              ds={viewDs}
              board={viewBoard}
              proposals={viewProposals}
              reference={viewRef}
              conflicts={viewConflicts}
              caseHref={source === 'active' ? id => `#/${caseRoute(id)}` : undefined}
              onProposeMove={s.caps?.mock ? evId => setProposalEventId(evId) : undefined}
              onOpenAssistant={s.caps?.mock ? evId => {
                setAssistantEventId(evId);
                setAssistantOpen(true);
              } : undefined}
            />
          </Panel>
        </>
      )}
    </div>
  );
}
