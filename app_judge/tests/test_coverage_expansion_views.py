import json
from pathlib import Path

import pytest

from app_judge.views.accessibility_view import render_accessibility_assessment
from app_judge.views import color_view
from app_judge.views.color_view import render_color_assessment
from app_judge.views.content_view import render_content_quality_assessment
from app_judge.views import navigation_view
from app_judge.views.navigation_view import render_navigation_assessment
from app_judge.views import playstore_view
from app_judge.views import quality_view
from app_judge.views.report_generator import (
    _render_metrics_section,
    generate_html_report,
    get_human_readable_node_name,
)
from app_judge.views import scanner_clone_view
from app_judge.views.scanner_clone_view import render_scanner_clone
from app_judge.views import scanner_comparison_view


ROOT = Path(__file__).resolve().parents[2]
ARTLY = ROOT / "analysis_runs" / "artly"
ABSWORKOUT = ROOT / "analysis_runs" / "absworkout"


def _load_json(path: Path):
    if not path.exists():
        pytest.skip(f"local report artefact not available: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _analysis_results(run_dir: Path):
    annotated = sorted((run_dir / "annotated").glob("annotated_screen_*.png"))
    if not annotated:
        pytest.skip(f"annotated screenshots not available: {run_dir}")
    colours = [
        {"hex": "#111827", "rgb": [17, 24, 39], "percentage": 44.0},
        {"hex": "#2563eb", "rgb": [37, 99, 235], "percentage": 23.0},
        {"hex": "#f8fafc", "rgb": [248, 250, 252], "percentage": 18.0},
        {"hex": "#dc2626", "rgb": [220, 38, 38], "percentage": 15.0},
    ]
    rows = []
    for idx, path in enumerate(annotated[:4], start=1):
        rows.append({
            "path": str(path),
            "screenshot_path": str(path),
            "colors": colours[idx % len(colours):] + colours[:idx % len(colours)],
            "color_profile": {
                "high_contrast": idx % 2 == 0,
                "monochromatic": False,
                "vibrant": idx % 3 == 0,
                "muted": False,
            },
            "contrast_checks": [{
                "contrast_result": {
                    "ratio": 7.2 - idx,
                    "wcag_aa_normal": idx < 3,
                    "wcag_aa_large": True,
                }
            }],
            "screen_classification": {
                "screen_label": f"Evidence screen {idx}",
                "screen_type": "content",
                "confidence": 82,
                "interactive_elements_count": 7 + idx,
            },
            "text_content": f"Evidence screen {idx} text",
        })
    return rows


def test_full_html_report_renders_all_major_tabs_from_local_artefacts(tmp_path):
    quality = _load_json(ARTLY / "quality_metrics.json")
    comparison = _load_json(ABSWORKOUT / "comparison_results.json")
    playstore = _load_json(ABSWORKOUT / "playstore_results.json")
    navigation = _load_json(ARTLY / "navigation_data.json")
    utg = _load_json(ARTLY / "debug_utg.json")
    analysis_results = _analysis_results(ARTLY)

    result = generate_html_report(
        analysis_results=analysis_results,
        output_dir=str(tmp_path),
        utg_data=utg,
        navigation_data=navigation,
        quality_results=quality,
        app_scores={
            "screen_count": len(analysis_results),
            "color_consistency_score": 72,
            "accessibility_score": 64,
            "color_balance_score": 58,
            "quality_rating": "mixed",
            "quality_description": "Synthetic rendering smoke input.",
            "balance_rating": "Moderate",
            "balance_description": "Palette has measurable variation.",
        },
        app_name="Artly",
        exploration_metrics={"screens_visited": 4, "events_executed": 9},
        analysis_metrics={"models": {"primary_vision": "gpt-test"}, "duration_seconds": 12.3},
        scanner_comparison_results=comparison,
        playstore_results=playstore,
    )

    html = result["html"]
    assert result["filename"] == "app_judge_report.html"
    assert "Quality Score" in html
    assert "Visual Design" in html
    assert "Accessibility Scanner" in html
    assert "Scanner Baseline Metrics" in html
    assert "Play Store" in html
    assert "Artly" in html


def test_report_generator_default_and_helper_branches():
    nav_data = {
        "nodes": [
            {"id": "label", "screen_analysis": {"final_label": "Critical: Checkout"}},
            {"id": "home", "is_homepage": True},
            {"id": "activity", "activity": "com.demo.SettingsActivity"},
            {"id": "desc", "screen_analysis": {"description": "A very long screen description that should truncate"}},
        ]
    }
    assert get_human_readable_node_name("missing-node", None).endswith("...")
    assert get_human_readable_node_name("label", nav_data) == "Checkout"
    assert get_human_readable_node_name("home", nav_data) == "Home Screen"
    assert get_human_readable_node_name("activity", nav_data) == "Settings Screen"
    assert get_human_readable_node_name("desc", nav_data).endswith("...")
    assert get_human_readable_node_name("unknown", {"nodes": []}).startswith("Screen")

    empty_metrics = _render_metrics_section(None, {"analysis_duration_seconds": 0, "screens_analyzed": 0})
    assert "Exploration metrics not found" in empty_metrics
    assert "Screens Analysed" in empty_metrics
    rich_metrics = _render_metrics_section(
        {
            "exploration": {"duration_minutes": 5},
            "coverage": {
                "screens_visited": 7,
                "events_performed": 20,
                "screens_per_minute": 1.4,
                "activities_reached": 2,
                "total_activities": 4,
                "num_transitions": 6,
            },
            "manual_intervention": {
                "intervention_count": 1,
                "total_manual_minutes": 0.5,
                "automation_rate_percent": 95.0,
            },
        },
        {"analysis_duration_seconds": 120, "screens_analyzed": 7},
        app_info={
            "package": "com.demo",
            "main_activity": "MainActivity",
            "device_model": "Pixel",
            "sdk_version": "35",
            "test_date": "2026-01-01",
        },
    )
    assert "2.0 min" in rich_metrics
    assert "2/4" in rich_metrics
    assert "com.demo" in rich_metrics

    minimal = generate_html_report(
        analysis_results=[],
        output_dir="unused",
        utg_data={},
        navigation_data=None,
        quality_results=None,
        app_scores=None,
        app_name=None,
        exploration_metrics=None,
        analysis_metrics={},
        scanner_comparison_results=None,
        playstore_results=None,
    )
    assert minimal["filename"] == "app_judge_report.html"
    assert "Unknown App" in minimal["html"]
    assert "Play Store data not available" in minimal["html"]


def test_dimension_tabs_render_empty_and_populated_states():
    quality = _load_json(ARTLY / "quality_metrics.json")
    analysis_results = _analysis_results(ARTLY)
    navigation = _load_json(ARTLY / "navigation_data.json")

    assert "analysis data is not available" in render_accessibility_assessment(None, None)
    assert "analysis data is not available" in render_content_quality_assessment(None, None)
    assert "No Navigation Data Available" in render_navigation_assessment({})

    accessibility_html = render_accessibility_assessment(quality, analysis_results)
    content_html = render_content_quality_assessment(quality, analysis_results)
    navigation_html = render_navigation_assessment(navigation)

    assert "Accessibility" in accessibility_html
    assert "Screen Content Coverage" in content_html
    assert "App Navigation Graph" in navigation_html


def test_accessibility_view_contrast_and_scanner_error_branches(monkeypatch):
    no_failures = render_accessibility_assessment(
        {"metrics": {"accessibility": {"score": 91}}},
        [{"path": "screen.png"}],
    )
    assert "No contrast failures" in no_failures

    no_screens = render_accessibility_assessment(
        {"metrics": {"accessibility": {"score": 60}}},
        [],
    )
    assert "No contrast data available" in no_screens

    malformed_ratio = render_accessibility_assessment(
        {
            "metrics": {"accessibility": {"score": 50}},
            "scanner_all_issues": [{
                "check_class": "TextContrastCheck",
                "screen_index": 1,
                "message": "contrast ratio .:1",
            }],
        },
        [{"path": "screen.png"}],
    )
    assert "Per-Screen Contrast Analysis" in malformed_ratio

    def broken_scanner_clone(*args, **kwargs):
        raise RuntimeError("scanner render failed")

    monkeypatch.setattr(scanner_clone_view, "render_scanner_clone", broken_scanner_clone)
    html = render_accessibility_assessment(
        {
            "metrics": {"accessibility": {"score": 50}},
            "scanner_all_issues": [{"check_class": "TouchTargetSizeCheck", "screen_index": 1}],
        },
        [{"path": "screen.png"}],
    )
    assert "Accessibility" in html


def test_color_assessment_renders_palette_outliers_and_composition():
    analysis_results = _analysis_results(ARTLY)
    html = render_color_assessment(
        app_info={"screens_analyzed": 4, "total_screens": 8},
        app_scores={
            "color_consistency_score": 61,
            "accessibility_score": 71,
            "color_balance_score": 49,
        },
        analysis_results=analysis_results,
        quality_rating="mixed",
        quality_description="Colour use varies by state.",
        balance_rating="moderate",
        balance_description="Palette has identifiable outliers.",
    )

    assert "Color Quality Assessment Overview" in html
    assert "Palette Composition" in html
    assert "UI Screenshots Analysis" in html


def test_color_view_helper_branches_render_safe_html(tmp_path):
    state_png = tmp_path / "screen_20260101_120000.png"
    state_json = tmp_path / "state_20260101_120000.json"
    state_png.write_bytes(b"not-used-by-html")
    state_json.write_text(
        json.dumps({
            "foreground_activity": "com.demo.MainActivity",
            "package_name": "com.demo",
        }),
        encoding="utf-8",
    )

    assert color_view.safe_html_generation(lambda: (_ for _ in ()).throw(RuntimeError("boom")))() == ""
    assert "Unknown" in color_view.get_app_info_section({})
    assert "12.3" in color_view.get_infographic_card(12.34, "Score", "Detail", "ok")
    assert "Colour Metrics Overview" in color_view.get_gauge_section()
    assert "High Diversity" in color_view.get_colour_distribution_card({"color_balance_score": 90})
    assert "Moderate Diversity" in color_view.get_colour_distribution_card({"color_balance_score": 55})
    assert "Low Diversity" in color_view.get_colour_distribution_card({"color_balance_score": 10})

    metrics_html = color_view.generate_color_metrics_bars_html({"consistency": 44, "accessibility": 96})
    assert "Color Quality Analysis" in metrics_html
    assert color_view.generate_color_metrics_bars_html({}) == ""

    low_recs = color_view.generate_recommendations({
        "color_consistency_score": 20,
        "color_balance_score": 25,
        "contrast_data": {"a": [{"contrast_result": {"wcag_aa_normal": False}}]},
    })
    moderate_recs = color_view.generate_recommendations({
        "color_consistency_score": 60,
        "color_balance_score": 55,
        "contrast_data": {
            "a": [{"contrast_result": {"wcag_aa_normal": True}}],
            "b": [{"contrast_result": {"wcag_aa_normal": False}}],
        },
    })
    high_recs = color_view.generate_recommendations({
        "color_consistency_score": 90,
        "color_balance_score": 80,
        "contrast_data": {"a": [{"contrast_result": {"wcag_aa_normal": True}}]},
    })
    assert "Low" in low_recs and "Moderate" in moderate_recs and "Excellent" in high_recs

    class BrokenScores:
        def get(self, key, default=None):
            raise RuntimeError("bad scores")

    class BrokenDict(dict):
        def get(self, key, default=None):
            raise RuntimeError("bad dict")

    assert "Color analysis shows opportunities" in color_view.generate_recommendations(BrokenScores())

    palette_rows = [
        {"path": {"path": str(tmp_path / "abs1.png")}, "colors": [
            {"hex": "#ffffff", "percentage": 40},
            {"hex": "#0011aa", "percentage": 25},
            {"hex": "#aa1100", "percentage": 20},
            {"hex": "not-a-colour", "percentage": 10},
            {"hex": "#zzzzzz", "percentage": 10},
        ], "screen_classification": {"screen_label": "Home"}},
        {"screenshot": str(tmp_path / "abs2.png"), "colors": [
            {"hex": "#ffffff", "percentage": 35},
            {"hex": "#0022bb", "percentage": 25},
            {"hex": "#aa2200", "percentage": 15},
        ], "screen_classification": {"screen_type": "List"}},
        {"path": "#", "colors": [
            {"hex": "#ffeeee", "percentage": 80},
            {"hex": "#112233", "percentage": 20},
        ]},
    ]
    composition = color_view._compute_palette_composition(palette_rows)
    assert composition["distinct"] >= 5
    assert composition["neutral_pct"] + composition["cool_pct"] + composition["warm_pct"] == 100
    assert color_view._compute_palette_composition([{"colors": [{"hex": "#bad", "percentage": 20}]}]) is None
    assert "Palette Composition" in color_view._render_palette_composition(palette_rows)
    assert "Palette Outliers" in color_view._render_palette_outliers(palette_rows, 40)
    assert color_view._compute_palette_outliers(palette_rows[:2]) == []
    assert color_view._compute_palette_outliers([{"colors": []}]) == []
    assert color_view._compute_palette_outliers([{"colors": []}, {"colors": []}, {"colors": []}]) == []
    outliers_with_empty = color_view._compute_palette_outliers([
        {"colors": []},
        {"colors": [{"hex": "#112233", "percentage": 100}]},
        {"colors": [{"hex": "#445566", "percentage": 100}]},
    ])
    assert {row[0] for row in outliers_with_empty} == {1, 2}

    dominant = color_view.generate_dominant_colours_chart(palette_rows)
    assert "Dominant Colours" in dominant
    assert color_view.generate_dominant_colours_chart([]) == ""

    card = color_view.get_color_assessment_card(
        "good", "desc", None, None,
        {"color_consistency_score": 45, "accessibility_score": 69},
        palette_rows,
    )
    assert "low consistency" in card
    assert "Colour Palette Overview" in card
    assert "Color Analysis" in color_view.get_color_assessment_card("x", "y", "z", "q", BrokenScores(), [])

    assert color_view.generate_color_profile_html({}) == ""
    profile = color_view.generate_color_profile_html({
        "color_profile": {"high_contrast": True, "monochromatic": True, "vibrant": True, "muted": True}
    })
    assert "High Contrast" in profile and "Muted" in profile
    assert "Balanced" in color_view.generate_color_profile_html({"color_profile": {}})

    assert color_view.generate_contrast_html({}) == ""
    assert "Below WCAG" in color_view.generate_contrast_html({
        "contrast_checks": [{"contrast_result": {"ratio": 2.2, "wcag_aa_normal": False, "wcag_aa_large": False}}]
    })
    assert "Large Text Only" in color_view.generate_contrast_html({
        "contrast_checks": [{"contrast_result": {"ratio": 3.2, "wcag_aa_normal": False, "wcag_aa_large": True}}]
    })
    assert "WCAG AA Compliant" in color_view.generate_contrast_html({
        "contrast_checks": [{"contrast_result": {"ratio": 7.1, "wcag_aa_normal": True, "wcag_aa_large": True}}]
    })

    grid_rows = [
        {
            "path": str(state_png),
            "colors": [{"hex": "#123456", "percentage": 100}],
            "screen_classification": {"screen_label": "State JSON", "confidence": "HIGH"},
        },
        {
            "path": {"activity": "com.demo.SettingsActivity", "package": "com.demo", "path": "#"},
            "colors": [],
            "screen_analysis": {"screen_label": "Fallback", "confidence": 35},
        },
        {
            "screenshot": str(tmp_path / "MainActivityic_launcher.png"),
            "screenshot_web": "screens/web.png",
            "colors": [{"hex": "#abcdef", "percentage": 50}],
            "screen_classification": {"screen_type": "details", "confidence": "MEDIUM"},
        },
        {
            "path": {"activity": "Unknown", "package": "com.demo.packaged", "path": "#"},
            "colors": [{"hex": "#fedcba", "percentage": 50}],
        },
        {
            "path": {"activity": "com.demo.MainActivity", "package": "com.demo", "path": "#", "structure_str": "abcdef123456"},
            "colors": [{"hex": "#123123", "percentage": 50}],
        },
        {
            "path": "data:image/png;base64,abc",
            "colors": [{"hex": "#333333", "percentage": 50}],
            "screen_classification": {"screen_label": "Embedded Screen"},
        },
    ]
    bad_state_png = tmp_path / "screen_20260101_130000.png"
    bad_state_json = tmp_path / "state_20260101_130000.json"
    bad_state_png.write_bytes(b"not-used-by-html")
    bad_state_json.write_text("{bad json", encoding="utf-8")
    grid_rows.append({"path": str(bad_state_png), "colors": []})
    grid = color_view.get_screenshot_grid(grid_rows, screens_analyzed=3, total_screens=5)
    assert "Screens Analysed" in grid
    assert "State JSON" in grid
    assert "packaged" in grid
    assert "Screen 5: MainActivity" in grid
    assert "Embedded Screen" in grid
    assert "data:image/svg+xml" in grid
    assert "screens/web.png" in grid

    assert color_view.calculate_color_metrics(None) == {"consistency": 0, "accessibility": 0, "diversity": 0}
    assert color_view.calculate_color_metrics(BrokenScores()) == {"consistency": 0, "accessibility": 0, "diversity": 0}
    assert color_view.calculate_color_metrics(BrokenDict({"x": 1})) == {"consistency": 0, "accessibility": 0, "diversity": 0}
    assert color_view.calculate_color_metrics({"color_consistency_score": 77, "accessibility_score": None, "color_balance_score": 22})["accessibility"] == 0
    assert color_view.calculate_accessibility_score(None) == 0
    assert color_view.calculate_accessibility_score(BrokenScores()) == 0
    assert color_view.calculate_accessibility_score(BrokenDict({"x": 1})) == 0
    assert color_view.calculate_accessibility_score({
        "contrast_data": {"a": [{"contrast_result": {"wcag_aa_normal": True}}], "b": []}
    }) == 50

    many_colours = [{"hex": f"#{i:02x}{i:02x}{i:02x}", "percentage": 1 + i} for i in range(10)]
    script = color_view.get_gauge_script(
        {"color_consistency_score": 88, "accessibility_score": 91, "color_balance_score": 73},
        [{"colors": many_colours}],
    )
    assert "Others:" in script
    assert "new Chart" in script


def test_scanner_clone_renders_issue_categories_from_real_issue_subset():
    quality = _load_json(ABSWORKOUT / "quality_metrics.json")
    issues = quality.get("scanner_all_issues", [])[:12]
    if not issues:
        pytest.skip("no scanner_all_issues in absworkout artefact")
    screenshots = [
        {"index": i + 1, "path": str(path)}
        for i, path in enumerate(sorted((ABSWORKOUT / "annotated").glob("annotated_screen_*.png"))[:4])
    ]

    html = render_scanner_clone(
        scanner_issues=issues,
        screenshots=screenshots,
        xml_paths=[],
        quality_results=quality,
    )

    assert "Accessibility Scanner" in html or "scanner" in html.lower()
    assert "Image Contrast" in html or "Text Contrast" in html or "Touch Target" in html


def test_scanner_clone_view_empty_layout_and_badge_branches(tmp_path):
    assert render_scanner_clone([], [], []) == ""
    assert scanner_clone_view._render_screen_carousel([], [], {}) == ""

    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - Pillow is present in the app env.
        pytest.skip("Pillow not available")

    wide = tmp_path / "wide.png"
    Image.new("RGB", (1200, 300), "white").save(wide)
    corrupt = tmp_path / "corrupt.png"
    corrupt.write_text("not an image", encoding="utf-8")

    issues = {
        1: [
            {
                "check_class": "UnexposedTextCheck",
                "source": "llm_observed",
                "severity": "INFO",
                "bounds": "[10,20][110,120]",
                "element": "drawn title",
                "message": "Visible text is not exposed to accessibility services.",
            },
            {
                "check_class": "ImageContrastCheck",
                "llm_verdict": "downgraded",
                "severity": "WARNING",
                "bounds": "[1,bad][3,4]",
                "element": "edge icon",
                "message": "Borderline contrast measurement.",
            },
        ],
        2: [
            {
                "check_class": "MysteryCheck",
                "llm_verdict": "confirmed",
                "severity": "ERROR",
                "bounds": "[1,2][3,4]",
                "element": "unknown control",
                "description": "Unknown issue shape still renders safely.",
            }
        ],
    }

    html = scanner_clone_view._render_screen_carousel(
        [1, 2],
        [{"path": str(wide)}, {"path": str(corrupt)}],
        issues,
    )

    assert "LLM Observed" in html
    assert "Downgraded" in html
    assert "Verified" in html
    assert "#1565c0" in html
    assert "#f57f17" in html
    assert "Review this element for accessibility compliance." in html


def test_navigation_view_depth_fallback_and_json_encoder_branches():
    assert navigation_view._compute_navigation_depth(None) is None
    assert navigation_view._compute_navigation_depth({}) == {}

    navigation = {
        "nodes": [
            {"screen_classification": {"screen_type": "ignored"}},
            {"id": "n1", "screen_classification": {"screen_type": "home"}, "metadata": {1, 2}},
            {"id": "n2", "screen_classification": {"screen_type": "settings"}},
            {"id": "n3", "screen_classification": {"screen_type": "form"}},
        ],
        "edges": [
            {"source": "n1", "target": "n2"},
            {"source": "n2", "target": "n3"},
        ],
    }
    augmented = navigation_view._compute_navigation_depth(navigation)
    assert augmented["depth_by_node"] == {"n1": 0, "n2": 1, "n3": 2}
    assert augmented["key_screen_paths"]["n2"]["depth"] == 1
    assert augmented["avg_navigation_depth"] == 1.5

    html = render_navigation_assessment(navigation)
    assert "App Navigation Graph" in html
    assert "{1, 2}" in html or "[1, 2]" in html

    fallback = {
        "nodes": [
            {"id": "root", "screen_classification": {"screen_type": "content"}},
            {"id": "child", "screen_classification": {"screen_type": "profile"}},
        ],
        "edges": [{"source": "root", "target": "child"}],
    }
    navigation_view._compute_navigation_depth(fallback)
    assert fallback["depth_by_node"]["child"] == 1


def test_playstore_view_rating_and_category_branches():
    assert "not available" in playstore_view.render_playstore_comparison(None)
    assert playstore_view._format_updated(10 ** 100) == str(10 ** 100)

    base = {
        "metadata": {
            "app_name": "Demo",
            "category": "Tools",
            "developer": "Dev",
            "version": "1.0",
            "updated": 1_700_000_000,
            "rating_count": "10",
            "installs": "100+",
        },
        "review_analysis": {
            "total_reviews_analysed": 5,
            "total_keyword_candidates": 4,
            "total_verified": 2,
            "total_keyword_shown": 1,
            "corroborated_categories": 1,
            "categories": {
                "visual_design": {
                    "review_count": 2,
                    "verified_count": 1,
                    "keyword_count": 1,
                    "keyword_candidate_count": 8,
                    "aj_also_flagged": True,
                    "corroborated": True,
                    "evidence": ["low contrast"],
                    "reviews": [{"score": 4, "content": "looks polished"}],
                },
                "navigation_clarity": {
                    "review_count": 1,
                    "verified_count": 0,
                    "keyword_count": 1,
                    "keyword_candidate_count": 3,
                    "aj_also_flagged": False,
                    "corroborated": False,
                    "reviews": [{"score": 2, "content": "hard to find settings"}],
                },
                "accessibility": {
                    "review_count": 0,
                    "aj_also_flagged": True,
                    "evidence": ["touch targets"],
                },
            },
        },
        "playstore_rating": 4.0,
    }

    aligned = playstore_view.render_playstore_comparison({**base, "aj_overall_score": 82})
    higher = playstore_view.render_playstore_comparison({**base, "aj_overall_score": 95})
    legacy = {**base, "aj_overall_score": 20}
    legacy["review_analysis"] = {
        **base["review_analysis"],
        "categories": {
            "content_quality": {
                "review_count": 2,
                "verified_count": 1,
                "keyword_count": 1,
                "reviews": [{"score": 1, "content": "missing translations"}],
            }
        },
    }
    lower_legacy = playstore_view.render_playstore_comparison(legacy)

    assert "closely aligned" in aligned
    assert "rates this app higher" in higher
    assert "Play Store users rate this app higher" in lower_legacy
    assert "Corroborated" in aligned
    assert "Reviews Only" in aligned
    assert "App Judge Only" in aligned
    assert "pre-cap volume" in aligned
    assert "Reviews per dimension" in lower_legacy


def test_quality_view_renders_scores_weights_subscores_and_theme_variants():
    assert quality_view._build_weights_tooltip(None)
    weights_html = quality_view._build_weights_tooltip({
        "llm_weights": {
            "visual_design": 0.1,
            "navigation_clarity": 0.2,
            "accessibility": 0.3,
            "content_quality": 0.2,
            "overall_ux": 0.2,
        },
        "llm_weights_reasoning": "Accessibility matters for this app.",
    })
    assert "LLM-determined weights" in weights_html
    assert quality_view._wcag_link("") == ""
    assert "contrast-minimum" in quality_view._wcag_link("1.4.3 Contrast (Minimum)")
    assert "quickref" in quality_view._wcag_link("Not a criterion")
    assert quality_view.render_dimension_hero_card({}, "Missing") == ""
    assert quality_view.render_dimension_hero_card({"score": None}, "Missing") == ""

    hero = quality_view.render_dimension_hero_card({
        "score": 88,
        "llm_summary": "Strong overall.",
        "llm_observations": ["Observation"] * 6,
        "llm_strengths": ["Strength"] * 4,
    }, "Visual Design")
    assert "Strong overall" in hero
    assert hero.count("<li>Observation") == 5
    assert hero.count("<li>Strength") == 3

    assert quality_view.render_llm_subscores_card({}, "visual_design") == ""
    assert quality_view.render_llm_subscores_card({"score": 1}, "unknown_dimension") == ""
    assert quality_view.render_llm_subscores_card({"color_harmony_score": "bad"}, "visual_design") == ""
    subscores = quality_view.render_llm_subscores_card({
        "color_harmony_score": 9,
        "typography_score": 7,
        "layout_score": 5,
        "palette_diversity": 3,
    }, "visual_design")
    assert "LLM Sub-ratings" in subscores
    assert subscores.count("llm-subscore-tile") == 4

    assert quality_view.render_dimension_themes(None) == ""
    assert quality_view.render_dimension_themes({"llm_themes": []}) == ""
    themes = quality_view.render_dimension_themes({
        "llm_themes": [
            "not a theme",
            {
                "theme_title": "Contrast",
                "severity": "ERROR",
                "what_we_saw": "Low contrast",
                "why_it_matters": "It hurts readability",
                "recommendation": "Increase contrast",
                "wcag_criterion": "1.4.3 Contrast (Minimum)",
                "affected_screens": [1, "bad", 2],
                "_synthesised": True,
            },
            {
                "theme_title": "Unknown severity",
                "severity": "strange",
                "why_it_matters": "Fallback severity",
            },
        ]
    })
    assert "WCAG 1.4.3 Contrast" in themes
    assert "auto-grouped" in themes
    assert "Screen 1" in themes and "Screen 2" in themes
    assert "severity-minor" in themes

    assert quality_view.get_quality_band(85)[0] == "Excellent"
    assert quality_view.get_quality_band(65)[0] == "Good"
    assert quality_view.get_quality_band(45)[0] == "Fair"
    assert quality_view.get_quality_band(10)[0] == "Poor"
    assert quality_view.get_assessment_class("Excellent work") == "excellent"
    assert quality_view.get_assessment_class("Good work") == "good"
    assert quality_view.get_assessment_class("Fair work") == "fair"
    assert quality_view.get_assessment_class("Needs work") == "poor"

    failed_card = quality_view.render_dimension_card("Accessibility", None, error="timeout")
    assert "Not analysed" in failed_card
    rationale_card = quality_view.render_dimension_card("Visual", 82, details={"contrast_score": 9}, rationale="Clear rationale")
    assert "Clear rationale" in rationale_card
    observations_card = quality_view.render_dimension_card("Nav", 38, observations=["Confusing", "Deep"])
    assert "Observations" in observations_card and "poor" in observations_card

    dashboard = quality_view.render_quality_metrics({
        "overall_score": 72,
        "quality_band": "Good",
        "assessment_description": "Useful app.",
        "llm_weights": {"visual_design": 0.2},
        "metrics": {
            "visual_design": {"score": 82, "rationale": "Polished", "details": {"layout": "ok"}},
            "navigation_clarity": {"score": 55, "llm_observations": ["Reachable"]},
            "accessibility": {"error": "provider timeout", "score": None},
            "content_quality": {"score": 45},
            "overall_ux": {"score": 70},
        },
    }, primary_model="gpt-test")
    assert "Incomplete Analysis Warning" in dashboard
    assert "Model: gpt-test" in dashboard
    assert "3/4 dimensions passed" in dashboard
    assert "provider timeout" in dashboard
    mixed_dashboard = quality_view.render_quality_metrics({
        "overall_score": 40,
        "metrics": {
            "visual_design": "not parsed",
            "navigation_clarity": {"score": 50},
            "accessibility": {"score": 50},
            "content_quality": {"score": 50},
            "overall_ux": {"score": 50},
        },
    })
    assert "Visual Design" in mixed_dashboard
    assert "How App Judge scores apps" in quality_view.render_scores_explanation()
    assert "Quality metrics analysis is not available" in quality_view.render_quality_metrics(None)


def test_scanner_comparison_view_label_overflow_and_summary_branches():
    assert scanner_comparison_view._display_label({}) == "(unidentified element)"

    issue_details = [
        {
            "issue": {},
            "discrepancy_type": "app_judge_only",
            "verdict": {
                "verdict": "false_positive",
                "correct_tool": "scanner",
                "justification": "Evidence did not support the finding.",
            },
        }
    ] + [
        {
            "issue": {"class_name": "android.widget.TextView", "bounds": "[1,2][3,4]"},
            "discrepancy_type": "measurement_difference",
            "verdict": {
                "verdict": "measurement_difference",
                "correct_tool": "both",
                "justification": f"Different crop {i}",
            },
        }
        for i in range(51)
    ]

    html = scanner_comparison_view.render_scanner_comparison({
        "summary": {
            "precision": 0.7,
            "recall": 0.6,
            "f1": 0.65,
            "per_check_counts": {"TextContrastCheck": {"aj": 5, "scanner": 4, "matched": 3}},
        },
        "executive_summary": "Paragraph one.\n\nParagraph two.\n\nParagraph three.",
        "key_findings": ["Coverage differs"],
        "tool_strengths": {"app_judge": ["Broader exploration"]},
        "tool_weaknesses": {"scanner": ["Manual sampling"]},
        "per_check_recommendation": {"TextContrastCheck": "mixed"},
        "per_check_analysis": {
            "TextContrastCheck": {
                "total_discrepancies": len(issue_details),
                "attribution": "measurement_difference",
                "evidence_summary": "Text contrast evidence was mixed.",
                "pattern": "Crops changed measurements.",
                "issues_detail": issue_details,
            }
        },
    })

    assert "Scanner Baseline Interpretation" in html
    assert "Read detailed interpretation" in html
    assert "Showing 50 of 52 issues" in html
