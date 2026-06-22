"""Unit tests for app_judge.data_bank."""

import json
import os

import pytest

from app_judge.data_bank import SCHEMA_VERSION, build_index_and_rollups, validate, write_run
from app_judge.data_bank.compare import delta_between_tuples
from app_judge.data_bank import writer as writer_mod


def _minimal_record(app="ptsdcoach", run_number=1, primary="gpt-5.4-nano", **overrides):
    rec = {
        "schema_version": SCHEMA_VERSION,
        "app": app,
        "run_number": run_number,
        "run_id": app if run_number == 1 else f"{app}_{run_number}",
        "timestamp_start": "2026-04-19T10:00:00",
        "timestamp_end": "2026-04-19T10:15:00",
        "duration_seconds": 900.0,
        "models": {
            "primary_vision": primary,
            "primary_text": primary,
            "scanner_judge": "gpt-5.4-mini",
            "weights": "gpt-5.4-mini",
        },
        "counts": {"screens_analyzed": 10, "programmatic_issues_count": 20},
        "quality_scores": {"overall_score": 7.5, "visual_design": 8.0},
    }
    rec.update(overrides)
    return rec


# -- schema.validate ----------------------------------------------------------


def test_validate_accepts_minimal_record():
    assert validate(_minimal_record()) == []


def test_validate_rejects_missing_top_level_key():
    rec = _minimal_record()
    del rec["app"]
    errs = validate(rec)
    assert any("app" in e for e in errs)


def test_validate_rejects_wrong_schema_version():
    rec = _minimal_record()
    rec["schema_version"] = 99
    errs = validate(rec)
    assert any("schema_version" in e for e in errs)


def test_validate_requires_primary_models_keys():
    rec = _minimal_record()
    del rec["models"]["primary_vision"]
    errs = validate(rec)
    assert any("primary_vision" in e for e in errs)


def test_validate_rejects_non_dict_models():
    rec = _minimal_record(models="gpt")
    errs = validate(rec)
    assert "models must be a dict" in errs


def test_validate_requires_scanner_provided_if_scanner_present():
    rec = _minimal_record(scanner={"precision": 0.8})  # missing 'provided'
    errs = validate(rec)
    assert any("scanner.provided" in e for e in errs)


def test_validate_accepts_scanner_provided_false():
    rec = _minimal_record(scanner={"provided": False})
    assert validate(rec) == []


def test_validate_requires_playstore_fetched_if_block_present():
    rec = _minimal_record(playstore={"rating": 4.5})
    errs = validate(rec)
    assert any("playstore.fetched" in e for e in errs)


# -- write_run ----------------------------------------------------------------


def test_write_run_rejects_invalid_record(tmp_path):
    rec = _minimal_record()
    del rec["app"]
    with pytest.raises(ValueError):
        write_run(rec, base_dir=str(tmp_path))


def test_write_run_creates_file_with_expected_name(tmp_path):
    path = write_run(_minimal_record(), base_dir=str(tmp_path))
    assert os.path.basename(path) == "ptsdcoach__run1__gpt-5.4-nano.json"
    assert os.path.isfile(path)


def test_write_run_triggers_index_rebuild(tmp_path):
    write_run(_minimal_record(), base_dir=str(tmp_path))
    index = json.loads(open(os.path.join(str(tmp_path), "index.json")).read())
    assert index["schema_version"] == SCHEMA_VERSION
    assert len(index["runs"]) == 1
    assert index["runs"][0]["app"] == "ptsdcoach"


def test_write_run_creates_app_rollup(tmp_path):
    write_run(_minimal_record(), base_dir=str(tmp_path))
    app_path = os.path.join(str(tmp_path), "apps", "ptsdcoach.json")
    assert os.path.isfile(app_path)
    rollup = json.loads(open(app_path).read())
    assert rollup["app"] == "ptsdcoach"
    assert rollup["run_count_total"] == 1


def test_write_run_preserves_prior_run(tmp_path):
    write_run(_minimal_record(run_number=1), base_dir=str(tmp_path))
    write_run(_minimal_record(run_number=2), base_dir=str(tmp_path))
    runs_dir = os.path.join(str(tmp_path), "runs")
    files = sorted(os.listdir(runs_dir))
    assert files == [
        "ptsdcoach__run1__gpt-5.4-nano.json",
        "ptsdcoach__run2__gpt-5.4-nano.json",
    ]


def test_write_run_survives_slash_in_model_name(tmp_path):
    rec = _minimal_record(
        models={
            "primary_vision": "vendor/gpt-5.4-nano",
            "primary_text": "vendor/gpt-5.4-nano",
            "scanner_judge": "gpt-5.4-mini",
            "weights": "gpt-5.4-mini",
        }
    )
    path = write_run(rec, base_dir=str(tmp_path))
    # Slash must be stripped from the filename
    assert "/" not in os.path.basename(path)
    assert "vendor_gpt-5.4-nano" in os.path.basename(path)


def test_write_run_warns_when_overwriting_existing_record(tmp_path, caplog):
    rec = _minimal_record()
    write_run(rec, base_dir=str(tmp_path))
    with caplog.at_level("WARNING", logger=writer_mod.logger.name):
        write_run(rec, base_dir=str(tmp_path))
    assert "Overwriting existing data-bank record" in caplog.text


def test_atomic_write_removes_temp_file_after_replace_failure(tmp_path, monkeypatch):
    def fail_replace(src, dst):
        raise RuntimeError("replace failed")

    monkeypatch.setattr(writer_mod.os, "replace", fail_replace)

    with pytest.raises(RuntimeError, match="replace failed"):
        writer_mod._atomic_write_json(str(tmp_path / "record.json"), {"ok": True})

    assert not list(tmp_path.glob(".tmp_*.json"))
    assert not (tmp_path / "record.json").exists()


def test_atomic_write_preserves_original_exception_when_cleanup_fails(tmp_path, monkeypatch):
    def fail_replace(src, dst):
        raise RuntimeError("replace failed")

    def fail_remove(path):
        raise OSError("cleanup failed")

    monkeypatch.setattr(writer_mod.os, "replace", fail_replace)
    monkeypatch.setattr(writer_mod.os, "remove", fail_remove)

    with pytest.raises(RuntimeError, match="replace failed"):
        writer_mod._atomic_write_json(str(tmp_path / "record.json"), {"ok": True})


def test_load_all_runs_skips_unreadable_json(tmp_path, caplog):
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "broken.json").write_text("{not-json", encoding="utf-8")

    with caplog.at_level("WARNING", logger=writer_mod.logger.name):
        records = writer_mod._load_all_runs(str(tmp_path))

    assert records == []
    assert "Skipping unreadable run record" in caplog.text


def test_load_all_runs_returns_empty_when_runs_dir_missing(tmp_path):
    assert writer_mod._load_all_runs(str(tmp_path)) == []


# -- build_index_and_rollups: consistency math --------------------------------


def test_rollup_consistency_zero_std_for_identical_runs(tmp_path):
    write_run(_minimal_record(run_number=1), base_dir=str(tmp_path))
    write_run(_minimal_record(run_number=2), base_dir=str(tmp_path))
    rollup = json.loads(
        open(os.path.join(str(tmp_path), "apps", "ptsdcoach.json")).read()
    )
    tuples = list(rollup["runs_by_model_tuple"].values())
    assert len(tuples) == 1
    consistency = tuples[0]["consistency_within_tuple"]
    assert consistency["quality_scores.overall_score"]["std"] == 0.0
    assert consistency["quality_scores.overall_score"]["n"] == 2


def test_rollup_separates_model_tuples(tmp_path):
    write_run(_minimal_record(run_number=1, primary="gpt-5.4-nano"), base_dir=str(tmp_path))
    write_run(_minimal_record(run_number=2, primary="gpt-5.4-mini"), base_dir=str(tmp_path))
    rollup = json.loads(
        open(os.path.join(str(tmp_path), "apps", "ptsdcoach.json")).read()
    )
    # Two distinct tuples -> neither group mixes with the other
    assert len(rollup["runs_by_model_tuple"]) == 2
    for group in rollup["runs_by_model_tuple"].values():
        assert group["consistency_within_tuple"]["quality_scores.overall_score"]["n"] == 1


def test_index_and_rollup_expose_sweep_ids(tmp_path):
    r1 = _minimal_record(run_number=1, sweep_id="sweep1", sweep_label="Primary GPT")
    r2 = _minimal_record(run_number=2, sweep_id="sweep2", sweep_label="Repeat GPT")
    write_run(r1, base_dir=str(tmp_path))
    write_run(r2, base_dir=str(tmp_path))

    index = json.loads(open(os.path.join(str(tmp_path), "index.json")).read())
    assert {r["sweep_id"] for r in index["runs"]} == {"sweep1", "sweep2"}

    rollup = json.loads(
        open(os.path.join(str(tmp_path), "apps", "ptsdcoach.json")).read()
    )
    assert set(rollup["runs_by_sweep"]) == {"sweep1", "sweep2"}
    assert rollup["runs_by_sweep"]["sweep1"]["run_ids"] == ["ptsdcoach"]
    assert rollup["runs_by_sweep"]["sweep2"]["run_ids"] == ["ptsdcoach_2"]


def test_rollup_computes_mean_and_std(tmp_path):
    r1 = _minimal_record(run_number=1)
    r1["quality_scores"]["overall_score"] = 7.0
    r2 = _minimal_record(run_number=2)
    r2["quality_scores"]["overall_score"] = 9.0
    write_run(r1, base_dir=str(tmp_path))
    write_run(r2, base_dir=str(tmp_path))
    rollup = json.loads(
        open(os.path.join(str(tmp_path), "apps", "ptsdcoach.json")).read()
    )
    stats = list(rollup["runs_by_model_tuple"].values())[0][
        "consistency_within_tuple"
    ]["quality_scores.overall_score"]
    assert stats["mean"] == 8.0
    assert stats["min"] == 7.0
    assert stats["max"] == 9.0
    # std of [7, 9] = sqrt(2) ≈ 1.4142
    assert round(stats["std"], 4) == 1.4142


def test_build_index_is_idempotent_when_no_new_runs(tmp_path):
    write_run(_minimal_record(), base_dir=str(tmp_path))
    first = open(os.path.join(str(tmp_path), "index.json")).read()
    build_index_and_rollups(str(tmp_path))
    second = open(os.path.join(str(tmp_path), "index.json")).read()
    assert first == second


def test_flatten_numeric_keeps_only_finite_non_boolean_numbers():
    flat = writer_mod._flatten_numeric(
        {
            "count": 3,
            "ok": True,
            "missing": None,
            "inf": float("inf"),
            "nan": float("nan"),
            "text": "ignored",
            "nested": {"score": 4.5},
        }
    )
    assert flat == {"count": 3.0, "nested.score": 4.5}


def test_stats_handles_empty_values_and_zero_mean():
    assert writer_mod._stats([]) == {}
    stats = writer_mod._stats([-1.0, 1.0])
    assert stats["mean"] == 0.0
    assert stats["cv"] is None


def test_consistency_across_empty_records():
    assert writer_mod._consistency_across([]) == {}


def test_build_index_skips_null_app_rollup(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    record = _minimal_record(app=None)
    (runs / "unknown.json").write_text(json.dumps(record), encoding="utf-8")

    build_index_and_rollups(str(tmp_path))

    index = json.loads(open(os.path.join(str(tmp_path), "index.json")).read())
    assert index["runs"][0]["app"] is None
    assert not os.path.exists(os.path.join(str(tmp_path), "apps", "None.json"))


# -- compare.delta_between_tuples --------------------------------------------


def test_delta_between_tuples_returns_mean_differences(tmp_path):
    r1 = _minimal_record(run_number=1, primary="gpt-5.4-nano")
    r1["quality_scores"]["overall_score"] = 7.0
    r2 = _minimal_record(run_number=2, primary="gpt-5.4-mini")
    r2["quality_scores"]["overall_score"] = 9.0
    write_run(r1, base_dir=str(tmp_path))
    write_run(r2, base_dir=str(tmp_path))
    rollup = json.loads(
        open(os.path.join(str(tmp_path), "apps", "ptsdcoach.json")).read()
    )
    keys = list(rollup["runs_by_model_tuple"].keys())
    nano_key = next(k for k in keys if "nano" in k)
    mini_key = next(k for k in keys if k != nano_key)
    deltas = delta_between_tuples(rollup, nano_key, mini_key)
    assert deltas["quality_scores.overall_score"] == -2.0


def test_delta_between_tuples_skips_fields_without_means():
    rollup = {
        "runs_by_model_tuple": {
            "a": {
                "consistency_within_tuple": {
                    "x": {"mean": 3.0},
                    "missing": {"std": 1.0},
                }
            },
            "b": {
                "consistency_within_tuple": {
                    "x": {"mean": 1.0},
                    "missing": {"mean": 2.0},
                }
            },
        }
    }

    assert delta_between_tuples(rollup, "a", "b") == {"x": 2.0}


def test_delta_between_tuples_returns_empty_for_missing_tuple():
    assert delta_between_tuples({"runs_by_model_tuple": {}}, "a", "b") == {}
