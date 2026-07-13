# PharmaPulse CI — Redesign Prompt (for Claude's design feature)

> Paste everything below the line into the design tool. It is self-contained.

---

## 0. The brief in one line

Design a **bold, modern, premium redesign** of **PharmaPulse CI** (product brand: **CI Scientists**) — an always-on, AI-powered competitive-intelligence platform for the pharmaceutical industry. It should feel like *"a Bloomberg terminal reimagined by a world-class design team"*: information-dense and trustworthy, but calm, elegant, and effortless to scan. Keep and **refine the existing indigo-blue brand identity** — do not switch to a different brand color.

Produce a **high-fidelity, clickable web prototype** (light mode is the default; show dark mode too) of the four hero screens described in Section 6.

---

## 1. What the product does (context for the designer)

PharmaPulse CI is an **automated CI analyst**. It continuously watches ~1,000 news sources plus clinical-trial and regulatory registries (ClinicalTrials.gov, openFDA, PubMed, SEC) for a set of tracked disease areas ("indications"). For every new item it:

1. Reads it with an LLM and decides if it's actually relevant (throws away noise).
2. Writes a structured summary — **headline, key facts, event type, companies/drugs involved, and a "so what"**.
3. Collapses duplicate retellings of the same story into one item (semantic dedup).
4. Scores it: a **priority band (High / Medium / Low)** and a **0–100 materiality score**.

It then delivers intelligence three ways:
- **Morning Brief** — a per-user "what changed since you last logged in" landing page.
- **News Feed** — a ranked, browsable feed of enriched articles, grouped by indication.
- **Human-reviewed alerts** — nothing is auto-sent; a reviewer approves before email/Slack delivery.

On top of the raw news there's an **Intelligence layer**: clinical-trial change tracking, a calendar of market-moving **catalysts** (PDUFA dates, data readouts, conferences, earnings), a "what changed" **signal stream**, a **knowledge graph** of companies/drugs/trials, and an **outcome-forecasting** engine (probability of success, labeled *modeled* vs *estimated*). There's also a back-office **Pipeline Console** for operators to watch ingestion, review the alert queue, manage sources, and track LLM costs.

## 2. Who uses it

- **Primary user:** a **pharma competitive-intelligence analyst** — sharp, time-poor, data-hungry. Lives in this tool daily and wants to absorb "what matters" in seconds, then drill down. Values **density and speed** over whitespace-for-its-own-sake (the app even ships a "compact" density mode for power users).
- **Secondary user:** an **operator/admin** who runs the Pipeline Console — needs operational dashboards, queues, and cost/throughput visibility.

Design tone: **credible, precise, premium B2B SaaS for experts** — not a consumer app, not a toy. Think the polish of Linear / Stripe / Vercel dashboards, applied to a dense pharma-intelligence domain.

## 3. Design direction (bold reinvention)

Reinvent the *look and feel* boldly while keeping the *information architecture* and *brand color* intact. Specifically:

- **Establish hero moments.** The Morning Brief and an enriched article should have a confident, editorial, "designed" feel — strong typographic hierarchy, a clear focal point, generous-but-purposeful structure. Avoid flat grids of identical gray cards.
- **Data as the hero.** Materiality scores, priority bands, trial-phase progress, forecast probabilities, and catalyst timelines should be expressed through **beautiful, legible data visualization** (score rings/meters, sparklines, timeline rails, phase trackers, small multiples) — not just text.
- **Calm density.** It's a dense product; make density feel *intentional and elegant* through rhythm, alignment, and restraint — not cramped. Use a clear modular grid and consistent vertical rhythm.
- **Depth, light, and motion, used sparingly.** Soft layered shadows, subtle gradients/glass on key surfaces, tasteful micro-interactions (hover lifts, smooth expand/collapse, content fade-in). Never gratuitous.
- **A signature visual device.** Invent one recurring, ownable motif that ties the system together (e.g. a "pulse"/signal-wave accent echoing the *Pulse* in the name, a precise grid/graticule texture, or an indigo-glow priority indicator). Use it consistently but lightly.

## 4. Brand & visual system (keep & refine indigo-blue)

Use this as the foundation, then elevate it.

**Color — brand (refined indigo-blue):**
- Primary / actions / links / brand: `#3554CC`
- Hover / pressed: `#2C45AB` → `#233A8C`
- Deep navy-blue (dark surfaces, sidebars, headers, hero backgrounds): `#16224F`
- Brand tints (selected rows, soft fills, chips): `#EEF1FC`, `#DBE2F8`, `#C2CEF1`
- **Rule:** brand indigo signals *brand & selection only — never status.* Feel free to introduce a richer, more premium expression of this blue (deeper navies, a luminous accent indigo, subtle blue-to-violet gradients on hero surfaces), but keep indigo the unmistakable identity.

**Color — semantic status tones (the single source of status color):**
- positive (approved, recruiting, success): emerald
- info (active trial, new article, filing): blue
- progress (processing, running, sent): cyan
- caution (pending review, degraded, medium priority): amber
- negative (terminated/halted/failed, high severity): rose
- neutral (paused, completed, duplicate, filtered, low): slate
- special (data readouts, AdComm-style catalysts): violet

**Color — categorical chart palette (the only palette charts may use):**
`#3554CC` (blue) · `#0891B2` (cyan) · `#059669` (emerald) · `#D97706` (amber) · `#DB2777` (pink) · `#7C3AED` (violet).

**Surfaces & neutrals:**
- Page background: very light cool slate (`#F6F7FB`).
- Cards/panels: white (`#FFFFFF`); raised wells / table headers: `#F8FAFC`.
- Borders/dividers: `#E2E8F0`.
- Text: primary `#0F172A`, secondary `#475569`, muted `#94A3B8`.

**Dark mode (must be designed, not an afterthought):**
- App background `#0B1220`; cards `#111A2E`; raised `#0B1220`; borders `#243049`.
- Text primary `#E2E8F0`, secondary `#94A3B8`, muted `#64748B`.
- Brand indigo stays vivid; shadows mostly removed in favor of borders/contrast.

**Typography:**
- Typeface: **Inter** (weights 400–800). You may pair a tasteful display/serif accent for hero headlines if it raises the bar — but keep Inter as the workhorse UI face.
- The current product uses a deliberately **dense, terminal-like type scale** — preserve that intent: micro 10px (kickers/badges/table-header labels), meta 11px (metadata/chips/captions), body 13px (default UI, buttons, table cells), title 15px (card/section titles), with larger weighted headings (24–28px+) for page and hero titles. Strong weight contrast (use 700–800 for emphasis); generous letter-spacing on small uppercase kickers.

**Shape, elevation, motion:**
- Radius: `rounded-lg` for controls/inputs, `rounded-xl` for cards/surfaces, `rounded-full` for pills/avatars.
- Elevation: soft, low, layered shadows in light mode; lean on borders in dark mode.
- Motion: 150–250ms ease transitions; hover lifts on cards; smooth list/section enter (fade + small rise); animated number/score reveals. Respect reduced-motion.
- Icons: a single clean line-icon set (Lucide-style), 16–20px, consistent stroke.

## 5. App shell & navigation

A single sticky top navigation bar (~56px tall), present on every screen:

- **Left:** CI Scientists logo/wordmark.
- **Primary tabs, visually zoned into three groups separated by thin dividers:**
  - *Read:* **Brief · News · Intelligence · Competitors**
  - *Work:* **Summarize · Agent · Workflow**
  - *Operate:* **Console**
  - Active tab marked with brand-indigo text + a 2.5px underline accent.
- **Right cluster:** notification bell (with a rose count badge), dark-mode toggle (moon/sun), density toggle (comfortable/compact), a "Report an issue" text link, and a circular avatar (user initial in brand tint) opening an account menu (name, email, role pill "Admin/Member", sign-out).
- A **command palette** (⌘K) overlay for fast navigation and deep links (e.g. jump to a trial, a KOL, the catalyst calendar).

Keep this IA. Reinvent its *styling* (the bar itself, the active treatment, the zoning, the right-cluster controls) to feel premium.

---

## 6. The four hero screens to prototype

Use the **realistic sample content** below so the prototype reads like a real, populated product — not lorem ipsum. Tracked indication examples: **HER2+ Breast Cancer, Non-Small Cell Lung Cancer, Atopic Dermatitis, Multiple Myeloma**. Example companies/drugs: AstraZeneca/Enhertu, Merck/Keytruda, Roche, Pfizer, Gilead, Daiichi Sankyo.

### 6.1 Morning Brief — *"Your brief"* (the daily landing page)

Header: **"Your brief"** with a subline *"Here's what changed since yesterday."*

Blocks, top to bottom:
1. **AI narrative card — "The brief":** a premium, slightly elevated hero card (Sparkles icon, brand accent). It holds a 2–4 sentence AI-written summary of what changed and why it matters, e.g. *"Three high-materiality moves overnight: Enhertu posted positive DESTINY-Breast09 OS data, the FDA set a PDUFA date for Merck's subcutaneous Keytruda, and a competitor's Phase 3 in atopic dermatitis was halted for futility…"* Include a subtle "Regenerate" affordance and a first-run empty state with a "Generate brief" primary button.
2. **Stat strip:** 4 clickable stat tiles, each naming its time window: **High-priority news** (e.g. 7) · **New signals** (e.g. 12) · **Upcoming catalysts** (e.g. 4 this week) · **Review backlog** (e.g. 3 pending). Each tile: big number, small label + window subtext, an icon, and a hover state implying it links somewhere.
3. **"What changed" — signal stream:** a vertical, timeline-style list of change-signals (trial status change, new filing, label update, exec move). Each row: a tone-colored dot/marker, a one-line title, the entity it concerns, a relative timestamp, and a materiality cue. Include a quiet toggle "Show academic / non-industry signals" at the end (hidden by default).
4. **Upcoming catalysts:** compact horizontally-oriented calendar/timeline of market-moving events with category-colored chips — *trial readout* (emerald), *PDUFA* (rose), *conference* (violet), *data presentation* (sky), *earnings* (amber).
5. **Review queue peek:** a small panel showing N alerts awaiting human approval, with a CTA into the Console.

Make this screen feel like a beautifully designed **executive morning newspaper** — strong masthead, clear editorial hierarchy, scannable in 10 seconds, drill-down everywhere.

### 6.2 News Feed + Article (two connected views)

**(a) Feed home — "News feeds":** Header **"News feeds"**, subline *"Select a news feed to explore."* A responsive grid of **indication feed cards** (1/2/3 columns). Each card:
- Kicker: small uppercase brand-indigo label **"Intelligence Feed"**.
- Title: the indication (e.g. *HER2+ Breast Cancer*).
- A right-aligned circular chevron button that fills with brand indigo on hover.
- 3 preview rows, each: **priority pill** (High/Med/Low), **category tag** (e.g. Trial Readout, Regulatory, Deal/M&A), a one-line headline, source + relative date.
- Footer link: *"View all 48 items →"*.
Reinvent these cards to feel premium and distinct — consider a subtle priority-driven accent, a tiny activity sparkline of items/day, or a count badge — without losing scanability.

**(b) Single enriched article (the payoff view):** an editorial, focused reading layout for one item. It must surface the LLM's structured enrichment as designed UI, not a wall of text:
- **Materiality score** rendered as a prominent **0–100 ring/meter** (e.g. 86) with its **priority band** (High) as a tone pill.
- **Headline** (large, confident) + meta row: indication, event type, source outlet, true publish date.
- **Companies / drugs** involved as entity chips (clickable, hinting at the knowledge graph).
- **Key facts:** a tight, scannable bulleted/structured block.
- **"So what"** — a visually distinct, highlighted callout (this is the analyst's payoff: why it matters).
- A **"related coverage / merged duplicates"** strip showing the N outlets that reported the same story (dedup made visible) — a nice trust signal.
- Actions: Save, Send to alert review, Open original, Summarize/Generate doc.

### 6.3 Intelligence dashboard

A multi-panel analyst workspace. Design a cohesive dashboard that surfaces these modules (you may arrange as a sectioned single page and/or sub-tabs):
- **Clinical-trial change tracking:** a table/list of tracked trials with a **phase progress tracker** (Ph1→Ph2→Ph3→Filed→Approved as a segmented rail), status tone pills (recruiting/active/terminated), enrollment, sponsor, and a "what changed" delta indicator.
- **Catalyst calendar:** a real calendar or timeline of upcoming market-moving events, category-colored (as in the Brief), filterable by indication/company.
- **Signal stream:** the "what changed" feed (shared pattern with the Brief, fuller here).
- **Knowledge graph explorer:** a node-link visualization of companies ⇄ drugs ⇄ trials ⇄ indications — make this a genuine visual centerpiece (nodes colored by type using the chart palette, hover to highlight neighbors, a side detail panel).
- **Forecast panel:** an outcome-forecasting card showing **probability of success** as a gauge/meter for a selected program, with a clear, honest label distinguishing **"modeled"** vs **"estimated"** values, plus a short rationale.

This screen should read as **dense but masterfully organized** — the kind of cockpit a senior analyst trusts.

### 6.4 Pipeline Console (operator view)

The back-office operations console — utilitarian but still polished. A left sub-nav (or sub-tabs) across: **Dashboard, Articles, Sources, Review Queue, Duplicates, Alerts, Costs, Analytics, Search.** Design at least:
- **Dashboard:** ingestion health at a glance — throughput over time (area/line chart), counts by stage (ingested → filtered → enriched → deduped → delivered) as a funnel or stage strip, error/retry indicators, worker/queue status.
- **Review Queue:** the human-in-the-loop approval inbox — a list of pending alerts each with its enriched summary preview, priority/materiality, and **Approve / Edit / Reject** actions; an empty state "You're all caught up."
- **Costs:** LLM spend tracking — total + per-model breakdown (donut using the chart palette), spend trend over time, cost-per-article.
This view can be **denser and more functional** than the reader screens, but must share the same design system, type scale, and tone colors.

---

## 7. Component system to establish (reuse across all screens)

- **Buttons:** primary (brand indigo, solid), secondary (outline/ghost), subtle/text; with hover/active/disabled/loading states.
- **Cards/surfaces:** white, `rounded-xl`, soft border + low shadow; a "raised hero" variant for the Brief narrative and the article.
- **Status pills & dots:** driven strictly by the semantic tone system (Section 4). Pills for emphasis, dots for dense table rows.
- **Priority pill** (High/Med/Low) and **category tag** as distinct, reusable atoms.
- **Score ring / meter** for materiality (0–100) and forecast probability.
- **Phase tracker** rail for trial stage.
- **Tables:** dense, with `#F8FAFC` headers, hover row highlight, tone dots, right-aligned numerics, sticky header.
- **Tabs, command palette, dropdown menus, notification panel, modals, toasts.**
- **States for everything:** loading (skeletons, not just spinners — including a staged skeleton for the ~13s AI-narrative generation), empty (friendly, with a hint + CTA), and error (inline, tone = negative).
- **Entity chip** (company/drug) hinting at graph linkage.

## 8. Modes, responsiveness, accessibility

- **Dark mode:** fully designed using the dark tokens in Section 4 — not auto-inverted.
- **Density:** show or account for a **compact mode** that tightens padding/gaps for power users while preserving hierarchy.
- **Responsive:** primarily a desktop/large-screen analyst tool; lay out for wide screens first, but keep it gracefully usable down to laptop widths. (It also runs as an Electron desktop app, so a native-app feel is welcome.)
- **Accessibility:** WCAG AA contrast (especially status colors on tints), visible focus states, never rely on color alone (pair color with label/icon/shape), full keyboard navigation, reduced-motion support.

## 9. Hard constraints (so the design ships to production)

- It will be implemented in **React 19 + Tailwind CSS v4 + Lucide icons + Framer-Motion-style transitions**. Stay within what that stack expresses well — utility-class spacing, token-driven colors, standard component patterns. No effects that can't reasonably be built in that stack.
- **Keep the information architecture and the four-zone tab navigation** from Section 5. This is a reskin/reinvention of the *look*, not a re-plumb of the *flows*.
- **Keep indigo-blue (`#3554CC`) as the brand.** Refine and enrich it; do not replace it.
- Honor the **semantic tone system** and the **6-color chart palette** exactly — they're the app's shared status/visualization language.
- Preserve the product's **dense, terminal-grade information design** — elevate it, don't dilute it with excessive whitespace.

## 10. What to deliver

1. A short **visual-direction summary** (the concept, the signature motif, how indigo is elevated).
2. A **style tile / mini design-system** board: refined color usage, type scale in use, the core components from Section 7.
3. **High-fidelity mockups of all four hero screens** (Section 6), populated with the realistic sample content above, in **light mode**, plus **at least the Morning Brief and the enriched Article shown in dark mode**.
4. Make it **clickable** where the tool allows (top-nav tab switching; feed card → article).

Lead with the **Morning Brief** and the **enriched Article** as the showcase screens — they're the emotional first impression and the analytical payoff, respectively.
