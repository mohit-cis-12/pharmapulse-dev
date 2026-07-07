// CI Scientists Live — AUDIO transcription-engine settings (DOCS 17 §7B).
// The audio modality is separate from the chat LLMs (AiModelsSettings): pick the
// engine (Gemini whole-file / OpenAI / Groq / local Whisper) per role, with key,
// fallback, cost and a Test button. medical_congress + embargo events force Local
// automatically (compliance) regardless of what's set here.
import { useCallback, useEffect, useState } from 'react';
import { Sparkles, Cpu, Zap, Server, Save, Radio, CheckCircle2, XCircle, Loader2 } from 'lucide-react';
import {
  newsApi, type TranscriptionRole, type TranscriptionRoleName,
  type TranscriptionRoleUpdate, type TranscriptionSettings, type TranscriptionProbe,
} from './api';
import { Loading, ErrorState } from './components';

const ENGINE_ICON: Record<string, React.ReactNode> = {
  gemini: <Sparkles className="w-4 h-4" />,
  openai: <Cpu className="w-4 h-4" />,
  groq: <Zap className="w-4 h-4" />,
  faster_whisper: <Server className="w-4 h-4" />,
};
const CUSTOM = '__custom__';

export function LiveTranscriptionSettings() {
  const [data, setData] = useState<TranscriptionSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true); setError(null);
    newsApi.transcriptionSettings().then(setData).catch((e) => setError(e.message)).finally(() => setLoading(false));
  }, []);
  useEffect(() => { load(); }, [load]);

  return (
    <div>
      <p className="text-sm text-slate-500 mb-5">
        Which speech engine transcribes a captured call. <b>Gemini whole-file</b> is the default —
        it transcribes and structures in one call. Local Whisper is always the fallback and is
        forced automatically for medical-congress / embargoed events so audio never leaves this box.
      </p>
      {error && <ErrorState message={error} />}
      {loading && <Loading label="Loading transcription settings…" />}
      {data && !loading && (
        <div className="space-y-5">
          <EngineCard title="Primary transcription" subtitle="The engine that produces the shipped transcript + structure (post-call)."
            role="primary" data={data} onSaved={(r) => setData((d) => (d ? { ...d, primary: r } : d))} />
          <EngineCard title="Live pane (during the call)" subtitle="The lightweight follow-along transcript shown live in the Studio. Local-only for now."
            role="live" data={data} onSaved={(r) => setData((d) => (d ? { ...d, live: r } : d))} />
        </div>
      )}
    </div>
  );
}

function EngineCard({ title, subtitle, role, data, onSaved }: {
  title: string; subtitle: string; role: TranscriptionRoleName;
  data: TranscriptionSettings; onSaved: (r: TranscriptionRole) => void;
}) {
  const current = data[role];
  const engines = data.engines[role] ?? [];
  const [engine, setEngine] = useState(current.engine);
  const [model, setModel] = useState(current.model);
  const [endpoint, setEndpoint] = useState(current.endpoint);
  const [fallback, setFallback] = useState<string>(current.fallback_engine ?? '');
  const [apiKey, setApiKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [probe, setProbe] = useState<TranscriptionProbe | null>(null);
  const [probing, setProbing] = useState(false);

  const isLocal = engine === 'faster_whisper';
  const models = data.models[engine] ?? [];
  const [freeText, setFreeText] = useState(models.length > 0 && !models.includes(current.model));

  const switchEngine = (next: string) => {
    setEngine(next); setSaved(false); setProbe(null);
    const opts = data.models[next] ?? [];
    if (!opts.includes(model)) { setModel(opts[0] ?? ''); setFreeText(false); }
  };

  const body = (): TranscriptionRoleUpdate => ({
    engine, model: model.trim(), endpoint: endpoint.trim(),
    fallback_engine: fallback || null, params: current.params ?? {}, api_key: apiKey.trim(),
  });

  const save = async () => {
    setBusy(true); setErr(null);
    try { onSaved(await newsApi.saveTranscriptionRole(role, body())); setApiKey(''); setSaved(true); setTimeout(() => setSaved(false), 2500); }
    catch (e) { setErr(e instanceof Error ? e.message : 'Could not save'); } finally { setBusy(false); }
  };
  const test = async () => {
    setProbing(true); setProbe(null);
    try { setProbe(await newsApi.testTranscriptionRole(role, body())); }
    catch (e) { setProbe({ ok: false, detail: e instanceof Error ? e.message : 'failed', engine, latency_ms: null }); }
    finally { setProbing(false); }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      <div className="px-5 py-3 bg-brand-50 flex items-center gap-2">
        <span className="text-brand"><Radio className="w-4 h-4" /></span>
        <div>
          <h3 className="text-[14px] font-bold text-brand-dark">{title}</h3>
          <p className="text-[12px] text-slate-500">{subtitle}</p>
        </div>
      </div>
      <div className="p-5 space-y-4">
        <div>
          <label className="text-[12px] font-semibold text-slate-500">Engine</label>
          <div className="mt-1.5 grid grid-cols-2 gap-2">
            {engines.map((e) => (
              <label key={e} data-testid={`tc-${role}-engine-${e}`}
                className={`flex items-start gap-2 p-3 rounded-lg border-2 cursor-pointer transition-colors ${engine === e ? 'border-brand bg-brand-50/50' : 'border-slate-200 hover:border-slate-300'}`}>
                <input type="radio" name={`tc-${role}`} checked={engine === e} onChange={() => switchEngine(e)} className="mt-0.5 accent-brand" />
                <span className="min-w-0">
                  <span className="flex items-center gap-1.5 text-[13px] font-semibold text-slate-800">{ENGINE_ICON[e]} {e}</span>
                  <span className="block text-[11px] text-slate-500 mt-0.5">{data.labels[e] ?? ''}</span>
                  <span className="block text-[10px] text-slate-400 mt-0.5">{(data.cost_rates[e] ?? 0) === 0 ? 'Free (local)' : `~$${data.cost_rates[e]}/hr (est.)`}</span>
                </span>
              </label>
            ))}
          </div>
        </div>

        <div>
          <label className="text-[12px] font-semibold text-slate-500">Model</label>
          {models.length > 0 && !freeText ? (
            <select value={models.includes(model) ? model : CUSTOM}
              onChange={(e) => { const v = e.target.value; setSaved(false); if (v === CUSTOM) { setFreeText(true); setModel(''); } else setModel(v); }}
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand bg-white">
              {models.map((m) => <option key={m} value={m}>{m}</option>)}
              <option value={CUSTOM}>Custom…</option>
            </select>
          ) : (
            <input value={model} onChange={(e) => { setModel(e.target.value); setSaved(false); }} placeholder="model id"
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono" />
          )}
        </div>

        {(engine === 'groq' || engine === 'openai') && (
          <div>
            <label className="text-[12px] font-semibold text-slate-500">Endpoint (base URL, optional)</label>
            <input value={endpoint} onChange={(e) => { setEndpoint(e.target.value); setSaved(false); }} placeholder="https://api.groq.com/openai/v1"
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono text-xs" />
          </div>
        )}

        {!isLocal && (
          <div>
            <label className="text-[12px] font-semibold text-slate-500">
              API key {current.has_api_key && <span className="text-emerald-600 font-normal">— a key is saved</span>}
            </label>
            <input type="password" value={apiKey} onChange={(e) => { setApiKey(e.target.value); setSaved(false); }}
              placeholder={current.has_api_key ? 'Leave blank to keep the saved key' : 'Paste key, or leave blank to use the .env key'}
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono" />
          </div>
        )}

        <div>
          <label className="text-[12px] font-semibold text-slate-500">If unavailable, fall back to</label>
          <select value={fallback} onChange={(e) => { setFallback(e.target.value); setSaved(false); }}
            className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand bg-white">
            <option value="">(none — local Whisper is always the final safety net)</option>
            {engines.filter((e) => e !== engine).map((e) => <option key={e} value={e}>{e}</option>)}
          </select>
        </div>

        {err && <div className="text-[12px] text-red-600 bg-red-50 border border-red-100 rounded-md px-3 py-2">{err}</div>}

        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <button onClick={test} disabled={probing} data-testid={`tc-${role}-test`}
              className="flex items-center gap-1.5 px-3 py-2 text-[12px] font-semibold rounded-lg border border-slate-200 text-slate-600 hover:border-slate-300 disabled:opacity-40">
              {probing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null} Test connection
            </button>
            {probe && (
              <span data-testid={`tc-${role}-probe`} className={`flex items-center gap-1 text-[12px] font-semibold ${probe.ok ? 'text-emerald-600' : 'text-amber-600'}`}>
                {probe.ok ? <CheckCircle2 className="w-4 h-4" /> : <XCircle className="w-4 h-4" />} {probe.detail}
              </span>
            )}
          </div>
          <div className="flex items-center gap-3">
            {saved && <span className="text-[13px] text-emerald-600 font-medium">Saved ✓</span>}
            <button onClick={save} disabled={busy} data-testid={`tc-${role}-save`}
              className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40">
              <Save className="w-3.5 h-3.5" /> {busy ? 'Saving…' : 'Save'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
