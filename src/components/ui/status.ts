// The single status→tone map (UX overhaul Track A, decision D-4).
// Every badge/pill in the app resolves its color through these accessors —
// trial-status logic was previously duplicated across screening/configs,
// CatalystCalendar, TrialPage, MonitorsView and InvestigatorPage with
// drifting palettes. Rule: brand indigo never encodes status.
import type { Tone } from './tokens';

const norm = (v: string | null | undefined) => (v || '').trim().toLowerCase().replace(/\s+/g, '_');

/** CT.gov trial statuses (landscape_trials.status vocabulary). */
export function trialStatusTone(status: string | null | undefined): Tone {
  switch (norm(status)) {
    case 'recruiting':
    case 'enrolling_by_invitation':
      return 'positive';
    case 'active_not_recruiting':
    case 'not_yet_recruiting':
      return 'caution';
    case 'terminated':
    case 'withdrawn':
    case 'suspended':
      return 'negative';
    case 'completed':
    case 'unknown':
    default:
      return 'neutral';
  }
}

/** Catalyst types (catalysts.catalyst_type). */
export function catalystTypeTone(type: string | null | undefined): Tone {
  switch (norm(type)) {
    case 'trial_readout': return 'positive';
    case 'pdufa':
    case 'approval_decision': return 'negative';   // highest-stakes — draws the eye
    case 'adcomm': return 'special';
    case 'conference':
    case 'data_presentation': return 'info';
    case 'earnings': return 'caution';
    default: return 'neutral';
  }
}

/** Impact/severity tiers (catalyst impact, alert severity). */
export function severityTone(tier: string | null | undefined): Tone {
  switch (norm(tier)) {
    case 'high': return 'negative';
    case 'medium': return 'caution';
    default: return 'neutral';
  }
}

/** Article/alert priority — unified app-wide (News previously used orange). */
export function priorityTone(priority: string | null | undefined): Tone {
  switch (norm(priority)) {
    case 'high': return 'negative';
    case 'medium': return 'caution';
    case 'low':
    case 'ignore':
    default: return 'neutral';
  }
}

/** Pipeline statuses (sources, articles, alerts, crawl runs, health). */
export function pipelineStatusTone(status: string | null | undefined): Tone {
  switch (norm(status)) {
    case 'active': case 'processed': case 'approved': case 'success':
    case 'connected': return 'positive';
    case 'new': return 'info';
    case 'processing': case 'running': case 'sent': return 'progress';
    case 'degraded': case 'pending_review': case 'partial': case 'high':
      return norm(status) === 'high' ? 'negative' : 'caution';
    case 'failed': case 'rejected': return 'negative';
    case 'medium': return 'caution';
    case 'paused': case 'duplicate': case 'filtered_out': case 'low':
    case 'ignore':
    default: return 'neutral';
  }
}

/** Monitor event kinds (added/removed/field_change; terminal flips override). */
export function monitorEventTone(kind: string | null | undefined, terminal?: boolean): Tone {
  if (terminal) return 'negative';
  switch (norm(kind)) {
    case 'added': return 'positive';
    case 'field_change': return 'caution';
    case 'removed':
    default: return 'neutral';
  }
}

/** Trial phase emphasis: late phase reads as the dark "important" badge. */
export function phaseBadgeCls(phaseRank: number | null | undefined): string {
  return (phaseRank ?? 0) >= 3
    ? 'bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900'
    : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300';
}
