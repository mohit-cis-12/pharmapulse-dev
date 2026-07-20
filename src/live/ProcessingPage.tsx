// CI Scientists Live — post-call processing view (DOCS 10 ProcessingPage).
// Polls /live/events/{id}/processing and shows the named pipeline steps with
// per-stage model/timing; when the event becomes `ready` it surfaces (and
// auto-advances to) the Review screen.
import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, CheckCircle2, Loader2, Circle, AlertTriangle } from 'lucide-react';
import { liveApi, type ProcessingState } from './api';

const STEP_LABEL: Record<string, string> = {
  finalize_audio: 'Finalize audio',
  transcribe: 'Transcribe',
  structure: 'Structure (Q&A, metrics, sections)',
  exec_summary: 'Executive summary',
  assemble: 'Assemble article',
};

export function ProcessingPage({ eventId, onBack, onReady }: {
  eventId: string;
  onBack: () => void;
  onReady: () => void;
}) {
  const [state, setState] = useState<ProcessingState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const readyFired = useRef(false);

  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const s = await liveApi.getProcessing(eventId);
        if (!alive) return;
        setState(s);
        setError(null);
        if ((s.state === 'ready' || s.state === 'shipped') && !readyFired.current) {
          readyFired.current = true;
          setTimeout(() => { if (alive) onReady(); }, 700);
        }
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : 'Failed to load processing status');
      }
    };
    tick();
    const id = setInterval(tick, 2500);
    return () => { alive = false; clearInterval(id); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventId]);

  const done = state?.overall === 'done';

  return (
    <Shell onBack={onBack}>
      <div className="bg-surface border border-border-subtle rounded-2xl p-8">
        <div className="flex items-center gap-3 mb-6">
          {done
            ? <CheckCircle2 className="w-6 h-6 text-emerald-500" />
            : <Loader2 className="w-6 h-6 text-amber-500 animate-spin" />}
          <div>
            <h1 className="text-lg font-bold text-text-primary">
              {done ? 'Processing complete' : 'Processing the capture…'}
            </h1>
            <p className="text-body text-text-secondary">
              Transcribing and structuring the call. This runs in the background — you can leave and come back.
            </p>
          </div>
        </div>

        {error && (
          <div className="text-body text-red-600 bg-red-50 border border-red-100 rounded-lg px-4 py-3 mb-4">{error}</div>
        )}

        <ol className="space-y-2.5" data-testid="processing-steps">
          {(state?.steps ?? []).map((s) => (
            <li key={s.name} data-testid={`step-${s.name}`} className="flex items-center gap-3 text-body">
              {s.status === 'done' ? <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                : s.status === 'running' ? <Loader2 className="w-4 h-4 text-amber-500 animate-spin shrink-0" />
                : s.status === 'error' ? <AlertTriangle className="w-4 h-4 text-red-500 shrink-0" />
                : <Circle className="w-4 h-4 text-text-muted shrink-0" />}
              <span className={s.status === 'pending' ? 'text-text-muted' : 'text-text-primary font-medium'}>
                {STEP_LABEL[s.name] ?? s.name}
              </span>
              {s.model && <span className="text-meta text-text-muted">· {s.model}</span>}
              {typeof s.ms === 'number' && s.ms > 0 && (
                <span className="text-meta text-text-muted">· {(s.ms / 1000).toFixed(1)}s</span>
              )}
            </li>
          ))}
          {!state && <li className="text-text-muted text-body">Loading…</li>}
        </ol>

        {done && (
          <button data-testid="open-review-btn" onClick={onReady}
                  className="mt-6 px-4 py-2 text-body font-bold rounded-lg bg-indigo-600 text-white hover:bg-indigo-700">
            Review &amp; Ship →
          </button>
        )}
      </div>
    </Shell>
  );
}

function Shell({ onBack, children }: { onBack: () => void; children: React.ReactNode }) {
  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-surface-raised">
      <div className="max-w-4xl mx-auto w-full p-6 md:p-8">
        <button onClick={onBack} data-testid="back-to-event"
                className="flex items-center gap-1.5 text-body font-semibold text-text-secondary hover:text-text-primary mb-4">
          <ArrowLeft className="w-4 h-4" /> Back to event
        </button>
        {children}
      </div>
    </div>
  );
}
