// Onboarding Wizard (P5-C2 UI) — the headline "onboard an indication in the UI" flow.
// Drives the scaling-plan onboarding engine: create the registry row (draft) → generate draft config
// (competition groups, CT.gov query, AI synonyms/keywords) → review + approve/reject each → activate
// (publish + enable + enqueue the immediate landscape backfill → live). Nothing goes live until the
// analyst approves it and clicks Activate. All API shapes are typed in ./api.
import { useState } from 'react';
import { CheckCircle2, ChevronRight, Loader2, Rocket, Sparkles, X } from 'lucide-react';
import {
  activateIndication, approveDraft, createTherapyArea, generateAiDrafts, generateCompetitionGroups,
  generateCtGovQuery, listDrafts, rejectDraft, type ConfigDraft,
} from './api';

type Step = 'name' | 'generate' | 'review' | 'done';

export default function OnboardingWizard({ onClose }: { onClose?: () => void }) {
  const [step, setStep] = useState<Step>('name');
  const [key, setKey] = useState('');
  const [label, setLabel] = useState('');
  const [ctGovQuery, setCtGovQuery] = useState('');
  const [drafts, setDrafts] = useState<ConfigDraft[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [finalStatus, setFinalStatus] = useState<string>('');

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await fn(); } catch (e: unknown) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const refreshDrafts = async () => { setDrafts(await listDrafts(key)); };

  const doCreate = () => run(async () => {
    await createTherapyArea(key.trim().toUpperCase(), label.trim() || key.trim());
    setKey(key.trim().toUpperCase());
    setStep('generate');
  });

  const doGenerate = () => run(async () => {
    await generateCompetitionGroups(key).catch(() => undefined);
    const q = await generateCtGovQuery(key).catch(() => null);
    if (q?.query) setCtGovQuery(q.query);
    await generateAiDrafts(key).catch(() => undefined);  // no-op when LLM disabled
    await refreshDrafts();
    setStep('review');
  });

  const doApprove = (id: string) => run(async () => { await approveDraft(key, id); await refreshDrafts(); });
  const doReject = (id: string) => run(async () => { await rejectDraft(key, id); await refreshDrafts(); });

  const doActivate = () => run(async () => {
    const r = await activateIndication(key, ctGovQuery || undefined);
    setFinalStatus(r.onboarding_status);
    setStep('done');
  });

  const pendingDrafts = drafts.filter((d) => d.status === 'draft');

  return (
    <div className="p-4 max-w-3xl mx-auto space-y-4">
      <div className="flex items-center gap-2">
        <Rocket className="w-5 h-5 text-indigo-500" />
        <h2 className="text-lg font-semibold">Onboard an indication</h2>
        {onClose && <button onClick={onClose} className="ml-auto text-slate-400 hover:text-slate-700"><X className="w-5 h-5" /></button>}
      </div>
      <div className="flex items-center gap-2 text-xs text-slate-500">
        {(['name', 'generate', 'review', 'done'] as Step[]).map((s, i) => (
          <span key={s} className={`inline-flex items-center gap-1 ${step === s ? 'text-indigo-600 font-semibold' : ''}`}>
            {i > 0 && <ChevronRight className="w-3 h-3" />}{s}
          </span>
        ))}
      </div>
      {error && <div className="rounded bg-red-50 text-red-700 text-sm px-3 py-2">{error}</div>}

      {step === 'name' && (
        <div className="space-y-3">
          <label className="block text-sm">Indication key
            <input value={key} onChange={(e) => setKey(e.target.value)} placeholder="e.g. NASH"
              className="mt-1 block w-full border rounded px-2 py-1" />
          </label>
          <label className="block text-sm">Label
            <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. MASH / NASH"
              className="mt-1 block w-full border rounded px-2 py-1" />
          </label>
          <button disabled={busy || !key.trim()} onClick={doCreate}
            className="inline-flex items-center gap-1 bg-indigo-600 text-white text-sm px-3 py-1.5 rounded disabled:opacity-50">
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <ChevronRight className="w-4 h-4" />} Create draft
          </button>
        </div>
      )}

      {step === 'generate' && (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">Generate a starter config for <b>{key}</b> from its landscape data + (when enabled) one AI pass. Everything lands as a draft for your review.</p>
          <button disabled={busy} onClick={doGenerate}
            className="inline-flex items-center gap-1 bg-indigo-600 text-white text-sm px-3 py-1.5 rounded disabled:opacity-50">
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />} Generate drafts
          </button>
        </div>
      )}

      {step === 'review' && (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">Review the generated drafts. Only approved items go live.</p>
          <label className="block text-sm">CT.gov query
            <input value={ctGovQuery} onChange={(e) => setCtGovQuery(e.target.value)}
              className="mt-1 block w-full border rounded px-2 py-1 font-mono text-xs" />
          </label>
          <div className="border rounded divide-y">
            {drafts.length === 0 && <div className="p-3 text-sm text-slate-500">No drafts generated.</div>}
            {drafts.map((d) => (
              <div key={d.id} className="p-3 flex items-center gap-2">
                <span className="text-sm font-medium">{d.kind}</span>
                <span className={`text-xs px-2 py-0.5 rounded ${d.status === 'approved' ? 'bg-emerald-100 text-emerald-700' : d.status === 'rejected' ? 'bg-slate-100 text-slate-500' : 'bg-amber-100 text-amber-700'}`}>{d.status}</span>
                {d.provenance && <span className="text-xs text-slate-400">{d.provenance}</span>}
                {d.status === 'draft' && (
                  <span className="ml-auto flex gap-2">
                    <button disabled={busy} onClick={() => doApprove(d.id)} className="text-xs text-emerald-700 hover:underline">approve</button>
                    <button disabled={busy} onClick={() => doReject(d.id)} className="text-xs text-red-600 hover:underline">reject</button>
                  </span>
                )}
              </div>
            ))}
          </div>
          <button disabled={busy || pendingDrafts.length > 0} onClick={doActivate}
            title={pendingDrafts.length > 0 ? 'Approve or reject all drafts first' : ''}
            className="inline-flex items-center gap-1 bg-emerald-600 text-white text-sm px-3 py-1.5 rounded disabled:opacity-50">
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Rocket className="w-4 h-4" />} Activate
          </button>
        </div>
      )}

      {step === 'done' && (
        <div className="space-y-2">
          <div className="inline-flex items-center gap-2 text-emerald-700 font-medium">
            <CheckCircle2 className="w-5 h-5" /> {key} activated — status: {finalStatus}
          </div>
          <p className="text-sm text-slate-600">The landscape backfill is running; news will flow on the next fetch cycle.</p>
          {onClose && <button onClick={onClose} className="text-sm text-indigo-600 hover:underline">Done</button>}
        </div>
      )}
    </div>
  );
}
