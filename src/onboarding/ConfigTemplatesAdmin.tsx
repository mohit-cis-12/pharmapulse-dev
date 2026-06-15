// Config-template admin + inheritance-diff viewer (P3-A7/A8 UI).
// Lists the disease-class templates and, for a selected class, shows per-kind how it overrides its
// parent (the A8 inheritance diff). Read-only here; consumes the /config-templates API.
import { useEffect, useState } from 'react';
import { Layers, Loader2, RefreshCw } from 'lucide-react';
import {
  listTemplates, templateDiff, type TemplateDiff, type TemplateItem,
} from './api';

function pretty(v: unknown): string {
  try { return JSON.stringify(v, null, 2); } catch { return String(v); }
}

export default function ConfigTemplatesAdmin() {
  const [items, setItems] = useState<TemplateItem[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [diff, setDiff] = useState<TemplateDiff | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = () => {
    setLoading(true);
    setError(null);
    listTemplates()
      .then((rows) => setItems(rows))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  };

  useEffect(refresh, []);

  useEffect(() => {
    if (!selected) { setDiff(null); return; }
    templateDiff(selected)
      .then((d) => setDiff(d))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [selected]);

  return (
    <div className="p-4 space-y-4">
      <div className="flex items-center gap-2">
        <Layers className="w-5 h-5 text-slate-500" />
        <h2 className="text-lg font-semibold">Config templates</h2>
        <button onClick={refresh} className="ml-auto inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900">
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />} Refresh
        </button>
      </div>
      {error && <div className="rounded bg-red-50 text-red-700 text-sm px-3 py-2">{error}</div>}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="border rounded divide-y">
          {items.length === 0 && !loading && (
            <div className="p-3 text-sm text-slate-500">No config templates yet.</div>
          )}
          {items.map((t) => (
            <button
              key={t.class_key}
              onClick={() => setSelected(t.class_key)}
              className={`w-full text-left p-3 hover:bg-slate-50 ${selected === t.class_key ? 'bg-slate-100' : ''}`}
            >
              <div className="font-medium">{t.label} <span className="text-slate-400 font-normal">({t.class_key})</span></div>
              <div className="text-xs text-slate-500">
                {t.parent_class_key ? `parent: ${t.parent_class_key} · ` : ''}v{t.version} · {t.feed_count} feed(s) · {t.child_count} child class(es)
                {t.is_default ? ' · default' : ''}
              </div>
            </button>
          ))}
        </div>

        <div className="border rounded p-3">
          {!selected && <div className="text-sm text-slate-500">Select a class to see its inheritance diff.</div>}
          {diff && (
            <div className="space-y-3">
              <div className="text-sm text-slate-600">
                <span className="font-medium">{diff.class_key}</span>
                {diff.parent_class_key ? <> overrides <span className="font-medium">{diff.parent_class_key}</span></> : ' (root class)'}
              </div>
              {Object.entries(diff.kinds).map(([kind, d]) => (
                <div key={kind} className="border rounded">
                  <div className={`px-3 py-1.5 text-sm font-medium flex items-center justify-between ${d.changed ? 'bg-amber-50 text-amber-800' : 'bg-slate-50 text-slate-500'}`}>
                    <span>{kind}</span>
                    <span className="text-xs">{d.changed ? 'overrides parent' : 'inherited'}</span>
                  </div>
                  {d.changed && (
                    <div className="grid grid-cols-2 gap-2 p-2 text-xs font-mono">
                      <pre className="overflow-auto bg-slate-50 p-2 rounded max-h-48">{pretty(d.parent)}</pre>
                      <pre className="overflow-auto bg-emerald-50 p-2 rounded max-h-48">{pretty(d.effective)}</pre>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
