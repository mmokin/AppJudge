"""Unit tests for app_judge.utils.run_paths."""

import json
import os
import time

import pytest

from app_judge.utils import run_paths
from app_judge.utils.run_paths import (
    MANIFEST_NAME,
    PhaseTimer,
    _candidate_name,
    _scan_existing,
    allocate_run_dir,
    derive_app_name,
    resolve_repo_rooted,
)


# -- derive_app_name ----------------------------------------------------------


def test_derive_strips_exploration_suffix():
    assert derive_app_name("ptsdcoach_exploration") == "ptsdcoach"


def test_derive_from_path_with_trailing_slash():
    assert derive_app_name("output/ptsdcoach_exploration/") == "ptsdcoach"


def test_derive_without_suffix_is_identity():
    assert derive_app_name("ptsdcoach") == "ptsdcoach"


def test_derive_preserves_inner_underscores():
    assert derive_app_name("HabitNow_exploration") == "HabitNow"


# -- resolve_repo_rooted ------------------------------------------------------


def test_resolve_repo_rooted_returns_repo_sibling_for_output_dir(tmp_path):
    exploration = tmp_path / "output" / "wikipedia_exploration"
    exploration.mkdir(parents=True)

    assert resolve_repo_rooted(str(exploration), "data_bank") == os.path.join(
        str(tmp_path), "data_bank"
    )


def test_resolve_repo_rooted_falls_back_when_not_under_output(tmp_path):
    exploration = tmp_path / "wikipedia_exploration"
    exploration.mkdir()

    assert resolve_repo_rooted(str(exploration), "data_bank") == "data_bank"


# -- _candidate_name ----------------------------------------------------------


def test_candidate_name_run_1_is_bare_app():
    assert _candidate_name("ptsdcoach", 1) == "ptsdcoach"


def test_candidate_name_run_n_has_underscore():
    assert _candidate_name("ptsdcoach", 3) == "ptsdcoach_3"


def test_candidate_name_rejects_zero():
    with pytest.raises(ValueError):
        _candidate_name("ptsdcoach", 0)


# -- _scan_existing -----------------------------------------------------------


def test_scan_missing_dir_returns_zero(tmp_path):
    assert _scan_existing("ptsdcoach", str(tmp_path / "missing")) == 0


def test_scan_empty_dir_returns_zero(tmp_path):
    assert _scan_existing("ptsdcoach", str(tmp_path)) == 0


def test_scan_finds_bare_app(tmp_path):
    (tmp_path / "ptsdcoach").mkdir()
    assert _scan_existing("ptsdcoach", str(tmp_path)) == 1


def test_scan_finds_highest_run(tmp_path):
    (tmp_path / "ptsdcoach").mkdir()
    (tmp_path / "ptsdcoach_2").mkdir()
    (tmp_path / "ptsdcoach_5").mkdir()
    assert _scan_existing("ptsdcoach", str(tmp_path)) == 5


def test_scan_ignores_unrelated_apps(tmp_path):
    (tmp_path / "calm").mkdir()
    (tmp_path / "calm_2").mkdir()
    (tmp_path / "ptsdcoach").mkdir()
    assert _scan_existing("ptsdcoach", str(tmp_path)) == 1


def test_scan_ignores_literal_app_1_directory(tmp_path):
    """``app_1`` is not a valid run dir name; bare app is run=1."""
    (tmp_path / "ptsdcoach_1").mkdir()
    assert _scan_existing("ptsdcoach", str(tmp_path)) == 0


def test_scan_ignores_non_numeric_suffix(tmp_path):
    (tmp_path / "ptsdcoach_two").mkdir()
    assert _scan_existing("ptsdcoach", str(tmp_path)) == 0


def test_scan_ignores_files(tmp_path):
    (tmp_path / "ptsdcoach_2").write_text("file not dir")
    assert _scan_existing("ptsdcoach", str(tmp_path)) == 0


# -- allocate_run_dir ---------------------------------------------------------


def test_allocate_first_run_creates_bare_app(tmp_path):
    run_id, n, run_dir = allocate_run_dir(
        "ptsdcoach", base_dir=str(tmp_path), model_primary="gpt-5.4-nano"
    )
    assert run_id == "ptsdcoach"
    assert n == 1
    assert os.path.isdir(run_dir)
    manifest_path = os.path.join(run_dir, MANIFEST_NAME)
    assert os.path.isfile(manifest_path)
    manifest = json.loads(open(manifest_path).read())
    assert manifest["app"] == "ptsdcoach"
    assert manifest["run_id"] == "ptsdcoach"
    assert manifest["run_number"] == 1
    assert manifest["model_primary"] == "gpt-5.4-nano"


def test_allocate_second_run_appends_underscore_2(tmp_path):
    allocate_run_dir("ptsdcoach", base_dir=str(tmp_path))
    run_id, n, run_dir = allocate_run_dir("ptsdcoach", base_dir=str(tmp_path))
    assert run_id == "ptsdcoach_2"
    assert n == 2
    assert os.path.basename(run_dir) == "ptsdcoach_2"


def test_allocate_bumps_past_gaps(tmp_path):
    (tmp_path / "ptsdcoach").mkdir()
    (tmp_path / "ptsdcoach_3").mkdir()
    run_id, n, _ = allocate_run_dir("ptsdcoach", base_dir=str(tmp_path))
    assert run_id == "ptsdcoach_4"
    assert n == 4


def test_allocate_handles_concurrent_race(tmp_path, monkeypatch):
    """Simulate a collision on the first exclusive-create attempt.

    ``allocate_run_dir`` makes a harmless ``os.makedirs(base_dir, exist_ok=True)``
    call before the exclusive-create loop. We only want to fail the first
    ``exist_ok=False`` attempt (the real allocation), so the count here is
    gated on ``not exist_ok``.
    """
    original = os.makedirs
    exclusive_calls = {"count": 0}

    def flaky(path, exist_ok=False):
        if not exist_ok:
            exclusive_calls["count"] += 1
            if exclusive_calls["count"] == 1:
                raise FileExistsError("simulated race")
        return original(path, exist_ok=exist_ok)

    monkeypatch.setattr(run_paths.os, "makedirs", flaky)
    run_id, n, _ = allocate_run_dir("ptsdcoach", base_dir=str(tmp_path))
    # First exclusive-create raced, bumped to run_number=2
    assert run_id == "ptsdcoach_2"
    assert n == 2


def test_allocate_gives_up_after_max_attempts(tmp_path, monkeypatch):
    def always_collides(path, exist_ok=False):
        if exist_ok:
            return None
        raise FileExistsError("never free")

    monkeypatch.setattr(run_paths.os, "makedirs", always_collides)
    with pytest.raises(RuntimeError, match="Could not allocate"):
        allocate_run_dir("ptsdcoach", base_dir=str(tmp_path), max_attempts=3)


# -- PhaseTimer ---------------------------------------------------------------


def test_phase_timer_records_elapsed():
    t = PhaseTimer()
    with t.phase("work"):
        time.sleep(0.01)
    d = t.as_dict()
    assert "work" in d
    assert d["work"] >= 0.01


def test_phase_timer_accumulates_same_phase():
    t = PhaseTimer()
    with t.phase("work"):
        time.sleep(0.01)
    with t.phase("work"):
        time.sleep(0.01)
    assert t.as_dict()["work"] >= 0.02


def test_phase_timer_multiple_phases():
    t = PhaseTimer()
    with t.phase("a"):
        time.sleep(0.005)
    with t.phase("b"):
        time.sleep(0.005)
    assert set(t.as_dict().keys()) == {"a", "b"}


def test_phase_timer_records_on_exception():
    t = PhaseTimer()
    with pytest.raises(RuntimeError):
        with t.phase("work"):
            time.sleep(0.005)
            raise RuntimeError("boom")
    assert t.as_dict()["work"] >= 0.005


def test_phase_timer_start_stop_api():
    t = PhaseTimer()
    t.start("work")
    time.sleep(0.01)
    t.stop("work")
    assert t.as_dict()["work"] >= 0.01


def test_phase_timer_stop_without_start_is_noop():
    t = PhaseTimer()
    t.stop("never_started")  # should not raise
    assert t.as_dict() == {}


def test_phase_timer_start_stop_and_context_manager_share_totals():
    t = PhaseTimer()
    t.start("work")
    time.sleep(0.005)
    t.stop("work")
    with t.phase("work"):
        time.sleep(0.005)
    assert t.as_dict()["work"] >= 0.01
