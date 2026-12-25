"""TikTok checks these words when it reviews the app, so they stay as it wrote them.

https://developers.tiktok.com/docs/en/content-sharing-guidelines
https://developers.tiktok.com/docs/en/getting-started-design-guidelines
"""

from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "apps" / "api" / "static"
POST = (STATIC / "tiktok-post.js").read_text(encoding="utf-8")
SOCIAL = (STATIC / "projects-view.js").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "words",
    [
        "Your video will be labeled as",
        "Promotional content",
        "Paid partnership",
        "You need to indicate if your content promotes yourself, a third party, or both.",
        "Branded content visibility cannot be set to private.",
        "By posting, you agree to TikTok's",
    ],
)
def test_the_posting_screen_uses_tiktoks_words(words):
    assert words in POST


def test_the_sign_in_button_has_tiktoks_label():
    assert "Continue with TikTok" in SOCIAL


def test_nothing_calls_the_app_unfinished():
    """TikTok turns down apps that are still being tested. The note says what is true: it is not approved yet."""
    assert "still being tested" not in SOCIAL
    assert "TikTok has not approved TwistClip yet" in SOCIAL
