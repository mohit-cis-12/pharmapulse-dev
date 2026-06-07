// Global keyboard shortcuts (Plan.txt E73). `g` then a letter jumps between the
// top-level apps; `?` toggles a help overlay. Typing in inputs is ignored.
import { useEffect, useState } from 'react';
import type { AppMode } from './TopNav';

const NAV_KEYS: Record<string, AppMode> = {
  b: 'brief', n: 'news', s: 'analysis', c: 'competitors',
  i: 'intelligence', w: 'workflow', p: 'pipeline',
};

const HELP: { keys: string; label: string }[] = [
  { keys: '⌘K', label: 'Command palette' },
  { keys: 'g b', label: 'Go to Brief' },
  { keys: 'g n', label: 'Go to News' },
  { keys: 'g c', label: 'Go to Competitors' },
  { keys: 'g i', label: 'Go to Intelligence' },
  { keys: 'g w', label: 'Go to Workflow' },
  { keys: '?', label: 'Show this help' },
];

export function KeyboardShortcuts({ onSwitchMode }: { onSwitchMode: (m: AppMode) => void }) {
  const [helpOpen, setHelpOpen] = useState(false);

  useEffect(() => {
    let gPending = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === '?') { e.preventDefault(); setHelpOpen((v) => !v); return; }
      if (e.key === 'Escape') { setHelpOpen(false); gPending = false; return; }
      if (e.key === 'g') {
        gPending = true;
        if (timer) clearTimeout(timer);
        timer = setTimeout(() => { gPending = false; }, 1200);
        return;
      }
      if (gPending) {
        gPending = false;
        const mode = NAV_KEYS[e.key.toLowerCase()];
        if (mode) { e.preventDefault(); onSwitchMode(mode); }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onSwitchMode]);

  if (!helpOpen) return null;
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/30" onClick={() => setHelpOpen(false)}>
      <div className="bg-white rounded-xl shadow-xl p-6 w-80" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-sm font-bold text-slate-800 mb-3">Keyboard shortcuts</h2>
        <ul className="space-y-1.5 text-sm text-slate-600">
          {HELP.map((h) => (
            <li key={h.label} className="flex items-center justify-between">
              <span>{h.label}</span>
              <kbd className="text-[11px] font-mono bg-slate-100 border border-slate-200 rounded px-1.5 py-0.5 text-slate-500">{h.keys}</kbd>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
