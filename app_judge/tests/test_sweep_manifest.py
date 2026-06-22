from pathlib import Path

from app_judge.evaluation.sweep_manifest import SweepApp, selected_apps, validate_sweep_inputs


def test_sweep_app_exploration_folder_uses_slug_suffix():
    assert SweepApp("wikipedia", "education", "Wikipedia").exploration_folder == (
        "wikipedia_exploration"
    )


def test_selected_apps_returns_all_apps_when_no_filter():
    apps = selected_apps(None)
    assert len(apps) == 30
    assert apps[0].slug == "calm"
    assert apps[-1].slug == "ticktick"


def test_selected_apps_preserves_manifest_order_not_requested_order():
    assert [app.slug for app in selected_apps(["ted", "calm"])] == ["calm", "ted"]


def test_selected_apps_rejects_unknown_slug():
    try:
        selected_apps(["not-real"])
    except ValueError as exc:
        assert "not-real" in str(exc)
    else:
        raise AssertionError("unknown slug was not rejected")


def test_validate_sweep_inputs_accepts_string_repo_root(tmp_path):
    exploration = tmp_path / "output" / "demo_exploration"
    scanner = tmp_path / "scanner_results" / "Demo Scanner"
    exploration.mkdir(parents=True)
    scanner.mkdir(parents=True)
    (exploration / "utg.js").write_text("{}")
    (scanner / "report.txt").write_text("report")
    (scanner / "screen1.png").write_bytes(b"png")

    errors = validate_sweep_inputs(
        str(tmp_path),
        [SweepApp("demo", "education", "Demo Scanner")],
    )
    assert errors == []


def test_validate_sweep_inputs_reports_missing_files(tmp_path):
    errors = validate_sweep_inputs(
        Path(tmp_path),
        [SweepApp("demo", "education", "Demo Scanner")],
    )
    assert len(errors) == 2
    assert "missing exploration UTG" in errors[0]
    assert "missing Scanner folder" in errors[1]


def test_validate_sweep_inputs_reports_scanner_folder_without_report(tmp_path):
    exploration = tmp_path / "output" / "demo_exploration"
    scanner = tmp_path / "scanner_results" / "Demo Scanner"
    exploration.mkdir(parents=True)
    scanner.mkdir(parents=True)
    (exploration / "utg.js").write_text("{}", encoding="utf-8")
    (scanner / "screen1.png").write_bytes(b"png")

    errors = validate_sweep_inputs(
        tmp_path,
        [SweepApp("demo", "education", "Demo Scanner")],
    )

    assert errors == ["demo: Scanner folder lacks report*.txt or screen*.png files"]


def test_validate_sweep_inputs_reports_scanner_folder_without_screen(tmp_path):
    exploration = tmp_path / "output" / "demo_exploration"
    scanner = tmp_path / "scanner_results" / "Demo Scanner"
    exploration.mkdir(parents=True)
    scanner.mkdir(parents=True)
    (exploration / "utg.js").write_text("{}", encoding="utf-8")
    (scanner / "report1.txt").write_text("report", encoding="utf-8")

    errors = validate_sweep_inputs(
        tmp_path,
        [SweepApp("demo", "education", "Demo Scanner")],
    )

    assert errors == ["demo: Scanner folder lacks report*.txt or screen*.png files"]
