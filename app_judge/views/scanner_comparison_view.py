#!/usr/bin/env python3
"""
App Judge - Scanner Comparison View

Renders the Scanner Comparison tab for the HTML report.
Uses the same CSS classes and variables as the rest of the report.
"""

from typing import Dict, Any, List
import re

from app_judge.views.utils import esc as _esc


def _badge(label: str, color: str, *, title: str = None,
           wrap: bool = False) -> str:
    """Render a small coloured pill badge.

    Single source of truth for the four badge variants used on the Scanner
    Comparison tab (verdict / tool-attribution / attribution / discrepancy-
    type). Consolidating them into one helper keeps the inline style
    consistent and makes design-token migration a single-point change
    rather than four near-identical edits.

    Args:
        label: visible text.
        color: CSS colour value or ``var(...)`` token for the background.
        title: optional tooltip text (used by discrepancy-type badge to
            surface the full internal identifier on hover).
        wrap: when True, the badge grows vertically (up to 2 lines) rather
            than ellipsis-truncating. Used for the discrepancy-type badge
            where labels like ``AJ · LLM pruned (unshared)`` are too long
            for the narrow Type column.
    """
    if wrap:
        # Pill-shape breaks down for multi-line - switch to a rounded rect
        # grows vertically within its cell.
        style = (
            f"display:inline-block;max-width:100%;"
            f"background:{color};color:var(--text-inverted);"
            f"padding:4px 10px;border-radius:var(--radius-sm);"
            f"font-size:0.78em;font-weight:500;line-height:1.35;"
            f"white-space:normal;word-break:break-word;"
        )
    else:
        style = (
            f"background:{color};color:var(--text-inverted);padding:3px 10px;"
            f"border-radius:12px;font-size:0.78em;font-weight:500;white-space:nowrap;"
        )
    title_attr = f' title="{_esc(title)}"' if title else ""
    return f'<span{title_attr} style="{style}">{_esc(label)}</span>'


_VERDICT_COLOURS: Dict[str, tuple] = {
    "true_positive":          ("var(--accent-text-medium)", "True Positive"),
    "false_positive":         ("#ef4444", "False Positive"),
    "false_negative":         ("#f59e0b", "False Negative"),
    "measurement_difference": ("var(--text-secondary)", "Measurement Diff"),
}

_TOOL_COLOURS: Dict[str, str] = {
    "scanner":    "#3b82f6",
    "app_judge":  "#10b981",
    "both":       "var(--text-secondary)",
    "neither":    "#ef4444",
}

_TOOL_LABELS: Dict[str, str] = {
    "scanner": "Scanner",
    "app_judge": "App Judge",
    "both": "Both",
    "neither": "Neither",
}

_RECOMMENDATION_LABELS: Dict[str, str] = {
    "scanner": "Use Scanner",
    "app_judge": "Use App Judge",
    "both_reliable": "Both reliable",
    "mixed": "Mixed",
}

# (colour, readable label) per internal type. Source-coded: blue tones for
# AJ-found, red/orange for Scanner-found, slate for coverage-gap / pruning.
_DISCREPANCY_COLOURS: Dict[str, tuple] = {
    "aj_only_shared":          ("#3b82f6", "AJ only (shared)"),
    "aj_only_unshared":        ("#6366f1", "AJ only (unshared)"),
    "aj_only_scroll_gap":      ("#64748b", "AJ only (scroll gap)"),
    "aj_llm_pruned":           ("#f59e0b", "AJ · LLM pruned (shared)"),
    "aj_llm_pruned_unshared":  ("#f59e0b", "AJ · LLM pruned (unshared)"),
    "scanner_only_shared":     ("#ef4444", "Scanner only (shared)"),
    "scanner_only_unshared":   ("#dc2626", "Scanner only (unshared)"),
    "scanner_only_scroll_gap": ("#64748b", "Scanner only (scroll gap)"),
}


def _verdict_badge(verdict: str) -> str:
    color, label = _VERDICT_COLOURS.get(verdict, ("var(--text-secondary)", verdict))
    return _badge(label, color)


def _tool_badge(tool: str) -> str:
    color = _TOOL_COLOURS.get(tool, "var(--text-secondary)")
    return _badge(_tool_label(tool), color)


def _tool_label(tool: str) -> str:
    return _TOOL_LABELS.get(tool, str(tool).replace("_", " ").title())


def _recommendation_label(rec: str) -> str:
    return _RECOMMENDATION_LABELS.get(rec, str(rec).replace("_", " ").title())


def _discrepancy_type_badge(discrepancy_type: str) -> str:
    """Discrepancy-type badge with hover-tooltip + ellipsis truncation.

    The discrepancy_type field encodes source tool, screen scope and
    pre-judgement state. The tooltip surfaces the full raw identifier.
    """
    color, label = _DISCREPANCY_COLOURS.get(
        discrepancy_type,
        ("var(--text-secondary)", discrepancy_type.replace("_", " ")),
    )
    return _badge(label, color, title=discrepancy_type, wrap=True)


# Mapping of Android class names to human-friendly display labels.
# Used by _display_label to prefix the Element cell with WHAT kind of
# widget the issue is attached to (button / image / text / etc.) rather
# than leaving the reader to infer from bare bounds coordinates or text
# content. Class information is extracted from the issue's ``message`` or
# ``element`` field - it's almost always present in programmatic-check
# messages ("This interactive ImageView element has no content description…").
_ANDROID_CLASS_DISPLAY = {
    "Button": "Button",
    "ImageButton": "Image button",
    "ImageView": "Image",
    "TextView": "Text",
    "EditText": "Input",
    "CheckBox": "Checkbox",
    "Switch": "Toggle",
    "RadioButton": "Radio",
    "AutoCompleteTextView": "Search input",
    "Spinner": "Dropdown",
    "WebView": "Web view",
    "RecyclerView": "List",
    "ListView": "List",
    "ScrollView": "Scroll area",
    "Toolbar": "Toolbar",
    "LinearLayout": "Layout",
    "RelativeLayout": "Layout",
    "FrameLayout": "Layout",
    "ConstraintLayout": "Layout",
    "View": "View",
    "ViewGroup": "View group",
    "LinearLayoutCompat": "Layout",
}


def _display_label(issue: Dict[str, Any]) -> str:
    """Human-friendly identifier for an issue's target element.

    Priority:
      1. Resource-id (prefixed with class if message gives a hint)
      2. Visible text (prefixed with class if known; truncated for display)
      3. Bounds coordinates (with class prefix if known, formatted readably)
      4. ``(unidentified element)`` as last resort.

    Replaces the old raw-text Element column where rows like ``[11]``,
    ``[456,2148][498,2274]``, or ``Google Chrome`` left readers guessing
    whether the target was a link, a button, a citation marker, or an
    unlabelled overlay dot.
    """
    eid = (issue.get("element_id") or "").strip()
    elem = (issue.get("element") or "").strip()
    bounds = (issue.get("bounds") or "").strip()
    message = issue.get("message") or ""

    cls = None
    classes_pattern = r"\b(" + "|".join(_ANDROID_CLASS_DISPLAY.keys()) + r")\b"
    m = re.search(classes_pattern, message)
    if m:
        cls = _ANDROID_CLASS_DISPLAY[m.group(1)]
    elif "clickable" in message.lower():
        cls = "Clickable"

    # Detect whether elem is really raw bounds (the unhelpful case).
    elem_looks_like_bounds = bool(re.match(r"^\[\d+,\d+\]\[\d+,\d+\]$", elem))

    if eid:
        return f"{cls}: {eid}" if cls else eid

    if elem and not elem_looks_like_bounds:
        truncated = elem if len(elem) <= 40 else elem[:40] + "…"
        return f'{cls}: "{truncated}"' if cls else f'"{truncated}"'

    if bounds:
        m2 = re.match(r"^\[(\d+),(\d+)\]\[(\d+),(\d+)\]$", bounds)
        coords = (f"({m2.group(1)},{m2.group(2)})–({m2.group(3)},{m2.group(4)})"
                  if m2 else bounds)
        return f"{cls} @ {coords}" if cls else f"at {coords}"

    return "(unidentified element)"


_ATTRIBUTION_COLOURS: Dict[str, str] = {
    "app_judge_limitation":              "#f59e0b",
    "scanner_limitation":                "#3b82f6",
    "measurement_difference":            "var(--text-secondary)",
    "both_correct_different_thresholds": "#10b981",
    "mixed":                             "var(--accent-text-medium)",
}


def _attribution_badge(attr: str) -> str:
    color = _ATTRIBUTION_COLOURS.get(attr, "var(--text-secondary)")
    return _badge(attr.replace("_", " ").title(), color)


def _safe_metric(summary: Dict[str, Any], key: str, default=0):
    value = summary.get(key, default)
    return default if value is None else value


def _render_key_metrics(summary: Dict[str, Any], dedup_info: Dict[str, Any]) -> str:
    """Render the Scanner validation metrics before the long interpretation.

    This tab is primarily an evaluation/testing surface for RQ2, so the
    first viewport should show the measured agreement numbers before the
    LLM-written narrative explains them.
    """
    parts = ['<div class="dashboard-grid">']
    parts.append('<div class="dashboard-card span-12">')
    parts.append('<div class="card-header"><h3 class="card-title">'
                 '<svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">'
                 '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" '
                 'd="M9 19v-6a2 2 0 00-2 2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />'
                 '</svg>Scanner Baseline Metrics</h3></div>')
    parts.append(
        '<p style="color:var(--text-secondary);font-size:0.92em;margin-bottom:1rem;line-height:1.6;">'
        'Testing surface for RQ2: this compares App Judge accessibility findings against '
        'Google Accessibility Scanner on the overlapping screens and check classes. It is a '
        'validation baseline, not a replacement for App Judge scoring.</p>'
    )

    if dedup_info and dedup_info.get("skipped_duplicates", 0) > 0:
        parts.append(f'<p style="color:var(--text-secondary);font-size:0.9em;margin-bottom:1rem;">'
                     f'Analysed {dedup_info.get("unique_files", 0)} unique Scanner screens from '
                     f'{dedup_info.get("total_files", 0)} reports '
                     f'({dedup_info.get("skipped_duplicates", 0)} duplicates removed by screenshot hash).</p>')

    precision = float(_safe_metric(summary, "precision", 0) or 0)
    recall = float(_safe_metric(summary, "recall", 0) or 0)
    f1 = float(_safe_metric(summary, "f1", 0) or 0)

    parts.append('<div class="statistics-grid">')
    parts.append(_stat_card("Agreed", _safe_metric(summary, "true_positives", 0), "#10b981"))
    parts.append(_stat_card("App Judge Additional", _safe_metric(summary, "false_positives", 0), "var(--accent-text-medium)"))
    parts.append(_stat_card("Scanner Additional", _safe_metric(summary, "false_negatives", 0), "#f59e0b"))
    parts.append(_stat_card("Precision", f"{precision:.3f}", "#3b82f6"))
    parts.append(_stat_card("Recall", f"{recall:.3f}", "#3b82f6"))
    parts.append(_stat_card("F1 Score", f"{f1:.3f}", "#3b82f6"))
    parts.append('</div>')

    parts.append('<div class="statistics-grid" style="margin-top:var(--card-gap);">')
    parts.append(_stat_card("Total App Judge Issues", _safe_metric(summary, "total_aj_issues", 0)))
    parts.append(_stat_card("Total Scanner Issues", _safe_metric(summary, "total_scanner_issues", 0)))
    parts.append(_stat_card("Shared Screens", _safe_metric(summary, "shared_screens", 0), "#10b981"))
    parts.append(_stat_card("App Judge-only Screens", _safe_metric(summary, "aj_only_screens", 0)))
    parts.append(_stat_card("Scanner-only Screens", _safe_metric(summary, "scanner_only_screens", 0)))
    parts.append('</div>')
    parts.append('</div></div>')
    return "\n".join(parts)


def _normalise_exec_summary(exec_summary: str, summary: Dict[str, Any],
                            per_check_rec: Dict[str, Any]) -> str:
    """Correct known LLM wording drift without touching stored metrics.

    The comparison LLM can occasionally invert the contrast interpretation in
    prose. If the raw table says App Judge reported far more TextContrastCheck
    issues and the per-check recommendation prefers Scanner, the safe
    interpretation is that App Judge may over-flag screenshot-crop contrast
    while Scanner acts as the conservative verifier.
    """
    text = str(exec_summary or "")
    pcc = summary.get("per_check_counts", {}) or {}
    text_counts = pcc.get("TextContrastCheck", {}) or {}
    aj_count = text_counts.get("aj", 0) or 0
    scanner_count = text_counts.get("scanner", 0) or 0
    rec = per_check_rec.get("TextContrastCheck")
    if aj_count > scanner_count and rec == "scanner":
        text = _normalise_text_contrast_wording(text)
    return text


def _normalise_text_contrast_wording(text: str) -> str:
    return str(text or "").replace(
        "The pattern described in the analysis suggests Scanner over-flags "
        "borderline or mis-sampled contrast, while App Judge tends to reserve "
        "this check for clearly low-contrast controls.",
        "The pattern described in the analysis suggests App Judge may over-flag "
        "some borderline or screenshot-crop contrast cases, while Scanner is the "
        "more conservative verifier for this check.",
    ).replace(
        "Scanner over-flags borderline or mis-sampled text contrast, while App Judge "
        "only flags clearly low-contrast large-text controls and buttons.",
        "App Judge may over-flag borderline or screenshot-crop text contrast, while "
        "Scanner is the more conservative verifier for large-text controls and buttons.",
    )


def render_scanner_comparison(comparison_results: Dict[str, Any]) -> str:
    """Render the Scanner Comparison tab HTML."""
    if not comparison_results:
        return """
        <div class="dashboard-grid">
            <div class="dashboard-card span-12 scanner-empty-state">
                <h3 class="card-title">Scanner Comparison</h3>
                <p class="scanner-empty-text">
                    No Google Accessibility Scanner baseline data was provided for this run,
                    so no comparison table is available.
                </p>
                <p class="scanner-empty-hint">
                    To enable this tab, collect a Scanner walkthrough for the app (a ZIP of
                    <code>reportN.txt</code> + <code>screenN.png</code> pairs) and pass its
                    path on the CLI: <code>python -m app_judge &lt;exploration_dir&gt; --scanner &lt;scanner_dir&gt;</code>.
                </p>
                <p class="scanner-empty-hint">
                    Scanner comparison is how App Judge's accessibility findings are
                    validated against a deterministic baseline — the Evaluation chapter's
                    RQ2 figures come from this tab. Runs without it stand on their own
                    algorithmic + LLM findings only.
                </p>
            </div>
        </div>
        """

    summary = comparison_results.get("summary", {})
    per_check = comparison_results.get("per_check_analysis", {})
    audit = comparison_results.get("agreed_audit", {})
    unshared = comparison_results.get("unshared_screen_analysis", {})
    exec_summary = comparison_results.get("executive_summary", "")
    key_findings = comparison_results.get("key_findings", [])
    tool_strengths = comparison_results.get("tool_strengths", {})
    tool_weaknesses = comparison_results.get("tool_weaknesses", {})
    per_check_rec = comparison_results.get("per_check_recommendation", {})
    dedup_info = comparison_results.get("dedup_info", {})
    exec_summary = _normalise_exec_summary(exec_summary, summary, per_check_rec)

    parts = []
    parts.append(_render_key_metrics(summary, dedup_info))

    # ── Section 1: Executive Summary ──
    parts.append('<div class="dashboard-grid" style="margin-top:var(--card-gap);">')
    parts.append('<div class="dashboard-card span-12">')
    parts.append('<div class="card-header"><h3 class="card-title">'
                 '<svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">'
                 '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" '
                 'd="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4" />'
                 '</svg>Scanner Baseline Interpretation</h3></div>')
    if exec_summary:
        paragraphs = [p.strip() for p in str(exec_summary).split("\n\n") if p.strip()]
        for para in paragraphs[:2]:
            parts.append(f'<p style="line-height:1.7;margin-bottom:1rem;color:var(--text-primary);">{_esc(para)}</p>')
        if len(paragraphs) > 2:
            parts.append('<details style="margin-top:0.5rem;">')
            parts.append('<summary style="cursor:pointer;color:var(--accent-text-dark);font-weight:600;">'
                         'Read detailed interpretation</summary>')
            parts.append('<div style="margin-top:1rem;">')
            for para in paragraphs[2:]:
                parts.append(f'<p style="line-height:1.7;margin-bottom:1rem;color:var(--text-primary);">{_esc(para)}</p>')
            parts.append('</div></details>')

    if key_findings:
        parts.append('<div class="recommendation-card" style="margin-top:1rem;">')
        parts.append('<h4 class="recommendation-title">Key Findings</h4>')
        parts.append('<ul class="recommendation-list">')
        for f in key_findings:
            parts.append(f'<li>{_esc(f)}</li>')
        parts.append('</ul></div>')

    if tool_strengths or tool_weaknesses:
        parts.append('<div class="dashboard-grid" style="margin-top:1.5rem;">')
        for tool, strengths in tool_strengths.items():
            parts.append('<div class="dashboard-card span-6" style="border-left:4px solid #10b981;">')
            parts.append(f'<h4 style="color:var(--accent-text-dark);margin-bottom:0.75rem;">{_esc(_tool_label(tool))} — Strengths</h4>')
            parts.append('<ul style="margin-left:1.2rem;line-height:1.8;">')
            for s in strengths:
                parts.append(f'<li style="color:var(--text-primary);">{_esc(s)}</li>')
            parts.append('</ul></div>')
        for tool, weaknesses in tool_weaknesses.items():
            parts.append('<div class="dashboard-card span-6" style="border-left:4px solid #ef4444;">')
            parts.append(f'<h4 style="color:var(--accent-text-dark);margin-bottom:0.75rem;">{_esc(_tool_label(tool))} — Weaknesses</h4>')
            parts.append('<ul style="margin-left:1.2rem;line-height:1.8;">')
            for w in weaknesses:
                parts.append(f'<li style="color:var(--text-primary);">{_esc(w)}</li>')
            parts.append('</ul></div>')
        parts.append('</div>')  # close inner grid

    parts.append('</div></div>')  # close card + grid

    # ── Section 2: Per-Check-Type Analysis ──
    parts.append('<div class="dashboard-grid" style="margin-top:var(--card-gap);">')
    parts.append('<div class="dashboard-card span-12">')
    parts.append('<div class="card-header"><h3 class="card-title">'
                 '<svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">'
                 '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" '
                 'd="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />'
                 '</svg>Per-Check-Type Analysis</h3></div>')

    # Summary table
    pcc = summary.get("per_check_counts", {})
    if pcc:
        parts.append('<table class="comparison-table" style="margin-bottom:1.5rem;">')
        parts.append('<thead><tr>')
        parts.append('<th>Check Type</th>')
        parts.append('<th style="text-align:right;">App Judge</th>')
        parts.append('<th style="text-align:right;">Scanner</th>')
        parts.append('<th style="text-align:right;">Matched</th>')
        parts.append('<th>Recommendation</th>')
        parts.append('</tr></thead><tbody>')
        for check, counts in sorted(pcc.items()):
            rec = per_check_rec.get(check, "")
            parts.append(f'<tr>')
            parts.append(f'<td>{_esc(check)}</td>')
            parts.append(f'<td style="text-align:right;">{counts.get("aj", 0)}</td>')
            parts.append(f'<td style="text-align:right;">{counts.get("scanner", 0)}</td>')
            parts.append(f'<td style="text-align:right;">{counts.get("matched", 0)}</td>')
            parts.append(f'<td style="color:var(--color-text-muted);">{_esc(_recommendation_label(rec))}</td>')
            parts.append('</tr>')
        parts.append('</tbody></table>')

    # Detailed per-check cards
    for check_class, analysis in sorted(per_check.items()):
        attribution = analysis.get("attribution", "")
        discrepancy_count = analysis.get("total_discrepancies", 0)
        parts.append(f'<details style="margin-bottom:12px;border:1px solid var(--border-color);border-radius:var(--card-radius);overflow:hidden;">')
        parts.append(f'<summary style="padding:14px 16px;cursor:pointer;background:var(--accent-bg-light);'
                     f'font-weight:600;font-family: var(--font-display);font-size:0.95em;'
                     f'color:var(--accent-text-dark);display:flex;align-items:center;gap:8px;flex-wrap:wrap;">')
        parts.append(f'{_esc(check_class)} — {discrepancy_count} discrepancies ')
        if attribution:
            parts.append(_attribution_badge(attribution))
        parts.append('</summary>')
        parts.append('<div style="padding:16px;">')

        # Richer narrative summary for the per-check comparison.
        evidence_summary = analysis.get("evidence_summary")
        if evidence_summary:
            evidence_summary = _normalise_text_contrast_wording(evidence_summary)
            parts.append(f'<blockquote style="border-left:4px solid var(--accent-text-medium);padding:12px 16px;'
                         f'margin:0 0 12px 0;background:var(--accent-bg-light);border-radius:0 6px 6px 0;">')
            parts.append(f'<em style="color:var(--text-primary);line-height:1.6;">{_esc(evidence_summary)}</em></blockquote>')
        if analysis.get("pattern"):
            pattern = _normalise_text_contrast_wording(analysis["pattern"])
            parts.append(f'<p style="margin-bottom:0.75rem;line-height:1.6;"><strong>Pattern:</strong> {_esc(pattern)}</p>')

        # Issues table
        issues_detail = analysis.get("issues_detail", [])
        if issues_detail:
            display_issues = issues_detail[:50]
            overflow_count = len(issues_detail) - len(display_issues)

            parts.append('<table class="comparison-table" style="table-layout:fixed;margin-top:12px;">')
            parts.append('<colgroup>')
            # Widened Element (class-prefixed display_label) and Type (readable
            # badge) columns; tightened Verdict / Tool (short pills fit fine);
            # Justification still dominant.
            parts.append('<col style="width:22%">')
            parts.append('<col style="width:18%">')
            parts.append('<col style="width:10%">')
            parts.append('<col style="width:10%">')
            parts.append('<col style="width:40%">')
            parts.append('</colgroup>')
            parts.append('<thead><tr>')
            parts.append('<th>Element</th>')
            parts.append('<th>Type</th>')
            parts.append('<th>Verdict</th>')
            parts.append('<th>Correct Tool</th>')
            parts.append('<th>Justification</th>')
            parts.append('</tr></thead><tbody>')

            for item in display_issues:
                iss = item.get("issue", {})
                v = item.get("verdict", {})
                parts.append('<tr>')
                parts.append(f'<td>{_esc(_display_label(iss))}</td>')
                parts.append(f'<td>{_discrepancy_type_badge(item.get("discrepancy_type", ""))}</td>')
                parts.append(f'<td>{_verdict_badge(v.get("verdict", ""))}</td>')
                parts.append(f'<td>{_tool_badge(v.get("correct_tool", ""))}</td>')
                parts.append(f'<td style="line-height:1.5;">{_esc(v.get("justification", ""))}</td>')
                parts.append('</tr>')

            parts.append('</tbody></table>')

            if overflow_count > 0:
                parts.append(f'<p style="color:var(--text-subtle);font-size:0.85em;margin-top:8px;font-style:italic;">'
                             f'Showing 50 of {len(issues_detail)} issues. {overflow_count} more not displayed.</p>')

        parts.append('</div></details>')

    parts.append('</div></div>')  # close card + grid

    # ── Section 4: Screen Coverage ──
    parts.append('<div class="dashboard-grid" style="margin-top:var(--card-gap);">')
    parts.append('<div class="dashboard-card span-12">')
    parts.append('<div class="card-header"><h3 class="card-title">'
                 '<svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">'
                 '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" '
                 'd="M4 5a1 1 0 011-1h14a1 1 0 011 1v2a1 1 0 01-1 1H5a1 1 0 01-1-1V5zM4 13a1 1 0 011-1h6a1 1 0 011 1v6a1 1 0 01-1 1H5a1 1 0 01-1-1v-6zM16 13a1 1 0 011-1h2a1 1 0 011 1v6a1 1 0 01-1 1h-2a1 1 0 01-1-1v-6z" />'
                 '</svg>Screen Coverage Analysis</h3></div>')

    parts.append('<div class="statistics-grid" style="margin-bottom:1.5rem;">')
    parts.append(_stat_card("Shared Screens", summary.get("shared_screens", 0), "#10b981"))
    parts.append(_stat_card("Scanner-Only", summary.get("scanner_only_screens", 0), "#f59e0b"))
    parts.append(_stat_card("AJ-Only", summary.get("aj_only_screens", 0), "#3b82f6"))
    parts.append('</div>')

    scanner_only_screens = unshared.get("scanner_only_screens", [])
    aj_only_screens = unshared.get("aj_only_screens", [])

    if scanner_only_screens:
        parts.append('<details style="margin-bottom:12px;border:1px solid var(--border-color);border-radius:var(--card-radius);overflow:hidden;">')
        parts.append(f'<summary style="padding:14px 16px;cursor:pointer;background:#fff8e1;border-left:4px solid #f59e0b;'
                     f'font-weight:600;color:var(--accent-text-dark);">')
        parts.append(f'Scanner-Only Screens ({len(scanner_only_screens)} screens, '
                     f'{sum(s.get("issue_count", 0) for s in scanner_only_screens)} issues)')
        parts.append('</summary><div style="padding:16px;">')
        for s in scanner_only_screens:
            parts.append(f'<div style="margin-bottom:10px;padding:12px;background:var(--panel-bg);border-radius:8px;border:1px solid var(--border-color);">')
            parts.append(f'<strong style="color:var(--accent-text-dark);">Screen {s.get("screen_num", "?")}</strong>'
                         f'<span style="color:var(--text-secondary);margin-left:8px;">{s.get("issue_count", 0)} issues</span>')
            if s.get("llm_assessment"):
                parts.append(f'<p style="margin:8px 0 0;font-size:0.9em;line-height:1.5;color:var(--text-primary);">{_esc(s["llm_assessment"])}</p>')
            parts.append('</div>')
        parts.append('</div></details>')

    if aj_only_screens:
        parts.append('<details style="margin-bottom:12px;border:1px solid var(--border-color);border-radius:var(--card-radius);overflow:hidden;">')
        parts.append(f'<summary style="padding:14px 16px;cursor:pointer;background:var(--accent-bg-light);border-left:4px solid var(--accent-text-medium);'
                     f'font-weight:600;color:var(--accent-text-dark);">')
        parts.append(f'AJ-Only Screens ({len(aj_only_screens)} screens, '
                     f'{sum(s.get("issue_count", 0) for s in aj_only_screens)} issues)')
        parts.append('</summary><div style="padding:16px;">')
        for s in aj_only_screens:
            parts.append(f'<div style="margin-bottom:10px;padding:12px;background:var(--panel-bg);border-radius:8px;border:1px solid var(--border-color);">')
            parts.append(f'<strong style="color:var(--accent-text-dark);">Screen {s.get("screen_index", "?")}</strong>'
                         f'<span style="color:var(--text-secondary);margin-left:8px;">{s.get("issue_count", 0)} issues</span>')
            if s.get("llm_assessment"):
                parts.append(f'<p style="margin:8px 0 0;font-size:0.9em;line-height:1.5;color:var(--text-primary);">{_esc(s["llm_assessment"])}</p>')
            parts.append('</div>')
        parts.append('</div></details>')

    parts.append('</div></div>')  # close card + grid

    # ── Section 5: Agreed Issues Audit ──
    if audit and audit.get("sampled", 0) > 0:
        parts.append('<div class="dashboard-grid" style="margin-top:var(--card-gap);">')
        parts.append('<div class="dashboard-card span-12">')
        parts.append('<div class="card-header"><h3 class="card-title">'
                     '<svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">'
                     '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" '
                     'd="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />'
                     '</svg>Agreed Issues Audit</h3></div>')
        parts.append(f'<p style="margin-bottom:1rem;line-height:1.6;">Spot-checked <strong>{audit["sampled"]}</strong> agreed issues: '
                     f'<span style="color:#10b981;font-weight:600;">{audit.get("confirmed_correct", 0)}</span> confirmed correct, '
                     f'<span style="color:#ef4444;font-weight:600;">{audit.get("flagged", 0)}</span> flagged for review.</p>')

        details = audit.get("details", [])
        if details:
            parts.append('<details style="border:1px solid var(--border-color);border-radius:var(--card-radius);overflow:hidden;">')
            parts.append('<summary style="padding:14px 16px;cursor:pointer;background:var(--accent-bg-light);'
                         'font-weight:600;color:var(--accent-text-dark);">View audit details</summary>')
            parts.append('<div style="padding:16px;">')
            parts.append('<table style="width:100%;border-collapse:collapse;font-size:0.9em;">')
            parts.append('<thead><tr style="background:var(--accent-bg-light);">')
            parts.append('<th style="padding:8px;border-bottom:2px solid var(--border-color);text-align:left;color:var(--accent-text-dark);">#</th>')
            parts.append('<th style="padding:8px;border-bottom:2px solid var(--border-color);text-align:left;color:var(--accent-text-dark);">Confirmed</th>')
            parts.append('<th style="padding:8px;border-bottom:2px solid var(--border-color);text-align:left;color:var(--accent-text-dark);">Note</th>')
            parts.append('</tr></thead><tbody>')
            for d in details:
                confirmed = d.get("confirmed", False)
                badge = ('<span style="color:#10b981;font-weight:600;">Confirmed</span>' if confirmed
                         else '<span style="color:#ef4444;font-weight:600;">Flagged</span>')
                parts.append(f'<tr><td style="padding:8px;border-bottom:1px solid var(--border-color);">{d.get("issue_id", "")}</td>')
                parts.append(f'<td style="padding:8px;border-bottom:1px solid var(--border-color);">{badge}</td>')
                parts.append(f'<td style="padding:8px;border-bottom:1px solid var(--border-color);word-break:break-word;line-height:1.5;">{_esc(d.get("note", ""))}</td></tr>')
            parts.append('</tbody></table>')
            parts.append('</div></details>')

        parts.append('</div></div>')  # close card + grid

    # ── Model info ──
    model_used = comparison_results.get("model_used", "")
    if model_used:
        parts.append(f'<p style="color:var(--text-subtle);font-size:0.85em;text-align:right;margin-top:1rem;">LLM Judge: {_esc(model_used)}</p>')

    return "\n".join(parts)


def _stat_card(label: str, value, color: str = "var(--accent-text-medium)") -> str:
    """Render a stat card using the report's existing CSS classes."""
    return (f'<div class="stat-card">'
            f'<h4>{_esc(label)}</h4>'
            f'<div class="stat-value" style="color:{color};">{_esc(str(value))}</div>'
            f'</div>')
