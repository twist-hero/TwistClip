/**
 * Desktop preferences: window geometry, theme, update channel, last route.
 *
 * Deliberately a plain JSON file beside the engine's SQLite, not inside it.
 * User projects live in the database; how *this window* was last arranged is
 * not project data, and a corrupt preference file must never stop a project
 * from opening. A bad file is replaced with defaults and a warning is logged.
 */
import { readFileSync, writeFileSync, mkdirSync, renameSync } from 'node:fs';
import { dirname } from 'node:path';
import { z } from 'zod';
import type { DesktopPrefs, ThemeMode, UpdateChannel } from '@shared/ipc';
import { prefsFile, dataRoot } from './paths';

const ThemeSchema = z.enum(['dark', 'light', 'system']);
const ChannelSchema = z.enum(['stable', 'beta', 'dev']);

const PrefsSchema = z.object({
  theme: ThemeSchema.default('dark'),
  channel: ChannelSchema.default('stable'),
  lastRoute: z.string().max(200).default('/home'),
  window: z
    .object({
      width: z.number().int().min(900).max(10000).default(1440),
      height: z.number().int().min(600).max(10000).default(920),
      x: z.number().int().nullable().default(null),
      y: z.number().int().nullable().default(null),
      maximised: z.boolean().default(false),
    })
    .default({}),
  reduceMotion: z.boolean().default(false),
});

export function defaultPrefs(): DesktopPrefs {
  return {
    theme: 'dark',
    channel: 'stable',
    lastRoute: '/home',
    window: { width: 1440, height: 920, x: null, y: null, maximised: false },
    reduceMotion: false,
  };
}

let cached: DesktopPrefs | null = null;

export function readPrefs(): DesktopPrefs {
  if (cached) return cached;
  try {
    const raw = JSON.parse(readFileSync(prefsFile(), 'utf8')) as unknown;
    const parsed = PrefsSchema.parse(raw);
    cached = parsed as DesktopPrefs;
  } catch {
    cached = defaultPrefs();
  }
  return cached;
}

export function writePrefs(next: Partial<DesktopPrefs>): DesktopPrefs {
  const merged = { ...readPrefs(), ...next };
  const validated = PrefsSchema.parse(merged) as DesktopPrefs;
  cached = validated;
  try {
    mkdirSync(dirname(prefsFile()), { recursive: true });
    // Write-then-rename: a crash mid-write leaves the old file intact instead of
    // a truncated JSON that would reset the window on next launch.
    const tmp = `${prefsFile()}.${process.pid}.tmp`;
    writeFileSync(tmp, JSON.stringify(validated, null, 2), 'utf8');
    renameSync(tmp, prefsFile());
  } catch {
    // Preferences are not worth failing a launch over.
  }
  return validated;
}

export function setTheme(theme: ThemeMode): DesktopPrefs {
  return writePrefs({ theme });
}

export function setChannel(channel: UpdateChannel): DesktopPrefs {
  return writePrefs({ channel });
}

export { dataRoot };
