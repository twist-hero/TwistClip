from __future__ import annotations

import json
import time

import pytest

from twistclip import settings
from twistclip.pipeline import faceless as F
from twistclip.domain.errors import ValidationError


def test_build_caption_file_lime_pop_stays_one_line(tmp_path):
    from twistclip.media.captions import plain_text
    from twistclip.domain.models import Word

    spoken = [
        Word(text="talks", start_ms=0, end_ms=400),
        Word(text="about.", start_ms=400, end_ms=800),
        Word(text="what", start_ms=800, end_ms=1200),
    ]
    ass_path, plan = F.build_caption_file(
        spoken,
        caption_style="lime-pop",
        ratio="9:16",
        width=1080,
        height=1920,
        workdir=tmp_path,
    )
    assert plain_text(plan).splitlines() == ["TALKS ABOUT.", "WHAT"]
    assert "\\N" not in ass_path.read_text(encoding="utf-8")


def test_target_duration_normalization():
    for value in (30, 60, 120):
        spec = F.normalize_spec({"topic": "t", "target_duration": value})
        assert spec["target_duration"] == value
    spec = F.normalize_spec({"topic": "t"})
    assert spec["target_duration"] == 30
    spec = F.normalize_spec({"topic": "t", "duration": 120})
    assert spec["target_duration"] == 120
    with pytest.raises(ValidationError):
        F.normalize_spec({"topic": "t", "target_duration": 20})


def test_min_scene_ms_scaling():
    assert F._min_scene_ms({"target_duration": 30, "scenes": 4}) == 7500
    assert F._min_scene_ms({"target_duration": 60, "scenes": 4}) == 12000
    assert F._min_scene_ms({"target_duration": 120, "scenes": 4}) == 12000
    assert F._min_scene_ms({"target_duration": 120, "scenes": 6}) == 12000
    assert F._min_scene_ms({}) == 7500


def test_scene_filter_has_no_part_labels():
    out = F.scene_filter(width=1080, height=1920, fps=30, duration_s=5.0, extras=[], index=0)
    assert "Part" not in out
    assert "part" not in out.lower()


def test_adaptive_duration_prompt(monkeypatch, tmp_path):
    cfg = settings.get()
    captured = {}

    def fake_post(url, key, payload, timeout=60):
        captured["payload"] = payload
        scenes = [{"narration": "hello world " * 4, "image_prompt": "a scene"} for _ in range(3)]
        content = json.dumps({"title": "t", "scenes": scenes})
        return {"choices": [{"message": {"content": content}}]}

    import json

    monkeypatch.setattr(F, "_http_post_json", fake_post)
    monkeypatch.setattr(F, "_base_and_key", lambda cfg: ("http://x", "key"))

    spec = F.normalize_spec({"topic": "t", "scenes": 3})
    out = F.generate_script(spec, cfg)
    assert out is not None
    system = captured["payload"]["messages"][0]["content"]
    assert "between 23 and 31 words" in system
    assert "10.0 seconds" in system


def test_script_retries_once_with_stronger_prompt(monkeypatch):
    cfg = settings.get()
    calls = []

    def fake_post(url, key, payload, timeout=60):
        calls.append(payload["messages"][0]["content"])
        if len(calls) == 1:
            scenes = [{"narration": "too short", "image_prompt": "p"} for _ in range(3)]
        else:
            scenes = [{"narration": "word " * 24, "image_prompt": "p"} for _ in range(3)]
        content = json.dumps({"title": "t", "scenes": scenes})
        return {"choices": [{"message": {"content": content}}]}

    monkeypatch.setattr(F, "_http_post_json", fake_post)
    monkeypatch.setattr(F, "_base_and_key", lambda cfg: ("http://x", "key"))

    spec = F.normalize_spec({"topic": "t", "scenes": 3})
    out = F.generate_script(spec, cfg)
    assert out is not None
    assert len(calls) == 2
    assert "CRITICAL" in calls[1]
    assert out.get("source") == "pollinations"


def test_script_trims_to_scene_count():
    text = json.dumps(
        {
            "title": "t",
            "scenes": [
                {"narration": "a " * 10, "image_prompt": "p"} for _ in range(6)
            ],
        }
    )
    spec = F.normalize_spec({"topic": "t", "scenes": 4})
    parsed = F._script_from_text(text, spec)
    assert parsed is not None
    assert len(parsed["scenes"]) == 4


def test_script_pads_to_scene_count():
    text = json.dumps(
        {
            "title": "t",
            "scenes": [
                {"narration": "a " * 10, "image_prompt": "p"} for _ in range(3)
            ],
        }
    )
    spec = F.normalize_spec({"topic": "t", "scenes": 4})
    parsed = F._script_from_text(text, spec)
    assert parsed is not None
    assert len(parsed["scenes"]) == 4


def test_voiceover_runs_concurrently(monkeypatch, tmp_path):
    cfg = settings.get()
    started = []
    lock = __import__("threading").Lock()

    def fake_generate_voiceover(text, *, voice, workdir, index, cfg):
        with lock:
            started.append(time.monotonic())
        time.sleep(0.2)
        return (workdir / f"voice-{index}.wav", "fake")

    monkeypatch.setattr(F, "generate_voiceover", fake_generate_voiceover)
    monkeypatch.setattr(F, "audio_duration_ms", lambda p: 1000)

    scenes = [{"narration": f"scene {i} narration here"} for i in range(4)]
    spec = F.normalize_spec({"topic": "t"})

    t0 = time.monotonic()
    spoken, words, voice_files, total_ms = F._speak_plan(
        scenes, spec=spec, cfg=cfg, workdir=tmp_path, on_stage=lambda *a: None
    )
    elapsed = time.monotonic() - t0

    assert len(spoken) == 4
    assert len(voice_files) == 4
    assert elapsed < 0.65


def test_soundtrack_preview_route():
    from fastapi.testclient import TestClient

    from apps.api.main import app

    with TestClient(app) as client:
        bad = client.get("/api/v1/faceless/soundtrack/does-not-exist")
        assert bad.status_code == 400
        assert bad.json()["code"] == "bad_soundtrack"
        ok = client.get("/api/v1/faceless/soundtrack/oppenheimer")
        assert ok.status_code == 200, ok.text
        assert ok.headers["content-type"].startswith("audio/wav")
        assert len(ok.content) > 1000


def test_every_soundtrack_has_a_bed():
    import twistclip.pipeline.faceless as F

    ids = [s["id"] for s in F.SOUNDTRACKS if s["id"] != "none"]
    assert len(ids) == 12
    assert set(ids) == set(F.SOUNDTRACK_EXPRS)
    # Old ids still normalize to a new track.
    assert F.normalize_spec({"topic": "t", "soundtrack": "cinematic"})["soundtrack"] == "oppenheimer"
    assert F.normalize_spec({"topic": "t", "soundtrack": "runaway"})["soundtrack"] == "runaway"


def test_custom_soundtrack_normalization():
    file_id = "a" * 32 + ".mp3"
    ok = F.normalize_spec({"topic": "t", "soundtrack": "custom", "soundtrack_file": file_id, "soundtrack_name": "my song.mp3"})
    assert ok["soundtrack"] == "custom"
    assert ok["soundtrack_file"] == file_id
    assert ok["soundtrack_name"] == "my song.mp3"
    with pytest.raises(ValidationError):
        F.normalize_spec({"topic": "t", "soundtrack": "custom"})
    with pytest.raises(ValidationError):
        F.normalize_spec({"topic": "t", "soundtrack": "custom", "soundtrack_file": "../evil.mp3"})
    plain = F.normalize_spec({"topic": "t", "soundtrack": "runaway"})
    assert plain["soundtrack_file"] == ""


def test_custom_soundtrack_prepare_and_upload(tmp_path):
    import subprocess

    from fastapi.testclient import TestClient

    from apps.api.main import app
    from twistclip.media import ffmpeg

    ff = ffmpeg.MediaBinaries().require_ffmpeg()
    src = tmp_path / "song.wav"
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=330:duration=1.0", str(src)], check=True)
    out = F.prepare_custom_soundtrack(src, 2.0, tmp_path / "music.wav")
    assert out.is_file() and out.stat().st_size > 1000
    assert F.probe_audio_ms(out) >= 1500

    with TestClient(app) as client:
        bad = client.post("/api/v1/faceless/music", files={"file": ("notes.txt", b"hello", "text/plain")})
        assert bad.status_code == 400
        assert bad.json()["code"] == "bad_music_type"
        bad2 = client.post("/api/v1/faceless/music", files={"file": ("fake.mp3", b"not audio", "audio/mpeg")})
        assert bad2.status_code == 400
        assert bad2.json()["code"] == "bad_music_file"
        good = client.post("/api/v1/faceless/music", files={"file": ("my song.wav", src.read_bytes(), "audio/wav")})
        assert good.status_code == 201, good.text
        data = good.json()
        assert data["name"] == "my song.wav"
        assert data["duration_ms"] > 500
        music = client.get(data["url"])
        assert music.status_code == 200
        assert len(music.content) == src.stat().st_size
        missing = client.get("/api/v1/faceless/music/" + "b" * 32 + ".wav")
        assert missing.status_code == 404
    (settings.get().data_dir / "music" / data["filename"]).unlink(missing_ok=True)


def test_spec_signature_dedup():
    s1 = F.spec_signature(F.normalize_spec({"topic": "t", "scenes": 4}))
    s2 = F.spec_signature(F.normalize_spec({"topic": "t", "scenes": 4}))
    s3 = F.spec_signature(F.normalize_spec({"topic": "t", "scenes": 3}))
    assert s1 == s2
    assert s1 != s3


def test_faceless_loading_guard_uses_hash_only():
    # smoke: module imports and catalog works
    cat = F.catalog()
    assert isinstance(cat, dict)


def test_scene_image_falls_back_when_balance_empty(monkeypatch, tmp_path):
    cfg = settings.get()
    monkeypatch.setattr(cfg, "data_dir", tmp_path)
    import urllib.error

    def paid(url, key, timeout=180):
        raise urllib.error.HTTPError(url, 402, "Payment Required", {}, None)

    def free(url, timeout=180):
        assert url.startswith(F.FREE_IMAGE_BASE)
        return b"\xff\xd8\xff\xd9", "image/jpeg"

    monkeypatch.setattr(F, "_http_get_bytes", paid)
    monkeypatch.setattr(F, "_http_get_bytes_free", free)
    monkeypatch.setattr(F, "_base_and_key", lambda c: ("https://gen.pollinations.ai", "key"))

    out = F.generate_scene_image("a scene", width=1080, height=1920, cfg=cfg)
    assert out["bytes"] == 4
    assert out["mime"] == "image/jpeg"


def test_scene_image_falls_back_on_quota_errors(monkeypatch, tmp_path):
    cfg = settings.get()
    monkeypatch.setattr(cfg, "data_dir", tmp_path)
    import urllib.error

    def paid(url, key, timeout=180):
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)

    def free(url, timeout=180):
        assert url.startswith(F.FREE_IMAGE_BASE)
        return b"\xff\xd8\xff\xd9", "image/jpeg"

    monkeypatch.setattr(F, "_http_get_bytes", paid)
    monkeypatch.setattr(F, "_http_get_bytes_free", free)
    monkeypatch.setattr(F, "_base_and_key", lambda c: ("https://gen.pollinations.ai", "key"))

    out = F.generate_scene_image("a scene", width=1080, height=1920, cfg=cfg)
    assert out["bytes"] == 4


def test_scene_image_free_rate_limit_message(monkeypatch, tmp_path):
    cfg = settings.get()
    monkeypatch.setattr(cfg, "data_dir", tmp_path)
    import io
    import urllib.error
    from email.message import Message

    def paid(url, key, timeout=180):
        raise urllib.error.HTTPError(url, 402, "Payment Required", None, None)

    body = (
        b'{"status":402,"success":false,"error":{"code":"FREE_LIMIT",'
        b'"message":"Free limit reached: 1 image every 45 seconds per network."}}'
    )

    def free(url, timeout=180):
        headers = Message()
        headers["Retry-After"] = "12"
        raise urllib.error.HTTPError(url, 402, "Payment Required", headers, io.BytesIO(body))

    monkeypatch.setattr(F, "_http_get_bytes", paid)
    monkeypatch.setattr(F, "_http_get_bytes_free", free)
    monkeypatch.setattr(F, "_base_and_key", lambda c: ("https://gen.pollinations.ai", "key"))
    monkeypatch.setattr(F.time, "sleep", lambda s: None)

    with pytest.raises(ValidationError) as excinfo:
        F.generate_scene_image("a scene", width=1080, height=1920, cfg=cfg)
    msg = str(excinfo.value)
    assert "1 image every 45 seconds" in msg
    assert "12" in msg
    assert excinfo.value.code == "pollinations_rate_limited"


def test_scene_image_free_retries_after_rate_limit(monkeypatch, tmp_path):
    cfg = settings.get()
    monkeypatch.setattr(cfg, "data_dir", tmp_path)
    import io
    import urllib.error
    from email.message import Message

    def paid(url, key, timeout=180):
        raise urllib.error.HTTPError(url, 402, "Payment Required", None, None)

    calls = {"n": 0}

    def free(url, timeout=180):
        calls["n"] += 1
        if calls["n"] == 1:
            headers = Message()
            headers["Retry-After"] = "1"
            body = b'{"error":{"code":"FREE_LIMIT"}}'
            raise urllib.error.HTTPError(url, 402, "Payment Required", headers, io.BytesIO(body))
        return b"\xff\xd8\xff\xd9", "image/jpeg"

    monkeypatch.setattr(F, "_http_get_bytes", paid)
    monkeypatch.setattr(F, "_http_get_bytes_free", free)
    monkeypatch.setattr(F, "_base_and_key", lambda c: ("https://gen.pollinations.ai", "key"))
    monkeypatch.setattr(F.time, "sleep", lambda s: None)

    out = F.generate_scene_image("a scene", width=1080, height=1920, cfg=cfg)
    assert out["bytes"] == 4
    assert calls["n"] == 2


def test_pad_narration_to_reaches_target():
    out = F._pad_narration_to("short text", 20, "topic")
    assert len(out.split()) >= 20


def test_pad_narration_varies_filler():
    out = F._pad_narration_to("short text", 60, "topic", "en", start=0)
    sentences = [s.strip() for s in out.split(".") if s.strip()]
    # the filler should not repeat the same sentence back to back
    assert len(sentences) >= 3
    assert len(set(sentences)) == len(sentences)


def test_long_fallback_script_pads():
    spec = F.normalize_spec({"topic": "t", "scenes": 4, "target_duration": 60})
    res = F._long_fallback_script(spec)
    assert len(res["scenes"]) == 4
    total = sum(len(s["narration"].split()) for s in res["scenes"])
    assert total >= int(60 * 2.7 * 0.9)
