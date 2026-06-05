# CI Scientists — Session Context

## What This Is
AI-powered pharma competitive intelligence (CI) news monitoring and synthesis tool.
Users paste/upload news (earnings calls, FDA announcements, clinical readouts, M&A, etc.),
select a category template, and get a structured AI summary. Supports Gemini, OpenAI, or local (Ollama) models.

## Tech Stack
- Frontend: React 19 + TypeScript + Tailwind CSS v4 + Vite 6
- Desktop: Electron v42 (Windows NSIS installer)
- AI: Google Gemini (primary), OpenAI (fallback), Ollama-compatible local models
- Storage: SQLite via sql.js (WASM) — file at `%APPDATA%\CI Scientists\pharmapulse.db`
- Build: `npm run dev` (port 3000), `npm run build:windows` (Electron .exe)
- Launcher: `CI Scientists.lnk` shortcut in project root → `Start CI Scientists.bat`

## Current Status: Phase 1 MVP — Frontend COMPLETE, Backend NOT STARTED

### Built (100% complete)
| Component | File | What it does |
|-----------|------|--------------|
| Main App | src/App.tsx | State mgmt, routing, summarize orchestration |
| Header | src/components/Header.tsx | Top nav bar |
| Sidebar | src/components/Sidebar.tsx | Left nav + history (unlimited, from SQLite) |
| News Input | src/components/NewsInput.tsx | Text/file/URL input, drag-drop, PDF parsing |
| Summary Output | src/components/SummaryOutput.tsx | AI output display (Summary/Chat/Edit/Raw modes) |
| Template Manager | src/components/TemplateManager.tsx | Create/edit/delete summary templates |
| Drug Background | src/components/DrugBackgroundManager.tsx | Drug context library for AI grounding |
| Settings | src/components/SettingsManager.tsx | AI provider config (Gemini/OpenAI/local) |
| AI Service | src/services/gemini.ts | Inference logic for all 3 providers |
| Docs Library | src/services/docsLibrary.ts | Loads 37 pharma company .md files from DOCS/files/; auto-matches news text to company profile |
| Templates Library | src/services/templatesLibrary.ts | Loads templates from TEMPLATES/*.md (YAML frontmatter) |
| DOCX Export | src/services/docxExport.ts | Full Word export (MASH CI Alert layout); generic parser handles ANY section names the AI generates |
| DB Renderer Wrapper | src/services/db.ts | Typed async IPC wrapper; one function per DB channel |
| Types | src/types.ts | NewsSummary, SummaryTemplate, ModelSettings, DrugBackground |
| SQLite Module | database.cjs | Main-process sql.js database: schema, CRUD, migration flag |
| Electron Main | electron-main.cjs | 15 ipcMain.handle channels for DB; registerIpcHandlers() before createWindow() |

### Content Libraries
| Library | Location | Count | What it is |
|---------|----------|-------|------------|
| Company Docs | DOCS/files/*.md | 37 companies | Pharma company + drug profiles |
| Templates | TEMPLATES/*.md | 9 templates | earnings-call, fda-regulatory, conference-news, clinical-readout, strategic-ma, patent-legal, commercial-launch, manufacturing-supply, press-release |

### Not Built (Backend required)
- News ingestion pipeline (RSS feeds, scrapers, Airflow DAGs)
- PostgreSQL + pgvector database
- Three-level deduplication (URL hash → content hash → semantic)
- Keyword + NER filtering (spaCy / scispaCy)
- Priority scoring engine
- Human review queue
- Email/Slack delivery (SendGrid / SES)
- FastAPI backend + Celery workers
- Source health monitoring

---

## Work Done This Session (2026-05-17)

### 1. DOCX Export — Complete Rewrite (`src/services/docxExport.ts`)
**Problem:** Old parser dropped any AI section not named exactly summary/insights/details/background/references.
Custom template sections like "Financial Highlights", "Clinical Data", "Company & Asset Background" were silently lost.

**Fix:** Replaced with a generic parser (`parseMarkdown`) that:
- Splits on `##` headers using a capturing-group `split()` — every section preserved in order
- `###` and bold-only lines become sub-headers within a section
- `export`ed so `SummaryOutput.tsx` can reuse it for print
- Nested bullet indent corrected: 680 twips (34pt) matching the MASH CI Alert JSON spec

### 2. Print — Fixed Viewport Clipping (`src/components/SummaryOutput.tsx`)
**Problem:** `window.print()` printed the entire app UI (sidebar, header, etc.) and was clipped to the visible viewport height due to `h-full overflow-hidden` on the container.

**Fix:** `handlePrint` now:
- Calls `parseMarkdown(summary)` to get structured data
- Opens a clean blank `window.open()` window
- Writes formatted HTML matching the MASH CI Alert spec (`@page` A4, Arial, correct font sizes, bullet indents)
- Calls `win.print()` then `win.close()` — prints ONLY the AI output, nothing else
- Outer container: `print:block print:h-auto print:overflow-visible` added

### 3. Launch Shortcut
- `Start CI Scientists.bat` — auto-installs deps on first run, starts Vite dev server in a separate window, waits 4s, opens `http://localhost:3000`
- `CI Scientists.lnk` — Windows shortcut pointing to the bat file (double-click to launch)

### 4. SQLite Migration (`database.cjs`, `electron-main.cjs`, `src/services/db.ts`, `src/App.tsx`)
**Problem:** All data was in `localStorage` — capped at 20 history entries, wiped by cache clears.

**Architecture:**
- Main process owns the database — `database.cjs` uses `sql.js` (pure WASM, no native compilation)
- DB file: `%APPDATA%\CI Scientists\pharmapulse.db`
- 15 IPC channels: `db:history:*`, `db:backgrounds:*`, `db:settings:*`, `db:templates:*`, `db:migration:*`
- Renderer calls via `ipcRenderer.invoke` through `src/services/db.ts`
- One-time migration on first launch: reads existing `localStorage` → inserts to SQLite → clears `localStorage`
- History cap (20 entries) removed — unlimited storage

**Why sql.js not better-sqlite3:**
`better-sqlite3` v12 can't compile against Electron 42's V8 headers on Windows (V8 API changes in v8::External). `sql.js` is pure WASM — requires zero native compilation.

**Schema (5 tables):** `history`, `backgrounds`, `settings`, `templates`, `meta`

**`vite.config.ts`:** Added `optimizeDeps.exclude: ['electron']` and `build.rollupOptions.external: ['electron']` so Vite doesn't try to bundle the Electron module.

---

## IPC Channel Reference

| Channel | Args | Returns |
|---|---|---|
| `db:history:getAll` | — | `NewsSummary[]` |
| `db:history:insert` | `entry: NewsSummary` | void |
| `db:history:updateSummary` | `id, summary` | void |
| `db:history:delete` | `id` | void |
| `db:history:clear` | — | void |
| `db:backgrounds:getAll` | — | `DrugBackground[]` |
| `db:backgrounds:upsert` | `bg: DrugBackground` | void |
| `db:backgrounds:delete` | `id` | void |
| `db:settings:get` | — | `ModelSettings \| null` |
| `db:settings:save` | `settings: ModelSettings` | void |
| `db:templates:getAll` | — | `SummaryTemplate[]` (custom only) |
| `db:templates:upsert` | `template: SummaryTemplate` | void |
| `db:templates:delete` | `id` | void |
| `db:migration:isDone` | — | boolean |
| `db:migration:setDone` | — | void |

---

## Remaining Export Button Issues (NOT YET FIXED)
The print button is now fixed. Still to solve:
2. **Email Report** — `mailto:` link truncates body for long outputs (URL length limit)
3. **Copy to Clipboard** — works, but copies raw markdown (user may want rendered text)
4. **Download Markdown** — works (downloads raw `.md`), but format may be unexpected
5. **Create Alert Ready File (DOCX)** — now uses generic parser (fixed this session), but not yet tested end-to-end with all template types

---

## Architecture Plan (from Plan.txt — 683 lines)
8-layer pipeline: Ingestion → Raw Storage → Dedup → Filtering → AI Enrichment → Priority Engine → Review Queue → Delivery/UI
Full plan lives at: `Plan.txt` (root of project)

## Roadmap
| Phase | Duration | Focus |
|-------|----------|-------|
| Phase 1 (current) | +3-4 weeks | Python FastAPI backend, PostgreSQL, 20-30 RSS feeds, dedup, filtering, email |
| Phase 2 | +4 weeks | Airflow orchestration, Celery, human review queue, RBAC, audit trail |
| Phase 3 | +4-6 weeks | Entity normalization (RxNorm), therapy classifiers, trend analytics |
| Phase 4 | +3-5 weeks | Next.js migration, watchlists, entity pages, Excel/PDF export |
| Phase 5 | +6-8 weeks | RAG chatbot with LangGraph, vector retrieval, CI analyst Q&A |

## Key Design Decisions
- **Zero-inference discipline**: AI strictly summarizes only what's in the source (temperature: 0.1, top_p: 0.1)
- **File-based templates**: TEMPLATES/*.md with YAML frontmatter; `promptMode: 'system'` for full system-prompt override vs. structure+guide mode
- **Company docs library**: 37 pharma company profiles auto-matched to incoming news by company/drug name; takes priority over manual drug background profiles
- **Generic DOCX/print parser**: `parseMarkdown()` in `docxExport.ts` handles any section names — no hardcoded keywords
- **SQLite via sql.js**: Pure WASM, no native compilation. Main process owns DB; renderer communicates via IPC. One-time migration from localStorage on first launch.
- **Multi-provider AI**: Single service file handles Gemini / OpenAI / Ollama
- **Electron nodeIntegration: true / contextIsolation: false**: Renderer accesses `ipcRenderer` via `window.require('electron').ipcRenderer`

## Known Issues / Tech Debt
- Electron context isolation is DISABLED (security risk for production)
- API keys exposed to frontend (Vite `VITE_GEMINI_API_KEY`)
- package.json name is still placeholder `react-example` (should be `pharmapulse-ci`)
- `better-sqlite3` still in package.json dependencies (install succeeded, rebuild failed — not used, can be removed)
- `electron-rebuild` and `@electron/rebuild` in devDependencies — not needed since sql.js, can be cleaned up
- No retry logic for API failures
- Express installed but unused
- constants.ts still has hardcoded templates (superseded by TEMPLATES/*.md)

## Environment Setup
```bash
npm install
cp .env.example .env   # add VITE_GEMINI_API_KEY or OPENAI key in Settings UI
npm run dev            # starts Vite on port 3000
# Then in a second terminal (or just double-click CI Scientists.lnk):
npm run electron:start
```

## Next Session Starting Points
1. **Test the SQLite migration end-to-end** — launch via `CI Scientists.lnk`, confirm history loads from DB, confirm DB file exists at `%APPDATA%\CI Scientists\pharmapulse.db`
2. **Fix remaining export buttons** — Email (long body truncation), DOCX end-to-end test
3. **Clean up package.json** — Remove `better-sqlite3`, `electron-rebuild`, `@electron/rebuild`, `@types/better-sqlite3`; rename `react-example` → `pharmapulse-ci`
4. **Start Python FastAPI backend** — scaffold, PostgreSQL schema, first RSS ingestion job
5. **Fix Electron security** — enable context isolation, move API key to backend proxy

## File Reference
```
pharmapulse-ci v5/
├── Plan.txt                  <- Full architecture spec (683 lines)
├── SESSION_CONTEXT.md        <- This file
├── package.json
├── vite.config.ts            <- electron externalized from bundle
├── tsconfig.json
├── electron-main.cjs         <- Electron main + 15 ipcMain DB handlers
├── database.cjs              <- sql.js SQLite module (schema + CRUD)
├── Start CI Scientists.bat  <- Launch script (install + dev server + browser)
├── CI Scientists.lnk        <- Double-click shortcut
├── .env.example
├── DOCS/
│   └── files/                <- 37 pharma company markdown profiles
├── TEMPLATES/                <- 9 category templates (YAML frontmatter + markdown body)
└── src/
    ├── App.tsx               <- Main orchestration (async useEffect, SQLite migration)
    ├── main.tsx
    ├── types.ts
    ├── constants.ts          <- Legacy (superseded by TEMPLATES/*.md)
    ├── components/
    │   ├── Header.tsx
    │   ├── Sidebar.tsx
    │   ├── NewsInput.tsx
    │   ├── SummaryOutput.tsx <- Print now opens clean window; parseMarkdown imported
    │   ├── TemplateManager.tsx
    │   ├── DrugBackgroundManager.tsx
    │   └── SettingsManager.tsx
    └── services/
        ├── gemini.ts         <- AI inference (Gemini/OpenAI/Ollama)
        ├── docsLibrary.ts    <- Company docs loader + findMatchingDoc()
        ├── templatesLibrary.ts
        ├── docxExport.ts     <- Generic parseMarkdown() + MASH CI Alert DOCX builder
        └── db.ts             <- Renderer IPC wrapper (15 typed async functions)
```
