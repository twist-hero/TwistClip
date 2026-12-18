/**
 * Engine supervisor.
 *
 * The desktop app is a client of a local service it owns. This module owns that
 * service's lifetime and nothing else: spawn, wait for the ready line, health
 * check, restart with backoff, stop without leaving an orphan.
 *
 * Two decisions worth naming:
 *
 * 1. **The token is generated here, once per app launch** — not per engine
 *    process. A supervised restart must not invalidate the renderer's requests,
 *    so the token survives the restart and the engine inherits it again.
 * 2. **The port is chosen by the OS** (`--port 0`) and read back from the ready
 *    line. A fixed port is a collision waiting for the second user profile.
 */
import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { app } from 'electron';
import type { EngineStatus } from '@shared/ipc';
import { logger } from './log';
import { devRepoRoot } from './paths';

const READY_PREFIX = 'TWISTCLIP_READY ';
const COLD_START_MS = 45_000;
const BACKOFF_MS = [1_000, 2_000, 5_000, 10_000, 30_000];
const MAX_ATTEMPTS = 5;
const TAIL_LINES = 40;

export interface EngineCommand {
  bin: string;
  args: string[];
  cwd: string;
  /** Shown in logs and in the diagnostic card. Never includes the token. */
  label: string;
}

function pythonBinary(): string {
  const explicit = process.env.TWISTCLIP_PYTHON;
  if (explicit && explicit.trim()) return explicit.trim();
  return process.platform === 'win32' ? 'python' : 'python3';
}

export function resolveEngineCommand(): EngineCommand {
  const packagedBin =
    process.platform === 'win32'
      ? join(process.resourcesPath ?? '', 'engine', 'twistclip-engine.exe')
      : join(process.resourcesPath ?? '', 'engine', 'twistclip-engine');
  if (app.isPackaged && existsSync(packagedBin)) {
    return { bin: packagedBin, args: [], cwd: join(process.resourcesPath ?? '', 'engine'), label: 'engine/twistclip-engine' };
  }

  const override = process.env.TWISTCLIP_ENGINE_BIN;
  if (override && override.trim() && existsSync(override.trim())) {
    return { bin: override.trim(), args: [], cwd: devRepoRoot(), label: 'TWISTCLIP_ENGINE_BIN' };
  }

  const python = pythonBinary();
  return {
    bin: python,
    args: ['-m', 'twistclip.cli', 'serve', '--port', '0', '--watch-parent', '--log-level', 'warning'],
    cwd: devRepoRoot(),
    label: `${python} -m twistclip.cli serve`,
  };
}

export class EngineSupervisor {
  private child: ChildProcessWithoutNullStreams | null = null;
  private status: EngineStatus = {
    state: 'starting',
    baseUrl: null,
    port: null,
    pid: null,
    version: null,
    attempts: 0,
    lastError: null,
    tail: [],
  };
  private listeners = new Set<(status: EngineStatus) => void>();
  private stopping = false;
  private restartTimer: NodeJS.Timeout | null = null;
  private readyTimer: NodeJS.Timeout | null = null;
  private resolveReady: ((value: boolean) => void) | null = null;
  private readonly token: string;
  private lineBuffer = '';

  constructor(token?: string) {
    this.token = token ?? randomBytes(32).toString('hex');
  }

  getToken(): string {
    return this.token;
  }

  getStatus(): EngineStatus {
    return { ...this.status, tail: [...this.status.tail] };
  }

  onStatus(listener: (status: EngineStatus) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private emit(patch: Partial<EngineStatus>): void {
    this.status = { ...this.status, ...patch };
    const snapshot = this.getStatus();
    for (const listener of this.listeners) {
      try {
        listener(snapshot);
      } catch (error) {
        logger.warn('engine status listener threw', error);
      }
    }
  }

  private pushTail(stream: 'stdout' | 'stderr', text: string): void {
    const line = text.trimEnd();
    if (!line) return;
    const next = [...this.status.tail, `[${stream}] ${line}`].slice(-TAIL_LINES);
    this.emit({ tail: next });
  }

  async start(): Promise<EngineStatus> {
    this.stopping = false;
    await this.spawnOnce();
    return this.getStatus();
  }

  async restart(): Promise<EngineStatus> {
    await this.stop();
    this.emit({ attempts: 0, lastError: null });
    return this.start();
  }

  private childEnv(): NodeJS.ProcessEnv {
    const env: NodeJS.ProcessEnv = {
      ...process.env,
      TWISTCLIP_TOKEN: this.token,
      PYTHONUNBUFFERED: '1',
      PYTHONIOENCODING: 'utf-8',
    };
    if (!app.isPackaged) {
      const root = devRepoRoot();
      env.PYTHONPATH = env.PYTHONPATH ? `${root};${env.PYTHONPATH}` : root;
      env.TWISTCLIP_DEV_ROOT = root;
    }
    // The engine reads these for ffmpeg resolution; forward explicitly so a
    // shell-level override wins over the engine's own defaults.
    for (const key of ['TWISTCLIP_FFMPEG', 'TWISTCLIP_FFPROBE', 'TWISTCLIP_DATA', 'TWISTCLIP_WORKSPACE', 'TWISTCLIP_PLAN']) {
      const value = process.env[key];
      if (value) env[key] = value;
    }
    if (!env.TWISTCLIP_DATA) env.TWISTCLIP_DATA = this.dataDir();
    return env;
  }

  private dataDir(): string {
    // Kept in one place with the prefs file; see paths.ts.
    return process.env.TWISTCLIP_DATA || join(process.env.LOCALAPPDATA || app.getPath('home'), 'TWISTCLIP');
  }

  private async spawnOnce(): Promise<void> {
    const command = resolveEngineCommand();
    logger.info('engine spawn', command.label, command.args.join(' '));

    return new Promise((resolve, reject) => {
      let settled = false;
      const child = spawn(command.bin, command.args, {
        cwd: command.cwd,
        env: this.childEnv(),
        windowsHide: true,
        stdio: ['pipe', 'pipe', 'pipe'],
      }) as ChildProcessWithoutNullStreams;

      this.child = child;

      const fail = (message: string): void => {
        if (settled) return;
        settled = true;
        this.clearReadyTimer();
        reject(new Error(message));
      };

      this.readyTimer = setTimeout(() => {
        fail(`The engine did not announce itself within ${Math.round(COLD_START_MS / 1000)} seconds.`);
        this.forceKill(child.pid ?? undefined);
      }, COLD_START_MS);

      this.resolveReady = (ok: boolean) => {
        if (settled) return;
        settled = true;
        this.clearReadyTimer();
        if (ok) resolve();
        else reject(new Error('engine exited before ready'));
      };

      child.stdout.setEncoding('utf8');
      child.stdout.on('data', (chunk: string) => this.consumeStdout(chunk));
      child.stderr.setEncoding('utf8');
      child.stderr.on('data', (chunk: string) => {
        for (const line of chunk.split(/\r?\n/)) this.pushTail('stderr', line);
      });

      child.on('error', (error) => {
        this.pushTail('stderr', String(error.message));
        this.emit({ state: 'failed', lastError: error.message });
        fail(error.message);
      });

      child.on('exit', (code, signal) => {
        this.clearReadyTimer();
        this.pushTail('stdout', `engine exited code=${code} signal=${signal}`);
        this.child = null;
        if (this.stopping) {
          this.emit({ state: 'stopped', baseUrl: null, port: null, pid: null });
          return;
        }
        this.emit({
          state: 'restarting',
          baseUrl: null,
          port: null,
          pid: null,
          lastError: `Engine stopped (code ${code ?? 'null'}${signal ? `, ${signal}` : ''}).`,
        });
        this.resolveReady?.(false);
        this.scheduleRestart();
      });
    });
  }

  private consumeStdout(chunk: string): void {
    this.lineBuffer += chunk;
    let index = this.lineBuffer.indexOf('\n');
    while (index >= 0) {
      const line = this.lineBuffer.slice(0, index);
      this.lineBuffer = this.lineBuffer.slice(index + 1);
      if (line.startsWith(READY_PREFIX)) {
        void this.handleReadyLine(line.slice(READY_PREFIX.length));
      } else if (line.trim()) {
        this.pushTail('stdout', line);
      }
      index = this.lineBuffer.indexOf('\n');
    }
    // A runaway single line must not grow the buffer forever.
    if (this.lineBuffer.length > 64_000) this.lineBuffer = this.lineBuffer.slice(-4096);
  }

  private async handleReadyLine(raw: string): Promise<void> {
    try {
      const payload = JSON.parse(raw) as { port?: number; pid?: number; version?: string };
      if (!payload.port) throw new Error('ready line carried no port');
      const baseUrl = `http://127.0.0.1:${payload.port}`;
      this.emit({
        state: 'starting',
        baseUrl,
        port: payload.port,
        pid: payload.pid ?? this.child?.pid ?? null,
        version: payload.version ?? null,
      });
      const healthy = await this.waitHealthy(baseUrl);
      if (!healthy) {
        this.emit({ state: 'failed', lastError: 'The engine started but did not answer its health check.' });
        this.resolveReady?.(false);
        return;
      }
      this.emit({ state: 'ready', lastError: null, attempts: 0 });
      this.resolveReady?.(true);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      this.pushTail('stderr', `ready parse failed: ${message}`);
      this.emit({ state: 'failed', lastError: message });
      this.resolveReady?.(false);
    }
  }

  private async waitHealthy(baseUrl: string): Promise<boolean> {
    const deadline = Date.now() + 20_000;
    while (Date.now() < deadline) {
      try {
        const response = await fetch(`${baseUrl}/api/v1/health`, {
          headers: { authorization: `Bearer ${this.token}` },
          signal: AbortSignal.timeout(2500),
        });
        if (response.ok) return true;
      } catch {
        /* not up yet */
      }
      await new Promise((resolve) => setTimeout(resolve, 300));
    }
    return false;
  }

  private scheduleRestart(): void {
    if (this.stopping) return;
    const attempts = this.status.attempts + 1;
    if (attempts > MAX_ATTEMPTS) {
      this.emit({
        state: 'failed',
        attempts,
        lastError: `The engine did not stay up after ${MAX_ATTEMPTS} restarts. Open Diagnostics for the last lines it printed.`,
      });
      return;
    }
    const delay = BACKOFF_MS[Math.min(attempts - 1, BACKOFF_MS.length - 1)] ?? 30_000;
    this.emit({ state: 'restarting', attempts });
    logger.warn(`engine restart ${attempts}/${MAX_ATTEMPTS} in ${delay} ms`);
    if (this.restartTimer) clearTimeout(this.restartTimer);
    this.restartTimer = setTimeout(() => {
      this.spawnOnce().catch((error: unknown) => {
        logger.error('engine respawn failed', error);
      });
    }, delay);
  }

  private clearReadyTimer(): void {
    if (this.readyTimer) {
      clearTimeout(this.readyTimer);
      this.readyTimer = null;
    }
  }

  private forceKill(pid?: number): void {
    if (!pid) return;
    try {
      if (process.platform === 'win32') {
        spawn('taskkill', ['/pid', String(pid), '/f', '/t'], { windowsHide: true });
      } else {
        process.kill(pid, 'SIGKILL');
      }
    } catch (error) {
      logger.warn('force kill failed', error);
    }
  }

  async stop(): Promise<void> {
    this.stopping = true;
    if (this.restartTimer) {
      clearTimeout(this.restartTimer);
      this.restartTimer = null;
    }
    this.clearReadyTimer();
    const child = this.child;
    if (!child) {
      this.emit({ state: 'stopped', baseUrl: null, port: null, pid: null });
      return;
    }
    const pid = child.pid ?? undefined;
    // Closing stdin trips the engine's parent watchdog: it exits on its own,
    // which is the graceful path. The kill below is only for a stuck process.
    try {
      child.stdin.end();
    } catch {
      /* already gone */
    }
    const exited = await new Promise<boolean>((resolve) => {
      const timer = setTimeout(() => resolve(false), 1500);
      child.once('exit', () => {
        clearTimeout(timer);
        resolve(true);
      });
    });
    if (!exited) {
      try {
        child.kill();
      } catch {
        /* already gone */
      }
      await new Promise((resolve) => setTimeout(resolve, 800));
    }
    if (pid) this.forceKill(pid);
    this.child = null;
    this.emit({ state: 'stopped', baseUrl: null, port: null, pid: null });
  }

  /** Stable identifier for logs: never the token itself. */
  tokenFingerprint(): string {
    return createHash('sha256').update(this.token).digest('hex').slice(0, 12);
  }
}
