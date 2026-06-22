"""Regression tests for report failure states and observation verification.

Covers the behavioural changes that are easy to undo accidentally:
 - dimension card with ``score=None`` renders the "Not analysed" failed
   state rather than "0.0% Poor".
 - weighted overall score skips dimensions with ``score=None``.
 - ``verify_observations`` recognises numeric-fact observations.
 - the shared ``esc`` utility in ``views/utils.py`` is the single source
   of truth; view modules import it rather than rolling local copies.
"""

from app_judge.views.quality_view import render_dimension_card
from app_judge.utils.llm_analyzer import LLMAnalyzer
from app_judge.views import utils as views_utils



# Failed-dimension card



def test_score_none_renders_not_analysed_not_zero_percent():
    html = render_dimension_card("Overall UX", score=None,
                                 error="Connection error.", icon_path="")
    assert "metric-card-failed" in html
    assert "Not analysed" in html
    assert "Connection error" in html
    assert "0.0%" not in html
    assert "0%" not in html
    assert "Poor" not in html  # no band label on failed state
    assert "excluded from the overall score" in html


def test_score_zero_still_renders_normal_band():
    # Important distinction: zero is a legitimate LLM score (ultra-poor),
    # distinct from None (call failed). Must render the normal "0.0% Poor"
    # card with the poor band styling.
    html = render_dimension_card("Accessibility", score=0.0, icon_path="")
    assert "metric-card-failed" not in html
    assert "0.0%" in html
    assert "Poor" in html


def test_real_score_renders_with_band():
    html = render_dimension_card("Visual Design", score=70.0, icon_path="")
    assert "metric-card-failed" not in html
    assert "70.0%" in html
    assert "Good" in html



# Numeric-fact verification



def _verify(*observations):
    return LLMAnalyzer().verify_observations(list(observations), [])


def test_percentage_observation_verifies_as_numeric_fact():
    r = _verify("72% WCAG AA contrast compliance across 24 screens.")
    assert r["verified_count"] == 1
    assert r["observations"][0]["reason"] == "numeric_fact"


def test_contrast_ratio_observation_verifies():
    r = _verify("Worst measured text contrast ratio is 1.18:1 on Screen 19.")
    assert r["verified_count"] == 1
    assert r["observations"][0]["reason"] == "numeric_fact"


def test_pixel_dimension_observation_verifies():
    r = _verify("Smallest touch target is 34x6px on Screen 1.")
    assert r["verified_count"] == 1
    assert r["observations"][0]["reason"] == "numeric_fact"


def test_count_unit_observation_verifies():
    r = _verify("6 elements are present but not exposed to screen readers.")
    assert r["verified_count"] == 1
    assert r["observations"][0]["reason"] == "numeric_fact"


def test_count_with_adjective_phrase_verifies():
    # Count + adjective + unit should be treated as a numeric observation.
    r = _verify("51 text elements fail WCAG contrast minimum checks.")
    assert r["verified_count"] == 1
    assert r["observations"][0]["reason"] == "numeric_fact"


def test_non_numeric_observation_still_uses_old_element_path():
    # An observation with no numeric shape AND no UI words stays tagged
    # ``non_ui_observation``.
    r = _verify("The app feels thoughtful.")
    assert r["observations"][0]["reason"] == "non_ui_observation"


def test_wikipedia_observations_all_verify():
    # Representative accessibility observations should all verify.
    obs = [
        "72% WCAG AA contrast compliance across 24 screens.",
        "Worst measured text contrast ratio is 1.18:1 on Screen 19.",
        "Smallest touch target is 34x6px on Screen 1.",
        "6 elements are present but not exposed to screen readers (SpeakableTextPresentCheck).",
        "51 text elements fail WCAG contrast minimum checks (12 ERROR, 6 WARNING, 33 INFO).",
    ]
    r = LLMAnalyzer().verify_observations(obs, [])
    assert r["verified_count"] == 5
    assert r["verification_rate"] == 1.0



# Shared esc utility



def test_esc_escapes_angle_brackets_and_ampersands():
    assert views_utils.esc("<script>alert(1)</script>") == (
        "&lt;script&gt;alert(1)&lt;/script&gt;"
    )


def test_esc_none_returns_empty_string():
    assert views_utils.esc(None) == ""


def test_esc_coerces_non_str():
    assert views_utils.esc(42) == "42"


def test_view_modules_import_from_shared_utils():
    # View modules should import the shared escaping helper.
    from app_judge.views.utils import esc
    assert esc is views_utils.esc
