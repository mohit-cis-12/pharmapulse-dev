import { LayoutDashboard, ClipboardList, Beaker, Search, Trash2, DownloadCloud, History, X, Network, ChevronRight, BookOpenCheck } from "lucide-react";
import { NewsSummary } from "../types";
import { useAuth } from "../auth/AuthContext";
import logoUrl from "../assets/logo.jpg";

interface SidebarProps {
  currentView: 'dashboard' | 'templates' | 'backgrounds' | 'debrief' | 'scaling';
  onViewChange: (view: 'dashboard' | 'templates' | 'backgrounds' | 'debrief' | 'scaling') => void;
  onSwitchToPipeline: () => void;
  history: NewsSummary[];
  searchQuery: string;
  onSearchChange: (query: string) => void;
  currentHistoryId: string | null;
  onSelectHistory: (item: NewsSummary) => void;
  onClearHistory: () => void;
  onDeleteHistory: (e: React.MouseEvent, id: string) => void;
  onExportCSV: () => void;
}

export function Sidebar({
  currentView,
  onViewChange,
  onSwitchToPipeline,
  history,
  searchQuery,
  onSearchChange,
  currentHistoryId,
  onSelectHistory,
  onClearHistory,
  onDeleteHistory,
  onExportCSV
}: SidebarProps) {
  const { can } = useAuth();
  const showTemplates = can('content.templates');
  const showBackgrounds = can('content.backgrounds');
  const showSystems = showTemplates || showBackgrounds;

  const filteredHistory = history.filter(h =>
    h.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
    h.type.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const navBtn = (active: boolean) =>
    `flex items-center gap-3 px-3 py-2 rounded-lg text-body font-semibold transition-colors w-full ${
      active ? 'bg-brand-50 text-brand' : 'text-slate-500 hover:text-brand hover:bg-slate-50'}`;
  const navIcon = (active: boolean) => `w-4 h-4 ${active ? 'text-brand' : 'text-slate-400'}`;

  return (
    <aside className="w-72 bg-white border-r border-slate-200 flex flex-col h-screen sticky top-0 overflow-hidden shrink-0 print:hidden">
      <div className="p-5 border-b border-slate-100 shrink-0">
        <img src={logoUrl} alt="CI Scientists" className="h-9 w-auto" />
      </div>

      <nav className="py-4 shrink-0 border-b border-slate-100">
        <div className="px-4 mb-4 flex flex-col gap-0.5">
          <p className="text-micro uppercase tracking-wider text-slate-300 font-bold px-3 mb-1">Analysis Hub</p>
          <button onClick={() => onViewChange('dashboard')} aria-current={currentView === 'dashboard' ? 'page' : undefined} className={navBtn(currentView === 'dashboard')}>
            <LayoutDashboard className={navIcon(currentView === 'dashboard')} /> Intelligence Desk
          </button>
        </div>

        {showSystems && (
        <div className="px-4 flex flex-col gap-0.5">
          <p className="text-micro uppercase tracking-wider text-slate-300 font-bold px-3 mb-1">Systems & Logic</p>
          {showTemplates && (
          <button onClick={() => onViewChange('templates')} aria-current={currentView === 'templates' ? 'page' : undefined} className={navBtn(currentView === 'templates')}>
            <ClipboardList className={navIcon(currentView === 'templates')} /> Categories & Templates
          </button>
          )}
          {showBackgrounds && (
          <button onClick={() => onViewChange('backgrounds')} aria-current={currentView === 'backgrounds' ? 'page' : undefined} className={navBtn(currentView === 'backgrounds')}>
            <Beaker className={navIcon(currentView === 'backgrounds')} /> Background Intel
          </button>
          )}
          {showBackgrounds && (
          <button onClick={() => onViewChange('debrief')} aria-current={currentView === 'debrief' ? 'page' : undefined} className={navBtn(currentView === 'debrief')}>
            <BookOpenCheck className={navIcon(currentView === 'debrief')} /> Alert Debrief
          </button>
          )}
          {showTemplates && (
          <button onClick={() => onViewChange('scaling')} aria-current={currentView === 'scaling' ? 'page' : undefined} className={navBtn(currentView === 'scaling')}>
            <Network className={navIcon(currentView === 'scaling')} /> Scaling &amp; Onboarding
          </button>
          )}
        </div>
        )}
      </nav>

      {/* Mode switch — launch the automated CI Pipeline dashboard */}
      <div className="px-4 py-3 border-b border-slate-100 shrink-0">
        <button
          onClick={onSwitchToPipeline}
          className="w-full flex items-center gap-3 px-3 py-2.5 rounded-lg bg-brand-50 border border-brand-100 text-brand hover:bg-brand-100/60 transition-colors group"
        >
          <Network className="w-4 h-4 text-brand" />
          <div className="flex-1 text-left">
            <p className="text-body font-semibold leading-none">CI Pipeline</p>
            <p className="text-micro text-slate-400 mt-0.5">1000-source automation</p>
          </div>
          <ChevronRight className="w-4 h-4 text-slate-400 group-hover:text-brand transition-colors" />
        </button>
      </div>

      {/* Sync History Section */}
      <div className="flex-1 flex flex-col min-h-0">
        <div className="p-3 px-5 shrink-0 flex justify-between items-center bg-slate-50 border-b border-slate-100">
          <div className="flex items-center gap-2">
            <h3 className="text-meta font-bold uppercase tracking-tight text-slate-500">Sync History</h3>
            <span className="text-micro bg-slate-100 px-1.5 py-0.5 rounded text-slate-400 font-bold">{history.length} ITEMS</span>
          </div>
          {history.length > 0 && (
            <div className="flex items-center">
              <button onClick={onClearHistory} className="text-micro font-bold uppercase text-slate-400 hover:text-rose-500 transition-colors flex items-center gap-1" title="Clear History">
                <Trash2 className="w-3 h-3" />
              </button>
              <button onClick={onExportCSV} className="text-micro font-bold uppercase text-slate-400 hover:text-brand transition-colors flex items-center gap-1 ml-3" title="Export CSV">
                <DownloadCloud className="w-3 h-3" />
              </button>
            </div>
          )}
        </div>
        <div className="p-3 px-5 shrink-0 bg-slate-50 border-b border-slate-100">
          <div className="relative">
            <Search className="w-3.5 h-3.5 absolute left-2.5 top-2.5 text-slate-400" />
            <input
              type="text"
              placeholder="Search intel..."
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              className="w-full bg-white border border-slate-200 rounded-lg px-8 py-1.5 text-meta text-slate-700 outline-none focus:ring-2 focus:ring-brand-100 h-8 transition-colors placeholder:text-slate-400"
            />
          </div>
        </div>
        <div className="flex-1 overflow-y-auto">
          {filteredHistory.length > 0 ? (
            filteredHistory.map((item) => (
              <div
                key={item.id}
                className={`p-4 px-5 border-b border-slate-100 cursor-pointer transition-colors group relative ${currentHistoryId === item.id ? 'bg-brand-50' : 'hover:bg-slate-50'}`}
                onClick={() => onSelectHistory(item)}
              >
                <div className="flex justify-between items-start mb-1">
                  <span className="text-micro font-bold uppercase text-brand pr-6">{item.type}</span>
                  <span className="text-micro text-slate-400">{new Date(item.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                </div>
                <p className={`text-meta font-bold leading-tight line-clamp-2 pr-6 transition-colors ${currentHistoryId === item.id ? 'text-brand' : 'text-slate-600 group-hover:text-slate-900'}`}>
                  {item.title}
                </p>
                <button
                  onClick={(e) => onDeleteHistory(e, item.id)}
                  className="absolute top-4 right-5 p-1 text-slate-300 hover:text-rose-500 transition-all rounded"
                  title="Remove item"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            ))
          ) : (
            <div className="flex flex-col items-center justify-center h-full p-8 text-center">
              <History className="w-8 h-8 mb-2 text-slate-300" />
              <p className="text-meta italic text-slate-400">Awaiting first synthesis...</p>
            </div>
          )}
        </div>
      </div>

      <div className="p-4 bg-slate-50 mt-auto shrink-0 border-t border-slate-100">
        <div className="flex items-center gap-3">
          <div className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></div>
          <span className="text-micro uppercase tracking-widest font-bold text-slate-400">Engine Online</span>
        </div>
        <p className="text-micro text-slate-400 mt-1">LLM Temperature: 0.1 (Strict)</p>
      </div>
    </aside>
  );
}
