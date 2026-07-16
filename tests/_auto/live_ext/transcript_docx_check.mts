// Gate: the Live-Events "Download transcript .docx" produces a valid Word file
// that contains the FULL verbatim transcript (text + speakers + call-clock
// timestamps). Renders buildTranscriptDoc() to a real .docx buffer, unzips it,
// and inspects word/document.xml. Run: npx tsx tests/_auto/live_ext/transcript_docx_check.mts
import { Packer } from 'docx';
import JSZip from 'jszip';
import { buildTranscriptDoc, msToClock, transcriptFilename } from '../../../src/live/transcriptDocx';

const data: any = {
  event: {
    id: 'ev-1', title: 'AstraZeneca Q2 2026 Earnings Call',
    company: 'AstraZeneca', ticker: 'AZN', event_type: 'earnings_call',
    starts_at: '2026-07-16T12:00:00Z', starts_at_local: '2026-07-16T17:30:00',
    timezone: 'Europe/London', duration_min: 60,
  },
  artifact: { version: 1, status: 'final' },
  versions: [],
  transcript: [
    { idx: 0, t0_ms: 0, t1_ms: 5000, text: 'Good morning and welcome to the call.', speaker: 'Operator', section: null },
    { idx: 1, t0_ms: 74000, t1_ms: 80000, text: 'Total revenue grew fourteen percent to twelve point five billion dollars.', speaker: 'CFO', section: null },
    { idx: 2, t0_ms: 3725000, t1_ms: 3730000, text: 'Datopotamab deruxtecan is progressing well in DESTINY-Breast09.', speaker: 'CEO', section: null },
    { idx: 3, t0_ms: 3800000, t1_ms: 3805000, text: 'A line with an ampersand & angle < brackets > to test XML escaping.', speaker: null, section: null },
  ],
  slides: [],
};

const fails: string[] = [];
const check = (name: string, cond: boolean) => { console.log(`[${cond ? 'PASS' : 'FAIL'}] ${name}`); if (!cond) fails.push(name); };

// unit checks on the helpers
check('msToClock <1h → MM:SS (74000 → 01:14)', msToClock(74000) === '01:14');
check('msToClock >1h → H:MM:SS (3725000 → 1:02:05)', msToClock(3725000) === '1:02:05');
check('msToClock guards negatives (→ 00:00)', msToClock(-5) === '00:00');
check('filename is sanitized + _transcript.docx', transcriptFilename(data.event) === 'AstraZeneca_Q2_2026_Earnings_Call_transcript.docx');

// render → real .docx → unzip → inspect document.xml
const buf = await Packer.toBuffer(buildTranscriptDoc(data));
check('Packer produced non-trivial bytes', buf.length > 1500);
const zip = await JSZip.loadAsync(buf);
const docXmlFile = zip.file('word/document.xml');
check('.docx is a valid OOXML zip (word/document.xml present)', !!docXmlFile);
const xml = docXmlFile ? await docXmlFile.async('string') : '';

check('title present', xml.includes('AstraZeneca Q2 2026 Earnings Call'));
check('company + ticker header present', xml.includes('AstraZeneca (AZN)'));
check('date header present (starts_at_local)', xml.includes('2026-07-16'));
check('"Full transcript" heading present', xml.includes('Full transcript'));
check('segment 1 verbatim text present', xml.includes('Good morning and welcome to the call.'));
check('segment 2 verbatim text present', xml.includes('Total revenue grew fourteen percent to twelve point five billion dollars.'));
check('segment 3 verbatim text present (tricky asset)', xml.includes('Datopotamab deruxtecan is progressing well in DESTINY-Breast09.'));
check('speaker labels present (Operator/CFO/CEO)', xml.includes('Operator:') && xml.includes('CFO:') && xml.includes('CEO:'));
check('MM:SS timestamp rendered ([01:14])', xml.includes('01:14'));
check('H:MM:SS timestamp rendered ([1:02:05])', xml.includes('1:02:05'));
check('XML escaping of & < > (segment 4)', xml.includes('ampersand &amp; angle &lt; brackets &gt;'));
check('null-speaker segment still rendered (no "null:")', xml.includes('to test XML escaping.') && !xml.includes('null:'));
check('segment-count footer present (4 segments)', xml.includes('4 segments'));

// empty-transcript path must not throw + produce a graceful note
const empty = await Packer.toBuffer(buildTranscriptDoc({ ...data, transcript: [] }));
const exml = await (await JSZip.loadAsync(empty)).file('word/document.xml')!.async('string');
check('empty transcript → graceful note, no crash', exml.includes('No final transcript is available'));

console.log('');
if (fails.length) { console.log(`RESULT: ${fails.length} FAILED → ${JSON.stringify(fails)}`); process.exit(1); }
console.log('RESULT: ALL TRANSCRIPT-DOCX CHECKS PASSED');
