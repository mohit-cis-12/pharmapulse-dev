// CI Scientists Live — ship dialog (DOCS 10 ShipDialog / 09). Publishes the
// FINAL artifact into the news feed as a content_type='event_capture' article.
// feed_keys default to the event's; the backend re-validates ⊆ caller-visible.
import { useState } from 'react';
import { X, Send, Loader2 } from 'lucide-react';
import { liveApi, type LiveConfig, type ArtifactFull, type ShipResult } from './api';

export function ShipDialog({ config, artifact, isReship, onClose, onShipped }: {
  config: LiveConfig;
  artifact: ArtifactFull;
  isReship: boolean;
  onClose: () => void;
  onShipped: (r: ShipResult) => void;
}) {
  const ev = artifact.event;
  const meta = (artifact.artifact.llm_meta ?? {}) as { summary?: { headline?: string } };
  const [headline, setHeadline] = useState(meta.summary?.headline || ev.title);
  const [feedKeys, setFeedKeys] = useState<string[]>(ev.feed_keys);
  const [materiality, setMateriality] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = (k: string) =>
    setFeedKeys((cur) => (cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k]));

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const body = {
        feed_keys: feedKeys,
        headline: headline.trim(),
        event_type: ev.event_type,
        materiality_override: materiality ? Number(materiality) : null,
        artifact_version: artifact.artifact.version,
      };
      const r = isReship ? await liveApi.reship(ev.id, body) : await liveApi.ship(ev.id, body);
      onShipped(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Ship failed');
    } finally {
      setBusy(false);
    }
  };

  const canShip = headline.trim().length > 0 && feedKeys.length > 0 && !busy;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onClick={onClose}>
      <div data-testid="ship-dialog" className="bg-surface rounded-2xl shadow-xl w-full max-w-lg" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-6 py-4 border-b border-border-subtle">
          <h2 className="text-base font-bold text-text-primary">{isReship ? 'Re-ship to the feed' : 'Ship to the feed'}</h2>
          <button onClick={onClose} className="text-text-muted hover:text-text-secondary"><X className="w-5 h-5" /></button>
        </div>

        <div className="px-6 py-5 space-y-4">
          <div>
            <label className="text-meta font-semibold text-text-muted uppercase tracking-wide">Headline</label>
            <input data-testid="ship-headline" value={headline} onChange={(e) => setHeadline(e.target.value)}
                   className="mt-1 w-full text-body border border-border-subtle rounded-lg px-3 py-2 focus:outline-none focus:border-indigo-400" />
          </div>

          <div>
            <label className="text-meta font-semibold text-text-muted uppercase tracking-wide">Feeds</label>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {config.feed_keys.map((f) => {
                const on = feedKeys.includes(f.key);
                return (
                  <button key={f.key} onClick={() => toggle(f.key)} data-testid={`ship-feed-${f.key}`}
                          className={`text-meta font-semibold px-2.5 py-1 rounded-full border ${on
                            ? 'bg-brand-50 text-brand border-brand/30'
                            : 'bg-surface text-text-secondary border-border-subtle hover:border-border-subtle'}`}>
                    {f.key}
                  </button>
                );
              })}
            </div>
          </div>

          <div>
            <label className="text-meta font-semibold text-text-muted uppercase tracking-wide">Materiality override (optional)</label>
            <input data-testid="ship-materiality" type="number" min={0} max={100} value={materiality}
                   onChange={(e) => setMateriality(e.target.value)} placeholder="auto"
                   className="mt-1 w-32 text-body border border-border-subtle rounded-lg px-3 py-2 focus:outline-none focus:border-indigo-400" />
          </div>

          {error && <div className="text-body text-red-600 bg-red-50 border border-red-100 rounded-lg px-3 py-2">{error}</div>}
        </div>

        <div className="flex items-center justify-end gap-2 px-6 py-4 border-t border-border-subtle">
          <button onClick={onClose} className="px-4 py-2 text-body font-semibold rounded-lg border border-border-subtle text-text-secondary hover:border-border-subtle">Cancel</button>
          <button data-testid="ship-submit" onClick={submit} disabled={!canShip}
                  className="flex items-center gap-1.5 px-4 py-2 text-body font-bold rounded-lg bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50 disabled:cursor-not-allowed">
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
            {isReship ? 'Re-ship' : 'Ship it'}
          </button>
        </div>
      </div>
    </div>
  );
}
