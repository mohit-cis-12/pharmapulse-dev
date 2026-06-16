// Indication registry control panel — manage EVERY indication from the UI, no backend access needed.
// List + filter, edit (label / CT.gov query / tier / config-template class), lifecycle (deprecate /
// reinstate / merge / delete), and bind the disease ontology term (MONDO) via search. Consumes the
// /therapy-areas + /ontology APIs (all admin-gated). Pairs with the Onboard wizard (which CREATES new
// indications); this panel MANAGES the ones that exist.
import { useEffect, useMemo, useState } from 'react';
import {
  Activity, Check, GitMerge, Link2, Loader2, Pencil, RefreshCw, Search, Trash2, X,
} from 'lucide-react';
import {
  listIndications, updateIndication, mergeIndication, deleteIndication, searchOntologyTerms,
  type IndicationItem, type IndicationPatch, type OntologyTermLite,
} from './api';

const TIERS = ['hot', 'standard', 'longtail', 'paused'];

function Badge({ text, tone }: { text: string; tone: 'green' | 'amber' | 'red' | 'slate' | 'blue' }) {
  const tones: Record<string, string> = {
    green: 'bg-green-100 text-green-800', amber: 'bg-amber-100 text-amber-800',
    red: 'bg-red-100 text-red-700', slate: 'bg-slate-100 text-slate-600', blue: 'bg-blue-100 text-blue-800',
  };
  return <span className={`inline-block px-2 py-0.5 rounded text-xs font-medium ${tones[tone]}`}>{text}</span>;
}

function onboardingTone(s: string | null): 'green' | 'amber' | 'red' | 'slate' | 'blue' {
  if (s === 'live') return 'green';
  if (s === 'failed') return 'red';
  if (s === 'backfilling' || s === 'activating') return 'amber';
  if (s === 'draft') return 'slate';
  return 'blue';
}

export default function IndicationsAdmin() {
  const [items, setItems] = useState<IndicationItem[]>([]);
  const [q, setQ] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [editKey, setEditKey] = useState<string | null>(null);

  const refresh = () => {
    setLoading(true); setError(null);
    listIndications()
      .then(setItems)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  };
  useEffect(refresh, []);

  const filtered = useMemo(() => {
    const t = q.trim().toLowerCase();
    if (!t) return items;
    return items.filter((i) => i.key.toLowerCase().includes(t) || i.label.toLowerCase().includes(t));
  }, [items, q]);

  // optimistic single-field patch (tier / status), with rollback on error
  const apply = async (key: string, body: IndicationPatch) => {
    setBusyKey(key); setError(null);
    try {
      const updated = await updateIndication(key, body);
      setItems((rows) => rows.map((r) => (r.key === key ? updated : r)));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally { setBusyKey(null); }
  };

  return (
    <div className="p-4 space-y-4">
      <div className="flex items-center gap-2">
        <Activity className="w-5 h-5 text-slate-500" />
        <h2 className="text-lg font-semibold">Manage indications</h2>
        <div className="ml-auto flex items-center gap-2">
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-2 top-2.5" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter…"
              className="pl-7 pr-2 py-1.5 text-sm border rounded w-44" />
          </div>
          <button onClick={refresh} className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900">
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />} Refresh
          </button>
        </div>
      </div>
      {error && <div className="rounded bg-red-50 text-red-700 text-sm px-3 py-2">{error}</div>}

      <div className="border rounded overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-slate-500 text-xs uppercase">
            <tr>
              <th className="text-left px-3 py-2">Indication</th>
              <th className="text-left px-3 py-2">Onboarding</th>
              <th className="text-left px-3 py-2">Lifecycle</th>
              <th className="text-left px-3 py-2">Tier</th>
              <th className="text-left px-3 py-2">Ontology</th>
              <th className="text-right px-3 py-2">Manage</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {filtered.length === 0 && !loading && (
              <tr><td colSpan={6} className="px-3 py-6 text-center text-slate-500">No indications. Use the Onboard tab to add one.</td></tr>
            )}
            {filtered.map((it) => {
              const deprecated = it.status === 'deprecated';
              return (
                <>
                  <tr key={it.key} className={deprecated ? 'bg-red-50/40' : ''}>
                    <td className="px-3 py-2">
                      <div className="font-medium text-slate-900">{it.key}</div>
                      <div className="text-slate-500 text-xs">{it.label}</div>
                    </td>
                    <td className="px-3 py-2"><Badge text={it.onboarding_status ?? '—'} tone={onboardingTone(it.onboarding_status)} /></td>
                    <td className="px-3 py-2">
                      {deprecated
                        ? <button disabled={busyKey === it.key} onClick={() => apply(it.key, { status: 'active' })}
                            className="text-xs text-green-700 hover:underline">Reinstate</button>
                        : <button disabled={busyKey === it.key} onClick={() => apply(it.key, { status: 'deprecated' })}
                            className="text-xs text-red-600 hover:underline">Deprecate</button>}
                      {!it.enabled && !deprecated && <span className="ml-2 text-xs text-slate-400">(disabled)</span>}
                    </td>
                    <td className="px-3 py-2">
                      <select value={it.activity_tier ?? 'standard'} disabled={busyKey === it.key}
                        onChange={(e) => apply(it.key, { activity_tier: e.target.value })}
                        className="text-sm border rounded px-1 py-0.5">
                        {TIERS.map((t) => <option key={t} value={t}>{t}</option>)}
                      </select>
                    </td>
                    <td className="px-3 py-2">
                      {it.ontology_term_id
                        ? <Badge text="bound" tone="green" />
                        : <span className="text-xs text-slate-400">unbound</span>}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <button onClick={() => setEditKey(editKey === it.key ? null : it.key)}
                        className="inline-flex items-center gap-1 text-xs text-blue-700 hover:underline">
                        <Pencil className="w-3.5 h-3.5" /> {editKey === it.key ? 'Close' : 'Edit'}
                      </button>
                    </td>
                  </tr>
                  {editKey === it.key && (
                    <tr key={`${it.key}-edit`}><td colSpan={6} className="px-3 py-3 bg-slate-50">
                      <EditPanel item={it} busy={busyKey === it.key}
                        onSave={(body) => apply(it.key, body)}
                        onMerge={async (into) => { setBusyKey(it.key); try { await mergeIndication(it.key, into); setEditKey(null); refresh(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusyKey(null); } }}
                        onDelete={async () => { setBusyKey(it.key); try { await deleteIndication(it.key); setEditKey(null); refresh(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusyKey(null); } }}
                        allKeys={items.map((x) => x.key).filter((k) => k !== it.key)} />
                    </td></tr>
                  )}
                </>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-slate-400">
        Everything here is registry-driven — edits take effect with no deploy. Deprecate is the engine
        off-switch (drops the indication from fetch/sync/alerts uniformly); reinstate is the inverse.
      </p>
    </div>
  );
}

// Per-indication edit drawer: label / CT.gov query / config class, ontology bind, merge, delete.
function EditPanel({ item, busy, onSave, onMerge, onDelete, allKeys }: {
  item: IndicationItem; busy: boolean;
  onSave: (b: IndicationPatch) => void;
  onMerge: (into: string) => void;
  onDelete: () => void;
  allKeys: string[];
}) {
  const [label, setLabel] = useState(item.label);
  const [query, setQuery] = useState(item.ct_gov_query ?? '');
  const [tmpl, setTmpl] = useState(item.config_template_key ?? '');
  const [mergeInto, setMergeInto] = useState('');
  const [confirmDel, setConfirmDel] = useState(false);

  // ontology search/bind
  const [oq, setOq] = useState('');
  const [hits, setHits] = useState<OntologyTermLite[]>([]);
  const [searching, setSearching] = useState(false);
  const doSearch = () => {
    if (!oq.trim()) return;
    setSearching(true);
    searchOntologyTerms(oq).then(setHits).catch(() => setHits([])).finally(() => setSearching(false));
  };

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      <div className="space-y-2">
        <label className="block text-xs text-slate-500">Label</label>
        <input value={label} onChange={(e) => setLabel(e.target.value)} className="w-full text-sm border rounded px-2 py-1" />
        <label className="block text-xs text-slate-500">CT.gov condition query</label>
        <textarea value={query} onChange={(e) => setQuery(e.target.value)} rows={2}
          className="w-full text-sm border rounded px-2 py-1 font-mono" />
        <label className="block text-xs text-slate-500">Config-template class</label>
        <input value={tmpl} onChange={(e) => setTmpl(e.target.value)} placeholder="ci-default"
          className="w-full text-sm border rounded px-2 py-1" />
        <button disabled={busy} onClick={() => onSave({ label, ct_gov_query: query || null, config_template_key: tmpl || null })}
          className="inline-flex items-center gap-1 text-sm bg-blue-600 text-white px-3 py-1.5 rounded hover:bg-blue-700">
          {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />} Save changes
        </button>
      </div>

      <div className="space-y-3">
        <div>
          <label className="block text-xs text-slate-500 mb-1">Bind disease ontology (MONDO)</label>
          <div className="flex gap-1">
            <input value={oq} onChange={(e) => setOq(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') doSearch(); }}
              placeholder="search e.g. hepatocellular carcinoma" className="flex-1 text-sm border rounded px-2 py-1" />
            <button onClick={doSearch} className="text-sm border rounded px-2 hover:bg-slate-100">
              {searching ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
            </button>
          </div>
          <div className="mt-1 max-h-28 overflow-auto border rounded divide-y">
            {hits.map((h) => (
              <button key={h.term_id} disabled={busy} onClick={() => onSave({ ontology_term_id: h.term_id })}
                className="w-full text-left px-2 py-1 text-sm hover:bg-blue-50 flex items-center gap-1">
                <Link2 className="w-3.5 h-3.5 text-slate-400" /> {h.canonical_label}
              </button>
            ))}
            {hits.length === 0 && <div className="px-2 py-1 text-xs text-slate-400">No results yet — search above.</div>}
          </div>
          {item.ontology_term_id && (
            <div className="mt-1 text-xs text-green-700 flex items-center gap-1">
              <Check className="w-3 h-3" /> currently bound
              <button onClick={() => onSave({ ontology_term_id: null })} className="ml-1 text-slate-400 hover:text-red-600">unbind</button>
            </div>
          )}
        </div>

        <div className="border-t pt-2 flex flex-wrap items-center gap-2">
          <GitMerge className="w-4 h-4 text-slate-400" />
          <select value={mergeInto} onChange={(e) => setMergeInto(e.target.value)} className="text-sm border rounded px-1 py-1">
            <option value="">merge into…</option>
            {allKeys.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
          <button disabled={busy || !mergeInto} onClick={() => onMerge(mergeInto)}
            className="text-sm text-amber-700 hover:underline disabled:text-slate-300">Merge</button>

          <div className="ml-auto">
            {confirmDel
              ? <span className="inline-flex items-center gap-1 text-sm">
                  <span className="text-red-600">Delete {item.key}?</span>
                  <button disabled={busy} onClick={onDelete} className="text-red-600 hover:underline">Yes</button>
                  <button onClick={() => setConfirmDel(false)} className="text-slate-400 hover:underline"><X className="w-3.5 h-3.5" /></button>
                </span>
              : <button onClick={() => setConfirmDel(true)} className="inline-flex items-center gap-1 text-sm text-slate-400 hover:text-red-600">
                  <Trash2 className="w-3.5 h-3.5" /> Delete
                </button>}
          </div>
        </div>
      </div>
    </div>
  );
}
