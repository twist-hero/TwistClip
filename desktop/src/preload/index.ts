/**
 * Preload bridge.
 *
 * One frozen object, one method per IPC channel, no generic invoke. A renderer
 * cannot name a channel that is not in this file, and cannot reach `ipcRenderer`
 * itself — `contextIsolation` plus `sandbox` means the only thing that crosses
 * the boundary is this object.
 */
import { contextBridge, ipcRenderer } from 'electron';
import type { IpcEventName, IpcEvents, TwistclipBridge } from '@shared/ipc';

const EVENTS: ReadonlyArray<IpcEventName> = [
  'engine:status',
  'updates:state',
  'window:state',
  'app:menu',
  'app:notice',
];

const bridge: TwistclipBridge = {
  info: () => ipcRenderer.invoke('app:info'),
  prefs: () => ipcRenderer.invoke('app:prefs'),
  setPrefs: (next) => ipcRenderer.invoke('app:set-prefs', next),
  openDataDir: () => ipcRenderer.invoke('app:open-data-dir'),
  openLogsDir: () => ipcRenderer.invoke('app:open-logs-dir'),
  revealFile: (path) => ipcRenderer.invoke('app:reveal-file', { path }),

  engineStatus: () => ipcRenderer.invoke('engine:status'),
  restartEngine: () => ipcRenderer.invoke('engine:restart'),
  engineLogTail: (lines) => ipcRenderer.invoke('logs:tail', lines ? { lines } : {}),

  pickVideo: () => ipcRenderer.invoke('dialog:pick-video'),
  pickAsset: () => ipcRenderer.invoke('dialog:pick-asset'),
  pickFolder: () => ipcRenderer.invoke('dialog:pick-folder'),
  saveText: (suggestedName, content) =>
    ipcRenderer.invoke('dialog:save-text', { suggestedName, content }),

  openExternal: (url) => ipcRenderer.invoke('shell:open-external', { url }),

  windowState: () => ipcRenderer.invoke('window:state'),
  minimise: () => ipcRenderer.invoke('window:minimise'),
  maximise: () => ipcRenderer.invoke('window:maximise'),
  close: () => ipcRenderer.invoke('window:close'),

  updateState: () => ipcRenderer.invoke('updates:state'),
  checkForUpdates: () => ipcRenderer.invoke('updates:check'),
  downloadUpdate: () => ipcRenderer.invoke('updates:download'),
  installUpdate: () => ipcRenderer.invoke('updates:install'),
  setUpdateChannel: (channel) => ipcRenderer.invoke('updates:channel', { channel }),

  on(event, listener) {
    if (!EVENTS.includes(event)) {
      throw new Error(`Unknown event channel: ${String(event)}`);
    }
    const wrapped = (_event: Electron.IpcRendererEvent, payload: IpcEvents[typeof event]): void => {
      listener(payload);
    };
    ipcRenderer.on(event, wrapped as never);
    return () => {
      ipcRenderer.removeListener(event, wrapped as never);
    };
  },
};

contextBridge.exposeInMainWorld('twistclip', Object.freeze(bridge));
