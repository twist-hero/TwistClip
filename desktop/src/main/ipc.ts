/**
 * IPC handlers.
 *
 * Every handler validates its own input. The renderer is sandboxed and typed,
 * but "the renderer is ours" is not a security argument — a compromised renderer
 * is exactly the threat model this boundary exists for. A wrong shape is
 * rejected here, before any filesystem or shell call.
 */
import { app, BrowserWindow, dialog, ipcMain, shell } from 'electron';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { basename, extname, isAbsolute, join, normalize, sep } from 'node:path';
import { z } from 'zod';
import type {
  AppInfo,
  DesktopPrefs,
  EngineLogLine,
  EngineStatus,
  SaveResult,
  UpdateChannel,
  UpdateState,
  WindowState,
} from '@shared/ipc';
import type { EngineSupervisor } from './engine';
import type { UpdateService } from './updater';
import { readPrefs, writePrefs } from './store';
import { dataRoot, logsDir } from './paths';
import { getMainWindow, updateTitleBarTheme } from './window';
import { logger } from './log';

const ThemeSchema = z.enum(['dark', 'light', 'system']);
const ChannelSchema = z.enum(['stable', 'beta', 'dev']);

const PrefsPatchSchema = z
  .object({
    theme: ThemeSchema.optional(),
    channel: ChannelSchema.optional(),
    lastRoute: z.string().max(200).optional(),
    window: z
      .object({
        width: z.number().int().min(900).max(10000),
        height: z.number().int().min(600).max(10000),
        x: z.number().int().nullable(),
        y: z.number().int().nullable(),
        maximised: z.boolean(),
      })
      .optional(),
    reduceMotion: z.boolean().optional(),
  })
  .strict();

const SaveTextSchema = z.object({
  suggestedName: z.string().min(1).max(200),
  content: z.string().max(20_000_000),
});

const UrlSchema = z.object({ url: z.string().url().max(2000) });
const PathSchema = z.object({ path: z.string().min(1).max(4096) });
const ChannelRequestSchema = z.object({ channel: ChannelSchema });
const LinesSchema = z.object({ lines: z.number().int().min(1).max(2000).optional() });

export interface IpcDeps {
  engine: EngineSupervisor;
  updates: UpdateService;
  info: AppInfo;
  onPrefsChanged: (prefs: DesktopPrefs) => void;
}

function guard<T>(schema: z.ZodType<T>, payload: unknown): T {
  const result = schema.safeParse(payload);
  if (!result.success) {
    throw new Error(`Invalid IPC payload: ${result.error.issues[0]?.message ?? 'unknown'}`);
  }
  return result.data;
}

function windowState(window: BrowserWindow): WindowState {
  return {
    maximised: window.isMaximized(),
    fullscreen: window.isFullScreen(),
    focused: window.isFocused(),
  };
}

/** Only paths inside the app's own data root may be revealed from the UI. */
function isInsideDataRoot(candidate: string): boolean {
  const root = normalize(dataRoot());
  const target = normalize(candidate);
  return target === root || target.startsWith(root + sep);
}

function tailLogFile(lines: number): EngineLogLine[] {
  const file = join(logsDir(), 'desktop.log');
  if (!existsSync(file)) return [];
  try {
    const raw = readFileSync(file, 'utf8');
    const parts = raw.split(/\r?\n/).filter(Boolean);
    return parts.slice(-lines).map((text) => ({ at: Date.now(), stream: 'stdout' as const, text }));
  } catch {
    return [];
  }
}

export function registerIpc(deps: IpcDeps): void {
  const { engine, updates } = deps;

  ipcMain.handle('app:info', () => deps.info);

  ipcMain.handle('app:prefs', () => readPrefs());

  ipcMain.handle('app:set-prefs', (_event, payload: unknown) => {
    const patch = guard(PrefsPatchSchema, payload);
    const next = writePrefs(patch as Partial<DesktopPrefs>);
    deps.onPrefsChanged(next);
    return next;
  });

  ipcMain.handle('app:open-data-dir', async () => {
    const result = await shell.openPath(dataRoot());
    return { opened: result === '' };
  });

  ipcMain.handle('app:open-logs-dir', async () => {
    const result = await shell.openPath(logsDir());
    return { opened: result === '' };
  });

  ipcMain.handle('app:reveal-file', (_event, payload: unknown) => {
    const { path } = guard(PathSchema, payload);
    if (!isAbsolute(path) || !isInsideDataRoot(path)) {
      throw new Error('Only files inside the TWISTCLIP data folder can be revealed.');
    }
    shell.showItemInFolder(path);
    return { opened: true };
  });

  ipcMain.handle('engine:status', (): EngineStatus => engine.getStatus());
  ipcMain.handle('engine:restart', async (): Promise<EngineStatus> => engine.restart());

  ipcMain.handle('dialog:pick-video', async (): Promise<string[]> => {
    const window = getMainWindow();
    const result = await dialog.showOpenDialog(window ?? undefined, {
      title: 'Import video',
      properties: ['openFile', 'multiSelections'],
      filters: [
        { name: 'Video', extensions: ['mp4', 'mov', 'mkv', 'webm', 'm4v', 'avi'] },
        { name: 'All files', extensions: ['*'] },
      ],
    });
    return result.canceled ? [] : result.filePaths;
  });

  ipcMain.handle('dialog:pick-asset', async (): Promise<string[]> => {
    const window = getMainWindow();
    const result = await dialog.showOpenDialog(window ?? undefined, {
      title: 'Add to asset library',
      properties: ['openFile', 'multiSelections'],
      filters: [
        { name: 'Brand assets', extensions: ['png', 'jpg', 'jpeg', 'webp', 'svg', 'mp3', 'wav', 'm4a', 'ttf', 'otf'] },
        { name: 'All files', extensions: ['*'] },
      ],
    });
    return result.canceled ? [] : result.filePaths;
  });

  ipcMain.handle('dialog:pick-folder', async (): Promise<string | null> => {
    const window = getMainWindow();
    const result = await dialog.showOpenDialog(window ?? undefined, {
      title: 'Choose a folder',
      properties: ['openDirectory', 'createDirectory'],
    });
    return result.canceled || !result.filePaths[0] ? null : result.filePaths[0];
  });

  ipcMain.handle('dialog:save-text', async (_event, payload: unknown): Promise<SaveResult> => {
    const { suggestedName, content } = guard(SaveTextSchema, payload);
    const safeName = basename(suggestedName).replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_');
    const extension = extname(safeName).replace('.', '');
    const window = getMainWindow();
    const result = await dialog.showSaveDialog(window ?? undefined, {
      title: 'Save',
      defaultPath: join(app.getPath('documents'), safeName),
      filters: extension
        ? [
            { name: extension.toUpperCase(), extensions: [extension] },
            { name: 'All files', extensions: ['*'] },
          ]
        : [{ name: 'All files', extensions: ['*'] }],
    });
    if (result.canceled || !result.filePath) return { saved: false, path: null };
    try {
      writeFileSync(result.filePath, '\ufeff' + content, 'utf8');
      return { saved: true, path: result.filePath };
    } catch (error) {
      logger.warn('save-text failed', error);
      return { saved: false, path: null };
    }
  });

  ipcMain.handle('shell:open-external', async (_event, payload: unknown) => {
    const { url } = guard(UrlSchema, payload);
    if (!/^https:\/\//i.test(url)) {
      throw new Error('Only https links open outside the app.');
    }
    await shell.openExternal(url);
    return { opened: true };
  });

  ipcMain.handle('window:state', () => {
    const window = getMainWindow();
    return window ? windowState(window) : { maximised: false, fullscreen: false, focused: false };
  });

  ipcMain.handle('window:minimise', () => {
    const window = getMainWindow();
    window?.minimize();
    return window ? windowState(window) : { maximised: false, fullscreen: false, focused: false };
  });

  ipcMain.handle('window:maximise', () => {
    const window = getMainWindow();
    if (window) {
      if (window.isMaximized()) window.unmaximize();
      else window.maximize();
    }
    return window ? windowState(window) : { maximised: false, fullscreen: false, focused: false };
  });

  ipcMain.handle('window:close', () => {
    getMainWindow()?.close();
    return { closed: true };
  });

  ipcMain.handle('updates:state', (): UpdateState => updates.getState());
  ipcMain.handle('updates:check', async (): Promise<UpdateState> => updates.check());
  ipcMain.handle('updates:download', async (): Promise<UpdateState> => updates.download());
  ipcMain.handle('updates:install', () => updates.install());
  ipcMain.handle('updates:channel', (_event, payload: unknown): UpdateState => {
    const { channel } = guard(ChannelRequestSchema, payload);
    const next = updates.setChannel(channel as UpdateChannel);
    writePrefs({ channel });
    return next;
  });

  ipcMain.handle('logs:tail', (_event, payload: unknown): EngineLogLine[] => {
    const { lines } = guard(LinesSchema.optional().default({}), payload);
    const fromFile = tailLogFile(lines ?? 200);
    if (fromFile.length) return fromFile;
    return engine.getStatus().tail.map((text) => ({ at: Date.now(), stream: 'stderr' as const, text }));
  });
}

/** Push helpers used by index.ts. */
export function broadcast(channel: string, payload: unknown): void {
  for (const window of BrowserWindow.getAllWindows()) {
    if (!window.isDestroyed()) window.webContents.send(channel, payload);
  }
}

export function applyThemeSideEffects(prefs: DesktopPrefs): void {
  updateTitleBarTheme(prefs.theme !== 'light');
}
