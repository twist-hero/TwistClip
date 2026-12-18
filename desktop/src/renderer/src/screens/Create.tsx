import { useCallback, useMemo, useRef, useState } from 'react';
import type { Capabilities, Me, Project } from '@shared/types';
import { useEngine, useQuery } from '@/lib/hooks';
import { navigate } from '@/lib/router';
import { useToast } from '@/lib/toast';
import { bytes, plural, titleCase } from '@/lib/format';
import { Badge, Button, EmptyState, Field, Icon, SectionTitle, Segmented, Select, Slider, Toggle } from '@/components/ui';

type Mode = 'file' | 'link' | 'live';

interface Queued {
  key: string;
  label: string;
  size: number;
  state: 'waiting' | 'uploading' | 'creating' | 'done' | 'failed';
  detail?: string;
  projectId?: string;
}

const RATIOS = [
  { value: '9:16', label: '9:16 · vertical' },
  { value: '16:9', label: '16:9 · landscape' },
  { value: '1:1', label: '1:1 · square' },
  { value: '4:5', label: '4:5 · portrait' },
];

export function CreateScreen(): React.JSX.Element {
  const { client } = useEngine();
  const toast = useToast();
  const base = client?.base ?? '';

  const me = useQuery<Me>(`me:create:${base}`, (signal) => client!.get<Me>('/api/v1/me', signal), {
    enabled: Boolean(client),
  });
  const caps = useQuery<Capabilities>(
    `caps:create:${base}`,
    (signal) => client!.get<Capabilities>('/api/v1/capabilities', signal),
    { enabled: Boolean(client) },
  );

  const [mode, setMode] = useState<Mode>('file');
  const [paths, setPaths] = useState<string[]>([]);
  const [url, setUrl] = useState('');
  const [liveSeconds, setLiveSeconds] = useState(60);
  const [queue, setQueue] = useState<Queued[]>([]);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const dropRef = useRef<HTMLInputElement>(null);

  const [clipCount, setClipCount] = useState(6);
  const [targetSeconds, setTargetSeconds] = useState(45);
  const [ratio, setRatio] = useState('9:16');
  const [template, setTemplate] = useState('word-cut');
  const [scorer, setScorer] = useState<'auto' | 'heuristic' | 'model' | 'clipsai'>('auto');
  const [language, setLanguage] = useState('en');
  const [captions, setCaptions] = useState(true);

  const templates = useMemo(
    () => caps.data?.caption_templates ?? [],
    [caps.data],
  );

  const options = useMemo(
    () => ({
      clip_count: clipCount,
      min_duration_ms: Math.max(5_000, Math.round((targetSeconds * 1000 * 2) / 3)),
      max_duration_ms: Math.round((targetSeconds * 1000 * 4) / 3),
      ratio,
      caption_template: template,
      captions,
      language,
      scorer,
    }),
    [clipCount, targetSeconds, ratio, template, captions, language, scorer],
  );

  const pickFiles = useCallback(async () => {
    const picked = await window.twistclip.pickVideo();
    if (picked.length) setPaths((current) => [...new Set([...current, ...picked])]);
  }, []);

  const start = useCallback(async () => {
    if (!client || busy) return;
    setBusy(true);
    const created: string[] = [];
    try {
      if (mode === 'file') {
        const droppedFiles = Array.from(dropRef.current?.files ?? []);
        const items: Array<{ label: string; size: number; path?: string; file?: File }> = [
          ...paths.map((path) => ({ label: path.split(/[\\/]/).pop() ?? path, size: 0, path })),
          ...droppedFiles.map((file) => ({ label: file.name, size: file.size, file })),
        ];
        if (items.length === 0) {
          toast.warn('Choose a video first', 'Use the picker or drop files onto this window.');
          return;
        }
        setQueue(
          items.map((item, index) => ({
            key: `q${index}`,
            label: item.label,
            size: item.size,
            state: 'waiting' as const,
          })),
        );

        for (let index = 0; index < items.length; index += 1) {
          const item = items[index]!;
          const update = (patch: Partial<Queued>): void => {
            setQueue((current) =>
              current.map((row, position) => (position === index ? { ...row, ...patch } : row)),
            );
          };
          try {
            let sourceId: string | undefined;
            if (item.file) {
              update({ state: 'uploading' });
              const uploaded = await client.upload<{ source: { id: string } }>(
                '/api/v1/uploads',
                item.file,
                item.file.name,
              );
              sourceId = uploaded.source.id;
            }
            update({ state: 'creating' });
            const project = await client.post<Project>('/api/v1/projects', {
              title: item.label.replace(/\.[^.]+$/, ''),
              source_id: sourceId,
              path: sourceId ? undefined : item.path,
              options,
              analyse: true,
            });
            created.push(project.id);
            update({ state: 'done', projectId: project.id });
          } catch (caught) {
            update({ state: 'failed', detail: caught instanceof Error ? caught.message : String(caught) });
          }
        }
      } else {
        const label = mode === 'live' ? 'Live capture' : url;
        setQueue([{ key: 'q0', label, size: 0, state: 'creating' }]);
        const project = await client.post<Project>('/api/v1/projects', {
          url,
          live_seconds: mode === 'live' ? liveSeconds : undefined,
          options,
          analyse: true,
        });
        created.push(project.id);
        setQueue([{ key: 'q0', label, size: 0, state: 'done', projectId: project.id }]);
      }

      if (created.length === 1) {
        toast.success('Project created', 'Analysis is queued. The clip list appears as soon as it finishes.');
        navigate(`/project/${created[0]}`);
      } else if (created.length > 1) {
        toast.success(`${created.length} projects queued`, 'Each video is analysed independently.');
        navigate('/projects');
      }
    } catch (caught) {
      toast.error('Could not create the project', caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }, [busy, client, liveSeconds, mode, options, paths, toast, url]);

  const urlImport = me.data?.features.url_import ?? false;

  return (
    <div className="page" style={{ maxWidth: 1180 }}>
      <div style={{ marginBottom: 20 }}>
        <h1 style={{ margin: 0, fontSize: 24, fontWeight: 640, letterSpacing: '-0.02em' }}>Create</h1>
        <div className="hint" style={{ marginTop: 4 }}>
          One long video in, a ranked set of captioned shorts out. Nothing leaves this machine unless you add a provider key.
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.55fr) minmax(0, 1fr)', gap: 18 }}>
        <section className="card" style={{ padding: 18 }}>
          <div className="spread" style={{ marginBottom: 14 }}>
            <div style={{ fontWeight: 600 }}>Source</div>
            <Segmented<Mode>
              value={mode}
              onChange={setMode}
              options={[
                { value: 'file', label: 'Files' },
                { value: 'link', label: 'Link' },
                { value: 'live', label: 'Live' },
              ]}
            />
          </div>

          {mode === 'file' ? (
            <>
              <div
                onDragOver={(event) => {
                  event.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(event) => {
                  event.preventDefault();
                  setDragging(false);
                  const input = dropRef.current;
                  if (!input || !event.dataTransfer.files.length) return;
                  input.files = event.dataTransfer.files;
                  // Force a change event so React sees the new list.
                  input.dispatchEvent(new Event('change', { bubbles: true }));
                }}
                style={{
                  border: `1px dashed ${dragging ? 'var(--c-accent)' : 'var(--c-line)'}`,
                  background: dragging ? 'color-mix(in oklab, var(--c-accent) 8%, transparent)' : 'var(--c-raised)',
                  borderRadius: 12,
                  padding: '28px 18px',
                  textAlign: 'center',
                  transition: 'border-color 120ms ease, background 120ms ease',
                }}
              >
                <input
                  ref={dropRef}
                  type="file"
                  accept="video/*"
                  multiple
                  style={{ display: 'none' }}
                  onChange={(event) => {
                    const files = Array.from(event.target.files ?? []);
                    if (files.length) {
                      setQueue(
                        files.map((file, index) => ({
                          key: `d${index}`,
                          label: file.name,
                          size: file.size,
                          state: 'waiting',
                        })),
                      );
                    }
                  }}
                />
                <div className="row" style={{ justifyContent: 'center', gap: 10, marginBottom: 8 }}>
                  <Icon name="upload" size={18} className="text-muted" />
                  <span style={{ fontWeight: 560 }}>Drop videos here</span>
                </div>
                <div className="hint" style={{ marginBottom: 12 }}>
                  MP4, MOV, MKV, WebM. Dropped files are streamed into the engine; picked files are read in place.
                </div>
                <div className="row" style={{ justifyContent: 'center' }}>
                  <Button small icon="folder" onClick={() => void pickFiles()}>
                    Choose files
                  </Button>
                </div>
              </div>

              {paths.length > 0 ? (
                <div style={{ marginTop: 12, display: 'grid', gap: 6 }}>
                  {paths.map((path) => (
                    <div key={path} className="spread card-quiet" style={{ padding: '8px 10px' }}>
                      <span className="row" style={{ gap: 8, minWidth: 0 }}>
                        <Icon name="film" size={14} />
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {path.split(/[\\/]/).pop()}
                        </span>
                      </span>
                      <button
                        type="button"
                        className="icon-btn"
                        aria-label="Remove"
                        onClick={() => setPaths((current) => current.filter((item) => item !== path))}
                      >
                        <Icon name="x" size={12} />
                      </button>
                    </div>
                  ))}
                </div>
              ) : null}
            </>
          ) : (
            <div style={{ display: 'grid', gap: 12 }}>
              <Field
                label={mode === 'live' ? 'Stream URL' : 'Video URL'}
                placeholder="https://www.youtube.com/watch?v=…"
                value={url}
                onChange={(event) => setUrl(event.target.value)}
              />
              {mode === 'live' ? (
                <Slider
                  label="Capture length"
                  min={10}
                  max={600}
                  step={10}
                  suffix=" s"
                  value={liveSeconds}
                  onChange={setLiveSeconds}
                />
              ) : null}
              {!urlImport ? (
                <div className="card-quiet" style={{ padding: 10, fontSize: 12.5, color: 'var(--c-warn)' }}>
                  yt-dlp was not found, so link import is unavailable. Put <span className="mono">yt-dlp.exe</span> next to the
                  app or set <span className="mono">TWISTCLIP_YTDLP</span>. File import works without it.
                </div>
              ) : null}
              <div className="hint">
                Only download media you have the right to use. TWISTCLIP runs the downloader locally; nothing is uploaded to a
                third party.
              </div>
            </div>
          )}

          {queue.length > 0 ? (
            <div style={{ marginTop: 16 }}>
              <SectionTitle title="Queue" hint="Each file becomes one project." />
              <div style={{ display: 'grid', gap: 6 }}>
                {queue.map((row) => (
                  <div key={row.key} className="spread card-quiet" style={{ padding: '8px 10px', fontSize: 12.5 }}>
                    <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{row.label}</span>
                    <span className="row" style={{ gap: 8 }}>
                      {row.size ? <span className="hint">{bytes(row.size)}</span> : null}
                      <Badge
                        tone={
                          row.state === 'done'
                            ? 'ok'
                            : row.state === 'failed'
                              ? 'danger'
                              : row.state === 'waiting'
                                ? 'default'
                                : 'accent'
                        }
                      >
                        {row.state}
                      </Badge>
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </section>

        <aside className="card" style={{ padding: 18, display: 'grid', gap: 14, alignContent: 'start' }}>
          <div style={{ fontWeight: 600 }}>Output plan</div>

          <Slider label="Clips to find" min={1} max={20} value={clipCount} onChange={setClipCount} />
          <Slider
            label="Target clip length"
            min={10}
            max={180}
            step={5}
            suffix=" s"
            value={targetSeconds}
            onChange={setTargetSeconds}
          />

          <Select label="Aspect ratio" value={ratio} onChange={(event) => setRatio(event.target.value)} options={RATIOS} />
          <Select
            label="Caption template"
            value={template}
            onChange={(event) => setTemplate(event.target.value)}
            options={
              templates.length
                ? templates.map((item) => ({ value: item.id, label: titleCase(item.id) }))
                : [{ value: 'word-cut', label: 'Word cut' }]
            }
          />
          <Select
            label="Scoring"
            value={scorer}
            onChange={(event) => setScorer(event.target.value as typeof scorer)}
            options={[
              { value: 'auto', label: 'Auto (model when keyed, else local)' },
              { value: 'heuristic', label: 'Local heuristic only' },
              { value: 'model', label: 'Model ranking' },
              { value: 'clipsai', label: 'ClipSai-style windowing' },
            ]}
          />
          <Select
            label="Spoken language"
            value={language}
            onChange={(event) => setLanguage(event.target.value)}
            options={[
              { value: 'en', label: 'English' },
              { value: 'fr', label: 'French' },
              { value: 'es', label: 'Spanish' },
              { value: 'tw', label: 'Twi' },
              { value: 'gaa', label: 'Ga' },
              { value: 'auto', label: 'Detect automatically' },
            ]}
          />

          <hr className="divider" />
          <Toggle checked={captions} onChange={setCaptions} label="Burn in captions" hint="Word-level cues from the transcript." />

          <div className="hint" style={{ lineHeight: 1.6 }}>
            {template === 'word-cut'
              ? 'Word cut shows one or two words at a time, matching how short-form platforms read.'
              : 'Template words, lines and casing come from the engine registry.'}
          </div>

          <Button
            variant="primary"
            icon={busy ? 'refresh' : 'sparkle'}
            disabled={busy || !client || (mode !== 'file' && !url)}
            onClick={() => void start()}
            style={{ height: 40 }}
          >
            {busy ? 'Working…' : mode === 'file' ? 'Analyse and clip' : 'Import and analyse'}
          </Button>

          <div className="hint">
            {me.data?.entitlements
              ? `${titleCase(me.data.entitlements.plan)} plan · up to ${Math.round(
                  Number(me.data.entitlements.max_input_seconds) / 60,
                )} min per source`
              : 'Reading entitlements…'}
          </div>
        </aside>
      </div>

      {!client ? (
        <div style={{ marginTop: 18 }}>
          <EmptyState title="Engine starting" body="The window is up before the engine finishes warming up. This panel fills in as soon as /health answers." />
        </div>
      ) : null}

      <div className="hint" style={{ marginTop: 18 }}>
        {plural(templates.length, 'caption template')} available.
      </div>
    </div>
  );
}
