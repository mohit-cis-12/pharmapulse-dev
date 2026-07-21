// CI Scientists Live — display capture + audio chunk recorder (DOCS 06 §1-2).
// ONE continuous MediaRecorder with a 5 s timeslice: chunk 0 carries the WebM
// header, the rest are continuation clusters, so the server concatenates them
// into one seamless stream (no chunk-boundary word loss — 07 §1.1).

/** DEVICE AUDIO ONLY — this is an invariant, not a preference.
 *
 *  Capture is `getDisplayMedia` (tab / system loopback). It CANNOT return a microphone
 *  track: mic capture is a different API (`getUserMedia`), which appears nowhere in this
 *  app. So there is no mic to disable, and none can be introduced accidentally here.
 *
 *  The audio processing flags are all off deliberately: echo cancellation has no valid
 *  far-end reference on a loopback tap and would duck real speech; noise suppression is
 *  tuned for close-mic voice and adds artifacts ASR handles worse than the original
 *  noise; AGC pumps during pauses. Mono because ASR is mono.
 *
 *  Note `monitorTypeSurfaces` is deliberately NOT restricted — whole-screen sharing is
 *  required to capture native Zoom/Webex clients, not just browser tabs.
 */
export async function acquireDisplay(): Promise<MediaStream> {
  return navigator.mediaDevices.getDisplayMedia({
    video: { frameRate: { ideal: 5, max: 10 }, width: { max: 1920 }, height: { max: 1080 } },
    audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
    // Chromium hints (not in the TS lib types):
    ...( {
      systemAudio: 'include',        // offer the system/tab audio checkbox in the picker
      selfBrowserSurface: 'exclude', // never capture the PharmaPulse tab itself
      surfaceSwitching: 'include',
      preferCurrentTab: false,       // don't default the picker at this tab
    } as Record<string, unknown>),
  } as DisplayMediaStreamOptions);
}

export function pickAudioMime(): string {
  const c = ['audio/webm;codecs=opus', 'audio/webm'];
  for (const m of c) if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(m)) return m;
  return 'audio/webm';
}

export interface RecorderHandle {
  stop(): void;
  readonly mimeType: string;
}

/** Start recording the stream's AUDIO track into 5 s chunks. `onChunk` gets each
 *  blob with a monotonic seq and the capture-clock offset (performance.now-based). */
export function startAudioRecorder(
  stream: MediaStream,
  onChunk: (blob: Blob, seq: number, tsMs: number) => void,
  timesliceMs = 5000,
): RecorderHandle {
  const tracks = stream.getAudioTracks();
  if (tracks.length === 0) throw new Error('No audio track in the shared stream — tick "Also share tab/system audio".');
  const audio = new MediaStream(tracks);
  const mimeType = pickAudioMime();
  // 32 kbps, not 24: Opus stays intelligible at 24k for ordinary words, but that is
  // exactly the bitrate where low-probability proper nouns blur — drug names, trial
  // acronyms, gene symbols — which is the vocabulary this product is judged on. The
  // server then downsamples to 16 kHz mono anyway, so this is the last chance to keep
  // that detail. Costs ~7 MB/hour more upload.
  const rec = new MediaRecorder(audio, { mimeType, audioBitsPerSecond: 32_000 });
  const t0 = performance.now();
  let seq = 0;
  rec.ondataavailable = (e: BlobEvent) => {
    if (e.data && e.data.size > 0) onChunk(e.data, seq++, Math.round(performance.now() - t0));
  };
  rec.start(timesliceMs);
  return {
    mimeType,
    stop() { try { if (rec.state !== 'inactive') rec.stop(); } catch { /* already stopped */ } },
  };
}

/** True audio-level meter source (pre-flight silence detection). Returns a poll fn 0..1. */
export function audioLevelMeter(stream: MediaStream): { level: () => number; close: () => void } {
  const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  const ac = new Ctx();
  const src = ac.createMediaStreamSource(new MediaStream(stream.getAudioTracks()));
  const analyser = ac.createAnalyser();
  analyser.fftSize = 512;
  src.connect(analyser);
  const buf = new Uint8Array(analyser.frequencyBinCount);
  return {
    level() {
      analyser.getByteTimeDomainData(buf);
      let peak = 0;
      for (let i = 0; i < buf.length; i++) peak = Math.max(peak, Math.abs(buf[i] - 128));
      return peak / 128;
    },
    close() { try { void ac.close(); } catch { /* noop */ } },
  };
}
