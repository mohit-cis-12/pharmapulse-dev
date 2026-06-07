// Duplicate-cluster review (Plan.txt C46) — shows the semantic-dedup decisions:
// each primary article and the items collapsed into it (URL / content / semantic).
import { useEffect, useState } from 'react';
import { Loader2, Copy, ExternalLink } from 'lucide-react';
import { api, type DedupClusters } from '../api';

const LEVEL_STYLE: Record<string, string> = {
  url: 'bg-slate-100 text-slate-600',
  content: 'bg-amber-100 text-amber-700',
  semantic: 'bg-violet-100 text-violet-700',
};

export function DuplicatesView() {
  const [data, setData] = useState<DedupClusters | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.dedupClusters(50)
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load'))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div>
      <div className="mb-5">
        <h1 className="text-lg font-bold text-slate-800 flex items-center gap-2"><Copy className="w-5 h-5 text-brand" /> Duplicate clusters</h1>
        <p className="text-sm text-slate-400">Republished / paraphrased coverage collapsed into one primary. {data ? `${data.cluster_count} clusters.` : ''}</p>
      </div>

      {loading && <div className="flex justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>}
      {error && <div className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2">{error}</div>}

      {data && data.clusters.length === 0 && !loading && (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">No duplicate clusters found.</div>
      )}

      <div className="space-y-3">
        {data?.clusters.map((c) => (
          <div key={c.primary.id} className="bg-white border border-slate-200 rounded-xl p-4">
            <div className="flex items-center gap-2 mb-2">
              <span className="text-[10px] uppercase tracking-wider font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded">primary</span>
              <a href={c.primary.url || undefined} target="_blank" rel="noreferrer" className="text-sm font-bold text-slate-800 hover:text-brand inline-flex items-start gap-1">
                {c.primary.title || '(untitled)'}<ExternalLink className="w-3 h-3 mt-0.5 text-slate-300 shrink-0" />
              </a>
              <span className="text-xs text-slate-400 ml-auto">{c.count} duplicate{c.count === 1 ? '' : 's'}</span>
            </div>
            <ul className="space-y-1 pl-3 border-l-2 border-slate-100">
              {c.duplicates.map((d) => (
                <li key={d.id} className="flex items-center gap-2 text-[13px]">
                  <span className={`text-[9px] uppercase font-bold px-1 py-0.5 rounded ${LEVEL_STYLE[d.dedup_level || ''] || 'bg-slate-100 text-slate-500'}`}>
                    {d.dedup_level || 'dup'}{d.similarity ? ` ${Math.round(d.similarity * 100)}%` : ''}
                  </span>
                  <a href={d.url || undefined} target="_blank" rel="noreferrer" className="text-slate-600 hover:text-brand truncate">{d.title || '(untitled)'}</a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
}
