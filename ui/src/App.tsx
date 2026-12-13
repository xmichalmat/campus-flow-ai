import { hasLocalToken, setLocalToken } from './api/http';
import { ArrowsClockwise, Flask, Moon, Sun, UserFocus, WifiHigh, WifiSlash } from '@phosphor-icons/react';
import { useEffect, useRef, useState } from 'react';
import { Badge, ICON, Notice } from './components/ui';
import { t } from './i18n';
import { CaseScreen } from './screens/CaseScreen';
import { ConfigScreen } from './screens/ConfigScreen';
import { DashboardScreen } from './screens/DashboardScreen';
import { DatasetEditorScreen } from './screens/DatasetEditorScreen';
import { HistoryScreen } from './screens/HistoryScreen';
import { ImportScreen } from './screens/ImportScreen';
import { MonitorScreen } from './screens/MonitorScreen';
import { ResultScreen } from './screens/ResultScreen';
import { SettingsScreen } from './screens/SettingsScreen';
import { TimetableScreen } from './screens/TimetableScreen';
import { dismissWarnings, isActive, manualReconnect, retryInit, useStore } from './store';
import { applyThemeMode, loadThemeMode, type ThemeMode } from './theme';
import { parseHashRoute, safeDecodeSegment } from './utils/route';

export { parseHashRoute, safeDecodeSegment };

const NAV: [string, string][] = [
  ['datasets', t.app.nav.datasets],
  ['settings', t.app.nav.settings],
  ['planning', t.app.nav.planning],
  ['timetable', t.app.nav.timetable],
  ['result', t.app.nav.result],
  ['history', t.app.nav.history],
  ['dashboard', t.app.nav.dashboard],
];

const KNOWN_PAGES = new Set(NAV.map(n => n[0]));

export const go = (route: string) => (location.hash = `#/${route}`);
export const caseRoute = (case_id: string) => `planning/case/${encodeURIComponent(case_id)}`;

function useRoute() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const f = () => setHash(location.hash);
    window.addEventListener('hashchange', f);
    return () => window.removeEventListener('hashchange', f);
  }, []);
  return parseHashRoute(hash);
}

export function App() {
  const s = useStore();
  const [page, sub, id] = useRoute();
  const [tokenError, setTokenError] = useState<string | null>(null);
  const [themeMode, setThemeMode] = useState<ThemeMode>(() => loadThemeMode());

  useEffect(() => {
    applyThemeMode(themeMode);
    if (themeMode !== 'system' || typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => applyThemeMode('system');
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, [themeMode]);

  const waiting = isActive(s.run) ? s.run!.conflicts.filter(c => c.status === 'WAITING_FOR_HUMAN') : [];
  const onCase = page === 'planning' && sub === 'case' && !!id && !!s.run;
  const title = onCase
    ? `${t.caseDetail.title} ${id}`
    : NAV.find(n => n[0] === page)?.[1] ?? t.app.unknownRouteTitle;

  useEffect(() => {
    document.title = `${title} - ${t.app.name}`;
  }, [title]);

  const view = `${page}/${sub ?? ''}/${onCase ? id : ''}/${page === 'planning' && s.run ? 'run' : ''}`;
  const shown = useRef(false);
  const toContent = () => document.getElementById('main')?.focus({ preventScroll: true });
  useEffect(() => {
    if (!s.ready) return;
    if (shown.current) {
      window.scrollTo(0, 0);
      toContent();
    }
    shown.current = true;
  }, [view, s.ready]);

  const renderMain = () => {
    if (s.bootStatus === 'error') {
      const needsAuth = !hasLocalToken() || (s.bootError ?? '').includes('AUTHENTICATION_REQUIRED');
      return (
        <div className="page">
          <section className="panel" role="alert">
            <h1>{needsAuth ? 'Přihlášení do CampusFlow' : t.app.bootErrorTitle}</h1>
            {!needsAuth && <Notice tone="danger">{s.bootError ?? 'Neznámá chyba při spuštění.'}</Notice>}
            {needsAuth && <Notice tone="info">Pro přístup k lokální aplikaci vyberte přístupový soubor vygenerovaný při spuštění serveru.</Notice>}
            <div className="field">
              <label htmlFor="local-token">Místní přístupový soubor (<code>decision_maker.token</code>)</label>
              <input id="local-token" type="file" accept=".token" onChange={async event => {
                const input = event.currentTarget;
                const file = input.files?.[0];
                input.value = '';
                if (!file) return;
                try {
                  if (file.size > 256) throw new Error('Zvolte soubor z místního adresáře stavu aplikace.');
                  const value = (await file.text()).trim();
                  if (!/^[A-Za-z0-9_-]{43,128}$/.test(value)) throw new Error('Soubor neobsahuje platný místní token.');
                  setLocalToken(value);
                  setTokenError(null);
                  void retryInit();
                } catch (error) {
                  setTokenError(error instanceof Error ? error.message : 'Soubor nelze otevřít.');
                }
              }} />
              <p className="help">Soubor <code>decision_maker.token</code> umožňuje import datasetů, nastavení modelů, plánování i rozhodování o konfliktech. Obsah tokenu se nezobrazuje.</p>
              {tokenError && <Notice tone="danger">{tokenError}</Notice>}
            </div>
            <div className="actions">
              <button type="button" className="btn primary" disabled={!hasLocalToken()} onClick={() => void retryInit()}>
                <ArrowsClockwise size={16} aria-hidden /> {needsAuth ? 'Přihlásit se' : t.app.bootRetry}
              </button>
            </div>
          </section>
        </div>
      );
    }
    if (!s.ready) {
      return <div className="skeleton" role="status" aria-label={t.app.loading} />;
    }
    if (!KNOWN_PAGES.has(page)) {
      return (
        <div className="page">
          <section className="panel">
            <h1>{t.app.unknownRouteTitle}</h1>
            <p>{t.app.unknownRouteText(page)}</p>
            <div className="actions">
              <a className="btn primary" href="#/dashboard">{t.app.backToDashboard}</a>
              <a className="btn" href="#/datasets">{t.app.nav.datasets}</a>
            </div>
          </section>
        </div>
      );
    }
    switch (page) {
      case 'dashboard':
        return <DashboardScreen />;
      case 'datasets':
        return sub === 'edit' && id ? <DatasetEditorScreen key={id} snapshotId={id} /> : <ImportScreen />;
      case 'timetable':
        return <TimetableScreen initialSource={sub} initialRunId={id} />;
      case 'result':
        return <ResultScreen initialRunId={sub} />;
      case 'history':
        return <HistoryScreen initialRunId={sub} />;
      case 'settings':
        return <SettingsScreen />;
      case 'planning':
        if (s.run && s.runDataset) {
          return sub === 'case' && id ? <CaseScreen key={`${s.run.run_id}:${id}`} caseId={id} /> : <MonitorScreen />;
        }
        if (sub === 'case' && id) {
          return (
            <div className="page">
              <Notice tone="warn">
                Případ <span className="mono">{id}</span> nelze zobrazit bez aktivního nebo načteného běhu. Otevřete běh v Historii nebo spusťte plánování.
              </Notice>
              <div className="actions">
                <a className="btn primary" href="#/planning">Přejít na Plánování</a>
                <a className="btn" href="#/history">Otevřít Historii</a>
              </div>
            </div>
          );
        }
        return <ConfigScreen />;
      default:
        return <DashboardScreen />;
    }
  };

  return (
    <>
      <a className="skip" href="#main" onClick={e => (e.preventDefault(), toContent())}>{t.app.skipToContent}</a>
      <header className="topbar">
        <a className="brand" href="#/dashboard" translate="no">{t.app.name}</a>
        <nav aria-label={t.app.mainNav}>
          {NAV.map(([route, text]) => (
            <a key={route} href={`#/${route}`} aria-current={page === route ? 'page' : undefined}>{text}</a>
          ))}
        </nav>
        <div className="topbar-status" aria-live="polite">
          {waiting.length > 0 && (
            <a className="btn danger" href={waiting.length === 1 ? `#/${caseRoute(waiting[0].case_id)}` : '#/planning'}>
              <UserFocus size={16} weight="bold" aria-hidden />
              {waiting.length === 1 ? t.app.caseWaiting : t.app.casesWaiting(waiting.length)}
            </a>
          )}
          {s.connection === 'reconnecting' ? (
            <Badge tone="warn" icon={<ArrowsClockwise {...ICON} />}>
              {t.app.connectionReconnecting(s.reconnectAttempt, s.reconnectMax)}
            </Badge>
          ) : s.connection === 'stale' ? (
            <>
              <Badge tone="danger" icon={<WifiSlash {...ICON} />}>{t.app.connectionLost}</Badge>
              {s.runId && (
                <button type="button" className="btn" onClick={() => void manualReconnect()}>
                  <ArrowsClockwise size={14} aria-hidden /> {t.app.reconnectAction}
                </button>
              )}
            </>
          ) : (
            s.run && <Badge icon={<WifiHigh {...ICON} />}>{t.app.connectionActive}</Badge>
          )}
          {s.caps?.mock && (
            <Badge tone="warn" icon={<Flask {...ICON} />} title={t.app.mockBadgeTitle}>{t.app.mockBadge}</Badge>
          )}
          <label className="theme-control" aria-label={t.app.themeLabel}>
            {themeMode === 'dark' ? <Moon size={14} aria-hidden /> : <Sun size={14} aria-hidden />}
            <select
              className="theme-select"
              aria-label={t.app.themeLabel}
              value={themeMode}
              onChange={e => setThemeMode(e.target.value as ThemeMode)}
            >
              <option value="light">{t.app.themeModes.light}</option>
              <option value="dark">{t.app.themeModes.dark}</option>
              <option value="system">{t.app.themeModes.system}</option>
            </select>
          </label>
        </div>
      </header>

      {(s.persistenceWarning || s.cryptoWarning) && (
        <div className="global-warnings">
          {s.persistenceWarning && (
            <Notice tone="warn">
              {s.persistenceWarning}{' '}
              <button type="button" className="btn" onClick={dismissWarnings}>{t.app.dismiss}</button>
            </Notice>
          )}
          {s.cryptoWarning && <Notice tone="warn">{s.cryptoWarning}</Notice>}
        </div>
      )}

      <main id="main" tabIndex={-1}>
        {renderMain()}
      </main>
    </>
  );
}
