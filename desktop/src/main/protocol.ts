/**
 * The `app://` scheme.
 *
 * The renderer is served from a real scheme, not `file://`. Three reasons:
 *
 * * `file://` gives every document in the app the same opaque privilege domain —
 *   the OpenCode review this product was benchmarked against keeps
 *   `GrantFileProtocolExtraPrivileges` on, and that is a door we do not need;
 * * a standard scheme has an origin, so CORS, CSP and `Origin` semantics behave
 *   the way the engine's guard expects;
 * * path resolution is ours, so traversal is refused rather than delegated.
 */
import { protocol, net } from 'electron';
import { normalize, join, sep } from 'node:path';
import { pathToFileURL } from 'node:url';
import { existsSync } from 'node:fs';

export const APP_SCHEME = 'app';
export const APP_ORIGIN = 'app://twistclip';

const CSP = [
  "default-src 'none'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: http://127.0.0.1:* http://localhost:*",
  "media-src 'self' blob: http://127.0.0.1:* http://localhost:*",
  "connect-src 'self' http://127.0.0.1:* http://localhost:*",
  "font-src 'self' data:",
  "worker-src 'self' blob:",
  "frame-src 'none'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join('; ');

/** Must run before `app.whenReady()`. */
export function registerAppScheme(): void {
  protocol.registerSchemesAsPrivileged([
    {
      scheme: APP_SCHEME,
      privileges: {
        standard: true,
        secure: true,
        supportFetchAPI: true,
        corsEnabled: true,
        stream: true,
        codeCache: true,
      },
    },
  ]);
}

export function installAppProtocol(rendererRoot: string): void {
  const root = normalize(rendererRoot);

  protocol.handle(APP_SCHEME, async (request) => {
    const url = new URL(request.url);
    if (url.host !== 'twistclip') {
      return new Response('Not found', { status: 404 });
    }
    let relative = decodeURIComponent(url.pathname);
    if (relative === '/' || relative === '') relative = '/index.html';
    const candidate = normalize(join(root, relative));

    // Traversal guard: the resolved path must still be inside the renderer root.
    if (candidate !== root && !candidate.startsWith(root + sep)) {
      return new Response('Forbidden', { status: 403 });
    }

    let target = candidate;
    if (!existsSync(target)) {
      // A client-side route such as /projects/abc is not a file: serve the shell
      // and let the router resolve it. Anything with an extension is a genuine 404.
      const hasExtension = /\.[a-z0-9]{1,8}$/i.test(relative);
      if (hasExtension) return new Response('Not found', { status: 404 });
      target = join(root, 'index.html');
      if (!existsSync(target)) return new Response('Not built', { status: 500 });
    }

    const response = await net.fetch(pathToFileURL(target).toString());
    const headers = new Headers(response.headers);
    headers.set('content-security-policy', CSP);
    headers.set('x-content-type-options', 'nosniff');
    headers.set('referrer-policy', 'no-referrer');
    return new Response(response.body, { status: response.status, headers });
  });
}
