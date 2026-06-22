#!/usr/bin/env python3
"""Render the Accessibility tab in the HTML report."""

from typing import Dict, List, Any, Optional

from app_judge.views.quality_view import (
    get_quality_band,
    render_dimension_themes,
    render_dimension_summary_and_themes,  # kept for compat with older callers
    render_screen_reference_note,
)
from app_judge.views.utils import esc as _esc


def render_accessibility_assessment(quality_results: Optional[Dict[str, Any]],
                                    analysis_results: Optional[List[Dict[str, Any]]]) -> str:
    """
    Render the Accessibility assessment tab HTML.

    Args:
        quality_results: Full quality results dict with 'dimensions.accessibility'
            containing score, observations, issues, details.
        analysis_results: List of per-screenshot analysis results, each with
            color analysis data including contrast ratios.

    Returns:
        str: HTML for the accessibility tab content.
    """
    if not quality_results:
        return _no_data_message("Accessibility")

    # QualityMetricsAnalyzer uses "metrics" key; LLMAnalyzer uses "dimensions"
    dimensions = quality_results.get("metrics", quality_results.get("dimensions", {}))
    acc_data = dimensions.get("accessibility", {})
    score = acc_data.get("score") or 0
    observations = acc_data.get("llm_observations", acc_data.get("observations", []))
    issues = acc_data.get("llm_issues", acc_data.get("issues", []))
    details = acc_data.get("details", {})

    band_label, band_color, css_class = get_quality_band(score)

    # Contrast summary from the programmatic accessibility pipeline.
    # The per-element contrast sweep in ``color_analysis.extract_element_contrast``
    # stores FAILING checks as TextContrastCheck / ImageContrastCheck entries
    # inside ``quality_results['scanner_all_issues']`` - the passing elements
    # are not separately persisted. The old code looked for a top-level
    # ``contrast_ratio`` key on each analysis_result which was never written
    # anywhere in the pipeline, so the hero consistently showed
    # "No contrast data / 0 passing / 0 failing" regardless of real data.
    all_issues = quality_results.get("scanner_all_issues") or []
    contrast_checks = (TextContrastCheck := "TextContrastCheck", ImageContrastCheck := "ImageContrastCheck")
    contrast_issues = [
        iss for iss in all_issues
        if iss.get("check_class") in contrast_checks
    ]
    wcag_fail = len(contrast_issues)
    affected_screens = {iss.get("screen_index") for iss in contrast_issues if iss.get("screen_index") is not None}
    num_screens = len(analysis_results) if analysis_results else 0
    # Legacy ``contrast_rows`` consumers (per-screen detail table) keep their
    # shape but now aggregate failure count per screen rather than a single
    # ratio - the source data has no reliable per-screen single ratio.
    contrast_rows = []
    if analysis_results:
        for i, result in enumerate(analysis_results):
            screen_fails = [
                iss for iss in contrast_issues
                if iss.get("screen_index") == i + 1
            ]
            if screen_fails:
                import re as _re
                worst = None
                for iss in screen_fails:
                    m = _re.search(r"contrast ratio\s*([\d.]+)\s*:\s*1", iss.get("message", ""))
                    if m:
                        try:
                            r = float(m.group(1))
                        except ValueError:
                            continue
                        if worst is None or r < worst:
                            worst = r
                contrast_rows.append({
                    "index": i + 1,
                    "contrast": round(worst, 2) if worst is not None else None,
                    "passes": False,
                    "image": result.get("screenshot_path") or result.get("image_path") or result.get("path", ""),
                    "fail_count": len(screen_fails),
                })

    summary_text   = acc_data.get("llm_summary") or ""
    observations   = acc_data.get("llm_observations", []) or []
    strengths      = acc_data.get("llm_strengths", []) or []

    # Hero chips - reflect what's actually stored. The programmatic pipeline
    # only persists FAILING contrast checks (as scanner_all_issues entries),
    # so reporting "X passing" would be a guess. Show failure count plus
    # screen coverage instead so the numbers are grounded.
    if wcag_fail == 0 and num_screens > 0:
        chips = [
            (f"{num_screens} screens analysed", "primary"),
            ("No contrast failures", "success"),
        ]
    elif wcag_fail > 0:
        chips = [
            (f"{num_screens} screens analysed", "primary"),
            (f"{wcag_fail} contrast failure{'s' if wcag_fail != 1 else ''}", "danger"),
            (f"{len(affected_screens)} / {num_screens} screens affected", "warning"),
        ]
    else:
        chips = [("No contrast data available", "primary")]
    chip_html = "".join(
        f'<span class="hero-chip hero-chip-{kind}">{_esc(label)}</span>'
        for label, kind in chips
    )

    obs_html = ""
    if observations:
        obs_items = "".join(f'<li>{_esc(o)}</li>' for o in observations[:5])
        obs_html = f'''
            <div class="hero-observations">
                <div class="hero-observations-label">Measured</div>
                <ul>{obs_items}</ul>
            </div>'''

    strength_html = ""
    if strengths:
        strength_items = "".join(f'<li>{_esc(s)}</li>' for s in strengths[:3])
        strength_html = f'''
            <div class="hero-strengths">
                <div class="hero-strengths-label">Strengths</div>
                <ul>{strength_items}</ul>
            </div>'''

    summary_html = (f'<p class="hero-summary">{_esc(summary_text)}</p>'
                    if summary_text else '')

    html = f"""
    <div class="dashboard-grid">
        <!-- Hero — score + summary + WCAG stats + measured observations -->
        <div class="dashboard-card span-12 dimension-hero">
            <div class="hero-score-row">
                <div class="hero-score-block" style="--band-color: {band_color};">
                    <div class="hero-score-value">{score:.0f}<span class="hero-score-unit">/100</span></div>
                    <div class="hero-score-band">{band_label}</div>
                    <div class="hero-score-dimension">Accessibility</div>
                </div>
                <div class="hero-body">
                    {summary_html}
                    <div class="hero-chips">{chip_html}</div>
                </div>
            </div>
            <div class="hero-facts-row">
                {obs_html}
                {strength_html}
            </div>
            {render_screen_reference_note()}
        </div>
    """

    # Scanner Clone Section - placed right below the hero so
    # readers see the full algorithmic+LLM issue catalogue before the
    # qualitative grouping (Judgements), which now sits after the contrast
    # drill-in.
    scanner_issues = []
    if quality_results:
        scanner_issues = quality_results.get("scanner_all_issues", [])
    if scanner_issues:
        try:
            from app_judge.views.scanner_clone_view import render_scanner_clone
            screenshots = []
            if analysis_results:
                for i, r in enumerate(analysis_results):
                    screenshots.append({
                        "path": r.get("path", r.get("screenshot_path", "")),
                        "index": i + 1,
                    })
            scanner_html = render_scanner_clone(
                scanner_issues=scanner_issues,
                screenshots=screenshots,
                xml_paths=[],
                quality_results=quality_results,
            )
            if scanner_html:
                html += """
        <div class="dashboard-card span-12">
            <div class="card-header">
                <h3 class="card-title">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"
                         stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                              d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.066 2.573c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.573 1.066c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.066-2.573c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z"/>
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                              d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/>
                    </svg>
                    Accessibility Scanner
                </h3>
            </div>
        """
                html += scanner_html
                html += """
        </div>
                """
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"Programmatic accessibility render error: {e}")

    # Per-screen contrast grid. Collapsed by default: the headline AA-pass /
    # failure-count chips on the hero already tell the reader the big
    # picture, so the per-screen drill-in is available on click without
    # taking space up-front.
    if contrast_rows:
        html += f"""
        <div class="dashboard-card span-12">
            <details>
                <summary class="card-title" style="cursor: pointer; list-style: revert;">Per-Screen Contrast Analysis ({len(contrast_rows)} screens with failures)</summary>
            <div style="overflow-x: auto; margin-top: 1rem;">
                <table style="width: 100%; border-collapse: collapse; font-size: 0.9rem;">
                    <thead>
                        <tr style="border-bottom: 2px solid var(--border-color);">
                            <th style="padding: 0.75rem; text-align: left;">Screen</th>
                            <th style="padding: 0.75rem; text-align: center;">Contrast Ratio</th>
                            <th style="padding: 0.75rem; text-align: center;">WCAG AA</th>
                        </tr>
                    </thead>
                    <tbody>
        """
        for row in contrast_rows:
            badge_color = "#10b981" if row["passes"] else "#ef4444"
            badge_text = "PASS" if row["passes"] else "FAIL"
            html += f"""
                        <tr style="border-bottom: 1px solid var(--border-color);">
                            <td style="padding: 0.75rem;">Screen {row['index']}</td>
                            <td style="padding: 0.75rem; text-align: center; font-weight: 600;">
                                {row['contrast']}:1
                            </td>
                            <td style="padding: 0.75rem; text-align: center;">
                                <span style="display: inline-block; padding: 2px 10px;
                                    border-radius: 12px; font-size: 0.75rem; font-weight: 600;
                                    color: white; background-color: {badge_color};">
                                    {badge_text}
                                </span>
                            </td>
                        </tr>
            """
        html += """
                    </tbody>
                </table>
            </div>
            </details>
        </div>
        """

    # Judgements (themes) - qualitative grouping of findings. Placed after
    # the Scanner and Contrast sections so the reader sees the raw per-issue
    # drill-in before the thematic interpretation.
    themes_html = render_dimension_themes(acc_data, "Accessibility")
    if themes_html:
        html += themes_html

    # Key accessibility issues: the dimension-scoring LLM's curated list of
    # issues it used to justify the score. Collapsed by default - the themes
    # above tell the narrative; this surface is for drill-in auditing. Raw
    # algorithmic + observation-pass issues live under Scanner Clone above.
    if issues:
        html += """
        <div class="dashboard-card span-12 legacy-findings">
            <details>
                <summary class="card-title">Key accessibility issues</summary>
                <div style="margin-top: 1rem;">
                    <ul style="padding-left: 1.25rem; line-height: 1.8;">
        """
        for issue in issues:
            severity = ""
            issue_text = issue
            if isinstance(issue, dict):
                issue_text = issue.get("description", str(issue))
                severity = issue.get("severity", "")

            sev_badge = ""
            if severity:
                sev_color = {
                    "high": "var(--color-danger)", "ERROR": "var(--color-danger)",
                    "medium": "var(--color-warning)", "WARNING": "var(--color-warning)",
                    "low": "var(--color-info)", "INFO": "var(--color-info)",
                }.get(severity, "var(--color-text-muted)")
                # "ERROR" reads as a software crash; these are failing checks.
                sev_label = {"ERROR": "FAIL"}.get(severity, severity.upper())
                sev_badge = (f'<span style="display: inline-block; padding: 1px 6px; '
                             f'border-radius: 4px; font-size: 0.7rem; font-weight: 600; '
                             f'color: white; background: {sev_color}; margin-right: 6px;">'
                             f'{_esc(sev_label)}</span>')
            html += f"<li>{sev_badge}{_esc(issue_text)}</li>\n"
        html += """
                    </ul>
                </div>
            </details>
        </div>
        """

    html += "\n    </div>"
    return html


def _no_data_message(name: str) -> str:
    return f"""
    <div class="dashboard-grid">
        <div class="dashboard-card span-12">
            <div class="card-header">
                <h3 class="card-title">{name} Assessment</h3>
            </div>
            <div class="no-metrics-message">
                <p>{name} analysis data is not available for this report.</p>
            </div>
        </div>
    </div>
    """
