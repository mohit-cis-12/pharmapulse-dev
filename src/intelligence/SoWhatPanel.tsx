// "So What?" brief panel (Plan.txt A3) — renders a grounded synthesis:
// KEY DEVELOPMENTS → IMPLICATIONS FOR US → RECOMMENDED ACTIONS, with the
// numbered SOURCES the [n] citations resolve to. Presentational only: the parent
// owns fetching (Intelligence tab + entity pages both reuse this).
import { type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import { Sparkles, Loader2, ExternalLink, Download, RefreshCw } from 'lucide-react';
import type { Synthesis } from './api';
import { exportToDocx } from '../services/docxExport';

const MD = {
  h2: ({ children }: { children?: ReactNode }) => (
    <h3 className="text-[13px] font-bold uppercase tracking-wider text-brand mt-4 mb-1.5 first:mt-0">{children}</h3>
  ),
  ul: ({ children }: { children?: ReactNode }) => <ul className="list-disc pl-5 space-y-1 text-sm text-slate-700">{children}</ul>,
  ol: ({ children }: { children?: ReactNode }) => <ol className="list-decimal pl-5 space-y-1 text-sm text-slate-700">{children}</ol>,
  li: ({ children }: { children?: ReactNode }) => <li className="leading-snug">{children}</li>,
  p: ({ children }: { children?: ReactNode }) => <p className="text-sm text-slate-700 my-1.5 leading-snug">{children}</p>,
  strong: ({ children }: { children?: ReactNode }) => <strong className="font-semibold text-slate-900">{children}</strong>,
};

export function SoWhatPanel({
  data,
  loading,
  error,
  onRefresh,
  refreshing,
}: {
  data: Synthesis | null;
  loading: boolean;
  error: string | null;
  onRefresh?: () => void;
  refreshing?: boolean;
}) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5">
      <div className="flex items-center justify-between gap-3 mb-3">
        <h2 className="text-sm font-bold text-slate-800 flex items-center gap-1.5">
          <Sparkles className="w-4 h-4 text-brand" /> So What?
          {data?.scope_label && <span className="text-xs font-normal text-slate-400">· {data.scope_label}</span>}
        </h2>
        <div className="flex items-center gap-3">
          {data && data.article_count > 0 && (
            <button onClick={() => void exportToDocx(data.markdown, `So What — ${data.scope_value}`)}
              className="flex items-center gap-1.5 text-xs font-semibold text-brand hover:text-brand-dark">
              <Download className="w-3.5 h-3.5" /> .docx
            </button>
          )}
          {onRefresh && (
            <button onClick={onRefresh} disabled={loading || refreshing}
              className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-brand disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${loading || refreshing ? 'animate-spin' : ''}`} /> Regenerate
            </button>
          )}
        </div>
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2">{error}</div>}

      {loading ? (
        <div className="flex items-center justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-brand" /></div>
      ) : !data ? (
        <p className="text-sm text-slate-400">No brief yet.</p>
      ) : (
        <>
          <div className="prose-sm max-w-none">
            <ReactMarkdown components={MD}>{data.markdown}</ReactMarkdown>
          </div>

          {data.sources.length > 0 && (
            <div className="mt-4 pt-3 border-t border-slate-100">
              <p className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-1.5">Sources</p>
              <ol className="space-y-1">
                {data.sources.map((s) => (
                  <li key={s.n} className="text-xs text-slate-500 flex gap-1.5">
                    <span className="font-bold text-slate-400 shrink-0">[{s.n}]</span>
                    <a href={s.url} target="_blank" rel="noreferrer" className="hover:text-brand inline-flex items-start gap-1 min-w-0">
                      <span className="truncate">{s.title}</span>
                      <ExternalLink className="w-3 h-3 mt-0.5 shrink-0 text-slate-300" />
                    </a>
                  </li>
                ))}
              </ol>
            </div>
          )}

          {(() => {
            // Evidence-strength cue — a 2-source brief shouldn't read as authoritative
            // as a 20-source one. Honest grounding signal for the director.
            const n = data.article_count;
            const s = n >= 8 ? { label: 'well-grounded', cls: 'bg-emerald-100 text-emerald-700' }
              : n >= 3 ? { label: 'moderate evidence', cls: 'bg-amber-100 text-amber-700' }
              : { label: 'thin evidence', cls: 'bg-rose-100 text-rose-700' };
            return (
              <div className="flex items-center gap-2 mt-3" data-testid="evidence-strength">
                <span className={`text-[10px] uppercase tracking-wider font-bold px-1.5 py-0.5 rounded ${s.cls}`}>{s.label}</span>
                <span className="text-[10px] text-slate-400">
                  {n} cited item{n === 1 ? '' : 's'} · last {data.days} days{data.model ? ` · ${data.model}` : ''}
                </span>
              </div>
            );
          })()}
        </>
      )}
    </div>
  );
}
