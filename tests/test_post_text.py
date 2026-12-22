"""The description and hashtags written for a clip."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from tests.test_caption_editor import editor_clip  # noqa: F401 - fixture
from twistclip.domain.errors import ProviderUnavailable, ValidationError
from twistclip.domain.models import ClipPost
from twistclip.llm import gateway
from twistclip.llm.posttext import clean_hashtags, write_post
from twistclip.store import repo


class FakeGateway:
    answer: object = {"description": "Watch this. #spam", "hashtags": ["#Money Tips", "money", "Money", "2026"]}

    def __init__(self):
        self.calls = []

    def complete_json(self, **kwargs):
        self.calls.append(kwargs)
        return self.answer


TALK = "Most people get this completely wrong about saving money."


def test_the_answer_is_cleaned():
    post = write_post(FakeGateway(), title="t", transcript=TALK)
    assert post == ClipPost(description="Watch this.", hashtags=["MoneyTips", "money"])


@pytest.mark.parametrize(
    "value, expected",
    [("#one, #two three", ["one", "two", "three"]), (["#été", "日本", "a-b"], ["été", "日本", "ab"]), (None, []), ([None, "", "#"], []), ([f"t{i}" for i in range(30)], [f"t{i}" for i in range(10)])],
)
def test_hashtags(value, expected):
    assert clean_hashtags(value) == expected


@pytest.mark.parametrize("answer", [[], "text", {}, {"description": "Only text"}, {"description": 5, "hashtags": ["a"]}])
def test_an_unusable_answer_is_an_error_not_empty_text(answer):
    fake = FakeGateway()
    fake.answer = answer
    with pytest.raises(ProviderUnavailable):
        write_post(fake, title="t", transcript=TALK)


def test_writing_again_skips_the_saved_answer():
    fake = FakeGateway()
    write_post(fake, title="t", transcript=TALK)
    write_post(fake, title="t", transcript=TALK, fresh=True)
    assert [c["cache"] for c in fake.calls] == [True, False]


def test_a_clip_without_speech_is_refused():
    with pytest.raises(ValidationError):
        write_post(FakeGateway(), title="t", transcript="")


def test_api_writes_edits_and_survives_reanalysis(editor_clip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gateway, "Gateway", FakeGateway)
    clip_id = editor_clip[1].id
    url = f"/api/v1/clips/{clip_id}"
    with TestClient(app, headers={"x-twistclip": "1"}) as client:
        assert client.get(url).json()["post"] is None
        written = client.post(f"{url}/post", json={}).json()
        assert client.get(url).json()["post"] == written == {"description": "Watch this.", "hashtags": ["MoneyTips", "money"]}

        edited = client.put(f"{url}/post", json={"description": " Mine ", "hashtags": "#a #b"}).json()
        assert edited == {"description": "Mine", "hashtags": ["a", "b"]}

        clip = repo.get_clip(clip_id)
        repo.replace_clips(clip.project_id, [clip])
        assert repo.get_clip(clip_id).post == ClipPost(**edited)

        client.put(f"{url}/post", json={"description": "", "hashtags": []})
        assert client.get(url).json()["post"] is None
