import { Flask, UserFocus, WifiHigh, WifiSlash } from '@phosphor-icons/react';
import { useEffect, useRef, useState } from 'react';
import { Badge, ICON } from './components/ui';
import { CaseScreen } from './screens/CaseScreen';
import { ConfigScreen } from './screens/ConfigScreen';
import { ImportScreen } from './screens/ImportScreen';
import { MonitorScreen } from './screens/MonitorScreen';
import { ResultScreen } from './screens/ResultScreen';
import { t } from './i18n';
import { isActive, useStore } from './store';

const NAV: [string, string][] = [['datasets', t.app.nav.datasets], ['planning', t.app.nav.planning], ['result', t.app.nav.result]];
export const go = (route: string) => (location.hash = `#/${route}`);
export const caseRoute = (case_id: string) => `planning/case/${encodeURIComponent(case_id)}`;

function useRoute() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const f = () => setHash(location.hash);
    window.addEventListener('hashchange', f);
    return () => window.removeEventListener('hashchange', f);
  }, []);
  return (hash.replace(/^#\/?/, '') || 'datasets').split('/').map(decodeURIComponent);
}

export function App() {
  const s = useStore();
  const [page, sub, id] = useRoute();
  // Only an active run can still take a decision; a finished one keeps its cases for the record.
  const waiting = isActive(s.run) ? s.run!.conflicts.filter(c => c.status === 'WAITING_FOR_HUMAN') : [];
  const onCase = page === 'planning' && sub === 'case' && !!id && !!s.run;
  const title = onCase ? `${t.caseDetail.title} ${id}` : NAV.find(n => n[0] === page)?.[1] ?? t.app.nav.datasets;
  useEffect(() => {
    document.title = `${title} - ${t.app.name}`;
  }, [title]);

  // A new screen starts at the top with focus on the content, so keyboard and screen reader users follow the change.
  const view = `${page}/${onCase ? id : ''}/${page === 'planning' && s.run ? 'run' : ''}`;
  const shown = useRef(false);
  const toContent = () => document.getElementById('main')?.focus({ preventScroll: true });
  useEffect(() => {
    if (!s.ready) return;
    if (shown.current) (window.scrollTo(0, 0), toContent());
    shown.current = true;
  }, [view, s.ready]);

  return (
    <>
      {/* The hash is the route, so the skip link moves focus itself instead of navigating to #main. */}
      <a className="skip" href="#main" onClick={e => (e.preventDefault(), toContent())}>{t.app.skipToContent}</a>
      <header className="topbar">
        <span className="brand" translate="no">{t.app.name}</span>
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
          {s.connection === 'stale' ? (
            <Badge tone="danger" icon={<WifiSlash {...ICON} />}>{t.app.connectionLost}</Badge>
          ) : (
            s.run && <Badge icon={<WifiHigh {...ICON} />}>{t.app.connectionActive}</Badge>
          )}
          {s.caps?.mock && (
            <Badge tone="warn" icon={<Flask {...ICON} />} title={t.app.mockBadgeTitle}>{t.app.mockBadge}</Badge>
          )}
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        {!s.ready ? (
          <div className="skeleton" role="status" aria-label={t.app.loading} />
        ) : page === 'result' ? (
          <ResultScreen />
        ) : page === 'planning' ? (
          s.run && s.runDataset ? (
            sub === 'case' && id ? <CaseScreen caseId={id} /> : <MonitorScreen />
          ) : (
            <ConfigScreen />
          )
        ) : (
          <ImportScreen />
        )}
      </main>
    </>
  );
}
