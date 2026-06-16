// Global ⌘K / Ctrl+K command palette — fast cross-search over entities and the
// article archive, with keyboard navigation. Mounted once at the app root.
// Slice 4.1 (P002 launch catalogue): typed trial-function commands — TRIAL <nct>,
// TRIALS <pql>, KOL <name>, CAT, MON — deep-link into the Intelligence workspace.
import { useEffect, useMemo, useRef, useState } from 'react';
import { Search, Loader2, Building2, Pill, FlaskConical, FileText, CornerDownLeft, Terminal } from 'lucide-react';
import { api, type CommandEntity, type CommandArticle } from '../pipeline/api';
import type { AppMode } from './TopNav';
import type { IntelDeepLink } from '../intelligence/IntelligenceApp';

type Row =
  | { kind: 'command'; cmd: PaletteCommand }
  | { kind: 'entity'; entity: CommandEntity }
  | { kind: 'article'; article: CommandArticle };

const ENTITY_ICON: Record<string, typeof Building2> = {
  company: Building2,
  product: Pill,
  molecule: FlaskConical,
};

// ── Trial-function commands (Slice 4.1) ───────────────────────────────────────
interface PaletteCommand {
  id: string;
  /** What executing it does (or the verb template while incomplete). */
  title: string;
  /** Hint row text, e.g. "TRIAL <nct> — open trial page". */
  hint: string;
  /** False = the verb matches but the argument isn't complete yet. */
  ready: boolean;
  link: IntelDeepLink | null;
}

// Verb-prefix matching: "TR" surfaces TRIAL + TRIALS hints; a fully typed verb
// (plus its argument, where one is required) makes the row executable.
function buildCommands(raw: string): PaletteCommand[] {
  const text = raw.trim();
  if (!text) return [];
  const sp = text.search(/\s/);
  const verb = (sp === -1 ? text : text.slice(0, sp)).toUpperCase();
  const arg = sp === -1 ? '' : text.slice(sp + 1).trim();
  const out: PaletteCommand[] = [];

  if ('TRIAL'.startsWith(verb)) {
    const nct = arg.toUpperCase();
    const ready = verb === 'TRIAL' && /^NCT\d{8}$/.test(nct);
    out.push({
      id: 'trial', ready,
      title: ready ? `Open trial ${nct}` : 'TRIAL <nct>',
      hint: ready ? 'Intelligence › Trials — trial page' : 'open trial page, e.g. TRIAL NCT01234567',
      link: ready ? { sub: 'trials', nct } : null,
    });
  }
  if ('TRIALS'.startsWith(verb)) {
    const ready = verb === 'TRIALS' && arg.length > 0;
    out.push({
      id: 'trials', ready,
      title: ready ? `Screen trials: ${arg}` : 'TRIALS <pql>',
      hint: ready ? 'Intelligence › Trials — compiled PQL screen' : 'screen trials with PQL, e.g. TRIALS phase>=2 and status=RECRUITING',
      link: ready ? { sub: 'trials', pql: arg } : null,
    });
  }
  if ('KOL'.startsWith(verb)) {
    const ready = verb === 'KOL' && arg.length > 0;
    out.push({
      id: 'kol', ready,
      title: ready ? `Open investigator ${arg}` : 'KOL <name>',
      hint: ready ? 'Intelligence › KOLs — investigator page' : 'open an investigator page by name',
      link: ready ? { sub: 'kols', investigator: arg } : null,
    });
  }
  if ('CAT'.startsWith(verb)) {
    out.push({
      id: 'cat', ready: verb === 'CAT',
      title: 'Open catalyst calendar',
      hint: 'CAT — Intelligence › Catalysts',
      link: verb === 'CAT' ? { sub: 'catalysts' } : null,
    });
  }
  if ('MON'.startsWith(verb)) {
    out.push({
      id: 'mon', ready: verb === 'MON',
      title: 'Open monitors',
      hint: 'MON — Intelligence › Monitors',
      link: verb === 'MON' ? { sub: 'monitors' } : null,
    });
  }
  return out;
}

export function CommandPalette({ onSwitchMode, onIntelCommand }: {
  onSwitchMode: (m: AppMode) => void;
  /** Slice 4.1: hand a trial-function deep link up to App (switches to Intelligence). */
  onIntelCommand: (link: IntelDeepLink) => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [entities, setEntities] = useState<CommandEntity[]>([]);
  const [articles, setArticles] = useState<CommandArticle[]>([]);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  // Global hotkey: ⌘K / Ctrl+K toggles; Esc closes.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === 'Escape') {
        setOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (open) {
      setActive(0);
      setTimeout(() => inputRef.current?.focus(), 30);
    } else {
      setQ('');
      setEntities([]);
      setArticles([]);
    }
  }, [open]);

  // Debounced search.
  useEffect(() => {
    if (!open) return;
    const query = q.trim();
    if (query.length < 2) {
      setEntities([]);
      setArticles([]);
      return;
    }
    setLoading(true);
    const t = setTimeout(async () => {
      try {
        const res = await api.commandSearch(query);
        setEntities(res.entities);
        setArticles(res.articles);
        setActive(0);
      } catch {
        setEntities([]);
        setArticles([]);
      } finally {
        setLoading(false);
      }
    }, 200);
    return () => clearTimeout(t);
  }, [q, open]);

  // Trial-function commands derive straight from the input — no fetch, so they
  // appear instantly while the entity/article search debounces behind them.
  const commands = useMemo<PaletteCommand[]>(
    () => (q.trim().length >= 2 ? buildCommands(q) : []),
    [q],
  );

  const rows = useMemo<Row[]>(
    () => [
      ...commands.map((c) => ({ kind: 'command' as const, cmd: c })),
      ...entities.map((e) => ({ kind: 'entity' as const, entity: e })),
      ...articles.map((a) => ({ kind: 'article' as const, article: a })),
    ],
    [commands, entities, articles],
  );

  const choose = (row: Row) => {
    if (row.kind === 'command') {
      if (!row.cmd.ready || !row.cmd.link) return; // hint row — keep typing
      setOpen(false);
      onIntelCommand(row.cmd.link);
      return;
    }
    setOpen(false);
    if (row.kind === 'article') {
      if (row.article.url) window.open(row.article.url, '_blank', 'noopener');
    } else {
      onSwitchMode('competitors');
    }
  };

  const onInputKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(a + 1, rows.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === 'Enter' && rows[active]) { e.preventDefault(); choose(rows[active]); }
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[60] flex items-start justify-center pt-[12vh] bg-slate-900/40"
      onClick={() => setOpen(false)}
      data-testid="command-palette"
    >
      <div
        className="w-full max-w-xl bg-white rounded-xl shadow-2xl border border-slate-200 overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 px-4 border-b border-slate-100">
          <Search className="w-4 h-4 text-slate-400 shrink-0" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={onInputKey}
            placeholder="Search companies, assets, articles…"
            className="flex-1 py-3.5 text-sm outline-none placeholder:text-slate-400"
          />
          {loading && <Loader2 className="w-4 h-4 animate-spin text-slate-300" />}
          <kbd className="text-[10px] text-slate-400 border border-slate-200 rounded px-1.5 py-0.5">esc</kbd>
        </div>

        <div className="max-h-[55vh] overflow-y-auto">
          {q.trim().length < 2 ? (
            <p className="px-4 py-6 text-sm text-slate-400 text-center">
              Type at least 2 characters — or a command: TRIAL &lt;nct&gt;, TRIALS &lt;pql&gt;, KOL &lt;name&gt;, CAT, MON
            </p>
          ) : rows.length === 0 && !loading ? (
            <p className="px-4 py-6 text-sm text-slate-400 text-center">No matches for “{q.trim()}”.</p>
          ) : (
            <>
              {commands.length > 0 && (
                <Group label="Trial functions">
                  {commands.map((c, i) => (
                    <Item key={c.id} activeRow={active === i} onMouseEnter={() => setActive(i)}
                      onClick={() => choose({ kind: 'command', cmd: c })}>
                      <Terminal className={`w-4 h-4 shrink-0 ${c.ready ? 'text-brand' : 'text-slate-300'}`} />
                      <span className={`font-semibold truncate ${c.ready ? 'text-slate-700' : 'text-slate-400'}`}>{c.title}</span>
                      <span className="text-[11px] text-slate-400 truncate">{c.hint}</span>
                      <span className="flex-1" />
                      {c.ready && <CornerDownLeft className="w-3 h-3 text-slate-300 shrink-0" />}
                    </Item>
                  ))}
                </Group>
              )}
              {entities.length > 0 && (
                <Group label="Companies & assets">
                  {entities.map((e, i) => {
                    const idx = commands.length + i;
                    const Icon = ENTITY_ICON[e.entity_type] || Building2;
                    return (
                      <Item key={`e${i}`} activeRow={active === idx} onMouseEnter={() => setActive(idx)} onClick={() => choose({ kind: 'entity', entity: e })}>
                        <Icon className="w-4 h-4 text-brand shrink-0" />
                        <span className="font-medium text-slate-700">{e.name}</span>
                        <span className="text-[10px] uppercase tracking-wider font-bold text-slate-400">{e.entity_type}</span>
                        <span className="flex-1" />
                        <span className="text-[11px] text-slate-400">{e.article_count} articles</span>
                      </Item>
                    );
                  })}
                </Group>
              )}
              {articles.length > 0 && (
                <Group label="Articles">
                  {articles.map((a, i) => {
                    const idx = commands.length + entities.length + i;
                    return (
                      <Item key={`a${i}`} activeRow={active === idx} onMouseEnter={() => setActive(idx)} onClick={() => choose({ kind: 'article', article: a })}>
                        <FileText className="w-4 h-4 text-slate-400 shrink-0" />
                        <span className="text-slate-700 truncate">{a.title}</span>
                        {a.priority && <span className="text-[10px] uppercase font-bold text-slate-400 shrink-0">{a.priority}</span>}
                      </Item>
                    );
                  })}
                </Group>
              )}
            </>
          )}
        </div>

        <div className="flex items-center gap-3 px-4 py-2 border-t border-slate-100 text-[11px] text-slate-400">
          <span className="flex items-center gap-1"><CornerDownLeft className="w-3 h-3" /> open</span>
          <span>↑↓ navigate</span>
          <span className="flex-1" />
          <span>Search by CI Scientists</span>
        </div>
      </div>
    </div>
  );
}

function Group({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="py-1">
      <p className="px-4 py-1 text-[10px] uppercase tracking-wider text-slate-400 font-bold">{label}</p>
      {children}
    </div>
  );
}

function Item({
  activeRow, onClick, onMouseEnter, children,
}: {
  activeRow: boolean;
  onClick: () => void;
  onMouseEnter: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      onMouseEnter={onMouseEnter}
      className={`w-full flex items-center gap-2.5 px-4 py-2 text-sm text-left transition-colors ${
        activeRow ? 'bg-brand-50' : 'hover:bg-slate-50'
      }`}
    >
      {children}
    </button>
  );
}
