import copy
import json
import sys
import types
from pathlib import Path

import networkx as nx
import numpy as np
import pytest
from PIL import Image

from app_judge.evaluation.rq1_correlation import (
    _fisher_ci,
    compute_correlations,
    compute_per_category,
)
from app_judge.evaluation.rq2_accessibility import (
    analyze_accessibility_accuracy,
    compare_models,
)
from app_judge.evaluation.rq3_consistency import (
    _compare_icc,
    _interpret_icc,
    analyze_consistency,
    compare_model_consistency,
    compute_icc,
    run_consistency_protocol,
)
from app_judge.models import app_analysis
from app_judge.models.metrics import accessibility, config, content_quality
from app_judge.models.metrics import navigation_clarity, visual_design
from app_judge.models.metrics.cognitive_load import CognitiveLoadMetric
from app_judge.models.metrics.readability import ReadabilityMetric
from app_judge.models.navigation import (
    analyze_navigation_paths,
    build_navigation_graph,
    extract_navigation_graph,
)
from app_judge.models.screen_classifier import ScreenClassifier


def _write_image(path: Path, color=(255, 255, 255)):
    Image.new("RGB", (80, 80), color).save(path)
    return path


def _xml(*nodes: str) -> str:
    return "<?xml version='1.0' encoding='UTF-8'?><hierarchy>" + "".join(nodes) + "</hierarchy>"


def test_metric_modules_score_accessibility_content_visual_and_navigation(monkeypatch, tmp_path):
    xml_path = tmp_path / "screen.xml"
    xml_path.write_text(
        _xml(
            '<node class="android.widget.Button" text="Save" clickable="true" bounds="[0,0][80,80]" />',
            '<node class="android.widget.Button" text="" content-desc="" clickable="true" bounds="[0,90][80,170]" />',
            '<node class="android.widget.TextView" text="Clear onboarding copy" />',
        ),
        encoding="utf-8",
    )
    screenshot = {"path": str(_write_image(tmp_path / "screen.png")), "xml_path": str(xml_path)}

    monkeypatch.setattr(accessibility, "extract_text_colors", lambda path: [
        {"element_id": "title", "contrast_result": {"ratio": 8.0, "wcag_aaa_normal": True, "wcag_aa_normal": True}},
        {"element_id": "subtitle", "contrast_result": {"ratio": 2.6, "wcag_aaa_normal": False, "wcag_aa_normal": False}},
    ])
    acc_result = accessibility.analyze_accessibility(
        [screenshot],
        atf_results={"issues": [{"check_class": "TouchTargetSizeCheck", "severity": "ERROR", "message": "small"}]},
        llm_result={"score": 7, "issues": [{"type": "semantic"}]},
    )
    assert acc_result["issue_count"] == 3
    assert acc_result["wcag_analysis"]["fail_count"] == 1
    assert accessibility._process_atf_results({}, {}) is None
    assert accessibility._get_band(95, {"quality_bands": {"excellent": 90}}) == "Excellent"

    content = content_quality.analyze_content_quality(
        [screenshot],
        llm_result={"score": 8, "observations": ["clear"], "issues": [{"type": "copy"}]},
    )
    assert content["text_analysis"]["label_count"] == 2
    assert content["llm_score"] == 8
    assert "No text content" in content_quality._analyze_text_from_xml([{"xml_path": str(tmp_path / "missing.xml")}], {})["detail"]

    palette_a = [
        {"hex": "#111111", "rgb": [17, 17, 17], "percentage": 60},
        {"hex": "#eeeeee", "rgb": [238, 238, 238], "percentage": 40},
    ]
    palette_b = [
        {"hex": "#111111", "rgb": [17, 17, 17], "percentage": 55},
        {"hex": "#ff0000", "rgb": [255, 0, 0], "percentage": 45},
    ]
    calls = []

    def fake_colours(path, n_colors=5):
        calls.append(path)
        return palette_a if len(calls) % 2 else palette_b

    monkeypatch.setattr(visual_design, "extract_dominant_colors", fake_colours)
    visual = visual_design.analyze_visual_design(
        [{"path": "a.png"}, {"path": "b.png"}],
        llm_result={"score": 6},
    )
    assert visual["color_consistency"]["pairs_compared"] == 1
    assert visual["color_diversity"]["unique_colors"] >= 2
    assert visual_design._palette_sim(palette_a, []) == 0.0

    graph = nx.DiGraph()
    graph.add_edges_from([("home", "list"), ("list", "detail"), ("detail", "home"), ("list", "settings")])
    nav = navigation_clarity.analyze_navigation_clarity(graph, llm_result={"score": 9})
    assert nav["structure"]["nodes"] == 4
    assert nav["dead_ends"]["count"] == 1
    assert navigation_clarity.analyze_navigation_clarity(nx.DiGraph())["score"] == 0


def test_metric_modules_additional_edge_bands_and_error_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(accessibility, "get_config", lambda: {
        "accessibility": {"wcag_weight": 0.0, "atf_weight": 0.0, "llm_weight": 0.0}
    })
    monkeypatch.setattr(accessibility, "extract_text_colors", lambda path: [])
    zero_weight = accessibility.analyze_accessibility([{"path": "screen.png"}], atf_results=None, llm_result=None)
    assert zero_weight["wcag_analysis"]["detail"] == "No contrast data available"
    assert zero_weight["score"] == 0
    invalid_llm = accessibility.analyze_accessibility(
        [{"path": "screen.png"}],
        atf_results={"issues": []},
        llm_result={"score": "bad", "issues": []},
    )
    assert invalid_llm["llm_score"] == "bad"
    assert accessibility._get_band(75, {"quality_bands": {"excellent": 90, "good": 70}}) == "Good"
    assert accessibility._get_band(55, {"quality_bands": {"fair": 50}}) == "Fair"
    assert accessibility._get_band(10, {"quality_bands": {}}) == "Poor"

    assert content_quality.analyze_content_quality([], llm_result={"score": "bad"})["score"] == 50
    bad_xml = tmp_path / "bad.xml"
    bad_xml.write_text("<hierarchy><node", encoding="utf-8")
    assert content_quality._analyze_text_from_xml([{"xml_path": str(bad_xml)}], {})["score"] == 50
    assert content_quality._get_band(90, {"quality_bands": {"excellent": 85}}) == "Excellent"
    assert content_quality._get_band(72, {"quality_bands": {"good": 70}}) == "Good"
    assert content_quality._get_band(56, {"quality_bands": {"fair": 55}}) == "Fair"
    assert content_quality._get_band(20, {"quality_bands": {}}) == "Poor"

    palettes = [
        [{"hex": f"#{i:02x}{i:02x}{i:02x}", "rgb": [i, i, i], "percentage": 10} for i in range(10, 70, 10)],
        [{"hex": f"#{i:02x}0000", "rgb": [i, 0, 0], "percentage": 10} for i in range(70, 170, 10)],
    ]
    calls = []

    def varied_colours(path, n_colors=5):
        calls.append((path, n_colors))
        return palettes[len(calls) % 2]

    monkeypatch.setattr(visual_design, "extract_dominant_colors", varied_colours)
    assert visual_design.analyze_visual_design([], llm_result={"score": "bad"})["llm_score"] == "bad"
    visual = visual_design.analyze_visual_design([{"path": "a"}, {"path": "b"}], llm_result=None)
    assert visual["color_diversity"]["unique_colors"] > 8
    assert visual_design._get_band(86, {"quality_bands": {"excellent": 85}}) == "Excellent"
    assert visual_design._get_band(72, {"quality_bands": {"good": 70}}) == "Good"
    assert visual_design._get_band(56, {"quality_bands": {"fair": 55}}) == "Fair"
    assert visual_design._get_band(20, {"quality_bands": {}}) == "Poor"

    monkeypatch.setattr(visual_design, "extract_dominant_colors", lambda *args, **kwargs: None)
    assert visual_design._analyze_color_consistency([{"path": "one"}], {})["score"] == 50
    assert visual_design._analyze_color_harmony([{"path": "one"}])["score"] == 50

    single = nx.DiGraph()
    single.add_node("only")
    assert navigation_clarity._analyze_structure(single, {})["score"] == 30
    assert navigation_clarity._analyze_connectivity(single)["score"] == 50

    dense = nx.DiGraph()
    dense.add_edges_from([("a", "b"), ("b", "c"), ("c", "a"), ("a", "c"), ("b", "a"), ("c", "b")])
    assert navigation_clarity._analyze_structure(dense, {})["score"] == 90
    assert navigation_clarity._analyze_connectivity(dense)["strongly_connected"] is True

    medium = nx.DiGraph()
    medium.add_edges_from([("a", "b"), ("b", "c"), ("c", "d"), ("d", "a"), ("a", "c"), ("b", "d")])
    assert navigation_clarity._analyze_structure(medium, {})["score"] == 75

    sparse = nx.DiGraph()
    sparse.add_nodes_from(["a", "b", "c"])
    sparse.add_edge("a", "b")
    assert navigation_clarity._analyze_structure(sparse, {})["score"] == 40
    assert navigation_clarity.analyze_navigation_clarity(sparse, llm_result={"score": "bad"})["llm_score"] == "bad"
    cyclic = nx.DiGraph()
    cyclic.add_edges_from([("a", "b"), ("b", "a")])
    assert navigation_clarity._analyze_depth(cyclic, {"depth_perfect_threshold": 0, "depth_penalty_rate": 20})["score"] == 80


def test_legacy_cognitive_and_readability_metrics(monkeypatch, tmp_path):
    xml_content = _xml(
        *[
            f'<node class="android.widget.Button" text="Option {i}" clickable="true" bounds="[0,{i}][60,{i + 40}]" />'
            for i in range(11)
        ],
        '<node class="android.widget.EditText" text="" content-desc="Name" clickable="true" bounds="[0,200][60,240]" />',
        '<node class="android.widget.EditText" text="" clickable="true" bounds="[0,250][60,290]" />',
        '<node class="android.widget.EditText" text="" clickable="true" bounds="[0,300][60,340]" />',
    )
    xml_data = {"s1": {"content": xml_content}}
    utg = {
        "nodes": [
            {"id": "home", "activity": "com.demo.MainActivity"},
            {"id": "form", "activity": "com.demo.FormActivity"},
            {"id": "outside", "is_outside_app": True},
        ],
            "edges": [{"from": "home", "to": "form"}, {"from": "form", "to": "outside"}],
        }
    monkeypatch.setattr("app_judge.models.metrics.cognitive_load.get_config", lambda: {
        "cognitive": {
            "max_ok_path_depth": 20,
            "choice_complex_threshold": 9,
            "input_burden_threshold": 2,
            "weights": {"depth": 0.4, "choice": 0.3, "input": 0.3},
            "depth_perfect_threshold": 10,
            "depth_zero_threshold": 30,
            "depth_penalty_rate": 5,
        }
    })
    cognitive = CognitiveLoadMetric()
    result = cognitive.analyze([{"path": "screen.png"}], utg, xml_data)
    assert result["details"]["choice_complexity"]["screens_over_threshold"] == 1
    assert result["details"]["input_burden"]["screens_over_threshold"] == 1
    assert cognitive._calculate_choice_score({"screens_over_threshold": 0, "screens_analyzed": 0}) == 100
    assert cognitive._empty_result("missing")["status"] == "error"

    image_path = _write_image(tmp_path / "screen.png")
    monkeypatch.setattr("app_judge.models.metrics.readability.extract_text_colors", lambda path: [
        {"contrast_result": {"ratio": 8.2, "wcag_aaa_normal": True, "wcag_aa_normal": True}},
        {"contrast_result": {"ratio": 3.0, "wcag_aaa_normal": False, "wcag_aa_normal": False}},
    ])
    monkeypatch.setattr("app_judge.models.metrics.readability.extract_dominant_colors", lambda path, n_colors=8: [
        {"rgb": [0, 0, 0], "hex": "#000000"},
        {"rgb": [255, 255, 255], "hex": "#ffffff"},
    ])
    monkeypatch.setattr("app_judge.models.metrics.readability.get_config", lambda: {
        "readability": {"quality_bands": {"excellent": 90, "good": 70, "fair": 50, "poor": 0}}
    })
    readability = ReadabilityMetric()
    xml_path = tmp_path / "screen.xml"
    xml_path.write_text(xml_content, encoding="utf-8")
    read = readability.analyze([{"path": str(image_path), "state_str": "s1"}], {"s1": {"content": xml_content}})
    assert read["details"]["total_elements_checked"] > 2
    assert readability.analyze([], {})["error"] == "No screenshots available"
    monkeypatch.setattr("app_judge.models.metrics.readability.extract_text_colors", lambda path: [])
    monkeypatch.setattr("app_judge.models.metrics.readability.extract_dominant_colors", lambda path, n_colors=8: [])
    assert readability.analyze([{"path": str(image_path), "state_str": "missing"}], {})["error"] == "Could not extract text/background colors"
    assert readability._analyze_xml_contrast(str(image_path), xml_content) == []
    assert readability._analyze_xml_contrast(str(image_path), "<hierarchy><node") == []
    assert readability._analyze_screen_contrast([])["total_checks"] == 0
    assert "Excellent" in readability._generate_description(95, 95)
    assert "Good readability" in readability._generate_description(75, 95)
    assert "Acceptable readability" in readability._generate_description(45, 95)
    assert readability._empty_result("missing")["error"] == "missing"


def test_cognitive_metric_additional_warning_fail_and_parse_paths(monkeypatch):
    monkeypatch.setattr("app_judge.models.metrics.cognitive_load.get_config", lambda: {
        "cognitive": {
            "max_ok_path_depth": 1,
            "choice_complex_threshold": 1,
            "input_burden_threshold": 1,
            "weights": {"depth": 0.4, "choice": 0.3, "input": 0.3},
            "depth_perfect_threshold": 0,
            "depth_zero_threshold": 3,
            "depth_penalty_rate": 30,
            "max_search_depth": 50,
        }
    })
    metric = CognitiveLoadMetric()
    assert metric.analyze([], {}, {})["status"] == "error"
    xml_data = {
        "bad": {"content": "<hierarchy><node"},
        "inputs": {"content": _xml(
            '<node class="android.widget.EditText" />',
            '<node class="android.widget.TextInputEditText" />',
            '<node class="android.widget.Button" clickable="true" resource-id="android:id/system" />',
            '<node class="android.widget.ImageButton" focusable="true" />',
        )},
    }
    utg = {
        "nodes": [
            {"id": "a", "activity": "com.demo.OtherActivity"},
            {"id": "b", "activity": "com.demo.NextActivity"},
            {"id": "c", "activity": "com.demo.EndActivity"},
        ],
        "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}],
    }
    result = metric.analyze([{"path": "screen.png"}], utg, xml_data)
    assert result["status"] in {"warning", "fail"}
    assert result["recommendations"]
    assert metric._analyze_navigation_depth({})["max_depth"] == 0
    assert metric._calculate_depth_score({"max_depth": 3}) == 0
    assert metric._calculate_input_score({"screens_over_threshold": 0, "input_distribution": []}) == 100
    assert "Moderate" in metric._generate_description(60, False)
    assert "Poor" in metric._generate_description(10, False)


def test_configuration_screen_classifier_app_analysis_and_navigation(monkeypatch, tmp_path):
    original_config = copy.deepcopy(config.METRICS_CONFIG)
    try:
        assert config.get_category_weights("unknown") == config.CATEGORY_WEIGHTS["default"]
        config.update_config({"quality_score": {"quality_bands": {"excellent": 88}}})
        assert config.get_config()["quality_score"]["quality_bands"]["excellent"] == 88
    finally:
        config.METRICS_CONFIG.clear()
        config.METRICS_CONFIG.update(original_config)

    login_xml = tmp_path / "login.xml"
    login_xml.write_text(
        _xml(
            '<node class="android.widget.EditText" text="Email" />',
            '<node class="android.widget.EditText" text="Password" />',
            '<node class="android.widget.Button" text="Sign in" clickable="true" />',
        ),
        encoding="utf-8",
    )
    home_xml = tmp_path / "home.xml"
    home_xml.write_text(
        _xml(
            '<node class="com.google.android.material.bottomnavigation.BottomNavigationView" clickable="true" />',
            '<node class="android.widget.Button" text="Home" clickable="true" />',
            '<node class="android.widget.Button" text="Feed" clickable="true" />',
            '<node class="android.widget.Button" text="Settings" clickable="true" />',
            '<node class="android.widget.Button" text="Profile" clickable="true" />',
        ),
        encoding="utf-8",
    )

    class FakeLLM:
        is_available = True

        def classify_screen(self, screenshot_path, xml_path, model):
            return {"screen_type": "home", "screen_label": "LLM Home", "confidence": 150}

    llm_classifier = ScreenClassifier(FakeLLM())
    llm_result = llm_classifier.classify_screen("llm-home", "screen.png", str(home_xml))
    assert llm_result["confidence"] == 100

    classifier = ScreenClassifier()
    classifier.add_initial_state("home")
    classifier.add_initial_state("login")
    assert classifier.classify_screen("login", "screen.png", str(login_xml))["screen_type"] == "login"
    assert classifier.classify_screen("home", "screen.png", str(home_xml))["has_navigation"] is True
    classifier.finalize_homepage()
    assert classifier.get_homepage() == "home"
    assert classifier.get_screens_by_type("login") == ["login"]
    out = tmp_path / "classifications.json"
    classifier.save_classifications(str(out))
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["home"]["is_homepage"] is True

    states = tmp_path / "states"
    states.mkdir()
    _write_image(states / "screen_a.png", (10, 20, 30))
    _write_image(states / "screen_b.png", (30, 20, 10))
    utg_data = {
        "app_package": "com.demo",
        "nodes": [
            {"activity": "com.demo.MainActivity", "image": "states/screen_a.png", "state_str": "a", "structure_str": "A"},
            {"activity": "com.demo.DetailActivity", "image": "states/screen_b.png", "state_str": "b", "structure_str": "B"},
            {"activity": "com.android.systemui.StatusBar", "image": "states/screen_b.png", "state_str": "sys", "structure_str": "SYS"},
        ],
        "edges": [
            {"from": "a", "to": "b", "events": [{"event_type": "touch", "event_id": 1, "event_str": "TouchEvent(view=class=android.widget.Button;text=Open;)"}]},
            {"from": "b", "to": "a", "events": {"back": {"id": 2, "event": {"event_type": "key", "view": {"class": "android.widget.Button", "text": "Back"}}}}},
        ],
    }
    (tmp_path / "utg.js").write_text("var utg = " + json.dumps(utg_data) + ";", encoding="utf-8")
    screenshots, parsed = app_analysis.parse_utg_file(str(tmp_path))
    assert len(screenshots) == 2
    monkeypatch.setattr(app_analysis, "extract_dominant_colors", lambda path, n_colors=5: [{"hex": "#000000", "rgb": [0, 0, 0]}])
    assert app_analysis.analyze_screenshot(screenshots[0])["colors"][0]["hex"] == "#000000"
    assert app_analysis.calculate_app_scores([{"colors": [{"hex": "#111"}, {"hex": "#222"}]}])["color_count"] == 2

    nav = extract_navigation_graph(str(tmp_path), debug_dir=str(tmp_path / "debug"))
    assert len(nav["nodes"]) == 2
    graph = build_navigation_graph(nav)
    assert graph.number_of_edges() == 2
    nav_paths = analyze_navigation_paths(graph, classifier)
    assert nav_paths["num_screens"] == 2


def test_evaluation_helpers_and_rq3_protocol_without_api_calls(monkeypatch, tmp_path):
    corr = compute_correlations([1, 2, 3, 4], [1.2, 1.9, 3.1, 4.2])
    assert corr["pearson"]["r"] > 0.9
    assert compute_correlations([1, 2], [1, 2])["error"]
    assert _fisher_ci(1.0, 4) == (1.0, 1.0)
    per_cat = compute_per_category([
        {"category": "a", "llm_score": 1, "reference_score": 1, "package_name": "p1"},
        {"category": "a", "llm_score": 2, "reference_score": 2, "package_name": "p2"},
        {"category": "a", "llm_score": 3, "reference_score": 3, "package_name": "p3"},
        {"category": "b", "llm_score": 4, "reference_score": 4, "package_name": "p4"},
    ])
    assert per_cat["b"]["error"].startswith("Insufficient")

    rq2 = analyze_accessibility_accuracy([
        {
            "true_positives": 2,
            "false_positives": 1,
            "false_negatives": 1,
            "precision": 0.67,
            "recall": 0.67,
            "f1_score": 0.67,
            "total_llm_issues": 3,
            "total_atf_issues": 3,
            "per_category": {"Contrast": {"true_positives": 2, "false_positives": 1, "false_negatives": 1}},
        }
    ])
    assert rq2["aggregate"]["total_true_positives"] == 2
    assert compare_models([{"true_positives": 2}], [{"true_positives": 1, "false_positives": 1}])["comparison"]["better_model"] == "gpt"

    ratings = np.array([[80, 82, 81], [60, 61, 62], [90, 91, 92]], dtype=float)
    icc = compute_icc(ratings)
    assert icc["n_subjects"] == 3
    assert _interpret_icc(0.91) == "Excellent"
    assert _compare_icc(0.5, 0.6) == "gemini"
    repeated = {
        "app.a": [
            {"quality_score": 80, "metrics": {"visual_design": {"score": 80}}},
            {"quality_score": 82, "metrics": {"visual_design": {"score": 82}}},
            {"quality_score": 81, "metrics": {"visual_design": {"score": 81}}},
        ],
        "app.b": [
            {"quality_score": 60, "metrics": {"visual_design": {"score": 60}}},
            {"quality_score": 63, "metrics": {"visual_design": {"score": 63}}},
            {"quality_score": 61, "metrics": {"visual_design": {"score": 61}}},
        ],
        "app.c": [
            {"quality_score": 74, "metrics": {"visual_design": {"score": 74}}},
            {"quality_score": 73, "metrics": {"visual_design": {"score": 73}}},
            {"quality_score": 76, "metrics": {"visual_design": {"score": 76}}},
        ],
    }
    consistency = analyze_consistency(repeated, dimensions=["visual_design", "content_quality"])
    assert consistency["per_dimension"]["visual_design"]["n_subjects"] == 3
    assert compare_model_consistency(repeated, repeated)["comparison"]["more_consistent"] == "tied"

    class FakeProtocolAnalyzer:
        is_available = True

        def __init__(self, *args, **kwargs):
            self._scores = iter([70, 71, 69, 80, 82, 79, 60, 63, 62])

        def analyze_all_dimensions(self, **kwargs):
            score = next(self._scores)
            return {
                "overall_score": score,
                "dimensions": {
                    "visual_design": {"score": score / 10},
                    "accessibility": {"score": (score + 5) / 10},
                },
            }

    fake_llm_module = types.ModuleType("app_judge.utils.llm_analyzer")
    fake_llm_module.LLMAnalyzer = FakeProtocolAnalyzer
    monkeypatch.setitem(sys.modules, "app_judge.utils.llm_analyzer", fake_llm_module)
    app_a = tmp_path / "app_a"
    app_b = tmp_path / "app_b"
    app_c = tmp_path / "app_c"
    app_a.mkdir()
    app_b.mkdir()
    app_c.mkdir()
    for app_dir in (app_a, app_b, app_c):
        states = app_dir / "states"
        states.mkdir()
        _write_image(states / "screen.png")
        payload = {
            "app_package": app_dir.name,
            "nodes": [{
                "activity": f"{app_dir.name}.MainActivity",
                "image": "states/screen.png",
                "state_str": "state_1",
                "structure_str": "struct_1",
            }],
            "edges": [],
        }
        (app_dir / "utg.js").write_text("var utg = " + json.dumps(payload) + ";", encoding="utf-8")
    protocol = run_consistency_protocol([str(app_a), str(app_b), str(app_c)], n_repeats=3, results_output_dir=str(tmp_path / "out"))
    assert protocol["protocol"]["n_apps"] == 3
    assert (tmp_path / "out" / "rq3_consistency_results.json").exists()
