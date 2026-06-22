#!/usr/bin/env python3
"""Command-line entry point for App Judge analysis."""

import os
import sys
import argparse
import logging
import webbrowser

logger = logging.getLogger(__name__)


def parse_arguments():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="App Judge - LLM-as-a-Judge for Mobile App Quality Assessment"
    )
    parser.add_argument(
        "output_dir",
        help="Path to DroidBot output directory"
    )
    parser.add_argument(
        "--colors", "-c",
        type=int, default=5,
        help="Number of dominant colors to extract (default: 5)"
    )
    parser.add_argument(
        "--openai-key",
        default=os.environ.get("OPENAI_API_KEY"),
        help="OpenAI API key (or set OPENAI_API_KEY env var)"
    )
    parser.add_argument(
        "--gemini-key",
        default=os.environ.get("GEMINI_API_KEY"),
        help="Google Gemini API key (or set GEMINI_API_KEY env var)"
    )
    parser.add_argument(
        "--model", "-m",
        choices=["gpt", "gemini", "both"],
        default="gpt",
        help="'gpt' or 'gemini'. 'both' is reserved; run separate sweeps instead."
    )
    parser.add_argument(
        "--gemini-model",
        default=None,
        help="Concrete Gemini model id for --model gemini "
             "(default: app_judge.utils.llm_analyzer.DEFAULT_GEMINI_VISION_MODEL)"
    )
    parser.add_argument(
        "--category",
        choices=["default", "productivity", "mental_health", "fitness", "cooking", "education"],
        default="default",
        help="App category for weight selection"
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help="Run in batch mode using data/apps.json"
    )
    parser.add_argument(
        "--no-report",
        action="store_true",
        help="Skip HTML report generation"
    )
    parser.add_argument(
        "--density",
        type=int, default=None,
        help="Device display density in DPI (e.g., 420). Auto-detected if omitted."
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging"
    )
    parser.add_argument(
        "--rq3",
        action="store_true",
        help="Run RQ3 consistency protocol (repeated LLM assessments + ICC)"
    )
    parser.add_argument(
        "--rq3-repeats",
        type=int, default=3,
        help="Number of repeated assessments per app for RQ3 (default: 3)"
    )
    parser.add_argument(
        "--rq3-temperature",
        type=float, default=0.7,
        help="LLM temperature for RQ3 consistency runs (default: 0.7)"
    )
    parser.add_argument(
        "--scanner",
        default=None,
        help="Path to Google Accessibility Scanner results directory (reportN.txt files). "
             "Enables Scanner comparison tab in the report."
    )
    parser.add_argument(
        "--sweep-id",
        default=None,
        help="Optional semantic sweep id persisted into data_bank records "
             "(e.g. sweep1_gpt_primary, sweep3_gemini_cross_model)."
    )
    parser.add_argument(
        "--sweep-label",
        default=None,
        help="Optional human-readable sweep label persisted alongside --sweep-id."
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Generate report with navigation graph and screenshots only (no LLM API calls). "
             "Useful for previewing which screens were visited before manual Scanner walkthrough."
    )
    parser.add_argument(
        "--max-screens",
        type=int,
        default=None,
        help="Safety override: cap the number of unique screens analysed. "
             "Default: unlimited (every unique UTG state is analysed). Use "
             "only if a specific app's exploration is pathologically large "
             "and exceeds the LLM context window."
    )

    return parser.parse_args()


def validate_output_dir(output_dir: str) -> bool:
    """Validate that a directory contains DroidBot output."""
    if not os.path.isdir(output_dir):
        logger.error(f"Directory does not exist: {output_dir}")
        return False

    utg_path = os.path.join(output_dir, "utg.js")
    if not os.path.exists(utg_path):
        logger.error(f"Not a valid DroidBot output directory (no utg.js): {output_dir}")
        return False

    return True


def open_report(report_path: str):
    """Open generated report in the default web browser."""
    if report_path and os.path.exists(report_path):
        webbrowser.open(f"file://{os.path.abspath(report_path)}")
    else:
        logger.warning("Report file not found")


def main():
    """Main entry point."""
    args = parse_arguments()


    level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    if args.model == "both":
        logger.error("--model both is reserved and is not implemented safely. "
                     "Run separate GPT and Gemini sweeps.")
        sys.exit(2)

    if args.batch:
        from app_judge.controllers.batch_controller import run_batch
        run_batch(
            openai_key=args.openai_key,
            gemini_key=args.gemini_key,
            model=args.model,
            gemini_model=args.gemini_model,
        )
        return

    if args.rq3:
        from app_judge.evaluation.rq3_consistency import run_consistency_protocol
        # Collect app output dirs: if output_dir is a parent containing app subdirs, use them
        app_dirs = []
        if os.path.exists(os.path.join(args.output_dir, "utg.js")):
            app_dirs = [args.output_dir]
        else:
            for entry in os.listdir(args.output_dir):
                sub = os.path.join(args.output_dir, entry)
                if os.path.isdir(sub) and os.path.exists(os.path.join(sub, "utg.js")):
                    app_dirs.append(sub)

        if not app_dirs:
            logger.error("No valid DroidBot output directories found for RQ3")
            sys.exit(1)

        results_dir = os.path.join(args.output_dir, "rq3_results")
        results = run_consistency_protocol(
            app_output_dirs=app_dirs,
            openai_key=args.openai_key,
            gemini_key=args.gemini_key,
            model=args.model,
            n_repeats=args.rq3_repeats,
            temperature=args.rq3_temperature,
            app_category=args.category,
            results_output_dir=results_dir
        )
        summary = results.get("consistency_analysis", {}).get("overall_summary", {})
        logger.info(f"RQ3 complete: mean ICC = {summary.get('mean_icc', 'N/A')}")
        return

    if not validate_output_dir(args.output_dir):
        sys.exit(1)

    if args.scanner and not os.path.isdir(args.scanner):
        logger.error(f"Scanner directory does not exist: {args.scanner}")
        sys.exit(1)

    from app_judge.controllers.analysis_controller import analyze_app
    report_path = analyze_app(
        output_dir=args.output_dir,
        n_colors=args.colors,
        openai_key=args.openai_key if not args.no_llm else None,
        gemini_key=args.gemini_key if not args.no_llm else None,
        model=args.model,
        app_category=args.category,
        generate_report=not args.no_report,
        device_density_dpi=args.density,
        scanner_dir=args.scanner if not args.no_llm else None,
        max_screens=args.max_screens,
        gemini_model=args.gemini_model,
        sweep_id=args.sweep_id,
        sweep_label=args.sweep_label,
    )

    if report_path:
        logger.info(f"Analysis complete. Report: {report_path}")
        open_report(report_path)
    else:
        logger.error("Analysis failed to produce a report")
        sys.exit(1)


if __name__ == "__main__":
    main()
