/**
 * Main process entry.
 *
 * Boot order matters and is deliberate:
 *
 *   scheme privileges  -> before ready, or Chromium ignores them
 *   single instance    -> a second launch focuses the first window
 *   logging            -> so every later failure is on disk
 *   window             -> immediately, so the user sees the shell while the
 *                         engine is still warming up
 *   engine             -> supervised, concurrently
 *
 * The window never waits for the engine. A slow disk must not look like a
 * broken application.
 */
import { app, BrowserWindow, Menu, nativeTheme, session } from 'electron';
import { join } from 'node:path';
import { writeFileSync } from 'node:fs';
import type { AppInfo, DesktopPrefs, UpdateState } from '@shared/ipc';
import { registerAppScheme, installAppProtocol } from './protocol';
import { EngineSupervisor } from './engine';
import { applySessionPermissions, createMainWindow, getMainWindow } from './window';
import { registerIpc, broadcast, applyThemeSideEffects } from './ipc';
import { buildMenu } from './menu';
import { createTray, destroyTray } from './tray';
import { UpdateService } from './updater';
import { initLogging, logger } from './log';
import { dataRoot, logsDir, devRepoRoot } from './paths';
import { readPrefs, writePrefs } from './store';

registerAppScheme();

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.setAppUserModelId('app.twistclip.desktop');
  app.on('second-instance', () => {
    const window = getMainWindow();
    if (window) {
      if (window.isMinimized()) window.restore();
      window.show();
      window.focus();
    }
  });

  void main();
}

async function main(): Promise<void> {
  initLogging();

  process.on('uncaughtException', (error) => {
    logger.error('uncaught exception', error);
  });
  process.on('unhandledRejection', (reason) => {
    logger.error('unhandled rejection', reason);
  });

  await app.whenReady();

  const prefs = readPrefs();
  nativeTheme.themeSource = prefs.theme === 'light' ? 'light' : prefs.theme === 'dark' ? 'dark' : 'system';

  const info: AppInfo = {
    name: 'TWISTCLIP',
    version: app.getVersion(),
    electron: process.versions.electron ?? '',
    chrome: process.versions.chrome ?? '',
    node: process.versions.node ?? '',
    platform: process.platform,
    arch: process.arch,
    isPackaged: app.isPackaged,
    dataDir: dataRoot(),
    logsDir: logsDir(),
    channel: prefs.channel,
  };

  // The renderer is a built directory on disk: `out/renderer` beside `out/main`.
  installAppProtocol(join(__dirname, '..', 'renderer'));
  applySessionPermissions();

  // No <webview>, no nested BrowserWindows from page content, no navigation.
  app.on('web-contents-created', (_event, contents) => {
    contents.on('will-attach-webview', (event) => event.preventDefault());
    contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  });

  const engine = new EngineSupervisor();
  const updates = new UpdateService();

  const smokePath = smokeTarget();
  const window = createMainWindow({
    engineBaseUrl: () => engine.getStatus().baseUrl,
    token: engine.getToken(),
    show: smokePath === null,
  });

  registerIpc({
    engine,
    updates,
    info,
    onPrefsChanged: (next: DesktopPrefs) => {
      nativeTheme.themeSource =
        next.theme === 'light' ? 'light' : next.theme === 'dark' ? 'dark' : 'system';
      applyThemeSideEffects(next);
      broadcast('app:notice', { kind: 'info', message: 'Preferences saved.' });
    },
  });

  engine.onStatus((status) => broadcast('engine:status', status));
  updates.onState((state: UpdateState) => broadcast('updates:state', state));

  const dispatchMenu = (action: string): void => {
    const target = getMainWindow();
    if (!target) return;
    if (action.startsWith('go:')) {
      target.webContents.send('app:menu', { action });
      return;
    }
    if (action === 'open-logs') {
      void import('electron').then(({ shell }) => shell.openPath(logsDir()));
      return;
    }
    if (action === 'toggle-theme') {
      const current = readPrefs();
      const next = current.theme === 'light' ? 'dark' : 'light';
      const saved = writePrefs({ theme: next });
      nativeTheme.themeSource = next;
      applyThemeSideEffects(saved);
      target.webContents.send('app:menu', { action: `theme:${next}` });
      return;
    }
    target.webContents.send('app:menu', { action });
  };

  Menu.setApplicationMenu(
    buildMenu({
      send: dispatchMenu,
      checkForUpdates: () => void updates.check(),
      openDataDir: () => {
        void import('electron').then(({ shell }) => shell.openPath(dataRoot()));
      },
      dataDir: dataRoot(),
      getWindow: getMainWindow,
    }),
  );

  createTray({
    show: () => {
      const target = getMainWindow();
      if (!target) return;
      target.show();
      target.focus();
    },
    newProject: () => dispatchMenu('new-project'),
    checkForUpdates: () => void updates.check(),
    quit: () => app.quit(),
  });

  // Engine start is intentionally not awaited: the shell is already painting.
  void engine.start().catch((error: unknown) => {
    logger.error('engine failed to start', error);
  });

  app.on('window-all-closed', () => {
    app.quit();
  });

  let shuttingDown = false;
  app.on('before-quit', (event) => {
    if (shuttingDown) return;
    shuttingDown = true;
    event.preventDefault();
    destroyTray();
    void engine.stop().finally(() => {
      app.exit(0);
    });
  });

  if (smokePath) {
    await runSmoke(window, engine, smokePath);
  }
}

/**
 * The smoke harness proves the app starts, not that it compiled.
 *
 *   TWISTCLIP_SMOKE=<out.png> npm run smoke
 *
 * It waits for the first paint, then for the engine (bounded), captures the
 * window and writes a JSON report beside the PNG. Exit code is 0 only when both
 * the paint and a ready engine were observed.
 */
function smokeTarget(): string | null {
  const fromEnv = process.env.TWISTCLIP_SMOKE;
  if (fromEnv && fromEnv.trim()) return fromEnv.trim();
  if (process.argv.includes('--smoke')) return join(process.cwd(), 'smoke.png');
  return null;
}

async function runSmoke(
  window: BrowserWindow,
  engine: EngineSupervisor,
  target: string,
): Promise<void> {
  const report: Record<string, unknown> = {
    startedAt: new Date().toISOString(),
    version: app.getVersion(),
    electron: process.versions.electron,
  };
  try {
    await new Promise<void>((resolve) => {
      if (!window.webContents.isLoading()) return resolve();
      window.webContents.once('did-finish-load', () => resolve());
    });
    // Give the renderer one animation frame plus its first data fetch.
    await new Promise((resolve) => setTimeout(resolve, 2500));

    const deadline = Date.now() + 40_000;
    while (engine.getStatus().state !== 'ready' && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 250));
    }

    const image = await window.webContents.capturePage();
    writeFileSync(target, image.toPNG());

    const status = engine.getStatus();
    report.engine = status;
    report.painted = image.getSize().width > 0;
    report.ok = status.state === 'ready' && report.painted === true;
    writeFileSync(target.replace(/\.png$/i, '') + '.json', JSON.stringify(report, null, 2), 'utf8');
    logger.info('smoke report', report);
    app.exit(report.ok ? 0 : 1);
  } catch (error) {
    logger.error('smoke failed', error);
    report.ok = false;
    report.error = error instanceof Error ? error.message : String(error);
    try {
      writeFileSync(target.replace(/\.png$/i, '') + '.json', JSON.stringify(report, null, 2), 'utf8');
    } catch {
      /* nothing else to do */
    }
    app.exit(1);
  }
}

// Keep the session referenced so tree-shaking cannot drop the import that
// installs default-session behaviour before a window exists.
void session;
void devRepoRoot;
