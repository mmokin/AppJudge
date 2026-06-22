#!/usr/bin/env python3
"""Render the five quality-dimension report surfaces."""

from typing import Dict, Any, Optional

from app_judge.views.utils import esc as _esc


def _build_weights_tooltip(quality_results):
    """Build the weights tooltip content showing LLM-determined or default weights."""
    llm_weights = quality_results.get("llm_weights") if quality_results else None
    reasoning = quality_results.get("llm_weights_reasoning", "") if quality_results else ""

    dim_labels = {
        "visual_design": "Visual Design",
        "navigation_clarity": "Navigation Clarity",
        "accessibility": "Accessibility",
        "content_quality": "Content Quality",
        "overall_ux": "Overall UX",
    }

    if llm_weights:
        lines = ['<span style="color:var(--color-success);">&#10003; LLM-determined weights</span><br><br>']

        for dim, label in dim_labels.items():
            w = llm_weights.get(dim, 0)
            lines.append(f"&bull; <strong>{label}: {w*100:.0f}%</strong><br>")
        lines.append(f"<br><em>LLM reasoning: {_esc(reasoning[:200])}</em><br><br>")
        return "\n".join(lines)
    else:
        return (
            '<span style="color:var(--color-warning);">&#9888; Default weights (LLM unavailable)</span><br><br>'
            "&bull; <strong>Visual Design: 20%</strong><br>"
            "&bull; <strong>Navigation Clarity: 20%</strong><br>"
            "&bull; <strong>Accessibility: 20%</strong><br>"
            "&bull; <strong>Content Quality: 20%</strong><br>"
            "&bull; <strong>Overall UX: 20%</strong><br><br>"
        )


_SEVERITY_META = {
    "critical": ("Critical", "var(--color-danger)",  "#FEE2E2"),
    "major":    ("Major",    "var(--color-warning)", "#FEF3C7"),
    "minor":    ("Minor",    "var(--color-info)",    "var(--color-primary-tint)"),
}
# Map accessibility issues' vocabulary to the three-severity rubric so the
# dimension themes render identically across accessibility and the other
# dimensions even when the flat ``issues`` list uses ERROR/WARNING/INFO.
_ACC_SEVERITY_ALIAS = {"ERROR": "critical", "WARNING": "major", "INFO": "minor"}


def _wcag_link(criterion: str) -> str:
    """Map a WCAG criterion string to its W3C Understanding URL.

    Input examples: "1.4.3 Contrast (Minimum)" → slug "contrast-minimum".
    Falls back to the WCAG 2.1 quickref if the criterion can't be parsed.
    """
    if not criterion:
        return ""
    import re
    m = re.match(r"^\s*(\d+\.\d+\.\d+)\s+(.+?)\s*$", criterion)
    if m:
        name = m.group(2).lower()
        # Strip "(Minimum)" etc., keep letters+hyphens
        name = re.sub(r"[^\w\s-]", "", name).strip()
        slug = re.sub(r"\s+", "-", name)
        return f"https://www.w3.org/WAI/WCAG21/Understanding/{slug}.html"
    return "https://www.w3.org/WAI/WCAG21/quickref/"


def render_dimension_hero_card(dim_data, dimension_name: str) -> str:
    """Standardised hero card used at the top of every dimension tab.

    Mirrors accessibility_view's layout so all four LLM-scored dimension
    tabs (Visual Design, Navigation Clarity, Accessibility, Content
    Quality) surface their score, band, summary, observations and
    strengths in the same visual frame. Returns empty string if
    ``dim_data`` is missing — callers can then skip the hero safely.
    """
    if not isinstance(dim_data, dict) or not dim_data:
        return ""

    score = dim_data.get("score")
    if score is None:
        return ""
    score_num = float(score or 0)
    band_label, band_color, _ = get_quality_band(score_num)

    summary_text = dim_data.get("llm_summary") or ""
    observations = dim_data.get("llm_observations", []) or []
    strengths    = dim_data.get("llm_strengths", []) or []

    summary_html = (f'<p class="hero-summary">{_esc(summary_text)}</p>'
                    if summary_text else '')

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

    screen_ref_note = render_screen_reference_note()

    return f"""
    <div class="dashboard-grid">
        <div class="dashboard-card span-12 dimension-hero">
            <div class="hero-score-row">
                <div class="hero-score-block" style="--band-color: {band_color};">
                    <div class="hero-score-value">{score_num:.0f}<span class="hero-score-unit">/100</span></div>
                    <div class="hero-score-band">{band_label}</div>
                    <div class="hero-score-dimension">{_esc(dimension_name)}</div>
                </div>
                <div class="hero-body">
                    {summary_html}
                </div>
            </div>
            <div class="hero-facts-row">
                {obs_html}
                {strength_html}
            </div>
            {screen_ref_note}
        </div>
    </div>
    """


def render_screen_reference_note() -> str:
    """Small note clarifying screen-number provenance across report tabs."""
    return (
        '<div class="hero-screen-note">'
        'Screen numbers on dimension tabs refer to App Judge\'s analysed screenshot order; '
        'the Scanner Comparison tab reports Scanner screen numbers separately.'
        '</div>'
    )


# v4 renderer: LLM sub-score display. Each dimension prompt asks the LLM for
# 3–4 component sub-scores (1–10) that feed into the main dimension score.
# Previously these were silently written to the JSON but never rendered, so
# the reader could not see the LLM's breakdown. v4 surfaces them in a
# dedicated panel labelled explicitly as "LLM sub-ratings" so readers can
# distinguish them from the algorithmic measurements in the stat cards.
_DIMENSION_SUBSCORES = {
    "visual_design": [
        ("color_harmony_score", "Colour Harmony"),
        ("typography_score", "Typography"),
        ("layout_score", "Layout"),
        ("palette_diversity", "Palette Diversity"),
    ],
    "navigation_clarity": [
        ("structure_score", "Structure"),
        ("consistency_score", "Consistency"),
        ("discoverability_score", "Discoverability"),
    ],
    "accessibility": [
        ("contrast_score", "Contrast"),
        ("touch_target_score", "Touch Targets"),
        ("labeling_score", "Labelling"),
    ],
    "content_quality": [
        ("clarity_score", "Clarity"),
        ("organization_score", "Organisation"),
        ("writing_score", "Writing"),
    ],
    "overall_ux": [
        ("first_impression_score", "First Impression"),
        ("efficiency_score", "Efficiency"),
        ("polish_score", "Polish"),
    ],
}


def render_llm_subscores_card(dim_data, dimension_key: str) -> str:
    """Render the LLM sub-ratings panel for one dimension tab.

    Each dimension's prompt asks the LLM for 3–4 component sub-scores on
    a 1–10 scale that feed into the main dimension score. These are LLM
    judgement, not direct algorithmic measurements — the panel label
    makes that explicit so a reader doesn't mistake them for algorithmic
    readings. Returns empty string if the dim_data has no sub-scores
    (e.g. the dimension failed to score).
    """
    if not isinstance(dim_data, dict) or not dim_data:
        return ""
    subscore_spec = _DIMENSION_SUBSCORES.get(dimension_key) or []
    if not subscore_spec:
        return ""

    items = []
    for key, label in subscore_spec:
        val = dim_data.get(key)
        if val is None:
            continue
        try:
            val_num = float(val)
        except (TypeError, ValueError):
            continue
        # Score band colouring - aligns with the main score band scheme
        # but uses the 1–10 scale directly rather than converting.
        if val_num >= 8:
            colour_var = "var(--color-success)"
        elif val_num >= 6:
            colour_var = "var(--color-info)"
        elif val_num >= 4:
            colour_var = "var(--color-warning)"
        else:
            colour_var = "var(--color-danger)"
        items.append(f"""
            <div class="llm-subscore-tile">
                <div class="llm-subscore-value" style="color: {colour_var};">{val_num:.1f}<span class="llm-subscore-unit">/10</span></div>
                <div class="llm-subscore-label">{_esc(label)}</div>
            </div>""")
    if not items:
        return ""

    # Dimension-specific algorithmic pairing note. palette_diversity is
    # the only sub-score whose name mirrors a directly computed
    # algorithmic metric (Shannon entropy, already on the Visual Design
    # stat cards). The others are LLM component judgements that do not
    # have a direct deterministic pair - the explanatory text says so.
    pair_note = {
        "visual_design": "Colour Harmony, Typography, and Layout are LLM judgements. Palette Diversity has a direct algorithmic pair (the Shannon entropy gauge on this tab).",
        "navigation_clarity": "All three are LLM judgements derived from the algorithmic graph metrics and the unresponsive-interaction list.",
        "accessibility": "All three are LLM judgements grounded in the WCAG contrast, touch-target, and label-coverage numbers on this tab's stat cards.",
        "content_quality": "All three are LLM judgements. Content Quality has the thinnest algorithmic layer of the five dimensions; these ratings synthesise the verbatim text evidence plus the enrichment signals (readability, terminology variants, etc.).",
        "overall_ux": "All three are LLM synthesis judgements across the other four dimensions plus stability data.",
    }.get(dimension_key, "")

    return f"""
    <div class="dashboard-grid">
        <div class="dashboard-card span-12 llm-subscores-card">
            <div class="card-header">
                <h3 class="card-title">LLM Sub-ratings</h3>
                <div class="llm-subscores-tag">LLM judgement (1–10)</div>
            </div>
            <div class="llm-subscores-grid">
                {''.join(items)}
            </div>
            <div class="llm-subscores-note">{_esc(pair_note)}</div>
        </div>
    </div>
    """


def render_dimension_themes(dim_data, dimension_name: str = "") -> str:
    """Render the themes/findings surface for a dimension tab.

    Post-prompt-v3: the caller renders summary + observations inside its own
    hero card (see e.g. accessibility_view). This helper only renders the
    "Findings" section — one card per theme, written as flowing prose with a
    small "Fix — …" footer rather than labelled sub-sections.

    Handles schema variants: the new clean prompts produce themes with
    what_we_saw / why_it_matters / recommendation. Older wikipedia_4 data
    had the same fields but verbose. Either way, what_we_saw and why_it_matters
    are concatenated into one paragraph at render time; recommendation becomes
    the "Fix — …" footer. Labelled section headers are not emitted.
    """
    if not isinstance(dim_data, dict):
        return ""
    themes = dim_data.get("llm_themes") or []
    if not themes:
        return ""

    html_parts = ['<div class="dashboard-card span-12 themes-card">']
    html_parts.append('<h3 class="card-title">Judgements</h3>')
    html_parts.append('<div class="issue-cards">')
    for theme in themes:
        if not isinstance(theme, dict):
            continue
        sev = (theme.get("severity") or "minor").lower()
        sev = _ACC_SEVERITY_ALIAS.get(sev.upper(), sev)
        if sev not in _SEVERITY_META:
            sev = "minor"
        sev_label, sev_color, sev_bg = _SEVERITY_META[sev]

        title = theme.get("theme_title", "Finding")
        what  = (theme.get("what_we_saw") or "").strip()
        why   = (theme.get("why_it_matters") or "").strip()
        rec   = (theme.get("recommendation") or "").strip()
        wcag  = theme.get("wcag_criterion", "")
        screens = theme.get("affected_screens", []) or []
        synth = theme.get("_synthesised", False)

        # Fold observation + impact into one flowing paragraph. If both are
        # present, join with a semicolon so the reader gets the fact and its
        # consequence without visual compartmentalisation.
        if what and why:
            body_para = f"{what.rstrip('.')}. {why}"
        else:
            body_para = what or why

        wcag_pill = ""
        if wcag:
            url = _wcag_link(wcag)
            wcag_pill = (
                f'<a class="wcag-pill" href="{_esc(url)}" target="_blank" '
                f'rel="noopener" title="Open WCAG 2.1 Understanding doc">'
                f'WCAG {_esc(wcag)}</a>'
            )
        synth_note = ('<span class="synth-note" title="This finding was grouped '
                      'programmatically from flat issues because the LLM did not '
                      'return structured themes.">auto-grouped</span>'
                      if synth else '')

        screens_html = ""
        if screens:
            chips = "".join(f'<span class="screen-chip">Screen {int(n)}</span>'
                            for n in screens if isinstance(n, int))
            if chips:
                screens_html = f'<div class="issue-screens">{chips}</div>'

        fix_html = (f'<p class="issue-fix"><span class="issue-fix-label">Fix — </span>{_esc(rec)}</p>'
                    if rec else '')
        body_html = f'<p class="issue-body">{_esc(body_para)}</p>' if body_para else ''

        html_parts.append(f'''
    <article class="issue-card severity-{sev}" style="--sev-color: {sev_color}; --sev-bg: {sev_bg};">
        <header class="issue-card-header">
            <h4 class="issue-title">{_esc(title)}</h4>
            <span class="severity-pill">{sev_label}</span>
            {wcag_pill}
            {synth_note}
        </header>
        {body_html}
        {fix_html}
        {screens_html}
    </article>''')
    html_parts.append('</div></div>')

    return "\n".join(html_parts)


# Backwards-compat alias so existing callers (accessibility_view, content_view,
# and the report_generator injection points for color_view / navigation_view)
# keep working. The old surface-area name also renders summary+strengths; the
# new name renders themes only. Callers now render summary+observations in
# their own hero cards.
def render_dimension_summary_and_themes(dim_data, dimension_name: str = "",
                                         render_strengths: bool = True) -> str:
    return render_dimension_themes(dim_data, dimension_name)


def get_quality_band(score):
    """Determine the quality band for a given score.

    Returns ``(band_label, colour_expression, css_class)``. The colour is
    returned as a ``var(--…)`` token rather than a raw hex, so every
    rendered card, pill and chart bar picks up palette changes from
    :root.
    """
    if score >= 80:
        return ('Excellent', 'var(--color-success)', 'excellent')
    elif score >= 60:
        return ('Good',      'var(--color-info)',    'good')
    elif score >= 40:
        return ('Fair',      'var(--color-warning)', 'fair')
    else:
        return ('Poor',      'var(--color-danger)',  'poor')


def get_assessment_class(assessment):
    """Get CSS class for assessment level."""
    assessment_lower = assessment.lower()
    if 'excellent' in assessment_lower:
        return 'excellent'
    elif 'good' in assessment_lower:
        return 'good'
    elif 'fair' in assessment_lower:
        return 'fair'
    else:
        return 'poor'


def render_dimension_card(name, score, details=None, observations=None,
                          icon_path='', error=None, rationale=None):
    """
    Render a single quality dimension card.

    Args:
        name: Dimension name (e.g. "Visual Design")
        score: Numeric score 0-100. ``None`` means the LLM call failed for
            this dimension — the card renders a distinct "Failed to analyse"
            state instead of a misleading "0% Poor".
        details: Optional dict of key detail items
        observations: Optional list of LLM observation strings (fallback
            surface when ``rationale`` is empty / missing).
        icon_path: SVG path data for the icon
        error: When ``score`` is None, the error message to surface in the
            failed-state card (e.g. "Connection error"). Otherwise ignored.
        rationale: LLM-produced structured paragraph (100-180 words) that
            justifies the score for this dimension. When present, this
            renders as the mini-card's narrative — the observations bullet
            list on this surface would be a near-duplicate of the "Measured"
            section on the dimension's own tab, so the paragraph replaces
            those bullets. Falls back to ``observations`` bullets when
            empty (preserves old runs that predate the rationale rubric).

    Returns:
        str: HTML for one dimension card
    """
    # Failed-dimension card, distinct from a legitimate zero score.
    if score is None:
        return f"""
    <div class="dashboard-card span-6 metric-card metric-card-failed"
         style="border-left: 4px solid var(--color-text-muted);">
        <div class="metric-header">
            <div class="metric-icon" style="background: var(--color-bg-new);">
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"
                     fill="var(--color-text-muted)">
                    {icon_path}
                </svg>
            </div>
            <div class="metric-status-icon" style="color: var(--color-text-muted);"
                 title="Dimension not analysed">&#9888;</div>
        </div>
        <h4 class="metric-name">{name}</h4>
        <div class="metric-score" style="color: var(--color-text-muted);">
            <span class="score-value" style="color: var(--color-text-muted); font-size: 1.4rem;">
                Not analysed
            </span>
        </div>
        <div class="metric-failed-reason">
            <div class="metric-failed-label">LLM call failed</div>
            <div class="metric-failed-detail">{_esc(error) if error else 'No error detail reported.'}</div>
            <div class="metric-failed-hint">
                This dimension is excluded from the overall score.
                Re-run the analysis to retrieve it.
            </div>
        </div>
    </div>
    """

    score = score or 0
    band_label, band_color, css_class = get_quality_band(score)

    details_html = ""
    if details and isinstance(details, dict):
        details_html = '<div class="metric-details" style="margin-top: 0.75rem;">'
        for key, value in details.items():
            display_key = key.replace('_', ' ').title()
            details_html += f'''
            <div style="display: flex; justify-content: space-between; padding: 0.25rem 0; font-size: 0.875rem; color: #6b7280;">
                <span>{display_key}</span>
                <span style="font-weight: 500; color: #374151;">{value}</span>
            </div>'''
        details_html += '</div>'

    # bespoke rubric per dimension). Falls back to the observations bullet
    # list for pre-rubric runs so existing JSONs still render cleanly.
    observations_html = ""
    rationale_text = (rationale or "").strip()
    if rationale_text:
        observations_html = (
            '<div style="margin-top: 0.75rem; padding: 0.75rem; '
            'background-color: #f9fafb; border-radius: 0.375rem;">'
            f'<p style="margin: 0; font-size: 0.875rem; color: #374151; '
            f'line-height: 1.65;">{_esc(rationale_text)}</p>'
            '</div>'
        )
    elif observations and isinstance(observations, list) and len(observations) > 0:
        observations_html = '<div style="margin-top: 0.75rem; padding: 0.75rem; background-color: #f9fafb; border-radius: 0.375rem;">'
        observations_html += '<div style="font-size: 0.8rem; font-weight: 600; color: #6b7280; margin-bottom: 0.5rem;">Observations</div>'
        observations_html += '<ul style="margin: 0; padding-left: 1.25rem; font-size: 0.85rem; color: #374151; line-height: 1.6;">'
        for obs in observations[:5]:  # Show up to 5 observations
            observations_html += f'<li>{_esc(obs)}</li>'
        observations_html += '</ul></div>'

    return f"""
    <div class="dashboard-card span-6 metric-card {css_class}" style="border-left: 4px solid {band_color};">
        <div class="metric-header">
            <div class="metric-icon">
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor">
                    {icon_path}
                </svg>
            </div>
            <div class="metric-status-icon" style="color: {band_color};">
                {'&#10003;' if score >= 60 else '&#10007;' if score < 40 else '!'}
            </div>
        </div>
        <h4 class="metric-name">{name}</h4>
        <div class="metric-score">
            <span class="score-value" style="color: {band_color};">{score:.1f}%</span>
            <span class="score-threshold" style="color: {band_color}; font-weight: 600;">{band_label}</span>
        </div>
        {details_html}
        {observations_html}
    </div>
    """


def render_quality_metrics(quality_results, primary_model: str = ""):
    """
    Generate HTML for the quality metrics dashboard.

    Args:
        quality_results: Dictionary containing quality assessment results with keys:
            - overall_score: float (0-100)
            - assessment: str (Excellent/Good/Fair/Poor)
            - assessment_description: str
            - dimensions: dict with keys visual_design, navigation_clarity,
              accessibility, content_quality, overall_ux - each containing
              score, details (dict), observations (list)

    Returns:
        str: HTML content for the quality metrics section
    """
    if not quality_results:
        return render_no_metrics_message()

    overall_score = quality_results.get('overall_score') or 0
    assessment = quality_results.get('assessment', quality_results.get('quality_band', 'Unknown'))
    assessment_desc = quality_results.get('assessment_description', '')
    # QualityMetricsAnalyzer uses "metrics" key; LLMAnalyzer uses "dimensions"
    dimensions = quality_results.get('metrics', quality_results.get('dimensions', {}))

    band_label, band_color, css_class = get_quality_band(overall_score)

    # Count passed and analysable dimensions. Failed dimensions (error
    # present or score is None) are excluded from the denominator so the
    # ratio honestly reflects "what we could score" rather than counting
    # a failed LLM call against the app.
    analysed_dims = [
        d for d in dimensions.values()
        if isinstance(d, dict) and not d.get('error') and d.get('score') is not None
    ]
    passed = sum(1 for d in analysed_dims if (d.get('score') or 0) >= 50)
    total = len(analysed_dims) if analysed_dims else 5
    not_analysed = (len(dimensions) if dimensions else 5) - len(analysed_dims)
    _na_suffix = f" &bull; {not_analysed} not analysed" if not_analysed else ""

    # Hide model provenance when the model identifier is unavailable.
    _provenance_html = (
        f'<div class="qs-card-provenance">Model: {_esc(primary_model)}</div>'
        if primary_model else ''
    )

    html = f"""
    <div class="dashboard-grid">
        <!-- Overall Quality Score Card -->
        <div class="dashboard-card span-12 qs-overall-card">
            {_provenance_html}
            <div class="overall-score-section">
                <div class="overall-score-value {css_class}">
                    {overall_score:.0f}<span class="score-percent">%</span>
                </div>
                <div class="overall-score-label">Quality Score: {assessment}</div>
                <div class="overall-score-description">{assessment_desc}</div>
                <div class="overall-score-summary">
                    {passed}/{total} dimensions passed{_na_suffix}
                </div>
                <div class="tooltip" style="margin-top: 10px; display: inline-block;">
                    <span style="font-size: 0.85rem; color: #2C3E50; cursor: help;">&#9432; How is the Quality Score calculated?</span>
                    <span class="tooltip-text" style="max-width: min(450px, 80vw); font-size: var(--fs-caption); line-height: 1.5; background-color: var(--color-dark); border: 1px solid var(--color-border-new); color: var(--text-inverted);">
                        The Quality Score (QS) combines 5 dimensions using weights determined by an LLM
                        based on the app's purpose and category:<br><br>
                        {_build_weights_tooltip(quality_results)}
                        A dimension score under 50 is a fail. "{passed}/{total} dimensions passed" means {passed} of the {total} analysed dimensions scored 50 or above.
                    </span>
                </div>
            </div>
        </div>

        <!-- Dimension Cards -->
    """

    # Check for LLM errors in any dimension and show warning banner
    failed_dimensions = []
    for dim_key, dim_data in dimensions.items():
        if isinstance(dim_data, dict) and dim_data.get('error'):
            dim_name = dim_key.replace('_', ' ').title()
            failed_dimensions.append(f"{dim_name}: {dim_data['error']}")

    if failed_dimensions:
        html += """
        <div class="dashboard-card span-12" style="border-left: 4px solid #dc2626; background-color: #fef2f2; margin-bottom: 1rem;">
            <div class="card-header">
                <h3 class="card-title" style="color: #dc2626;">
                    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="#dc2626" width="20" height="20" style="margin-right: 6px;">
                        <path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/>
                    </svg>
                    Incomplete Analysis Warning
                </h3>
            </div>
            <div style="padding: 0.75rem 1.25rem 1.25rem;">
                <p style="color: #991b1b; margin-bottom: 0.5rem;">
                    One or more LLM analysis calls failed during this run. Affected dimensions may show
                    a score of 0%, which does not reflect the actual app quality. Re-run the analysis
                    to obtain complete results.
                </p>
                <ul style="color: #991b1b; margin: 0; padding-left: 1.5rem;">
        """
        for failure in failed_dimensions:
            html += f'            <li>{failure}</li>\n'
        html += """
                </ul>
            </div>
        </div>
        """

    # SVG icon paths - Heroicons v2 SOLID variants. These mirror the
    # OUTLINE Heroicons used in the sidebar so the same symbol appears in
    # both places (paint-brush / map / eye / document-text / sparkles),
    # kept in their solid form because the mini-card SVG wrapper uses
    # ``fill="currentColor"`` rather than the sidebar's stroke rendering.
    dimension_configs = {
        'visual_design': {
            'name': 'Visual Design',
            # Heroicons v2 "paint-brush" (solid) - matches sidebar paint-brush
            'icon': '<path fill-rule="evenodd" clip-rule="evenodd" d="M20.599 1.5c-.376 0-.743.111-1.055.32l-5.08 3.385a18.747 18.747 0 00-3.471 2.987 10.04 10.04 0 014.815 4.815 18.748 18.748 0 002.987-3.472l3.386-5.079A1.902 1.902 0 0020.599 1.5zm-8.3 14.025a18.76 18.76 0 001.896-1.207 8.026 8.026 0 00-4.513-4.513A18.75 18.75 0 008.475 11.7l-.278.5a5.26 5.26 0 013.601 3.602l.502-.278zM6.75 13.5A3.75 3.75 0 003 17.25a1.5 1.5 0 01-1.601 1.497.75.75 0 00-.7 1.123 5.25 5.25 0 009.8-2.62 3.75 3.75 0 00-3.75-3.75z"/>'
        },
        'navigation_clarity': {
            'name': 'Navigation Clarity',
            # Heroicons v2 "map" (solid) - matches sidebar map icon
            'icon': '<path fill-rule="evenodd" clip-rule="evenodd" d="M8.161 2.58a1.875 1.875 0 011.678 0l4.993 2.498c.106.052.23.052.336 0l3.869-1.935A1.875 1.875 0 0121.75 4.82v12.485c0 .71-.401 1.36-1.037 1.677l-4.875 2.437a1.875 1.875 0 01-1.676 0l-4.994-2.497a.375.375 0 00-.336 0l-3.868 1.935A1.875 1.875 0 012.25 19.18V6.695c0-.71.401-1.36 1.036-1.677l4.875-2.437zM9 6a.75.75 0 01.75.75V15a.75.75 0 01-1.5 0V6.75A.75.75 0 019 6zm6.75 3a.75.75 0 00-1.5 0v8.25a.75.75 0 001.5 0V9z"/>'
        },
        'accessibility': {
            'name': 'Accessibility',
            # Heroicons v2 "eye" (solid) - matches sidebar eye
            'icon': '<path d="M12 15a3 3 0 100-6 3 3 0 000 6z"/><path fill-rule="evenodd" clip-rule="evenodd" d="M1.323 11.447C2.811 6.976 7.028 3.75 12.001 3.75c4.97 0 9.185 3.223 10.675 7.69.12.362.12.752 0 1.113-1.487 4.471-5.705 7.697-10.677 7.697-4.97 0-9.186-3.223-10.675-7.69a1.762 1.762 0 010-1.113zM17.25 12a5.25 5.25 0 11-10.5 0 5.25 5.25 0 0110.5 0z"/>'
        },
        'content_quality': {
            'name': 'Content Quality',
            # Heroicons v2 "document-text" (solid) - matches sidebar document icon
            'icon': '<path fill-rule="evenodd" clip-rule="evenodd" d="M5.625 1.5c-1.036 0-1.875.84-1.875 1.875v17.25c0 1.035.84 1.875 1.875 1.875h12.75c1.035 0 1.875-.84 1.875-1.875V12.75A3.75 3.75 0 0016.5 9h-1.875a1.875 1.875 0 01-1.875-1.875V5.25A3.75 3.75 0 009 1.5H5.625zM7.5 15a.75.75 0 01.75-.75h7.5a.75.75 0 010 1.5h-7.5A.75.75 0 017.5 15zm.75 2.25a.75.75 0 000 1.5H12a.75.75 0 000-1.5H8.25z"/><path d="M12.971 1.816A5.23 5.23 0 0114.25 5.25v1.875c0 .207.168.375.375.375H16.5a5.23 5.23 0 013.434 1.279 9.768 9.768 0 00-6.963-6.963z"/>'
        },
        'overall_ux': {
            'name': 'Overall UX',
            # Heroicons v2 "sparkles" (solid) - represents holistic UX / polish
            'icon': '<path fill-rule="evenodd" clip-rule="evenodd" d="M9 4.5a.75.75 0 01.721.544l.813 2.846a3.75 3.75 0 002.576 2.576l2.846.813a.75.75 0 010 1.442l-2.846.813a3.75 3.75 0 00-2.576 2.576l-.813 2.846a.75.75 0 01-1.442 0l-.813-2.846a3.75 3.75 0 00-2.576-2.576l-2.846-.813a.75.75 0 010-1.442l2.846-.813A3.75 3.75 0 008.28 7.89l.813-2.846A.75.75 0 019 4.5zM18 1.5a.75.75 0 01.728.568l.258 1.036c.236.94.97 1.674 1.91 1.91l1.036.258a.75.75 0 010 1.456l-1.036.258c-.94.236-1.674.97-1.91 1.91l-.258 1.036a.75.75 0 01-1.456 0l-.258-1.036a2.625 2.625 0 00-1.91-1.91l-1.036-.258a.75.75 0 010-1.456l1.036-.258a2.625 2.625 0 001.91-1.91l.258-1.036A.75.75 0 0118 1.5zM16.5 15a.75.75 0 01.712.513l.394 1.183c.15.447.5.799.948.948l1.183.395a.75.75 0 010 1.422l-1.183.395c-.447.15-.799.5-.948.948l-.395 1.183a.75.75 0 01-1.422 0l-.395-1.183a1.5 1.5 0 00-.948-.948l-1.183-.395a.75.75 0 010-1.422l1.183-.395c.447-.15.799-.5.948-.948l.395-1.183A.75.75 0 0116.5 15z"/>'
        }
    }

    # Render each dimension card
    for dim_key, config in dimension_configs.items():
        dim_data = dimensions.get(dim_key, {})
        if isinstance(dim_data, dict):
            # ``None`` means the LLM call failed; keep it distinct from a
            # legitimate zero score.
            error = dim_data.get('error')
            score = None if error else dim_data.get('score')
            details = dim_data.get('details', {})
            observations = dim_data.get('llm_observations', dim_data.get('observations', []))
            rationale = dim_data.get('rationale', '')
        else:
            score = 0
            details = {}
            observations = []
            error = None
            rationale = ''

        html += render_dimension_card(
            name=config['name'],
            score=score,
            details=details,
            observations=observations,
            icon_path=config['icon'],
            error=error,
            rationale=rationale,
        )

    # Close the dashboard grid
    html += """
    </div>
    """

    return html


def render_scores_explanation():
    """
    Render the "What the scores mean" tab. Written for non-technical app
    developers in plain language, user-focused, concise. Describes the
    hybrid algorithm + LLM approach, per-dimension scoring, sub-scores,
    score bands, the pass threshold, and category-aware judgement.
    """
    return """
    <div class="scores-explanation-container" style="padding: 2rem; max-width: 1200px; margin: 0 auto;">
        <div class="intro-section" style="margin-bottom: 3rem;">
            <h2 style="color: var(--accent-text-dark); margin-bottom: 1.5rem;">How App Judge scores apps</h2>
            <p style="font-size: 1.1rem; line-height: 1.8; color: var(--text-primary); margin-bottom: 1.5rem;">
                App Judge evaluates Android apps across five UX dimensions. For each dimension, deterministic
                algorithms extract precise measurements from the app's screenshots and UI data, and a large
                language model (LLM) reads those measurements in context and adds judgement that numbers
                alone cannot capture. Every dimension gets a 0&ndash;100 score; the overall Quality Score is
                the weighted mean of the five.
            </p>
        </div>

        <!-- Score bands + pass threshold -->
        <div class="metric-explanation" style="margin-bottom: 3rem; background-color: #f1f5f9; padding: 2rem; border-radius: 1rem;">
            <h3 style="color: var(--accent-text-dark); margin-bottom: 1rem;">Score bands</h3>
            <ul style="line-height: 1.8;">
                <li><strong>Excellent</strong>: 80 or above.</li>
                <li><strong>Good</strong>: 60&ndash;79.</li>
                <li><strong>Fair</strong>: 40&ndash;59.</li>
                <li><strong>Poor</strong>: below 40.</li>
            </ul>
            <p style="line-height: 1.7; margin-top: 1rem;">
                A separate <strong>pass threshold of 50</strong> is used per dimension on the Quality Score tab:
                a dimension passes if it scored 50 or above.
            </p>
        </div>

        <!-- Visual Design -->
        <div class="metric-explanation" style="margin-bottom: 3rem; background-color: #faf5ff; padding: 2rem; border-radius: 1rem;">
            <h3 style="color: #6b21a8; margin-bottom: 1rem;">
                <svg xmlns="http://www.w3.org/2000/svg" style="width: 24px; height: 24px; vertical-align: middle; margin-right: 0.5rem;" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9.53 16.122a3 3 0 00-5.78 1.128 2.25 2.25 0 01-2.4 2.245 4.5 4.5 0 008.4-2.245c0-.399-.078-.78-.22-1.128zm0 0a15.998 15.998 0 003.388-1.62m-5.043-.025a15.994 15.994 0 011.622-3.395m3.42 3.42a15.995 15.995 0 004.764-4.648l3.876-5.814a1.151 1.151 0 00-1.597-1.597L14.146 6.32a15.996 15.996 0 00-4.649 4.763m3.42 3.42a6.776 6.776 0 00-3.42-3.42" />
                </svg>
                Visual Design
            </h3>
            <h4 style="margin-bottom: 0.5rem;">What we check</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">
                We analyse the colour palette on each screen and how consistently it's used across the app.
                The LLM then judges whether colour roles, typography, and layout stay coherent throughout.
                Consistent visual design helps users feel confident and reduces cognitive friction.
            </p>
            <h4 style="margin-bottom: 0.5rem;">Component sub-scores (1&ndash;10)</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">Colour Harmony, Typography, Layout, Palette Diversity.</p>
            <h4 style="margin-bottom: 0.5rem;">How to score well</h4>
            <ul style="line-height: 1.8;">
                <li>Use a defined palette consistently across all screens.</li>
                <li>Keep the same colour roles for similar UI elements (buttons, headers, destructive actions).</li>
                <li>Avoid dramatic colour shifts between screens.</li>
                <li>Stick to one icon family, since mixing sets breaks cohesion.</li>
            </ul>
        </div>

        <!-- Navigation Clarity -->
        <div class="metric-explanation" style="margin-bottom: 3rem; background-color: #f0fdf4; padding: 2rem; border-radius: 1rem;">
            <h3 style="color: var(--color-success); margin-bottom: 1rem;">
                <svg xmlns="http://www.w3.org/2000/svg" style="width: 24px; height: 24px; vertical-align: middle; margin-right: 0.5rem;" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 6.75V15m6-6v8.25m.503 3.498l4.875-2.437c.381-.19.622-.58.622-1.006V4.82c0-.836-.88-1.38-1.628-1.006l-4.869 2.434c-.317.159-.69.159-1.007 0L9.503 3.82a1.125 1.125 0 00-1.008 0L3.622 6.254a1.125 1.125 0 00-.622 1.006v10.257c0 .836.88 1.38 1.628 1.006l4.869-2.434a1.125 1.125 0 011.007 0l4.994 2.497c.317.158.69.158 1.007 0z" />
                </svg>
                Navigation Clarity
            </h3>
            <h4 style="margin-bottom: 0.5rem;">What we check</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">
                We map the app's screens as a graph (unique screens, how they connect, dead-ends, average
                depth from the home screen) and note any elements that looked clickable but didn't respond.
                The LLM then judges whether navigation feels predictable, labels describe their destinations,
                and users always have a clear way back.
            </p>
            <h4 style="margin-bottom: 0.5rem;">Component sub-scores (1&ndash;10)</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">Structure, Consistency, Discoverability.</p>
            <h4 style="margin-bottom: 0.5rem;">How to score well</h4>
            <ul style="line-height: 1.8;">
                <li>Keep most features within 3&ndash;4 taps of home.</li>
                <li>Show the current location visibly on the bottom navigation or rail.</li>
                <li>Give every screen a clear back or close action so users are never trapped on a dead-end.</li>
                <li>Use concrete labels ("Save", "Delete") instead of generic ones ("Next", "Go").</li>
            </ul>
        </div>

        <!-- Accessibility -->
        <div class="metric-explanation" style="margin-bottom: 3rem; background-color: #eff6ff; padding: 2rem; border-radius: 1rem;">
            <h3 style="color: #1e40af; margin-bottom: 1rem;">
                <svg xmlns="http://www.w3.org/2000/svg" style="width: 24px; height: 24px; vertical-align: middle; margin-right: 0.5rem;" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                </svg>
                Accessibility
            </h3>
            <h4 style="margin-bottom: 0.5rem;">What we check</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">
                We measure WCAG contrast ratios, touch-target sizes, and content-description coverage on every
                interactive element. The LLM then verifies each finding against the screenshot and flags extra
                issues automated tools miss, such as vague link purpose, colour-only information, redundant
                role words in labels, and text that might truncate at larger font sizes. Good accessibility
                ensures the app can be used by everyone, including users with visual or motor impairments.
            </p>
            <h4 style="margin-bottom: 0.5rem;">Component sub-scores (1&ndash;10)</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">Contrast, Touch Targets, Labelling.</p>
            <h4 style="margin-bottom: 0.5rem;">How to score well</h4>
            <ul style="line-height: 1.8;">
                <li>Aim for WCAG AA contrast (at least 4.5:1 for normal text, 3:1 for large text).</li>
                <li>Make every interactive element at least 48&nbsp;&times;&nbsp;48&nbsp;dp with ~8&nbsp;dp separation.</li>
                <li>Give actionable elements a content description that names their purpose, not their role.</li>
                <li>Never convey information by colour alone. Pair colour with an icon or text cue.</li>
            </ul>
        </div>

        <!-- Content Quality -->
        <div class="metric-explanation" style="margin-bottom: 3rem; background-color: #fefce8; padding: 2rem; border-radius: 1rem;">
            <h3 style="color: #a16207; margin-bottom: 1rem;">
                <svg xmlns="http://www.w3.org/2000/svg" style="width: 24px; height: 24px; vertical-align: middle; margin-right: 0.5rem;" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                Content Quality
            </h3>
            <h4 style="margin-bottom: 0.5rem;">What we check</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">
                We extract the text on every screen and measure readability, terminology consistency (flagging
                where the same concept is named differently on different screens), error-message patterns,
                and unexplained acronyms. The LLM then judges whether the writing is clear, jargon is
                justified, and error messages actually help users recover.
            </p>
            <h4 style="margin-bottom: 0.5rem;">Component sub-scores (1&ndash;10)</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">Clarity, Organisation, Writing.</p>
            <h4 style="margin-bottom: 0.5rem;">How to score well</h4>
            <ul style="line-height: 1.8;">
                <li>Use the same name for the same concept on every screen.</li>
                <li>Replace vague button labels with concrete verbs ("Save", "Delete", "Undo").</li>
                <li>Every error message should say what went wrong AND how to fix it.</li>
                <li>Target Grade 6&ndash;8 reading level for general-audience UIs.</li>
            </ul>
        </div>

        <!-- Overall UX -->
        <div class="metric-explanation" style="margin-bottom: 3rem; background-color: #fef2f2; padding: 2rem; border-radius: 1rem;">
            <h3 style="color: #b91c1c; margin-bottom: 1rem;">
                <svg xmlns="http://www.w3.org/2000/svg" style="width: 24px; height: 24px; vertical-align: middle; margin-right: 0.5rem;" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M14.828 14.828a4 4 0 01-5.656 0M9 10h.01M15 10h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
                Overall UX
            </h3>
            <h4 style="margin-bottom: 0.5rem;">What we check</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">
                We combine the other four dimension scores with a selection of key screenshots and any
                stability data (crashes, ANRs) and ask the LLM to synthesise the app's overall experience.
                This dimension captures first impression, how smoothly primary tasks complete, and
                cross-dimension compounding. A low-contrast button on a crowded screen is worse than either
                problem alone.
            </p>
            <h4 style="margin-bottom: 0.5rem;">Component sub-scores (1&ndash;10)</h4>
            <p style="line-height: 1.6; margin-bottom: 1rem;">First Impression, Efficiency, Polish.</p>
            <h4 style="margin-bottom: 0.5rem;">How to score well</h4>
            <ul style="line-height: 1.8;">
                <li>Make the home screen communicate what the app does at a glance.</li>
                <li>Keep primary tasks fast by using fewer screens and fewer modal interruptions.</li>
                <li>Ship stable builds. A single crash on a primary flow damages the impression disproportionately.</li>
                <li>Avoid patterns that compound across dimensions on the same screen.</li>
            </ul>
        </div>

        <!-- Category-aware -->
        <div class="metric-explanation" style="margin-bottom: 3rem; background-color: #f5f3ff; padding: 2rem; border-radius: 1rem;">
            <h3 style="color: #5b21b6; margin-bottom: 1rem;">Category-aware judgement</h3>
            <p style="line-height: 1.7; margin-bottom: 1rem;">
                App Judge recognises five categories: <strong>Mental Health</strong>, <strong>Fitness</strong>,
                <strong>Cooking</strong>, <strong>Education</strong>, and <strong>Productivity</strong>, plus
                a <strong>Default</strong> fallback. Each carries research-grounded expectations: Mental
                Health expects respectful person-centred language and fast access to support; Cooking expects
                precise quantities and timings on instructions; Productivity expects terse microcopy with
                quick capture and undo; and so on.
            </p>
            <p style="line-height: 1.7;">
                The LLM always checks whether the app actually matches its category's prototypical pattern first,
                and softens any category-specific criticism when it doesn't. A reference-style encyclopaedia in
                <em>Education</em> isn't judged as a lesson-based app; a content-library exercise app in
                <em>Fitness</em> isn't judged as a workout tracker. Category is a hint, not a rubric.
            </p>
        </div>

        <!-- Final Notes -->
        <div class="conclusion-section" style="background-color: #f3f4f6; padding: 2rem; border-radius: 1rem;">
            <h3 style="color: var(--accent-text-dark); margin-bottom: 1rem;">Overall Quality Score</h3>
            <p style="line-height: 1.8; margin-bottom: 1rem;">
                The overall Quality Score is the weighted mean of the five dimension scores. Weights come from
                a separate LLM call that adapts to the app's context; category-default weight profiles serve as
                a fallback.
            </p>
            <p style="line-height: 1.8;">
                This assessment focuses on what can be measured and judged automatically from screenshots, UI
                data, and exploration. Real users bring context no automated system can replicate, so use the
                report as a data-driven starting point, not an absolute verdict. When a dimension scores below
                50, the themes and recommendations on that dimension's own tab are the fastest route from score
                to an action item.
            </p>
            <div style="background-color: #dbeafe; padding: 1rem; border-radius: 0.5rem; margin-top: 1.5rem;">
                <p style="margin: 0; font-weight: 500;">
                    <strong>Tip:</strong> Focus first on the lowest-scoring dimensions that carry high weight on
                    the Quality Score tab. Accessibility and Navigation Clarity usually drive user-perceived
                    quality more than Visual Design, so fixes there tend to have the highest return.
                </p>
            </div>
        </div>
    </div>
    """


def render_no_metrics_message():
    """Render message when no quality metrics are available."""
    return """
    <div class="dashboard-grid">
        <div class="dashboard-card span-12">
            <div class="card-header">
                <h3 class="card-title">App Quality Metrics</h3>
            </div>
            <div class="no-metrics-message">
                <p>Quality metrics analysis is not available for this report.</p>
                <p>Please ensure the analysis was run with the latest version of App Judge.</p>
            </div>
        </div>
    </div>
    """
