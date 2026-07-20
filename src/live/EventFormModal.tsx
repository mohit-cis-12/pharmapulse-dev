// Create / edit a live event (DOCS 05 §1, 11 §2). Local datetime + IANA tz
// picker (default Asia/Kolkata) — the backend converts to UTC once at save.
import { useState } from 'react';
import { X, Save, CalendarPlus } from 'lucide-react';
import {
  liveApi, EVENT_TYPE_LABEL,
  type LiveConfig, type LiveEvent, type LiveEventCreate, type EventType,
} from './api';

function localInputValue(startsAtLocal: string): string {
  // "2026-07-29T17:00:00+05:30" -> "2026-07-29T17:00" for <input type=datetime-local>
  return startsAtLocal.slice(0, 16);
}

export function EventFormModal({
  config, existing, onClose, onSaved,
}: {
  config: LiveConfig;
  existing?: LiveEvent | null;
  onClose: () => void;
  onSaved: (ev: LiveEvent) => void;
}) {
  const editing = !!existing;
  const [title, setTitle] = useState(existing?.title ?? '');
  const [company, setCompany] = useState(existing?.company ?? '');
  const [ticker, setTicker] = useState(existing?.ticker ?? '');
  const [eventType, setEventType] = useState<EventType>(existing?.event_type ?? 'earnings_call');
  const [feedKeys, setFeedKeys] = useState<string[]>(existing?.feed_keys ?? []);
  const [startsAtLocal, setStartsAtLocal] = useState(
    existing ? localInputValue(existing.starts_at_local) : '',
  );
  const [timezone, setTimezone] = useState(existing?.timezone ?? config.defaults.timezone);
  const [durationMin, setDurationMin] = useState(existing?.duration_min ?? config.defaults.duration_min);
  const [webcastUrl, setWebcastUrl] = useState(existing?.webcast_url ?? '');
  const [notes, setNotes] = useState(existing?.notes ?? '');
  const [slideCapture, setSlideCapture] = useState(
    existing ? existing.config.slide_capture !== false : config.defaults.slide_capture,
  );
  const [keepVideo, setKeepVideo] = useState(existing?.config.keep_video === true);
  const [vocabulary, setVocabulary] = useState((existing?.config.vocabulary as string | undefined) ?? '');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const toggleFeed = (k: string) =>
    setFeedKeys((prev) => (prev.includes(k) ? prev.filter((x) => x !== k) : [...prev, k]));

  const save = async () => {
    if (!title.trim()) { setErr('Title is required.'); return; }
    if (feedKeys.length === 0) { setErr('Pick at least one indication.'); return; }
    if (!startsAtLocal) { setErr('Pick a date & time.'); return; }
    setBusy(true); setErr(null);
    try {
      const body: LiveEventCreate = {
        title: title.trim(),
        company: company.trim() || null,
        ticker: ticker.trim() || null,
        event_type: eventType,
        feed_keys: feedKeys,
        starts_at_local: startsAtLocal.length === 16 ? `${startsAtLocal}:00` : startsAtLocal,
        timezone,
        duration_min: durationMin,
        webcast_url: webcastUrl.trim() || null,
        notes: notes.trim() || null,
        config: { slide_capture: slideCapture, keep_video: keepVideo, vocabulary: vocabulary.trim() || undefined },
      };
      const saved = editing
        ? await liveApi.patchEvent(existing!.id, body)
        : await liveApi.createEvent(body);
      onSaved(saved);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Could not save the event.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
         data-testid="live-event-modal" onClick={onClose}>
      <div className="bg-surface rounded-2xl shadow-xl w-full max-w-2xl max-h-[90vh] overflow-y-auto"
           onClick={(e) => e.stopPropagation()}>
        <div className="px-6 py-4 border-b border-border-subtle flex items-center justify-between sticky top-0 bg-surface">
          <h2 className="text-title font-bold text-brand-dark flex items-center gap-2">
            <CalendarPlus className="w-4 h-4" /> {editing ? 'Edit event' : 'Schedule a live event'}
          </h2>
          <button onClick={onClose} className="text-text-muted hover:text-text-primary"><X className="w-5 h-5" /></button>
        </div>

        <div className="p-6 space-y-4">
          <Field label="Title">
            <input value={title} onChange={(e) => setTitle(e.target.value)}
                   placeholder="AstraZeneca Q2 2026 Earnings Call" data-testid="ev-title"
                   className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand" />
          </Field>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Company"><input value={company} onChange={(e) => setCompany(e.target.value)}
                   className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand" /></Field>
            <Field label="Ticker"><input value={ticker} onChange={(e) => setTicker(e.target.value)}
                   className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand font-mono" /></Field>
          </div>

          <Field label="Event type">
            <select value={eventType} onChange={(e) => setEventType(e.target.value as EventType)}
                    data-testid="ev-type"
                    className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand bg-surface">
              {config.event_types.map((t) => <option key={t} value={t}>{EVENT_TYPE_LABEL[t] ?? t}</option>)}
            </select>
          </Field>

          <Field label="Indication(s)">
            <div className="flex flex-wrap gap-2">
              {config.feed_keys.map((f) => (
                <button key={f.key} type="button" onClick={() => toggleFeed(f.key)}
                        data-testid={`ev-feed-${f.key}`}
                        className={`px-3 py-1.5 rounded-full text-meta font-semibold border transition-colors ${
                          feedKeys.includes(f.key)
                            ? 'bg-brand text-white border-brand'
                            : 'bg-surface text-text-secondary border-border-subtle hover:border-border-subtle'}`}>
                  {f.key}
                </button>
              ))}
              {config.feed_keys.length === 0 && <span className="text-meta text-text-muted">No visible indications.</span>}
            </div>
          </Field>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Date & time (local)">
              <input type="datetime-local" value={startsAtLocal} onChange={(e) => setStartsAtLocal(e.target.value)}
                     data-testid="ev-datetime"
                     className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand" />
            </Field>
            <Field label="Timezone">
              <select value={timezone} onChange={(e) => setTimezone(e.target.value)}
                      className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand bg-surface">
                {config.timezones.map((tz) => <option key={tz} value={tz}>{tz}</option>)}
              </select>
            </Field>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Duration (min)">
              <input type="number" min={1} value={durationMin}
                     onChange={(e) => setDurationMin(parseInt(e.target.value, 10) || 60)}
                     className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand" />
            </Field>
            <Field label="Webcast URL">
              <input value={webcastUrl} onChange={(e) => setWebcastUrl(e.target.value)} placeholder="https://…"
                     className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand font-mono text-xs" />
            </Field>
          </div>

          <Field label="Notes">
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
                      placeholder="focus: Enhertu franchise, margin guidance…"
                      className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand" />
          </Field>

          <Field label="Terms to watch for (pronunciation guardrail)">
            <textarea value={vocabulary} onChange={(e) => setVocabulary(e.target.value)} rows={3}
                      data-testid="ev-vocab"
                      placeholder={'Pharma assets, trial acronyms, KOL names likely spoken — one per line, optional pronunciation:\nTrodelvy (troh-DEL-vee)\ndatopotamab deruxtecan\nDESTINY-Breast09'}
                      className="w-full text-sm border border-border-subtle rounded-md px-3 py-2 outline-none focus:border-brand" />
            <p className="text-meta text-text-muted mt-1">Gemini transcribes these exactly, even if pronounced unusually or non-natively.</p>
          </Field>

          <div className="flex items-center gap-5 pt-1">
            <label className="flex items-center gap-2 text-body text-text-secondary">
              <input type="checkbox" checked={slideCapture} onChange={(e) => setSlideCapture(e.target.checked)} className="accent-brand" />
              Capture slides
            </label>
            <label className="flex items-center gap-2 text-body text-text-secondary">
              <input type="checkbox" checked={keepVideo} onChange={(e) => setKeepVideo(e.target.checked)} className="accent-brand" />
              Keep full video
            </label>
          </div>

          {err && <div className="text-meta text-red-600 bg-red-50 border border-red-100 rounded-md px-3 py-2">{err}</div>}
        </div>

        <div className="px-6 py-4 border-t border-border-subtle flex justify-end gap-3 sticky bottom-0 bg-surface">
          <button onClick={onClose} className="px-4 py-2 text-body font-semibold text-text-secondary hover:text-text-primary">Cancel</button>
          <button onClick={save} disabled={busy} data-testid="ev-save"
                  className="flex items-center gap-1.5 px-4 py-2 text-body font-bold rounded-lg bg-brand text-white hover:bg-brand-hover disabled:opacity-40">
            <Save className="w-3.5 h-3.5" /> {busy ? 'Saving…' : editing ? 'Save changes' : 'Schedule event'}
          </button>
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="text-meta font-semibold text-text-secondary block mb-1">{label}</label>
      {children}
    </div>
  );
}
