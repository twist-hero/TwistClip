/**
 * The engine client.
 *
 * One rule that matters: this code never sees the bearer token. The main process
 * attaches it in `webRequest.onBeforeSendHeaders`. If someone reads this file
 * looking for an auth header, the answer is that there isn't one and shouldn't be.
 */

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;

  constructor(message: string, status: number, code: string, requestId: string | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export interface Client {
  readonly base: string;
  get<T>(path: string, signal?: AbortSignal): Promise<T>;
  post<T>(path: string, body?: unknown): Promise<T>;
  patch<T>(path: string, body?: unknown): Promise<T>;
  put<T>(path: string, body?: unknown): Promise<T>;
  del<T>(path: string): Promise<T>;
  upload<T>(path: string, file: File | Blob, filename?: string): Promise<T>;
  /** Absolute URL for an <img>, <video> or <a download>. */
  url(path: string): string;
}

async function parseError(response: Response): Promise<ApiError> {
  let message = `Request failed (${response.status})`;
  let code = 'http_error';
  let requestId: string | null = null;
  try {
    const body = (await response.json()) as {
      message?: string;
      code?: string;
      request_id?: string;
    };
    if (body.message) message = body.message;
    if (body.code) code = body.code;
    if (body.request_id) requestId = body.request_id;
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(message, response.status, code, requestId);
}

export function createClient(base: string): Client {
  const clean = base.replace(/\/$/, '');

  async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
    const headers: Record<string, string> = {};
    // The engine requires this on mutating requests. It is a CSRF discriminator,
    // not a secret: a cross-site form cannot set a custom header.
    if (method !== 'GET' && method !== 'HEAD') headers['x-twistclip'] = '1';
    let payload: BodyInit | undefined;
    if (body instanceof FormData) {
      payload = body;
    } else if (body !== undefined) {
      headers['content-type'] = 'application/json';
      payload = JSON.stringify(body);
    }

    const response = await fetch(`${clean}${path}`, {
      method,
      headers,
      body: payload,
      signal,
      credentials: 'omit',
    });

    if (!response.ok) throw await parseError(response);
    if (response.status === 204) return undefined as T;
    const type = response.headers.get('content-type') ?? '';
    if (type.includes('application/json')) return (await response.json()) as T;
    return (await response.text()) as unknown as T;
  }

  return {
    base: clean,
    get: (path, signal) => request('GET', path, undefined, signal),
    post: (path, body) => request('POST', path, body),
    patch: (path, body) => request('PATCH', path, body),
    put: (path, body) => request('PUT', path, body),
    del: (path) => request('DELETE', path),
    upload: (path, file, filename) => {
      const form = new FormData();
      form.append('file', file, filename ?? (file instanceof File ? file.name : 'upload.bin'));
      return request('POST', path, form);
    },
    url: (path) => (path.startsWith('http') ? path : `${clean}${path}`),
  };
}
