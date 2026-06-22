"""Regression tests for LLM call hardening.

Three behaviours are covered:
  1. Transient errors (connection drops, rate limits, 5xx) must NOT lose
     a dimension. The retry wrapper retries up to 3 times with
     exponential backoff. Non-transient errors (4xx, auth) fail fast.
  2. ``response_format={"type": "json_object"}`` is sent on every call so
     silent JSON parse failures are eliminated.
  3. Temperature is explicitly set. Accessibility verification + scanner
     judge run at 0.15; Stage-1 dimension scoring at 0.4.
"""

from unittest.mock import MagicMock

import pytest

from app_judge.utils.llm_analyzer import LLMAnalyzer


def _make_analyzer_with_mock_client(mock):
    a = LLMAnalyzer.__new__(LLMAnalyzer)
    a.gpt_available = True
    a.gemini_available = False
    a.openai_client = mock
    a.gpt_vision_model = "gpt-test"
    a.gpt_text_model = "gpt-test"
    a.usage_tracker = None
    return a


def _ok_response(text="{}"):
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = text
    resp.choices[0].finish_reason = "stop"
    return resp



# Temperature + JSON mode on every call



def test_gpt_create_defaults_pass_temperature_and_json_mode():
    client = MagicMock()
    client.chat.completions.create.return_value = _ok_response()
    a = _make_analyzer_with_mock_client(client)
    a._gpt_create("m", [{"role": "user", "content": "x"}])
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["temperature"] == 0.4
    assert kwargs["response_format"] == {"type": "json_object"}
    assert kwargs["seed"] == 42


def test_gpt_create_accepts_explicit_temperature():
    client = MagicMock()
    client.chat.completions.create.return_value = _ok_response()
    a = _make_analyzer_with_mock_client(client)
    a._gpt_create("m", [{"role": "user", "content": "x"}], temperature=0.15)
    assert client.chat.completions.create.call_args.kwargs["temperature"] == 0.15


def test_gpt_create_json_mode_off_omits_response_format():
    client = MagicMock()
    client.chat.completions.create.return_value = _ok_response()
    a = _make_analyzer_with_mock_client(client)
    a._gpt_create("m", [{"role": "user", "content": "x"}], json_mode=False)
    kwargs = client.chat.completions.create.call_args.kwargs
    assert "response_format" not in kwargs



# Retry wrapper



def test_retry_on_transient_error_recovers():
    try:
        import openai
        transient = openai.APIConnectionError(request=None)
    except Exception:
        transient = ConnectionError("network")

    client = MagicMock()
    client.chat.completions.create.side_effect = [transient, _ok_response()]
    a = _make_analyzer_with_mock_client(client)
    resp = a._gpt_create("m", [{"role": "user", "content": "x"}],
                         base_delay_sec=0.0)
    assert resp is not None
    assert client.chat.completions.create.call_count == 2


def test_retry_exhaustion_raises():
    try:
        import openai
        transient = openai.APIConnectionError(request=None)
    except Exception:
        transient = ConnectionError("network")

    client = MagicMock()
    client.chat.completions.create.side_effect = [transient, transient, transient]
    a = _make_analyzer_with_mock_client(client)
    with pytest.raises(Exception):
        a._gpt_create("m", [{"role": "user", "content": "x"}],
                      base_delay_sec=0.0)
    assert client.chat.completions.create.call_count == 3


def test_non_transient_error_fails_fast():
    client = MagicMock()
    client.chat.completions.create.side_effect = ValueError("bad request")
    a = _make_analyzer_with_mock_client(client)
    with pytest.raises(ValueError):
        a._gpt_create("m", [{"role": "user", "content": "x"}],
                      base_delay_sec=0.0)
    assert client.chat.completions.create.call_count == 1



# Per-dimension temperature mapping



def test_accessibility_verification_maps_to_low_temperature():
    assert LLMAnalyzer._DIMENSION_TEMPERATURE["accessibility_verification"] == 0.15


def test_accessibility_observation_maps_to_medium_temperature():
    assert LLMAnalyzer._DIMENSION_TEMPERATURE["accessibility_observation"] == 0.30


def test_unknown_dimension_uses_default_temperature():
    assert LLMAnalyzer._DIMENSION_TEMPERATURE.get("visual_design", 0.4) == 0.4
    assert LLMAnalyzer._DIMENSION_TEMPERATURE.get("nonexistent_dim", 0.4) == 0.4



# Higher-level callers thread temperature through



def test_call_gpt_vision_accepts_temperature_kwarg():
    client = MagicMock()
    client.chat.completions.create.return_value = _ok_response('{"score": 7}')
    a = _make_analyzer_with_mock_client(client)
    a._call_gpt_vision("prompt", [], temperature=0.15)
    assert client.chat.completions.create.call_args.kwargs["temperature"] == 0.15


def test_call_gpt_text_accepts_temperature_kwarg():
    client = MagicMock()
    client.chat.completions.create.return_value = _ok_response('{"k": 1}')
    a = _make_analyzer_with_mock_client(client)
    a._call_gpt_text("prompt", temperature=0.15)
    assert client.chat.completions.create.call_args.kwargs["temperature"] == 0.15
