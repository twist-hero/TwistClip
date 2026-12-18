/**
 * Native application menu.
 *
 * A desktop product is expected to answer Alt, F10 and the standard Windows
 * accelerators. The menu is also the only place a keyboard-only user can reach
 * update checks and diagnostics, so it is wired to the same IPC actions the UI
 * uses rather than to a parallel code path.
 */
import { Menu, app, shell, type MenuItemConstructorOptions, type BrowserWindow } from 'electron';
import { join } from 'node:path';

export interface MenuDeps {
  send: (action: string) => void;
  checkForUpdates: () => void;
  openDataDir: () => void;
  dataDir: string;
  getWindow: () => BrowserWindow | null;
}

export function buildMenu(deps: MenuDeps): Menu {
  const isMac = process.platform === 'darwin';
  const dev = !app.isPackaged;

  const template: MenuItemConstructorOptions[] = [
    ...(isMac
      ? ([
          {
            label: app.name,
            submenu: [
              { role: 'about' },
              { type: 'separator' },
              { label: 'Check for Updates…', click: deps.checkForUpdates },
              { type: 'separator' },
              { role: 'hide' },
              { role: 'hideOthers' },
              { role: 'unhide' },
              { type: 'separator' },
              { role: 'quit' },
            ],
          },
        ] as MenuItemConstructorOptions[])
      : []),
    {
      label: '&File',
      submenu: [
        {
          label: 'New project…',
          accelerator: 'CmdOrCtrl+N',
          click: () => deps.send('new-project'),
        },
        {
          label: 'Import video…',
          accelerator: 'CmdOrCtrl+I',
          click: () => deps.send('import-video'),
        },
        { type: 'separator' },
        {
          label: 'Open data folder',
          click: () => deps.openDataDir(),
        },
        { type: 'separator' },
        isMac ? { role: 'close' } : { role: 'quit', accelerator: 'Alt+F4' },
      ],
    },
    {
      label: '&Edit',
      submenu: [
        { role: 'undo' },
        { role: 'redo' },
        { type: 'separator' },
        { role: 'cut' },
        { role: 'copy' },
        { role: 'paste' },
        { role: 'selectAll' },
        { type: 'separator' },
        {
          label: 'Command palette…',
          accelerator: 'CmdOrCtrl+K',
          click: () => deps.send('command-palette'),
        },
      ],
    },
    {
      label: '&View',
      submenu: [
        { label: 'Home', accelerator: 'CmdOrCtrl+1', click: () => deps.send('go:/home') },
        { label: 'Create', accelerator: 'CmdOrCtrl+2', click: () => deps.send('go:/create') },
        { label: 'Projects', accelerator: 'CmdOrCtrl+3', click: () => deps.send('go:/projects') },
        { label: 'AI Studio', accelerator: 'CmdOrCtrl+4', click: () => deps.send('go:/studio') },
        { label: 'Video Editor', accelerator: 'CmdOrCtrl+5', click: () => deps.send('go:/editor') },
        { label: 'Captions', accelerator: 'CmdOrCtrl+6', click: () => deps.send('go:/captions') },
        { type: 'separator' },
        { label: 'Toggle theme', accelerator: 'CmdOrCtrl+Shift+L', click: () => deps.send('toggle-theme') },
        { type: 'separator' },
        { role: 'reload' },
        { role: 'forceReload' },
        ...(dev ? ([{ role: 'toggleDevTools' }] as MenuItemConstructorOptions[]) : []),
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
      ],
    },
    {
      label: '&Window',
      submenu: [
        { role: 'minimize' },
        { role: 'zoom' },
        { type: 'separator' },
        { role: 'front' },
      ],
    },
    {
      label: '&Help',
      submenu: [
        { label: 'Keyboard shortcuts', accelerator: 'F1', click: () => deps.send('go:/help') },
        {
          label: 'TWISTCLIP documentation',
          click: () => void shell.openExternal('https://twistclip.app/docs'),
        },
        { type: 'separator' },
        { label: 'Check for Updates…', click: deps.checkForUpdates },
        { label: 'Open logs folder', click: () => deps.send('open-logs') },
        {
          label: 'Reveal data folder',
          click: () => void shell.openPath(join(deps.dataDir)),
        },
        { type: 'separator' },
        { label: `Version ${app.getVersion()}`, enabled: false },
      ],
    },
  ];

  return Menu.buildFromTemplate(template);
}
