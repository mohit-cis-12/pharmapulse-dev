// The live set of feed (indication) keys this user may see.
//
// Single source for every feed picker in the app. There is deliberately NO hardcoded
// fallback list: `/therapy-areas` is entitlement-scoped server-side, so whatever it
// returns already IS this user's set. A static default would render feed names to a
// member granted none of them — and the ones that used to be scattered through the app
// ([MASH, AUD, ALD]) had also gone stale, never gaining BC_HRP.
import { useEffect, useState } from 'react';

import { newsApi } from '../news/api';

// Process-local cache so the registry is fetched once across all the pickers.
let _cache: string[] | null = null;

/** Reset the cache — call after onboarding or renaming an indication. */
export function invalidateFeedKeys(): void {
  _cache = null;
}

/**
 * Enabled, non-deprecated feed keys in registry order. Empty until the fetch resolves
 * (and if it fails), so a picker renders nothing rather than something untrue.
 */
export function useFeedKeys(): string[] {
  const [feeds, setFeeds] = useState<string[]>(_cache ?? []);
  useEffect(() => {
    if (_cache) {
      setFeeds(_cache);
      return;
    }
    let alive = true;
    newsApi
      .listTherapyAreas()
      .then((tas) => {
        const keys = tas
          .filter((t) => t.enabled && t.status !== 'deprecated')
          .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
          .map((t) => t.key);
        _cache = keys;
        if (alive) setFeeds(keys);
      })
      .catch(() => {
        /* leave empty — better a blank picker than a wrong one */
      });
    return () => {
      alive = false;
    };
  }, []);
  return feeds;
}
