import { CheckCircle, Info, Warning, WarningOctagon } from '@phosphor-icons/react';
import { useEffect, useId, useState, type MouseEvent, type ReactNode } from 'react';
import type { DecisionSource } from '../api/types';
import { label, NA, t } from '../i18n';

export type Tone = 'neutral' | 'info' | 'ok' | 'warn' | 'danger';
export const ICON = { size: 14, weight: 'bold', 'aria-hidden': true } as const;

export function Badge({ tone = 'neutral', icon, children, title }: { tone?: Tone; icon?: ReactNode; children: ReactNode; title?: string }) {
  return (
    <span className={`badge ${tone}`} title={title}>
      {icon}
      {children}
    </span>
  );
}

const numberFormat = new Intl.NumberFormat(t.common.locale);
// A value the backend did not provide is never replaced by zero or an estimate.
export const val = (x: number | string | null | undefined): ReactNode =>
  x == null || x === '' ? <span className="na">{NA}</span> : typeof x === 'number' ? numberFormat.format(x) : x;

// `id` makes the panel a focus target: focus is moved to it after an action changes the page.
export function Panel({ title, actions, children, className = '', id, describedBy }: { title: string; actions?: ReactNode; children: ReactNode; className?: string; id?: string; describedBy?: string }) {
  const headingId = useId();
  return (
    <section className={`panel ${className}`} aria-labelledby={headingId} aria-describedby={describedBy} id={id} tabIndex={id ? -1 : undefined}>
      <header className="panel-head">
        <h2 id={headingId}>{title}</h2>
        {actions}
      </header>
      {children}
    </section>
  );
}

const NOTICE_ICON = { info: Info, ok: CheckCircle, warn: Warning, danger: WarningOctagon };
export function Notice({ tone = 'info', children }: { tone?: 'info' | 'ok' | 'warn' | 'danger'; children: ReactNode }) {
  const I = NOTICE_ICON[tone];
  return (
    <div className={`notice ${tone}`} role={tone === 'danger' ? 'alert' : 'status'}>
      <I size={18} weight="bold" aria-hidden />
      <div>{children}</div>
    </div>
  );
}

// Origin of a decision. Neither a fallback nor the mock is ever shown as an LLM action.
export function SourceBadge({ source }: { source: DecisionSource | null }) {
  const tone: Tone = source === 'FALLBACK' || source === 'FORCED' ? 'warn' : source === 'LLM' ? 'info' : 'neutral';
  return <Badge tone={tone}>{source ? label('source', source) : t.common.sourceUnavailable}</Badge>;
}

export function Dl({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="dl">
      {items.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

// A horizontally scrolling table must be reachable and scrollable from the keyboard.
export function TableScroll({ children }: { children: ReactNode }) {
  return <div className="table-scroll" tabIndex={0} role="group" aria-label={t.common.tableScroll}>{children}</div>;
}

// A control that removes itself hands focus to the nearest focusable region around it, so focus is not lost.
export const keepFocus = (el: HTMLElement) => el.parentElement?.closest<HTMLElement>('[tabindex]')?.focus({ preventScroll: true });

// Long lists are rendered in pages (spec §11). Resets page limit when resetKey changes (M04).
export function usePaged<T>(items: T[], size = 100, resetKey?: string): [T[], ReactNode] {
  const [limit, setLimit] = useState(size);
  useEffect(() => {
    setLimit(size);
  }, [resetKey, size]);
  const rest = items.length - limit;
  const more = (e: MouseEvent<HTMLElement>) => {
    if (rest <= size) keepFocus(e.currentTarget); // the button is about to disappear
    setLimit(limit + size);
  };
  return [items.slice(0, limit), rest > 0 ? <button type="button" className="btn" onClick={more}>{t.common.showMore(rest)}</button> : null];
}

// English internal names stay available to developers (spec §11) without crowding the Czech text.
export function Dev({ items }: { items: [string, ReactNode][] }) {
  return (
    <details className="dev">
      <summary>{t.common.devNames}</summary>
      <Dl items={items} />
    </details>
  );
}

export const DOWNLOAD_REVOKE_DELAY_MS = 1000;

export function inferMimeType(name: string, explicit?: string): string {
  if (explicit) return explicit;
  if (name.toLocaleLowerCase().endsWith('.csv')) return 'text/csv;charset=utf-8';
  if (name.toLocaleLowerCase().endsWith('.json')) return 'application/json;charset=utf-8';
  return 'text/plain;charset=utf-8';
}

export function download(name: string, content: string, mimeType?: string): ReturnType<typeof setTimeout> {
  const type = inferMimeType(name, mimeType);
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = Object.assign(document.createElement('a'), { href: url, download: name });
  link.click();
  // Deferred revocation prevents Safari/WebKit from cancelling downloads before the stream starts (M03).
  return setTimeout(() => URL.revokeObjectURL(url), DOWNLOAD_REVOKE_DELAY_MS);
}
