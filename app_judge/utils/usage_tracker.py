"""Per-run LLM usage accumulator.

Captures prompt/completion tokens, cost, latency, and error state for
every LLM call made during an App Judge run. Primary and scanner
pipelines attach separate accumulator instances so industry-deployment
cost (primary only) stays isolated in the data bank.

``record_openai`` and ``record_gemini`` never raise — they always log
a row for the call even if the response shape is unexpected, so
failed or malformed calls are visible in the audit trail rather than
silently dropped.
"""

import logging
import time
from typing import Any, Dict, List, Optional

from app_judge.utils.llm_pricing import estimate_cost_usd

logger = logging.getLogger(__name__)


class UsageAccumulator:
    """Accumulates LLM usage for a single App Judge run, scoped to one pipeline."""

    def __init__(self, tag: str):
        if tag not in ("primary", "scanner"):
            raise ValueError(f"tag must be 'primary' or 'scanner', got {tag!r}")
        self.tag = tag
        self._calls: List[Dict[str, Any]] = []

    def record_openai(
        self,
        *,
        call_site: str,
        model: str,
        response: Any,
        started_at: float,
        error: Optional[str] = None,
    ) -> None:
        latency = max(0.0, time.perf_counter() - started_at)
        usage = getattr(response, "usage", None) if response is not None else None
        prompt = getattr(usage, "prompt_tokens", None) if usage is not None else None
        completion = getattr(usage, "completion_tokens", None) if usage is not None else None
        # OpenAI exposes cached input via prompt_tokens_details.cached_tokens
        # when prompt caching applied. Absent on older clients / cold paths.
        cached = None
        details = getattr(usage, "prompt_tokens_details", None) if usage is not None else None
        if details is not None:
            cached = getattr(details, "cached_tokens", None)

        cost = estimate_cost_usd(model, prompt, completion, cached)
        total = (prompt + completion) if (prompt is not None and completion is not None) else None

        self._calls.append({
            "call_site": call_site,
            "model": model,
            "provider": "openai",
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cached_tokens": cached,
            "total_tokens": total,
            "cost_usd": cost,
            "latency_seconds": round(latency, 4),
            "error": error,
        })

        if error is None and (prompt is None or completion is None):
            logger.warning(
                "usage_tracker(%s): %s call at %s produced no usage object; tokens unrecorded",
                self.tag, model, call_site,
            )

    def record_gemini(
        self,
        *,
        call_site: str,
        model: str,
        response: Any,
        started_at: float,
        error: Optional[str] = None,
    ) -> None:
        latency = max(0.0, time.perf_counter() - started_at)
        meta = getattr(response, "usage_metadata", None) if response is not None else None
        prompt = getattr(meta, "prompt_token_count", None) if meta is not None else None
        completion = getattr(meta, "candidates_token_count", None) if meta is not None else None
        # Prefer total_token_count when populated: it avoids double-counting
        # across multiple candidates in a single response.
        total_meta = getattr(meta, "total_token_count", None) if meta is not None else None

        cost = estimate_cost_usd(model, prompt, completion)
        if total_meta is not None:
            total = total_meta
        elif prompt is not None and completion is not None:
            total = prompt + completion
        else:
            total = None

        self._calls.append({
            "call_site": call_site,
            "model": model,
            "provider": "gemini",
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cached_tokens": None,
            "total_tokens": total,
            "cost_usd": cost,
            "latency_seconds": round(latency, 4),
            "error": error,
        })

        if error is None and prompt is None and completion is None:
            logger.warning(
                "usage_tracker(%s): %s call at %s produced no usage_metadata; tokens unrecorded",
                self.tag, model, call_site,
            )

    def as_dict(self) -> Dict[str, Any]:
        """Aggregate into the ``usage_primary`` / ``usage_scanner`` data-bank block."""
        calls_vision = sum(1 for c in self._calls if "vision" in c["call_site"])
        calls_text = sum(1 for c in self._calls if "text" in c["call_site"])
        prompt_total = sum((c["prompt_tokens"] or 0) for c in self._calls)
        completion_total = sum((c["completion_tokens"] or 0) for c in self._calls)
        known_costs = [c["cost_usd"] for c in self._calls if c["cost_usd"] is not None]
        has_unknown_cost = any(c["cost_usd"] is None for c in self._calls)
        cost_total = None if has_unknown_cost else sum(known_costs)
        latency_total = sum(c["latency_seconds"] for c in self._calls)
        errors = sum(1 for c in self._calls if c["error"] is not None)

        return {
            "tag": self.tag,
            "calls_vision": calls_vision,
            "calls_text": calls_text,
            "prompt_tokens": prompt_total,
            "completion_tokens": completion_total,
            "total_tokens": prompt_total + completion_total,
            "cost_usd": round(cost_total, 6) if cost_total is not None else None,
            "latency_seconds_total": round(latency_total, 4),
            "errors": errors,
            "pricing_source": "app_judge.utils.llm_pricing",
            "calls": list(self._calls),
        }

    @property
    def call_count(self) -> int:
        return len(self._calls)
