// CI Scientists Live — the Studio capture screen (DOCS 06, 10 §3).
// User shares the webcast; we record 5 s audio chunks (serial upload), detect &
// upload slide changes, poll the live transcript, and let the analyst Mark Q&A /
// note / End. Chromium-only (getDisplayMedia + system audio). The shipped
// transcript comes from the post-call pipeline; this pane is the live view.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Radio, Camera, Flag, Square, ArrowLeft, AlertTriangle, StickyNote } from 'lucide-react';
import { getApiBase, getAuthToken } from '../pipeline/api';
import {
  liveApi, type LiveEvent, type SessionHealth, type SlideLite, type TranscriptSegment,
} from './api';
import { AuthImg, fmtClock } from './shared';
import { acquireDisplay, audioLevelMeter, startAudioRecorder, type RecorderHandle } from './capture/recorder';
import { ChunkUploader } from './capture/uploader';
import { SlideDetector } from './capture/slideDetector';
import { useSessionPoll } from './useSessionPoll';

type Phase = 'idle' | 'arming' | 'recording' | 'ending' | 'ended' | 'error';

const isChromium = () => /Chrome|Chromium|Edg/.test(navigator.userAgent) && !!(navigator.mediaDevices?.getDisplayMedia);

export function StudioPage({ event, onExit }: { event: LiveEvent; onExit: () => void }) {
  const [phase, setPhase] = useState<Phase>('idle');
  const [sid, setSid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [qaMarked, setQaMarked] = useState(false);
  const [asrMode, setAsrMode] = useState<string>('live');   // 'deferred' when the box is at capacity
  const [silent, setSilent] = useState(false);              // shared surface produced no audio signal

  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const recRef = useRef<RecorderHandle | null>(null);
  const upRef = useRef<ChunkUploader | null>(null);
  const detRef = useRef<SlideDetector | null>(null);
  const startClockRef = useRef(0);
  const sidRef = useRef<string | null>(null);

  const { segments, slides, health, pollErrors } = useSessionPoll(sid, phase === 'recording');

  const teardown = useCallback(() => {
    recRef.current?.stop();
    detRef.current?.stop();
    upRef.current?.stop();
    streamRef.current?.getTracks().forEach((t) => t.stop());
    recRef.current = null; detRef.current = null; upRef.current = null; streamRef.current = null;
  }, []);

  // cleanup on unmount
  useEffect(() => () => teardown(), [teardown]);

  // beforeunload guard while recording
  useEffect(() => {
    const h = (e: BeforeUnloadEvent) => { if (phase === 'recording') { e.preventDefault(); e.returnValue = ''; } };
    window.addEventListener('beforeunload', h);
    return () => window.removeEventListener('beforeunload', h);
  }, [phase]);

  const start = async () => {
    setError(null); setPhase('arming');
    try {
      const stream = await acquireDisplay();          // must be inside the click gesture
      streamRef.current = stream;
      const go = await liveApi.goLive(event.id);
      setSid(go.session_id);
      sidRef.current = go.session_id;
      setAsrMode(go.asr?.mode ?? 'live');
      startClockRef.current = performance.now();

      // audio → chunk recorder → serial uploader
      const uploader = new ChunkUploader(go.session_id);
      upRef.current = uploader;
      recRef.current = startAudioRecorder(stream, (blob, seq, ts) => uploader.enqueue(blob, seq, ts));

      // video → slide detector → slide uploader (if enabled)
      if (event.config.slide_capture !== false && videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play().catch(() => { /* autoplay may need mute; video is muted */ });
        const det = new SlideDetector(videoRef.current, (jpeg, phash, w, h, trigger) => {
          void liveApi.uploadSlide(go.session_id, jpeg, { ts_ms: Math.round(performance.now() - startClockRef.current), phash, trigger, width: w, height: h });
        });
        det.start();
        detRef.current = det;
      }

      // if the user stops sharing from the browser UI, end gracefully
      stream.getVideoTracks()[0]?.addEventListener('ended', () => { void end(); });
      setPhase('recording');

      // Silence pre-flight. A shared-but-muted tab produces a VALID audio track carrying
      // no signal, so the existing "no audio track" guard passes and we happily record an
      // hour of nothing. Warn (never block) — a quiet pre-roll before the call starts is
      // completely normal, so this must not abort a legitimate capture.
      void (async () => {
        try {
          const meter = audioLevelMeter(stream);
          let peak = 0;
          for (let i = 0; i < 24; i++) {           // ~6s at 250ms
            await new Promise((r) => setTimeout(r, 250));
            peak = Math.max(peak, meter.level());
            if (peak > 0.01) break;                // real audio — stop sampling
          }
          meter.close();
          if (peak <= 0.01) setSilent(true);
        } catch { /* meter is advisory only */ }
      })();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not start capture.');
      // The server session is created BEFORE the recorder can throw (e.g. the user did
      // not tick "share audio"), so without this every failed attempt leaves an orphaned
      // recording session behind — and a retry creates another.
      if (sidRef.current) { try { await liveApi.endSession(sidRef.current, { dropped: 0 }); } catch { /* best effort */ } }
      teardown();
      setPhase('error');
    }
  };

  const markQa = async () => {
    if (!sid) return;
    try { await liveApi.addMarker(sid, { kind: 'qa_start', ts_ms: Math.round(performance.now() - startClockRef.current) }); setQaMarked(true); } catch { /* noop */ }
  };
  const addNote = async () => {
    if (!sid || !note.trim()) return;
    try { await liveApi.addMarker(sid, { kind: 'note', ts_ms: Math.round(performance.now() - startClockRef.current), body: note.trim() }); setNote(''); } catch { /* noop */ }
  };
  const captureManual = () => detRef.current?.captureManual();

  const end = async () => {
    if (!sid) { teardown(); onExit(); return; }
    setPhase('ending');
    try { await liveApi.endSession(sid, { dropped: upRef.current?.dropped ?? 0 }); } catch { /* noop */ }
    teardown();
    setPhase('ended');
  };

  if (!isChromium()) {
    return (
      <StudioShell title={event.title} onExit={onExit}>
        <Notice icon={<AlertTriangle className="w-8 h-8 text-amber-400" />} title="Use Chrome or Edge to capture"
          body="Screen + system-audio capture needs a Chromium browser. The rest of Live Events works anywhere." />
      </StudioShell>
    );
  }

  if (phase === 'ended') {
    return (
      <StudioShell title={event.title} onExit={onExit}>
        <Notice icon={<Radio className="w-8 h-8 text-emerald-500" />} title="Capture ended — processing"
          body="The transcript, slides and Q&A are being structured. You'll review and ship the artifact when it's ready." />
        <div className="text-center"><button onClick={onExit} className="mt-4 px-4 py-2 text-body font-bold rounded-lg bg-brand text-white hover:bg-brand-hover">Back to event</button></div>
      </StudioShell>
    );
  }

  if (phase === 'idle' || phase === 'arming' || phase === 'error') {
    return (
      <StudioShell title={event.title} onExit={onExit}>
        <div className="text-center max-w-md mx-auto">
          <div className="w-16 h-16 bg-surface border border-border-subtle rounded-full shadow-sm flex items-center justify-center mx-auto mb-5">
            <Radio className="w-8 h-8 text-brand" />
          </div>
          <h2 className="text-lg font-bold text-text-primary mb-1">Ready to capture</h2>
          <p className="text-body text-text-secondary mb-2">
            Click below, then <b>share the webcast tab</b> (tick “Also share tab audio”) or your whole
            screen with system audio. Recording starts immediately.
          </p>
          {error && <div className="text-meta text-red-600 bg-red-50 border border-red-100 rounded-md px-3 py-2 my-3">{error}</div>}
          <button onClick={start} disabled={phase === 'arming'} data-testid="studio-start"
            className="mt-3 inline-flex items-center gap-2 px-5 py-2.5 text-body font-bold rounded-lg bg-red-600 text-white hover:bg-red-700 disabled:opacity-50">
            <Radio className="w-4 h-4" /> {phase === 'arming' ? 'Starting…' : 'Share screen & start recording'}
          </button>
        </div>
      </StudioShell>
    );
  }

  // recording / ending
  return (
    <div className="flex-1 min-h-0 flex flex-col bg-surface-raised">
      <video ref={videoRef} muted playsInline className="hidden" />
      <StatusBar event={event} health={health} qaMarked={qaMarked}
        note={note} onNote={setNote} onAddNote={addNote}
        onMarkQa={markQa} onCapture={captureManual} onEnd={end} ending={phase === 'ending'}
        slideCapture={event.config.slide_capture !== false} />
      {asrMode === 'deferred' && (
        <div className="bg-amber-50 border-b border-amber-200 px-4 py-1.5 text-meta text-amber-800 flex items-center gap-2">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          High live-transcription load right now — this pane may lag more than usual. Capture is unaffected and the
          full structured transcript will be complete when you ship.
        </div>
      )}
      {silent && (
        <div data-testid="silent-warning"
          className="bg-amber-50 border-b border-amber-200 px-4 py-1.5 text-meta text-amber-800 flex items-center gap-2">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          <span>
            <b>No sound detected</b> from the shared surface. Check you ticked “Also share tab audio”
            (or system audio) in the share dialog and that the webcast is actually playing — otherwise
            this will record silence. Recording continues either way.
          </span>
          <button onClick={() => setSilent(false)} className="ml-auto font-semibold underline shrink-0">Dismiss</button>
        </div>
      )}
      <div className="flex-1 min-h-0 grid grid-cols-[55fr_45fr]">
        <TranscriptPane segments={segments} health={health} pollErrors={pollErrors} />
        <SlideReel slides={slides} onCapture={captureManual} slideCapture={event.config.slide_capture !== false} />
      </div>
    </div>
  );
}

// ── panes ───────────────────────────────────────────────────────────────────
/** Proof-of-life for a windowed transcriber.
 *
 *  The in-call loop only emits COMPLETE windows, so the pane is legitimately empty for
 *  the first window (5 min) of every call. Previously that was indistinguishable from a
 *  dead loop — an analyst watched "Waiting for the first words…" for 36 minutes with no
 *  way to know transcription had never started. This strip always answers three
 *  questions: is audio arriving, how many blocks are done, and when is the next one.
 */
function ProgressStrip({ health, pollErrors }: { health: SessionHealth | null; pollErrors: number }) {
  const st = health?.interim_state ?? 'starting';
  const windowS = health?.window_s ?? 300;
  const captured = health?.captured_s ?? 0;
  const done = health?.windows_done ?? 0;
  const nextIn = health?.next_window_in_s ?? null;
  const err = health?.interim_error;

  const offline = pollErrors >= 3;
  const tone = offline || st === 'error' ? 'error' : st === 'ok' || st === 'transcribing' ? 'ok' : 'wait';
  const barPct = nextIn != null && windowS > 0
    ? Math.max(0, Math.min(100, ((windowS - nextIn) / windowS) * 100))
    : (captured > 0 ? Math.min(100, (captured / windowS) * 100) : 0);

  let message: string;
  if (offline) message = `Lost contact with the server (${pollErrors} failed polls) — retrying`;
  else if (st === 'error') message = `Transcription problem: ${err || 'see server logs'}`;
  else if (st === 'transcribing') message = 'Transcribing the latest block…';
  else if (done > 0) message = nextIn != null ? `Next block in ${fmtClock(nextIn * 1000)}` : 'Up to date';
  else message = nextIn != null
    ? `Capturing audio — first block in ${fmtClock(nextIn * 1000)}`
    : `Capturing audio — first block after ${fmtClock(windowS * 1000)}`;

  const dot = tone === 'error' ? 'bg-red-500' : tone === 'ok' ? 'bg-emerald-500' : 'bg-amber-400';
  return (
    <div data-testid="transcript-progress"
      className="px-4 py-2 border-b border-border-subtle bg-surface flex items-center gap-3 text-meta">
      <span className={`w-2 h-2 rounded-full shrink-0 ${dot} ${tone === 'wait' ? 'animate-pulse' : ''}`} />
      <span className={tone === 'error' ? 'text-red-600 font-semibold' : 'text-text-secondary'}>{message}</span>
      <span className="flex-1" />
      <span className="text-text-muted tabular-nums" title="Audio captured / blocks transcribed">
        {fmtClock(captured * 1000)} captured · {done} {done === 1 ? 'block' : 'blocks'}
      </span>
      <div className="w-24 h-1.5 rounded-full bg-border-subtle overflow-hidden shrink-0" aria-hidden>
        <div className={`h-full ${tone === 'error' ? 'bg-red-400' : 'bg-brand'}`} style={{ width: `${barPct}%` }} />
      </div>
    </div>
  );
}

function TranscriptPane({ segments, health, pollErrors }: {
  segments: TranscriptSegment[]; health: SessionHealth | null; pollErrors: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  // Smart auto-scroll (Meetily-study): only follow new text if the analyst is
  // already near the bottom — never yank them back down while they scroll up to
  // re-read something. The last live (non-final) segment is the in-progress one.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
    if (atBottom) el.scrollTop = el.scrollHeight;
  }, [segments.length, segments[segments.length - 1]?.text]);
  const windowS = health?.window_s ?? 300;
  return (
    <div className="min-h-0 flex flex-col border-r border-border-subtle">
      <div className="px-4 py-2 border-b border-border-subtle bg-surface text-meta font-bold text-text-muted uppercase tracking-wide">Live transcript</div>
      <ProgressStrip health={health} pollErrors={pollErrors} />
      <div ref={ref} data-testid="transcript-pane" className="flex-1 overflow-y-auto p-4 space-y-1.5 text-body leading-relaxed">
        {segments.length === 0 && (
          <p className="text-text-muted italic">
            {health?.interim_state === 'error'
              ? 'Transcription is not running — see the banner above.'
              : `Transcription runs in ${Math.round(windowS / 60)}-minute blocks; the first one appears once that much audio has been captured.`}
          </p>
        )}
        {segments.map((s, i) => {
          const inProgress = !s.is_final && i === segments.length - 1;
          return (
            <p key={s.idx} className={s.is_final ? 'text-text-primary' : 'text-text-muted'}>
              <span className="text-micro text-text-muted font-mono mr-2 align-top">{fmtClock(s.t0_ms)}</span>
              {s.text}
              {inProgress && <span className="inline-block w-1.5 h-3.5 ml-0.5 align-middle bg-slate-300 animate-pulse" />}
            </p>
          );
        })}
      </div>
    </div>
  );
}

function SlideReel({ slides, onCapture, slideCapture }: { slides: SlideLite[]; onCapture: () => void; slideCapture: boolean }) {
  const current = slides[slides.length - 1];
  return (
    <div className="min-h-0 flex flex-col bg-surface">
      <div className="px-4 py-2 border-b border-border-subtle flex items-center justify-between">
        <span className="text-meta font-bold text-text-secondary uppercase tracking-wide">Slides · recall reel</span>
        <span className="text-meta text-text-muted">{slides.length} captured</span>
      </div>
      <div className="flex-1 min-h-0 flex flex-col p-4 gap-3">
        <div className="flex-1 min-h-0 flex items-center justify-center bg-slate-900/95 rounded-lg overflow-hidden" data-testid="slide-current">
          {/* Placeholder uses a fixed light grey, NOT a semantic token: the viewer behind
              it is always dark (bg-slate-900/95), so a theme-flipping token would render
              dark-on-dark in light mode. */}
          {current ? <AuthImg url={current.thumb_url} alt={`Slide ${current.idx}`} className="max-w-full max-h-full object-contain" />
            : <span className="text-slate-400 text-meta">{slideCapture ? 'No slide captured yet' : 'Slide capture is off for this event'}</span>}
        </div>
        <div className="flex gap-2 overflow-x-auto" data-testid="slide-filmstrip">
          {slides.map((s) => (
            <div key={s.id} className="w-24 h-14 shrink-0 rounded border border-border-subtle overflow-hidden bg-surface-raised">
              <AuthImg url={s.thumb_url} alt={`Slide ${s.idx}`} className="w-full h-full object-cover" />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function StatusBar(props: {
  event: LiveEvent; health: SessionHealth | null; qaMarked: boolean; note: string;
  onNote: (v: string) => void; onAddNote: () => void; onMarkQa: () => void;
  onCapture: () => void; onEnd: () => void; ending: boolean; slideCapture: boolean;
}) {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => { const t = setInterval(() => setElapsed((e) => e + 1), 1000); return () => clearInterval(t); }, []);
  // Drive the ASR light from the loop's own state, NOT raw lag_ms. With 5-minute
  // windows a healthy transcriber is legitimately ~1 window "behind", so the old
  // `lag_ms > 15s` rule painted it amber on every single call — a permanently-amber
  // warning light is worse than none, because it can no longer signal anything.
  const st = props.health?.interim_state;
  const asrErr = st === 'error';
  const asrWaiting = st === 'starting' || st === 'waiting_for_audio' || !st;
  const asrTitle = asrErr
    ? (props.health?.interim_error || 'transcription error')
    : `${props.health?.asr_model ?? 'starting'} · ${props.health?.windows_done ?? 0} blocks`;
  return (
    <div className="bg-surface border-b border-border-subtle px-4 py-2 flex items-center gap-3 flex-wrap">
      <span className="flex items-center gap-1.5 text-body font-bold text-red-600">
        <span className="w-2.5 h-2.5 rounded-full bg-red-600 animate-pulse" /> REC {fmtClock(elapsed * 1000)}
      </span>
      <span className="text-body font-semibold text-text-primary truncate max-w-[280px]">{props.event.title}</span>
      {props.event.feed_keys.map((k) => <span key={k} className="text-micro font-semibold bg-surface-raised text-text-secondary px-1.5 py-0.5 rounded">{k}</span>)}
      <span className="flex-1" />
      <Led label="asr" ok={!asrErr && !asrWaiting} amber={asrWaiting} title={asrTitle} />
      <Led label="disk" ok={props.health?.disk_ok !== false} />
      <button onClick={props.onMarkQa} data-testid="mark-qa"
        className={`flex items-center gap-1 px-2.5 py-1.5 text-meta font-semibold rounded-md border ${props.qaMarked ? 'border-emerald-300 text-emerald-700 bg-emerald-50' : 'border-border-subtle text-text-secondary hover:border-border-subtle'}`}>
        <Flag className="w-3.5 h-3.5" /> {props.qaMarked ? 'Q&A marked' : 'Mark Q&A'}
      </button>
      {props.slideCapture && (
        <button onClick={props.onCapture} data-testid="manual-capture" className="flex items-center gap-1 px-2.5 py-1.5 text-meta font-semibold rounded-md border border-border-subtle text-text-secondary hover:border-border-subtle">
          <Camera className="w-3.5 h-3.5" /> Capture
        </button>
      )}
      <div className="flex items-center gap-1">
        <StickyNote className="w-3.5 h-3.5 text-text-muted" />
        <input value={props.note} onChange={(e) => props.onNote(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') props.onAddNote(); }}
          placeholder="note…" className="w-40 text-meta border border-border-subtle rounded-md px-2 py-1 outline-none focus:border-brand" />
      </div>
      <button onClick={props.onEnd} disabled={props.ending} data-testid="end-session"
        className="flex items-center gap-1 px-3 py-1.5 text-meta font-bold rounded-md bg-slate-800 text-white hover:bg-slate-900 disabled:opacity-50">
        <Square className="w-3.5 h-3.5" /> {props.ending ? 'Ending…' : 'End'}
      </button>
    </div>
  );
}

// ── small helpers ───────────────────────────────────────────────────────────
function Led({ label, ok, amber, title }: { label: string; ok: boolean; amber?: boolean; title?: string }) {
  const color = amber ? 'bg-amber-400' : ok ? 'bg-emerald-500' : 'bg-red-500';
  return <span title={title} className="flex items-center gap-1 text-micro text-text-muted uppercase"><span className={`w-2 h-2 rounded-full ${color}`} />{label}</span>;
}

function StudioShell({ title, onExit, children }: { title: string; onExit: () => void; children: React.ReactNode }) {
  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-surface-raised">
      <div className="max-w-3xl mx-auto w-full p-8">
        <button onClick={onExit} className="flex items-center gap-1.5 text-body font-semibold text-text-secondary hover:text-text-primary mb-4"><ArrowLeft className="w-4 h-4" /> Back</button>
        <p className="text-meta text-text-muted mb-6">{title}</p>
        {children}
      </div>
    </div>
  );
}

function Notice({ icon, title, body }: { icon: React.ReactNode; title: string; body: string }) {
  return (
    <div className="text-center py-10">
      <div className="w-16 h-16 bg-surface border border-border-subtle rounded-full shadow-sm flex items-center justify-center mx-auto mb-5">{icon}</div>
      <h2 className="text-lg font-bold text-text-primary mb-1">{title}</h2>
      <p className="text-body text-text-secondary max-w-sm mx-auto">{body}</p>
    </div>
  );
}

// AuthImg + fmtClock now live in ./shared so the Review screen uses the SAME authed
// image loader (its plain <img> 401'd on every slide thumbnail).
