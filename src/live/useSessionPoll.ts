// CI Scientists Live — the 2.5 s Studio poll hook (DOCS 05 §2, 10 §2).
// Single source of truth during a live session: accumulates transcript segments
// (deduped/revised by idx), new slides, and health. Pauses on tab-hidden unless
// recording (the caller passes `active`).
import { useEffect, useRef, useState } from 'react';
import { liveApi, type SessionHealth, type SlideLite, type TranscriptSegment } from './api';

export function useSessionPoll(sid: string | null, active: boolean, intervalMs = 2500) {
  const [segments, setSegments] = useState<TranscriptSegment[]>([]);
  const [slides, setSlides] = useState<SlideLite[]>([]);
  const [health, setHealth] = useState<SessionHealth | null>(null);
  // Consecutive poll failures. A permanently 401-ing/500-ing poll used to be
  // indistinguishable from "nobody has spoken yet" — both rendered an empty pane.
  // One blip is normal (the API restarts, the laptop sleeps); a run of them is not.
  const [pollErrors, setPollErrors] = useState(0);
  const cursor = useRef('live:-1');
  const slideAfter = useRef(-1);

  useEffect(() => {
    if (!sid || !active) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const tick = async () => {
      try {
        const r = await liveApi.pollSegments(sid, {
          after: cursor.current, include: 'slides,health', slide_after: slideAfter.current,
        });
        if (r.segments.length) {
          cursor.current = r.cursor;
          setSegments((prev) => {
            const byIdx = new Map(prev.map((s) => [s.idx, s]));
            for (const s of r.segments) byIdx.set(s.idx, s);   // revise-in-place by idx
            return [...byIdx.values()].sort((a, b) => a.idx - b.idx);
          });
        }
        if (r.slides_new && r.slides_new.length) {
          slideAfter.current = Math.max(slideAfter.current, ...r.slides_new.map((s) => s.idx));
          setSlides((prev) => {
            const seen = new Set(prev.map((s) => s.id));
            return [...prev, ...r.slides_new!.filter((s) => !seen.has(s.id))];
          });
        }
        if (r.health) setHealth(r.health);
        setPollErrors(0);
      } catch {
        // Keep polling (recoverable), but COUNT it so the UI can say so.
        setPollErrors((n) => n + 1);
      }
      if (!stopped) timer = setTimeout(tick, intervalMs);
    };
    void tick();
    return () => { stopped = true; if (timer) clearTimeout(timer); };
  }, [sid, active, intervalMs]);

  return { segments, slides, health, pollErrors };
}
