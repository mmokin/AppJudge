#!/usr/bin/env python3
"""
Scanner Comparison Tool (Standalone CLI wrapper)

Thin wrapper around app_judge.models.scanner_comparison for standalone usage.

Usage:
    python scripts/compare_scanner.py \
        analysis_runs/ptsdcoach/quality_metrics.json \
        "scanner_results/PTSD Coach" \
        --exploration-dir output/ptsdcoach_exploration
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app_judge.models.scanner_comparison import run_scanner_comparison


def _repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _infer_exploration_dir(quality_metrics_path):
    run_dir = os.path.dirname(os.path.abspath(quality_metrics_path))
    manifest_path = os.path.join(run_dir, "MANIFEST.json")
    if not os.path.isfile(manifest_path):
        return None
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            app = json.load(f).get("app")
    except Exception:
        return None
    if not app:
        return None
    candidate = os.path.join(_repo_root(), "output", f"{app}_exploration")
    return candidate if os.path.isdir(candidate) else None


def main():
    parser = argparse.ArgumentParser(
        description="Compare App Judge accessibility findings with Google Accessibility Scanner"
    )
    parser.add_argument("quality_metrics",
                        help="Path to App Judge quality_metrics.json")
    parser.add_argument("scanner_dir",
                        help="Path to Scanner results directory (reportN.txt files)")
    parser.add_argument("--exploration-dir", default=None,
                        help="DroidBot exploration directory; inferred from MANIFEST.json when possible")
    args = parser.parse_args()

    if not os.path.isfile(args.quality_metrics):
        print(f"ERROR: quality_metrics.json not found: {args.quality_metrics}")
        sys.exit(1)
    if not os.path.isdir(args.scanner_dir):
        print(f"ERROR: Scanner directory not found: {args.scanner_dir}")
        sys.exit(1)

    run_dir = os.path.dirname(os.path.abspath(args.quality_metrics))
    exploration_dir = args.exploration_dir or _infer_exploration_dir(args.quality_metrics)
    if not exploration_dir or not os.path.isdir(exploration_dir):
        print("ERROR: exploration directory not found. Pass --exploration-dir output/<app>_exploration")
        sys.exit(1)

    results = run_scanner_comparison(
        quality_metrics_path=args.quality_metrics,
        scanner_dir=args.scanner_dir,
        exploration_dir=exploration_dir,
        run_dir=run_dir,
    )

    if results.get("error"):
        print(f"ERROR: {results['error']}")
        sys.exit(1)

    print(f"\nResults saved to: {os.path.join(run_dir, 'comparison_results.json')}")


if __name__ == "__main__":
    main()
