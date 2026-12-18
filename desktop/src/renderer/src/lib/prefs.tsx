import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import type { DesktopPrefs, ThemeMode } from '@shared/ipc';

interface PrefsApi {
  prefs: DesktopPrefs | null;
  theme: ThemeMode;
  resolvedDark: boolean;
  setTheme: (theme: ThemeMode) => void;
  setPrefs: (patch: Partial<DesktopPrefs>) => void;
}

const PrefsContext = createContext<PrefsApi>({
  prefs: null,
  theme: 'dark',
  resolvedDark: true,
  setTheme: () => undefined,
  setPrefs: () => undefined,
});

export function PrefsProvider({ children }: { children: ReactNode }): React.JSX.Element {
  const [prefs, setPrefsState] = useState<DesktopPrefs | null>(null);
  const [systemDark, setSystemDark] = useState<boolean>(() => window.matchMedia('(prefers-color-scheme: dark)').matches);

  useEffect(() => {
    let alive = true;
    void window.twistclip.prefs().then((next) => {
      if (alive) setPrefsState(next);
    });
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (event: MediaQueryListEvent): void => setSystemDark(event.matches);
    media.addEventListener('change', onChange);
    return () => {
      alive = false;
      media.removeEventListener('change', onChange);
    };
  }, []);

  const theme: ThemeMode = prefs?.theme ?? 'dark';
  const resolvedDark = theme === 'system' ? systemDark : theme === 'dark';

  useEffect(() => {
    document.documentElement.dataset.theme = resolvedDark ? 'dark' : 'light';
  }, [resolvedDark]);

  const setPrefs = useCallback((patch: Partial<DesktopPrefs>) => {
    setPrefsState((current) => (current ? { ...current, ...patch } : current));
    void window.twistclip.setPrefs(patch).then((next) => setPrefsState(next));
  }, []);

  const setTheme = useCallback(
    (next: ThemeMode) => {
      setPrefs({ theme: next });
    },
    [setPrefs],
  );

  const value = useMemo<PrefsApi>(
    () => ({ prefs, theme, resolvedDark, setTheme, setPrefs }),
    [prefs, theme, resolvedDark, setTheme, setPrefs],
  );

  return <PrefsContext.Provider value={value}>{children}</PrefsContext.Provider>;
}

export function usePrefs(): PrefsApi {
  return useContext(PrefsContext);
}

/** Remember the current route so a relaunch lands where the user left off. */
export function useRouteMemory(path: string): void {
  const { prefs, setPrefs } = usePrefs();
  useEffect(() => {
    if (!prefs) return;
    if (path.startsWith('/project/')) return; // a specific project is not a launch target
    if (prefs.lastRoute === path) return;
    const timer = window.setTimeout(() => setPrefs({ lastRoute: path }), 800);
    return () => window.clearTimeout(timer);
  }, [path, prefs, setPrefs]);
}
