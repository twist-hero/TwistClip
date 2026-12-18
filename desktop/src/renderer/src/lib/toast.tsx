import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from 'react';

export type ToastKind = 'success' | 'info' | 'warn' | 'error';

interface Toast {
  id: number;
  kind: ToastKind;
  message: string;
  detail?: string;
}

interface ToastApi {
  push: (kind: ToastKind, message: string, detail?: string) => void;
  success: (message: string, detail?: string) => void;
  info: (message: string, detail?: string) => void;
  warn: (message: string, detail?: string) => void;
  error: (message: string, detail?: string) => void;
  dismiss: (id: number) => void;
}

const ToastContext = createContext<ToastApi>({
  push: () => undefined,
  success: () => undefined,
  info: () => undefined,
  warn: () => undefined,
  error: () => undefined,
  dismiss: () => undefined,
});

const ICONS: Record<ToastKind, string> = {
  success: 'M4 8.5 7 11.5 12.5 5',
  info: 'M8 7.5v5M8 5.4v.2',
  warn: 'M8 5v4.6M8 11.6v.2',
  error: 'M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8',
};

const TONES: Record<ToastKind, string> = {
  success: 'var(--c-ok)',
  info: 'var(--c-accent)',
  warn: 'var(--c-warn)',
  error: 'var(--c-danger)',
};

export function ToastProvider({ children }: { children: ReactNode }): React.JSX.Element {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const push = useCallback(
    (kind: ToastKind, message: string, detail?: string) => {
      const id = nextId.current++;
      setToasts((current) => [...current.slice(-3), { id, kind, message, detail }]);
      const ttl = kind === 'error' ? 9000 : 4800;
      window.setTimeout(() => dismiss(id), ttl);
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({
      push,
      success: (message, detail) => push('success', message, detail),
      info: (message, detail) => push('info', message, detail),
      warn: (message, detail) => push('warn', message, detail),
      error: (message, detail) => push('error', message, detail),
      dismiss,
    }),
    [push, dismiss],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="toast-stack" role="status" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className="toast" data-kind={toast.kind}>
            <svg
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              stroke={TONES[toast.kind]}
              strokeWidth="1.8"
              strokeLinecap="round"
              style={{ flex: 'none', marginTop: 1 }}
              aria-hidden="true"
            >
              <path d={ICONS[toast.kind]} />
            </svg>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 560 }}>{toast.message}</div>
              {toast.detail ? (
                <div className="hint" style={{ marginTop: 2 }}>
                  {toast.detail}
                </div>
              ) : null}
            </div>
            <button
              type="button"
              className="icon-btn"
              style={{ width: 22, height: 22, marginLeft: 'auto' }}
              onClick={() => dismiss(toast.id)}
              aria-label="Dismiss"
            >
              <svg width="12" height="12" viewBox="0 0 12 12" stroke="currentColor" strokeWidth="1.6" fill="none">
                <path d="M2.5 2.5l7 7M9.5 2.5l-7 7" />
              </svg>
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  return useContext(ToastContext);
}
