// Category filter — a two-tier, multi-select control for the feed's content
// buckets. Parent GROUPS (Press & PR / Regulatory / Science / Conferences) toggle
// all their leaves; a caret expands a group to pick individual leaves. Selecting
// nothing means "All" (no filtering — the feed looks identical to today); tapping
// buckets narrows to just those. Selection state lives in the parent (FeedPage).
import { useState } from 'react';
import { ChevronDown, Check } from 'lucide-react';
import {
  CATEGORY_GROUPS, groupState, toggleGroup, toggleLeaf,
} from './categories';

const PARENT_BASE =
  'inline-flex items-center gap-1.5 px-3 py-1.5 text-[13px] font-semibold border transition-colors';
const LEAF_BASE =
  'inline-flex items-center gap-1 px-2.5 py-1 text-[12px] font-medium rounded-full border transition-colors';

// on = fully selected · partial = some leaves · off = none selected.
function parentCls(state: 'all' | 'some' | 'none', multi: boolean): string {
  const shape = multi ? 'rounded-l-full' : 'rounded-full';
  if (state === 'all') return `${PARENT_BASE} ${shape} bg-brand text-white border-brand hover:opacity-90`;
  if (state === 'some') return `${PARENT_BASE} ${shape} bg-brand-50 text-brand-dark border-brand-100`;
  return `${PARENT_BASE} ${shape} bg-white text-slate-600 border-slate-200 hover:border-brand`;
}

function caretCls(state: 'all' | 'some' | 'none'): string {
  const base = 'inline-flex items-center px-1.5 py-1.5 border border-l-0 rounded-r-full transition-colors';
  if (state === 'all') return `${base} bg-brand text-white border-brand hover:opacity-90`;
  if (state === 'some') return `${base} bg-brand-50 text-brand border-brand-100`;
  return `${base} bg-white text-slate-400 border-slate-200 hover:border-brand`;
}

export function CategoryFilter({
  selected, onChange,
}: {
  selected: Set<string>;
  onChange: (next: Set<string>) => void;
}) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const isAll = selected.size === 0;

  const toggleExpand = (key: string) =>
    setExpanded((prev) => {
      const n = new Set(prev);
      if (n.has(key)) n.delete(key); else n.add(key);
      return n;
    });

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2 flex-wrap">
        <label className="text-[12px] font-semibold text-slate-500">Categories</label>
        {/* "All" — the default: no filtering, everything shown. */}
        <button
          onClick={() => onChange(new Set())}
          title="Show every category"
          className={`px-3 py-1.5 text-[13px] font-semibold rounded-full border transition-colors ${
            isAll
              ? 'bg-brand text-white border-brand'
              : 'bg-white text-slate-600 border-slate-200 hover:border-brand'
          }`}
        >
          All
        </button>
        {CATEGORY_GROUPS.map((g) => {
          const st = groupState(g, selected);
          const multi = g.leaves.length > 1;
          const open = expanded.has(g.key);
          return (
            <span key={g.key} className="inline-flex items-center">
              <button
                title={g.hint}
                aria-pressed={st === 'all'}
                aria-label={st === 'some' ? `${g.label} (partially selected)` : g.label}
                onClick={() => onChange(toggleGroup(g, selected))}
                className={parentCls(st, multi)}
              >
                {st === 'some' && <span className="w-1.5 h-1.5 rounded-full bg-brand shrink-0" />}
                {g.label}
              </button>
              {multi && (
                <button
                  aria-label={`${open ? 'Hide' : 'Show'} ${g.label} sub-types`}
                  aria-expanded={open}
                  aria-controls={`cat-sub-${g.key}`}
                  onClick={() => toggleExpand(g.key)}
                  className={caretCls(st)}
                >
                  <ChevronDown className={`w-3.5 h-3.5 transition-transform ${open ? 'rotate-180' : ''}`} />
                </button>
              )}
            </span>
          );
        })}
      </div>

      {/* Expanded sub-types for any open multi-leaf group — granular picking. */}
      {CATEGORY_GROUPS.filter((g) => g.leaves.length > 1 && expanded.has(g.key)).map((g) => (
        <div key={g.key} id={`cat-sub-${g.key}`} className="flex items-center gap-2 flex-wrap pl-1">
          <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide">
            {g.label}
          </span>
          {g.leaves.map((l) => {
            const on = selected.has(l.value);
            return (
              <button
                key={l.value}
                aria-pressed={on}
                onClick={() => onChange(toggleLeaf(l.value, selected))}
                className={`${LEAF_BASE} ${
                  on
                    ? 'bg-brand text-white border-brand hover:opacity-90'
                    : 'bg-white text-slate-600 border-slate-200 hover:border-brand'
                }`}
              >
                {on && <Check className="w-3 h-3 shrink-0" />}
                {l.label}
              </button>
            );
          })}
        </div>
      ))}
    </div>
  );
}
