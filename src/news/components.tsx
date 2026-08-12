// Shared presentational building blocks + helpers for the News experience.
import { ReactNode, useState } from 'react';
import { Loader2, Inbox, AlertTriangle, Plus, X } from 'lucide-react';
import type { Priority } from './api';
import { priorityTone } from '../components/ui/status';
import type { Tone } from '../components/ui/tokens';

// ── Formatting helpers ──────────────────────────────────────────────────────

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "19 May" — compact date for list rows. Adds the year when it is not the
 *  current year, so an old item never masquerades as recent. */
export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const base = `${d.getDate()} ${MONTHS[d.getMonth()]}`;
  return d.getFullYear() === new Date().getFullYear()
    ? base
    : `${base} ${d.getFullYear()}`;
}

/** "May 19th, 2026" — long date for the article header. */
export function fmtDateLong(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const day = d.getDate();
  const suffix = day % 10 === 1 && day !== 11 ? 'st'
    : day % 10 === 2 && day !== 12 ? 'nd'
    : day % 10 === 3 && day !== 13 ? 'rd' : 'th';
  return `${MONTHS[d.getMonth()]} ${day}${suffix}, ${d.getFullYear()}`;
}

const EVENT_LABELS: Record<string, string> = {
  regulatory_approval: 'Regulatory Approval',
  regulatory_action: 'Regulatory',
  clinical_readout: 'Clinical Readout',
  trial_update: 'Trial Update',
  pipeline_update: 'Pipeline Update',
  ma_licensing: 'M&A / Licensing',
  commercial_launch: 'Commercial Launch',
  safety_signal: 'Safety Signal',
  earnings: 'Earnings Call',
  publication: 'Publication',
  other: 'Other',
};

/** Turn an event_type key into a human label. */
export function prettyEvent(value: string | null | undefined): string {
  if (!value) return 'News';
  const key = value.toLowerCase();
  if (EVENT_LABELS[key]) return EVENT_LABELS[key];
  return key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Normalise a JSON/array/dict field into a clean string list. */
export function toStringList(value: unknown): string[] {
  if (value == null) return [];
  if (Array.isArray(value)) {
    return value
      .map((v) => {
        if (typeof v === 'string') return v;
        if (v && typeof v === 'object') {
          const o = v as Record<string, unknown>;
          return String(o.name ?? o.value ?? o.title ?? JSON.stringify(v));
        }
        return String(v);
      })
      .filter(Boolean);
  }
  if (typeof value === 'object') {
    return Object.values(value as Record<string, unknown>).map(String).filter(Boolean);
  }
  return [String(value)];
}

const FEED_LABELS: Record<string, string> = {
  MASH: 'MASH Intelligence',
  AUD: 'AUD Intelligence',
  ALD: 'ALD Intelligence',
};

/** Display label for an indication feed. */
export function feedLabel(indication: string): string {
  return FEED_LABELS[indication.toUpperCase()] ?? indication;
}

// ── Pills & tags ────────────────────────────────────────────────────────────

/** Priority band + optional Alert — TWO chips, not one.
 *
 * Alert used to short-circuit and render INSTEAD of the band, so an alerted card never showed
 * whether it was High or Low. They answer different questions now and both are meaningful:
 * the band is what the analyst set on the keyword rule that surfaced the article, and Alert
 * means a [topic x band] cell they ticked actually matched. Showing one and hiding the other
 * threw away half the answer.
 */
export function PriorityPill({
  priority, isAlert,
}: { priority?: Priority | null; isAlert?: boolean }) {
  const band = priority && priority !== 'ignore' ? <BandPill priority={priority} /> : null;
  if (!isAlert) return band;
  return (
    <span className="inline-flex items-center gap-1.5">
      {band}
      <span
        title="Matched a criterion you ticked on this feed's alert matrix"
        className="inline-flex items-center px-2.5 py-0.5 rounded-full bg-red-600 text-white text-[11px] font-semibold tracking-tight"
      >
        Alert
      </span>
    </span>
  );
}

function BandPill({ priority }: { priority: Priority }) {
  if (!priority) return null;
  // `ignore` means no keyword rule claimed this article — nobody asked for it. It used to render
  // nothing, which was survivable while a 0-100 badge sat beside it; with that badge gone a blank
  // status row just reads as a bug. Say it plainly and mutedly instead: the reader can see the
  // system placed the card rather than an analyst, which is exactly the distinction that matters.
  if (priority === 'ignore') {
    return (
      <span
        title="No keyword rule matched this article — it was routed here by content, not by a rule you set"
        className="inline-flex items-center px-2.5 py-0.5 rounded-full border border-dashed border-slate-300 text-slate-400 bg-white text-[11px] font-medium tracking-tight dark:border-slate-700 dark:text-slate-500"
      >
        Not tracked
      </span>
    );
  }
  // UX overhaul slice A2 — colors now resolve through the unified
  // priorityTone accessor (high is rose app-wide; it was orange here).
  const outline: Partial<Record<Tone, string>> = {
    negative: 'border-rose-400 text-rose-600 dark:border-rose-700 dark:text-rose-400',
    caution: 'border-amber-400 text-amber-600 dark:border-amber-700 dark:text-amber-400',
    neutral: 'border-slate-300 text-slate-500 dark:border-slate-600 dark:text-slate-400',
  };
  const cls = outline[priorityTone(priority)] ?? outline.neutral;
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full border bg-white text-[11px] font-semibold capitalize tracking-tight ${cls}`}
    >
      {priority}
    </span>
  );
}

/** Neutral category tag for the event type. */
export function CategoryTag({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center px-2.5 py-0.5 rounded-md bg-slate-100 text-slate-600 text-[11px] font-medium">
      {children}
    </span>
  );
}

/** Small labelled chip used inside entity cards. `flagged` renders the
    low-trust variant (dashed border, muted text) used for feed-prior-only
    indication assignments; `title` is a plain browser tooltip. */
export function Chip({
  children, title, flagged,
}: { children: ReactNode; title?: string; flagged?: boolean }) {
  return (
    <span
      title={title}
      className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium ${
        flagged
          ? 'border border-dashed border-brand-200 bg-brand-50/50 text-brand-700/70'
          : 'bg-brand-50 text-brand-700'
      }`}
    >
      {children}
    </span>
  );
}

// ── States ──────────────────────────────────────────────────────────────────

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 text-slate-400 text-sm py-16 justify-center">
      <Loader2 className="w-4 h-4 animate-spin" />
      {label}
    </div>
  );
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="flex flex-col items-center text-center py-16 px-6">
      <Inbox className="w-8 h-8 text-slate-300 mb-3" />
      <p className="text-sm font-semibold text-slate-600">{title}</p>
      {hint && <p className="text-xs text-slate-400 mt-1 max-w-sm">{hint}</p>}
    </div>
  );
}

export function ErrorState({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-2 m-6 p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm">
      <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
      <span>{message}</span>
    </div>
  );
}

// ── Editable chip list ──────────────────────────────────────────────────────

/** A titled card holding an editable list of string chips (add / remove).
 *  Shared by the News Filter and Trusted Sources screens. */
export function ChipSection({
  icon, title, hint, placeholder, values, onChange,
}: {
  icon: ReactNode;
  title: string;
  hint: string;
  placeholder: string;
  values: string[];
  onChange: (v: string[]) => void;
}) {
  const [draft, setDraft] = useState('');

  const add = () => {
    const v = draft.trim();
    if (v && !values.some((x) => x.toLowerCase() === v.toLowerCase())) {
      onChange([...values, v]);
    }
    setDraft('');
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      <div className="px-5 py-3 bg-brand-50 flex items-center gap-2">
        <span className="text-brand">{icon}</span>
        <div>
          <h3 className="text-[14px] font-bold text-brand-dark">{title}</h3>
          <p className="text-[12px] text-slate-500">{hint}</p>
        </div>
      </div>
      <div className="p-5">
        <div className="flex flex-wrap gap-1.5 mb-2">
          {values.length === 0 && (
            <span className="text-[12px] text-slate-300">Nothing set.</span>
          )}
          {values.map((v) => (
            <span
              key={v}
              className="inline-flex items-center gap-1 bg-brand-50 text-brand-700 text-[12px] font-medium px-2 py-1 rounded"
            >
              {v}
              <button
                onClick={() => onChange(values.filter((x) => x !== v))}
                className="hover:text-red-500"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          ))}
        </div>
        <div className="flex gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); add(); }
            }}
            placeholder={placeholder}
            className="flex-1 text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand"
          />
          <button
            onClick={add}
            className="flex items-center gap-1 px-3 py-2 text-[13px] font-semibold rounded-md border border-brand-100 text-brand hover:bg-brand-50"
          >
            <Plus className="w-3.5 h-3.5" /> Add
          </button>
        </div>
      </div>
    </div>
  );
}
