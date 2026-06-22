"""Unit tests for app_judge.utils.llm_pricing."""

from app_judge.utils.llm_pricing import PRICING, PRICING_AS_OF, estimate_cost_usd


def test_nano_input_output_without_cache():
    # 1M input @ $0.20 + 1M output @ $1.25 = $1.45
    cost = estimate_cost_usd("gpt-5.4-nano", 1_000_000, 1_000_000)
    assert cost == 1.45


def test_mini_with_cached_tokens():
    # 1000 prompt, 500 cached at $0.075/1M + 500 fresh at $0.75/1M
    # + 100 completion at $4.50/1M
    cost = estimate_cost_usd("gpt-5.4-mini", 1000, 100, cached_tokens=500)
    expected = (
        500 * 0.75 / 1_000_000
        + 500 * 0.075 / 1_000_000
        + 100 * 4.50 / 1_000_000
    )
    assert cost == round(expected, 6)


def test_cached_exceeds_prompt_is_clamped():
    # Defensive: if cached_tokens > prompt_tokens we clamp to prompt_tokens
    cost_clamped = estimate_cost_usd("gpt-5.4-nano", 100, 0, cached_tokens=999)
    # all 100 prompt tokens billed at cached rate
    expected = 100 * 0.020 / 1_000_000
    assert cost_clamped == round(expected, 6)


def test_unknown_model_returns_none():
    assert estimate_cost_usd("not-a-real-model", 100, 100) is None


def test_gemini_3_1_flash_lite_priced():
    assert "gemini-3.1-flash-lite" in PRICING
    assert estimate_cost_usd("gemini-3.1-flash-lite", 1_000_000, 1_000_000) == 1.75
    assert estimate_cost_usd("gemini-3.1-flash-lite-preview", 1_000_000, 1_000_000) == 1.75


def test_official_gemini_flash_lite_priced():
    assert "gemini-2.5-flash-lite" in PRICING
    assert estimate_cost_usd("gemini-2.5-flash-lite", 1_000_000, 1_000_000) == 0.5
    assert (
        estimate_cost_usd(
            "gemini-2.5-flash-lite",
            1_000_000,
            1_000_000,
            cached_tokens=500_000,
        )
        == 0.455
    )


def test_official_gemini_3_flash_preview_priced():
    assert "gemini-3-flash-preview" in PRICING
    assert estimate_cost_usd("gemini-3-flash-preview", 1_000_000, 1_000_000) == 3.5


def test_historical_gemini_default_stays_unpriced():
    assert "gemini-2.0-flash" in PRICING
    assert PRICING["gemini-2.0-flash"] is None
    assert estimate_cost_usd("gemini-2.0-flash", 100, 100) is None


def test_none_prompt_returns_none():
    assert estimate_cost_usd("gpt-5.4-nano", None, 100) is None


def test_none_completion_returns_none():
    assert estimate_cost_usd("gpt-5.4-nano", 100, None) is None


def test_pricing_as_of_is_set():
    assert isinstance(PRICING_AS_OF, str)
    assert len(PRICING_AS_OF) == 10  # YYYY-MM-DD


def test_zero_tokens_yields_zero_cost():
    assert estimate_cost_usd("gpt-5.4-nano", 0, 0) == 0.0
