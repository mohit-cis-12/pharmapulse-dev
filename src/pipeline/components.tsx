// Shared presentational building blocks for the CI Pipeline dashboard.
import { ReactNode } from 'react';
import { AlertTriangle, Inbox, Loader2 } from 'lucide-react';

// ── Status / priority colour maps ───────────────────────────────────────────

const TONE: Record<string, string> = {
  // generic tones
  green: 'bg-emerald-100 text-emerald-700 border-emerald-200',
  amber: 'bg-amber-100 text-amber-700 border-amber-200',
  red: 'bg-red-100 text-red-700 border-red-200',
  slate: 'bg-slate-100 text-slate-600 border-slate-200',
  blue: 'bg-sky-100 text-sky-700 border-sky-200',
  cyan: 'bg-cyan-100 text-cyan-700 border-cyan-200',
  violet: 'bg-violet-100 text-violet-700 border-violet-200',
};

const STATUS_TONE: Record<string, keyof typeof TONE> = {
  // source status
  active: 'green', paused: 'slate', degraded: 'amber', failed: 'red',
  // article status
  new: 'blue', processing: 'cyan', processed: 'green',
  duplicate: 'slate', filtered_out: 'slate',
  // alert status
  pending_review: 'amber', approved: 'green', rejected: 'red', sent: 'cyan',
  // priority
  high: 'red', medium: 'amber', low: 'slate', ignore: 'slate',
  // crawl run status
  running: 'cyan', success: 'green', partial: 'amber',
  // health
  connected: 'green',
};

export function StatusBadge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-slate-400 text-xs">—</span>;
  const tone = STATUS_TONE[value] ?? 'slate';
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full border text-[11px] font-semibold tracking-tight ${TONE[tone]}`}
    >
      {value.replace(/_/g, ' ')}
    </span>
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

export function StatCard({
  label, value, sub, icon, tone = 'slate',
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: keyof typeof TONE;
}) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm">
      <div className="flex items-start justify-between">
        <p className="text-[11px] uppercase tracking-wider text-slate-400 font-bold">
          {label}
        </p>
        {icon && (
          <span className={`p-1.5 rounded-lg ${TONE[tone]}`}>{icon}</span>
        )}
      </div>
      <p className="text-3xl font-bold text-slate-800 mt-2 tracking-tight tabular-nums">
        {value}
      </p>
      {sub && <p className="text-xs text-slate-400 mt-1">{sub}</p>}
    </div>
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
    <section className="bg-white border border-slate-200 rounded-xl shadow-sm overflow-hidden">
      <div className="px-6 py-4 border-b border-slate-100 bg-slate-50/70 flex justify-between items-center gap-4">
        <div className="min-w-0">
          <h3 className="text-base font-bold text-slate-800 tracking-tight">{title}</h3>
          {subtitle && <p className="text-xs text-slate-400 mt-0.5">{subtitle}</p>}
        </div>
        {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

// ── States ──────────────────────────────────────────────────────────────────

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-slate-400 gap-3">
      <Loader2 className="w-7 h-7 animate-spin" />
      {label && <p className="text-sm">{label}</p>}
    </div>
  );
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 px-8 text-center">
      <div className="w-14 h-14 bg-slate-50 border border-slate-100 rounded-full flex items-center justify-center mb-4">
        <Inbox className="w-7 h-7 text-slate-300" />
      </div>
      <p className="text-sm font-semibold text-slate-600">{title}</p>
      {hint && <p className="text-xs text-slate-400 mt-1 max-w-sm">{hint}</p>}
    </div>
  );
}

export function ErrorBanner({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-3 p-4 bg-red-50 border border-red-200 rounded-lg text-red-700">
      <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
      <p className="text-sm">{message}</p>
    </div>
  );
}

// ── Pagination ──────────────────────────────────────────────────────────────

export function Pagination({
  total, limit, offset, onChange,
}: {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
}) {
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(1, Math.ceil(total / limit));
  if (total <= limit) return null;
  return (
    <div className="flex items-center justify-between px-6 py-3 border-t border-slate-100 bg-slate-50/50">
      <p className="text-xs text-slate-400">
        {offset + 1}–{Math.min(offset + limit, total)} of {total}
      </p>
      <div className="flex items-center gap-2">
        <button
          disabled={page <= 1}
          onClick={() => onChange(Math.max(0, offset - limit))}
          className="px-3 py-1 text-xs font-semibold rounded border border-slate-200 text-slate-600 disabled:opacity-40 hover:bg-white"
        >
          Prev
        </button>
        <span className="text-xs text-slate-500 font-medium">
          {page} / {pages}
        </span>
        <button
          disabled={page >= pages}
          onClick={() => onChange(offset + limit)}
          className="px-3 py-1 text-xs font-semibold rounded border border-slate-200 text-slate-600 disabled:opacity-40 hover:bg-white"
        >
          Next
        </button>
      </div>
    </div>
  );
}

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
