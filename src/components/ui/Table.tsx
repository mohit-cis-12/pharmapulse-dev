// Table primitives (UX overhaul slice A2): Table, Th, Td, Pagination.
import type { ReactNode, TdHTMLAttributes, ThHTMLAttributes } from 'react';

export type CellAlign = 'left' | 'right' | 'center';

const ALIGN: Record<CellAlign, string> = {
  left: 'text-left',
  right: 'text-right',
  center: 'text-center',
};

/** Table wrapper. `stickyHeader` pins the <thead> while the body scrolls. */
export function Table({
  children, stickyHeader, className = '',
}: { children: ReactNode; stickyHeader?: boolean; className?: string }) {
  return (
    <table
      className={`w-full text-body ${stickyHeader ? '[&>thead]:sticky [&>thead]:top-0 [&>thead]:z-10 [&>thead]:bg-surface' : ''} ${className}`}
    >
      {children}
    </table>
  );
}

export function Th({
  align = 'left', className = '', children, ...rest
}: Omit<ThHTMLAttributes<HTMLTableCellElement>, 'align'> & { align?: CellAlign }) {
  return (
    <th
      scope="col"
      className={`px-4 py-2.5 text-micro uppercase tracking-wider text-text-muted font-bold ${ALIGN[align]} ${className}`}
      {...rest}
    >
      {children}
    </th>
  );
}

export function Td({
  align = 'left', numeric, className = '', children, ...rest
}: Omit<TdHTMLAttributes<HTMLTableCellElement>, 'align'> & { align?: CellAlign; numeric?: boolean }) {
  return (
    <td
      className={`px-4 py-2.5 ${numeric ? 'tabular-nums text-right' : ALIGN[align]} ${className}`}
      {...rest}
    >
      {children}
    </td>
  );
}

/** Offset pagination footer (ported from pipeline/components.tsx — same API).
 *  Renders nothing when everything fits on one page. */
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
  const btn = 'px-3 py-1 text-meta font-semibold rounded border border-border-subtle text-text-secondary disabled:opacity-40 hover:bg-surface transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-200';
  return (
    <nav aria-label="Pagination" className="flex items-center justify-between px-6 py-3 border-t border-border-subtle bg-surface-raised/50">
      <p className="text-meta text-text-muted">
        {offset + 1}–{Math.min(offset + limit, total)} of {total}
      </p>
      <div className="flex items-center gap-2">
        <button type="button" disabled={page <= 1} onClick={() => onChange(Math.max(0, offset - limit))} className={btn}>
          Prev
        </button>
        <span aria-live="polite" className="text-meta text-text-secondary font-medium">
          {page} / {pages}
        </span>
        <button type="button" disabled={page >= pages} onClick={() => onChange(offset + limit)} className={btn}>
          Next
        </button>
      </div>
    </nav>
  );
}
