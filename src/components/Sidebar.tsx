import { LayoutDashboard, Settings, ClipboardList, Beaker, Search, Trash2, DownloadCloud, History, X, Network, ChevronRight, BookOpenCheck } from "lucide-react";
import { NewsSummary } from "../types";
import { useAuth } from "../auth/AuthContext";

interface SidebarProps {
  currentView: 'dashboard' | 'templates' | 'backgrounds' | 'debrief' | 'settings';
  onViewChange: (view: 'dashboard' | 'templates' | 'backgrounds' | 'debrief' | 'settings') => void;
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
  const showSettings = can('config.ai_models');
  const showSystems = showTemplates || showBackgrounds || showSettings;

  const filteredHistory = history.filter(h =>
    h.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
    h.type.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <aside className="w-80 bg-pharma-navy flex flex-col text-white h-screen sticky top-0 overflow-hidden shrink-0 print:hidden">
      <div className="p-6 border-b border-slate-800 shrink-0">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 bg-pharma-accent rounded flex items-center justify-center font-bold text-white uppercase italic">
            Φ
          </div>
          <h1 className="text-lg font-bold tracking-tight">CI Scientists</h1>
        </div>
      </div>
      
      <nav className="py-6 shrink-0 border-b border-slate-800/50">
        <div className="px-6 mb-6 flex flex-col gap-1">
          <p className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold mb-2">Analysis Hub</p>
          <button 
            onClick={() => onViewChange('dashboard')}
            className={`flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors w-full ${
              currentView === 'dashboard' ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-white'
            }`}
          >
            <LayoutDashboard className={`w-4 h-4 ${currentView === 'dashboard' ? 'text-pharma-accent' : ''}`} /> Intelligence Desk
          </button>
        </div>
        
        {showSystems && (
        <div className="px-6">
          <p className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold mb-2">Systems & Logic</p>
          {showTemplates && (
          <button
            onClick={() => onViewChange('templates')}
            className={`flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors w-full ${
              currentView === 'templates' ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-white'
            }`}
          >
            <ClipboardList className={`w-4 h-4 ${currentView === 'templates' ? 'text-pharma-accent' : ''}`} /> Categories & Templates
          </button>
          )}

          {showBackgrounds && (
          <button
            onClick={() => onViewChange('backgrounds')}
            className={`flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors w-full mt-1 ${
              currentView === 'backgrounds' ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-white'
            }`}
          >
            <Beaker className={`w-4 h-4 ${currentView === 'backgrounds' ? 'text-pharma-accent' : ''}`} /> Background Intel
          </button>
          )}

          {showBackgrounds && (
          <button
            onClick={() => onViewChange('debrief')}
            className={`flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors w-full mt-1 ${
              currentView === 'debrief' ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-white'
            }`}
          >
            <BookOpenCheck className={`w-4 h-4 ${currentView === 'debrief' ? 'text-pharma-accent' : ''}`} /> Alert Debrief
          </button>
          )}

          {showSettings && (
          <button
            onClick={() => onViewChange('settings')}
            className={`flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors w-full mt-1 group ${
              currentView === 'settings' ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-white'
            }`}
          >
            <Settings className={`w-4 h-4 ${currentView === 'settings' ? 'text-pharma-accent' : 'opacity-50 group-hover:opacity-100'}`} /> AI Settings
          </button>
          )}
        </div>
        )}
      </nav>

      {/* Mode switch — launch the automated CI Pipeline dashboard */}
      <div className="px-4 py-4 border-b border-slate-800/50 shrink-0">
        <button
          onClick={onSwitchToPipeline}
          className="w-full flex items-center gap-3 px-3 py-2.5 rounded-md bg-pharma-accent/15 border border-pharma-accent/30 text-white hover:bg-pharma-accent/25 transition-colors group"
        >
          <Network className="w-4 h-4 text-pharma-accent" />
          <div className="flex-1 text-left">
            <p className="text-sm font-semibold leading-none">CI Pipeline</p>
            <p className="text-[10px] text-slate-400 mt-0.5">1000-source automation</p>
          </div>
          <ChevronRight className="w-4 h-4 text-slate-500 group-hover:text-pharma-accent transition-colors" />
        </button>
      </div>

      {/* Sync History Section */}
      <div className="flex-1 flex flex-col min-h-0">
        <div className="p-4 px-6 shrink-0 flex justify-between items-center bg-slate-900 border-b border-slate-800">
          <div className="flex items-center gap-2">
            <h3 className="text-xs font-bold uppercase tracking-tight text-slate-300">Sync History</h3>
            <span className="text-[10px] bg-slate-800 px-1.5 py-0.5 rounded text-slate-400 font-bold">{history.length} ITEMS</span>
          </div>
          {history.length > 0 && (
            <div className="flex items-center">
              <button 
                onClick={onClearHistory}
                className="text-[9px] font-bold uppercase text-slate-500 hover:text-red-400 transition-colors flex items-center gap-1"
                title="Clear History"
              >
                <Trash2 className="w-3 h-3" />
              </button>
              <button 
                onClick={onExportCSV}
                className="text-[9px] font-bold uppercase text-slate-500 hover:text-pharma-accent transition-colors flex items-center gap-1 ml-3"
                title="Export CSV"
              >
                <DownloadCloud className="w-3 h-3" />
              </button>
            </div>
          )}
        </div>
        <div className="p-3 px-6 shrink-0 bg-slate-900 border-b border-slate-800">
          <div className="relative">
            <Search className="w-3.5 h-3.5 absolute left-2.5 top-2.5 text-slate-500" />
            <input
              type="text"
              placeholder="Search intel..."
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              className="w-full bg-slate-800 border border-slate-700 rounded px-8 py-1.5 text-[11px] text-white outline-none focus:border-pharma-accent h-8 transition-colors placeholder:text-slate-500"
            />
          </div>
        </div>
        <div className="flex-1 overflow-y-auto scrollbar-thin scrollbar-thumb-slate-700 scrollbar-track-transparent">
          {filteredHistory.length > 0 ? (
            filteredHistory.map((item) => (
              <div 
                key={item.id} 
                className={`p-4 px-6 border-b border-slate-800/50 cursor-pointer transition-colors group relative ${currentHistoryId === item.id ? 'bg-slate-800' : 'hover:bg-slate-800/50'}`}
                onClick={() => onSelectHistory(item)}
              >
                <div className="flex justify-between items-start mb-1">
                  <span className="text-[10px] font-bold uppercase text-pharma-accent pr-6">{item.type}</span>
                  <span className="text-[10px] text-slate-500">{new Date(item.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                </div>
                <p className={`text-xs font-bold leading-tight line-clamp-2 pr-6 transition-colors ${currentHistoryId === item.id ? 'text-white' : 'text-slate-300 group-hover:text-white'}`}>
                  {item.title}
                </p>
                <button 
                  onClick={(e) => onDeleteHistory(e, item.id)}
                  className="absolute top-4 right-6 p-1 text-slate-500 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-all rounded"
                  title="Remove item"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            ))
          ) : (
            <div className="flex flex-col items-center justify-center h-full p-8 text-center opacity-40">
              <History className="w-8 h-8 mb-2 text-slate-500" />
              <p className="text-xs italic text-slate-400">Awaiting first synthesis...</p>
            </div>
          )}
        </div>
      </div>
      
      <div className="p-4 bg-slate-950 mt-auto shrink-0 border-t border-slate-800/50">
        <div className="flex items-center gap-3">
          <div className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></div>
          <span className="text-[10px] uppercase tracking-widest font-bold text-slate-400">Engine Online</span>
        </div>
        <p className="text-[10px] text-slate-600 mt-1">LLM Temperature: 0.1 (Strict)</p>
      </div>
    </aside>
  );
}
