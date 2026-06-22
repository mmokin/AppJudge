#!/usr/bin/env python3
"""
App Judge - RQ1 Correlation Analysis

Computes Pearson and Spearman correlations between:
- LLM quality scores vs Play Store ratings
- LLM quality scores vs human evaluator mean scores
With 95% confidence intervals and per-category breakdowns.
"""

import logging
import math
from typing import Dict, List, Any, Optional, Tuple

import numpy as np
from scipy import stats

logger = logging.getLogger(__name__)


def compute_correlations(llm_scores: List[float],
                         reference_scores: List[float],
                         labels: List[str] = None) -> Dict[str, Any]:
    """
    Compute Pearson and Spearman correlations with confidence intervals.

    Args:
        llm_scores: LLM-generated quality scores
        reference_scores: Reference scores (Play Store ratings or human means)
        labels: Optional labels for each data point (e.g., package names)

    Returns:
        Dict with correlation coefficients, p-values, and confidence intervals
    """
    n = len(llm_scores)
    if n < 3:
        return {"error": "Need at least 3 data points", "n": n}

    x = np.array(llm_scores, dtype=float)
    y = np.array(reference_scores, dtype=float)

    # Pearson correlation
    pearson_r, pearson_p = stats.pearsonr(x, y)
    pearson_ci = _fisher_ci(pearson_r, n)

    # Spearman rank correlation
    spearman_r, spearman_p = stats.spearmanr(x, y)
    spearman_ci = _fisher_ci(spearman_r, n)

    # R-squared
    r_squared = pearson_r ** 2

    # Regression line for scatter plot
    slope, intercept = np.polyfit(x, y, 1)

    return {
        "n": n,
        "pearson": {
            "r": round(float(pearson_r), 4),
            "p_value": round(float(pearson_p), 6),
            "ci_95": (round(pearson_ci[0], 4), round(pearson_ci[1], 4)),
            "significant": pearson_p < 0.05,
            "r_squared": round(float(r_squared), 4),
        },
        "spearman": {
            "rho": round(float(spearman_r), 4),
            "p_value": round(float(spearman_p), 6),
            "ci_95": (round(spearman_ci[0], 4), round(spearman_ci[1], 4)),
            "significant": spearman_p < 0.05,
        },
        "regression": {
            "slope": round(float(slope), 4),
            "intercept": round(float(intercept), 4),
        },
        "descriptive": {
            "llm_mean": round(float(np.mean(x)), 2),
            "llm_std": round(float(np.std(x, ddof=1)), 2),
            "ref_mean": round(float(np.mean(y)), 2),
            "ref_std": round(float(np.std(y, ddof=1)), 2),
        }
    }


def compute_per_category(data: List[Dict],
                         score_key: str = "llm_score",
                         ref_key: str = "reference_score",
                         category_key: str = "category") -> Dict[str, Any]:
    """
    Compute correlations per app category.

    Args:
        data: List of dicts with scores and category info
        score_key: Key for LLM scores
        ref_key: Key for reference scores
        category_key: Key for category labels

    Returns:
        Dict with per-category correlation results
    """
    categories = {}
    for item in data:
        cat = item.get(category_key, "unknown")
        if cat not in categories:
            categories[cat] = {"llm": [], "ref": [], "labels": []}
        categories[cat]["llm"].append(item[score_key])
        categories[cat]["ref"].append(item[ref_key])
        categories[cat]["labels"].append(item.get("package_name", ""))

    results = {}
    for cat, scores in categories.items():
        if len(scores["llm"]) >= 3:
            results[cat] = compute_correlations(
                scores["llm"], scores["ref"], scores["labels"]
            )
        else:
            results[cat] = {"error": f"Insufficient data (n={len(scores['llm'])})", "n": len(scores["llm"])}

    # Overall correlation
    all_llm = [item[score_key] for item in data]
    all_ref = [item[ref_key] for item in data]
    results["overall"] = compute_correlations(all_llm, all_ref)

    return results


def _fisher_ci(r: float, n: int, alpha: float = 0.05) -> Tuple[float, float]:
    """Compute confidence interval using Fisher z-transformation."""
    if abs(r) >= 1.0:
        return (r, r)

    z = np.arctanh(r)
    se = 1.0 / math.sqrt(max(n - 3, 1))
    z_crit = stats.norm.ppf(1 - alpha / 2)

    lo = np.tanh(z - z_crit * se)
    hi = np.tanh(z + z_crit * se)
    return (float(lo), float(hi))
