import json
import builtins
import subprocess
from pathlib import Path

from PIL import Image

from app_judge.models import app_analysis, color_analysis
from app_judge.models.quality_metrics import (
    QualityMetricsAnalyzer,
    _build_themes_from_issues,
)


def _make_png(path: Path, color=(240, 240, 240)):
    Image.new("RGB", (120, 120), color).save(path)
    return path


def _make_fixture_tree(tmp_path):
    states = tmp_path / "states"
    elements = tmp_path / "elements"
    events = tmp_path / "events"
    states.mkdir()
    elements.mkdir()
    events.mkdir()
    screen_a = _make_png(states / "screen_a.png")
    screen_b = _make_png(states / "screen_b.png", (30, 30, 30))
    xml_a = elements / "state_a.xml"
    xml_b = elements / "state_b.xml"
    xml_a.write_text(
        """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy>
  <node package="com.demo" class="android.widget.LinearLayout" bounds="[0,0][120,120]">
    <node package="com.demo" class="android.widget.Button" text="Continue" content-desc="Continue button"
          resource-id="com.demo:id/continue" clickable="true" enabled="true" bounds="[0,0][40,40]" />
    <node package="com.demo" class="android.widget.TextView" text="This is clear onboarding copy." bounds="[0,50][100,80]" />
    <node package="com.demo" class="android.widget.EditText" content-desc="Name" clickable="true" enabled="true"
          resource-id="com.demo:id/name" bounds="[0,80][100,115]" />
  </node>
</hierarchy>
""",
        encoding="utf-8",
    )
    xml_b.write_text(
        """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy>
  <node package="com.demo" class="com.demo.CustomChip" text="" content-desc="button selected"
        resource-id="com.demo:id/custom" clickable="true" enabled="true" bounds="[10,10][50,30]" />
  <node package="com.demo" class="android.widget.Button" text="More" clickable="true" enabled="true"
        resource-id="com.demo:id/more" bounds="[60,10][100,35]" />
  <node package="com.demo" class="android.widget.Button" text="More" clickable="true" enabled="true"
        resource-id="com.demo:id/more2" bounds="[62,12][102,37]" />
</hierarchy>
""",
        encoding="utf-8",
    )
    utg = {
        "app_package": "com.demo",
        "device_display_density": 2.0,
        "nodes": [
            {"activity": "com.demo.MainActivity", "image": "states/screen_a.png", "state_str": "state_a", "structure_str": "struct_a"},
            {"activity": "com.demo.DetailActivity", "image": "states/screen_b.png", "state_str": "state_b", "structure_str": "struct_b"},
        ],
        "edges": [
            {"from": "state_a", "to": "state_b", "events": [{"event_type": "touch", "event_id": 1, "event_str": "IntentEvent"}]},
        ],
    }
    (tmp_path / "utg.js").write_text("var utg = " + json.dumps(utg) + ";", encoding="utf-8")
    (tmp_path / "debug_utg.json").write_text(json.dumps(utg), encoding="utf-8")
    (tmp_path / "screen_classifications.json").write_text(json.dumps({
        "struct_a": {"screen_type": "home", "screen_label": "Home", "is_homepage": True, "confidence": 90, "interactive_elements_count": 2},
        "struct_b": {"screen_type": "content", "screen_label": "Detail", "confidence": 70, "interactive_elements_count": 3},
        "state_a": {"screen_type": "home"},
        "state_b": {"screen_type": "content"},
    }), encoding="utf-8")
    (events / "event_001.json").write_text(json.dumps({
        "event_type": "touch",
        "start_state": "state_a",
        "stop_state": "state_a",
        "event": {
            "view": {
                "class": "android.widget.Button",
                "text": "Continue",
                "bounds": "[0,0][40,40]",
                "resource_id": "com.demo:id/continue",
            }
        },
    }), encoding="utf-8")
    (events / "event_002.json").write_text(json.dumps({"event_type": "manual", "timestamp": 10}), encoding="utf-8")
    (tmp_path / "logcat.txt").write_text(
        "01-01 10:00:00.000 FATAL EXCEPTION: main\n"
        "Process: com.demo, PID: 123\n"
        "java.lang.RuntimeException: boom\n\n"
        "01-01 10:00:01.000 ANR in com.demo\n",
        encoding="utf-8",
    )
    return screen_a, screen_b, xml_a, xml_b


def test_quality_metrics_helper_pipeline_without_external_services(monkeypatch, tmp_path):
    screen_a, screen_b, xml_a, xml_b = _make_fixture_tree(tmp_path)
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path), device_density_dpi=320, skip_llm_verification=True)

    fake_palette = [
        {"hex": "#111111", "rgb": [17, 17, 17], "hsl": {"h": 210, "s": 50, "l": 10}, "percentage": 60},
        {"hex": "#eeeeee", "rgb": [238, 238, 238], "hsl": {"h": 20, "s": 15, "l": 90}, "percentage": 40},
    ]
    monkeypatch.setattr(color_analysis, "extract_dominant_colors", lambda path, n_colors=5: fake_palette)
    monkeypatch.setattr(app_analysis, "calculate_app_scores", lambda rows: {"color_balance_score": 66.6})
    monkeypatch.setattr(color_analysis, "extract_element_contrast", lambda screenshot, xml: [
        {
            "check_type": "text",
            "contrast_ratio": 2.4,
            "threshold": 4.5,
            "passes_aa_normal": False,
            "is_large_text": False,
            "fg_hex": "#777777",
            "bg_hex": "#888888",
            "element": "Continue",
            "class": "TextView",
            "element_id": "continue",
            "bounds": "[0,0][40,40]",
        },
        {
            "check_type": "image",
            "contrast_ratio": 4.4,
            "threshold": 3.0,
            "passes_aa_normal": True,
            "is_large_text": False,
            "fg_hex": "#000000",
            "bg_hex": "#ffffff",
            "element": "Icon",
            "class": "ImageView",
            "element_id": "icon",
            "bounds": "[50,50][90,90]",
        },
    ])

    screenshots, xml_paths = analyzer._load_exploration_data()
    assert len(screenshots) == 2
    classifications = analyzer._load_screen_classifications()
    assert classifications["struct_a"]["is_homepage"] is True
    assert analyzer._get_device_density() == 2.0
    assert len(analyzer._select_screenshots(screenshots + [screenshots[0]], max_count=None)) == 2
    assert analyzer._select_key_screenshots(screenshots, classifications, max_count=2)[0].endswith("screen_a.png")

    trimmed = analyzer._trim_xml(str(xml_a))
    assert "Button" in trimmed and "continue" in trimmed
    a11y_summary = analyzer._extract_a11y_element_summary(str(xml_a), max_chars=120)
    assert "Continue" in a11y_summary
    assert analyzer._compute_accessibility_metrics(str(xml_a))["interactive_count"] == 2
    assert analyzer._extract_text_elements(str(xml_a))[0]["text"] == "Continue"
    assert analyzer._match_llm_issue_to_element(str(xml_a), {"element_description": "continue"}) == "[0,0][40,40]"

    visual = analyzer._extract_visual_evidence(screenshots, classifications)
    assert "Extracted color palettes" in visual
    navigation = analyzer._extract_navigation_evidence(
        {
            "nodes": [
                {"id": "struct_a", "structure_str": "struct_a", "name": "MainActivity", "activity": "com.demo.MainActivity"},
                {"id": "struct_b", "structure_str": "struct_b", "name": "DetailActivity", "activity": "com.demo.DetailActivity"},
            ],
            "edges": [{"source": "struct_a", "target": "struct_b", "action": "tap"}],
        },
        classifications,
    )
    assert "Screen-to-screen transitions" in navigation

    access = analyzer._extract_accessibility_evidence(xml_paths, classifications)
    assert "WCAG Contrast Analysis" in access
    content = analyzer._extract_content_evidence(xml_paths, classifications)
    assert "Extracted text content" in content
    assert analyzer._extract_unresponsive_interactions().count("Continue") == 1
    stability = analyzer._extract_stability_evidence()
    assert "App crashes detected" in stability

    analyzer._programmatic_issues_cache = [
        {"check_class": "TextContrastCheck", "severity": "ERROR"},
        {"check_class": "TouchTargetSizeCheck", "severity": "INFO"},
        {"check_class": "ItemTypeLabelCheck", "severity": "WARNING"},
    ]
    severity_summary = analyzer._build_issue_severity_summary()
    assert "3 issues" in severity_summary
    formatted = analyzer._format_algorithmic_findings_for_llm([
        {"screen_index": 1, "check_class": "TouchTargetSizeCheck", "severity": "INFO", "message": "small"},
    ])
    assert "TouchTargetSizeCheck" in formatted

    annotated = analyzer._create_annotated_screenshot(
        str(screen_a),
        [{"bounds": "[0,0][40,40]", "severity": "ERROR"}],
        str(tmp_path / "annotated"),
        1,
    )
    assert annotated and Path(annotated).exists()

    class FakeVerifier:
        def analyze_dimension(self, **kwargs):
            return {"verifications": [{"screen_index": 1, "issue_number": 1, "verdict": "confirmed", "adjusted_severity": "WARNING", "reason": "visible"}]}

    verdicts = analyzer._verify_issues_with_llm(
        FakeVerifier(),
        "gpt",
        {1: annotated},
        {1: [{"bounds": "[0,0][40,40]", "check_class": "TouchTargetSizeCheck", "severity": "ERROR", "message": "size is 20x20dp", "element": "Continue"}]},
    )
    assert verdicts[(1, 1)]["verdict"] == "confirmed"

    issues = analyzer._run_programmatic_accessibility_checks([str(xml_a), str(xml_b)], screenshots, classifications)
    classes = {issue["check_class"] for issue in issues}
    assert {"TouchTargetSizeCheck", "TextContrastCheck", "ItemTypeLabelCheck"} & classes

    overall = analyzer._build_overall_evidence({
        "visual_design": {"llm_score_raw": 7, "llm_observations": ["stable palette"], "llm_issues": [{"description": "minor"}]},
        "navigation_clarity": {"llm_score_raw": 6},
        "accessibility": {"llm_score_raw": 8},
        "content_quality": {"llm_score_raw": 7},
    })
    assert "Visual Design" in overall

    formatted_llm = analyzer._format_llm_result(
        {
            "score": "7.4",
            "rationale": "Good enough.",
            "issues": [{"type": "accessibility", "severity": "ERROR", "description": "contrast", "screen_index": 1}],
            "strengths": "not-a-list",
            "contrast_score": "9",
            "layout_score": "nan",
        },
        "accessibility",
        evidence="abc",
    )
    assert formatted_llm["score"] == 74.0
    assert formatted_llm["llm_themes"][0]["theme_title"] == "Accessibility"
    assert formatted_llm["contrast_score"] == 9

    assert analyzer._calculate_quality_score({"visual_design": {"score": 80}, "accessibility": {"score": 60}}) > 0
    assert analyzer._get_quality_band(90) == "Excellent"
    analyzer._save_results({"ok": True})
    assert json.loads((tmp_path / "quality_metrics.json").read_text(encoding="utf-8")) == {"ok": True}


def test_quality_metrics_empty_and_fallback_paths(tmp_path, monkeypatch):
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))
    assert _build_themes_from_issues([]) == []
    assert _build_themes_from_issues([{"type": "copy", "severity": "WARNING", "description": "unclear", "screen_index": 1}])[0]["severity"] == "major"
    assert analyzer._load_screen_classifications() == {}
    assert analyzer._trim_xml(str(tmp_path / "missing.xml")) == ""
    assert analyzer._extract_a11y_element_summary(str(tmp_path / "missing.xml")) == ""
    assert analyzer._compute_accessibility_metrics(str(tmp_path / "missing.xml")) == {}
    assert analyzer._extract_text_elements(str(tmp_path / "missing.xml")) == []
    assert analyzer._match_llm_issue_to_element(str(tmp_path / "missing.xml"), {"element": "x"}) is None
    assert analyzer._create_annotated_screenshot(str(tmp_path / "missing.png"), [], str(tmp_path), 1) is None
    assert analyzer._verify_issues_with_llm(object(), "gpt", {}, {}) == {}
    assert analyzer._format_algorithmic_findings_for_llm([]).endswith("None detected.")
    assert analyzer._calculate_quality_score({}) == 0.0
    assert analyzer._get_quality_band(40) == "Poor"

    monkeypatch.setattr("subprocess.run", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("no adb")))
    assert analyzer._get_device_density() == 2.625


def test_quality_metrics_additional_helper_branch_paths(monkeypatch, tmp_path):
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path), device_density_dpi=420)
    assert analyzer._get_device_density() == 2.625

    density_dir = tmp_path / "density"
    density_dir.mkdir()
    (density_dir / "debug_utg.json").write_text(json.dumps({"device_display_density": 3.0}), encoding="utf-8")
    assert QualityMetricsAnalyzer(str(density_dir), run_dir=str(density_dir))._get_device_density() == 3.0

    adb_dir = tmp_path / "adb_density"
    adb_dir.mkdir()
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, stdout="Physical density: 320\n", stderr=""))
    assert QualityMetricsAnalyzer(str(adb_dir), run_dir=str(adb_dir))._get_device_density() == 2.0

    class_path = tmp_path / "screen_classifications.json"
    class_path.write_text(json.dumps([{"screen_id": "s1", "screen_type": "home"}]), encoding="utf-8")
    assert QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))._load_screen_classifications()["s1"]["screen_type"] == "home"
    class_path.write_text("{bad", encoding="utf-8")
    assert QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))._load_screen_classifications() == {}

    import app_judge.models.navigation as navigation_module

    monkeypatch.setattr(navigation_module, "extract_navigation_graph", lambda output_dir: (_ for _ in ()).throw(RuntimeError("nav fail")))
    assert QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))._load_navigation_graph() is None

    screenshots = [
        {"path": f"/tmp/s{i}.png", "structure_str": f"s{i}"}
        for i in range(1, 9)
    ]
    classifications = {
        "s1": {"screen_type": "home", "is_homepage": True, "screen_label": "Home", "confidence": 90, "interactive_elements_count": 4},
        "s2": {"screen_type": "settings", "screen_label": "Settings", "confidence": 80, "interactive_elements_count": 3},
        "s3": {"screen_type": "login", "screen_label": "Login", "confidence": 85, "interactive_elements_count": 2},
        "s4": {"screen_type": "form", "screen_label": "Profile", "confidence": 70, "interactive_elements_count": 6},
        "s5": {"screen_type": "form", "screen_label": "Profile", "confidence": 60, "interactive_elements_count": 5},
        "s6": {"screen_type": "form", "screen_label": "Feedback", "confidence": 75, "interactive_elements_count": 7},
        "s7": {"screen_type": "content", "screen_label": "Feed", "confidence": 50, "interactive_elements_count": 9},
        "s8": {"screen_type": "content", "screen_label": "Feed", "confidence": 95, "interactive_elements_count": 1},
    }
    selected = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))._select_key_screenshots(
        screenshots, classifications, max_count=6
    )
    assert selected[:3] == ["/tmp/s1.png", "/tmp/s2.png", "/tmp/s3.png"]
    assert "/tmp/s5.png" not in selected
    assert QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))._select_key_screenshots(
        screenshots, {}, max_count=2
    ) == ["/tmp/s1.png", "/tmp/s2.png"]

    assert analyzer._extract_navigation_evidence(None, {}) == "No navigation graph data available."
    many_edges = [{"source": "n0", "target": f"n{i}", "action": "tap"} for i in range(25)]
    nav_text = analyzer._extract_navigation_evidence(
        {
            "nodes": [{"id": "n0", "name": "Home", "activity": "com.demo.HomeActivity"}]
                     + [{"id": f"n{i}", "name": f"Screen {i}"} for i in range(25)],
            "edges": many_edges,
        },
        {},
    )
    assert "and 5 more transitions" in nav_text

    assert analyzer._extract_accessibility_evidence([None, str(tmp_path / "missing.xml")], {}) .startswith("WCAG Contrast Analysis")
    assert "Extracted text content" in analyzer._extract_content_evidence([None, str(tmp_path / "missing.xml")], {})
    assert analyzer._extract_stability_evidence() == ""
    assert analyzer._get_manual_event_timestamps() == []
    assert analyzer._is_near_manual_event("bad timestamp", [1.0]) is False
    assert analyzer._extract_unresponsive_interactions() == ""

    formatted_error = analyzer._format_llm_result(
        {
            "error": "provider failed",
            "summary": "",
            "strengths": {"bad": "shape"},
            "themes": [],
            "issues": [],
            "raw_response": {"raw": True},
        },
        "visual_design",
    )
    assert formatted_error["score"] is None
    assert formatted_error["error"] == "provider failed"
    assert formatted_error["raw_response"] == {"raw": True}
    assert analyzer._format_llm_result({"score": "not-a-number"}, "content_quality")["score"] == 0

    original_open = builtins.open

    def raising_open(*args, **kwargs):
        raise OSError("cannot write")

    monkeypatch.setattr(builtins, "open", raising_open)
    analyzer._save_results({"will": "fail"})
    monkeypatch.setattr(builtins, "open", original_open)


def test_quality_metrics_analyze_full_orchestrator_with_fake_llm(monkeypatch, tmp_path):
    _make_fixture_tree(tmp_path)

    class FakeLLM:
        is_available = True
        gpt_available = True

        def __init__(self, *args, **kwargs):
            self.gpt_text_model = "fake"

        def analyze_dimension(self, dimension, prompt, screenshot_paths, xml_paths=None, model="gpt", extracted_evidence=""):
            if dimension == "accessibility_verification":
                return {
                    "verifications": [
                        {"screen_index": 1, "issue_number": 2, "verdict": "downgraded", "adjusted_severity": "INFO", "reason": "parent area"},
                        {"screen_index": 1, "issue_number": 3, "verdict": "false_positive", "reason": "not visible"},
                    ]
                }
            if dimension == "accessibility_observation":
                return {
                    "score": 7,
                    "summary": "Semantic pass.",
                    "strengths": [],
                    "themes": [],
                    "observations": ["One semantic issue"],
                    "llm_issues": [{
                        "check_class": "LabelQualityCheck",
                        "screen_index": 1,
                        "element": "Semantic control",
                        "description": "The label needs more context.",
                    }],
                }
            return {
                "score": 7 if dimension != "overall_ux" else 8,
                "summary": f"{dimension} summary",
                "strengths": ["clear"],
                "themes": [{
                    "theme_title": f"{dimension} theme",
                    "severity": "minor",
                    "what_we_saw": "synthetic",
                    "why_it_matters": "coverage",
                    "recommendation": "keep testing",
                }],
                "observations": [f"{dimension} observation"],
                "issues": [{"type": dimension, "severity": "WARNING", "description": "minor", "screen_index": 1}],
                "model_used": model,
            }

        def _call_gpt_text(self, prompt):
            return json.dumps({
                "weights": {
                    "visual_design": 0.2,
                    "navigation_clarity": 0.2,
                    "accessibility": 0.25,
                    "content_quality": 0.15,
                    "overall_ux": 0.2,
                },
                "reasoning": "Synthetic app weights.",
            })

    monkeypatch.setattr("app_judge.utils.llm_analyzer.LLMAnalyzer", FakeLLM)

    def fake_checks(self, xml_paths, screenshots, classifications):
        return [
            {
                "check_class": "TextContrastCheck",
                "severity": "ERROR",
                "message": "Text has contrast ratio 1.2:1 (#000000 on #ffffff). Minimum is 4.5:1",
                "element": "Continue",
                "element_id": "continue",
                "bounds": "[0,0][40,40]",
                "screen_index": 1,
                "source": "algorithmic",
            },
            {
                "check_class": "TouchTargetSizeCheck",
                "severity": "ERROR",
                "message": "This item's size is 20x20dp. Consider making this touch target 48x48dp or larger.",
                "element": "Small button",
                "element_id": "small",
                "bounds": "[10,10][30,30]",
                "screen_index": 1,
                "source": "algorithmic",
            },
            {
                "check_class": "SpeakableTextPresentCheck",
                "severity": "ERROR",
                "message": "Interactive element has no label.",
                "element": "Icon",
                "element_id": "icon",
                "bounds": "[40,40][70,70]",
                "screen_index": 1,
                "source": "algorithmic",
            },
            {
                "check_class": "ClassNameCheck",
                "severity": "WARNING",
                "message": "No bounds issue.",
                "element": "Custom",
                "element_id": "custom",
                "bounds": "",
                "screen_index": 1,
                "source": "algorithmic",
            },
        ]

    monkeypatch.setattr(QualityMetricsAnalyzer, "_run_programmatic_accessibility_checks", fake_checks)
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_visual_evidence", lambda self, screenshots, classifications: "visual evidence")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_navigation_evidence", lambda self, graph, classifications: "navigation evidence")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_accessibility_evidence", lambda self, xml_paths, classifications: "accessibility evidence")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_content_evidence", lambda self, xml_paths, classifications: "content evidence")

    analyzer = QualityMetricsAnalyzer(
        str(tmp_path),
        run_dir=str(tmp_path),
        openai_key="sk-" + "a" * 40,
        skip_llm_verification=False,
    )
    results = analyzer.analyze(model="gpt")

    assert results["overall_score"] > 0
    assert results["llm_weights"]["accessibility"] == 0.25
    assert results["metrics"]["accessibility"]["llm_issues"][0]["source"] == "llm"
    all_issues = results["scanner_all_issues"]
    assert any(issue.get("pre_classified") == "distinct_colors" for issue in all_issues)
    assert any(issue.get("llm_verdict") == "false_positive" for issue in all_issues)
    assert any(issue.get("source") == "llm_observed" for issue in all_issues)
    assert (tmp_path / "quality_metrics.json").exists()


def test_quality_metrics_analyze_error_and_skip_paths(monkeypatch, tmp_path):
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))
    monkeypatch.setattr(analyzer, "_load_exploration_data", lambda: ([], []))
    assert analyzer.analyze()["error"] == "No screenshots found"

    _make_fixture_tree(tmp_path)
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_visual_evidence", lambda self, *args: "visual")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_navigation_evidence", lambda self, *args: "nav")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_accessibility_evidence", lambda self, *args: "a11y")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_content_evidence", lambda self, *args: "content")

    class UnavailableLLM:
        is_available = False

        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr("app_judge.utils.llm_analyzer.LLMAnalyzer", UnavailableLLM)
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path), openai_key="sk-" + "a" * 40)
    assert analyzer.analyze()["error"] == "No LLM available"

    class BasicLLM:
        is_available = True
        gpt_available = True

        def __init__(self, *args, **kwargs):
            pass

        def analyze_dimension(self, dimension, prompt, screenshot_paths, xml_paths=None, model="gpt", extracted_evidence=""):
            return {
                "score": 6,
                "summary": "ok",
                "strengths": [],
                "themes": [{"theme_title": "Theme", "severity": "minor", "what_we_saw": "", "why_it_matters": "", "recommendation": ""}],
                "observations": [],
                "issues": [],
            }

        def _call_gpt_text(self, prompt):
            return json.dumps({"weights": {"visual_design": 0.9}, "reasoning": "bad sum"})

    monkeypatch.setattr("app_judge.utils.llm_analyzer.LLMAnalyzer", BasicLLM)
    monkeypatch.setattr(QualityMetricsAnalyzer, "_run_programmatic_accessibility_checks", lambda self, *args: (_ for _ in ()).throw(RuntimeError("boom")))
    analyzer = QualityMetricsAnalyzer(
        str(tmp_path),
        run_dir=str(tmp_path),
        openai_key="sk-" + "a" * 40,
        skip_llm_verification=True,
    )
    results = analyzer.analyze(model="gpt")
    assert results["scanner_issues"] == []
    assert results["llm_weights"] is None


def test_quality_metrics_analyze_preclassification_and_observation_failure_paths(monkeypatch, tmp_path):
    states = tmp_path / "states"
    elements = tmp_path / "elements"
    states.mkdir()
    elements.mkdir()
    screen = _make_png(states / "screen_a.png")
    xml = elements / "state_a.xml"
    xml.write_text(
        """<hierarchy>
  <node class="android.widget.Button" text="Visible" content-desc="" clickable="true" bounds="[0,0][40,40]" />
  <node class="android.widget.TextView" text="Label" bounds="[0,50][40,80]" />
</hierarchy>""",
        encoding="utf-8",
    )
    malformed = elements / "state_bad.xml"
    malformed.write_text("<hierarchy><node", encoding="utf-8")
    huge = elements / "state_huge.xml"
    huge.write_text(
        "<hierarchy>"
        + "".join(
            f'<node class="android.widget.TextView" text="{"x" * 600}{i}" bounds="[0,0][1,1]" />'
            for i in range(420)
        )
        + "</hierarchy>",
        encoding="utf-8",
    )
    utg = {
        "app_package": "com.demo",
        "nodes": [
            {"activity": "com.demo.Main", "image": "states/screen_a.png", "state_str": "state_a", "structure_str": "state_a"},
            {"activity": "com.demo.Bad", "image": "states/screen_a.png", "state_str": "state_bad", "structure_str": "state_bad"},
            {"activity": "com.demo.Huge", "image": "states/screen_a.png", "state_str": "state_huge", "structure_str": "state_huge"},
        ],
        "edges": [],
    }
    (tmp_path / "utg.js").write_text("var utg = " + json.dumps(utg) + ";", encoding="utf-8")

    class BranchLLM:
        is_available = True
        gpt_available = True

        def __init__(self, *args, **kwargs):
            self.gpt_text_model = "fake"

        def analyze_dimension(self, dimension, prompt, screenshot_paths, xml_paths=None, model="gpt", extracted_evidence=""):
            if dimension == "accessibility_observation":
                raise RuntimeError("observation failed")
            return {
                "score": 6,
                "summary": f"{dimension} ok",
                "strengths": [],
                "themes": [{"theme_title": "Theme", "severity": "minor", "what_we_saw": "", "why_it_matters": "", "recommendation": ""}],
                "observations": [],
                "issues": [{"severity": "WARNING", "description": "issue"}] if dimension == "accessibility" else [],
            }

        def _call_gpt_text(self, prompt):
            raise RuntimeError("weights failed")

    monkeypatch.setattr("app_judge.utils.llm_analyzer.LLMAnalyzer", BranchLLM)
    monkeypatch.setattr(QualityMetricsAnalyzer, "_create_annotated_screenshot", lambda self, *args, **kwargs: str(screen))
    monkeypatch.setattr(QualityMetricsAnalyzer, "_verify_issues_with_llm", lambda self, *args, **kwargs: (_ for _ in ()).throw(RuntimeError("verify failed")))
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_visual_evidence", lambda self, *args: "visual")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_navigation_evidence", lambda self, *args: "nav")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_accessibility_evidence", lambda self, *args: "a11y")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_content_evidence", lambda self, *args: "content")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_load_navigation_graph", lambda self: None)
    monkeypatch.setattr(QualityMetricsAnalyzer, "_load_screen_classifications", lambda self: {})
    monkeypatch.setattr(QualityMetricsAnalyzer, "_run_programmatic_accessibility_checks", lambda self, *args: [
        {"check_class": "LabelQualityCheck", "severity": "WARNING", "message": "semantic", "bounds": "", "screen_index": 1},
        {"check_class": "TextContrastCheck", "severity": "ERROR", "message": "missing colour sample", "bounds": "[0,0][10,10]", "screen_index": 1},
        {"check_class": "TextContrastCheck", "severity": "ERROR", "message": "Text has contrast ratio 1.2:1 (#111111 on #121212). Minimum is 4.5:1", "bounds": "[0,0][10,10]", "screen_index": 1},
        {"check_class": "ImageContrastCheck", "severity": "ERROR", "message": "Non-text has contrast ratio 1.1:1 (#222222 on #333333). Minimum is 3.0:1", "bounds": "[0,10][10,20]", "screen_index": 1},
        {"check_class": "TextContrastCheck", "severity": "ERROR", "message": "Text has contrast ratio 1.0:1 (#444444 on #555555). Minimum is 4.5:1", "bounds": "[0,20][10,30]", "screen_index": 1},
    ])
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path), openai_key="sk-" + "a" * 40)
    result = analyzer.analyze(model="gpt")
    assert result["overall_score"] > 0
    all_issues = result["scanner_all_issues"]
    assert any(issue.get("pre_classified") == "overlay_screen" for issue in all_issues)
    assert any(issue.get("llm_verdict") == "confirmed" for issue in all_issues)
    assert result["llm_weights"] is None


def test_quality_metrics_analyze_llm_initialization_exception(monkeypatch, tmp_path):
    _make_fixture_tree(tmp_path)
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_visual_evidence", lambda self, *args: "visual")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_navigation_evidence", lambda self, *args: "nav")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_accessibility_evidence", lambda self, *args: "a11y")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_extract_content_evidence", lambda self, *args: "content")
    monkeypatch.setattr(QualityMetricsAnalyzer, "_load_navigation_graph", lambda self: None)
    monkeypatch.setattr(QualityMetricsAnalyzer, "_load_screen_classifications", lambda self: {})

    class RaisingLLM:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("init failed")

    monkeypatch.setattr("app_judge.utils.llm_analyzer.LLMAnalyzer", RaisingLLM)
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path), openai_key="sk-" + "a" * 40)
    assert analyzer.analyze()["error"] == "init failed"


def test_programmatic_accessibility_checks_cover_issue_type_branches(monkeypatch, tmp_path):
    states = tmp_path / "states"
    elements = tmp_path / "elements"
    states.mkdir()
    elements.mkdir()
    screen = _make_png(states / "screen_rich.png")
    system_xml = elements / "system.xml"
    system_xml.write_text(
        """<hierarchy>
  <node package="com.android.systemui" class="android.widget.Button" text="System" clickable="true" enabled="true" bounds="[0,0][20,20]" />
</hierarchy>""",
        encoding="utf-8",
    )
    bad_xml = elements / "bad.xml"
    bad_xml.write_text("<hierarchy><node", encoding="utf-8")
    rich_xml = elements / "rich.xml"
    rich_xml.write_text(
        """<hierarchy>
  <node package="com.demo" class="android.widget.LinearLayout" bounds="[0,0][400,800]">
    <node package="com.demo" class="android.widget.Button" text="Submit" resource-id="com.demo:id/submit" clickable="true" enabled="true" bounds="[0,0][30,30]" />
    <node package="com.demo" class="android.widget.Button" text="Warn" resource-id="com.demo:id/warn" clickable="true" enabled="true" bounds="[150,0][195,47]" />
    <node package="com.demo" class="android.widget.FrameLayout" clickable="true" enabled="true" bounds="[40,0][140,100]">
      <node package="com.demo" class="android.widget.ImageButton" text="Child" resource-id="com.demo:id/child" clickable="true" enabled="true" bounds="[50,10][70,30]" />
    </node>
    <node package="com.demo" class="android.widget.Button" text="Divider" resource-id="com.demo:id/divider" clickable="true" enabled="true" bounds="[0,110][300,115]" />
    <node package="com.demo" class="android.widget.Button" text="Ignore" resource-id="com.demo:id/ignore" clickable="true" enabled="true" important-for-accessibility="no" bounds="[0,120][20,140]" />
    <node package="com.demo" class="android.widget.ImageView" resource-id="com.demo:id/no_label" clickable="true" enabled="true" bounds="[0,150][40,190]" />
    <node package="com.demo" class="android.widget.FrameLayout" clickable="true" enabled="true" bounds="[0,200][100,260]">
      <node package="com.demo" class="android.widget.TextView" text="Nested label" bounds="[5,205][95,235]" />
    </node>
    <node package="com.demo" class="android.widget.EditText" content-desc="Name field" resource-id="com.demo:id/name" clickable="true" enabled="true" bounds="[0,270][120,320]" />
    <node package="com.demo" class="com.demo.WeirdWidget" text="Custom" resource-id="com.demo:id/custom" clickable="true" enabled="true" bounds="[130,270][190,330]" />
    <node package="com.demo" class="android.widget.Button" text="OK" content-desc="OK" resource-id="com.demo:id/ok1" clickable="true" enabled="true" bounds="[0,340][80,400]" />
    <node package="com.demo" class="android.widget.Button" text="OK" content-desc="OK" resource-id="com.demo:id/ok2" clickable="true" enabled="true" bounds="[100,340][180,400]" />
    <node package="com.demo" class="android.widget.Button" content-desc="enabled" resource-id="com.demo:id/state_word" clickable="true" enabled="true" bounds="[0,410][80,470]" />
    <node package="com.demo" class="android.widget.Button" content-desc="image button selected with a very long description that should be truncated because it repeats the item type word" resource-id="com.demo:id/type_word" clickable="true" enabled="true" bounds="[100,410][180,470]" />
    <node package="com.demo" class="android.widget.Button" text="Save" resource-id="com.demo:id/save1" clickable="true" enabled="true" bounds="[10,500][90,580]" />
    <node package="com.demo" class="android.widget.Button" text="Save" resource-id="com.demo:id/save2" clickable="true" enabled="true" bounds="[20,510][100,590]" />
    <node package="com.demo" class="android.widget.Button" text="BadBounds" resource-id="com.demo:id/bad_bounds" clickable="true" enabled="true" bounds="[10,10][5,5]" />
    <node package="com.demo" class="android.widget.Button" text="Malformed" resource-id="com.demo:id/malformed" clickable="true" enabled="true" bounds="[oops]" />
  </node>
</hierarchy>""",
        encoding="utf-8",
    )

    monkeypatch.setattr(color_analysis, "extract_element_contrast", lambda screenshot, xml: [
        {
            "check_type": "text",
            "contrast_ratio": 3.4,
            "threshold": 4.5,
            "passes_aa_normal": False,
            "is_large_text": False,
            "fg_hex": "#444444",
            "bg_hex": "#777777",
            "element": "Warn",
            "class": "TextView",
            "element_id": "warn",
            "bounds": "[150,0][195,47]",
        },
        {
            "check_type": "text",
            "contrast_ratio": 4.2,
            "threshold": 4.5,
            "passes_aa_normal": False,
            "is_large_text": True,
            "fg_hex": "#555555",
            "bg_hex": "#999999",
            "element": "Large",
            "class": "TextView",
            "element_id": "large",
            "bounds": "[0,600][120,640]",
        },
        {
            "check_type": "image",
            "contrast_ratio": 2.6,
            "threshold": 3.0,
            "passes_aa_normal": False,
            "is_large_text": False,
            "fg_hex": "#222222",
            "bg_hex": "#333333",
            "element": "Icon",
            "class": "ImageView",
            "element_id": "icon",
            "bounds": "[0,650][80,720]",
        },
    ])

    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path), device_density_dpi=160)
    issues = analyzer._run_programmatic_accessibility_checks(
        [str(system_xml), str(bad_xml), None, str(rich_xml)],
        [{"xml_path": str(rich_xml), "path": str(screen), "activity": "com.demo.RichActivity"}],
        {"rich": {"screen_type": "settings"}},
    )
    by_class = {}
    for issue in issues:
        by_class.setdefault(issue["check_class"], []).append(issue)

    assert "TouchTargetSizeCheck" in by_class
    assert {i["severity"] for i in by_class["TouchTargetSizeCheck"]} >= {"ERROR", "WARNING", "INFO"}
    assert "SpeakableTextPresentCheck" in by_class
    assert "EditableContentDescCheck" in by_class
    assert "ClassNameCheck" in by_class
    assert "LinkPurposeUnclearCheck" in by_class
    assert "RedundantDescriptionCheck" in by_class
    assert "ItemTypeLabelCheck" in by_class
    assert {i["severity"] for i in by_class["ItemTypeLabelCheck"]} >= {"WARNING", "INFO"}
    assert "DuplicateSpeakableTextCheck" in by_class
    assert "DuplicateClickableBoundsCheck" in by_class
    assert {i["severity"] for i in by_class["TextContrastCheck"]} >= {"WARNING", "INFO"}
    assert by_class["ImageContrastCheck"][0]["severity"] == "ERROR"
    assert all(issue["screen_label"] == "RichActivity" for issue in issues)


def test_quality_metrics_verification_manifest_covers_check_specific_prompts(tmp_path):
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))
    image = _make_png(tmp_path / "annotated.png")
    captured = []

    class ManifestCapturingLLM:
        def analyze_dimension(self, **kwargs):
            captured.append(kwargs["extracted_evidence"])
            return {
                "verifications": [
                    {"issue_number": 1, "verdict": "confirmed", "reason": "ok"},
                    {"screen_index": 2, "issue_number": 3, "verdict": "downgraded", "adjusted_severity": "INFO"},
                ]
            }

    checks = [
        ("TextContrastCheck", "Text has contrast ratio 2.1:1 (#111111 on #222222). Minimum is 4.5:1"),
        ("ImageContrastCheck", "Non text has contrast ratio 2.5:1 (#111111 on #222222). Minimum is 3.0:1"),
        ("ItemTypeLabelCheck", "button button"),
        ("TouchTargetSizeCheck", "This item's size is 20x20dp. Parent may cover it."),
        ("SpeakableTextPresentCheck", "No label"),
        ("DuplicateClickableBoundsCheck", "Overlap"),
        ("EditableContentDescCheck", "Editable"),
        ("ClassNameCheck", "Custom class"),
        ("RedundantDescriptionCheck", "Repeats text"),
        ("DuplicateSpeakableTextCheck", "Duplicate label"),
        ("LinkPurposeUnclearCheck", "Vague here"),
        ("OtherCheck", "Other issue"),
    ]
    issues = [
        {
            "check_class": check,
            "severity": "WARNING",
            "message": message,
            "element": f"Element {idx}",
            "element_id": f"id{idx}",
            "bounds": f"[{idx},0][{idx + 10},10]",
        }
        for idx, (check, message) in enumerate(checks, start=1)
    ]
    issues.insert(0, {
        "check_class": "TextContrastCheck",
        "severity": "INFO",
        "message": "already handled",
        "element": "Preclassified",
        "bounds": "[0,0][1,1]",
        "pre_classified": "distinct_colors",
    })
    issues.append({"check_class": "NoBoundsCheck", "severity": "INFO", "message": "no bounds"})

    verdicts = analyzer._verify_issues_with_llm(
        ManifestCapturingLLM(),
        "gpt",
        {2: str(image)},
        {2: issues},
    )
    manifest = captured[0]
    assert "Sampled colors" in manifest
    assert "Parent" in manifest or "parent" in manifest
    assert "TalkBack" in manifest
    assert "content-desc repeats" in manifest
    assert "screen reader would announce with the same label" in manifest
    assert verdicts[(2, 1)]["verdict"] == "confirmed"
    assert verdicts[(2, 3)]["adjusted_severity"] == "INFO"


def test_quality_metrics_remaining_helper_edges_are_behavioral(monkeypatch, tmp_path):
    analyzer = QualityMetricsAnalyzer(str(tmp_path), run_dir=str(tmp_path))
    assert _build_themes_from_issues([
        "not-an-issue",
        {"check_class": "TextContrastCheck", "severity": "ERROR", "description": "bad contrast", "screen_index": 2, "wcag_criterion": "1.4.3"},
    ])[0]["wcag_criterion"] == "1.4.3"

    screenshots = [
        {"path": f"/tmp/s{i}.png", "structure_str": f"s{i}"}
        for i in range(5)
    ]
    truncated = analyzer._select_screenshots(screenshots, max_count=2)
    assert [s["structure_str"] for s in truncated] == ["s0", "s1"]

    key_screens = [
        {"path": f"/tmp/key{i}.png", "structure_str": f"k{i}"}
        for i in range(6)
    ]
    classifications = {
        "k0": {"screen_type": "form", "screen_label": "Same", "confidence": 20, "interactive_elements_count": 1},
        "k1": {"screen_type": "form", "screen_label": "Other", "confidence": 30, "interactive_elements_count": 2},
        "k2": {"screen_type": "content", "screen_label": "Feed", "confidence": 80, "interactive_elements_count": 2},
        "k3": {"screen_type": "content", "screen_label": "Feed", "confidence": 50, "interactive_elements_count": 9},
        "k4": {"screen_type": "other", "screen_label": "Other", "confidence": 40, "interactive_elements_count": 1},
        "k5": {"screen_type": "settings", "screen_label": "Settings", "confidence": 90, "interactive_elements_count": 5},
    }
    chosen = analyzer._select_key_screenshots(key_screens, classifications, max_count=3)
    assert len(chosen) == 3
    assert "/tmp/key5.png" in chosen

    empty_xml = tmp_path / "empty.xml"
    empty_xml.write_text("<hierarchy><node /></hierarchy>", encoding="utf-8")
    assert analyzer._trim_xml(str(empty_xml)) == ""

    input_xml = tmp_path / "input.xml"
    input_xml.write_text(
        """<hierarchy>
  <node class="android.widget.EditText" resource-id="com.demo:id/name" bounds="[0,0][50,40]" enabled="true" />
  <node class="android.widget.Button" text="Broken" clickable="true" enabled="true" bounds="[oops]" />
</hierarchy>""",
        encoding="utf-8",
    )
    summary = analyzer._extract_a11y_element_summary(str(input_xml), max_chars=60)
    assert "input" in summary or "omitted" in summary
    metrics = analyzer._compute_accessibility_metrics(str(input_xml))
    assert metrics["interactive_count"] == 1

    no_text_xml = tmp_path / "no_text.xml"
    no_text_xml.write_text("<hierarchy><node class='android.widget.FrameLayout' /></hierarchy>", encoding="utf-8")
    assert "Screen 1" not in analyzer._extract_content_evidence([str(no_text_xml)], {})

    calls = {"count": 0}

    def maybe_raising_palette(path, n_colors=5):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("palette failed")
        return [{"hex": "#000000", "rgb": [0, 0, 0], "hsl": {"h": 0, "s": 0, "l": 0}, "percentage": 100}]

    monkeypatch.setattr(color_analysis, "extract_dominant_colors", maybe_raising_palette)
    screen_a = _make_png(tmp_path / "a.png")
    screen_b = _make_png(tmp_path / "b.png")
    visual = analyzer._extract_visual_evidence(
        [{"path": str(screen_a), "structure_str": "a"}, {"path": str(screen_b), "structure_str": "b"}],
        {},
    )
    assert "Total unique screens analysed: 2" in visual
    assert analyzer._palette_similarity([], [{"rgb": [0, 0, 0]}]) == 0.0

    import app_judge.models.navigation as navigation_module

    def raising_lengths(graph, homepage_id):
        raise RuntimeError("path failure")

    monkeypatch.setattr(navigation_module.nx, "single_source_shortest_path_length", raising_lengths, raising=False)
    nav_evidence = analyzer._extract_navigation_evidence(
        {"nodes": [{"id": "home", "structure_str": "home"}, {"id": "dead", "structure_str": "dead"}], "edges": []},
        {"home": {"is_homepage": True}},
    )
    assert "Dead-end screens" in nav_evidence

    def raising_contrast(*args, **kwargs):
        raise RuntimeError("contrast failed")

    monkeypatch.setattr(color_analysis, "extract_element_contrast", raising_contrast)
    analyzer._load_exploration_data = lambda: ([{"xml_path": str(input_xml), "path": str(screen_a)}], [str(input_xml)])
    assert "Accessibility-relevant elements" in analyzer._extract_accessibility_evidence([str(input_xml), str(no_text_xml)], {})

    # UTG/logcat stability fallbacks: no app package includes non-system crashes;
    # malformed event JSON is ignored rather than failing the analysis.
    (tmp_path / "utg.js").write_text("var utg = bad-json;", encoding="utf-8")
    events = tmp_path / "events"
    events.mkdir(exist_ok=True)
    (events / "event_bad.json").write_text("{bad", encoding="utf-8")
    assert analyzer._get_manual_event_timestamps() == []
    (tmp_path / "logcat.txt").write_text(
        "01-01 10:00:00.000 FATAL EXCEPTION: main\n"
        "Process: com.demo, PID: 1\n"
        "stack\n\n"
        "01-01 10:00:02.000 ANR in unrelated.package\n",
        encoding="utf-8",
    )
    stability = analyzer._extract_stability_evidence()
    assert "App crashes detected: 1" in stability

    real_listdir = builtins.__import__("os").listdir
    monkeypatch.setattr(builtins.__import__("os"), "listdir", lambda path: (_ for _ in ()).throw(OSError("cannot list")))
    assert analyzer._extract_unresponsive_interactions() == ""
    monkeypatch.setattr(builtins.__import__("os"), "listdir", real_listdir)

    many_issues = [
        {"screen_index": 1, "check_class": "TextContrastCheck", "severity": "WARNING", "message": f"issue {i}"}
        for i in range(12)
    ]
    assert "and 2 more" in analyzer._format_algorithmic_findings_for_llm(many_issues)

    malformed_xml = tmp_path / "malformed.xml"
    malformed_xml.write_text("<hierarchy><node", encoding="utf-8")
    assert analyzer._match_llm_issue_to_element(str(malformed_xml), {"element": "anything"}) is None

    annotated = analyzer._create_annotated_screenshot(
        str(screen_a),
        [{"bounds": "[bad]", "severity": "ERROR"}],
        str(tmp_path / "annotated_bad"),
        3,
    )
    assert annotated is None

    class EmptyManifestLLM:
        def analyze_dimension(self, **kwargs):
            raise AssertionError("no model call expected for preclassified-only screen")

    verdicts = analyzer._verify_issues_with_llm(
        EmptyManifestLLM(),
        "gpt",
        {1: str(screen_a)},
        {1: [{"bounds": "[0,0][1,1]", "pre_classified": "distinct_colors"}]},
    )
    assert verdicts == {}
