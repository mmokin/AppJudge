"""Unit tests for app_judge.utils.usage_tracker."""

import logging
import time
from types import SimpleNamespace

import pytest

from app_judge.utils.usage_tracker import UsageAccumulator


def _fake_openai_response(prompt, completion, cached=None):
    details = SimpleNamespace(cached_tokens=cached) if cached is not None else None
    usage = SimpleNamespace(
        prompt_tokens=prompt,
        completion_tokens=completion,
        prompt_tokens_details=details,
    )
    return SimpleNamespace(usage=usage)


def _fake_gemini_response(prompt, completion, total=None):
    meta = SimpleNamespace(
        prompt_token_count=prompt,
        candidates_token_count=completion,
        total_token_count=total,
    )
    return SimpleNamespace(usage_metadata=meta)


def test_tag_validation_rejects_unknown_tag():
    with pytest.raises(ValueError):
        UsageAccumulator("banana")


def test_openai_success_records_tokens_and_cost():
    tr = UsageAccumulator("primary")
    resp = _fake_openai_response(100, 50)
    tr.record_openai(
        call_site="stage1_vision",
        model="gpt-5.4-nano",
        response=resp,
        started_at=time.perf_counter() - 0.1,
    )
    agg = tr.as_dict()
    assert agg["prompt_tokens"] == 100
    assert agg["completion_tokens"] == 50
    assert agg["total_tokens"] == 150
    assert agg["cost_usd"] > 0
    assert agg["errors"] == 0
    assert agg["calls_vision"] == 1
    assert agg["calls_text"] == 0


def test_openai_with_cached_tokens():
    tr = UsageAccumulator("primary")
    resp = _fake_openai_response(1000, 100, cached=500)
    tr.record_openai(
        call_site="stage2_vision",
        model="gpt-5.4-mini",
        response=resp,
        started_at=time.perf_counter(),
    )
    call = tr.as_dict()["calls"][0]
    assert call["cached_tokens"] == 500


def test_openai_no_usage_records_nones_and_warns(caplog):
    tr = UsageAccumulator("primary")
    resp = SimpleNamespace()  # no usage attribute
    with caplog.at_level(logging.WARNING):
        tr.record_openai(
            call_site="stage1_vision",
            model="gpt-5.4-nano",
            response=resp,
            started_at=time.perf_counter(),
        )
    call = tr.as_dict()["calls"][0]
    assert call["prompt_tokens"] is None
    assert call["completion_tokens"] is None
    assert call["cost_usd"] is None
    assert call["error"] is None
    assert any("no usage object" in r.message for r in caplog.records)


def test_openai_error_path_records_error_and_latency():
    tr = UsageAccumulator("scanner")
    tr.record_openai(
        call_site="judge_vision",
        model="gpt-5.4-mini",
        response=None,
        started_at=time.perf_counter() - 0.05,
        error="RateLimitError",
    )
    agg = tr.as_dict()
    assert agg["errors"] == 1
    call = agg["calls"][0]
    assert call["error"] == "RateLimitError"
    assert call["latency_seconds"] >= 0


def test_gemini_success_prefers_total_token_count():
    tr = UsageAccumulator("primary")
    resp = _fake_gemini_response(200, 100, total=350)
    tr.record_gemini(
        call_site="stage1_vision",
        model="gemini-2.0-flash",
        response=resp,
        started_at=time.perf_counter(),
    )
    call = tr.as_dict()["calls"][0]
    assert call["total_tokens"] == 350


def test_gemini_without_total_token_count_sums_prompt_and_completion():
    tr = UsageAccumulator("primary")
    resp = _fake_gemini_response(200, 100, total=None)
    tr.record_gemini(
        call_site="stage1_vision",
        model="gemini-2.5-flash-lite",
        response=resp,
        started_at=time.perf_counter(),
    )
    call = tr.as_dict()["calls"][0]
    assert call["total_tokens"] == 300


def test_priced_gemini_model_records_aggregate_cost():
    tr = UsageAccumulator("primary")
    resp = _fake_gemini_response(200, 100, total=350)
    tr.record_gemini(
        call_site="stage1_vision",
        model="gemini-2.5-flash-lite",
        response=resp,
        started_at=time.perf_counter(),
    )
    agg = tr.as_dict()
    assert agg["calls"][0]["cost_usd"] == 0.00006
    assert agg["cost_usd"] == 0.00006


def test_gemini_no_metadata_records_nones():
    tr = UsageAccumulator("primary")
    resp = SimpleNamespace()
    tr.record_gemini(
        call_site="stage1_text",
        model="gemini-2.0-flash",
        response=resp,
        started_at=time.perf_counter(),
    )
    call = tr.as_dict()["calls"][0]
    assert call["prompt_tokens"] is None
    assert call["completion_tokens"] is None


def test_as_dict_aggregates_across_multiple_calls():
    tr = UsageAccumulator("primary")
    tr.record_openai(
        call_site="stage1_vision",
        model="gpt-5.4-nano",
        response=_fake_openai_response(100, 50),
        started_at=time.perf_counter(),
    )
    tr.record_openai(
        call_site="stage3_text",
        model="gpt-5.4-mini",
        response=_fake_openai_response(200, 80),
        started_at=time.perf_counter(),
    )
    agg = tr.as_dict()
    assert agg["prompt_tokens"] == 300
    assert agg["completion_tokens"] == 130
    assert agg["calls_vision"] == 1
    assert agg["calls_text"] == 1
    assert tr.call_count == 2


def test_scanner_tag_is_distinct_instance():
    primary = UsageAccumulator("primary")
    scanner = UsageAccumulator("scanner")
    primary.record_openai(
        call_site="stage1_vision",
        model="gpt-5.4-nano",
        response=_fake_openai_response(100, 50),
        started_at=time.perf_counter(),
    )
    assert primary.call_count == 1
    assert scanner.call_count == 0
    assert primary.as_dict()["tag"] == "primary"
    assert scanner.as_dict()["tag"] == "scanner"
