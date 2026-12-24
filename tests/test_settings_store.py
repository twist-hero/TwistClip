"""The saved keys file, the way the reference keeps it.

Rules under test: a saved value wins over the environment, a blank secret
never erases an old key, an invalid value saves nothing, and the browser only
ever sees a mask.
"""

from __future__ import annotations

import base64
import json
import os

import pytest

from twistclip import settings

FIELDS = ("groq_key", "or_key", "or_model", "stt_model")


@pytest.fixture(autouse=True)
def clean_store():
    for field in FIELDS:
        try:
            settings.clear_value(field)
        except settings.SettingsError:
            pass
    settings.refresh()
    yield
    for field in FIELDS:
        try:
            settings.clear_value(field)
        except settings.SettingsError:
            pass
    settings.refresh()


def test_saved_value_wins_over_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-from-env-000000")
    settings.refresh()
    assert settings.configured("or_key") == "sk-or-from-env-000000"

    assert settings.save_values({"or_key": "sk-or-saved-11111111"}) == {}
    assert settings.configured("or_key") == "sk-or-saved-11111111"
    settings.refresh()
    assert settings.get().llm_api_key == "sk-or-saved-11111111"


def test_the_file_holds_ciphertext_not_the_key(data_dir) -> None:
    settings.save_values({"groq_key": "gsk_test_key_123456"})
    path = data_dir / "settings.json"
    assert path.is_file()
    text = path.read_text(encoding="utf-8")
    assert "gsk_test_key_123456" not in text
    if os.name == "nt":
        assert json.loads(text)["groq_key"].startswith("dpapi:v1:")
    assert settings.saved("groq_key") == "gsk_test_key_123456"


def test_a_failed_encryption_does_not_write_the_key(data_dir, monkeypatch) -> None:
    settings.save_values({"groq_key": "gsk_before_12345678"})
    path = data_dir / "settings.json"
    before = path.read_text(encoding="utf-8")

    def boom(data: bytes, *, protect: bool) -> bytes:
        raise OSError("DPAPI is unavailable")

    monkeypatch.setattr(settings, "_dpapi", boom)
    with pytest.raises(settings.SettingsError) as info:
        settings.save_values({"or_key": "sk-or-v1-new-secret-1234"})

    assert "not saved" in str(info.value)
    text = path.read_text(encoding="utf-8")
    assert text == before
    assert "sk-or-v1-new-secret-1234" not in text
    assert settings.saved("or_key") == ""


def test_a_key_from_another_account_reads_as_not_set(data_dir, monkeypatch, caplog) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    # DPAPI ciphertext from a different Windows user cannot be unwrapped here.
    foreign = "dpapi:v1:" + base64.b64encode(b"this blob belongs to another user").decode("ascii")
    path = data_dir / "settings.json"
    path.write_text(json.dumps({"groq_key": foreign, "or_key": foreign}), encoding="utf-8")

    with caplog.at_level("WARNING", logger="twistclip.settings"):
        settings.refresh()
        cfg = settings.get()

    assert settings.saved("groq_key") == ""
    assert settings.configured("groq_key") == ""
    assert cfg.groq_api_key is None
    view = settings.public_values()
    assert view["groq_key"]["set"] is False
    assert view["groq_key"]["mask"] == ""
    assert settings.keys_ready() == {"speech": False, "model": False, "pictures": False}
    # The file is left alone, and the failure is reported in the log.
    assert path.read_text(encoding="utf-8").count("dpapi:v1:") == 2
    assert any("decrypt" in record.message.lower() for record in caplog.records)


def test_a_failed_migration_leaves_the_old_file_alone(data_dir, monkeypatch) -> None:
    path = data_dir / "settings.json"
    path.write_text(json.dumps({"groq_key": "gsk_plain_old_123456"}), encoding="utf-8")

    def boom(data: bytes, *, protect: bool) -> bytes:
        raise OSError("DPAPI is unavailable")

    monkeypatch.setattr(settings, "_dpapi", boom)
    settings.refresh()
    assert settings.saved("groq_key") == "gsk_plain_old_123456"
    assert path.read_text(encoding="utf-8") == json.dumps({"groq_key": "gsk_plain_old_123456"})


def test_a_plain_file_is_encrypted_on_load(data_dir) -> None:
    path = data_dir / "settings.json"
    path.write_text(json.dumps({"groq_key": "gsk_plain_old_123456"}), encoding="utf-8")
    settings.refresh()
    assert settings.saved("groq_key") == "gsk_plain_old_123456"
    if os.name == "nt":
        assert "gsk_plain_old_123456" not in path.read_text(encoding="utf-8")


def test_the_browser_only_sees_a_mask() -> None:
    settings.save_values({"or_key": "sk-or-v1-abcdefghijklmnop"})
    view = settings.public_values()
    assert view["or_key"]["set"] is True
    assert "abcdefghijklmnop" not in str(view)
    assert view["or_key"]["mask"].endswith("mnop")
    assert "sk-o" not in view["or_key"]["mask"]


def test_a_blank_secret_keeps_the_old_key() -> None:
    settings.save_values({"or_key": "sk-or-first-000000"})
    settings.save_values({"or_key": "   "})
    assert settings.configured("or_key") == "sk-or-first-000000"


def test_a_bad_key_saves_nothing() -> None:
    errors = settings.save_values(
        {"or_key": "not a key with spaces", "groq_key": "gsk_fine_12345678"}
    )
    assert "or_key" in errors
    assert settings.saved("or_key") == ""
    assert settings.saved("groq_key") == ""


def test_clear_removes_a_key() -> None:
    settings.save_values({"groq_key": "gsk_remove_me_1234"})
    settings.clear_value("groq_key")
    assert settings.saved("groq_key") == ""
    assert settings.keys_ready()["speech"] is False


@pytest.mark.skipif(os.name != "nt", reason="Windows file permissions")
def test_the_lock_names_the_user_and_not_the_computer(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("USERNAME", "SAME")
    monkeypatch.setenv("USERDOMAIN", "SAME")
    calls: list[list[str]] = []
    monkeypatch.setattr(settings.subprocess, "run", lambda args, **kw: calls.append(args))
    settings.lock_file(tmp_path / "file")
    assert calls[0][-1] == "SAME\\SAME:F"


@pytest.mark.skipif(os.name != "nt", reason="Windows file permissions")
def test_a_save_recovers_from_an_unreadable_temp_file(data_dir) -> None:
    stuck = data_dir / "settings.json.tmp"
    stuck.write_text("{}", encoding="utf-8")
    settings.subprocess.run(
        ["icacls", str(stuck), "/inheritance:r", "/grant:r", "*S-1-5-18:F"],
        capture_output=True,
        check=True,
    )
    assert settings.save_values({"groq_key": "gsk_after_stuck_1234"}) == {}
    settings.refresh()
    assert settings.saved("groq_key") == "gsk_after_stuck_1234"


def test_a_blank_model_means_automatic() -> None:
    settings.save_values({"or_model": ""})
    assert settings.configured("or_model") == ""
    settings.save_values({"or_model": "meta-llama/llama-3.3-70b-instruct:free"})
    assert settings.configured("or_model").endswith(":free")
