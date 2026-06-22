#!/usr/bin/env python3
"""Validate and optionally run the canonical 30-app App Judge sweep.

Default mode is dry-run: it validates every exploration/Scanner path and prints
the exact commands. Add --execute to run them sequentially.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app_judge.evaluation.sweep_manifest import selected_apps, validate_sweep_inputs


DIMENSIONS = [
    "visual_design",
    "navigation_clarity",
    "accessibility",
    "content_quality",
    "overall_ux",
]

DIMENSION_SUBSCORES = {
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

SCANNER_SUMMARY_KEYS = [
    "precision_shared",
    "recall_shared",
    "f1_shared",
    "true_positives",
    "false_positives",
    "false_negatives",
    "total_aj_issues",
    "total_scanner_issues",
    "shared_screens",
    "aj_only_screens",
    "scanner_only_screens",
    "aj_issues_on_unshared",
    "scanner_issues_on_unshared",
]


def _repo_root() -> Path:
    return REPO_ROOT


def _build_command(app, args) -> list[str]:
    cmd = [
        sys.executable,
        "-m",
        "app_judge",
        str(Path("output") / app.exploration_folder),
        "--model",
        args.model,
        "--category",
        app.category,
        "--scanner",
        str(Path("scanner_results") / app.scanner_folder),
        "--sweep-id",
        args.sweep_id,
    ]
    if args.sweep_label:
        cmd.extend(["--sweep-label", args.sweep_label])
    if args.gemini_model:
        cmd.extend(["--gemini-model", args.gemini_model])
    if args.max_screens is not None:
        cmd.extend(["--max-screens", str(args.max_screens)])
    return cmd


def _data_bank_files(root: Path) -> set[Path]:
    runs_dir = root / "data_bank" / "runs"
    if not runs_dir.is_dir():
        return set()
    return set(runs_dir.glob("*.json"))


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _candidate_paths(raw_path: str | None, root: Path) -> list[Path]:
    if not raw_path:
        return []
    candidates = [Path(raw_path)]
    win_match = re.match(r"^([A-Za-z]):[\\/](.*)$", raw_path)
    if win_match:
        drive = win_match.group(1).lower()
        rest = win_match.group(2).replace("\\", "/")
        candidates.append(Path("/mnt") / drive / rest)
    path = Path(raw_path.replace("\\", "/"))
    if not path.is_absolute():
        candidates.append(root / path)
    return candidates


def _path_exists(raw_path: str | None, root: Path) -> bool:
    return any(path.is_file() for path in _candidate_paths(raw_path, root))


def _first_existing_path(raw_path: str | None, root: Path) -> Path | None:
    for path in _candidate_paths(raw_path, root):
        if path.is_file():
            return path
    return None


def _load_linked_json(raw_path: str | None, root: Path) -> tuple[Path | None, dict[str, Any] | None, str | None]:
    path = _first_existing_path(raw_path, root)
    if not path:
        return None, None, "missing"
    data = _load_json(path)
    if data is None:
        return path, None, "unreadable JSON"
    return path, data, None


def _metrics_equal(left: Any, right: Any) -> bool:
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return abs(float(left) - float(right)) <= 0.0001
    return left == right


def _validate_quality_metrics(app_slug: str, quality: dict[str, Any]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if quality.get("error"):
        errors.append(f"{app_slug}: quality_metrics.json contains error={quality.get('error')!r}")

    metrics = quality.get("metrics")
    if not isinstance(metrics, dict):
        return [f"{app_slug}: quality_metrics.metrics missing or not a dict"], warnings

    missing_dims = [dim for dim in DIMENSIONS if dim not in metrics]
    if missing_dims:
        errors.append(f"{app_slug}: quality_metrics missing dimension(s): {', '.join(missing_dims)}")

    if quality.get("overall_score") is None:
        errors.append(f"{app_slug}: quality_metrics overall_score missing")

    for dim in DIMENSIONS:
        block = metrics.get(dim)
        if not isinstance(block, dict):
            continue
        if block.get("score") is None:
            errors.append(f"{app_slug}: {dim}.score missing")
        if not isinstance(block.get("llm_summary"), str) or not block.get("llm_summary", "").strip():
            errors.append(f"{app_slug}: {dim}.llm_summary missing")
        strengths = block.get("llm_strengths")
        observations = block.get("llm_observations")
        themes = block.get("llm_themes")
        if not isinstance(strengths, list) or len(strengths) < 2:
            errors.append(f"{app_slug}: {dim}.llm_strengths has fewer than 2 items")
        elif len(strengths) < 3:
            warnings.append(f"{app_slug}: {dim}.llm_strengths has {len(strengths)} item(s), below target 3")
        if not isinstance(observations, list) or len(observations) < 3:
            errors.append(f"{app_slug}: {dim}.llm_observations has fewer than 3 items")
        elif len(observations) < 4:
            warnings.append(f"{app_slug}: {dim}.llm_observations has {len(observations)} item(s), below target 4-5")
        if not isinstance(themes, list):
            errors.append(f"{app_slug}: {dim}.llm_themes missing or not a list")
        elif not themes:
            warnings.append(f"{app_slug}: {dim}.llm_themes has no items")
        elif len(themes) < 2:
            warnings.append(f"{app_slug}: {dim}.llm_themes has {len(themes)} item(s), below floor 2")
        elif len(themes) < 3:
            warnings.append(f"{app_slug}: {dim}.llm_themes has {len(themes)} item(s), below target 3")
        if not isinstance(block.get("rationale", ""), str) or len(block.get("rationale", "")) < 300:
            warnings.append(f"{app_slug}: {dim}.rationale looks unusually short")
        for subscore in DIMENSION_SUBSCORES[dim]:
            value = block.get(subscore)
            if not isinstance(value, int) or not 1 <= value <= 10:
                errors.append(f"{app_slug}: {dim}.{subscore} missing or outside integer 1-10")

    return errors, warnings


def _validate_scanner_metrics(root: Path, app, record: dict[str, Any],
                              comparison: dict[str, Any],
                              quality_path: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    scanner_block = record.get("scanner") or {}
    summary = comparison.get("summary") or {}

    for key in SCANNER_SUMMARY_KEYS:
        if key not in summary:
            errors.append(f"{app.slug}: comparison_results.summary.{key} missing")
            continue
        if key in scanner_block and not _metrics_equal(scanner_block.get(key), summary.get(key)):
            errors.append(
                f"{app.slug}: data-bank scanner.{key}={scanner_block.get(key)!r} "
                f"does not match comparison_results.summary.{key}={summary.get(key)!r}"
            )

    if summary.get("total_scanner_issues", 0) and not summary.get("shared_screens"):
        errors.append(f"{app.slug}: Scanner issues exist but shared_screens is zero")

    try:
        import warnings as warning_module
        from app_judge.models.scanner_comparison import (
            build_screen_map,
            compute_metrics,
            match_issues,
            parse_all_scanner_reports,
        )
        quality = json.loads(quality_path.read_text(encoding="utf-8"))
        aj_issues = quality.get("scanner_all_issues") or []
        scanner_dir = root / "scanner_results" / app.scanner_folder
        scanner_issues, _ = parse_all_scanner_reports(str(scanner_dir))
        exploration_raw = (record.get("paths") or {}).get("exploration_dir")
        exploration_candidates = [p for p in _candidate_paths(exploration_raw, root) if p.is_dir()]
        exploration_dir = exploration_candidates[0] if exploration_candidates else root / "output" / app.exploration_folder
        with warning_module.catch_warnings():
            warning_module.filterwarnings(
                "ignore",
                message="Number of distinct clusters.*",
            )
            screen_info = build_screen_map(aj_issues, scanner_issues, str(exploration_dir), str(scanner_dir))
            match_result = match_issues(aj_issues, scanner_issues, screen_info, str(exploration_dir))
        recomputed = compute_metrics(match_result, {}, aj_issues, scanner_issues, screen_info)
    except Exception as exc:
        errors.append(f"{app.slug}: could not recompute Scanner metrics for validation: {exc}")
        return errors, warnings

    for key in [
        "precision_shared",
        "recall_shared",
        "f1_shared",
        "true_positives",
        "false_positives",
        "false_negatives",
        "shared_screens",
        "scanner_issues_on_unshared",
    ]:
        if key in summary and not _metrics_equal(summary.get(key), recomputed.get(key)):
            errors.append(
                f"{app.slug}: stale/inconsistent Scanner metric {key}: "
                f"saved={summary.get(key)!r}, recomputed={recomputed.get(key)!r}"
            )

    if recomputed.get("f1_shared", 0) < 0.2 and recomputed.get("total_scanner_issues", 0) >= 5:
        warnings.append(
            f"{app.slug}: recomputed f1_shared={recomputed.get('f1_shared')} is very low; inspect Scanner tab"
        )
    return errors, warnings


def _validate_record_contents(root: Path, app, args, path: Path,
                              record: dict[str, Any]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    from app_judge.data_bank.schema import validate as validate_schema

    schema_errors = validate_schema(record)
    errors.extend(f"{app.slug}: schema: {err}" for err in schema_errors)
    if record.get("app") != app.slug:
        errors.append(f"{app.slug}: record {path.name} has app={record.get('app')!r}")
    if record.get("sweep_id") != args.sweep_id:
        errors.append(f"{app.slug}: record {path.name} has sweep_id={record.get('sweep_id')!r}")
    expected_model = getattr(args, "model", None)
    if expected_model is not None and record.get("model_used") != expected_model:
        errors.append(f"{app.slug}: record {path.name} has model_used={record.get('model_used')!r}")

    paths = record.get("paths", {}) or {}
    quality_path, quality, quality_err = _load_linked_json(paths.get("quality_metrics_json"), root)
    if quality_err:
        errors.append(f"{app.slug}: record {path.name} points to {quality_err} quality_metrics.json")
    elif quality:
        q_errors, q_warnings = _validate_quality_metrics(app.slug, quality)
        errors.extend(q_errors)
        warnings.extend(q_warnings)

    if not _path_exists(paths.get("report_html"), root):
        errors.append(f"{app.slug}: record {path.name} points to missing HTML report")

    usage = record.get("usage_primary") or {}
    if not usage.get("total_tokens"):
        warnings.append(f"{app.slug}: usage_primary.total_tokens missing/zero")

    scanner_block = record.get("scanner") or {}
    if scanner_block.get("provided"):
        comparison_path, comparison, comparison_err = _load_linked_json(
            paths.get("comparison_results_json"), root
        )
        if comparison_err:
            errors.append(f"{app.slug}: scanner provided but comparison_results.json is {comparison_err}")
        elif comparison and quality_path:
            s_errors, s_warnings = _validate_scanner_metrics(root, app, record, comparison, quality_path)
            errors.extend(s_errors)
            warnings.extend(s_warnings)
    else:
        errors.append(f"{app.slug}: scanner.provided is false; RQ2 data would be missing")

    return errors, warnings


def _validate_new_data_record(root: Path, app, args, before_files: set[Path]) -> tuple[list[str], list[str]]:
    """Validate that a paid subprocess produced complete run artefacts.

    ``analyze_app`` intentionally treats data-bank persistence as best effort so
    manual report generation can still succeed if aggregation fails. The sweep
    driver has stricter needs: it should stop before the next paid app if the
    new run cannot be found in ``data_bank/runs`` or if its linked artefacts are
    missing.
    """
    after_files = _data_bank_files(root)
    new_files = sorted(after_files - before_files)
    candidates: list[tuple[Path, dict[str, Any]]] = []
    for path in new_files:
        record = _load_json(path)
        if not record:
            continue
        if record.get("app") == app.slug and record.get("sweep_id") == args.sweep_id:
            candidates.append((path, record))

    if not candidates:
        return [
            f"{app.slug}: no new data_bank/runs record with sweep_id={args.sweep_id!r}"
        ], []

    path, record = candidates[-1]
    return _validate_record_contents(root, app, args, path, record)


def _matching_records(root: Path, app, args) -> list[tuple[Path, dict[str, Any]]]:
    records: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(_data_bank_files(root)):
        record = _load_json(path)
        if not record:
            continue
        if (
            record.get("app") == app.slug
            and record.get("sweep_id") == args.sweep_id
            and record.get("model_used") == args.model
        ):
            records.append((path, record))
    return records


def _audit_existing_records(root: Path, apps, args) -> int:
    had_errors = False
    had_warnings = False
    for app in apps:
        records = _matching_records(root, app, args)
        if not records:
            print(
                f"ERROR {app.slug}: no data-bank record for sweep_id={args.sweep_id!r} model={args.model!r}",
                file=sys.stderr,
            )
            had_errors = True
            continue
        for path, record in records:
            errors, warnings = _validate_record_contents(root, app, args, path, record)
            for warning in warnings:
                print(f"WARNING {warning}")
                had_warnings = True
            for error in errors:
                print(f"ERROR {error}", file=sys.stderr)
                had_errors = True
            if not errors:
                print(f"OK {app.slug}: {path.name}")
    if had_errors:
        return 1
    if had_warnings:
        print("Audit completed with warnings.")
    else:
        print("Audit completed cleanly.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the canonical 30-app App Judge sweep")
    parser.add_argument("--model", choices=["gpt", "gemini"], required=True)
    parser.add_argument("--sweep-id", required=True)
    parser.add_argument("--sweep-label", default=None)
    parser.add_argument("--gemini-model", default=None)
    parser.add_argument("--max-screens", type=int, default=None)
    parser.add_argument("--only", nargs="*", default=None, help="Optional app slugs to run")
    parser.add_argument("--audit-existing", action="store_true",
                        help="Validate existing data-bank records instead of running paid analysis")
    parser.add_argument("--execute", action="store_true", help="Actually run paid analysis")
    args = parser.parse_args()

    root = _repo_root()
    apps = selected_apps(args.only)
    errors = validate_sweep_inputs(root, apps)
    if errors:
        print("Sweep input validation failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    if args.audit_existing:
        return _audit_existing_records(root, apps, args)

    commands = [_build_command(app, args) for app in apps]
    if not args.execute:
        print(f"DRY RUN: {len(commands)} command(s) validated for sweep_id={args.sweep_id}")
        for cmd in commands:
            print(" ".join(f'"{part}"' if " " in part else part for part in cmd))
        return 0

    log_dir = root / "data" / "sweep_logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{args.sweep_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    summary = {
        "sweep_id": args.sweep_id,
        "model": args.model,
        "started_at": datetime.now().isoformat(),
        "apps": [],
    }

    for app, cmd in zip(apps, commands):
        started = datetime.now()
        print(f"[{len(summary['apps']) + 1}/{len(commands)}] {app.slug}")
        entry = {
            "slug": app.slug,
            "category": app.category,
            "scanner_folder": app.scanner_folder,
            "started_at": started.isoformat(),
            "finished_at": None,
            "returncode": None,
            "status": "running",
            "command": cmd,
            "post_validation_errors": [],
            "post_validation_warnings": [],
        }
        summary["apps"].append(entry)
        log_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        before_files = _data_bank_files(root)
        try:
            completed = subprocess.run(cmd, cwd=str(root))
        except KeyboardInterrupt:
            entry["finished_at"] = datetime.now().isoformat()
            entry["status"] = "interrupted"
            log_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            raise
        post_validation_errors: list[str] = []
        post_validation_warnings: list[str] = []
        if completed.returncode == 0:
            post_validation_errors, post_validation_warnings = _validate_new_data_record(
                root, app, args, before_files
            )
        entry["finished_at"] = datetime.now().isoformat()
        entry["returncode"] = completed.returncode
        entry["status"] = "failed" if completed.returncode != 0 else "completed"
        entry["post_validation_errors"] = post_validation_errors
        entry["post_validation_warnings"] = post_validation_warnings
        log_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        if completed.returncode != 0:
            print(f"Stopping after failure on {app.slug}; log: {log_path}", file=sys.stderr)
            return completed.returncode
        for warning in post_validation_warnings:
            print(f"WARNING {warning}")
        if post_validation_errors:
            print(f"Stopping after incomplete data collection on {app.slug}; log: {log_path}", file=sys.stderr)
            for err in post_validation_errors:
                print(f"  - {err}", file=sys.stderr)
            return 1

    summary["finished_at"] = datetime.now().isoformat()
    log_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Sweep complete; log: {log_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
