#!/usr/bin/env python3
"""
App Judge - Batch Controller

Batch processing for analyzing multiple apps from a registry file.
Supports resume capability and error isolation per app.
"""

import os
import json
import logging
import time
from datetime import datetime
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_APPS_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", "apps.json"
)


def run_batch(openai_key: str = None,
              gemini_key: str = None,
              model: str = "gpt",
              gemini_model: str = None,
              apps_file: str = None,
              categories: List[str] = None) -> Dict:
    """
    Run batch analysis across multiple apps.

    Args:
        openai_key: OpenAI API key
        gemini_key: Gemini API key
        model: LLM model to use (gpt, gemini, both)
        apps_file: Path to apps registry JSON (default: data/apps.json)
        categories: Optional list of categories to filter

    Returns:
        Dict with batch results summary
    """
    apps_file = apps_file or DEFAULT_APPS_FILE

    if not os.path.exists(apps_file):
        logger.error(f"Apps registry not found: {apps_file}")
        return {"error": "Apps registry not found", "results": []}

    with open(apps_file, 'r', encoding='utf-8') as f:
        apps_data = json.load(f)

    apps = apps_data.get("apps", [])
    if categories:
        apps = [a for a in apps if a.get("category") in categories]

    logger.info(f"Batch processing {len(apps)} apps")

    results_dir = os.path.join(os.path.dirname(apps_file), "results")
    os.makedirs(results_dir, exist_ok=True)
    progress_file = os.path.join(results_dir, "batch_progress.json")

    completed = {}
    if os.path.exists(progress_file):
        try:
            with open(progress_file, 'r', encoding='utf-8') as f:
                completed = json.load(f)
            logger.info(f"Resuming batch: {len(completed)} apps already completed")
        except Exception:
            completed = {}

    results = []
    failed = []
    skipped = []
    batch_start = datetime.now()

    for i, app in enumerate(apps):
        package = app.get("package_name", "unknown")
        output_dir = app.get("output_dir", "")
        category = app.get("category", "default")

        logger.info(f"[{i+1}/{len(apps)}] Processing: {package}")

        if package in completed:
            logger.info(f"  Skipping (already completed): {package}")
            skipped.append(package)
            results.append(completed[package])
            continue

        if not output_dir or not os.path.isdir(output_dir):
            logger.warning(f"  Output directory not found for {package}: {output_dir}")
            failed.append({"package": package, "error": "Output directory not found"})
            continue

        try:
            from app_judge.controllers.analysis_controller import analyze_app
            report_path = analyze_app(
                output_dir=output_dir,
                openai_key=openai_key,
                gemini_key=gemini_key,
                model=model,
                app_category=category,
                generate_report=True,
                gemini_model=gemini_model,
            )

            result = {
                "package": package,
                "category": category,
                "output_dir": output_dir,
                "report_path": report_path,
                "status": "success" if report_path else "no_report",
                "timestamp": datetime.now().isoformat()
            }

            # Current runs write quality_metrics.json beside the report in
            # analysis_runs/<run_id>/. Keep the legacy output_dir fallback for
            # historical pre-refactor runs.
            score_candidates = []
            if report_path:
                score_candidates.append(os.path.join(os.path.dirname(report_path), "quality_metrics.json"))
            score_candidates.append(os.path.join(output_dir, "quality_metrics.json"))
            for scores_path in score_candidates:
                if os.path.exists(scores_path):
                    with open(scores_path, 'r', encoding='utf-8') as f:
                        result["scores"] = json.load(f)
                    break

            results.append(result)
            completed[package] = result

            _save_progress(progress_file, completed)

            logger.info(f"  Completed: {package}")

        except Exception as e:
            logger.error(f"  Failed: {package} - {e}")
            failed.append({"package": package, "error": str(e)})

    batch_end = datetime.now()
    batch_duration = (batch_end - batch_start).total_seconds()

    try:
        from app_judge.utils.csv_export import export_quality_scores_csv
        csv_path = os.path.join(results_dir, "quality_scores.csv")
        successful_results = [r for r in results if r.get("scores")]
        export_quality_scores_csv(successful_results, csv_path)
        logger.info(f"CSV export: {csv_path}")
    except Exception as e:
        logger.warning(f"CSV export failed: {e}")

    summary = {
        "total_apps": len(apps),
        "completed": len([r for r in results if r.get("status") == "success"]),
        "failed": len(failed),
        "skipped": len(skipped),
        "duration_seconds": batch_duration,
        "timestamp": batch_end.isoformat(),
        "results": results,
        "failures": failed
    }

    summary_path = os.path.join(results_dir, "batch_summary.json")
    try:
        with open(summary_path, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2)
        logger.info(f"Batch summary saved to {summary_path}")
    except Exception as e:
        logger.error(f"Error saving batch summary: {e}")

    logger.info(f"Batch complete: {summary['completed']}/{summary['total_apps']} succeeded, "
                f"{summary['failed']} failed, {summary['skipped']} skipped")

    return summary


def _save_progress(progress_file: str, completed: Dict):
    """Save batch progress for resume capability."""
    try:
        with open(progress_file, 'w', encoding='utf-8') as f:
            json.dump(completed, f, indent=2)
    except Exception as e:
        logger.warning(f"Error saving progress: {e}")
