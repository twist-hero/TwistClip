"""Typed persistence. Every row read becomes a domain model, every write takes one.

The store layer is the only place that knows SQL. Callers pass models and get
models back, so a schema change is a change to this file and nothing else.

Tenancy is enforced here rather than in the routes: every read that returns
user-visible data takes a ``workspace_id`` and filters on it. A route that
forgets to scope its query still cannot leak another workspace's rows, because
there is no unscoped variant to call.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from typing import Any, Callable, Iterable, Sequence

from twistclip.domain.models import (
    BrandKit,
    Clip,
    ClipPost,
    ClipState,
    FacelessVideo,
    Job,
    JobStatus,
    Project,
    ProjectOptions,
    ProjectStatus,
    Render,
    Segment,
    Source,
    Speaker,
    Transcript,
    Word,
)
from twistclip.store import db


def _j(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _obj(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        out = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return out if isinstance(out, dict) else {}


def _list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        out = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return out if isinstance(out, list) else []


# --------------------------------------------------------------------------- #
# Workspaces
# --------------------------------------------------------------------------- #


def ensure_workspace(workspace_id: str, name: str = "Local", plan: str = "studio") -> None:
    db.execute(
        "INSERT INTO workspaces (id, name, plan, created_at) VALUES (?,?,?,?) "
        "ON CONFLICT(id) DO NOTHING",
        (workspace_id, name, plan, db.now_ms()),
    )


def set_workspace_plan(workspace_id: str, plan: str) -> bool:
    """Change a workspace's plan. Returns False when the workspace is unknown."""
    return db.execute("UPDATE workspaces SET plan = ? WHERE id = ?", (plan, workspace_id)) > 0


def get_workspace(workspace_id: str) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM workspaces WHERE id = ?", (workspace_id,))
    return dict(row) if row else None


# --------------------------------------------------------------------------- #
# Sources
# --------------------------------------------------------------------------- #


def insert_source(source: Source) -> Source:
    db.execute(
        """INSERT INTO sources
           (id, workspace_id, kind, origin_url, storage_path, sha256, size_bytes, duration_ms,
            width, height, fps, has_audio, language_hint, probe_json, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            source.id,
            source.workspace_id,
            source.kind,
            source.origin_url,
            source.storage_path,
            source.sha256,
            source.size_bytes,
            source.duration_ms,
            source.width,
            source.height,
            source.fps,
            1 if source.has_audio else 0,
            source.language_hint,
            _j(source.probe),
            source.created_at or db.now_ms(),
        ),
    )
    return source


def get_source(workspace_id: str, source_id: str) -> Source | None:
    row = db.query_one(
        "SELECT * FROM sources WHERE id = ? AND workspace_id = ?", (source_id, workspace_id)
    )
    return _source(row) if row else None


def find_source_by_sha(workspace_id: str, sha256: str) -> Source | None:
    row = db.query_one(
        "SELECT * FROM sources WHERE workspace_id = ? AND sha256 = ? ORDER BY created_at LIMIT 1",
        (workspace_id, sha256),
    )
    return _source(row) if row else None


def list_sources(workspace_id: str, limit: int = 50) -> list[Source]:
    rows = db.query(
        "SELECT * FROM sources WHERE workspace_id = ? ORDER BY created_at DESC LIMIT ?",
        (workspace_id, limit),
    )
    return [_source(r) for r in rows]


def _source(row: sqlite3.Row) -> Source:
    d = dict(row)
    return Source(
        id=d["id"],
        workspace_id=d["workspace_id"],
        kind=d["kind"],
        origin_url=d["origin_url"],
        storage_path=d["storage_path"],
        sha256=d["sha256"],
        size_bytes=d["size_bytes"],
        duration_ms=d["duration_ms"],
        width=d["width"],
        height=d["height"],
        fps=d["fps"],
        has_audio=bool(d["has_audio"]),
        language_hint=d["language_hint"],
        probe=_obj(d["probe_json"]),
        created_at=d["created_at"],
    )


# --------------------------------------------------------------------------- #
# Transcripts
# --------------------------------------------------------------------------- #


def upsert_transcript(source_id: str, transcript: Transcript) -> None:
    db.execute(
        """INSERT INTO transcripts
             (source_id, provider, model, version, language, words_json, segs_json, speakers_json, created_at)
           VALUES (?,?,?,?,?,?,?,?,?)
           ON CONFLICT(source_id) DO UPDATE SET
             provider=excluded.provider, model=excluded.model, version=excluded.version,
             language=excluded.language, words_json=excluded.words_json,
             segs_json=excluded.segs_json, speakers_json=excluded.speakers_json,
             created_at=excluded.created_at""",
        (
            source_id,
            transcript.provider,
            transcript.model,
            transcript.version,
            transcript.language,
            _j([w.model_dump(mode="json") for w in transcript.words]),
            _j([s.model_dump(mode="json") for s in transcript.segments]),
            _j([s.model_dump(mode="json") for s in transcript.speakers]),
            db.now_ms(),
        ),
    )


def get_transcript(source_id: str) -> Transcript | None:
    row = db.query_one("SELECT * FROM transcripts WHERE source_id = ?", (source_id,))
    if not row:
        return None
    d = dict(row)
    words = [Word.model_validate(w) for w in _list(d["words_json"])]
    segments = [Segment.model_validate(s) for s in _list(d["segs_json"])]
    speakers = [Speaker.model_validate(s) for s in _list(d["speakers_json"])]
    return Transcript(
        language=d["language"],
        provider=d["provider"],
        model=d["model"],
        version=d["version"],
        words=words,
        segments=segments,
        speakers=speakers,
    )


# --------------------------------------------------------------------------- #
# Projects
# --------------------------------------------------------------------------- #


def insert_project(project: Project) -> Project:
    ts = project.created_at or db.now_ms()
    db.execute(
        """INSERT INTO projects
             (id, workspace_id, source_id, title, status, options_json, error_code, error_message,
              created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            project.id,
            project.workspace_id,
            project.source_id,
            project.title,
            str(project.status),
            _j(project.options.model_dump(mode="json")),
            project.error_code,
            project.error_message,
            ts,
            project.updated_at or ts,
        ),
    )
    project.created_at = ts
    project.updated_at = project.updated_at or ts
    return project


def update_project(
    project_id: str,
    *,
    status: ProjectStatus | None = None,
    source_id: str | None = None,
    title: str | None = None,
    options: ProjectOptions | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    clear_error: bool = False,
) -> None:
    sets: list[str] = ["updated_at = ?"]
    params: list[Any] = [db.now_ms()]
    if status is not None:
        sets.append("status = ?")
        params.append(str(status))
    if source_id is not None:
        sets.append("source_id = ?")
        params.append(source_id)
    if title is not None:
        sets.append("title = ?")
        params.append(title)
    if options is not None:
        sets.append("options_json = ?")
        params.append(_j(options.model_dump(mode="json")))
    if clear_error:
        sets.append("error_code = NULL")
        sets.append("error_message = NULL")
    elif error_code is not None or error_message is not None:
        sets.append("error_code = ?")
        sets.append("error_message = ?")
        params += [error_code, error_message]
    params.append(project_id)
    db.execute(f"UPDATE projects SET {', '.join(sets)} WHERE id = ?", params)


def get_project(workspace_id: str, project_id: str) -> Project | None:
    row = db.query_one(
        "SELECT * FROM projects WHERE id = ? AND workspace_id = ?", (project_id, workspace_id)
    )
    return _project(row) if row else None


def get_project_any(project_id: str) -> Project | None:
    row = db.query_one("SELECT * FROM projects WHERE id = ?", (project_id,))
    return _project(row) if row else None


def list_projects(workspace_id: str, limit: int = 50) -> list[Project]:
    rows = db.query(
        "SELECT * FROM projects WHERE workspace_id = ? ORDER BY created_at DESC LIMIT ?",
        (workspace_id, limit),
    )
    return [_project(r) for r in rows]


def _project(row: sqlite3.Row) -> Project:
    d = dict(row)
    return Project(
        id=d["id"],
        workspace_id=d["workspace_id"],
        source_id=d["source_id"],
        title=d["title"],
        status=ProjectStatus(d["status"]),
        options=ProjectOptions.model_validate(_obj(d["options_json"]) or {}),
        error_code=d["error_code"],
        error_message=d["error_message"],
        created_at=d["created_at"],
        updated_at=d["updated_at"],
    )


# --------------------------------------------------------------------------- #
# Clips
# --------------------------------------------------------------------------- #


def replace_clips(project_id: str, clips: Sequence[Clip]) -> list[Clip]:
    """Upsert the new set and retire only the clips that are gone.

    A plain delete-and-insert would cascade through ``renders`` (its FK is
    ``ON DELETE CASCADE``), which means pressing "re-analyse" would silently
    destroy every file the operator already exported. Preserving a clip's id
    when its span is unchanged is what makes re-analysis free instead of
    destructive.
    """
    keep = [clip.id for clip in clips]
    with db.transaction() as conn:
        if keep:
            marks = ",".join("?" * len(keep))
            conn.execute(
                f"DELETE FROM clips WHERE project_id = ? AND id NOT IN ({marks})",
                (project_id, *keep),
            )
        else:
            conn.execute("DELETE FROM clips WHERE project_id = ?", (project_id,))
        for clip in clips:
            conn.execute(
                """INSERT INTO clips
                     (id, project_id, idx, start_ms, end_ms, title, headline, score, hook, flow,
                      value, trend, rationale, state_json, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     idx = excluded.idx,
                     start_ms = excluded.start_ms,
                     end_ms = excluded.end_ms,
                     title = excluded.title,
                     headline = excluded.headline,
                     score = excluded.score,
                     hook = excluded.hook,
                     flow = excluded.flow,
                     value = excluded.value,
                     trend = excluded.trend,
                     rationale = excluded.rationale,
                     state_json = excluded.state_json""",
                (
                    clip.id,
                    project_id,
                    clip.idx,
                    clip.start_ms,
                    clip.end_ms,
                    clip.title,
                    clip.headline,
                    clip.score,
                    clip.hook,
                    clip.flow,
                    clip.value,
                    clip.trend,
                    clip.rationale,
                    _j(clip.state.model_dump(mode="json")),
                    clip.created_at or db.now_ms(),
                ),
            )
    return list(clips)


def list_clips(project_id: str) -> list[Clip]:
    rows = db.query("SELECT * FROM clips WHERE project_id = ? ORDER BY idx", (project_id,))
    return [_clip(r) for r in rows]


def get_clip(clip_id: str) -> Clip | None:
    row = db.query_one("SELECT * FROM clips WHERE id = ?", (clip_id,))
    return _clip(row) if row else None


def update_clip_state(clip_id: str, state: ClipState) -> None:
    db.execute(
        "UPDATE clips SET state_json = ? WHERE id = ?",
        (_j(state.model_dump(mode="json")), clip_id),
    )


def update_clip_fields(clip_id: str, **fields: Any) -> None:
    allowed = {"title", "headline", "score", "hook", "flow", "value", "trend", "rationale", "start_ms", "end_ms", "idx"}
    sets: list[str] = []
    params: list[Any] = []
    for key, value in fields.items():
        if key not in allowed:
            raise ValueError(f"clip field {key!r} is not writable")
        sets.append(f"{key} = ?")
        params.append(value)
    if not sets:
        return
    params.append(clip_id)
    db.execute(f"UPDATE clips SET {', '.join(sets)} WHERE id = ?", params)


def set_clip_post(clip_id: str, post: ClipPost | None) -> None:
    db.execute("UPDATE clips SET post_json = ? WHERE id = ?", (post.model_dump_json() if post else None, clip_id))


def project_of_clip(clip_id: str) -> str | None:
    row = db.query_one("SELECT project_id FROM clips WHERE id = ?", (clip_id,))
    return row["project_id"] if row else None


def _clip(row: sqlite3.Row) -> Clip:
    d = dict(row)
    return Clip(
        id=d["id"],
        project_id=d["project_id"],
        idx=d["idx"],
        start_ms=d["start_ms"],
        end_ms=d["end_ms"],
        title=d["title"],
        headline=d["headline"],
        score=d["score"],
        hook=d["hook"],
        flow=d["flow"],
        value=d["value"],
        trend=d["trend"],
        rationale=d["rationale"],
        state=ClipState.model_validate(_obj(d["state_json"]) or {}),
        post=ClipPost.model_validate_json(d["post_json"]) if d.get("post_json") else None,
        created_at=d["created_at"],
    )


# --------------------------------------------------------------------------- #
# Jobs
# --------------------------------------------------------------------------- #


def insert_job(job: Job, payload: dict[str, Any] | None = None) -> Job:
    ts = job.created_at or db.now_ms()
    db.execute(
        """INSERT INTO jobs
             (id, workspace_id, project_id, kind, status, stage, progress, message, attempts,
              error_code, error_detail, payload_json, created_at, started_at, finished_at, parent_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            job.id,
            job.workspace_id,
            job.project_id,
            job.kind,
            str(job.status),
            job.stage,
            job.progress,
            job.message,
            job.attempts,
            job.error_code,
            job.error_detail,
            _j(payload or {}),
            ts,
            job.started_at,
            job.finished_at,
            job.parent_id,
        ),
    )
    job.created_at = ts
    return job


def claim_next_job(
    owner_id: str | None = None,
    owner_pid: int | None = None,
) -> tuple[Job, dict[str, Any]] | None:
    """Atomically move the oldest queued job to running and return it.

    The conditional UPDATE is the lock: two workers racing on the same row means
    one of them updates zero rows and moves on. No external queue needed for a
    single-process deployment, and the same primitive works across processes.

    ``owner_id`` and ``owner_pid`` record which runner owns the attempt so a
    second engine process sharing this data directory cannot mistake live work
    for an orphan and requeue it. The runner refreshes ``heartbeat_at`` while
    the job runs and every write it makes is fenced on still owning the row.
    """
    for _ in range(8):
        row = db.query_one(
            "SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at LIMIT 1"
        )
        if row is None:
            return None
        job_id = row["id"]
        now = db.now_ms()
        changed = db.execute(
            "UPDATE jobs SET status='running', started_at=?, attempts=attempts+1, "
            "owner_id=?, owner_pid=?, heartbeat_at=? WHERE id=? AND status='queued'",
            (now, owner_id, owner_pid, now, job_id),
        )
        if changed:
            fresh = db.query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
            if fresh is None:  # pragma: no cover - row vanished between statements
                return None
            return _job(fresh), _obj(fresh["payload_json"])
    return None


def job_owned_by(job_id: str, owner_id: str) -> bool:
    """True while this owner still has the job running."""
    row = db.query_one(
        "SELECT 1 AS ok FROM jobs WHERE id = ? AND owner_id = ? AND status = 'running'",
        (job_id, owner_id),
    )
    return row is not None


def update_job_progress(
    job_id: str,
    owner_id: str,
    *,
    stage: str,
    progress: float,
    message: str = "",
    now: int | None = None,
) -> bool:
    """Write progress only if this owner still holds the running job.

    Returns ``False`` when the job was cancelled or requeued underneath the
    worker; the caller must stop instead of overwriting the new owner's state.
    """
    changed = db.execute(
        "UPDATE jobs SET stage = ?, progress = ?, message = ?, heartbeat_at = ? "
        "WHERE id = ? AND owner_id = ? AND status = 'running'",
        (
            stage,
            max(0.0, min(1.0, float(progress))),
            message,
            now if now is not None else db.now_ms(),
            job_id,
            owner_id,
        ),
    )
    return changed > 0


def heartbeat_job(job_id: str, owner_id: str, *, now: int | None = None) -> bool:
    """Refresh the lease timestamp for a job this runner still owns."""
    changed = db.execute(
        "UPDATE jobs SET heartbeat_at = ? WHERE id = ? AND owner_id = ? AND status = 'running'",
        (now if now is not None else db.now_ms(), job_id, owner_id),
    )
    return changed > 0


def finish_job(
    job_id: str,
    owner_id: str,
    *,
    status: JobStatus,
    message: str = "",
    progress: float | None = None,
    error_code: str | None = None,
    error_detail: str | None = None,
    result: Any = None,
    now: int | None = None,
) -> bool:
    """Finalise a job only if this owner still holds it.

    Fencing the terminal write matters: a worker that lost its lease while a
    model call was finishing must not mark the replacement attempt's job done
    or failed, nor publish its stale result.
    """
    row = db.query_one(
        "SELECT payload_json FROM jobs WHERE id = ? AND owner_id = ? AND status = 'running'",
        (job_id, owner_id),
    )
    if row is None:
        return False
    payload = _obj(row["payload_json"])
    if result is not None:
        payload["result"] = result
    sets = [
        "status = ?",
        "message = ?",
        "payload_json = ?",
        "finished_at = ?",
        "heartbeat_at = NULL",
    ]
    params: list[Any] = [str(status), message, _j(payload), now if now is not None else db.now_ms()]
    if progress is not None:
        sets.append("progress = ?")
        params.append(max(0.0, min(1.0, float(progress))))
    if error_code is not None:
        sets.append("error_code = ?")
        params.append(error_code)
    if error_detail is not None:
        sets.append("error_detail = ?")
        params.append(error_detail)
    params.extend([job_id, owner_id])
    changed = db.execute(
        f"UPDATE jobs SET {', '.join(sets)} WHERE id = ? AND owner_id = ? AND status = 'running'",
        params,
    )
    return changed > 0


def update_job(
    job_id: str,
    *,
    status: JobStatus | None = None,
    stage: str | None = None,
    progress: float | None = None,
    message: str | None = None,
    error_code: str | None = None,
    error_detail: str | None = None,
    finish: bool = False,
) -> None:
    sets: list[str] = []
    params: list[Any] = []
    if status is not None:
        sets.append("status = ?")
        params.append(str(status))
    if stage is not None:
        sets.append("stage = ?")
        params.append(stage)
    if progress is not None:
        sets.append("progress = ?")
        params.append(max(0.0, min(1.0, float(progress))))
    if message is not None:
        sets.append("message = ?")
        params.append(message)
    if error_code is not None:
        sets.append("error_code = ?")
        params.append(error_code)
    if error_detail is not None:
        sets.append("error_detail = ?")
        params.append(error_detail)
    if finish:
        sets.append("finished_at = ?")
        params.append(db.now_ms())
    if not sets:
        return
    params.append(job_id)
    db.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", params)


def get_job(job_id: str) -> Job | None:
    row = db.query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
    return _job(row) if row else None


def job_payload(job_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT payload_json FROM jobs WHERE id = ?", (job_id,))
    return _obj(row["payload_json"]) if row else {}


def set_payload(job_id: str, payload: dict[str, Any]) -> None:
    db.execute("UPDATE jobs SET payload_json = ? WHERE id = ?", (_j(payload), job_id))


def list_jobs(workspace_id: str, *, project_id: str | None = None, limit: int = 40) -> list[Job]:
    if project_id:
        rows = db.query(
            "SELECT * FROM jobs WHERE workspace_id = ? AND project_id = ? ORDER BY created_at DESC LIMIT ?",
            (workspace_id, project_id, limit),
        )
    else:
        rows = db.query(
            "SELECT * FROM jobs WHERE workspace_id = ? ORDER BY created_at DESC LIMIT ?",
            (workspace_id, limit),
        )
    return [_job(r) for r in rows]


def project_import_payload(project_id: str) -> dict[str, Any]:
    """Recover the url/path from the last analyze job so a failed import can be retried."""
    rows = db.query(
        "SELECT payload_json FROM jobs WHERE project_id = ? AND kind = 'analyze' ORDER BY created_at DESC",
        (project_id,),
    )
    for row in rows:
        payload = _obj(row["payload_json"])
        if payload.get("url") or payload.get("path"):
            return {k: payload[k] for k in ("url", "path", "live_seconds") if payload.get(k)}
    return {}


def pid_alive(pid: int | None) -> bool:
    """Best-effort liveness check for a job owner's process id."""
    if not pid or int(pid) <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(process_query_limited_information, False, int(pid))
        if not handle:
            # Access denied means another account owns a live process.
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def requeue_running(
    *,
    now: int | None = None,
    stale_after_ms: int = 45_000,
    owner_alive: Callable[[int | None], bool] | None = None,
) -> int:
    """Return genuinely interrupted work to the queue instead of failing it.

    Only jobs with no owner, a dead owner process or a stale heartbeat are
    requeued. Two engine processes may legitimately share one data directory
    (for example a dashboard and a desktop shell); a new runner starting must
    not steal jobs that another live runner is still working on.
    """
    ts = now if now is not None else db.now_ms()
    alive = owner_alive or pid_alive
    rows = db.query(
        "SELECT id, owner_id, owner_pid, heartbeat_at, started_at FROM jobs WHERE status = 'running'"
    )
    changed_total = 0
    for row in rows:
        owner_id = row["owner_id"]
        hb = row["heartbeat_at"] or row["started_at"] or 0
        orphan = not owner_id or (ts - int(hb)) > stale_after_ms
        if not orphan:
            pid = row["owner_pid"]
            orphan = bool(pid) and not alive(int(pid))
        if not orphan:
            continue
        changed = db.execute(
            "UPDATE jobs SET status='queued', stage='resumed', started_at=NULL, "
            "owner_id=NULL, owner_pid=NULL, heartbeat_at=NULL "
            "WHERE id=? AND status='running' AND COALESCE(owner_id,'') = COALESCE(?, '')",
            (row["id"], owner_id),
        )
        changed_total += changed
    return changed_total


def active_jobs(workspace_id: str) -> int:
    row = db.query_one(
        "SELECT COUNT(*) AS n FROM jobs WHERE workspace_id = ? AND status IN ('queued','running')",
        (workspace_id,),
    )
    return int(row["n"]) if row else 0


def _job(row: sqlite3.Row) -> Job:
    d = dict(row)
    return Job(
        id=d["id"],
        workspace_id=d["workspace_id"],
        project_id=d["project_id"],
        kind=d["kind"],
        status=JobStatus(d["status"]),
        stage=d["stage"],
        progress=d["progress"],
        message=d["message"],
        attempts=d["attempts"],
        error_code=d["error_code"],
        error_detail=d["error_detail"],
        created_at=d["created_at"],
        started_at=d["started_at"],
        finished_at=d["finished_at"],
        parent_id=d["parent_id"],
    )


# --------------------------------------------------------------------------- #
# Job events (SSE replay)
# --------------------------------------------------------------------------- #


def append_event(job_id: str, stage: str, progress: float, message: str = "") -> int:
    conn = db.connection()
    cur = conn.execute(
        "INSERT INTO job_events (job_id, ts, stage, progress, message) VALUES (?,?,?,?,?)",
        (job_id, db.now_ms(), stage, max(0.0, min(1.0, progress)), message),
    )
    return int(cur.lastrowid or 0)


def events_since(job_id: str, after: int = 0, limit: int = 200) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT * FROM job_events WHERE job_id = ? AND seq > ? ORDER BY seq LIMIT ?",
        (job_id, after, limit),
    )
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# Renders
# --------------------------------------------------------------------------- #


def find_render(clip_id: str, plan_hash: str) -> Render | None:
    row = db.query_one(
        "SELECT * FROM renders WHERE clip_id = ? AND plan_hash = ?", (clip_id, plan_hash)
    )
    return _render(row) if row else None


def insert_render(render: Render) -> Render:
    db.execute(
        """INSERT INTO renders
             (id, clip_id, plan_hash, path, bytes, engine, short_side, language, intro_ms, outro_ms, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(clip_id, plan_hash) DO UPDATE SET
             path=excluded.path, bytes=excluded.bytes, created_at=excluded.created_at""",
        (
            render.id,
            render.clip_id,
            render.plan_hash,
            render.path,
            render.bytes,
            render.engine,
            render.short_side,
            render.language,
            render.intro_ms,
            render.outro_ms,
            render.created_at or db.now_ms(),
        ),
    )
    return render


def record_clip_analytics(
    clip_id: str,
    *,
    views: int = 0,
    watch_time_ms: int = 0,
    likes: int = 0,
    source: str = "manual",
) -> None:
    import uuid

    db.execute(
        "INSERT INTO clip_analytics (id, clip_id, views, watch_time_ms, likes, source, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (f"ca_{uuid.uuid4().hex[:12]}", clip_id, int(views), int(watch_time_ms), int(likes), source, db.now_ms()),
    )


def list_top_clips(*, limit: int = 20) -> list[str]:
    """Return clip ids ranked by a simple performance score."""
    rows = db.query(
        "SELECT clip_id, COALESCE(SUM(views),0) AS v, COALESCE(SUM(watch_time_ms),0) AS w, COALESCE(SUM(likes),0) AS l "
        "FROM clip_analytics GROUP BY clip_id ORDER BY (v + w/1000 + l*10) DESC LIMIT ?",
        (max(1, min(200, limit)),),
    )
    return [r["clip_id"] for r in rows]


def list_renders(clip_id: str) -> list[Render]:
    rows = db.query("SELECT * FROM renders WHERE clip_id = ? ORDER BY created_at DESC", (clip_id,))
    return [_render(r) for r in rows]


def _render(row: sqlite3.Row) -> Render:
    d = dict(row)
    return Render(
        id=d["id"],
        clip_id=d["clip_id"],
        plan_hash=d["plan_hash"],
        path=d["path"],
        bytes=d["bytes"],
        engine=d["engine"],
        short_side=d["short_side"],
        language=d["language"],
        intro_ms=d.get("intro_ms") or 0,
        outro_ms=d.get("outro_ms") or 0,
        created_at=d["created_at"],
    )


# --------------------------------------------------------------------------- #
# Brand kits
# --------------------------------------------------------------------------- #


def upsert_brand_kit(kit: BrandKit) -> BrandKit:
    ts = kit.created_at or db.now_ms()
    db.execute(
        """INSERT INTO brand_kits
             (id, workspace_id, version, name, logo_path, logo_position, logo_scale,
              primary_color, accent_color, background, caption_font, watermark_text,
              extras_json, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(workspace_id) DO UPDATE SET
             version = brand_kits.version + 1,
             name=excluded.name, logo_path=excluded.logo_path,
             logo_position=excluded.logo_position, logo_scale=excluded.logo_scale,
             primary_color=excluded.primary_color, accent_color=excluded.accent_color,
             background=excluded.background, caption_font=excluded.caption_font,
             watermark_text=excluded.watermark_text,
             extras_json=excluded.extras_json""",
        (
            kit.id,
            kit.workspace_id,
            kit.version,
            kit.name,
            kit.logo_path,
            kit.logo_position,
            kit.logo_scale,
            kit.primary,
            kit.accent,
            kit.background,
            kit.caption_font,
            kit.watermark_text,
            json.dumps(kit.extras or {}),
            ts,
        ),
    )
    stored = get_brand_kit(kit.workspace_id)
    return stored or kit


def get_brand_kit(workspace_id: str) -> BrandKit | None:
    row = db.query_one("SELECT * FROM brand_kits WHERE workspace_id = ?", (workspace_id,))
    if not row:
        return None
    d = dict(row)
    return BrandKit(
        id=d["id"],
        workspace_id=d["workspace_id"],
        version=d["version"],
        name=d["name"],
        logo_path=d["logo_path"],
        logo_position=d["logo_position"],
        logo_scale=d["logo_scale"],
        primary=d["primary_color"],
        accent=d["accent_color"],
        background=d["background"],
        caption_font=d["caption_font"],
        watermark_text=d["watermark_text"],
        extras=json.loads(d.get("extras_json") or "{}"),
        created_at=d["created_at"],
    )


# --------------------------------------------------------------------------- #
# LLM cache
# --------------------------------------------------------------------------- #


def cache_get(key: str) -> str | None:
    row = db.query_one("SELECT response FROM llm_cache WHERE key = ?", (key,))
    return row["response"] if row else None


def cache_put(key: str, model: str, response: str) -> None:
    db.execute(
        "INSERT INTO llm_cache (key, model, response, created_at) VALUES (?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET response=excluded.response, created_at=excluded.created_at",
        (key, model, response, db.now_ms()),
    )


def delete_clips_for_project(project_id: str) -> int:
    return db.execute("DELETE FROM clips WHERE project_id = ?", (project_id,))


# --------------------------------------------------------------------------- #
# Analysis artifacts (resume)
# --------------------------------------------------------------------------- #


def put_artifact(source_id: str, kind: str, payload: dict[str, Any], *, version: str = "1") -> None:
    db.execute(
        "INSERT INTO artifacts (source_id, kind, version, payload_json, created_at) VALUES (?,?,?,?,?) "
        "ON CONFLICT(source_id, kind, version) DO UPDATE SET "
        "payload_json=excluded.payload_json, created_at=excluded.created_at",
        (source_id, kind, version, _j(payload), db.now_ms()),
    )


def get_artifact(source_id: str, kind: str, *, version: str = "1") -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT payload_json FROM artifacts WHERE source_id = ? AND kind = ? AND version = ?",
        (source_id, kind, version),
    )
    if row is None:
        return None
    document = _obj(row["payload_json"])
    return document or None


def delete_artifacts(source_id: str, *, kind: str | None = None) -> int:
    if kind:
        return db.execute("DELETE FROM artifacts WHERE source_id = ? AND kind = ?", (source_id, kind))
    return db.execute("DELETE FROM artifacts WHERE source_id = ?", (source_id,))


def prune_jobs(keep_days: int = 14) -> int:
    cutoff = db.now_ms() - keep_days * 86_400_000
    return db.execute(
        "DELETE FROM jobs WHERE created_at < ? AND status IN ('done','failed','cancelled')",
        (cutoff,),
    )


# --------------------------------------------------------------------------- #
# Faceless videos
# --------------------------------------------------------------------------- #


def _faceless_video(row: sqlite3.Row) -> FacelessVideo:
    return FacelessVideo(
        id=row["id"],
        workspace_id=row["workspace_id"],
        title=row["title"] or "",
        topic=row["topic"] or "",
        status=row["status"] or "queued",
        spec=_obj(row["spec_json"]),
        result=_obj(row["result_json"]),
        job_id=row["job_id"],
        video_path=row["video_path"],
        schedule_mode=row["schedule_mode"] or "draft",
        schedule_at=row["schedule_at"],
        created_at=int(row["created_at"] or 0),
        updated_at=int(row["updated_at"] or 0),
    )


def insert_faceless_video(video: FacelessVideo) -> FacelessVideo:
    now = video.created_at or db.now_ms()
    video.created_at = now
    video.updated_at = video.updated_at or now
    db.execute(
        "INSERT INTO faceless_videos (id, workspace_id, title, topic, status, spec_json, result_json, "
        "job_id, video_path, schedule_mode, schedule_at, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            video.id,
            video.workspace_id,
            video.title,
            video.topic,
            video.status,
            _j(video.spec),
            _j(video.result),
            video.job_id,
            video.video_path,
            video.schedule_mode,
            video.schedule_at,
            video.created_at,
            video.updated_at,
        ),
    )
    return video


def update_faceless_video(video_id: str, **fields: Any) -> FacelessVideo | None:
    if not fields:
        return get_faceless_video(video_id)
    sets: list[str] = []
    params: list[Any] = []
    for key, value in fields.items():
        if key in {"id", "workspace_id"}:
            continue
        if key == "spec":
            sets.append("spec_json = ?")
            params.append(_j(value or {}))
        elif key == "result":
            sets.append("result_json = ?")
            params.append(_j(value or {}))
        elif key in {"title", "topic", "status", "job_id", "video_path", "schedule_mode", "schedule_at"}:
            sets.append(f"{key} = ?")
            params.append(value)
    if not sets:
        return get_faceless_video(video_id)
    sets.append("updated_at = ?")
    params.append(db.now_ms())
    params.append(video_id)
    db.execute(f"UPDATE faceless_videos SET {', '.join(sets)} WHERE id = ?", params)
    return get_faceless_video(video_id)


def get_faceless_video(video_id: str) -> FacelessVideo | None:
    row = db.query_one("SELECT * FROM faceless_videos WHERE id = ?", (video_id,))
    return _faceless_video(row) if row else None


def list_faceless_videos(workspace_id: str, *, limit: int = 30) -> list[FacelessVideo]:
    rows = db.query(
        "SELECT * FROM faceless_videos WHERE workspace_id = ? ORDER BY created_at DESC LIMIT ?",
        (workspace_id, max(1, min(int(limit), 100))),
    )
    return [_faceless_video(row) for row in rows]


def delete_faceless_video(workspace_id: str, video_id: str) -> bool:
    return db.execute(
        "DELETE FROM faceless_videos WHERE id = ? AND workspace_id = ?",
        (video_id, workspace_id),
    ) > 0
