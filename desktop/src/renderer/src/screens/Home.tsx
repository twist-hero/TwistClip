import { useMemo } from 'react';
import type { Health, Project, SettingsSnapshot, Storage, Usage } from '@shared/types';
import { useEngine, useQuery } from '@/lib/hooks';
import { navigate } from '@/lib/router';
import { bytes, duration, plural, relative } from '@/lib/format';
import { Badge, Button, EmptyState, Icon, Progress, SectionTitle } from '@/components/ui';

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 5) return 'Still up.';
  if (hour < 12) return 'Good morning.';
  if (hour < 18) return 'Good afternoon.';
  return 'Good evening.';
}

const STATUS_TONE: Record<string, 'ok' | 'warn' | 'danger' | 'accent' | 'default'> = {
  ready: 'ok',
  analysing: 'accent',
  ingesting: 'accent',
  pending: 'warn',
  failed: 'danger',
};

export function HomeScreen(): React.JSX.Element {
  const { client, health, status } = useEngine();
  const base = client?.base ?? '';

  const usage = useQuery<Usage>(
    `usage:${base}`,
    (signal) => client!.get<Usage>('/api/v1/usage', signal),
    { enabled: Boolean(client), intervalMs: 15_000 },
  );
  const projects = useQuery<{ items: Project[] }>(
    `projects:home:${base}`,
    (signal) => client!.get<{ items: Project[] }>('/api/v1/projects?limit=6', signal),
    { enabled: Boolean(client), intervalMs: 8_000 },
  );
  const settings = useQuery<SettingsSnapshot>(
    `settings:home:${base}`,
    (signal) => client!.get<SettingsSnapshot>('/api/v1/settings', signal),
    { enabled: Boolean(client) },
  );
  const storage = useQuery<Storage>(
    `storage:home:${base}`,
    (signal) => client!.get<Storage>('/api/v1/storage', signal),
    { enabled: Boolean(client), intervalMs: 30_000 },
  );

  const items = projects.data?.items ?? [];
  const disk = usage.data ?? storage.data?.totals;

  const freeGb = disk && 'free_gb' in disk ? disk.free_gb : storage.data?.totals.free_gb ?? 0;
  const totalGb = disk && 'total_gb' in disk ? disk.total_gb : storage.data?.totals.total_gb ?? 0;
  const usedPct = totalGb > 0 ? Math.round(((totalGb - freeGb) / totalGb) * 100) : 0;

  const readiness = useMemo(() => {
    const snapshot = settings.data;
    if (!snapshot) return [];
    return [
      { label: 'ffmpeg', ok: Boolean(snapshot.ffmpeg), detail: snapshot.ffmpeg ? 'ready' : 'missing' },
      {
        label: 'Speech',
        ok: snapshot.asr.groq || snapshot.asr.faster_whisper,
        detail: snapshot.asr.groq ? `${snapshot.asr.model} via Groq` : snapshot.asr.faster_whisper ? 'local Whisper' : 'sidecar subtitles only',
      },
      {
        label: 'Model scoring',
        ok: snapshot.llm.key_set,
        detail: snapshot.llm.key_set ? snapshot.llm.model : 'local scorer (no key)',
      },
    ];
  }, [settings.data]);

  return (
    <div className="page">
      <div className="spread" style={{ alignItems: 'flex-end', marginBottom: 22 }}>
        <div>
          <h1 style={{ margin: 0, fontSize: 26, letterSpacing: '-0.025em', fontWeight: 640 }}>
            {greeting()}
          </h1>
          <div className="hint" style={{ marginTop: 4 }}>
            {status.state === 'ready'
              ? `Engine ${status.version ?? ''} is running on this machine. Everything below comes from your local database.`
              : status.lastError ?? 'Starting the local engine…'}
          </div>
        </div>
        <div className="row">
          <Button icon="plus" variant="primary" onClick={() => navigate('/create')}>
            New project
          </Button>
          <Button icon="folder" onClick={() => navigate('/projects')}>
            All projects
          </Button>
        </div>
      </div>

      <div className="grid-4" style={{ marginBottom: 22 }}>
        <Stat label="Projects" value={usage.data?.projects ?? 0} icon="folder" loading={usage.loading} />
        <Stat label="Clips generated" value={usage.data?.clips ?? 0} icon="film" loading={usage.loading} />
        <Stat label="Renders" value={usage.data?.renders ?? 0} icon="download" loading={usage.loading} />
        <Stat
          label="Render storage"
          value={bytes(usage.data?.render_bytes ?? 0)}
          icon="database"
          loading={usage.loading}
        />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.9fr) minmax(0, 1fr)', gap: 18 }}>
        <section>
          <SectionTitle
            title="Recent projects"
            hint="Newest first, straight from SQLite."
            right={
              items.length > 0 ? (
                <Button small variant="ghost" icon="right" onClick={() => navigate('/projects')}>
                  See all
                </Button>
              ) : null
            }
          />
          {projects.error ? (
            <div className="card-quiet" style={{ padding: 16, color: 'var(--c-danger)' }}>{projects.error}</div>
          ) : items.length === 0 && !projects.loading ? (
            <div className="card">
              <EmptyState
                icon="film"
                title="No projects yet"
                body="Import a long video and TWISTCLIP finds the moments worth keeping, captions them and renders vertical clips."
                action={
                  <Button icon="plus" variant="primary" onClick={() => navigate('/create')}>
                    Import a video
                  </Button>
                }
              />
            </div>
          ) : (
            <div style={{ display: 'grid', gap: 10 }}>
              {items.map((project) => (
                <ProjectRow key={project.id} project={project} onOpen={() => navigate(`/project/${project.id}`)} />
              ))}
              {projects.loading && items.length === 0
                ? [0, 1, 2].map((key) => <div key={key} className="skeleton" style={{ height: 78 }} />)
                : null}
            </div>
          )}
        </section>

        <aside style={{ display: 'grid', gap: 14, alignContent: 'start' }}>
          <div className="card" style={{ padding: 16 }}>
            <div className="spread" style={{ marginBottom: 12 }}>
              <div style={{ fontWeight: 600, fontSize: 13 }}>Engine</div>
              <Badge tone={status.state === 'ready' ? 'ok' : status.state === 'failed' ? 'danger' : 'warn'}>
                {status.state}
              </Badge>
            </div>
            <div style={{ display: 'grid', gap: 9 }}>
              {readiness.length === 0 ? (
                <div className="skeleton" style={{ height: 54 }} />
              ) : (
                readiness.map((row) => (
                  <div key={row.label} className="spread" style={{ fontSize: 12.5 }}>
                    <span className="row" style={{ gap: 7 }}>
                      <span className="dot" data-tone={row.ok ? 'ok' : 'warn'} />
                      {row.label}
                    </span>
                    <span className="hint" style={{ textAlign: 'right', maxWidth: 150, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {row.detail}
                    </span>
                  </div>
                ))
              )}
            </div>
            <hr className="divider" style={{ margin: '12px 0' }} />
            <div className="spread" style={{ fontSize: 12.5 }}>
              <span className="hint">Disk</span>
              <span className="mono" style={{ color: 'var(--c-muted)' }}>
                {freeGb.toFixed(0)} GB free
              </span>
            </div>
            <div style={{ marginTop: 6 }}>
              <Progress value={usedPct} />
            </div>
            <div className="hint" style={{ marginTop: 10 }}>
              {(health as Health | null)?.engine ? `Engine ${String((health as Health).engine)}` : 'Health check pending'}
            </div>
          </div>

          <div className="card" style={{ padding: 16 }}>
            <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 10 }}>Shortcuts</div>
            {[
              ['New project', 'Ctrl N'],
              ['Import video', 'Ctrl I'],
              ['Command palette', 'Ctrl K'],
              ['Projects', 'Ctrl 3'],
            ].map(([label, keys]) => (
              <div key={label} className="spread" style={{ fontSize: 12.5, padding: '3px 0' }}>
                <span className="hint">{label}</span>
                <span className="kbd">{keys}</span>
              </div>
            ))}
          </div>
        </aside>
      </div>
    </div>
  );
}

function Stat({
  label,
  value,
  icon,
  loading,
}: {
  label: string;
  value: number | string;
  icon: string;
  loading?: boolean;
}): React.JSX.Element {
  return (
    <div className="stat">
      <div className="spread">
        <span className="hint" style={{ textTransform: 'uppercase', letterSpacing: '0.06em', fontSize: 10.5 }}>
          {label}
        </span>
        <Icon name={icon} size={14} className="text-faint" />
      </div>
      {loading ? (
        <div className="skeleton" style={{ height: 30, width: '60%', marginTop: 8 }} />
      ) : (
        <b>{value}</b>
      )}
    </div>
  );
}

function ProjectRow({ project, onOpen }: { project: Project; onOpen: () => void }): React.JSX.Element {
  const tone = STATUS_TONE[project.status] ?? 'default';
  return (
    <button
      type="button"
      className="card"
      onClick={onOpen}
      style={{
        display: 'grid',
        gridTemplateColumns: '104px 1fr auto',
        gap: 14,
        alignItems: 'center',
        padding: 10,
        textAlign: 'left',
        cursor: 'pointer',
        border: '1px solid var(--c-line)',
        background: 'var(--c-surface)',
      }}
    >
      <div className="poster" style={{ width: 104, height: 62, aspectRatio: 'auto' }}>
        <Poster project={project} />
      </div>
      <div style={{ minWidth: 0 }}>
        <div style={{ fontWeight: 560, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {project.title}
        </div>
        <div className="hint" style={{ marginTop: 2 }}>
          {project.source ? `${duration(project.source.duration_ms)} · ${project.source.width}×${project.source.height}` : 'No source'}
          {' · '}
          {plural(project.counts.clips, 'clip')} · {project.counts.rendered} rendered
        </div>
      </div>
      <div style={{ display: 'grid', justifyItems: 'end', gap: 5 }}>
        <Badge tone={tone}>{project.status}</Badge>
        <span className="hint">{relative(project.updated_at)}</span>
      </div>
    </button>
  );
}

export function Poster({ project }: { project: Project }): React.JSX.Element {
  const { client } = useEngine();
  if (!project.poster || !client) {
    return <Icon name="film" size={18} className="text-faint" />;
  }
  return (
    <img
      src={client.url(project.poster)}
      alt=""
      loading="lazy"
      style={{ width: '100%', height: '100%', objectFit: 'cover' }}
      onError={(event) => {
        (event.currentTarget as HTMLImageElement).style.display = 'none';
      }}
    />
  );
}
