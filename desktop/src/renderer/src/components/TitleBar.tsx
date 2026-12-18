import { useEngine } from '@/lib/hooks';
import { usePrefs } from '@/lib/prefs';
import { Icon } from './ui';

export function TitleBar({ onPalette }: { onPalette: () => void }): React.JSX.Element {
  const { status, health } = useEngine();
  const { resolvedDark, setTheme } = usePrefs();

  const engineTone =
    status.state === 'ready' ? 'ok' : status.state === 'failed' ? 'danger' : 'busy';
  const engineLabel =
    status.state === 'ready'
      ? `Engine ${status.version ?? ''} on port ${status.port ?? '?'}`
      : status.state === 'restarting'
        ? `Engine restarting (attempt ${status.attempts})`
        : status.state === 'failed'
          ? 'Engine stopped'
          : 'Engine starting';

  return (
    <header className="titlebar">
      <div className="row" style={{ gap: 9 }}>
        <svg width="20" height="20" viewBox="0 0 32 32" aria-hidden="true">
          <defs>
            <linearGradient id="mark" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#8f7bff" />
              <stop offset="100%" stopColor="#45e0c0" />
            </linearGradient>
          </defs>
          <rect x="2" y="2" width="28" height="28" rx="8" fill="url(#mark)" opacity="0.16" />
          <path
            d="M9 10.5h14M16 10.5V22M11.5 22h9"
            stroke="url(#mark)"
            strokeWidth="2.4"
            strokeLinecap="round"
          />
        </svg>
        <span style={{ fontWeight: 660, letterSpacing: '0.02em', fontSize: 12.5 }}>TWISTCLIP</span>
        <span
          className="chip"
          style={{ height: 18, fontSize: 10, letterSpacing: '0.06em', padding: '0 6px' }}
        >
          DESKTOP
        </span>
      </div>

      <div style={{ flex: 1 }} />

      <div
        className="row"
        title={engineLabel}
        style={{ gap: 6, color: 'var(--c-muted)', fontSize: 11.5 }}
      >
        <span className="dot" data-tone={engineTone} />
        <span style={{ maxWidth: 280, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {status.state === 'ready'
            ? `Engine ${status.version ?? ''} · ${health?.status ?? 'ok'}`
            : engineLabel}
        </span>
      </div>

      <button
        type="button"
        className="icon-btn"
        title={resolvedDark ? 'Switch to light theme' : 'Switch to dark theme'}
        onClick={() => setTheme(resolvedDark ? 'light' : 'dark')}
        aria-label="Toggle theme"
      >
        <Icon name={resolvedDark ? 'sun' : 'moon'} size={15} />
      </button>

      <button
        type="button"
        className="btn btn-sm btn-ghost"
        onClick={onPalette}
        title="Command palette"
        style={{ gap: 8 }}
      >
        <Icon name="search" size={13} />
        <span className="kbd">Ctrl</span>
        <span className="kbd">K</span>
      </button>
    </header>
  );
}
