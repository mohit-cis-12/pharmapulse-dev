// Manage Alert Recipients — the email list for a feed's alerts.
import { useCallback, useEffect, useState } from 'react';
import { Plus, Search, Trash2, UserPlus } from 'lucide-react';
import { newsApi, type Recipient } from './api';
import { Loading, ErrorState, EmptyState, feedLabel } from './components';

export function RecipientsPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
  const [rows, setRows] = useState<Recipient[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);
  const [email, setEmail] = useState('');
  const [hidden, setHidden] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.recipients(indication)
      .then(setRows)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [indication]);

  useEffect(() => { load(); }, [load]);

  const add = async () => {
    if (!email.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await newsApi.addRecipient(indication, { email: email.trim(), hidden });
      setEmail(''); setHidden(false); setAdding(false);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not add recipient');
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string) => {
    setBusy(true);
    try {
      await newsApi.deleteRecipient(indication, id);
      setRows((r) => (r ? r.filter((x) => x.id !== id) : r));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not remove recipient');
    } finally {
      setBusy(false);
    }
  };

  const filtered = (rows ?? []).filter(
    (r) => !search || r.email.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-3xl mx-auto px-8 py-8">
      <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="Manage Alert Recipients" />

      <div className="flex items-start justify-between gap-4 mt-3">
        <h1 className="text-[22px] font-extrabold text-brand-dark tracking-tight">
          Alert Recipients for {feedLabel(indication)}
        </h1>
        <button
          onClick={() => setAdding((v) => !v)}
          className="flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold rounded-lg bg-brand text-white hover:bg-brand-hover shrink-0"
        >
          <Plus className="w-3.5 h-3.5" /> Add Recipients
        </button>
      </div>

      {error && <ErrorState message={error} />}

      {adding && (
        <div className="mt-4 flex items-center gap-2 p-3 bg-white border border-slate-200 rounded-lg">
          <input
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && add()}
            placeholder="name@company.com"
            className="flex-1 text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand"
          />
          <label className="flex items-center gap-1.5 text-[12px] text-slate-500">
            <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} />
            Hidden (BCC)
          </label>
          <button
            onClick={add} disabled={busy}
            className="px-3 py-2 text-[13px] font-semibold rounded-md bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
          >
            Add
          </button>
        </div>
      )}

      <div className="relative mt-4 mb-3">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search recipients"
          className="w-full pl-9 pr-3 py-2.5 text-sm bg-white border border-slate-200 rounded-lg outline-none focus:border-brand"
        />
      </div>

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-4 py-2.5 bg-brand-50 text-[12px] font-bold text-brand-dark uppercase tracking-wide">
          Email
        </div>
        {loading && <Loading label="Loading recipients…" />}
        {!loading && filtered.length === 0 && (
          <EmptyState
            title="No recipients yet"
            hint="Add the colleagues who should receive this feed's alerts."
          />
        )}
        {!loading && filtered.map((r) => (
          <div key={r.id} className="flex items-center justify-between gap-3 px-4 py-3 border-t border-slate-100">
            <span className="text-[14px] text-slate-700">{r.email}</span>
            <div className="flex items-center gap-3">
              {r.role && (
                <span className="text-[11px] font-semibold text-slate-500 bg-slate-100 px-2 py-0.5 rounded">
                  {r.role.replace(/_/g, ' ')}
                </span>
              )}
              {r.hidden && (
                <span className="text-[11px] font-semibold text-slate-500 bg-slate-100 px-2 py-0.5 rounded">
                  Hidden
                </span>
              )}
              <button
                onClick={() => remove(r.id)} disabled={busy}
                className="text-slate-300 hover:text-red-500 disabled:opacity-40"
                title="Remove"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          </div>
        ))}
      </div>
      </div>
    </div>
  );
}

export function Breadcrumb({
  indication, onHome, onOpenFeed, crumb,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
  crumb: string;
}) {
  return (
    <div className="flex items-center gap-1.5 text-[13px] flex-wrap">
      <button onClick={onHome} className="text-brand font-medium hover:underline">News</button>
      <span className="text-slate-300">›</span>
      <button onClick={() => onOpenFeed(indication)} className="text-brand font-medium hover:underline">
        {feedLabel(indication)}
      </button>
      <span className="text-slate-300">›</span>
      <span className="text-slate-500">{crumb}</span>
    </div>
  );
}
