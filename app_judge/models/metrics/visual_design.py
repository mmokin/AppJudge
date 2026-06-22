#!/usr/bin/env python3
"""Visual-design scoring from colour analysis and optional LLM output."""

import logging
from typing import Dict, Any, List

from app_judge.models.color_analysis import (
    extract_dominant_colors,
    calculate_color_similarity,
    rgb_to_hsl
)
from app_judge.models.metrics.config import get_config

logger = logging.getLogger(__name__)


def analyze_visual_design(screenshots: List[Dict],
                          llm_result: Dict = None) -> Dict[str, Any]:
    """
    Analyze visual design quality.

    Args:
        screenshots: List of dicts with 'path' key
        llm_result: Optional LLM assessment result

    Returns:
        Dict with score (0-100), details, and sub-scores
    """
    config = get_config().get("visual_design", {})

    color_consistency = _analyze_color_consistency(screenshots, config)
    color_diversity = _analyze_color_diversity(screenshots, config)
    color_harmony = _analyze_color_harmony(screenshots)

    algo_score = (
        color_consistency["score"] * 0.5 +
        color_diversity["score"] * 0.25 +
        color_harmony["score"] * 0.25
    )

    if llm_result and llm_result.get("score") is not None:
        try:
            llm_score = float(llm_result["score"]) * 10  # 1-10 -> 0-100
            algo_weight = config.get("algorithmic_weight", 0.4)
            llm_weight = config.get("llm_weight", 0.6)
            final_score = algo_score * algo_weight + llm_score * llm_weight
        except (ValueError, TypeError):
            final_score = algo_score
    else:
        final_score = algo_score

    return {
        "score": round(min(100, max(0, final_score)), 1),
        "color_consistency": color_consistency,
        "color_diversity": color_diversity,
        "color_harmony": color_harmony,
        "algorithmic_score": round(algo_score, 1),
        "llm_score": llm_result.get("score") if llm_result else None,
        "quality_band": _get_band(final_score, config),
    }


def _analyze_color_consistency(screenshots, config) -> Dict[str, Any]:
    """Measure color palette consistency across screens."""
    palettes = []
    for s in screenshots[:20]:
        path = s["path"] if isinstance(s, dict) else s
        colors = extract_dominant_colors(path, n_colors=config.get("dominant_colors_k", 5))
        if colors:
            palettes.append(colors)

    if len(palettes) < 2:
        return {"score": 50, "detail": "Insufficient screens for consistency analysis"}

    total_sim = 0.0
    count = 0
    for i in range(len(palettes)):
        for j in range(i + 1, len(palettes)):
            sim = _palette_sim(palettes[i], palettes[j])
            total_sim += sim
            count += 1

    avg = (total_sim / count) * 100 if count > 0 else 0
    return {"score": round(min(100, avg), 1), "pairs_compared": count}


def _analyze_color_diversity(screenshots, config) -> Dict[str, Any]:
    """Check if the app uses an appropriate number of distinct colors."""
    all_colors = set()
    for s in screenshots[:20]:
        path = s["path"] if isinstance(s, dict) else s
        colors = extract_dominant_colors(path, n_colors=5)
        if colors:
            for c in colors:
                all_colors.add(c["hex"])

    n = len(all_colors)
    lo = config.get("color_diversity_min", 3)
    hi = config.get("color_diversity_max", 8)

    if lo <= n <= hi:
        score = 100
    elif n < lo:
        score = max(0, 100 - (lo - n) * 25)
    else:
        score = max(0, 100 - (n - hi) * 10)

    return {"score": score, "unique_colors": n}


def _analyze_color_harmony(screenshots) -> Dict[str, Any]:
    """Simple color harmony check using HSL relationships."""
    hue_values = []
    for s in screenshots[:10]:
        path = s["path"] if isinstance(s, dict) else s
        colors = extract_dominant_colors(path, n_colors=3)
        if colors:
            for c in colors:
                hsl = rgb_to_hsl(c["rgb"])
                hue_values.append(hsl["h"])

    if len(hue_values) < 2:
        return {"score": 50, "detail": "Insufficient data"}

    import numpy as np
    hues = np.array(hue_values)
    spread = np.std(hues % 360)

    if spread < 30:
        score = 90  # Monochromatic/analogous
    elif spread < 60:
        score = 75  # Complementary
    elif spread < 120:
        score = 60  # Triadic
    else:
        score = 40  # Scattered

    return {"score": score, "hue_spread": round(float(spread), 1)}


def _palette_sim(p1, p2) -> float:
    """Weighted palette similarity."""
    if not p1 or not p2:
        return 0.0
    total = 0.0
    weight = 0.0
    for c1 in p1:
        best = max(calculate_color_similarity(c1["rgb"], c2["rgb"]) for c2 in p2)
        w = c1.get("percentage", 1.0) / 100.0
        total += best * w
        weight += w
    return total / max(weight, 0.01)


def _get_band(score, config) -> str:
    bands = config.get("quality_bands", {})
    if score >= bands.get("excellent", 85):
        return "Excellent"
    elif score >= bands.get("good", 70):
        return "Good"
    elif score >= bands.get("fair", 55):
        return "Fair"
    return "Poor"
