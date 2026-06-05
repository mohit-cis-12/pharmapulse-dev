import { useState } from "react";
import { DrugBackground } from "../types";
import { companyDocs, CompanyDoc } from "../services/docsLibrary";
import { Plus, Trash2, Edit3, Save, X, Beaker, BookOpen, ChevronDown, ChevronRight, CheckCircle2 } from "lucide-react";

interface DrugBackgroundManagerProps {
  backgrounds: DrugBackground[];
  onSave: (bg: DrugBackground) => void;
  onDelete: (id: string) => void;
  lastMatchedDoc?: string | null;
  docOverrides: Record<string, string>;
  onSaveDocOverride: (companyName: string, content: string) => Promise<void>;
  onDeleteDocOverride: (companyName: string) => Promise<void>;
}

export function DrugBackgroundManager({ backgrounds, onSave, onDelete, lastMatchedDoc, docOverrides, onSaveDocOverride, onDeleteDocOverride }: DrugBackgroundManagerProps) {
  const [isEditing, setIsEditing] = useState(false);
  const [editingBg, setEditingBg] = useState<DrugBackground | null>(null);
  const [libraryOpen, setLibraryOpen] = useState(true);
  const [expandedDoc, setExpandedDoc] = useState<string | null>(null);
  const [docEditingCompany, setDocEditingCompany] = useState<CompanyDoc | null>(null);
  const [docEditContent, setDocEditContent] = useState('');
  const [isSavingDoc, setIsSavingDoc] = useState(false);

  const handleNew = () => {
    setEditingBg({
      id: Date.now().toString(),
      name: "",
      mechanism: "",
      indications: "",
      competitors: "",
      notes: "",
    });
    setIsEditing(true);
  };

  const handleEdit = (bg: DrugBackground) => {
    setEditingBg(bg);
    setIsEditing(true);
  };

  const handleSave = () => {
    if (editingBg && editingBg.name) {
      onSave(editingBg);
      setIsEditing(false);
      setEditingBg(null);
    }
  };

  const toggleDoc = (name: string) => {
    setExpandedDoc(prev => (prev === name ? null : name));
  };

  return (
    <div className="flex flex-col h-full bg-white border border-slate-200 rounded-lg overflow-hidden relative">
      {/* Header */}
      <div className="p-4 border-b border-slate-100 bg-slate-50 flex justify-between items-center">
        <h3 className="text-xs font-bold uppercase tracking-tight text-slate-500">Drug Intelligence Library</h3>
        <button
          onClick={handleNew}
          className="bg-pharma-accent text-white p-1.5 rounded-md hover:bg-pharma-accent/90 transition-colors"
        >
          <Plus className="w-3.5 h-3.5" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto">
        {/* Company Library (DOCS) */}
        <div className="border-b border-slate-100">
          <button
            onClick={() => setLibraryOpen(v => !v)}
            className="w-full flex items-center justify-between px-4 py-3 text-left hover:bg-slate-50 transition-colors"
          >
            <div className="flex items-center gap-2">
              <BookOpen className="w-3.5 h-3.5 text-pharma-accent" />
              <span className="text-xs font-bold text-slate-700 uppercase tracking-tight">Company Background Library</span>
              <span className="text-[10px] bg-pharma-accent/10 text-pharma-accent px-2 py-0.5 rounded-full font-bold">
                {companyDocs.length}
              </span>
              {lastMatchedDoc && (
                <span className="text-[10px] bg-emerald-100 text-emerald-700 px-2 py-0.5 rounded-full font-bold flex items-center gap-1">
                  <CheckCircle2 className="w-2.5 h-2.5" />
                  matched
                </span>
              )}
            </div>
            {libraryOpen ? <ChevronDown className="w-3.5 h-3.5 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />}
          </button>

          {libraryOpen && (
            <div className="px-3 pb-3 space-y-1">
              {companyDocs.map((doc: CompanyDoc) => {
                const isMatched = lastMatchedDoc === doc.companyName;
                const isExpanded = expandedDoc === doc.companyName;
                return (
                  <div
                    key={doc.companyName}
                    className={`rounded-lg border transition-colors ${
                      isMatched
                        ? 'border-emerald-300 bg-emerald-50'
                        : 'border-slate-100 bg-white hover:border-slate-200'
                    }`}
                  >
                    <div className="flex items-center">
                      <button
                        onClick={() => toggleDoc(doc.companyName)}
                        className="flex-1 flex items-center gap-2 px-3 py-2 text-left min-w-0"
                      >
                        {isMatched && <CheckCircle2 className="w-3 h-3 text-emerald-500 flex-shrink-0" />}
                        <span className={`text-xs font-semibold truncate ${isMatched ? 'text-emerald-700' : 'text-slate-700'}`}>
                          {doc.companyName}
                        </span>
                        {docOverrides[doc.companyName] && (
                          <span className="text-[9px] bg-amber-100 text-amber-600 px-1.5 py-0.5 rounded font-bold flex-shrink-0">Modified</span>
                        )}
                        {doc.drugNames.length > 0 && (
                          <span className="text-[10px] text-slate-400 truncate hidden sm:block">
                            {doc.drugNames.slice(0, 2).join(', ')}
                          </span>
                        )}
                      </button>
                      <div className="flex items-center gap-0.5 pr-2 flex-shrink-0">
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            setDocEditContent(docOverrides[doc.companyName] ?? doc.fullContent);
                            setDocEditingCompany(doc);
                          }}
                          className="p-1 rounded text-slate-300 hover:text-pharma-accent hover:bg-slate-100 transition-colors"
                          title="Edit company background"
                        >
                          <Edit3 className="w-3 h-3" />
                        </button>
                        {isExpanded
                          ? <ChevronDown className="w-3 h-3 text-slate-400" />
                          : <ChevronRight className="w-3 h-3 text-slate-400" />}
                      </div>
                    </div>
                    {isExpanded && (
                      <div className="px-3 pb-3 border-t border-slate-100">
                        <pre className="mt-2 text-[10px] text-slate-600 whitespace-pre-wrap font-mono leading-relaxed max-h-48 overflow-y-auto">
                          {docOverrides[doc.companyName] ?? doc.fullContent}
                        </pre>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Manual Profiles */}
        <div className="p-4 space-y-3">
          {backgrounds.length === 0 && (
            <div className="flex flex-col items-center justify-center py-8 text-center opacity-30">
              <Beaker className="w-10 h-10 mb-3" />
              <p className="text-sm font-medium">No manual profiles</p>
              <p className="text-xs">Add custom drug profiles for assets not in the library above.</p>
            </div>
          )}
          {backgrounds.map((bg) => (
            <div key={bg.id} className="p-4 border border-slate-100 rounded-lg group hover:border-pharma-accent/30 transition-colors bg-white shadow-sm">
              <div className="flex justify-between items-start mb-2">
                <h4 className="text-sm font-bold text-slate-800">{bg.name}</h4>
                <div className="flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                  <button onClick={() => handleEdit(bg)} className="p-1 text-slate-400 hover:text-pharma-accent"><Edit3 className="w-4 h-4" /></button>
                  <button onClick={() => onDelete(bg.id)} className="p-1 text-slate-400 hover:text-red-500"><Trash2 className="w-4 h-4" /></button>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2 text-[10px]">
                <div className="text-slate-500">
                  <span className="font-bold uppercase tracking-tighter block text-[8px] opacity-60">MoA</span>
                  <p className="line-clamp-1">{bg.mechanism || 'N/A'}</p>
                </div>
                <div className="text-slate-500">
                  <span className="font-bold uppercase tracking-tighter block text-[8px] opacity-60">Indications</span>
                  <p className="line-clamp-1">{bg.indications || 'N/A'}</p>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {docEditingCompany && (
        <div className="absolute inset-0 bg-white z-50 p-6 flex flex-col overflow-y-auto">
          <div className="flex justify-between items-start mb-4">
            <div>
              <h3 className="text-sm font-bold uppercase tracking-widest text-slate-800 flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-pharma-accent" />
                Edit Company Background
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">{docEditingCompany.companyName}</p>
            </div>
            <div className="flex items-center gap-2">
              {docOverrides[docEditingCompany.companyName] && (
                <span className="text-[9px] bg-amber-100 text-amber-700 px-2 py-0.5 rounded font-bold uppercase">Modified</span>
              )}
              <button onClick={() => setDocEditingCompany(null)} className="p-1 text-slate-400 hover:text-slate-600">
                <X className="w-5 h-5" />
              </button>
            </div>
          </div>

          <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Markdown Content</label>
          <textarea
            value={docEditContent}
            onChange={(e) => setDocEditContent(e.target.value)}
            className="flex-1 min-h-[300px] p-3 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none transition-all resize-none font-mono text-[11px] leading-relaxed"
          />

          <div className="flex gap-3 mt-4">
            {docOverrides[docEditingCompany.companyName] && (
              <button
                onClick={async () => {
                  await onDeleteDocOverride(docEditingCompany.companyName);
                  setDocEditingCompany(null);
                }}
                className="px-4 py-2.5 rounded-lg text-xs font-bold border border-slate-200 text-slate-500 hover:border-red-200 hover:text-red-600 transition-colors"
              >
                Reset to Default
              </button>
            )}
            <button
              onClick={async () => {
                setIsSavingDoc(true);
                await onSaveDocOverride(docEditingCompany.companyName, docEditContent);
                setIsSavingDoc(false);
                setDocEditingCompany(null);
              }}
              disabled={isSavingDoc}
              className="flex-1 bg-pharma-accent text-white py-2.5 rounded-lg text-xs font-bold shadow-md hover:bg-pharma-accent/90 transition-all flex items-center justify-center gap-2 disabled:opacity-50"
            >
              <Save className="w-4 h-4" />
              {isSavingDoc ? 'Saving...' : 'Save Override'}
            </button>
          </div>
        </div>
      )}

      {isEditing && editingBg && (
        <div className="absolute inset-0 bg-white z-50 p-6 flex flex-col overflow-y-auto">
          <div className="flex justify-between items-center mb-6">
            <h3 className="text-sm font-bold uppercase tracking-widest text-slate-800 flex items-center gap-2">
              <Beaker className="w-4 h-4 text-pharma-accent" />
              Drug Profile Configuration
            </h3>
            <button onClick={() => setIsEditing(false)} className="p-1 text-slate-400 hover:text-slate-600"><X className="w-5 h-5" /></button>
          </div>

          <div className="space-y-4">
            <div>
              <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Drug Name / ID</label>
              <input
                type="text"
                value={editingBg.name}
                onChange={(e) => setEditingBg({...editingBg, name: e.target.value})}
                placeholder="e.g. Pembrolizumab (Keytruda)"
                className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs"
              />
            </div>

            <div>
              <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Mechanism of Action</label>
              <textarea
                value={editingBg.mechanism}
                onChange={(e) => setEditingBg({...editingBg, mechanism: e.target.value})}
                placeholder="Describe molecular target and pathway..."
                className="w-full h-20 p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none transition-all resize-none text-[11px]"
              />
            </div>

            <div>
              <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Primary Indications</label>
              <input
                type="text"
                value={editingBg.indications}
                onChange={(e) => setEditingBg({...editingBg, indications: e.target.value})}
                placeholder="e.g. NSCLC, Melanoma, HCC"
                className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs"
              />
            </div>

            <div>
              <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Key Competitors</label>
              <input
                type="text"
                value={editingBg.competitors}
                onChange={(e) => setEditingBg({...editingBg, competitors: e.target.value})}
                placeholder="List major competing brands..."
                className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs"
              />
            </div>

            <div>
              <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Tactical Intelligence Notes</label>
              <textarea
                value={editingBg.notes}
                onChange={(e) => setEditingBg({...editingBg, notes: e.target.value})}
                placeholder="Add proprietary context or historical takeaways..."
                className="w-full h-32 p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none transition-all resize-none text-[11px]"
              />
            </div>

            <button
              onClick={handleSave}
              className="w-full bg-pharma-accent text-white py-3 rounded-lg text-xs font-bold shadow-md hover:bg-pharma-accent/90 transition-all flex items-center justify-center gap-2"
            >
              <Save className="w-4 h-4" /> Save Background Information
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
