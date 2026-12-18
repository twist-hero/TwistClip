/**
 * Data plumbing.
 *
 * Small on purpose: one provider for the engine connection, one query hook, one
 * mutation hook. There is no cache library here because every screen that needs
 * fresh state already polls a cheap endpoint, and a stale cache in an editor is
 * a bug report waiting to be filed.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import type { EngineStatus } from '@shared/ipc';
import type { Health } from '@shared/types';
import { createClient, type Client } from './api';

interface EngineContextValue {
  status: EngineStatus;
  client: Client | null;
  health: Health | null;
  refreshHealth: () => void;
}

const EngineContext = createContext<EngineContextValue>({
  status: {
    state: 'starting',
    baseUrl: null,
    port: null,
    pid: null,
    version: null,
    attempts: 0,
    lastError: null,
    tail: [],
  },
  client: null,
  health: null,
  refreshHealth: () => undefined,
});

export function EngineProvider({ children }: { children: ReactNode }): React.JSX.Element {
  const [status, setStatus] = useState<EngineStatus>({
    state: 'starting',
    baseUrl: null,
    port: null,
    pid: null,
    version: null,
    attempts: 0,
    lastError: null,
    tail: [],
  });
  const [health, setHealth] = useState<Health | null>(null);
  const [healthTick, setHealthTick] = useState(0);

  useEffect(() => {
    let alive = true;
    void window.twistclip.engineStatus().then((next) => {
      if (alive) setStatus(next);
    });
    const off = window.twistclip.on('engine:status', (next) => {
      if (alive) setStatus(next);
    });
    return () => {
      alive = false;
      off();
    };
  }, []);

  const client = useMemo(() => (status.baseUrl ? createClient(status.baseUrl) : null), [status.baseUrl]);

  useEffect(() => {
    if (!client) {
      setHealth(null);
      return;
    }
    let alive = true;
    const controller = new AbortController();
    void client
      .get<Health>('/api/v1/health', controller.signal)
      .then((next) => {
        if (alive) setHealth(next);
      })
      .catch(() => {
        /* the status stream already reports a dead engine */
      });
    return () => {
      alive = false;
      controller.abort();
    };
  }, [client, healthTick]);

  const refreshHealth = useCallback(() => setHealthTick((tick) => tick + 1), []);

  const value = useMemo<EngineContextValue>(
    () => ({ status, client, health, refreshHealth }),
    [status, client, health, refreshHealth],
  );

  return <EngineContext.Provider value={value}>{children}</EngineContext.Provider>;
}

export function useEngine(): EngineContextValue {
  return useContext(EngineContext);
}

export interface QueryState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  refresh: () => void;
  setData: (next: T | null) => void;
}

/**
 * Fetch-on-key with an optional poll.
 *
 * `key` is a string so a caller cannot forget a dependency: if the key does not
 * change, nothing refetches. `fetcher` receives an abort signal and must pass it
 * to the client so a screen change cancels in-flight work.
 */
export function useQuery<T>(
  key: string,
  fetcher: (signal: AbortSignal) => Promise<T>,
  options: { intervalMs?: number; enabled?: boolean } = {},
): QueryState<T> {
  const { intervalMs, enabled = true } = options;
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(enabled);
  const [tick, setTick] = useState(0);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    let alive = true;
    const controller = new AbortController();
    setLoading((current) => (data === null ? true : current));
    void fetcherRef
      .current(controller.signal)
      .then((result) => {
        if (!alive) return;
        setData(result);
        setError(null);
        setLoading(false);
      })
      .catch((caught: unknown) => {
        if (!alive || controller.signal.aborted) return;
        setError(caught instanceof Error ? caught.message : String(caught));
        setLoading(false);
      });
    return () => {
      alive = false;
      controller.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, tick, enabled]);

  useEffect(() => {
    if (!intervalMs || !enabled) return;
    const timer = setInterval(() => setTick((value) => value + 1), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs, enabled]);

  const refresh = useCallback(() => setTick((value) => value + 1), []);

  return { data, error, loading, refresh, setData };
}

export interface MutationState<TArgs extends unknown[], TResult> {
  run: (...args: TArgs) => Promise<TResult | null>;
  pending: boolean;
  error: string | null;
  result: TResult | null;
  reset: () => void;
}

export function useMutation<TArgs extends unknown[], TResult>(
  action: (...args: TArgs) => Promise<TResult>,
): MutationState<TArgs, TResult> {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TResult | null>(null);

  const run = useCallback(
    async (...args: TArgs): Promise<TResult | null> => {
      setPending(true);
      setError(null);
      try {
        const next = await action(...args);
        setResult(next);
        return next;
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : String(caught));
        return null;
      } finally {
        setPending(false);
      }
    },
    [action],
  );

  return { run, pending, error, result, reset: () => setError(null) };
}
