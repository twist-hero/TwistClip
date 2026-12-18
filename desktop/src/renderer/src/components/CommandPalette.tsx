import { useEffect, useMemo, useRef, useState } from 'react';
import { navigate } from '@/lib/router';
import { useEngine } from '@/lib/hooks';
import { usePrefs } from '@/lib/prefs';
import { useToast } from '@/lib/toast';
import { NAV } from './Rail';
import { Icon } from './ui';
import type { Project } from '@shared/types';

interface Command {
  id: string;
  section: string;
  label: string;
  hint?: string;
  icon: string;
  run: () => void;
}

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }): React.JSX.Element | null {
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const [projects, setProjects] = useState<Project[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const { client, status } = useEngine();
  const { resolvedDark, setTheme } = usePrefs();
  const toast = useToast();

  useEffect(() => {
    if (!open) {
      setQuery('');
      setIndex(0);
      return;
    }
    inputRef.current?.focus();
    if (!client) return;
    let alive = true;
    void client
      .get<{ items: Project[] }>('/api/v1/projects?limit=12')
      .then((data) => {
        if (alive) setProjects(data.items ?? []);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [open, client]);

  const commands = useMemo<Command[]>(() => {
    const navCommands: Command[] = NAV.flatMap((group) =>
      group.items.map((item) => ({
        id: `nav:${item.path}`,
        section: 'Go to',
        label: item.label,
        icon: item.icon,
        run: () => navigate(item.path),
      })),
    );

    const projectCommands: Command[] = projects.map((project) => ({
      id: `project:${project.id}`,
      section: 'Open project',
      label: project.title,
      hint: `${project.counts.clips} clips`,
      icon: 'film',
      run: () => navigate(`/project/${project.id}`),
    }));

    const actions: Command[] = [
      {
        id: 'action:new',
        section: 'Actions',
        label: 'New project',
        hint: 'Ctrl+N',
        icon: 'plus',
        run: () => navigate('/create'),
      },
      {
        id: 'action:theme',
        section: 'Actions',
        label: resolvedDark ? 'Switch to light theme' : 'Switch to dark theme',
        icon: resolvedDark ? 'sun' : 'moon',
        run: () => setTheme(resolvedDark ? 'light' : 'dark'),
      },
      {
        id: 'action:updates',
        section: 'Actions',
        label: 'Check for updates',
        icon: 'refresh',
        run: () => {
          void window.twistclip.checkForUpdates().then((state) => {
            toast.info(state.message ?? `Update status: ${state.status}`);
          });
        },
      },
      {
        id: 'action:restart-engine',
        section: 'Actions',
        label: 'Restart the local engine',
        hint: status.state,
        icon: 'cpu',
        run: () => {
          void window.twistclip.restartEngine();
          toast.info('Engine restarting', 'Running jobs are preserved in the queue.');
        },
      },
      {
        id: 'action:data',
        section: 'Actions',
        label: 'Open data folder',
        icon: 'database',
        run: () => void window.twistclip.openDataDir(),
      },
      {
        id: 'action:logs',
        section: 'Actions',
        label: 'Open logs folder',
        icon: 'help',
        run: () => void window.twistclip.openLogsDir(),
      },
    ];

    return [...navCommands, ...projectCommands, ...actions];
  }, [projects, resolvedDark, setTheme, status.state, toast]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return commands;
    return commands.filter((command) =>
      `${command.label} ${command.section} ${command.hint ?? ''}`.toLowerCase().includes(needle),
    );
  }, [commands, query]);

  useEffect(() => {
    setIndex(0);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      } else if (event.key === 'ArrowDown') {
        event.preventDefault();
        setIndex((current) => Math.min(current + 1, filtered.length - 1));
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setIndex((current) => Math.max(current - 1, 0));
      } else if (event.key === 'Enter') {
        event.preventDefault();
        const command = filtered[index];
        if (command) {
          command.run();
          onClose();
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, filtered, index, onClose]);

  if (!open) return null;

  let lastSection = '';

  return (
    <div className="overlay" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="modal" style={{ width: 'min(620px, 94vw)' }}>
        <div className="row" style={{ padding: '10px 14px', borderBottom: '1px solid var(--c-line-soft)' }}>
          <Icon name="search" size={15} className="text-muted" />
          <input
            ref={inputRef}
            className="field"
            style={{ border: 0, background: 'transparent', paddingLeft: 0, height: 30 }}
            placeholder="Search commands and projects…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            aria-label="Command search"
          />
          <span className="kbd">Esc</span>
        </div>
        <div style={{ maxHeight: '52vh', overflowY: 'auto', padding: 6 }}>
          {filtered.length === 0 ? (
            <div className="empty" style={{ padding: 26 }}>
              Nothing matches “{query}”.
            </div>
          ) : (
            filtered.map((command, position) => {
              const header = command.section !== lastSection ? command.section : null;
              lastSection = command.section;
              return (
                <div key={command.id}>
                  {header ? <div className="label" style={{ padding: '8px 10px 4px' }}>{header}</div> : null}
                  <button
                    type="button"
                    className="rail-item"
                    style={{
                      width: '100%',
                      background: position === index ? 'color-mix(in oklab, var(--c-accent) 14%, transparent)' : undefined,
                      color: position === index ? 'var(--c-ink)' : undefined,
                    }}
                    onMouseEnter={() => setIndex(position)}
                    onClick={() => {
                      command.run();
                      onClose();
                    }}
                  >
                    <Icon name={command.icon} size={15} />
                    <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>{command.label}</span>
                    {command.hint ? <span className="hint">{command.hint}</span> : null}
                  </button>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
