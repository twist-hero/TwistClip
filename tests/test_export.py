from twistclip.pipeline.export import to_edl, to_json, to_srt, write_exports


def _clip():
    class C:
        idx = 1
        title = "Hello"
        start_ms = 1_000
        end_ms = 4_000
        duration_ms = 3_000
        score = 80.0
        hook = 70.0
        flow = 60.0
        value = 50.0
        trend = 40.0
        rationale = "r"
    return C()


def test_to_json():
    out = to_json([_clip()], source_name="src")
    assert '"clips"' in out
    assert "Hello" in out


def test_to_srt():
    out = to_srt([_clip()])
    assert "00:00:01,000 --> 00:00:04,000" in out


def test_to_edl_timecode():
    out = to_edl([_clip()])
    assert "00:00:01:00" in out or "00:00:01:0" in out
    assert "CMX" not in out


def test_write_exports(tmp_path):
    paths = write_exports([_clip()], tmp_path / "out")
    assert set(paths) == {"json", "srt", "edl"}
    for p in paths.values():
        assert p.is_file()