"""The list of AI models: what is tried, in which order, and what happens when one fails.

No test here reaches the internet. ``net`` stands in for every service.
"""

from __future__ import annotations

import io
import json
import urllib.error

import pytest
from fastapi.testclient import TestClient

from twistclip import settings
from twistclip.domain.errors import ProviderUnavailable, ValidationError
from twistclip.llm import gateway, services
from twistclip.store import db

CLAUDE = "claude:claude-opus-5-6"
GEMMA = "openrouter:google/gemma-4-31b-it:free"
FIELDS = [s.key for s in services.SERVICES] + ["models", "or_model"]


class Net:
    """Answers by model name. A number is an HTTP error, a string is the text."""

    def __init__(self) -> None:
        self.says: dict[str, object] = {}
        self.models: dict[str, object] = {}
        self.sent: list[tuple[str, dict, dict]] = []

    def __call__(self, request, timeout=None):  # noqa: ANN001
        url = request.full_url
        head = {k.lower(): v for k, v in request.header_items()}
        if url.endswith("/models"):
            found = next((v for k, v in self.models.items() if url.startswith(k)), [])
            if isinstance(found, int):
                raise self.error(url, found, "bad key")
            return io.BytesIO(json.dumps({"data": found}).encode())
        body = json.loads(request.data)
        self.sent.append((url, head, body))
        answer = self.says.get(body["model"], 500)
        if isinstance(answer, tuple):
            raise self.error(url, *answer)
        if isinstance(answer, int):
            raise self.error(url, answer, "no")
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": answer}}]}).encode())

    @staticmethod
    def error(url: str, code: int, text: str) -> urllib.error.HTTPError:
        return urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(json.dumps({"error": {"message": text}}).encode()))

    @property
    def asked(self) -> list[str]:
        return [body["model"] for _url, _head, body in self.sent]


@pytest.fixture(autouse=True)
def net(data_dir, monkeypatch: pytest.MonkeyPatch):
    for name in ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    def wipe() -> None:
        # One write for all of them: each write locks the file, which is slow on Windows.
        settings._write_saved({k: v for k, v in settings._saved_all().items() if k not in FIELDS})
        settings.refresh()
        services._last.clear()
        gateway._FREE_CACHE.update(at=0.0, ids=[])

    wipe()
    db.migrate()
    fake = Net()
    monkeypatch.setattr("urllib.request.urlopen", fake)
    monkeypatch.setattr(gateway.time, "sleep", lambda _s: None)
    yield fake
    wipe()


def keys(**values: str) -> None:
    assert settings.save_values(values) == {}
    settings.refresh()


def ask(**kwargs):  # noqa: ANN003, ANN201
    gw = gateway.Gateway()
    return gw, gw.complete(system="s", user="u", cache=False, **kwargs)


def test_nothing_is_ready_without_a_key() -> None:
    assert gateway.Gateway().available is False
    assert settings.keys_ready()["model"] is False
    with pytest.raises(ProviderUnavailable) as info:
        ask()
    assert info.value.code == "llm_not_configured"


def test_an_openrouter_key_alone_still_uses_the_free_models(net) -> None:
    keys(or_key="sk-or-test-000000")
    net.says["google/gemma-4-31b-it:free"] = "hello"
    gw, text = ask()
    assert text == "hello" and gw.last_model == "google/gemma-4-31b-it:free"


def test_an_old_model_name_stays_first_and_free_ones_follow(net) -> None:
    keys(or_key="sk-or-test-000000", or_model="some/model")
    assert services.entries()[0] == "openrouter:some/model"
    net.says["google/gemma-4-31b-it:free"] = "spare"
    assert ask()[1] == "spare"
    assert net.asked[:2] == ["some/model", "google/gemma-4-31b-it:free"]


def test_the_first_model_that_answers_wins(net) -> None:
    keys(or_key="sk-or-test-000000", claude_key="sk-ant-test-000000")
    services.save_entries([CLAUDE, GEMMA])
    net.says.update({"claude-opus-5-6": "from claude", "google/gemma-4-31b-it:free": "from gemma"})
    assert ask()[1] == "from claude"
    assert net.asked == ["claude-opus-5-6"]


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (429, "Busy"),
        (500, "error (500)"),
        (404, "does not have this model"),
        (401, "refused the key"),
        ((400, "Your credit balance is too low"), "no credit left"),
        ("", "answered with nothing"),
    ],
)
def test_a_failing_model_passes_the_work_on(net, answer, says) -> None:
    keys(or_key="sk-or-test-000000", claude_key="sk-ant-test-000000")
    services.save_entries([CLAUDE, GEMMA])
    net.says.update({"claude-opus-5-6": answer, "google/gemma-4-31b-it:free": "spare"})
    assert ask()[1] == "spare"
    assert says in services.last(CLAUDE)["text"]
    assert services.last(GEMMA)["ok"] is True


def test_a_refused_key_is_not_tried_again_for_the_same_service(net) -> None:
    keys(or_key="sk-or-test-000000", claude_key="sk-ant-test-000000")
    services.save_entries([CLAUDE, "claude:claude-sonnet-5-6", GEMMA])
    net.says.update({"claude-opus-5-6": 401, "google/gemma-4-31b-it:free": "spare"})
    ask()
    assert net.asked == ["claude-opus-5-6", "google/gemma-4-31b-it:free"]


def test_models_without_a_key_are_skipped(net) -> None:
    keys(or_key="sk-or-test-000000")
    services.save_entries([CLAUDE, GEMMA])
    net.says["google/gemma-4-31b-it:free"] = "spare"
    ask()
    assert net.asked == ["google/gemma-4-31b-it:free"]


def test_each_key_goes_only_to_its_own_service(net) -> None:
    keys(or_key="sk-or-test-000000", claude_key="sk-ant-test-000000", gemini_key="AIza-test-000000")
    services.save_entries([CLAUDE, "gemini:gemini-helium", GEMMA])
    with pytest.raises(ProviderUnavailable):
        ask()
    sent = {url: head["authorization"] for url, head, _body in net.sent}
    assert sent == {
        "https://api.anthropic.com/v1/chat/completions": "Bearer sk-ant-test-000000",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions": "Bearer AIza-test-000000",
        "https://openrouter.ai/api/v1/chat/completions": "Bearer sk-or-test-000000",
    }


def test_claude_gets_no_temperature_and_room_to_think(net) -> None:
    keys(or_key="sk-or-test-000000", claude_key="sk-ant-test-000000")
    net.says.update({"claude-opus-5-6": "a", "anthropic/claude-opus-5.6": "b", "google/gemma-4-31b-it:free": "c"})
    for entry in (CLAUDE, "openrouter:anthropic/claude-opus-5.6", GEMMA):
        ask(model=entry, max_tokens=100)
    first, second, third = (body for _url, _head, body in net.sent)
    assert "temperature" not in first and "temperature" not in second and "temperature" in third
    assert first["max_tokens"] > 4000 and second["max_tokens"] > 4000 and third["max_tokens"] == 100


def test_the_automatic_entry_tries_free_models_that_are_up(net) -> None:
    keys(or_key="sk-or-test-000000")
    free = {"prompt": "0", "completion": "0"}
    net.models["https://openrouter.ai"] = [
        {"id": "new/chat:free", "pricing": free}, {"id": "costly/chat", "pricing": {"prompt": "0.1", "completion": "1"}}]
    services.save_entries([services.AUTO])
    net.says["new/chat:free"] = "found"
    assert ask()[1] == "found"
    assert net.asked == ["new/chat:free"]


def test_changing_the_list_does_not_reuse_the_old_answer(net) -> None:
    keys(or_key="sk-or-test-000000", claude_key="sk-ant-test-000000")
    net.says.update({"claude-opus-5-6": "from claude", "google/gemma-4-31b-it:free": "from gemma"})
    services.save_entries([GEMMA])
    assert gateway.Gateway().complete(system="same", user="same") == "from gemma"
    services.save_entries([CLAUDE, GEMMA])
    assert gateway.Gateway().complete(system="same", user="same") == "from claude"


@pytest.mark.parametrize("bad", ["", "claude", "nobody:model", "claude:two words", "claude:", "claude:<b>"])
def test_a_bad_name_is_refused(bad) -> None:
    with pytest.raises(ValidationError):
        services.save_entries([bad])


def test_a_broken_saved_list_falls_back_to_the_automatic_one() -> None:
    settings.save_values({"models": "not json"})
    assert services.saved_entries() == []
    assert services.entries()[-1] == services.AUTO


def test_only_models_that_write_are_offered_best_first(net) -> None:
    net.models["https://api.anthropic.com"] = [{"id": "claude-haiku-5-5"}, {"id": "claude-opus-5-6"}]
    net.models["https://generativelanguage"] = [{"id": "models/gemini-embedding-2"}, {"id": "models/gemini-helium"}]
    assert services.list_models(services.BY_ID["claude"], "k")[0] == "claude-opus-5-6"
    assert services.list_models(services.BY_ID["gemini"], "k") == ["gemini-helium"]


# --------------------------------------------------------------------------- #
# the page
# --------------------------------------------------------------------------- #


@pytest.fixture
def client() -> TestClient:
    from apps.api.main import app

    return TestClient(app, base_url="http://127.0.0.1:8080", headers={"x-twistclip": "1"})


def test_the_page_never_sees_a_key(client) -> None:
    keys(claude_key="sk-ant-secret-abcdefgh")
    got = client.get("/api/v1/settings/models")
    assert got.status_code == 200 and "sk-ant-secret" not in got.text
    claude = next(s for s in got.json()["services"] if s["id"] == "claude")
    assert claude["set"] is True and claude["mask"].endswith("efgh")


def test_a_model_is_added_to_the_top_only_if_it_works(client, net) -> None:
    keys(or_key="sk-or-test-000000", claude_key="sk-ant-test-000000")
    before = [i["id"] for i in client.get("/api/v1/settings/models").json()["items"]]
    net.says["claude-opus-5-6"] = 404
    bad = client.post("/api/v1/settings/models/test", json={"id": CLAUDE, "add": True}).json()
    assert bad["ok"] is False and [i["id"] for i in bad["items"]] == before
    net.says["claude-opus-5-6"] = "ok"
    good = client.post("/api/v1/settings/models/test", json={"id": CLAUDE, "add": True}).json()
    assert good["ok"] is True and [i["id"] for i in good["items"]] == [CLAUDE, *before]
    assert good["items"][0]["paid"] is True and good["own"] is True


def test_the_order_is_saved_and_can_go_back(client) -> None:
    got = client.put("/api/v1/settings/models", json={"items": [GEMMA, CLAUDE]}).json()
    assert [i["id"] for i in got["items"]] == [GEMMA, CLAUDE]
    back = client.put("/api/v1/settings/models", json={"items": []}).json()
    assert back["own"] is False and back["items"][-1]["auto"] is True


def test_a_new_key_is_checked_and_can_be_removed(client, net) -> None:
    net.models["https://api.mistral.ai"] = [{"id": "mistral-embed"}, {"id": "mistral-medium-latest"}]
    got = client.post("/api/v1/settings/keys/test", json={"name": "mistral", "key": "good-key-000"}).json()
    assert got["ok"] is True and got["models"] == ["mistral-medium-latest"]
    net.models["https://api.mistral.ai"] = 401
    got = client.post("/api/v1/settings/keys/test", json={"name": "mistral", "key": "bad-key-0000"}).json()
    assert got["ok"] is False and "rejected" in got["detail"]
    keys(mistral_key="good-key-000")
    assert client.post("/api/v1/settings/keys/clear", json={"name": "mistral"}).status_code == 200
    assert settings.saved("mistral_key") == ""


def test_the_phone_cannot_reach_the_list() -> None:
    from apps.api import phone

    for method, path in (("GET", ""), ("PUT", ""), ("POST", "/test"), ("GET", "/names")):
        lists = [value for name, value in vars(phone).items() if name.endswith("RULES")]
        assert lists and not any(phone._listed(rules, method, f"/api/v1/settings/models{path}") for rules in lists)


def test_your_own_list_writes_the_faceless_story(net) -> None:
    from twistclip.pipeline import faceless

    spec = faceless.normalize_spec({"topic": "how bees talk"})
    line = " ".join(["bees"] * 60)
    story = {"title": "Bees", "scenes": [{"narration": line, "image_prompt": "a bee"}] * int(spec["scenes"])}
    keys(claude_key="sk-ant-test-000000")
    services.save_entries([CLAUDE])
    net.says["claude-opus-5-6"] = json.dumps(story)
    assert faceless.generate_script(spec, settings.get())["title"] == "Bees"
    assert net.asked == ["claude-opus-5-6"]
