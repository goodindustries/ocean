from pathlib import Path

import pytest

from ocean.product_chat import _fallback_response, product_chat


def test_fallback_response_is_short_and_actionable():
    msg = _fallback_response({"message": "hello", "screenshots": []})
    assert "ocean doctor" in msg
    assert len(msg) < 200
    assert "No AI backend" in msg
    assert "GEMINI_API_KEY" in msg or "OPENAI_API_KEY" in msg


def test_fallback_response_does_not_echo_user_message():
    msg = _fallback_response({"message": "some very specific user text xyz", "screenshots": []})
    assert "some very specific user text xyz" not in msg


def test_product_chat_fallback_when_no_advisor(monkeypatch, tmp_path: Path):
    from ocean import product_chat as mod

    monkeypatch.setattr(mod, "ask_chat_advisor", lambda *_a, **_kw: None)

    result = product_chat(tmp_path, "what should I build?", use_advisor=False)
    response = result["response"]
    assert response
    assert "ocean doctor" in response.lower() or "API" in response or "backend" in response.lower()
