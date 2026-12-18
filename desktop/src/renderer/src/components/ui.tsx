import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from 'react';

/* ------------------------------------------------------------------- icons */

const PATHS: Record<string, string> = {
  home: 'M3 9.2 10 3.5l7 5.7V16a1 1 0 0 1-1 1h-4v-5H8v5H4a1 1 0 0 1-1-1Z',
  sparkle: 'M10 3l1.7 4.6L16 9.3l-4.3 1.7L10 15.6 8.3 11 4 9.3l4.3-1.7Z M15.5 13.2l.7 1.9 1.8.7-1.8.7-.7 1.9-.7-1.9-1.8-.7 1.8-.7Z',
  folder: 'M3 6.5A1.5 1.5 0 0 1 4.5 5h3l1.6 2h6A1.5 1.5 0 0 1 16.5 8.5v7A1.5 1.5 0 0 1 15 17H4.5A1.5 1.5 0 0 1 3 15.5Z',
  film: 'M3 5.5h14v9H3zM6.5 5.5v9M13.5 5.5v9M3 9h3.5M13.5 9H17M3 12h3.5M13.5 12H17',
  cc: 'M3 5.5h14v9H3zM7.6 9a2 2 0 1 0 0 2M12.9 9a2 2 0 1 0 0 2',
  palette: 'M10 3a7 7 0 0 0 0 14c1 0 1.4-.7.9-1.5-.6-.9 0-2 1.1-2H14a3 3 0 0 0 3-3c0-4-3.2-7.5-7-7.5ZM6.6 7.4h.01M9 5.8h.01M12.4 6.9h.01M6.2 11.2h.01',
  layers: 'M10 3 17 7l-7 4-7-4ZM3 11l7 4 7-4M3 14.5l7 4 7-4',
  send: 'M17 3 3 9l5.5 2L10 17l3-4.5L17 3ZM8.5 11 17 3',
  chart: 'M3 17h14M6 13.5V10M10 13.5V6.5M14 13.5v-5',
  gear: 'M10 12.6a2.6 2.6 0 1 0 0-5.2 2.6 2.6 0 0 0 0 5.2ZM16.2 12a6.5 6.5 0 0 0 0-4l1.4-1-1.6-2.8-1.7.6a6.4 6.4 0 0 0-3.4-2L10.6 1H7.4l-.3 1.8a6.4 6.4 0 0 0-3.4 2l-1.7-.6L.4 7l1.4 1a6.5 6.5 0 0 0 0 4l-1.4 1L2 15.8l1.7-.6a6.4 6.4 0 0 0 3.4 2l.3 1.8h3.2l.3-1.8a6.4 6.4 0 0 0 3.4-2l1.7.6 1.6-2.8Z',
  help: 'M10 17.5a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15ZM8 7.8a2 2 0 1 1 2.8 1.8c-.6.3-.8.7-.8 1.4v.4M10 14v.2',
  search: 'M13 13l4 4M9 14.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11Z',
  play: 'M7 4.5v11l8-5.5Z',
  pause: 'M7.5 5v10M12.5 5v10',
  download: 'M10 3v9M6.5 8.5 10 12l3.5-3.5M4 15.5h12',
  upload: 'M10 13V4M6.5 7.5 10 4l3.5 3.5M4 15.5h12',
  trash: 'M4.5 6h11M8 6V4.5h4V6M6 6l.7 10h6.6L14 6',
  refresh: 'M16 10a6 6 0 1 1-1.8-4.3M16 4v4h-4',
  external: 'M11 4h5v5M16 4l-7 7M8 4H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-3',
  check: 'M4 10.5 8 14.5 16 5.5',
  x: 'M5 5l10 10M15 5 5 15',
  plus: 'M10 4v12M4 10h12',
  left: 'M12 5l-5 5 5 5',
  right: 'M8 5l5 5-5 5',
  chevron: 'M6 8l4 4 4-4',
  dots: 'M5 10h.01M10 10h.01M15 10h.01',
  clock: 'M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM10 6.5V10l2.5 1.5',
  cpu: 'M7 7h6v6H7zM4 8h3M4 12h3M13 8h3M13 12h3M8 4v3M12 4v3M8 13v3M12 13v3',
  shield: 'M10 3 16 5v5c0 4-2.6 6.4-6 7.5C6.6 16.4 4 14 4 10V5Z',
  wand: 'M4 16 13 7M12 4l.8 1.9L15 6.6l-2.2.8L12 9.3l-.8-1.9L9 6.6l2.2-.7ZM6 4l.5 1.3L8 5.8l-1.5.5L6 7.6l-.5-1.3L4 5.8l1.5-.5Z',
  split: 'M10 3v14M4 6h3M4 14h3M13 6h3M13 14h3',
  merge: 'M4 5h4l4 5 4-5M4 15h4l4-5 4 5',
  sun: 'M10 13.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM10 2.5v1.6M10 15.9v1.6M2.5 10h1.6M15.9 10h1.6M4.7 4.7l1.1 1.1M14.2 14.2l1.1 1.1M15.3 4.7l-1.1 1.1M5.8 14.2l-1.1 1.1',
  moon: 'M15.5 12.4A6.5 6.5 0 0 1 7.6 4.5a6.5 6.5 0 1 0 7.9 7.9Z',
  panel: 'M3 5.5h14v9H3zM8 5.5v9',
  bell: 'M6 13V9a4 4 0 1 1 8 0v4l1.5 2h-11ZM8.5 17h3',
  database: 'M10 3c3.3 0 6 1 6 2.3S13.3 7.6 10 7.6 4 6.6 4 5.3 6.7 3 10 3ZM4 5.3v9.4C4 16 6.7 17 10 17s6-1 6-2.3V5.3M4 10c0 1.3 2.7 2.3 6 2.3s6-1 6-2.3',
  key: 'M12.5 3.5a4 4 0 1 1-3.8 5.3L4 13.5V16h2.5v-2H9v-2.4l1.6-1.6a4 4 0 0 1 1.9-6.5Z',
  globe: 'M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM3.5 8h13M3.5 12h13M10 3c2 2 3 4.4 3 7s-1 5-3 7c-2-2-3-4.4-3-7s1-5 3-7Z',
  scissors: 'M6 6.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM6 17.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM7.6 7.4 16 15M7.6 12.6 16 5',
};

export interface IconProps {
  name: keyof typeof PATHS | string;
  size?: number;
  className?: string;
  strokeWidth?: number;
}

export function Icon({ name, size = 16, className, strokeWidth = 1.7 }: IconProps): React.JSX.Element {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
      style={{ flex: 'none' }}
    >
      <path d={PATHS[name] ?? PATHS.dots} />
    </svg>
  );
}

/* ------------------------------------------------------------------ inputs */

type ButtonVariant = 'default' | 'primary' | 'ghost' | 'danger';

export function Button({
  variant = 'default',
  small,
  icon,
  children,
  className = '',
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  small?: boolean;
  icon?: string;
}): React.JSX.Element {
  const variantClass =
    variant === 'primary' ? 'btn-primary' : variant === 'ghost' ? 'btn-ghost' : variant === 'danger' ? 'btn-danger' : '';
  return (
    <button
      type="button"
      {...rest}
      className={`btn ${variantClass} ${small ? 'btn-sm' : ''} ${className}`}
    >
      {icon ? <Icon name={icon} size={small ? 13 : 15} /> : null}
      {children}
    </button>
  );
}

export function Field({
  label,
  hint,
  className = '',
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & { label?: string; hint?: string }): React.JSX.Element {
  return (
    <label style={{ display: 'block' }} className={className}>
      {label ? <span className="label">{label}</span> : null}
      <input {...rest} className="field" />
      {hint ? <span className="hint" style={{ display: 'block', marginTop: 4 }}>{hint}</span> : null}
    </label>
  );
}

export function Select({
  label,
  options,
  className = '',
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & {
  label?: string;
  options: Array<{ value: string; label: string }>;
}): React.JSX.Element {
  return (
    <label style={{ display: 'block' }} className={className}>
      {label ? <span className="label">{label}</span> : null}
      <select {...rest} className="field">
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  hint,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  hint?: string;
}): React.JSX.Element {
  return (
    <div className="spread" style={{ alignItems: 'center' }}>
      <div style={{ minWidth: 0 }}>
        <div style={{ fontSize: 12.5, fontWeight: 550 }}>{label}</div>
        {hint ? <div className="hint">{hint}</div> : null}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        className="switch"
        data-on={checked}
        onClick={() => onChange(!checked)}
      />
    </div>
  );
}

export function Slider({
  label,
  value,
  min,
  max,
  step = 1,
  suffix = '',
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  suffix?: string;
  onChange: (next: number) => void;
}): React.JSX.Element {
  return (
    <div>
      <div className="spread" style={{ marginBottom: 4 }}>
        <span className="label" style={{ margin: 0 }}>
          {label}
        </span>
        <span className="mono" style={{ color: 'var(--c-muted)' }}>
          {Number.isInteger(step) ? value : value.toFixed(2)}
          {suffix}
        </span>
      </div>
      <input
        className="slider"
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </div>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T;
  options: Array<{ value: T; label: string }>;
  onChange: (next: T) => void;
}): React.JSX.Element {
  return (
    <div className="segmented">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          data-active={option.value === value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Badge({
  tone = 'default',
  children,
}: {
  tone?: 'default' | 'ok' | 'warn' | 'danger' | 'accent';
  children: ReactNode;
}): React.JSX.Element {
  return (
    <span className="chip" data-tone={tone === 'default' ? undefined : tone}>
      {children}
    </span>
  );
}

export function Spinner({ size = 14 }: { size?: number }): React.JSX.Element {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" style={{ animation: 'spin 0.9s linear infinite' }}>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.22" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      <style>{'@keyframes spin{to{transform:rotate(360deg)} }'}</style>
    </svg>
  );
}

export function Progress({ value }: { value: number }): React.JSX.Element {
  return (
    <div className="progress">
      <i style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
    </div>
  );
}

export function EmptyState({
  icon = 'sparkle',
  title,
  body,
  action,
}: {
  icon?: string;
  title: string;
  body?: string;
  action?: ReactNode;
}): React.JSX.Element {
  return (
    <div className="empty">
      <div
        style={{
          width: 44,
          height: 44,
          borderRadius: 12,
          display: 'grid',
          placeItems: 'center',
          background: 'color-mix(in oklab, var(--c-accent) 12%, transparent)',
          color: 'var(--c-accent)',
        }}
      >
        <Icon name={icon} size={20} />
      </div>
      <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--c-ink)' }}>{title}</div>
      {body ? <div className="hint" style={{ maxWidth: 420 }}>{body}</div> : null}
      {action}
    </div>
  );
}

export function SectionTitle({
  title,
  hint,
  right,
}: {
  title: string;
  hint?: string;
  right?: ReactNode;
}): React.JSX.Element {
  return (
    <div className="spread" style={{ marginBottom: 12 }}>
      <div>
        <h2 style={{ margin: 0, fontSize: 15, fontWeight: 620, letterSpacing: '-0.01em' }}>{title}</h2>
        {hint ? <div className="hint" style={{ marginTop: 2 }}>{hint}</div> : null}
      </div>
      {right}
    </div>
  );
}
