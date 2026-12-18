import { useState } from 'react';
import { navigate, useRoute } from '@/lib/router';
import { useEngine } from '@/lib/hooks';
import { Icon } from './ui';

export interface NavItem {
  path: string;
  label: string;
  icon: string;
}

export interface NavGroup {
  title: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    title: 'Workspace',
    items: [
      { path: '/home', label: 'Home', icon: 'home' },
      { path: '/create', label: 'Create', icon: 'plus' },
      { path: '/projects', label: 'Projects', icon: 'folder' },
    ],
  },
  {
    title: 'Production',
    items: [
      { path: '/studio', label: 'AI Studio', icon: 'sparkle' },
      { path: '/editor', label: 'Video Editor', icon: 'film' },
      { path: '/captions', label: 'Captions', icon: 'cc' },
    ],
  },
  {
    title: 'Identity',
    items: [
      { path: '/brand', label: 'Brand Kit', icon: 'palette' },
      { path: '/library', label: 'Asset Library', icon: 'layers' },
    ],
  },
  {
    title: 'Distribution',
    items: [
      { path: '/publishing', label: 'Social Publishing', icon: 'send' },
      { path: '/analytics', label: 'Analytics', icon: 'chart' },
    ],
  },
  {
    title: 'System',
    items: [
      { path: '/settings', label: 'Settings', icon: 'gear' },
      { path: '/help', label: 'Help & Support', icon: 'help' },
    ],
  },
];

/** Which rail entry owns a route. A project is the Projects section. */
export function activeNav(path: string): string {
  if (path.startsWith('/project')) return '/projects';
  if (path.startsWith('/editor')) return '/editor';
  return path;
}

export function Rail(): React.JSX.Element {
  const { path } = useRoute();
  const { status } = useEngine();
  const [collapsed, setCollapsed] = useState<boolean>(() => localStorage.getItem('twistclip.rail') === 'collapsed');
  const active = activeNav(path);

  const toggle = (): void => {
    const next = !collapsed;
    setCollapsed(next);
    localStorage.setItem('twistclip.rail', next ? 'collapsed' : 'expanded');
  };

  return (
    <nav className="rail" data-collapsed={collapsed} aria-label="Main navigation">
      <div style={{ flex: 1 }}>
        {NAV.map((group) => (
          <div key={group.title} style={{ marginBottom: 10 }}>
            <div
              className="rail-section label"
              style={{ padding: '6px 10px 4px', margin: 0, fontSize: 10, letterSpacing: '0.08em' }}
            >
              {group.title}
            </div>
            {group.items.map((item) => (
              <a
                key={item.path}
                href={`#${item.path}`}
                className="rail-item"
                data-active={active === item.path}
                title={collapsed ? item.label : undefined}
                aria-current={active === item.path ? 'page' : undefined}
                onClick={(event) => {
                  event.preventDefault();
                  navigate(item.path);
                }}
              >
                <Icon name={item.icon} size={16} />
                <span className="rail-label">{item.label}</span>
              </a>
            ))}
          </div>
        ))}
      </div>

      <div style={{ display: 'grid', gap: 6, paddingTop: 8, borderTop: '1px solid var(--c-line-soft)' }}>
        <div
          className="row"
          style={{ padding: '4px 10px', color: 'var(--c-faint)', fontSize: 11, whiteSpace: 'nowrap' }}
          title={status.lastError ?? 'Engine status'}
        >
          <span
            className="dot"
            data-tone={status.state === 'ready' ? 'ok' : status.state === 'failed' ? 'danger' : 'busy'}
          />
          <span className="rail-label">
            {status.state === 'ready' ? 'Engine ready' : status.state === 'failed' ? 'Engine failed' : 'Engine starting'}
          </span>
        </div>
        <button type="button" className="rail-item" onClick={toggle} aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}>
          <Icon name={collapsed ? 'right' : 'left'} size={16} />
          <span className="rail-label">Collapse</span>
        </button>
      </div>
    </nav>
  );
}
