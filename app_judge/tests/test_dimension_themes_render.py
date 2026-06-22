"""Render tests for the prose-style theme card.

The renderer folds observation and impact into one paragraph and surfaces
remediation as a compact "Fix — …" footer.
"""

from app_judge.views.quality_view import render_dimension_themes


def _sample_theme(**overrides):
    base = {
        "theme_title": "Ubiquitous text contrast failures",
        "severity": "critical",
        "what_we_saw": "Publish (4.0:1) and Save (2.87:1) fall below WCAG AA on edit screens 4 and 19",
        "why_it_matters": "Low-vision users cannot reliably read these labels",
        "recommendation": "Raise button label colour to #000 (target 7:1 AAA)",
        "affected_screens": [4, 19],
        "wcag_criterion": "1.4.3 Contrast (Minimum)",
    }
    base.update(overrides)
    return base


def _dim(themes):
    return {"llm_themes": themes}


def test_theme_renders_prose_not_labelled_sections():
    html = render_dimension_themes(_dim([_sample_theme()]))
    # Body + Fix layout
    assert "issue-body" in html
    assert "issue-fix" in html
    assert "Fix —" in html
    # Labelled subsection headings should not reappear.
    assert "What we saw" not in html
    assert "Why it matters" not in html
    assert "How to fix" not in html
    assert "issue-section-label" not in html


def test_theme_body_concatenates_observation_and_impact():
    html = render_dimension_themes(_dim([_sample_theme()]))
    # Both facts should appear in one flowing paragraph
    assert "Publish (4.0:1)" in html
    assert "Low-vision users cannot reliably" in html
    # Rendered as one <p class="issue-body"> - no splitting divs between them
    body_slice = html.split('class="issue-body"')[1].split('</p>')[0]
    assert "Publish" in body_slice and "Low-vision" in body_slice


def test_fix_footer_is_subtle_no_blue_background():
    html = render_dimension_themes(_dim([_sample_theme()]))
    # The Fix footer must render, carrying the recommendation text
    assert "Raise button label colour" in html
    # Previous heavy-blue "How to fix" panel must not reappear
    assert "issue-section-fix" not in html


def test_theme_without_recommendation_skips_fix_footer():
    theme = _sample_theme(recommendation="")
    html = render_dimension_themes(_dim([theme]))
    assert "issue-body" in html
    assert "issue-fix" not in html
    assert "Fix —" not in html


def test_theme_with_only_observation_no_impact():
    theme = _sample_theme(why_it_matters="")
    html = render_dimension_themes(_dim([theme]))
    # Body still renders, just the observation half
    assert "Publish (4.0:1)" in html


def test_wcag_pill_linked_and_present_when_criterion_set():
    html = render_dimension_themes(_dim([_sample_theme()]))
    assert 'class="wcag-pill"' in html
    assert "WCAG 1.4.3 Contrast (Minimum)" in html
    assert "www.w3.org/WAI/WCAG21/Understanding" in html


def test_wcag_pill_absent_when_no_criterion():
    theme = _sample_theme(wcag_criterion="")
    html = render_dimension_themes(_dim([theme]))
    assert "wcag-pill" not in html


def test_severity_pill_maps_accessibility_vocab():
    # Accessibility issues sometimes use ERROR/WARNING/INFO
    err_html = render_dimension_themes(_dim([_sample_theme(severity="ERROR")]))
    assert "severity-critical" in err_html
    info_html = render_dimension_themes(_dim([_sample_theme(severity="INFO")]))
    assert "severity-minor" in info_html


def test_empty_dim_data_renders_empty_string():
    assert render_dimension_themes({}) == ""
    assert render_dimension_themes(None) == ""
    assert render_dimension_themes({"llm_themes": []}) == ""


def test_affected_screens_render_as_chips():
    html = render_dimension_themes(_dim([_sample_theme()]))
    assert "screen-chip" in html
    assert "Screen 4" in html and "Screen 19" in html
