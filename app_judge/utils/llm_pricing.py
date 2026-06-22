"""LLM cost estimation for App Judge.

Pricing reflects provider public pricing on ``PRICING_AS_OF``.
Update when running a sweep with a different model tier or when a
provider rebalances their rates.

Unknown models return ``None`` for cost; callers should still record
token counts so the cost column stays null-safe when aggregated.
"""

from typing import Optional

PRICING_AS_OF = "2026-04-26"

# USD per 1,000,000 tokens. Source: openai.com/api/pricing, retrieved 2026-04-19.
PRICING = {
    "gpt-5.4-nano": {
        "input_per_1m": 0.20,
        "output_per_1m": 1.25,
        "cached_input_per_1m": 0.020,
    },
    "gpt-5.4-mini": {
        "input_per_1m": 0.75,
        "output_per_1m": 4.50,
        "cached_input_per_1m": 0.075,
    },
    # Google Keyword announcement, 2026-03-03:
    # Gemini 3.1 Flash-Lite is priced at $0.25/1M input and $1.50/1M output.
    "gemini-3.1-flash-lite": {
        "input_per_1m": 0.25,
        "output_per_1m": 1.50,
        "cached_input_per_1m": 0.025,
    },
    "gemini-3.1-flash-lite-preview": {
        "input_per_1m": 0.25,
        "output_per_1m": 1.50,
        "cached_input_per_1m": 0.025,
    },
    # Official public Flash-Lite rate as of 2026-04-24, retained for users who
    # explicitly run --gemini-model gemini-2.5-flash-lite.
    "gemini-2.5-flash-lite": {
        "input_per_1m": 0.10,
        "output_per_1m": 0.40,
        "cached_input_per_1m": 0.01,
    },
    # Official Gemini 3 public preview rate as of 2026-04-24, retained for
    # users who explicitly run --gemini-model gemini-3-flash-preview.
    "gemini-3-flash-preview": {
        "input_per_1m": 0.50,
        "output_per_1m": 3.00,
        "cached_input_per_1m": 0.05,
    },
    # Historical default kept for old records. Unpriced because it is not part
    # of the approved 2026-04 sweep plan.
    "gemini-2.0-flash": None,
}


def estimate_cost_usd(
    model: str,
    prompt_tokens: Optional[int],
    completion_tokens: Optional[int],
    cached_tokens: Optional[int] = None,
) -> Optional[float]:
    """Return USD cost for one LLM call.

    ``cached_tokens`` is the subset of ``prompt_tokens`` billed at the
    cached discount rate when the OpenAI response exposes it. Callers
    that do not have this information can omit it.

    Returns ``None`` when either the model is unknown or the caller
    cannot supply token counts (e.g. the API returned no usage object).
    """
    if prompt_tokens is None or completion_tokens is None:
        return None
    rates = PRICING.get(model)
    if rates is None:
        return None

    cached = min(cached_tokens or 0, prompt_tokens)
    fresh_input = prompt_tokens - cached
    cost = (
        fresh_input * rates["input_per_1m"] / 1_000_000
        + cached * rates["cached_input_per_1m"] / 1_000_000
        + completion_tokens * rates["output_per_1m"] / 1_000_000
    )
    return round(cost, 6)
