import { NewsSummary, DrugBackground, ModelSettings, SummaryTemplate, HumanizationTemplate } from '../types';

// Access ipcRenderer via window.require — available because nodeIntegration: true, contextIsolation: false
function getIpc(): Electron.IpcRenderer | null {
  if (typeof window !== 'undefined' && (window as any).require) {
    try {
      return (window as any).require('electron').ipcRenderer as Electron.IpcRenderer;
    } catch {
      return null;
    }
  }
  return null;
}

const isElectron = (): boolean => getIpc() !== null;

async function invoke<T>(channel: string, ...args: unknown[]): Promise<T> {
  const ipc = getIpc();
  if (!ipc) {
    return undefined as unknown as T;
  }
  return ipc.invoke(channel, ...args) as Promise<T>;
}

// ─── localStorage fallback ──────────────────────────────────────────────────────
// When the app runs in a plain browser (not inside Electron), the SQLite database
// is unreachable. Instead of silently losing all data, we persist to localStorage
// so history and settings survive refreshes.

const LS = {
  history:                 'pp_history',
  backgrounds:             'pp_backgrounds',
  settings:                'pp_settings',
  templates:               'pp_templates',
  meta:                    'pp_meta',
  humanizationTemplates:   'pp_humanization_templates',
} as const;

function lsGet<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function lsSet(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage full or unavailable — nothing we can do */
  }
}

// ─── History ──────────────────────────────────────────────────────────────────

export const dbHistoryGetAll = async (): Promise<NewsSummary[]> => {
  if (isElectron()) return invoke<NewsSummary[]>('db:history:getAll').then(r => r ?? []);
  return lsGet<NewsSummary[]>(LS.history, [])
    .slice()
    .sort((a, b) => b.timestamp.localeCompare(a.timestamp));
};

export const dbHistoryInsert = async (entry: NewsSummary): Promise<void> => {
  if (isElectron()) return invoke('db:history:insert', entry);
  const all = lsGet<NewsSummary[]>(LS.history, []).filter(h => h.id !== entry.id);
  all.push(entry);
  lsSet(LS.history, all);
};

export const dbHistoryUpdateSummary = async (id: string, summary: string): Promise<void> => {
  if (isElectron()) return invoke('db:history:updateSummary', id, summary);
  const all = lsGet<NewsSummary[]>(LS.history, []).map(h => (h.id === id ? { ...h, summary } : h));
  lsSet(LS.history, all);
};

export const dbHistoryDelete = async (id: string): Promise<void> => {
  if (isElectron()) return invoke('db:history:delete', id);
  lsSet(LS.history, lsGet<NewsSummary[]>(LS.history, []).filter(h => h.id !== id));
};

export const dbHistoryClear = async (): Promise<void> => {
  if (isElectron()) return invoke('db:history:clear');
  lsSet(LS.history, []);
};

// ─── Backgrounds ──────────────────────────────────────────────────────────────

export const dbBackgroundsGetAll = async (): Promise<DrugBackground[]> => {
  if (isElectron()) return invoke<DrugBackground[]>('db:backgrounds:getAll').then(r => r ?? []);
  return lsGet<DrugBackground[]>(LS.backgrounds, [])
    .slice()
    .sort((a, b) => a.name.localeCompare(b.name));
};

export const dbBackgroundUpsert = async (bg: DrugBackground): Promise<void> => {
  if (isElectron()) return invoke('db:backgrounds:upsert', bg);
  const all = lsGet<DrugBackground[]>(LS.backgrounds, []).filter(b => b.id !== bg.id);
  all.push(bg);
  lsSet(LS.backgrounds, all);
};

export const dbBackgroundDelete = async (id: string): Promise<void> => {
  if (isElectron()) return invoke('db:backgrounds:delete', id);
  lsSet(LS.backgrounds, lsGet<DrugBackground[]>(LS.backgrounds, []).filter(b => b.id !== id));
};

// ─── Settings ─────────────────────────────────────────────────────────────────

export const dbSettingsGet = async (): Promise<ModelSettings | null> => {
  if (isElectron()) return invoke<ModelSettings | null>('db:settings:get');
  return lsGet<ModelSettings | null>(LS.settings, null);
};

export const dbSettingsSave = async (settings: ModelSettings): Promise<void> => {
  if (isElectron()) return invoke('db:settings:save', settings);
  lsSet(LS.settings, settings);
};

// ─── Templates ────────────────────────────────────────────────────────────────

export const dbTemplatesGetAll = async (): Promise<SummaryTemplate[]> => {
  if (isElectron()) return invoke<SummaryTemplate[]>('db:templates:getAll').then(r => r ?? []);
  return lsGet<SummaryTemplate[]>(LS.templates, []);
};

export const dbTemplateUpsert = async (template: SummaryTemplate): Promise<void> => {
  if (isElectron()) return invoke('db:templates:upsert', template);
  const all = lsGet<SummaryTemplate[]>(LS.templates, []).filter(t => t.id !== template.id);
  all.push(template);
  lsSet(LS.templates, all);
};

export const dbTemplateDelete = async (id: string): Promise<void> => {
  if (isElectron()) return invoke('db:templates:delete', id);
  lsSet(LS.templates, lsGet<SummaryTemplate[]>(LS.templates, []).filter(t => t.id !== id));
};

// ─── Meta (generic key/value store) ───────────────────────────────────────────

export const dbMetaGet = async (key: string): Promise<string | null> => {
  if (isElectron()) return invoke<string | null>('db:meta:get', key).then(r => r ?? null);
  return lsGet<Record<string, string>>(LS.meta, {})[key] ?? null;
};

export const dbMetaSet = async (key: string, value: string): Promise<void> => {
  if (isElectron()) return invoke('db:meta:set', key, value);
  const meta = lsGet<Record<string, string>>(LS.meta, {});
  meta[key] = value;
  lsSet(LS.meta, meta);
};

// ─── Doc Overrides ────────────────────────────────────────────────────────────

export interface DocOverride {
  company_name: string;
  content: string;
  updated_at: string;
}

const LS_DOC_OVERRIDES = 'pp_doc_overrides';

export const dbDocOverridesGetAll = async (): Promise<DocOverride[]> => {
  if (isElectron()) return invoke<DocOverride[]>('db:docOverrides:getAll').then(r => r ?? []);
  const map = lsGet<Record<string, DocOverride>>(LS_DOC_OVERRIDES, {});
  return Object.values(map).sort((a, b) => a.company_name.localeCompare(b.company_name));
};

export const dbDocOverrideUpsert = async (companyName: string, content: string): Promise<void> => {
  if (isElectron()) return invoke('db:docOverrides:upsert', companyName, content);
  const map = lsGet<Record<string, DocOverride>>(LS_DOC_OVERRIDES, {});
  map[companyName] = { company_name: companyName, content, updated_at: new Date().toISOString() };
  lsSet(LS_DOC_OVERRIDES, map);
};

export const dbDocOverrideDelete = async (companyName: string): Promise<void> => {
  if (isElectron()) return invoke('db:docOverrides:delete', companyName);
  const map = lsGet<Record<string, DocOverride>>(LS_DOC_OVERRIDES, {});
  delete map[companyName];
  lsSet(LS_DOC_OVERRIDES, map);
};

// ─── Humanization Templates ───────────────────────────────────────────────────

export const dbHumanizationTemplatesGetAll = async (): Promise<HumanizationTemplate[]> => {
  if (isElectron()) return invoke<HumanizationTemplate[]>('db:humanizationTemplates:getAll').then(r => r ?? []);
  return lsGet<HumanizationTemplate[]>(LS.humanizationTemplates, []);
};

export const dbHumanizationTemplateUpsert = async (t: HumanizationTemplate): Promise<void> => {
  if (isElectron()) return invoke('db:humanizationTemplates:upsert', t);
  const all = lsGet<HumanizationTemplate[]>(LS.humanizationTemplates, []).filter(x => x.id !== t.id);
  all.push(t);
  lsSet(LS.humanizationTemplates, all);
};

export const dbHumanizationTemplateDelete = async (id: string): Promise<void> => {
  if (isElectron()) return invoke('db:humanizationTemplates:delete', id);
  lsSet(LS.humanizationTemplates, lsGet<HumanizationTemplate[]>(LS.humanizationTemplates, []).filter(t => t.id !== id));
};

// ─── Migration ────────────────────────────────────────────────────────────────

export const dbMigrationIsDone = async (): Promise<boolean> => {
  if (isElectron()) return invoke<boolean>('db:migration:isDone').then(r => r ?? false);
  return (await dbMetaGet('localStorage_migrated')) === 'true';
};

export const dbMigrationSetDone = async (): Promise<void> => {
  if (isElectron()) return invoke('db:migration:setDone');
  await dbMetaSet('localStorage_migrated', 'true');
};
