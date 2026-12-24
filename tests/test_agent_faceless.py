"""An AI agent writes the story of a faceless video and hands it over."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings
from twistclip.domain.errors import ValidationError
from twistclip.mcp import bridge
from twistclip.pipeline import faceless as F


def story(count: int = 3, words: int = 20) -> dict:
    return {
        "title": "Why cats land on their feet",
        "scenes": [
            {"narration": " ".join([f"word{i}"] * words), "image_prompt": f"A quiet rooftop number {i} at night", "action": "point"}
            for i in range(count)
        ],
    }


def no_network(*_args, **_kwargs):
    raise AssertionError("the story was already written")


def test_the_story_is_used_word_for_word(monkeypatch):
    monkeypatch.setattr(F, "_http_post_json", no_network)
    monkeypatch.setattr("twistclip.llm.gateway.Gateway.complete", no_network)
    spec = F.normalize_spec({"topic": "cats", "scenes": 6, "script": story(4)})
    assert spec["scenes"] == 4
    script = F.generate_script(spec, settings.get())
    assert script["source"] == "own"
    assert [s["narration"] for s in script["scenes"]] == [s["narration"] for s in story(4)["scenes"]]
    assert script["scenes"][0]["act"] == "point"
    # The saved plan is read again when the job starts.
    assert F.normalize_spec(spec) == spec


@pytest.mark.parametrize(("words", "seconds"), [(20, 30), (55, 60), (75, 120)])
def test_the_length_follows_the_story(words, seconds):
    script = story(4)
    for scene in script["scenes"]:
        scene["narration"] = " ".join(["cat"] * words)
    assert F.normalize_spec({"topic": "cats", "script": script})["target_duration"] == seconds
    assert F.normalize_spec({"topic": "cats", "script": script, "target_duration": 30})["target_duration"] == 30


@pytest.mark.parametrize("change", [
    lambda s: s["scenes"].pop(),
    lambda s: s["scenes"].extend(story(4)["scenes"]),
    lambda s: s["scenes"][1].update(narration=""),
    lambda s: s["scenes"][1].pop("image_prompt"),
    lambda s: s["scenes"][2].update(narration="x" * 401),
    lambda s: s["scenes"].__setitem__(0, "words"),
    lambda s: s.update(scenes="words"),
])
def test_a_wrong_story_is_refused_and_not_cut(change):
    script = story(3)
    change(script)
    with pytest.raises(ValidationError):
        F.normalize_spec({"topic": "cats", "script": script})


def test_two_stories_on_one_topic_are_two_videos():
    plain = F.normalize_spec({"topic": "cats", "scenes": 3})
    assert "script" not in plain
    first = F.normalize_spec({"topic": "cats", "script": story(3, 20)})
    second = F.normalize_spec({"topic": "cats", "script": story(3, 21)})
    assert len({F.spec_signature(s) for s in (plain, first, second)}) == 3


@pytest.fixture()
def through_app(monkeypatch):
    """The agent's tools, talking to the real app, with nothing being rendered."""
    client = TestClient(app, base_url="http://127.0.0.1:8080", headers={"x-twistclip": "1"})
    monkeypatch.setattr(settings.get(), "pollinations_api_key", "test-key")

    def api(method, path, body=None):
        reply = client.request(method, "/api/v1" + path, json=body)
        if reply.status_code >= 400:
            raise RuntimeError(reply.json().get("message"))
        return reply.json()

    monkeypatch.setattr(bridge, "api", api)
    return client


def test_options_tell_the_agent_how_to_write(through_app):
    options = bridge.handle_tool("faceless_options")
    looks = {look["id"]: look for look in options["looks"]}
    assert "action" in looks["comic-stickman"]["rules"]
    assert "no text" in looks["cinematic"]["rules"]
    assert "custom" not in {s["id"] for s in options["soundtracks"]}


def test_an_agent_can_never_post(monkeypatch):
    sent = {}

    def api(method, path, body=None):
        sent.update(body["spec"])
        return {"video": {"id": "f1", "status": "queued"}}

    monkeypatch.setattr(bridge, "api", api)
    asked = {"topic": "cats", "title": "Cats", "scenes": story()["scenes"]}
    posting = {"schedule_mode": "now", "schedule_at": 1, "integration_ids": ["tiktok"]}
    for field, value in posting.items():
        with pytest.raises(ValueError, match=field):
            bridge.handle_tool("create_faceless_video", {**asked, field: value})
    assert not sent

    bridge.handle_tool("create_faceless_video", asked)
    assert not set(posting) & set(sent)
    assert F.normalize_spec(sent)["schedule_mode"] == "draft"
    assert sent["name"] == "Cats" and len(sent["script"]["scenes"]) == 3


def test_a_story_under_the_wrong_name_is_refused(monkeypatch):
    """Dropping it would make, and charge for, a different video."""
    monkeypatch.setattr(bridge, "api", lambda *a, **k: pytest.fail("nothing may start"))
    with pytest.raises(ValueError, match="no script.*scenes"):
        bridge.handle_tool("create_faceless_video", {"topic": "cats", "script": story()})


def test_an_empty_story_is_an_error_not_another_writer(through_app):
    with pytest.raises(RuntimeError, match="between 3 and 6"):
        bridge.handle_tool("create_faceless_video", {"topic": "cats", "scenes": [{}]})
    with pytest.raises(RuntimeError, match="between 3 and 6"):
        bridge.handle_tool("create_faceless_video", {"topic": "cats", "scenes": []})
