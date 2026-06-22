#!/usr/bin/env python3
"""
App Judge - RQ2 Accessibility Accuracy Analysis

Analyzes LLM accessibility detection accuracy by comparing
LLM-detected issues against ATF ground truth.
Uses issue_comparator results to compute aggregate metrics.
"""

import logging
from typing import Dict, List, Any

import numpy as np

logger = logging.getLogger(__name__)


def analyze_accessibility_accuracy(comparison_results: List[Dict]) -> Dict[str, Any]:
    """
    Aggregate accessibility accuracy across multiple apps.

    Args:
        comparison_results: List of compare_issues() results, one per app

    Returns:
        Dict with aggregate precision, recall, F1, and per-category breakdown
    """
    total_tp = 0
    total_fp = 0
    total_fn = 0
    per_app = []
    all_category_metrics = {}

    for result in comparison_results:
        tp = result.get("true_positives", 0)
        fp = result.get("false_positives", 0)
        fn = result.get("false_negatives", 0)

        total_tp += tp
        total_fp += fp
        total_fn += fn

        per_app.append({
            "precision": result.get("precision", 0),
            "recall": result.get("recall", 0),
            "f1_score": result.get("f1_score", 0),
            "llm_issues": result.get("total_llm_issues", 0),
            "atf_issues": result.get("total_atf_issues", 0),
        })

        # Aggregate per-category
        for cat, metrics in result.get("per_category", {}).items():
            if cat not in all_category_metrics:
                all_category_metrics[cat] = {"tp": 0, "fp": 0, "fn": 0}
            all_category_metrics[cat]["tp"] += metrics.get("true_positives", 0)
            all_category_metrics[cat]["fp"] += metrics.get("false_positives", 0)
            all_category_metrics[cat]["fn"] += metrics.get("false_negatives", 0)

    # Aggregate metrics
    agg_precision = total_tp / max(total_tp + total_fp, 1)
    agg_recall = total_tp / max(total_tp + total_fn, 1)
    agg_f1 = 2 * agg_precision * agg_recall / max(agg_precision + agg_recall, 1e-10)

    # Per-category aggregate
    category_results = {}
    for cat, counts in all_category_metrics.items():
        p = counts["tp"] / max(counts["tp"] + counts["fp"], 1)
        r = counts["tp"] / max(counts["tp"] + counts["fn"], 1)
        f = 2 * p * r / max(p + r, 1e-10)
        category_results[cat] = {
            "precision": round(p, 4),
            "recall": round(r, 4),
            "f1_score": round(f, 4),
            "true_positives": counts["tp"],
            "false_positives": counts["fp"],
            "false_negatives": counts["fn"],
        }

    # Per-app statistics
    f1_scores = [a["f1_score"] for a in per_app]

    return {
        "aggregate": {
            "precision": round(agg_precision, 4),
            "recall": round(agg_recall, 4),
            "f1_score": round(agg_f1, 4),
            "total_true_positives": total_tp,
            "total_false_positives": total_fp,
            "total_false_negatives": total_fn,
        },
        "per_category": category_results,
        "per_app_summary": {
            "count": len(per_app),
            "mean_f1": round(float(np.mean(f1_scores)), 4) if f1_scores else 0,
            "std_f1": round(float(np.std(f1_scores, ddof=1)), 4) if len(f1_scores) > 1 else 0,
            "min_f1": round(float(np.min(f1_scores)), 4) if f1_scores else 0,
            "max_f1": round(float(np.max(f1_scores)), 4) if f1_scores else 0,
        },
        "per_app": per_app,
    }


def compare_models(gpt_results: List[Dict],
                   gemini_results: List[Dict]) -> Dict[str, Any]:
    """
    Compare GPT vs Gemini accessibility detection performance.

    Args:
        gpt_results: GPT comparison results per app
        gemini_results: Gemini comparison results per app

    Returns:
        Dict comparing both models' performance
    """
    gpt_analysis = analyze_accessibility_accuracy(gpt_results)
    gemini_analysis = analyze_accessibility_accuracy(gemini_results)

    return {
        "gpt": gpt_analysis,
        "gemini": gemini_analysis,
        "comparison": {
            "f1_difference": round(
                gpt_analysis["aggregate"]["f1_score"] - gemini_analysis["aggregate"]["f1_score"], 4
            ),
            "precision_difference": round(
                gpt_analysis["aggregate"]["precision"] - gemini_analysis["aggregate"]["precision"], 4
            ),
            "recall_difference": round(
                gpt_analysis["aggregate"]["recall"] - gemini_analysis["aggregate"]["recall"], 4
            ),
            "better_model": (
                "gpt" if gpt_analysis["aggregate"]["f1_score"] > gemini_analysis["aggregate"]["f1_score"]
                else "gemini"
            )
        }
    }
