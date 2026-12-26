"""Command line interface.

    twistclip serve            API + app shell on http://localhost:8080
    twistclip doctor           check every external dependency
    twistclip probe <file>     media metadata
    twistclip clips <file>     run analysis, print the ranked windows
    twistclip plan <file>      compile a plan and print the ffmpeg argv
    twistclip run <file>       full pipeline, writes files
    twistclip demo             synthesise a source and run the whole thing

Everything here is a thin shell over the same functions the API calls, so a bug
reproduced from the CLI is a bug in the product, not in a second code path.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

from twistclip import settings
from twistclip.domain.entitlements import for_plan
from twistclip.domain.errors import TwistclipError
from twistclip.domain.models import Project, ProjectOptions
from twistclip.media import branding, ffmpeg, probe
from twistclip.pipeline import ingest, render, runner, transcribe
from twistclip.store import db, repo

MARK = "·"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _bootstrap(plan: str | None = None) -> str:
    cfg = settings.get()
    cfg.ensure_dirs()
    db.migrate()
    workspace = cfg.default_workspace
    repo.ensure_workspace(workspace, "Local", plan or cfg.default_plan)
    return workspace


def _mmss(ms: int) -> str:
    total = max(0, int(ms)) // 1000
    m, s = divmod(total, 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _new_project(workspace: str, path: str | None, url: str | None, args: argparse.Namespace) -> Project:
    opts = ProjectOptions(
        clip_count=getattr(args, "count", 6),
        ratio=getattr(args, "ratio", "9:16"),
        caption_template=getattr(args, "template", "word-cut"),
        captions=not getattr(args, "no_captions", False),
        crop_mode=getattr(args, "crop", "fill"),
        normalize_audio=not getattr(args, "no_normalize", False),
        scorer=getattr(args, "scorer", "auto"),
        min_duration_ms=getattr(args, "min_ms", 30_000),
        max_duration_ms=getattr(args, "max_ms", 90_000),
    )
    project = Project(
        workspace_id=workspace,
        title=Path(path).stem if path else (url or "Untitled"),
        options=opts,
        created_at=db.now_ms(),
        updated_at=db.now_ms(),
    )
    return repo.insert_project(project)


def _progress(stage: str, value: float, message: str) -> None:
    bar_len = 22
    filled = int(round(value * bar_len))
    bar = "█" * filled + "░" * (bar_len - filled)
    sys.stderr.write(f"\r  {bar} {value * 100:5.1f}%  {stage:<11} {message[:60]:<60}")
    sys.stderr.flush()
    if value >= 1.0:
        sys.stderr.write("\n")


# --------------------------------------------------------------------------- #
# serve
# --------------------------------------------------------------------------- #


def cmd_serve(args: argparse.Namespace) -> int:
    import json
    import socket
    import threading

    import uvicorn

    cfg = _bootstrap(args.plan)
    host = args.host or settings.get().host
    port = args.port if args.port is not None else settings.get().port

    from apps.api.main import app  # imported late so the CLI works without the API extra

    # Bind the socket here rather than letting uvicorn do it, so port 0 can report
    # the port the OS actually gave us. The desktop shell relies on that number.
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    actual_port = sock.getsockname()[1]

    if args.watch_parent:
        # The desktop shell holds our stdin open. EOF means it is gone, and an
        # engine without a window is a leaked process: exit rather than orphan.
        def _watch() -> None:
            try:
                while sys.stdin.buffer.read(1):
                    pass
            except Exception:  # noqa: BLE001 - any read failure means the pipe is gone
                pass
            if os.name == "posix" and os.getpgrp() == os.getpid():
                # The Mac window is gone: end the programs we started too, such as
                # the one that keeps the address for other phones open. The server
                # catches this signal itself, so the exit below still happens.
                import signal

                os.killpg(0, signal.SIGTERM)
            os._exit(0)

        threading.Thread(target=_watch, name="parent-watchdog", daemon=True).start()

    config = uvicorn.Config(
        app,
        host=host,
        port=actual_port,
        log_level=args.log_level,
        access_log=False,
        lifespan="on",
    )
    server = uvicorn.Server(config)

    def _announce() -> None:
        while not server.started:
            time.sleep(0.02)
        from twistclip.domain.models import ENGINE_VERSION

        payload = {
            "port": actual_port,
            "pid": os.getpid(),
            "version": ENGINE_VERSION,
            "data": str(settings.get().data_dir),
            "workspace": cfg,
        }
        # One machine-readable line on stdout: the desktop shell parses this and
        # nothing else. Human lines go to stderr above it.
        if launcher_ui:
            # stderr: the launcher script keeps stdout for its own result.
            opened = " Opening it in your browser." if getattr(args, "open_browser", False) else ""
            os.system("")  # turns on colour codes in this Windows console
            print(f"   \x1b[38;2;74;222;128m\u25cf  TwistClip is running.\x1b[0m{opened}", file=sys.stderr, flush=True)
        else:
            print("TWISTCLIP_READY " + json.dumps(payload), flush=True)
        if getattr(args, "open_browser", False):
            try:
                import webbrowser

                webbrowser.open(f"http://{display_host}:{actual_port}/")
            except Exception:  # noqa: BLE001 - opening a browser is only a convenience
                pass

    # Start-TwistClip.bat has already shown the address and folders in its own window.
    launcher_ui = os.environ.get("TWISTCLIP_LAUNCHER_UI") == "1" and sys.stderr.isatty() and not args.watch_parent
    display_host = "localhost" if host in {"127.0.0.1", "localhost", "::1", "[::1]"} else host
    from twistclip.domain.models import ENGINE_VERSION

    if not launcher_ui:
        print(f"TWISTCLIP v{ENGINE_VERSION} listening on http://{display_host}:{actual_port}")
        print(f"  version   {ENGINE_VERSION}")
        print(f"  data      {settings.get().data_dir}")
        print(f"  workspace {cfg}")
        sys.stdout.flush()

    threading.Thread(target=_announce, name="ready-announce", daemon=True).start()
    server.run(sockets=[sock])
    return 0


# --------------------------------------------------------------------------- #
# doctor
# --------------------------------------------------------------------------- #


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = settings.get()
    cfg.ensure_dirs()
    ok = True

    def line(label: str, value: object, good: bool | None = None) -> None:
        nonlocal ok
        mark = "ok " if good is True else ("-- " if good is False else "   ")
        if good is False:
            ok = False
        print(f" [{mark}] {label:<22} {value}")

    print("TWISTCLIP doctor")
    print(f" python                 {sys.version.split()[0]}")
    line("ffmpeg", ffmpeg.version_line(), bool(cfg.ffmpeg))
    line("ffprobe", cfg.ffprobe or "missing", bool(cfg.ffprobe))
    line("libx264", "present" if ffmpeg.which_encoder("libx264") else "missing", ffmpeg.which_encoder("libx264"))
    line("ass filter", "present" if ffmpeg.has_filter("ass") else "missing", ffmpeg.has_filter("ass"))
    line("loudnorm", "present" if ffmpeg.has_filter("loudnorm") else "missing", ffmpeg.has_filter("loudnorm"))
    hardware = ffmpeg.encoders_matching("nvenc") + ffmpeg.encoders_matching("qsv") + ffmpeg.encoders_matching("videotoolbox")
    line("hardware encode", ", ".join(hardware[:4]) if hardware else "none (libx264 only)", None)
    line("yt-dlp", ingest.ytdlp_location() or "not installed (URL import disabled)", None)

    asr = transcribe.backends()
    line("ASR backend", asr["configured"], None)
    line("listening AIs", ", ".join(asr["listeners"]) or "none (add one in AI setup)", None)
    line("faster-whisper", "installed" if asr["faster_whisper"] else "not installed (sidecar SRT still works)", None)

    from twistclip.llm.gateway import Gateway

    gw = Gateway()
    line("model key", "configured" if gw.available else "not configured (heuristic scorer only)", None)

    try:
        probe_row = db.query_one("SELECT 1 AS one")
        line("database", f"writable ({cfg.db_path.name})", bool(probe_row))
    except Exception as exc:  # noqa: BLE001
        line("database", f"error: {exc}", False)

    free = shutil.disk_usage(str(cfg.data_dir)).free / 1024**3
    line("free disk", f"{free:.1f} GB", free > 5)
    line("data dir", cfg.data_dir, True)

    ents = for_plan(args.plan or cfg.default_plan)
    print(f" plan                   {ents.plan} — {ents.max_input_seconds // 60} min in, "
          f"{ents.max_output_height}p out, watermark={'yes' if ents.watermark else 'no'}")

    for path, label in ((cfg.ffmpeg, "ffmpeg"), (cfg.ffprobe, "ffprobe")):
        if path is None and label in {"ffmpeg", "ffprobe"}:
            print(f"\n Set TWISTCLIP_{label.upper()} to the full path of {label}.")

    return 0 if ok else 1


# --------------------------------------------------------------------------- #
# probe / clips / plan / run
# --------------------------------------------------------------------------- #


def cmd_probe(args: argparse.Namespace) -> int:
    meta = probe.probe(args.file)
    printable = {k: v for k, v in meta.items() if k != "raw"}
    print(json.dumps(printable, indent=2))
    return 0


def _analyse(workspace: str, args: argparse.Namespace, path: str, url: str | None) -> tuple[Project, list]:
    project = _new_project(workspace, path, url, args)
    payload = {"path": path} if path else {"url": url}
    runner.analyse(project, payload, on_stage=_progress)
    fresh = repo.get_project_any(project.id)
    assert fresh is not None
    return fresh, repo.list_clips(project.id)


def cmd_clips(args: argparse.Namespace) -> int:
    workspace = _bootstrap(args.plan)
    project, clips = _analyse(workspace, args, args.file, None)

    source = repo.get_source(workspace, project.source_id) if project.source_id else None
    transcript = repo.get_transcript(source.id) if source else None
    print(f"\n{len(clips)} clips from {Path(args.file).name}")
    if source:
        print(f"source {probe.summarise(source.probe) if source.probe else ''}")
    if transcript:
        print(f"transcript {transcript.provider} · {len(transcript.words)} words · {transcript.language}\n")


def cmd_export(args: argparse.Namespace) -> int:
    workspace = _bootstrap(args.plan)
    project, clips = _analyse(workspace, args, args.file, None)
    source = repo.get_source(workspace, project.source_id) if project.source_id else None
    out_dir = Path(args.out)
    from twistclip.pipeline import export as export_mod

    paths = export_mod.write_exports(clips, out_dir, source_name=(source.id if source else ""))
    print(f"Wrote {len(clips)} clips to {out_dir}")
    for kind, path in paths.items():
        print(f"  {kind}: {path}")
    return 0
    print(f"{'#':>2}  {'span':<15} {'dur':>5}  {'hook':>4} {'flow':>4} {'val':>4} {'trnd':>4} {'score':>5}  title")
    for clip in clips:
        span = f"{_mmss(clip.start_ms)}–{_mmss(clip.end_ms)}"
        print(
            f"{clip.idx + 1:>2}  {span:<15} {clip.duration_ms // 1000:>4}s  "
            f"{clip.hook:>4.0f} {clip.flow:>4.0f} {clip.value:>4.0f} {clip.trend:>4.0f} {clip.score:>5.1f}  {clip.title}"
        )
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    workspace = _bootstrap(args.plan)
    project, clips = _analyse(workspace, args, args.file, None)
    if not clips:
        print("No clips were produced.", file=sys.stderr)
        return 1
    clip = clips[max(0, min(len(clips) - 1, args.index))]
    source = repo.get_source(workspace, project.source_id)
    transcript = repo.get_transcript(source.id) if source else None
    plan, argv = render.plan_argv(
        clip=clip,
        source=source,
        transcript=transcript,
        project=project,
        short_side=args.short_side,
        watermark_text=None,
    )
    from twistclip.media.plans import plan_summary

    print(json.dumps(plan_summary(plan), indent=2))
    print("\nffmpeg \\\n  " + " \\\n  ".join(argv))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    workspace = _bootstrap(args.plan)
    project, clips = _analyse(workspace, args, args.file, None)
    if not clips:
        print("No clips were produced.", file=sys.stderr)
        return 1

    source = repo.get_source(workspace, project.source_id)
    transcript = repo.get_transcript(source.id) if source else None
    brand = repo.get_brand_kit(workspace)
    ents = for_plan(args.plan or settings.get().default_plan)
    watermark = branding.watermark_text(brand, plan_watermark=ents.watermark)

    written: list[Path] = []
    for i, clip in enumerate(clips[: args.render]):
        _progress("render", (i + 1) / max(1, min(len(clips), args.render)), clip.title)
        result, plan = render.render_clip(
            clip=clip,
            source=source,
            transcript=transcript,
            project=project,
            brand=brand,
            short_side=min(args.short_side, ents.max_output_height),
            watermark_text=watermark,
        )
        written.append(Path(result.path))

    print(f"\n{len(written)} file(s):")
    for path in written:
        print(f"  {path}  ({path.stat().st_size / 1e6:.1f} MB)")
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    workspace = _bootstrap(args.plan)
    files = list(getattr(args, "files", []) or [])
    if not files:
        print("No files given.", file=sys.stderr)
        return 2
    total_clips = 0
    for index, file in enumerate(files, 1):
        print(f"\n[{index}/{len(files)}] {file}", file=sys.stderr)
        try:
            project, clips = _analyse(workspace, args, file, None)
        except Exception as exc:  # noqa: BLE001
            print(f"  failed: {exc}", file=sys.stderr)
            continue
        print(f"  {len(clips)} clip(s) for {project.title}")
        total_clips += len(clips)
    print(f"\nBatch done: {len(files)} file(s), {total_clips} clip(s).")
    return 0


# --------------------------------------------------------------------------- #
# demo
# --------------------------------------------------------------------------- #

DEMO_SRT = """1
00:00:00,600 --> 00:00:04,400
Most people get this completely wrong.

2
00:00:05,000 --> 00:00:09,600
I spent three years learning it the hard way, and it cost me eleven thousand dollars.

3
00:00:12,000 --> 00:00:16,200
Here is the thing nobody tells you about editing long recordings.

4
00:00:17,000 --> 00:00:21,800
You do not need a better camera. You need a better first four seconds.

5
00:00:24,500 --> 00:00:29,000
So I tried a stupid experiment. I cut the same video forty times.

6
00:00:30,000 --> 00:00:34,400
The version that started with a question got three times the watch time.

7
00:00:35,000 --> 00:00:39,200
That is the whole trick. Ask first, explain second.
"""


def cmd_demo(args: argparse.Namespace) -> int:
    workspace = _bootstrap(args.plan)
    work = settings.get().work_dir / "demo"
    work.mkdir(parents=True, exist_ok=True)
    video = work / "demo.mp4"
    srt = work / "demo.srt"

    if not video.is_file() or args.force:
        print(f"Generating a {args.seconds}s test source…")
        argv = [
            ffmpeg.MediaBinaries().require_ffmpeg(),
            "-y",
            "-hide_banner",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=1280x720:rate=30:duration={args.seconds}",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc=0.28*sin(2*PI*170*t)*(0.45+0.55*abs(sin(2*PI*0.42*t))):s=48000:d={args.seconds}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "24",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(video),
        ]
        ffmpeg.run(argv, timeout=600)

    srt.write_text(DEMO_SRT, encoding="utf-8")

    args.count = max(2, args.count)
    args.min_ms = 5_000
    args.max_ms = 20_000
    project, clips = _analyse(workspace, args, str(video), None)
    if not clips:
        print("The demo produced no clips — that is a bug, not a configuration problem.", file=sys.stderr)
        return 1

    source = repo.get_source(workspace, project.source_id)
    transcript = repo.get_transcript(source.id) if source else None
    brand = repo.get_brand_kit(workspace)
    ents = for_plan(args.plan or settings.get().default_plan)
    watermark = branding.watermark_text(brand, plan_watermark=ents.watermark)

    written = []
    for i, clip in enumerate(clips[: args.render]):
        _progress("render", (i + 1) / max(1, min(len(clips), args.render)), clip.title)
        result, _plan = render.render_clip(
            clip=clip,
            source=source,
            transcript=transcript,
            project=project,
            brand=brand,
            short_side=min(args.short_side, ents.max_output_height),
            watermark_text=watermark,
        )
        written.append(Path(result.path))

    print(f"\nDemo complete — {len(clips)} clips, {len(written)} rendered")
    for clip, path in zip(clips, written):
        print(f"  {_mmss(clip.start_ms)}–{_mmss(clip.end_ms)}  score {clip.score:5.1f}  {clip.title}")
        print(f"      {path}")
    print(f"\nRun `twistclip serve` and open the dashboard to see the same project.")
    return 0


# --------------------------------------------------------------------------- #
# parser
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="twistclip", description="Long video → captioned short clips.")
    parser.add_argument("--plan", default=None, help="entitlement plan: free, creator, studio, enterprise")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the API and the app shell")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None, help="0 asks the OS for a free port")
    serve.add_argument("--log-level", default="info", choices=["critical", "error", "warning", "info", "debug"])
    serve.add_argument(
        "--watch-parent",
        action="store_true",
        help="exit when stdin closes; the desktop shell uses this so no engine outlives its window",
    )
    serve.add_argument(
        "--open-browser",
        action="store_true",
        help="open the app in the default browser once the server is ready",
    )
    serve.set_defaults(func=cmd_serve)

    doctor = sub.add_parser("doctor", help="check external dependencies")
    doctor.set_defaults(func=cmd_doctor)

    p = sub.add_parser("probe", help="print media metadata")
    p.add_argument("file")
    p.set_defaults(func=cmd_probe)

    def analysis_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("file")
        sp.add_argument("--count", type=int, default=6, help="how many clips to look for")
        sp.add_argument("--ratio", default="9:16", choices=["9:16", "16:9", "1:1", "4:5"])
        sp.add_argument("--template", default="word-cut", help="caption template name")
        sp.add_argument("--crop", default="fill", choices=["fill", "fit", "subject"])
        sp.add_argument("--scorer", default="auto", choices=["auto", "heuristic", "model", "clipsai"])
        sp.add_argument("--no-captions", action="store_true")
        sp.add_argument("--no-normalize", action="store_true")

    clips = sub.add_parser("clips", help="analyse and print ranked windows")
    analysis_args(clips)
    clips.set_defaults(func=cmd_clips)

    export = sub.add_parser("export", help="analyse and write clips to JSON/SRT/EDL")
    analysis_args(export)
    export.add_argument("--out", default="./exports", help="output folder")
    export.set_defaults(func=cmd_export)

    plan = sub.add_parser("plan", help="compile a plan and print the ffmpeg argv")
    analysis_args(plan)
    plan.add_argument("--index", type=int, default=0)
    plan.add_argument("--short-side", type=int, default=1080)
    plan.set_defaults(func=cmd_plan)

    batch = sub.add_parser("batch", help="analyse several files in one queue")
    analysis_args(batch)
    batch.add_argument("files", nargs="+", help="media files to analyse")
    batch.set_defaults(func=cmd_batch)

    run = sub.add_parser("run", help="full pipeline, writes files")
    analysis_args(run)
    run.add_argument("--render", type=int, default=6, help="how many clips to render")
    run.add_argument("--short-side", type=int, default=1080)
    run.set_defaults(func=cmd_run)

    demo = sub.add_parser("demo", help="synthesise a source and run the pipeline")
    demo.add_argument("--count", type=int, default=4)
    demo.add_argument("--render", type=int, default=2)
    demo.add_argument("--short-side", type=int, default=720)
    demo.add_argument("--seconds", type=int, default=40)
    demo.add_argument("--force", action="store_true", help="regenerate the test source")
    demo.add_argument("--ratio", default="9:16", choices=["9:16", "16:9", "1:1", "4:5"])
    demo.add_argument("--template", default="word-cut")
    demo.add_argument("--crop", default="fill", choices=["fill", "fit", "subject"])
    demo.add_argument("--scorer", default="auto", choices=["auto", "heuristic", "model", "clipsai"])
    demo.add_argument("--no-captions", action="store_true")
    demo.add_argument("--no-normalize", action="store_true")
    demo.set_defaults(func=cmd_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):  # pragma: no cover - non-tty redirects
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except TwistclipError as exc:
        print(f"\n{exc.code}: {exc.message}", file=sys.stderr)
        if exc.detail is not None:
            print(f"  {exc.detail}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
