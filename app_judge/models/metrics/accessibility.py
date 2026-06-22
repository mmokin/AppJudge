#!/usr/bin/env python3
"""Accessibility scoring from contrast checks, Scanner/ATF data and LLM output."""

import logging
from typing import Dict, Any, List, Optional

from app_judge.models.color_analysis import (
    extract_text_colors,
    calculate_contrast_ratio,
    extract_dominant_colors
)
from app_judge.models.metrics.config import get_config

logger = logging.getLogger(__name__)


def analyze_accessibility(screenshots: List[Dict],
                          atf_results: Dict = None,
                          llm_result: Dict = None) -> Dict[str, Any]:
    """
    Analyze accessibility across three sources:
    1. Programmatic WCAG contrast checks
    2. Google ATF results (if available)
    3. LLM accessibility assessment (if available)

    Args:
        screenshots: List of dicts with 'path' and optional 'xml_path'
        atf_results: Optional parsed ATF results
        llm_result: Optional LLM assessment result

    Returns:
        Dict with score (0-100), sub-scores, and detailed issue list
    """
    config = get_config().get("accessibility", {})

    wcag = _analyze_wcag_contrast(screenshots, config)

    atf = _process_atf_results(atf_results, config) if atf_results else None

    wcag_weight = config.get("wcag_weight", 0.3)
    atf_weight = config.get("atf_weight", 0.3) if atf else 0.0
    llm_weight = config.get("llm_weight", 0.4) if llm_result else 0.0

    total_weight = wcag_weight + atf_weight + llm_weight
    if total_weight == 0:
        total_weight = 1.0

    score = wcag["score"] * (wcag_weight / total_weight)

    if atf:
        score += atf["score"] * (atf_weight / total_weight)

    if llm_result and llm_result.get("score") is not None:
        try:
            llm_score = float(llm_result["score"]) * 10
            score += llm_score * (llm_weight / total_weight)
        except (ValueError, TypeError):
            pass

    all_issues = wcag.get("issues", [])
    if atf:
        all_issues.extend(atf.get("issues", []))
    if llm_result:
        all_issues.extend(llm_result.get("issues", []))

    return {
        "score": round(min(100, max(0, score)), 1),
        "wcag_analysis": wcag,
        "atf_analysis": atf,
        "llm_score": llm_result.get("score") if llm_result else None,
        "all_issues": all_issues,
        "issue_count": len(all_issues),
        "quality_band": _get_band(score, config),
    }


def _analyze_wcag_contrast(screenshots: List[Dict], config: Dict) -> Dict[str, Any]:
    """Programmatic WCAG contrast ratio analysis."""
    total_checks = 0
    aa_pass = 0
    aaa_pass = 0
    fail_count = 0
    issues = []

    for i, s in enumerate(screenshots[:20]):
        path = s["path"] if isinstance(s, dict) else s
        contrast_checks = extract_text_colors(path)

        for check in contrast_checks:
            total_checks += 1
            result = check.get("contrast_result", {})
            ratio = result.get("ratio", 0)

            if result.get("wcag_aaa_normal"):
                aaa_pass += 1
                aa_pass += 1
            elif result.get("wcag_aa_normal"):
                aa_pass += 1
            else:
                fail_count += 1
                issues.append({
                    "type": "contrast",
                    "element_description": check.get("element_id", "text element"),
                    "severity": "ERROR" if ratio < 3.0 else "WARNING",
                    "wcag_criterion": "1.4.3 Contrast (Minimum)",
                    "description": f"Contrast ratio {ratio}:1 fails WCAG AA (needs 4.5:1)",
                    "screen_index": i + 1,
                    "source": "programmatic"
                })

    if total_checks == 0:
        return {"score": 50, "detail": "No contrast data available", "issues": []}

    aa_ratio = aa_pass / total_checks
    aaa_ratio = aaa_pass / total_checks

    penalty = config.get("penalty_weight", 0.5)
    score = max(0, 100 * (aaa_ratio - penalty * (1 - aa_ratio)))

    return {
        "score": round(min(100, max(0, score)), 1),
        "total_checks": total_checks,
        "wcag_aa_pass_rate": round(aa_ratio * 100, 1),
        "wcag_aaa_pass_rate": round(aaa_ratio * 100, 1),
        "fail_count": fail_count,
        "issues": issues,
    }


def _process_atf_results(atf_results: Dict, config: Dict) -> Dict[str, Any]:
    """Process Google ATF accessibility scan results."""
    if not atf_results or "issues" not in atf_results:
        return None

    severity_weights = config.get("atf_severity_weights", {
        "ERROR": 1.0, "WARNING": 0.5, "INFO": 0.1
    })

    issues = atf_results["issues"]
    total_penalty = 0.0
    formatted_issues = []

    for issue in issues:
        severity = issue.get("severity", "WARNING")
        weight = severity_weights.get(severity, 0.5)
        total_penalty += weight

        formatted_issues.append({
            "type": issue.get("check_class", "unknown"),
            "element_description": issue.get("element", "unknown element"),
            "severity": severity,
            "wcag_criterion": issue.get("wcag_criterion", ""),
            "description": issue.get("message", ""),
            "source": "atf"
        })

    score = max(0, 100 - total_penalty * 5)

    return {
        "score": round(score, 1),
        "issue_count": len(issues),
        "issues": formatted_issues,
    }


def _get_band(score, config) -> str:
    bands = config.get("quality_bands", {})
    if score >= bands.get("excellent", 90):
        return "Excellent"
    elif score >= bands.get("good", 70):
        return "Good"
    elif score >= bands.get("fair", 50):
        return "Fair"
    return "Poor"
