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
import { acquireDisplay, startAudioRecorder, type RecorderHandle } from './capture/recorder';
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

  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const recRef = useRef<RecorderHandle | null>(null);
  const upRef = useRef<ChunkUploader | null>(null);
  const detRef = useRef<SlideDetector | null>(null);
  const startClockRef = useRef(0);

  const { segments, slides, health } = useSessionPoll(sid, phase === 'recording');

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
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not start capture.');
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
        <div className="text-center"><button onClick={onExit} className="mt-4 px-4 py-2 text-[13px] font-bold rounded-lg bg-brand text-white hover:bg-brand-hover">Back to event</button></div>
      </StudioShell>
    );
  }

  if (phase === 'idle' || phase === 'arming' || phase === 'error') {
    return (
      <StudioShell title={event.title} onExit={onExit}>
        <div className="text-center max-w-md mx-auto">
          <div className="w-16 h-16 bg-white border border-slate-100 rounded-full shadow-sm flex items-center justify-center mx-auto mb-5">
            <Radio className="w-8 h-8 text-brand" />
          </div>
          <h2 className="text-lg font-bold text-slate-800 mb-1">Ready to capture</h2>
          <p className="text-[13px] text-slate-500 mb-2">
            Click below, then <b>share the webcast tab</b> (tick “Also share tab audio”) or your whole
            screen with system audio. Recording starts immediately.
          </p>
          {error && <div className="text-[12px] text-red-600 bg-red-50 border border-red-100 rounded-md px-3 py-2 my-3">{error}</div>}
          <button onClick={start} disabled={phase === 'arming'} data-testid="studio-start"
            className="mt-3 inline-flex items-center gap-2 px-5 py-2.5 text-[14px] font-bold rounded-lg bg-red-600 text-white hover:bg-red-700 disabled:opacity-50">
            <Radio className="w-4 h-4" /> {phase === 'arming' ? 'Starting…' : 'Share screen & start recording'}
          </button>
        </div>
      </StudioShell>
    );
  }

  // recording / ending
  return (
    <div className="flex-1 min-h-0 flex flex-col bg-slate-50">
      <video ref={videoRef} muted playsInline className="hidden" />
      <StatusBar event={event} health={health} qaMarked={qaMarked}
        note={note} onNote={setNote} onAddNote={addNote}
        onMarkQa={markQa} onCapture={captureManual} onEnd={end} ending={phase === 'ending'}
        slideCapture={event.config.slide_capture !== false} />
      {asrMode === 'deferred' && (
        <div className="bg-amber-50 border-b border-amber-200 px-4 py-1.5 text-[12px] text-amber-800 flex items-center gap-2">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          High live-transcription load right now — this pane may lag more than usual. Capture is unaffected and the
          full structured transcript will be complete when you ship.
        </div>
      )}
      <div className="flex-1 min-h-0 grid grid-cols-[55fr_45fr]">
        <TranscriptPane segments={segments} />
        <SlideReel slides={slides} onCapture={captureManual} slideCapture={event.config.slide_capture !== false} />
      </div>
    </div>
  );
}

// ── panes ───────────────────────────────────────────────────────────────────
function TranscriptPane({ segments }: { segments: TranscriptSegment[] }) {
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
  return (
    <div className="min-h-0 flex flex-col border-r border-slate-200">
      <div className="px-4 py-2 border-b border-slate-100 bg-white text-[12px] font-bold text-slate-500 uppercase tracking-wide">Live transcript</div>
      <div ref={ref} data-testid="transcript-pane" className="flex-1 overflow-y-auto p-4 space-y-1.5 text-[13px] leading-relaxed">
        {segments.length === 0 && <p className="text-slate-400 italic">Waiting for the first words…</p>}
        {segments.map((s, i) => {
          const inProgress = !s.is_final && i === segments.length - 1;
          return (
            <p key={s.idx} className={s.is_final ? 'text-slate-800' : 'text-slate-400'}>
              <span className="text-[10px] text-slate-300 font-mono mr-2 align-top">{fmtClock(s.t0_ms)}</span>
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
    <div className="min-h-0 flex flex-col bg-white">
      <div className="px-4 py-2 border-b border-slate-100 flex items-center justify-between">
        <span className="text-[12px] font-bold text-slate-500 uppercase tracking-wide">Slides · recall reel</span>
        <span className="text-[11px] text-slate-400">{slides.length} captured</span>
      </div>
      <div className="flex-1 min-h-0 flex flex-col p-4 gap-3">
        <div className="flex-1 min-h-0 flex items-center justify-center bg-slate-900/95 rounded-lg overflow-hidden" data-testid="slide-current">
          {current ? <AuthImg url={current.thumb_url} alt={`Slide ${current.idx}`} className="max-w-full max-h-full object-contain" />
            : <span className="text-slate-500 text-[12px]">{slideCapture ? 'No slide captured yet' : 'Slide capture is off for this event'}</span>}
        </div>
        <div className="flex gap-2 overflow-x-auto" data-testid="slide-filmstrip">
          {slides.map((s) => (
            <div key={s.id} className="w-24 h-14 shrink-0 rounded border border-slate-200 overflow-hidden bg-slate-100">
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
  const laggy = (props.health?.lag_ms ?? 0) > 15000;
  return (
    <div className="bg-white border-b border-slate-200 px-4 py-2 flex items-center gap-3 flex-wrap">
      <span className="flex items-center gap-1.5 text-[13px] font-bold text-red-600">
        <span className="w-2.5 h-2.5 rounded-full bg-red-600 animate-pulse" /> REC {fmtClock(elapsed * 1000)}
      </span>
      <span className="text-[13px] font-semibold text-slate-700 truncate max-w-[280px]">{props.event.title}</span>
      {props.event.feed_keys.map((k) => <span key={k} className="text-[10px] font-semibold bg-slate-100 text-slate-600 px-1.5 py-0.5 rounded">{k}</span>)}
      <span className="flex-1" />
      <Led label="asr" ok={!laggy} amber={laggy} title={props.health ? `lag ${Math.round((props.health.lag_ms) / 1000)}s` : 'starting'} />
      <Led label="disk" ok={props.health?.disk_ok !== false} />
      <button onClick={props.onMarkQa} data-testid="mark-qa"
        className={`flex items-center gap-1 px-2.5 py-1.5 text-[12px] font-semibold rounded-md border ${props.qaMarked ? 'border-emerald-300 text-emerald-700 bg-emerald-50' : 'border-slate-200 text-slate-600 hover:border-slate-300'}`}>
        <Flag className="w-3.5 h-3.5" /> {props.qaMarked ? 'Q&A marked' : 'Mark Q&A'}
      </button>
      {props.slideCapture && (
        <button onClick={props.onCapture} data-testid="manual-capture" className="flex items-center gap-1 px-2.5 py-1.5 text-[12px] font-semibold rounded-md border border-slate-200 text-slate-600 hover:border-slate-300">
          <Camera className="w-3.5 h-3.5" /> Capture
        </button>
      )}
      <div className="flex items-center gap-1">
        <StickyNote className="w-3.5 h-3.5 text-slate-400" />
        <input value={props.note} onChange={(e) => props.onNote(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') props.onAddNote(); }}
          placeholder="note…" className="w-40 text-[12px] border border-slate-200 rounded-md px-2 py-1 outline-none focus:border-brand" />
      </div>
      <button onClick={props.onEnd} disabled={props.ending} data-testid="end-session"
        className="flex items-center gap-1 px-3 py-1.5 text-[12px] font-bold rounded-md bg-slate-800 text-white hover:bg-slate-900 disabled:opacity-50">
        <Square className="w-3.5 h-3.5" /> {props.ending ? 'Ending…' : 'End'}
      </button>
    </div>
  );
}

// ── small helpers ───────────────────────────────────────────────────────────
function Led({ label, ok, amber, title }: { label: string; ok: boolean; amber?: boolean; title?: string }) {
  const color = amber ? 'bg-amber-400' : ok ? 'bg-emerald-500' : 'bg-red-500';
  return <span title={title} className="flex items-center gap-1 text-[10px] text-slate-400 uppercase"><span className={`w-2 h-2 rounded-full ${color}`} />{label}</span>;
}

function StudioShell({ title, onExit, children }: { title: string; onExit: () => void; children: React.ReactNode }) {
  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-3xl mx-auto w-full p-8">
        <button onClick={onExit} className="flex items-center gap-1.5 text-[13px] font-semibold text-slate-500 hover:text-slate-700 mb-4"><ArrowLeft className="w-4 h-4" /> Back</button>
        <p className="text-[12px] text-slate-400 mb-6">{title}</p>
        {children}
      </div>
    </div>
  );
}

function Notice({ icon, title, body }: { icon: React.ReactNode; title: string; body: string }) {
  return (
    <div className="text-center py-10">
      <div className="w-16 h-16 bg-white border border-slate-100 rounded-full shadow-sm flex items-center justify-center mx-auto mb-5">{icon}</div>
      <h2 className="text-lg font-bold text-slate-700 mb-1">{title}</h2>
      <p className="text-[13px] text-slate-500 max-w-sm mx-auto">{body}</p>
    </div>
  );
}

/** <img> for the JWT-authed media proxy: fetches with the bearer token and shows
 *  the blob (an <img src> can't set an Authorization header). */
function AuthImg({ url, alt, className }: { url: string; alt: string; className?: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let obj: string | null = null;
    let cancelled = false;
    (async () => {
      try {
        const t = getAuthToken();
        const res = await fetch(`${getApiBase()}${url}`, { headers: t ? { Authorization: `Bearer ${t}` } : {} });
        if (!res.ok) return;
        const blob = await res.blob();
        if (cancelled) return;
        obj = URL.createObjectURL(blob);
        setSrc(obj);
      } catch { /* ignore */ }
    })();
    return () => { cancelled = true; if (obj) URL.revokeObjectURL(obj); };
  }, [url]);
  return src ? <img src={src} alt={alt} className={className} loading="lazy" /> : <span className={className} />;
}

function fmtClock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  const mm = `${m}`.padStart(2, '0'), ss = `${sec}`.padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}
