import { SummaryTemplate, HumanizationTemplate, WritingExample } from "../types";

const rawFiles = import.meta.glob("../../TEMPLATES/*.md", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

function parseTemplate(content: string): SummaryTemplate | null {
  // Require YAML frontmatter block
  const fmMatch = content.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  if (!fmMatch) return null;

  const frontmatter = fmMatch[1];
  const body = fmMatch[2];

  const id = (frontmatter.match(/^id:\s*(.+)$/m) ?? [])[1]?.trim();
  const label = (frontmatter.match(/^label:\s*(.+)$/m) ?? [])[1]?.trim();
  const orderStr = (frontmatter.match(/^order:\s*(\d+)$/m) ?? [])[1];
  const order = orderStr ? parseInt(orderStr, 10) : 999;

  if (!id || !label) return null;

  const hasStructureSection = /^##\s+Structure/m.test(body);
  const hasPromptGuideSection = /^##\s+Prompt Guide/m.test(body);

  let structure = "";
  let promptGuide: string | undefined;

  if (hasStructureSection) {
    const m = body.match(/##\s+Structure\r?\n([\s\S]*?)(?=\r?\n##\s|\s*$)/);
    structure = m ? m[1].trimEnd() : "";
  }

  if (hasPromptGuideSection) {
    const m = body.match(/##\s+Prompt Guide\r?\n([\s\S]*?)(?=\r?\n##\s|\s*$)/);
    promptGuide = m ? m[1].trimEnd() : undefined;
  }

  // No section markers — entire body is a full system-level prompt (replaces SYSTEM_INSTRUCTIONS)
  if (!hasStructureSection && !hasPromptGuideSection) {
    promptGuide = body.trim();
    structure = `- ${label}`;
  }

  const promptMode: 'system' | undefined =
    !hasStructureSection && !hasPromptGuideSection ? 'system' : undefined;

  return {
    id,
    label,
    structure,
    promptGuide,
    promptMode,
    isDefault: true,
    _order: order,
  } as SummaryTemplate & { _order: number };
}

export const fileTemplates: SummaryTemplate[] = Object.values(rawFiles)
  .map(parseTemplate)
  .filter((t): t is SummaryTemplate & { _order: number } => t !== null)
  .sort((a, b) => (a as any)._order - (b as any)._order)
  .map(({ _order, ...t }: any) => t);

// ── Humanization templates ────────────────────────────────────────────────────

const rawHumanizationFiles = import.meta.glob("../../TEMPLATES/humanization/*.md", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

function parseHumanizationTemplate(content: string): (HumanizationTemplate & { _order: number }) | null {
  const fmMatch = content.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  if (!fmMatch) return null;

  const fm = fmMatch[1];
  const body = fmMatch[2];

  const id = (fm.match(/^id:\s*(.+)$/m) ?? [])[1]?.trim();
  const label = (fm.match(/^label:\s*(.+)$/m) ?? [])[1]?.trim();
  if (!id || !label) return null;

  const orderStr = (fm.match(/^order:\s*(\d+)$/m) ?? [])[1];
  const order = orderStr ? parseInt(orderStr, 10) : 999;

  const tone = (fm.match(/^tone:\s*(.+)$/m) ?? [])[1]?.trim() ?? '';
  const sentenceStyle = (fm.match(/^sentenceStyle:\s*(.+)$/m) ?? [])[1]?.trim() ?? '';
  const transitionStyle = (fm.match(/^transitionStyle:\s*(.+)$/m) ?? [])[1]?.trim() ?? '';
  const paragraphLength = ((fm.match(/^paragraphLength:\s*(.+)$/m) ?? [])[1]?.trim() ?? 'short') as HumanizationTemplate['paragraphLength'];
  const formalityLevel = ((fm.match(/^formalityLevel:\s*(.+)$/m) ?? [])[1]?.trim() ?? 'semi-formal') as HumanizationTemplate['formalityLevel'];
  const preferredVocabulary = (fm.match(/^preferredVocabulary:\s*(.+)$/m) ?? [])[1]?.trim() ?? '';
  const avoidedVocabulary = (fm.match(/^avoidedVocabulary:\s*(.+)$/m) ?? [])[1]?.trim() ?? '';

  // Parse ## Examples section — split blocks on \n---\n
  const examplesMatch = body.match(/^##\s+Examples\r?\n([\s\S]*)$/m);
  const writingExamples: WritingExample[] = [];
  if (examplesMatch) {
    const blocks = examplesMatch[1].split(/\r?\n---\r?\n/);
    let idx = 0;
    for (const block of blocks) {
      const trimmed = block.trim();
      if (trimmed && !trimmed.startsWith('[Add your')) {
        writingExamples.push({ id: `${id}-ex-${idx++}`, content: trimmed, sourceLabel: 'Template file' });
      }
    }
  }

  return { id, label, tone, sentenceStyle, transitionStyle, paragraphLength, formalityLevel, preferredVocabulary, avoidedVocabulary, writingExamples, isDefault: true, _order: order };
}

export const fileHumanizationTemplates: HumanizationTemplate[] = Object.values(rawHumanizationFiles)
  .map(parseHumanizationTemplate)
  .filter((t): t is HumanizationTemplate & { _order: number } => t !== null)
  .sort((a, b) => (a as any)._order - (b as any)._order)
  .map(({ _order, ...t }: any) => t);
