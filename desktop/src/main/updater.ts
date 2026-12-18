/**
 * Update service.
 *
 * electron-updater against signed NSIS packages on three channels. The rules
 * this file enforces:
 *
 * * nothing downloads without the user asking (autoDownload = false);
 * * the channel comes from one place — `desktop.json` — and changing it
 *   re-points the feed immediately;
 * * a development build never pretends an update exists. Without
 *   `TWISTCLIP_UPDATE_FEED` it reports exactly why checking is unavailable
 *   instead of showing a spinner over a network call it never made;
 * * the publisher name is pinned in `electron-builder.yml`, so a package signed
 *   by anyone else is rejected by electron-updater on Windows.
 */
import { app } from 'electron';
import updaterPkg from 'electron-updater';
import type { UpdateChannel, UpdateState } from '@shared/ipc';
import { readPrefs, writePrefs } from './store';
import { logger } from './log';

const { autoUpdater } = updaterPkg;

type Listener = (state: UpdateState) => void;

export class UpdateService {
  private state: UpdateState;
  private listeners = new Set<Listener>();

  constructor() {
    const channel = readPrefs().channel;
    this.state = {
      channel,
      status: 'idle',
      version: null,
      currentVersion: app.getVersion(),
      releaseName: null,
      releaseNotes: null,
      releaseDate: null,
      percent: 0,
      bytesPerSecond: 0,
      transferred: 0,
      total: 0,
      message: null,
      checkedAt: null,
    };
    this.configure(channel);
    this.wire();
  }

  getState(): UpdateState {
    return { ...this.state, currentVersion: app.getVersion() };
  }

  onState(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private emit(patch: Partial<UpdateState>): void {
    this.state = { ...this.state, ...patch };
    const snapshot = this.getState();
    for (const listener of this.listeners) {
      try {
        listener(snapshot);
      } catch (error) {
        logger.warn('update listener threw', error);
      }
    }
  }

  private configure(channel: UpdateChannel): void {
    autoUpdater.channel = channel;
    autoUpdater.allowPrerelease = channel !== 'stable';
    autoUpdater.autoDownload = false;
    autoUpdater.autoInstallOnAppQuit = true;
    autoUpdater.allowDowngrade = false;

    const feed = process.env.TWISTCLIP_UPDATE_FEED;
    if (feed) {
      // A local or staging feed: one URL per channel, same layout as production.
      autoUpdater.setFeedURL({
        provider: 'generic',
        url: `${feed.replace(/\/$/, '')}/${channel}`,
        channel,
      });
    }
  }

  private wire(): void {
    autoUpdater.on('checking-for-update', () => {
      this.emit({ status: 'checking', message: null });
    });
    autoUpdater.on('update-available', (info) => {
      this.emit({
        status: 'available',
        version: info.version,
        releaseName: info.releaseName ?? null,
        releaseNotes: normaliseNotes(info.releaseNotes),
        releaseDate: info.releaseDate ?? null,
        checkedAt: Date.now(),
        message: null,
      });
    });
    autoUpdater.on('update-not-available', (info) => {
      this.emit({
        status: 'not-available',
        version: info?.version ?? null,
        checkedAt: Date.now(),
        message: 'You are on the newest version on this channel.',
      });
    });
    autoUpdater.on('download-progress', (progress) => {
      this.emit({
        status: 'downloading',
        percent: Math.max(0, Math.min(100, progress.percent ?? 0)),
        bytesPerSecond: progress.bytesPerSecond ?? 0,
        transferred: progress.transferred ?? 0,
        total: progress.total ?? 0,
      });
    });
    autoUpdater.on('update-downloaded', (info) => {
      this.emit({
        status: 'downloaded',
        version: info.version,
        releaseName: info.releaseName ?? null,
        releaseNotes: normaliseNotes(info.releaseNotes),
        percent: 100,
        message: 'Ready to install. TWISTCLIP will restart once.',
      });
    });
    autoUpdater.on('error', (error) => {
      logger.warn('updater error', error);
      this.emit({
        status: 'error',
        message: error?.message ? String(error.message) : 'The update could not be checked.',
      });
    });
  }

  private checkBlockedReason(): string | null {
    if (app.isPackaged) return null;
    if (process.env.TWISTCLIP_UPDATE_FEED) return null;
    return 'Updates are checked in an installed build. A development run has no update feed to compare against.';
  }

  async check(): Promise<UpdateState> {
    const blocked = this.checkBlockedReason();
    if (blocked) {
      this.emit({ status: 'idle', message: blocked });
      return this.getState();
    }
    this.emit({ status: 'checking', message: null });
    try {
      await autoUpdater.checkForUpdates();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      this.emit({ status: 'error', message });
    }
    return this.getState();
  }

  async download(): Promise<UpdateState> {
    if (this.state.status !== 'available') return this.getState();
    try {
      await autoUpdater.downloadUpdate();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      this.emit({ status: 'error', message });
    }
    return this.getState();
  }

  install(): { installed: boolean } {
    if (this.state.status !== 'downloaded') return { installed: false };
    // isSilent = false (show the installer), forceRunAfter = true (relaunch).
    setImmediate(() => autoUpdater.quitAndInstall(false, true));
    return { installed: true };
  }

  setChannel(channel: UpdateChannel): UpdateState {
    writePrefs({ channel });
    this.configure(channel);
    this.emit({ channel, status: 'idle', version: null, percent: 0, message: null });
    return this.getState();
  }
}

function normaliseNotes(notes: unknown): string | null {
  if (!notes) return null;
  if (typeof notes === 'string') return stripTags(notes);
  if (Array.isArray(notes)) {
    return notes
      .map((entry) => {
        const item = entry as { version?: string; note?: string };
        const body = stripTags(item?.note ?? '');
        return item?.version ? `${item.version}\n${body}` : body;
      })
      .join('\n\n');
  }
  return null;
}

function stripTags(value: string): string {
  return value
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&amp;/g, '&')
    .trim();
}
