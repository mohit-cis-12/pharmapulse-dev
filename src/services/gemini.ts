// AI helpers for the Summarize hub, humanizer and document Q&A.
//
// These used to call the LLM provider directly from the browser with a baked-in
// API key — which exposed the key to every user. They now build the prompt
// client-side (no secrets there) and delegate the actual model call to the
// backend `/generate` endpoint, which uses the admin-configured model and the
// server-side key. The `modelSettings` parameter is retained for call-site
// compatibility but no longer drives provider/model selection (that is server
// config now), so members cannot change the model.
import { ModelSettings, HumanizationTemplate } from "../types";
import { authHeaders, getApiBase, notifyAuthExpired } from "../pipeline/api";

async function backendGenerate(system: string, user: string): Promise<string> {
  let res: Response;
  try {
    res = await fetch(`${getApiBase()}/generate`, {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ system, user }),
    });
  } catch {
    throw new Error("Cannot reach the backend. Is the pharma_ci stack running?");
  }
  if (res.status === 401) notifyAuthExpired();
  if (!res.ok) {
    let msg = `Generation failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") msg = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(msg);
  }
  const data = await res.json();
  return data.content || "";
}

const SYSTEM_INSTRUCTIONS = `You are a Pharma Competitive Intelligence Analyst.
Your task is to synthesize pharmaceutical news with absolute precision, enriched by verified company background intelligence when provided.
CRITICAL RULES:
1. AUTHORIZED SOURCES: You have two authorized inputs — (a) the SOURCE TEXT (the news being analysed), and (b) any COMPANY & ASSET BACKGROUND INTELLIGENCE explicitly included in the prompt. Both are verified, pre-approved inputs. Draw freely from both. Do not inject knowledge from any other external source.
2. ZERO INFERENCE: Do not provide opinions, future predictions (unless quoted from the source), or context beyond the two authorized inputs above.
3. STRUCTURE: Follow the provided template exactly. Use Markdown bullet points.
4. NO FILLER: Skip template sections if neither the source text nor background intel contains relevant data. Do not write "N/A" or "Not mentioned" — just omit the section or its bullets.
5. DATA FOCUS: Prioritize numerical data, dates, and specific drug/entity names.
6. BACKGROUND USAGE: When COMPANY & ASSET BACKGROUND INTELLIGENCE is provided, you MUST actively use it. Weave relevant background facts (mechanism, trial names, approval status, competitive context) into the appropriate template sections. After all template sections, always append a "## Company & Asset Background" section drawing from the provided intel.
7. ANALYTICAL EXCEPTION: When a template section is explicitly designated for analytical interpretation (e.g., an "Insights" section), draw strategic competitive intelligence conclusions combining both the source facts and the background intel — frame the "so what" for competitive positioning, pipeline strategy, and commercial dynamics. Use confident, precise pharma intelligence language.`;

const HIGHLIGHT_RULE = `

HIGHLIGHTING: In each bullet, wrap the single most important fact in double equals signs so it renders as a blue highlight — e.g. ==46% reduction in liver fat==, ==$25 M upfront payment==, ==Phase 3==, ==FDA approval==. Highlight precisely: a key number, percentage, dollar amount, date, drug/company name, trial phase, or endpoint — never an entire sentence, and not every bullet. Use == == sparingly for genuinely critical data only. For Insights bullets, you may instead bold the lead-in phrase with **like this:** followed by the explanation.`;

export async function summarizeNews(
  text: string,
  typeLabel: string,
  structure: string,
  backgroundIntel?: string,
  _modelSettings?: ModelSettings,
  customInstructions?: string,
  systemOverride?: string
) {
  const activeSystemInstruction = (systemOverride ?? SYSTEM_INSTRUCTIONS) + HIGHLIGHT_RULE;

  const prompt = systemOverride
    ? `NEWS TYPE: ${typeLabel}

${backgroundIntel ? `COMPANY BACKGROUND REFERENCE:
---
${backgroundIntel}
---

` : ''}${customInstructions ? `USER INSTRUCTIONS:
---
${customInstructions}
---

` : ''}SOURCE CONTENT:
---
${text}
---`
    : `
    NEWS TYPE: ${typeLabel}
    STRUCTURE TEMPLATE:
    ${structure}

    ${backgroundIntel ? `━━━ COMPANY & ASSET BACKGROUND INTELLIGENCE (AUTHORIZED — USE THIS) ━━━
    ${backgroundIntel}
    ━━━ END BACKGROUND INTELLIGENCE ━━━

    MANDATORY BACKGROUND USAGE RULES:
    - This background intelligence is a verified, authorized second input alongside the source text. YOU MUST USE IT.
    - Reference the company's drug mechanisms, trial names, approval status, and competitive context in the relevant template sections — even if these details are not repeated in the source news. That is the purpose of this background section.
    - Weave facts naturally: e.g. "the company's lead asset X, a [mechanism], which is currently in Phase 3 [trial name]..." or "consistent with its ==FDA-approved== [drug name]...".
    - REQUIRED: After all template sections, append this exact section:
      ## Company & Asset Background
      (Bullet points from the intel above: asset name, drug class, mechanism, approval status, key ongoing trials with phase/population/PCD)
    - Do NOT omit or skip this background section.
    ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━` : ''}

    ${customInstructions ? `CRITICAL USER INSTRUCTIONS (Must be followed in the final output):
    ---
    ${customInstructions}
    ---` : ''}

    PASTE NEWS CONTENT BELOW:
    ---
    ${text}
    ---

    INSTRUCTIONS: Summarize the news content into the specific template structure.
    Where company/asset background intelligence is provided above, weave relevant facts contextually into the appropriate sections to enrich the summary.
    Be concise and data-heavy. Use bullet points.
  `;

  const result = await backendGenerate(activeSystemInstruction, prompt);
  return result || "Failed to generate summary.";
}

export async function generateHumanizedVersion(
  structuredSummary: string,
  template: HumanizationTemplate,
  _modelSettings?: ModelSettings
): Promise<string> {
  // Pass all examples — the server model decides how much context it can take.
  const examples = template.writingExamples;

  const examplesBlock = examples.length > 0
    ? `\nWRITING EXAMPLES (tone and style reference ONLY — do NOT reuse any facts, company names, drug names, dates, or numbers from these examples):\n\n${examples.map((ex, i) => `--- Example ${i + 1} ---\n${ex.content}`).join('\n\n')}\n`
    : '';

  const systemInstruction = `You are a pharma competitive intelligence writing specialist.
You will rewrite a structured CI summary in a natural analyst voice.

ABSOLUTE RULES:
- Preserve every fact, number, date, company name, drug name, and endpoint result exactly as written in the input.
- Do not infer, add, remove, or reinterpret any information.
- Do not access external knowledge.
- Only rewrite what is given to you.
- Maintain all section headers from the original.

WRITING STYLE TO APPLY:
Tone: ${template.tone || 'analytical and direct'}
Sentence style: ${template.sentenceStyle || 'implication-first'}
Transition style: ${template.transitionStyle || 'logical connectors'}
Paragraph length: ${template.paragraphLength || 'short'}
Formality: ${template.formalityLevel || 'semi-formal'}
${template.preferredVocabulary ? `Use these words/phrases: ${template.preferredVocabulary}` : ''}
${template.avoidedVocabulary ? `Avoid these words/phrases: ${template.avoidedVocabulary}` : ''}`;

  const userPrompt = `${examplesBlock}
INPUT — structured CI summary to rewrite:
---
${structuredSummary}
---

OUTPUT: Rewrite the above in the specified analyst style. Maintain all Markdown section headers. Preserve every fact verbatim. Do not add disclaimers or explanatory notes.`;

  const result = await backendGenerate(systemInstruction, userPrompt);
  return result || "Failed to generate humanized version.";
}

export async function chatWithDocument(
  sourceText: string,
  question: string,
  chatHistory: { role: string, content: string }[],
  _modelSettings?: ModelSettings
) {
  const systemInstruction = `You are a Pharma Competitive Intelligence Analyst Assistant.
You are answering follow-up questions about a specific source document.
Answer strictly based on the provided source document. If the answer is not in the document, say so.
Be highly precise and data-driven.`;

  const historyText = chatHistory
    .map((m) => `${m.role === 'user' ? 'User' : 'Assistant'}: ${m.content}`)
    .join('\n');

  const user = `SOURCE DOCUMENT:
---
${sourceText}
---
${historyText ? `\nCONVERSATION SO FAR:\n${historyText}\n` : ''}
User question: ${question}`;

  const result = await backendGenerate(systemInstruction, user);
  return result || "No response";
}
