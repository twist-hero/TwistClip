"""API routes.

Conventions enforced here, not in the client:

* every mutation returns the fresh resource, so the client never guesses state;
* every list is scoped to the current workspace by ``repo``;
* long work returns a job, never blocks a request;
* errors carry the domain's ``code`` so the UI can branch on a value.
"""

from __future__ import annotations
import asyncio
import base64
import contextlib
import json
import os
import platform
import shutil
import sys
import tempfile
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, AsyncIterator
from fastapi import (APIRouter, File, Request, UploadFile)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse)
from apps.api import away, leave, news, phone, pieces
from apps.api.schemas import (AnalyseRequest, BrandPatch, CaptionCuesPut, CaptionDraft, ClipPatch, ClipPostPut, ClipPostWrite, LookRequest, PackageRequest, ProjectBatchCreate, ProjectBatchItem, ProjectCreate, ProjectPatch, RenderRequest)
from twistclip import account, logs, settings
from twistclip.domain.entitlements import for_plan
from twistclip.domain.errors import MediaError, NotFound, ValidationError
from twistclip.domain.models import (SHORT_SIDES, BrandKit, CaptionCue, Clip, ClipPost, FacelessVideo, JobStatus, Project, ProjectOptions, ProjectStatus, Source, Transcript, Word, canvas_for, new_id)
from twistclip.media import captions as cap
from twistclip.media import branding, mac_voice, motion, motion_engine, plans, previews, probe
from twistclip.pipeline import (ingest, render, runner, transcribe)
from twistclip.store import db, repo
router = APIRouter()

def workspace_id(request: Request) -> str:
    return request.app.state.workspace_id

def _plan(request: Request) -> str:
    row = repo.get_workspace(workspace_id(request)) or {}
    return str(row.get('plan') or settings.get().default_plan)

def _source_view(source: Any) -> dict[str, Any] | None:
    if source is None:
        return
    return {'id': source.id, 'kind': source.kind, 'filename': Path(source.storage_path).name, 'duration_ms': source.duration_ms, 'width': source.width, 'height': source.height, 'fps': source.fps, 'has_audio': source.has_audio, 'size_bytes': source.size_bytes, 'origin_url': source.origin_url, 'sha256': source.sha256}

def _render_view(render: Any) -> dict[str, Any]:
    present = Path(render.path).is_file()
    if present:
        return {'id': render.id, 'plan_hash': render.plan_hash, 'bytes': render.bytes, 'short_side': render.short_side, 'created_at': render.created_at, 'intro_ms': render.intro_ms, 'outro_ms': render.outro_ms, 'present': present, 'url': f'/api/v1/files/{render.id}'}
    return {'id': None, 'plan_hash': None, 'bytes': None, 'short_side': None, 'created_at': None, 'present': None, 'url': None}

def _clip_view(clip: Clip, *, with_renders: bool=True) -> dict[str, Any]:
    data = clip.model_dump(mode='json')
    data['duration_ms'] = clip.duration_ms
    if with_renders:
        data['renders'] = [_render_view(r) for r in repo.list_renders(clip.id)]
    return data

def _project_view(project: Project, *, with_clips: bool=True) -> dict[str, Any]:
    source = repo.get_source(project.workspace_id, project.source_id) if project.source_id else None
    clips = repo.list_clips(project.id)
    rendered = sum((1 for c in clips if any((Path(r.path).is_file() for r in repo.list_renders(c.id)))))
    data = {'id': project.id, 'title': project.title, 'status': str(project.status), 'created_at': project.created_at, 'updated_at': project.updated_at, 'options': project.options.model_dump(mode='json'), 'source': _source_view(source), 'error': {'code': project.error_code, 'message': project.error_message} if project.error_code else None, 'counts': {'clips': len(clips), 'rendered': rendered}, 'poster': f'/api/v1/clips/{clips[0].id}/poster' if clips else None, 'auto_edit': (settings.get().renders_dir / project.id / 'auto.mp4').is_file(), 'jobs': [j.model_dump(mode='json') for j in repo.list_jobs(project.workspace_id, project_id=project.id, limit=8)]}
    if with_clips:
        data['clips'] = [_clip_view(c) for c in clips]
    return data

def _require_project(request: Request, project_id: str) -> Project:
    project = repo.get_project(workspace_id(request), project_id)
    if project is None:
        raise NotFound(f'No project {project_id}.', code='project_not_found')
    return project

def _require_clip(request: Request, clip_id: str) -> tuple[Clip, Project]:
    clip = repo.get_clip(clip_id)
    if clip is None:
        raise NotFound(f'No clip {clip_id}.', code='clip_not_found')
    project = repo.get_project(workspace_id(request), clip.project_id)
    if project is None:
        raise NotFound(f'No clip {clip_id} in this workspace.', code='clip_not_found')
    return clip, project

def _enqueue(request: Request, project: Project, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    job = runner.get_runner().submit(workspace_id=workspace_id(request), project_id=project.id, kind=kind, payload=payload)
    return job.model_dump(mode='json')

def _account_name(request: Request) -> str:
    '''Who signed in to the free account, for the round button. A phone does not get it.'''
    who = account.saved() if _is_local_client(request) else {}
    return who.get('name') or who.get('email') or ''

def _account_picture(request: Request) -> str:
    return account.picture() if _is_local_client(request) else ''

@router.get('/me')
def me(request: Request) -> dict[str, Any]:
    ws = workspace_id(request)
    row = repo.get_workspace(ws) or {}
    ents = for_plan(str(row.get('plan') or settings.get().default_plan))
    return {'workspace': {'id': ws, 'name': row.get('name', 'Local')}, 'entitlements': ents.as_dict(), 'features': {'url_import': ingest.ytdlp_available(), 'asr': transcribe.backends(), 'model_scoring': settings.keys_ready()['model'], 'keys': settings.keys_ready()}, 'phone': request.scope.get(phone.FLAG) is True, 'account': _account_name(request), 'account_picture': _account_picture(request)}

@router.get('/capabilities')
def capabilities() -> dict[str, Any]:
    '''Everything the client needs to render its controls, from one place.'''

    return {'ratios': ['9:16', '16:9', '1:1', '4:5'], 'short_sides': list(SHORT_SIDES), 'caption_templates': [{'id': t.name, 'words': t.max_words, 'chars': t.max_chars, 'lines': t.max_lines, 'uppercase': t.uppercase, 'karaoke': t.karaoke} for t in cap.TEMPLATES.values()], 'safe_areas': list(cap.SAFE_BOTTOM), 'crop_modes': ['fill', 'fit', 'subject'], 'scorers': ['auto', 'heuristic', 'model', 'clipsai'], 'plans': ['free', 'creator', 'studio', 'enterprise']}

@router.get('/projects')
def list_projects(request: Request, limit: int=50) -> dict[str, Any]:
    items = repo.list_projects(workspace_id(request), limit=max(1, min(200, limit)))
    return {'items': [_project_view(p, with_clips=False) for p in items]}

@router.post('/projects', status_code=201)
def create_project(request: Request, body: ProjectCreate) -> dict[str, Any]:
    ws = workspace_id(request)
    if not body.url and not body.path and not body.source_id:
        raise ValidationError('Attach a file, a link, or an existing source before creating a project.', code='source_required')
    opts = body.options or ProjectOptions()
    title = (body.title or '').strip()
    if not title:
        title = Path(body.path).stem if body.path else (body.url or 'New project')[:80]
    project = repo.insert_project(Project(workspace_id=ws, title=title, options=opts, source_id=body.source_id, created_at=db.now_ms(), updated_at=db.now_ms()))
    payload = {}
    if body.url:
        payload['url'] = body.url
    if body.path:
        payload['path'] = body.path
    if body.live_seconds:
        payload['live_seconds'] = body.live_seconds
    job = None
    if body.analyse:
        job = _enqueue(request, project, 'analyze', payload)
    view = _project_view(project)
    view['job'] = job
    return view

@router.post('/projects/batch', status_code=201)
@router.post('/batch', status_code=201)
@router.post('/batch/projects', status_code=201)
def create_projects_batch(request: Request, body: ProjectBatchCreate) -> dict[str, Any]:
    ws = workspace_id(request)
    items = list(body.items or [])
    if body.urls:
        items.extend((ProjectBatchItem(url=u) for u in body.urls))
    if body.paths:
        items.extend((ProjectBatchItem(path=p) for p in body.paths))
    if not items:
        raise ValidationError('Provide at least one file or link.', code='source_required')
    opts = body.options or ProjectOptions()
    projects = []
    jobs = []
    for item in items:
        if not item.url and not item.path and not item.source_id:
            raise ValidationError('Each item needs a file, a link, or a source id.', code='source_required')
        title = (item.title or '').strip()
        if not title:
            title = Path(item.path).stem if item.path else (item.url or 'New project')[:80]
        project = repo.insert_project(Project(workspace_id=ws, title=title, options=opts, source_id=item.source_id, created_at=db.now_ms(), updated_at=db.now_ms()))
        payload = {}
        if item.url:
            payload['url'] = item.url
        if item.path:
            payload['path'] = item.path
        if item.live_seconds:
            payload['live_seconds'] = item.live_seconds
        job = None
        if body.analyse:
            job = _enqueue(request, project, 'analyze', payload)
        view = _project_view(project)
        view['job'] = job
        projects.append(view)
        if job is None:
            continue
        jobs.append(job)
        continue
    return {'projects': projects, 'jobs': jobs, 'count': len(projects)}

@router.get('/projects/{project_id}')
def get_project(request: Request, project_id: str) -> dict[str, Any]:
    return _project_view(_require_project(request, project_id))

@router.patch('/projects/{project_id}')
def patch_project(request: Request, project_id: str, body: ProjectPatch) -> dict[str, Any]:
    project = _require_project(request, project_id)
    repo.update_project(project.id, title=body.title, options=body.options)
    return _project_view(_require_project(request, project_id))

@router.post('/projects/{project_id}/auto-edit')
def auto_edit(request: Request, project_id: str, body: dict[str, Any] | None=None) -> dict[str, Any]:
    project = _require_project(request, project_id)
    payload = body or {}
    job = _enqueue(request, project, 'auto_edit', payload)
    return job


@router.post('/projects/{project_id}/split')
def split_project(request: Request, project_id: str, body: dict[str, Any] | None=None) -> dict[str, Any]:
    project = _require_project(request, project_id)
    payload = body or {}
    job = _enqueue(request, project, 'split', payload)
    return job

@router.get('/projects/{project_id}/auto-edit/file')
def auto_edit_file(request: Request, project_id: str) -> FileResponse:
    project = _require_project(request, project_id)
    from pathlib import Path as _P
    target = settings.get().renders_dir / project.id / 'auto.mp4'
    if not target.is_file():
        raise NotFound('No auto-edit result yet.', code='no_result')
    return FileResponse(
        target,
        media_type='video/mp4',
        filename='auto.mp4',
        content_disposition_type='inline',
    )

@router.delete('/projects/{project_id}')
def delete_project(request: Request, project_id: str) -> dict[str, Any]:
    project = _require_project(request, project_id)
    finished = [render.path for clip in repo.list_clips(project.id) for render in repo.list_renders(clip.id)]
    # A worker gives up at its next step once its job is no longer running.
    db.execute(
        "UPDATE jobs SET status = 'cancelled', message = 'The project was deleted', finished_at = ? "
        "WHERE project_id = ? AND status IN ('queued', 'running')",
        (db.now_ms(), project.id),
    )
    # The row goes before the files: Windows refuses to delete a video that is
    # open somewhere, and that must not leave the project half deleted.
    db.execute('DELETE FROM projects WHERE id = ?', (project.id,))
    for path in finished:
        with contextlib.suppress(OSError):
            Path(path).unlink(missing_ok=True)
    shutil.rmtree(settings.get().renders_dir / project.id, ignore_errors=True)
    return {'deleted': project.id}

@router.post('/projects/{project_id}/analyse')
def reanalyse(request: Request, project_id: str, body: AnalyseRequest | None=None) -> dict[str, Any]:
    project = _require_project(request, project_id)
    supplied = {}
    if body is not None:
        if body.url:
            supplied['url'] = body.url
        if body.path:
            supplied['path'] = body.path
        if body.live_seconds:
            supplied['live_seconds'] = body.live_seconds
        if body.scoring_only:
            supplied['scoring_only'] = True
    if project.source_id:
        payload = {}
        if supplied.get('scoring_only'):
            payload['scoring_only'] = True
    elif supplied.get('url') or supplied.get('path'):
        payload = supplied
    else:
        payload = repo.project_import_payload(project.id)
        if supplied.get('live_seconds'):
            if payload.get('url') or payload.get('path'):
                payload['live_seconds'] = supplied['live_seconds']
        if supplied.get('scoring_only'):
            payload['scoring_only'] = True
    if not project.source_id and not payload.get('url') and not payload.get('path'):
        raise ValidationError('This project has no media attached. Start a new project and paste the link again.', code='source_missing')
    repo.update_project(project.id, status=ProjectStatus.CREATED, clear_error=True)
    return _enqueue(request, project, 'analyze', payload)

def _check_motion(project: Project, clip_ids: list[str] | None) -> None:
    '''Say it now, not halfway through an export, when the graphics cannot be drawn.'''

    if motion_engine.ready():
        return
    wanted = set(clip_ids or [])
    if any(c.state.motion for c in repo.list_clips(project.id) if not wanted or c.id in wanted):
        raise ValidationError(motion_engine.NOT_READY, code='motion_not_ready')

@router.post('/projects/{project_id}/render')
def render_project(request: Request, project_id: str, body: RenderRequest) -> dict[str, Any]:
    project = _require_project(request, project_id)
    clip_ids = body.clip_ids or [c.id for c in repo.list_clips(project.id)]
    if not clip_ids:
        raise ValidationError('This project has no clips to export.', code='no_clips')
    _check_motion(project, clip_ids)
    return _enqueue(request, project, 'render', {'clip_ids': clip_ids, 'short_side': body.short_side, 'preview': body.preview})

@router.post('/projects/{project_id}/package')
def package_project(request: Request, project_id: str, body: PackageRequest) -> dict[str, Any]:
    project = _require_project(request, project_id)
    return _enqueue(request, project, 'package', {'mode': body.mode, 'clip_ids': body.clip_ids or [], 'short_side': body.short_side, 'name': body.name})

@router.get('/clips/{clip_id}')
def get_clip(request: Request, clip_id: str) -> dict[str, Any]:
    clip, _ = _require_clip(request, clip_id)
    return _clip_view(clip)


@router.post('/clips/{clip_id}/analytics', status_code=200)
def record_clip_analytics(request: Request, clip_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    body = body or {}
    clip, _ = _require_clip(request, clip_id)
    repo.record_clip_analytics(
        clip.id,
        views=int(body.get('views') or 0),
        watch_time_ms=int(body.get('watch_time_ms') or 0),
        likes=int(body.get('likes') or 0),
        source=str(body.get('source') or 'manual'),
    )
    return {'ok': True}


@router.get('/analytics/top-clips')
def top_clips(request: Request, limit: int = 20) -> dict[str, Any]:
    ids = repo.list_top_clips(limit=limit)
    return {'clip_ids': ids}


@router.post('/clips/{clip_id}/publish', status_code=200)
def publish_clip(request: Request, clip_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    from twistclip.publish import accounts

    body = body or {}
    clip, project = _require_clip(request, clip_id)
    renders = repo.list_renders(clip.id)
    if not renders:
        raise ValidationError('Render the clip before publishing.', code='no_render')
    path = renders[0].path
    integration_ids = body.get('integration_ids') or []
    if not isinstance(integration_ids, list) or not integration_ids:
        raise ValidationError('Pick at least one social account.', code='no_integrations')
    content = str(body.get('content') or clip.title or '')
    schedule_type = str(body.get('schedule_type') or 'now')
    date = body.get('date')
    try:
        with tempfile.TemporaryDirectory(prefix='tc-tiktok-', dir=str(settings.get().work_dir), ignore_cleanup_errors=True) as folder:
            result = accounts.publish(
                path,
                account_ids=[str(x) for x in integration_ids],
                content=content,
                title=str(clip.title or ''),
                when=schedule_type,
                date=str(date) if date else None,
                tiktok_video=lambda tell: runner.tiktok_video(project, clip, renders[0], Path(folder), tell),
            )
    except accounts.PublishError as exc:
        raise ValidationError(str(exc), code='publish_refused') from exc
    return {'ok': True, 'result': result}


@router.post('/clips/{clip_id}/post')
def write_clip_post(request: Request, clip_id: str, body: ClipPostWrite | None=None) -> dict[str, Any]:
    '''Write a description and hashtags for this clip with the AI, and save them.'''

    from twistclip.llm.gateway import Gateway
    from twistclip.llm.posttext import write_post

    clip, project = _require_clip(request, clip_id)
    transcript = repo.get_transcript(project.source_id) if project.source_id else None
    start, end = plans.clip_window(clip)
    spoken = ' '.join(w.text for w in transcript.words_between(start, end)) if transcript else ''
    post = write_post(Gateway(), title=clip.title, transcript=spoken, fresh=bool(body and body.fresh))
    repo.set_clip_post(clip.id, post)
    return post.model_dump(mode='json')

@router.put('/clips/{clip_id}/post')
def save_clip_post(request: Request, clip_id: str, body: ClipPostPut) -> dict[str, Any]:
    '''Save the person's own edits to the description and hashtags.'''

    from twistclip.llm.posttext import clean_description, clean_hashtags

    clip, _ = _require_clip(request, clip_id)
    post = ClipPost(description=clean_description(body.description), hashtags=clean_hashtags(body.hashtags))
    repo.set_clip_post(clip.id, post if post.description or post.hashtags else None)
    return post.model_dump(mode='json')

@router.get('/clips/{clip_id}/explain')
def clip_explain(request: Request, clip_id: str) -> dict[str, Any]:
    """Why this clip was picked: score breakdown, rationale and transcript."""

    clip, project = _require_clip(request, clip_id)
    clips = repo.list_clips(project.id)
    ranked = sorted(clips, key=lambda c: -float(c.score or 0.0))
    rank = next((i + 1 for i, c in enumerate(ranked) if c.id == clip.id), None)

    weights = {"hook": 0.34, "flow": 0.20, "value": 0.30, "trend": 0.16}
    axes = []
    for key in ("hook", "flow", "value", "trend"):
        val = float(getattr(clip, key, 0.0) or 0.0)
        w = weights[key]
        axes.append(
            {
                "key": key,
                "label": key.capitalize(),
                "value": round(val, 1),
                "weight": w,
                "contribution": round(val * w, 2),
            }
        )

    transcript_text = ""
    word_count = 0
    if project.source_id:
        transcript = repo.get_transcript(project.source_id)
        if transcript is not None:
            words = transcript.words_between(clip.start_ms, clip.end_ms)
            transcript_text = " ".join(w.text for w in words).strip()
            word_count = len(words)

    return {
        "clip_id": clip.id,
        "title": clip.title,
        "headline": clip.headline,
        "start_ms": clip.start_ms,
        "end_ms": clip.end_ms,
        "duration_ms": clip.duration_ms,
        "score": round(float(clip.score or 0.0), 2),
        "axes": axes,
        "weights": weights,
        "rationale": clip.rationale,
        "transcript": transcript_text,
        "word_count": word_count,
        "scorer": project.options.scorer,
        "rank": rank,
        "total_clips": len(clips),
    }


@router.get('/clips/{clip_id}/envelope')
def clip_envelope(request: Request, clip_id: str) -> dict[str, Any]:
    clip, project = _require_clip(request, clip_id)
    source = repo.get_source(project.workspace_id, project.source_id) if project.source_id else None
    if source is None or not source.has_audio:
        return {'hop_ms': 250, 'start_ms': 0, 'values': []}
    from twistclip.pipeline import artifacts, transcribe
    from twistclip.media import audio as audio_mod
    env = artifacts.load_envelope(source)
    if env is None:
        try:
            env = audio_mod.envelope(source.storage_path)
        except Exception:
            env = None
        if env is not None:
            artifacts.save_envelope(source, env)
    if env is None:
        return {'hop_ms': 250, 'start_ms': 0, 'values': []}
    return {'hop_ms': env.hop_ms, 'start_ms': env.start_ms, 'values': [round(float(v), 2) for v in env.values]}

def _clip_source(project: Project) -> Any:
    source = repo.get_source(project.workspace_id, project.source_id) if project.source_id else None
    if source is None:
        raise NotFound('This clip has no source media.', code='source_missing')
    return source

@router.get('/clips/{clip_id}/preview')
def clip_preview(request: Request, clip_id: str) -> FileResponse:
    """A light copy of the clip's part of the video, made once, for the editor."""

    clip, project = _require_clip(request, clip_id)
    return FileResponse(previews.clip_preview(clip, _clip_source(project)), media_type='video/mp4')

@router.get('/projects/{project_id}/frames/{index}')
def project_frame(request: Request, project_id: str, index: int) -> FileResponse:
    """One of eight stills from the video, for the screen that shows the work."""

    project = _require_project(request, project_id)
    return FileResponse(previews.source_frame(_clip_source(project), index), media_type='image/jpeg')

@router.get('/clips/{clip_id}/words')
def clip_words(request: Request, clip_id: str) -> dict[str, Any]:
    """The spoken words in clip-local milliseconds, for cutting by text.

    Without a transcript there are no words, so ``quiet`` lists the silent parts
    measured from the sound instead.
    """

    from twistclip.media import audio as audio_mod
    from twistclip.pipeline import artifacts, autoedit
    clip, project = _require_clip(request, clip_id)
    source = _clip_source(project)
    transcript = repo.get_transcript(source.id)
    span = clip.duration_ms
    words = []
    for word in transcript.words_between(clip.start_ms, clip.end_ms) if transcript else []:
        start, end = max(0, word.start_ms - clip.start_ms), min(span, word.end_ms - clip.start_ms)
        if end > start:
            words.append({'text': word.text, 'start_ms': start, 'end_ms': end, 'filler': autoedit.is_filler(word.text)})
    quiet: list[list[int]] = []
    if not words and source.has_audio:
        env = artifacts.load_envelope(source)
        for a, b in audio_mod.silence_spans(env) if env is not None else []:
            start, end = max(0, a - clip.start_ms), min(span, b - clip.start_ms)
            if end - start >= 350:
                quiet.append([start, end])
    return {'words': words, 'quiet': quiet, 'duration_ms': span}

def _compile_caption_plan(clip: Clip, project: Project, *, watermark: str | None=None) -> Any:
    source = repo.get_source(project.workspace_id, project.source_id) if project.source_id else None
    if source is None:
        raise NotFound('This clip has no source media.', code='source_missing')
    transcript = repo.get_transcript(project.source_id) if project.source_id else None
    brand = repo.get_brand_kit(project.workspace_id)
    try:
        return render.compile_for(clip=clip, source=source, transcript=transcript, project=project, brand=brand, state=clip.state, watermark_text=watermark)
    except ValidationError:
        raise
    except Exception as exc:
        logs.get_logger().warning('Captions for %s could not be built', clip.id, exc_info=True)
        raise ValidationError('Captions could not be built for this clip. Check that it has a transcript.', code='captions_unavailable') from exc

def _logo_view(plan: Any) -> dict[str, Any] | None:
    logo = next((o for o in plan.overlays if o.kind == 'logo' and Path(o.asset).is_file()), None)
    if logo is None:
        return None
    return {'url': f'/brand/stamp?v={Path(logo.asset).stat().st_mtime_ns}', 'position': logo.position, 'opacity': logo.opacity, 'scale': logo.scale}

def _look_view(plan: Any) -> dict[str, Any]:
    return {'play_w': plan.play_w, 'play_h': plan.play_h, 'styles': {name: style.model_dump(mode='json') for name, style in plan.styles.items()}, 'cues': [cue.model_dump(mode='json') for cue in plan.cues if cue.style not in {'text', 'textbox'}]}

def _patched_kit(kit: BrandKit, patch: BrandPatch, *, clearable: set[str]) -> BrandKit:
    # A null clears the logo or the watermark text; elsewhere it means "no change".
    update = {k: v for k, v in patch.model_dump(exclude_unset=True).items() if v is not None or k in clearable}
    if isinstance(update.get('extras'), dict):
        update['extras'] = {**(kit.extras or {}), **update['extras']}
    return kit.model_copy(update=update)

@router.post('/look')
def options_look(request: Request, body: LookRequest) -> dict[str, Any]:
    '''How captions and logo will sit on a video made with these choices.

    Sample words go through the same compiler as an export, so they look the same
    in the finished file. The headline is left out: its words are only known once
    the clip is made. Nothing is stored.
    '''

    ws = workspace_id(request)
    brand = repo.get_brand_kit(ws)
    if body.brand is not None:
        # The logo file is stored the moment it is chosen, so the saved one is right.
        brand = _patched_kit(brand or BrandKit(workspace_id=ws), body.brand.model_copy(update={'logo_path': None}), clearable={'watermark_text'})
    source = repo.get_source(ws, body.source_id) if body.source_id else None
    if source is None:
        source = Source(workspace_id=ws, storage_path='', sha256='', duration_ms=60_000, width=1920, height=1080, fps=30, has_audio=True)
    spoken = 'This is how your captions will look in the finished video'.split()
    words = [Word(text=w, start_ms=i * 300, end_ms=(i + 1) * 300) for i, w in enumerate(spoken)]
    if body.mode == 'shorten':
        # Shorten keeps the video's own shape and adds captions only.
        if not body.options.captions or branding.captions_hidden(brand):
            return {'look': None, 'logo': None}
        k = min(1.0, 1080 / max(1, min(source.width, source.height)))
        plan = cap.build_caption_plan(words, template=body.options.caption_template, play_w=max(2, round(source.width * k)), play_h=max(2, round(source.height * k)), relative_start_ms=0, relative_end_ms=3300)
        return {'look': _look_view(plan) if plan else None, 'logo': None}
    source = source.model_copy(update={'duration_ms': max(source.duration_ms, 3300)})
    project = Project(workspace_id=ws, options=body.options)
    clip = Clip(project_id=project.id, idx=0, start_ms=0, end_ms=3300, headline='')
    mark = branding.watermark_text(brand, plan_watermark=for_plan(_plan(request)).watermark)
    plan = render.compile_for(clip=clip, source=source, transcript=Transcript(words=words), project=project, brand=brand, state=runner.clip_state(project), watermark_text=mark)
    return {'look': _look_view(plan.captions) if plan.captions else None, 'logo': _logo_view(plan)}

@router.get('/sources/{source_id}/frames/{index}')
def source_still(request: Request, source_id: str, index: int) -> FileResponse:
    '''One of eight stills from a video that has no project yet.'''

    source = repo.get_source(workspace_id(request), source_id)
    if source is None:
        raise NotFound(f'No source {source_id}.', code='source_not_found')
    return FileResponse(previews.source_frame(source, index, height=540), media_type='image/jpeg')

def _captions_payload(clip: Clip, project: Project, *, watermark: str | None=None) -> dict[str, Any]:
    plan = _compile_caption_plan(clip, project, watermark=watermark)
    caption_plan = plan.captions
    st = clip.state
    trim = st.trim if st.trim else [0, clip.duration_ms]
    trim_offset = int(trim[0]) if trim else 0
    if st.caption_cues is not None:
        editable = [{'start_ms': cue.start_ms, 'end_ms': cue.end_ms, 'text': cue.text} for cue in st.caption_cues]
    else:
        speed = st.effects.speed if st.effects.speed else 1.0
        editable = []
        for cue in caption_plan.cues if caption_plan else []:
            if cue.style != 'base':
                continue
            start = max(0, min(clip.duration_ms, trim_offset + plans.before_cuts(cue.start_ms * speed, plan.keep)))
            end = max(start, min(clip.duration_ms, trim_offset + plans.before_cuts(cue.end_ms * speed, plan.keep, is_end=True)))
            editable.append({'start_ms': start, 'end_ms': end, 'text': cap.cue_line(cue)})
    payload = {'cues': [], 'srt': '', 'vtt': '', 'template': st.captions.template, 'plan_hash': plan.plan_hash(), 'edited': st.caption_cues is not None, 'editable_cues': editable, 'keywords': list(st.captions.keywords), 'keep': plan.keep, 'body_ms': plan.body_ms}
    logo = _logo_view(plan)
    if logo:
        payload['logo'] = logo
    if st.motion:
        # The very drawings an export films, in the same order as the clip's own list.
        payload['motion'] = [motion.drawing(item, *canvas_for(plan.ratio, 1080)) for item in st.motion]
    if caption_plan is None or not caption_plan.cues:
        return payload
    payload['cues'] = [{'start_ms': cue.start_ms, 'end_ms': cue.end_ms, 'text': cap.cue_line(cue), 'style': cue.style} for cue in caption_plan.cues]
    # The same text with its colours and look, so the editor can draw what the export burns in.
    payload['look'] = _look_view(caption_plan)
    payload['srt'] = cap.to_srt(caption_plan)
    payload['vtt'] = cap.to_vtt(caption_plan)
    return payload

@router.get('/clips/{clip_id}/captions')
def clip_captions(request: Request, clip_id: str, fmt: str | None=None) -> Any:
    """The caption plan this clip would burn in, plus SRT and VTT sidecars.

    Compiled from the same function the renderer uses, so the file a user
    downloads and the text in the MP4 cannot disagree. Sidecar times are relative
    to the exported file's first frame, so they allow for an intro.
    ``editable_cues`` are the same lines in clip-local milliseconds, which is
    what the caption editor edits and ``PUT`` accepts.
    """

    clip, project = _require_clip(request, clip_id)
    if fmt in {'srt', 'vtt'}:
        plan = _compile_caption_plan(clip, project)
        caption_plan = plan.captions
        if caption_plan is None or not caption_plan.cues:
            body = ''
        else:
            if plan.intro:
                # The exported file starts with the intro, so the words come later.
                late = plan.intro.duration_ms
                caption_plan = caption_plan.model_copy(update={'cues': [cue.model_copy(update={'start_ms': cue.start_ms + late, 'end_ms': cue.end_ms + late}) for cue in caption_plan.cues]})
            body = cap.to_srt(caption_plan) if fmt == 'srt' else cap.to_vtt(caption_plan)
        return PlainTextResponse(body, headers={'content-disposition': f'attachment; filename="{clip.idx:02d}-{clip.id}.{fmt}"'})
    return _captions_payload(clip, project)

@router.post('/clips/{clip_id}/captions/draft')
def draft_clip_captions(request: Request, clip_id: str, body: CaptionDraft) -> dict[str, Any]:
    """The captions for edits that are not saved yet. Nothing is stored."""

    clip, project = _require_clip(request, clip_id)
    update: dict[str, Any] = {'state': body.state}
    if body.headline is not None:
        update['headline'] = body.headline[:120]
    brand = repo.get_brand_kit(project.workspace_id)
    ents = for_plan(_plan(request))
    return _captions_payload(clip.model_copy(update=update), project, watermark=branding.watermark_text(brand, plan_watermark=ents.watermark))

@router.put('/clips/{clip_id}/captions')
def put_clip_captions(request: Request, clip_id: str, body: CaptionCuesPut) -> dict[str, Any]:
    '''Save hand-edited caption cues, or reset them to the transcript.

    Cues are stored in clip-local milliseconds so a later trim shifts the render
    window, not the words. The response is the freshly compiled caption payload,
    exactly like ``GET``, so the editor preview and sidecars stay in step.
    '''

    clip, project = _require_clip(request, clip_id)
    if body.cues is None:
        cues = None
    else:
        duration = clip.duration_ms
        cues = []
        for index, item in enumerate(body.cues):
            if item.end_ms > duration:
                raise ValidationError('Caption cue times must stay inside the clip.', code='caption_time_out_of_range', detail={'index': index, 'start_ms': item.start_ms, 'end_ms': item.end_ms, 'clip_duration_ms': duration})
            text = ' '.join(item.text.split())
            if not text:
                raise ValidationError('Caption cue text cannot be empty.', code='caption_text_empty', detail={'index': index})
            cues.append(CaptionCue(start_ms=item.start_ms, end_ms=item.end_ms, text=text, style='base'))
    repo.update_clip_state(clip.id, clip.state.model_copy(update={'caption_cues': cues}))
    fresh = repo.get_clip(clip.id) or clip
    return _captions_payload(fresh, project)

@router.patch('/clips/{clip_id}')
def patch_clip(request: Request, clip_id: str, body: ClipPatch) -> dict[str, Any]:
    clip, _ = _require_clip(request, clip_id)
    if body.title is not None:
        repo.update_clip_fields(clip.id, title=body.title[:120])
    if body.headline is not None:
        repo.update_clip_fields(clip.id, headline=body.headline[:120])
    if body.state is not None:
        repo.update_clip_state(clip.id, body.state)
    fresh = repo.get_clip(clip.id)
    assert fresh is not None
    return _clip_view(fresh)

@router.post('/clips/{clip_id}/render')
def render_one(request: Request, clip_id: str, body: RenderRequest) -> dict[str, Any]:
    clip, project = _require_clip(request, clip_id)
    _check_motion(project, [clip.id])
    return _enqueue(request, project, 'render', {'clip_ids': [clip.id], 'short_side': body.short_side, 'preview': body.preview})

@router.get('/clips/{clip_id}/renders')
def clip_renders(request: Request, clip_id: str) -> dict[str, Any]:
    clip, _ = _require_clip(request, clip_id)
    return {'items': [_render_view(r) for r in repo.list_renders(clip.id)]}

@router.get('/clips/{clip_id}/poster')
def clip_poster(request: Request, clip_id: str, w: int=360) -> FileResponse:
    '''A still from inside the clip, generated once and cached.

    Analysis produces timings long before it produces pixels, so the grid needs a
    frame to show while the clip is unrendered. One ffmpeg seek per clip, then the
    file is served from the cache forever.
    '''

    clip, project = _require_clip(request, clip_id)
    if not project.source_id:
        raise NotFound('This clip has no source media.', code='source_missing')
    source = repo.get_source(project.workspace_id, project.source_id)
    if source is None:
        raise NotFound('The source media is gone.', code='source_missing')
    width = max(120, min(960, int(w)))
    folder = settings.get().data_dir / 'cache' / 'posters'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f'{clip.id}-{width}-{clip.start_ms}-{clip.end_ms}.jpg'
    if not target.is_file():
        at = (clip.start_ms + min(clip.end_ms - clip.start_ms, 2500)) / 1000.0
        argv = ['ffmpeg_bin_placeholder', '-y', '-hide_banner', '-v', 'error', '-ss', f'{at:.3f}', '-i', source.storage_path, '-frames:v', '1', '-vf', f'scale={width}:-2', '-q:v', '4', str(target)]
        from twistclip.media import ffmpeg
        argv[0] = ffmpeg.MediaBinaries().require_ffmpeg()
        try:
            ffmpeg.run(argv, timeout=120)
        except Exception as exc:
            raise NotFound(f'No poster could be generated: {exc}', code='poster_failed') from exc
    if not target.is_file():
        raise NotFound('That poster could not be generated.', code='poster_failed')
    return FileResponse(target, media_type='image/jpeg')

async def _store_upload(file: UploadFile, dest: Path, limit: int, too_large: str) -> int:
    '''Write an upload to disk in blocks and return its size. Leaves no partial file behind.'''

    size = 0
    try:
        with open(dest, 'wb') as fh:
            while block := await file.read(1048576):
                size += len(block)
                if size > limit:
                    raise ValidationError(too_large, code='source_too_large')
                fh.write(block)
    except OSError as exc:
        dest.unlink(missing_ok=True)
        logs.get_logger().warning('upload could not be stored: %s', exc)
        raise ValidationError('Could not store the file on this computer.', code='asset_store_failed') from exc
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return size

def _asset_dest(filename: str | None) -> tuple[Path, str]:
    folder = settings.get().assets_dir
    folder.mkdir(parents=True, exist_ok=True)
    safe = ''.join((c if c.isalnum() or c in '-_.' else '_' for c in filename or 'asset'))
    safe = safe.strip('._') or 'asset'
    return folder / f'{new_id('ast')}-{safe}', safe

@router.post('/uploads', status_code=201)
async def upload(request: Request, file: UploadFile=File(...)) -> dict[str, Any]:
    '''Store a video from this computer and register it as a source.'''

    ws = workspace_id(request)
    suffix = Path(file.filename or '').suffix.lower()
    if not suffix[1:].isalnum() or len(suffix) > 6:
        suffix = ''
    work = settings.get().work_dir
    work.mkdir(parents=True, exist_ok=True)
    stage = work / f'incoming-{os.urandom(6).hex()}{suffix}'
    try:
        await _store_upload(file, stage, ingest.MAX_BYTES, 'That upload is too large.')
        # Hashing and probing a long video takes a while; keep the app responsive.
        source = await run_in_threadpool(ingest.ingest_local, ws, stage, kind='upload', language_hint=None, move=True)
    finally:
        stage.unlink(missing_ok=True)
    return {'source': _source_view(source)}

@router.post('/uploads/parts', status_code=201)
def upload_begin(body: dict[str, Any]) -> dict[str, Any]:
    '''Start sending a video in pieces. Needs its name and size in bytes.'''

    return pieces.begin(body.get('name'), body.get('size'))

@router.put('/uploads/parts/{upload_id}/{number}')
async def upload_piece(request: Request, upload_id: str, number: int) -> dict[str, Any]:
    '''Store one piece, counted from 0. The body is the raw bytes.'''

    return await pieces.store(upload_id, number, request.stream())

@router.post('/uploads/parts/{upload_id}/finish', status_code=201)
def upload_finish(request: Request, upload_id: str) -> dict[str, Any]:
    '''Register the video once every piece has arrived.'''

    ws = workspace_id(request)
    stage = pieces.take(upload_id)
    try:
        source = ingest.ingest_local(ws, stage, kind='upload', language_hint=None, move=True)
    finally:
        stage.unlink(missing_ok=True)
    return {'source': _source_view(source)}

@router.delete('/uploads/parts/{upload_id}')
def upload_drop(upload_id: str) -> dict[str, Any]:
    pieces.drop(upload_id)
    return {'ok': True}

@router.post('/assets', status_code=201)
async def upload_asset(request: Request, file: UploadFile=File(...)) -> dict[str, Any]:
    '''Store an arbitrary file (background music, logo, ...) and return its path.'''

    dest, safe = _asset_dest(file.filename)
    size = await _store_upload(file, dest, ingest.MAX_BYTES, 'That file is too large.')
    return {'path': str(dest), 'name': safe, 'bytes': size}

_ASSET_KINDS = {'.png': 'image', '.jpg': 'image', '.jpeg': 'image', '.webp': 'image', '.gif': 'image', '.svg': 'image', '.mp3': 'audio', '.wav': 'audio', '.m4a': 'audio', '.aac': 'audio', '.ogg': 'audio', '.mp4': 'video', '.mov': 'video', '.mkv': 'video', '.webm': 'video', '.ttf': 'font', '.otf': 'font', '.woff': 'font', '.woff2': 'font'}

def _asset_kind(suffix: str) -> str:
    return _ASSET_KINDS.get(suffix.lower(), 'file')

def _asset_path(name: str) -> Path:
    '''Resolve a stored asset by its bare file name, refusing any path part.

    Assets live in one flat folder and are addressed by name. ``Path(name).name``
    strips directories, so ``../../secrets`` can never escape ``assets_dir``.
    '''

    if not name or name != Path(name).name:
        raise ValidationError('That is not an asset name.', code='asset_name_invalid')
    path = settings.get().assets_dir / name
    if not path.is_file():
        raise NotFound(f'No asset named {name}.', code='asset_not_found')
    return path

@router.get('/assets')
def list_assets() -> dict[str, Any]:
    '''Everything in the assets folder: logos, music beds, fonts, B-roll stills.'''

    cfg = settings.get()
    cfg.assets_dir.mkdir(parents=True, exist_ok=True)
    items = []
    for path in cfg.assets_dir.iterdir():
        if not path.is_file() or path.name.startswith('.'):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append({'name': path.name, 'bytes': stat.st_size, 'created_at': int(stat.st_mtime * 1000), 'kind': _asset_kind(path.suffix), 'ext': path.suffix.lower()})
    items.sort(key=(lambda item: int(item['created_at'])), reverse=True)
    return {'items': items, 'total_bytes': sum((int(item['bytes']) for item in items)), 'dir': str(cfg.assets_dir)}

@router.get('/assets/{name}')
def get_asset(name: str) -> FileResponse:
    return FileResponse(_asset_path(name), filename=Path(name).name)

@router.delete('/assets/{name}')
def delete_asset(request: Request, name: str) -> dict[str, Any]:
    '''Delete one stored asset. Refused while the brand kit points at it.'''

    path = _asset_path(name)
    kit = repo.get_brand_kit(workspace_id(request))
    if kit is not None and kit.logo_path:
        logo = Path(kit.logo_path)
        if not logo.is_absolute():
            logo = settings.get().assets_dir / logo.name
        if logo.resolve() == path.resolve():
            raise ValidationError('This file is the current brand logo. Pick another logo first.', code='asset_in_use')
    for kind in _BUMPERS:
        saved = (kit.extras or {}).get(kind) if kit is not None else None
        if isinstance(saved, dict) and saved.get('file') == path.name:
            raise ValidationError(f'This file is your {kind}. Remove it in Brand style first.', code='asset_in_use')
    try:
        path.unlink()
    except OSError as exc:
        logs.get_logger().warning('asset delete failed: %s', exc)
        raise ValidationError('Could not delete that file.', code='asset_delete_failed') from exc
    return {'deleted': True, 'name': name}

@router.get('/files/{render_id}')
def download(render_id: str, request: Request) -> FileResponse:
    ws = workspace_id(request)
    row = db.query_one('SELECT r.path FROM renders r JOIN clips c ON c.id = r.clip_id JOIN projects p ON p.id = c.project_id WHERE r.id = ? AND p.workspace_id = ?', (render_id, ws))
    if row is None:
        raise NotFound('That file no longer exists.', code='file_not_found')
    path = Path(row['path'])
    try:
        resolved = path.resolve()
        allowed = settings.get().renders_dir.resolve(), settings.get().work_dir.resolve()
        if not any(resolved == base or base in resolved.parents for base in allowed):
            raise NotFound('That file no longer exists.', code='file_not_found')
    except (OSError, ValueError):
        raise NotFound('That file no longer exists.', code='file_not_found')
    if not resolved.is_file():
        raise NotFound('That file was removed from disk.', code='file_not_found')
    return FileResponse(
        resolved,
        filename=resolved.name,
        media_type='video/mp4',
        content_disposition_type='inline',
    )

@router.get('/exports')
def list_exports(request: Request, project_id: str | None=None) -> dict[str, Any]:
    ws = workspace_id(request)
    rows = db.query('SELECT r.*, c.title AS clip_title, c.start_ms, c.end_ms, p.id AS project_id, p.title AS project_title FROM renders r JOIN clips c ON c.id = r.clip_id JOIN projects p ON p.id = c.project_id WHERE p.workspace_id = ? ORDER BY r.created_at DESC LIMIT 200', (ws,))
    items = []
    for row in rows:
        if project_id and row['project_id'] != project_id:
            continue
        items.append({'id': row['id'], 'clip_id': row['clip_id'], 'title': row['clip_title'], 'project_id': row['project_id'], 'project_title': row['project_title'], 'duration_ms': row['end_ms'] - row['start_ms'], 'bytes': row['bytes'], 'short_side': row['short_side'], 'created_at': row['created_at'], 'url': f'/api/v1/files/{row['id']}' if Path(row['path']).is_file() else None})
    return {'items': items}

@router.get('/projects/{project_id}/exports')
def list_project_exports(request: Request, project_id: str) -> dict[str, Any]:
    project = _require_project(request, project_id)
    folder = settings.get().renders_dir / project.id / 'export'
    items = []
    if folder.is_dir():
        for path in sorted(folder.glob('*'), key=(lambda p: p.stat().st_mtime), reverse=True):
            if path.is_file():
                items.append({'name': path.name, 'bytes': path.stat().st_size, 'url': f'/api/v1/projects/{project.id}/exports/{path.name}'})
    return {'items': items}

@router.post('/projects/{project_id}/export-clips')
def export_clips(request: Request, project_id: str) -> dict[str, Any]:
    project = _require_project(request, project_id)
    clips = repo.list_clips(project.id)
    if not clips:
        raise ValidationError('This project has no clips to export.', code='no_clips')
    folder = settings.get().renders_dir / project.id / 'export'
    from twistclip.pipeline import export as export_mod
    paths = export_mod.write_exports(clips, folder, source_name=project.id)
    items = []
    for kind, path in paths.items():
        items.append({'name': path.name, 'url': f'/api/v1/projects/{project.id}/exports/{path.name}'})
    return {'items': items}

@router.get('/projects/{project_id}/exports/{name}')
def download_export(request: Request, project_id: str, name: str) -> FileResponse:
    project = _require_project(request, project_id)
    if name != Path(name).name or '..' in name:
        raise ValidationError('That filename is not valid.', code='bad_filename')
    folder = (settings.get().renders_dir / project.id / 'export').resolve()
    target = (folder / name).resolve()
    if folder not in target.parents or not target.is_file():
        raise NotFound('That export is gone.', code='file_not_found')
    media_types = {'.zip': 'application/zip', '.mp4': 'video/mp4', '.json': 'application/json', '.srt': 'application/x-subrip', '.edl': 'text/plain'}
    media = media_types.get(target.suffix.lower(), 'application/octet-stream')
    disposition = 'inline' if target.suffix.lower() == '.mp4' else 'attachment'
    return FileResponse(
        target,
        filename=target.name,
        media_type=media,
        content_disposition_type=disposition,
    )

@router.get('/brand')
def get_brand(request: Request) -> dict[str, Any]:
    kit = repo.get_brand_kit(workspace_id(request))
    if kit is None:
        kit = repo.upsert_brand_kit(BrandKit(workspace_id=workspace_id(request), created_at=db.now_ms()))
    return kit.model_dump(mode='json')

@router.get('/brand/stamp')
def brand_stamp(request: Request) -> FileResponse:
    '''The logo picture that exports carry, for the editor's preview.'''

    asset = branding.stamped_logo(repo.get_brand_kit(workspace_id(request)))
    if not asset or not Path(asset).is_file():
        raise NotFound('There is no logo on your videos.', code='logo_not_found')
    return FileResponse(asset)

@router.put('/brand')
def put_brand(request: Request, body: BrandPatch) -> dict[str, Any]:
    ws = workspace_id(request)
    kit = repo.get_brand_kit(ws) or BrandKit(workspace_id=ws, created_at=db.now_ms())
    merged = _patched_kit(kit, body, clearable={'logo_path', 'watermark_text'})
    stored = repo.upsert_brand_kit(merged)
    return stored.model_dump(mode='json')

_BUMPERS = ('intro', 'outro')
_BUMPER_MAX_MS = 30_000
_BUMPER_MAX_BYTES = 500 * 1024 * 1024

def _set_bumper(ws: str, kind: str, value: dict[str, Any] | None) -> dict[str, Any]:
    kit = repo.get_brand_kit(ws) or BrandKit(workspace_id=ws, created_at=db.now_ms())
    extras = {k: v for k, v in (kit.extras or {}).items() if k != kind}
    if value:
        extras[kind] = value
    return repo.upsert_brand_kit(kit.model_copy(update={'extras': extras})).model_dump(mode='json')

def _bumper_kind(kind: str) -> str:
    if kind not in _BUMPERS:
        raise NotFound('Choose intro or outro.', code='bumper_not_found')
    return kind

@router.post('/brand/{kind}', status_code=201)
async def upload_bumper(request: Request, kind: str, file: UploadFile=File(...)) -> dict[str, Any]:
    '''Store the short video that plays before (intro) or after (outro) every clip.'''

    kind = _bumper_kind(kind)
    dest, safe = _asset_dest(file.filename)
    await _store_upload(file, dest, _BUMPER_MAX_BYTES, 'That video is too large. The limit is 500 MB.')
    try:
        try:
            meta = await run_in_threadpool(probe.probe, dest)
        except MediaError as exc:
            raise ValidationError('Could not read that file as a video. Try an MP4.', code='bad_bumper') from exc
        if meta['duration_ms'] < 200:
            raise ValidationError('That video is too short.', code='bumper_too_short')
        if meta['duration_ms'] > _BUMPER_MAX_MS:
            raise ValidationError(f'Your {kind} can be up to {_BUMPER_MAX_MS // 1000} seconds. That video is {meta['duration_ms'] / 1000:.0f} seconds.', code='bumper_too_long')
        return _set_bumper(workspace_id(request), kind, {'file': dest.name, 'name': safe, 'duration_ms': int(meta['duration_ms']), 'has_audio': bool(meta['has_audio'])})
    except Exception:
        dest.unlink(missing_ok=True)
        raise

@router.delete('/brand/{kind}')
def remove_bumper(request: Request, kind: str) -> dict[str, Any]:
    '''Stop using the intro or outro. The file stays in the asset library.'''

    return _set_bumper(workspace_id(request), _bumper_kind(kind), None)

@router.get('/jobs')
def list_jobs(request: Request, project_id: str | None=None, limit: int=40) -> dict[str, Any]:
    jobs = repo.list_jobs(workspace_id(request), project_id=project_id, limit=max(1, min(200, limit)))
    return {'items': [{**j.model_dump(mode='json'), 'result': repo.job_payload(j.id).get('result')} for j in jobs]}

@router.get('/jobs/{job_id}')
def get_job(request: Request, job_id: str) -> dict[str, Any]:
    job = repo.get_job(job_id)
    if job is None or job.workspace_id != workspace_id(request):
        raise NotFound(f'No job {job_id}.', code='job_not_found')
    payload = repo.job_payload(job.id)
    return {**job.model_dump(mode='json'), 'result': payload.get('result')}

@router.post('/jobs/{job_id}/cancel')
def cancel_job(request: Request, job_id: str) -> dict[str, Any]:
    job = repo.get_job(job_id)
    if job is None or job.workspace_id != workspace_id(request):
        raise NotFound(f'No job {job_id}.', code='job_not_found')
    if job.status in {JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED}:
        return job.model_dump(mode='json')
    if job.status == JobStatus.QUEUED:
        repo.update_job(job.id, status=JobStatus.CANCELLED, message='Cancelled', finish=True)
        repo.append_event(job.id, 'cancelled', 1.0, 'Cancelled before it started')
    else:
        repo.update_job(job.id, message='Cancelling after the current stage')
        repo.append_event(job.id, 'cancelling', job.progress, 'Will stop after the current stage')
    fresh = repo.get_job(job.id)
    assert fresh is not None
    return fresh.model_dump(mode='json')

@router.post('/jobs/{job_id}/retry')
def retry_job(request: Request, job_id: str) -> dict[str, Any]:
    job = repo.get_job(job_id)
    if job is None or job.workspace_id != workspace_id(request):
        raise NotFound(f'No job {job_id}.', code='job_not_found')
    if job.status not in {JobStatus.FAILED, JobStatus.CANCELLED}:
        raise ValidationError('Only failed or cancelled jobs can be retried.', code='not_retryable')
    if job.kind == 'publish' and request.scope.get(phone.FLAG):
        raise ValidationError('Posting works on your computer only. Open TwistClip there to try again.', code='pc_only')
    payload = repo.job_payload(job.id)
    project = repo.get_project_any(job.project_id) if job.project_id else None
    if job.project_id and project is None:
        raise NotFound('The project for this job no longer exists.', code='project_missing')
    if project is None:
        raise ValidationError('This job has no project to retry.', code='no_project')
    new_job = runner.get_runner().submit(workspace_id=job.workspace_id, project_id=job.project_id, kind=job.kind, payload=payload, parent_id=job.id)
    repo.append_event(job.id, 'retried', 1.0, f'Retried as {new_job.id}')
    return new_job.model_dump(mode='json')

@router.get('/jobs/{job_id}/events')
async def job_events(request: Request, job_id: str) -> StreamingResponse:
    job = repo.get_job(job_id)
    if job is None or job.workspace_id != workspace_id(request):
        raise NotFound(f'No job {job_id}.', code='job_not_found')
    try:
        after = int(request.headers.get('last-event-id') or request.query_params.get('after') or 0)
    except ValueError:
        after = 0
    async def stream() -> AsyncIterator[bytes]:
        cursor = after
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            rows = await asyncio.to_thread(repo.events_since, job_id, cursor)
            for row in rows:
                cursor = int(row['seq'])
                payload = {'seq': cursor, 'stage': row['stage'], 'progress': row['progress'], 'message': row['message'], 'ts': row['ts']}
                chunk = f'id: {cursor}\nevent: progress\ndata: {json.dumps(payload)}\n\n'
                yield chunk.encode('utf-8')
            current = await asyncio.to_thread(repo.get_job, job_id)
            if current is not None and current.status in {JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED}:
                final = {'seq': cursor, 'stage': str(current.status), 'progress': 1.0 if current.status == JobStatus.DONE else current.progress, 'message': current.message, 'status': str(current.status)}
                yield f'event: done\ndata: {json.dumps(final)}\n\n'.encode('utf-8')
                return
            if not rows:
                yield b': keep-alive\n\n'
            await asyncio.sleep(0.4)
        yield b'event: timeout\ndata: {}\n\n'

    return StreamingResponse(stream(), media_type='text/event-stream', headers={'cache-control': 'no-cache, no-transform', 'x-accel-buffering': 'no', 'connection': 'keep-alive'})

@router.get('/diagnostics')
def diagnostics(request: Request) -> dict[str, Any]:
    '''The doctor report, for the UI. Read-only.'''

    from twistclip.media import ffmpeg
    cfg = settings.get()
    return {'ffmpeg': ffmpeg.version_line(), 'ffmpeg_path': cfg.ffmpeg, 'ffprobe_path': cfg.ffprobe, 'libx264': ffmpeg.which_encoder('libx264'), 'ass': ffmpeg.has_filter('ass'), 'loudnorm': ffmpeg.has_filter('loudnorm'), 'hardware': ffmpeg.encoders_matching('nvenc') + ffmpeg.encoders_matching('qsv') + ffmpeg.encoders_matching('videotoolbox'), 'ytdlp': ingest.ytdlp_location(), 'ytdlp_available': ingest.ytdlp_available(), 'asr': transcribe.backends(), 'data_dir': str(cfg.data_dir), 'workspace': workspace_id(request), 'plan': _plan(request)}

def _short_error(job: Any) -> str:
    '''One readable line for a failed job, not a whole traceback.'''

    lines = [ln.strip() for ln in str(job.error_detail or '').splitlines() if ln.strip()]
    text = (job.message or '').strip() or (lines[-1] if lines else '') or str(job.error_code or '')
    return (text or 'No detail was saved.')[:220]

@router.get('/docs/url')
def docs_url(request: Request) -> dict[str, str]:
    '''A one-time link to the API reference. It dies after two minutes.'''

    from apps.api.main import _docs_ticket
    return {'url': f'/api/docs?ticket={_docs_ticket(request)}'}

def _bytes_under(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for item in path.rglob('*'):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total

def _storage_payload(request: Request) -> dict[str, Any]:
    cfg = settings.get()
    ws = workspace_id(request)
    rows = []
    for project in repo.list_projects(ws, limit=200):
        clips = repo.list_clips(project.id)
        renders = [r for clip in clips for r in repo.list_renders(clip.id)]
        folder = cfg.renders_dir / project.id
        on_disk = _bytes_under(folder)
        render_bytes = on_disk or sum((int(r.bytes or 0) for r in renders))
        source = repo.get_source(ws, project.source_id) if project.source_id else None
        source_bytes = 0
        if source and source.storage_path:
            path = Path(source.storage_path)
            if not path.is_absolute():
                path = cfg.uploads_dir / path
            try:
                source_bytes = path.stat().st_size
            except OSError:
                source_bytes = 0
        busy = any((str(job.status) in {'queued', 'running'} for job in repo.list_jobs(ws, project_id=project.id, limit=20)))
        rows.append({'id': project.id, 'title': project.title, 'created_at': project.created_at, 'source_bytes': source_bytes, 'render_bytes': render_bytes, 'total_bytes': source_bytes + render_bytes, 'counts': {'clips': len(clips), 'renders': len(renders)}, 'busy': busy})
        continue
    posters = _bytes_under(cfg.data_dir / 'cache')
    work = _bytes_under(cfg.work_dir)
    assets = _bytes_under(cfg.assets_dir)
    disk = _disk()
    return {'projects': rows, 'totals': {'projects_bytes': sum((r['total_bytes'] for r in rows)), 'posters_bytes': posters, 'work_bytes': work, 'assets_bytes': assets, 'data_bytes': _bytes_under(cfg.data_dir), 'free_gb': disk['free_gb'], 'total_gb': disk['total_gb']}, 'data_dir': str(cfg.data_dir)}

@router.get('/storage')
def storage(request: Request) -> dict[str, Any]:
    '''How much disk each project uses, and what can be cleaned.'''

    return _storage_payload(request)

@router.post('/storage/clean')
def clean_storage(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    '''Delete renders, posters or work files. Files first, then their rows.'''

    what = str((body or {}).get('what') or '')
    project_id = (body or {}).get('project_id')
    cfg = settings.get()
    freed = 0
    if what in {'renders', 'previews'}:
        if project_id:
            project = _require_project(request, str(project_id))
            targets = [project]
        else:
            targets = repo.list_projects(workspace_id(request), limit=200)
        for project in targets:
            if not any((str(job.status) in {'queued', 'running'} for job in repo.list_jobs(project.workspace_id, project_id=project.id, limit=20))):
                continue
            raise ValidationError(f'{project.title or 'That project'} is still working. Clean it when the job ends.', code='project_busy')
        for project in targets:
            folder = cfg.renders_dir / project.id
            freed += _bytes_under(folder)
            shutil.rmtree(folder, ignore_errors=True)
            clip_ids = [clip.id for clip in repo.list_clips(project.id)]
            if clip_ids:
                marks = ','.join('?' * len(clip_ids))
                db.execute(f'DELETE FROM renders WHERE clip_id IN ({marks})', clip_ids)
    elif what == 'posters':
        folder = cfg.data_dir / 'cache'
        freed = _bytes_under(folder)
        shutil.rmtree(folder, ignore_errors=True)
    elif what == 'work':
        if cfg.work_dir.exists():
            for child in list(cfg.work_dir.iterdir()):
                freed += _bytes_under(child)
                try:
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        child.unlink(missing_ok=True)
                except OSError:
                    continue
    else:
        raise ValidationError('Choose what to delete.', code='bad_clean')
    payload = _storage_payload(request)
    payload['freed_bytes'] = freed
    return payload

@router.get('/mcp')
def mcp_info(request: Request) -> dict[str, Any]:
    '''What an MCP client needs to connect: command, script path and HTTP URL.'''

    from twistclip.mcp import bridge
    root = Path(__file__).resolve().parents[2]
    info = bridge.describe()
    info['command'] = sys.executable
    info['args'] = [str(root / 'tools' / 'mcp_server.py')]
    info['project_root'] = str(root)
    info['http_url'] = f'{str(request.base_url).rstrip('/')}/api/v1/mcp'
    info['engine'] = str(request.base_url).rstrip('/')
    return info

@router.post('/mcp')
async def mcp_call(request: Request) -> Response:
    '''Streamable-HTTP MCP: one JSON-RPC message in, one reply out.'''

    origin = request.headers.get('origin')
    if origin:
        from urllib.parse import urlparse
        parsed_origin = urlparse(origin)
        origin_host = (parsed_origin.hostname or '').lower()
        origin_scheme = parsed_origin.scheme.lower()
        desktop_call = bool(os.environ.get('TWISTCLIP_TOKEN', '').strip() and origin.rstrip('/') == 'app://twistclip')
        local_origin = origin_scheme in {'http', 'https'} and origin_host in {'localhost', '::1', '127.0.0.1'}
        if not local_origin and not desktop_call:
            raise ValidationError('The MCP endpoint is for this computer only.', code='mcp_origin')
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}, status_code=400)
    from twistclip.mcp import bridge
    with bridge.engine_url(str(request.base_url).rstrip('/')):
        reply = await asyncio.to_thread(bridge.respond, body)
    if reply is None:
        return Response(status_code=202)
    return JSONResponse(reply)

@router.post('/clips/{clip_id}/split')
def split_clip(request: Request, clip_id: str, body: dict[str, Any]) -> dict[str, Any]:
    '''Cut one clip into two at a source time. The halves keep the edit look.'''

    clip, project = _require_clip(request, clip_id)
    try:
        at = int((body or {}).get('at_ms') or 0)
    except (TypeError, ValueError):
        at = 0
    if not clip.start_ms + 500 <= at <= clip.end_ms - 500:
        raise ValidationError('Choose a split point at least half a second inside the clip.', code='bad_split')
    clips = repo.list_clips(project.id)
    state = clip.state.model_copy(update={'trim': None})
    left = clip.model_copy(update={'end_ms': at, 'state': state})
    right = clip.model_copy(update={'id': new_id('clp'), 'start_ms': at, 'idx': clip.idx + 1, 'title': f'{clip.title or 'Clip'} · part 2', 'state': state, 'created_at': 0})
    merged = []
    for item in clips:
        if item.id == clip.id:
            merged.extend([left, right])
        else:
            merged.append(item)
    merged = [c.model_copy(update={'idx': i}) for i, c in enumerate(merged)]
    repo.replace_clips(project.id, merged)
    return {'items': [_clip_view(c) for c in repo.list_clips(project.id)]}

@router.patch('/projects/{project_id}/clips/order')
def reorder_clips(request: Request, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
    '''Set the clip order used by the timeline and by Join.'''

    project = _require_project(request, project_id)
    ids = [str(x) for x in (body or {}).get('ids') or []]
    clips = repo.list_clips(project.id)
    by_id = {c.id: c for c in clips}
    if sorted(ids) != sorted(by_id):
        raise ValidationError('The order must list every clip once.', code='bad_order')
    ordered = [by_id[cid].model_copy(update={'idx': n}) for n, cid in enumerate(ids)]
    repo.replace_clips(project.id, ordered)
    return {'items': [_clip_view(c) for c in repo.list_clips(project.id)]}

@router.get('/running')
def running() -> dict[str, Any]:
    '''Lets the page notice that TwistClip was closed. The number changes with every start.'''

    return {'run': int(logs.STARTED * 1000)}

@router.post('/quit', status_code=202)
def quit_app(request: Request) -> dict[str, Any]:
    '''Close TwistClip: what it is still making stops, projects stay saved.'''

    if not _is_local_client(request):
        raise ValidationError('TwistClip can only be closed on the computer it runs on.', code='local_only')
    if getattr(request.app.state, 'desktop_token', ''):
        raise ValidationError('Close the TwistClip window to quit.', code='use_window')
    leave.leave()
    return {'quitting': True}

@router.get('/health')
def health(request: Request) -> dict[str, Any]:
    '''One page of plain facts: engine, disk, database, failed jobs, last errors.'''

    from twistclip.media import ffmpeg
    cfg = settings.get()
    ws = workspace_id(request)
    disk = _disk()
    total = float(disk.get('total_gb') or 0)
    free = float(disk.get('free_gb') or 0)
    used_pct = round((total - free) / total * 100) if total > 0 else 0
    db_path = cfg.data_dir / 'twistclip.db'
    try:
        db_bytes = db_path.stat().st_size
    except OSError:
        db_bytes = 0
    projects = db.query_one('SELECT COUNT(*) AS n FROM projects WHERE workspace_id = ?', (ws,))
    clips = db.query_one('SELECT COUNT(*) AS n FROM clips c JOIN projects p ON p.id = c.project_id WHERE p.workspace_id = ?', (ws,))
    renders = db.query_one('SELECT COUNT(*) AS n FROM renders r JOIN clips c ON c.id = r.clip_id JOIN projects p ON p.id = c.project_id WHERE p.workspace_id = ?', (ws,))
    jobs = repo.list_jobs(ws, limit=200)
    failed = [j for j in jobs if j.status == JobStatus.FAILED][:5]
    status_count = {'failed': 0, 'running': 0, 'queued': 0}
    for job in jobs:
        if job.status == JobStatus.FAILED:
            status_count['failed'] += 1
        elif job.status == JobStatus.RUNNING:
            status_count['running'] += 1
        elif job.status == JobStatus.QUEUED:
            status_count['queued'] += 1
    errors = [row for row in logs.items() if row.get('level') == 'error'][-6:]
    errors.reverse()
    return {'ok': bool(cfg.ffmpeg and cfg.ffprobe), 'workspace': ws, 'plan': for_plan(_plan(request)).plan, 'workers': runner.get_runner().concurrency, 'queue': repo.active_jobs(ws), 'time': db.now_ms(), 'engine': {'ok': bool(cfg.ffmpeg and cfg.ffprobe), 'version': news.read()[0]['version'], 'uptime_seconds': round(time.time() - logs.STARTED), 'ffmpeg': bool(cfg.ffmpeg), 'ffprobe': bool(cfg.ffprobe), 'ffmpeg_version': ffmpeg.version_line(), 'live_stream': ingest.ytdlp_location(), 'speech': transcribe.backends()}, 'disk': {'path': str(cfg.data_dir), 'free_gb': free, 'total_gb': total, 'used_pct': used_pct}, 'database': {'path': str(db_path), 'megabytes': round(db_bytes / 1000000.0, 1), 'projects': int(projects['n']) if projects else 0, 'clips': int(clips['n']) if clips else 0, 'renders': int(renders['n']) if renders else 0}, 'jobs': status_count, 'failed_jobs': [{'id': j.id, 'kind': j.kind, 'project_id': j.project_id, 'message': j.message, 'error': _short_error(j), 'finished_at': j.finished_at} for j in failed], 'errors': errors}

def _ram_gb() -> float | None:
    '''Total physical memory, without adding a psutil dependency.'''

    if sys.platform == 'win32':
        try:
            import ctypes
            class _Memory(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong), ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong), ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong), ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong), ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]

            stat = _Memory()
            stat.dwLength = ctypes.sizeof(_Memory)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / 1000000000.0, 1)
        except Exception:
            return
    try:
        return round(os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1000000000.0, 1)
    except (AttributeError, ValueError, OSError):
        return

def _disk() -> dict[str, float]:
    try:
        usage = shutil.disk_usage(settings.get().data_dir)
    except OSError:
        return {'free_gb': 0.0, 'total_gb': 0.0}
    return {'free_gb': round(usage.free / 1000000000.0, 1), 'total_gb': round(usage.total / 1000000000.0, 1)}

@router.get('/logs')
def read_logs(after: int=0) -> dict[str, Any]:
    items = logs.since(max(0, after))
    if items:
        return {'items': items, 'last': items[-1]['seq']}
    return {'items': None, 'last': max(0, after)}

@router.get('/logs/stream')
async def log_stream(request: Request) -> StreamingResponse:
    '''Replay the buffer, then follow it. One line per event, JSON payload.'''

    try:
        after = int(request.query_params.get('after') or 0)
    except ValueError:
        after = 0
    async def stream() -> AsyncIterator[bytes]:
        cursor = max(0, after)
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            rows = await asyncio.to_thread(logs.since, cursor)
            for row in rows:
                cursor = int(row['seq'])
                yield f'event: line\ndata: {json.dumps(row)}\n\n'.encode('utf-8')
            if not rows:
                yield b': keep-alive\n\n'
            await asyncio.sleep(0.6)

    return StreamingResponse(stream(), media_type='text/event-stream', headers={'cache-control': 'no-cache, no-transform', 'x-accel-buffering': 'no', 'connection': 'keep-alive'})

@router.get('/news')
def news_view() -> dict[str, Any]:
    '''Which version this is, and what is new since the person last closed the message.'''
    return news.view()

@router.post('/news/seen')
def news_seen() -> dict[str, Any]:
    news.mark_seen()
    return news.view()

@router.post('/logs/clear')
def clear_logs() -> dict[str, Any]:
    return {'cleared': logs.clear()}

@router.get('/system')
def system_info(request: Request) -> dict[str, Any]:
    cores = os.cpu_count() or 2
    ram = _ram_gb()
    from twistclip.media import ffmpeg
    hardware = bool(ffmpeg.encoders_matching('nvenc') + ffmpeg.encoders_matching('qsv') + ffmpeg.encoders_matching('videotoolbox'))
    if cores < 4 or (ram is not None and ram < 7.5):
        tier = 'weak'
    elif cores >= 8 and (ram is None or ram >= 15.5):
        tier = 'strong'
    else:
        tier = 'medium'
    return {'tier': tier, 'cores': cores, 'ram_gb': ram, 'hw': hardware, 'cpu': platform.processor() or platform.machine() or 'unknown', 'os': f'macOS {platform.mac_ver()[0]}' if sys.platform == 'darwin' else f'{platform.system()} {platform.release()}', 'uptime_seconds': round(time.time() - logs.STARTED), **_disk()}

@router.get('/usage')
def usage(request: Request) -> dict[str, Any]:
    ws = workspace_id(request)
    cfg = settings.get()
    projects = db.query_one('SELECT COUNT(*) AS n FROM projects WHERE workspace_id = ?', (ws,))
    clips = db.query_one('SELECT COUNT(*) AS n FROM clips c JOIN projects p ON p.id = c.project_id WHERE p.workspace_id = ?', (ws,))
    renders = db.query_one('SELECT COUNT(*) AS n, COALESCE(SUM(r.bytes), 0) AS b FROM renders r JOIN clips c ON c.id = r.clip_id JOIN projects p ON p.id = c.project_id WHERE p.workspace_id = ?', (ws,))
    jobs = {}
    for row in db.query('SELECT status, COUNT(*) AS n FROM jobs WHERE workspace_id = ? GROUP BY status', (ws,)):
        jobs[str(row['status'])] = int(row['n'])
    try:
        media_bytes = sum((p.stat().st_size for p in cfg.uploads_dir.glob('*') if p.is_file()))
    except OSError:
        media_bytes = 0
    return {'projects': int(projects['n']) if projects else 0, 'clips': int(clips['n']) if clips else 0, 'renders': int(renders['n']) if renders else 0, 'render_bytes': int(renders['b']) if renders else 0, 'jobs': jobs, 'media_bytes': media_bytes, **_disk()}

@router.get('/settings')
def read_settings(request: Request) -> dict[str, Any]:
    '''The values this process resolved from the environment. Read-only.

    There is no settings file: every value comes from an environment variable,
    so the page reports them and names the variable. Secrets are reported as
    set or not set, never echoed.
    '''

    cfg = settings.get()
    return {'workspace': workspace_id(request), 'plan': _plan(request), 'concurrency': cfg.concurrency, 'data_dir': str(cfg.data_dir), 'work_dir': str(cfg.work_dir), 'renders_dir': str(cfg.renders_dir), 'ffmpeg': cfg.ffmpeg, 'ffprobe': cfg.ffprobe, 'ytdlp': ingest.ytdlp_location(), 'llm': {'base_url': cfg.llm_base_url, 'model': cfg.llm_model or 'automatic (free models in turn)', 'key_set': bool(cfg.llm_api_key), 'env': 'OPENROUTER_API_KEY'}, 'asr': {'configured': cfg.asr_backend, 'model': cfg.stt_model, 'device': os.environ.get('TWISTCLIP_ASR_DEVICE', 'auto'), 'faster_whisper': transcribe.faster_whisper_available(), 'listeners': transcribe.backends()['listeners']}, 'keys': settings.public_values(), 'ready': settings.keys_ready(), 'caps': {'ratios': ['9:16', '16:9', '1:1', '4:5'], 'short_sides': list(SHORT_SIDES), 'caption_templates': list(cap.TEMPLATES), 'crop_modes': ['fill', 'fit', 'subject']}}

def _probe_groq(key: str, base: str) -> dict[str, Any]:
    '''Ask Groq for the model list. Costs nothing and proves the key works.'''

    try:
        base = settings.validate_endpoint(base)
    except settings.SettingsError as exc:
        return {'ok': False, 'detail': f'The speech endpoint is not valid: {exc}'}
    # Groq's Cloudflare refuses Python's default user agent with 403 (error 1010), even for a good key.
    request = urllib.request.Request(f'{base}/models', headers={'authorization': f'Bearer {key}', 'user-agent': 'twistclip/0.1'})
    try:
        with urllib.request.urlopen(request, timeout=15) as resp:
            doc = json.loads(resp.read().decode('utf-8', 'replace') or '{}')
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return {'ok': False, 'detail': 'Groq rejected this key. Copy it again from console.groq.com/keys.'}
        if exc.code == 403:
            return {'ok': False, 'detail': 'Groq blocked the request (403), so the key could not be checked. Turn off any VPN or proxy and try again.'}
        return {'ok': False, 'detail': f'Groq answered with an error ({exc.code}).'}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {'ok': False, 'detail': 'Could not reach Groq. Check the internet connection.'}
    except json.JSONDecodeError:
        return {'ok': False, 'detail': 'Groq returned an answer that is not JSON.'}
    ids = [str(m.get('id') or '') for m in doc.get('data') or [] if isinstance(m, dict)]
    model = settings.get().stt_model
    if ids and model not in ids:
        return {'ok': True, 'warn': True, 'detail': f'Groq accepts the key, but {model} is not in its list. Save a different speech model.'}
    return {'ok': True, 'detail': f'Groq accepts the key and offers {model}.'}

def _probe_openrouter(key: str, base: str) -> dict[str, Any]:
    '''Ask OpenRouter about the key. Costs nothing and proves the key works.'''

    try:
        base = settings.validate_endpoint(base)
    except settings.SettingsError as exc:
        return {'ok': False, 'detail': f'The model endpoint is not valid: {exc}'}
    request = urllib.request.Request(f'{base}/key', headers={'authorization': f'Bearer {key}'})
    try:
        with urllib.request.urlopen(request, timeout=15) as resp:
            doc = json.loads(resp.read().decode('utf-8', 'replace') or '{}')
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return {'ok': False, 'detail': 'OpenRouter rejected this key. Copy it again from openrouter.ai/keys.'}
        return {'ok': False, 'detail': f'OpenRouter answered with an error ({exc.code}).'}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {'ok': False, 'detail': 'Could not reach OpenRouter. Check the internet connection.'}
    except json.JSONDecodeError:
        return {'ok': False, 'detail': 'OpenRouter returned an answer that is not JSON.'}
    data = doc.get('data') or {}
    label = str(data.get('label') or '')
    usage = data.get('usage')
    if usage in (None, ''):
        if label:
            return {'ok': True, 'detail': 'OpenRouter accepts the key.' + f' {label}'}
        return {'ok': True, 'detail': 'OpenRouter accepts the key.'}
    spent = float(usage or 0)
    if data.get('is_free_tier'):
        return {'ok': True, 'detail': f'OpenRouter accepts the free key. Used so far: ${spent:.2f}.'}
    return {'ok': True, 'detail': f'OpenRouter accepts the key. Used so far: ${spent:.2f}.'}

def _is_local_client(request: Request) -> bool:
    '''Only this computer may ask the engine to install packages.'''

    if request.scope.get(phone.FLAG):
        return False
    if request.headers.get('x-forwarded-for') or request.headers.get('forwarded'):
        return False
    host = (request.client.host if request.client else '') or ''
    host = host.strip().lower()
    return host in {'localhost', 'testclient', '::1', '127.0.0.1'} or host.startswith('127.')

def _require_this_pc(request: Request) -> None:
    if not _is_local_client(request):
        raise ValidationError('Phone access is managed on this computer only.', code='local_only')

@router.get('/phone')
def phone_status(request: Request) -> dict[str, Any]:
    '''Whether phone access is on, its address and code, and the phones that are paired.'''

    _require_this_pc(request)
    return phone.door.status()

@router.post('/phone/start')
def phone_start(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
    '''Open the phone door on this computer's Wi-Fi address and make a pairing code.'''

    _require_this_pc(request)
    phone.door.start(request.app, str((body or {}).get('address') or ''))
    return phone.door.status()

@router.post('/phone/stop')
def phone_stop(request: Request) -> dict[str, Any]:
    _require_this_pc(request)
    phone.door.stop()
    return phone.door.status()

@router.post('/phone/code')
def phone_code(request: Request) -> dict[str, Any]:
    '''Replace the pairing code.'''

    _require_this_pc(request)
    if not phone.door.is_open():
        raise ValidationError('Turn on phone access first.', code='phone_off')
    phone.door.new_code()
    return phone.door.status()

@router.delete('/phone/devices/{device_id}')
def phone_remove(request: Request, device_id: str) -> dict[str, Any]:
    _require_this_pc(request)
    phone.door.devices.remove(device_id)
    return phone.door.status()

@router.get('/away')
def away_status(request: Request) -> dict[str, Any]:
    '''Whether TwistClip can be opened away from home, and the phones that were added for it.'''

    _require_this_pc(request)
    return away.door.status()

@router.put('/away/password')
def away_password(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    '''Set the password for away use. Every added phone has to sign in again.'''

    _require_this_pc(request)
    away.door.set_password(body.get('password'))
    return away.door.status()

@router.post('/away/start')
def away_start(request: Request) -> dict[str, Any]:
    _require_this_pc(request)
    away.door.start(request.app)
    return away.door.status()

@router.post('/away/stop')
def away_stop(request: Request) -> dict[str, Any]:
    _require_this_pc(request)
    away.door.stop()
    return away.door.status()

@router.post('/away/link')
def away_link(request: Request) -> dict[str, Any]:
    '''Make a one-time link that adds a phone.'''

    _require_this_pc(request)
    if not away.door.is_open():
        raise ValidationError('Turn on away access first.', code='away_off')
    away.door.new_link()
    return away.door.status()

@router.delete('/away/devices/{device_id}')
def away_remove(request: Request, device_id: str) -> dict[str, Any]:
    _require_this_pc(request)
    away.door.devices.remove(device_id)
    return away.door.status()

@router.get('/speech/install')
def speech_install_status() -> dict[str, Any]:
    '''Whether faster-whisper is installed and how a running install is going.'''

    from twistclip.pipeline import speech_install
    return speech_install.status()

@router.post('/speech/install')
def speech_install_start(request: Request) -> dict[str, Any]:
    '''Install faster-whisper into this Python with the fixed pip command.

    Used by the Settings page when Groq is unavailable. The route is reachable
    only from a loopback client, and the normal CSRF/Host guard still applies.
    '''

    if not _is_local_client(request):
        raise ValidationError('Installing speech tools is only allowed from this computer.', code='local_only')
    from twistclip.pipeline import speech_install
    snap = speech_install.start()
    if snap.get('running'):
        logs.get_logger().info('speech: faster-whisper install %s', 'started')
        return snap
    logs.get_logger().warning('speech: faster-whisper install %s', str(snap.get('state')))
    return snap

@router.get('/motion/engine')
def motion_engine_status() -> dict[str, Any]:
    '''Whether moving graphics can be exported and how a running download is going.'''

    return motion_engine.status()

@router.post('/motion/engine')
def motion_engine_start(request: Request) -> dict[str, Any]:
    '''Download the program that films moving graphics. Its version is fixed in the app.'''

    if not _is_local_client(request):
        raise ValidationError('This download can only be started from the computer TwistClip runs on.', code='local_only')
    return motion_engine.start()

@router.post('/settings/keys')
def save_keys(body: dict[str, Any]) -> dict[str, Any]:
    '''Save the API keys typed in the app. A blank field keeps the old value.'''

    changes = {key: str(value) for key, value in (body or {}).items() if settings.SAVED_SCHEMA.get(key, ('token',))[0] != 'token'}
    if not changes:
        raise ValidationError('No known setting was sent.', code='no_settings')
    try:
        errors = settings.save_values(changes)
    except settings.SettingsError as exc:
        raise ValidationError(str(exc), code='key_not_saved') from exc
    if errors:
        raise ValidationError(next(iter(errors.values())), code='bad_setting', detail={'fields': errors})
    settings.refresh()
    _forget_results(set(changes))
    logs.get_logger().info('settings: saved %s', ', '.join(sorted(changes)))
    return {'ok': True, 'keys': settings.public_values(), 'ready': settings.keys_ready()}

def _forget_results(fields: set[str]) -> None:
    from twistclip.llm import listeners, pictures, services
    for helpers in (pictures, listeners):
        for who in helpers.BY_ID.values():
            if {who.key, f'{who.id}_account', f'{who.id}_base'} & fields:
                helpers.forget(who.id)
    for service in services.SERVICES:
        if {service.key, service.base} & fields:
            services.forget(service.id)

def _writer(name: str) -> Any:
    '''The writing service with this name, or None. OpenRouter keeps its old short name too.'''
    from twistclip.llm import services
    return services.BY_ID.get('openrouter' if name == 'or' else name)

def _probe_pollinations(key: str, base: str, model: str) -> dict[str, Any]:
    '''Ask Pollinations about the key. Costs nothing and proves the key works.

    A picture does not prove it: Pollinations keeps pictures it drew before and
    hands them to anyone, so a wrong key looked fine.
    '''
    try:
        base = settings.validate_endpoint(base).rstrip('/')
    except settings.SettingsError as exc:
        return {'ok': False, 'detail': f'The Pollinations endpoint is not valid: {exc}'}
    headers = {'Authorization': f'Bearer {key}'}
    doc: Any = None
    try:
        try:
            with urllib.request.urlopen(urllib.request.Request(f'{base}/account/key', headers=headers), timeout=20) as resp:
                doc = json.loads(resp.read().decode('utf-8', 'replace') or '{}')
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            # Someone's own copy may not have that page. Draw a picture nobody asked for before.
            qs = urllib.parse.urlencode({'model': model or 'flux', 'width': 64, 'height': 64, 'seed': uuid.uuid4().int % 2_000_000_000})
            with urllib.request.urlopen(urllib.request.Request(f'{base}/image/{uuid.uuid4().hex}?{qs}', headers=headers), timeout=60) as resp:
                if not resp.read():
                    return {'ok': False, 'detail': 'Pollinations returned an empty image.'}
            return {'ok': True, 'detail': 'Pollinations accepts the key.'}
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            if key.startswith('pk_'):
                return {'ok': False, 'detail': 'This is an App key (pk_), and Pollinations does not make videos with those. Create a secret key (sk_) at enter.pollinations.ai/keys.'}
            return {'ok': False, 'detail': 'Pollinations rejected this key. Copy it again from enter.pollinations.ai/keys.'}
        return {'ok': False, 'detail': f'Pollinations answered with an error ({exc.code}).'}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {'ok': False, 'detail': 'Could not reach Pollinations. Check the internet connection.'}
    except json.JSONDecodeError:
        return {'ok': False, 'detail': 'Pollinations returned an answer that is not JSON.'}
    if not isinstance(doc, dict) or doc.get('valid') is not True:
        return {'ok': False, 'detail': 'Pollinations says this key is no longer active. Create a new one at enter.pollinations.ai/keys.'}
    budget = doc.get('pollenBudget')
    if isinstance(budget, (int, float)) and budget <= 0:
        return {'ok': True, 'warn': True, 'detail': 'Pollinations accepts the key, but its budget is used up. Raise it at enter.pollinations.ai/keys.'}
    return {'ok': True, 'detail': 'Pollinations accepts the key.'}


@router.post('/settings/keys/clear')
def clear_key(body: dict[str, Any]) -> dict[str, Any]:
    '''Remove one saved key. The field goes back to its environment value or default.'''

    name = str((body or {}).get('name') or '')
    from twistclip.llm import listeners, pictures
    service = _writer(name) or pictures.BY_ID.get(name) or listeners.BY_ID.get(name)
    if service is None:
        raise ValidationError('That is not a service TwistClip knows.', code='bad_key_name')
    field = service.key
    try:
        settings.clear_value(field)
        if name == 'cloudflare':
            settings.clear_value('cloudflare_account')
    except settings.SettingsError as exc:
        raise ValidationError(str(exc), code='key_not_saved') from exc
    settings.refresh()
    _forget_results({field})
    logs.get_logger().info('settings: removed %s', field)
    return {'ok': True, 'keys': settings.public_values(), 'ready': settings.keys_ready()}

@router.post('/settings/keys/test')
def test_key(body: dict[str, Any]) -> dict[str, Any]:
    '''Check a key before saving it. A key typed in the form is used when present.'''

    name = str((body or {}).get('name') or '')
    return _check_any_key(name, str((body or {}).get('key') or '').strip(), str((body or {}).get('account') or '').strip())

def _check_any_key(name: str, given: str = '', account: str = '') -> dict[str, Any]:
    '''Ask a service about its key: the one typed, or else the saved one.'''
    from twistclip.llm import listeners, pictures, services

    cfg = settings.get()
    writer = _writer(name)
    helper = writer or pictures.BY_ID.get(name) or listeners.BY_ID.get(name)
    if helper is None:
        raise ValidationError('That is not a service TwistClip knows.', code='bad_key_name')
    key = given or (services.api_key(writer) if writer else pictures.api_key(helper))
    if not key:
        return {'ok': False, 'detail': 'Type a key first.'}
    if helper.id == 'groq':
        return _probe_groq(key, cfg.groq_base_url)
    if helper.id == 'openrouter':
        return _probe_openrouter(key, cfg.llm_base_url)
    if helper.id == 'pollinations':
        return _probe_pollinations(key, cfg.pollinations_base_url, cfg.pollinations_model)
    if helper.id == 'deepgram':
        return listeners.check_key(key)
    if writer is not None:
        return services.check_key(writer, key)
    return pictures.check_key(helper, key, account or settings.configured('cloudflare_account'))

def _and_list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f'{', '.join(names[:-1])} and {names[-1]}'

def _models_view() -> dict[str, Any]:
    from twistclip.llm import services
    items = []
    for entry in services.entries():
        service, model = services.split(entry)
        items.append({'id': entry, 'service': service.id, 'who': service.name, 'model': model, 'auto': entry == services.AUTO, 'paid': services.is_paid(service, model), 'ready': bool(services.api_key(service)), 'last': services.last(entry)})
    kinds = []
    for service in services.SERVICES:
        key = services.api_key(service)
        kinds.append({'id': service.id, 'name': service.name, 'key': service.key, 'home': service.home, 'note': service.note, 'cost': service.cost, 'set': bool(key), 'mask': settings.mask(key), 'from_env': bool(key) and not settings.is_saved(service.key)})
    return {'items': items, 'own': bool(services.saved_entries()), 'services': kinds, 'max': services.MAX_MODELS}

@router.get('/settings/models')
def list_ai_models() -> dict[str, Any]:
    '''The AI models that write, in the order they are tried, and the services they come from.'''

    return _models_view()

@router.put('/settings/models')
def save_ai_models(body: dict[str, Any]) -> dict[str, Any]:
    '''Save the order. An empty list goes back to the one TwistClip picks.'''
    from twistclip.llm import services

    items = (body or {}).get('items')
    if not isinstance(items, list):
        raise ValidationError('Send the list of models.', code='bad_models')
    services.save_entries(items)
    return _models_view()

@router.post('/settings/models/test')
def test_ai_model(body: dict[str, Any]) -> dict[str, Any]:
    '''Ask one model a short question. With ``add`` it goes to the top of the list, but only if it answers.'''
    from twistclip.llm import services
    from twistclip.llm.gateway import Gateway

    entry = str((body or {}).get('id') or '').strip()
    service, model = services.split(entry)
    result = Gateway().test(entry)
    if result.get('ok'):
        detail = f'{result.get('model')} answered.' if entry == services.AUTO else 'Works'
    else:
        detail = str(result.get('reason') or 'It did not answer.')
    services.note(entry, bool(result.get('ok')), detail)
    if result.get('ok') and (body or {}).get('add'):
        services.save_entries([entry, *(e for e in services.entries() if e != entry)])
    return {'ok': bool(result.get('ok')), 'detail': detail, **_models_view()}

@router.get('/settings/models/names')
def ai_model_names(service: str) -> dict[str, Any]:
    '''Model names a saved key can use, the suggested one first.'''
    from twistclip.llm import services

    found = _writer(service)
    if found is None:
        raise ValidationError('That is not a service TwistClip knows.', code='bad_key_name')
    key = services.api_key(found)
    if not key:
        return {'names': []}
    result = services.check_key(found, key)
    return {'names': [{'model': n, 'paid': services.is_paid(found, n)} for n in result.get('models') or []]}

@router.get('/settings/pictures')
def list_picture_ais() -> dict[str, Any]:
    '''The AIs that draw pictures: which ones may draw, in which order, and which ones can be added.'''
    from twistclip.llm import pictures

    return pictures.view()

@router.put('/settings/pictures')
def save_picture_ais(body: dict[str, Any]) -> dict[str, Any]:
    '''Let exactly these draw, in this order.'''
    from twistclip.llm import pictures

    items = (body or {}).get('items')
    if not isinstance(items, list):
        raise ValidationError('Send the list of picture AIs.', code='bad_pictures')
    pictures.save_order(items)
    return pictures.view()

@router.post('/settings/pictures/test')
def test_picture_ai(body: dict[str, Any]) -> dict[str, Any]:
    '''Let one AI draw one real picture, and send that picture back.'''
    from twistclip.llm import pictures
    from twistclip.pipeline import faceless as faceless_mod

    who = pictures.painter((body or {}).get('id'))
    if not pictures.has_key(who):
        raise ValidationError('Add its key first.', code='no_picture_key')
    try:
        # The seed is new each time. Pollinations hands out pictures it drew before, even with a wrong key.
        data, mime = faceless_mod.draw_with(who, 'A small sailboat on a calm sea at sunrise, soft warm light', width=1024, height=1024, cfg=settings.get(), seed=uuid.uuid4().int % 2_000_000_000)
    except ValidationError as exc:
        return {'ok': False, 'detail': exc.message, **pictures.view()}
    return {'ok': True, 'detail': 'Works', 'picture': f'data:{mime};base64,{base64.b64encode(data).decode()}', **pictures.view()}

@router.get('/settings/listeners')
def list_listening_ais() -> dict[str, Any]:
    '''The AIs that listen and write the captions: which ones may, in which order, and which ones can be added.'''
    from twistclip.llm import listeners

    return listeners.view()

@router.put('/settings/listeners')
def save_listening_ais(body: dict[str, Any]) -> dict[str, Any]:
    '''Let exactly these listen, in this order.'''
    from twistclip.llm import listeners

    items = (body or {}).get('items')
    if not isinstance(items, list):
        raise ValidationError('Send the list of listening AIs.', code='bad_listeners')
    listeners.save_order(items)
    return listeners.view()

@router.post('/settings/listeners/test')
def test_listening_ai(body: dict[str, Any]) -> dict[str, Any]:
    '''Say one sentence to one AI, and send back the words it heard.'''
    from twistclip.llm import listeners

    who = listeners.listener((body or {}).get('id'))
    if not listeners.has_key(who):
        raise ValidationError('Add its key first.', code='no_listener_key')
    try:
        heard = transcribe.try_listener(who)
    except ValidationError as exc:
        return {'ok': False, 'detail': exc.message, **listeners.view()}
    return {'ok': True, 'detail': 'Works', 'heard': heard, **listeners.view()}

@router.post('/check')
def run_check(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    '''One step of "Test my AI setup". Real probes, never a mock.'''

    step = str(body.get('step') or '')
    cfg = settings.get()
    if step == 'tools':
        from twistclip.media import ffmpeg
        if not cfg.ffmpeg or not cfg.ffprobe:
            return {'ok': False, 'detail': 'ffmpeg or ffprobe is missing, so no clip can be cut.', 'fix': 'Close TwistClip and open TwistClip again. It downloads the missing tools.'}
        ytdlp = ingest.ytdlp_available()
        detail = 'Ready to cut and export.'
        if not ytdlp:
            return {'ok': True, 'warn': True, 'detail': detail + ' The link downloader (yt-dlp) is missing, so you can only upload files.', 'fix': 'Close TwistClip and open TwistClip again.'}
        return {'ok': True, 'detail': detail + ' Links work too.'}
    if step == 'speech':
        from twistclip.llm import listeners
        local = transcribe.faster_whisper_available()
        ready = listeners.ready()
        if ready:
            good, bad = [], []
            for who in ready:
                result = _check_any_key(who.id)
                (good if result.get('ok') else bad).append((who.name, str(result.get('detail') or '')))
            if good:
                detail = f'{_and_list([name for name, _ in good])} can listen.'
                return {'ok': True, 'warn': bool(bad), 'detail': ' '.join([detail, *(text for _, text in bad)])}
            detail = ' '.join(text for _, text in bad)
            if local:
                return {'ok': False, 'detail': f'{detail} Speech can still be read on this computer.'}
            return {'ok': False, 'detail': detail, 'fix': 'Press Install it here to read speech on this computer instead.'}
        if local:
            return {'ok': True, 'detail': 'Speech is read on this computer. An online AI, such as Groq (free), is faster.'}
        return {'ok': True, 'warn': True, 'detail': 'Not set up, so TwistClip cannot hear your videos. It still works with a subtitle file (.srt or .vtt) next to the video.', 'fix': 'Add an AI that listens in AI setup, or press Install it here.'}
    if step == 'model':
        if not settings.keys_ready()['model']:
            return {'ok': True, 'skipped': True, 'detail': 'No key for an AI model yet, so simpler rules choose the clips. You can still make clips.'}
        from twistclip.llm.gateway import Gateway
        try:
            result = Gateway().test()
        except Exception as exc:
            return {'ok': False, 'detail': f'The test failed: {exc}'}
        if result.get('ok'):
            return {'ok': True, 'detail': f'{result.get('model')} answered, so your AI models work.'}
        return {'ok': False, 'detail': str(result.get('reason') or 'No AI model answered.'), 'fix': 'Open AI setup and test your models. Two or three that work are enough.'}
    if step == 'disk':
        space = _disk()
        if space['free_gb'] < 2:
            return {'ok': False, 'detail': f'Only {space['free_gb']} GB is free on this disk.', 'fix': 'Delete projects you no longer need, or move other files off this disk.'}
        return {'ok': True, 'detail': f'{space['free_gb']} GB free of {space['total_gb']} GB.'}
    raise ValidationError(f'Unknown check step {step!r}.', code='unknown_check')

@router.get('/account')
def account_view(request: Request) -> dict[str, Any]:
    '''Who is signed in to the free TwistClip account, and whether the website offers it.'''
    _require_this_pc(request)
    who = account.saved()
    return {'account': who, 'picture': account.picture(), 'ready': bool(who) or account.open_for_sign_in()}

@router.post('/account/start')
def account_start(request: Request) -> dict[str, Any]:
    '''The website page to sign in on. It sends the person back to this computer.'''
    _require_this_pc(request)
    return {'url': account.start(request.url.port or settings.get().port)}

@router.post('/account/sign-out')
def account_sign_out(request: Request) -> dict[str, Any]:
    _require_this_pc(request)
    account.sign_out()
    return {'ok': True}

@router.get('/social/accounts')
def social_accounts() -> dict[str, Any]:
    '''Every account a video can go to.'''
    from twistclip.publish import accounts
    return {'items': accounts.list_accounts()}

@router.get('/direct/status')
def direct_status(request: Request) -> dict[str, Any]:
    from twistclip.publish import direct
    return direct.status(request.url.port or settings.get().port)

@router.get('/direct/one-press')
def direct_one_press() -> dict[str, Any]:
    '''Which platforms can be connected with TwistClip's own app, so there is nothing to paste?'''
    from concurrent.futures import ThreadPoolExecutor
    from twistclip.publish import direct
    with ThreadPoolExecutor(len(direct.NAMES)) as pool:  # together, so a slow site is waited for once
        found = dict(zip(direct.NAMES, pool.map(direct.one_press, direct.NAMES)))
    return {p: {'approved': doc['approved']} for p, doc in found.items() if doc}

@router.get('/direct/tiktok/creator')
def direct_tiktok_creator() -> dict[str, Any]:
    '''The account and the choices TikTok offers for a post straight to the profile.'''
    from twistclip.publish import direct
    try:
        return direct.creator()
    except direct.DirectError as exc:
        raise ValidationError(str(exc), code='direct_refused') from exc

@router.post('/direct/{platform}/connect')
def direct_connect(request: Request, platform: str, one_press: bool = False, profile: bool = False) -> dict[str, Any]:
    '''The sign-in page to open. The platform sends the person back to this computer.'''
    from twistclip.publish import direct
    if not _is_local_client(request):
        raise ValidationError('Connect accounts on the computer that runs TwistClip.', code='not_local')
    try:
        return {'url': direct.authorize_url(platform, request.url.port or settings.get().port, own=not one_press, profile=profile)}
    except direct.DirectError as exc:
        raise ValidationError(str(exc), code='direct_refused') from exc

@router.post('/direct/{platform}/disconnect')
def direct_disconnect(platform: str) -> dict[str, Any]:
    from twistclip.publish import direct
    try:
        direct.disconnect(platform)
    except direct.DirectError as exc:
        raise ValidationError(str(exc), code='direct_refused') from exc
    return {'ok': True}

@router.post('/social/publish')
def social_publish(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    from twistclip.publish import accounts
    if not accounts.available():
        raise ValidationError('No account is connected yet.', code='no_account_connected')
    clip_id = str((body or {}).get('clip_id') or '')
    if not clip_id:
        raise ValidationError('clip_id is required.', code='clip_required')
    clip, project = _require_clip(request, clip_id)
    integration_ids = (body or {}).get('integration_ids') or []
    if not isinstance(integration_ids, list) or not integration_ids:
        raise ValidationError('Pick at least one social account.', code='no_integrations')
    return _enqueue(request, project, 'publish', {'clip_id': clip.id, 'integration_ids': [str(x) for x in integration_ids], 'content': str((body or {}).get('content') or clip.title or ''), 'type': str((body or {}).get('type') or 'schedule'), 'date': (body or {}).get('date'), 'integration_settings': (body or {}).get('integration_settings')})



@router.post('/faceless/image')
def generate_faceless_image(body: dict[str, Any] | None = None) -> dict[str, Any]:
    from twistclip.pipeline import faceless as faceless_mod
    cfg = settings.get()
    body = body or {}
    prompt = str(body.get('prompt') or '').strip()
    if not prompt:
        prompt = 'faceless person silhouette, no face, cinematic lighting, high quality'
    model = str(body.get('model') or '').strip()
    try:
        width = int(body.get('width') or 1024)
        height = int(body.get('height') or 1024)
    except (TypeError, ValueError):
        raise ValidationError('Width and height must be numbers.', code='bad_size')
    width = max(64, min(width, 2048))
    height = max(64, min(height, 2048))

    data, mime, by = faceless_mod.draw_picture(prompt, width=width, height=height, cfg=cfg, model=model, patient=False)
    out_dir = cfg.data_dir / 'images'
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f"faceless-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}{faceless_mod._image_ext(mime)}"
    (out_dir / filename).write_bytes(data)
    return {
        'ok': True,
        'filename': filename,
        'mime': mime,
        'url': f'/api/v1/faceless/image/{filename}',
        'bytes': len(data),
        'prompt': prompt,
        'by': by,
        'width': width,
        'height': height,
    }


@router.get('/faceless/images')
def list_faceless_images(limit: int = 30) -> dict[str, Any]:
    cfg = settings.get()
    out_dir = cfg.data_dir / 'images'
    items: list[dict[str, Any]] = []
    if out_dir.is_dir():
        allowed = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
        files = [
            path for path in out_dir.iterdir()
            if path.is_file() and path.name.startswith('faceless-') and path.suffix.lower() in allowed
        ]
        files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
        limit = max(1, min(int(limit), 100))
        for path in files[:limit]:
            stat = path.stat()
            items.append({
                'filename': path.name,
                'url': f'/api/v1/faceless/image/{path.name}',
                'bytes': stat.st_size,
                'created_at': int(stat.st_mtime * 1000),
            })
    return {'items': items}


@router.get('/faceless/image/{filename}')
def get_faceless_image(filename: str) -> FileResponse:
    if '/' in filename or '\\' in filename or '..' in filename:
        raise ValidationError('Bad file name.', code='bad_filename')
    cfg = settings.get()
    path = cfg.data_dir / 'images' / filename
    if not path.is_file():
        raise NotFound('Image not found.', code='image_not_found')
    return FileResponse(path)


_FACELESS_MUSIC_TYPES = {
    '.mp3': 'audio/mpeg',
    '.wav': 'audio/wav',
    '.m4a': 'audio/mp4',
    '.aac': 'audio/aac',
    '.ogg': 'audio/ogg',
    '.flac': 'audio/flac',
}
_FACELESS_MUSIC_MAX = 60 * 1024 * 1024


@router.post('/faceless/music', status_code=201)
async def upload_faceless_music(file: UploadFile=File(...)) -> dict[str, Any]:
    """Store a user's own song so a faceless video can use it as the soundtrack."""
    from twistclip.pipeline import faceless as faceless_mod
    original = Path(file.filename or 'music').name
    suffix = Path(original).suffix.lower()
    if suffix not in _FACELESS_MUSIC_TYPES:
        raise ValidationError('Upload an audio file: MP3, WAV, M4A, AAC, OGG or FLAC.', code='bad_music_type')
    cfg = settings.get()
    out_dir = cfg.data_dir / 'music'
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f'{uuid.uuid4().hex}{suffix}'
    dest = out_dir / filename
    size = 0
    try:
        with open(dest, 'wb') as fh:
            while True:
                block = await file.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > _FACELESS_MUSIC_MAX:
                    raise ValidationError('That music file is too large (max 60 MB).', code='music_too_large')
                fh.write(block)
        if size == 0:
            raise ValidationError('That music file is empty.', code='music_empty')
        try:
            duration_ms = faceless_mod.probe_audio_ms(dest)
        except Exception as exc:  # noqa: BLE001 - any probe failure means unusable audio
            raise ValidationError('Could not read that file as audio. Try an MP3 or WAV file.', code='bad_music_file') from exc
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return {
        'ok': True,
        'filename': filename,
        'name': original,
        'url': f'/api/v1/faceless/music/{filename}',
        'bytes': size,
        'duration_ms': duration_ms,
    }


@router.get('/faceless/music/{filename}')
def get_faceless_music(filename: str) -> FileResponse:
    if '/' in filename or '\\' in filename or '..' in filename:
        raise ValidationError('Bad file name.', code='bad_filename')
    suffix = Path(filename).suffix.lower()
    if suffix not in _FACELESS_MUSIC_TYPES:
        raise NotFound('Music file not found.', code='music_not_found')
    path = settings.get().data_dir / 'music' / filename
    if not path.is_file():
        raise NotFound('Music file not found.', code='music_not_found')
    return FileResponse(path, media_type=_FACELESS_MUSIC_TYPES[suffix])


@router.get('/faceless/soundtrack/{mood}')
def faceless_soundtrack_preview(mood: str) -> FileResponse:
    """Short cached audio clip so the wizard can preview a soundtrack mood."""
    from twistclip.pipeline import faceless as faceless_mod
    if mood == 'none' or mood not in faceless_mod._ids(faceless_mod.SOUNDTRACKS):
        raise ValidationError('Unknown soundtrack.', code='bad_soundtrack')
    cfg = settings.get()
    out_dir = cfg.data_dir / 'soundtracks'
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f'preview-{mood}.wav'
    if not path.is_file() or path.stat().st_size == 0:
        result = faceless_mod.make_soundtrack(mood, 8.0, path)
        if result is None:
            raise ValidationError('Could not build the soundtrack preview.', code='soundtrack_failed')
    return FileResponse(path, media_type='audio/wav')


# --------------------------------------------------------------------------- #
# Faceless video wizard (guided 7-step flow)
# --------------------------------------------------------------------------- #

def _faceless_video_view(video: FacelessVideo) -> dict[str, Any]:
    data = video.model_dump(mode='json')
    path = Path(video.video_path) if video.video_path else None
    present = bool(path and path.is_file())
    data['present'] = present
    data['url'] = f'/api/v1/faceless/videos/{video.id}/file' if present else None
    data['bytes'] = path.stat().st_size if present and path else 0
    job = repo.get_job(video.job_id) if video.job_id else None
    data['job'] = job.model_dump(mode='json') if job else None
    return data


def _require_faceless_video(request: Request, video_id: str) -> FacelessVideo:
    video = repo.get_faceless_video(video_id)
    if video is None or video.workspace_id != workspace_id(request):
        raise NotFound(f'No faceless video {video_id}.', code='faceless_video_not_found')
    return video


@router.get('/faceless/catalog')
def faceless_catalog() -> dict[str, Any]:
    from twistclip.pipeline import faceless as faceless_mod
    from twistclip.publish import accounts
    from twistclip.llm import pictures
    cfg = settings.get()
    data = faceless_mod.catalog()
    data['ready'] = {
        'pictures': [p.name for p in pictures.ready()],
        'voice': 'pollinations' if (cfg.pollinations_api_key or '').strip() else 'windows' if os.name == 'nt' else 'mac' if mac_voice.available() else '',
        'ffmpeg': bool(cfg.ffmpeg and cfg.ffprobe),
    }
    data['social'] = {'available': accounts.available()}
    return data


@router.post('/faceless/ideas')
def write_faceless_ideas(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
    '''New topics from the AI, none that is on the screen or was made before.'''
    from twistclip.llm.gateway import Gateway
    from twistclip.pipeline import faceless as faceless_mod, ideas
    body = body or {}
    kind = str(body.get('kind') or ideas.MIX)
    shown = body.get('avoid') if isinstance(body.get('avoid'), list) else []
    made = [str((v.spec or {}).get('topic') or '') for v in repo.list_faceless_videos(workspace_id(request), limit=30)]
    avoid = [' '.join(text.split())[:200] for text in [*shown[:30], *made] if isinstance(text, str)]
    language = next((v['label'] for v in faceless_mod.LANGUAGES if v['id'] == body.get('language')), 'English')
    about = ' '.join(str(body.get('about') or '').split())[:400]
    return {'kind': kind, 'items': ideas.write_ideas(Gateway(), kind=kind, about=about, language=language, avoid=avoid)}


@router.post('/faceless/videos', status_code=201)
def create_faceless_video(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
    from twistclip.pipeline import faceless as faceless_mod
    body = body or {}
    raw_spec = body.get('spec') if isinstance(body.get('spec'), dict) else body
    spec = faceless_mod.normalize_spec(raw_spec)
    force = bool((body or {}).get('force') or (body or {}).get('rerun'))
    cfg = settings.get()
    from twistclip.llm import pictures
    if not pictures.ready():
        raise ValidationError('Add an AI that draws pictures in Settings, AI setup.', code='no_picture_key')
    # Without this the pictures would be drawn, and maybe paid for, before the voice fails.
    if os.name != 'nt' and not mac_voice.available() and not (cfg.pollinations_api_key or '').strip():
        raise ValidationError('This computer cannot speak the voice by itself. Add a Pollinations key in Settings, AI setup.', code='no_pollinations_key')
    ws = workspace_id(request)
    # Structural duplicate prevention: reuse an existing video with the same spec
    # unless the caller explicitly requests a rerun.
    if not force:
        sig = faceless_mod.spec_signature(spec)
        for existing in repo.list_faceless_videos(ws, limit=50):
            try:
                existing_sig = faceless_mod.spec_signature(existing.spec or {})
            except Exception:  # noqa: BLE001
                existing_sig = None
            if existing_sig == sig and existing.status in ('queued', 'running', 'done'):
                job_dump = None
                if existing.job_id:
                    j = repo.get_job(existing.job_id)
                    if j is not None:
                        job_dump = j.model_dump(mode='json')
                return {'video': _faceless_video_view(existing), 'job': job_dump, 'reused': True}
    now = db.now_ms()
    video = FacelessVideo(
        workspace_id=ws,
        title=spec['name'],
        topic=spec['topic'],
        status='queued',
        spec=spec,
        schedule_mode=spec['schedule_mode'],
        schedule_at=spec['schedule_at'],
        created_at=now,
        updated_at=now,
    )
    repo.insert_faceless_video(video)
    job = runner.get_runner().submit(workspace_id=ws, project_id=None, kind='faceless', payload={'video_id': video.id})
    fresh = repo.update_faceless_video(video.id, job_id=job.id)
    assert fresh is not None
    return {'video': _faceless_video_view(fresh), 'job': job.model_dump(mode='json')}


@router.get('/faceless/videos')
def list_faceless_videos(request: Request, limit: int = 20) -> dict[str, Any]:
    from twistclip.pipeline import faceless as faceless_mod
    items = repo.list_faceless_videos(workspace_id(request), limit=max(1, min(100, limit)))
    # Collapse duplicate specs so the recent list stays clean; keep the latest per spec.
    seen: set[str] = set()
    deduped: list[Any] = []
    for v in items:
        try:
            sig = faceless_mod.spec_signature(v.spec or {})
        except Exception:  # noqa: BLE001
            sig = v.id
        if sig in seen:
            continue
        seen.add(sig)
        deduped.append(v)
    return {'items': [_faceless_video_view(v) for v in deduped]}


@router.get('/faceless/videos/{video_id}')
def get_faceless_video(request: Request, video_id: str) -> dict[str, Any]:
    return _faceless_video_view(_require_faceless_video(request, video_id))


@router.post('/faceless/videos/{video_id}/scenes/{index}/image', status_code=202)
def regenerate_faceless_scene_image(request: Request, video_id: str, index: int, body: dict[str, Any] | None = None) -> dict[str, Any]:
    body = body or {}
    video = _require_faceless_video(request, video_id)
    ws = workspace_id(request)
    prompt = body.get('prompt') if isinstance(body, dict) else None
    # validate index early
    scenes = (video.result or {}).get('scenes') or []
    if index < 0 or index >= len(scenes):
        raise ValidationError('Scene index out of range.', code='bad_scene_index')
    job = runner.get_runner().submit(
        workspace_id=ws,
        project_id=None,
        kind='faceless_regen',
        payload={'video_id': video.id, 'type': 'image', 'index': index, 'prompt': prompt},
    )
    fresh = _require_faceless_video(request, video_id)
    return {'video': _faceless_video_view(fresh), 'job': job.model_dump(mode='json')}


@router.post('/faceless/videos/{video_id}/scenes/{index}/voice', status_code=202)
def regenerate_faceless_scene_voice(request: Request, video_id: str, index: int) -> dict[str, Any]:
    video = _require_faceless_video(request, video_id)
    ws = workspace_id(request)
    scenes = (video.result or {}).get('scenes') or []
    if index < 0 or index >= len(scenes):
        raise ValidationError('Scene index out of range.', code='bad_scene_index')
    job = runner.get_runner().submit(
        workspace_id=ws,
        project_id=None,
        kind='faceless_regen',
        payload={'video_id': video.id, 'type': 'voice', 'index': index},
    )
    fresh = _require_faceless_video(request, video_id)
    return {'video': _faceless_video_view(fresh), 'job': job.model_dump(mode='json')}


@router.get('/faceless/videos/{video_id}/file')
def get_faceless_video_file(request: Request, video_id: str) -> FileResponse:
    video = _require_faceless_video(request, video_id)
    if not video.video_path:
        raise NotFound('This faceless video has not finished rendering yet.', code='video_not_ready')
    path = Path(video.video_path)
    if not path.is_file():
        raise NotFound('The faceless video file is missing from disk.', code='video_file_missing')
    name = ''.join(ch if ch.isalnum() or ch in '-_. ' else '_' for ch in (video.title or video.id)).strip()[:60] or video.id
    return FileResponse(
        path,
        media_type='video/mp4',
        filename=f'{name}.mp4',
        content_disposition_type='inline',
    )


@router.delete('/faceless/videos/{video_id}')
def delete_faceless_video(request: Request, video_id: str) -> dict[str, Any]:
    video = _require_faceless_video(request, video_id)
    if video.status == 'running' or (video.job_id and (j := repo.get_job(video.job_id)) and j.status in {JobStatus.QUEUED, JobStatus.RUNNING}):
        raise ValidationError('Wait for the video to finish before deleting it.', code='faceless_video_busy')
    if video.video_path:
        try:
            Path(video.video_path).unlink(missing_ok=True)
        except OSError:
            pass
    repo.delete_faceless_video(workspace_id(request), video.id)
    return {'ok': True, 'id': video_id}
