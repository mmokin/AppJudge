#!/usr/bin/env python3
"""
App Judge - RQ3 Consistency Analysis

Computes Intraclass Correlation Coefficient (ICC) for repeated
LLM assessments to measure consistency/reliability.
"""

import logging
from typing import Dict, List, Any

import numpy as np
from scipy import stats

logger = logging.getLogger(__name__)


def compute_icc(ratings: np.ndarray, icc_type: str = "ICC(3,1)") -> Dict[str, Any]:
    """
    Compute Intraclass Correlation Coefficient.

    Args:
        ratings: 2D array of shape (n_subjects, n_raters/measurements)
                 Each row is a subject (app), each column is a measurement
        icc_type: Type of ICC to compute

    Returns:
        Dict with ICC value, confidence interval, and interpretation
    """
    n, k = ratings.shape  # n subjects, k measurements

    # Mean squares
    row_means = np.mean(ratings, axis=1)
    col_means = np.mean(ratings, axis=0)
    grand_mean = np.mean(ratings)

    # Sum of squares
    ss_between = k * np.sum((row_means - grand_mean) ** 2)
    ss_within = np.sum((ratings - row_means[:, np.newaxis]) ** 2)
    ss_total = np.sum((ratings - grand_mean) ** 2)
    ss_columns = n * np.sum((col_means - grand_mean) ** 2)
    ss_error = ss_within - ss_columns

    # Mean squares
    ms_between = ss_between / max(n - 1, 1)
    ms_within = ss_within / max(n * (k - 1), 1)
    ms_columns = ss_columns / max(k - 1, 1)
    ms_error = ss_error / max((n - 1) * (k - 1), 1)

    icc = (ms_between - ms_error) / (ms_between + (k - 1) * ms_error)

    # F-test
    f_value = ms_between / max(ms_error, 1e-10)
    df1 = n - 1
    df2 = (n - 1) * (k - 1)
    p_value = 1 - stats.f.cdf(f_value, df1, df2)

    # 95% CI using F-distribution
    f_lo = f_value / stats.f.ppf(0.975, df1, df2)
    f_hi = f_value / stats.f.ppf(0.025, df1, df2)
    ci_lo = (f_lo - 1) / (f_lo + k - 1)
    ci_hi = (f_hi - 1) / (f_hi + k - 1)

    return {
        "icc": round(float(icc), 4),
        "ci_95": (round(float(ci_lo), 4), round(float(ci_hi), 4)),
        "f_value": round(float(f_value), 4),
        "p_value": round(float(p_value), 6),
        "n_subjects": int(n),
        "n_measurements": int(k),
        "interpretation": _interpret_icc(icc),
    }


def analyze_consistency(repeated_scores: Dict[str, List[Dict]],
                        dimensions: List[str] = None) -> Dict[str, Any]:
    """
    Analyze LLM consistency from repeated assessments.

    Args:
        repeated_scores: Dict mapping app_package -> list of assessment results
                        Each assessment has dimension scores
        dimensions: List of dimension names to analyze

    Returns:
        Dict with ICC per dimension and variance analysis
    """
    if dimensions is None:
        dimensions = [
            "visual_design", "navigation_clarity", "accessibility",
            "content_quality", "overall_ux"
        ]

    results = {}

    for dim in dimensions:
        apps = []
        for pkg, assessments in repeated_scores.items():
            scores = []
            for a in assessments:
                score = a.get("metrics", {}).get(dim, {}).get("score")
                if score is not None:
                    scores.append(float(score))
            if len(scores) >= 2:
                apps.append(scores)

        if len(apps) < 2:
            results[dim] = {"error": "Insufficient data", "n_apps": len(apps)}
            continue

        # Pad to same length (use min measurements)
        min_k = min(len(s) for s in apps)
        ratings = np.array([s[:min_k] for s in apps])

        icc_result = compute_icc(ratings)

        # Additional variance analysis
        score_ranges = [max(s) - min(s) for s in apps]
        score_stds = [np.std(s, ddof=1) if len(s) > 1 else 0 for s in apps]

        icc_result["variance_analysis"] = {
            "mean_range": round(float(np.mean(score_ranges)), 2),
            "max_range": round(float(np.max(score_ranges)), 2),
            "mean_std": round(float(np.mean(score_stds)), 2),
        }

        results[dim] = icc_result

    # Overall ICC across all dimensions
    all_scores = []
    for pkg, assessments in repeated_scores.items():
        for a in assessments:
            qs = a.get("quality_score")
            if qs is not None:
                all_scores.append(qs)

    return {
        "per_dimension": results,
        "overall_summary": {
            "dimensions_analyzed": len([r for r in results.values() if "icc" in r]),
            "mean_icc": round(float(np.mean([
                r["icc"] for r in results.values() if "icc" in r
            ])), 4) if any("icc" in r for r in results.values()) else None,
        }
    }


def _compare_icc(gpt_icc, gemini_icc) -> str:
    """Compare two ICC values, returning which model is more consistent."""
    gpt_val = gpt_icc or 0
    gemini_val = gemini_icc or 0
    if abs(gpt_val - gemini_val) < 0.01:
        return "tied"
    return "gpt" if gpt_val > gemini_val else "gemini"


def compare_model_consistency(gpt_repeated: Dict[str, List[Dict]],
                               gemini_repeated: Dict[str, List[Dict]]) -> Dict:
    """Compare consistency between GPT and Gemini."""
    gpt_results = analyze_consistency(gpt_repeated)
    gemini_results = analyze_consistency(gemini_repeated)

    return {
        "gpt": gpt_results,
        "gemini": gemini_results,
        "comparison": {
            "gpt_mean_icc": gpt_results["overall_summary"].get("mean_icc"),
            "gemini_mean_icc": gemini_results["overall_summary"].get("mean_icc"),
            "more_consistent": _compare_icc(
                gpt_results["overall_summary"].get("mean_icc"),
                gemini_results["overall_summary"].get("mean_icc"),
            )
        }
    }


def _interpret_icc(icc: float) -> str:
    """Interpret ICC value according to Koo & Li (2016) guidelines."""
    if icc >= 0.90:
        return "Excellent"
    elif icc >= 0.75:
        return "Good"
    elif icc >= 0.50:
        return "Moderate"
    else:
        return "Poor"


def run_consistency_protocol(app_output_dirs: List[str],
                             openai_key: str = None,
                             gemini_key: str = None,
                             model: str = "gpt",
                             n_repeats: int = 3,
                             temperature: float = 0.7,
                             app_category: str = "default",
                             results_output_dir: str = None) -> Dict[str, Any]:
    """
    Run the full RQ3 consistency protocol: repeated LLM assessments + ICC analysis.

    Args:
        app_output_dirs: List of DroidBot output directories (one per app)
        openai_key: OpenAI API key
        gemini_key: Gemini API key
        model: "gpt" or "gemini"
        n_repeats: Number of repeated assessments per app
        temperature: LLM temperature (higher = more variation)
        app_category: Category for weight selection
        results_output_dir: Directory to save results JSON

    Returns:
        Dict with per-app repeated scores and ICC analysis
    """
    import os
    import json
    import time

    from app_judge.utils.llm_analyzer import LLMAnalyzer
    from app_judge.models.app_analysis import parse_utg_file

    analyzer = LLMAnalyzer(openai_api_key=openai_key, gemini_api_key=gemini_key)

    if not analyzer.is_available:
        return {"error": "No LLM provider available"}

    repeated_scores = {}  # package -> list of assessment results

    for app_dir in app_output_dirs:
        if not os.path.isdir(app_dir):
            logger.warning(f"Skipping non-existent directory: {app_dir}")
            continue

        # Parse UTG to get screenshots and XML paths
        try:
            screenshots_info, utg_data = parse_utg_file(app_dir)
        except Exception as e:
            logger.error(f"Failed to parse UTG for {app_dir}: {e}")
            continue

        screenshot_paths = [s.get('path', s.get('screenshot_path', ''))
                           for s in screenshots_info if s.get('path') or s.get('screenshot_path')]
        xml_paths = [s.get('xml_path', '') for s in screenshots_info]

        if not screenshot_paths:
            logger.warning(f"No screenshots found in {app_dir}")
            continue

        package = utg_data.get('app_package', os.path.basename(app_dir))
        logger.info(f"RQ3: Running {n_repeats} assessments for {package} "
                    f"(temperature={temperature})")

        app_assessments = []
        for run_i in range(n_repeats):
            logger.info(f"  Run {run_i + 1}/{n_repeats}")
            try:
                result = analyzer.analyze_all_dimensions(
                    screenshot_paths=screenshot_paths,
                    xml_paths=xml_paths,
                    model=model,
                    app_category=app_category,
                    temperature=temperature
                )
                # Restructure to match analyze_consistency expected format.
                # LLM dimension scores are 1-10; normalise to 0-100 so they
                # sit on the same scale as overall_score and the variance
                # analysis is directly interpretable.
                assessment = {
                    "run": run_i + 1,
                    "quality_score": result.get("overall_score"),
                    "metrics": {}
                }
                for dim_name, dim_result in result.get("dimensions", {}).items():
                    raw = dim_result.get("score")
                    normalised = round(float(raw) * 10, 1) if raw is not None else None
                    assessment["metrics"][dim_name] = {
                        "score": normalised,
                        "raw_score_1_10": raw,
                    }
                app_assessments.append(assessment)
            except Exception as e:
                logger.error(f"  Run {run_i + 1} failed: {e}")

            # Brief pause between runs to avoid rate limits
            if run_i < n_repeats - 1:
                time.sleep(2)

        if app_assessments:
            repeated_scores[package] = app_assessments

    if len(repeated_scores) >= 2:
        consistency_results = analyze_consistency(repeated_scores)
    else:
        consistency_results = {
            "error": f"Need >= 2 apps with results, got {len(repeated_scores)}",
            "per_dimension": {},
            "overall_summary": {}
        }

    output = {
        "protocol": {
            "model": model,
            "n_repeats": n_repeats,
            "temperature": temperature,
            "n_apps": len(repeated_scores),
            "app_category": app_category,
        },
        "repeated_scores": {
            pkg: list(assessments)
            for pkg, assessments in repeated_scores.items()
        },
        "consistency_analysis": consistency_results,
    }


    if results_output_dir:
        os.makedirs(results_output_dir, exist_ok=True)
        out_path = os.path.join(results_output_dir, "rq3_consistency_results.json")
        try:
            with open(out_path, 'w', encoding='utf-8') as f:
                json.dump(output, f, indent=2, default=str)
            logger.info(f"RQ3 results saved to {out_path}")
        except Exception as e:
            logger.error(f"Failed to save RQ3 results: {e}")

    return output
