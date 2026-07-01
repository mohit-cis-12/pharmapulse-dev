// News — the reader-facing CI Scientists experience.
// A small view router across Home / Feed / Article. The top nav lives in
// src/components/TopNav.tsx so it can be shared across every app mode.
import { useEffect, useRef, useState } from 'react';
import { HomePage } from './HomePage';
import { FeedPage } from './FeedPage';
import { ArticlePage } from './ArticlePage';
import { KeywordsPage } from './KeywordsPage';
import { AlertCriteriaPage } from './AlertCriteriaPage';
import { RecipientsPage } from './RecipientsPage';
import { FilterPage } from './FilterPage';
import { AllowlistPage } from './AllowlistPage';
import { SourcesPage } from './SourcesPage';
import { CoveragePage } from './CoveragePage';
import { MutedShelfPage } from './MutedShelfPage';
import { TrialChangesPage } from './TrialChangesPage';
import { useAuth } from '../auth/AuthContext';

export type SettingsScreen =
  | 'keywords' | 'criteria' | 'recipients' | 'filter' | 'allowlist' | 'sources'
  | 'coverage' | 'muted' | 'trialchanges';

// Each config screen requires a permission; members without it are bounced back
// to the feed (the FeedPage settings menu also hides the entry — see canSettings).
export const SETTINGS_PERMISSION: Record<SettingsScreen, string> = {
  keywords: 'config.keywords',
  criteria: 'config.alert_criteria',
  recipients: 'config.recipients',
  filter: 'config.filters',
  allowlist: 'config.allowlist',
  sources: 'config.sources',
  coverage: 'config.filters',
  muted: 'config.filters',
  trialchanges: 'config.filters',
};

type View =
  | { name: 'home' }
  | { name: 'feed'; indication: string }
  | { name: 'article'; indication: string; articleId: string }
  | { name: SettingsScreen; indication: string };

const SETTINGS_SCREENS = Object.keys(SETTINGS_PERMISSION) as SettingsScreen[];

export function NewsApp({ homeNonce = 0 }: { homeNonce?: number }) {
  const [view, setView] = useState<View>({ name: 'home' });
  const { can } = useAuth();

  // Re-clicking the "News" tab (App bumps homeNonce) pops back to the feed grid.
  // Skip the initial render — the default view is already 'home'.
  const firstNonce = useRef(true);
  useEffect(() => {
    if (firstNonce.current) { firstNonce.current = false; return; }
    setView({ name: 'home' });
  }, [homeNonce]);

  // Defense-in-depth: if the user lands on a config screen they can't access,
  // render the feed instead (the API also rejects the write with a 403).
  const activeView: View =
    SETTINGS_SCREENS.includes(view.name as SettingsScreen) &&
    !can(SETTINGS_PERMISSION[view.name as SettingsScreen])
      ? { name: 'feed', indication: (view as { indication: string }).indication }
      : view;

  return (
    <div className="bg-pharma-bg flex flex-col flex-1 min-h-0">
      {activeView.name === 'home' && (
        <HomePage
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
          onOpenArticle={(indication, articleId) =>
            setView({ name: 'article', indication, articleId })}
        />
      )}

      {activeView.name === 'feed' && (
        <FeedPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenArticle={(indication, articleId) =>
            setView({ name: 'article', indication, articleId })}
          onSettings={(screen) =>
            setView({ name: screen, indication: activeView.indication })}
        />
      )}

      {activeView.name === 'article' && (
        <ArticlePage
          indication={activeView.indication}
          articleId={activeView.articleId}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
          onOpenArticle={(indication, articleId) =>
            setView({ name: 'article', indication, articleId })}
        />
      )}

      {activeView.name === 'keywords' && (
        <KeywordsPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'criteria' && (
        <AlertCriteriaPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'recipients' && (
        <RecipientsPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'filter' && (
        <FilterPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'allowlist' && (
        <AllowlistPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'sources' && (
        <SourcesPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'coverage' && (
        <CoveragePage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'muted' && (
        <MutedShelfPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}

      {activeView.name === 'trialchanges' && (
        <TrialChangesPage
          indication={activeView.indication}
          onHome={() => setView({ name: 'home' })}
          onOpenFeed={(indication) => setView({ name: 'feed', indication })}
        />
      )}
    </div>
  );
}
