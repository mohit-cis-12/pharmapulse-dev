// CI Scientists Live — verbatim-transcript → Word (.docx) export.
//
// Renders the FULL time-stamped transcript (data.transcript, the final
// live_transcript_segments) as a clean, brand-neutral Word document. This is
// deliberately NOT the MASH-branded services/docxExport.ts (that one renders the
// summary writeup with alert chrome) — the user wants "just the Word file" of the
// raw transcript. buildTranscriptDoc() is pure (unit-testable via Packer.toBuffer);
// exportTranscriptDocx() adds the browser download.
import { Document, Packer, Paragraph, TextRun } from 'docx';
import { EVENT_TYPE_LABEL, type ArtifactFull, type LiveEvent } from './api';

const FONT = 'Calibri';

/** ms → "H:MM:SS" (or "MM:SS" under an hour) call-clock timestamp. */
export function msToClock(ms: number): string {
  const t = Number.isFinite(ms) && ms > 0 ? Math.floor(ms / 1000) : 0;
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const s = t % 60;
  const mm = String(m).padStart(2, '0');
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** Filesystem-safe base name derived from the event title/company. */
export function transcriptFilename(ev: LiveEvent): string {
  const base = (ev.title || ev.company || 'live-event')
    .replace(/[^\w.-]+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_|_$/g, '')
    .slice(0, 80) || 'live-event';
  return `${base}_transcript.docx`;
}

function headerLines(ev: LiveEvent): string[] {
  const lines: string[] = [];
  const co = ev.company ? `${ev.company}${ev.ticker ? ` (${ev.ticker})` : ''}` : null;
  const type = EVENT_TYPE_LABEL[ev.event_type] ?? ev.event_type;
  const when = (ev.starts_at_local || ev.starts_at || '').slice(0, 10); // YYYY-MM-DD
  const meta = [co, type, when || null].filter(Boolean).join('  ·  ');
  if (meta) lines.push(meta);
  return lines;
}

/** Build the transcript Word document (pure — no DOM). */
export function buildTranscriptDoc(data: ArtifactFull): Document {
  const ev = data.event;
  const segs = data.transcript ?? [];
  const title = ev.title || (ev.company ? `${ev.company} — Live event` : 'Live event transcript');

  const children: Paragraph[] = [
    new Paragraph({
      spacing: { after: 60 },
      children: [new TextRun({ text: title, bold: true, size: 32, font: FONT })],
    }),
  ];
  for (const line of headerLines(ev)) {
    children.push(new Paragraph({
      spacing: { after: 20 },
      children: [new TextRun({ text: line, size: 18, color: '666666', font: FONT })],
    }));
  }
  children.push(new Paragraph({
    spacing: { before: 160, after: 120 },
    children: [new TextRun({ text: 'Full transcript', bold: true, size: 24, font: FONT })],
  }));

  if (segs.length === 0) {
    children.push(new Paragraph({
      children: [new TextRun({
        text: 'No final transcript is available for this event yet.',
        italics: true, size: 20, color: '999999', font: FONT,
      })],
    }));
  } else {
    for (const seg of segs) {
      const runs: TextRun[] = [
        new TextRun({ text: `[${msToClock(seg.t0_ms)}] `, bold: true, color: '888888', size: 18, font: FONT }),
      ];
      const spk = (seg.speaker ?? '').trim();
      if (spk) runs.push(new TextRun({ text: `${spk}: `, bold: true, size: 20, font: FONT }));
      runs.push(new TextRun({ text: seg.text ?? '', size: 20, font: FONT }));
      children.push(new Paragraph({ spacing: { after: 80 }, children: runs }));
    }
  }

  children.push(new Paragraph({
    spacing: { before: 220 },
    children: [new TextRun({
      text: `Verbatim transcript · ${segs.length} segment${segs.length === 1 ? '' : 's'} · exported from CI Scientists Live`,
      italics: true, size: 16, color: 'AAAAAA', font: FONT,
    })],
  }));

  return new Document({
    creator: 'CI Scientists Live',
    title: `${title} — transcript`,
    sections: [{ properties: {}, children }],
  });
}

/** Build + trigger a browser download of the transcript .docx. Rejects if the
 *  document can't be packed — the caller surfaces the error. */
export async function exportTranscriptDocx(data: ArtifactFull): Promise<void> {
  const blob = await Packer.toBlob(buildTranscriptDoc(data));
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = transcriptFilename(data.event);
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
