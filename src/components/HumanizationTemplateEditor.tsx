import { useState, useRef } from "react";
import { HumanizationTemplate, WritingExample } from "../types";
import { X, Save, Plus, Trash2, AlertTriangle, Upload } from "lucide-react";

interface HumanizationTemplateEditorProps {
  template: HumanizationTemplate;
  onSave: (template: HumanizationTemplate) => void;
  onClose: () => void;
}

export function HumanizationTemplateEditor({ template, onSave, onClose }: HumanizationTemplateEditorProps) {
  const [draft, setDraft] = useState<HumanizationTemplate>({ ...template, writingExamples: [...template.writingExamples] });
  const [pasteBuffer, setPasteBuffer] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);

  const update = (patch: Partial<HumanizationTemplate>) => setDraft(prev => ({ ...prev, ...patch }));

  const addExample = () => {
    const trimmed = pasteBuffer.trim();
    if (!trimmed) return;
    const ex: WritingExample = { id: Date.now().toString(), content: trimmed, sourceLabel: "Pasted text" };
    update({ writingExamples: [...draft.writingExamples, ex] });
    setPasteBuffer("");
  };

  const removeExample = (id: string) => {
    update({ writingExamples: draft.writingExamples.filter(e => e.id !== id) });
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    files.forEach(file => {
      const reader = new FileReader();
      reader.onload = () => {
        const content = (reader.result as string).trim();
        if (!content) return;
        const ex: WritingExample = { id: Date.now().toString() + Math.random(), content, sourceLabel: file.name };
        setDraft(prev => ({ ...prev, writingExamples: [...prev.writingExamples, ex] }));
      };
      reader.readAsText(file);
    });
    e.target.value = "";
  };

  const canSave = draft.label.trim() !== "";

  return (
    <div className="absolute inset-0 bg-white/98 backdrop-blur-sm z-50 flex flex-col overflow-hidden">
      <div className="p-4 border-b border-slate-100 bg-slate-50 flex justify-between items-center shrink-0">
        <h3 className="text-xs font-bold uppercase tracking-widest text-slate-800">
          {draft.isDefault ? "Edit Writing Style Template" : "Configure Writing Style Template"}
        </h3>
        <button onClick={onClose} className="p-1 text-slate-400 hover:text-slate-600">
          <X className="w-5 h-5" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-6 space-y-5">
        {/* Template Name */}
        <div>
          <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1.5">Template Name</label>
          <input
            type="text"
            value={draft.label}
            onChange={e => update({ label: e.target.value })}
            placeholder="e.g. Pharma CI Analyst Style"
            className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all"
          />
        </div>

        <div className="grid grid-cols-2 gap-4">
          {/* Tone */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1.5">Tone</label>
            <input
              type="text"
              value={draft.tone}
              onChange={e => update({ tone: e.target.value })}
              placeholder="e.g. analytical and direct"
              className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all"
            />
          </div>

          {/* Formality Level */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1.5">Formality Level</label>
            <select
              value={draft.formalityLevel}
              onChange={e => update({ formalityLevel: e.target.value as HumanizationTemplate['formalityLevel'] })}
              className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all bg-white"
            >
              <option value="formal">Formal</option>
              <option value="semi-formal">Semi-formal</option>
              <option value="conversational">Conversational</option>
            </select>
          </div>

          {/* Sentence Style */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1.5">Sentence Style</label>
            <input
              type="text"
              value={draft.sentenceStyle}
              onChange={e => update({ sentenceStyle: e.target.value })}
              placeholder="e.g. implication-first, concise"
              className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all"
            />
          </div>

          {/* Paragraph Length */}
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1.5">Paragraph Length</label>
            <select
              value={draft.paragraphLength}
              onChange={e => update({ paragraphLength: e.target.value as HumanizationTemplate['paragraphLength'] })}
              className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all bg-white"
            >
              <option value="short">Short</option>
              <option value="medium">Medium</option>
              <option value="long">Long</option>
            </select>
          </div>
        </div>

        {/* Transition Style */}
        <div>
          <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1.5">Transition Style</label>
          <input
            type="text"
            value={draft.transitionStyle}
            onChange={e => update({ transitionStyle: e.target.value })}
            placeholder="e.g. however, notably, this suggests"
            className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all"
          />
        </div>

        {/* Vocabulary */}
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1.5">Preferred Vocabulary</label>
            <textarea
              value={draft.preferredVocabulary}
              onChange={e => update({ preferredVocabulary: e.target.value })}
              placeholder="pipeline, readout, inflection point"
              rows={3}
              className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all resize-none"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1.5">Avoid These Words</label>
            <textarea
              value={draft.avoidedVocabulary}
              onChange={e => update({ avoidedVocabulary: e.target.value })}
              placeholder="game-changer, revolutionary, groundbreaking"
              rows={3}
              className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all resize-none"
            />
          </div>
        </div>

        {/* Writing Examples */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400">Writing Examples ({draft.writingExamples.length})</label>
            <div className="flex items-center gap-1 text-[9px] text-amber-600 font-medium">
              <AlertTriangle className="w-3 h-3" />
              <span>Used for tone only — no facts are reused</span>
            </div>
          </div>

          <textarea
            value={pasteBuffer}
            onChange={e => setPasteBuffer(e.target.value)}
            placeholder="Paste an analyst writing example here..."
            rows={5}
            className="w-full p-3 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs transition-all resize-none font-mono leading-relaxed"
          />

          <div className="flex gap-2 mt-2">
            <button
              onClick={addExample}
              disabled={!pasteBuffer.trim()}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-pharma-accent text-white rounded-md text-[10px] font-bold disabled:opacity-40 hover:bg-pharma-accent/90 transition-colors"
            >
              <Plus className="w-3 h-3" /> Add Example
            </button>
            <button
              onClick={() => fileInputRef.current?.click()}
              className="flex items-center gap-1.5 px-3 py-1.5 border border-slate-200 text-slate-500 rounded-md text-[10px] font-bold hover:border-pharma-accent/40 hover:text-pharma-accent transition-colors"
            >
              <Upload className="w-3 h-3" /> Upload File (.txt, .md)
            </button>
            <input ref={fileInputRef} type="file" accept=".txt,.md" multiple onChange={handleFileUpload} className="hidden" />
          </div>

          {draft.writingExamples.length > 0 && (
            <div className="mt-3 space-y-2 max-h-48 overflow-y-auto">
              {draft.writingExamples.map((ex, i) => (
                <div key={ex.id} className="flex items-start gap-2 p-2.5 bg-slate-50 border border-slate-100 rounded-lg group">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-1">
                      <span className="text-[9px] font-bold text-slate-400 uppercase tracking-wider">Example {i + 1}</span>
                      <span className="text-[9px] text-slate-300">{ex.sourceLabel}</span>
                    </div>
                    <p className="text-[10px] text-slate-500 line-clamp-2 leading-relaxed">{ex.content}</p>
                  </div>
                  <button onClick={() => removeExample(ex.id)} className="p-1 text-slate-300 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-all shrink-0">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="p-4 border-t border-slate-100 shrink-0">
        <button
          onClick={() => canSave && onSave(draft)}
          disabled={!canSave}
          className="w-full bg-pharma-navy text-white py-2.5 rounded-lg text-xs font-bold shadow-md hover:bg-slate-800 transition-all flex items-center justify-center gap-2 disabled:opacity-40"
        >
          <Save className="w-4 h-4" /> Save Writing Style Template
        </button>
      </div>
    </div>
  );
}
