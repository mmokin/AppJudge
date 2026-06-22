#!/usr/bin/env python3
"""
App Judge - Play Store Comparison View

Renders the Play Store comparison section of the HTML report.
Shows app rating, review analysis, and corroboration with App Judge findings.
"""

from datetime import datetime, timezone

from app_judge.views.utils import esc as _esc


def _format_updated(value):
    """Render the Play Store ``updated`` field as a human-readable date.

    Upstream (``google-play-scraper``) returns a Unix epoch seconds integer.
    Earlier runs passed it straight to ``_esc`` which leaked "1776278424"-style
    raw timestamps into the report. Handle the int path explicitly; fall back
    to the raw value for any non-int shape (string / missing / pre-formatted).
    """
    if isinstance(value, (int, float)) and value > 1_000_000_000:
        try:
            return datetime.fromtimestamp(int(value), tz=timezone.utc).strftime("%d %b %Y")
        except (OSError, OverflowError, ValueError):
            return str(value)
    return str(value) if value is not None else "Unknown"


def _dimension_label(name: str) -> str:
    labels = {
        "visual_design": "Visual Design",
        "navigation_clarity": "Navigation Clarity",
        "accessibility": "Accessibility",
        "content_quality": "Content Quality",
        "overall_ux": "Overall UX",
        "crashes": "Crashes",
    }
    return labels.get(name, str(name).replace("_", " ").title())


def render_playstore_comparison(playstore_results):
    """
    Render the Play Store comparison tab content.

    Args:
        playstore_results: Dict with metadata, review_analysis, aj_overall_score, playstore_rating

    Returns:
        str: HTML content for the Play Store tab
    """
    if not playstore_results:
        return '<div style="padding:2rem;color:#6b7280;">Play Store data not available.</div>'

    metadata = playstore_results.get("metadata", {})
    review_analysis = playstore_results.get("review_analysis", {})
    aj_score = playstore_results.get("aj_overall_score")
    aj_score = 0 if aj_score is None else aj_score
    ps_rating = playstore_results.get("playstore_rating")

    parts = []

    # Header with rating comparison
    parts.append('<div style="padding:1.5rem;">')
    parts.append('<h2 style="font-size:1.4rem;font-weight:700;color:#111827;margin-bottom:1rem;">'
                 'Play Store Comparison</h2>')

    # Rating cards
    parts.append('<div style="display:flex;gap:1.5rem;margin-bottom:2rem;flex-wrap:wrap;">')

    # Play Store rating card
    if ps_rating:
        parts.append(f'''
        <div style="flex:1;min-width:200px;padding:1.5rem;background:#f0fdf4;border-radius:0.75rem;border:1px solid #bbf7d0;">
            <div style="font-size:0.85rem;color:#166534;font-weight:600;margin-bottom:0.5rem;">Play Store Rating</div>
            <div style="font-size:2.5rem;font-weight:700;color:#15803d;">{ps_rating:.1f}<span style="font-size:1rem;color:#6b7280;">/5</span></div>
            <div style="font-size:0.8rem;color:#6b7280;margin-top:0.25rem;">
                {_esc(metadata.get("rating_count", ""))} ratings &middot; {_esc(metadata.get("installs", ""))} installs
            </div>
        </div>''')

    # App Judge score card
    aj_band = "Excellent" if aj_score >= 80 else "Good" if aj_score >= 65 else "Fair" if aj_score >= 50 else "Poor"
    aj_color = "#15803d" if aj_score >= 65 else "#ca8a04" if aj_score >= 50 else "#dc2626"
    parts.append(f'''
    <div style="flex:1;min-width:200px;padding:1.5rem;background:#eff6ff;border-radius:0.75rem;border:1px solid #bfdbfe;">
        <div style="font-size:0.85rem;color:#1e40af;font-weight:600;margin-bottom:0.5rem;">App Judge Score</div>
        <div style="font-size:2.5rem;font-weight:700;color:{aj_color};">{aj_score:.0f}<span style="font-size:1rem;color:#6b7280;">/100</span></div>
        <div style="font-size:0.8rem;color:#6b7280;margin-top:0.25rem;">{aj_band}</div>
    </div>''')

    # Score comparison card
    if ps_rating:
        ps_normalised = ps_rating * 20  # Convert 5-star to 0-100
        diff = aj_score - ps_normalised
        if abs(diff) < 10:
            comparison_text = "App Judge and Play Store ratings are closely aligned."
            comparison_color = "#166534"
        elif diff > 0:
            comparison_text = f"App Judge rates this app higher than Play Store users (+{diff:.0f} points on normalised scale)."
            comparison_color = "#1e40af"
        else:
            comparison_text = f"Play Store users rate this app higher than App Judge ({abs(diff):.0f} points difference on normalised scale)."
            comparison_color = "#ca8a04"

        parts.append(f'''
        <div style="flex:1;min-width:200px;padding:1.5rem;background:#fefce8;border-radius:0.75rem;border:1px solid #fde68a;">
            <div style="font-size:0.85rem;color:#854d0e;font-weight:600;margin-bottom:0.5rem;">Comparison</div>
            <div style="font-size:0.95rem;color:{comparison_color};line-height:1.5;">{comparison_text}</div>
            <div style="font-size:0.8rem;color:#6b7280;margin-top:0.5rem;">
                Play Store normalised: {ps_normalised:.0f}/100 vs App Judge: {aj_score:.0f}/100
            </div>
        </div>''')

    parts.append('</div>')  # End rating cards

    # App metadata
    parts.append(f'''
    <div style="padding:1rem;background:#f9fafb;border-radius:0.5rem;margin-bottom:2rem;">
        <div style="font-size:0.85rem;font-weight:600;color:#374151;margin-bottom:0.5rem;">App Details</div>
        <div style="font-size:0.85rem;color:#6b7280;line-height:1.8;">
            <strong>Name:</strong> {_esc(metadata.get("app_name", "Unknown"))} &middot;
            <strong>Category:</strong> {_esc(metadata.get("category", "Unknown"))} &middot;
            <strong>Developer:</strong> {_esc(metadata.get("developer", "Unknown"))} &middot;
            <strong>Version:</strong> {_esc(metadata.get("version", "Unknown"))} &middot;
            <strong>Updated:</strong> {_esc(_format_updated(metadata.get("updated")))}
        </div>
    </div>''')

    # Review analysis section
    categories = review_analysis.get("categories", {})
    total_reviews = review_analysis.get("total_reviews_analysed", 0)
    total_keyword = review_analysis.get("total_keyword_candidates", 0)
    total_verified = review_analysis.get("total_verified", 0)
    total_keyword_shown = review_analysis.get("total_keyword_shown", 0)
    corroborated = review_analysis.get("corroborated_categories", 0)

    parts.append(f'''
    <h3 style="font-size:1.1rem;font-weight:600;color:#111827;margin-bottom:0.75rem;">
        Review Analysis
    </h3>
    <p style="font-size:0.9rem;color:#6b7280;margin-bottom:0.5rem;">
        <strong>Three-stage validation:</strong> {total_reviews} reviews scanned &rarr;
        {total_keyword} keyword matches &rarr; {total_verified} LLM-verified as genuine
        (+ {total_keyword_shown} keyword matches shown for context) &rarr;
        {corroborated} dimensions corroborated by App Judge data.
    </p>''')

    # Review-category bar chart. Shows PRE-CAP keyword-candidate volume per
    # dimension when the ``keyword_candidate_count`` field is present
    # (post-2026-04-22 runs) - that's what actually varies, because the
    # cap of 3 on review_count makes the old metric uniformly tiny. For
    # pre-rubric runs lacking that field, fall back to the old
    # review_count visualisation with a slightly different title so the
    # reader knows which metric they're looking at.
    chart_categories = [
        (cat_name, categories.get(cat_name, {}))
        for cat_name in ["visual_design", "navigation_clarity", "accessibility",
                         "content_quality", "overall_ux", "crashes"]
    ]
    has_candidate_counts = any(
        "keyword_candidate_count" in cat for _, cat in chart_categories
    )
    if has_candidate_counts:
        volume_field = "keyword_candidate_count"
        chart_title = "User reviews mentioning each dimension (pre-cap volume)"
    else:
        volume_field = "review_count"
        chart_title = "Reviews per dimension"
    max_count = max(
        (cat.get(volume_field, 0) for _, cat in chart_categories),
        default=0,
    )
    if max_count > 0:
        parts.append('<div class="playstore-chart">')
        parts.append(f'<div class="playstore-chart-title">{_esc(chart_title)}</div>')
        for cat_name, cat in chart_categories:
            volume = cat.get(volume_field, 0)
            if volume == 0:
                continue
            # When we have candidate counts: the saturated segment shows
            # the displayed top-3 (verified + keyword shown), scaled to
            # the pre-cap volume so the reader sees "displayed / total".
            # When we fall back to review_count: verified vs keyword
            # within the capped 3, as before.
            verified = cat.get("verified_count", 0)
            keyword = cat.get("keyword_count", 0)
            displayed = verified + keyword
            if has_candidate_counts:
                # Two segments: displayed (saturated) + remainder (faded).
                displayed_pct = (displayed / max_count) * 100 if max_count else 0
                remainder = max(volume - displayed, 0)
                remainder_pct = (remainder / max_count) * 100 if max_count else 0
                seg_a_pct, seg_b_pct = displayed_pct, remainder_pct
            else:
                # Legacy: verified (saturated) + keyword-only (faded)
                seg_a_pct = (verified / max_count) * 100 if max_count else 0
                seg_b_pct = (keyword / max_count) * 100 if max_count else 0
            display = _dimension_label(cat_name)
            parts.append(f'''
                <div class="playstore-chart-row">
                    <div class="playstore-chart-label">{_esc(display)}</div>
                    <div class="playstore-chart-track">
                        <div class="playstore-chart-verified" style="width:{seg_a_pct:.1f}%;"></div>
                        <div class="playstore-chart-keyword"  style="width:{seg_b_pct:.1f}%;"></div>
                    </div>
                    <div class="playstore-chart-count">{volume}</div>
                </div>''')
        if has_candidate_counts:
            legend = ('<span class="legend-swatch legend-verified"></span> Shown below '
                      '(top 3 per dimension)'
                      '<span class="legend-swatch legend-keyword"></span> Additional '
                      'reviews matched but not shown')
        else:
            legend = ('<span class="legend-swatch legend-verified"></span> Verified by LLM'
                      '<span class="legend-swatch legend-keyword"></span> Keyword match')
        parts.append(f'''
                <div class="playstore-chart-legend">{legend}</div>
            </div>''')


    # Dimension order to match App Judge scoring
    dimension_order = ["visual_design", "navigation_clarity", "accessibility",
                       "content_quality", "overall_ux", "crashes"]

    for cat_name in dimension_order:
        cat_data = categories.get(cat_name, {})
        review_count = cat_data.get("review_count", 0)
        verified_count = cat_data.get("verified_count", 0)
        keyword_count = cat_data.get("keyword_count", 0)
        aj_flagged = cat_data.get("aj_also_flagged", False)
        corr = cat_data.get("corroborated", False)
        reviews_list = cat_data.get("reviews", [])

        if review_count == 0 and not aj_flagged:
            continue  # Skip empty dimensions

        # Status badge
        if corr:
            badge = '<span style="background:#dcfce7;color:#166534;padding:2px 8px;border-radius:9999px;font-size:0.75rem;font-weight:600;">Corroborated</span>'
        elif aj_flagged and review_count == 0:
            badge = '<span style="background:#dbeafe;color:#1e40af;padding:2px 8px;border-radius:9999px;font-size:0.75rem;font-weight:600;">App Judge Only</span>'
        elif review_count > 0 and not aj_flagged:
            badge = '<span style="background:#fef9c3;color:#854d0e;padding:2px 8px;border-radius:9999px;font-size:0.75rem;font-weight:600;">Reviews Only</span>'
        else:
            badge = ''

        cat_display = _dimension_label(cat_name)

        # Count display
        count_parts = []
        if verified_count > 0:
            count_parts.append(f"{verified_count} verified")
        if keyword_count > 0:
            count_parts.append(f"{keyword_count} keyword")
        count_text = " + ".join(count_parts) if count_parts else "0 reviews"

        # Evidence line
        evidence_list = cat_data.get("evidence", [])
        evidence_html = ""
        if evidence_list:
            evidence_html = '<div style="font-size:0.8rem;color:#059669;margin-top:0.25rem;">' + \
                            " | ".join(f"&#10003; {_esc(e)}" for e in evidence_list) + '</div>'

        border_color = "#bbf7d0" if corr else "#e5e7eb"

        parts.append(f'''
        <div style="margin-bottom:1rem;padding:1rem;border:1px solid {border_color};border-radius:0.5rem;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.25rem;">
                <div style="font-weight:600;color:#374151;">{cat_display}</div>
                <div>{badge} <span style="font-size:0.8rem;color:#9ca3af;margin-left:0.5rem;">{count_text}</span></div>
            </div>
            {evidence_html}''')

        if reviews_list:
            parts.append('<div style="margin-top:0.5rem;">')
            for rev in reviews_list[:5]:
                stars = rev.get("score", 0) or 0
                star_display = "&#9733;" * stars + "&#9734;" * (5 - stars)
                content = _esc(rev.get("content", "")[:400])
                llm_reason = rev.get("llm_reason", "")
                is_verified = rev.get("llm_verified", False)
                keyword = _esc(rev.get("keyword", ""))

                # Highlight the matched keyword in the review
                if keyword and keyword.lower() in content.lower():
                    idx = content.lower().find(keyword.lower())
                    content = (content[:idx] +
                              f'<mark style="background:#fef08a;padding:0 2px;">' +
                              content[idx:idx+len(keyword)] + '</mark>' +
                              content[idx+len(keyword):])

                # Per-review verification badge
                if is_verified:
                    rev_badge = '<span style="background:#dcfce7;color:#166534;padding:1px 5px;border-radius:4px;font-size:0.7rem;font-weight:600;margin-left:0.5rem;">Verified</span>'
                else:
                    rev_badge = '<span style="background:#e5e7eb;color:#6b7280;padding:1px 5px;border-radius:4px;font-size:0.7rem;font-weight:600;margin-left:0.5rem;">Keyword Match</span>'

                reason_html = ""
                if llm_reason:
                    reason_html = (f'<div style="font-size:0.75rem;color:#6b7280;margin-top:0.25rem;'
                                   f'font-style:italic;">LLM: {_esc(llm_reason)}</div>')

                bg_color = "#f0fdf4" if is_verified else "#f9fafb"
                parts.append(f'''
                <div style="padding:0.5rem;background:{bg_color};border-radius:0.375rem;margin-bottom:0.5rem;font-size:0.85rem;">
                    <span style="color:#f59e0b;">{star_display}</span>{rev_badge}
                    <div style="color:#374151;margin-top:0.25rem;">{content}</div>
                    {reason_html}
                </div>''')
            parts.append('</div>')

        parts.append('</div>')  # End dimension card

    parts.append('</div>')  # End main container

    return "\n".join(parts)
