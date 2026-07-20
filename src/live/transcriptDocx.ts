// CI Scientists Live — Word (.docx) exports for the review screen.
//
// Two documents, same house style:
//   * the FULL time-stamped transcript (data.transcript, the final
//     live_transcript_segments), and
//   * the Q&A session on its own — analysts circulate that separately from the
//     hour-long transcript.
// Both are deliberately NOT the MASH-branded services/docxExport.ts (that one renders the
// summary writeup with alert chrome) — the user wants "just the Word file". The
// buildXDoc() functions are pure (unit-testable via Packer.toBuffer); the exportX()
// wrappers add the browser download.
import { Document, Packer, Paragraph, TextRun } from 'docx';
import { EVENT_TYPE_LABEL, type ArtifactFull, type LiveEvent, type QAPair } from './api';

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
function safeBase(ev: LiveEvent): string {
  return (ev.title || ev.company || 'live-event')
    .replace(/[^\w.-]+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_|_$/g, '')
    .slice(0, 80) || 'live-event';
}

export function transcriptFilename(ev: LiveEvent): string {
  return `${safeBase(ev)}_transcript.docx`;
}

export function qaFilename(ev: LiveEvent): string {
  return `${safeBase(ev)}_QA.docx`;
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

/** Build the Q&A-only Word document (pure — no DOM).
 *
 *  `pairs` is passed in rather than read off `data.artifact.qa_pairs` on purpose: the Q&A
 *  tab is editable, so the export must reflect what the analyst is actually looking at,
 *  including edits they have not saved yet. Reading the artifact instead would silently
 *  hand them a Word file that disagrees with their screen.
 */
export function buildQaDoc(data: ArtifactFull, pairs: QAPair[]): Document {
  const ev = data.event;
  const title = ev.title || (ev.company ? `${ev.company} — Live event` : 'Live event');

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
    children: [new TextRun({ text: 'Q&A', bold: true, size: 24, font: FONT })],
  }));

  if (pairs.length === 0) {
    children.push(new Paragraph({
      children: [new TextRun({
        text: 'No Q&A was extracted for this event.',
        italics: true, size: 20, color: '999999', font: FONT,
      })],
    }));
  } else {
    pairs.forEach((q, i) => {
      // Heading: Q1 · [12:34] · Peter Verdult — BNP Paribas
      const head: TextRun[] = [
        new TextRun({ text: `Q${i + 1}`, bold: true, size: 20, color: '3554CC', font: FONT }),
      ];
      if (q.t0_ms > 0) {
        head.push(new TextRun({ text: `  [${msToClock(q.t0_ms)}]`, bold: true, color: '888888', size: 18, font: FONT }));
      }
      const who = [q.asker?.trim(), q.asker_firm?.trim()].filter(Boolean).join(' — ');
      if (who) head.push(new TextRun({ text: `  ${who}`, bold: true, size: 20, font: FONT }));
      children.push(new Paragraph({ spacing: { before: 200, after: 60 }, children: head }));

      children.push(new Paragraph({
        spacing: { after: 80 },
        children: [
          new TextRun({ text: 'Q: ', bold: true, size: 20, font: FONT }),
          new TextRun({ text: q.question ?? '', size: 20, font: FONT }),
        ],
      }));

      const answerer = (q.answerer ?? '').trim();
      children.push(new Paragraph({
        spacing: { after: 60 },
        children: [
          new TextRun({ text: 'A: ', bold: true, size: 20, font: FONT }),
          ...(answerer ? [new TextRun({ text: `${answerer} — `, bold: true, size: 20, font: FONT })] : []),
          new TextRun({ text: q.answer ?? '', size: 20, font: FONT }),
        ],
      }));

      // The sourcing quote is extracted today and surfaced nowhere in any export.
      const quote = (q.verbatim_quote ?? '').trim();
      if (quote) {
        children.push(new Paragraph({
          spacing: { after: 40 },
          indent: { left: 360 },
          children: [new TextRun({ text: `“${quote}”`, italics: true, size: 18, color: '888888', font: FONT })],
        }));
      }
    });
  }

  children.push(new Paragraph({
    spacing: { before: 220 },
    children: [new TextRun({
      text: `Q&A · ${pairs.length} question${pairs.length === 1 ? '' : 's'} · exported from CI Scientists Live`,
      italics: true, size: 16, color: 'AAAAAA', font: FONT,
    })],
  }));

  return new Document({
    creator: 'CI Scientists Live',
    title: `${title} — Q&A`,
    sections: [{ properties: {}, children }],
  });
}

/** Pack a Document and trigger the browser download. Shared by both exports so the
 *  blob/anchor/revoke dance lives in exactly one place. */
async function download(doc: Document, filename: string): Promise<void> {
  const blob = await Packer.toBlob(doc);
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** Build + trigger a browser download of the transcript .docx. Rejects if the
 *  document can't be packed — the caller surfaces the error. */
export async function exportTranscriptDocx(data: ArtifactFull): Promise<void> {
  return download(buildTranscriptDoc(data), transcriptFilename(data.event));
}

/** Build + trigger a browser download of the Q&A-only .docx. */
export async function exportQaDocx(data: ArtifactFull, pairs: QAPair[]): Promise<void> {
  return download(buildQaDoc(data, pairs), qaFilename(data.event));
}
