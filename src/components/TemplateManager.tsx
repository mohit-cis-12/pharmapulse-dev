import { useState } from "react";
import { SummaryTemplate, HumanizationTemplate } from "../types";
import { Plus, Trash2, Edit3, Save, X, Wand2 } from "lucide-react";
import { HumanizationTemplateEditor } from "./HumanizationTemplateEditor";

interface TemplateManagerProps {
  templates: SummaryTemplate[];
  onSave: (template: SummaryTemplate) => void;
  onDelete: (id: string) => void;
  humanizationTemplates: HumanizationTemplate[];
  onSaveHumanization: (template: HumanizationTemplate) => void;
  onDeleteHumanization: (id: string) => void;
}

export function TemplateManager({ templates, onSave, onDelete, humanizationTemplates, onSaveHumanization, onDeleteHumanization }: TemplateManagerProps) {
  const [isEditing, setIsEditing] = useState(false);
  const [editingTemplate, setEditingTemplate] = useState<SummaryTemplate | null>(null);
  const [editingHumanization, setEditingHumanization] = useState<HumanizationTemplate | null>(null);

  const handleNew = () => {
    setEditingTemplate({ id: Date.now().toString(), label: "", structure: "" });
    setIsEditing(true);
  };

  const handleEdit = (template: SummaryTemplate) => {
    setEditingTemplate(template);
    setIsEditing(true);
  };

  const handleSave = () => {
    if (editingTemplate && editingTemplate.label && editingTemplate.structure) {
      onSave(editingTemplate);
      setIsEditing(false);
      setEditingTemplate(null);
    }
  };

  const handleNewHumanization = () => {
    setEditingHumanization({
      id: Date.now().toString(),
      label: "",
      tone: "",
      sentenceStyle: "",
      transitionStyle: "",
      paragraphLength: "short",
      formalityLevel: "semi-formal",
      preferredVocabulary: "",
      avoidedVocabulary: "",
      writingExamples: [],
    });
  };

  return (
    <div className="flex flex-col h-full bg-white border border-slate-200 rounded-lg overflow-hidden relative">
      {/* ── Summary Templates Section ─────────────────────────────────────── */}
      <div className="p-4 border-b border-slate-100 bg-slate-50 flex justify-between items-center shrink-0">
        <h3 className="text-xs font-bold uppercase tracking-tight text-slate-500">Categories & Templates</h3>
        <button
          onClick={handleNew}
          className="bg-pharma-accent text-white p-1.5 rounded-md hover:bg-pharma-accent/90 transition-colors"
        >
          <Plus className="w-3.5 h-3.5" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto">
        <div className="p-4 space-y-3">
          {templates.map((t) => (
            <div key={t.id} className="p-3 border border-slate-100 rounded-lg group hover:border-pharma-accent/30 transition-colors bg-slate-50/30">
              <div className="flex justify-between items-start">
                <div>
                  <h4 className="text-xs font-bold text-slate-700">{t.label}</h4>
                  <p className="text-[10px] text-slate-400 mt-1 line-clamp-2 italic">
                    {t.structure.split('\n').filter(l => l.trim()).join(' • ')}
                  </p>
                </div>
                <div className="flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                  <button onClick={() => handleEdit(t)} className="p-1 text-slate-400 hover:text-pharma-accent"><Edit3 className="w-3.5 h-3.5" /></button>
                  {!t.isDefault ? (
                    <button onClick={() => onDelete(t.id)} className="p-1 text-slate-400 hover:text-red-500"><Trash2 className="w-3.5 h-3.5" /></button>
                  ) : (
                    <span className="text-[8px] bg-slate-200 px-1 rounded font-bold text-slate-500 uppercase mt-0.5">System Default</span>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>

        {/* ── Humanization Templates Section ────────────────────────────────── */}
        <div className="border-t border-slate-100 mt-2">
          <div className="p-4 bg-slate-50/60 flex justify-between items-center">
            <div className="flex items-center gap-2">
              <Wand2 className="w-3.5 h-3.5 text-purple-500" />
              <h3 className="text-xs font-bold uppercase tracking-tight text-slate-500">Humanization & Writing Style</h3>
            </div>
            <button
              onClick={handleNewHumanization}
              className="bg-purple-600 text-white p-1.5 rounded-md hover:bg-purple-700 transition-colors"
            >
              <Plus className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="p-4 pt-0 space-y-3">
            {humanizationTemplates.length === 0 && (
              <p className="text-[10px] text-slate-400 italic text-center py-4">
                No humanization templates yet. Click + to create one.
              </p>
            )}
            {humanizationTemplates.map((t) => (
              <div key={t.id} className="p-3 border border-slate-100 rounded-lg group hover:border-purple-200 transition-colors bg-slate-50/30">
                <div className="flex justify-between items-start">
                  <div>
                    <div className="flex items-center gap-2">
                      <h4 className="text-xs font-bold text-slate-700">{t.label}</h4>
                      {t.writingExamples.length > 0 && (
                        <span className="text-[8px] bg-purple-100 text-purple-600 px-1.5 py-0.5 rounded font-bold">
                          {t.writingExamples.length} example{t.writingExamples.length !== 1 ? 's' : ''}
                        </span>
                      )}
                    </div>
                    <p className="text-[10px] text-slate-400 mt-1 italic">{t.tone || 'No tone configured'}</p>
                  </div>
                  <div className="flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                    <button onClick={() => setEditingHumanization(t)} className="p-1 text-slate-400 hover:text-purple-500"><Edit3 className="w-3.5 h-3.5" /></button>
                    {!t.isDefault ? (
                      <button onClick={() => onDeleteHumanization(t.id)} className="p-1 text-slate-400 hover:text-red-500"><Trash2 className="w-3.5 h-3.5" /></button>
                    ) : (
                      <span className="text-[8px] bg-slate-200 px-1 rounded font-bold text-slate-500 uppercase mt-0.5">Default</span>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* ── Summary Template Edit Modal ──────────────────────────────────── */}
      {isEditing && editingTemplate && (
        <div className="absolute inset-0 bg-white/95 backdrop-blur-sm z-50 p-6 flex flex-col">
          <div className="flex justify-between items-center mb-6">
            <h3 className="text-sm font-bold uppercase tracking-widest text-slate-800">
              {editingTemplate.isDefault ? 'Edit Default Category' : 'Configure Custom Category'}
            </h3>
            <button onClick={() => setIsEditing(false)} className="p-1 text-slate-400 hover:text-slate-600"><X className="w-5 h-5" /></button>
          </div>

          <div className="space-y-6">
            <div>
              <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Category Label</label>
              <input
                type="text"
                value={editingTemplate.label}
                onChange={(e) => setEditingTemplate({ ...editingTemplate, label: e.target.value })}
                placeholder="e.g. Oncology Pipeline Update"
                className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none transition-all text-xs"
              />
            </div>

            <div>
              <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Structure Protocol (One bullet per field)</label>
              <textarea
                value={editingTemplate.structure}
                onChange={(e) => setEditingTemplate({ ...editingTemplate, structure: e.target.value })}
                placeholder="- Key Data Point 1\n- Key Data Point 2"
                className="w-full h-48 p-3 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none transition-all resize-none font-mono text-[11px] leading-relaxed"
              />
              <p className="text-[10px] text-slate-400 mt-2 italic">The AI will strictly follow these bullet points as output sections.</p>
            </div>

            <button
              onClick={handleSave}
              className="w-full bg-pharma-navy text-white py-2.5 rounded-lg text-xs font-bold shadow-md hover:bg-slate-800 transition-all flex items-center justify-center gap-2"
            >
              <Save className="w-4 h-4" /> Save Category & Template
            </button>
          </div>
        </div>
      )}

      {/* ── Humanization Template Edit Modal ─────────────────────────────── */}
      {editingHumanization && (
        <HumanizationTemplateEditor
          template={editingHumanization}
          onSave={(t) => { onSaveHumanization(t); setEditingHumanization(null); }}
          onClose={() => setEditingHumanization(null)}
        />
      )}
    </div>
  );
}
