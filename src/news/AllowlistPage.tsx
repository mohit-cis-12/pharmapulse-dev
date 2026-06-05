// Trusted Sources — the global allowlist of publishers ingestion will keep.
//
// When enabled, only articles whose URL host or publisher name matches a
// pattern are ingested; every syndicated / reiterated copy from an untrusted
// aggregator is dropped before AI enrichment. Applies to all feeds.
import { useCallback, useEffect, useState } from 'react';
import { Save, ShieldCheck } from 'lucide-react';
import { newsApi, type SourceAllowlist } from './api';
import { Loading, ErrorState, ChipSection } from './components';
import { Breadcrumb } from './RecipientsPage';

export function AllowlistPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [cfg, setCfg] = useState<SourceAllowlist | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.sourceAllowlist()
      .then(setCfg)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { load(); }, [load]);

  const patch = (p: Partial<SourceAllowlist>) => {
    setCfg((c) => (c ? { ...c, ...p } : c));
    setSaved(false);
  };

  const save = async () => {
    if (!cfg) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await newsApi.saveSourceAllowlist(cfg);
      setCfg(updated);
      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-3xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Trusted sources" />

        <h1 className="text-[22px] font-extrabold text-brand-dark tracking-tight mt-3">
          Trusted Sources
        </h1>
        <p className="text-sm text-slate-500 mt-1">
          A global allowlist of publishers worth ingesting — newswires,
          regulators, trial registries, original trade press and company
          sites. When on, syndicated copies from untrusted aggregators are
          dropped before AI enrichment, which cuts cost. Applies to every feed.
        </p>

        {error && <ErrorState message={error} />}
        {loading && <Loading label="Loading trusted sources…" />}

        {cfg && !loading && (
          <div className="mt-5 space-y-5">
            {/* Enabled toggle */}
            <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
              <div className="px-5 py-3 bg-brand-50 flex items-center gap-2">
                <span className="text-brand"><ShieldCheck className="w-4 h-4" /></span>
                <div>
                  <h3 className="text-[14px] font-bold text-brand-dark">Allowlist filter</h3>
                  <p className="text-[12px] text-slate-500">
                    Restrict ingestion to the trusted publishers below.
                  </p>
                </div>
              </div>
              <div className="p-5">
                <label className="flex items-center gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={cfg.enabled}
                    onChange={(e) => patch({ enabled: e.target.checked })}
                    className="w-4 h-4 accent-brand"
                  />
                  <span className="text-[13px] text-slate-700">
                    {cfg.enabled
                      ? 'On — only articles from the publishers below are ingested.'
                      : 'Off — every publisher is ingested (only the blocklist applies).'}
                  </span>
                </label>
              </div>
            </div>

            <ChipSection
              icon={<ShieldCheck className="w-4 h-4" />}
              title="Trusted publishers"
              hint="Domains or publisher names to keep (e.g. prnewswire.com, fda.gov). An article passes if its URL or publisher matches any entry. ir./investor. company subdomains are always allowed."
              placeholder="Add a domain or publisher… (e.g. globenewswire.com)"
              values={cfg.patterns}
              onChange={(v) => patch({ patterns: v })}
            />

            {/* Save */}
            <div className="flex items-center justify-end gap-3">
              {saved && <span className="text-[13px] text-emerald-600 font-medium">Saved ✓</span>}
              <button
                onClick={save}
                disabled={busy}
                className="flex items-center gap-1.5 px-5 py-2.5 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
              >
                <Save className="w-3.5 h-3.5" /> {busy ? 'Saving…' : 'Save Trusted Sources'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
