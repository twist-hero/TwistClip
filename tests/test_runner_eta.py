from twistclip.pipeline.runner import format_stage_message


def test_eta_formatting_with_remaining():
    out = format_stage_message("Transcribing", 0.5, 10.0)
    assert "10s" in out
    assert "~10s left" in out


def test_eta_formatting_complete():
    out = format_stage_message("Done", 1.0, 5.0)
    assert "5s" in out
    assert "left" not in out


def test_eta_formatting_empty_message():
    out = format_stage_message("", 0.3, 3.0)
    assert "3s" in out