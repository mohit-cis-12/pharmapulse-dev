const { app, BrowserWindow, ipcMain } = require('electron');
const path = require('path');

function registerIpcHandlers() {
  const db = require('./database.cjs');

  // History
  ipcMain.handle('db:history:getAll',        ()           => db.historyGetAll());
  ipcMain.handle('db:history:insert',        (_e, entry)  => db.historyInsert(entry));
  ipcMain.handle('db:history:updateSummary', (_e, id, s)  => db.historyUpdateSummary(id, s));
  ipcMain.handle('db:history:delete',        (_e, id)     => db.historyDelete(id));
  ipcMain.handle('db:history:clear',         ()           => db.historyClear());

  // Backgrounds
  ipcMain.handle('db:backgrounds:getAll',    ()           => db.backgroundsGetAll());
  ipcMain.handle('db:backgrounds:upsert',    (_e, bg)     => db.backgroundUpsert(bg));
  ipcMain.handle('db:backgrounds:delete',    (_e, id)     => db.backgroundDelete(id));

  // Settings
  ipcMain.handle('db:settings:get',          ()           => db.settingsGet());
  ipcMain.handle('db:settings:save',         (_e, s)      => db.settingsSave(s));

  // Templates
  ipcMain.handle('db:templates:getAll',      ()           => db.templatesGetAll());
  ipcMain.handle('db:templates:upsert',      (_e, t)      => db.templateUpsert(t));
  ipcMain.handle('db:templates:delete',      (_e, id)     => db.templateDelete(id));

  // Meta (generic key/value)
  ipcMain.handle('db:meta:get',              (_e, key)    => db.metaGet(key));
  ipcMain.handle('db:meta:set',              (_e, k, v)   => db.metaSet(k, v));

  // Migration
  ipcMain.handle('db:migration:isDone',      ()           => db.isMigrationDone());
  ipcMain.handle('db:migration:setDone',     ()           => db.setMigrationDone());

  // Doc Overrides
  ipcMain.handle('db:docOverrides:getAll',  ()                  => db.docOverridesGetAll());
  ipcMain.handle('db:docOverrides:upsert',  (_e, name, content) => db.docOverrideUpsert(name, content));
  ipcMain.handle('db:docOverrides:delete',  (_e, name)          => db.docOverrideDelete(name));

  // Humanization Templates
  ipcMain.handle('db:humanizationTemplates:getAll',  ()        => db.humanizationTemplatesGetAll());
  ipcMain.handle('db:humanizationTemplates:upsert',  (_e, t)   => db.humanizationTemplateUpsert(t));
  ipcMain.handle('db:humanizationTemplates:delete',  (_e, id)  => db.humanizationTemplateDelete(id));
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1280,
    height: 800,
    autoHideMenuBar: true,
    webPreferences: {
      nodeIntegration: true,
      contextIsolation: false,
    },
  });

  const isDev = !app.isPackaged;

  if (isDev) {
    win.loadURL('http://localhost:3000');
  } else {
    win.loadFile(path.join(__dirname, 'dist', 'index.html'));
  }
}

app.whenReady().then(() => {
  registerIpcHandlers();
  createWindow();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    createWindow();
  }
});
