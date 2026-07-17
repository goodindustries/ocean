"""Tests for product_chat._fallback_response — the no-backend message users see."""

from ocean.product_chat import _fallback_response


def test_fallback_response_is_short_and_actionable():
    msg = _fallback_response({"message": "hello", "screenshots": []})
    assert "No AI backend" in msg
    assert "ocean doctor" in msg
    assert len(msg.splitlines()) <= 5


def test_fallback_response_does_not_echo_user_message():
    user_text = "unique-canary-string-xyz"
    msg = _fallback_response({"message": user_text, "screenshots": []})
    assert user_text not in msg


def test_fallback_response_mentions_api_key():
    msg = _fallback_response({})
    assert "GEMINI_API_KEY" in msg or "OPENAI_API_KEY" in msg
