// Dark mode (Plan.txt E70). A `.dark` class on <html> drives the CSS overrides
// in index.css; the choice is persisted in localStorage.
const KEY = 'theme';

export function isDark(): boolean {
  return document.documentElement.classList.contains('dark');
}

const DENSITY = 'density';

/** Apply the persisted theme + density. Call once before render to avoid a flash. */
export function initTheme(): void {
  try {
    if (localStorage.getItem(KEY) === 'dark') document.documentElement.classList.add('dark');
    if (localStorage.getItem(DENSITY) === 'compact') document.documentElement.classList.add('compact');
  } catch { /* localStorage unavailable */ }
}

/** Flip the theme, persist it, and return the new state. */
export function toggleTheme(): boolean {
  const dark = document.documentElement.classList.toggle('dark');
  try { localStorage.setItem(KEY, dark ? 'dark' : 'light'); } catch { /* ignore */ }
  return dark;
}

/** Density / compact mode (Plan.txt E79). */
export function isCompact(): boolean {
  return document.documentElement.classList.contains('compact');
}
export function toggleCompact(): boolean {
  const compact = document.documentElement.classList.toggle('compact');
  try { localStorage.setItem(DENSITY, compact ? 'compact' : 'comfortable'); } catch { /* ignore */ }
  return compact;
}
