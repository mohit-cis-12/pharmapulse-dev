# Indication packs

One directory per feed. A pack is that feed's configuration **as files** — the thing a clean
clone can rebuild from, a bad edit can be rolled back to, and a config change can be diffed
against. Before these existed, twelve of thirteen feeds lived only as database rows.

```bash
python scripts/apply_indication_pack.py packs/BC_HRP            # dry run — the default
python scripts/apply_indication_pack.py packs/BC_HRP --diff     # pack vs the LIVE feed
python scripts/apply_indication_pack.py packs/BC_HRP --apply
python scripts/export_indication_pack.py --all --out-dir packs  # refresh from live
```

## Provenance — read this before trusting a pack

**These were exported from STAGING on 2026-08-17.** Staging and production configuration can
differ; most feeds' config exists only as database rows, which is the whole reason these files
now exist. Treat a pack as a point-in-time snapshot of the environment it came from, not as the
canonical description of production. Re-export from production before using one as the record of
what production is.

A pack goes stale the moment an analyst edits a keyword in the UI. `--diff` is how you find out:
it compares the pack against the live feed by the same identity the writers use — slug for rules,
url for sources, the term string for vocabularies. All 13 packs here reproduced their source feed
exactly at export time.

## What is deliberately NOT in a pack

| | |
|---|---|
| system `feed_views` | lazy-created from `seed_feed_views.PRESETS` at read time; exporting them would reintroduce stale copies |
| `alert_criteria` | a client's alert policy is never a side effect of onboarding — `--apply` ignores it unless `--with-alert-criteria` is also passed |
| the `watchlist` load | loading one FETCHES every trial from CT.gov, and a network call must not fire implicitly from an onboarding command |

`packs/KRAS/watchlist.txt` is the exception that proves the rule: it holds the **client's 142
requested NCTs**, which have never been loaded — `trial_indications` has zero rows for KRAS. The
export cannot produce that file because it describes what the feed SHOULD track, not what it does.
It is kept by hand for exactly that reason.

`packs/ZZPACKTEST` is not a feed. It is a two-asset throwaway used to prove the runner end to end
against a real database — apply, re-apply for zero-diff, verify, delete.
