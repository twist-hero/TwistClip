/**
 * Hash routing.
 *
 * `app://` serves the same index.html for any client-side path, but a hash keeps
 * navigation entirely in the document: no reload, no history races, no need to
 * teach the protocol handler about routes. The path shape is the API route shape,
 * so a project URL is readable and pasteable inside the app.
 */
import { useCallback, useEffect, useState } from 'react';

export interface Route {
  path: string;
  segments: string[];
}

function currentPath(): string {
  const raw = window.location.hash.replace(/^#/, '');
  if (!raw || raw === '/') return '/home';
  return raw.startsWith('/') ? raw : `/${raw}`;
}

export function useRoute(): Route {
  const [path, setPath] = useState<string>(currentPath);

  useEffect(() => {
    const onChange = (): void => setPath(currentPath());
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);

  return { path, segments: path.split('/').filter(Boolean) };
}

export function navigate(path: string): void {
  const target = path.startsWith('/') ? path : `/${path}`;
  if (currentPath() === target) return;
  window.location.hash = `#${target}`;
}

export function useNavigate(): (path: string) => void {
  return useCallback((path: string) => navigate(path), []);
}
