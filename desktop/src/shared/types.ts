/**
 * The contract between the engine (FastAPI, Python) and this client.
 *
 * Shapes mirror `apps/api/routes.py` view helpers exactly. Nothing here is
 * aspirational: if a field is not returned by the engine today it is not in
 * these types, so the UI cannot render a value that does not exist.
 */

export type ProjectStatus = 'pending' | 'ingesting' | 'analysing' | 'ready' | 'failed';

export interface SourceView {
  id: string;
  kind: string;
  filename: string;
  duration_ms: number;
  width: number;
  height: number;
  fps: number;
  has_audio: boolean;
  size_bytes: number;
  origin_url: string | null;
  sha256: string;
}

export interface RenderView {
  id: string;
  plan_hash: string;
  bytes: number;
  short_side: number;
  created_at: number;
  present: boolean;
  url: string | null;
}

export interface CropSettings {
  mode: 'fill' | 'fit' | 'split' | 'three' | 'four' | 'screenshare' | 'gameplay' | 'subject';
  zoom: number;
  focus_x: number;
  focus_y: number;
  keyframes: Array<Record<string, number>>;
}

export interface CaptionSettings {
  enabled: boolean;
  template: string;
  font: string | null;
  safe_areas: string[];
  max_chars_per_line: number;
  max_lines: number;
  uppercase: boolean;
  highlight: string;
  offset_y: number;
  headline_position: 'top' | 'center' | 'bottom';
  headline_size: number;
  translate_to: string;
}

export interface AudioSettings {
  normalize: boolean;
  target_lufs: number;
  true_peak: number;
  highpass_hz: number;
  deess: boolean;
  music_asset: string | null;
  music_gain_db: number;
}

export interface EffectsSettings {
  look: 'none' | 'warm' | 'cool' | 'mono' | 'vivid';
  vignette: boolean;
  sharpen: number;
  fade_in: number;
  fade_out: number;
  brightness: number;
  contrast: number;
  saturation: number;
  mirror: boolean;
  speed: number;
  upscale: boolean;
  upscale_strength: number;
  broll: boolean;
  broll_every_s: number;
  broll_len_s: number;
}

export interface OverlaySpec {
  kind: string;
  path?: string | null;
  text?: string | null;
  position?: string;
  scale?: number;
  opacity?: number;
  start_ms?: number;
  end_ms?: number;
  [key: string]: unknown;
}

export interface ClipState {
  trim: [number, number] | null;
  ratio: string;
  crop: CropSettings;
  captions: CaptionSettings;
  audio: AudioSettings;
  effects: EffectsSettings;
  overlays: OverlaySpec[];
  deleted_words: number[];
  headline: string | null;
  show_headline: boolean;
  languages: string[];
  revision: number;
}

export interface Clip {
  id: string;
  project_id: string;
  idx: number;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  title: string;
  score: number;
  reasons: string[];
  state: ClipState;
  created_at: number;
  updated_at: number;
  renders: RenderView[];
}

export interface ProjectCounts {
  clips: number;
  rendered: number;
}

export interface Job {
  id: string;
  project_id: string | null;
  initiator_id?: string;
  kind: string;
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
  progress: number;
  stage: string;
  message: string;
  payload: Record<string, unknown>;
  error_code: string | null;
  error_message: string | null;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
}

export interface Project {
  id: string;
  title: string;
  status: ProjectStatus;
  created_at: number;
  updated_at: number;
  options: ProjectOptions;
  source: SourceView | null;
  error: { code: string; message: string } | null;
  counts: ProjectCounts;
  poster: string | null;
  auto_edit: boolean;
  jobs: Job[];
  clips?: Clip[];
}

export interface ProjectOptions {
  clip_count: number;
  min_duration_ms: number;
  max_duration_ms: number;
  ratio: string;
  crop_mode: string;
  caption_template: string;
  captions: boolean;
  language: string;
  translate_to: string[];
  safe_areas: string[];
  normalize_audio: boolean;
  target_lufs: number;
  source_range: [number, number] | null;
  scorer: 'auto' | 'heuristic' | 'model' | 'clipsai';
  genre: string;
  [key: string]: unknown;
}

export interface Me {
  workspace: { id: string; name: string };
  entitlements: {
    plan: string;
    max_input_seconds: number;
    max_projects?: number;
    max_render_short_side?: number;
    [key: string]: unknown;
  };
  features: {
    url_import: boolean;
    asr: string[];
    model_scoring: boolean;
    keys: boolean;
  };
}

export interface Capabilities {
  ratios: string[];
  short_sides: number[];
  caption_templates: Array<{
    id: string;
    words: number;
    chars: number;
    lines: number;
    uppercase: boolean;
    karaoke: boolean;
  }>;
  safe_areas: string[];
  crop_modes: string[];
  scorers: string[];
  plans: string[];
}

export interface Usage {
  projects: number;
  clips: number;
  renders: number;
  render_bytes: number;
  jobs: Record<string, number>;
  media_bytes: number;
  free_gb: number;
  total_gb: number;
}

export interface StorageProject {
  id: string;
  title: string;
  created_at: number;
  source_bytes: number;
  render_bytes: number;
  total_bytes: number;
  counts: { clips: number; renders: number };
  busy: boolean;
}

export interface Storage {
  projects: StorageProject[];
  totals: {
    projects_bytes: number;
    posters_bytes: number;
    work_bytes: number;
    assets_bytes: number;
    data_bytes: number;
    free_gb: number;
    total_gb: number;
  };
  data_dir: string;
}

export interface Asset {
  name: string;
  bytes: number;
  created_at: number;
  kind: 'image' | 'audio' | 'video' | 'font' | 'file';
  ext: string;
}

export interface BrandKit {
  workspace_id: string;
  name: string;
  logo_path: string | null;
  logo_position: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';
  logo_scale: number;
  primary: string;
  accent: string;
  background: string;
  caption_font: string | null;
  watermark_text: string | null;
  extras: Record<string, unknown>;
  created_at: number;
  updated_at: number;
}

export interface Health {
  status: string;
  engine: string;
  [key: string]: unknown;
}

export interface SavedSetting {
  /** Present for non-secret settings (URLs, model names). */
  value?: string;
  /** Present for secrets: whether a value is stored, never the value. */
  set?: boolean;
  mask?: string;
  from_env: boolean;
  env: string | null;
}

export interface SettingsSnapshot {
  workspace: string;
  plan: string;
  concurrency: number;
  data_dir: string;
  work_dir: string;
  renders_dir: string;
  ffmpeg: string | null;
  ffprobe: string | null;
  ytdlp: string | null;
  llm: { base_url: string; model: string; key_set: boolean; env: string };
  asr: {
    configured: string;
    model: string;
    device: string;
    faster_whisper: boolean;
    groq: boolean;
  };
  keys: Record<string, SavedSetting>;
  ready: { speech: boolean; model: boolean };
  caps: {
    ratios: string[];
    short_sides: number[];
    caption_templates: string[];
    crop_modes: string[];
  };
}

export interface Diagnostics {
  ffmpeg: string;
  ffmpeg_path: string | null;
  ffprobe_path: string | null;
  libx264: boolean;
  ass: boolean;
  loudnorm: boolean;
  hardware: string[];
  ytdlp: string | null;
  asr: Record<string, boolean>;
  data_dir: string;
  workspace: string;
  plan: string;
}

export interface LogLine {
  seq: number;
  t: number;
  level: string;
  text: string;
}

export interface ExportItem {
  id: string;
  clip_id: string;
  path: string;
  bytes: number;
  short_side: number;
  created_at: number;
  url: string | null;
}

export interface PackageItem {
  name: string;
  bytes: number;
  url: string;
}

export interface PostizStatus {
  available: boolean;
  oauth_configured: boolean;
  token_type: 'oauth' | 'api_key' | 'none';
}

export interface PostizIntegration {
  id: string;
  name: string;
  providerIdentifier: string;
  picture?: string | null;
  disabled?: boolean;
}

export interface CaptionsResponse {
  cues: Array<{ start_ms: number; end_ms: number; text: string; style: string }>;
  srt: string;
  vtt: string;
  template: string;
  plan_hash: string;
}

