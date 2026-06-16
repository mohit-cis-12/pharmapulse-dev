// Surface primitives (UX overhaul slice A2): Card, SectionCard, StatCard,
// PageHeader. All built on the semantic surface tokens (bg-surface /
// border-border-subtle / text-text-*) so they are dark-safe by construction.
import type { HTMLAttributes, ReactNode } from 'react';
import { TONE_PILL, type Tone } from './tokens';

/** Base surface. `padding` is a Tailwind padding class (default p-5). */
export function Card({
  padding = 'p-5', className = '', children, ...rest
}: HTMLAttributes<HTMLDivElement> & { padding?: string }) {
  return (
    <div className={`bg-surface border border-border-subtle rounded-xl ${padding} ${className}`} {...rest}>
      {children}
    </div>
  );
}

/** Titled section surface (ported from pipeline/components.tsx). */
export function SectionCard({
  title, subtitle, actions, children, className = '',
}: {
  title: string;
  subtitle?: string;
  /** Right-aligned header slot for buttons / filters. */
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`bg-surface border border-border-subtle rounded-xl shadow-sm overflow-hidden ${className}`}>
      <div className="px-6 py-4 border-b border-border-subtle bg-surface-raised/70 flex justify-between items-center gap-4">
        <div className="min-w-0">
          <h3 className="text-title font-bold text-text-primary tracking-tight">{title}</h3>
          {subtitle && <p className="text-meta text-text-muted mt-0.5">{subtitle}</p>}
        </div>
        {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

/** KPI card (ported from pipeline/components.tsx). `sub` is required so every
 *  number carries its time horizon / provenance (e.g. “last 30d · as of
 *  Jun 12”) — slice D3 depends on this; pass null only when truly N/A. */
export function StatCard({
  label, value, sub, icon, tone = 'neutral', className = '',
}: {
  label: string;
  value: ReactNode;
  sub: ReactNode;
  icon?: ReactNode;
  tone?: Tone;
  className?: string;
}) {
  return (
    <Card className={`shadow-sm ${className}`}>
      <div className="flex items-start justify-between">
        <p className="text-micro uppercase tracking-wider text-text-muted font-bold">{label}</p>
        {icon && <span aria-hidden="true" className={`p-1.5 rounded-lg ${TONE_PILL[tone]}`}>{icon}</span>}
      </div>
      <p className="text-3xl font-bold text-text-primary mt-2 tracking-tight tabular-nums">{value}</p>
      {sub != null && sub !== '' && <p className="text-meta text-text-muted mt-1">{sub}</p>}
    </Card>
  );
}

/** Standard page heading row with optional breadcrumb / subtitle / actions. */
export function PageHeader({
  title, breadcrumb, subtitle, actions, className = '',
}: {
  title: string;
  /** Rendered “A / B / C” above the title. */
  breadcrumb?: string[];
  subtitle?: string;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex items-start justify-between gap-4 ${className}`}>
      <div className="min-w-0">
        {breadcrumb && breadcrumb.length > 0 && (
          <nav aria-label="Breadcrumb" className="text-meta text-text-muted mb-1">
            {breadcrumb.join(' / ')}
          </nav>
        )}
        <h2 className="text-xl font-bold text-text-primary tracking-tight">{title}</h2>
        {subtitle && <p className="text-body text-text-muted mt-0.5">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
    </div>
  );
}
