// AI Model Settings — pick the provider + model for each backend AI process.
//
// Two independently-configured processes:
//   • News collation — relevance gate + article summary (runs on every
//     article, so it defaults to a free local model).
//   • Alert generation — the Trigger-Alert button (defaults to OpenAI).
import { useCallback, useEffect, useState } from 'react';
import { Cpu, Server, Globe2, Bell, Save, Bot } from 'lucide-react';
import {
  newsApi, type AiProvider, type AiProfile, type AiSettings, type AiProfileUpdate,
} from './api';
import { Loading, ErrorState } from './components';
import { Breadcrumb } from './RecipientsPage';

const PROVIDER_LABEL: Record<AiProvider, string> = {
  ollama: 'Local model (Ollama)',
  openai: 'OpenAI',
  anthropic: 'Anthropic Claude',
  gemini: 'Google Gemini',
};

const PROVIDER_HINT: Record<AiProvider, string> = {
  ollama: 'Free — runs on your PC via Ollama. No API credits used.',
  openai: 'Cloud API. Uses your OpenAI key. e.g. gpt-4o-mini, gpt-4o.',
  anthropic: 'Cloud API. Uses your Anthropic key. e.g. claude-haiku-4-5.',
  gemini: 'Cloud API. Uses your Gemini key. e.g. gemini-2.0-flash.',
};

const MODEL_PLACEHOLDER: Record<AiProvider, string> = {
  ollama: 'gemma3:4b',
  openai: 'gpt-4o-mini',
  anthropic: 'claude-haiku-4-5',
  gemini: 'gemini-2.0-flash',
};

export function AiSettingsPage({
  indication, onHome, onOpenFeed,
}: {
  indication: string;
  onHome: () => void;
  onOpenFeed: (indication: string) => void;
}) {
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
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-3xl mx-auto px-8 py-8">
        <Breadcrumb indication={indication} onHome={onHome} onOpenFeed={onOpenFeed} crumb="AI model settings" />

        <h1 className="text-[22px] font-extrabold text-brand-dark tracking-tight mt-3">
          AI Model Settings
        </h1>
        <p className="text-sm text-slate-500 mt-1">
          Choose which AI model powers each process. News collation runs on
          every article — keep it on a local model to avoid API credits.
        </p>

        {error && <ErrorState message={error} />}
        {loading && <Loading label="Loading AI settings…" />}

        {data && !loading && (
          <div className="mt-5 space-y-5">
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
              subtitle="The Trigger-Alert button — runs only when you generate an alert."
              icon={<Bell className="w-4 h-4" />}
              profile={data.alert}
              providers={data.providers}
              onSaved={(p) => setData((d) => (d ? { ...d, alert: p } : d))}
            />
            <ProfileCard
              title="News Monitoring (LLM scraping)"
              subtitle="The model used to read a page and find article links when a site needs AI extraction. For OpenAI-compatible models (DeepSeek, Kimi/Moonshot, Groq, OpenRouter, local vLLM) pick OpenAI and set the custom base URL."
              icon={<Bot className="w-4 h-4" />}
              profile={data.scrape}
              providers={data.providers}
              onSaved={(p) => setData((d) => (d ? { ...d, scrape: p } : d))}
            />
          </div>
        )}
      </div>
    </div>
  );
}

function ProviderIcon({ provider }: { provider: AiProvider }) {
  if (provider === 'ollama') return <Server className="w-4 h-4 text-slate-600" />;
  if (provider === 'openai') return <Cpu className="w-4 h-4 text-slate-600" />;
  return <Globe2 className="w-4 h-4 text-slate-600" />;
}

function ProfileCard({
  title, subtitle, icon, profile, providers, onSaved,
}: {
  title: string;
  subtitle: string;
  icon: React.ReactNode;
  profile: AiProfile;
  providers: AiProvider[];
  onSaved: (p: AiProfile) => void;
}) {
  const [provider, setProvider] = useState<AiProvider>(profile.provider);
  const [model, setModel] = useState(profile.model);
  const [endpoint, setEndpoint] = useState(profile.endpoint);
  const [apiKey, setApiKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // When the provider changes, swap the model placeholder to a sensible
  // default for that provider (only if the field still holds the old value).
  const switchProvider = (next: AiProvider) => {
    setProvider(next);
    setSaved(false);
    if (!model || model === MODEL_PLACEHOLDER[provider]) {
      setModel(MODEL_PLACEHOLDER[next]);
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

        {/* Model name */}
        <div>
          <label className="text-[12px] font-semibold text-slate-500">Model name</label>
          <input
            value={model}
            onChange={(e) => { setModel(e.target.value); setSaved(false); }}
            placeholder={MODEL_PLACEHOLDER[provider]}
            className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono"
          />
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

        {/* OpenAI-compatible custom base URL (DeepSeek, Kimi, Groq, OpenRouter…) */}
        {provider === 'openai' && (
          <div>
            <label className="text-[12px] font-semibold text-slate-500">
              Custom base URL (optional)
            </label>
            <input
              value={endpoint}
              onChange={(e) => { setEndpoint(e.target.value); setSaved(false); }}
              placeholder="https://api.deepseek.com  ·  https://api.moonshot.ai/v1"
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono"
            />
            <p className="text-[11px] text-slate-400 mt-1">
              Leave blank for OpenAI. Set this to use any OpenAI-compatible API —
              DeepSeek, Kimi/Moonshot, Groq, OpenRouter, Together, or a local vLLM —
              with that provider's key and model name above.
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
