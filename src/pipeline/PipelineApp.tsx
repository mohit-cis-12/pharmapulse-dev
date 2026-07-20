// CI Pipeline — the dashboard half of the unified app.
//
// Self-contained shell: its own navy sidebar, a backend-health indicator and a
// view router. Talks to the pharma_ci FastAPI backend via ./api.
import { useEffect, useState } from 'react';
import {
  Bell, FileText, Globe, LayoutDashboard, ListChecks, Plug, ArrowLeft, Search,
  BarChart3, DollarSign, Copy,
} from 'lucide-react';
import { api, getApiBase, setApiBase } from './api';
import { useAuth } from '../auth/AuthContext';
import logoUrl from '../assets/logo.jpg';
import { DashboardView } from './views/DashboardView';
import { SourcesView } from './views/SourcesView';
import { ArticlesView } from './views/ArticlesView';
import { ReviewQueueView } from './views/ReviewQueueView';
import { AlertsView } from './views/AlertsView';
import { SearchView } from './views/SearchView';
import { AnalyticsView } from './views/AnalyticsView';
import { CostsView } from './views/CostsView';
import { DuplicatesView } from './views/DuplicatesView';

type PipelineView =
  | 'dashboard' | 'sources' | 'articles' | 'review' | 'alerts' | 'search'
  | 'analytics' | 'costs' | 'duplicates';

const NAV: { id: PipelineView; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'dashboard', label: 'Overview', icon: LayoutDashboard },
  { id: 'sources', label: 'Sources', icon: Globe },
  { id: 'articles', label: 'Articles', icon: FileText },
  { id: 'search', label: 'Search Archive', icon: Search },
  { id: 'analytics', label: 'Analytics', icon: BarChart3 },
  { id: 'duplicates', label: 'Duplicates', icon: Copy },
  { id: 'costs', label: 'LLM Costs', icon: DollarSign },
  { id: 'review', label: 'Review Queue', icon: ListChecks },
  { id: 'alerts', label: 'Alerts', icon: Bell },
];

export function PipelineApp({ onExitToAnalysis }: { onExitToAnalysis: () => void }) {
  const [view, setView] = useState<PipelineView>('dashboard');
  const { can, isAdmin } = useAuth();
  // Sources is a config surface — hide it from members without permission.
  // LLM Costs is ADMIN-ONLY: spend is not something every analyst should see, and it was
  // previously ungated (visible to anyone who could reach the Console).
  const nav = NAV.filter((n) => (n.id !== 'sources' || can('config.sources'))
    && (n.id !== 'costs' || isAdmin));
  const [online, setOnline] = useState<boolean | null>(null);
  const [apiUrl, setApiUrlState] = useState(getApiBase());
  const [editingUrl, setEditingUrl] = useState(false);
  const [urlDraft, setUrlDraft] = useState(getApiBase());

  // Poll backend health every 20s so the sidebar reflects reality.
  useEffect(() => {
    let active = true;
    const check = async () => {
      try {
        const h = await api.health();
        if (active) setOnline(h.status === 'ok' || h.db === 'connected');
      } catch {
        if (active) setOnline(false);
      }
    };
    check();
    const t = setInterval(check, 20000);
    return () => { active = false; clearInterval(t); };
  }, [apiUrl]);

  const saveUrl = () => {
    setApiBase(urlDraft);
    setApiUrlState(getApiBase());
    setEditingUrl(false);
    setOnline(null);
  };

  return (
    <div className="flex h-screen bg-slate-50 text-slate-900 font-sans overflow-hidden">
      {/* Sidebar — light rail (one nav idiom across the app; was navy). */}
      <aside className="w-56 bg-white border-r border-slate-200 flex flex-col h-screen shrink-0">
        <div className="p-5 border-b border-slate-100 shrink-0">
          <img src={logoUrl} alt="CI Scientists" className="h-9 w-auto" />
          <p className="text-micro uppercase tracking-wider text-slate-400 font-bold mt-2">Pipeline Operations</p>
        </div>

        <button
          onClick={onExitToAnalysis}
          className="mx-3 mt-3 flex items-center gap-2 px-3 py-2 rounded-lg text-meta font-semibold text-slate-500 hover:text-brand hover:bg-brand-50 transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to Analysis Hub
        </button>

        <nav className="py-4 px-3 flex flex-col gap-0.5">
          <p className="text-micro uppercase tracking-wider text-slate-300 font-bold px-3 mb-1">
            Pipeline
          </p>
          {nav.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setView(id)}
              aria-current={view === id ? 'page' : undefined}
              className={`flex items-center gap-3 px-3 py-2 rounded-lg text-body font-semibold transition-colors w-full ${
                view === id ? 'bg-brand-50 text-brand' : 'text-slate-500 hover:text-brand hover:bg-slate-50'
              }`}
            >
              <Icon className={`w-4 h-4 ${view === id ? 'text-brand' : 'text-slate-400'}`} />
              {label}
            </button>
          ))}
        </nav>

        {/* Backend connection panel */}
        <div className="mt-auto p-4 border-t border-slate-100">
          <div className="flex items-center gap-2 mb-2">
            <span
              className={`w-2 h-2 rounded-full ${
                online == null ? 'bg-slate-300'
                  : online ? 'bg-emerald-400 animate-pulse' : 'bg-rose-500'
              }`}
            />
            <span className="text-micro uppercase tracking-widest font-bold text-slate-400">
              {online == null ? 'Checking…' : online ? 'Backend Online' : 'Backend Offline'}
            </span>
          </div>
          {editingUrl ? (
            <div className="flex flex-col gap-1.5">
              <input
                value={urlDraft}
                onChange={(e) => setUrlDraft(e.target.value)}
                className="bg-white border border-slate-200 rounded-lg px-2 py-1 text-meta text-slate-700 outline-none focus:ring-2 focus:ring-brand-100"
              />
              <div className="flex gap-1.5">
                <button
                  onClick={saveUrl}
                  className="flex-1 text-micro font-bold uppercase bg-brand text-white rounded-lg py-1"
                >
                  Save
                </button>
                <button
                  onClick={() => { setUrlDraft(apiUrl); setEditingUrl(false); }}
                  className="flex-1 text-micro font-bold uppercase bg-slate-100 text-slate-500 rounded-lg py-1"
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <button
              onClick={() => setEditingUrl(true)}
              className="flex items-center gap-1.5 text-micro text-slate-400 hover:text-brand transition-colors"
              title="Change backend API URL"
            >
              <Plug className="w-3 h-3" />
              <span className="truncate">{apiUrl}</span>
            </button>
          )}
        </div>
      </aside>

      {/* Main content */}
      <main className="flex-1 overflow-y-auto">
        <div className="max-w-6xl mx-auto w-full p-6 md:p-8 lg:p-10">
          {view === 'dashboard' && <DashboardView />}
          {view === 'sources' && can('config.sources') && <SourcesView />}
          {view === 'articles' && <ArticlesView />}
          {view === 'search' && <SearchView />}
          {view === 'analytics' && <AnalyticsView />}
          {/* Gate the VIEW too, not just the nav entry — hiding a menu item is not access
              control (the view is still reachable via state). */}
          {view === 'costs' && isAdmin && <CostsView />}
          {view === 'duplicates' && <DuplicatesView />}
          {view === 'review' && <ReviewQueueView />}
          {view === 'alerts' && <AlertsView />}
        </div>
      </main>
    </div>
  );
}
