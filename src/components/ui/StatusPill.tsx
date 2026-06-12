// Status pill + kicker badge primitives (UX overhaul slice A2) — the single
// rendering of the app's 8+ duplicated badge systems. Colors come exclusively
// from the Tone maps in tokens.ts; resolve domain values through status.ts.
import type { ReactNode } from 'react';
import { TONE_DOT, TONE_PILL, type Tone } from './tokens';

/** Border tint per tone — only used by the `bordered` pill variant (the
 *  legacy pipeline StatusBadge look). */
const TONE_BORDER: Record<Tone, string> = {
  positive: 'border-emerald-200 dark:border-emerald-900',
  info: 'border-blue-200 dark:border-blue-900',
  progress: 'border-cyan-200 dark:border-cyan-900',
  caution: 'border-amber-200 dark:border-amber-900',
  negative: 'border-rose-200 dark:border-rose-900',
  neutral: 'border-slate-200 dark:border-slate-700',
  special: 'border-violet-200 dark:border-violet-900',
};

export function StatusPill({
  tone, label, dot, bordered, title, className = '',
}: {
  tone: Tone;
  /** Raw value — underscores are auto-replaced with spaces for display. */
  label: string;
  /** Dense-table variant: a colored dot + plain text instead of a full pill. */
  dot?: boolean;
  /** Adds the tone-matched border (legacy pipeline StatusBadge look). */
  bordered?: boolean;
  /** Plain browser tooltip. */
  title?: string;
  className?: string;
}) {
  const text = label.replace(/_/g, ' ');
  if (dot) {
    return (
      <span title={title} className={`inline-flex items-center gap-1.5 text-meta font-medium text-text-secondary ${className}`}>
        <span aria-hidden="true" className={`w-2 h-2 rounded-full shrink-0 ${TONE_DOT[tone]}`} />
        {text}
      </span>
    );
  }
  return (
    <span
      title={title}
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-meta font-semibold ${TONE_PILL[tone]} ${bordered ? `border ${TONE_BORDER[tone]}` : ''} ${className}`}
    >
      {text}
    </span>
  );
}

/** Square-ish kicker badge for emphasis labels like “HIGH IMPACT”. */
export function Badge({
  tone, children, title, className = '',
}: {
  tone: Tone;
  children: ReactNode;
  title?: string;
  className?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-micro font-bold uppercase tracking-wider ${TONE_PILL[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
