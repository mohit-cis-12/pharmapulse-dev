// Async-state primitives (UX overhaul slice A2): Loading, Skeleton,
// SkeletonStages, EmptyState, ErrorState — the one rendering of the app's
// 3+ duplicated loading/empty/error idioms.
import type { ReactNode } from 'react';
import { AlertTriangle, Check, Inbox, Loader2 } from 'lucide-react';

/** Centered spinner. `inline` renders the compact row variant for tight
 *  spots (drawers, table footers); default is the full-block variant. */
export function Loading({
  label, inline, className = '',
}: { label?: string; inline?: boolean; className?: string }) {
  if (inline) {
    return (
      <div role="status" aria-live="polite" className={`flex items-center justify-center gap-2 py-16 text-body text-text-muted ${className}`}>
        <Loader2 aria-hidden="true" className="w-4 h-4 animate-spin shrink-0" />
        {label ?? <span className="sr-only">Loading</span>}
      </div>
    );
  }
  return (
    <div role="status" aria-live="polite" className={`flex flex-col items-center justify-center py-16 gap-3 text-text-muted ${className}`}>
      <Loader2 aria-hidden="true" className="w-7 h-7 animate-spin" />
      {label ? <p className="text-body">{label}</p> : <span className="sr-only">Loading</span>}
    </div>
  );
}

/** Pulsing placeholder lines while content loads. */
export function Skeleton({ lines = 3, className = '' }: { lines?: number; className?: string }) {
  return (
    <div role="status" aria-live="polite" className={`animate-pulse flex flex-col gap-2.5 ${className}`}>
      {Array.from({ length: lines }, (_, i) => (
        <div
          key={i}
          className={`h-3.5 rounded bg-surface-raised border border-border-subtle/60 ${i === lines - 1 && lines > 1 ? 'w-2/3' : 'w-full'}`}
        />
      ))}
      <span className="sr-only">Loading</span>
    </div>
  );
}

/** Labeled generation stages (for long AI builds — upcoming slice D4).
 *  Stages before `active` render as done, `active` spins, the rest wait. */
export function SkeletonStages({
  stages, active, className = '',
}: { stages: string[]; active: number; className?: string }) {
  return (
    <div role="status" aria-live="polite" className={`flex flex-col gap-3 py-4 ${className}`}>
      {stages.map((stage, i) => {
        const state = i < active ? 'done' : i === active ? 'active' : 'pending';
        return (
          <div key={stage} aria-current={state === 'active' ? 'step' : undefined} className="flex items-center gap-2.5">
            {state === 'done' && <Check aria-hidden="true" className="w-4 h-4 text-emerald-500 shrink-0" />}
            {state === 'active' && <Loader2 aria-hidden="true" className="w-4 h-4 animate-spin text-brand shrink-0" />}
            {state === 'pending' && <span aria-hidden="true" className="w-4 h-4 flex items-center justify-center shrink-0"><span className="w-1.5 h-1.5 rounded-full bg-border-subtle" /></span>}
            <span className={`text-body ${state === 'active' ? 'font-semibold text-text-primary' : state === 'done' ? 'text-text-secondary' : 'text-text-muted'}`}>
              {stage}
            </span>
            {state === 'active' && <span aria-hidden="true" className="flex-1 max-w-32 h-1.5 rounded bg-surface-raised animate-pulse" />}
          </div>
        );
      })}
    </div>
  );
}

/** Friendly empty placeholder (ported from pipeline/components.tsx, plus
 *  optional icon override and call-to-action slot). */
export function EmptyState({
  icon, title, hint, action,
}: { icon?: ReactNode; title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 px-8 text-center">
      <div aria-hidden="true" className="w-14 h-14 bg-surface-raised border border-border-subtle rounded-full flex items-center justify-center mb-4 text-text-muted">
        {icon ?? <Inbox className="w-7 h-7" />}
      </div>
      <p className="text-body font-semibold text-text-secondary">{title}</p>
      {hint && <p className="text-meta text-text-muted mt-1 max-w-sm">{hint}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Error banner (ported from pipeline ErrorBanner) with an optional retry. */
export function ErrorState({
  message, retry, className = '',
}: { message: string; retry?: () => void; className?: string }) {
  return (
    <div
      role="alert"
      className={`flex items-start gap-3 p-4 rounded-lg border bg-rose-50 border-rose-200 text-rose-700 dark:bg-rose-950/50 dark:border-rose-900 dark:text-rose-300 ${className}`}
    >
      <AlertTriangle aria-hidden="true" className="w-5 h-5 shrink-0 mt-0.5" />
      <p className="text-body flex-1">{message}</p>
      {retry && (
        <button
          type="button"
          onClick={retry}
          className="shrink-0 px-2.5 py-1 text-meta font-semibold rounded-lg border border-rose-300 hover:bg-rose-100 dark:border-rose-800 dark:hover:bg-rose-900/50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-300"
        >
          Retry
        </button>
      )}
    </div>
  );
}
