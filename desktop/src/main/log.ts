import log from 'electron-log/main';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { logsDir } from './paths';

let installed = false;

export function initLogging(): void {
  if (installed) return;
  installed = true;
  try {
    mkdirSync(logsDir(), { recursive: true });
  } catch {
    /* the file transport will fail too; console still works */
  }
  log.transports.file.resolvePathFn = () => join(logsDir(), 'desktop.log');
  log.transports.file.maxSize = 5 * 1024 * 1024;
  log.transports.file.level = 'info';
  log.transports.console.level = process.env.NODE_ENV === 'production' ? 'warn' : 'info';
  log.errorHandler.startCatching({ showDialog: false });
  log.initialize();
}

export const logger = log;
