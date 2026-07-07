// CI Scientists Live — slide-change detection on the display-capture video track
// (DOCS 06 §3). dHash + stability window + near-dup/motion/rate guards. The pure
// hash functions are unit-testable; the class samples a <video> every second.

// dHash64 of a small grayscale frame: 8×8 horizontal-gradient comparisons → 64 bits
// (hex string, matches the backend phash VARCHAR + its int(hex,16) hamming test).
export function dHashFromGray(gray: Uint8Array, w = 9, h = 8): string {
  // gray is a w*h grayscale buffer (row-major). Compare adjacent horizontal pixels.
  let hi = 0, lo = 0, bit = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w - 1; x++) {
      const on = gray[y * w + x] < gray[y * w + x + 1] ? 1 : 0;
      if (bit < 32) hi = (hi << 1) | on; else lo = (lo << 1) | on;
      bit++;
    }
  }
  return (hi >>> 0).toString(16).padStart(8, '0') + (lo >>> 0).toString(16).padStart(8, '0');
}

export function hamming(a: string, b: string): number {
  if (!a || !b || a.length !== b.length) return 64;
  // compare in 8-hex-char (32-bit) halves to stay within JS safe integer bit-ops
  let d = 0;
  for (let i = 0; i < a.length; i += 8) {
    let x = (parseInt(a.slice(i, i + 8), 16) ^ parseInt(b.slice(i, i + 8), 16)) >>> 0;
    while (x) { d += x & 1; x >>>= 1; }
  }
  return d;
}

export interface SlideDetectorOpts {
  sampleMs?: number; enter?: number; exit?: number; stability?: number;
  rateCapMs?: number; maxSlides?: number; jpegQuality?: number; maxWidth?: number;
}
const DEFAULTS: Required<SlideDetectorOpts> = {
  sampleMs: 1000, enter: 12, exit: 4, stability: 2,
  rateCapMs: 8000, maxSlides: 240, jpegQuality: 0.85, maxWidth: 1280,
};

/** Samples the video track, emits a JPEG + phash when a NEW slide stabilises. */
export class SlideDetector {
  private opts: Required<SlideDetectorOpts>;
  private timer: ReturnType<typeof setInterval> | null = null;
  private small: HTMLCanvasElement;
  private full: HTMLCanvasElement;
  private lastStable = '';
  private candidate = '';
  private stableCount = 0;
  private recent: string[] = [];
  private lastCaptureAt = 0;
  private count = 0;
  private motionSince = 0;

  constructor(
    private video: HTMLVideoElement,
    private onSlide: (jpeg: Blob, phash: string, w: number, h: number, trigger: 'auto' | 'manual') => void,
    opts?: SlideDetectorOpts,
  ) {
    this.opts = { ...DEFAULTS, ...(opts ?? {}) };
    this.small = document.createElement('canvas');
    this.small.width = 96; this.small.height = 54;
    this.full = document.createElement('canvas');
  }

  start(): void {
    if (this.timer) return;
    this.timer = setInterval(() => this.sample(), this.opts.sampleMs);
  }

  stop(): void {
    if (this.timer) { clearInterval(this.timer); this.timer = null; }
  }

  private grayHash(): string {
    const ctx = this.small.getContext('2d');
    if (!ctx || !this.video.videoWidth) return '';
    ctx.drawImage(this.video, 0, 0, 96, 54);
    const { data } = ctx.getImageData(0, 0, 9, 8);   // sample a 9×8 grid for dHash
    const gray = new Uint8Array(9 * 8);
    for (let i = 0; i < 9 * 8; i++) {
      gray[i] = (data[i * 4] * 0.299 + data[i * 4 + 1] * 0.587 + data[i * 4 + 2] * 0.114) | 0;
    }
    return dHashFromGray(gray, 9, 8);
  }

  private sample(): void {
    const now = performance.now();
    const h = this.grayHash();
    if (!h) return;
    const d = this.lastStable ? hamming(h, this.lastStable) : 99;
    if (d > this.opts.enter) {
      if (!this.candidate) this.motionSince = now;
      // still changing OR a new candidate
      if (this.candidate && hamming(h, this.candidate) <= this.opts.exit) {
        if (++this.stableCount >= this.opts.stability) this.commit(h, 'auto');
      } else { this.candidate = h; this.stableCount = 0; }
    } else {
      this.candidate = ''; this.stableCount = 0; this.motionSince = 0;
    }
  }

  /** Manual 📸 — capture the current frame, bypassing dup/motion/rate guards. */
  captureManual(): void { this.commit(this.grayHash(), 'manual'); }

  private commit(phash: string, trigger: 'auto' | 'manual'): void {
    const now = performance.now();
    if (trigger === 'auto') {
      if (this.count >= this.opts.maxSlides) return;
      if (now - this.lastCaptureAt < this.opts.rateCapMs) return;
      if (this.recent.some((r) => hamming(phash, r) <= this.opts.exit)) { this.candidate = ''; return; }
    }
    const vw = this.video.videoWidth, vh = this.video.videoHeight;
    if (!vw) return;
    const scale = Math.min(1, this.opts.maxWidth / vw);
    this.full.width = Math.round(vw * scale); this.full.height = Math.round(vh * scale);
    const fctx = this.full.getContext('2d');
    if (!fctx) return;
    fctx.drawImage(this.video, 0, 0, this.full.width, this.full.height);
    this.full.toBlob((blob) => {
      if (blob) this.onSlide(blob, phash, this.full.width, this.full.height, trigger);
    }, 'image/jpeg', this.opts.jpegQuality);
    this.lastStable = phash; this.candidate = ''; this.stableCount = 0;
    this.lastCaptureAt = now; this.count++;
    this.recent.push(phash); if (this.recent.length > 5) this.recent.shift();
  }
}
