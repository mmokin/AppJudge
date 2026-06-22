#!/usr/bin/env python3
"""Render the Content Quality tab in the HTML report."""

from typing import Dict, List, Any, Optional

from app_judge.views.quality_view import (
    get_quality_band,
    render_dimension_hero_card,
    render_dimension_summary_and_themes,
)
from app_judge.views.utils import esc as _esc


def render_content_quality_assessment(quality_results: Optional[Dict[str, Any]],
                                      analysis_results: Optional[List[Dict[str, Any]]]) -> str:
    """
    Render the Content Quality assessment tab HTML.

    Args:
        quality_results: Full quality results dict with 'dimensions.content_quality'
            containing score, observations, issues, details.
        analysis_results: List of per-screenshot analysis results, each with
            screen_classification data (screen_label, interactive_elements_count).

    Returns:
        str: HTML for the content quality tab content.
    """
    if not quality_results:
        return _no_data_message("Content Quality")

    dimensions = quality_results.get("metrics", quality_results.get("dimensions", {}))
    cq_data = dimensions.get("content_quality", {})
    score = cq_data.get("score") or 0
    observations = cq_data.get("llm_observations", cq_data.get("observations", []))
    issues = cq_data.get("llm_issues", cq_data.get("issues", []))
    details = cq_data.get("details", {})

    band_label, band_color, css_class = get_quality_band(score)

    total_screens = 0
    screens_with_text = 0
    screens_with_labels = 0
    screen_rows = []

    if analysis_results:
        total_screens = len(analysis_results)
        for i, result in enumerate(analysis_results):
            classification = result.get("screen_classification", {})
            label = classification.get("screen_label", "")
            elem_count = classification.get("interactive_elements_count", 0)

            if label and label not in ("Unknown Screen", "unknown", ""):
                screens_with_labels += 1

            has_text = bool(result.get("text_content")) or bool(label)
            if has_text:
                screens_with_text += 1

            screen_rows.append({
                "index": i + 1,
                "label": _esc(label) if label else "Unlabelled",
                "elements": elem_count,
            })

    hero_html = render_dimension_hero_card(cq_data, "Content Quality")
    if not hero_html:
        # Fallback for reports without LLM output.
        hero_html = f"""
    <div class="dashboard-grid">
        <div class="dashboard-card span-12 infographic-card stimulating">
            <div class="metric-title">Content Quality Score</div>
            <div class="metric-value" style="color: {band_color};">
                {score:.0f}<span style="font-size: 0.4em;">%</span>
            </div>
            <div class="metric-subtitle" style="font-weight: 600; color: {band_color};">
                {band_label}
            </div>
        </div>
    </div>
    """

    html = hero_html + f"""
    <div class="dashboard-grid">
        <!-- Algorithmic Stat Cards -->
        <div class="dashboard-card span-12">
            <div class="card-header">
                <h3 class="card-title">Screen Content Coverage</h3>
            </div>
            <div class="statistics-grid">
                <div class="stat-card">
                    <h4>Unique Screens</h4>
                    <div class="stat-value">{total_screens}</div>
                    <div class="stat-label">analysed</div>
                </div>
                <div class="stat-card">
                    <h4>With Text Content</h4>
                    <div class="stat-value">{screens_with_text}</div>
                    <div class="stat-label">screens</div>
                </div>
                <div class="stat-card">
                    <h4>Label Completeness</h4>
                    <div class="stat-value">{screens_with_labels}/{total_screens}</div>
                    <div class="stat-label">screens labelled</div>
                </div>
            </div>
        </div>
    """

    themes_html = render_dimension_summary_and_themes(cq_data, "Content Quality")
    if themes_html:
        html += themes_html

    if screen_rows:
        html += f"""
        <div class="dashboard-card span-12">
            <details>
                <summary class="card-title" style="cursor: pointer; list-style: revert;">Per-Screen Element Summary ({len(screen_rows)} screens)</summary>
            <div style="overflow-x: auto; margin-top: 1rem;">
                <table style="width: 100%; border-collapse: collapse; font-size: 0.9rem;">
                    <thead>
                        <tr style="border-bottom: 2px solid var(--border-color);">
                            <th style="padding: 0.75rem; text-align: left;">Screen</th>
                            <th style="padding: 0.75rem; text-align: left;">Label</th>
                            <th style="padding: 0.75rem; text-align: center;">Interactive Elements</th>
                        </tr>
                    </thead>
                    <tbody>
        """
        for row in screen_rows:
            html += f"""
                        <tr style="border-bottom: 1px solid var(--border-color);">
                            <td style="padding: 0.75rem;">Screen {row['index']}</td>
                            <td style="padding: 0.75rem;">{row['label']}</td>
                            <td style="padding: 0.75rem; text-align: center; font-weight: 600;">
                                {row['elements']}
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
