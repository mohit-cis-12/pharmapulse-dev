// Final-Alert Debrief — paste a shipped, client-shared alert; the system
// extracts durable background intel for every company/asset, you review &
// edit it, then save. Saved intel surfaces on entity pages and is fed back
// into future alert / battlecard / summary generation so the knowledge base
// learns from every alert.
import { useState } from 'react';
import {
  Sparkles, Loader2, Save, CheckCircle2, AlertTriangle, Plus, Trash2,
  Building2, FlaskConical, Pill, BookOpenCheck,
} from 'lucide-react';
import {
  analyzeDebrief, saveDebrief, type EntityProposal, type FactItem,
} from './api';

interface EditFact extends FactItem {
  include: boolean;
}
interface EditEntity {
  entity_type: string;
  entity_value: string;
  name: string;
  facts: EditFact[];
}

const CATEGORIES = ['pipeline', 'clinical', 'regulatory', 'deal', 'commercial', 'other'];

const TYPE_ICON: Record<string, typeof Building2> = {
  company: Building2,
  molecule: FlaskConical,
  product: Pill,
};

function toEdit(p: EntityProposal): EditEntity {
  return {
    entity_type: p.entity_type,
    entity_value: p.entity_value,
    name: p.name,
    facts: p.facts.map((f) => ({ ...f, include: true })),
  };
}

export function DebriefPanel() {
  const [text, setText] = useState('');
  const [sourceLabel, setSourceLabel] = useState('');
  const [analyzing, setAnalyzing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [entities, setEntities] = useState<EditEntity[] | null>(null);
  const [savedCount, setSavedCount] = useState<number | null>(null);

  const includedCount = (entities || []).reduce(
    (n, e) => n + e.facts.filter((f) => f.include && f.fact.trim()).length,
    0,
  );

  async function handleAnalyze() {
    setError(null);
    setSavedCount(null);
    setEntities(null);
    setAnalyzing(true);
    try {
      const res = await analyzeDebrief(text);
      const edit = res.entities.map(toEdit);
      setEntities(edit);
      if (edit.length === 0) {
        setError('No durable entity facts were found in this alert. Try pasting more of the alert body.');
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Analysis failed.');
    } finally {
      setAnalyzing(false);
    }
  }

  async function handleSave() {
    if (!entities) return;
    setError(null);
    setSaving(true);
    try {
      const payload: EntityProposal[] = entities
        .map((e) => ({
          entity_type: e.entity_type,
          entity_value: e.entity_value,
          name: e.name,
          facts: e.facts
            .filter((f) => f.include && f.fact.trim())
            .map((f) => ({ fact: f.fact.trim(), category: f.category })),
        }))
        .filter((e) => e.facts.length > 0);
      const res = await saveDebrief(payload, sourceLabel.trim() || null);
      setSavedCount(res.saved);
      setEntities(null);
      setText('');
      setSourceLabel('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Save failed.');
    } finally {
      setSaving(false);
    }
  }

  function patchFact(ei: number, fi: number, patch: Partial<EditFact>) {
    setEntities((prev) => {
      if (!prev) return prev;
      const next = prev.map((e) => ({ ...e, facts: e.facts.map((f) => ({ ...f })) }));
      next[ei].facts[fi] = { ...next[ei].facts[fi], ...patch };
      return next;
    });
  }
  function addFact(ei: number) {
    setEntities((prev) => {
      if (!prev) return prev;
      const next = prev.map((e) => ({ ...e, facts: e.facts.map((f) => ({ ...f })) }));
      next[ei].facts.push({ fact: '', category: 'other', include: true });
      return next;
    });
  }
  function removeFact(ei: number, fi: number) {
    setEntities((prev) => {
      if (!prev) return prev;
      const next = prev.map((e) => ({ ...e, facts: e.facts.map((f) => ({ ...f })) }));
      next[ei].facts.splice(fi, 1);
      return next;
    });
  }

  return (
    <div className="bg-white border border-slate-200 rounded-lg shadow-sm">
      <div className="px-6 py-4 border-b border-slate-100 bg-slate-50/70 flex items-center gap-3">
        <div className="w-9 h-9 rounded-lg bg-brand/10 flex items-center justify-center">
          <BookOpenCheck className="w-5 h-5 text-brand" />
        </div>
        <div>
          <h3 className="text-base font-bold text-slate-800 tracking-tight">Final-Alert Debrief</h3>
          <p className="text-xs text-slate-400 mt-0.5">
            Paste the final alert you shared with the client — the system learns background intel for
            every company &amp; asset, and feeds it back into future generation.
          </p>
        </div>
      </div>

      <div className="p-6 flex flex-col gap-5">
        {/* Intake */}
        <div className="flex flex-col gap-3">
          <input
            type="text"
            value={sourceLabel}
            onChange={(e) => setSourceLabel(e.target.value)}
            placeholder="Source label (optional) — e.g. 'Novo Q2 FY25 alert'"
            className="w-full border border-slate-200 rounded-md px-3 py-2 text-sm outline-none focus:border-brand"
          />
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste the full final alert text here…"
            rows={10}
            className="w-full border border-slate-200 rounded-md px-3 py-3 text-sm outline-none focus:border-brand font-mono leading-relaxed resize-y"
          />
          <div className="flex items-center gap-3">
            <button
              onClick={handleAnalyze}
              disabled={analyzing || text.trim().length < 20}
              className="inline-flex items-center gap-2 bg-brand text-white text-sm font-semibold px-4 py-2 rounded-md hover:bg-brand-dark transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {analyzing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
              {analyzing ? 'Analyzing…' : 'Analyze & extract intel'}
            </button>
            {text.trim().length > 0 && text.trim().length < 20 && (
              <span className="text-xs text-slate-400">Paste a bit more of the alert.</span>
            )}
          </div>
        </div>

        {/* Feedback */}
        {error && (
          <div className="flex items-start gap-2 bg-amber-50 border border-amber-200 text-amber-800 rounded-md px-3 py-2 text-sm">
            <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        {savedCount !== null && (
          <div className="flex items-center gap-2 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-md px-3 py-2 text-sm">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>
              Saved <b>{savedCount}</b> intel {savedCount === 1 ? 'fact' : 'facts'}. They now appear on
              the entity pages and enrich future alerts.
            </span>
          </div>
        )}

        {/* Review */}
        {entities && entities.length > 0 && (
          <div className="flex flex-col gap-4">
            <div className="flex items-center justify-between border-t border-slate-100 pt-4">
              <p className="text-sm font-semibold text-slate-700">
                Proposed intel — review &amp; edit before saving
                <span className="ml-2 text-xs font-normal text-slate-400">
                  {entities.length} {entities.length === 1 ? 'entity' : 'entities'} · {includedCount} selected
                </span>
              </p>
              <button
                onClick={handleSave}
                disabled={saving || includedCount === 0}
                className="inline-flex items-center gap-2 bg-emerald-600 text-white text-sm font-semibold px-4 py-2 rounded-md hover:bg-emerald-700 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                {saving ? 'Saving…' : `Save ${includedCount} to Intel`}
              </button>
            </div>

            {entities.map((ent, ei) => {
              const Icon = TYPE_ICON[ent.entity_type] || Building2;
              return (
                <div key={`${ent.entity_type}:${ent.entity_value}`} className="border border-slate-200 rounded-lg overflow-hidden">
                  <div className="flex items-center gap-2 bg-slate-50 px-4 py-2.5 border-b border-slate-100">
                    <Icon className="w-4 h-4 text-brand" />
                    <span className="font-semibold text-slate-800 text-sm">{ent.entity_value}</span>
                    <span className="text-[10px] uppercase tracking-wider font-bold text-slate-400 bg-white border border-slate-200 px-1.5 py-0.5 rounded">
                      {ent.entity_type}
                    </span>
                    {ent.name && ent.name.toLowerCase() !== ent.entity_value.toLowerCase() && (
                      <span className="text-xs text-slate-400">as written: “{ent.name}”</span>
                    )}
                  </div>
                  <div className="divide-y divide-slate-100">
                    {ent.facts.map((f, fi) => (
                      <div key={fi} className="flex items-start gap-3 px-4 py-2.5">
                        <input
                          type="checkbox"
                          checked={f.include}
                          onChange={(e) => patchFact(ei, fi, { include: e.target.checked })}
                          className="mt-2 w-4 h-4 accent-brand shrink-0"
                        />
                        <textarea
                          value={f.fact}
                          onChange={(e) => patchFact(ei, fi, { fact: e.target.value })}
                          rows={1}
                          className={`flex-1 border border-slate-200 rounded px-2 py-1.5 text-sm outline-none focus:border-brand resize-y ${
                            f.include ? '' : 'opacity-50'
                          }`}
                        />
                        <select
                          value={f.category}
                          onChange={(e) => patchFact(ei, fi, { category: e.target.value })}
                          className="border border-slate-200 rounded px-2 py-1.5 text-xs text-slate-600 outline-none focus:border-brand shrink-0"
                        >
                          {CATEGORIES.map((c) => (
                            <option key={c} value={c}>{c}</option>
                          ))}
                        </select>
                        <button
                          onClick={() => removeFact(ei, fi)}
                          className="mt-1 p-1 text-slate-300 hover:text-red-500 transition-colors shrink-0"
                          title="Remove this fact"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    ))}
                  </div>
                  <button
                    onClick={() => addFact(ei)}
                    className="w-full flex items-center justify-center gap-1.5 px-4 py-2 text-xs font-medium text-slate-400 hover:text-brand hover:bg-brand-50 transition-colors border-t border-slate-100"
                  >
                    <Plus className="w-3.5 h-3.5" /> Add a fact
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
