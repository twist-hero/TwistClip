"""The AIs that listen: which may, in which order, and what happens when one stops in the middle of a video.

No test here reaches the internet. ``net`` stands in for every service. The
sound is cut for real.
"""

from __future__ import annotations

import base64
import io
import json
import subprocess
import urllib.error
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from twistclip import settings
from twistclip.domain.errors import ValidationError
from twistclip.llm import listeners, pictures
from twistclip.pipeline import transcribe as T

ACCOUNT = "0123456789abcdef0123456789abcdef"
KEYS = {
    "pollinations": {"pollinations_key": "sk_poll_123456"},
    "groq": {"groq_key": "gsk_key_12345678"},
    "cloudflare": {"cloudflare_key": "cf-key-123456", "cloudflare_account": ACCOUNT},
    "deepgram": {"deepgram_key": "dg-key-123456"},
    "openrouter": {"or_key": "sk-or-key-123456"},
    "cohere": {"cohere_key": "co-key-123456"},
}
HOSTS = {
    "pollinations": "https://gen.pollinations.ai/", "groq": "https://api.groq.com/", "cloudflare": "https://api.cloudflare.com/",
    "deepgram": "https://api.deepgram.com/", "openrouter": "https://openrouter.ai/", "cohere": "https://api.cohere.com/",
}


def said(*words: str) -> list[dict]:
    return [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate(words)]


GOOD = {
    "pollinations": {"text": "from pollinations", "words": said("from", "pollinations"), "segments": []},
    "groq": {"text": "from groq", "words": said("from", "groq"), "segments": []},
    "cloudflare": {"success": True, "result": {"text": "from cloudflare", "segments": [{"start": 0, "end": 1, "text": "from cloudflare", "words": said(" from", " cloudflare")}]}},
    "deepgram": {"results": {"channels": [{"alternatives": [{"transcript": "From deepgram.", "words": [
        {"word": "from", "punctuated_word": "From", "start": 0.0, "end": 0.4}, {"word": "deepgram", "punctuated_word": "deepgram.", "start": 0.5, "end": 0.9}]}]}]}},
    "openrouter": {"text": "from openrouter", "words": said("from", "openrouter")},
    "cohere": {"text": "from cohere", "words": said("from", "cohere"), "segments": []},
}


class Net:
    """Answers by service. A pair is an HTTP error with its words, a list is one answer after the other."""

    def __init__(self) -> None:
        self.says: dict[str, object] = dict(GOOD)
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
            raise urllib.error.HTTPError(request.full_url, answer[0], "x", {}, io.BytesIO(json.dumps(answer[1]).encode()))
        return io.BytesIO(json.dumps(answer).encode())

    @property
    def asked(self) -> list[str]:
        return [who for who, _ in self.sent]


@pytest.fixture(autouse=True)
def net(data_dir, monkeypatch: pytest.MonkeyPatch):
    for name in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "POLLINATIONS_API_KEY", "TWISTCLIP_LLM_KEY"):
        monkeypatch.delenv(name, raising=False)
    fields = {f for v in KEYS.values() for f in v} | {"pictures", "models", "listeners"}

    def wipe() -> None:
        settings._write_saved({k: v for k, v in settings._saved_all().items() if k not in fields})
        settings.refresh()
        for store in (listeners._last, listeners._resting):
            store.clear()

    wipe()
    fake = Net()
    monkeypatch.setattr("urllib.request.urlopen", fake)
    monkeypatch.setattr(T, "faster_whisper_available", lambda: False)
    yield fake
    wipe()


@pytest.fixture()
def client():
    with TestClient(app, base_url="http://127.0.0.1:8080", headers={"x-twistclip": "1"}) as found:
        yield found


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    """25 minutes of quiet sound, so it is sent in three parts."""
    from twistclip import settings as s

    path = tmp_path_factory.mktemp("listen") / "long.m4a"
    subprocess.run([s.get().ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "1500", "-c:a", "aac", "-b:a", "16k", str(path)], check=True)
    return path


def give(*names: str) -> None:
    assert settings.save_values({k: v for n in names for k, v in KEYS[n].items()}) == {}
    settings.refresh()


def turn_on(*names: str) -> None:
    give(*names)
    listeners.save_order(list(names))


def ids() -> list[str]:
    return [who.id for who in listeners.ready()]


# --- which ones may listen


def test_groq_listens_by_itself_and_the_others_wait_for_a_yes():
    give(*KEYS)
    assert ids() == ["groq"]


def test_pollinations_is_the_first_option():
    assert [who.id for who in listeners.LISTENERS][:2] == ["pollinations", "groq"]


def test_letting_one_draw_does_not_let_it_listen():
    give("pollinations", "cloudflare")
    assert [p.id for p in pictures.ready()] == ["pollinations", "cloudflare"]
    assert ids() == [] and settings.keys_ready()["speech"] is False


def test_the_order_is_kept_and_one_without_a_key_cannot_be_turned_on():
    turn_on("groq", "pollinations")
    assert ids() == ["groq", "pollinations"]
    listeners.save_order(["pollinations"])
    assert ids() == ["pollinations"] and settings.keys_ready()["speech"] is True
    with pytest.raises(ValidationError) as err:
        listeners.save_order(["deepgram"])
    assert err.value.code == "no_listener_key"


# --- what each service gets and sends back


@pytest.mark.parametrize("name", list(KEYS))
def test_every_service_gives_each_word_its_time(net, name):
    turn_on(name)
    words = T._timed_words(listeners.ask(listeners.BY_ID[name], b"sound", "en"))
    assert [w.text.lower().strip(".") for w in words] == ["from", name]
    assert (words[1].start_ms, words[1].end_ms) == (500, 900)
    request = net.sent[0][1]
    key = next(iter(KEYS[name].values()))
    assert request.get_header("Authorization") == (f"Token {key}" if name == "deepgram" else f"Bearer {key}")


def test_the_requests_are_what_each_service_expects(net):
    give(*KEYS)
    for who in listeners.LISTENERS:
        listeners.ask(who, b"sound", "fr", "Ama Mensah, Kumasi")
    sent = {who: request for who, request in net.sent}
    assert sent["pollinations"].full_url == "https://gen.pollinations.ai/v1/audio/transcriptions"
    assert b"openai/whisper-large-v3\r\n" in sent["pollinations"].data
    assert sent["groq"].full_url == "https://api.groq.com/openai/v1/audio/transcriptions" and b'filename="audio.m4a"' in sent["groq"].data
    assert sent["openrouter"].full_url == "https://openrouter.ai/api/v1/audio/transcriptions"
    for name in ("pollinations", "groq", "openrouter"):
        assert b"Ama Mensah" in sent[name].data and b'name="language"\r\n\r\nfr\r\n' in sent[name].data and b"\r\n\r\nword\r\n" in sent[name].data
    body = json.loads(sent["cloudflare"].data)
    assert f"/accounts/{ACCOUNT}/ai/run/@cf/openai/whisper-large-v3-turbo" in sent["cloudflare"].full_url
    assert base64.b64decode(body["audio"]) == b"sound" and body["language"] == "fr" and body["initial_prompt"] == "Ama Mensah, Kumasi"
    asked = urllib.parse.parse_qs(urllib.parse.urlsplit(sent["deepgram"].full_url).query)
    assert asked["model"] == ["nova-3"] and asked["language"] == ["fr"] and [k.strip() for k in asked["keyterm"]] == ["Ama Mensah", "Kumasi"]
    assert sent["cohere"].full_url == "https://api.cohere.com/v2/audio/transcriptions" and b"cohere-transcribe-2.0" in sent["cohere"].data


@pytest.mark.parametrize("language", [None, "", "auto"])
def test_an_unknown_language_is_left_to_the_service(net, language):
    give(*KEYS)
    for who in listeners.LISTENERS:
        listeners.ask(who, b"sound", language)
    sent = {who: request for who, request in net.sent}
    assert b'name="language"' not in sent["groq"].data and "language" not in json.loads(sent["cloudflare"].data)
    assert "detect_language=true" in sent["deepgram"].full_url
    assert b'name="language"\r\n\r\nauto\r\n' in sent["cohere"].data


def test_sentences_with_times_are_enough(net):
    give("pollinations")
    net.says["pollinations"] = {"text": "one two", "words": [], "segments": [{"start": 1, "end": 2, "text": "one two"}]}
    words = T._timed_words(listeners.ask(listeners.BY_ID["pollinations"], b"x"))
    assert [w.text for w in words] == ["one", "two"] and words[0].start_ms == 1000


@pytest.mark.parametrize(
    ("name", "answer", "code"),
    [
        ("pollinations", (402, {"error": {"message": "Insufficient balance"}}), "listen_credit"),
        ("cloudflare", (429, {"errors": [{"message": "you have used up your daily free allocation of 10,000 neurons"}]}), "listen_credit"),
        ("cloudflare", (404, {"errors": [{"message": "no route"}]}), "listen_key"),
        ("groq", (429, {"error": {"message": "Rate limit reached"}}), "listen_busy"),
        ("groq", (401, {"error": {"message": "Invalid API Key"}}), "listen_key"),
        ("deepgram", (402, {"err_msg": "x"}), "listen_credit"),
        ("openrouter", (500, {}), "listen_error"),
        ("cohere", OSError("no net"), "network_error"),
        ("openrouter", {"text": "words without any time"}, "listen_error"),
        ("deepgram", {"results": {}}, "listen_error"),
    ],
)
def test_a_failure_says_what_to_do(net, name, answer, code):
    give(name)
    net.says[name] = answer
    with pytest.raises(ValidationError) as err:
        listeners.ask(listeners.BY_ID[name], b"x")
    assert err.value.code == code
    assert next(iter(KEYS[name].values())) not in err.value.message


# --- a whole video


def test_a_long_video_is_heard_by_the_first_one(net, video):
    turn_on("pollinations", "groq")
    found = T.transcribe(video, language="en")
    assert found.provider == "pollinations" and set(net.asked) == {"pollinations"}
    # Three parts of 10, 10 and 5 minutes, in pieces of 5.
    assert [w.start_ms for w in found.words if w.text == "from"] == [0, 300_000, 600_000, 900_000, 1_200_000]


def test_the_next_one_goes_on_with_the_parts_that_are_left(net, video, monkeypatch):
    monkeypatch.setattr(T, "ThreadPoolExecutor", lambda max_workers: ThreadPool(1))
    turn_on("groq", "pollinations")
    net.says["groq"] = [GOOD["groq"], (429, {"error": {"message": "limit"}})]
    found = T.transcribe(video, language="en", spell_words="second")
    starts = [w.start_ms for w in found.words if w.text == "from"]
    assert starts == sorted(starts) and starts[0] == 0 and starts[-1] == 1_200_000
    assert net.asked.count("groq") == 2  # it rests after it failed, and the last part does not wait for it
    assert found.provider == "pollinations"
    assert listeners.last("groq")["ok"] is False and listeners.last("pollinations")["ok"] is True


def ThreadPool(n):  # noqa: N802
    from concurrent.futures import ThreadPoolExecutor

    return ThreadPoolExecutor(max_workers=n)


def test_this_computer_listens_when_every_service_fails(net, video, monkeypatch):
    from twistclip.domain.models import Word

    turn_on("groq", "pollinations")
    net.says.update(groq=(429, {}), pollinations=(402, {}))
    monkeypatch.setattr(T, "faster_whisper_available", lambda: True)
    monkeypatch.setattr(T, "_transcribe_local", lambda *a, **k: ([Word(text="here", start_ms=0, end_ms=100)], [], "en"))
    assert T.transcribe(video, spell_words="third").provider == "faster-whisper"


def test_a_new_order_does_not_send_the_same_video_again(net, video):
    turn_on("groq", "pollinations")
    before = T._transcript_cache_key(video)
    listeners.save_order(["pollinations", "groq"])
    assert T._transcript_cache_key(video) == before
    listeners.save_order([])
    assert T._transcript_cache_key(video) != before


# --- the settings page


def test_the_page_shows_all_and_saves_the_order(client):
    give("groq", "pollinations", "deepgram")
    view = client.get("/api/v1/settings/listeners").json()
    assert [s["id"] for s in view["services"]] == ["pollinations", "groq", "cloudflare", "deepgram", "openrouter", "cohere"]
    assert [m["id"] for m in view["items"]] == ["groq"]
    by = {s["id"]: s for s in view["services"]}
    assert by["pollinations"]["set"] and not by["pollinations"]["on"]
    assert by["groq"]["remove"] and by["deepgram"]["remove"] and not by["openrouter"]["remove"]
    assert "gsk_key_12345678" not in json.dumps(view)
    view = client.put("/api/v1/settings/listeners", json={"items": ["pollinations", "groq"]}).json()
    assert [m["id"] for m in view["items"]] == ["pollinations", "groq"]
    assert client.get("/api/v1/settings").json()["asr"]["listeners"] == ["Pollinations", "Groq"]
    assert client.put("/api/v1/settings/listeners", json={"items": ["nobody"]}).status_code == 400
    assert client.put("/api/v1/settings/listeners", json={}).status_code == 400


def test_the_test_button_plays_a_sentence(client, net, monkeypatch):
    def speak(text, out, voice, folder):
        subprocess.run([settings.get().ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "3", str(out)], check=True)
        return True

    monkeypatch.setattr("twistclip.pipeline.faceless._sapi_speech", speak)
    turn_on("pollinations")
    doc = client.post("/api/v1/settings/listeners/test", json={"id": "pollinations"}).json()
    assert doc["ok"] is True and doc["heard"] == "from pollinations" and doc["items"][0]["last"]["ok"] is True
    net.says["pollinations"] = {"text": "", "words": []}
    doc = client.post("/api/v1/settings/listeners/test", json={"id": "pollinations"}).json()
    assert doc["ok"] is False and "heard nothing" in doc["detail"] and doc["items"][0]["last"]["ok"] is False
    assert client.post("/api/v1/settings/listeners/test", json={"id": "cohere"}).status_code == 400


def test_a_deepgram_key_is_checked_saved_and_removed(client, net):
    net.says["deepgram"] = {"projects": []}
    assert client.post("/api/v1/settings/keys/test", json={"name": "deepgram", "key": "dg-key-123456"}).json()["ok"] is True
    net.says["deepgram"] = (401, {"err_msg": "bad"})
    assert "rejected" in client.post("/api/v1/settings/keys/test", json={"name": "deepgram", "key": "dg-key-123456"}).json()["detail"]
    turn_on("deepgram")
    listeners.note("deepgram", True, "Works")
    assert client.post("/api/v1/settings/keys/clear", json={"name": "deepgram"}).status_code == 200
    assert ids() == [] and listeners.last("deepgram") is None


def test_the_check_names_what_works_and_what_does_not(client, net):
    turn_on("pollinations", "groq")
    net.says["pollinations"] = {"valid": True}
    net.says["groq"] = {"data": [{"id": "whisper-large-v3-turbo"}]}
    doc = client.post("/api/v1/check", json={"step": "speech"}).json()
    assert doc["ok"] is True and doc["warn"] is False and doc["detail"] == "Pollinations and Groq can listen."
    net.says["groq"] = (401, {})
    doc = client.post("/api/v1/check", json={"step": "speech"}).json()
    assert doc["ok"] is True and doc["warn"] is True and "Groq rejected this key" in doc["detail"]
    net.says["pollinations"] = (401, {})
    assert client.post("/api/v1/check", json={"step": "speech"}).json()["ok"] is False
