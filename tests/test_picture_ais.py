"""The AIs that draw pictures: which may draw, in which order, and what happens when one fails.

No test here reaches the internet. ``net`` stands in for every service.
"""

from __future__ import annotations

import base64
import io
import json
import os
import urllib.error
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings
from twistclip.domain.errors import ValidationError
from twistclip.llm import pictures
from twistclip.pipeline import faceless as F

JPEG = b"\xff\xd8\xff\xe0 a picture"
B64 = base64.b64encode(JPEG).decode()
ACCOUNT = "0123456789abcdef0123456789ABCDEF"
KEYS = {
    "cloudflare": {"cloudflare_key": "cf-key-123456", "cloudflare_account": ACCOUNT},
    "pollinations": {"pollinations_key": "sk_poll_123456"},
    "huggingface": {"hf_key": "hf_key_123456"},
    "openrouter": {"or_key": "sk-or-key-123456"},
    "gemini": {"gemini_key": "AIza-key-123456"},
    "openai": {"openai_key": "sk-openai-123456"},
    "nvidia": {"nvidia_key": "nvapi-key-123456"},
}
HOSTS = {
    "cloudflare": "https://api.cloudflare.com/", "pollinations": "https://gen.pollinations.ai/", "huggingface": "https://router.huggingface.co/",
    "openrouter": "https://openrouter.ai/", "gemini": "https://generativelanguage.googleapis.com/", "openai": "https://api.openai.com/",
    "nvidia": "https://ai.api.nvidia.com/", "spare": "https://image.pollinations.ai/", "store": "https://files.example.com/",
}
GOOD = {
    "cloudflare": {"result": {"image": B64}, "success": True},
    "huggingface": {"images": [{"url": f"data:image/jpeg;base64,{B64}"}]},
    "openrouter": {"data": [{"b64_json": B64, "media_type": "image/jpeg"}]},
    "gemini": {"steps": [{"type": "thought"}, {"type": "model_output", "content": [{"type": "text", "text": "Here"}, {"type": "image", "data": B64}]}]},
    "openai": {"data": [{"b64_json": B64}]},
    "nvidia": {"artifacts": [{"base64": B64, "finishReason": "SUCCESS", "seed": 1}]},
}


class Reply(io.BytesIO):
    headers = {"Content-Type": "image/jpeg"}


class Net:
    """Answers by service. A pair is an HTTP error with its words, anything else is the answer."""

    def __init__(self) -> None:
        self.says: dict[str, object] = {**GOOD, "pollinations": JPEG, "spare": JPEG}
        self.sent: list[tuple[str, object]] = []

    def __call__(self, request, timeout=None):  # noqa: ANN001
        who = next(name for name, host in HOSTS.items() if request.full_url.startswith(host))
        self.sent.append((who, request))
        answer = self.says[who]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, tuple):
            code, doc = answer
            raise urllib.error.HTTPError(request.full_url, code, "x", {}, io.BytesIO(json.dumps(doc).encode()))
        return Reply(answer if isinstance(answer, bytes) else json.dumps(answer).encode())

    @property
    def asked(self) -> list[str]:
        return [who for who, _ in self.sent]


@pytest.fixture(autouse=True)
def net(data_dir, monkeypatch: pytest.MonkeyPatch):
    for name in ("OPENROUTER_API_KEY", "POLLINATIONS_API_KEY", "TWISTCLIP_LLM_KEY"):
        monkeypatch.delenv(name, raising=False)
    fields = {f for v in KEYS.values() for f in v} | {"pictures", "models"}

    def wipe() -> None:
        settings._write_saved({k: v for k, v in settings._saved_all().items() if k not in fields})
        settings.refresh()
        pictures._last.clear()
        pictures._resting.clear()

    wipe()
    fake = Net()
    monkeypatch.setattr("urllib.request.urlopen", fake)
    fake.waits = []
    monkeypatch.setattr(F.time, "sleep", fake.waits.append)
    yield fake
    wipe()


@pytest.fixture()
def client():
    with TestClient(app, base_url="http://127.0.0.1:8080", headers={"x-twistclip": "1"}) as found:
        yield found


def give(*names: str) -> None:
    assert settings.save_values({k: v for n in names for k, v in KEYS[n].items()}) == {}
    settings.refresh()


def turn_on(*names: str) -> None:
    give(*names)
    pictures.save_order(list(names))


def order() -> list[str]:
    return [p.id for p in pictures.ready()]


def draw(**kwargs):  # noqa: ANN003, ANN201
    return F.draw_picture("a red fox", width=1080, height=1920, cfg=settings.get(), **kwargs)


# ---- which ones may draw


def test_a_key_given_for_writing_never_spends_money_on_pictures(net: Net) -> None:
    give("gemini", "openrouter", "nvidia", "openai", "huggingface")
    assert order() == []
    assert settings.keys_ready()["pictures"] is False
    with pytest.raises(ValidationError) as wrong:
        draw()
    assert wrong.value.code == "no_picture_key"
    assert net.sent == []


def test_the_free_ones_draw_as_soon_as_they_have_a_key() -> None:
    give("cloudflare")
    assert order() == ["cloudflare"]
    give("pollinations")
    assert order() == ["pollinations", "cloudflare"]


def test_cloudflare_needs_its_account_too() -> None:
    assert settings.save_values({"cloudflare_key": "cf-key-123456"}) == {}
    settings.refresh()
    assert order() == []


def test_cloudflare_draws_when_the_pollinations_credit_is_used_up(net: Net) -> None:
    give("pollinations", "cloudflare")
    assert draw()[2] == "Pollinations"
    net.says["pollinations"] = (402, {"error": "no pollen"})
    assert draw()[2] == "Cloudflare"
    assert "spare" not in net.asked


def test_the_order_is_the_persons_own() -> None:
    turn_on("gemini", "pollinations", "openai")
    assert order() == ["gemini", "pollinations", "openai"]
    pictures.save_order(["openai", "gemini"])
    assert order() == ["openai", "gemini"]
    # Turned off stays off, and one that gets its key later takes its own place, not the first.
    give("cloudflare")
    assert order() == ["openai", "cloudflare", "gemini"]


def test_pollinations_comes_first_when_its_key_is_added_last() -> None:
    turn_on("gemini", "openai")
    give("pollinations")
    assert order() == ["pollinations", "gemini", "openai"]


def test_a_service_without_a_key_cannot_be_turned_on() -> None:
    for wrong in (["gemini"], ["nobody"]):
        with pytest.raises(ValidationError):
            pictures.save_order(wrong)


# ---- what each one is asked


@pytest.mark.parametrize("name", list(KEYS))
def test_each_service_draws(net: Net, name: str) -> None:
    turn_on(name)
    assert draw() == (JPEG, "image/jpeg", pictures.BY_ID[name].name)
    assert net.asked == [name]
    request = net.sent[0][1]
    head = {k.lower(): v for k, v in request.header_items()}
    key = next(iter(KEYS[name].values()))
    assert head.get("x-goog-api-key") == key if name == "gemini" else head["authorization"] == f"Bearer {key}"
    assert key not in request.full_url
    sent = request.data.decode() if request.data else request.full_url
    assert "a red fox" in sent or "a%20red%20fox" in sent


def test_a_tall_video_gets_a_tall_picture(net: Net) -> None:
    turn_on(*KEYS)
    for who in pictures.PAINTERS:
        F.draw_with(who, "x", width=1080, height=1920, cfg=settings.get())
    sent = {who: r.data for who, r in net.sent}
    assert b'name="width"\r\n\r\n768\r\n' in sent["cloudflare"] and b'name="height"\r\n\r\n1344\r\n' in sent["cloudflare"]
    assert json.loads(sent["huggingface"])["image_size"] == {"width": 768, "height": 1344}
    assert (json.loads(sent["nvidia"])["width"], json.loads(sent["nvidia"])["height"]) == (768, 1344)
    assert json.loads(sent["openai"])["size"] == "864x1536"
    assert json.loads(sent["openrouter"])["aspect_ratio"] == "9:16"
    assert json.loads(sent["gemini"])["response_format"]["aspect_ratio"] == "9:16"
    assert pictures.shape(1080, 1080)[0] == "1:1" and pictures.shape(1920, 1080)[0] == "16:9"


def test_the_key_does_not_follow_a_picture_to_another_address(net: Net) -> None:
    turn_on("huggingface")
    net.says["huggingface"] = {"images": [{"url": "https://files.example.com/a.jpg"}]}
    net.says["store"] = JPEG
    assert draw()[0] == JPEG
    assert not net.sent[1][1].has_header("Authorization")


def test_nvidia_gets_the_square_size_when_it_refuses_another(net: Net) -> None:
    turn_on("nvidia")
    net.says["nvidia"] = [(422, {"detail": "size"}), GOOD["nvidia"]]
    assert draw()[0] == JPEG
    assert json.loads(net.sent[1][1].data)["width"] == 1024


# ---- one fails, the next one draws


@pytest.mark.parametrize("answer", [
    (429, {"errors": [{"code": 3036, "message": "You have used up your daily free allocation of 10,000 neurons."}]}),
    (429, {"errors": [{"code": 3040, "message": "No more data centers to forward the request to"}]}),
    (401, {"errors": [{"code": 10000, "message": "Authentication error"}]}),
    (500, {}),
    urllib.error.URLError("no line"),
    TimeoutError("slow"),
    b"not json",
    b"[]",
    {"result": {"image": ""}},
    {"result": {"image": base64.b64encode(b"<html>").decode()}},
    {"result": None},
])
def test_any_failure_passes_the_picture_on(net: Net, answer: object) -> None:
    turn_on("cloudflare", "gemini")
    net.says["cloudflare"] = answer
    assert draw()[2] == "Google Gemini"
    assert net.asked == ["cloudflare", "gemini"] and net.waits == []


def test_the_next_picture_starts_with_the_one_that_works(net: Net) -> None:
    turn_on("cloudflare", "gemini")
    net.says["cloudflare"] = (429, {"errors": [{"message": "daily free allocation"}]})
    draw()
    draw()
    assert net.asked == ["cloudflare", "gemini", "gemini"]
    # A new key gets a new chance at once.
    pictures.forget("cloudflare")
    draw()
    assert net.asked[-2:] == ["cloudflare", "gemini"]


@pytest.mark.parametrize(("name", "answer", "code"), [
    ("cloudflare", (429, {"errors": [{"message": "You have used up your daily free allocation"}]}), "picture_credit"),
    ("cloudflare", (404, {"errors": [{"message": "Could not route"}]}), "picture_key"),
    ("openai", (429, {"error": {"message": "You exceeded your current quota"}}), "picture_credit"),
    ("openai", (400, {"error": {"message": "Rejected by our safety system"}}), "picture_refused"),
    ("openai", (401, {"error": {"message": "Incorrect API key"}}), "picture_key"),
    ("gemini", (400, {"error": {"message": "API key not valid"}}), "picture_key"),
    ("gemini", {"steps": [{"type": "model_output", "content": [{"type": "text", "text": "I cannot"}]}]}, "picture_refused"),
    ("openrouter", (402, {"error": {"message": "Insufficient credits"}}), "picture_credit"),
    ("huggingface", (402, {"error": "Payment needed"}), "picture_credit"),
    ("huggingface", (403, {"error": "This token does not have permission"}), "picture_key"),
    ("nvidia", {"artifacts": [{"base64": "", "finishReason": "CONTENT_FILTERED"}]}, "picture_refused"),
])
def test_the_reason_is_clear(net: Net, name: str, answer: object, code: str) -> None:
    turn_on(name)
    net.says[name] = answer
    with pytest.raises(ValidationError) as wrong:
        draw()
    assert wrong.value.code == code
    assert pictures.BY_ID[name].name in wrong.value.message or "today" in wrong.value.message
    assert not any(k in wrong.value.message for k in KEYS[name].values())


def test_a_busy_service_gets_time_when_nobody_else_can_draw(net: Net) -> None:
    turn_on("openai")
    net.says["openai"] = [(429, {"error": {"message": "Rate limit reached"}}), GOOD["openai"]]
    assert draw()[2] == "OpenAI"
    assert net.waits == [20.0]
    # A person who pressed a button gets the answer at once.
    net.says["openai"] = (429, {"error": {"message": "Rate limit reached"}})
    net.waits.clear()
    with pytest.raises(ValidationError) as wrong:
        draw(patient=False)
    assert wrong.value.retryable and net.waits == []


def test_the_slow_free_address_is_the_last_one(net: Net) -> None:
    turn_on("pollinations", "gemini")
    net.says["pollinations"] = (402, {"error": "no pollen"})
    assert draw()[2] == "Google Gemini"
    net.says["gemini"] = (500, {})
    assert draw()[2] == "Pollinations"
    assert net.asked[-1] == "spare"


def test_when_all_fail_every_reason_is_told(net: Net) -> None:
    turn_on("cloudflare", "gemini")
    net.says.update(cloudflare=(401, {}), gemini=(402, {}))
    with pytest.raises(ValidationError) as wrong:
        draw()
    assert "Cloudflare" in wrong.value.message and "Google Gemini has no credit" in wrong.value.message


def test_the_picture_file_has_the_right_ending(net: Net, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings.get(), "data_dir", tmp_path)
    png = b"\x89PNG\r\n\x1a\n rest"
    give("cloudflare")
    monkeypatch.setattr(settings.get(), "data_dir", tmp_path)
    net.says["cloudflare"] = {"result": {"image": base64.b64encode(png).decode()}}
    out = F.generate_scene_image("x", width=1080, height=1920, cfg=settings.get())
    assert out["filename"].endswith(".png") and out["by"] == "Cloudflare"


# ---- the page


def test_the_page_shows_every_service_and_no_key(client) -> None:
    turn_on("cloudflare", "gemini")
    text = client.get("/api/v1/settings/pictures").text
    view = json.loads(text)
    assert [i["id"] for i in view["items"]] == ["cloudflare", "gemini"]
    assert {s["id"] for s in view["services"]} == set(KEYS)
    assert not any(v in text for n in KEYS for v in KEYS[n].values())


def test_test_draws_one_picture_and_shows_it(client, net: Net) -> None:
    turn_on("cloudflare")
    out = client.post("/api/v1/settings/pictures/test", json={"id": "cloudflare"}).json()
    assert out["ok"] and out["picture"] == f"data:image/jpeg;base64,{B64}" and out["items"][0]["last"]["ok"]
    net.says["cloudflare"] = (401, {})
    out = client.post("/api/v1/settings/pictures/test", json={"id": "cloudflare"}).json()
    assert not out["ok"] and "account ID" in out["detail"] and "picture" not in out
    assert client.post("/api/v1/settings/pictures/test", json={"id": "openai"}).status_code == 400


def test_the_order_is_saved_from_the_page(client) -> None:
    give("cloudflare", "gemini")
    out = client.put("/api/v1/settings/pictures", json={"items": ["gemini", "cloudflare"]}).json()
    assert [i["id"] for i in out["items"]] == ["gemini", "cloudflare"]
    assert client.put("/api/v1/settings/pictures", json={"items": "x"}).status_code == 400


def test_a_cloudflare_key_is_checked_with_its_account(client, monkeypatch) -> None:
    seen: list[str] = []

    def answer(request, timeout=None):  # noqa: ANN001
        seen.append(request.full_url)
        if ACCOUNT.lower() not in request.full_url:
            raise urllib.error.HTTPError(request.full_url, 403, "x", {}, io.BytesIO(b"{}"))
        return Reply(b"{}")

    monkeypatch.setattr("urllib.request.urlopen", answer)
    ask = lambda **b: client.post("/api/v1/settings/keys/test", json={"name": "cloudflare", "key": "cf-key-123456", **b}).json()  # noqa: E731
    assert ask(account=ACCOUNT)["ok"] and ask(account=f"https://dash.cloudflare.com/{ACCOUNT}/ai")["ok"]
    assert not ask(account="f" * 32)["ok"]
    asked = len(seen)
    assert not ask()["ok"] and not ask(account="../../user")["ok"]
    assert len(seen) == asked


def test_removing_the_cloudflare_key_removes_the_account(client) -> None:
    give("cloudflare")
    client.post("/api/v1/settings/keys/clear", json={"name": "cloudflare"})
    assert not settings.configured("cloudflare_key") and not settings.configured("cloudflare_account")


def test_a_video_can_be_made_without_pollinations(client, monkeypatch) -> None:
    class Runner:
        def submit(self, **kwargs):  # noqa: ANN003, ANN201
            raise RuntimeError("queued")

    monkeypatch.setattr("apps.api.routes.runner.get_runner", lambda: Runner())
    # Only for the routes: the rest of Python must keep knowing which computer this is.
    monkeypatch.setattr("apps.api.routes.os", SimpleNamespace(**{**vars(os), "name": "nt"}))
    spec = {"spec": {"topic": "cats", "scenes": 3}, "force": True}
    assert client.post("/api/v1/faceless/videos", json=spec).json()["code"] == "no_picture_key"
    assert client.get("/api/v1/faceless/catalog").json()["ready"]["pictures"] == []
    give("cloudflare")
    ready = client.get("/api/v1/faceless/catalog").json()["ready"]
    assert ready["pictures"] == ["Cloudflare"] and ready["voice"] == "windows"
    with pytest.raises(RuntimeError, match="queued"):
        client.post("/api/v1/faceless/videos", json=spec)
