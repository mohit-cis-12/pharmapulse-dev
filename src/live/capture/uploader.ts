// CI Scientists Live — serial chunk uploader with retry/backoff (DOCS 06 §2).
// One in-flight at a time, strict order; exponential backoff (250 ms → 8 s, jitter)
// with 6 attempts, then the chunk is dropped as an explicit hole (the recovery
// upload / server hole-detection handles the rest).
import { uploadChunk } from '../api';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

interface Item { seq: number; ts: number; blob: Blob; }

export class ChunkUploader {
  private queue: Item[] = [];
  private busy = false;
  private stopped = false;
  inFlight = 0;
  dropped = 0;

  constructor(
    private sid: string,
    private onProgress?: (nextSeq: number) => void,
    private onDrop?: (seq: number, err: Error) => void,
  ) {}

  enqueue(blob: Blob, seq: number, ts: number): void {
    if (this.stopped) return;
    this.queue.push({ seq, ts, blob });
    void this.pump();
  }

  get pending(): number { return this.queue.length; }

  stop(): void { this.stopped = true; this.queue = []; }

  private async pump(): Promise<void> {
    if (this.busy) return;
    this.busy = true;
    try {
      while (this.queue.length && !this.stopped) {
        const item = this.queue[0];
        let delay = 250;
        let ok = false;
        for (let attempt = 0; attempt < 6 && !this.stopped; attempt++) {
          try {
            this.inFlight = 1;
            const r = await uploadChunk(this.sid, item.seq, item.ts, item.blob);
            this.onProgress?.(r.next_seq ?? item.seq + 1);
            ok = true;
            break;
          } catch (e) {
            if (attempt === 5) {
              this.dropped++;
              this.onDrop?.(item.seq, e as Error);
            } else {
              await sleep(delay + Math.random() * 100);
              delay = Math.min(delay * 2, 8000);
            }
          } finally {
            this.inFlight = 0;
          }
        }
        // shift whether it succeeded or was dropped (explicit hole)
        void ok;
        this.queue.shift();
      }
    } finally {
      this.busy = false;
    }
  }
}
