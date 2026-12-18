-- TWISTCLIP schema.
-- Written to be valid on both SQLite (local) and Postgres (server): TEXT ids,
-- INTEGER epoch milliseconds, JSON stored as TEXT, no SQLite-only types.
-- The only dialect concessions are applied in db.py, not here.

CREATE TABLE IF NOT EXISTS workspaces (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL DEFAULT 'Local',
  plan        TEXT NOT NULL DEFAULT 'studio',
  created_at  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sources (
  id             TEXT PRIMARY KEY,
  workspace_id   TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  kind           TEXT NOT NULL DEFAULT 'upload',
  origin_url     TEXT,
  storage_path   TEXT NOT NULL,
  sha256         TEXT NOT NULL,
  size_bytes     INTEGER NOT NULL DEFAULT 0,
  duration_ms    INTEGER NOT NULL DEFAULT 0,
  width          INTEGER NOT NULL DEFAULT 0,
  height         INTEGER NOT NULL DEFAULT 0,
  fps            REAL    NOT NULL DEFAULT 0,
  has_audio      INTEGER NOT NULL DEFAULT 0,
  language_hint  TEXT,
  probe_json     TEXT NOT NULL DEFAULT '{}',
  created_at     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_sources_sha ON sources(sha256);
CREATE INDEX IF NOT EXISTS ix_sources_ws  ON sources(workspace_id, created_at DESC);

CREATE TABLE IF NOT EXISTS transcripts (
  source_id    TEXT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
  provider     TEXT NOT NULL DEFAULT 'sidecar',
  model        TEXT NOT NULL DEFAULT 'unknown',
  version      TEXT NOT NULL DEFAULT '1',
  language     TEXT NOT NULL DEFAULT 'en',
  words_json   TEXT NOT NULL DEFAULT '[]',
  segs_json    TEXT NOT NULL DEFAULT '[]',
  speakers_json TEXT NOT NULL DEFAULT '[]',
  created_at   INTEGER NOT NULL DEFAULT 0
);

-- Deterministic intermediates, keyed by the media, not by the project: two
-- projects on one file share them. `version` invalidates a kind of artifact
-- when the code that produces it changes.
CREATE TABLE IF NOT EXISTS artifacts (
  source_id    TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  kind         TEXT NOT NULL,
  version      TEXT NOT NULL DEFAULT '1',
  payload_json TEXT NOT NULL DEFAULT '{}',
  created_at   INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (source_id, kind, version)
);

CREATE TABLE IF NOT EXISTS projects (
  id             TEXT PRIMARY KEY,
  workspace_id   TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  source_id      TEXT,
  title          TEXT NOT NULL DEFAULT '',
  status         TEXT NOT NULL DEFAULT 'created',
  options_json   TEXT NOT NULL DEFAULT '{}',
  error_code     TEXT,
  error_message  TEXT,
  created_at     INTEGER NOT NULL DEFAULT 0,
  updated_at     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_projects_ws ON projects(workspace_id, created_at DESC);

CREATE TABLE IF NOT EXISTS clips (
  id          TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  idx         INTEGER NOT NULL DEFAULT 0,
  start_ms    INTEGER NOT NULL,
  end_ms      INTEGER NOT NULL,
  title       TEXT NOT NULL DEFAULT '',
  headline    TEXT,
  score       REAL NOT NULL DEFAULT 0,
  hook        REAL NOT NULL DEFAULT 0,
  flow        REAL NOT NULL DEFAULT 0,
  value       REAL NOT NULL DEFAULT 0,
  trend       REAL NOT NULL DEFAULT 0,
  rationale   TEXT NOT NULL DEFAULT '',
  state_json  TEXT NOT NULL DEFAULT '{}',
  created_at  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_clips_project ON clips(project_id, idx);
CREATE INDEX IF NOT EXISTS ix_clips_span ON clips(project_id, start_ms, end_ms);

CREATE TABLE IF NOT EXISTS jobs (
  id            TEXT PRIMARY KEY,
  workspace_id  TEXT NOT NULL,
  project_id    TEXT,
  kind          TEXT NOT NULL DEFAULT 'analyze',
  status        TEXT NOT NULL DEFAULT 'queued',
  stage         TEXT NOT NULL DEFAULT 'queued',
  progress      REAL NOT NULL DEFAULT 0,
  message       TEXT NOT NULL DEFAULT '',
  attempts      INTEGER NOT NULL DEFAULT 0,
  error_code    TEXT,
  error_detail  TEXT,
  payload_json  TEXT NOT NULL DEFAULT '{}',
  created_at    INTEGER NOT NULL DEFAULT 0,
  started_at    INTEGER,
  finished_at   INTEGER,
  parent_id     TEXT,
  owner_id      TEXT,
  owner_pid     INTEGER,
  heartbeat_at  INTEGER
);
CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status, created_at);
CREATE INDEX IF NOT EXISTS ix_jobs_project ON jobs(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS job_events (
  seq       INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id    TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  ts        INTEGER NOT NULL DEFAULT 0,
  stage     TEXT NOT NULL DEFAULT '',
  progress  REAL NOT NULL DEFAULT 0,
  message   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_events_job ON job_events(job_id, seq);

CREATE TABLE IF NOT EXISTS renders (
  id          TEXT PRIMARY KEY,
  clip_id     TEXT NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
  plan_hash   TEXT NOT NULL,
  path        TEXT NOT NULL,
  bytes       INTEGER NOT NULL DEFAULT 0,
  engine      TEXT NOT NULL DEFAULT '0.1.0',
  short_side  INTEGER NOT NULL DEFAULT 1080,
  language    TEXT,
  created_at  INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_renders_plan ON renders(clip_id, plan_hash);
CREATE INDEX IF NOT EXISTS ix_renders_clip ON renders(clip_id, created_at DESC);

CREATE TABLE IF NOT EXISTS brand_kits (
  id             TEXT PRIMARY KEY,
  workspace_id   TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
  version        INTEGER NOT NULL DEFAULT 1,
  name           TEXT NOT NULL DEFAULT 'Default',
  logo_path      TEXT,
  logo_position  TEXT NOT NULL DEFAULT 'top-right',
  logo_scale     REAL NOT NULL DEFAULT 0.12,
  primary_color  TEXT NOT NULL DEFAULT '#FFFFFF',
  accent_color   TEXT NOT NULL DEFAULT '#FFD400',
  background     TEXT NOT NULL DEFAULT '#000000',
  caption_font   TEXT NOT NULL DEFAULT 'Inter',
  watermark_text TEXT,
  extras_json    TEXT NOT NULL DEFAULT '{}',
  created_at     INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_brand_ws ON brand_kits(workspace_id);

CREATE TABLE IF NOT EXISTS faceless_videos (
  id             TEXT PRIMARY KEY,
  workspace_id   TEXT NOT NULL,
  title          TEXT NOT NULL DEFAULT '',
  topic          TEXT NOT NULL DEFAULT '',
  status         TEXT NOT NULL DEFAULT 'queued',
  spec_json      TEXT NOT NULL DEFAULT '{}',
  result_json    TEXT NOT NULL DEFAULT '{}',
  job_id         TEXT,
  video_path     TEXT,
  schedule_mode  TEXT NOT NULL DEFAULT 'draft',
  schedule_at    INTEGER,
  created_at     INTEGER NOT NULL DEFAULT 0,
  updated_at     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_faceless_ws ON faceless_videos(workspace_id, created_at DESC);

CREATE TABLE IF NOT EXISTS llm_cache (
  key         TEXT PRIMARY KEY,
  model       TEXT NOT NULL DEFAULT '',
  response    TEXT NOT NULL DEFAULT '',
  created_at  INTEGER NOT NULL DEFAULT 0
);

-- Clip performance analytics, used by the scoring feedback loop.
CREATE TABLE IF NOT EXISTS clip_analytics (
  id            TEXT PRIMARY KEY,
  clip_id       TEXT NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
  views         INTEGER NOT NULL DEFAULT 0,
  watch_time_ms INTEGER NOT NULL DEFAULT 0,
  likes         INTEGER NOT NULL DEFAULT 0,
  source        TEXT NOT NULL DEFAULT 'manual',
  recorded_at   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_clip_analytics_clip ON clip_analytics(clip_id, recorded_at DESC);
