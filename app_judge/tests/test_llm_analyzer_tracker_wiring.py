"""Regression tests for LLMAnalyzer usage tracking.

These do NOT make real API calls. They verify:
 - LLMAnalyzer() with no tracker preserves prior behaviour
   (constructs cleanly, self.usage_tracker is None)
 - LLMAnalyzer(usage_tracker=...) stores the tracker
 - module-level default model constants are importable
"""

import os
from types import SimpleNamespace

import pytest

import app_judge.utils.llm_analyzer as llm_module
from app_judge.utils.llm_analyzer import (
    DEFAULT_GEMINI_VISION_MODEL,
    DEFAULT_GPT_TEXT_MODEL,
    DEFAULT_GPT_VISION_MODEL,
    LLMAnalyzer,
)
from app_judge.utils.usage_tracker import UsageAccumulator


def test_llm_analyzer_constructs_without_tracker():
    """Back-compat: existing callers that pass no usage_tracker still work."""
    analyzer = LLMAnalyzer()  # no args
    assert analyzer.usage_tracker is None
    assert analyzer.gpt_vision_model == DEFAULT_GPT_VISION_MODEL
    assert analyzer.gpt_text_model == DEFAULT_GPT_TEXT_MODEL
    assert analyzer.gemini_vision_model == DEFAULT_GEMINI_VISION_MODEL


def test_llm_analyzer_stores_passed_tracker():
    tr = UsageAccumulator("primary")
    analyzer = LLMAnalyzer(usage_tracker=tr)
    assert analyzer.usage_tracker is tr


def test_llm_analyzer_disables_providers_without_keys(monkeypatch):
    """Without any API key, both providers should be unavailable — no crash."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    analyzer = LLMAnalyzer()  # no keys, no env
    assert analyzer.gpt_available is False
    assert analyzer.gemini_available is False


def test_call_gpt_vision_returns_error_when_gpt_unavailable():
    """Guard: without a working OpenAI client, call returns the standard error dict
    and does not touch the tracker (no tokens to record)."""
    tr = UsageAccumulator("primary")
    analyzer = LLMAnalyzer(usage_tracker=tr)
    analyzer.gpt_available = False  # force the unavailable branch
    result = analyzer._call_gpt_vision("prompt", [])
    assert result == {"error": "GPT not available"}
    assert tr.call_count == 0


def test_default_model_constants_match_class_defaults():
    """Sanity: module-level constants and class attributes agree."""
    a = LLMAnalyzer()
    assert a.gpt_vision_model == DEFAULT_GPT_VISION_MODEL
    assert a.gpt_text_model == DEFAULT_GPT_TEXT_MODEL
    assert a.gemini_vision_model == DEFAULT_GEMINI_VISION_MODEL


def test_gemini_vision_requests_json_mime_type(monkeypatch):
    """Gemini dimension calls should ask the API for JSON, not markdown."""
    captured = {}

    class FakeGenerationConfig:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class FakeModel:
        def __init__(self, model_name):
            self.model_name = model_name

        def generate_content(self, parts, generation_config=None):
            return SimpleNamespace(text='{"score": 7}')

    fake_genai = SimpleNamespace(
        types=SimpleNamespace(GenerationConfig=FakeGenerationConfig),
        GenerativeModel=FakeModel,
        configure=lambda api_key=None: None,
    )
    monkeypatch.setattr(llm_module, "genai", fake_genai, raising=False)

    analyzer = LLMAnalyzer.__new__(LLMAnalyzer)
    analyzer.gemini_available = True
    analyzer.gemini_vision_model = DEFAULT_GEMINI_VISION_MODEL
    analyzer.usage_tracker = None

    result = analyzer._call_gemini_vision("prompt", [b"fake-image"])

    assert result == {"score": 7}
    assert captured["temperature"] == 0.4
    assert captured["max_output_tokens"] == 65536
    assert captured["response_mime_type"] == "application/json"


def test_gemini_vision_retries_once_on_json_parse_failure(monkeypatch):
    """A malformed Gemini JSON response should get one cheap retry."""
    calls = []

    class FakeGenerationConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeModel:
        def __init__(self, model_name):
            self.model_name = model_name

        def generate_content(self, parts, generation_config=None):
            calls.append(parts)
            if len(calls) == 1:
                return SimpleNamespace(text='{"score": 7')
            return SimpleNamespace(text='{"score": 8}')

    fake_genai = SimpleNamespace(
        types=SimpleNamespace(GenerationConfig=FakeGenerationConfig),
        GenerativeModel=FakeModel,
        configure=lambda api_key=None: None,
    )
    monkeypatch.setattr(llm_module, "genai", fake_genai, raising=False)

    analyzer = LLMAnalyzer.__new__(LLMAnalyzer)
    analyzer.gemini_available = True
    analyzer.gemini_vision_model = DEFAULT_GEMINI_VISION_MODEL
    analyzer.usage_tracker = None

    result = analyzer._call_gemini_vision("prompt", [b"fake-image"])

    assert result == {"score": 8}
    assert len(calls) == 2
