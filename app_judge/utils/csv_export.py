#!/usr/bin/env python3
"""CSV export helpers for quality scores and comparison data."""

import csv
import os
import logging
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)

QUALITY_DIMENSIONS = [
    "visual_design", "navigation_clarity", "accessibility",
    "content_quality", "overall_ux"
]


def export_quality_scores_csv(results: List[Dict[str, Any]],
                              output_path: str) -> Optional[str]:
    """
    Export quality scores for all analysed apps to CSV.

    Args:
        results: List of batch result dicts, each with 'package', 'category',
                 and 'scores' (containing 'dimensions' and 'overall_score').
        output_path: Path to write the CSV file.

    Returns:
        Path to the written CSV file, or None on failure.
    """
    if not results:
        logger.warning("No results to export")
        return None

    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    fieldnames = [
        "package", "category", "overall_score", "quality_band",
    ] + [f"{dim}_score" for dim in QUALITY_DIMENSIONS] + ["model_used"]

    try:
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()

            for result in results:
                scores = result.get("scores", {})
                dimensions = scores.get("dimensions", scores.get("metrics", {}))
                overall = scores.get("overall_score", "")

                row = {
                    "package": result.get("package", ""),
                    "category": result.get("category", ""),
                    "overall_score": overall,
                    "quality_band": scores.get("quality_band", scores.get("assessment", "")),
                    "model_used": scores.get("model", ""),
                }

                for dim in QUALITY_DIMENSIONS:
                    dim_data = dimensions.get(dim, {})
                    if isinstance(dim_data, dict):
                        row[f"{dim}_score"] = dim_data.get("score", "")
                    else:
                        row[f"{dim}_score"] = dim_data if dim_data else ""

                writer.writerow(row)

        logger.info(f"Exported {len(results)} app scores to {output_path}")
        return output_path
    except Exception as e:
        logger.error(f"Error writing CSV: {e}")
        return None


def export_comparison_csv(llm_scores: Dict[str, Any],
                          reference_scores: Dict[str, Any],
                          output_path: str) -> Optional[str]:
    """
    Export LLM vs reference score comparison for RQ1 analysis.

    Args:
        llm_scores: Dict mapping package_name -> {overall_score, dimensions}
        reference_scores: Dict mapping package_name -> {play_store_rating, ...}
        output_path: Path to write the CSV file.

    Returns:
        Path to the written CSV file, or None on failure.
    """
    all_packages = set(llm_scores.keys()) | set(reference_scores.keys())
    if not all_packages:
        return None

    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    fieldnames = [
        "package", "category", "llm_overall_score", "play_store_rating", "difference"
    ] + [f"llm_{d}" for d in QUALITY_DIMENSIONS]

    try:
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()

            for pkg in sorted(all_packages):
                llm_data = llm_scores.get(pkg, {})
                ref_data = reference_scores.get(pkg, {})

                llm_overall = llm_data.get("overall_score")
                ref_rating = ref_data.get("play_store_rating", ref_data.get("rating"))

                diff = ""
                if llm_overall is not None and ref_rating is not None:
                    try:
                        diff = round(float(llm_overall) - float(ref_rating), 4)
                    except (ValueError, TypeError):
                        pass

                row = {
                    "package": pkg,
                    "category": llm_data.get("category", ref_data.get("category", "")),
                    "llm_overall_score": llm_overall if llm_overall is not None else "",
                    "play_store_rating": ref_rating if ref_rating is not None else "",
                    "difference": diff,
                }

                dims = llm_data.get("dimensions", llm_data.get("metrics", {}))
                for dim in QUALITY_DIMENSIONS:
                    dim_data = dims.get(dim, {})
                    row[f"llm_{dim}"] = dim_data.get("score", "") if isinstance(dim_data, dict) else ""

                writer.writerow(row)

        logger.info(f"Exported RQ1 comparison for {len(all_packages)} apps to {output_path}")
        return output_path
    except Exception as e:
        logger.error(f"Error writing comparison CSV: {e}")
        return None


def export_accessibility_csv(comparison_results: List[Dict[str, Any]],
                             output_path: str) -> Optional[str]:
    """
    Export accessibility comparison data for RQ2 analysis.

    Args:
        comparison_results: List of dicts with per-app accessibility data including
            'package', 'wcag_pass_rate', 'mean_contrast_ratio', 'accessibility_score'.
        output_path: Path to write the CSV file.

    Returns:
        Path to the written CSV file, or None on failure.
    """
    if not comparison_results:
        return None

    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    fieldnames = [
        "package", "wcag_pass_rate", "mean_contrast_ratio",
        "accessibility_score", "screens_analysed"
    ]

    try:
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()

            for entry in comparison_results:
                writer.writerow({
                    "package": entry.get("package", ""),
                    "wcag_pass_rate": entry.get("wcag_pass_rate", ""),
                    "mean_contrast_ratio": entry.get("mean_contrast_ratio", ""),
                    "accessibility_score": entry.get("accessibility_score", ""),
                    "screens_analysed": entry.get("screens_analysed", ""),
                })

        logger.info(f"Exported RQ2 accessibility for {len(comparison_results)} apps to {output_path}")
        return output_path
    except Exception as e:
        logger.error(f"Error writing accessibility CSV: {e}")
        return None
