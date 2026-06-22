import json
import subprocess
import builtins
from pathlib import Path

from PIL import Image

from app_judge.accessibility.atf_parser import get_issue_categories, parse_atf_results
from app_judge.accessibility.atf_runner import ATFRunner
from app_judge.models import app_analysis, color_analysis
from app_judge.models.scanner_comparison import (
    _build_issue_text,
    _clean_issue,
    _collect_elements_by_screen,
    _element_in_set,
    _infer_severity,
    _generate_group_summary,
    _get_screenshot_for_issue,
    _normalize_id,
    _parse_issue_block,
    _try_image_similarity,
    _verify_element_contrast,
    assess_unshared_screens,
    _strip_type_words,
    audit_agreed_issues,
    build_screen_map,
    compute_metrics,
    generate_executive_summary,
    judge_discrepancies_grouped,
    match_issues,
    parse_all_scanner_reports,
    parse_scanner_report,
    run_scanner_comparison,
)
from app_judge.models.navigation import (
    analyze_navigation_paths,
    build_navigation_graph,
    extract_navigation_graph,
)
from app_judge.models.statistical_analysis import StatisticalAnalyzer


def test_app_analysis_parsing_scoring_and_quality_entrypoints(monkeypatch, tmp_path):
    assert app_analysis.parse_utg_file(str(tmp_path / "missing")) == ([], {})

    no_marker = tmp_path / "no_marker"
    no_marker.mkdir()
    (no_marker / "utg.js").write_text("var nope = {};", encoding="utf-8")
    assert app_analysis.parse_utg_file(str(no_marker)) == ([], {})

    bad_json = tmp_path / "bad_json"
    bad_json.mkdir()
    (bad_json / "utg.js").write_text("var utg = not-json;", encoding="utf-8")
    assert app_analysis.parse_utg_file(str(bad_json)) == ([], {})

    exploration = tmp_path / "exploration"
    (exploration / "states").mkdir(parents=True)
    Image.new("RGB", (20, 20), "white").save(exploration / "states" / "screen_a.png")
    utg = {
        "nodes": [
            {
                "activity": "com.demo.MainActivity",
                "image": r"states\screen_a.png",
                "structure_str": "struct_a",
                "state_str": "state_a",
            },
            {
                "activity": "com.demo.MainActivity",
                "image": "states/duplicate.png",
                "structure_str": "struct_a",
            },
            {
                "activity": "com.google.android.apps.nexuslauncher.NexusLauncherActivity",
                "image": "states/launcher.png",
                "structure_str": "launcher",
            },
            {
                "activity": "com.demo.External",
                "image": "states/external.png",
                "structure_str": "external",
                "is_outside_app": True,
            },
            {"activity": "com.demo.Broken", "structure_str": "broken"},
            {
                "activity": "com.demo.MissingFile",
                "image": "states/missing.png",
                "structure_str": "missing_file",
            },
        ]
    }
    (exploration / "utg.js").write_text("var utg = " + json.dumps(utg) + ";", encoding="utf-8")
    screenshots, parsed = app_analysis.parse_utg_file(str(exploration))
    assert parsed == utg
    assert len(screenshots) == 1
    assert screenshots[0]["path"].endswith("states/screen_a.png")

    assert app_analysis.analyze_screenshot({"path": str(tmp_path / "missing.png")}) is None
    monkeypatch.setattr(app_analysis, "extract_dominant_colors", lambda *args: [])
    assert app_analysis.analyze_screenshot({"path": screenshots[0]["path"]}) is None
    monkeypatch.setattr(app_analysis, "extract_dominant_colors", lambda *args: (_ for _ in ()).throw(RuntimeError("palette failed")))
    assert app_analysis.analyze_screenshot({"path": screenshots[0]["path"]}) is None
    monkeypatch.setattr(app_analysis, "extract_dominant_colors", lambda *args: [{"hex": "#ffffff", "rgb": [255, 255, 255]}])
    analysed = app_analysis.analyze_screenshot(screenshots[0])
    assert analysed["structure_str"] == "struct_a"
    assert app_analysis.analyze_screenshot(screenshots[0]["path"])["activity"] == ""

    assert app_analysis.calculate_app_scores([]) == {}
    assert app_analysis.calculate_app_scores([{"path": "x"}]) == {"color_count": 0}
    single = app_analysis.calculate_app_scores([{"colors": [{"hex": "#111111"}, {"hex": "#111111"}]}])
    assert single["color_balance_score"] == 0
    diverse = app_analysis.calculate_app_scores([
        {"colors": [{"hex": "#111111"}, {"hex": "#222222"}]},
        {"colors": [{"hex": "#333333"}]},
    ])
    assert diverse["color_count"] == 3
    assert diverse["color_balance_score"] > 0

    import app_judge.models.quality_metrics as qm

    class FakeQualityMetricsAnalyzer:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def analyze(self, model="gpt"):
            return {"model": model, "skip": self.kwargs["skip_llm_verification"]}

    monkeypatch.setattr(qm, "QualityMetricsAnalyzer", FakeQualityMetricsAnalyzer)
    monkeypatch.setenv("SKIP_LLM_VERIFICATION", "yes")
    assert app_analysis.run_quality_analysis(str(exploration), model="gemini") == {"model": "gemini", "skip": True}


def test_color_analysis_edge_branches_and_sampling_fallbacks(monkeypatch, tmp_path):
    assert color_analysis.extract_dominant_colors({"not": "a path"}) is None
    broken = tmp_path / "broken.png"
    broken.write_text("not an image", encoding="utf-8")
    assert color_analysis.extract_dominant_colors(str(broken)) is None

    rgba = tmp_path / "rgba.png"
    Image.new("RGBA", (20, 20), (0, 128, 255, 128)).save(rgba)
    assert color_analysis.extract_dominant_colors(str(rgba), n_colors=1)[0]["hex"].startswith("#")
    assert color_analysis.calculate_contrast_ratio([255, 255, 255], [0, 0, 0]) > 20
    assert color_analysis.analyze_text_contrast([0, 0, 0], [255, 255, 255])["compliance"] == "AAA"
    assert color_analysis.analyze_text_contrast([100, 100, 100], [255, 255, 255])["compliance"] == "AA"
    assert color_analysis.analyze_text_contrast([130, 130, 130], [255, 255, 255])["compliance"] == "AA (Large Text Only)"
    assert color_analysis.calculate_color_similarity([0, 0, 0], [255, 255, 255]) == 0.0

    screen = tmp_path / "screen.png"
    img = Image.new("RGB", (100, 100), "white")
    for x in range(0, 100):
        for y in range(0, 100):
            if (x // 10 + y // 10) % 2 == 0:
                img.putpixel((x, y), (0, 0, 0))
    img.save(screen)
    xml = tmp_path / "screen.xml"
    xml.write_text(
        """<hierarchy>
  <node class="android.widget.TextView" text="Huge title" resource-id="com.demo:id/title" focusable="true" bounds="[0,0][30,60]" />
  <node class="android.widget.ImageButton" content-desc="Icon" resource-id="com.demo:id/icon" clickable="true" bounds="[30,0][60,30]" />
  <node class="android.widget.Switch" content-desc="Toggle" resource-id="com.demo:id/toggle" clickable="true" bounds="[60,0][90,30]" />
  <node class="android.widget.FrameLayout" bounds="[0,0][20,20]" />
  <node class="android.widget.Button" clickable="true" bounds="[0,60][30,90]"><node class="android.widget.TextView" text="Child" bounds="[0,60][30,90]" /></node>
  <node class="android.view.View" bounds="[30,60][60,90]" />
  <node class="android.widget.TextView" text="tiny" bounds="[0,0][2,2]" />
  <node class="android.widget.TextView" text="badbounds" bounds="[0,0,10]" />
  <node class="android.widget.TextView" text="nonint" bounds="[a,b][c,d]" />
  <node class="android.widget.TextView" text="fullscreen" bounds="[0,0][100,100]" />
</hierarchy>""",
        encoding="utf-8",
    )
    checks = color_analysis.extract_element_contrast(str(screen), str(xml))
    assert {c["check_type"] for c in checks} >= {"text", "image", "non-text"}
    assert any(c["is_large_text"] for c in checks if c["check_type"] == "text")

    assert color_analysis.extract_element_contrast(str(screen), str(tmp_path / "bad.xml")) == []
    malformed_xml = tmp_path / "malformed.xml"
    malformed_xml.write_text("<hierarchy>", encoding="utf-8")
    assert color_analysis.extract_element_contrast(str(screen), str(malformed_xml)) == []

    class RaisingKMeans:
        def __init__(self, *args, **kwargs):
            pass

        def fit(self, pixels):
            raise RuntimeError("kmeans failed")

    monkeypatch.setattr(color_analysis, "KMeans", RaisingKMeans)
    fallback_checks = color_analysis.extract_element_contrast(str(screen), str(xml))
    assert fallback_checks

    monkeypatch.setattr(color_analysis, "extract_dominant_colors", lambda *args, **kwargs: [
        {"rgb": [10, 10, 10], "hex": "#0a0a0a"},
        {"rgb": [11, 11, 11], "hex": "#0b0b0b"},
    ])
    assert color_analysis.extract_text_colors("unused") == []
    monkeypatch.setattr(color_analysis, "extract_dominant_colors", lambda *args, **kwargs: [
        {"rgb": [0, 0, 0], "hex": "#000000"},
        {"rgb": [80, 80, 80], "hex": "#505050"},
        {"rgb": [255, 255, 255], "hex": "#ffffff"},
    ])
    text_checks = color_analysis.extract_text_colors("unused")
    assert {c["element_id"] for c in text_checks} == {"main_text", "inverse_text"}


def test_color_analysis_extracts_palette_and_element_contrast(tmp_path):
    image_path = tmp_path / "screen.png"
    xml_path = tmp_path / "screen.xml"
    image = Image.new("RGB", (80, 40), "white")
    stripe_colours = [
        (0, 0, 0), (32, 32, 32), (80, 80, 80), (128, 128, 128),
        (180, 20, 20), (20, 180, 20), (20, 20, 180), (255, 255, 255),
    ]
    for idx, colour in enumerate(stripe_colours):
        for x in range(idx * 10, (idx + 1) * 10):
            for y in range(0, 40):
                image.putpixel((x, y), colour)
    image.save(image_path)
    xml_path.write_text(
        """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy>
  <node class="android.widget.TextView" text="OK" content-desc=""
        resource-id="com.demo:id/title" clickable="false" focusable="true"
        bounds="[0,0][40,40]" />
  <node class="android.widget.ImageView" text="" content-desc="Logo"
        resource-id="com.demo:id/logo" clickable="true" focusable="true"
        bounds="[40,0][80,40]" />
  <node class="android.widget.FrameLayout" bounds="[0,0][80,40]" />
</hierarchy>
""",
        encoding="utf-8",
    )

    assert color_analysis.rgb_to_hex([255, 0, 16]) == "#ff0010"
    assert color_analysis.rgb_to_hsl([255, 0, 0])["h"] in (0, 360)
    assert color_analysis.calculate_luminance([255, 255, 255]) > color_analysis.calculate_luminance([0, 0, 0])
    assert color_analysis.calculate_contrast_ratio([0, 0, 0], [255, 255, 255]) > 20

    colours = color_analysis.extract_dominant_colors(str(image_path), n_colors=2)
    assert colours and len(colours) == 2
    checks = color_analysis.extract_element_contrast(str(image_path), str(xml_path))
    assert checks
    assert {c["check_type"] for c in checks} >= {"text", "image"}

    text_colours = color_analysis.extract_text_colors(str(image_path))
    assert text_colours
    assert color_analysis.check_wcag_compliance(4.6)["wcag_aa"] is True
    assert color_analysis.check_wcag_compliance(3.1, text_size="large")["wcag_aa"] is True
    assert color_analysis.analyze_text_contrast([120, 120, 120], [130, 130, 130])["compliance"] == "Fails WCAG"
    assert color_analysis.calculate_color_similarity([255, 0, 0], [255, 0, 0]) == 1.0
    assert color_analysis.extract_dominant_colors(str(tmp_path / "missing.png")) is None
    assert color_analysis.extract_element_contrast(str(tmp_path / "missing.png"), str(xml_path)) == []


def test_atf_parser_groups_severities_and_wcag_categories():
    parsed = parse_atf_results({
        "screens_checked": 2,
        "issues": [
            {
                "checkClass": "TouchTargetSizeCheck",
                "type": "ERROR",
                "msg": "Touch target too small",
                "element": {
                    "description": "Save",
                    "bounds": "[0,0][32,32]",
                    "resourceId": "com.demo:id/save",
                },
                "screen_state": "state-a",
            },
            {
                "check_class": "UnknownCheck",
                "severity": "NOT_RUN",
                "message": "Unknown issue",
                "element": "plain text element",
            },
        ],
    })

    assert parsed["total_issues"] == 2
    assert parsed["severity_counts"]["ERROR"] == 1
    assert parsed["severity_counts"]["INFO"] == 1
    categories = get_issue_categories(parsed)
    assert "Operable" in categories
    assert "Other" in categories


def test_atf_runner_uses_adb_commands_and_aggregates_results(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, capture_output=True, text=True, timeout=None):
        calls.append(cmd)
        if "pull" in cmd:
            local_results = Path(cmd[-1])
            local_results.parent.mkdir(parents=True, exist_ok=True)
            local_results.write_text(json.dumps({"issues": [{"message": "m"}]}), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="package:com.appjudge.atf.test\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner = ATFRunner(adb_path="adb", device_serial="emulator-5554")

    result = runner.run_atf_check("com.demo", str(tmp_path))
    assert result["issues"][0]["message"] == "m"
    assert any("-s" in c for c in calls)
    assert runner.check_atf_installed() is True

    monkeypatch.setattr(runner, "run_atf_check", lambda package, output: {"issues": [{"message": "x"}]})
    full = runner.run_full_scan("com.demo", str(tmp_path), [{"state_id": "a"}, {"state_id": "b"}])
    assert full["screens_checked"] == 2
    assert [i["screen_state"] for i in full["issues"]] == ["a", "b"]


def test_atf_runner_failure_and_single_scan_paths(monkeypatch, tmp_path):
    runner = ATFRunner(adb_path="adb")

    def no_results_run(cmd, capture_output=True, text=True, timeout=None):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="instrumentation failed")

    monkeypatch.setattr(subprocess, "run", no_results_run)
    assert runner.run_atf_check("com.demo", str(tmp_path / "no_results")) is None
    assert runner.run_full_scan("com.demo", str(tmp_path / "no_results"), screenshot_states=None) == {
        "issues": [],
        "screens_checked": 0,
    }

    def timeout_run(cmd, capture_output=True, text=True, timeout=None):
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(subprocess, "run", timeout_run)
    assert runner.run_atf_check("com.demo", str(tmp_path / "timeout")) is None

    monkeypatch.setattr(runner, "_adb_shell", lambda command: (_ for _ in ()).throw(RuntimeError("adb failed")))
    assert runner.check_atf_installed() is False

    monkeypatch.setattr(runner, "run_atf_check", lambda package, output: {"issues": [{"message": "single"}]})
    assert runner.run_full_scan("com.demo", str(tmp_path), screenshot_states=None)["issues"][0]["message"] == "single"


def test_scanner_report_parsing_deduplication_and_metrics(tmp_path, monkeypatch):
    scanner_dir = tmp_path / "scanner"
    scanner_dir.mkdir()
    report_text = """Scanner export header

Text contrast
com.demo:id/title
Low contrast text
The item's text has a contrast ratio is 2.10 with foreground color of #333333 and background color of #444444

Touch target
[1,2][20,30]
Small target
The item's size is 32dp x 48dp
"""
    (scanner_dir / "report1.txt").write_text(report_text, encoding="utf-8")
    (scanner_dir / "report2.txt").write_text(report_text, encoding="utf-8")
    (scanner_dir / "screen1.png").write_bytes(b"same-image")
    (scanner_dir / "screen2.png").write_bytes(b"same-image")

    issues = parse_scanner_report(str(scanner_dir / "report1.txt"), 1)
    assert [i["check_class"] for i in issues] == ["TextContrastCheck", "TouchTargetSizeCheck"]
    assert issues[0]["severity"] == "ERROR"
    assert issues[1]["severity"] == "ERROR"
    assert _normalize_id("com.demo:id/title") == "title"
    assert _infer_severity("TextContrastCheck", 4.4, None) == "WARNING"
    assert _parse_issue_block(["Unknown", "x", "y"], 1) is None

    all_issues, dedup = parse_all_scanner_reports(str(scanner_dir))
    assert len(all_issues) == 2
    assert dedup["skipped_duplicates"] == 1

    comparison = {
        "precision": 0.5,
        "recall": 0.25,
        "f1_score": 0.3333,
        "true_positives": 1,
        "false_positives": 2,
        "false_negatives": 3,
        "matched_pairs": [{
            "llm_issue": {"check_class": "TextContrastCheck"},
            "atf_issue": {"check_class": "TextContrastCheck"},
        }],
    }
    match_result = {
        "comparison": comparison,
        "aj_unshared": [{"check_class": "ImageContrastCheck", "screen_index": 2}],
        "scanner_unshared": [{"check_class": "TouchTargetSizeCheck", "screen_index": 3}],
    }
    metrics = compute_metrics(
        match_result,
        per_check={},
        aj_issues=[
            {"check_class": "TextContrastCheck"},
            {"check_class": "ImageContrastCheck"},
        ],
        scanner_issues=[
            {"check_class": "TextContrastCheck"},
            {"check_class": "TouchTargetSizeCheck"},
        ],
        screen_info={"screen_map": {1: 1}, "aj_only_screens": {2}, "scanner_only_screens": {3}},
    )
    assert metrics["f1"] == 0.3333
    assert metrics["per_check_counts"]["TextContrastCheck"]["matched"] == 1

    assert "app_judge" in _build_issue_text({"check_class": "TextContrastCheck", "severity": "ERROR"}, "app_judge")
    assert _clean_issue({"tuple": (1, 2), "path": tmp_path})["tuple"] == [1, 2]


class _FakeAnalyzer:
    def _encode_image(self, path):
        return None

    def _call_gpt_vision(self, prompt, images, temperature=0.15):
        raise AssertionError("vision should not be called in this pre-classified test")

    def _call_gpt_text(self, prompt, temperature=0.15):
        return json.dumps({
            "executive_summary": "Synthetic summary.",
            "key_findings": ["Finding"],
            "tool_strengths": {"scanner": ["baseline"], "app_judge": ["coverage"]},
            "tool_weaknesses": {"scanner": ["manual"], "app_judge": ["sampling"]},
            "per_check_recommendation": {"TextContrastCheck": "mixed"},
        })

    def _parse_json_response(self, text):
        return json.loads(text)


def test_discrepancy_judge_preclassifies_gaps_without_llm_calls(tmp_path):
    issue = {
        "check_class": "TextContrastCheck",
        "screen_index": 1,
        "element": "Offscreen label",
        "severity": "WARNING",
        "source": "app_judge",
        "message": "contrast ratio 2.1:1",
    }
    match_result = {
        "comparison": {
            "false_positive_issues": [issue],
            "false_negative_issues": [],
            "matched_pairs": [],
        },
        "aj_unshared": [],
        "scanner_unshared": [],
        "aj_pruned_shared": [{
            "check_class": "ImageContrastCheck",
            "screen_index": 1,
            "element": "icon",
            "severity": "INFO",
            "source": "app_judge",
            "llm_verdict": "false_positive",
        }],
        "aj_pruned_unshared": [],
        "pruned_scanner_matched": [],
        "_aj_shared": [issue],
        "_remapped_scanner": [{
            "check_class": "TextContrastCheck",
            "screen_index": 1,
            "element": "Different element",
            "source": "scanner",
        }],
    }
    per_check = judge_discrepancies_grouped(
        match_result,
        screen_info={"aj_screenshot_map": {1: str(tmp_path / "missing.png")}},
        scanner_dir=str(tmp_path),
        analyzer=_FakeAnalyzer(),
    )

    verdicts = [
        d["verdict"]["verdict"]
        for data in per_check.values()
        for d in data["issues_detail"]
    ]
    assert "scroll_coverage_gap" in verdicts
    assert "llm_pruned" in verdicts

    audit = audit_agreed_issues(
        {"comparison": {"matched_pairs": []}},
        {"aj_screenshot_map": {}},
        str(tmp_path),
        _FakeAnalyzer(),
    )
    assert audit["sampled"] == 0

    executive = generate_executive_summary(per_check, audit, {"scanner_only_screens": [], "aj_only_screens": []}, {"f1": 0.4}, _FakeAnalyzer())
    assert executive["executive_summary"] == "Synthetic summary."

    assert _collect_elements_by_screen([{"screen_index": 2, "element": "Save Button", "element_id": "id/save"}])[2]
    assert _strip_type_words("save button selected") == "save"
    assert _element_in_set("Save button", {"save"}) is True


def test_scanner_matching_image_similarity_and_measurement_gap_paths(monkeypatch, tmp_path):
    exploration = tmp_path / "exploration"
    states = exploration / "states"
    elements = exploration / "elements"
    scanner_dir = tmp_path / "scanner"
    states.mkdir(parents=True)
    elements.mkdir()
    scanner_dir.mkdir()
    Image.new("RGB", (80, 80), "white").save(states / "screen1.png")
    Image.new("RGB", (80, 80), "white").save(scanner_dir / "screen1.png")
    Image.new("RGB", (80, 80), "black").save(scanner_dir / "screen2.png")
    (elements / "state_a.xml").write_text(
        """<hierarchy>
  <node resource-id="com.demo:id/title" bounds="[0,0][20,20]" />
</hierarchy>""",
        encoding="utf-8",
    )
    (exploration / "utg.js").write_text(
        'var utg = {"nodes": [{"id": "state_a", "image": "states/screen1.png"}]};',
        encoding="utf-8",
    )

    monkeypatch.setattr(
        color_analysis,
        "extract_element_contrast",
        lambda screenshot, xml: [
            {"element_id": "title", "bounds": "[0,0][20,20]", "contrast_ratio": 6.4}
        ],
    )
    assert _verify_element_contrast(1, "title", "", {}, str(exploration)) == 6.4
    assert _verify_element_contrast(1, "missing", "", {}, str(exploration)) is None
    assert _verify_element_contrast(1, "title", "", {}, str(tmp_path / "no_elements")) is None

    similarity = _try_image_similarity(
        str(scanner_dir),
        str(states),
        scanner_screens={1, 2, 3},
        aj_screens={1},
        aj_screenshot_map={1: str(states / "screen1.png")},
        preferred_aj_screens={1},
    )
    assert similarity.get(1) == 1

    # Force UTG parsing fallback to raw states ordering inside build_screen_map.
    monkeypatch.setattr("app_judge.models.app_analysis.parse_utg_file", lambda output_dir: (_ for _ in ()).throw(RuntimeError("bad utg")))
    screen_info = build_screen_map(
        aj_issues=[{"check_class": "TextContrastCheck", "screen_index": 1, "element_id": "com.demo:id/title"}],
        scanner_issues=[{"check_class": "TextContrastCheck", "screen_index": 1, "element_id": "com.demo:id/title"}],
        aj_output_dir=str(exploration),
        scanner_dir=str(scanner_dir),
    )
    assert screen_info["screen_map"].get(1) == 1
    assert screen_info["aj_screenshot_map"]

    monkeypatch.setattr("app_judge.models.scanner_comparison._verify_element_contrast", lambda *args, **kwargs: 5.9)
    aj_issues = [
        {
            "check_class": "TextContrastCheck",
            "screen_index": 1,
            "element": "Title",
            "element_id": "com.demo:id/title",
            "bounds": "[0,0][20,20]",
            "message": "AJ low contrast",
            "source": "app_judge",
        },
        {
            "check_class": "ImageContrastCheck",
            "screen_index": 1,
            "element": "Pruned Icon",
            "element_id": "com.demo:id/pruned",
            "bounds": "[20,0][40,20]",
            "message": "Pruned by verification",
            "llm_verdict": "false_positive",
            "source": "app_judge",
        },
        {"check_class": "LabelQualityCheck", "screen_index": 1, "element": "semantic"},
    ]
    scanner_issues = [
        {
            "check_class": "TextContrastCheck",
            "screen_index": 1,
            "element": "Title",
            "element_id": "com.demo:id/title",
            "bounds": "[0,0][20,20]",
            "message": "Scanner same title",
            "source": "scanner",
        },
        {
            "check_class": "TextContrastCheck",
            "screen_index": 1,
            "element": "Missing",
            "element_id": "com.demo:id/missing",
            "bounds": "[40,0][60,20]",
            "message": "Scanner low contrast",
            "source": "scanner",
        },
        {
            "check_class": "ImageContrastCheck",
            "screen_index": 1,
            "element": "Pruned Icon",
            "element_id": "com.demo:id/pruned",
            "bounds": "[20,0][40,20]",
            "message": "Scanner also found icon",
            "source": "scanner",
        },
    ]
    matched = match_issues(aj_issues, scanner_issues, {
        "screen_map": {1: 1},
        "aj_only_screens": set(),
        "scanner_only_screens": set(),
        "aj_screenshot_map": {1: str(states / "screen1.png")},
    }, aj_output_dir=str(exploration))

    assert matched["comparison"]["true_positives"] >= 2
    assert any(m["match_type"] == "verified_measurement_gap" for m in matched["comparison"]["matched_pairs"])
    assert matched["pruned_scanner_matched"]


def test_scanner_judge_text_fallback_audit_and_unshared_paths(tmp_path):
    scanner_dir = tmp_path / "scanner"
    scanner_dir.mkdir()
    Image.new("RGB", (40, 40), "white").save(scanner_dir / "screen4.png")
    aj_screen = tmp_path / "aj.png"
    Image.new("RGB", (40, 40), "white").save(aj_screen)

    class TextFallbackAnalyzer:
        def _encode_image(self, path):
            return None

        def _call_gpt_vision(self, prompt, images, temperature=0.15):
            raise RuntimeError("vision disabled")

        def _call_gpt_text(self, prompt, temperature=0.15):
            if "Agreed issues" in prompt:
                return json.dumps({"audit_results": [{"issue_id": 1, "confirmed": False, "reason": "mismatch"}]})
            if "Statistics:" in prompt:
                return json.dumps({
                    "group_summary": "Text-only discrepancy summary.",
                    "pattern": "sampling",
                    "attribution": "mixed",
                    "evidence_summary": "no screenshot",
                    "reconciled_verdicts": [{
                        "issue_id": 1,
                        "verdict": "false_positive",
                        "correct_tool": "scanner",
                        "severity_assessment": "WARNING",
                        "justification": "Text evidence did not support AJ.",
                    }],
                })
            if "Discrepancies" in prompt:
                return json.dumps({"issues": [{
                    "issue_id": 1,
                    "verdict": "false_positive",
                    "correct_tool": "scanner",
                    "severity_assessment": "WARNING",
                    "justification": "No visual support.",
                }]})
            return json.dumps({"executive_summary": "ok"})

        def _parse_json_response(self, text):
            return json.loads(text)

    match_result = {
        "comparison": {
            "false_positive_issues": [{
                "check_class": "TextContrastCheck",
                "screen_index": 1,
                "element": "Title",
                "severity": "ERROR",
                "message": "AJ text issue",
                "source": "app_judge",
            }],
            "false_negative_issues": [{
                "check_class": "TextContrastCheck",
                "screen_index": 4,
                "original_screen_index": 4,
                "element": "Headline",
                "severity": "WARNING",
                "message": "Scanner text issue",
                "source": "scanner",
            }],
            "matched_pairs": [{
                "llm_issue": {"check_class": "TouchTargetSizeCheck", "screen_index": 1, "element": "Button", "source": "app_judge"},
                "atf_issue": {"check_class": "TouchTargetSizeCheck", "screen_index": 4, "original_screen_index": 4, "element": "Button", "source": "scanner"},
                "match_score": 0.8,
            }],
        },
        "aj_unshared": [{
            "check_class": "TouchTargetSizeCheck",
            "screen_index": 2,
            "element": "AJ only",
            "source": "app_judge",
        }],
        "scanner_unshared": [{
            "check_class": "ImageContrastCheck",
            "screen_index": 4,
            "element": "Scanner only",
            "source": "scanner",
        }],
        "aj_pruned_shared": [],
        "aj_pruned_unshared": [{
            "check_class": "ImageContrastCheck",
            "screen_index": 2,
            "element": "Pruned",
            "severity": "INFO",
            "source": "app_judge",
        }],
        "pruned_scanner_matched": [{
            "aj_issue": {
                "check_class": "ImageContrastCheck",
                "screen_index": 1,
                "element": "Icon",
                "severity": "WARNING",
                "source": "app_judge",
            },
            "scanner_issue": {
                "check_class": "ImageContrastCheck",
                "screen_index": 4,
                "element": "Icon",
                "message": "Scanner ratio",
                "source": "scanner",
            },
        }],
        "_aj_shared": [{"screen_index": 1, "element": "Title"}],
        "_remapped_scanner": [{"screen_index": 1, "element": "Title"}],
    }
    screen_info = {"aj_screenshot_map": {2: str(aj_screen)}}
    per_check = judge_discrepancies_grouped(match_result, screen_info, str(scanner_dir), TextFallbackAnalyzer())
    assert per_check["TextContrastCheck"]["issues_detail"]
    assert per_check["ImageContrastCheck"]["coverage_gap_count"] >= 1
    assert any(v.get("verdict") == "llm_pruned" for v in per_check["ImageContrastCheck"]["verdicts"])

    audit = audit_agreed_issues(match_result, {"aj_screenshot_map": {}}, str(scanner_dir), TextFallbackAnalyzer())
    assert audit["sampled"] == 1
    assert audit["flagged"] == 1

    class VisionAnalyzer(TextFallbackAnalyzer):
        def _encode_image(self, path):
            return "encoded"

        def _call_gpt_vision(self, prompt, images, temperature=0.15):
            return {"assessments": [
                {"screen": 4, "assessment": "Scanner-only issue is visible."},
                {"screen": 2, "assessment": "AJ-only issue is visible."},
            ]}

    unshared = assess_unshared_screens(match_result, screen_info, str(scanner_dir), VisionAnalyzer())
    assert unshared["scanner_only_screens"][0]["llm_assessment"]
    assert unshared["aj_only_screens"][0]["llm_assessment"]


def test_scanner_comparison_failure_and_preclassification_branches(monkeypatch, tmp_path):
    scanner_dir = tmp_path / "scanner_more"
    scanner_dir.mkdir()
    (scanner_dir / "report1.txt").write_text(
        """Scanner header

Item label
com.demo:id/play
Missing label
The item with content description, "Play", has no speakable text

Text contrast
com.demo:id/play
Low contrast
The item's text has a contrast ratio is 1.20 with foreground color of #111111 and background color of #222222
""",
        encoding="utf-8",
    )
    (scanner_dir / "report2.txt").write_text((scanner_dir / "report1.txt").read_text(encoding="utf-8"), encoding="utf-8")
    issues, dedup = parse_all_scanner_reports(str(scanner_dir))
    assert dedup["total_files"] == 2
    assert any(i["element"] == "Play" for i in issues)
    assert _infer_severity("UnknownCheck", None, None) == "WARNING"
    assert _element_in_set("", {"x"}) is False
    assert _element_in_set("save", {""}) is False
    assert _build_issue_text({"check_class": "ItemTypeLabelCheck", "severity": "WARNING", "element": "button"}, "app_judge").endswith("(deterministic regex on DroidBot XML content-desc/text)")

    scanner_img = scanner_dir / "screen3.png"
    Image.new("RGB", (30, 30), "white").save(scanner_img)
    assert _get_screenshot_for_issue({"source": "scanner", "screen_index": 3}, {"aj_screenshot_map": {}}, str(scanner_dir)) == str(scanner_img)

    exploration = tmp_path / "exploration_more"
    (exploration / "states").mkdir(parents=True)
    (exploration / "elements").mkdir()
    Image.new("RGB", (30, 30), "white").save(exploration / "states" / "s1.png")
    (exploration / "elements" / "state_a.xml").write_text(
        '<hierarchy><node resource-id="com.demo:id/play" bounds="[0,0][20,20]" /></hierarchy>',
        encoding="utf-8",
    )
    (exploration / "utg.js").write_text(
        'var utg = {"nodes": [{"id": "state_a", "image": "states/s1.png", "activity": "com.demo.Main", "structure_str": "state_a"}]};',
        encoding="utf-8",
    )
    monkeypatch.setattr("app_judge.models.color_analysis.extract_element_contrast", lambda *args: [
        {"element_id": "play", "bounds": "[0,0][20,20]", "contrast_ratio": 7.0}
    ])
    assert _verify_element_contrast(1, "play", "", {}, str(exploration)) == 7.0
    assert _verify_element_contrast(1, "missing", "", {}, str(exploration)) is None

    import app_judge.accessibility.issue_comparator as comparator_module

    monkeypatch.setattr(comparator_module, "llm_match_remaining", lambda aj, sc, analyzer: [
        {"aj_index": 0, "scanner_index": 0, "confidence": 0.95}
    ])

    class FailingJudge:
        def _encode_image(self, path):
            return "encoded"

        def _call_gpt_vision(self, *args, **kwargs):
            raise RuntimeError("vision failed")

        def _call_gpt_text(self, *args, **kwargs):
            raise RuntimeError("text failed")

        def _parse_json_response(self, text):
            return {}

    match_result = {
        "comparison": {
            "false_positive_issues": [
                {"check_class": "TextContrastCheck", "screen_index": 1, "element": "Shared A", "source": "app_judge"},
                {"check_class": "ImageContrastCheck", "screen_index": 1, "element": "Absent in scanner", "source": "app_judge"},
            ],
            "false_negative_issues": [
                {"check_class": "TextContrastCheck", "screen_index": 1, "element": "Shared S", "source": "scanner"},
                {"check_class": "ImageContrastCheck", "screen_index": 1, "element": "", "message": "obscured by other on-screen content", "source": "scanner"},
            ],
            "matched_pairs": [{
                "llm_issue": {"check_class": "TextContrastCheck", "screen_index": 1, "element": "Agreed", "source": "app_judge"},
                "atf_issue": {"check_class": "TextContrastCheck", "screen_index": 1, "element": "Agreed", "source": "scanner"},
                "match_score": 0.9,
            }],
        },
        "aj_unshared": [{"check_class": "TouchTargetSizeCheck", "screen_index": 2, "element": "AJ only", "source": "app_judge"}],
        "scanner_unshared": [{"check_class": "TouchTargetSizeCheck", "screen_index": 3, "element": "Scanner only", "source": "scanner"}],
        "aj_pruned_shared": [{"check_class": "ImageContrastCheck", "screen_index": 1, "element": "Pruned", "severity": "INFO", "source": "app_judge"}],
        "aj_pruned_unshared": [{"check_class": "ImageContrastCheck", "screen_index": 2, "element": "Pruned U", "severity": "INFO", "source": "app_judge"}],
        "pruned_scanner_matched": [{
            "aj_issue": {"check_class": "ImageContrastCheck", "screen_index": 1, "element": "Pruned matched", "severity": "WARNING", "source": "app_judge"},
            "scanner_issue": {"check_class": "ImageContrastCheck", "screen_index": 1, "element": "Pruned matched", "message": "scanner", "contrast_ratio": 2.0, "source": "scanner"},
        }],
        "_aj_shared": [{"screen_index": 1, "element": "only app"}],
        "_remapped_scanner": [{"screen_index": 1, "element": "only scanner"}],
    }
    per_check = judge_discrepancies_grouped(
        match_result,
        {"aj_screenshot_map": {1: str(scanner_img), 2: str(scanner_img)}},
        str(scanner_dir),
        FailingJudge(),
    )
    verdicts = [d["verdict"].get("verdict") for data in per_check.values() for d in data["issues_detail"]]
    assert "scroll_coverage_gap" in verdicts
    assert "ui_state_coverage_gap" in verdicts
    assert "llm_pruned" in verdicts
    assert _generate_group_summary("TextContrastCheck", [], [{"issue": {"element": "x"}, "discrepancy_type": "aj_only"}], FailingJudge()) == {}
    assert audit_agreed_issues(match_result, {"aj_screenshot_map": {}}, str(scanner_dir), FailingJudge())["error"]
    assert generate_executive_summary({}, {}, {}, {}, FailingJudge())["executive_summary"].endswith("failed.")

    unshared = assess_unshared_screens(match_result, {"aj_screenshot_map": {2: str(scanner_img)}}, str(scanner_dir), FailingJudge())
    assert unshared["scanner_only_screens"][0]["llm_assessment"] == ""
    assert unshared["aj_only_screens"][0]["llm_assessment"] == ""


def test_scanner_comparison_additional_parser_mapping_and_contrast_edges(monkeypatch, tmp_path):
    scanner_dir = tmp_path / "scanner_edges"
    scanner_dir.mkdir()
    (scanner_dir / "report9.txt").write_text(
        "Header\n\nText contrast\nonly two lines\n",
        encoding="utf-8",
    )
    assert parse_scanner_report(str(scanner_dir / "report9.txt"), 9) == []

    states = tmp_path / "states"
    states.mkdir()
    valid_aj = states / "screen1.png"
    valid_scanner = scanner_dir / "screen1.png"
    Image.new("RGB", (40, 40), "white").save(valid_aj)
    Image.new("RGB", (40, 40), "white").save(valid_scanner)
    invalid_scanner = scanner_dir / "screen2.png"
    invalid_scanner.write_text("not an image", encoding="utf-8")

    no_candidates = _try_image_similarity(
        str(scanner_dir),
        str(states),
        scanner_screens={1},
        aj_screens={99},
        aj_screenshot_map={99: str(tmp_path / "missing-aj.png")},
    )
    assert no_candidates == {}
    scanner_decode_failure = _try_image_similarity(
        str(scanner_dir),
        str(states),
        scanner_screens={2},
        aj_screens={1},
        aj_screenshot_map={1: str(valid_aj)},
    )
    assert scanner_decode_failure == {}

    blocked = build_screen_map(
        aj_issues=[
            {"check_class": "TextContrastCheck", "screen_index": 1, "element_id": "com.demo:id/title"},
            {"check_class": "TextContrastCheck", "screen_index": 2, "element_id": "com.demo:id/used"},
        ],
        scanner_issues=[
            {"check_class": "TextContrastCheck", "screen_index": 1, "element_id": ""},
            {"check_class": "TextContrastCheck", "screen_index": 2, "element_id": "com.demo:id/used"},
            {"check_class": "ImageContrastCheck", "screen_index": 3, "element_id": "com.demo:id/used"},
        ],
        aj_output_dir=str(tmp_path / "missing_exploration"),
        scanner_dir=str(scanner_dir),
    )
    assert blocked["screen_map"].get(2) == 2
    assert 1 in blocked["scanner_only_screens"]

    exploration = tmp_path / "exploration_edges"
    (exploration / "states").mkdir(parents=True)
    (exploration / "elements").mkdir()
    Image.new("RGB", (30, 30), "white").save(exploration / "states" / "s1.png")
    (exploration / "elements" / "state_a.xml").write_text(
        '<hierarchy><node resource-id="com.demo:id/play" bounds="[0,0][20,20]" /></hierarchy>',
        encoding="utf-8",
    )
    (exploration / "elements" / "state_b.xml").write_text(
        '<hierarchy><node resource-id="com.demo:id/noimage" bounds="[0,0][20,20]" /></hierarchy>',
        encoding="utf-8",
    )
    (exploration / "elements" / "state_c.xml").write_text(
        '<hierarchy><node resource-id="com.demo:id/missingimage" bounds="[0,0][20,20]" /></hierarchy>',
        encoding="utf-8",
    )
    (exploration / "elements" / "bad.xml").write_text("<hierarchy><node", encoding="utf-8")
    (exploration / "utg.js").write_text(
        'var utg = {"nodes":[{"id":"state_a","image":"states/s1.png"},'
        '{"id":"state_b"},{"id":"state_c","image":"states/missing.png"}]};',
        encoding="utf-8",
    )
    monkeypatch.setattr("app_judge.models.color_analysis.extract_element_contrast", lambda *args: [
        {"element_id": "other", "bounds": "[0,0][20,20]", "contrast_ratio": 8.1}
    ])
    assert _verify_element_contrast(1, "play", "[0,0][20,20]", {}, str(exploration)) == 8.1
    assert _verify_element_contrast(1, "noimage", "", {}, str(exploration)) is None
    assert _verify_element_contrast(1, "missingimage", "", {}, str(exploration)) is None

    real_open = builtins.open

    def raising_utg_open(path, *args, **kwargs):
        if str(path).endswith("utg.js"):
            raise OSError("blocked utg")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", raising_utg_open)
    assert _verify_element_contrast(1, "play", "", {}, str(exploration)) is None


def test_scanner_match_keeps_unverified_false_negative_variants(monkeypatch, tmp_path):
    monkeypatch.setattr("app_judge.models.scanner_comparison._verify_element_contrast", lambda *args, **kwargs: None)

    scanner_issues = [
        {
            "check_class": "TouchTargetSizeCheck",
            "screen_index": 1,
            "element": "Small target",
            "source": "scanner",
        },
        {
            "check_class": "TextContrastCheck",
            "screen_index": 1,
            "element": "No identifier",
            "element_id": "",
            "bounds": "",
            "source": "scanner",
        },
        {
            "check_class": "ImageContrastCheck",
            "screen_index": 1,
            "element": "Unverified icon",
            "element_id": "com.demo:id/icon",
            "bounds": "[1,2][3,4]",
            "source": "scanner",
        },
    ]
    result = match_issues(
        [],
        scanner_issues,
        {"screen_map": {1: 1}, "aj_only_screens": set(), "scanner_only_screens": set(), "aj_screenshot_map": {}},
        aj_output_dir=str(tmp_path),
    )
    remaining = result["comparison"]["false_negative_issues"]
    assert [i["check_class"] for i in remaining] == [
        "TouchTargetSizeCheck",
        "TextContrastCheck",
        "ImageContrastCheck",
    ]


def test_statistical_analyzer_returns_expected_metrics():
    analyzer = StatisticalAnalyzer()
    metric_scores = {
        "visual_consistency": 80,
        "readability": 75,
        "safety": 70,
        "cognitive_load": 65,
        "engagement": 78,
    }

    stats = analyzer.calculate_statistics(metric_scores)
    assert stats["descriptive"]["mean"] > 70
    assert "visual_consistency_readability" in stats["correlation_matrix"]
    comparison = analyzer.generate_comparison_data(
        metric_scores,
        [{"name": "Other", "scores": {k: v - 10 for k, v in metric_scores.items()}}],
    )
    assert comparison["comparison_count"] == 1
    summary = analyzer.export_statistics_summary(stats)
    assert "Statistical Analysis Summary" in summary


def test_navigation_extract_build_and_path_analysis_edge_cases(tmp_path):
    assert extract_navigation_graph(str(tmp_path / "missing")) is None

    no_marker = tmp_path / "no_marker"
    no_marker.mkdir()
    (no_marker / "index.html").write_text("<script>var nope = {}</script>", encoding="utf-8")
    assert extract_navigation_graph(str(no_marker)) is None

    bad_json = tmp_path / "bad_json"
    bad_json.mkdir()
    (bad_json / "utg.js").write_text("var utg = not-json;", encoding="utf-8")
    assert extract_navigation_graph(str(bad_json)) is None

    output = tmp_path / "nav_output"
    output.mkdir()
    payload = {
        "nodes": [
            {
                "activity": "com.demo.HomeActivity",
                "package": "com.demo",
                "image": r"states\home.png",
                "state_str": "state_home",
                "structure_str": "struct_home",
            },
            {
                "activity": "com.demo.HomeActivity",
                "package": "com.demo",
                "image": "states/home_duplicate.png",
                "state_str": "state_home_duplicate",
                "structure_str": "struct_home",
            },
            {
                "activity": "com.demo.SettingsActivity",
                "package": "com.demo",
                "image": "/tmp/app/states/settings.png",
                "state_str": "state_settings",
                "structure_str": "struct_settings",
            },
            {
                "activity": "com.demo.ContentActivity",
                "package": "com.demo",
                "image": "states/content.png",
                "state_str": "state_content",
                "structure_str": "struct_content",
            },
            {
                "activity": "com.google.android.apps.nexuslauncher.NexusLauncherActivity",
                "package": "com.android",
                "image": "states/launcher.png",
                "state_str": "state_launcher",
                "structure_str": "struct_launcher",
            },
            {"activity": "com.demo.BrokenActivity", "state_str": "state_broken"},
        ],
        "edges": [
            {
                "from": "state_home",
                "to": "state_settings",
                "events": [
                    {
                        "event_type": "touch",
                        "event_id": 7,
                        "event_str": "TouchEvent(view=class=android.widget.Button;text=Settings;)",
                    },
                    {"event_type": "intent", "event_id": 8, "event_str": "IntentEvent(app)"},
                ],
            },
            {
                "from": "state_settings",
                "to": "state_content",
                "events": {
                    "e1": {
                        "id": 9,
                        "event": {
                            "event_type": "TouchEvent",
                            "view": {"class": "android.widget.TextView", "text": "Article"},
                        },
                    },
                },
            },
            {"from": "state_content", "to": "state_content", "events": []},
            {"from": "missing", "to": "state_home", "events": []},
            {"from": "state_home", "to": "state_settings", "events": []},
        ],
    }
    (output / "index.html").write_text("<script>var utg = " + json.dumps(payload) + ";</script>", encoding="utf-8")

    debug_dir = tmp_path / "debug"
    nav = extract_navigation_graph(str(output), debug_dir=str(debug_dir))
    assert (debug_dir / "debug_utg.json").exists()
    assert {n["id"] for n in nav["nodes"]} == {"struct_home", "struct_settings", "struct_content"}
    assert any("Settings" in e["action"] for e in nav["edges"])
    assert any("app launch" in e["action"] for e in nav["edges"])
    assert any("Article" in e["action"] for e in nav["edges"])
    assert all("\\" not in n["image"] for n in nav["nodes"])

    graph = build_navigation_graph(nav)
    assert graph.number_of_nodes() == 3
    assert build_navigation_graph(None) is None

    class FakeScreenAnalysis:
        def get_all_classifications(self):
            return {
                "struct_home": {"screen_type": "home"},
                "struct_settings": {"screen_type": "settings"},
                "struct_content": {"screen_type": "content"},
            }

        def get_homepage(self):
            return "struct_home"

    paths = analyze_navigation_paths(graph, FakeScreenAnalysis())
    assert paths["critical_screens"]
    assert paths["min_steps_to_critical"] == 1
    assert paths["worst_case_min_steps"] == 2

    fallback_graph = build_navigation_graph({
        "nodes": [
            {"id": "entry", "structure_str": "entry"},
            {"id": "form", "structure_str": "form"},
            {"id": "orphan", "structure_str": "orphan"},
        ],
        "edges": [{"source": "entry", "target": "form"}],
    })

    class NoHomeAnalysis:
        def get_all_classifications(self):
            return {"form": {"screen_type": "form"}, "entry": {"screen_type": "misc"}}

        def get_homepage(self):
            return None

    fallback_paths = analyze_navigation_paths(fallback_graph, NoHomeAnalysis())
    assert fallback_paths["min_steps_to_critical"] == 1
    assert "orphan" in fallback_paths["dead_ends"]


def test_full_scanner_comparison_pipeline_with_fake_llm(monkeypatch, tmp_path):
    exploration = tmp_path / "exploration"
    states = exploration / "states"
    elements = exploration / "elements"
    scanner_dir = tmp_path / "scanner"
    run_dir = tmp_path / "run"
    states.mkdir(parents=True)
    elements.mkdir()
    scanner_dir.mkdir()
    Image.new("RGB", (80, 80), "white").save(states / "screen_a.png")
    Image.new("RGB", (80, 80), "white").save(scanner_dir / "screen1.png")
    Image.new("RGB", (80, 80), "black").save(scanner_dir / "screen2.png")
    (elements / "state_a.xml").write_text(
        """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy>
  <node class="android.widget.TextView" text="Title" resource-id="com.demo:id/title" bounds="[0,0][40,40]" />
  <node class="android.widget.TextView" text="Subtitle" resource-id="com.demo:id/subtitle" bounds="[0,40][40,80]" />
</hierarchy>
""",
        encoding="utf-8",
    )
    utg = {
        "app_package": "com.demo",
        "nodes": [{
            "activity": "com.demo.MainActivity",
            "image": "states/screen_a.png",
            "state_str": "state_a",
            "structure_str": "state_a",
        }],
        "edges": [],
    }
    (exploration / "utg.js").write_text("var utg = " + json.dumps(utg) + ";", encoding="utf-8")
    quality_path = tmp_path / "quality_metrics.json"
    quality_path.write_text(json.dumps({
        "scanner_all_issues": [
            {
                "check_class": "TextContrastCheck",
                "severity": "ERROR",
                "message": "Text Title has contrast ratio 2.0:1",
                "element": "Title",
                "element_id": "com.demo:id/title",
                "bounds": "[0,0][40,40]",
                "screen_index": 1,
                "source": "app_judge",
            },
            {
                "check_class": "TextContrastCheck",
                "severity": "WARNING",
                "message": "Text Subtitle has contrast ratio 3.5:1",
                "element": "Subtitle",
                "element_id": "com.demo:id/subtitle",
                "bounds": "[0,40][40,80]",
                "screen_index": 1,
                "source": "app_judge",
            },
        ]
    }), encoding="utf-8")
    (scanner_dir / "report1.txt").write_text(
        """Scanner export

Text contrast
com.demo:id/title
Low text contrast
The item's text has a contrast ratio is 2.10 with foreground color of #333333 and background color of #444444
""",
        encoding="utf-8",
    )
    (scanner_dir / "report2.txt").write_text(
        """Scanner export

Touch target
[1,2][20,30]
Small target
The item's size is 32dp x 32dp
""",
        encoding="utf-8",
    )

    class FakeComparisonAnalyzer:
        gpt_available = True

        def __init__(self, *args, **kwargs):
            self.gpt_vision_model = None
            self.gpt_text_model = None

        def _encode_image(self, path):
            return "encoded-image"

        def _call_gpt_vision(self, prompt, images, temperature=0.15):
            if "Agreed issues" in prompt:
                return {"audit_results": [{"issue_id": 1, "confirmed": True, "reason": "same element"}]}
            if "For EACH screen" in prompt:
                return {"assessments": [{"screen": 2, "assessment": "Scanner-only issue appears plausible."}]}
            return {"issues": [{
                "issue_id": 1,
                "verdict": "false_positive",
                "correct_tool": "scanner",
                "severity_assessment": "WARNING",
                "justification": "Synthetic evidence favours Scanner.",
                "research_note": "test",
            }]}

        def _call_gpt_text(self, prompt, temperature=0.15):
            if "Statistics:" in prompt:
                return json.dumps({
                    "group_summary": "One judgeable disagreement.",
                    "pattern": "measurement difference",
                    "attribution": "mixed",
                    "evidence_summary": "synthetic",
                    "reconciled_verdicts": [{
                        "issue_id": 1,
                        "verdict": "measurement_difference",
                        "correct_tool": "both",
                        "severity_assessment": "WARNING",
                        "justification": "Different sampling.",
                    }],
                })
            return json.dumps({
                "executive_summary": "Synthetic scanner comparison summary.",
                "key_findings": ["one shared issue"],
                "tool_strengths": {"scanner": ["native"], "app_judge": ["coverage"]},
                "tool_weaknesses": {"scanner": [], "app_judge": []},
                "per_check_recommendation": {"TextContrastCheck": "inspect"},
            })

        def _parse_json_response(self, text):
            return json.loads(text)

    monkeypatch.setattr("app_judge.models.scanner_comparison.LLMAnalyzer", FakeComparisonAnalyzer)
    result = run_scanner_comparison(
        str(quality_path),
        str(scanner_dir),
        str(exploration),
        run_dir=str(run_dir),
        judge_model="gpt-test-judge",
    )

    assert result["model_used"] == "gpt-test-judge"
    assert result["summary"]["true_positives"] >= 1
    assert result["executive_summary"] == "Synthetic scanner comparison summary."
    assert (run_dir / "comparison_results.json").exists()
