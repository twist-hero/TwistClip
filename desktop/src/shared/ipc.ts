/**
 * The one allowed surface between the renderer and the main process.
 *
 * Every channel is a fixed string with a declared request and response type.
 * There is no `invoke(channel, payload)` escape hatch in the preload: a renderer
 * that could name its own channel could reach any handler the main process has
 * ever registered. Adding capability means adding a line here.
 */

export type ThemeMode = 'dark' | 'light' | 'system';
export type UpdateChannel = 'stable' | 'beta' | 'dev';

export interface AppInfo {
  name: string;
  version: string;
  electron: string;
  chrome: string;
  node: string;
  platform: string;
  arch: string;
  isPackaged: boolean;
  dataDir: string;
  logsDir: string;
  channel: UpdateChannel;
}

export type EngineState = 'starting' | 'ready' | 'restarting' | 'failed' | 'stopped';

export interface EngineStatus {
  state: EngineState;
  baseUrl: string | null;
  port: number | null;
  pid: number | null;
  version: string | null;
  attempts: number;
  lastError: string | null;
  /** Last 40 stderr lines, kept in memory for the diagnostic card. */
  tail: string[];
}

export interface DesktopPrefs {
  theme: ThemeMode;
  channel: UpdateChannel;
  lastRoute: string;
  window: { width: number; height: number; x: number | null; y: number | null; maximised: boolean };
  reduceMotion: boolean;
}

export interface UpdateState {
  channel: UpdateChannel;
  status:
    | 'idle'
    | 'checking'
    | 'available'
    | 'not-available'
    | 'downloading'
    | 'downloaded'
    | 'error';
  version: string | null;
  currentVersion: string;
  releaseName: string | null;
  releaseNotes: string | null;
  releaseDate: string | null;
  percent: number;
  bytesPerSecond: number;
  transferred: number;
  total: number;
  message: string | null;
  checkedAt: number | null;
}

export interface WindowState {
  maximised: boolean;
  fullscreen: boolean;
  focused: boolean;
}

export interface SaveResult {
  saved: boolean;
  path: string | null;
}

export interface EngineLogLine {
  at: number;
  stream: 'stdout' | 'stderr';
  text: string;
}

/** Request/response pairs, keyed by channel. */
export interface IpcContract {
  'app:info': { request: void; response: AppInfo };
  'app:prefs': { request: void; response: DesktopPrefs };
  'app:set-prefs': { request: Partial<DesktopPrefs>; response: DesktopPrefs };
  'app:open-data-dir': { request: void; response: { opened: boolean } };
  'app:open-logs-dir': { request: void; response: { opened: boolean } };
  'app:reveal-file': { request: { path: string }; response: { opened: boolean } };

  'engine:status': { request: void; response: EngineStatus };
  'engine:restart': { request: void; response: EngineStatus };

  'dialog:pick-video': { request: void; response: string[] };
  'dialog:pick-asset': { request: void; response: string[] };
  'dialog:pick-folder': { request: void; response: string | null };
  'dialog:save-text': {
    request: { suggestedName: string; content: string };
    response: SaveResult;
  };

  'shell:open-external': { request: { url: string }; response: { opened: boolean } };

  'window:state': { request: void; response: WindowState };
  'window:minimise': { request: void; response: WindowState };
  'window:maximise': { request: void; response: WindowState };
  'window:close': { request: void; response: { closed: boolean } };

  'updates:state': { request: void; response: UpdateState };
  'updates:check': { request: void; response: UpdateState };
  'updates:download': { request: void; response: UpdateState };
  'updates:install': { request: void; response: { installed: boolean } };
  'updates:channel': { request: { channel: UpdateChannel }; response: UpdateState };

  'logs:tail': { request: { lines?: number }; response: EngineLogLine[] };
}

export type IpcChannel = keyof IpcContract;
export type IpcRequest<C extends IpcChannel> = IpcContract[C]['request'];
export type IpcResponse<C extends IpcChannel> = IpcContract[C]['response'];

/** Main -> renderer pushes. */
export interface IpcEvents {
  'engine:status': EngineStatus;
  'updates:state': UpdateState;
  'window:state': WindowState;
  'app:menu': { action: string };
  'app:notice': { kind: 'info' | 'warn' | 'error'; message: string };
}

export type IpcEventName = keyof IpcEvents;

/** The object exposed as `window.twistclip` by the preload. */
export interface TwistclipBridge {
  info(): Promise<AppInfo>;
  prefs(): Promise<DesktopPrefs>;
  setPrefs(next: Partial<DesktopPrefs>): Promise<DesktopPrefs>;
  openDataDir(): Promise<{ opened: boolean }>;
  openLogsDir(): Promise<{ opened: boolean }>;
  revealFile(path: string): Promise<{ opened: boolean }>;

  engineStatus(): Promise<EngineStatus>;
  restartEngine(): Promise<EngineStatus>;
  engineLogTail(lines?: number): Promise<EngineLogLine[]>;

  pickVideo(): Promise<string[]>;
  pickAsset(): Promise<string[]>;
  pickFolder(): Promise<string | null>;
  saveText(suggestedName: string, content: string): Promise<SaveResult>;

  openExternal(url: string): Promise<{ opened: boolean }>;

  windowState(): Promise<WindowState>;
  minimise(): Promise<WindowState>;
  maximise(): Promise<WindowState>;
  close(): Promise<{ closed: boolean }>;

  updateState(): Promise<UpdateState>;
  checkForUpdates(): Promise<UpdateState>;
  downloadUpdate(): Promise<UpdateState>;
  installUpdate(): Promise<{ installed: boolean }>;
  setUpdateChannel(channel: UpdateChannel): Promise<UpdateState>;

  on<E extends IpcEventName>(event: E, listener: (payload: IpcEvents[E]) => void): () => void;
}

declare global {
  interface Window {
    twistclip: TwistclipBridge;
  }
}
