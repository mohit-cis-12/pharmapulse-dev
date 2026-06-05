export interface CompanyDoc {
  companyName: string;
  shortName: string;
  drugNames: string[];
  fullContent: string;
}

const rawFiles = import.meta.glob('../../DOCS/files/*.md', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;

const PHARMA_SUFFIXES = [
  'Pharmaceuticals', 'Therapeutics', 'Biosciences', 'Bioscience',
  'Biologics', 'Pharma', 'Laboratories', 'Research', 'Sciences', 'Health',
];

function buildNames(filePath: string): { companyName: string; shortName: string } {
  const filename = (filePath.split('/').pop() || '').replace('.md', '');
  const companyName = filename.replace(/_/g, ' ');
  let shortName = companyName;
  for (const suffix of PHARMA_SUFFIXES) {
    if (shortName.endsWith(suffix)) {
      shortName = shortName.slice(0, -suffix.length).trim();
      break;
    }
  }
  return { companyName, shortName };
}

// Matches lines like: **Rezdiffra (resmetirom)** — ... or 1. **GSK4532990** — ...
function parseDrugNames(content: string): string[] {
  const names: string[] = [];
  const regex = /\*\*([^*]{1,60})\*\*\s*[—\-]/g;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(content)) !== null) {
    const raw = match[1].trim();
    const parenMatch = raw.match(/^(.+?)\s*\((.+?)\)$/);
    if (parenMatch) {
      names.push(parenMatch[1].trim());
      names.push(parenMatch[2].trim());
    } else {
      names.push(raw);
    }
  }
  return [...new Set(names)];
}

export const companyDocs: CompanyDoc[] = Object.entries(rawFiles)
  .filter(([path]) => !(path.split('/').pop() || '').toLowerCase().startsWith('readme'))
  .map(([path, content]) => {
    const { companyName, shortName } = buildNames(path);
    const drugNames = parseDrugNames(content);
    return { companyName, shortName, drugNames, fullContent: content };
  })
  .sort((a, b) => a.companyName.localeCompare(b.companyName));

export interface MatchedBackground {
  companyName: string;
  matchType: 'company-library' | 'manual-profile';
  contentPreview: string;
  fullContent: string;
  backgroundId?: string;
}

export function findMatchingDocWithOverride(
  newsText: string,
  overridesMap: Record<string, string>
): CompanyDoc | undefined {
  const match = findMatchingDoc(newsText);
  if (!match) return undefined;
  const override = overridesMap[match.companyName];
  return override ? { ...match, fullContent: override } : match;
}

export function findMatchingDoc(newsText: string): CompanyDoc | undefined {
  const lower = newsText.toLowerCase();
  return companyDocs.find(doc => {
    if (lower.includes(doc.companyName.toLowerCase())) return true;
    if (doc.drugNames.some(d => d.length > 2 && lower.includes(d.toLowerCase()))) return true;
    // Short name match only when it's specific enough and differs from full name
    if (
      doc.shortName.length >= 5 &&
      doc.shortName.toLowerCase() !== doc.companyName.toLowerCase() &&
      lower.includes(doc.shortName.toLowerCase())
    ) return true;
    return false;
  });
}
