/**
 * Window creation, session hardening and geometry persistence.
 *
 * The token is attached here, on the network path, and nowhere else. The
 * renderer never sees it: not in `window.twistclip`, not in `localStorage`, not
 * in a `fetch` header it composed. It exists only inside this process's memory
 * and inside the engine's environment.
 */
import { BrowserWindow, session, shell, screen, app } from 'electron';
import { join } from 'node:path';
import { APP_ORIGIN } from './protocol';
import type { WindowState } from '@shared/ipc';
import { readPrefs, writePrefs } from './store';
import { logger } from './log';

export interface WindowDeps {
  /** Base URL of the running engine, or null while it is still starting. */
  engineBaseUrl: () => string | null;
  /** Per-launch bearer token. Never leaves the main process. */
  token: string;
  /** True when the window is a real app window; false for the smoke harness. */
  show: boolean;
}

let mainWindow: BrowserWindow | null = null;

export function getMainWindow(): BrowserWindow | null {
  return mainWindow;
}

function windowState(window: BrowserWindow): WindowState {
  return {
    maximised: window.isMaximized(),
    fullscreen: window.isFullScreen(),
    focused: window.isFocused(),
  };
}

function clampToDisplay(x: number, y: number): { x: number; y: number } {
  const displays = screen.getAllDisplays();
  const visible = displays.some((display) => {
    const { x: dx, y: dy, width, height } = display.workArea;
    // Require at least a 200x100 corner of the window to land on a real display,
    // otherwise a monitor that has since been unplugged strands the window.
    return x + 200 > dx && x < dx + width - 200 && y + 100 > dy && y < dy + height - 100;
  });
  if (visible) return { x, y };
  const primary = screen.getPrimaryDisplay().workArea;
  return {
    x: Math.round(primary.x + (primary.width - 1440) / 2),
    y: Math.round(primary.y + (primary.height - 920) / 2),
  };
}

export function applyEngineAuth(window: BrowserWindow, deps: WindowDeps): void {
  const ses = session.defaultSession;
  const isLocal = (url: string): boolean =>
    /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/i.test(url);

  ses.webRequest.onBeforeSendHeaders(
    { urls: ['http://127.0.0.1/*', 'http://localhost/*'] },
    (details, callback) => {
      const headers = { ...details.requestHeaders };
      const base = deps.engineBaseUrl();
      const fromThisWindow =
        details.webContentsId === undefined || details.webContentsId === window.webContents.id;
      const belongsToEngine = base ? details.url.startsWith(base) : isLocal(details.url);

      if (fromThisWindow && belongsToEngine && isLocal(details.url)) {
        if (!Object.keys(headers).some((key) => key.toLowerCase() === 'authorization')) {
          headers['Authorization'] = `Bearer ${deps.token}`;
        }
        // A cross-scheme request may arrive without an Origin. The engine's CORS
        // policy names the desktop origin explicitly, so supply it rather than
        // letting Chromium omit a header the server needs to answer correctly.
        if (!Object.keys(headers).some((key) => key.toLowerCase() === 'origin')) {
          headers['Origin'] = APP_ORIGIN;
        }
      }
      callback({ requestHeaders: headers });
    },
  );
}

export function applySessionPermissions(): void {
  const ses = session.defaultSession;
  const allowed = new Set(['clipboard-sanitized-write', 'clipboard-read']);
  ses.setPermissionRequestHandler((_contents, permission, callback) => {
    callback(allowed.has(permission));
  });
  ses.setPermissionCheckHandler((_contents, permission) => allowed.has(permission));
  // No device access, no notifications, no geolocation, no MIDI, no serial.
  ses.setDevicePermissionHandler(() => false);
}

export function createMainWindow(deps: WindowDeps): BrowserWindow {
  const prefs = readPrefs();
  const position = clampToDisplay(prefs.window.x ?? 0, prefs.window.y ?? 0);
  const dark = prefs.theme !== 'light';

  const window = new BrowserWindow({
    width: prefs.window.width,
    height: prefs.window.height,
    x: prefs.window.x === null ? undefined : position.x,
    y: prefs.window.y === null ? undefined : position.y,
    minWidth: 1040,
    minHeight: 680,
    show: false,
    backgroundColor: dark ? '#08080c' : '#f5f6f9',
    title: 'TWISTCLIP',
    titleBarStyle: 'hidden',
    titleBarOverlay: {
      color: dark ? '#08080c' : '#f5f6f9',
      symbolColor: dark ? '#dcdce6' : '#2a2a33',
      height: 44,
    },
    trafficLightPosition: { x: 14, y: 14 },
    webPreferences: {
      preload: join(__dirname, '../preload/index.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      nodeIntegrationInWorker: false,
      sandbox: true,
      webviewTag: false,
      spellcheck: false,
      devTools: !app.isPackaged,
      backgroundThrottling: false,
    },
  });

  mainWindow = window;

  applyEngineAuth(window, deps);

  window.once('ready-to-show', () => {
    if (prefs.window.maximised) window.maximize();
    if (deps.show) window.show();
  });

  const pushState = (): void => {
    if (!window.isDestroyed()) window.webContents.send('window:state', windowState(window));
  };
  for (const event of ['maximize', 'unmaximize', 'enter-full-screen', 'leave-full-screen', 'focus', 'blur'] as const) {
    window.on(event, pushState);
  }

  const saveGeometry = (): void => {
    if (window.isDestroyed()) return;
    const bounds = window.getNormalBounds();
    writePrefs({
      window: {
        width: bounds.width,
        height: bounds.height,
        x: bounds.x,
        y: bounds.y,
        maximised: window.isMaximized(),
      },
    });
  };
  window.on('resize', saveGeometry);
  window.on('move', saveGeometry);
  window.on('close', saveGeometry);
  window.on('closed', () => {
    mainWindow = null;
  });

  window.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https:\/\//i.test(url)) {
      void shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  window.webContents.on('will-navigate', (event, url) => {
    const devUrl = process.env.ELECTRON_RENDERER_URL;
    const sameDev = devUrl ? url.startsWith(devUrl) : false;
    const sameApp = url.startsWith(`${APP_ORIGIN}/`);
    if (!sameApp && !sameDev) {
      event.preventDefault();
      if (/^https:\/\//i.test(url)) void shell.openExternal(url);
    }
  });

  window.webContents.on('render-process-gone', (_event, details) => {
    logger.error('renderer gone', details);
    if (!deps.show) return;
    window.webContents.reload();
  });

  const devUrl = process.env.ELECTRON_RENDERER_URL;
  if (devUrl) {
    void window.loadURL(devUrl);
  } else {
    void window.loadURL(`${APP_ORIGIN}/index.html`);
  }

  return window;
}

export function updateTitleBarTheme(dark: boolean): void {
  const window = mainWindow;
  if (!window || window.isDestroyed()) return;
  try {
    window.setTitleBarOverlay({
      color: dark ? '#08080c' : '#f5f6f9',
      symbolColor: dark ? '#dcdce6' : '#2a2a33',
      height: 44,
    });
  } catch (error) {
    logger.warn('title bar overlay update failed', error);
  }
}
