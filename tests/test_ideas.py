"""Topics for faceless videos: the ready list, and the ones the AI writes."""

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip.domain.errors import ProviderUnavailable, ValidationError
from twistclip.domain.models import FacelessVideo
from twistclip.llm import gateway
from twistclip.pipeline import ideas
from twistclip.store import repo

SIX = [f"A strange thing about number {n}" for n in range(6)]


class FakeGateway:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def complete_json(self, **kwargs):
        self.calls.append(kwargs)
        return self.answer


def test_the_ready_list_has_enough_of_every_kind_and_no_repeats():
    everything = [text for kind in ideas.KINDS for text in kind["ideas"]]
    assert len(everything) == len({t.casefold() for t in everything}) == 80
    assert all(len(kind["ideas"]) > ideas.HOW_MANY for kind in ideas.KINDS)
    assert max(map(len, everything)) <= 70


def test_the_answer_is_cleaned():
    fake = FakeGateway({"topics": ['1. "The first one"', "- The second one", "the FIRST one", "Seen before", 5, "x", "The third  one", "3 ways to win"]})
    assert ideas.write_ideas(fake, avoid=["Seen before"]) == ["The first one", "The second one", "The third one", "3 ways to win"]


def test_the_question_has_the_kind_language_and_what_to_leave_out():
    fake = FakeGateway({"topics": SIX})
    assert ideas.write_ideas(fake, kind="money", about="my bakery", language="Spanish", avoid=["Old one"]) == SIX
    asked = fake.calls[0]["user"]
    assert all(part in asked for part in ("Money", "my bakery", "Spanish", "- Old one"))
    assert fake.calls[0]["cache"] is False


@pytest.mark.parametrize("answer", [None, "text", [], {}, {"topics": "one"}, {"topics": ["Only one topic"]}])
def test_an_unusable_answer_is_an_error(answer):
    with pytest.raises(ProviderUnavailable):
        ideas.write_ideas(FakeGateway(answer))


def test_an_unknown_kind_is_refused():
    with pytest.raises(ValidationError):
        ideas.write_ideas(FakeGateway({"topics": SIX}), kind="nope")


def test_the_page_gets_the_list_and_new_ideas(monkeypatch, workspace):
    fake = FakeGateway({"topics": SIX})
    monkeypatch.setattr(gateway, "Gateway", lambda: fake)
    with TestClient(app, headers={"x-twistclip": "1"}) as client:
        assert [k["id"] for k in client.get("/api/v1/faceless/catalog").json()["idea_kinds"]] == [k["id"] for k in ideas.KINDS]
        video = repo.insert_faceless_video(FacelessVideo(workspace_id=app.state.workspace_id, spec={"topic": "Already made"}))
        try:
            reply = client.post("/api/v1/faceless/ideas", json={"kind": "history", "about": "ships", "language": "fr", "avoid": ["On the screen", 7]})
        finally:
            repo.delete_faceless_video(app.state.workspace_id, video.id)
        assert reply.json() == {"kind": "history", "items": SIX}
        asked = fake.calls[0]["user"]
        assert all(part in asked for part in ("French", "ships", "- On the screen", "- Already made"))
        assert client.post("/api/v1/faceless/ideas", json={"kind": "nope"}).json()["code"] == "idea_kind"
        assert client.post("/api/v1/faceless/ideas").status_code == 200
