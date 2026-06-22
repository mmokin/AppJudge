#!/usr/bin/env python3
"""
App Judge - Content Quality Metric

LLM-based text quality analysis from screenshots + UI hierarchy text.
Evaluates clarity, organization, writing quality, and terminology consistency.
"""

import os
import logging
import xml.etree.ElementTree as ET
from typing import Dict, Any, List

from app_judge.models.metrics.config import get_config

logger = logging.getLogger(__name__)


def analyze_content_quality(screenshots: List[Dict],
                            llm_result: Dict = None) -> Dict[str, Any]:
    """
    Analyze content quality.

    Args:
        screenshots: List of dicts with 'path' and optional 'xml_path'
        llm_result: Optional LLM assessment result

    Returns:
        Dict with score (0-100) and details
    """
    config = get_config().get("content_quality", {})

    # Algorithmic: extract and analyze text from XML
    text_analysis = _analyze_text_from_xml(screenshots, config)

    algo_weight = config.get("algorithmic_weight", 0.3)
    llm_weight = config.get("llm_weight", 0.7)

    if llm_result and llm_result.get("score") is not None:
        try:
            llm_score = float(llm_result["score"]) * 10
            final_score = text_analysis["score"] * algo_weight + llm_score * llm_weight
        except (ValueError, TypeError):
            final_score = text_analysis["score"]
    else:
        final_score = text_analysis["score"]

    return {
        "score": round(min(100, max(0, final_score)), 1),
        "text_analysis": text_analysis,
        "llm_score": llm_result.get("score") if llm_result else None,
        "llm_observations": llm_result.get("observations", []) if llm_result else [],
        "llm_issues": llm_result.get("issues", []) if llm_result else [],
        "quality_band": _get_band(final_score, config),
    }


def _analyze_text_from_xml(screenshots: List[Dict], config: Dict) -> Dict[str, Any]:
    """Extract and analyze text content from UI XML files."""
    all_texts = []
    screens_with_text = 0
    total_screens = 0
    label_count = 0
    empty_label_count = 0

    for s in screenshots[:20]:
        total_screens += 1
        xml_path = s.get("xml_path") if isinstance(s, dict) else None

        if not xml_path or not os.path.exists(xml_path):
            continue

        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
            screen_texts = []

            def walk(elem):
                nonlocal label_count, empty_label_count
                text = (elem.attrib.get("text", "") or "").strip()
                desc = (elem.attrib.get("content-desc", "") or "").strip()
                clickable = elem.attrib.get("clickable", "false") == "true"

                if clickable:
                    label_count += 1
                    if not text and not desc:
                        empty_label_count += 1

                if text:
                    screen_texts.append(text)
                if desc:
                    screen_texts.append(desc)

                for child in elem:
                    walk(child)

            walk(root)

            if screen_texts:
                screens_with_text += 1
                all_texts.extend(screen_texts)

        except Exception as e:
            logger.warning(f"Error parsing XML: {e}")

    if not all_texts:
        return {"score": 50, "detail": "No text content found"}

    # Simple heuristics for content quality
    # 1. Text coverage: what % of screens have text?
    text_coverage = screens_with_text / max(total_screens, 1) * 100

    # 2. Label completeness: are interactive elements labeled?
    label_completeness = ((label_count - empty_label_count) / max(label_count, 1)) * 100

    # 3. Average text length (very short or very long text is bad)
    avg_len = sum(len(t) for t in all_texts) / max(len(all_texts), 1)
    length_score = 100 if 5 <= avg_len <= 100 else max(0, 100 - abs(avg_len - 50))

    score = text_coverage * 0.3 + label_completeness * 0.4 + length_score * 0.3

    return {
        "score": round(min(100, max(0, score)), 1),
        "total_screens": total_screens,
        "screens_with_text": screens_with_text,
        "text_coverage_pct": round(text_coverage, 1),
        "total_text_elements": len(all_texts),
        "label_count": label_count,
        "unlabeled_interactive": empty_label_count,
        "label_completeness_pct": round(label_completeness, 1),
    }


def _get_band(score, config) -> str:
    bands = config.get("quality_bands", {})
    if score >= bands.get("excellent", 85):
        return "Excellent"
    elif score >= bands.get("good", 70):
        return "Good"
    elif score >= bands.get("fair", 55):
        return "Fair"
    return "Poor"
