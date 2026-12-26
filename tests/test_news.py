"""The version in Settings, and the message after an update."""

import json
import os
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from apps.api import news
from apps.api.main import app
from twistclip import settings
from twistclip.domain.models import Project, ProjectOptions
from twistclip.store import repo

OLD, NEW = "a" * 40, "b" * 40
UPDATES = [
    {"version": "1.2", "date": "2027-01-02", "title": "Third", "points": ["c"]},
    {"version": "1.1", "date": "2027-01-01", "title": "Second", "points": ["b"]},
    {"version": "1.0", "date": "2026-12-26", "title": "First", "points": ["a"]},
]


@pytest.fixture
def code(tmp_path, monkeypatch):
    """A copy of TwistClip that was installed from GitHub."""
    monkeypatch.setattr(news, "ROOT", tmp_path)
    monkeypatch.setattr(news, "read", lambda: UPDATES)
    (tmp_path / ".twistclip-version").write_text(NEW + "\n", encoding="ascii")
    seen = settings.get().data_dir / "news-seen.json"
    seen.unlink(missing_ok=True)
    yield tmp_path
    seen.unlink(missing_ok=True)


@pytest.fixture
def pc(code):
    with TestClient(app, headers={"x-twistclip": "1"}) as client:
        yield client


@pytest.fixture
def used(clean_workspace):
    """Somebody who already has a project."""
    repo.insert_project(Project(workspace_id=clean_workspace, title="Mine", options=ProjectOptions()))


def _seen(**doc):
    (settings.get().data_dir / "news-seen.json").write_text(json.dumps(doc), encoding="utf-8")


def _news(pc):
    reply = pc.get("/api/v1/news")
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_the_list_in_the_app_is_in_order_and_complete():
    updates = news.read()
    versions = [tuple(map(int, u["version"].split("."))) for u in updates]
    assert versions == sorted(set(versions), reverse=True)
    dates = [date.fromisoformat(u["date"]) for u in updates]
    assert dates == sorted(dates, reverse=True)
    for update in updates:
        assert update["title"] and update["points"] and all(update["points"])


def test_shows_version_build_and_install_date(pc, code):
    os.utime(code / ".twistclip-version", (1_800_000_000, 1_800_000_000))
    doc = _news(pc)
    assert (doc["version"], doc["build"], doc["installed_at"]) == ("1.2", NEW[:7], 1_800_000_000_000)
    assert [u["version"] for u in doc["updates"]] == ["1.2", "1.1", "1.0"]
    assert pc.get("/api/v1/health").json()["engine"]["version"] == "1.2"


def test_tells_about_everything_since_the_last_version_until_it_is_closed(pc):
    _seen(build=OLD, version="1.0")
    assert [u["version"] for u in _news(pc)["fresh"]] == ["1.2", "1.1"]
    assert _news(pc)["updated"] is True, "it stays until it is closed"
    assert pc.post("/api/v1/news/seen").json()["updated"] is False
    assert _news(pc)["updated"] is False


def test_an_update_without_news_still_says_so(pc):
    _seen(build=OLD, version="1.2")
    doc = _news(pc)
    assert doc["updated"] is True and doc["fresh"] == []


def test_people_who_had_twistclip_before_this_message_hear_about_the_newest(pc, used):
    doc = _news(pc)
    assert doc["updated"] is True and [u["version"] for u in doc["fresh"]] == ["1.2"]


def test_a_new_person_is_not_told_about_an_update(pc, monkeypatch):
    monkeypatch.setattr(news, "used_before", lambda: False)
    assert _news(pc)["updated"] is False
    # It stays quiet once the first project is there.
    monkeypatch.setattr(news, "used_before", lambda: True)
    assert _news(pc)["updated"] is False


@pytest.mark.parametrize("text", ["", "not json", "[]", '{"build": 5}'])
def test_a_damaged_note_does_not_break_the_page(pc, text):
    (settings.get().data_dir / "news-seen.json").write_text(text, encoding="utf-8")
    assert _news(pc)["version"] == "1.2"


def test_a_developers_folder_never_says_it_was_updated(pc, code, used):
    (code / ".git").mkdir()
    doc = _news(pc)
    assert (doc["build"], doc["installed_at"], doc["updated"]) == ("", None, False)


def test_a_paired_phone_does_not_get_the_message():
    from apps.api import phone

    assert not any(pattern.fullmatch("/api/v1/news") for _, pattern in phone.JSON_RULES)


def test_the_page_has_an_updates_tab():
    static = news.HERE / "static"
    assert '["updates", "Updates"]' in (static / "settings-view.js").read_text(encoding="utf-8")
    assert re.search(r"createNews\(", (static / "app.js").read_text(encoding="utf-8"))
