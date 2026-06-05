import { SummaryTemplate } from "./types";

export const DEFAULT_TEMPLATES: SummaryTemplate[] = [
  {
    id: 'Earnings',
    label: 'Earnings Call',
    isDefault: true,
    structure: `
- Financial Highlights (Revenue, EPS, Growth)
- Key Product Performance
- R&D/Pipeline Updates
- Forward Guidance
- Strategic Commentary (M&A, Partnerships)`
  },
  {
    id: 'FDA',
    label: 'FDA / Regulatory',
    isDefault: true,
    structure: `
- Drug Name/Class
- Therapeutic Area/Indication
- Regulatory Event (Approval, CRL, Fast Track)
- Context (Clinical Trial Data cited)
- Commercial Implications (Competition, Launch)`
  },
  {
    id: 'Conference',
    label: 'Conference News',
    isDefault: true,
    structure: `
- Conference Name
- Drug/Therapy Studied
- Key Findings (Endpoints, P-values, Hazard Ratios)
- Safety Profile (SAEs, Dropouts)
- Competitive Differentiation`
  },
  {
    id: 'Clinical',
    label: 'Clinical Readout',
    isDefault: true,
    structure: `
- Study Phase & Name
- Patient Population
- Primary Endpoint Results
- Secondary Endpoint Highlights
- Next Steps (Trial progression, Filing timeline)`
  },
  {
    id: 'General',
    label: 'Strategic / M&A',
    isDefault: true,
    structure: `
- Executive Summary
- Key Stakeholders
- Strategic Impact
- Market Context`
  },
  {
    id: 'PressRelease',
    label: 'Press Release',
    isDefault: true,
    structure: `
- Summary (1–2 sentence announcement + 1–3 key factual sub-bullets)
- Insights (5 analytical thesis bullets: strategic intent · scientific rationale · commercial strategy · competitive positioning · risk)
- Details (deal terms · pipeline context · asset profile · clinical evidence · background)`,
    promptGuide: `
PHARMA COMPETITIVE INTELLIGENCE ALERT — follow this structure exactly:

### Summary
Write 1–2 sentences announcing the deal or development: include the company name, the asset name and its drug class/mechanism in parentheses, the partner company (if applicable), and the core action (licensed, approved, initiated, etc.).
Then add 1–3 sub-bullet points with the most critical factual specifics only (e.g., completed trial detail, patient population, study completion date, deal value, upfront payment).

### Insights
Write exactly 5 analytical insight bullets in this format:
- **[Analytical thesis headline — gerund or noun phrase + colon]** [1–2 sentences of analytical interpretation]

Always in this order:
1. Strategic/pipeline intent — what the company is building toward with this move
2. Scientific/mechanistic rationale — why this asset or approach is scientifically distinctive or differentiated
3. Commercial or patient-targeting strategy — market access, patient segmentation, precision medicine angle, or underserved cohort
4. Competitive positioning — how this shifts or defends their stance in the therapeutic area's competitive landscape (name specific competitors and drugs)
5. Risk (always last) — a key translational, competitive, or execution risk; use framing like "High [X] risk remains:" or "[Risk area] uncertainty persists:"

Headline style rules:
- Bold headline must read as a standalone competitive intelligence observation, not a topic label
- Use gerunds or strategic noun phrases that name specific drugs, mechanisms, and strategies — e.g. "Expanding into a combination-driven franchise:", "Targeting [disease] at the genetic level:", "Precision strategy to reach high-risk patient segments:"
- Reference specific drug names, mechanisms, competitors, and patient populations by name
- Analytical explanation immediately follows on the same bullet (not as a sub-bullet)

### Details
Organize ALL factual content into thematic sub-sections with **bold headings** + bullet points. Preserve all quantitative data (amounts, percentages, dates, patient counts, dose levels). Use only sub-sections applicable to the source:

**Summary of [deal/agreement/announcement]:** (financial terms: upfront, milestone payments, royalty structure; rights scope)
**[Company]'s pipeline and strategic context:** (how this fits the broader pipeline, combination strategy, anchor asset positioning)
**[Asset name] as a target for [indication]:** (mechanism, target gene/protein, delivery route, patient population, genetic or biological rationale)
**Clinical evidence:** (trial phase and design, population with variant/criteria, endpoints, efficacy results with statistics, safety profile)
**Background:** (prior rights history, previous programs in the same target, company's other recent licensing or partnership deals in chronological order)`
  },
  {
    id: 'PatentLegal',
    label: 'Patent / Legal',
    isDefault: true,
    structure: `
- Subject Matter (Drug/Patent/Lawsuit)
- Legal Event (Filing, Settlement, Verdict)
- Key Arguments/Terms
- Market Exclusivity Impact
- Financial / Royalty Implications`
  },
  {
    id: 'CommercialLaunch',
    label: 'Commercial / Launch',
    isDefault: true,
    structure: `
- Drug / Indication Launched
- Target Population Size
- Pricing & Reimbursement Strategy
- Sales Trajectory / Market Share
- Key Commercial Barriers`
  },
  {
    id: 'Manufacturing',
    label: 'Manufacturing / Supply',
    isDefault: true,
    structure: `
- Facility / Location
- Subject Event (Inspection, Shortage, Expansion)
- Root Cause / Findings (e.g., 483 observations)
- Impact on Supply Chain
- Corrective Action Plan (CAPA)`
  }
];
