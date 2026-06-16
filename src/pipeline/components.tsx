// Shared presentational building blocks for the CI Pipeline dashboard.
//
// UX overhaul slice A2: these are now thin wrappers over the shared
// primitives in src/components/ui — public APIs and visual output are
// unchanged; only the rendering is delegated. New code should import from
// '../components/ui' directly; these wrappers exist so the existing pipeline
// views need zero churn until the migration slice.
import { ReactNode } from 'react';
import { StatusPill } from '../components/ui/StatusPill';
import { SectionCard as UISectionCard, StatCard as UIStatCard } from '../components/ui/Card';
import { EmptyState as UIEmptyState, ErrorState, Loading } from '../components/ui/State';
import { pipelineStatusTone } from '../components/ui/status';
import type { Tone } from '../components/ui/tokens';

// ── Status / priority badges ────────────────────────────────────────────────

export function StatusBadge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-slate-400 text-xs">—</span>;
  return (
    <StatusPill bordered tone={pipelineStatusTone(value)} label={value} className="tracking-tight" />
  );
}

export function Tag({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center px-2 py-0.5 rounded bg-slate-100 text-slate-600 text-[11px] font-medium">
      {children}
    </span>
  );
}

// ── Cards ───────────────────────────────────────────────────────────────────

/** Legacy color keys used by the pipeline views, mapped onto semantic tones.
 *  (The old TONE map was Record<string, string>, so any string was accepted —
 *  the alias rows cover the loose keys actually present in the views.) */
const LEGACY_TONE: Record<string, Tone> = {
  green: 'positive',
  amber: 'caution',
  red: 'negative',
  slate: 'neutral',
  blue: 'info',
  cyan: 'progress',
  violet: 'special',
  emerald: 'positive',
  sky: 'info',
  rose: 'negative',
};

export function StatCard({
  label, value, sub, icon, tone = 'slate',
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: string;
}) {
  return (
    <UIStatCard label={label} value={value} sub={sub ?? null} icon={icon} tone={LEGACY_TONE[tone] ?? 'neutral'} />
  );
}

export function SectionCard({
  title, subtitle, actions, children,
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <UISectionCard title={title} subtitle={subtitle} actions={actions}>
      {children}
    </UISectionCard>
  );
}

// ── States ──────────────────────────────────────────────────────────────────

export function Spinner({ label }: { label?: string }) {
  return <Loading label={label} />;
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return <UIEmptyState title={title} hint={hint} />;
}

export function ErrorBanner({ message }: { message: string }) {
  return <ErrorState message={message} />;
}

// ── Pagination ──────────────────────────────────────────────────────────────

export { Pagination } from '../components/ui/Table';

// ── Misc helpers ────────────────────────────────────────────────────────────

export function fmtDate(value: string | null | undefined): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString([], {
    month: 'short', day: 'numeric',
    hour: '2-digit', minute: '2-digit',
  });
}

export function fmtNumber(n: number | null | undefined): string {
  return (n ?? 0).toLocaleString();
}
