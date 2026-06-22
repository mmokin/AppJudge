#!/usr/bin/env python3
"""Helpers for reading DroidBot output and basic screenshot colour data."""

import os
import json
import logging
from typing import Dict, List, Any, Optional, Tuple

from app_judge.models.color_analysis import extract_dominant_colors, calculate_contrast_ratio
from app_judge.models.navigation import extract_navigation_graph, build_navigation_graph

logger = logging.getLogger(__name__)


def parse_utg_file(output_dir: str) -> Tuple[List[Dict], Dict]:
    """Parse UTG.js and return unique in-app screenshot states."""
    utg_path = os.path.join(output_dir, "utg.js")
    if not os.path.exists(utg_path):
        logger.error(f"UTG file not found: {utg_path}")
        return [], {}

    try:
        with open(utg_path, "r", encoding="utf-8") as f:
            content = f.read()

        marker = "var utg = "
        if marker not in content:
            logger.error("Could not find 'var utg = ' in UTG file")
            return [], {}

        json_str = content[content.find(marker) + len(marker):]
        if json_str.strip().endswith(";"):
            json_str = json_str.strip()[:-1]

        utg_data = json.loads(json_str)
    except Exception as e:
        logger.error(f"Error parsing UTG file: {e}")
        return [], {}

    excluded = [
        "NexusLauncherActivity",
        "com.google.android.apps.nexuslauncher.NexusLauncherActivity",
        "com.android.launcher3.Launcher",
        "com.android.systemui"
    ]

    screenshots = []
    seen_structures = set()

    for node in utg_data.get("nodes", []):
        activity = node.get("activity", "")
        image = node.get("image")
        structure_str = node.get("structure_str", "")

        if any(exc in activity for exc in excluded):
            continue
        if node.get("is_outside_app", False):
            continue
        if not image or not structure_str:
            continue
        if structure_str in seen_structures:
            continue

        seen_structures.add(structure_str)
        image = image.replace('\\', '/')
        screenshot_path = os.path.join(output_dir, image)
        if os.path.exists(screenshot_path):
            screenshots.append({
                "path": screenshot_path,
                "activity": activity,
                "structure_str": structure_str,
                "state_str": node.get("state_str", ""),
            })

    logger.info(f"Parsed {len(screenshots)} unique screenshots from UTG")
    return screenshots, utg_data


def analyze_screenshot(screenshot: Dict, n_colors: int = 5,
                       output_dir: str = None) -> Optional[Dict]:
    """Analyze a single screenshot for color information."""
    path = screenshot.get("path") if isinstance(screenshot, dict) else screenshot
    if not path or not os.path.exists(path):
        return None

    try:
        colors = extract_dominant_colors(path, n_colors)
        if not colors:
            return None

        return {
            "path": path,
            "structure_str": screenshot.get("structure_str", "") if isinstance(screenshot, dict) else "",
            "activity": screenshot.get("activity", "") if isinstance(screenshot, dict) else "",
            "colors": colors,
        }
    except Exception as e:
        logger.error(f"Error analyzing screenshot {path}: {e}")
        return None


def calculate_app_scores(analysis_results: List[Dict]) -> Dict[str, Any]:
    """Calculate basic color statistics from analysis results."""
    import math
    from collections import Counter

    if not analysis_results:
        return {}

    all_colors = []
    for result in analysis_results:
        if result and "colors" in result:
            all_colors.extend(result["colors"])

    if not all_colors:
        return {"color_count": 0}

    unique_hexes = set(c.get("hex", "") for c in all_colors if c.get("hex"))

    # Shannon entropy gives a compact 0-100 palette diversity score.
    hex_counts = Counter(c.get("hex", "") for c in all_colors if c.get("hex"))
    total = sum(hex_counts.values())
    if total > 0 and len(hex_counts) > 1:
        entropy = -sum((count / total) * math.log2(count / total) for count in hex_counts.values())
        max_entropy = math.log2(len(hex_counts))
        diversity = (entropy / max_entropy * 100) if max_entropy > 0 else 0
    else:
        diversity = 0

    return {
        "color_count": len(unique_hexes),
        "screens_analyzed": len(analysis_results),
        "avg_colors_per_screen": len(all_colors) / max(len(analysis_results), 1),
        "color_balance_score": round(diversity, 1),
    }


def run_quality_analysis(output_dir: str, app_category: str = "default",
                         openai_key: str = None, gemini_key: str = None,
                         model: str = "gpt") -> Optional[Dict[str, Any]]:
    """
    Run the full quality analysis pipeline on a DroidBot output directory.

    Args:
        output_dir: Path to DroidBot output
        app_category: App category for weight selection
        openai_key: OpenAI API key
        gemini_key: Gemini API key
        model: "gpt" or "gemini"

    Returns:
        Complete quality assessment results
    """
    from app_judge.models.quality_metrics import QualityMetricsAnalyzer

    import os
    skip_verify = os.environ.get("SKIP_LLM_VERIFICATION", "").lower() in ("1", "true", "yes")
    analyzer = QualityMetricsAnalyzer(
        output_dir=output_dir,
        app_category=app_category,
        openai_key=openai_key,
        gemini_key=gemini_key,
        skip_llm_verification=skip_verify,
    )
    return analyzer.analyze(model=model)
