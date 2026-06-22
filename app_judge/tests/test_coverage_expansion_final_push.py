import builtins
import json
import sys
import time
import types
from pathlib import Path
from types import SimpleNamespace

import networkx as nx
import pytest
from PIL import Image

from app_judge.controllers import batch_controller, main_controller
from app_judge.evaluation import rq3_consistency
from app_judge.evaluation.rq3_consistency import (
    analyze_consistency,
    compare_model_consistency,
    run_consistency_protocol,
)
from app_judge.models import navigation, scanner_comparison
from app_judge.models.navigation import (
    analyze_navigation_paths,
    build_navigation_graph,
    extract_navigation_graph,
)
from app_judge.models.screen_classifier import ScreenClassifier


def _png(path: Path, color=(255, 255, 255)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (48, 48), color).save(path)
    return path


def test_navigation_error_fallback_and_event_shapes(monkeypatch, tmp_path):
    missing = tmp_path / "missing"
    missing.mkdir()
    (missing / "index.html").write_text("<script>var utg = {}</script>", encoding="utf-8")
    real_open = builtins.open

    def raising_index_open(path, *args, **kwargs):
        if str(path).endswith("index.html"):
            raise OSError("cannot read index")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", raising_index_open)
    assert extract_navigation_graph(str(missing)) is None
    monkeypatch.setattr(builtins, "open", real_open)

    no_marker = tmp_path / "no_marker_utg"
    no_marker.mkdir()
    (no_marker / "utg.js").write_text("window.data = {}", encoding="utf-8")
    assert extract_navigation_graph(str(no_marker)) is None

    unreadable = tmp_path / "unreadable_utg"
    unreadable.mkdir()
    (unreadable / "utg.js").write_text("var utg = {}", encoding="utf-8")

    def raising_utg_open(path, *args, **kwargs):
        if str(path).endswith("utg.js"):
            raise OSError("cannot read utg")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", raising_utg_open)
    assert extract_navigation_graph(str(unreadable)) is None
    monkeypatch.setattr(builtins, "open", real_open)

    empty = tmp_path / "empty_nav"
    empty.mkdir()
    (empty / "utg.js").write_text("var utg = " + json.dumps({"nodes": [], "edges": []}), encoding="utf-8")
    assert extract_navigation_graph(str(empty)) == {"nodes": [], "edges": []}

    output = tmp_path / "event_shapes"
    output.mkdir()
    payload = {
        "nodes": [
            {"activity": "com.demo.Home", "package": "com.demo", "image": "states/home.png", "state_str": "a", "structure_str": "A"},
            {"activity": "com.demo.Next", "package": "com.demo", "image": "/abs/app/states/next.png", "state_str": "b", "structure_str": "B"},
            {"activity": "com.demo.Third", "package": "com.demo", "image": "states/third.png", "state_str": "c", "structure_str": "C"},
        ],
        "edges": [
            {"from": "a", "to": "b", "events": [{"event_type": "touch", "event_id": 1, "event_str": "TouchEvent(view=class=android.widget.ImageButton;)"}]},
            {"from": "b", "to": "c", "events": {"raw": {"id": 2, "event": {"event_type": "TouchEvent", "view": {"class": "android.widget.ImageButton"}}}}},
            {"from": "a", "to": "missing", "events": []},
        ],
    }
    (output / "utg.js").write_text("var utg = " + json.dumps(payload) + ";", encoding="utf-8")
    debug_file = tmp_path / "debug_file"
    debug_file.write_text("not a directory", encoding="utf-8")
    nav = extract_navigation_graph(str(output), debug_dir=str(debug_file))
    assert len(nav["nodes"]) == 3
    assert any(edge["action"] == "click: <ImageButton>" for edge in nav["edges"])
    assert any(edge["action"] == "TouchEvent: <ImageButton>" for edge in nav["edges"])
    assert nav["nodes"][1]["image"] == "/states/next.png"
    assert analyze_navigation_paths(None) == {}

    graph = nx.DiGraph()
    graph.add_edge("a", "b")
    graph.add_node("isolated")

    class EntryOnlyScreenAnalysis:
        def get_all_classifications(self):
            return {"b": {"screen_type": "content"}}

        def get_homepage(self):
            return None

    paths = analyze_navigation_paths(graph, EntryOnlyScreenAnalysis())
    assert paths["min_steps_to_critical"] == 1
    assert "isolated" in paths["dead_ends"]


def test_screen_classifier_llm_failures_and_heuristic_categories(tmp_path):
    class BadConfidenceLLM:
        is_available = True

        def classify_screen(self, screenshot_path, xml_path, model):
            return {"screen_type": "home", "screen_label": "LLM", "confidence": "not-number"}

    result = ScreenClassifier(BadConfidenceLLM()).classify_screen("llm", "screen.png")
    assert result["confidence"] == 50

    class RaisingLLM:
        is_available = True

        def classify_screen(self, screenshot_path, xml_path, model):
            raise RuntimeError("vision failed")

    fallback = ScreenClassifier(RaisingLLM()).classify_screen("fallback", "screen.png")
    assert fallback["screen_type"] == "unknown"

    fixtures = {
        "settings": '<node class="android.widget.TextView" text="Privacy settings" />',
        "list": '<node class="androidx.recyclerview.widget.RecyclerView" />',
        "form": '<node class="android.widget.EditText" text="Name" />',
        "other": '<node class="android.widget.Button" text="Help" clickable="true" />',
    }
    classifier = ScreenClassifier()
    for name, body in fixtures.items():
        xml = tmp_path / f"{name}.xml"
        xml.write_text(f"<hierarchy>{body}</hierarchy>", encoding="utf-8")
        assert classifier.classify_screen(name, "screen.png", str(xml))["screen_type"] in {
            "settings", "content", "form", "other"
        }

    bad_xml = tmp_path / "bad.xml"
    bad_xml.write_text("<hierarchy><node", encoding="utf-8")
    assert classifier.classify_screen("bad", "screen.png", str(bad_xml))["screen_type"] == "unknown"

    nav_classifier = ScreenClassifier()
    nav_classifier.add_initial_state("first")
    nav_classifier.add_initial_state("second")
    nav_classifier.classifications = {
        "first": {"screen_type": "other", "has_navigation": False},
        "second": {"screen_type": "other", "has_navigation": True},
    }
    nav_classifier.finalize_homepage()
    assert nav_classifier.get_homepage() == "second"

    first_classifier = ScreenClassifier()
    first_classifier.add_initial_state("only")
    first_classifier.finalize_homepage()
    assert first_classifier.get_homepage() == "only"


def test_batch_and_main_controller_error_paths(monkeypatch, tmp_path):
    assert batch_controller.run_batch(apps_file=str(tmp_path / "missing.json"))["error"] == "Apps registry not found"

    apps_file = tmp_path / "apps.json"
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    apps_file.write_text(
        json.dumps({
            "apps": [
                {"package_name": "ok", "output_dir": str(app_dir), "category": "tools"},
                {"package_name": "boom", "output_dir": str(app_dir), "category": "tools"},
            ]
        }),
        encoding="utf-8",
    )
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    (results_dir / "batch_progress.json").write_text("{bad", encoding="utf-8")

    def fake_analyze_app(**kwargs):
        if kwargs["output_dir"] == str(app_dir) and fake_analyze_app.calls == 0:
            fake_analyze_app.calls += 1
            report_dir = tmp_path / "report"
            report_dir.mkdir(exist_ok=True)
            (report_dir / "quality_metrics.json").write_text(json.dumps({"overall_score": 77}), encoding="utf-8")
            return str(report_dir / "report.html")
        raise RuntimeError("analysis failed")

    fake_analyze_app.calls = 0
    monkeypatch.setattr("app_judge.controllers.analysis_controller.analyze_app", fake_analyze_app)
    monkeypatch.setattr("app_judge.utils.csv_export.export_quality_scores_csv", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("csv failed")))
    summary = batch_controller.run_batch(apps_file=str(apps_file))
    assert summary["completed"] == 1
    assert summary["failed"] == 1
    assert summary["results"][0]["scores"]["overall_score"] == 77

    real_open = builtins.open

    def raising_progress_open(path, *args, **kwargs):
        if str(path).endswith("progress.json"):
            raise OSError("progress unwritable")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", raising_progress_open)
    batch_controller._save_progress(str(tmp_path / "progress.json"), {"ok": True})
    monkeypatch.setattr(builtins, "open", real_open)

    main_controller.open_report(str(tmp_path / "missing.html"))
    invalid_scanner_app = tmp_path / "cli_app"
    invalid_scanner_app.mkdir()
    (invalid_scanner_app / "utg.js").write_text("var utg = {};", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["app_judge", str(invalid_scanner_app), "--scanner", str(tmp_path / "missing_scanner")])
    with pytest.raises(SystemExit) as exc:
        main_controller.main()
    assert exc.value.code == 1

    empty_parent = tmp_path / "empty_parent"
    empty_parent.mkdir()
    monkeypatch.setattr(sys, "argv", ["app_judge", str(empty_parent), "--rq3"])
    with pytest.raises(SystemExit) as exc:
        main_controller.main()
    assert exc.value.code == 1

    monkeypatch.setattr("app_judge.controllers.analysis_controller.analyze_app", lambda **kwargs: None)
    monkeypatch.setattr(sys, "argv", ["app_judge", str(invalid_scanner_app), "--debug"])
    with pytest.raises(SystemExit) as exc:
        main_controller.main()
    assert exc.value.code == 1


def test_rq3_consistency_protocol_failure_and_partial_paths(monkeypatch, tmp_path):
    insufficient = analyze_consistency({"one": [{"metrics": {"visual_design": {"score": 80}}}]}, dimensions=["visual_design"])
    assert insufficient["per_dimension"]["visual_design"]["error"] == "Insufficient data"
    stronger = {
        "a": [{"quality_score": 90, "metrics": {"visual_design": {"score": 90}}}, {"quality_score": 90, "metrics": {"visual_design": {"score": 90}}}],
        "b": [{"quality_score": 60, "metrics": {"visual_design": {"score": 60}}}, {"quality_score": 60, "metrics": {"visual_design": {"score": 60}}}],
    }
    weaker = {
        "a": [{"quality_score": 90, "metrics": {"visual_design": {"score": 90}}}, {"quality_score": 40, "metrics": {"visual_design": {"score": 40}}}],
        "b": [{"quality_score": 60, "metrics": {"visual_design": {"score": 60}}}, {"quality_score": 95, "metrics": {"visual_design": {"score": 95}}}],
    }
    assert compare_model_consistency(stronger, weaker)["comparison"]["more_consistent"] == "gpt"

    class UnavailableAnalyzer:
        is_available = False

        def __init__(self, *args, **kwargs):
            pass

    fake_module = types.ModuleType("app_judge.utils.llm_analyzer")
    fake_module.LLMAnalyzer = UnavailableAnalyzer
    monkeypatch.setitem(sys.modules, "app_judge.utils.llm_analyzer", fake_module)
    assert run_consistency_protocol([str(tmp_path)], results_output_dir=str(tmp_path / "out_unavailable"))["error"] == "No LLM provider available"

    class PartialAnalyzer:
        is_available = True

        def __init__(self, *args, **kwargs):
            self.calls = 0

        def analyze_all_dimensions(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("one repeat failed")
            return {
                "overall_score": 70 + self.calls,
                "dimensions": {"visual_design": {"score": 7.0}, "accessibility": {"score": None}},
            }

    fake_module.LLMAnalyzer = PartialAnalyzer
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    _png(app_dir / "states" / "screen.png")
    (app_dir / "utg.js").write_text(
        "var utg = " + json.dumps({
            "app_package": "partial.app",
            "nodes": [{"activity": "partial.Main", "image": "states/screen.png", "state_str": "s", "structure_str": "s"}],
            "edges": [],
        }),
        encoding="utf-8",
    )
    bad_app = tmp_path / "bad_app"
    bad_app.mkdir()
    (bad_app / "utg.js").write_text("var utg = bad;", encoding="utf-8")
    no_screens = tmp_path / "no_screens"
    no_screens.mkdir()
    (no_screens / "utg.js").write_text("var utg = " + json.dumps({"nodes": [], "edges": []}), encoding="utf-8")

    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    result = run_consistency_protocol(
        [str(tmp_path / "missing"), str(bad_app), str(no_screens), str(app_dir)],
        n_repeats=2,
        results_output_dir=str(tmp_path / "out_partial"),
    )
    assert result["protocol"]["n_apps"] == 1
    assert result["consistency_analysis"]["error"].startswith("Need >= 2 apps")
    assert (tmp_path / "out_partial" / "rq3_consistency_results.json").exists()

    real_open = builtins.open

    def raising_result_open(path, *args, **kwargs):
        if str(path).endswith("rq3_consistency_results.json"):
            raise OSError("cannot save")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", raising_result_open)
    result = run_consistency_protocol([str(app_dir)], n_repeats=2, results_output_dir=str(tmp_path / "out_fail_save"))
    assert result["protocol"]["n_apps"] == 1
    monkeypatch.setattr(builtins, "open", real_open)


def test_scanner_comparison_text_and_vision_fallback_paths(monkeypatch, tmp_path):
    scanner_dir = tmp_path / "scanner"
    scanner_dir.mkdir()
    _png(scanner_dir / "screen1.png")
    report = scanner_dir / "report1.txt"
    report.write_text(
        "Header\n\n"
        "Mystery check\nignored\nignored\n\n"
        "Touch target\ncom.demo:id/button\nTouch target size is 43dp x 48dp\nMore detail\n\n"
        "Text contrast\n[0,0][10,10]\nText contrast ratio is 2.0 foreground color of #111111 background color of #222222 content description, \"Title\"\n",
        encoding="utf-8",
    )
    issues = scanner_comparison.parse_scanner_report(str(report), 1)
    assert {i["check_class"] for i in issues} == {"TouchTargetSizeCheck", "TextContrastCheck"}
    assert any(i["bounds"] for i in issues)
    all_issues, dedup = scanner_comparison.parse_all_scanner_reports(str(scanner_dir))
    assert dedup["unique_files"] == 1
    assert all_issues

    class TextOnlyAnalyzer:
        def __init__(self):
            self.text_prompts = []

        def _encode_image(self, path):
            return None

        def _call_gpt_text(self, prompt, **kwargs):
            self.text_prompts.append(prompt)
            if "Statistics:" in prompt:
                return json.dumps({
                    "reconciled_verdicts": [{
                        "issue_id": 1,
                        "verdict": "false_positive",
                        "justification": "reconciled text-only verdict",
                    }],
                    "group_summary": "One unsupported AJ-only finding.",
                })
            return json.dumps({
                "issues": [{"issue_id": 1, "verdict": "false_positive", "justification": "text-only"}],
                "audit_results": [{"issue_id": 1, "confirmed": True}],
                "executive_summary": "Summary",
            })

        def _call_gpt_vision(self, prompt, images, **kwargs):
            return {}

        def _parse_json_response(self, text):
            return json.loads(text)

    analyzer = TextOnlyAnalyzer()
    match_result = {
        "comparison": {
            "false_positive_issues": [{
                "check_class": "TextContrastCheck", "severity": "WARNING", "element": "Title",
                "screen_index": 1, "source": "app_judge", "message": "AJ only",
            }],
            "false_negative_issues": [],
            "matched_pairs": [{
                "llm_issue": {"check_class": "TextContrastCheck", "screen_index": 1, "source": "app_judge", "element": "Title"},
                "atf_issue": {"check_class": "TextContrastCheck", "screen_index": 1, "source": "scanner", "element": "Title"},
                "match_score": 0.9,
            }],
            "true_positives": 1,
            "false_positives": 1,
            "false_negatives": 0,
            "precision": 0.5,
            "recall": 1.0,
            "f1_score": 0.667,
        },
        "aj_unshared": [],
        "scanner_unshared": [],
        "aj_pruned_shared": [],
        "aj_pruned_unshared": [],
        "pruned_scanner_matched": [],
        "_aj_shared": [],
        "_remapped_scanner": [],
    }
    screen_info = {"screen_map": {1: 1}, "aj_screenshot_map": {1: str(tmp_path / "missing.png")}, "aj_only_screens": set(), "scanner_only_screens": set()}
    per_check = scanner_comparison.judge_discrepancies_grouped(match_result, screen_info, str(scanner_dir), analyzer)
    assert per_check["TextContrastCheck"]["verdicts"][0]["verdict"] == "false_positive"

    audit = scanner_comparison.audit_agreed_issues(match_result, screen_info, str(scanner_dir), analyzer)
    assert audit["confirmed_correct"] == 1
    assert scanner_comparison.audit_agreed_issues({"comparison": {"matched_pairs": []}}, screen_info, str(scanner_dir), analyzer)["sampled"] == 0
    summary = scanner_comparison.generate_executive_summary(per_check, audit, {"scanner_only_screens": [], "aj_only_screens": []}, {"precision": 1}, analyzer)
    assert summary["executive_summary"] == "Summary"

    class VisionAnalyzer(TextOnlyAnalyzer):
        def _encode_image(self, path):
            return "encoded"

        def _call_gpt_vision(self, prompt, images, **kwargs):
            return {"assessments": [{"screen": 1, "assessment": "Looks plausible"}]}

    _png(tmp_path / "aj_screen.png")
    unshared = scanner_comparison.assess_unshared_screens(
        {
            "scanner_unshared": [{
                "check_class": "TouchTargetSizeCheck", "severity": "WARNING", "element": "Button",
                "screen_index": 1, "source": "scanner", "message": "Small",
            }],
            "aj_unshared": [{
                "check_class": "TextContrastCheck", "severity": "ERROR", "element": "Title",
                "screen_index": 2, "source": "app_judge", "message": "Low contrast",
            }],
        },
        {"aj_screenshot_map": {2: str(tmp_path / "aj_screen.png")}},
        str(scanner_dir),
        VisionAnalyzer(),
    )
    assert unshared["scanner_only_screens"][0]["llm_assessment"] == "Looks plausible"
    assert unshared["aj_only_screens"][0]["llm_assessment"] == ""

    assert scanner_comparison.run_scanner_comparison("missing.json", str(scanner_dir), str(tmp_path), judge_model="WRITE_MODEL_HERE")["error"] == "JUDGE_MODEL not configured"

    class UnavailableLLM:
        gpt_available = False

        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr(scanner_comparison, "LLMAnalyzer", UnavailableLLM)
    assert scanner_comparison.run_scanner_comparison("missing.json", str(scanner_dir), str(tmp_path))["error"] == "OpenAI not available"


def test_scanner_comparison_screen_map_and_contrast_verification(monkeypatch, tmp_path):
    exploration = tmp_path / "exploration"
    states = exploration / "states"
    elements = exploration / "elements"
    states.mkdir(parents=True)
    elements.mkdir()
    screen = _png(states / "screen.png")
    xml = elements / "state.xml"
    xml.write_text(
        "<hierarchy><node resource-id='com.demo:id/title' bounds='[0,0][20,20]' /></hierarchy>",
        encoding="utf-8",
    )
    (exploration / "utg.js").write_text(
        "var utg = " + json.dumps({
            "nodes": [{"id": "state", "image": "states/screen.png", "activity": "demo", "state_str": "state", "structure_str": "state"}],
            "edges": [],
        }),
        encoding="utf-8",
    )
    scanner_dir = tmp_path / "scanner_map"
    scanner_dir.mkdir()
    _png(scanner_dir / "screen1.png")
    monkeypatch.setattr("app_judge.models.app_analysis.parse_utg_file", lambda output_dir: (_ for _ in ()).throw(RuntimeError("parse fail")))
    info = scanner_comparison.build_screen_map(
        [{"check_class": "TextContrastCheck", "element_id": "title", "screen_index": 1}],
        [{"check_class": "TextContrastCheck", "element_id": "com.demo:id/title", "screen_index": 1}],
        str(exploration),
        str(scanner_dir),
    )
    assert info["screen_map"] == {1: 1}
    monkeypatch.setattr(scanner_comparison, "_try_image_similarity", lambda *args, **kwargs: {1: 1})
    info = scanner_comparison.build_screen_map(
        [{"check_class": "TextContrastCheck", "element_id": "", "screen_index": 1}],
        [{"check_class": "TextContrastCheck", "element_id": "", "screen_index": 1}],
        str(exploration),
        str(scanner_dir),
    )
    assert info["screen_map"] == {1: 1}

    monkeypatch.setattr("app_judge.models.color_analysis.extract_element_contrast", lambda screenshot, xml_path: [
        {"element_id": "title", "bounds": "[0,0][20,20]", "contrast_ratio": 7.2}
    ])
    assert scanner_comparison._verify_element_contrast(1, "title", "", {}, str(exploration)) == 7.2
    assert scanner_comparison._verify_element_contrast(1, "missing", "[0,0][20,20]", {}, str(exploration)) is None
