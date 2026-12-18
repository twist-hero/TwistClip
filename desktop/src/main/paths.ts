/**
 * Where this application is allowed to write.
 *
 * One root, `<LOCALAPPDATA>\TWISTCLIP`, shared with the Python engine so the
 * shell never has to guess what the engine considers "the data folder". The
 * engine already resolves this path; the shell mirrors the rule rather than
 * inventing a second one.
 */
import { app } from 'electron';
import { join } from 'node:path';

function localAppData(): string {
  return process.env.LOCALAPPDATA || join(app.getPath('home'), 'AppData', 'Local');
}

export function dataRoot(): string {
  const override = process.env.TWISTCLIP_DATA;
  if (override && override.trim()) return override.trim();
  return join(localAppData(), 'TWISTCLIP');
}

export function prefsFile(): string {
  return join(dataRoot(), 'desktop.json');
}

export function logsDir(): string {
  return join(dataRoot(), 'logs');
}

/** Repo root when running from source; the parent of `desktop/`. */
export function devRepoRoot(): string {
  return app.getAppPath().replace(/[\\/]desktop$/, '');
}
