// Morning Brief — a per-user "what changed since you last logged in" landing.
// Pulls together new high-priority coverage, fresh change-signals, upcoming
// catalysts and the review backlog (all from engines already in place).
import { useEffect, useState } from 'react';
import {
  Loader2, Radar, CalendarDays, ListChecks, ExternalLink, Sparkles, Newspaper, RefreshCw,
} from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { Skeleton, TimedSkeletonStages } from '../components/ui/State';
import { getMorningBrief, getBriefNarrative, type MorningBrief, type BriefNarrative, type BriefSignal } from './api';
import type { AppMode } from '../components/TopNav';

function sinceLabel(iso: string, first: boolean): string {
  if (first) return 'your recent activity (first visit)';
  const d = new Date(iso);
  const days = Math.round((Date.now() - d.getTime()) / 86400000);
  if (days <= 0) return 'earlier today';
  if (days === 1) return 'yesterday';
  if (days < 14) return `${days} days ago`;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

const CAT_STYLE: Record<string, string> = {
  trial_readout: 'bg-emerald-100 text-emerald-700',
  pdufa: 'bg-rose-100 text-rose-700',
  conference: 'bg-violet-100 text-violet-700',
  data_presentation: 'bg-sky-100 text-sky-700',
  earnings: 'bg-amber-100 text-amber-700',
  other: 'bg-slate-100 text-slate-600',
};

export function MorningBriefApp({ onSwitchMode }: { onSwitchMode: (m: AppMode) => void }) {
  const { user } = useAuth();
  const [brief, setBrief] = useState<MorningBrief | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // The AI narrative is generated ON DEMAND (the LLM call costs tokens), so it
  // does not auto-fire on mount — the user clicks "Generate brief" below.
  const [narrative, setNarrative] = useState<BriefNarrative | null>(null);
  const [narrLoading, setNarrLoading] = useState(false);
  const [narrError, setNarrError] = useState<string | null>(null);
  // D1: academic/non-industry signals are hidden by default (locked decision) —
  // a quiet toggle row at the end of "What changed" reveals them.
  const [showAcademic, setShowAcademic] = useState(false);

  useEffect(() => {
    getMorningBrief()
      .then(setBrief)
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load brief'))
      .finally(() => setLoading(false));
  }, []);

  function generateNarrative() {
    setNarrLoading(true);
    setNarrError(null);
    getBriefNarrative()
      .then(setNarrative)
      .catch((e) => setNarrError(e instanceof Error ? e.message : 'Failed to generate brief'))
      .finally(() => setNarrLoading(false));
  }

  const name = (user?.name || user?.email || '').split(/[ @]/)[0];
  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-5xl mx-auto w-full p-6 md:p-8">
        <div className="mb-6">
          <h1 className="text-2xl font-bold text-slate-800">
            {greeting}{name ? `, ${name}` : ''}.
          </h1>
          {brief && (
            <p className="text-sm text-slate-400 mt-1">
              Here's what changed since {sinceLabel(brief.since, brief.is_first_login)}.
            </p>
          )}
        </div>

        {/* AI narrative — "what changed & why" (F82). Generated on demand. */}
        <div className="mb-6 bg-white border border-brand-100 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <h2 className="text-sm font-bold text-slate-800 flex items-center gap-1.5">
              <Sparkles className="w-4 h-4 text-brand" /> The brief
            </h2>
            {narrative && !narrLoading && (
              <button onClick={generateNarrative}
                className="text-xs font-semibold text-brand hover:text-brand-dark flex items-center gap-1">
                <RefreshCw className="w-3.5 h-3.5" /> Regenerate
              </button>
            )}
          </div>
          {narrLoading ? (
            // D4: staged skeleton for the ~13s narrative generation; the
            // "Writing your brief…" copy lives on as the second stage label.
            <div>
              <TimedSkeletonStages stages={['Reading what changed', 'Writing your brief…']} thresholds={[2500]} className="py-1" />
              <Skeleton lines={3} className="mt-1" />
            </div>
          ) : narrative ? (
            <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-wrap">{narrative.narrative}</p>
          ) : (
            <div>
              <p className="text-sm text-slate-500 mb-3">
                Generate an AI summary of what changed since your last visit and why it matters.
              </p>
              <button onClick={generateNarrative}
                className="inline-flex items-center gap-1.5 bg-brand text-white text-sm font-semibold px-3.5 py-2 rounded-lg hover:bg-brand-hover transition-colors">
                <Sparkles className="w-4 h-4" /> Generate brief
              </button>
              {narrError && <p className="text-xs text-red-600 mt-2">{narrError}</p>}
            </div>
          )}
        </div>

        {loading && <div className="flex justify-center py-20"><Loader2 className="w-7 h-7 animate-spin text-brand" /></div>}
        {error && <div className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2">{error}</div>}

        {brief && (
          <div className="flex flex-col gap-6">
            {/* Stat strip */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {/* Every count names its window (D3) — three different horizons
                  shown side-by-side were a documented trust-killer. */}
              <Stat label="High-priority news" sub="since your last visit" value={brief.counts.high_articles} icon={Newspaper} onClick={() => onSwitchMode('news')} />
              <Stat label="New signals" sub="since your last visit" value={brief.counts.signals} icon={Radar} onClick={() => onSwitchMode('intelligence')} />
              <Stat label="Catalysts (14d)" sub="next 14 days" value={brief.counts.catalysts_14d} icon={CalendarDays} onClick={() => onSwitchMode('intelligence')} />
              <Stat label="Awaiting review" sub="current queue depth" value={brief.pending_review} icon={ListChecks} onClick={() => onSwitchMode('pipeline')} accent={brief.pending_review > 0} />
            </div>

            <div className="grid md:grid-cols-2 gap-6">
              {/* Signals — industry-material first; academic/other behind a toggle (D1) */}
              <Section title="What changed" icon={Radar} onMore={() => onSwitchMode('intelligence')}
                empty={brief.new_signals.length === 0 && !(brief.academic_count ?? 0)} emptyText="No new change-signals.">
                {brief.new_signals.map((s, i) => <SignalRow key={i} s={s} />)}
                {(brief.academic_count ?? 0) > 0 && (
                  <button onClick={() => setShowAcademic((v) => !v)}
                    className="w-full text-left px-4 py-2 text-xs text-slate-400 hover:text-slate-600 hover:bg-slate-50 transition-colors">
                    Academic/other ({brief.academic_count}) — {showAcademic ? 'hide' : 'show'}
                  </button>
                )}
                {showAcademic && (brief.academic_items ?? []).map((s, i) => (
                  <SignalRow key={`ac-${i}`} s={s} muted />
                ))}
              </Section>

              {/* Catalysts */}
              <Section title="Upcoming catalysts" icon={CalendarDays} onMore={() => onSwitchMode('intelligence')}
                empty={brief.upcoming_catalysts.length === 0} emptyText="No catalysts in the next 14 days.">
                {brief.upcoming_catalysts.map((c, i) => (
                  <div key={i} className="flex items-start gap-3 px-4 py-2.5">
                    <span className="text-[12px] font-bold text-slate-600 w-16 shrink-0">
                      {new Date(c.event_date + 'T00:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}
                    </span>
                    <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded shrink-0 ${CAT_STYLE[c.catalyst_type] || CAT_STYLE.other}`}>
                      {c.catalyst_type.replace(/_/g, ' ')}
                    </span>
                    <p className="text-sm text-slate-700 leading-snug flex-1">{c.title}</p>
                  </div>
                ))}
              </Section>
            </div>

            {/* New coverage (full width) */}
            <Section title="New high-priority coverage" icon={Sparkles} onMore={() => onSwitchMode('news')}
              empty={brief.new_articles.length === 0} emptyText="No new high-priority articles since last login.">
              {brief.new_articles.map((a) => (
                <a key={a.id} href={a.url || undefined} target="_blank" rel="noreferrer"
                  className="flex items-start gap-3 px-4 py-2.5 hover:bg-brand-50 transition-colors">
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-semibold text-slate-700 leading-snug">{a.title}</p>
                    <p className="text-xs text-slate-400">
                      {[a.source_name, a.event_type?.replace(/_/g, ' '), a.indication].filter(Boolean).join(' · ')}
                    </p>
                  </div>
                  <ExternalLink className="w-3.5 h-3.5 text-slate-300 mt-1 shrink-0" />
                </a>
              ))}
            </Section>
          </div>
        )}
      </div>
    </div>
  );
}

// One "What changed" row. `muted` styles the academic/other items revealed by
// the toggle; a collapsed near-duplicate cluster shows a "+N similar" chip.
function SignalRow({ s, muted }: { s: BriefSignal; muted?: boolean }) {
  const extra = (s.cluster_size ?? 1) - 1;
  return (
    <a href={s.url || undefined} target={s.url ? '_blank' : undefined} rel="noreferrer"
      className={`block px-4 py-2.5 ${s.url ? 'hover:bg-brand-50' : ''} transition-colors`}>
      <div className="flex items-center gap-2">
        <span className="text-[10px] uppercase tracking-wider font-bold text-slate-400">{s.signal_type.replace(/_/g, ' ')}</span>
        <span className="text-[11px] text-slate-400">score {s.score.toFixed(1)}</span>
        {extra > 0 && (
          <span className="text-[10px] font-semibold text-slate-500 bg-slate-100 rounded-full px-1.5 py-px">
            +{extra} similar
          </span>
        )}
      </div>
      <p className={`text-sm font-semibold leading-snug ${muted ? 'text-slate-500' : 'text-slate-700'}`}>{s.title}</p>
      {s.why && <p className="text-xs text-slate-400 line-clamp-1">{s.why}</p>}
    </a>
  );
}

function Stat({ label, sub, value, icon: Icon, onClick, accent }: {
  label: string; sub?: string; value: number; icon: typeof Radar; onClick: () => void; accent?: boolean;
}) {
  return (
    <button onClick={onClick}
      className={`text-left bg-white border rounded-xl p-4 hover:shadow-sm transition-shadow ${accent ? 'border-amber-200' : 'border-slate-200'}`}>
      <div className="flex items-center justify-between">
        <Icon className={`w-4 h-4 ${accent ? 'text-amber-500' : 'text-brand'}`} />
        <span className="text-2xl font-bold text-slate-800 tabular-nums">{value}</span>
      </div>
      <p className="text-xs text-slate-400 mt-1">{label}</p>
      {sub && <p className="text-micro text-slate-400/80 mt-0.5">{sub}</p>}
    </button>
  );
}

function Section({ title, icon: Icon, onMore, empty, emptyText, children }: {
  title: string; icon: typeof Radar; onMore: () => void;
  empty: boolean; emptyText: string; children: React.ReactNode;
}) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-100">
        <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
          <Icon className="w-4 h-4 text-brand" /> {title}
        </h2>
        <button onClick={onMore} className="text-xs font-semibold text-brand hover:text-brand-dark">View all →</button>
      </div>
      {empty ? (
        <p className="text-sm text-slate-400 px-4 py-6 text-center">{emptyText}</p>
      ) : (
        <div className="divide-y divide-slate-50">{children}</div>
      )}
    </div>
  );
}
