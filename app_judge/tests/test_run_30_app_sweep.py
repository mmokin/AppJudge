import importlib.util
import json
from argparse import Namespace
from pathlib import Path

from app_judge.evaluation.sweep_manifest import SweepApp
from app_judge.data_bank.schema import SCHEMA_VERSION


def _load_sweep_script():
    script = Path(__file__).resolve().parents[2] / "scripts" / "run_30_app_sweep.py"
    spec = importlib.util.spec_from_file_location("run_30_app_sweep", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _quality_metrics():
    subscores = {
        "visual_design": [
            "color_harmony_score",
            "typography_score",
            "layout_score",
            "palette_diversity",
        ],
        "navigation_clarity": [
            "structure_score",
            "consistency_score",
            "discoverability_score",
        ],
        "accessibility": [
            "contrast_score",
            "touch_target_score",
            "labeling_score",
        ],
        "content_quality": [
            "clarity_score",
            "organization_score",
            "writing_score",
        ],
        "overall_ux": [
            "first_impression_score",
            "efficiency_score",
            "polish_score",
        ],
    }
    metrics = {}
    for dim, keys in subscores.items():
        block = {
            "score": 70.0,
            "llm_summary": "Specific summary. Barrier blocks a task. Extra texture. More texture.",
            "llm_strengths": ["one", "two", "three"],
            "llm_observations": ["one", "two", "three", "four"],
            "llm_themes": [{"title": "a"}, {"title": "b"}, {"title": "c"}],
            "rationale": "x" * 350,
        }
        for key in keys:
            block[key] = 7
        metrics[dim] = block
    return {
        "metrics": metrics,
        "overall_score": 70.0,
        "quality_band": "Good",
        "scanner_all_issues": [],
    }


def _record(quality, report, comparison):
    return {
        "schema_version": SCHEMA_VERSION,
        "app": "demo",
        "run_number": 1,
        "run_id": "demo",
        "sweep_id": "sweep1",
        "timestamp_start": "2026-04-25T00:00:00",
        "timestamp_end": "2026-04-25T00:01:00",
        "duration_seconds": 60,
        "models": {
            "primary_vision": "gpt-5.4-nano",
            "primary_text": "gpt-5.4-nano",
        },
        "counts": {"screens_analyzed": 1},
        "scanner": {"provided": True},
        "usage_primary": {"total_tokens": 1},
        "paths": {
            "quality_metrics_json": str(quality),
            "report_html": str(report),
            "comparison_results_json": str(comparison),
        },
    }


def test_validate_new_data_record_requires_new_sweep_record(tmp_path):
    mod = _load_sweep_script()
    app = SweepApp("demo", "education", "Demo")
    args = Namespace(sweep_id="sweep1")

    errors, warnings = mod._validate_new_data_record(tmp_path, app, args, before_files=set())

    assert errors == ["demo: no new data_bank/runs record with sweep_id='sweep1'"]
    assert warnings == []


def test_validate_new_data_record_accepts_complete_artifacts(tmp_path, monkeypatch):
    mod = _load_sweep_script()
    monkeypatch.setattr(mod, "_validate_scanner_metrics", lambda *args: ([], []))
    app = SweepApp("demo", "education", "Demo")
    args = Namespace(sweep_id="sweep1")
    run_dir = tmp_path / "analysis_runs" / "demo"
    run_dir.mkdir(parents=True)
    quality = run_dir / "quality_metrics.json"
    report = run_dir / "app_judge_report.html"
    comparison = run_dir / "comparison_results.json"
    quality.write_text(json.dumps(_quality_metrics()), encoding="utf-8")
    report.write_text("<html></html>", encoding="utf-8")
    comparison.write_text("{}", encoding="utf-8")

    runs_dir = tmp_path / "data_bank" / "runs"
    runs_dir.mkdir(parents=True)
    record_path = runs_dir / "demo__run1__gpt-5.4-nano.json"
    record_path.write_text(
        json.dumps(
                _record(quality, report, comparison)
            ),
            encoding="utf-8",
        )

    errors, warnings = mod._validate_new_data_record(tmp_path, app, args, before_files=set())

    assert errors == []
    assert warnings == []


def test_validate_quality_metrics_allows_single_theme_as_warning():
    mod = _load_sweep_script()
    quality = _quality_metrics()
    quality["metrics"]["visual_design"]["llm_themes"] = [{"title": "one consolidated driver"}]

    errors, warnings = mod._validate_quality_metrics("demo", quality)

    assert errors == []
    assert "demo: visual_design.llm_themes has 1 item(s), below floor 2" in warnings


def test_validate_quality_metrics_allows_empty_themes_as_warning():
    mod = _load_sweep_script()
    quality = _quality_metrics()
    quality["metrics"]["visual_design"]["llm_themes"] = []

    errors, warnings = mod._validate_quality_metrics("demo", quality)

    assert errors == []
    assert "demo: visual_design.llm_themes has no items" in warnings


def test_validate_quality_metrics_still_errors_on_non_list_themes():
    mod = _load_sweep_script()
    quality = _quality_metrics()
    quality["metrics"]["visual_design"]["llm_themes"] = None

    errors, warnings = mod._validate_quality_metrics("demo", quality)

    assert "demo: visual_design.llm_themes missing or not a list" in errors


def test_validate_new_data_record_flags_missing_report(tmp_path, monkeypatch):
    mod = _load_sweep_script()
    monkeypatch.setattr(mod, "_validate_scanner_metrics", lambda *args: ([], []))
    app = SweepApp("demo", "education", "Demo")
    args = Namespace(sweep_id="sweep1")
    run_dir = tmp_path / "analysis_runs" / "demo"
    run_dir.mkdir(parents=True)
    quality = run_dir / "quality_metrics.json"
    comparison = run_dir / "comparison_results.json"
    quality.write_text(json.dumps(_quality_metrics()), encoding="utf-8")
    comparison.write_text("{}", encoding="utf-8")

    runs_dir = tmp_path / "data_bank" / "runs"
    runs_dir.mkdir(parents=True)
    record_path = runs_dir / "demo__run1__gpt-5.4-nano.json"
    record_path.write_text(
        json.dumps(
                _record(quality, run_dir / "missing.html", comparison)
            ),
            encoding="utf-8",
        )

    errors, warnings = mod._validate_new_data_record(tmp_path, app, args, before_files=set())

    assert errors == ["demo: record demo__run1__gpt-5.4-nano.json points to missing HTML report"]
    assert warnings == []


def test_candidate_paths_resolves_windows_paths_under_wsl(tmp_path):
    mod = _load_sweep_script()
    windows_path = r"C:\Users\yoda0\repo\analysis_runs\demo\quality_metrics.json"

    candidates = mod._candidate_paths(windows_path, tmp_path)

    assert Path("/mnt/c/Users/yoda0/repo/analysis_runs/demo/quality_metrics.json") in candidates
