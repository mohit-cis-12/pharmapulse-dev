// Shared Tabs primitive. The app had no tab component at all, so every screen that
// needed tabs hand-rolled a bar of buttons with hardcoded light-mode colours (the Live
// review screen among them). This one is token-driven, so it renders correctly in dark
// mode, and carries the roving-focus keyboard behaviour the hand-rolled versions lacked.
import { useRef, type ReactNode } from 'react';

export interface TabItem<K extends string = string> {
  key: K;
  label: ReactNode;
  /** Optional trailing count, rendered de-emphasised (e.g. "Q&A 4"). */
  count?: number | null;
}

export function Tabs<K extends string>({ items, value, onChange, testIdPrefix = 'tab' }: {
  items: TabItem<K>[];
  value: K;
  onChange: (k: K) => void;
  testIdPrefix?: string;
}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  // Left/Right arrows move between tabs, Home/End jump to the ends — the standard
  // tablist interaction the previous hand-rolled bar did not implement.
  const onKeyDown = (e: React.KeyboardEvent) => {
    const i = items.findIndex((t) => t.key === value);
    if (i < 0) return;
    let next = i;
    if (e.key === 'ArrowRight') next = (i + 1) % items.length;
    else if (e.key === 'ArrowLeft') next = (i - 1 + items.length) % items.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = items.length - 1;
    else return;
    e.preventDefault();
    const k = items[next].key;
    onChange(k);
    refs.current[k]?.focus();
  };

  return (
    <div role="tablist" onKeyDown={onKeyDown}
      className="flex border-b border-border-subtle overflow-x-auto">
      {items.map((t) => {
        const active = t.key === value;
        return (
          <button
            key={t.key}
            ref={(el) => { refs.current[t.key] = el; }}
            role="tab"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            data-testid={`${testIdPrefix}-${t.key}`}
            onClick={() => onChange(t.key)}
            className={[
              'px-4 py-3 text-body font-semibold whitespace-nowrap border-b-2 transition-colors',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-200 focus-visible:ring-inset',
              active
                ? 'border-brand text-brand'
                : 'border-transparent text-text-muted hover:text-text-primary',
            ].join(' ')}
          >
            {t.label}
            {t.count != null && <span className="ml-1.5 text-text-muted font-normal">{t.count}</span>}
          </button>
        );
      })}
    </div>
  );
}
