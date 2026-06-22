import json
import builtins
import os
import sys
import types
from datetime import datetime
from pathlib import Path

import networkx as nx
import pytest
from PIL import Image

from app_judge.controllers import analysis_controller, batch_controller, main_controller
from app_judge.utils import playstore_scraper


def _png(path: Path):
    Image.new("RGB", (60, 60), (200, 210, 220)).save(path)
    return path


def _write_exploration(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    states = root / "states"
    elements = root / "elements"
    states.mkdir()
    elements.mkdir()
    _png(states / "screen_a.png")
    (elements / "state_a.xml").write_text(
        """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy>
  <node package="com.demo" class="android.widget.Button" text="Home" clickable="true" bounds="[0,0][60,60]" />
</hierarchy>
""",
        encoding="utf-8",
    )
    payload = {
        "app_package": "com.demo.app",
        "app_name": "Demo App",
        "time_spent": 120,
        "num_nodes": 1,
        "num_effective_events": 4,
        "nodes": [{
            "activity": "com.demo.MainActivity",
            "image": "states/screen_a.png",
            "state_str": "state_a",
            "structure_str": "state_a",
        }],
        "edges": [],
    }
    (root / "utg.js").write_text("var utg = " + json.dumps(payload) + ";", encoding="utf-8")
    return root


def test_analysis_controller_no_llm_pipeline_uses_temp_run_dir(monkeypatch, tmp_path):
    exploration = _write_exploration(tmp_path / "exploration")
    run_dir = tmp_path / "analysis_runs" / "demo_app"
    bank_dir = tmp_path / "data_bank"

    monkeypatch.setattr(analysis_controller, "derive_app_name", lambda output_dir: "demo_app")
    monkeypatch.setattr(analysis_controller, "resolve_repo_rooted", lambda base, rel: str(bank_dir) if rel == analysis_controller.DATA_BANK_DIR else str(tmp_path / rel))
    monkeypatch.setattr(analysis_controller, "allocate_run_dir", lambda *args, **kwargs: ("demo_app", 1, str(run_dir)))
    monkeypatch.setattr(analysis_controller, "analyze_screenshot", lambda screenshot, n_colors, output_dir=None: {
        "path": screenshot["path"],
        "structure_str": screenshot["structure_str"],
        "colors": [{"hex": "#aabbcc", "rgb": [170, 187, 204]}],
    })
    monkeypatch.setattr(analysis_controller, "calculate_app_scores", lambda rows: {"color_count": 1, "screens_analyzed": len(rows)})
    monkeypatch.setattr("app_judge.views.report_generator.generate_html_report", lambda *args, **kwargs: {
        "filename": "app_judge_report.html",
        "html": "<html>demo</html>",
        "resources": {"css": {"style.css": "body{}"}, "files": {"missing.js": str(tmp_path / "missing.js")}},
    })
    written_records = []
    monkeypatch.setattr(analysis_controller, "write_run", lambda record, base_dir=None: written_records.append(record) or str(Path(base_dir) / "record.json"))

    report = analysis_controller.analyze_app(
        str(exploration),
        openai_key=None,
        gemini_key=None,
        generate_report=True,
    )

    assert report.endswith("demo_app_navigation.html")
    assert Path(report).read_text(encoding="utf-8") == "<html>demo</html>"
    assert (run_dir / "css" / "style.css").exists()
    assert written_records[0]["scanner"]["provided"] is False
    assert analysis_controller._package_to_name("com.example.todo_app") == "Todo App"

    with pytest.raises(ValueError):
        analysis_controller.analyze_app(str(tmp_path / "missing"))
    no_utg = tmp_path / "no_utg"
    no_utg.mkdir()
    with pytest.raises(ValueError):
        analysis_controller.analyze_app(str(no_utg))
    with pytest.raises(ValueError):
        analysis_controller.analyze_app(str(exploration), model="both")
    with pytest.raises(ValueError):
        analysis_controller.analyze_app(str(exploration), scanner_dir=str(tmp_path / "missing_scanner"))


def test_analysis_controller_llm_scanner_and_playstore_branches_are_mocked(monkeypatch, tmp_path):
    exploration = _write_exploration(tmp_path / "exploration_llm")
    scanner_dir = tmp_path / "scanner"
    scanner_dir.mkdir()
    run_dir = tmp_path / "analysis_runs" / "demo_app_llm"
    bank_dir = tmp_path / "data_bank_llm"

    monkeypatch.setattr(analysis_controller, "derive_app_name", lambda output_dir: "demo_app_llm")
    monkeypatch.setattr(analysis_controller, "resolve_repo_rooted", lambda base, rel: str(bank_dir) if rel == analysis_controller.DATA_BANK_DIR else str(tmp_path / rel))
    monkeypatch.setattr(analysis_controller, "allocate_run_dir", lambda *args, **kwargs: ("demo_app_llm", 1, str(run_dir)))
    monkeypatch.setattr(analysis_controller, "validate_api_key", lambda key: True)
    monkeypatch.setattr(analysis_controller, "analyze_screenshot", lambda screenshot, n_colors, output_dir=None: {
        "path": screenshot["path"],
        "structure_str": screenshot["structure_str"],
        "colors": [{"hex": "#ddeeff", "rgb": [221, 238, 255]}],
    })
    monkeypatch.setattr(analysis_controller, "calculate_app_scores", lambda rows: {"color_count": 1, "screens_analyzed": len(rows)})

    class FakeClassifierLLM:
        is_available = True
        gpt_available = True

        def __init__(self, *args, **kwargs):
            pass

        def classify_screen(self, screenshot_path, xml_path, model):
            return {
                "screen_type": "home",
                "screen_label": "Home",
                "has_navigation": True,
                "interactive_elements_count": 1,
                "confidence": 95,
            }

    monkeypatch.setattr("app_judge.utils.llm_analyzer.LLMAnalyzer", FakeClassifierLLM)

    class FakeQualityAnalyzer:
        def __init__(self, *args, **kwargs):
            self.run_dir = kwargs["run_dir"]

        def analyze(self, model="gpt"):
            Path(self.run_dir).mkdir(parents=True, exist_ok=True)
            data = {
                "overall_score": 82,
                "quality_band": "Excellent",
                "metrics": {
                    "visual_design": {"score": 80, "raw_response": {"palette_diversity": 7}},
                    "accessibility": {"score": 84},
                    "overall_ux": {"score": 83},
                },
                "scanner_all_issues": [{"check_class": "TextContrastCheck", "llm_verified": True}],
                "llm_weights": {"visual_design": 0.2},
            }
            (Path(self.run_dir) / "quality_metrics.json").write_text(json.dumps(data), encoding="utf-8")
            return data

    monkeypatch.setattr(analysis_controller, "QualityMetricsAnalyzer", FakeQualityAnalyzer)
    monkeypatch.setattr("app_judge.models.scanner_comparison.run_scanner_comparison", lambda **kwargs: {
        "summary": {"precision": 1.0, "recall": 1.0, "f1": 1.0, "true_positives": 1},
        "model_used": "judge-mock",
    })
    monkeypatch.setattr("app_judge.utils.playstore_scraper.scrape_app_metadata", lambda package_name, cache_dir=None: {
        "package_name": package_name,
        "rating": 4.3,
        "review_count": 100,
        "installs": "1K+",
        "category": "Tools",
        "developer": "Dev",
    })
    monkeypatch.setattr("app_judge.utils.playstore_scraper.scrape_reviews", lambda package_name, count=400, cache_dir=None: [
        {"content": "Hard to read but useful app", "score": 3},
    ])
    monkeypatch.setattr("app_judge.utils.playstore_scraper.match_reviews_to_findings", lambda quality_results, reviews_data, llm_analyzer=None, exploration_data=None: {
        "total_reviews_analysed": len(reviews_data),
        "total_verified": 1,
        "corroborated_categories": 1,
    })
    monkeypatch.setattr("app_judge.views.report_generator.generate_html_report", lambda *args, **kwargs: {
        "filename": "app_judge_report.html",
        "html": "<html>llm</html>",
        "resources": {},
    })
    written_records = []
    monkeypatch.setattr(analysis_controller, "write_run", lambda record, base_dir=None: written_records.append(record) or str(Path(base_dir) / "record.json"))

    report = analysis_controller.analyze_app(
        str(exploration),
        openai_key="sk-" + "a" * 40,
        model="gpt",
        scanner_dir=str(scanner_dir),
        generate_report=True,
        sweep_id="sweep1",
    )

    assert report.endswith("app_judge_report.html")
    assert written_records[0]["scanner"]["provided"] is True
    assert written_records[0]["playstore"]["fetched"] is True
    assert json.loads((run_dir / "playstore_results.json").read_text(encoding="utf-8"))["playstore_rating"] == 4.3


def test_analysis_controller_failure_skip_branches_remain_side_effect_safe(monkeypatch, tmp_path):
    invalid = tmp_path / "invalid_exploration"
    invalid.mkdir()
    (invalid / "utg.js").write_text("var utg = {\"nodes\": []};", encoding="utf-8")
    run_dir_invalid = tmp_path / "runs" / "invalid"
    monkeypatch.setattr(analysis_controller, "derive_app_name", lambda output_dir: "invalid")
    monkeypatch.setattr(analysis_controller, "resolve_repo_rooted", lambda base, rel: str(tmp_path / rel))
    monkeypatch.setattr(analysis_controller, "allocate_run_dir", lambda *args, **kwargs: ("invalid", 1, str(run_dir_invalid)))
    monkeypatch.setattr(analysis_controller, "validate_api_key", lambda key: False)
    assert analysis_controller.analyze_app(
        str(invalid),
        openai_key="bad-openai",
        gemini_key="bad-gemini",
        generate_report=True,
    ) is None

    exploration = _write_exploration(tmp_path / "branchy_exploration")
    (exploration / "exploration_metrics.json").write_text("{bad json", encoding="utf-8")
    (exploration / "logcat.txt").write_text(
        "noise\nFATAL EXCEPTION: main synthetic crash\nANR in com.demo.app\n",
        encoding="utf-8",
    )
    scanner_dir = tmp_path / "scanner_branchy"
    scanner_dir.mkdir()
    run_dir = tmp_path / "runs" / "branchy"
    run_dir.mkdir(parents=True)

    monkeypatch.setattr(analysis_controller, "derive_app_name", lambda output_dir: "branchy")
    monkeypatch.setattr(analysis_controller, "allocate_run_dir", lambda *args, **kwargs: ("branchy", 2, str(run_dir)))
    monkeypatch.setattr(analysis_controller, "validate_api_key", lambda key: True)

    import app_judge.utils.llm_analyzer as llm_module

    class RaisingLLM:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("llm unavailable")

    monkeypatch.setattr(llm_module, "LLMAnalyzer", RaisingLLM)

    nav_data = {
        "nodes": [
            {"structure_str": "outside", "state_str": "outside", "image": "states/screen_a.png", "is_outside_app": True},
            {"structure_str": None, "state_str": "missing_fields", "image": None},
            {"structure_str": "missing_image", "state_str": "missing_image", "image": "states/missing.png"},
            {"structure_str": "state_a", "state_str": "state_a", "image": r"states\screen_a.png"},
        ],
        "edges": [],
    }
    graph = nx.DiGraph()
    graph.add_node("state_a")
    monkeypatch.setattr(analysis_controller, "extract_navigation_graph", lambda *args, **kwargs: nav_data)
    monkeypatch.setattr(analysis_controller, "build_navigation_graph", lambda data: graph)
    monkeypatch.setattr(analysis_controller, "analyze_navigation_paths", lambda graph, classifier: {
        "num_screens": 1,
        "num_transitions": 0,
    })

    class RaisingScreenClassifier:
        def __init__(self, llm_analyzer=None):
            self.initial = []

        def add_initial_state(self, state):
            self.initial.append(state)

        def classify_screen(self, *args, **kwargs):
            raise RuntimeError("classification failed")

        def finalize_homepage(self):
            pass

        def save_classifications(self, path):
            raise RuntimeError("cannot save")

        def get_homepage(self):
            return "state_a"

    monkeypatch.setattr(analysis_controller, "ScreenClassifier", RaisingScreenClassifier)

    class RaisingQualityAnalyzer:
        def __init__(self, *args, **kwargs):
            pass

        def analyze(self, model="gpt"):
            raise RuntimeError("quality failed")

    monkeypatch.setattr(analysis_controller, "QualityMetricsAnalyzer", RaisingQualityAnalyzer)
    monkeypatch.setattr(analysis_controller, "analyze_screenshot", lambda screenshot, n_colors, output_dir=None: {
        "path": screenshot["path"],
        "colors": [{"hex": "#ffffff", "rgb": [255, 255, 255]}],
        "screenshot_path": screenshot["path"],
        "screenshot_web": "data:image/png;base64,abc",
    })
    monkeypatch.setattr(analysis_controller, "calculate_app_scores", lambda rows: {"color_count": 1})
    monkeypatch.setattr(playstore_scraper, "scrape_app_metadata", lambda *args, **kwargs: {"package_name": "com.demo.app", "rating": 4.1})
    monkeypatch.setattr(playstore_scraper, "scrape_reviews", lambda *args, **kwargs: [])
    monkeypatch.setattr(playstore_scraper, "match_reviews_to_findings", lambda *args, **kwargs: {"total_verified": 0})

    assert analysis_controller.analyze_app(
        str(exploration),
        openai_key="sk-" + "a" * 40,
        scanner_dir=str(scanner_dir),
        generate_report=False,
    ) is None


def test_analysis_controller_gemini_scanner_playstore_and_default_branches(monkeypatch, tmp_path):
    exploration = _write_exploration(tmp_path / "gemini_branch_exploration")
    (exploration / "exploration_metrics.json").write_text(
        json.dumps({"exploration": {"duration_minutes": 1.0}, "coverage": {"screens_visited": 1}}),
        encoding="utf-8",
    )
    (exploration / "logcat.txt").write_text("FATAL EXCEPTION: main\nANR in com.demo.app\n", encoding="utf-8")
    run_dir = tmp_path / "runs" / "gemini_branch"
    scanner_dir = tmp_path / "scanner_branch"
    scanner_dir.mkdir()

    monkeypatch.setattr(analysis_controller, "derive_app_name", lambda output_dir: "gemini_branch")
    monkeypatch.setattr(analysis_controller, "resolve_repo_rooted", lambda base, rel: str(tmp_path / rel))
    monkeypatch.setattr(analysis_controller, "allocate_run_dir", lambda *args, **kwargs: ("gemini_branch", 3, str(run_dir)))
    monkeypatch.setattr(analysis_controller, "validate_api_key", lambda key: True)

    nav_data = {
        "nodes": [
            {"structure_str": "no_matching_xml", "state_str": "also_missing", "image": "states/screen_a.png"},
            {"structure_str": "missing_image", "state_str": "missing_image", "image": "states/missing.png"},
        ],
        "edges": [],
    }
    graph = nx.DiGraph()
    graph.add_node("no_matching_xml")
    monkeypatch.setattr(analysis_controller, "extract_navigation_graph", lambda *args, **kwargs: nav_data)
    monkeypatch.setattr(analysis_controller, "build_navigation_graph", lambda data: graph)
    monkeypatch.setattr(analysis_controller, "analyze_navigation_paths", lambda graph, classifier: {
        "num_screens": 1,
        "num_transitions": 0,
    })

    real_listdir = analysis_controller.os.listdir

    def selective_listdir(path):
        if str(path).endswith("elements"):
            raise OSError("elements unreadable")
        return real_listdir(path)

    monkeypatch.setattr(analysis_controller.os, "listdir", selective_listdir)

    class UnavailableLLM:
        is_available = False
        gpt_available = False

        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr("app_judge.utils.llm_analyzer.LLMAnalyzer", UnavailableLLM)

    class MinimalClassifier:
        def __init__(self, llm_analyzer=None):
            self.initial = []

        def add_initial_state(self, state):
            self.initial.append(state)

        def classify_screen(self, structure_str, screenshot_path, xml_path, model):
            return {
                "screen_type": "home",
                "screen_label": "Branch Screen",
                "has_navigation": False,
                "interactive_elements_count": 0,
                "confidence": 55,
            }

        def finalize_homepage(self):
            pass

        def save_classifications(self, path):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text("{}", encoding="utf-8")

        def get_homepage(self):
            return "no_matching_xml"

    monkeypatch.setattr(analysis_controller, "ScreenClassifier", MinimalClassifier)

    class NoMetricsQualityAnalyzer:
        def __init__(self, *args, **kwargs):
            self.run_dir = kwargs["run_dir"]

        def analyze(self, model="gpt"):
            Path(self.run_dir).mkdir(parents=True, exist_ok=True)
            data = {"overall_score": 61, "quality_band": "Acceptable", "scanner_all_issues": []}
            (Path(self.run_dir) / "quality_metrics.json").write_text(json.dumps(data), encoding="utf-8")
            return data

    monkeypatch.setattr(analysis_controller, "QualityMetricsAnalyzer", NoMetricsQualityAnalyzer)
    monkeypatch.setattr(analysis_controller, "analyze_screenshot", lambda screenshot, n_colors, output_dir=None: {
        "path": os.path.abspath(screenshot["path"]),
        "screenshot_path": os.path.abspath(screenshot["path"]),
        "screenshot_web": "states/screen_a.png",
        "colors": [],
    })
    monkeypatch.setattr(analysis_controller, "calculate_app_scores", lambda rows: {"color_count": len(rows)})
    monkeypatch.setattr("app_judge.models.scanner_comparison.run_scanner_comparison", lambda **kwargs: {"error": "scanner unavailable"})
    monkeypatch.setattr(playstore_scraper, "scrape_app_metadata", lambda *args, **kwargs: {"package_name": "com.demo.app", "rating": 4.0})
    monkeypatch.setattr(playstore_scraper, "scrape_reviews", lambda *args, **kwargs: [{"content": "The app keeps crashing every time.", "score": 1}])
    monkeypatch.setattr(playstore_scraper, "match_reviews_to_findings", lambda *args, **kwargs: {
        "total_verified": 0,
        "corroborated_categories": 0,
    })

    assert analysis_controller.analyze_app(
        str(exploration),
        openai_key="sk-" + "a" * 40,
        gemini_key="gemini-" + "b" * 30,
        model="gemini",
        scanner_dir=str(scanner_dir),
        generate_report=False,
        gemini_model="gemini-test-model",
    ) is None


def test_analysis_controller_color_and_scanner_failure_branches(monkeypatch, tmp_path):
    exploration = _write_exploration(tmp_path / "no_color_exploration")
    run_dir = tmp_path / "runs" / "no_color"
    scanner_dir = tmp_path / "scanner_failure"
    scanner_dir.mkdir()

    monkeypatch.setattr(analysis_controller, "derive_app_name", lambda output_dir: "no_color")
    monkeypatch.setattr(analysis_controller, "resolve_repo_rooted", lambda base, rel: str(tmp_path / rel))
    monkeypatch.setattr(analysis_controller, "allocate_run_dir", lambda *args, **kwargs: ("no_color", 4, str(run_dir)))
    monkeypatch.setattr(analysis_controller, "validate_api_key", lambda key: True)
    monkeypatch.setattr(analysis_controller, "extract_navigation_graph", lambda *args, **kwargs: None)
    monkeypatch.setattr(analysis_controller, "analyze_screenshot", lambda *args, **kwargs: None)

    class FileWritingQualityAnalyzer:
        def __init__(self, *args, **kwargs):
            self.run_dir = kwargs["run_dir"]

        def analyze(self, model="gpt"):
            Path(self.run_dir).mkdir(parents=True, exist_ok=True)
            data = {"overall_score": 50, "quality_band": "Mixed", "metrics": {}, "scanner_all_issues": []}
            (Path(self.run_dir) / "quality_metrics.json").write_text(json.dumps(data), encoding="utf-8")
            return data

    monkeypatch.setattr(analysis_controller, "QualityMetricsAnalyzer", FileWritingQualityAnalyzer)
    monkeypatch.setattr("app_judge.models.scanner_comparison.run_scanner_comparison", lambda **kwargs: (_ for _ in ()).throw(RuntimeError("scanner boom")))

    assert analysis_controller.analyze_app(
        str(exploration),
        openai_key="sk-" + "a" * 40,
        scanner_dir=str(scanner_dir),
        generate_report=True,
    ) is None


def test_analysis_controller_data_bank_record_helpers(monkeypatch, tmp_path):
    timer = analysis_controller.PhaseTimer()
    timer.start("phase")
    timer.stop("phase")
    primary = analysis_controller.UsageAccumulator("primary")
    scanner = analysis_controller.UsageAccumulator("scanner")
    record = analysis_controller._build_data_bank_record(
        app_name="demo",
        run_id="demo",
        run_number=2,
        app_category="tools",
        model_flag="gpt",
        analysis_start_time=datetime(2026, 1, 1, 12, 0, 0),
        analysis_end_time=datetime(2026, 1, 1, 12, 0, 5),
        phase_timer=timer,
        primary_tracker=primary,
        scanner_tracker=scanner,
        analysis_metrics={"models": {"primary_vision": "gpt-test"}, "screens_analyzed": 3, "homepage_screen": "home"},
        quality_results={
            "overall_score": 75,
            "quality_band": "Good",
            "llm_weights": {"visual_design": 0.2},
            "metrics": {"visual_design": {"score": 70}},
            "scanner_all_issues": [{"llm_verified": True}],
        },
        scanner_comparison_results={"summary": {"precision": 0.5, "f1": 0.4}, "model_used": "judge-test"},
        playstore_results={"metadata": {"package_name": "com.demo", "rating": 4.2}, "review_analysis": {"total_verified": 1}},
        exploration_dir=str(tmp_path),
        run_dir=str(tmp_path / "run"),
        report_path=str(tmp_path / "report.html"),
        sweep_id="sweep",
        sweep_label="Sweep",
    )
    assert record["models"]["scanner_judge"] == "judge-test"
    assert record["counts"]["llm_verified_issues_count"] == 1
    assert record["playstore"]["fetched"] is True

    graph = nx.DiGraph()
    graph.add_node("s1")
    nav = {"nodes": [{"structure_str": "s1"}]}
    analysis_controller._inject_classification_into_graph(graph, nav, "s1", {"screen_type": "home", "screen_label": "Home"})
    assert nav["nodes"][0]["screen_classification"]["screen_type"] == "home"
    analysis_controller._copy_report_resources({}, str(tmp_path))
    assert analysis_controller._package_to_name("") == ""
    assert analysis_controller._package_to_name("com.example.app") == "Example"
    assert analysis_controller._package_to_name("com.example.android") == "Example"

    src = tmp_path / "source.js"
    src.write_text("console.log('ok')", encoding="utf-8")
    analysis_controller._copy_report_resources(
        {"resources": {"files": {"assets/source.js": str(src)}}},
        str(tmp_path / "copied_resources"),
    )
    assert (tmp_path / "copied_resources" / "assets" / "source.js").exists()

    def raising_copy(src_path, dest_path):
        raise OSError("copy blocked")

    monkeypatch.setattr(analysis_controller.shutil, "copy2", raising_copy)
    analysis_controller._copy_report_resources(
        {"resources": {"files": {"assets/source.js": str(src)}}},
        str(tmp_path / "copy_failure"),
    )

    real_open = builtins.open

    def css_open(path, *args, **kwargs):
        if str(path).endswith("broken.css"):
            raise OSError("css blocked")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", css_open)
    analysis_controller._copy_report_resources(
        {"resources": {"css": {"broken.css": "body{}"}}},
        str(tmp_path / "css_failure"),
    )


def test_batch_and_main_controllers_with_mocked_workflows(monkeypatch, tmp_path):
    apps_file = tmp_path / "apps.json"
    app_out = tmp_path / "app_out"
    app_out.mkdir()
    apps_file.write_text(json.dumps({
        "apps": [
            {"package_name": "com.demo", "output_dir": str(app_out), "category": "tools"},
            {"package_name": "com.missing", "output_dir": str(tmp_path / "missing"), "category": "tools"},
        ]
    }), encoding="utf-8")
    report_dir = tmp_path / "report_run"
    report_dir.mkdir()
    (report_dir / "quality_metrics.json").write_text(json.dumps({"scores": {"overall_score": 80}}), encoding="utf-8")

    monkeypatch.setattr("app_judge.controllers.analysis_controller.analyze_app", lambda **kwargs: str(report_dir / "report.html"))
    summary = batch_controller.run_batch(apps_file=str(apps_file), categories=["tools"])
    assert summary["completed"] == 1
    assert summary["failed"] == 1
    assert (tmp_path / "results" / "batch_summary.json").exists()

    # Resume path reads completed progress.
    resumed = batch_controller.run_batch(apps_file=str(apps_file), categories=["tools"])
    assert resumed["skipped"] >= 1

    assert main_controller.validate_output_dir(str(tmp_path / "missing")) is False
    no_utg = tmp_path / "not_droidbot"
    no_utg.mkdir()
    assert main_controller.validate_output_dir(str(no_utg)) is False
    _write_exploration(tmp_path / "cli_app")
    assert main_controller.validate_output_dir(str(tmp_path / "cli_app")) is True
    monkeypatch.setattr(main_controller.webbrowser, "open", lambda url: True)
    html = tmp_path / "report.html"
    html.write_text("x", encoding="utf-8")
    main_controller.open_report(str(html))

    monkeypatch.setattr(sys, "argv", ["app_judge", str(tmp_path / "cli_app"), "--model", "both"])
    with pytest.raises(SystemExit) as excinfo:
        main_controller.main()
    assert excinfo.value.code == 2

    monkeypatch.setattr("app_judge.controllers.batch_controller.run_batch", lambda **kwargs: {"ok": True})
    monkeypatch.setattr(sys, "argv", ["app_judge", str(tmp_path / "cli_app"), "--batch", "--model", "gpt"])
    main_controller.main()

    monkeypatch.setattr("app_judge.evaluation.rq3_consistency.run_consistency_protocol", lambda **kwargs: {
        "consistency_analysis": {"overall_summary": {"mean_icc": 0.9}}
    })
    monkeypatch.setattr(sys, "argv", ["app_judge", str(tmp_path / "cli_app"), "--rq3"])
    main_controller.main()
    parent = tmp_path / "rq3_parent"
    _write_exploration(parent / "one")
    monkeypatch.setattr(sys, "argv", ["app_judge", str(parent), "--rq3"])
    main_controller.main()

    monkeypatch.setattr("app_judge.controllers.analysis_controller.analyze_app", lambda **kwargs: str(html))
    monkeypatch.setattr(main_controller, "open_report", lambda path: None)
    monkeypatch.setattr(sys, "argv", ["app_judge", str(tmp_path / "cli_app"), "--no-report"])
    main_controller.main()

    monkeypatch.setattr(sys, "argv", ["app_judge", str(no_utg)])
    with pytest.raises(SystemExit) as excinfo:
        main_controller.main()
    assert excinfo.value.code == 1


def test_batch_summary_write_failure_is_nonfatal(monkeypatch, tmp_path):
    apps_file = tmp_path / "apps_empty.json"
    apps_file.write_text(json.dumps({"apps": []}), encoding="utf-8")
    real_open = builtins.open

    def selective_open(path, *args, **kwargs):
        if str(path).endswith("batch_summary.json"):
            raise OSError("summary blocked")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", selective_open)
    summary = batch_controller.run_batch(apps_file=str(apps_file))
    assert summary["total_apps"] == 0
    assert summary["completed"] == 0


def test_playstore_scraper_cache_keyword_matching_and_mocked_provider(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()

    fake_module = types.ModuleType("google_play_scraper")

    def fake_app(package_name, lang="en", country="us"):
        return {
            "title": "Demo",
            "score": 4.1,
            "ratings": 1000,
            "reviews": 50,
            "installs": "10K+",
            "genre": "Tools",
            "developer": "Demo Dev",
            "description": "A useful app" * 50,
            "icon": "https://example.test/icon.png",
            "contentRating": "Everyone",
            "updated": "2026-01-01",
            "version": "1.0",
            "androidVersion": "8+",
        }

    def fake_reviews(package_name, lang="en", country="us", sort=None, count=200):
        return ([
            {"content": "Hard to read because the text has poor contrast and tiny buttons.", "score": 2, "thumbsUpCount": 7, "at": "today", "userName": "A"},
            {"content": "Beautiful design but the menu is confusing and hard to navigate.", "score": 3, "thumbsUpCount": 5, "at": "today", "userName": "B"},
        ], None)

    fake_module.app = fake_app
    fake_module.reviews = fake_reviews
    fake_module.Sort = types.SimpleNamespace(MOST_RELEVANT="relevant")
    monkeypatch.setitem(sys.modules, "google_play_scraper", fake_module)

    metadata = playstore_scraper.scrape_app_metadata("com.demo", cache_dir=str(cache_dir), min_reviews=100)
    assert metadata["insufficient_reviews"] is True
    assert playstore_scraper.scrape_app_metadata("com.demo", cache_dir=str(cache_dir))["app_name"] == "Demo"
    reviews = playstore_scraper.scrape_reviews("com.demo", cache_dir=str(cache_dir), count=2)
    assert len(reviews) == 2
    assert playstore_scraper.scrape_reviews("com.demo", cache_dir=str(cache_dir), count=2) == reviews
    multiple = playstore_scraper.scrape_multiple(["com.demo", "com.demo2"], cache_dir=str(cache_dir))
    assert len(multiple) == 2

    class FakeReviewLLM:
        def _call_gpt_text(self, prompt):
            return '{"genuine": true, "reason": "explicit complaint"}'

    matches = playstore_scraper.match_reviews_to_findings(
        {
            "scanner_all_issues": [
                {"check_class": "TextContrastCheck"},
                {"check_class": "LinkPurposeUnclearCheck"},
            ]
        },
        reviews + [
            {"content": "The app keeps crashing every time I open it.", "score": 1},
            {"content": "This has wrong information and confusing instructions.", "score": 2},
            {"content": "Love it", "score": 5},
        ],
        llm_analyzer=FakeReviewLLM(),
        exploration_data={"crashes": ["FATAL EXCEPTION"]},
    )
    assert matches["categories"]["accessibility"]["verified_count"] >= 1
    assert matches["categories"]["crashes"]["corroborated"] is True
    assert playstore_scraper._truncate_review("Sentence one. " + "x" * 600).endswith("...")

    class RejectingLLM:
        def _call_gpt_text(self, prompt):
            return '{"genuine": false, "reason": "not this category"}'

    candidate = {"content": "Hard to read text in this app", "score": 2, "keyword": "hard to read"}
    assert playstore_scraper._llm_verify_single_review(candidate, "accessibility", "readability issue", RejectingLLM()) is False


def test_playstore_scraper_error_and_no_llm_backfill_paths(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache_errors"
    cache_dir.mkdir()
    (cache_dir / "com.bad.json").write_text("{bad", encoding="utf-8")
    assert playstore_scraper._load_cached("com.bad", str(cache_dir)) is None

    failing_module = types.ModuleType("google_play_scraper")

    def raising_app(*args, **kwargs):
        raise RuntimeError("store unavailable")

    def raising_reviews(*args, **kwargs):
        raise RuntimeError("reviews unavailable")

    failing_module.app = raising_app
    failing_module.reviews = raising_reviews
    failing_module.Sort = types.SimpleNamespace(MOST_RELEVANT="relevant")
    monkeypatch.setitem(sys.modules, "google_play_scraper", failing_module)
    assert playstore_scraper.scrape_app_metadata("com.raise", cache_dir=str(cache_dir)) is None
    assert playstore_scraper.scrape_reviews("com.raise", cache_dir=str(cache_dir)) == []
    assert playstore_scraper.scrape_multiple(["com.raise"], cache_dir=str(cache_dir))[0]["error"] == "Scraping failed"

    bad_review_cache = cache_dir / "com.cached_reviews.json"
    bad_review_cache.write_text("{bad", encoding="utf-8")
    good_module = types.ModuleType("google_play_scraper")
    good_module.reviews = lambda *args, **kwargs: ([{"content": "Runs smoothly and saves me time.", "score": 5}], None)
    good_module.Sort = types.SimpleNamespace(MOST_RELEVANT="relevant")
    monkeypatch.setitem(sys.modules, "google_play_scraper", good_module)
    assert playstore_scraper.scrape_reviews("com.cached", cache_dir=str(cache_dir), count=1)[0]["score"] == 5

    reviews = [
        {"content": "The app keeps crashing every time I open it and then loses my work.", "score": 1, "thumbsUpCount": 9},
        {"content": "The text is hard to read because it is too small and contrast is poor.", "score": 2},
        {"content": "The menu is confusing and I cannot find settings anywhere.", "score": 2},
        {"content": "The interface looks ugly and the colours clash badly.", "score": 2},
        {"content": "Instructions are unclear and the error message is not helpful.", "score": 2},
        {"content": "Runs smoothly and saves me time with a seamless experience.", "score": 5},
        {"content": "too short", "score": 1},
        {"content": "The text is hard to read because it is too small and contrast is poor.", "score": 2},
    ]
    matches = playstore_scraper.match_reviews_to_findings(
        {
            "scanner_all_issues": [
                {"check_class": "TextContrastCheck"},
                {"check_class": "TouchTargetSizeCheck"},
                {"check_class": "LabelQualityCheck"},
            ]
        },
        reviews,
        llm_analyzer=None,
        exploration_data={"crashes": ["ANR in com.demo"]},
    )
    assert matches["methodology"] == "keyword_prefilter + data_corroboration"
    assert matches["total_keyword_candidates"] >= 5
    assert matches["categories"]["accessibility"]["aj_also_flagged"] is True
    assert matches["categories"]["crashes"]["crash_data_confirms"] is True

    class EmptyLLM:
        def _call_gpt_text(self, prompt):
            return ""

    class InvalidLLM:
        def _call_gpt_text(self, prompt):
            return "not json"

    candidate = {"content": "This app looks ugly and dated.", "score": 2, "keyword": "ugly"}
    assert playstore_scraper._llm_verify_single_review(candidate, "visual_design", "appearance", EmptyLLM()) is False
    assert playstore_scraper._llm_verify_single_review(candidate, "visual_design", "appearance", InvalidLLM()) is False


def test_playstore_scraper_import_cache_and_review_matching_edge_branches(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache_edge"
    cache_dir.mkdir()

    real_import = builtins.__import__

    def blocked_import(name, *args, **kwargs):
        if name == "google_play_scraper":
            raise ImportError("blocked for test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    assert playstore_scraper.scrape_app_metadata("com.no.module", cache_dir=str(cache_dir)) is None
    assert playstore_scraper.scrape_reviews("com.no.module", cache_dir=str(cache_dir)) == []
    monkeypatch.setattr(builtins, "__import__", real_import)

    def raising_open(*args, **kwargs):
        raise OSError("cache unwritable")

    monkeypatch.setattr(playstore_scraper, "open", raising_open, raising=False)
    playstore_scraper._save_cached("com.cache.fail", {"app_name": "Demo"}, str(cache_dir))
    monkeypatch.undo()

    class AcceptingLLM:
        def _call_gpt_text(self, prompt):
            return '{"genuine": true, "reason": "specific complaint"}'

    many_accessibility_reviews = [
        {"content": "The text is hard to read because it is too small and low contrast on this screen.", "score": 2},
        {"content": "I cannot read the pale text and the font is too small for normal use.", "score": 2},
        {"content": "The buttons are too small and I miss the button when trying to tap.", "score": 2},
        {"content": "The app needs dark mode because this one hurts my eyes at night.", "score": 2},
        {"content": "This sentence is deliberately ordinary and has no matching complaint keyword at all.", "score": 4},
    ]
    matches = playstore_scraper.match_reviews_to_findings(
        {"scanner_all_issues": [{"check_class": "TextContrastCheck"}]},
        many_accessibility_reviews,
        llm_analyzer=AcceptingLLM(),
        exploration_data=None,
    )
    assert matches["categories"]["accessibility"]["verified_count"] == 3
    assert matches["total_keyword_candidates"] == 4

    no_llm_matches = playstore_scraper.match_reviews_to_findings(
        {"scanner_all_issues": []},
        many_accessibility_reviews,
        llm_analyzer=None,
        exploration_data=None,
    )
    assert no_llm_matches["categories"]["accessibility"]["review_count"] == 3

    long_sentence = "x" * 250 + ". " + "tail " * 80
    assert playstore_scraper._truncate_review(long_sentence).endswith(".")

    class RaisingLLM:
        def _call_gpt_text(self, prompt):
            raise RuntimeError("llm failed")

    candidate = {"content": "The menu is confusing and hard to navigate.", "score": 2, "keyword": "confusing"}
    assert playstore_scraper._llm_verify_single_review(candidate, "navigation_clarity", "navigation issue", RaisingLLM()) is False


def test_playstore_scraper_review_cache_failure_and_rejected_backfill(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache_write_failure"
    cache_dir.mkdir()

    fake_module = types.ModuleType("google_play_scraper")
    fake_module.Sort = types.SimpleNamespace(MOST_RELEVANT="relevant")
    fake_module.reviews = lambda *args, **kwargs: ([
        {"content": "The text is hard to read and too small.", "score": 2, "thumbsUpCount": 1},
    ], None)
    monkeypatch.setitem(sys.modules, "google_play_scraper", fake_module)

    real_open = builtins.open

    def selective_open(path, mode="r", *args, **kwargs):
        if str(path).endswith("_reviews.json") and "w" in mode:
            raise OSError("reviews cache unwritable")
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", selective_open)
    assert playstore_scraper.scrape_reviews("com.cache.write.fail", cache_dir=str(cache_dir), count=1)[0]["score"] == 2

    class RejectingLLM:
        def _call_gpt_text(self, prompt):
            return '{"genuine": false, "reason": "too vague"}'

    rejected_then_backfilled = [
        {"content": "The text is hard to read and too small on screen one.", "score": 2},
        {"content": "I cannot read the pale text because the contrast is poor.", "score": 2},
        {"content": "Buttons are too small and I miss the target.", "score": 2},
        {"content": "Dark mode is needed because this hurts my eyes.", "score": 2},
        {"content": "The font is tiny and impossible to read comfortably.", "score": 2},
    ]
    matches = playstore_scraper.match_reviews_to_findings(
        {"scanner_all_issues": [{"check_class": "TextContrastCheck"}]},
        rejected_then_backfilled,
        llm_analyzer=RejectingLLM(),
        exploration_data=None,
    )
    assert matches["categories"]["accessibility"]["verified_count"] == 0
    assert matches["categories"]["accessibility"]["review_count"] == 3
