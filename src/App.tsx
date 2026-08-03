import { useState, useEffect, useCallback } from "react";
import { Header } from "./components/Header";
import { Sidebar } from "./components/Sidebar";
import { NewsInput } from "./components/NewsInput";
import { SummaryOutput } from "./components/SummaryOutput";
import { SkillOutput } from "./components/SkillOutput";
import { TemplateManager } from "./components/TemplateManager";
import { DrugBackgroundManager } from "./components/DrugBackgroundManager";
import { DebriefPanel } from "./debrief/DebriefPanel";
import { TopNav, type AppMode } from "./components/TopNav";
import { KeyboardShortcuts } from "./components/KeyboardShortcuts";
import { NewsSummary, SummaryTemplate, DrugBackground, ModelSettings, UserProfile, HumanizationTemplate } from "./types";
import { summarizeNews } from "./services/gemini";
import { findMatchingDocWithOverride, MatchedBackground } from "./services/docsLibrary";
import { MatchedBackgroundBanner } from "./components/MatchedBackgroundBanner";
import { fileTemplates, fileHumanizationTemplates } from "./services/templatesLibrary";
import * as db from "./services/db";
import { FlaskConical } from "lucide-react";
import { motion, AnimatePresence } from "motion/react";
import { PipelineApp } from "./pipeline/PipelineApp";
import { NewsApp } from "./news/NewsApp";
import { ChatView } from "./pipeline/views/ChatView";
import { newsApi, type SkillRunResult } from "./news/api";
import { useAuth } from "./auth/AuthContext";
import { AdminPanel } from "./auth/AdminPanel";
import { WorkflowsApp } from "./workflows/WorkflowsApp";
import { EntitiesApp } from "./entities/EntitiesApp";
import { IntelligenceApp, type IntelDeepLink } from "./intelligence/IntelligenceApp";
import { MorningBriefApp } from "./brief/MorningBriefApp";
import { CommandPalette } from "./components/CommandPalette";
import { LiveApp } from "./live/LiveApp";

export default function App() {
  // Top-level mode: the reader 'news' experience (default), the manual
  // 'analysis' (Summarize) hub, or the automated 'pipeline' console.
  // The TopNav at the top of the page always reflects this state and lets
  // the user jump between News / Summarize regardless of which mode is active.
  const [appMode, setAppMode] = useState<AppMode>('brief');
  // Bumped when "News" is re-clicked while already in News, signalling NewsApp
  // to pop back to the feed grid (it owns its own home/feed/article view state).
  const [newsHomeNonce, setNewsHomeNonce] = useState(0);
  // Slice 4.1 (P002): command-palette deep link into Intelligence (TRIAL <nct>,
  // TRIALS <pql>, KOL <name>, CAT, MON). One-shot: a fresh object per command so
  // IntelligenceApp's prop-change effect fires; dropped on leaving Intelligence
  // so a later manual visit doesn't replay the jump.
  const [intelLink, setIntelLink] = useState<IntelDeepLink | null>(null);
  useEffect(() => { if (appMode !== 'intelligence') setIntelLink(null); }, [appMode]);
  const openIntelLink = (link: IntelDeepLink) => { setIntelLink({ ...link }); switchMode('intelligence'); };
  const [summary, setSummary] = useState<string | null>(null);
  const [currentOriginalText, setCurrentOriginalText] = useState<string>('');
  const [currentHistoryId, setCurrentHistoryId] = useState<string | null>(null);
  const [currentTypeLabel, setCurrentTypeLabel] = useState<string>('Clinical Readout');
  const [isLoading, setIsLoading] = useState(false);
  // CI-skill run state (the primary Summarize generator → branded .docx).
  const [skillResult, setSkillResult] = useState<SkillRunResult | null>(null);
  const [isRunningSkill, setIsRunningSkill] = useState(false);
  const [skillError, setSkillError] = useState<string | null>(null);
  const [history, setHistory] = useState<NewsSummary[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [view, setView] = useState<'dashboard' | 'templates' | 'backgrounds' | 'debrief'>('dashboard');
  const [templates, setTemplates] = useState<SummaryTemplate[]>([]);
  const [humanizationTemplates, setHumanizationTemplates] = useState<HumanizationTemplate[]>([]);
  const [backgrounds, setBackgrounds] = useState<DrugBackground[]>([]);
  const [lastMatchedBackground, setLastMatchedBackground] = useState<MatchedBackground | null>(null);
  const [docOverrides, setDocOverrides] = useState<Record<string, string>>({});
  const lastMatchedDoc = lastMatchedBackground?.companyName ?? null;

  const [modelSettings, setModelSettings] = useState<ModelSettings>({
    useLocalModel: false,
    localEndpoint: 'http://localhost:11434/v1/chat/completions',
    localModelName: 'llama3'
  });

  const [userProfile, setUserProfile] = useState<UserProfile>({
    name: 'CI Analyst',
    role: 'Competitive Intelligence',
  });

  // RBAC: the Analysis-Hub config views are gated per permission. A member who
  // lacks a permission can't navigate there (Sidebar hides it) and is bounced
  // to the dashboard if they somehow land on it.
  const { user, can, isAdmin, canViewSection } = useAuth();

  // Section-access gating: each top-nav mode maps to a visibility section. A
  // restricted member can only enter modes their section list allows; every
  // mode switch funnels through `switchMode`, and an effect bounces them off
  // any disallowed mode (e.g. the default 'brief') to their first allowed one.
  const MODE_SECTION: Partial<Record<AppMode, string>> = {
    brief: 'brief',
    news: 'news',
    analysis: 'summarize',
    competitors: 'competitors',
    intelligence: 'intelligence',
    agent: 'agent',
    workflow: 'workflow',
    liveevents: 'liveevents',
    // Console now has a key like every other section, so it follows the same rule.
    // It used to be `isAdmin || !isRestricted` — an inverted test that made
    // "News plus Console" impossible to express and handed the Console to anyone
    // nobody had restricted yet.
    pipeline: 'pipeline',
  };
  const canAccessMode = useCallback(
    (mode: AppMode): boolean => {
      if (mode === 'admin') return isAdmin;
      const section = MODE_SECTION[mode];
      return section ? canViewSection(section) : true;
    },
    // MODE_SECTION is a stable literal; deps are the auth-derived gates.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [isAdmin, canViewSection],
  );
  const switchMode = useCallback(
    (mode: AppMode) => {
      if (!canAccessMode(mode)) return;
      // Re-clicking "News" (tab or `g n`) while already in News returns to the
      // feed grid. Without this, NewsApp keeps its internal view, so the gesture
      // is a silent no-op once you're deep in a feed or article.
      if (mode === 'news' && appMode === 'news') setNewsHomeNonce((n) => n + 1);
      setAppMode(mode);
    },
    [canAccessMode, appMode],
  );

  // If the current mode isn't allowed for this user (e.g. a News-only member
  // landing on the default 'brief'), redirect to their first allowed section.
  useEffect(() => {
    if (!user) return;
    if (canAccessMode(appMode)) return;
    // Must list EVERY gated mode. 'pipeline' was missing, so a member granted only
    // view.pipeline matched nothing and fell through to the `?? 'news'` default — a
    // section they cannot access — and got bounced again on the next render.
    const ordered: AppMode[] = [
      'brief', 'news', 'analysis', 'competitors', 'intelligence', 'agent', 'workflow',
      'liveevents', 'pipeline',
    ];
    const target = ordered.find(canAccessMode);
    // No section at all is a real state (an admin can untick everything). Staying put
    // beats bouncing to a mode we already know is forbidden — the screen renders empty
    // rather than flickering between two disallowed modes.
    if (target) setAppMode(target);
  }, [user, appMode, canAccessMode]);
  const viewPermission: Record<string, string | null> = {
    dashboard: null,
    templates: 'content.templates',
    backgrounds: 'content.backgrounds',
    debrief: 'content.backgrounds',
  };
  const reqPerm = viewPermission[view];
  const effectiveView = reqPerm && !can(reqPerm) ? 'dashboard' : view;

  useEffect(() => {
    (async () => {
      // ── One-time migration from localStorage ──────────────────────────────
      const migrated = await db.dbMigrationIsDone();
      if (!migrated) {
        const rawHistory = localStorage.getItem('pharma_history');
        if (rawHistory) {
          for (const entry of JSON.parse(rawHistory) as NewsSummary[]) {
            await db.dbHistoryInsert(entry);
          }
        }
        const rawBg = localStorage.getItem('pharma_backgrounds');
        if (rawBg) {
          for (const bg of JSON.parse(rawBg) as DrugBackground[]) {
            await db.dbBackgroundUpsert(bg);
          }
        }
        const rawSettings = localStorage.getItem('pharma_settings');
        if (rawSettings) {
          await db.dbSettingsSave(JSON.parse(rawSettings) as ModelSettings);
        }
        const rawTemplates = localStorage.getItem('pharma_templates');
        if (rawTemplates) {
          for (const t of (JSON.parse(rawTemplates) as SummaryTemplate[]).filter(t => !t.isDefault)) {
            await db.dbTemplateUpsert(t);
          }
        }
        await db.dbMigrationSetDone();
        ['pharma_history', 'pharma_backgrounds', 'pharma_settings', 'pharma_templates']
          .forEach(k => localStorage.removeItem(k));
      }

      // ── Load all data from SQLite ─────────────────────────────────────────
      const [savedHistory, savedSettings, customTemplates, savedBackgrounds, savedProfile, savedOverrides, customHumanizationTemplates] = await Promise.all([
        db.dbHistoryGetAll(),
        db.dbSettingsGet(),
        db.dbTemplatesGetAll(),
        db.dbBackgroundsGetAll(),
        db.dbMetaGet('user_profile'),
        db.dbDocOverridesGetAll(),
        db.dbHumanizationTemplatesGetAll(),
      ]);

      const overridesMap: Record<string, string> = {};
      for (const o of savedOverrides) overridesMap[o.company_name] = o.content;
      setDocOverrides(overridesMap);

      setHistory(savedHistory);
      if (savedSettings) setModelSettings(savedSettings);

      // Merge file-based default templates with DB templates. A DB row sharing
      // an id with a default is an edited override and replaces it.
      const mergedTemplates = [...fileTemplates];
      for (const t of customTemplates) {
        const idx = mergedTemplates.findIndex(m => m.id === t.id);
        if (idx >= 0) mergedTemplates[idx] = t;
        else mergedTemplates.push(t);
      }
      setTemplates(mergedTemplates);

      // Merge file-based humanization defaults with DB overrides (same pattern)
      const mergedHumanizationTemplates = [...fileHumanizationTemplates];
      for (const t of customHumanizationTemplates) {
        const idx = mergedHumanizationTemplates.findIndex(m => m.id === t.id);
        if (idx >= 0) mergedHumanizationTemplates[idx] = t;
        else mergedHumanizationTemplates.push(t);
      }
      setHumanizationTemplates(mergedHumanizationTemplates);

      setBackgrounds(savedBackgrounds);

      if (savedProfile) {
        try { setUserProfile(JSON.parse(savedProfile)); } catch { /* keep default profile */ }
      }
    })();
  }, []);

  const handleSaveBackground = async (bg: DrugBackground) => {
    const updated = backgrounds.find(b => b.id === bg.id)
      ? backgrounds.map(b => b.id === bg.id ? bg : b)
      : [...backgrounds, bg];
    setBackgrounds(updated);
    await db.dbBackgroundUpsert(bg);
  };

  const handleDeleteBackground = async (id: string) => {
    setBackgrounds(prev => prev.filter(b => b.id !== id));
    await db.dbBackgroundDelete(id);
  };

  const handleSaveDocOverride = async (companyName: string, content: string) => {
    await db.dbDocOverrideUpsert(companyName, content);
    setDocOverrides(prev => ({ ...prev, [companyName]: content }));
  };

  const handleDeleteDocOverride = async (companyName: string) => {
    await db.dbDocOverrideDelete(companyName);
    setDocOverrides(prev => { const n = { ...prev }; delete n[companyName]; return n; });
  };

  const handleSaveTemplate = async (template: SummaryTemplate) => {
    const updated = templates.find(t => t.id === template.id)
      ? templates.map(t => t.id === template.id ? template : t)
      : [...templates, template];
    setTemplates(updated);
    await db.dbTemplateUpsert(template);
  };

  const handleDeleteTemplate = async (id: string) => {
    setTemplates(prev => prev.filter(t => t.id !== id));
    await db.dbTemplateDelete(id);
  };

  const handleSaveHumanizationTemplate = async (template: HumanizationTemplate) => {
    const updated = humanizationTemplates.find(t => t.id === template.id)
      ? humanizationTemplates.map(t => t.id === template.id ? template : t)
      : [...humanizationTemplates, template];
    setHumanizationTemplates(updated);
    await db.dbHumanizationTemplateUpsert(template);
  };

  const handleDeleteHumanizationTemplate = async (id: string) => {
    setHumanizationTemplates(prev => prev.filter(t => t.id !== id));
    await db.dbHumanizationTemplateDelete(id);
  };

  const clearHistory = async () => {
    setHistory([]);
    await db.dbHistoryClear();
    if (summary) setSummary(null);
  };

  const handleExportCSV = () => {
    const headers = ["Date", "Type", "Title", "Original Text", "Summary"];
    const csvContent = [
      headers.join(","),
      ...history.map(h =>
        [
          new Date(h.timestamp).toISOString(),
          `"${(h.type || '').replace(/"/g, '""')}"`,
          `"${(h.title || '').replace(/"/g, '""')}"`,
          `"${(h.originalText || '').replace(/"/g, '""')}"`,
          `"${(h.summary || '').replace(/"/g, '""')}"`
        ].join(",")
      )
    ].join("\n");
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `pharma_intel_history_${Date.now()}.csv`;
    link.click();
  };

  const handleUpdateSummary = async (newSummary: string) => {
    setSummary(newSummary);
    if (currentHistoryId) {
      setHistory(prev => prev.map(h => h.id === currentHistoryId ? { ...h, summary: newSummary } : h));
      await db.dbHistoryUpdateSummary(currentHistoryId, newSummary);
    }
  };

  const deleteHistoryItem = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    setHistory(prev => prev.filter(h => h.id !== id));
    await db.dbHistoryDelete(id);
  };

  const handleSaveProfile = async (profile: UserProfile) => {
    setUserProfile(profile);
    await db.dbMetaSet('user_profile', JSON.stringify(profile));
  };

  const handleSummarize = async (text: string, template: SummaryTemplate, customInstructions?: string) => {
    setIsLoading(true);
    setSummary(null);
    setSkillResult(null);
    setSkillError(null);
    setCurrentTypeLabel(template.label);

    const newEntryId = Date.now().toString();
    setCurrentHistoryId(newEntryId);

    try {
      const docsMatch = findMatchingDocWithOverride(text, docOverrides);
      let bgString: string | undefined;

      console.log('[CI Scientists] Background match:', docsMatch?.companyName ?? 'none');

      if (docsMatch) {
        bgString = docsMatch.fullContent;
        console.log('[CI Scientists] Background intel length:', bgString.length, 'chars');
        setLastMatchedBackground({
          companyName: docsMatch.companyName,
          matchType: 'company-library',
          contentPreview: docsMatch.fullContent.slice(0, 200).trim(),
          fullContent: docsMatch.fullContent,
        });
      } else {
        const relevantBg = backgrounds.find(bg =>
          text.toLowerCase().includes(bg.name.toLowerCase()) ||
          bg.indications.split(',').some(ind => text.toLowerCase().includes(ind.trim().toLowerCase()))
        );
        if (relevantBg) {
          const bgContent = `Drug: ${relevantBg.name}\nMechanism: ${relevantBg.mechanism}\nIndications: ${relevantBg.indications}\nKey Notes: ${relevantBg.notes}`;
          bgString = bgContent;
          setLastMatchedBackground({
            companyName: relevantBg.name,
            matchType: 'manual-profile',
            contentPreview: bgContent.slice(0, 200).trim(),
            fullContent: bgContent,
            backgroundId: relevantBg.id,
          });
        } else {
          bgString = undefined;
          setLastMatchedBackground(null);
        }
      }

      const systemOverride = template.promptMode === 'system' ? template.promptGuide : undefined;
      const effectiveStructure = template.promptGuide && !systemOverride
        ? `${template.structure}\n\n${template.promptGuide}`
        : template.structure;

      const result = await summarizeNews(text, template.label, effectiveStructure, bgString, modelSettings, customInstructions, systemOverride);
      setSummary(result);
      setCurrentOriginalText(text);

      const newEntry: NewsSummary = {
        id: newEntryId,
        type: template.label,
        title: text.substring(0, 60).trim() + "...",
        originalText: text,
        summary: result,
        structuredData: {},
        timestamp: new Date().toISOString()
      };

      await db.dbHistoryInsert(newEntry);
      setHistory(prev => [newEntry, ...prev]);
    } catch (error) {
      console.error(error);
      setSummary("Error generating synthesis. Ensure context is relevant to pharma and your data stream is active.");
    } finally {
      setIsLoading(false);
    }
  };

  // Primary Summarize path: run a CI skill on the pasted text → branded .docx.
  // Backend (pharma_ci) must be running. Clears any template summary so only
  // the skill output shows.
  const handleRunSkill = async (text: string, skillId: string, title?: string) => {
    setIsRunningSkill(true);
    setSkillError(null);
    setSkillResult(null);
    setSummary(null);
    try {
      const r = await newsApi.runSkillOnText(skillId, { text, title });
      setSkillResult(r);
      setCurrentOriginalText(text);

      // Persist the run to Sync History (like template summaries) so it's
      // re-openable later. The branded .docx (base64) rides along in
      // structuredData so re-download works without re-generating.
      const label = skillId.replace(/^mash-/i, '').replace(/-/g, ' ')
        .replace(/\b\w/g, (c) => c.toUpperCase());
      const entryId = Date.now().toString();
      const entry: NewsSummary = {
        id: entryId,
        type: label,
        title: (r.headline || text).substring(0, 60).trim() + "…",
        originalText: text,
        summary: r.text,
        structuredData: {
          kind: 'skill',
          skill_id: r.skill_id,
          headline: r.headline,
          matched_company: r.matched_company,
          docx_base64: r.docx_base64,
          docx_filename: r.docx_filename,
        },
        timestamp: new Date().toISOString(),
      };
      setCurrentHistoryId(entryId);
      await db.dbHistoryInsert(entry);
      setHistory((prev) => [entry, ...prev]);
    } catch (error) {
      console.error(error);
      setSkillError(
        (error as Error).message
        || "Couldn’t reach the skill engine. Is the pharma_ci backend running?",
      );
    } finally {
      setIsRunningSkill(false);
    }
  };

  // Single shell: a sticky TopNav across the top, then the active mode's
  // content. Keeps the four tabs (News / Summarize / Agent / Workflow) visible
  // regardless of which workspace is selected.
  return (
    <div className="flex flex-col h-screen bg-slate-50 text-slate-900 font-sans overflow-hidden">
      <TopNav appMode={appMode} onSwitchMode={switchMode} />
      <CommandPalette onSwitchMode={switchMode} onIntelCommand={openIntelLink} />
      <KeyboardShortcuts onSwitchMode={switchMode} />

      {appMode === 'news' && <NewsApp homeNonce={newsHomeNonce} />}

      {appMode === 'agent' && (
        <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
          <div className="max-w-4xl mx-auto w-full p-6 md:p-8">
            <ChatView />
          </div>
        </div>
      )}

      {appMode === 'admin' && isAdmin && (
        <div className="flex flex-1 min-h-0 overflow-hidden">
          <AdminPanel />
        </div>
      )}

      {appMode === 'workflow' && can('config.workflows') && (
        <div className="flex flex-1 min-h-0 overflow-hidden">
          <WorkflowsApp />
        </div>
      )}

      {appMode === 'brief' && (
        <div className="flex flex-1 min-h-0 overflow-hidden">
          <MorningBriefApp onSwitchMode={switchMode} />
        </div>
      )}

      {appMode === 'competitors' && (
        <div className="flex flex-1 min-h-0 overflow-hidden">
          <EntitiesApp />
        </div>
      )}

      {appMode === 'liveevents' && (
        <div className="flex flex-1 min-h-0 overflow-hidden">
          <LiveApp />
        </div>
      )}

      {appMode === 'intelligence' && (
        <div className="flex flex-1 min-h-0 overflow-hidden">
          <IntelligenceApp deepLink={intelLink} />
        </div>
      )}

      {appMode === 'pipeline' && (
        <div className="flex-1 min-h-0 overflow-hidden">
          <PipelineApp onExitToAnalysis={() => switchMode('news')} />
        </div>
      )}

      {appMode === 'analysis' && (
        <div className="flex flex-1 min-h-0 overflow-hidden">
          <Sidebar
            currentView={effectiveView}
            onViewChange={setView}
            onSwitchToPipeline={() => switchMode('pipeline')}
            history={history}
            searchQuery={searchQuery}
            onSearchChange={setSearchQuery}
            currentHistoryId={currentHistoryId}
            onSelectHistory={(item) => {
              const sd = item.structuredData as any;
              setCurrentOriginalText(item.originalText);
              setCurrentHistoryId(item.id);
              if (sd?.kind === 'skill') {
                // Restore a skill run → show the branded-alert output card.
                setSummary(null);
                setSkillError(null);
                setSkillResult({
                  skill_id: sd.skill_id,
                  headline: sd.headline ?? '',
                  text: item.summary,
                  matched_company: sd.matched_company ?? null,
                  docx_base64: sd.docx_base64 ?? null,
                  docx_filename: sd.docx_filename ?? null,
                });
              } else {
                setSkillResult(null);
                setSkillError(null);
                setSummary(item.summary);
                setCurrentTypeLabel(item.type);
              }
            }}
            onClearHistory={clearHistory}
            onDeleteHistory={deleteHistoryItem}
            onExportCSV={handleExportCSV}
          />

          <main className="flex-1 flex flex-col min-w-0 relative print:w-full print:bg-white overflow-hidden">
            <Header profile={userProfile} onSaveProfile={handleSaveProfile} />

            <div className="flex-1 overflow-y-auto p-6 md:p-8 lg:p-10 print:p-0">
              <div className="max-w-5xl mx-auto w-full flex flex-col gap-8">
                {effectiveView === 'dashboard' ? (
                  <>
                    {/* Wizard step rail — frames the desk as a clear flow:
                        pick a category/template, paste a source, generate. */}
                    <div className="flex items-center gap-2 text-meta font-semibold text-slate-400">
                      {[
                        { n: 1, label: 'Choose a category', active: !summary && !skillResult },
                        { n: 2, label: 'Add your source', active: !summary && !skillResult },
                        { n: 3, label: 'Generate alert', active: !!(summary || skillResult || isLoading || isRunningSkill) },
                      ].map((s, i) => (
                        <div key={s.n} className="flex items-center gap-2">
                          {i > 0 && <span className="text-slate-300">→</span>}
                          <span className={`inline-flex items-center gap-1.5 ${s.active ? 'text-brand' : ''}`}>
                            <span className={`w-5 h-5 rounded-full inline-flex items-center justify-center text-micro font-bold ${
                              s.active ? 'bg-brand text-white' : 'bg-slate-200 text-slate-500'}`}>{s.n}</span>
                            {s.label}
                          </span>
                        </div>
                      ))}
                    </div>

                    {/* Intelligence Intake (Top) */}
                    <section className="bg-white border border-slate-200 rounded-xl overflow-hidden flex-shrink-0 shadow-sm">
                      <div className="px-6 py-4 border-b border-slate-100 bg-slate-50/70 flex justify-between items-center">
                        <div>
                          <h3 className="text-base font-bold text-slate-800 tracking-tight">Intelligence Intake</h3>
                          <p className="text-xs text-slate-400 mt-0.5">Select a category, then paste or upload your source</p>
                        </div>
                        <span className="text-xs bg-emerald-100 text-emerald-700 px-2.5 py-1 rounded-full font-bold tracking-widest">STRICT MODE</span>
                      </div>
                      <div className="p-6">
                        <NewsInput templates={templates} onSummarize={handleSummarize} isLoading={isLoading} onManageTemplates={() => setView('templates')} onRunSkill={handleRunSkill} isRunningSkill={isRunningSkill} />
                      </div>
                    </section>

                    {/* Matched Background Indicator */}
                    {lastMatchedBackground && !isLoading && (
                      <MatchedBackgroundBanner
                        match={lastMatchedBackground}
                        backgrounds={backgrounds}
                        docOverrides={docOverrides}
                        onSaveDocOverride={handleSaveDocOverride}
                        onDeleteDocOverride={handleDeleteDocOverride}
                        onSaveBackground={handleSaveBackground}
                      />
                    )}

                    {/* Results (Bottom) */}
                    <section className="bg-white border border-slate-200 rounded-xl shadow-sm overflow-hidden flex-1 min-h-[600px] flex flex-col">
                      <AnimatePresence mode="wait">
                        {isRunningSkill || skillResult || skillError ? (
                          <motion.div
                            key="skill"
                            initial={{ opacity: 0, y: 20 }}
                            animate={{ opacity: 1, y: 0 }}
                            exit={{ opacity: 0 }}
                            className="flex-1 flex flex-col min-h-0"
                          >
                            <SkillOutput
                              result={skillResult}
                              isLoading={isRunningSkill}
                              error={skillError}
                            />
                          </motion.div>
                        ) : isLoading || summary ? (
                          <motion.div
                            key="output"
                            initial={{ opacity: 0, y: 20 }}
                            animate={{ opacity: 1, y: 0 }}
                            exit={{ opacity: 0 }}
                            className="flex-1 flex flex-col"
                          >
                            <SummaryOutput
                              summary={summary}
                              type={currentTypeLabel}
                              originalText={currentOriginalText}
                              isLoading={isLoading}
                              onSummaryEdit={handleUpdateSummary}
                              modelSettings={modelSettings}
                              humanizationTemplates={humanizationTemplates}
                              currentHistoryId={currentHistoryId}
                            />
                          </motion.div>
                        ) : (
                          <motion.div
                            key="empty"
                            initial={{ opacity: 0 }}
                            animate={{ opacity: 1 }}
                            className="flex-1 flex flex-col items-center justify-center p-12 text-center h-full"
                          >
                            <div className="w-20 h-20 bg-slate-50 border border-slate-100 rounded-full shadow-sm flex items-center justify-center mb-6">
                              <FlaskConical className="w-10 h-10 text-slate-300" />
                            </div>
                            <h3 className="text-2xl font-bold text-slate-800 mb-3 tracking-tight">Intelligence Ready</h3>
                            <p className="text-slate-400 text-base max-w-sm mx-auto leading-relaxed">
                              Provide a data stream above to activate the zero-inference synthesis engine.
                            </p>

                            <div className="grid grid-cols-2 gap-4 mt-12 w-full max-w-lg">
                              {[
                                { label: "Competitor Earnings", icon: "📊" },
                                { label: "FDA Approvals", icon: "🏛️" },
                                { label: "Clinical Trial Readouts", icon: "🔬" },
                                { label: "Deal & M&A Terms", icon: "🤝" }
                              ].map(hint => (
                                <div key={hint.label} className="p-5 bg-white border border-slate-100 rounded-xl shadow-sm flex items-center gap-4 text-left group hover:border-pharma-accent/30 hover:shadow-md transition-all cursor-default">
                                  <span className="text-3xl group-hover:scale-110 transition-transform">{hint.icon}</span>
                                  <span className="text-sm font-semibold text-slate-500 leading-snug group-hover:text-slate-700 transition-colors">{hint.label}</span>
                                </div>
                              ))}
                            </div>
                          </motion.div>
                        )}
                      </AnimatePresence>
                    </section>
                  </>
                ) : effectiveView === 'templates' ? (
                  <div className="bg-white border border-slate-200 rounded-lg shadow-sm">
                    <TemplateManager
                      templates={templates}
                      onSave={handleSaveTemplate}
                      onDelete={handleDeleteTemplate}
                      humanizationTemplates={humanizationTemplates}
                      onSaveHumanization={handleSaveHumanizationTemplate}
                      onDeleteHumanization={handleDeleteHumanizationTemplate}
                    />
                  </div>
                ) : effectiveView === 'backgrounds' ? (
                  <div className="bg-white border border-slate-200 rounded-lg shadow-sm">
                    <DrugBackgroundManager
                      backgrounds={backgrounds}
                      onSave={handleSaveBackground}
                      onDelete={handleDeleteBackground}
                      lastMatchedDoc={lastMatchedDoc}
                      docOverrides={docOverrides}
                      onSaveDocOverride={handleSaveDocOverride}
                      onDeleteDocOverride={handleDeleteDocOverride}
                    />
                  </div>
                ) : (
                  <DebriefPanel />
                )}
              </div>
            </div>
          </main>
        </div>
      )}
    </div>
  );
}
