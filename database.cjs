'use strict';

const initSqlJs = require('sql.js');
const fs = require('fs');
const path = require('path');
const { app } = require('electron');

let db = null;
let dbPath = null;

// ── Init ──────────────────────────────────────────────────────────────────────

async function getDb() {
  if (db) return db;

  dbPath = path.join(app.getPath('userData'), 'pharmapulse.db');

  // sql.js needs to find its WASM file; support both dev and packaged Electron
  const wasmDir = app.isPackaged
    ? path.join(process.resourcesPath, 'app.asar.unpacked', 'node_modules', 'sql.js', 'dist')
    : path.join(__dirname, 'node_modules', 'sql.js', 'dist');

  const SQL = await initSqlJs({ locateFile: file => path.join(wasmDir, file) });

  if (fs.existsSync(dbPath)) {
    const fileBuffer = fs.readFileSync(dbPath);
    db = new SQL.Database(fileBuffer);
  } else {
    db = new SQL.Database();
  }

  initSchema();
  return db;
}

function saveDb() {
  if (!db || !dbPath) return;
  const data = db.export();
  fs.writeFileSync(dbPath, Buffer.from(data));
}

function initSchema() {
  db.run(`
    CREATE TABLE IF NOT EXISTS history (
      id              TEXT PRIMARY KEY,
      type            TEXT NOT NULL DEFAULT '',
      title           TEXT NOT NULL DEFAULT '',
      original_text   TEXT NOT NULL DEFAULT '',
      summary         TEXT NOT NULL DEFAULT '',
      structured_data TEXT NOT NULL DEFAULT '{}',
      timestamp       TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS backgrounds (
      id          TEXT PRIMARY KEY,
      name        TEXT NOT NULL DEFAULT '',
      mechanism   TEXT NOT NULL DEFAULT '',
      indications TEXT NOT NULL DEFAULT '',
      competitors TEXT NOT NULL DEFAULT '',
      notes       TEXT NOT NULL DEFAULT ''
    );

    CREATE TABLE IF NOT EXISTS settings (
      id                INTEGER PRIMARY KEY CHECK(id = 1),
      use_local_model   INTEGER NOT NULL DEFAULT 0,
      provider          TEXT NOT NULL DEFAULT 'gemini',
      local_endpoint    TEXT NOT NULL DEFAULT 'http://localhost:11434/v1/chat/completions',
      local_model_name  TEXT NOT NULL DEFAULT 'llama3',
      openai_api_key    TEXT NOT NULL DEFAULT '',
      openai_model_name TEXT NOT NULL DEFAULT 'gpt-4o-mini'
    );

    CREATE TABLE IF NOT EXISTS templates (
      id           TEXT PRIMARY KEY,
      label        TEXT NOT NULL DEFAULT '',
      structure    TEXT NOT NULL DEFAULT '',
      prompt_guide TEXT,
      prompt_mode  TEXT,
      is_default   INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS meta (
      key   TEXT PRIMARY KEY,
      value TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS doc_overrides (
      company_name  TEXT PRIMARY KEY,
      content       TEXT NOT NULL DEFAULT '',
      updated_at    TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS humanization_templates (
      id            TEXT PRIMARY KEY,
      label         TEXT NOT NULL DEFAULT '',
      config_json   TEXT NOT NULL DEFAULT '{}',
      examples_json TEXT NOT NULL DEFAULT '[]',
      is_default    INTEGER NOT NULL DEFAULT 0
    );
  `);

  // Add humanized_summary column to history if it doesn't exist yet (migration-safe)
  try { db.run('ALTER TABLE history ADD COLUMN humanized_summary TEXT'); } catch (_) { /* already exists */ }

  saveDb();
}

// ── sql.js helpers ────────────────────────────────────────────────────────────

function queryAll(sql, params = []) {
  const stmt = db.prepare(sql);
  stmt.bind(params);
  const rows = [];
  while (stmt.step()) rows.push(stmt.getAsObject());
  stmt.free();
  return rows;
}

function queryOne(sql, params = []) {
  const rows = queryAll(sql, params);
  return rows[0] ?? null;
}

function run(sql, params = []) {
  db.run(sql, params);
  saveDb();
}

// ── History ───────────────────────────────────────────────────────────────────

async function historyGetAll() {
  await getDb();
  return queryAll('SELECT * FROM history ORDER BY timestamp DESC').map(rowToNewsSummary);
}

async function historyInsert(entry) {
  await getDb();
  run(
    `INSERT OR REPLACE INTO history
       (id, type, title, original_text, summary, humanized_summary, structured_data, timestamp)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
    [
      entry.id,
      entry.type || '',
      entry.title || '',
      entry.originalText || '',
      entry.summary || '',
      entry.humanizedSummary ?? null,
      JSON.stringify(entry.structuredData ?? {}),
      entry.timestamp,
    ]
  );
}

async function historyUpdateSummary(id, summary) {
  await getDb();
  run('UPDATE history SET summary = ? WHERE id = ?', [summary, id]);
}

async function historyDelete(id) {
  await getDb();
  run('DELETE FROM history WHERE id = ?', [id]);
}

async function historyClear() {
  await getDb();
  run('DELETE FROM history');
}

function rowToNewsSummary(row) {
  return {
    id: row.id,
    type: row.type,
    title: row.title,
    originalText: row.original_text,
    summary: row.summary,
    humanizedSummary: row.humanized_summary ?? undefined,
    structuredData: JSON.parse(row.structured_data || '{}'),
    timestamp: row.timestamp,
  };
}

// ── Backgrounds ───────────────────────────────────────────────────────────────

async function backgroundsGetAll() {
  await getDb();
  return queryAll('SELECT * FROM backgrounds ORDER BY name ASC');
}

async function backgroundUpsert(bg) {
  await getDb();
  run(
    `INSERT OR REPLACE INTO backgrounds (id, name, mechanism, indications, competitors, notes)
     VALUES (?, ?, ?, ?, ?, ?)`,
    [bg.id, bg.name || '', bg.mechanism || '', bg.indications || '', bg.competitors || '', bg.notes || '']
  );
}

async function backgroundDelete(id) {
  await getDb();
  run('DELETE FROM backgrounds WHERE id = ?', [id]);
}

// ── Settings ──────────────────────────────────────────────────────────────────

async function settingsGet() {
  await getDb();
  const row = queryOne('SELECT * FROM settings WHERE id = 1');
  if (!row) return null;
  return {
    useLocalModel: row.use_local_model === 1,
    provider: row.provider || 'gemini',
    localEndpoint: row.local_endpoint,
    localModelName: row.local_model_name,
    openAIApiKey: row.openai_api_key || undefined,
    openAIModelName: row.openai_model_name || undefined,
  };
}

async function settingsSave(s) {
  await getDb();
  run(
    `INSERT INTO settings
       (id, use_local_model, provider, local_endpoint, local_model_name, openai_api_key, openai_model_name)
     VALUES (1, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(id) DO UPDATE SET
       use_local_model   = excluded.use_local_model,
       provider          = excluded.provider,
       local_endpoint    = excluded.local_endpoint,
       local_model_name  = excluded.local_model_name,
       openai_api_key    = excluded.openai_api_key,
       openai_model_name = excluded.openai_model_name`,
    [
      s.useLocalModel ? 1 : 0,
      s.provider ?? 'gemini',
      s.localEndpoint ?? 'http://localhost:11434/v1/chat/completions',
      s.localModelName ?? 'llama3',
      s.openAIApiKey ?? '',
      s.openAIModelName ?? 'gpt-4o-mini',
    ]
  );
}

// ── Templates (custom only) ───────────────────────────────────────────────────

async function templatesGetAll() {
  await getDb();
  // Returns custom templates AND edited overrides of default templates.
  // The renderer merges these over the file-based defaults by matching id.
  return queryAll('SELECT * FROM templates').map(rowToTemplate);
}

async function templateUpsert(t) {
  await getDb();
  run(
    `INSERT OR REPLACE INTO templates (id, label, structure, prompt_guide, prompt_mode, is_default)
     VALUES (?, ?, ?, ?, ?, ?)`,
    [t.id, t.label || '', t.structure || '', t.promptGuide ?? null, t.promptMode ?? null, t.isDefault ? 1 : 0]
  );
}

async function templateDelete(id) {
  await getDb();
  run('DELETE FROM templates WHERE id = ?', [id]);
}

function rowToTemplate(row) {
  return {
    id: row.id,
    label: row.label,
    structure: row.structure,
    promptGuide: row.prompt_guide ?? undefined,
    promptMode: row.prompt_mode ?? undefined,
    isDefault: row.is_default === 1,
  };
}

// ── Meta (generic key/value store) ────────────────────────────────────────────

async function metaGet(key) {
  await getDb();
  const row = queryOne('SELECT value FROM meta WHERE key = ?', [key]);
  return row ? row.value : null;
}

async function metaSet(key, value) {
  await getDb();
  run('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)', [key, value]);
}

// ── Doc Overrides ─────────────────────────────────────────────────────────────

async function docOverridesGetAll() {
  await getDb();
  return queryAll('SELECT * FROM doc_overrides ORDER BY company_name ASC');
}

async function docOverrideUpsert(companyName, content) {
  await getDb();
  run(
    `INSERT OR REPLACE INTO doc_overrides (company_name, content, updated_at) VALUES (?, ?, ?)`,
    [companyName, content, new Date().toISOString()]
  );
}

async function docOverrideDelete(companyName) {
  await getDb();
  run('DELETE FROM doc_overrides WHERE company_name = ?', [companyName]);
}

// ── Humanization Templates ────────────────────────────────────────────────────

async function humanizationTemplatesGetAll() {
  await getDb();
  return queryAll('SELECT * FROM humanization_templates').map(rowToHumanizationTemplate);
}

async function humanizationTemplateUpsert(t) {
  await getDb();
  const { id, label, writingExamples, isDefault, ...config } = t;
  run(
    `INSERT OR REPLACE INTO humanization_templates (id, label, config_json, examples_json, is_default)
     VALUES (?, ?, ?, ?, ?)`,
    [id, label || '', JSON.stringify(config), JSON.stringify(writingExamples ?? []), isDefault ? 1 : 0]
  );
}

async function humanizationTemplateDelete(id) {
  await getDb();
  run('DELETE FROM humanization_templates WHERE id = ?', [id]);
}

function rowToHumanizationTemplate(row) {
  const config = JSON.parse(row.config_json || '{}');
  return {
    id: row.id,
    label: row.label,
    ...config,
    writingExamples: JSON.parse(row.examples_json || '[]'),
    isDefault: row.is_default === 1,
  };
}

// ── Migration flag ────────────────────────────────────────────────────────────

async function isMigrationDone() {
  await getDb();
  const row = queryOne("SELECT value FROM meta WHERE key = 'localStorage_migrated'");
  return row?.value === 'true';
}

async function setMigrationDone() {
  await getDb();
  run("INSERT OR REPLACE INTO meta (key, value) VALUES ('localStorage_migrated', 'true')");
}

module.exports = {
  metaGet,
  metaSet,
  historyGetAll,
  historyInsert,
  historyUpdateSummary,
  historyDelete,
  historyClear,
  backgroundsGetAll,
  backgroundUpsert,
  backgroundDelete,
  settingsGet,
  settingsSave,
  templatesGetAll,
  templateUpsert,
  templateDelete,
  humanizationTemplatesGetAll,
  humanizationTemplateUpsert,
  humanizationTemplateDelete,
  isMigrationDone,
  setMigrationDone,
  docOverridesGetAll,
  docOverrideUpsert,
  docOverrideDelete,
};
