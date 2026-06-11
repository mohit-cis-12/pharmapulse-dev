// Catalyst calendar (P032/S001) — Month + Agenda views over the catalyst feed,
// honoring date_precision (a Q3 readout is a window, not a day) and the status
// lifecycle (scheduled / occurred / cancelled / slipped). Owns the Refresh +
// ICS download/subscribe controls that used to live inline in IntelligenceApp.
import { useEffect, useMemo, useState } from 'react';
import {
  CalendarDays, ChevronDown, ChevronLeft, ChevronRight, Download, ExternalLink, Link2, Loader2, Radar, RefreshCw,
} from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import {
  type Catalyst, type PositionWatch,
  listCatalysts, refreshCatalysts, downloadCatalystIcs, getCalendarSubscribeUrl, positionWatch,
} from './api';

// ── Type → color vocabulary (badges, day-cell dots, window bands) ─────────────
const TYPE_BADGE: Record<string, string> = {
  trial_readout: 'bg-emerald-100 text-emerald-700',
  pdufa: 'bg-rose-100 text-rose-700',
  conference: 'bg-violet-100 text-violet-700',
  data_presentation: 'bg-sky-100 text-sky-700',
  earnings: 'bg-amber-100 text-amber-700',
  other: 'bg-slate-100 text-slate-600',
};
const TYPE_DOT: Record<string, string> = {
  trial_readout: 'bg-emerald-500',
  pdufa: 'bg-rose-500',
  conference: 'bg-violet-500',
  data_presentation: 'bg-sky-500',
  earnings: 'bg-amber-500',
  other: 'bg-slate-400',
};
const TYPE_BAND: Record<string, string> = {
  trial_readout: 'bg-emerald-50 text-emerald-700 border-emerald-300',
  pdufa: 'bg-rose-50 text-rose-700 border-rose-300',
  conference: 'bg-violet-50 text-violet-700 border-violet-300',
  data_presentation: 'bg-sky-50 text-sky-700 border-sky-300',
  earnings: 'bg-amber-50 text-amber-700 border-amber-300',
  other: 'bg-slate-50 text-slate-600 border-slate-300',
};

// Filter chips map onto catalyst_type values seen in the data; "Other" is the
// complement of the named ones. Filtering is client-side over a single fetch;
// serverType is what the .ics export endpoint can express.
const NAMED_TYPES = new Set(['trial_readout', 'pdufa', 'conference']);
const FILTER_CHIPS: { id: string; label: string; serverType: string; match: (t: string) => boolean }[] = [
  { id: 'all', label: 'All', serverType: 'all', match: () => true },
  { id: 'readout', label: 'Readouts', serverType: 'trial_readout', match: (t) => t === 'trial_readout' },
  { id: 'pdufa', label: 'PDUFA', serverType: 'pdufa', match: (t) => t === 'pdufa' },
  { id: 'conference', label: 'Conference', serverType: 'conference', match: (t) => t === 'conference' },
  { id: 'other', label: 'Other', serverType: 'all', match: (t) => !NAMED_TYPES.has(t) },
];

// ── Date helpers ──────────────────────────────────────────────────────────────
function parseDay(iso: string): Date {
  return new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
}
function startOfToday(): Date {
  const d = new Date(); d.setHours(0, 0, 0, 0); return d;
}
function addDays(d: Date, n: number): Date {
  const x = new Date(d); x.setDate(x.getDate() + n); return x;
}
function isoDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
function shortDate(iso: string): string {
  const d = parseDay(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

// Honest date label: day → the date; coarser precisions → a band label
// ("Mar 2027", "Q3 '26", "H2 '26", "2027") so a quarter never looks like a day.
function precisionLabel(c: Catalyst): string {
  const d = parseDay(c.event_date);
  if (Number.isNaN(d.getTime())) return c.event_date;
  const yy = String(d.getFullYear() % 100).padStart(2, '0');
  switch (c.date_precision) {
    case 'day': return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    case 'quarter': return `Q${Math.floor(d.getMonth() / 3) + 1} '${yy}`;
    case 'half': return `H${d.getMonth() < 6 ? 1 : 2} '${yy}`;
    case 'year': return String(d.getFullYear());
    default: return d.toLocaleDateString(undefined, { month: 'short', year: 'numeric' });
  }
}

// The [start, end] window a catalyst can land in. Uses window_start/window_end
// when the backend sends them; otherwise derived from event_date + precision.
function catalystWindow(c: Catalyst): { start: Date; end: Date } {
  const d = parseDay(c.event_date);
  const y = d.getFullYear(); const m = d.getMonth();
  let start = d; let end = d;
  switch (c.date_precision) {
    case 'month': start = new Date(y, m, 1); end = new Date(y, m + 1, 0); break;
    case 'quarter': { const q = Math.floor(m / 3) * 3; start = new Date(y, q, 1); end = new Date(y, q + 3, 0); break; }
    case 'half': { const h = m < 6 ? 0 : 6; start = new Date(y, h, 1); end = new Date(y, h + 6, 0); break; }
    case 'year': start = new Date(y, 0, 1); end = new Date(y, 11, 31); break;
    default: break;
  }
  if (c.window_start) { const w = parseDay(c.window_start); if (!Number.isNaN(w.getTime())) start = w; }
  if (c.window_end) { const w = parseDay(c.window_end); if (!Number.isNaN(w.getTime())) end = w; }
  return { start, end };
}

// Countdown for scheduled catalysts — amber within 30 days. Imprecise dates
// count down to the start of their window (the earliest it could happen).
function countdown(c: Catalyst, today: Date): { text: string; amber: boolean } | null {
  if ((c.status || 'scheduled') !== 'scheduled') return null;
  const ref = c.date_precision === 'day' ? parseDay(c.event_date) : catalystWindow(c).start;
  if (Number.isNaN(ref.getTime())) return null;
  const days = Math.round((ref.getTime() - today.getTime()) / 86400000);
  if (days < 0) return null;
  if (days === 0) return { text: 'today', amber: true };
  if (days <= 30) return { text: `in ${days}d`, amber: true };
  if (days <= 90) return { text: `in ${days}d`, amber: false };
  return { text: `in ${Math.round(days / 30)} mo`, amber: false };
}

function typeBadge(t: string) {
  return (
    <span className={`shrink-0 text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${TYPE_BADGE[t] || TYPE_BADGE.other}`}>
      {t.replace(/_/g, ' ')}
    </span>
  );
}

function statusBadge(c: Catalyst) {
  const s = c.status || 'scheduled';
  if (s === 'slipped') {
    return (
      <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-rose-100 text-rose-700">
        slipped{c.prev_event_date ? ` from ${shortDate(c.prev_event_date)}` : ''}
      </span>
    );
  }
  if (s === 'occurred') {
    return <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-slate-100 text-slate-500">occurred</span>;
  }
  if (s === 'cancelled') {
    return <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-slate-100 text-slate-500 line-through">cancelled</span>;
  }
  return null;
}

// P037/P042 severity chip — high gets a loud rose chip, medium a quiet amber
// one (so_what as tooltip on both); low impact renders nothing to keep rows quiet.
function impactChip(c: Catalyst) {
  const tier = c.impact?.severity_tier;
  if (!c.impact || (tier !== 'high' && tier !== 'medium')) return null;
  const cls = tier === 'high' ? 'bg-rose-100 text-rose-700' : 'bg-amber-100 text-amber-700';
  return (
    <span title={c.impact.so_what} className={`text-[10px] font-bold px-1.5 py-0.5 rounded-full ${cls}`}>
      {tier === 'high' ? 'high impact' : 'impact'}
    </span>
  );
}

// Dashed "est." marker — an imprecise date the extractor isn't confident about.
function estBadge(c: Catalyst) {
  if (c.date_precision === 'day' || c.confidence == null || c.confidence >= 0.9) return null;
  return (
    <span className="inline-block text-[9px] uppercase tracking-wider font-bold text-slate-400 border border-dashed border-slate-300 rounded px-1 py-px">
      est.
    </span>
  );
}

// ── Agenda view ───────────────────────────────────────────────────────────────
function AgendaRow({ c, today }: { c: Catalyst; today: Date }) {
  const cancelled = (c.status || 'scheduled') === 'cancelled';
  const cd = countdown(c, today);
  return (
    <div className="flex items-start gap-3 px-4 py-3">
      <div className="w-24 shrink-0">
        <span className="text-[13px] font-bold text-slate-700 block leading-tight">{precisionLabel(c)}</span>
        {estBadge(c)}
        {cd && <span className={`block text-[10px] font-semibold ${cd.amber ? 'text-amber-600' : 'text-slate-400'}`}>{cd.text}</span>}
      </div>
      {typeBadge(c.catalyst_type)}
      <div className="flex-1 min-w-0">
        <p className={`text-sm font-semibold leading-snug ${cancelled ? 'text-slate-400 line-through' : 'text-slate-800'}`}>
          {c.url ? (
            <a href={c.url} target="_blank" rel="noreferrer" className="hover:text-brand inline-flex items-start gap-1">
              {c.title}<ExternalLink className="w-3 h-3 text-slate-300 mt-0.5 shrink-0" />
            </a>
          ) : c.title}
        </p>
        <div className="flex flex-wrap items-center gap-1.5 mt-1">
          {impactChip(c)}
          {c.company && <span className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5">{c.company}</span>}
          {c.asset && <span className="text-[10px] bg-slate-100 text-slate-600 rounded px-1.5 py-0.5">{c.asset}</span>}
          {statusBadge(c)}
        </div>
      </div>
    </div>
  );
}

function AgendaView({ rows, today }: { rows: Catalyst[]; today: Date }) {
  const [pastOpen, setPastOpen] = useState(false);

  // Past = the whole window is behind us; an in-flight window (e.g. mid-Q2)
  // anchors to today so it stays in the current month's group.
  const { groups, past } = useMemo(() => {
    const past: Catalyst[] = [];
    const upcoming: { anchor: Date; c: Catalyst }[] = [];
    for (const c of rows) {
      const d = parseDay(c.event_date);
      if (d >= today) { upcoming.push({ anchor: d, c }); continue; }
      const w = catalystWindow(c);
      if (w.end >= today) upcoming.push({ anchor: today, c });
      else past.push(c);
    }
    upcoming.sort((a, b) => a.anchor.getTime() - b.anchor.getTime());
    past.sort((a, b) => (a.event_date < b.event_date ? 1 : -1));
    const groups: { key: string; label: string; rows: Catalyst[] }[] = [];
    for (const { anchor, c } of upcoming) {
      const key = `${anchor.getFullYear()}-${anchor.getMonth()}`;
      const label = anchor.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
      let g = groups.find((x) => x.key === key);
      if (!g) { g = { key, label, rows: [] }; groups.push(g); }
      g.rows.push(c);
    }
    return { groups, past };
  }, [rows, today]);

  if (groups.length === 0 && past.length === 0) {
    return (
      <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
        No catalysts for this filter.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {groups.map((g) => (
        <div key={g.key}>
          <h3 className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-2">{g.label}</h3>
          <div className="bg-white border border-slate-200 rounded-xl divide-y divide-slate-100">
            {g.rows.map((c) => <AgendaRow key={c.id} c={c} today={today} />)}
          </div>
        </div>
      ))}
      {past.length > 0 && (
        <div>
          <button onClick={() => setPastOpen((v) => !v)}
            className="text-[11px] uppercase tracking-wider text-slate-400 font-bold mb-2 hover:text-brand">
            Past 30 days ({past.length}) {pastOpen ? '▾' : '▸'}
          </button>
          {pastOpen && (
            <div className="bg-white border border-slate-200 rounded-xl divide-y divide-slate-100 opacity-75">
              {past.map((c) => <AgendaRow key={c.id} c={c} today={today} />)}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Month view ────────────────────────────────────────────────────────────────
const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const MAX_BANDS = 8;
const MAX_CHIPS = 3;

function MonthView({ rows, cursor, onNav, today }:
  { rows: Catalyst[]; cursor: Date; onNav: (delta: number) => void; today: Date }) {
  const y = cursor.getFullYear();
  const m = cursor.getMonth();
  const daysInMonth = new Date(y, m + 1, 0).getDate();
  const monthStart = new Date(y, m, 1);
  const monthEnd = new Date(y, m, daysInMonth);
  const firstDow = (monthStart.getDay() + 6) % 7; // Mon = 0
  const totalCells = Math.ceil((firstDow + daysInMonth) / 7) * 7;

  // Imprecise catalysts whose window overlaps this month → horizontal bands.
  const bands = rows
    .filter((c) => c.date_precision !== 'day')
    .map((c) => ({ c, w: catalystWindow(c) }))
    .filter(({ w }) => w.start <= monthEnd && w.end >= monthStart);

  // Day-precision catalysts on their day cell.
  const byDay = new Map<number, Catalyst[]>();
  for (const c of rows) {
    if (c.date_precision !== 'day') continue;
    const d = parseDay(c.event_date);
    if (d.getFullYear() !== y || d.getMonth() !== m) continue;
    const k = d.getDate();
    const list = byDay.get(k) || [];
    list.push(c);
    byDay.set(k, list);
  }

  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      {/* ‹ › month nav */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-slate-200">
        <button onClick={() => onNav(-1)} aria-label="Previous month"
          className="p-1.5 rounded-md text-slate-400 hover:text-brand hover:bg-slate-50">
          <ChevronLeft className="w-4 h-4" />
        </button>
        <span className="text-sm font-bold text-slate-700">
          {cursor.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}
        </span>
        <button onClick={() => onNav(1)} aria-label="Next month"
          className="p-1.5 rounded-md text-slate-400 hover:text-brand hover:bg-slate-50">
          <ChevronRight className="w-4 h-4" />
        </button>
      </div>

      {/* Windows lane — imprecise catalysts as dashed bands spanning the days
          of the month their window covers (1 column per day of month). */}
      {bands.length > 0 && (
        <div className="px-2 py-2 border-b border-slate-200 bg-slate-50/50 space-y-1">
          <p className="text-[9px] uppercase tracking-wider font-bold text-slate-400 px-1">Windows</p>
          {bands.slice(0, MAX_BANDS).map(({ c, w }) => {
            const s = w.start <= monthStart ? 1 : w.start.getDate();
            const e = w.end >= monthEnd ? daysInMonth : w.end.getDate();
            return (
              <div key={c.id} className="grid" style={{ gridTemplateColumns: `repeat(${daysInMonth}, minmax(0, 1fr))` }}>
                <div style={{ gridColumn: `${s} / ${e + 1}` }}
                  title={`${precisionLabel(c)} — ${c.title}`}
                  className={`border border-dashed rounded px-1.5 py-0.5 text-[10px] truncate ${TYPE_BAND[c.catalyst_type] || TYPE_BAND.other}`}>
                  <span className="font-bold">{precisionLabel(c)}</span> · {c.title}
                </div>
              </div>
            );
          })}
          {bands.length > MAX_BANDS && (
            <p className="text-[10px] text-slate-400 px-1">+{bands.length - MAX_BANDS} more windows</p>
          )}
        </div>
      )}

      {/* Mon–Sun grid */}
      <div className="grid grid-cols-7 border-b border-slate-100">
        {WEEKDAYS.map((d) => (
          <div key={d} className="text-center text-[10px] uppercase tracking-wider font-bold text-slate-400 py-1.5">{d}</div>
        ))}
      </div>
      <div className="grid grid-cols-7">
        {Array.from({ length: totalCells }, (_, i) => {
          const day = i - firstDow + 1;
          const inMonth = day >= 1 && day <= daysInMonth;
          if (!inMonth) return <div key={i} className="min-h-[84px] border-t border-r border-slate-100 bg-slate-50/50" />;
          const isToday = y === today.getFullYear() && m === today.getMonth() && day === today.getDate();
          const cell = byDay.get(day) || [];
          return (
            <div key={i} className="min-h-[84px] border-t border-r border-slate-100 p-1 space-y-0.5 min-w-0">
              <span className={`inline-flex items-center justify-center w-[18px] h-[18px] rounded-full text-[10px] font-semibold ${
                isToday ? 'bg-brand text-white' : 'text-slate-400'}`}>
                {day}
              </span>
              {cell.slice(0, MAX_CHIPS).map((c) => (
                <div key={c.id} title={c.title}
                  className="flex items-center gap-1 rounded bg-slate-50 hover:bg-slate-100 px-1 py-0.5 min-w-0">
                  <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${TYPE_DOT[c.catalyst_type] || TYPE_DOT.other}`} />
                  <span className={`text-[10px] truncate ${(c.status || 'scheduled') === 'cancelled' ? 'text-slate-400 line-through' : 'text-slate-600'}`}>
                    {c.title}
                  </span>
                </div>
              ))}
              {cell.length > MAX_CHIPS && <p className="text-[9px] text-slate-400 px-1">+{cell.length - MAX_CHIPS} more</p>}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── Position watch (P037/P042) — rival catalysts threatening My Assets ────────
const MAX_THREATS = 8;

function threatScoreBadge(score: number): string {
  if (score >= 70) return 'bg-rose-100 text-rose-700';
  if (score >= 45) return 'bg-amber-100 text-amber-700';
  return 'bg-slate-100 text-slate-600';
}

// Collapsible threat card above the calendar views. Fetches once on mount,
// independent of the indication filter — my-asset threats are global.
// Collapsed by default when quiet; auto-expands when there's something to see.
function PositionWatchCard() {
  const [data, setData] = useState<PositionWatch | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    positionWatch(90)
      .then((d) => { if (!cancelled) { setData(d); setOpen(d.threats.length > 0); } })
      .catch((e) => { if (!cancelled) setError((e as Error).message); });
    return () => { cancelled = true; };
  }, []);

  const threats = data?.threats ?? [];

  return (
    <div className="bg-white border border-slate-200 rounded-xl mb-4" data-testid="position-watch">
      <button onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-4 py-2.5 text-left hover:bg-slate-50 rounded-xl">
        <Radar className="w-4 h-4 text-brand shrink-0" />
        <span className="text-sm font-bold text-slate-700">Position watch — threats to my assets</span>
        {data && (
          <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded-full ${
            threats.length > 0 ? 'bg-rose-100 text-rose-700' : 'bg-slate-100 text-slate-500'}`}>
            {threats.length}
          </span>
        )}
        {!data && !error && <Loader2 className="w-3.5 h-3.5 animate-spin text-slate-300" />}
        <ChevronDown className={`w-4 h-4 text-slate-400 ml-auto shrink-0 transition-transform ${open ? '' : '-rotate-90'}`} />
      </button>
      {open && (
        <div className="border-t border-slate-100">
          {error ? (
            <p className="text-xs text-slate-400 px-4 py-3">Position watch unavailable — {error}</p>
          ) : !data ? (
            <div className="flex justify-center py-4"><Loader2 className="w-4 h-4 animate-spin text-brand" /></div>
          ) : data.my_assets.length === 0 ? (
            <p className="text-xs text-slate-400 px-4 py-3">Set My Assets to enable position watch.</p>
          ) : threats.length === 0 ? (
            <p className="text-xs text-slate-400 px-4 py-3">No rival catalysts in the next 90 days.</p>
          ) : (
            <div className="divide-y divide-slate-100">
              {threats.slice(0, MAX_THREATS).map((t) => (
                <div key={`${t.catalyst.id}-${t.rival_asset}-${t.my_asset}`} title={t.rationale}
                  className="flex items-center gap-2 px-4 py-2">
                  <span className={`shrink-0 w-8 text-center text-[10px] font-bold px-1 py-0.5 rounded ${threatScoreBadge(t.threat_score)}`}>
                    {Math.round(t.threat_score)}
                  </span>
                  <span className="shrink-0 text-xs font-semibold text-slate-800">
                    {t.rival_asset} <span className="text-slate-400 font-normal">→</span> {t.my_asset}
                  </span>
                  <span className="flex-1 min-w-0 truncate text-xs text-slate-500">{t.catalyst.title}</span>
                  <span className={`shrink-0 text-[10px] font-semibold ${t.days_until <= 30 ? 'text-amber-600' : 'text-slate-400'}`}>
                    in {t.days_until}d
                  </span>
                </div>
              ))}
              {threats.length > MAX_THREATS && (
                <p className="text-[10px] text-slate-400 px-4 py-1.5">+{threats.length - MAX_THREATS} more threats</p>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Shell: header (view toggle, type chips, Refresh/ICS) + active view ────────
export function CatalystCalendar({ indication }: { indication: string }) {
  const { isAdmin } = useAuth();
  const [view, setView] = useState<'month' | 'agenda'>('agenda');
  const [chip, setChip] = useState('all');
  const [items, setItems] = useState<Catalyst[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [subUrl, setSubUrl] = useState<string | null>(null);
  const [subLoading, setSubLoading] = useState(false);
  const today = startOfToday();
  const [cursor, setCursor] = useState(() => new Date(today.getFullYear(), today.getMonth(), 1));

  const load = async () => {
    setLoading(true);
    try {
      // One fetch covers both views. The server's `from` filters on event_date,
      // and an imprecise catalyst's anchor date can sit up to a year before its
      // window closes (CT.gov years anchor to Jan 1) — so bound at 395d back to
      // cap payload without hiding in-flight windows, then trim precisely below.
      // Older backends ignore `from`; the client trim still applies.
      setItems(await listCatalysts(indication, 'all', undefined, 500, false, { dateFrom: isoDate(addDays(today, -395)) }));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { void load(); }, [indication]);

  const activeChip = FILTER_CHIPS.find((f) => f.id === chip) || FILTER_CHIPS[0];
  const filtered = useMemo(() => {
    const cut = addDays(today, -30);
    return items
      .filter((c) => activeChip.match(c.catalyst_type))
      .filter((c) => parseDay(c.event_date) >= cut || catalystWindow(c).end >= cut);
  }, [items, activeChip]);
  const upcomingCount = filtered.filter((c) => catalystWindow(c).end >= today).length;

  const doSubscribe = async () => {
    setSubLoading(true);
    try { setSubUrl((await getCalendarSubscribeUrl()).url); }
    catch (e) { setError((e as Error).message); }
    finally { setSubLoading(false); }
  };
  const doRefresh = async () => {
    setRefreshing(true);
    try { await refreshCatalysts(); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setRefreshing(false); }
  };
  const doDownload = async () => {
    setDownloading(true);
    try { await downloadCatalystIcs(indication, activeChip.serverType); }
    catch (e) { setError((e as Error).message); }
    finally { setDownloading(false); }
  };

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <CalendarDays className="w-4 h-4 text-brand" /> Catalyst calendar
          </h2>
          <span className="text-xs text-slate-400">{upcomingCount} upcoming</span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1" data-testid="catalyst-view">
            {(['month', 'agenda'] as const).map((v) => (
              <button key={v} onClick={() => setView(v)}
                className={`px-2.5 py-1 rounded-md text-xs font-semibold capitalize ${view === v ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
                {v}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1" data-testid="catalyst-type-chips">
            {FILTER_CHIPS.map((f) => (
              <button key={f.id} onClick={() => setChip(f.id)}
                className={`px-2.5 py-1 rounded-md text-xs font-semibold ${chip === f.id ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
                {f.label}
              </button>
            ))}
          </div>
          <button onClick={() => void doDownload()} disabled={downloading || items.length === 0}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
            <Download className={`w-3.5 h-3.5 ${downloading ? 'animate-pulse' : ''}`} /> Add to calendar (.ics)
          </button>
          <button onClick={() => void doSubscribe()} disabled={subLoading}
            className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-slate-200 text-slate-600 hover:text-brand disabled:opacity-50">
            <Link2 className="w-3.5 h-3.5" /> {subLoading ? 'Getting link…' : 'Subscribe URL'}
          </button>
          {isAdmin && (
            <button onClick={() => void doRefresh()} disabled={refreshing}
              className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-slate-200 text-slate-500 hover:bg-slate-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
              {refreshing ? 'Scanning news…' : 'Refresh from news'}
            </button>
          )}
        </div>
      </div>

      {subUrl && (
        <div className="flex items-center gap-2 mb-4 bg-brand-50/40 border border-brand-100 rounded-md px-3 py-2">
          <Link2 className="w-3.5 h-3.5 text-brand shrink-0" />
          <span className="text-xs text-slate-500 shrink-0">Subscribe in your calendar app:</span>
          <input readOnly value={subUrl} onFocus={(e) => e.currentTarget.select()}
            className="flex-1 bg-white border border-slate-200 rounded px-2 py-1 text-xs text-slate-600 min-w-0" />
          <button onClick={() => { void navigator.clipboard?.writeText(subUrl); }}
            className="text-xs font-semibold text-brand hover:text-brand-dark shrink-0">Copy</button>
        </div>
      )}

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      <PositionWatchCard />

      {loading ? (
        <div className="flex items-center justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : view === 'month' ? (
        <MonthView rows={filtered} cursor={cursor} today={today}
          onNav={(delta) => setCursor((c) => new Date(c.getFullYear(), c.getMonth() + delta, 1))} />
      ) : (
        <AgendaView rows={filtered} today={today} />
      )}
    </>
  );
}
