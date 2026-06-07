// Graph explorer — a dependency-free, force-directed view of the temporal
// knowledge graph (P0 of the foresight engine). Layout is a compact
// Fruchterman-Reingold simulation computed deterministically on the client, so
// there's no graph-viz dependency and the render is stable for screenshots.
import { useEffect, useMemo, useRef, useState } from 'react';
import { Loader2, Search, RefreshCw, Network, Crosshair, History } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import {
  graphStats, graphSearch, graphEntity, graphRebuild,
  type GraphNode, type GraphNeighborhood, type GraphStats,
} from './api';

const NODE_STYLE: Record<string, { fill: string; r: number; label: string }> = {
  company: { fill: '#6366f1', r: 9, label: 'Company' },
  asset: { fill: '#10b981', r: 10, label: 'Asset' },
  molecule: { fill: '#14b8a6', r: 8, label: 'Molecule' },
  target: { fill: '#06b6d4', r: 8, label: 'Target' },
  moa_class: { fill: '#8b5cf6', r: 9, label: 'Mechanism' },
  indication: { fill: '#f59e0b', r: 11, label: 'Indication' },
  trial: { fill: '#64748b', r: 6, label: 'Trial' },
  catalyst: { fill: '#f43f5e', r: 8, label: 'Catalyst' },
  person: { fill: '#0ea5e9', r: 6, label: 'Investigator' },
  deal: { fill: '#a855f7', r: 8, label: 'Deal' },
};
const FALLBACK = { fill: '#94a3b8', r: 7, label: 'Node' };
const styleFor = (t: string) => NODE_STYLE[t] || FALLBACK;
// Types we draw a text label for (everything else is hover-only, to cut clutter).
const LABELLED = new Set(['asset', 'company', 'indication', 'moa_class', 'catalyst']);

const W = 760;
const H = 470;

// "last built" freshness for the graph (parity with Landscape's "as of"); >30d stale.
function builtFreshness(iso: string | null): { label: string; stale: boolean } | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const days = Math.floor((Date.now() - d.getTime()) / 86400000);
  const label = days <= 0 ? 'built today' : days === 1 ? 'built 1 day ago' : `built ${days} days ago`;
  return { label, stale: days > 30 };
}

interface Pt { x: number; y: number; }

function computeLayout(data: GraphNeighborhood): Map<string, Pt> {
  const nodes = data.nodes;
  const n = nodes.length;
  const pos = new Map<string, Pt>();
  if (n === 0) return pos;
  const cx = W / 2, cy = H / 2;
  // deterministic seeded ring start (stable across renders)
  nodes.forEach((nd, i) => {
    const ang = (i / n) * Math.PI * 2;
    const seed = ((i * 2654435761) % 1000) / 1000;
    const rad = (Math.min(W, H) / 3) * (0.35 + 0.65 * seed);
    pos.set(nd.id, { x: cx + Math.cos(ang) * rad, y: cy + Math.sin(ang) * rad });
  });
  const edges = data.edges
    .map((e) => [e.src_id, e.dst_id] as [string, string])
    .filter(([a, b]) => pos.has(a) && pos.has(b));
  const k = Math.sqrt((W * H) / n) * 0.62;
  let t = Math.min(W, H) * 0.18;
  const centerId = data.center?.id;
  const ITERS = 320;
  for (let it = 0; it < ITERS; it++) {
    const disp = new Map<string, Pt>();
    nodes.forEach((nd) => disp.set(nd.id, { x: 0, y: 0 }));
    // repulsion (O(n^2), fine for the capped neighborhood)
    for (let i = 0; i < n; i++) {
      const pi = pos.get(nodes[i].id)!;
      const di = disp.get(nodes[i].id)!;
      for (let j = 0; j < n; j++) {
        if (i === j) continue;
        const pj = pos.get(nodes[j].id)!;
        let dx = pi.x - pj.x, dy = pi.y - pj.y;
        const dist = Math.sqrt(dx * dx + dy * dy) || 0.01;
        const rep = (k * k) / dist;
        di.x += (dx / dist) * rep;
        di.y += (dy / dist) * rep;
      }
      // gravity keeps disconnected bits in frame
      di.x += (cx - pi.x) * 0.02;
      di.y += (cy - pi.y) * 0.02;
    }
    // attraction along edges
    for (const [a, b] of edges) {
      const pa = pos.get(a)!, pb = pos.get(b)!;
      const dx = pa.x - pb.x, dy = pa.y - pb.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 0.01;
      const attr = (dist * dist) / k;
      const da = disp.get(a)!, dbb = disp.get(b)!;
      da.x -= (dx / dist) * attr; da.y -= (dy / dist) * attr;
      dbb.x += (dx / dist) * attr; dbb.y += (dy / dist) * attr;
    }
    // limit by temperature, move (pin the center)
    for (const nd of nodes) {
      if (nd.id === centerId) continue;
      const p = pos.get(nd.id)!, d = disp.get(nd.id)!;
      const len = Math.sqrt(d.x * d.x + d.y * d.y) || 1;
      p.x += (d.x / len) * Math.min(len, t);
      p.y += (d.y / len) * Math.min(len, t);
      p.x = Math.max(24, Math.min(W - 24, p.x));
      p.y = Math.max(24, Math.min(H - 24, p.y));
    }
    if (centerId && pos.has(centerId)) pos.set(centerId, { x: cx, y: cy });
    t *= 0.97;
  }
  return pos;
}

export function GraphExplorer({ indication, initialAsset }: { indication: string; initialAsset?: string | null }) {
  const { isAdmin } = useAuth();
  const [stats, setStats] = useState<GraphStats | null>(null);
  const [data, setData] = useState<GraphNeighborhood | null>(null);
  const [loading, setLoading] = useState(true);
  const [rebuilding, setRebuilding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [results, setResults] = useState<GraphNode[]>([]);
  const [hops, setHops] = useState(2);
  const [asOf, setAsOf] = useState('');
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadStats = async () => {
    try { setStats(await graphStats()); } catch (e) { setError((e as Error).message); }
  };

  const center = async (opts: { type?: string; key?: string; label?: string }) => {
    setLoading(true);
    setError(null);
    try {
      setData(await graphEntity({ ...opts, hops, asOf: asOf || undefined }));
      setResults([]);
    } catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  };

  // initial: stats, then center on the deep-linked asset (if any) else the indication
  useEffect(() => {
    void (async () => {
      setLoading(true);
      await loadStats();
      if (initialAsset && initialAsset.trim()) {
        await center({ type: 'asset', label: initialAsset });
      } else if (indication && indication !== 'ALL') {
        await center({ type: 'indication', key: indication });
      } else {
        setLoading(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [indication, initialAsset]);

  // re-center when hops / as-of change and we already have a center
  useEffect(() => {
    if (data?.center) void center({ key: data.center.key, type: data.center.node_type });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hops, asOf]);

  const onSearch = (val: string) => {
    setQ(val);
    if (searchTimer.current) clearTimeout(searchTimer.current);
    if (!val.trim()) { setResults([]); return; }
    searchTimer.current = setTimeout(async () => {
      try { setResults((await graphSearch(val, 12)).results); } catch { setResults([]); }
    }, 200);
  };

  const doRebuild = async () => {
    setRebuilding(true);
    setError(null);
    try {
      await graphRebuild();
      await loadStats();
      if (indication && indication !== 'ALL') await center({ type: 'indication', key: indication });
    } catch (e) { setError((e as Error).message); }
    finally { setRebuilding(false); }
  };

  const layout = useMemo(() => (data ? computeLayout(data) : new Map<string, Pt>()), [data]);
  const nodeById = useMemo(() => new Map((data?.nodes || []).map((n) => [n.id, n])), [data]);

  const empty = stats && stats.node_count === 0;

  return (
    <div data-testid="graph-explorer">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-700 flex items-center gap-1.5">
            <Network className="w-4 h-4 text-brand" /> Knowledge graph
          </h2>
          {stats && (
            <span className="text-xs text-slate-400" data-testid="graph-stats">
              {stats.node_count} nodes · {stats.edge_count} edges
              {(() => {
                const f = builtFreshness(stats.last_built);
                return f ? (
                  <span data-testid="graph-freshness" className={f.stale ? 'text-amber-600 font-semibold' : 'text-slate-400'}>
                    {' '}· {f.label}{f.stale ? ' — stale' : ''}
                  </span>
                ) : null;
              })()}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1">
            {[1, 2].map((h) => (
              <button key={h} onClick={() => setHops(h)}
                className={`px-2.5 py-1 rounded-md text-xs font-semibold ${hops === h ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'}`}>
                {h} hop{h > 1 ? 's' : ''}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-1 text-xs text-slate-400" title="Graph as believed true on this date">
            <History className="w-3.5 h-3.5" />
            <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)}
              className="border border-slate-200 rounded-md px-2 py-1 text-xs text-slate-600 outline-none focus:border-brand" />
          </label>
          {isAdmin && (
            <button onClick={() => void doRebuild()} disabled={rebuilding} data-testid="graph-rebuild"
              className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-bold border border-brand-100 text-brand hover:bg-brand-50 disabled:opacity-50">
              <RefreshCw className={`w-3.5 h-3.5 ${rebuilding ? 'animate-spin' : ''}`} />
              {rebuilding ? 'Rebuilding…' : 'Rebuild graph'}
            </button>
          )}
        </div>
      </div>

      {/* search */}
      <div className="relative mb-4 max-w-md">
        <Search className="w-4 h-4 text-slate-300 absolute left-3 top-1/2 -translate-y-1/2" />
        <input value={q} onChange={(e) => onSearch(e.target.value)} data-testid="graph-search"
          placeholder="Search an entity — e.g. resmetirom, Madrigal, THR-β…"
          className="w-full bg-white border border-slate-200 rounded-lg pl-9 pr-3 py-2 text-sm outline-none focus:ring-2 focus:ring-brand-100" />
        {results.length > 0 && (
          <div className="absolute z-10 mt-1 w-full bg-white border border-slate-200 rounded-lg shadow-lg max-h-72 overflow-y-auto">
            {results.map((r) => {
              const s = styleFor(r.node_type);
              return (
                <button key={r.id} onClick={() => { setQ(r.label); void center({ key: r.key, type: r.node_type }); }}
                  className="flex items-center gap-2 w-full text-left px-3 py-2 hover:bg-slate-50 text-sm">
                  <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: s.fill }} />
                  <span className="font-semibold text-slate-700 truncate">{r.label}</span>
                  <span className="text-[10px] uppercase tracking-wider text-slate-400 ml-auto shrink-0">{s.label}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {error && <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">{error}</div>}

      {empty ? (
        <div className="text-center text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-10">
          The knowledge graph is empty.{' '}
          {isAdmin
            ? <>Run a <span className="font-semibold text-slate-600">Landscape → Refresh from CT.gov</span> sync first, then hit <span className="font-semibold text-slate-600">Rebuild graph</span>.</>
            : <>An admin needs to build it.</>}
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-[1fr_240px] gap-4">
          <div className="bg-white border border-slate-200 rounded-xl p-2 overflow-hidden">
            {loading ? (
              <div className="flex items-center justify-center" style={{ height: H }}>
                <Loader2 className="w-6 h-6 animate-spin text-brand" />
              </div>
            ) : data && data.nodes.length > 0 ? (
              <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" data-testid="graph-svg"
                style={{ maxHeight: H }}>
                {/* edges */}
                {data.edges.map((e) => {
                  const a = layout.get(e.src_id), b = layout.get(e.dst_id);
                  if (!a || !b) return null;
                  const dashed = e.rel_type === 'competes_with';
                  return (
                    <line key={e.id} x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                      stroke={dashed ? '#fda4af' : '#e2e8f0'} strokeWidth={1}
                      strokeDasharray={dashed ? '3 3' : undefined} />
                  );
                })}
                {/* nodes */}
                {data.nodes.map((nd) => {
                  const p = layout.get(nd.id);
                  if (!p) return null;
                  const s = styleFor(nd.node_type);
                  const isCenter = data.center?.id === nd.id;
                  return (
                    <g key={nd.id} style={{ cursor: 'pointer' }}
                      onClick={() => { setQ(nd.label); void center({ key: nd.key, type: nd.node_type }); }}>
                      <circle cx={p.x} cy={p.y} r={isCenter ? s.r + 3 : s.r} fill={s.fill}
                        stroke={isCenter ? '#0f172a' : '#fff'} strokeWidth={isCenter ? 2 : 1.2}>
                        <title>{`${s.label}: ${nd.label}`}</title>
                      </circle>
                      {(isCenter || LABELLED.has(nd.node_type)) && (
                        <text x={p.x} y={p.y - s.r - 3} textAnchor="middle"
                          className="pointer-events-none" fontSize={isCenter ? 11 : 9}
                          fontWeight={isCenter ? 700 : 500} fill="#334155">
                          {nd.label.length > 22 ? nd.label.slice(0, 21) + '…' : nd.label}
                        </text>
                      )}
                    </g>
                  );
                })}
              </svg>
            ) : (
              <div className="flex flex-col items-center justify-center text-sm text-slate-400 gap-2" style={{ height: H }}>
                <Crosshair className="w-6 h-6 text-slate-300" />
                Search an entity above to explore its neighborhood.
              </div>
            )}
          </div>

          {/* details + legend */}
          <div className="space-y-3">
            {data?.center && (
              <CenterPanel center={data.center} data={data} nodeById={nodeById}
                onPick={(n) => { setQ(n.label); void center({ key: n.key, type: n.node_type }); }} />
            )}
            <Legend stats={stats} />
          </div>
        </div>
      )}
    </div>
  );
}

function CenterPanel({ center, data, nodeById, onPick }:
  { center: GraphNode; data: GraphNeighborhood; nodeById: Map<string, GraphNode>; onPick: (n: GraphNode) => void }) {
  const s = styleFor(center.node_type);
  const neighbors = useMemo(() => {
    const counts = new Map<string, number>();
    for (const e of data.edges) {
      const other = e.src_id === center.id ? e.dst_id : e.dst_id === center.id ? e.src_id : null;
      if (!other) continue;
      const nd = nodeById.get(other);
      if (nd) counts.set(nd.node_type, (counts.get(nd.node_type) || 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [center, data, nodeById]);
  // Named direct competitors (competes_with edges touching the center) — the CI
  // question "who competes with this?" answered by name, not just an edge count.
  const competitors = useMemo(() => {
    const ids = new Set<string>();
    for (const e of data.edges) {
      if (e.rel_type !== 'competes_with') continue;
      const other = e.src_id === center.id ? e.dst_id : e.dst_id === center.id ? e.src_id : null;
      if (other) ids.add(other);
    }
    return [...ids].map((id) => nodeById.get(id)).filter((n): n is GraphNode => !!n);
  }, [center, data, nodeById]);
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-3">
      <div className="flex items-center gap-2 mb-1">
        <span className="w-3 h-3 rounded-full shrink-0" style={{ background: s.fill }} />
        <span className="text-[10px] uppercase tracking-wider text-slate-400 font-bold">{s.label}</span>
      </div>
      <h3 className="text-sm font-bold text-slate-800 leading-snug break-words">{center.label}</h3>
      <p className="text-xs text-slate-400 mt-1">
        {data.nodes.length - 1} connected · {data.edges.length} relationships
      </p>
      {competitors.length > 0 && (
        <div className="mt-2.5" data-testid="graph-competitors">
          <div className="text-[10px] uppercase tracking-wider text-rose-500 font-bold mb-1">
            Competes with ({competitors.length})
          </div>
          <div className="flex flex-wrap gap-1">
            {competitors.slice(0, 14).map((c) => (
              <button key={c.id} onClick={() => onPick(c)} title={`Center on ${c.label}`}
                className="text-[10px] font-semibold bg-rose-50 text-rose-700 border border-rose-100 rounded px-1.5 py-0.5 hover:bg-rose-100">
                {c.label}
              </button>
            ))}
          </div>
        </div>
      )}
      {neighbors.length > 0 && (
        <div className="mt-2 space-y-1">
          {neighbors.map(([t, c]) => (
            <div key={t} className="flex items-center justify-between text-xs">
              <span className="flex items-center gap-1.5 text-slate-600">
                <span className="w-2 h-2 rounded-full" style={{ background: styleFor(t).fill }} />
                {styleFor(t).label}
              </span>
              <span className="font-semibold text-slate-500">{c}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Legend({ stats }: { stats: GraphStats | null }) {
  const present = stats ? Object.keys(stats.nodes_by_type) : Object.keys(NODE_STYLE);
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-3">
      <h4 className="text-[10px] uppercase tracking-wider text-slate-400 font-bold mb-2">Legend</h4>
      <div className="grid grid-cols-2 gap-1">
        {present.map((t) => (
          <div key={t} className="flex items-center gap-1.5 text-[11px] text-slate-600">
            <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: styleFor(t).fill }} />
            {styleFor(t).label}
          </div>
        ))}
      </div>
    </div>
  );
}
