"""Integration-style tests for the data-bank record builder.

These exercise ``_build_data_bank_record`` in ``analysis_controller`` plus
the ``data_bank.write_run`` pipeline it calls. Verifies the assembled
record passes schema validation, groups correctly by model tuple in the
rollup, and handles optional blocks (scanner, playstore, quality_results)
being absent without failing.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app_judge.controllers.analysis_controller import _build_data_bank_record
from app_judge.data_bank import SCHEMA_VERSION, validate, write_run
from app_judge.utils.run_paths import PhaseTimer
from app_judge.utils.usage_tracker import UsageAccumulator


def _fake_analysis_metrics(category="default", model="gpt", screens=24):
    return {
        "app_category": category,
        "model_used": model,
        "screens_analyzed": screens,
        "homepage_screen": "abc123",
        "models": {
            "primary_vision": "gpt-5.4-nano",
            "primary_text": "gpt-5.4-nano",
            "scanner_judge": "gpt-5.4-mini",
            "weights": "gpt-5.4-mini",
            "provider_primary": "openai",
        },
    }


def _builder_args(**overrides):
    base = {
        "app_name": "ptsdcoach",
        "run_id": "ptsdcoach",
        "run_number": 1,
        "app_category": "mental_health",
        "model_flag": "gpt",
        "analysis_start_time": datetime(2026, 4, 19, 14, 0, 0),
        "analysis_end_time": datetime(2026, 4, 19, 14, 15, 0),
        "phase_timer": PhaseTimer(),
        "primary_tracker": UsageAccumulator("primary"),
        "scanner_tracker": UsageAccumulator("scanner"),
        "analysis_metrics": _fake_analysis_metrics(category="mental_health"),
        "quality_results": None,
        "scanner_comparison_results": None,
        "playstore_results": None,
        "exploration_dir": "/tmp/exp",
        "run_dir": "/tmp/run",
        "report_path": "/tmp/run/app_judge_report.html",
    }
    base.update(overrides)
    return base



# Record assembly



def test_minimal_record_passes_schema_validation():
    record = _build_data_bank_record(**_builder_args())
    assert validate(record) == []


def test_minimal_record_has_required_fields():
    record = _build_data_bank_record(**_builder_args())
    assert record["schema_version"] == SCHEMA_VERSION
    assert record["app"] == "ptsdcoach"
    assert record["run_number"] == 1
    assert record["run_id"] == "ptsdcoach"
    assert record["duration_seconds"] == 900.0
    assert record["models"]["primary_vision"] == "gpt-5.4-nano"
    assert record["counts"]["screens_analyzed"] == 24


def test_no_llm_mode_yields_none_quality_block():
    record = _build_data_bank_record(**_builder_args(quality_results=None))
    assert record["quality_scores"] is None
    # Still valid - schema doesn't require quality_scores
    assert validate(record) == []


def test_scanner_block_provided_false_when_no_scanner_comparison():
    record = _build_data_bank_record(**_builder_args(scanner_comparison_results=None))
    assert record["scanner"] == {"provided": False}
    assert validate(record) == []


def test_playstore_block_fetched_false_when_no_results():
    record = _build_data_bank_record(**_builder_args(playstore_results=None))
    assert record["playstore"] == {"fetched": False}
    assert validate(record) == []


def test_quality_results_populates_per_dimension_scores():
    qr = {
        "metrics": {
            "visual_design": {"score": 80.0},
            "navigation_clarity": {"score": 60.0},
            "accessibility": {"score": 30.0},
            "content_quality": {"score": 60.0},
            "overall_ux": {"score": 60.0},
        },
        "overall_score": 55.8,
        "quality_band": "Fair",
        "llm_weights": {
            "visual_design": 0.12, "navigation_clarity": 0.22,
            "accessibility": 0.26, "content_quality": 0.24, "overall_ux": 0.16,
        },
        "scanner_all_issues": [
            {"llm_verified": True}, {"llm_verified": False},
            {"llm_verified": True}, {"llm_verified": False},
            {"llm_verified": True},
        ],
    }
    record = _build_data_bank_record(**_builder_args(quality_results=qr))
    q = record["quality_scores"]
    assert q["visual_design"] == 80.0
    assert q["overall_score"] == 55.8
    assert q["quality_band"] == "Fair"
    assert q["dimension_weights"]["accessibility"] == 0.26
    assert record["counts"]["programmatic_issues_count"] == 5
    assert record["counts"]["llm_verified_issues_count"] == 3


def test_scanner_block_populated_when_comparison_present():
    sc = {
        "summary": {
            "precision": 0.48,
            "recall": 0.52,
            "f1": 0.50,
            "precision_shared": 0.48,
            "recall_shared": 0.52,
            "f1_shared": 0.50,
            "true_positives": 32,
            "false_positives": 35,
            "false_negatives": 29,
            "total_aj_issues": 189,
            "total_scanner_issues": 73,
            "shared_screens": 5,
            "aj_only_screens": 12,
            "scanner_only_screens": 4,
            "aj_issues_on_unshared": 93,
            "scanner_issues_on_unshared": 12,
            "aj_only_findings": 93,
            "scanner_only_findings": 12,
            "per_check_counts": {"TouchTargetSizeCheck": {"aj": 99, "scanner": 65, "matched": 30}},
        },
        "model_used": "gpt-5.4-mini",
    }
    record = _build_data_bank_record(**_builder_args(scanner_comparison_results=sc))
    s = record["scanner"]
    assert s["provided"] is True
    assert s["f1"] == 0.50
    assert s["true_positives"] == 32
    assert s["per_check_counts"]["TouchTargetSizeCheck"]["matched"] == 30


def test_scanner_judge_model_from_effective_judge_when_present():
    sc = {"summary": {}, "model_used": "gpt-5.4-alpha-override"}
    record = _build_data_bank_record(**_builder_args(scanner_comparison_results=sc))
    assert record["models"]["scanner_judge"] == "gpt-5.4-alpha-override"


def test_playstore_block_populated_when_results_present():
    ps = {
        "metadata": {
            "appId": "org.wikipedia",
            "rating": 4.5,
            "reviews": 12450,
            "installs": "1,000,000+",
            "genre": "Books & Reference",
            "developer": "Wikimedia Foundation",
        },
        "review_analysis": {"total_classified": 18, "corroborated_categories": 4},
        "aj_overall_score": 55.8,
        "playstore_rating": 4.5,
    }
    record = _build_data_bank_record(**_builder_args(playstore_results=ps))
    p = record["playstore"]
    assert p["fetched"] is True
    assert p["package_name"] == "org.wikipedia"
    assert p["rating"] == 4.5
    assert p["corroborated_categories"] == 4


def test_playstore_block_accepts_current_scraper_shape():
    ps = {
        "metadata": {
            "package_name": "org.wikipedia",
            "rating": 4.5,
            "review_count": 12450,
            "installs": "1,000,000+",
            "category": "Books & Reference",
            "developer": "Wikimedia Foundation",
        },
        "review_analysis": {
            "total_reviews_analysed": 400,
            "total_verified": 7,
            "corroborated_categories": 4,
        },
        "aj_overall_score": 55.8,
        "playstore_rating": 4.5,
    }
    record = _build_data_bank_record(**_builder_args(playstore_results=ps))
    p = record["playstore"]
    assert p["package_name"] == "org.wikipedia"
    assert p["review_count"] == 12450
    assert p["category"] == "Books & Reference"
    assert p["reviews_fetched"] == 400
    assert p["matched_findings_count"] == 7


def test_sweep_metadata_is_persisted_when_supplied():
    record = _build_data_bank_record(
        **_builder_args(sweep_id="sweep1_gpt_primary", sweep_label="Sweep 1 GPT primary")
    )
    assert record["sweep_id"] == "sweep1_gpt_primary"
    assert record["sweep_label"] == "Sweep 1 GPT primary"



# End-to-end: build + write + read back via pandas



def test_write_and_read_back_via_pandas(tmp_path):
    import json
    record = _build_data_bank_record(**_builder_args())
    write_run(record, base_dir=str(tmp_path))

    # Verify files exist
    assert (tmp_path / "runs" / "ptsdcoach__run1__gpt-5.4-nano.json").is_file()
    assert (tmp_path / "index.json").is_file()
    assert (tmp_path / "apps" / "ptsdcoach.json").is_file()

    # Reload and check pandas-compatibility of the index
    try:
        import pandas as pd
    except ImportError:
        pytest.skip("pandas not installed")

    idx = json.load(open(tmp_path / "index.json"))
    df = pd.json_normalize(idx["runs"])
    assert len(df) == 1
    assert df.iloc[0]["app"] == "ptsdcoach"
    assert df.iloc[0]["run_number"] == 1


def test_two_runs_same_model_tuple_roll_up_together(tmp_path):
    import json
    r1 = _build_data_bank_record(**_builder_args(run_id="ptsdcoach", run_number=1))
    r2 = _build_data_bank_record(**_builder_args(run_id="ptsdcoach_2", run_number=2))
    write_run(r1, base_dir=str(tmp_path))
    write_run(r2, base_dir=str(tmp_path))

    rollup = json.load(open(tmp_path / "apps" / "ptsdcoach.json"))
    assert rollup["run_count_total"] == 2
    assert len(rollup["runs_by_model_tuple"]) == 1  # same model tuple
    first_key = next(iter(rollup["runs_by_model_tuple"]))
    consistency = rollup["runs_by_model_tuple"][first_key]["consistency_within_tuple"]
    # duration_seconds is identical across both synthetic records, so std = 0
    assert consistency["duration_seconds"]["n"] == 2
    assert consistency["duration_seconds"]["std"] == 0.0


def test_different_primary_model_produces_separate_tuple_buckets(tmp_path):
    import json
    r1 = _build_data_bank_record(**_builder_args(run_id="ptsdcoach", run_number=1))
    args2 = _builder_args(run_id="ptsdcoach_2", run_number=2)
    args2["analysis_metrics"] = {
        **args2["analysis_metrics"],
        "models": {
            **args2["analysis_metrics"]["models"],
            "primary_vision": "gpt-5.4-mini",
            "primary_text": "gpt-5.4-mini",
        },
    }
    r2 = _build_data_bank_record(**args2)
    write_run(r1, base_dir=str(tmp_path))
    write_run(r2, base_dir=str(tmp_path))

    rollup = json.load(open(tmp_path / "apps" / "ptsdcoach.json"))
    assert len(rollup["runs_by_model_tuple"]) == 2
    # Each bucket has exactly one run - they must NOT have been mixed
    for bucket in rollup["runs_by_model_tuple"].values():
        assert len(bucket["run_ids"]) == 1
