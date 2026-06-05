import { useState } from "react";
import { DrugBackground } from "../types";
import { MatchedBackground } from "../services/docsLibrary";
import { Database, Edit3, X, Save, BookOpen, Beaker } from "lucide-react";

interface MatchedBackgroundBannerProps {
  match: MatchedBackground;
  backgrounds: DrugBackground[];
  docOverrides: Record<string, string>;
  onSaveDocOverride: (companyName: string, content: string) => Promise<void>;
  onDeleteDocOverride: (companyName: string) => Promise<void>;
  onSaveBackground: (bg: DrugBackground) => Promise<void>;
}

export function MatchedBackgroundBanner({
  match,
  backgrounds,
  docOverrides,
  onSaveDocOverride,
  onDeleteDocOverride,
  onSaveBackground,
}: MatchedBackgroundBannerProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [docEditContent, setDocEditContent] = useState('');
  const [bgEditDraft, setBgEditDraft] = useState<DrugBackground | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const isModified = match.matchType === 'company-library' && !!docOverrides[match.companyName];

  const handleOpenEdit = () => {
    if (match.matchType === 'company-library') {
      setDocEditContent(docOverrides[match.companyName] ?? match.fullContent);
    } else {
      const bg = backgrounds.find(b => b.id === match.backgroundId);
      if (bg) setBgEditDraft({ ...bg });
    }
    setModalOpen(true);
  };

  const handleSaveDoc = async () => {
    setIsSaving(true);
    await onSaveDocOverride(match.companyName, docEditContent);
    setIsSaving(false);
    setModalOpen(false);
  };

  const handleResetToDefault = async () => {
    await onDeleteDocOverride(match.companyName);
    setModalOpen(false);
  };

  const handleSaveBg = async () => {
    if (!bgEditDraft) return;
    setIsSaving(true);
    await onSaveBackground(bgEditDraft);
    setIsSaving(false);
    setModalOpen(false);
  };

  return (
    <>
      <div className="bg-blue-50 border border-blue-200 rounded-xl px-4 py-3 flex items-center justify-between gap-4 shadow-sm">
        <div className="flex items-center gap-3 min-w-0">
          <Database className="w-4 h-4 text-blue-500 flex-shrink-0" />
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-bold text-blue-800">{match.companyName}</span>
              <span className={`text-[10px] px-2 py-0.5 rounded-full font-bold uppercase tracking-wide flex-shrink-0 ${
                match.matchType === 'company-library'
                  ? 'bg-blue-200 text-blue-700'
                  : 'bg-violet-100 text-violet-700'
              }`}>
                {match.matchType === 'company-library' ? 'Company Library' : 'Manual Profile'}
              </span>
              {isModified && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-700 font-bold flex-shrink-0">Modified</span>
              )}
              <span className="text-[10px] text-blue-500 font-medium">Background injected into AI prompt</span>
            </div>
            <p className="text-[10px] text-blue-600/70 mt-0.5 line-clamp-1 italic font-mono">
              {match.contentPreview}...
            </p>
          </div>
        </div>
        <button
          onClick={handleOpenEdit}
          className="flex-shrink-0 flex items-center gap-1.5 text-xs font-semibold text-blue-700 hover:text-blue-900 border border-blue-300 hover:border-blue-400 px-3 py-1.5 rounded-lg bg-white hover:bg-blue-50 transition-colors"
        >
          <Edit3 className="w-3.5 h-3.5" /> Edit Background
        </button>
      </div>

      {modalOpen && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
          <div className="bg-white rounded-xl shadow-2xl w-full max-w-2xl flex flex-col max-h-[85vh]">
            {/* Header */}
            <div className="flex justify-between items-start p-6 border-b border-slate-100">
              <div>
                <h3 className="text-sm font-bold uppercase tracking-widest text-slate-800 flex items-center gap-2">
                  {match.matchType === 'company-library'
                    ? <BookOpen className="w-4 h-4 text-pharma-accent" />
                    : <Beaker className="w-4 h-4 text-pharma-accent" />}
                  Edit Background Intel
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">{match.companyName}</p>
              </div>
              <div className="flex items-center gap-2">
                {isModified && (
                  <span className="text-[9px] bg-amber-100 text-amber-700 px-2 py-0.5 rounded font-bold uppercase">Modified</span>
                )}
                <button onClick={() => setModalOpen(false)} className="p-1 text-slate-400 hover:text-slate-600">
                  <X className="w-5 h-5" />
                </button>
              </div>
            </div>

            {/* Body */}
            <div className="flex-1 overflow-y-auto p-6 space-y-4">
              {match.matchType === 'company-library' ? (
                <>
                  <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">
                    Markdown Content
                  </label>
                  <textarea
                    value={docEditContent}
                    onChange={(e) => setDocEditContent(e.target.value)}
                    className="w-full min-h-[320px] p-3 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none transition-all resize-none font-mono text-[11px] leading-relaxed"
                  />
                </>
              ) : bgEditDraft ? (
                <>
                  <div>
                    <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Drug Name / ID</label>
                    <input
                      type="text"
                      value={bgEditDraft.name}
                      onChange={(e) => setBgEditDraft({ ...bgEditDraft, name: e.target.value })}
                      className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Mechanism of Action</label>
                    <textarea
                      value={bgEditDraft.mechanism}
                      onChange={(e) => setBgEditDraft({ ...bgEditDraft, mechanism: e.target.value })}
                      className="w-full h-20 p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none resize-none text-[11px]"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Primary Indications</label>
                    <input
                      type="text"
                      value={bgEditDraft.indications}
                      onChange={(e) => setBgEditDraft({ ...bgEditDraft, indications: e.target.value })}
                      className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Key Competitors</label>
                    <input
                      type="text"
                      value={bgEditDraft.competitors}
                      onChange={(e) => setBgEditDraft({ ...bgEditDraft, competitors: e.target.value })}
                      className="w-full p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-2">Tactical Intelligence Notes</label>
                    <textarea
                      value={bgEditDraft.notes}
                      onChange={(e) => setBgEditDraft({ ...bgEditDraft, notes: e.target.value })}
                      className="w-full h-28 p-2.5 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none resize-none text-[11px]"
                    />
                  </div>
                </>
              ) : null}
            </div>

            {/* Footer */}
            <div className="flex gap-3 p-6 border-t border-slate-100">
              {match.matchType === 'company-library' && isModified && (
                <button
                  onClick={handleResetToDefault}
                  className="px-4 py-2.5 rounded-lg text-xs font-bold border border-slate-200 text-slate-500 hover:border-red-200 hover:text-red-600 transition-colors"
                >
                  Reset to Default
                </button>
              )}
              <button
                onClick={match.matchType === 'company-library' ? handleSaveDoc : handleSaveBg}
                disabled={isSaving}
                className="flex-1 bg-pharma-accent text-white py-2.5 rounded-lg text-xs font-bold shadow-md hover:bg-pharma-accent/90 transition-all flex items-center justify-center gap-2 disabled:opacity-50"
              >
                <Save className="w-4 h-4" />
                {isSaving ? 'Saving...' : match.matchType === 'company-library' ? 'Save Override' : 'Save Profile'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
