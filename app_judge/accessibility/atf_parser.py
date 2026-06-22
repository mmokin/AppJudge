#!/usr/bin/env python3
"""
App Judge - ATF Parser

Parses Google Accessibility Test Framework results into structured format
compatible with App Judge's accessibility metric.
"""

import logging
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)

# ATF check class to WCAG criterion mapping
ATF_TO_WCAG = {
    "TouchTargetSizeCheck": "2.5.5 Target Size",
    "TextContrastCheck": "1.4.3 Contrast (Minimum)",
    "ImageContrastCheck": "1.4.11 Non-text Contrast",
    "SpeakableTextPresentCheck": "1.1.1 Non-text Content",
    "EditableContentDescCheck": "1.3.1 Info and Relationships",
    "DuplicateSpeakableTextCheck": "1.3.1 Info and Relationships",
    "ClickableSpanCheck": "2.1.1 Keyboard",
    "DuplicateClickableBoundsCheck": "2.4.4 Link Purpose",
    "LinkPurposeUnclearCheck": "2.4.4 Link Purpose",
    "TraversalOrderCheck": "2.4.3 Focus Order",
    "ClassNameCheck": "4.1.2 Name, Role, Value",
    "TextSizeCheck": "1.4.4 Resize Text",
}

SEVERITY_MAP = {
    "ERROR": "ERROR",
    "WARNING": "WARNING",
    "INFO": "INFO",
    "NOT_RUN": "INFO",
}


def parse_atf_results(raw_results: Dict) -> Dict[str, Any]:
    """
    Parse raw ATF results into structured format.

    Args:
        raw_results: Raw JSON from ATF runner

    Returns:
        Dict with parsed issues, counts, and severity breakdown
    """
    if not raw_results:
        return {"issues": [], "summary": {}}

    raw_issues = raw_results.get("issues", [])
    parsed_issues = []
    severity_counts = {"ERROR": 0, "WARNING": 0, "INFO": 0}

    for raw in raw_issues:
        parsed = _parse_single_issue(raw)
        if parsed:
            parsed_issues.append(parsed)
            sev = parsed.get("severity", "WARNING")
            severity_counts[sev] = severity_counts.get(sev, 0) + 1


    by_type = {}
    for issue in parsed_issues:
        check = issue.get("check_class", "unknown")
        if check not in by_type:
            by_type[check] = []
        by_type[check].append(issue)

    return {
        "issues": parsed_issues,
        "total_issues": len(parsed_issues),
        "severity_counts": severity_counts,
        "issues_by_type": {k: len(v) for k, v in by_type.items()},
        "screens_checked": raw_results.get("screens_checked", 0),
        "summary": {
            "error_count": severity_counts.get("ERROR", 0),
            "warning_count": severity_counts.get("WARNING", 0),
            "info_count": severity_counts.get("INFO", 0),
        }
    }


def _parse_single_issue(raw: Dict) -> Optional[Dict]:
    """Parse a single ATF issue into structured format."""
    try:
        check_class = raw.get("check_class", raw.get("checkClass", "unknown"))
        severity = SEVERITY_MAP.get(
            raw.get("severity", raw.get("type", "WARNING")),
            "WARNING"
        )


        element = raw.get("element", {})
        if isinstance(element, str):
            element_desc = element
            bounds = ""
            element_id = ""
        else:
            element_desc = element.get("description", element.get("class", "unknown"))
            bounds = element.get("bounds", "")
            element_id = element.get("resourceId", element.get("id", ""))

        return {
            "check_class": check_class,
            "severity": severity,
            "message": raw.get("message", raw.get("msg", "")),
            "element": element_desc,
            "element_id": element_id,
            "bounds": bounds,
            "wcag_criterion": ATF_TO_WCAG.get(check_class, ""),
            "screen_state": raw.get("screen_state", ""),
            "source": "atf"
        }
    except Exception as e:
        logger.warning(f"Error parsing ATF issue: {e}")
        return None


def get_issue_categories(parsed_results: Dict) -> Dict[str, List]:
    """Group parsed issues by WCAG category for analysis."""
    categories = {}
    for issue in parsed_results.get("issues", []):
        wcag = issue.get("wcag_criterion", "Other")
        if not wcag:
            wcag = "Other"
        # Group by WCAG principle (first digit)
        principle = wcag.split(".")[0] if "." in wcag else "Other"
        principle_name = {
            "1": "Perceivable",
            "2": "Operable",
            "3": "Understandable",
            "4": "Robust"
        }.get(principle, "Other")

        if principle_name not in categories:
            categories[principle_name] = []
        categories[principle_name].append(issue)

    return categories
