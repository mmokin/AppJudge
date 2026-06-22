"""Tests for QualityMetricsAnalyzer._select_key_screenshots (Stage 2 prioritisation).

The Stage 2 Overall UX call receives 10 representative screens rather than
every unique one. The selection must hit home / settings / login / forms /
content diversity, not just the first 10 in UTG order.
"""

from typing import Dict, List

import pytest

from app_judge.models.quality_metrics import QualityMetricsAnalyzer



# Helpers



def _screen(sid: str, path: str = None) -> Dict:
    return {"structure_str": sid, "path": path or f"/tmp/{sid}.png"}


def _cls(screen_type: str, label: str = "", confidence: int = 80,
         interactive: int = 5, is_homepage: bool = False) -> Dict:
    return {
        "screen_type": screen_type,
        "screen_label": label,
        "confidence": confidence,
        "interactive_elements_count": interactive,
        "is_homepage": is_homepage,
    }


@pytest.fixture
def analyzer(tmp_path):
    return QualityMetricsAnalyzer(
        output_dir=str(tmp_path), app_category="default", skip_llm_verification=True
    )






def test_falls_back_to_first_n_when_no_classifications(analyzer):
    screenshots = [_screen(f"s{i}") for i in range(15)]
    result = analyzer._select_key_screenshots(screenshots, None, max_count=10)
    assert len(result) == 10
    assert result == [s["path"] for s in screenshots[:10]]


def test_falls_back_to_first_n_when_classifications_empty(analyzer):
    screenshots = [_screen(f"s{i}") for i in range(5)]
    result = analyzer._select_key_screenshots(screenshots, {}, max_count=10)
    assert result == [s["path"] for s in screenshots]



# Tier 1: homepage



def test_homepage_is_picked_first(analyzer):
    screenshots = [_screen(f"s{i}") for i in range(5)]
    classifications = {
        "s0": _cls("content", "Article", 70, 3),
        "s1": _cls("content", "Other article", 75, 5),
        "s2": _cls("content", "Home", 90, 10, is_homepage=True),
        "s3": _cls("content", "Third", 80, 4),
        "s4": _cls("content", "Fourth", 80, 4),
    }
    result = analyzer._select_key_screenshots(screenshots, classifications, max_count=3)
    # Homepage (s2) must be first
    assert result[0] == "/tmp/s2.png"



# Tiers 2-3: settings, login (highest-confidence representative each)



def test_one_settings_and_one_login_picked(analyzer):
    screenshots = [_screen(f"s{i}") for i in range(6)]
    classifications = {
        "s0": _cls("content"),
        "s1": _cls("settings", "Settings A", confidence=70),
        "s2": _cls("settings", "Settings B", confidence=95),  # higher confidence wins
        "s3": _cls("login", "Login", confidence=88),
        "s4": _cls("content"),
        "s5": _cls("content"),
    }
    result = analyzer._select_key_screenshots(screenshots, classifications, max_count=4)
    assert "/tmp/s2.png" in result  # highest-confidence settings
    assert "/tmp/s1.png" not in result  # lower-confidence settings skipped
    assert "/tmp/s3.png" in result  # login



# Tier 4: forms - dedup by label, max 2



def test_forms_dedup_by_label_and_cap_at_two(analyzer):
    screenshots = [_screen(f"f{i}") for i in range(5)]
    classifications = {
        "f0": _cls("form", "Edit article", confidence=78),
        "f1": _cls("form", "Edit article", confidence=82),  # same label as f0
        "f2": _cls("form", "Create account", confidence=90),
        "f3": _cls("form", "Edit notices dialog", confidence=86),
        "f4": _cls("form", "Create account", confidence=70),  # same label as f2
    }
    result = analyzer._select_key_screenshots(screenshots, classifications, max_count=10)
    # 3 distinct labels exist, but tier 4 caps at 2 → only 2 forms in output
    assert len(result) == 2
    # Highest-confidence per label: f1 (Edit article, conf 82), f2 (Create account, conf 90),
    # f3 (Edit notices, conf 86). Top 2 by confidence: f2 + f3
    assert "/tmp/f2.png" in result
    assert "/tmp/f3.png" in result



# Tier 5: content - dedup by label, sort by interactive count desc



def test_content_dedup_by_label_sorted_by_interactive(analyzer):
    screenshots = [_screen(f"c{i}") for i in range(6)]
    classifications = {
        "c0": _cls("content", "Article A", interactive=3),
        "c1": _cls("content", "Article A", interactive=8),  # same label, higher interactive
        "c2": _cls("content", "Article B", interactive=12),
        "c3": _cls("content", "Article C", interactive=5),
        "c4": _cls("content", "Article C", interactive=2),
        "c5": _cls("content", "Article D", interactive=9),
    }
    result = analyzer._select_key_screenshots(screenshots, classifications, max_count=4)
    # 4 distinct labels; representative per label is the highest-interactive version.
    # Sort: Article B (12), Article D (9), Article A (c1, 8), Article C (c3, 5).
    assert result == ["/tmp/c2.png", "/tmp/c5.png", "/tmp/c1.png", "/tmp/c3.png"]



# Integration: Wikipedia-like realistic dataset



def test_wikipedia_like_dataset(analyzer):
    """Mimic Wikipedia's actual classifications from the real run.

    18 content screens (many duplicate labels for article pages), 4 forms
    (2 share a label), 1 login, 1 settings, 0 home. Expected picks across
    10 slots: 1 settings, 1 login, 2 forms (distinct labels, highest-conf),
    6 content representatives (distinct labels, highest interactive_count).
    """
    screenshots = [_screen(f"w{i}") for i in range(24)]
    classifications = {
        # 4 forms, 2 sharing label "Edit article description"
        "w0":  _cls("form", "Edit article description", 78, 6),
        "w1":  _cls("form", "Edit article description", 78, 6),
        "w2":  _cls("form", "Edit notices dialog", 86, 4),
        "w3":  _cls("form", "Create an account", 96, 8),
        # 1 login
        "w4":  _cls("login", "Login required prompt", 86, 3),
        # 1 settings
        "w5":  _cls("settings", "Editor appearance settings", 86, 12),
        # 18 content screens, several sharing labels
        "w6":  _cls("content", "Wikipedia article (Android OS)", 92, 9),
        "w7":  _cls("content", "Wikipedia article (Android OS)", 86, 12),
        "w8":  _cls("content", "Wikipedia article (Android OS)", 88, 5),
        "w9":  _cls("content", "Wikipedia article (Android OS)", 88, 5),
        "w10": _cls("content", "Wikipedia article (Android OS)", 78, 3),
        "w11": _cls("content", "Onboarding descriptions preview", 78, 3),
        "w12": _cls("content", "Wikipedia article for Google", 93, 8),
        "w13": _cls("content", "Wikipedia article for Google", 84, 13),
        "w14": _cls("content", "Wikipedia article content (Googol)", 78, 8),
        "w15": _cls("content", "Video preview with playback icon", 62, 3),
        "w16": _cls("content", "Blank/loaded content screen", 63, 4),
        "w17": _cls("content", "Article page semi-protection modal", 78, 6),
        "w18": _cls("content", "Help: IPA for English", 82, 6),
        "w19": _cls("content", "Help: IPA information page", 87, 6),
        "w20": _cls("content", "WP policy: Achieving consensus", 86, 6),
        "w21": _cls("content", "WP policies and guidelines", 92, 9),
        "w22": _cls("content", "Article search/find with modal", 78, 7),
        "w23": _cls("content", "Article view with protection notice", 78, 6),
    }
    result = analyzer._select_key_screenshots(screenshots, classifications, max_count=10)

    # Exactly 10 picks
    assert len(result) == 10
    # Must include settings and login
    assert "/tmp/w5.png" in result
    assert "/tmp/w4.png" in result
    # Must include the 2 highest-confidence distinct-label forms
    assert "/tmp/w3.png" in result  # Create an account, conf 96
    assert "/tmp/w2.png" in result  # Edit notices dialog, conf 86
    # The 5 duplicates of "Wikipedia article (Android OS)" must collapse to 1
    android_picks = [p for p in ["/tmp/w6.png", "/tmp/w7.png", "/tmp/w8.png",
                                  "/tmp/w9.png", "/tmp/w10.png"] if p in result]
    assert len(android_picks) == 1
    # The 2 duplicates of "Wikipedia article for Google" must collapse to 1
    google_picks = [p for p in ["/tmp/w12.png", "/tmp/w13.png"] if p in result]
    assert len(google_picks) == 1


def test_respects_max_count_when_fewer_available(analyzer):
    screenshots = [_screen("s0")]
    classifications = {"s0": _cls("content", "only screen", 70, 5)}
    result = analyzer._select_key_screenshots(screenshots, classifications, max_count=10)
    assert result == ["/tmp/s0.png"]


def test_never_exceeds_max_count(analyzer):
    screenshots = [_screen(f"s{i}") for i in range(50)]
    classifications = {f"s{i}": _cls("content", f"Screen {i}") for i in range(50)}
    result = analyzer._select_key_screenshots(screenshots, classifications, max_count=10)
    assert len(result) == 10
