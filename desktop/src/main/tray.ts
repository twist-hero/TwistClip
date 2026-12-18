/**
 * Tray presence.
 *
 * Closing the window is a quit in this build — a background video editor that
 * keeps rendering after the user closed it is a surprise, not a feature. The
 * tray exists so the app can be brought back after `minimise`, and so update
 * status has somewhere to live when no window is focused.
 */
import { Tray, Menu, nativeImage, app } from 'electron';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { logger } from './log';

let tray: Tray | null = null;

function iconPath(): string | null {
  const candidates = [
    join(process.resourcesPath ?? '', 'icon.ico'),
    join(app.getAppPath(), 'build', 'icon.ico'),
    join(app.getAppPath(), '..', 'build', 'icon.ico'),
  ];
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  return null;
}

export interface TrayDeps {
  show: () => void;
  newProject: () => void;
  checkForUpdates: () => void;
  quit: () => void;
}

export function createTray(deps: TrayDeps): Tray | null {
  const path = iconPath();
  if (!path) {
    logger.warn('tray icon not found; skipping tray');
    return null;
  }
  const image = nativeImage.createFromPath(path);
  if (image.isEmpty()) {
    logger.warn('tray icon could not be read; skipping tray');
    return null;
  }
  tray = new Tray(image.resize({ width: 16, height: 16 }));
  tray.setToolTip('TWISTCLIP');
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: 'Open TWISTCLIP', click: deps.show },
      { label: 'New project…', click: deps.newProject },
      { type: 'separator' },
      { label: 'Check for Updates…', click: deps.checkForUpdates },
      { type: 'separator' },
      { label: 'Quit', click: deps.quit },
    ]),
  );
  tray.on('double-click', deps.show);
  return tray;
}

export function destroyTray(): void {
  tray?.destroy();
  tray = null;
}
