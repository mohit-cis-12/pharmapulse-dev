// AI Models — pick the provider + model for each backend AI process. One place
// for every LLM-powered feature (consolidated into the Admin home).
//
// Four independently-configured profiles, all persisted server-side via
// /ai-settings (ai_model_configs):
//   • collation — relevance gate + article summary (runs on every article).
//   • alert     — all generation: alerts, the Summarize hub, the morning brief,
//                 battlecards, So-What synthesis and the agent.
//   • scrape    — LLM page extraction when a site needs AI reading.
//   • embeddings — vector embeddings for semantic search & dedup (OpenAI/Voyage).
import { useCallback, useEffect, useState } from 'react';
import { Cpu, Server, Globe2, Bell, Save, Bot, Boxes, Mic, FileText } from 'lucide-react';
import {
  newsApi, type AiProvider, type AiProfile, type AiSettings, type AiProfileUpdate,
} from './api';
import { Loading, ErrorState } from './components';

const PROVIDER_LABEL: Record<AiProvider, string> = {
  ollama: 'Local model (Ollama)',
  openai: 'OpenAI',
  anthropic: 'Anthropic Claude',
  gemini: 'Google Gemini',
  deepseek: 'DeepSeek',
  voyage: 'Voyage AI',
};

const PROVIDER_HINT: Record<AiProvider, string> = {
  ollama: 'Free — runs on your PC via Ollama. No API credits used.',
  openai: 'Cloud API. Uses your OpenAI key. e.g. gpt-4o-mini, gpt-4o.',
  anthropic: 'Cloud API. Uses your Anthropic key. e.g. claude-haiku-4-5.',
  gemini: 'Cloud API. Uses your Gemini key. e.g. gemini-2.0-flash.',
  deepseek: 'Cloud API. Uses your DeepSeek key (DEEPSEEK_API_KEY when blank). e.g. deepseek-chat.',
  voyage: 'Cloud embeddings API. Uses your Voyage key (VOYAGE_API_KEY when blank). Must output 1024-dim, e.g. voyage-3.',
};

const MODEL_PLACEHOLDER: Record<AiProvider, string> = {
  ollama: 'gemma3:4b',
  openai: 'gpt-4o-mini',
  anthropic: 'claude-haiku-4-5',
  gemini: 'gemini-2.0-flash',
  deepseek: 'deepseek-chat',
  voyage: 'voyage-3',
};

// Curated model choices per cloud provider, cheapest-relevant first hints in the
// label so you can tune cost vs. quality. The exact id on the left is what's sent
// to the provider. Pick "Custom…" to type any other id (e.g. an OpenAI-compatible
// model like kimi-k2, or a brand-new release). Ollama stays free-text.
const CUSTOM = '__custom__';
const MODEL_OPTIONS: Record<AiProvider, { id: string; label: string }[]> = {
  ollama: [],
  openai: [
    { id: 'gpt-5.5', label: 'GPT-5.5 — latest, highest quality' },
    { id: 'gpt-5.4', label: 'GPT-5.4 — high quality' },
    { id: 'gpt-4o', label: 'GPT-4o — strong, mid cost' },
    { id: 'gpt-4o-mini', label: 'GPT-4o mini — fast & cheap (default)' },
    { id: 'o3-mini', label: 'o3-mini — reasoning' },
    { id: 'gpt-4-turbo', label: 'GPT-4 Turbo' },
    { id: 'gpt-3.5-turbo', label: 'GPT-3.5 Turbo — cheapest' },
  ],
  anthropic: [
    { id: 'claude-opus-4-8', label: 'Claude Opus 4.8 — highest quality' },
    { id: 'claude-sonnet-4-6', label: 'Claude Sonnet 4.6 — balanced' },
    { id: 'claude-haiku-4-5', label: 'Claude Haiku 4.5 — fast & cheap' },
    { id: 'claude-3-5-haiku-latest', label: 'Claude 3.5 Haiku — cheapest' },
  ],
  gemini: [
    { id: 'gemini-2.0-flash', label: 'Gemini 2.0 Flash — fast & cheap' },
    { id: 'gemini-1.5-pro', label: 'Gemini 1.5 Pro — higher quality' },
    { id: 'gemini-1.5-flash', label: 'Gemini 1.5 Flash — cheapest' },
  ],
  deepseek: [
    { id: 'deepseek-chat', label: 'DeepSeek Chat — fast & cheap (default)' },
    { id: 'deepseek-reasoner', label: 'DeepSeek Reasoner — reasoning' },
  ],
  // Voyage is embeddings-only — not a chat provider, so no chat models here.
  voyage: [],
};

// Embedding model choices — used only by the Embeddings card. Both providers
// must output 1024 dimensions to match the article_embeddings vector column.
const EMBED_MODEL_OPTIONS: Record<AiProvider, { id: string; label: string }[]> = {
  ollama: [],
  anthropic: [],
  gemini: [],
  deepseek: [],
  openai: [
    { id: 'text-embedding-3-small', label: 'text-embedding-3-small — 1024d (default)' },
    { id: 'text-embedding-3-large', label: 'text-embedding-3-large — 1024d, higher quality' },
  ],
  voyage: [
    { id: 'voyage-3', label: 'voyage-3 — 1024d (default)' },
    { id: 'voyage-3.5', label: 'voyage-3.5 — 1024d' },
    { id: 'voyage-3-large', label: 'voyage-3-large — 1024d, higher quality' },
  ],
};

/** Self-contained AI-model settings (no breadcrumb) — embeds in the Admin panel. */
export function AiModelsSettings() {
  const [data, setData] = useState<AiSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    newsApi.aiSettings()
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { load(); }, [load]);

  return (
    <div>
      <p className="text-sm text-slate-500 mb-5">
        Choose which AI model powers each process. News collation runs on every
        article — keep it on a fast/cheap model. The Alert Generation model powers
        all generation features. Embeddings power semantic search &amp; dedup.
      </p>

      {error && <ErrorState message={error} />}
      {loading && <Loading label="Loading AI settings…" />}

      {data && !loading && (
        <div className="space-y-5">
          <ProfileCard
            title="News Collation"
            subtitle="Relevance check + article summary — runs on every ingested article."
            icon={<Cpu className="w-4 h-4" />}
            profile={data.collation}
            providers={data.providers}
            onSaved={(p) => setData((d) => (d ? { ...d, collation: p } : d))}
          />
          <ProfileCard
            title="Alert Generation"
            subtitle="Powers alerts, the Summarize hub, the morning brief, battlecards, So-What synthesis and the agent — runs on demand."
            icon={<Bell className="w-4 h-4" />}
            profile={data.alert}
            providers={data.providers}
            onSaved={(p) => setData((d) => (d ? { ...d, alert: p } : d))}
          />
          <ProfileCard
            title="News Monitoring (LLM scraping)"
            subtitle="The model used to read a page and find article links when a site needs AI extraction. DeepSeek is a built-in provider; for other OpenAI-compatible models (Kimi/Moonshot, Groq, OpenRouter, local vLLM) pick OpenAI and set the custom base URL."
            icon={<Bot className="w-4 h-4" />}
            profile={data.scrape}
            providers={data.providers}
            onSaved={(p) => setData((d) => (d ? { ...d, scrape: p } : d))}
          />
          <ProfileCard
            title="Embeddings (semantic search & dedup)"
            subtitle="Vector embeddings for semantic search and duplicate detection. Separate from the chat models above — must output 1024 dimensions. Voyage AI is supported (add VOYAGE_API_KEY to use it)."
            icon={<Boxes className="w-4 h-4" />}
            profile={data.embeddings}
            providers={data.embedding_providers}
            modelOptions={EMBED_MODEL_OPTIONS}
            onSaved={(p) => setData((d) => (d ? { ...d, embeddings: p } : d))}
          />

          <div className="pt-1">
            <h3 className="text-[13px] font-bold text-slate-700 uppercase tracking-wide">
              CI Scientists Live
            </h3>
            <p className="text-[12px] text-slate-500 mt-0.5">
              The text models that structure a captured earnings call and write its
              summary. Audio transcription engines (Gemini / local Whisper / Groq) are
              configured on the <span className="font-semibold">Live Models</span> tab.
            </p>
          </div>
          <ProfileCard
            title="Live Event — Structuring"
            subtitle="Extracts speaker-attributed sections, Q&A pairs and metrics from a captured call (used on the local-Whisper path and for per-field Regenerate). DeepSeek by default — cheap & schema-shaped."
            icon={<Mic className="w-4 h-4" />}
            profile={data.event_structuring}
            providers={data.providers}
            onSaved={(p) => setData((d) => (d ? { ...d, event_structuring: p } : d))}
          />
          <ProfileCard
            title="Live Event — Exec Summary"
            subtitle="The analyst-ready summary + so-what that becomes the shipped feed item. Gemini flash by default (cost-conscious) — switch to Claude Haiku/Opus for tone."
            icon={<FileText className="w-4 h-4" />}
            profile={data.event_exec_summary}
            providers={data.providers}
            onSaved={(p) => setData((d) => (d ? { ...d, event_exec_summary: p } : d))}
          />
        </div>
      )}
    </div>
  );
}

function ProviderIcon({ provider }: { provider: AiProvider }) {
  if (provider === 'ollama') return <Server className="w-4 h-4 text-slate-600" />;
  if (provider === 'openai') return <Cpu className="w-4 h-4 text-slate-600" />;
  if (provider === 'voyage') return <Boxes className="w-4 h-4 text-slate-600" />;
  return <Globe2 className="w-4 h-4 text-slate-600" />;
}

function ProfileCard({
  title, subtitle, icon, profile, providers, onSaved, modelOptions = MODEL_OPTIONS,
}: {
  title: string;
  subtitle: string;
  icon: React.ReactNode;
  profile: AiProfile;
  providers: AiProvider[];
  onSaved: (p: AiProfile) => void;
  modelOptions?: Record<AiProvider, { id: string; label: string }[]>;
}) {
  const [provider, setProvider] = useState<AiProvider>(profile.provider);
  const [model, setModel] = useState(profile.model);
  const [endpoint, setEndpoint] = useState(profile.endpoint);
  const [apiKey, setApiKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const presetIds = (p: AiProvider) => (modelOptions[p] ?? []).map((m) => m.id);
  // Show the free-text box (instead of the dropdown) when the saved model isn't a
  // curated preset for this provider — so existing custom ids stay editable.
  const [freeText, setFreeText] = useState(
    (modelOptions[profile.provider] ?? []).length > 0 &&
      !presetIds(profile.provider).includes(profile.model),
  );

  // When the provider changes, pick a sensible default model and reset the model
  // input mode (dropdown vs. custom).
  const switchProvider = (next: AiProvider) => {
    setProvider(next);
    setSaved(false);
    const presets = modelOptions[next] ?? [];
    if (presets.length === 0) {
      // Local (Ollama): free-text model name.
      if (!model || model === MODEL_PLACEHOLDER[provider]) setModel(MODEL_PLACEHOLDER[next]);
      setFreeText(false);
    } else if (!presetIds(next).includes(model)) {
      setModel(presets[0].id);
      setFreeText(false);
    }
  };

  const save = async () => {
    if (!model.trim()) { setErr('Model name is required.'); return; }
    setBusy(true);
    setErr(null);
    try {
      const body: AiProfileUpdate = {
        provider,
        model: model.trim(),
        endpoint: endpoint.trim(),
        api_key: apiKey.trim(),  // "" = leave stored key untouched
      };
      const updated = await newsApi.saveAiProfile(profile.profile, body);
      onSaved(updated);
      setApiKey('');
      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Could not save');
    } finally {
      setBusy(false);
    }
  };

  const isCloud = provider !== 'ollama';
  const opts = modelOptions[provider] ?? [];

  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      <div className="px-5 py-3 bg-brand-50 flex items-center gap-2">
        <span className="text-brand">{icon}</span>
        <div>
          <h3 className="text-[14px] font-bold text-brand-dark">{title}</h3>
          <p className="text-[12px] text-slate-500">{subtitle}</p>
        </div>
      </div>

      <div className="p-5 space-y-4">
        {/* Provider picker */}
        <div>
          <label className="text-[12px] font-semibold text-slate-500">Provider</label>
          <div className="mt-1.5 grid grid-cols-2 gap-2">
            {providers.map((p) => (
              <label
                key={p}
                className={`flex items-start gap-2 p-3 rounded-lg border-2 cursor-pointer transition-colors ${
                  provider === p
                    ? 'border-brand bg-brand-50/50'
                    : 'border-slate-200 hover:border-slate-300'
                }`}
              >
                <input
                  type="radio"
                  name={`provider-${profile.profile}`}
                  checked={provider === p}
                  onChange={() => switchProvider(p)}
                  className="mt-0.5 accent-brand"
                />
                <span className="min-w-0">
                  <span className="flex items-center gap-1.5 text-[13px] font-semibold text-slate-800">
                    <ProviderIcon provider={p} /> {PROVIDER_LABEL[p]}
                  </span>
                  <span className="block text-[11px] text-slate-500 mt-0.5">
                    {PROVIDER_HINT[p]}
                  </span>
                </span>
              </label>
            ))}
          </div>
        </div>

        {/* Model — dropdown for cloud providers, free text for local / custom */}
        <div>
          <label className="text-[12px] font-semibold text-slate-500">Model</label>
          {opts.length > 0 && !freeText ? (
            <select
              value={presetIds(provider).includes(model) ? model : CUSTOM}
              onChange={(e) => {
                const v = e.target.value;
                setSaved(false);
                if (v === CUSTOM) { setFreeText(true); setModel(''); }
                else setModel(v);
              }}
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand bg-white"
            >
              {opts.map((m) => (
                <option key={m.id} value={m.id}>{m.label}</option>
              ))}
              <option value={CUSTOM}>Custom… (type any model id)</option>
            </select>
          ) : (
            <>
              <input
                value={model}
                onChange={(e) => { setModel(e.target.value); setSaved(false); }}
                placeholder={MODEL_PLACEHOLDER[provider]}
                className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono"
              />
              {opts.length > 0 && (
                <button
                  type="button"
                  onClick={() => { setFreeText(false); setModel(opts[0].id); setSaved(false); }}
                  className="mt-1 text-[11px] text-brand hover:underline"
                >
                  ← Choose from the model list
                </button>
              )}
            </>
          )}
          <p className="text-[11px] text-slate-400 mt-1">
            The exact id is sent to the provider — switching it changes the model
            on the next run. Use “Custom…” for any model not listed.
          </p>
        </div>

        {/* Ollama endpoint */}
        {provider === 'ollama' && (
          <div>
            <label className="text-[12px] font-semibold text-slate-500">
              Local endpoint (leave blank for the default)
            </label>
            <input
              value={endpoint}
              onChange={(e) => { setEndpoint(e.target.value); setSaved(false); }}
              placeholder="http://host.docker.internal:11434/v1"
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono"
            />
            <p className="text-[11px] text-slate-400 mt-1">
              Default reaches Ollama running on your PC from inside Docker.
            </p>
          </div>
        )}

        {/* OpenAI-compatible custom base URL (Kimi, Groq, OpenRouter…) */}
        {provider === 'openai' && (
          <div>
            <label className="text-[12px] font-semibold text-slate-500">
              Custom base URL (optional)
            </label>
            <input
              value={endpoint}
              onChange={(e) => { setEndpoint(e.target.value); setSaved(false); }}
              placeholder="https://api.moonshot.ai/v1  ·  https://openrouter.ai/api/v1"
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono"
            />
            <p className="text-[11px] text-slate-400 mt-1">
              Leave blank for OpenAI. Set this to use any OpenAI-compatible API —
              Kimi/Moonshot, Groq, OpenRouter, Together, or a local vLLM —
              with that provider's key and model name above. (DeepSeek has its own
              provider option above.)
            </p>
          </div>
        )}

        {/* Cloud API key */}
        {isCloud && (
          <div>
            <label className="text-[12px] font-semibold text-slate-500">
              API key {profile.has_api_key && (
                <span className="text-emerald-600 font-normal">— a key is saved</span>
              )}
            </label>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => { setApiKey(e.target.value); setSaved(false); }}
              placeholder={
                profile.has_api_key
                  ? 'Leave blank to keep the saved key'
                  : 'Paste key, or leave blank to use the .env key'
              }
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono"
            />
            <p className="text-[11px] text-slate-400 mt-1">
              Optional — if blank, the key from the backend .env file is used.
            </p>
          </div>
        )}

        {err && (
          <div className="text-[12px] text-red-600 bg-red-50 border border-red-100 rounded-md px-3 py-2">
            {err}
          </div>
        )}

        <div className="flex items-center justify-end gap-3">
          {saved && <span className="text-[13px] text-emerald-600 font-medium">Saved ✓</span>}
          <button
            onClick={save}
            disabled={busy}
            className="flex items-center gap-1.5 px-4 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
          >
            <Save className="w-3.5 h-3.5" /> {busy ? 'Saving…' : 'Save'}
          </button>
        </div>
      </div>
    </div>
  );
}
