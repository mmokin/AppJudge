#!/usr/bin/env python3
"""Render the colour and visual-design report surfaces."""

import logging
from datetime import datetime


def _safe_score(value, default=0):
    """Return a numeric score, treating missing/None LLM scores as default."""
    return value if isinstance(value, (int, float)) else default


def safe_html_generation(func):
    """Return empty HTML if a renderer fails."""
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            logging.error(f"Error generating HTML in {func.__name__}: {e}")
            return ""  # Return empty string on error
    return wrapper

def get_app_info_section(app_info):
    """Returns HTML for the app information section."""
    info = {
        'package': app_info.get('package', 'Unknown'),
        'main_activity': app_info.get('main_activity', 'Unknown'),
        'device_model': app_info.get('device_model', 'Unknown'),
        'sdk_version': app_info.get('sdk_version', 'Unknown'),
        'test_date': app_info.get('test_date', 'Unknown'),
        'test_duration': app_info.get('test_duration', '0.00 seconds'),
        'screens_analyzed': app_info.get('screens_analyzed', 0),
        'total_screens': app_info.get('total_screens', 0)
    }
    
    return f"""
<div class="dashboard-card span-6">
    <div class="card-header">
        <h3 class="card-title">
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor">
                <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8zm-1-14h2v6h-2zm0 8h2v2h-2z"/>
            </svg>
            App Information
        </h3>
    </div>
    <table class="app-info-table">
        <tr><td>Package</td><td>{info['package']}</td></tr>
        <tr><td>Main Activity</td><td>{info['main_activity']}</td></tr>
        <tr><td>Device Model</td><td>{info['device_model']}</td></tr>
        <tr><td>Android SDK</td><td>{info['sdk_version']}</td></tr>
        <tr><td>Test Date</td><td>{info['test_date']}</td></tr>
        <tr><td>Test Duration</td><td>{info['test_duration']}</td></tr>
    </table>
</div>"""

def get_infographic_card(score, title, subtitle, card_class):
    """Returns HTML for an infographic card."""
    return f"""
<div class="dashboard-card span-4 infographic-card {card_class}">
    <div class="metric-title">{title}</div>
    <div class="metric-value">{score:.1f}</div>
    <div class="metric-subtitle">{subtitle}</div>
</div>"""

def get_colour_distribution_card(app_scores):
    """Returns HTML for the color distribution infographic card."""
    diversity_score = _safe_score(app_scores.get('color_balance_score'), 50)
    

    if diversity_score >= 70:
        diversity_level = "High Diversity"
        card_class = "diverse"
    elif diversity_score >= 40:
        diversity_level = "Moderate Diversity"
        card_class = "balanced"
    else:
        diversity_level = "Low Diversity"
        card_class = "uniform"
    
    return f"""
<div class="dashboard-card span-4 infographic-card {card_class}">
    <div class="metric-title">Colour Palette Diversity</div>
    <div class="metric-value" style="font-size: 1.8rem;">{diversity_level}</div>
    <div class="metric-subtitle" style="margin-top: 10px;">Score: {diversity_score:.0f}%</div>
</div>"""

def get_gauge_section():
    """Returns HTML for the color metrics visualization section."""
    return """
<div class="dashboard-card span-6">
    <div class="card-header">
        <h3 class="card-title">
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor">
                <path d="M3 17v2h6v-2H3zM3 5v2h10V5H3zm10 16v-2h8v-2h-8v-2h-2v6h2zM7 9v2H3v2h4v2h2V9H7zm14 4v-2H11v2h10zm-6-4h2V7h4V5h-4V3h-2v6z"/>
            </svg>
            Colour Metrics Overview
        </h3>
    </div>
    
    <!-- SVG gradient definitions for gauges -->
    <svg width="0" height="0" style="position: absolute;">
        <defs>
            <linearGradient id="consistencyGradient" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" style="stop-color: #4776E6; stop-opacity:1" />
                <stop offset="100%" style="stop-color: #8E54E9; stop-opacity:1" />
            </linearGradient>
            <linearGradient id="accessibilityGradient" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" style="stop-color: #3498db; stop-opacity:1" />
                <stop offset="100%" style="stop-color: #2980b9; stop-opacity:1" />
            </linearGradient>
            <linearGradient id="diversityGradient" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" style="stop-color: #2ecc71; stop-opacity:1" />
                <stop offset="100%" style="stop-color: #27ae60; stop-opacity:1" />
            </linearGradient>
        </defs>
    </svg>
    
    <!-- Colour Metrics -->
    <div class="gauge-section-title">Color Quality Metrics</div>
    <div class="gauge-container">
        <div class="gauge">
            <div class="gauge-title">Color Consistency</div>
            <svg viewBox="0 0 120 120">
                <circle class="gauge-bg" cx="60" cy="60" r="50"/>
                <circle class="gauge-fill" id="consistencyGauge" cx="60" cy="60" r="50"
                    stroke-dasharray="0 314.16" stroke="url(#consistencyGradient)" />
            </svg>
            <div class="gauge-value" id="consistencyValue">0%</div>
        </div>
        
        <div class="gauge">
            <div class="gauge-title">WCAG Compliance</div>
            <svg viewBox="0 0 120 120">
                <circle class="gauge-bg" cx="60" cy="60" r="50"/>
                <circle class="gauge-fill" id="accessibilityGauge" cx="60" cy="60" r="50"
                    stroke-dasharray="0 314.16" stroke="url(#accessibilityGradient)" />
            </svg>
            <div class="gauge-value" id="accessibilityValue">0%</div>
        </div>
        
        <div class="gauge">
            <div class="gauge-title">Palette Diversity</div>
            <svg viewBox="0 0 120 120">
                <circle class="gauge-bg" cx="60" cy="60" r="50"/>
                <circle class="gauge-fill" id="diversityGauge" cx="60" cy="60" r="50"
                    stroke-dasharray="0 314.16" stroke="url(#diversityGradient)" />
            </svg>
            <div class="gauge-value" id="diversityValue">0%</div>
        </div>
    </div>
    
    <div class="tooltip" style="margin-top: 15px; display: inline-block;">
        <strong style="font-size: 0.85rem; color: #5271ff;">What do these scores mean?</strong>
        <span class="tooltip-text">
            <strong>Color Consistency:</strong> Measures how consistent the color palette is across screens, supporting visual predictability.<br><br>
            <strong>WCAG Compliance:</strong> Percentage of text elements meeting WCAG accessibility standards for contrast.<br><br>
            <strong>Palette Diversity:</strong> Evaluates the variety in the color palette while maintaining coherence.<br><br>
        </span>
    </div>
    
    <style>
    .gauge-section-title {
        font-size: 0.9rem;
        font-weight: 500;
        color: #64748b;
        margin: 15px 0 10px 0;
        padding-bottom: 5px;
        border-bottom: 1px solid #e2e8f0;
    }
    .gauge-container {
        margin-bottom: 15px;
    }
    </style>
</div>"""

@safe_html_generation
def generate_color_metrics_bars_html(color_metrics):
    """Generate HTML for color metrics display."""
    if not color_metrics:
        return ""
    
    html = """
    <h4 class="recommendation-title">Color Quality Analysis</h4>
    <div class="recommendation-content">
        <p>Analysis of color usage patterns across the application.</p>
        <div class="color-metrics">
    """
    

    if 'consistency' in color_metrics:
        consistency_score = _safe_score(color_metrics['consistency'])
        bar_color = "#2ecc71" if consistency_score >= 75 else "#f1c40f" if consistency_score >= 50 else "#e74c3c"
        html += f"""
        <div class="color-metric-row">
            <div class="color-metric-label">Consistency</div>
            <div class="color-metric-bar-container">
                <div class="color-metric-bar" style="width: {consistency_score}%; background-color: {bar_color};"></div>
            </div>
            <div class="color-metric-value">{consistency_score}%</div>
        </div>
        """


    if 'accessibility' in color_metrics:
        accessibility_score = _safe_score(color_metrics['accessibility'])
        bar_color = "#2ecc71" if accessibility_score >= 90 else "#f1c40f" if accessibility_score >= 70 else "#e74c3c"
        html += f"""
        <div class="color-metric-row">
            <div class="color-metric-label">WCAG Compliance</div>
            <div class="color-metric-bar-container">
                <div class="color-metric-bar" style="width: {accessibility_score}%; background-color: {bar_color};"></div>
            </div>
            <div class="color-metric-value">{accessibility_score}%</div>
        </div>
        """
    
    html += """
        </div>
    </div>
    """
    
    return html

@safe_html_generation
def generate_recommendations(app_scores):
    """Generate recommendation HTML based on scores."""
    try:
        recommendations = ""
        

        color_consistency_score = _safe_score(app_scores.get('color_consistency_score'), 50)
        color_balance_score = _safe_score(app_scores.get('color_balance_score'), 50)
        
        # Color consistency recommendations
        if color_consistency_score >= 75:
            recommendations += """
            <li><strong>Visual Consistency (Excellent):</strong> Your chosen colours are applied predictably across screens, reducing cognitive load for users navigating between different sections</li>
            <li><strong>User Impact:</strong> High consistency reduces cognitive load by providing a stable, predictable visual environment</li>
    """
        elif color_consistency_score >= 50:
            recommendations += """
            <li><strong>Visual Consistency (Moderate):</strong> Some screens deviate from the core colour scheme. Standardise colour usage by creating a style guide that maps specific colours to UI elements (e.g., primary actions, navigation, content areas)</li>
            <li><strong>User Impact:</strong> Inconsistent colour usage can increase confusion and reduce user trust</li>
    """
        else:
            recommendations += """
            <li><strong>Visual Consistency (Low):</strong> Significant colour variations between screens create unpredictability. Establish a core palette of 4-6 colours and apply them consistently to similar UI elements across all screens</li>
            <li><strong>User Impact:</strong> Low consistency significantly increases cognitive load, leading to a poor user experience</li>
    """
        
        # Palette diversity recommendations (separate from consistency)
        if color_balance_score < 40:
            recommendations += """
            <li><strong>Palette Range (Limited):</strong> Your colour palette may be too restrictive. Consider adding 2-3 complementary colours to help users distinguish between different functional areas (e.g., primary content vs navigation)</li>
            <li><strong>Design Tip:</strong> A diverse palette applied consistently is ideal - each colour should have a clear purpose and be used predictably throughout the app</li>
    """
        elif color_balance_score >= 70:
            recommendations += """
            <li><strong>Palette Range (Diverse):</strong> Good variety in the colour palette. Ensure each colour serves a specific purpose (e.g., distinct colours for primary actions vs informational content)</li>
            <li><strong>Design Tip:</strong> Maintain this diversity while ensuring consistent application - users should learn what each colour represents</li>
    """
        else:
            recommendations += """
            <li><strong>Palette Range (Moderate):</strong> Adequate colour variety. Consider whether additional colours could help distinguish between different types of content or features</li>
            <li><strong>Design Tip:</strong> Balance is key - too few colours can be monotonous, too many can be overwhelming</li>
    """
        
        # Add accessibility recommendations based on contrast analysis
        contrast_data = app_scores.get('contrast_data', {})
        if contrast_data and isinstance(contrast_data, dict):
            total_screens = max(1, len(contrast_data))  # Avoid division by zero
            
            # Count passing screens safely
            passing_screens = 0
            for screen_data in contrast_data.values():
                if isinstance(screen_data, list):
                    if any(check.get('contrast_result', {}).get('wcag_aa_normal', False) 
                          for check in screen_data if isinstance(check, dict)):
                        passing_screens += 1
            
            passing_percentage = (passing_screens / total_screens) * 100
            
            if passing_percentage < 50:
                recommendations += """
                <li>Text contrast issues detected - many screens don't meet WCAG AA standards</li>
                <li>Improve contrast between text and background colors for better readability</li>
        """
            elif passing_percentage < 80:
                recommendations += """
                <li>Some text contrast issues detected - review screens for accessibility improvements</li>
        """
            else:
                recommendations += """
                <li>Good text contrast across most screens, meeting accessibility guidelines</li>
        """
        
        return recommendations
    
    except Exception as e:
        print(f"Error generating recommendations: {e}")
        return """
        <li>Color analysis shows opportunities for improvement in consistency and accessibility</li>
        <li>Review text contrast for compliance with WCAG standards</li>
        """

def _compute_palette_composition(analysis_results):
    """Summarise the aggregate palette shape across every analysed screen.

    Returns a dict of facts the LLM already sees in its evidence block
    but that weren't otherwise surfaced to the reader: distinct count,
    3-way neutral/cool/warm split, saturation mean + band, lightness
    range + band. Returns ``None`` when there's no colour data.

    Colours with saturation under ``_NEUTRAL_SAT_THRESHOLD`` (15 %) are
    bucketed as NEUTRAL — not cool or warm. Without this split, pure
    greys and off-white surfaces (whose hue defaults to 0°) fall into
    the ``warm`` bucket via the hue test and badly misrepresent palettes
    where neutrals dominate (Wikipedia's palette was showing as
    "36 % warm" when it's actually ~67 % neutral greys / whites).
    """
    if not analysis_results:
        return None
    import colorsys as _c
    _NEUTRAL_SAT_THRESHOLD = 15.0  # %
    total_pct = 0.0
    distinct = set()
    sat_sum = 0.0
    sat_wsum = 0.0
    lightness = []
    cool_pct = 0.0
    warm_pct = 0.0
    neutral_pct = 0.0
    for r in analysis_results:
        for c in (r.get('colors') or []):
            hx = (c.get('hex') or '').strip().lstrip('#').lower()
            pct = c.get('percentage', 0) or 0
            if len(hx) != 6 or pct <= 0:
                continue
            try:
                rgb = [int(hx[i:i+2], 16) / 255.0 for i in (0, 2, 4)]
            except ValueError:
                continue
            h, l, s = _c.rgb_to_hls(*rgb)
            hue = h * 360
            sat = s * 100
            light = l * 100
            distinct.add(hx)
            total_pct += pct
            sat_sum += sat * pct
            sat_wsum += pct
            lightness.append(light)
            if sat < _NEUTRAL_SAT_THRESHOLD:
                neutral_pct += pct
            elif 180 <= hue <= 300:
                cool_pct += pct
            else:
                warm_pct += pct
    if total_pct <= 0 or not lightness:
        return None
    # Rounding-safe 3-way split. Compute neutral + cool from raw weights,
    # then assign warm = 100 - (neutral + cool) so the three always sum
    # to exactly 100 even after per-bucket rounding.
    neutral = round((neutral_pct / total_pct) * 100)
    cool = round((cool_pct / total_pct) * 100)
    warm = max(0, 100 - neutral - cool)
    mean_sat = round(sat_sum / sat_wsum) if sat_wsum else 0
    sat_band = "vivid" if mean_sat >= 60 else "moderate" if mean_sat >= 30 else "subdued"
    min_l = round(min(lightness))
    max_l = round(max(lightness))
    l_spread = max_l - min_l
    light_band = "broad" if l_spread > 40 else "moderate" if l_spread > 20 else "narrow"
    return {
        "distinct": len(distinct),
        "screens": len(analysis_results),
        "neutral_pct": neutral,
        "cool_pct": cool,
        "warm_pct": warm,
        "mean_sat": mean_sat,
        "sat_band": sat_band,
        "min_l": min_l,
        "max_l": max_l,
        "light_band": light_band,
    }


def _render_palette_composition(analysis_results):
    """Render the Palette Composition fact panel for the Colour Analysis
    right column. Four computed facts that complement the pie chart
    (which shows distribution) by summarising palette shape. Returns an
    empty string when no colour data is available."""
    stats = _compute_palette_composition(analysis_results)
    if not stats:
        return ""
    return f'''
        <div class="palette-composition-panel">
            <h4 class="recommendation-title">Palette Composition</h4>
            <ul class="palette-composition-list">
                <li><strong>{stats["distinct"]}</strong> distinct dominant colours across {stats["screens"]} screens</li>
                <li>Temperature: <strong>{stats["neutral_pct"]}%</strong> neutral / <strong>{stats["cool_pct"]}%</strong> cool / <strong>{stats["warm_pct"]}%</strong> warm</li>
                <li>Saturation: <strong>{stats["sat_band"]}</strong> (mean {stats["mean_sat"]}%)</li>
                <li>Lightness range: <strong>{stats["light_band"]}</strong> (L{stats["min_l"]}–L{stats["max_l"]})</li>
            </ul>
        </div>'''


def _compute_palette_outliers(analysis_results, count: int = 3):
    """Identify screens whose top-5 palette diverges most from the consensus.

    Consensus = top-5 hex codes aggregated across every screen, weighted by
    the per-screen percentage contribution. Per-screen similarity = Jaccard
    of its top-5 vs the consensus top-5. Screens with the lowest similarity
    are the outliers that drag the cross-screen consistency score down.

    Returns up to ``count`` tuples ``(index, similarity, result_dict)``
    sorted ascending by similarity (most-outlying first). Returns an empty
    list when fewer than 3 screens are analysed (nothing meaningful to
    compare) or when no colour data is present.
    """
    if not analysis_results or len(analysis_results) < 3:
        return []
    consensus_weighted = {}
    per_screen_top5 = []
    for r in analysis_results:
        colours = (r.get('colors') or [])[:5]
        top5_set = set()
        for c in colours:
            hx = (c.get('hex') or '').strip().lower()
            pct = c.get('percentage', 0) or 0
            if hx:
                consensus_weighted[hx] = consensus_weighted.get(hx, 0) + pct
                top5_set.add(hx)
        per_screen_top5.append(top5_set)
    if not consensus_weighted:
        return []
    top_consensus = set(
        hx for hx, _ in sorted(consensus_weighted.items(), key=lambda kv: -kv[1])[:5]
    )
    scored = []
    for i, (r, top5) in enumerate(zip(analysis_results, per_screen_top5)):
        if not top5:
            continue
        union = top5 | top_consensus
        sim = len(top5 & top_consensus) / len(union) if union else 0
        scored.append((i, sim, r))
    scored.sort(key=lambda x: x[1])
    return scored[:count]


def _render_palette_outliers(analysis_results, consistency_score: float):
    """Render the Palette Outliers panel for the Colour Analysis left column.

    Shows the 2-3 screens driving the cross-screen consistency score below
    100%, each as a thumbnail that opens the full-size screenshot in a new
    tab. Hovering a thumbnail adds a faint blue focus ring; the card name
    and % match label sit beneath each image. Returns an empty string if
    the panel would be sparse (<2 outliers) — in that case the left column
    stays clean rather than showing a degenerate one-outlier panel.
    """
    outliers = _compute_palette_outliers(analysis_results, count=3)
    if len(outliers) < 2:
        return ""
    import os as _os
    items_html = ""
    for idx, sim, result in outliers:
        screenshot_path = result.get('path', result.get('screenshot', ''))
        if isinstance(screenshot_path, dict):
            img_src = screenshot_path.get('path', '#')
        else:
            img_src = screenshot_path or '#'
        if isinstance(img_src, str) and _os.path.isabs(img_src):
            img_src = img_src.replace('\\', '/')
        sc = result.get('screen_classification', {}) or {}
        screen_label = sc.get('screen_label') or sc.get('screen_type') or ""
        match_pct = round(sim * 100)
        caption_sub = (f"{match_pct}% palette match" +
                       (f" · {screen_label}" if screen_label else ""))
        # Button (not <a>) so clicks open the in-page lightbox instead of
        # navigating away. The JSON strings contain double-quote characters
        # that collide with the ``onclick="..."`` attribute delimiter and
        # silently break HTML parsing; HTML-escaping both args turns those
        # inner quotes into ``&quot;`` so the attribute stays well-formed
        # and the browser decodes them back to " before evaluating the JS.
        import json as _json
        import html as _html
        _src_attr = _html.escape(_json.dumps(img_src), quote=True)
        _caption = f"Screen {idx + 1} — {caption_sub}"
        _caption_attr = _html.escape(_json.dumps(_caption), quote=True)
        items_html += f'''
            <button class="palette-outlier" type="button"
                    onclick="appJudgeOpenLightbox({_src_attr}, {_caption_attr})"
                    title="Open enlarged preview">
                <div class="palette-outlier-img-wrap">
                    <img class="palette-outlier-img" src="{img_src}"
                         alt="Screen {idx+1} thumbnail" loading="lazy"/>
                </div>
                <div class="palette-outlier-caption">Screen {idx + 1}</div>
                <div class="palette-outlier-subcaption">{caption_sub}</div>
            </button>'''
    count_shown = len(outliers)
    return f'''
        <div class="palette-outliers-panel">
            <h4 class="recommendation-title">Palette Outliers</h4>
            <p class="palette-outliers-intro">
                These {count_shown} screens deviate most from the consensus palette.
            </p>
            <p class="palette-outliers-hint">
                Click a thumbnail to view an enlarged preview.
            </p>
            <div class="palette-outliers-grid outliers-{count_shown}">
                {items_html}
            </div>
        </div>'''


@safe_html_generation
def generate_dominant_colours_chart(analysis_results):
    """Generate HTML for dominant colours chart section."""
    if not analysis_results:
        return ""
    
    # Aggregate all colours from all screens
    colour_counts = {}
    total_pixels = 0
    
    for result in analysis_results:
        colors = result.get('colors', [])
        for color in colors:
            hex_color = color.get('hex', '#ccc')
            percentage = color.get('percentage', 0)
            
            if hex_color in colour_counts:
                colour_counts[hex_color] += percentage
            else:
                colour_counts[hex_color] = percentage
    
    total_percentage = sum(colour_counts.values())
    if total_percentage > 0:
        for hex_color in colour_counts:
            colour_counts[hex_color] = (colour_counts[hex_color] / total_percentage) * 100
    
    sorted_colours = sorted(colour_counts.items(), key=lambda x: x[1], reverse=True)[:10]
    
    html = """
    <div style="margin-bottom: 20px; padding: 15px; background-color: #f8fafc; border-radius: 8px;">
        <h4 class="recommendation-title">Dominant Colours Across All Screens</h4>
        <div style="display: flex; gap: 10px; flex-wrap: wrap; margin-top: 10px;">
    """
    
    for hex_color, percentage in sorted_colours:
        html += f"""
            <div style="display: flex; align-items: center; gap: 6px; padding: 4px 8px; background: white; border-radius: 4px; border: 1px solid #e5e7eb;">
                <div style="width: 24px; height: 24px; background-color: {hex_color}; border-radius: 4px; border: 1px solid #ddd;"></div>
                <span style="font-size: 0.85rem; color: #374151; font-weight: 500;">{percentage:.1f}%</span>
            </div>
        """
    
    html += """
        </div>
    </div>
    """
    
    return html

@safe_html_generation
def get_color_assessment_card(quality_rating, quality_description, balance_rating, balance_description, app_scores, analysis_results=None):
    """Returns HTML for the color assessment card."""
    try:
        if balance_rating is None:
            balance_rating = "Harmonious"
        if balance_description is None:
            balance_description = "The color palette has a good balance across the application."
        
        color_metrics = {
            'consistency': _safe_score(app_scores.get('color_consistency_score')),
            'accessibility': _safe_score(app_scores.get('accessibility_score'))
        }
        
        dominant_colours_html = generate_dominant_colours_chart(analysis_results) if analysis_results else ""

        consistency_score = _safe_score(app_scores.get('color_consistency_score'))
        consistency_band = 'excellent' if consistency_score >= 75 else 'moderate' if consistency_score >= 50 else 'low'
        num_screens = len(analysis_results) if analysis_results else 0

        outliers_html = _render_palette_outliers(analysis_results, consistency_score)
        composition_html = _render_palette_composition(analysis_results)

        return f"""
<div class="dashboard-card span-12">
    <div class="card-header">
        <h3 class="card-title">
            Colour Analysis
        </h3>
    </div>

    <div style="padding: var(--card-padding);">
        {dominant_colours_html}

        <div style="display: grid; grid-template-columns: 1.2fr 0.8fr; gap: 60px; margin-bottom: 20px;">
            <div>
                <h4 class="recommendation-title">Visual Consistency</h4>
                <div class="recommendation-content">
                    <p><strong>Consistency score: {consistency_score:.1f}%</strong> &mdash;
                    {consistency_band} consistency across {num_screens} analysed screens.</p>
                </div>
                {outliers_html}
            </div>

            <div style="padding-left: 20px;">
                <h4 class="recommendation-title">Colour Palette Overview</h4>
                <div id="colour-pie-chart" style="width: 100%; height: 360px; margin: 28px 0 24px;"></div>
                {composition_html}
            </div>
        </div>
    </div>
    
    <style>
    .color-metrics {{
        margin-top: 15px;
    }}
    .color-metric-row {{
        display: flex;
        align-items: center;
        margin-bottom: 8px;
    }}
    /* Namespaced to avoid collisions with report-wide metric classes. */
    .color-metric-label {{
        width: 120px;
        text-align: right;
        padding-right: 10px;
        font-size: 0.9rem;
    }}
    .color-metric-bar-container {{
        flex-grow: 1;
        height: 12px;
        background-color: #f1f1f1;
        border-radius: 6px;
        overflow: hidden;
    }}
    .color-metric-bar {{
        height: 100%;
        border-radius: 6px;
    }}
    .color-metric-value {{
        width: 40px;
        text-align: right;
        padding-left: 10px;
        font-size: 0.85rem;
        color: #666;
    }}
    </style>
</div>"""
    except Exception as e:
        import traceback
        print(f"Error generating color assessment card: {e}")
        print(f"Traceback: {traceback.format_exc()}")
        return """
<div class="dashboard-card span-12">
    <div class="card-header">
        <h3 class="card-title">Colour Quality & Accessibility Assessment</h3>
    </div>
    <div class="recommendation-card">
        <h4 class="recommendation-title">Color Analysis</h4>
        <div class="recommendation-content">
            <p>Colour analysis examines how consistently and effectively the app applies its colour palette across screens, and whether text and interactive elements meet accessibility contrast standards.</p>
            <p>The assessment covers palette consistency, diversity, and WCAG compliance to identify areas where colour usage supports or hinders the user experience.</p>
        </div>
    </div>
</div>"""

# Moved up to avoid definition after usage issues

@safe_html_generation
def generate_color_profile_html(result):
    """Generate HTML for color profile display."""
    if 'color_profile' not in result:
        return ""
        
    profile_html = """
    <div style="margin-top: 12px;">
        <div style="font-size: 0.85rem; font-weight: 500; margin-bottom: 4px;">Color Profile:</div>
        <div style="display: flex; flex-wrap: wrap; gap: 4px;">
    """
    
    color_profile = result.get('color_profile', {})
    
    if color_profile.get('high_contrast', False):
        profile_html += '<span style="display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 0.75rem; background-color: #3498db; color: #fff;">High Contrast</span>'
    
    if color_profile.get('monochromatic', False):
        profile_html += '<span style="display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 0.75rem; background-color: #95a5a6; color: #fff;">Monochromatic</span>'
        
    if color_profile.get('vibrant', False):
        profile_html += '<span style="display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 0.75rem; background-color: #e74c3c; color: #fff;">Vibrant</span>'
        
    if color_profile.get('muted', False):
        profile_html += '<span style="display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 0.75rem; background-color: #7f8c8d; color: #fff;">Muted</span>'
        
    if not any([color_profile.get('high_contrast'), color_profile.get('monochromatic'), 
                color_profile.get('vibrant'), color_profile.get('muted')]):
        profile_html += '<span style="display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 0.75rem; background-color: #2ecc71; color: #fff;">Balanced</span>'
    
    profile_html += """
        </div>
    </div>
    """
    
    return profile_html

@safe_html_generation
def generate_contrast_html(result):
    """Generate HTML for contrast accessibility display."""
    if 'contrast_checks' not in result or not result.get('contrast_checks', []):
        return ""
        
    has_aa_normal = any(check.get('contrast_result', {}).get('wcag_aa_normal', False) 
                       for check in result.get('contrast_checks', []))
    has_aa_large = any(check.get('contrast_result', {}).get('wcag_aa_large', False) 
                      for check in result.get('contrast_checks', []))
    
    status_color = "#e74c3c"  # Default red for fail
    status_label = "Below WCAG Standards"
    
    if has_aa_normal:
        status_color = "#2ecc71"  # Green for AA pass
        status_label = "WCAG AA Compliant"
    elif has_aa_large:
        status_color = "#f1c40f"  # Yellow for AA large only
        status_label = "WCAG AA (Large Text Only)"
    
    max_ratio = 0
    for check in result.get('contrast_checks', []):
        if 'contrast_result' in check:
            ratio = check.get('contrast_result', {}).get('ratio', 0)
            if ratio > max_ratio:
                max_ratio = ratio
    
    contrast_html = f"""
    <div style="margin-top: 12px;">
        <div style="font-size: 0.85rem; font-weight: 500; margin-bottom: 4px;">Text Contrast Accessibility:</div>
        <div style="display: flex; align-items: center; gap: 6px;">
            <span style="display: inline-block; width: 12px; height: 12px; border-radius: 50%; background-color: {status_color};"></span>
            <span style="font-size: 0.8rem;">{status_label}</span>
        </div>
        <div style="font-size: 0.75rem; color: #666; margin-top: 2px;">
            Ratio: {max_ratio}:1
        </div>
    </div>
    """
    
    return contrast_html

def get_screenshot_grid(analysis_results, screens_analyzed=None, total_screens=None):
    """Returns HTML for the screenshots analysis grid."""
    screenshots_html = ""
    import os
    import logging
    logger = logging.getLogger(__name__)
    
    # HTML lives in analysis_runs/<run_id>/, not beside the screenshot states
    # folder, so use browser-safe absolute paths here.
    output_dir = None
    
    for i, result in enumerate(analysis_results):
        screenshot_path = result.get('path', result.get('screenshot', ''))
        logger.debug(f"Processing screenshot {i+1}: {screenshot_path}")
        
        if isinstance(screenshot_path, dict):
            # If it's a dictionary, extract the relevant fields
            activity = screenshot_path.get('activity', 'Unknown')
            package = screenshot_path.get('package', 'Unknown')
            screenshot_img_path = screenshot_path.get('path', '#')
        else:
            activity = 'Unknown'
            package = 'Unknown'
            screenshot_img_path = screenshot_path
            
            if isinstance(screenshot_img_path, str):
                import os
                filename = os.path.basename(screenshot_img_path)
                if filename.startswith('screen_'):
                    state_file = screenshot_img_path.replace('screen_', 'state_').replace('.png', '.json')
                    if os.path.exists(state_file):
                        try:
                            import json
                            with open(state_file, 'r') as f:
                                state_data = json.load(f)
                                activity = state_data.get('foreground_activity', 'Unknown')
                                package = state_data.get('package_name', 'Unknown')
                        except Exception as e:
                            logger.error(f"Error reading state file {state_file}: {e}")
        
        # Absolute path → forward-slash normalised (Windows-compatible, browsers OK)
        if isinstance(screenshot_img_path, str) and os.path.isabs(screenshot_img_path):
            screenshot_img_path = screenshot_img_path.replace('\\', '/')
        
        # If path is not valid, use a placeholder
        if not screenshot_img_path or screenshot_img_path == '#':
            logger.warning(f"Missing screenshot path for result {i+1}, using placeholder")
            screenshot_img_path = "data:image/svg+xml;charset=UTF-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%22200%22%20height%3D%22250%22%20viewBox%3D%220%200%20200%20250%22%3E%3Crect%20fill%3D%22%23f0f0f0%22%20width%3D%22200%22%20height%3D%22250%22%2F%3E%3Ctext%20fill%3D%22%23999%22%20font-family%3D%22sans-serif%22%20font-size%3D%2214%22%20dy%3D%2210.5%22%20font-weight%3D%22bold%22%20x%3D%2270%22%20y%3D%22125%22%3ENo%20Image%3C%2Ftext%3E%3C%2Fsvg%3E"
        
        if activity != 'Unknown':
            activity_name = activity.split('.')[-1] if '.' in activity else activity
        elif package != 'Unknown':
            activity_name = package.split('.')[-1] if '.' in package else package
        else:
            if isinstance(screenshot_img_path, str) and not screenshot_img_path.startswith('data:'):
                import os
                filename = os.path.basename(screenshot_img_path)
                if filename.endswith('.png'):
                    filename = filename[:-4]
                import re
                filename = re.sub(r'([a-z])([A-Z])', r'\1 \2', filename)
                # Replace underscores with spaces
                filename = filename.replace('_', ' ')
                # Clean up multiple spaces
                filename = ' '.join(filename.split())
                activity_name = filename.title()
            else:
                # Data URI or empty path - use screen classification or index
                sc = result.get('screen_classification', {})
                activity_name = sc.get('screen_label', sc.get('screen_type', f'Screen {i+1}'))
        
        # Screen number badge. Previously this surface showed a "Good
        # Contrast" / "Needs Review" tone badge derived from a single
        # contrast check, which misleadingly implied a reviewable verdict.
        # Accessibility findings live on the dedicated Accessibility tab;
        # on the colour/visual-design surface the badge now simply
        # identifies the screen by its 1-indexed analysis number so cards
        # referencing "Screen 4" (hero observations, themes, outliers) can
        # be cross-referenced back to a specific thumbnail.
        quality_label = f"Screen {i + 1}"
        badge_class = "screen-number"
            
        # Enrich the activity name with a more descriptive name based on screen elements or patterns
        # Since activity name is generic (all are MainActivity), try to derive a better description
        # This could be based on the image path, structure ID, or embedded elements
        if activity_name == "MainActivity":
            state_id = ""
            if isinstance(screenshot_path, dict):
                state_id = screenshot_path.get('structure_str', '')[:8]
            else:
                import os
                if isinstance(screenshot_img_path, str):
                    basename = os.path.basename(screenshot_img_path)
                    if '_' in basename:
                        timestamp = basename.split('_')[-1].split('.')[0]
                        state_id = timestamp
            
            if state_id:
                screen_num = i + 1  # Using loop index for enumeration
                activity_name = f"Screen {screen_num}: {activity_name}"
        
        # Compute confidence percentage from screen_classification
        # LLM returns confidence as 0-100 integer; heuristic fallback returns 0
        _sc = result.get('screen_classification', result.get('screen_analysis', {}))
        _conf_raw = _sc.get('confidence', 0) if isinstance(_sc, dict) else 0
        if isinstance(_conf_raw, (int, float)):
            confidence_pct = max(0, min(100, int(_conf_raw)))
        else:
            # Legacy string support
            _conf_map = {'HIGH': 90, 'MEDIUM': 60, 'LOW': 30}
            confidence_pct = _conf_map.get(str(_conf_raw).upper(), 0)

        screen_label = activity_name
        if isinstance(_sc, dict):
            screen_label = _sc.get('screen_label', _sc.get('screen_type', activity_name))

        web_path = result.get('screenshot_web')
        # If we have a web path, use it
        if web_path:
            screenshot_img_path = web_path

        # Color strip segments
        color_segments = ""
        for color in result.get('colors', []):
            color_segments += f"""
                    <div class="colour-segment" style="background-color: {color.get('hex', '#ccc')}; width: {color.get('percentage', 0)}%;"></div>"""
        
        screenshots_html += f"""
            <div class="screenshot-card">
                <div class="screenshot-img">
                    <img src="{screenshot_img_path}" alt="App Screenshot - {activity_name}" loading="lazy">
                </div>
                <div class="colour-strip">
{color_segments}
                </div>
                <div class="screenshot-info">
                    <h4>{screen_label}</h4>
                    <span class="tone-badge {badge_class.lower()}">{quality_label}</span>

                    <!-- Confidence progress bar -->
                    <div style="margin-top: 10px;">
                        <div style="font-size: 0.85rem; font-weight: 500; margin-bottom: 4px;">Analysis Confidence: {confidence_pct}%</div>
                        <div style="width: 100%; height: 14px; background-color: #f0f0f0; border-radius: 7px; overflow: hidden; border: 1px solid #ddd;">
                            <div style="height: 100%; width: {confidence_pct}%;
                            background-color: {
                                '#e74c3c' if confidence_pct < 40 else
                                '#e67e22' if confidence_pct < 50 else
                                '#f1c40f' if confidence_pct < 70 else
                                '#2ecc71' if confidence_pct < 80 else
                                '#1abc9c'
                            };">
                            </div>
                        </div>
                    </div>
                    
                    {generate_color_profile_html(result)}
                    {generate_contrast_html(result)}
                </div>
            </div>"""
    
    return f"""
<div class="dashboard-card span-12">
    <div class="card-header">
        <h3 class="card-title">UI Screenshots Analysis</h3>
    </div>
    <p style="margin-bottom: 1.5rem; color: #64748b; font-size: 1.1rem;">Screens Analysed: <strong>{screens_analyzed if screens_analyzed is not None else len(analysis_results)}</strong> (of {total_screens if total_screens is not None else '?'} total)</p>
    
    <div class="screenshot-grid">
{screenshots_html}
    </div>
</div>"""

@safe_html_generation
def calculate_color_metrics(app_scores):
    """Calculate color quality metrics from app score data."""
    try:
        if not app_scores or not isinstance(app_scores, dict):
            return {
                'consistency': 0,
                'accessibility': 0,
                'diversity': 0
            }

        color_metrics = {
            'consistency': _safe_score(app_scores.get('color_consistency_score')),
            'accessibility': _safe_score(app_scores.get('accessibility_score')),
            'diversity': _safe_score(app_scores.get('color_balance_score'))
        }
        
        return color_metrics
    except Exception as e:
        logging.error(f"Error calculating color metrics: {e}")
        return {
            'consistency': 0,
            'accessibility': 0,
            'diversity': 0
        }

@safe_html_generation
def calculate_accessibility_score(app_scores):
    """Calculate accessibility score from contrast data."""
    try:
        if not app_scores or not isinstance(app_scores, dict):
            return 0
            
        contrast_data = app_scores.get('contrast_data', {})
        accessibility_score = 0
        
        if contrast_data and isinstance(contrast_data, dict):
            total_screens = max(1, len(contrast_data))  # Avoid division by zero
            
            # Count passing screens safely
            passing_screens = 0
            for screen_data in contrast_data.values():
                if isinstance(screen_data, list):
                    if any(check.get('contrast_result', {}).get('wcag_aa_normal', False) 
                          for check in screen_data if isinstance(check, dict)):
                        passing_screens += 1
                        
            accessibility_score = (passing_screens / total_screens) * 100
        
        return accessibility_score
    except Exception as e:
        logging.error(f"Error calculating accessibility score: {e}")
        return 0

def get_gauge_script(app_scores, analysis_results=None):
    """Returns JavaScript for animating the gauge charts."""
    color_metrics = calculate_color_metrics(app_scores)
    
    consistency_score = color_metrics.get('consistency', 0)
    accessibility_score = color_metrics.get('accessibility', 0)
    diversity_score = color_metrics.get('diversity', 0)
    
    pie_chart_data = ""
    if analysis_results:
        # Aggregate colours for pie chart
        colour_counts = {}
        for result in analysis_results:
            colors = result.get('colors', [])
            for color in colors:
                hex_color = color.get('hex', '#ccc')
                percentage = color.get('percentage', 0)
                
                if hex_color in colour_counts:
                    colour_counts[hex_color] += percentage
                else:
                    colour_counts[hex_color] = percentage
        
        total_percentage = sum(colour_counts.values())
        if total_percentage > 0:
            for hex_color in colour_counts:
                colour_counts[hex_color] = (colour_counts[hex_color] / total_percentage) * 100
        
        sorted_colours = sorted(colour_counts.items(), key=lambda x: x[1], reverse=True)
        
        labels = []
        data_values = []
        colors = []
        
        # Take top 8 colours and group the rest as "Others"
        top_colours = sorted_colours[:8]
        others_percentage = sum(c[1] for c in sorted_colours[8:])
        
        # Coerce every value to plain Python str / float. Upstream numpy types
        # (np.float64) leak here from color_analysis, and Python repr writes
        # them as ``np.float64(0.147)`` which is invalid JS - Chart.js then
        # silently fails with "np is not defined" and the doughnut never
        # renders.
        for hex_color, percentage in top_colours:
            colors.append(str(hex_color))
            data_values.append(round(float(percentage), 2))
            labels.append(f'{float(percentage):.1f}%')

        if others_percentage > 0:
            colors.append('#cccccc')
            data_values.append(round(float(others_percentage), 2))
            labels.append(f'Others: {float(others_percentage):.1f}%')
        
        pie_chart_data = f"""
        // Create pie chart for colour distribution.
        // Border colour is a light slate (matches --color-border-new) so the
        // outer circumference reads as a visible ring against the card
        // background. Previously set to #ffffff which blended invisibly
        // with the white card, hiding the fact that the chart is circular
        // (and visually losing any wedge that happened to be white).
        const pieChartData = {{
            labels: {labels},
            datasets: [{{
                data: {data_values},
                backgroundColor: {colors},
                borderWidth: 1,
                borderColor: '#e2e8f0'
            }}]
        }};
        
        // Create pie chart using Chart.js
        const pieChartCanvas = document.createElement('canvas');
        const pieContainer = document.getElementById('colour-pie-chart');
        if (pieContainer) {{
            pieContainer.appendChild(pieChartCanvas);
            
            new Chart(pieChartCanvas, {{
                type: 'doughnut',
                data: pieChartData,
                options: {{
                    responsive: true,
                    maintainAspectRatio: true,
                    plugins: {{
                        legend: {{
                            display: false
                        }},
                        tooltip: {{
                            callbacks: {{
                                label: function(context) {{
                                    return context.parsed + '%';
                                }}
                            }}
                        }}
                    }}
                }}
            }});
        }}
        """
    
    return f"""
<script>
// Animate circular gauges
setTimeout(function() {{
    // Calculate the circumference of the gauge circle
    const circumference = 2 * Math.PI * 50; // 50 is the radius of our circle
    
    // Set the stroke-dasharray for each gauge based on the percentage
    const consistencyPercent = {consistency_score};
    const accessibilityPercent = {accessibility_score};
    const diversityPercent = {diversity_score};
    
    // Calculate the dash array values (the filled part of the circumference)
    const consistencyDash = (consistencyPercent / 100) * circumference;
    const accessibilityDash = (accessibilityPercent / 100) * circumference;
    const diversityDash = (diversityPercent / 100) * circumference;
    
    // Apply the dash array to the SVG circles
    if (document.getElementById('consistencyGauge')) {{
        document.getElementById('consistencyGauge').setAttribute('stroke-dasharray', 
            `${{consistencyDash}} ${{circumference - consistencyDash}}`);
    }}
    if (document.getElementById('accessibilityGauge')) {{
        document.getElementById('accessibilityGauge').setAttribute('stroke-dasharray', 
            `${{accessibilityDash}} ${{circumference - accessibilityDash}}`);
    }}
    if (document.getElementById('diversityGauge')) {{
        document.getElementById('diversityGauge').setAttribute('stroke-dasharray', 
            `${{diversityDash}} ${{circumference - diversityDash}}`);
    }}
    
    // Update the text values
    if (document.getElementById('consistencyValue')) {{
        document.getElementById('consistencyValue').textContent = `${{consistencyPercent.toFixed(1)}}%`;
    }}
    if (document.getElementById('accessibilityValue')) {{
        document.getElementById('accessibilityValue').textContent = `${{accessibilityPercent.toFixed(1)}}%`;
    }}
    if (document.getElementById('diversityValue')) {{
        document.getElementById('diversityValue').textContent = `${{diversityPercent.toFixed(1)}}%`;
    }}
}}, 600);

{pie_chart_data}

// Initialize tooltips
const tooltips = document.querySelectorAll('.tooltip');
tooltips.forEach(tooltip => {{
    if (tooltip.querySelector('.tooltip-text')) {{
        tooltip.addEventListener('mouseenter', function() {{
            this.querySelector('.tooltip-text').style.visibility = 'visible';
            this.querySelector('.tooltip-text').style.opacity = '1';
        }});
        
        tooltip.addEventListener('mouseleave', function() {{
            this.querySelector('.tooltip-text').style.visibility = 'hidden';
            this.querySelector('.tooltip-text').style.opacity = '0';
        }});
    }}
}});

// Hover styling is handled by the CSS .screenshot-card:hover rule.
</script>"""

def render_color_assessment(app_info, app_scores, analysis_results, quality_rating, quality_description, balance_rating, balance_description):
    """
    Renders the complete color assessment tab HTML.
    
    Args:
        app_info: Dictionary with app information
        app_scores: Dictionary with overall app scores
        analysis_results: List of screenshot analysis results
        quality_rating: Text rating for colour quality
        quality_description: Text description of colour quality assessment
        balance_rating: Text rating for color balance
        balance_description: Text description of color balance
        
    Returns:
        str: Complete HTML for the color assessment tab
    """
    app_scores['screen_count'] = len(analysis_results)
    
    # Get numeric scores for use in hero section. LLM dimensions can be
    # absent on provider JSON failures, so never let ``None`` reach numeric
    # formatting or SVG arithmetic.
    color_metrics = calculate_color_metrics(app_scores)
    consistency_score = color_metrics['consistency']
    accessibility_score = color_metrics['accessibility']
    diversity_score = color_metrics['diversity']
    
    # Colour Assessment Card
    color_assessment_card = get_color_assessment_card(
        quality_rating,
        quality_description,
        balance_rating,
        balance_description,
        app_scores,
        analysis_results
    )
    
    # App Info card moved out of Visual Design - it now sits on the
    # Exploration Metrics tab under "App Information", alongside the
    # other run provenance (Exploration Phase / Analysis Phase). That
    # block was a poor fit for a visual-design surface and its
    # two-column table style clashed with the rest of the tab.

    # Screenshots Grid
    screenshots_grid = get_screenshot_grid(
        analysis_results, 
        screens_analyzed=app_info.get('screens_analyzed'),
        total_screens=app_info.get('total_screens')
    )
    
    # Gauge Animation Script
    gauge_script = get_gauge_script(app_scores, analysis_results)
    
    color_hero_section = f"""
    <div class="dashboard-card span-12">
        <div class="card-header">
            <h3 class="card-title">
                Color Quality Assessment Overview
            </h3>
        </div>
        <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 2rem; padding: 2rem;">
            <div style="text-align: center;">
                <h4 style="color: var(--accent-text-dark); margin-bottom: 1rem;">Consistency Score</h4>
                <div style="position: relative; display: inline-block;">
                    <svg viewBox="0 0 200 200" style="width: 200px; height: 200px;">
                        <circle cx="100" cy="100" r="90" fill="none" stroke="#e0e0e0" stroke-width="20"/>
                        <circle cx="100" cy="100" r="90" fill="none" stroke="{
                            '#4776E6' if consistency_score >= 75 else '#f1c40f' if consistency_score >= 50 else '#e74c3c'
                        }" stroke-width="20" 
                                stroke-dasharray="{consistency_score * 5.65} 565"
                                stroke-linecap="round"
                                transform="rotate(-90 100 100)"/>
                    </svg>
                    <div style="position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); text-align: center;">
                        <div style="font-size: 3rem; font-weight: 700; color: var(--accent-text-dark);">{consistency_score:.0f}%</div>
                        <div style="font-size: 0.9rem; color: var(--text-secondary);">Consistency</div>
                    </div>
                </div>
            </div>
            
            <div style="text-align: center;">
                <h4 style="color: var(--accent-text-dark); margin-bottom: 1rem;">WCAG Compliance</h4>
                <div style="position: relative; display: inline-block;">
                    <svg viewBox="0 0 200 200" style="width: 200px; height: 200px;">
                        <circle cx="100" cy="100" r="90" fill="none" stroke="#e0e0e0" stroke-width="20"/>
                        <circle cx="100" cy="100" r="90" fill="none" stroke="{
                            '#2ecc71' if accessibility_score >= 90 else '#f1c40f' if accessibility_score >= 70 else '#e74c3c'
                        }" stroke-width="20" 
                                stroke-dasharray="{accessibility_score * 5.65} 565"
                                stroke-linecap="round"
                                transform="rotate(-90 100 100)"/>
                    </svg>
                    <div style="position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); text-align: center;">
                        <div style="font-size: 3rem; font-weight: 700; color: var(--accent-text-dark);">{accessibility_score:.0f}%</div>
                        <div style="font-size: 0.9rem; color: var(--text-secondary);">Accessible</div>
                    </div>
                </div>
            </div>
            
            <div style="text-align: center;">
                <h4 style="color: var(--accent-text-dark); margin-bottom: 1rem;">Palette Diversity</h4>
                <div style="position: relative; display: inline-block;">
                    <svg viewBox="0 0 200 200" style="width: 200px; height: 200px;">
                        <circle cx="100" cy="100" r="90" fill="none" stroke="#e0e0e0" stroke-width="20"/>
                        <circle cx="100" cy="100" r="90" fill="none" stroke="{
                            '#2ecc71' if diversity_score >= 70 else '#f1c40f' if diversity_score >= 40 else '#e74c3c'
                        }" stroke-width="20"
                                stroke-dasharray="{diversity_score * 5.65} 565"
                                stroke-linecap="round"
                                transform="rotate(-90 100 100)"/>
                    </svg>
                    <div style="position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); text-align: center;">
                        <div style="font-size: 3rem; font-weight: 700; color: var(--accent-text-dark);">{diversity_score:.0f}%</div>
                        <div style="font-size: 0.9rem; color: var(--text-secondary);">Shannon Entropy</div>
                    </div>
                </div>
            </div>
        </div>
    </div>
    """
    
    # Combine all sections with improved layout order
    return f"""
<div class="dashboard-grid">
    {color_hero_section}
    {color_assessment_card}
    {screenshots_grid}
</div>
{gauge_script}
"""
