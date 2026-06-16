// Design tokens (UX overhaul Track A) — the TypeScript side of the @theme
// block in src/index.css. Components import THESE maps instead of hand-rolling
// Tailwind class strings, so semantics stay consistent app-wide.
//
// Conventions enforced by the ui/ primitives:
//   type  — text-micro (kickers/badges) · text-meta (metadata/chips)
//           text-body (default UI) · text-title (card titles)
//   radius — rounded-lg = controls · rounded-xl = surfaces · rounded-full = pills
//   status — brand indigo NEVER encodes status (selection only); use Tone.

/** Semantic tone → Tailwind tint classes. The single source of status color. */
export type Tone =
  | 'positive'   // recruiting, approved, success, connected
  | 'info'       // active trial, new article, regulatory filing
  | 'progress'   // processing, running, sent
  | 'caution'    // pending review, degraded, suspended, medium priority
  | 'negative'   // terminated/halted/withdrawn, failed, high severity
  | 'neutral'    // paused, completed, duplicate, filtered, low, unknown
  | 'special';   // data readouts, AdComm-style catalyst types

export const TONE_PILL: Record<Tone, string> = {
  positive: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
  info: 'bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300',
  progress: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-950 dark:text-cyan-300',
  caution: 'bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300',
  negative: 'bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300',
  neutral: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
  special: 'bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300',
};

/** Dot color per tone — for table rows where a full pill is too loud. */
export const TONE_DOT: Record<Tone, string> = {
  positive: 'bg-emerald-500',
  info: 'bg-blue-500',
  progress: 'bg-cyan-500',
  caution: 'bg-amber-500',
  negative: 'bg-rose-500',
  neutral: 'bg-slate-400',
  special: 'bg-violet-500',
};

/** Text-only emphasis per tone (inline numbers, deltas). */
export const TONE_TEXT: Record<Tone, string> = {
  positive: 'text-emerald-600 dark:text-emerald-400',
  info: 'text-blue-600 dark:text-blue-400',
  progress: 'text-cyan-600 dark:text-cyan-400',
  caution: 'text-amber-600 dark:text-amber-400',
  negative: 'text-rose-600 dark:text-rose-400',
  neutral: 'text-slate-500 dark:text-slate-400',
  special: 'text-violet-600 dark:text-violet-400',
};

/** The only palette charts may use (mirrors --color-chart-1..6). */
export const CHART_COLORS = [
  'var(--color-chart-1)',
  'var(--color-chart-2)',
  'var(--color-chart-3)',
  'var(--color-chart-4)',
  'var(--color-chart-5)',
  'var(--color-chart-6)',
] as const;

/** Tailwind background classes for the chart palette (CSS-var backed). */
export const CHART_BG = [
  'bg-chart-1', 'bg-chart-2', 'bg-chart-3', 'bg-chart-4', 'bg-chart-5', 'bg-chart-6',
] as const;
