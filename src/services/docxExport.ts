import {
  Document,
  Packer,
  Paragraph,
  TextRun,
  AlignmentType,
  PageOrientation,
  convertInchesToTwip,
  LevelFormat,
  LineRuleType,
  Table,
  TableRow,
  TableCell,
  WidthType,
  BorderStyle,
  ShadingType,
  VerticalAlign,
  HeightRule,
  ImageRun,
} from "docx";

// ─── MASH CI Alert layout — replicates the reference PDF / Word alert ─────────

const ALERT_BRAND = "MASH CI Alert";

const FONT = "Arial";
const BLACK = "000000";
const WHITE = "FFFFFF";
const BLUE = "1F6FC5";       // editorial highlight + links
const GREY_BAR = "ECECEC";   // section / label bar fill
const TEAL = "1A5F5C";       // masthead banner
const FRAME_OUTER = "808080";// prominent outer frame border
const FRAME_INNER = "C8C8C8";// thin box dividers
const TABLE_BORDER = "D0D0D0";

// Font sizes — docx half-points (1pt = 2).
const SZ = {
  brand: 44,    // 22pt  "MASH CI Alert"
  brandDate: 24,// 12pt
  bar: 22,      // 11pt  bars (Detailed News / headline / section titles)
  body: 21,     // 10.5pt
  refs: 20,     // 10pt
  table: 20,    // 10pt
};

const LINE = { body: 312, refs: 300 };

const MARGIN = { top: 560, bottom: 560, left: 620, right: 620 };

const BULLET_LEFT = 360;
const BULLET_HANG = 250;
const NESTED_LEFT = 680;
const NESTED_HANG = 240;

const ptTwip = (n: number) => Math.round(n * 20);

// Borders: prominent outer frame, thin internal dividers.
const OUTER = { style: BorderStyle.SINGLE, size: 12, color: FRAME_OUTER };
const FB = { style: BorderStyle.SINGLE, size: 6, color: FRAME_INNER };
const NB = { style: BorderStyle.NONE, size: 0, color: "auto" };

// ─── Parsed document model ────────────────────────────────────────────────────

interface InlineSpan {
  text: string;
  bold?: boolean;
  blue?: boolean;
  underline?: boolean;
}

interface TableData {
  header: string[];
  rows: string[][];
}

interface SectionItem {
  type: "subheader" | "bullet" | "nested" | "text" | "table";
  spans: InlineSpan[];
  table?: TableData;
}

interface ParsedSection {
  title: string; // "" = untitled section
  items: SectionItem[];
}

interface ParsedDoc {
  headline: string;
  sections: ParsedSection[];
}

// ─── Inline parser — produces bold / blue / link spans ────────────────────────
// Recognised inline syntax:
//   **bold**            → bold
//   ==highlight==       → blue   (manual editorial highlight)
//   [text](url)         → blue + underline (link styling, like the alert)

function cleanPlain(s: string): string {
  return s
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\*\*/g, "")
    .replace(/==/g, "")
    .replace(/(^|[^*])\*([^*\s][^*]*?)\*/g, "$1$2")
    .replace(/~~/g, "")
    .replace(/`/g, "")
    .replace(/[ \t]+/g, " ");
}

function parseInline(raw: string): InlineSpan[] {
  const spans: InlineSpan[] = [];
  let s = raw;
  const pattern =
    /(\[([^\]]+)\]\(([^)]*)\))|(==([^=]+)==)|(\*\*([^*]+)\*\*)/;

  let m: RegExpExecArray | null;
  while ((m = pattern.exec(s)) !== null) {
    if (m.index > 0) {
      const plain = cleanPlain(s.slice(0, m.index));
      if (plain) spans.push({ text: plain });
    }
    if (m[1] !== undefined) {
      spans.push({ text: cleanPlain(m[2]), blue: true, underline: true });
    } else if (m[4] !== undefined) {
      spans.push({ text: cleanPlain(m[5]), blue: true });
    } else if (m[6] !== undefined) {
      spans.push({ text: cleanPlain(m[7]), bold: true });
    }
    s = s.slice(m.index + m[0].length);
  }
  if (s) {
    const plain = cleanPlain(s);
    if (plain) spans.push({ text: plain });
  }

  const cleaned = spans.filter((sp) => sp.text.length > 0);
  if (cleaned.length) {
    cleaned[0].text = cleaned[0].text.replace(/^\s+/, "");
    cleaned[cleaned.length - 1].text = cleaned[cleaned.length - 1].text.replace(/\s+$/, "");
  }
  return cleaned.filter((sp) => sp.text.length > 0);
}

function spansToPlain(spans: InlineSpan[]): string {
  return spans.map((s) => s.text).join("");
}

function stripInline(s: string): string {
  return spansToPlain(parseInline(s)).trim();
}

// ─── Table helpers ────────────────────────────────────────────────────────────

function splitTableRow(line: string): string[] {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split("|").map((c) => stripInline(c.trim()));
}

function isTableSeparator(line: string): boolean {
  const cells = splitTableRow(line);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c.replace(/\s/g, "")));
}

function isTableRow(line: string): boolean {
  return /^\|/.test(line.trim());
}

function buildTableItem(lines: string[]): SectionItem | null {
  const rows = lines.map((l) => l.trim()).filter(Boolean);
  if (rows.length < 2) return null;

  const sepIdx = rows.findIndex(isTableSeparator);
  let header: string[];
  let bodyRows: string[][];

  if (sepIdx > 0) {
    header = splitTableRow(rows[sepIdx - 1]);
    bodyRows = rows.filter((_, i) => i !== sepIdx && i !== sepIdx - 1).map(splitTableRow);
  } else {
    header = splitTableRow(rows[0]);
    bodyRows = rows.slice(1).filter((l) => !isTableSeparator(l)).map(splitTableRow);
  }

  if (header.length === 0) return null;
  return { type: "table", spans: [], table: { header, rows: bodyRows } };
}

// ─── Generic markdown parser — never drops content ────────────────────────────

export function parseMarkdown(markdown: string): ParsedDoc {
  const result: ParsedDoc = { headline: "", sections: [] };
  const lines = (markdown ?? "").replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n");

  let idx = 0;
  while (idx < lines.length && !lines[idx].trim()) idx++;

  if (idx < lines.length) {
    const first = lines[idx].trim();
    const isBullet = /^[-*+]\s/.test(first) || /^\d+[.)]\s/.test(first);
    const isMultiHeader = /^#{2,}\s/.test(first);
    if (!isBullet && !isMultiHeader && !isTableRow(first)) {
      result.headline = stripInline(first.replace(/^#\s+/, "")).replace(/:$/, "");
      idx++;
    }
  }

  let current: ParsedSection = { title: "", items: [] };
  const sections: ParsedSection[] = [];
  const pushCurrent = () => {
    if (current.title || current.items.length) sections.push(current);
  };

  let tableBuf: string[] = [];
  const flushTable = () => {
    if (!tableBuf.length) return;
    const item = buildTableItem(tableBuf);
    if (item) {
      current.items.push(item);
    } else {
      for (const l of tableBuf) {
        const spans = parseInline(l);
        if (spans.length) current.items.push({ type: "text", spans });
      }
    }
    tableBuf = [];
  };

  for (let i = idx; i < lines.length; i++) {
    const line = lines[i];
    const t = line.trim();

    if (isTableRow(line)) {
      tableBuf.push(t);
      continue;
    }
    if (tableBuf.length) flushTable();

    if (!t) continue;

    if (/^#{1,2}\s+/.test(t)) {
      pushCurrent();
      current = {
        title: stripInline(t.replace(/^#{1,2}\s+/, "")).replace(/:$/, ""),
        items: [],
      };
      continue;
    }

    if (/^#{3,}\s+/.test(t)) {
      const spans = parseInline(t.replace(/^#+\s+/, "").replace(/:$/, ""));
      if (spans.length) current.items.push({ type: "subheader", spans });
      continue;
    }

    if (/^\*\*[^*]+\*\*:?\s*$/.test(t)) {
      const spans = parseInline(t.replace(/:$/, ""));
      if (spans.length) current.items.push({ type: "subheader", spans });
      continue;
    }

    if (/^(\s{2,}|\t+)[-*+]\s+/.test(line)) {
      const spans = parseInline(line.trim().replace(/^[-*+]\s+/, ""));
      if (spans.length) current.items.push({ type: "nested", spans });
      continue;
    }

    if (/^[-*+]\s+/.test(t)) {
      const spans = parseInline(t.replace(/^[-*+]\s+/, ""));
      if (spans.length) current.items.push({ type: "bullet", spans });
      continue;
    }

    if (/^\d+[.)]\s+/.test(t)) {
      const spans = parseInline(t.replace(/^\d+[.)]\s+/, ""));
      if (spans.length) current.items.push({ type: "bullet", spans });
      continue;
    }

    const spans = parseInline(t);
    if (spans.length) current.items.push({ type: "text", spans });
  }

  if (tableBuf.length) flushTable();
  pushCurrent();

  result.sections = sections;
  return result;
}

// ─── Date formatting ("5th May 2026") ─────────────────────────────────────────

function ordinal(n: number): string {
  const v = n % 100;
  if (v >= 11 && v <= 13) return "th";
  return ["th", "st", "nd", "rd"][n % 10] || "th";
}

function alertDate(d = new Date()): string {
  const day = d.getDate();
  const month = d.toLocaleDateString("en-GB", { month: "long" });
  return `${day}${ordinal(day)} ${month} ${d.getFullYear()}`;
}

// ─── Masthead banner image ────────────────────────────────────────────────────
// Drop the masthead (logo + "MASH CI Alert" + liver graphic, WITHOUT a date)
// into  assets/banner.png  (or .jpg). It is embedded automatically; today's
// date is rendered on a teal strip directly beneath it. If no file is present
// the export falls back to a plain code-drawn teal banner.

interface BannerAsset {
  data: Uint8Array;
  dataUri: string;
  type: "png" | "jpg";
  width: number;
  height: number;
}

// Content width in px (A4 width − page margins), at 96 dpi (15 twips / px).
const CONTENT_PX = Math.round((11906 - MARGIN.left - MARGIN.right) / 15);

const bannerModules = import.meta.glob(
  "../../assets/banner.{png,jpg,jpeg,PNG,JPG,JPEG}",
  { eager: true, query: "?url", import: "default" }
) as Record<string, string>;

let bannerCache: Promise<BannerAsset | null> | null = null;

async function loadBannerAsset(): Promise<BannerAsset | null> {
  if (bannerCache) return bannerCache;
  bannerCache = (async () => {
    const keys = Object.keys(bannerModules);
    if (!keys.length) return null;
    try {
      const url = bannerModules[keys[0]];
      const ext = keys[0].split(".").pop()!.toLowerCase();
      const blob = await (await fetch(url)).blob();
      const data = new Uint8Array(await blob.arrayBuffer());
      const dataUri = await new Promise<string>((res, rej) => {
        const fr = new FileReader();
        fr.onload = () => res(fr.result as string);
        fr.onerror = () => rej(new Error("read failed"));
        fr.readAsDataURL(blob);
      });
      const dims = await new Promise<{ w: number; h: number }>((res, rej) => {
        const img = new Image();
        img.onload = () => res({ w: img.naturalWidth, h: img.naturalHeight });
        img.onerror = () => rej(new Error("decode failed"));
        img.src = dataUri;
      });
      const ratio = dims.w > 0 ? dims.h / dims.w : 0.2;
      return {
        data,
        dataUri,
        type: ext === "png" ? "png" : "jpg",
        width: CONTENT_PX,
        height: Math.round(CONTENT_PX * ratio),
      };
    } catch {
      return null;
    }
  })();
  return bannerCache;
}

// ─── Plain-text renderer (clipboard + email body) ─────────────────────────────

export function markdownToPlainText(markdown: string): string {
  const doc = parseMarkdown(markdown);
  const out: string[] = [];

  if (doc.headline) {
    out.push(doc.headline);
    out.push("");
  }

  for (const section of doc.sections) {
    if (section.title) {
      out.push(section.title.toUpperCase());
      out.push("");
    }
    for (const item of section.items) {
      const text = spansToPlain(item.spans);
      if (item.type === "subheader") {
        out.push(text);
      } else if (item.type === "nested") {
        out.push(`    ◦ ${text}`);
      } else if (item.type === "bullet") {
        out.push(`• ${text}`);
      } else if (item.type === "text") {
        out.push(text);
      } else if (item.type === "table" && item.table) {
        const { header, rows } = item.table;
        out.push(header.join("  |  "));
        out.push(header.map(() => "---").join("  |  "));
        for (const r of rows) out.push(r.join("  |  "));
      }
    }
    out.push("");
  }

  return out.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

// ─── HTML renderer (Print) — table-based frame, page-breaks cleanly ───────────

function esc(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function spansHtml(spans: InlineSpan[], forceBold = false): string {
  return spans
    .map((sp) => {
      let t = esc(sp.text);
      if (forceBold || sp.bold) t = `<strong>${t}</strong>`;
      const css: string[] = [];
      if (sp.blue) css.push(`color:#${BLUE}`);
      if (sp.underline) css.push("text-decoration:underline");
      if (css.length) t = `<span style="${css.join(";")}">${t}</span>`;
      return t;
    })
    .join("");
}

function itemHtml(item: SectionItem): string {
  if (item.type === "subheader") {
    return `<div class="subheader">${spansHtml(item.spans, true)}</div>`;
  }
  if (item.type === "text") {
    return `<div class="text">${spansHtml(item.spans)}</div>`;
  }
  if (item.type === "nested") {
    return `<div class="item nested"><span class="marker">&#9702;</span><span>${spansHtml(item.spans)}</span></div>`;
  }
  if (item.type === "bullet") {
    return `<div class="item"><span class="marker">&#8226;</span><span>${spansHtml(item.spans)}</span></div>`;
  }
  if (item.type === "table" && item.table) {
    let h = `<table class="md"><thead><tr>`;
    for (const c of item.table.header) h += `<th>${esc(c)}</th>`;
    h += `</tr></thead><tbody>`;
    for (const row of item.table.rows) {
      h += `<tr>`;
      for (const cell of row) h += `<td>${esc(cell)}</td>`;
      h += `</tr>`;
    }
    return h + `</tbody></table>`;
  }
  return "";
}

export async function renderReportHtml(markdown: string, typeLabel: string, brand: string = ALERT_BRAND,): Promise<string> {
  const doc = parseMarkdown(markdown);
  const banner = await loadBannerAsset();

  const rows: string[] = [];
  rows.push(`<tr><td class="bar">Detailed News</td></tr>`);
  rows.push(`<tr><td class="spacer"></td></tr>`);
  if (doc.headline) {
    rows.push(`<tr><td class="headline">${esc(doc.headline)}</td></tr>`);
  }

  for (const section of doc.sections) {
    rows.push(`<tr><td class="spacer"></td></tr>`);
    if (section.title) {
      rows.push(`<tr><td class="bar">${esc(section.title)}</td></tr>`);
    }
    const isRef = section.title.toLowerCase().includes("reference");
    const inner = section.items.map(itemHtml).join("");
    rows.push(`<tr><td class="content${isRef ? " refs" : ""}">${inner}</td></tr>`);
  }

  return `<!DOCTYPE html><html><head><meta charset="UTF-8">
<title>${esc(brand)} &mdash; ${esc(typeLabel)}</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  @page { size: A4 portrait; margin: 28pt 31pt; }
  html, body { background: #FFFFFF; }
  body {
    font-family: Arial, Helvetica, sans-serif;
    font-size: 10.5pt; line-height: 1.3; color: #000000;
    orphans: 3; widows: 3;
  }
  .banner { background: #${TEAL}; color: #FFFFFF; padding: 13pt 16pt; }
  .banner .brand { font-size: 22pt; font-weight: bold; letter-spacing: .2pt; }
  .banner .date  { font-size: 12pt; font-style: italic; margin-top: 3pt; }
  .banner-img img { display: block; width: 100%; }
  .banner-strip {
    background: #${TEAL}; color: #FFFFFF; font-style: italic; font-size: 12pt;
    padding: 5pt 16pt 7pt;
  }

  table.frame {
    border-collapse: collapse; width: 100%;
    margin-top: 9pt; border: 1.5pt solid #${FRAME_OUTER};
  }
  table.frame td { vertical-align: top; }
  td.bar {
    background: #${GREY_BAR}; font-weight: bold; font-size: 11pt;
    padding: 5pt 9pt;
    border-top: .75pt solid #${FRAME_INNER}; border-bottom: .75pt solid #${FRAME_INNER};
  }
  td.headline {
    background: #000000; color: #FFFFFF; font-weight: bold; font-size: 11pt;
    line-height: 1.25; padding: 7pt 9pt;
    border-top: .75pt solid #${FRAME_INNER}; border-bottom: .75pt solid #${FRAME_INNER};
  }
  td.content {
    padding: 7pt 10pt 9pt;
    border-bottom: .75pt solid #${FRAME_INNER};
  }
  td.spacer { height: 7pt; padding: 0; border: 0; font-size: 1pt; }

  .text { margin-bottom: 5pt; }
  .subheader { font-weight: bold; font-size: 10.5pt; margin: 7pt 0 3pt; page-break-after: avoid; }
  .item {
    display: flex; gap: 7pt; margin-bottom: 4pt;
    padding-left: 16pt; page-break-inside: avoid;
  }
  .item.nested { padding-left: 32pt; gap: 6pt; }
  .item .marker { flex: 0 0 auto; }
  .refs .text, .refs .item { font-size: 10pt; }
  table.md {
    border-collapse: collapse; width: 100%; margin: 6pt 0;
    page-break-inside: avoid;
  }
  table.md th {
    background: #000000; color: #FFFFFF; font-size: 10pt; font-weight: bold;
    text-align: left; padding: 5pt 6pt; border: 1px solid #${TABLE_BORDER};
  }
  table.md td {
    font-size: 10pt; padding: 5pt 6pt; border: 1px solid #${TABLE_BORDER};
    vertical-align: top;
  }
</style></head><body>
  ${
    banner
      ? `<div class="banner-img"><img src="${banner.dataUri}" alt=""></div>
  <div class="banner-strip">${esc(alertDate())}</div>`
      : `<div class="banner">
    <div class="brand">${esc(brand)}</div>
    <div class="date">${esc(alertDate())}</div>
  </div>`
  }
  <table class="frame">${rows.join("")}</table>
</body></html>`;
}

// ─── DOCX helpers ─────────────────────────────────────────────────────────────

function plainRun(text: string, opts: { bold?: boolean; size?: number; color?: string; italics?: boolean } = {}): TextRun {
  return new TextRun({
    text,
    bold: opts.bold ?? false,
    italics: opts.italics ?? false,
    size: opts.size ?? SZ.body,
    color: opts.color ?? BLACK,
    font: FONT,
  });
}

function spanRuns(spans: InlineSpan[], size: number, forceBold = false): TextRun[] {
  return spans.map(
    (sp) =>
      new TextRun({
        text: sp.text,
        bold: forceBold || sp.bold || false,
        color: sp.blue ? BLUE : BLACK,
        underline: sp.underline ? {} : undefined,
        size,
        font: FONT,
      })
  );
}

function buildMdTable(data: TableData): Table {
  const cellBorder = { style: BorderStyle.SINGLE, size: 6, color: TABLE_BORDER };
  const borders = { top: cellBorder, bottom: cellBorder, left: cellBorder, right: cellBorder };
  const margins = { top: 90, bottom: 90, left: 110, right: 110 };

  const headerRow = new TableRow({
    tableHeader: true,
    children: data.header.map(
      (h) =>
        new TableCell({
          borders,
          margins,
          shading: { type: ShadingType.CLEAR, color: "auto", fill: BLACK },
          children: [new Paragraph({ children: [plainRun(h, { bold: true, size: SZ.table, color: WHITE })] })],
        })
    ),
  });

  const bodyRows = data.rows.map(
    (row) =>
      new TableRow({
        children: data.header.map(
          (_, c) =>
            new TableCell({
              borders,
              margins,
              children: [new Paragraph({ children: [plainRun(row[c] ?? "", { size: SZ.table })] })],
            })
        ),
      })
  );

  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    rows: [headerRow, ...bodyRows],
  });
}

function itemNodes(item: SectionItem, isRef: boolean): (Paragraph | Table)[] {
  const sz = isRef ? SZ.refs : SZ.body;
  const line = isRef ? LINE.refs : LINE.body;

  if (item.type === "subheader") {
    return [
      new Paragraph({
        spacing: { before: ptTwip(7), after: ptTwip(3), line, lineRule: LineRuleType.AUTO },
        keepNext: true,
        children: spanRuns(item.spans, SZ.body, true),
      }),
    ];
  }

  if (item.type === "text") {
    return [
      new Paragraph({
        spacing: { after: ptTwip(5), line, lineRule: LineRuleType.AUTO },
        children: spanRuns(item.spans, sz),
      }),
    ];
  }

  if (item.type === "nested") {
    return [
      new Paragraph({
        numbering: { reference: "ci-bullets", level: 1 },
        spacing: { after: ptTwip(3), line, lineRule: LineRuleType.AUTO },
        children: spanRuns(item.spans, sz),
      }),
    ];
  }

  if (item.type === "table" && item.table) {
    return [buildMdTable(item.table)];
  }

  // bullet
  if (isRef) {
    return [
      new Paragraph({
        spacing: { after: ptTwip(3), line, lineRule: LineRuleType.AUTO },
        indent: { left: BULLET_LEFT },
        children: spanRuns(item.spans, sz),
      }),
    ];
  }

  return [
    new Paragraph({
      numbering: { reference: "ci-bullets", level: 0 },
      spacing: { after: ptTwip(4), line, lineRule: LineRuleType.AUTO },
      children: spanRuns(item.spans, sz),
    }),
  ];
}

// ─── Frame rows ───────────────────────────────────────────────────────────────

function barRow(text: string, kind: "label" | "headline"): TableRow {
  const isHeadline = kind === "headline";
  return new TableRow({
    cantSplit: true,
    children: [
      new TableCell({
        verticalAlign: VerticalAlign.CENTER,
        borders: { top: FB, bottom: FB, left: NB, right: NB },
        margins: isHeadline
          ? { top: 110, bottom: 110, left: 150, right: 150 }
          : { top: 80, bottom: 80, left: 150, right: 150 },
        shading: { type: ShadingType.CLEAR, color: "auto", fill: isHeadline ? BLACK : GREY_BAR },
        children: [
          new Paragraph({
            spacing: { line: LINE.body, lineRule: LineRuleType.AUTO },
            children: [plainRun(text, { bold: true, size: SZ.bar, color: isHeadline ? WHITE : BLACK })],
          }),
        ],
      }),
    ],
  });
}

function contentRow(nodes: (Paragraph | Table)[]): TableRow {
  return new TableRow({
    children: [
      new TableCell({
        borders: { top: FB, bottom: FB, left: NB, right: NB },
        margins: { top: 110, bottom: 130, left: 150, right: 170 },
        children: nodes.length ? nodes : [new Paragraph({ children: [] })],
      }),
    ],
  });
}

function spacerRow(): TableRow {
  return new TableRow({
    height: { value: 130, rule: HeightRule.EXACT },
    children: [
      new TableCell({
        borders: { top: NB, bottom: NB, left: NB, right: NB },
        margins: { top: 0, bottom: 0, left: 0, right: 0 },
        children: [new Paragraph({ spacing: { before: 0, after: 0 }, children: [] })],
      }),
    ],
  });
}

// ─── Masthead banner (image if provided, else code-drawn teal block) ─────────

async function buildBannerTable(brand: string = ALERT_BRAND): Promise<Table> {
  const asset = await loadBannerAsset();
  const cellChildren: Paragraph[] = [];

  if (asset) {
    cellChildren.push(
      new Paragraph({
        spacing: { before: 0, after: 0 },
        children: [
          new ImageRun({
            data: asset.data,
            type: asset.type,
            transformation: { width: asset.width, height: asset.height },
          }),
        ],
      })
    );
    cellChildren.push(
      new Paragraph({
        shading: { type: ShadingType.CLEAR, color: "auto", fill: TEAL },
        spacing: { before: 0, after: 0, line: LINE.body, lineRule: LineRuleType.AUTO },
        indent: { left: 170 },
        children: [plainRun(alertDate(), { italics: true, size: SZ.brandDate, color: WHITE })],
      })
    );
  } else {
    cellChildren.push(
      new Paragraph({
        spacing: { after: 40, line: LINE.body, lineRule: LineRuleType.AUTO },
        children: [plainRun(brand, { bold: true, size: SZ.brand, color: WHITE })],
      })
    );
    cellChildren.push(
      new Paragraph({
        spacing: { line: LINE.body, lineRule: LineRuleType.AUTO },
        children: [plainRun(alertDate(), { italics: true, size: SZ.brandDate, color: WHITE })],
      })
    );
  }

  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    borders: {
      top: NB, bottom: NB, left: NB, right: NB,
      insideHorizontal: NB, insideVertical: NB,
    },
    rows: [
      new TableRow({
        cantSplit: true,
        children: [
          new TableCell({
            shading: { type: ShadingType.CLEAR, color: "auto", fill: TEAL },
            margins: asset
              ? { top: 0, bottom: 90, left: 0, right: 0 }
              : { top: 200, bottom: 200, left: 220, right: 220 },
            children: cellChildren,
          }),
        ],
      }),
    ],
  });
}

// ─── DOCX document builder ────────────────────────────────────────────────────

async function buildDocxBlob(doc: ParsedDoc, brand: string = ALERT_BRAND): Promise<Blob> {
  const banner = await buildBannerTable(brand);

  const frameRows: TableRow[] = [];
  frameRows.push(barRow("Detailed News", "label"));
  frameRows.push(spacerRow());
  if (doc.headline) {
    frameRows.push(barRow(doc.headline, "headline"));
  }

  for (const section of doc.sections) {
    frameRows.push(spacerRow());
    if (section.title) frameRows.push(barRow(section.title, "label"));
    const isRef = section.title.toLowerCase().includes("reference");
    const nodes: (Paragraph | Table)[] = [];
    for (const item of section.items) {
      for (const n of itemNodes(item, isRef)) nodes.push(n);
    }
    frameRows.push(contentRow(nodes));
  }

  const frame = new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    borders: {
      top: OUTER, bottom: OUTER, left: OUTER, right: OUTER,
      insideHorizontal: NB, insideVertical: NB,
    },
    rows: frameRows,
  });

  const document = new Document({
    numbering: {
      config: [
        {
          reference: "ci-bullets",
          levels: [
            {
              level: 0,
              format: LevelFormat.BULLET,
              text: "•",
              alignment: AlignmentType.LEFT,
              style: { paragraph: { indent: { left: BULLET_LEFT, hanging: BULLET_HANG } } },
            },
            {
              level: 1,
              format: LevelFormat.BULLET,
              text: "◦",
              alignment: AlignmentType.LEFT,
              style: { paragraph: { indent: { left: NESTED_LEFT, hanging: NESTED_HANG } } },
            },
          ],
        },
      ],
    },
    sections: [
      {
        properties: {
          page: {
            size: {
              width: convertInchesToTwip(8.27),
              height: convertInchesToTwip(11.69),
              orientation: PageOrientation.PORTRAIT,
            },
            margin: MARGIN,
          },
        },
        children: [
          banner,
          new Paragraph({ spacing: { before: 0, after: 0, line: 180, lineRule: LineRuleType.EXACT }, children: [] }),
          frame,
        ],
      },
    ],
  });

  return Packer.toBlob(document);
}

// ─── Public API ───────────────────────────────────────────────────────────────

export async function exportToDocx(markdown: string, typeLabel: string, brand: string = ALERT_BRAND,): Promise<void> {
  const doc = parseMarkdown(markdown);
  const blob = await buildDocxBlob(doc, brand);
  const date = new Date().toISOString().slice(0, 10);
  const filename = `CI_Alert_${typeLabel.replace(/\s+/g, "_")}_${date}.docx`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
