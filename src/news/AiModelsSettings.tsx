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
import {
  Cpu, Server, Globe2, Bell, Save, Bot, Boxes, Mic, FileText,
  AlertTriangle, CheckCircle2, XCircle, Loader2, FileSignature,
} from 'lucide-react';
import {
  newsApi, type AiProvider, type AiProfile, type AiProfileName, type AiSettings,
  type AiProfileUpdate, type AiProfileTestResult,
} from './api';
import { Loading, ErrorState } from './components';

// The subscription backend is chosen by a dedicated toggle on the Document card,
// never by the provider radio grid — so it is filtered out of that grid everywhere.
const SUBSCRIPTION: AiProvider = 'claude_subscription';

const PROVIDER_LABEL: Record<AiProvider, string> = {
  ollama: 'Local model (Ollama)',
  openai: 'OpenAI',
  anthropic: 'Anthropic Claude',
  gemini: 'Google Gemini',
  deepseek: 'DeepSeek',
  voyage: 'Voyage AI',
  claude_subscription: 'Claude subscription (Pro/Max)',
};

const PROVIDER_HINT: Record<AiProvider, string> = {
  ollama: 'Free — runs on your PC via Ollama. No API credits used.',
  openai: 'Cloud API. Uses your OpenAI key. e.g. gpt-4o-mini, gpt-4o.',
  anthropic: 'Cloud API. Uses your Anthropic key. e.g. claude-haiku-4-5.',
  gemini: 'Cloud API. Uses your Gemini key. e.g. gemini-2.0-flash.',
  deepseek: 'Cloud API. Uses your DeepSeek key (DEEPSEEK_API_KEY when blank). e.g. deepseek-chat.',
  voyage: 'Cloud embeddings API. Uses your Voyage key (VOYAGE_API_KEY when blank). Must output 1024-dim, e.g. voyage-3.',
  claude_subscription: 'Runs the Claude Code CLI on your personal Pro/Max plan. No API credits — it draws your subscription usage limits instead.',
};

const MODEL_PLACEHOLDER: Record<AiProvider, string> = {
  ollama: 'gemma3:4b',
  openai: 'gpt-4o-mini',
  anthropic: 'claude-haiku-4-5',
  gemini: 'gemini-2.0-flash',
  deepseek: 'deepseek-chat',
  voyage: 'voyage-3',
  claude_subscription: 'claude-opus-4-8',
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
  // Whatever your plan entitles you to. The backend rejects anything outside this
  // list (an OpenAI id reaching `claude --model` would silently resolve to some
  // plan default — a weaker model on a client deliverable, with no error).
  claude_subscription: [
    { id: 'claude-opus-4-8', label: 'Claude Opus 4.8 — highest quality' },
    { id: 'claude-sonnet-5', label: 'Claude Sonnet 5 — balanced' },
    { id: 'claude-haiku-4-5', label: 'Claude Haiku 4.5 — fast' },
    { id: 'opus', label: 'opus — plan alias (latest Opus)' },
    { id: 'sonnet', label: 'sonnet — plan alias (latest Sonnet)' },
  ],
};

// Embedding model choices — used only by the Embeddings card. Both providers
// must output 1024 dimensions to match the article_embeddings vector column.
const EMBED_MODEL_OPTIONS: Record<AiProvider, { id: string; label: string }[]> = {
  ollama: [],
  anthropic: [],
  gemini: [],
  deepseek: [],
  claude_subscription: [],  // chat only — the CLI has no embeddings endpoint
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
        all generation features. Document Generation builds the client-ready .docx —
        it&apos;s the one process you can run on your Claude subscription instead of API
        credits. Embeddings power semantic search &amp; dedup.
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
          {/* Rendered only when the backend actually serves the `document` profile.
              The built bundle is live-mounted into the API container, so a freshly
              built frontend can be served by a NOT-yet-rebuilt backend — without
              this guard that combination crashes the whole AI Settings page on
              `data.document` being undefined. */}
          {data.document && (
            <ProfileCard
              title="Document Generation (CI Skill)"
              subtitle="The client-ready branded .docx — the Run CI Skill button on an article, and the Summarize tab. This is the only profile that can run on your Claude subscription instead of API credits."
              icon={<FileSignature className="w-4 h-4" />}
              profile={data.document}
              providers={data.providers}
              canUseSubscription={(data.subscription_profiles ?? []).includes('document')}
              onSaved={(p) => setData((d) => (d ? { ...d, document: p } : d))}
            />
          )}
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
  if (provider === SUBSCRIPTION) return <AlertTriangle className="w-4 h-4 text-amber-600" />;
  return <Globe2 className="w-4 h-4 text-slate-600" />;
}

function ProfileCard({
  title, subtitle, icon, profile, providers, onSaved, modelOptions = MODEL_OPTIONS,
  canUseSubscription = false,
}: {
  title: string;
  subtitle: string;
  icon: React.ReactNode;
  profile: AiProfile;
  providers: AiProvider[];
  onSaved: (p: AiProfile) => void;
  modelOptions?: Record<AiProvider, { id: string; label: string }[]>;
  /** Server-granted: may this profile run on the Claude subscription? */
  canUseSubscription?: boolean;
}) {
  const [provider, setProvider] = useState<AiProvider>(profile.provider);
  const [model, setModel] = useState(profile.model);
  const [endpoint, setEndpoint] = useState(profile.endpoint);
  const [apiKey, setApiKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const onSubscription = provider === SUBSCRIPTION;
  // Turning the toggle OFF must land somewhere sensible — remember the API
  // provider it was on, so it doesn't silently snap back to a default.
  const [lastApiProvider, setLastApiProvider] = useState<AiProvider>(
    profile.provider === SUBSCRIPTION ? 'anthropic' : profile.provider,
  );
  const [confirming, setConfirming] = useState(false);   // ToS panel is open
  const [acked, setAcked] = useState(false);             // its checkbox
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<AiProfileTestResult | null>(null);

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
    setTest(null);
    if (next !== SUBSCRIPTION) setLastApiProvider(next);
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
      setTest(null);  // config changed — any previous verification is stale
      setTimeout(() => setSaved(false), 2500);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Could not save');
    } finally {
      setBusy(false);
    }
  };

  const runTest = async () => {
    setTesting(true);
    setTest(null);
    try {
      setTest(await newsApi.testAiProfile(profile.profile));
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Could not test the connection');
    } finally {
      setTesting(false);
    }
  };

  // Flipping the switch only stages the change — nothing bills anything until Save.
  const enableSubscription = () => {
    setProvider(SUBSCRIPTION);
    setModel('claude-opus-4-8');   // the client-deliverable tier
    setFreeText(false);
    setConfirming(false);
    setAcked(false);
    setSaved(false);
    setTest(null);
  };

  const disableSubscription = () => {
    // Reuse switchProvider so the model lands correctly for BOTH shapes of target:
    // a preset provider (→ presets[0]) and a free-text one like Ollama (→ its
    // placeholder). Setting the provider alone would strand `claude-opus-4-8` as
    // the model on, say, Ollama.
    switchProvider(lastApiProvider);
    setConfirming(false);
    setAcked(false);
  };

  const isCloud = provider !== 'ollama';
  const opts = modelOptions[provider] ?? [];
  // The subscription is never a radio option — the toggle owns it.
  const radioProviders = providers.filter((p) => p !== SUBSCRIPTION);
  // Staged edits not yet persisted. `profile` is the server's view; a pending
  // token counts too (the saved config would test green on a token you replaced).
  const unsaved =
    provider !== profile.provider || model !== profile.model || apiKey.trim() !== '';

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
        {/* ── The subscription toggle (Document Generation only) ────────────── */}
        {canUseSubscription && (
          <div
            className={`rounded-lg border-2 ${
              onSubscription ? 'border-amber-400 bg-amber-50' : 'border-slate-200 bg-slate-50'
            }`}
          >
            <label className="flex items-start gap-3 p-3 cursor-pointer">
              <button
                type="button"
                role="switch"
                aria-checked={onSubscription}
                aria-label="Run on my Claude subscription instead of API credits"
                onClick={() => (onSubscription ? disableSubscription() : setConfirming(true))}
                className={`mt-0.5 relative w-9 h-5 shrink-0 rounded-full transition-colors ${
                  onSubscription ? 'bg-amber-500' : 'bg-slate-300'
                }`}
              >
                <span
                  className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all ${
                    onSubscription ? 'left-[18px]' : 'left-0.5'
                  }`}
                />
              </button>
              <span className="min-w-0">
                <span className="block text-[13px] font-bold text-slate-800">
                  Run on my Claude subscription instead of API credits
                </span>
                <span className="block text-[11px] text-slate-600 mt-0.5">
                  Builds the client-ready .docx with the Claude Code CLI on your Pro/Max plan.
                  No API billing — it draws your personal usage limits.{' '}
                  <span className="font-semibold">Only</span> when you click Run CI Skill or
                  Summarize. Alerts fired automatically during ingestion fall back to the
                  Alert Generation provider above, so they keep their branded .docx.
                </span>
              </span>
            </label>

            {/* Enabling is a decision with consequences — make them read it. */}
            {confirming && (
              <div className="mx-3 mb-3 p-3 rounded-md bg-white border border-amber-300">
                <p className="text-[12px] font-bold text-amber-900 flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5" /> Before you turn this on
                </p>
                <ul className="mt-1.5 space-y-1 text-[11px] text-slate-700 list-disc pl-4">
                  <li>
                    Anthropic&apos;s <span className="font-semibold">Consumer Terms do not permit</span> a
                    personal Pro/Max subscription to power a commercial product. Using it for client
                    deliverables risks your token being revoked, or the account suspended — including
                    your own Claude Code access.
                  </li>
                  <li>
                    Consumer terms carry <span className="font-semibold">no commercial DPA and no SLA</span>.
                    Article bodies and company background would be processed under them.
                  </li>
                  <li>
                    Usage counts against your <span className="font-semibold">personal 5-hour and weekly
                    limits</span>, shared with your own Claude Code sessions. When they run out,
                    document generation stops until they reset. Remaining quota cannot be checked in
                    advance — you only find out when it&apos;s hit.
                  </li>
                  <li>
                    The compliant alternatives are an <span className="font-semibold">Anthropic API key</span>{' '}
                    (Commercial Terms) or Bedrock/Vertex. This document is one LLM call — typically
                    a few cents.
                  </li>
                </ul>
                <label className="flex items-start gap-2 mt-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={acked}
                    onChange={(e) => setAcked(e.target.checked)}
                    className="mt-0.5 accent-amber-600"
                  />
                  <span className="text-[11px] text-slate-800">
                    I understand this is outside Anthropic&apos;s Consumer Terms and accept the risk of
                    suspension and the data-handling implications.
                  </span>
                </label>
                <div className="flex items-center justify-end gap-2 mt-2.5">
                  <button
                    type="button"
                    onClick={() => { setConfirming(false); setAcked(false); }}
                    className="px-3 py-1.5 text-[12px] font-semibold rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={!acked}
                    onClick={enableSubscription}
                    className="px-3 py-1.5 text-[12px] font-bold rounded-md bg-amber-600 text-white hover:bg-amber-700 disabled:opacity-40"
                  >
                    Use my subscription
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Provider picker — hidden while the subscription owns this profile. */}
        {!onSubscription && (
        <div>
          <label className="text-[12px] font-semibold text-slate-500">Provider</label>
          <div className="mt-1.5 grid grid-cols-2 gap-2">
            {radioProviders.map((p) => (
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
        )}

        {/* Model — dropdown for cloud providers, free text for local / custom */}
        <div>
          <label className="text-[12px] font-semibold text-slate-500">Model</label>
          {opts.length > 0 && !freeText ? (
            <select
              value={presetIds(provider).includes(model) ? model : CUSTOM}
              onChange={(e) => {
                const v = e.target.value;
                setSaved(false);
                setTest(null);  // a verification of the OLD model proves nothing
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
                onChange={(e) => { setModel(e.target.value); setSaved(false); setTest(null); }}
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

        {/* Cloud API key — or, on the subscription, the setup-token */}
        {isCloud && (
          <div>
            <label className="text-[12px] font-semibold text-slate-500">
              {onSubscription ? 'Subscription token' : 'API key'}{' '}
              {profile.has_api_key && (
                <span className="text-emerald-600 font-normal">
                  — {onSubscription ? 'a token is saved' : 'a key is saved'}
                </span>
              )}
            </label>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => { setApiKey(e.target.value); setSaved(false); setTest(null); }}
              placeholder={
                profile.has_api_key
                  ? `Leave blank to keep the saved ${onSubscription ? 'token' : 'key'}`
                  : onSubscription
                    ? 'Paste the token from `claude setup-token`'
                    : 'Paste key, or leave blank to use the .env key'
              }
              className="mt-1 w-full text-sm border border-slate-200 rounded-md px-3 py-2 outline-none focus:border-brand font-mono"
            />
            <p className="text-[11px] text-slate-400 mt-1">
              {onSubscription ? (
                <>
                  Run <code className="font-mono text-slate-600">claude setup-token</code> on a machine
                  logged into your Claude account and paste the result here. Falls back to{' '}
                  <code className="font-mono text-slate-600">CLAUDE_CODE_OAUTH_TOKEN</code> in the
                  backend .env.
                </>
              ) : (
                'Optional — if blank, the key from the backend .env file is used.'
              )}
            </p>
          </div>
        )}

        {/* Test connection — the only way to know the CLI exists in the container
            and the token is live BEFORE a client deliverable depends on it.
            NOTE: it tests the SAVED server-side profile, so it stays disabled until
            the staged config has actually been saved — otherwise testing straight
            after flipping the toggle would cheerfully report on the OLD provider. */}
        {onSubscription && (
          <div className="rounded-md border border-slate-200 p-3">
            <div className="flex items-center justify-between gap-3">
              <p className="text-[11px] text-slate-500">
                {unsaved
                  ? 'Save first — this tests the saved configuration, not the one staged above.'
                  : 'Verifies the Claude CLI is installed in the backend container and your token is live. Sends a ~10-token prompt.'}
              </p>
              <button
                type="button"
                onClick={runTest}
                disabled={testing || busy || unsaved}
                title={unsaved ? 'Save the profile before testing' : undefined}
                className="shrink-0 flex items-center gap-1.5 px-3 py-1.5 text-[12px] font-bold rounded-md border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                {testing
                  ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  : <CheckCircle2 className="w-3.5 h-3.5" />}
                {testing ? 'Testing…' : 'Test connection'}
              </button>
            </div>
            {test && (
              <div
                className={`mt-2 rounded-md px-3 py-2 text-[11px] border ${
                  test.ok
                    ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                    : 'bg-red-50 border-red-200 text-red-900'
                }`}
              >
                <p className="font-bold flex items-center gap-1.5">
                  {test.ok ? <CheckCircle2 className="w-3.5 h-3.5" /> : <XCircle className="w-3.5 h-3.5" />}
                  {TEST_STATE_LABEL[test.state] ?? test.state}
                </p>
                <p className="mt-0.5">{test.detail}</p>
                {test.ok && (
                  <p className="mt-1 text-emerald-800/80">
                    {test.model} · CLI {test.cli_version || '?'} · {test.latency_ms} ms
                    {test.api_key_scrubbed && ' · no ANTHROPIC_* credential reached the CLI'}
                  </p>
                )}
              </div>
            )}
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

// Plain-English names for what came back from POST /ai-settings/{profile}/test.
const TEST_STATE_LABEL: Record<string, string> = {
  verified: 'Verified — running on your Claude subscription',
  auth: 'Token rejected — re-run `claude setup-token`',
  rate_limit: 'Subscription usage limit reached — wait for the window to reset',
  cli_missing: 'Claude CLI missing from the backend container — rebuild the image',
  not_configured: 'No subscription token saved',
  failed: 'Test failed',
  not_applicable: 'Standard API provider — billed to its API key',
};
