#!/usr/bin/env python3
"""Top-level App Judge analysis pipeline."""

import os
import json
import logging
import shutil
import time
from datetime import datetime
from typing import Optional

from app_judge.models.app_analysis import (
    parse_utg_file,
    analyze_screenshot,
    calculate_app_scores,
)
from app_judge.models.navigation import (
    extract_navigation_graph,
    build_navigation_graph,
    analyze_navigation_paths,
)
from app_judge.models.screen_classifier import ScreenClassifier
from app_judge.models.quality_metrics import QualityMetricsAnalyzer, WEIGHTS_MODEL
from app_judge.models.statistical_analysis import StatisticalAnalyzer
from app_judge.models.scanner_comparison import JUDGE_MODEL
from app_judge.utils.llm_analyzer import (
    DEFAULT_GPT_VISION_MODEL,
    DEFAULT_GPT_TEXT_MODEL,
    DEFAULT_GEMINI_VISION_MODEL,
)
from app_judge.data_bank import SCHEMA_VERSION, write_run
from app_judge.utils.run_paths import (
    ANALYSIS_RUNS_DIR,
    DATA_BANK_DIR,
    PLAYSTORE_CACHE_DIR,
    PhaseTimer,
    allocate_run_dir,
    derive_app_name,
    resolve_repo_rooted,
)
from app_judge.utils.security import validate_api_key
from app_judge.utils.usage_tracker import UsageAccumulator

logger = logging.getLogger(__name__)


def analyze_app(
    output_dir: str,
    n_colors: int = 5,
    openai_key: str = None,
    gemini_key: str = None,
    model: str = "gpt",
    app_category: str = "default",
    generate_report: bool = True,
    device_density_dpi: int = None,
    scanner_dir: str = None,
    max_screens: Optional[int] = None,
    gemini_model: Optional[str] = None,
    sweep_id: Optional[str] = None,
    sweep_label: Optional[str] = None,
) -> Optional[str]:
    """Analyze a DroidBot run and return the generated report path."""

    analysis_start_time = datetime.now()
    primary_tracker = UsageAccumulator("primary")
    scanner_tracker = UsageAccumulator("scanner")
    phase_timer = PhaseTimer()

    output_dir = os.path.abspath(output_dir)
    if not os.path.exists(output_dir):
        logger.error(f"Output directory does not exist: {output_dir}")
        raise ValueError(f"Output directory does not exist: {output_dir}")

    if model == "both":
        raise ValueError("--model both is reserved and not implemented safely; run separate sweeps")

    utg_path = os.path.join(output_dir, "utg.js")
    if not os.path.exists(utg_path):
        logger.error(
            f"No utg.js file found in {output_dir} - not a valid DroidBot output directory"
        )
        raise ValueError(f"Not a valid DroidBot output directory: {output_dir}")

    if scanner_dir and not os.path.isdir(scanner_dir):
        raise ValueError(f"Scanner directory does not exist: {scanner_dir}")

    # Keep derived analysis output separate from raw exploration artefacts.
    app_name = derive_app_name(output_dir)
    analysis_runs_base = resolve_repo_rooted(output_dir, ANALYSIS_RUNS_DIR)
    # Record the concrete primary model when a provider is available.
    if model == "gpt" and openai_key:
        resolved_model_primary = DEFAULT_GPT_VISION_MODEL
    elif model == "gemini" and gemini_key:
        resolved_model_primary = gemini_model or DEFAULT_GEMINI_VISION_MODEL
    else:
        resolved_model_primary = None
    run_id, run_number, run_dir = allocate_run_dir(
        app_name,
        base_dir=analysis_runs_base,
        model_primary=resolved_model_primary,
    )
    logger.info(f"Allocated run dir: {run_dir} (run_id={run_id}, run_number={run_number})")


    if openai_key and not validate_api_key(openai_key):
        logger.warning("OpenAI API key appears to be invalid or placeholder")
        openai_key = None
    if gemini_key and not validate_api_key(gemini_key):
        logger.warning("Gemini API key appears to be invalid or placeholder")
        gemini_key = None

    logger.info(f"Analyzing DroidBot output in: {output_dir}")
    logger.info(f"App category: {app_category} | Model: {model}")

    phase_timer.start("exploration_parsing")
    screenshots, utg_data = parse_utg_file(output_dir)
    phase_timer.stop("exploration_parsing")

    exploration_metrics = None
    exploration_metrics_path = os.path.join(output_dir, "exploration_metrics.json")
    if os.path.exists(exploration_metrics_path):
        try:
            with open(exploration_metrics_path, "r", encoding="utf-8") as f:
                exploration_metrics = json.load(f)
            logger.info("Loaded exploration metrics from file")
        except Exception as e:
            logger.warning(f"Error loading exploration metrics: {e}")

    # Older explorations may not have a separate metrics file.
    if exploration_metrics is None and utg_data:
        time_spent_sec = utg_data.get('time_spent', 0)
        duration_min = round(time_spent_sec / 60, 1)
        screens_visited = utg_data.get('num_nodes', 0)
        events_performed = utg_data.get('num_effective_events', 0)
        screens_per_min = round(screens_visited / duration_min, 2) if duration_min > 0 else 0
        exploration_metrics = {
            'exploration': {
                'duration_minutes': duration_min,
                'test_date': utg_data.get('test_date', ''),
                'device_model': utg_data.get('device_model_number', ''),
                'app_package': utg_data.get('app_package', ''),
            },
            'coverage': {
                'screens_visited': screens_visited,
                'events_performed': events_performed,
                'screens_per_minute': screens_per_min,
                'activities_reached': utg_data.get('num_reached_activities', 0),
                'total_activities': utg_data.get('app_num_total_activities', 0),
                'num_transitions': utg_data.get('num_transitions', 0),
            },
            'manual_intervention': {
                'intervention_count': 0,
                'total_manual_minutes': 0.0,
                'automation_rate_percent': 100.0,
            }
        }
        logger.info(f"Derived exploration metrics from UTG: {screens_visited} screens, "
                     f"{events_performed} events, {duration_min} min")

    if not screenshots:
        logger.error("No screenshots found in UTG file")
        return None

    logger.info(f"Found {len(screenshots)} unique state screenshots")

    navigation_data = extract_navigation_graph(output_dir, debug_dir=run_dir)
    graph = None

    if navigation_data:
        logger.info(
            f"Extracted navigation graph with {len(navigation_data['nodes'])} nodes "
            f"and {len(navigation_data['edges'])} edges"
        )

        # Skip this in no-LLM runs to keep quick smoke-test output smaller.
        if openai_key or gemini_key:
            try:
                debug_nav_path = os.path.join(run_dir, "navigation_data.json")
                with open(debug_nav_path, "w", encoding="utf-8") as f:
                    json.dump(navigation_data, f, indent=2)
                logger.info(f"Saved navigation data to {debug_nav_path}")
            except Exception as e:
                logger.warning(f"Error saving navigation data for debugging: {e}")

        graph = build_navigation_graph(navigation_data)
    else:
        logger.warning("Failed to extract navigation data")

    # Screen classification can use the same provider as the main analysis.
    llm_for_classification = None
    if openai_key or gemini_key:
        try:
            from app_judge.utils.llm_analyzer import LLMAnalyzer
            llm_for_classification = LLMAnalyzer(
                openai_api_key=openai_key,
                gemini_api_key=gemini_key,
                usage_tracker=primary_tracker,
                gemini_model=gemini_model,
            )
            if llm_for_classification.is_available:
                logger.info("LLM available for screen classification (confidence from LLM)")
            else:
                llm_for_classification = None
                logger.info("LLM not available, using heuristic classification")
        except Exception as e:
            logger.warning(f"Could not initialize LLM for classification: {e}")
            llm_for_classification = None

    screen_classifier = ScreenClassifier(llm_analyzer=llm_for_classification)
    screen_classification_results = {}
    phase_timer.start("screen_classification")

    states_dir = os.path.join(output_dir, "states")
    elements_dir = os.path.join(output_dir, "elements")

    processed_screen_ids = set()
    excluded_count = 0

    if navigation_data:
        logger.info("Classifying screens by type and purpose...")

        for node in navigation_data["nodes"]:
            structure_str = node.get("structure_str")
            state_str = node.get("state_str")
            image_path = node.get("image")

            if node.get("is_outside_app", False):
                excluded_count += 1
                logger.debug(
                    f"Skipping outside-app state: {node.get('activity', 'Unknown')}"
                )
                continue

            if not all([structure_str, image_path]):
                continue

            image_path = image_path.replace('\\', '/')

            screenshot_path = os.path.join(output_dir, image_path)

            possible_xml_paths = [
                os.path.join(elements_dir, f"{structure_str}.xml"),
                (
                    os.path.join(elements_dir, f"{state_str}.xml")
                    if state_str
                    else None
                ),
            ]

            xml_path = None
            for path in possible_xml_paths:
                if path and os.path.exists(path):
                    xml_path = path
                    break

            if not xml_path:
                try:
                    if os.path.isdir(elements_dir):
                        for filename in os.listdir(elements_dir):
                            if filename.endswith(".xml"):
                                xml_path = os.path.join(elements_dir, filename)
                                break
                except Exception as e:
                    logger.warning(f"Error listing files in elements directory: {e}")

            if not os.path.exists(screenshot_path) or (
                xml_path is not None and not os.path.exists(xml_path)
            ):
                logger.warning(
                    f"Missing files for screen {structure_str}, skipping"
                )
                continue

            # Initial states are plausible home-screen candidates.
            if structure_str not in processed_screen_ids:
                processed_screen_ids.add(structure_str)
                if len(processed_screen_ids) <= 5:
                    screen_classifier.add_initial_state(structure_str)

            try:
                logger.info(f"Classifying screen {len(screen_classification_results)+1}/{len(navigation_data['nodes'])}: {structure_str[:16]}...")
                result = screen_classifier.classify_screen(
                    structure_str, screenshot_path, xml_path, model=model
                )
                screen_classification_results[structure_str] = result

                _inject_classification_into_graph(
                    graph, navigation_data, structure_str, result
                )

            except Exception as e:
                logger.error(f"Error classifying screen {structure_str}: {e}")
                error_result = {
                    "screen_id": structure_str,
                    "screen_type": "error",
                    "screen_label": f"Error: {structure_str}",
                    "has_navigation": False,
                    "interactive_elements_count": 0,
                    "confidence": 0,
                    "error": f"Error during classification: {str(e)}",
                }
                screen_classification_results[structure_str] = error_result

                _inject_classification_into_graph(
                    graph, navigation_data, structure_str, error_result
                )

        if excluded_count > 0:
            logger.info(
                f"Excluded {excluded_count} outside-app states from screen classification"
            )

    # Finalize homepage detection and persist classifications
    screen_classifier.finalize_homepage()
    # Save screen classifications (skip in --no-llm mode to keep exploration folder clean)
    if openai_key or gemini_key:
        screen_classification_path = os.path.join(run_dir, "screen_classifications.json")
        try:
            screen_classifier.save_classifications(screen_classification_path)
            logger.info(f"Saved screen classifications to {screen_classification_path}")
        except Exception as e:
            logger.error(f"Error saving screen classifications: {e}")

    nav_analysis = None
    if graph:
        nav_analysis = analyze_navigation_paths(graph, screen_classifier)
        logger.info(
            f"Analyzed navigation: {nav_analysis['num_screens']} screens, "
            f"{nav_analysis['num_transitions']} transitions"
        )

        homepage_id = screen_classifier.get_homepage()
        navigation_data["homepage"] = {
            "screen_id": homepage_id,
            "screen_type": (
                screen_classification_results.get(homepage_id, {}).get(
                    "screen_type", "unknown"
                )
                if homepage_id
                else None
            ),
        }

        # Enrich every nav-graph node with its screen_classification +
        # screen_analysis sub-objects so the Navigation tab's renderer can
        # colour nodes by screen_type and the detail pane can show the
        # homepage / confidence / label without a second lookup. Without
        # this join the JS falls back to a generic amber "general" colour
        # the fact that login + settings + form screens were detected).
        for node in navigation_data.get("nodes", []):
            struct = node.get("structure_str")
            sc = screen_classification_results.get(struct) if struct else None
            if sc:
                node["screen_classification"] = sc
                node["screen_analysis"] = {
                    "is_homepage": bool(sc.get("is_homepage")) or struct == homepage_id,
                    "final_label": sc.get("screen_label"),
                    "final_confidence": sc.get("confidence"),
                }

    phase_timer.stop("screen_classification")


    # 5. Run quality metrics analysis (5 general dimensions)

    phase_timer.start("quality_metrics_llm")
    quality_results = None
    if not openai_key and not gemini_key:
        logger.info("No LLM keys provided (--no-llm mode) — skipping quality metrics analysis")
    else:
        logger.info("Running quality metrics analysis...")
        try:
            skip_verify = os.environ.get("SKIP_LLM_VERIFICATION", "").lower() in ("1", "true", "yes")
            quality_analyzer = QualityMetricsAnalyzer(
                output_dir=output_dir,
                run_dir=run_dir,
                app_category=app_category,
                openai_key=openai_key,
                gemini_key=gemini_key,
                device_density_dpi=device_density_dpi,
                skip_llm_verification=skip_verify,
                usage_tracker=primary_tracker,
                max_screens=max_screens,
                gemini_model=gemini_model,
            )
            quality_results = quality_analyzer.analyze(model=model)
            logger.info(
                f"Quality analysis complete. Overall score: "
                f"{quality_results.get('overall_score', 0):.1f} "
                f"({quality_results.get('quality_band', 'N/A')})"
            )

            # Perform statistical analysis on quality metric scores
            if quality_results and "metrics" in quality_results:
                metrics = quality_results["metrics"]
                scores = {
                    metric_name: metric_data.get("score")
                    for metric_name, metric_data in metrics.items()
                    if isinstance(metric_data, dict)
                    and isinstance(metric_data.get("score"), (int, float))
                }

                if scores:
                    analyzer = StatisticalAnalyzer()
                    statistics = analyzer.calculate_statistics(scores)
                    quality_results["statistics"] = statistics
                    logger.info("Statistical analysis of quality metrics complete")

        except Exception as e:
            logger.error(f"Error running quality metrics: {e}")
    phase_timer.stop("quality_metrics_llm")


    # 6. Color analysis per screenshot

    phase_timer.start("color_analysis")
    analysis_results = []
    for i, screenshot in enumerate(screenshots):
        logger.info(
            f"Analyzing screenshot {i + 1}/{len(screenshots)}: "
            f"{os.path.basename(screenshot['path'])}"
        )
        try:
            result = analyze_screenshot(screenshot, n_colors, output_dir)
            if result:
                # Attach screen classification data if available
                structure_str = screenshot.get("structure_str")
                if structure_str and structure_str in screen_classification_results:
                    result["screen_classification"] = screen_classification_results[
                        structure_str
                    ]
                analysis_results.append(result)
            else:
                logger.warning(f"Failed to analyze colors for {screenshot['path']}")
        except Exception as e:
            logger.error(f"Error processing image {screenshot}: {e}")

    app_scores = None
    if analysis_results:
        app_scores = calculate_app_scores(analysis_results)

    # Enrich app_scores with quality metric data when available
    if quality_results and app_scores:
        if "metrics" in quality_results:
            qm = quality_results["metrics"]
            vd_score = (qm.get("visual_design") or {}).get("score")
            if vd_score is not None:
                app_scores["color_consistency_score"] = vd_score
            else:
                app_scores["color_consistency_score"] = 0

            accessibility_score = (qm.get("accessibility") or {}).get("score")
            if accessibility_score is not None:
                app_scores["accessibility_score"] = accessibility_score
            else:
                app_scores["accessibility_score"] = 0

            # Pass LLM palette_diversity sub-score through
            vd = qm.get("visual_design", {})
            raw_resp = vd.get("raw_response")
            if isinstance(raw_resp, dict):
                pd_score = raw_resp.get("palette_diversity")
                if pd_score is not None:
                    app_scores["llm_palette_diversity"] = pd_score
        else:
            app_scores["color_consistency_score"] = 0
            app_scores["accessibility_score"] = 0
    elif app_scores:
        app_scores["color_consistency_score"] = 0
        app_scores["accessibility_score"] = 0
        logger.warning("No quality results available, defaulting scores to 0")
    phase_timer.stop("color_analysis")


    # 7. Prepare analysis timing metrics

    analysis_end_time = datetime.now()
    analysis_duration = (analysis_end_time - analysis_start_time).total_seconds()

    # Resolve model identifiers for the data-bank-shape ``models`` block.
    # --model flag selects primary provider; scanner + weights models are
    # independent constants that do not vary with --model.
    if model == "gemini":
        primary_vision_id = gemini_model or DEFAULT_GEMINI_VISION_MODEL
        primary_text_id = gemini_model or DEFAULT_GEMINI_VISION_MODEL
        provider_primary = "gemini"
    else:
        primary_vision_id = DEFAULT_GPT_VISION_MODEL
        primary_text_id = DEFAULT_GPT_TEXT_MODEL
        provider_primary = "openai"

    analysis_metrics = {
        "analysis_start_time": analysis_start_time.isoformat(),
        "analysis_end_time": analysis_end_time.isoformat(),
        "analysis_duration_seconds": analysis_duration,
        "screens_analyzed": len(screen_classification_results),
        "homepage_screen": screen_classifier.get_homepage(),
        "app_category": app_category,
        "model_used": model,
        "quality_score": (
            quality_results.get("overall_score") if quality_results else None
        ),
        "quality_band": (
            quality_results.get("quality_band") if quality_results else None
        ),
        "timing_breakdown": phase_timer.as_dict(),
        "usage_primary": primary_tracker.as_dict(),
        "usage_scanner": scanner_tracker.as_dict(),
        "models": {
            "primary_vision": primary_vision_id,
            "primary_text": primary_text_id,
            "scanner_judge": JUDGE_MODEL,
            "weights": WEIGHTS_MODEL,
            "provider_primary": provider_primary,
        },
    }


    # 7b. Scanner Comparison (if --scanner provided)

    scanner_comparison_results = None
    if scanner_dir and os.path.isdir(scanner_dir):
        phase_timer.start("scanner_comparison")
        try:
            from app_judge.models.scanner_comparison import run_scanner_comparison
            # quality_metrics.json was written to run_dir by QualityMetricsAnalyzer
            qm_path = os.path.join(run_dir, "quality_metrics.json")
            if os.path.isfile(qm_path):
                logger.info(f"Running Scanner comparison with: {scanner_dir}")
                scanner_comparison_results = run_scanner_comparison(
                    quality_metrics_path=qm_path,
                    scanner_dir=scanner_dir,
                    exploration_dir=output_dir,
                    run_dir=run_dir,
                    usage_tracker=scanner_tracker,
                )
                if scanner_comparison_results and scanner_comparison_results.get("error"):
                    logger.warning(f"Scanner comparison error: {scanner_comparison_results['error']}")
                    scanner_comparison_results = None
            else:
                logger.warning("quality_metrics.json not found, skipping Scanner comparison")
        except Exception as e:
            logger.error(f"Scanner comparison failed: {e}")
        phase_timer.stop("scanner_comparison")
    elif scanner_dir:
        logger.warning(f"Scanner directory not found: {scanner_dir}")


    # 7c. Play Store Comparison (automatic, needs google-play-scraper)

    playstore_results = None
    if not openai_key and not gemini_key:
        logger.info("Skipping Play Store comparison (--no-llm mode)")
    else:
        # Redirect Play Store logs to the run directory and keep the main
        # analysis log focused on pipeline progress.
        _ps_log_path = os.path.join(run_dir, "debug_playstore.log")
        _ps_fh = logging.FileHandler(_ps_log_path, mode='w')
        _ps_fh.setLevel(logging.DEBUG)
        _ps_fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        _ps_logger = logging.getLogger("app_judge.utils.playstore_scraper")
        _ps_logger.addHandler(_ps_fh)
        _ps_logger.setLevel(logging.DEBUG)
        _ps_logger.propagate = False
        try:
            from app_judge.utils.playstore_scraper import (
                scrape_app_metadata, scrape_reviews, match_reviews_to_findings
            )
            package_name = utg_data.get("app_package", "")
            if package_name:
                # Shared Play Store cache - data_bank/playstore_cache/ survives
                # across runs so scrape_app_metadata / scrape_reviews reuse
                # cached JSON instead of re-hitting the Play Store API.
                cache_dir = PLAYSTORE_CACHE_DIR
                logger.info(f"Fetching Play Store data for {package_name}...")
                phase_timer.start("playstore_fetch")
                metadata = scrape_app_metadata(package_name, cache_dir=cache_dir)
                reviews_data = scrape_reviews(package_name, count=400, cache_dir=cache_dir)
                phase_timer.stop("playstore_fetch")

                # Log to debug file only
                ps_logger = logging.getLogger("app_judge.utils.playstore_scraper")
                ps_logger.info(f"Scraped {len(reviews_data)} reviews for {package_name}")
                if not reviews_data:
                    ps_logger.warning("No reviews retrieved — check package name and internet")

                if metadata and quality_results:
                    # Get LLM analyzer for review classification
                    review_llm = None
                    if openai_key:
                        try:
                            from app_judge.utils.llm_analyzer import LLMAnalyzer
                            review_llm = LLMAnalyzer(openai_api_key=openai_key, usage_tracker=primary_tracker)
                            if not review_llm.gpt_available:
                                ps_logger.warning("LLM not available for reviews — keyword fallback")
                                review_llm = None
                        except Exception as e:
                            ps_logger.warning(f"LLM init failed for reviews: {e}")

                    exploration_data = {}
                    logcat_path = os.path.join(output_dir, "logcat.txt")
                    if os.path.exists(logcat_path):
                        crashes = []
                        try:
                            with open(logcat_path, "r", encoding="utf-8", errors="ignore") as lf:
                                for line in lf:
                                    if "FATAL EXCEPTION" in line or "ANR in" in line:
                                        crashes.append(line.strip()[:200])
                            if crashes:
                                exploration_data["crashes"] = crashes
                                ps_logger.info(f"Found {len(crashes)} crash/ANR events in logcat")
                        except Exception:
                            pass

                    phase_timer.start("playstore_llm_match")
                    review_matches = match_reviews_to_findings(
                        quality_results, reviews_data,
                        llm_analyzer=review_llm,
                        exploration_data=exploration_data)
                    phase_timer.stop("playstore_llm_match")
                    playstore_results = {
                        "metadata": metadata,
                        "review_analysis": review_matches,
                        "aj_overall_score": quality_results.get("overall_score"),
                        "playstore_rating": metadata.get("rating"),
                    }
                    # Persist review matching as a reusable run artefact.
                    try:
                        ps_path = os.path.join(run_dir, "playstore_results.json")
                        with open(ps_path, "w", encoding="utf-8") as f:
                            json.dump(playstore_results, f, indent=2, default=str)
                    except Exception as e:
                        logger.warning(f"Could not save playstore_results.json: {e}")
                    corr = review_matches.get('corroborated_categories', 0)
                    classified = review_matches.get(
                        'total_verified',
                        review_matches.get('total_classified', 0),
                    )
                    logger.info(f"Play Store: {classified} reviews classified, {corr} categories corroborated "
                                f"(details in debug_playstore.log)")
            else:
                logger.info("No package name found — skipping Play Store comparison")
        except ImportError:
            logger.info("google-play-scraper not installed — skipping Play Store comparison")
        except Exception as e:
            logger.warning(f"Play Store comparison failed: {e}")


    # 8. Generate HTML report

    if not generate_report:
        logger.info("Report generation skipped (generate_report=False)")
        return None

    if not analysis_results:
        logger.error("No analysis results to report")
        return None

    # Refresh analysis_metrics so the final report and any downstream
    # consumers see the post-scanner/post-playstore tracker + timer state.
    # report_generation time is not yet in timing_breakdown; the data-bank
    # record assembled after analyze_app returns will include it.
    analysis_metrics["timing_breakdown"] = phase_timer.as_dict()
    analysis_metrics["usage_primary"] = primary_tracker.as_dict()
    analysis_metrics["usage_scanner"] = scanner_tracker.as_dict()

    phase_timer.start("report_generation")
    try:
        from app_judge.views.report_generator import generate_html_report

        # Derive a human-readable app name, preferring explicit names over
        # package-name heuristic
        app_name = (
            utg_data.get("app_name")
            or utg_data.get("app_label")
            or _package_to_name(utg_data.get("app_package", ""))
            or app_category
        )

        # Rewrite navigation-node image srcs from exploration-relative
        # ("states/…") to run_dir-relative ("../../output/<app>_exploration/
        # states/…") so the HTML's <img> tags resolve from its new location
        # under analysis_runs/<run_id>/ instead of looking for a states/
        # folder that only exists inside the read-only exploration dir.
        # Done here - after the server-side classification loop that joins
        # node.image with output_dir - so that earlier consumers still see
        # the exploration-relative form they expect.
        if navigation_data and navigation_data.get("nodes"):
            for n in navigation_data["nodes"]:
                img = n.get("image")
                if not img or not isinstance(img, str):
                    continue
                abs_src = os.path.join(output_dir, img)
                n["image"] = os.path.relpath(abs_src, run_dir).replace(os.sep, "/")

        # Same rewrite for colour-analysis thumbnails and scanner issue
        # overlays. Relative paths work across WSL, Windows and browser views.
        def _to_run_rel(p):
            if not p or not isinstance(p, str) or p.startswith(("data:", "http:", "https:")):
                return p
            if not os.path.isabs(p):
                return p.replace(os.sep, "/")
            return os.path.relpath(p, run_dir).replace(os.sep, "/")

        for r in analysis_results or []:
            if isinstance(r, dict):
                if "path" in r:
                    r["path"] = _to_run_rel(r.get("path"))
                if "screenshot_path" in r:
                    r["screenshot_path"] = _to_run_rel(r.get("screenshot_path"))
                if "screenshot_web" in r:
                    r["screenshot_web"] = _to_run_rel(r.get("screenshot_web"))

        if quality_results:
            for issue in quality_results.get("scanner_all_issues", []) or []:
                if isinstance(issue, dict):
                    for k in ("screenshot_path", "annotated_path", "image_path"):
                        if k in issue:
                            issue[k] = _to_run_rel(issue.get(k))

        report_data = generate_html_report(
            analysis_results,
            output_dir,
            utg_data,
            navigation_data,
            quality_results,
            app_scores,
            app_name,
            exploration_metrics,
            analysis_metrics,
            scanner_comparison_results=scanner_comparison_results,
            playstore_results=playstore_results,
        )

        # Write the report into run_dir (analysis_runs/<run_id>/). Navigation
        # node image srcs were rewritten above to be run_dir-relative (e.g.
        # ``../../output/<app>_exploration/states/<x>.png``) so the HTML's
        # <img> tags resolve against its new location instead of looking in a
        # nonexistent run_dir/states/. Exploration artefacts themselves are
        # untouched; we only change how the report points at them.
        # In --no-llm mode use a distinct filename (<run_id>_navigation.html).
        # ``run_id`` is always the folder-slug ("wikipedia" / "wikipedia_2");
        # avoids clashing with ``app_name`` which was overwritten above by the
        # display-name lookup (e.g. capital-W "Wikipedia") for human-facing text.
        no_llm_mode = not openai_key and not gemini_key
        if no_llm_mode:
            report_path = os.path.join(run_dir, f"{run_id}_navigation.html")
        else:
            report_path = os.path.join(run_dir, report_data["filename"])

        with open(report_path, "w", encoding="utf-8") as f:
            f.write(report_data["html"])

        # Copy CSS/JS resources to report directory
        _copy_report_resources(report_data, os.path.dirname(report_path))

        logger.info(f"Generated report: {report_path}")
        phase_timer.stop("report_generation")
        # Persist a full, validated run record in the data bank. This record is
        # the source for RQ1/RQ2/RQ3 analysis in the Evaluation chapter. Writes go to
        # ``<repo>/data_bank/runs/<app>__run<N>__<model>.json`` atomically
        # (tempfile + os.replace); the per-app rollup and global index are
        # rebuilt from the runs directory in the same call.
        analysis_end_ts = datetime.now()
        # ``app_name`` was overwritten above with the display name ("Wikipedia")
        # the data-bank record's ``app`` field matches ``run_id`` semantics
        # (both are lowercase slugs). Display name only belongs in the HTML.
        app_slug = derive_app_name(output_dir)
        record = _build_data_bank_record(
            app_name=app_slug,
            run_id=run_id,
            run_number=run_number,
            app_category=app_category,
            model_flag=model,
            analysis_start_time=analysis_start_time,
            analysis_end_time=analysis_end_ts,
            phase_timer=phase_timer,
            primary_tracker=primary_tracker,
            scanner_tracker=scanner_tracker,
            analysis_metrics=analysis_metrics,
            quality_results=quality_results,
            scanner_comparison_results=scanner_comparison_results,
            playstore_results=playstore_results,
            exploration_dir=output_dir,
            run_dir=run_dir,
            report_path=report_path,
            sweep_id=sweep_id,
            sweep_label=sweep_label,
        )
        try:
            data_bank_base = resolve_repo_rooted(output_dir, DATA_BANK_DIR)
            bank_path = write_run(record, base_dir=data_bank_base)
            logger.info(f"Data bank record written: {bank_path}")
        except Exception as e:
            logger.warning(f"Could not persist data-bank record: {e}")
        return report_path

    except Exception as e:
        logger.error(f"Error generating report: {e}")
        return None
    finally:
        # Idempotent: PhaseTimer.stop silently ignores a second call.
        phase_timer.stop("report_generation")



# Internal helpers



def _package_to_name(package: str) -> str:
    """Convert 'com.example.myapp' to 'Myapp'. Returns '' if no useful name."""
    if not package:
        return ""
    last = package.split(".")[-1]
    if not last or last in ("app", "android", "main", ""):
        parts = package.split(".")
        last = parts[-2] if len(parts) >= 2 else last
    return last.replace("_", " ").replace("-", " ").title() if last else ""


def _build_data_bank_record(
    *,
    app_name: str,
    run_id: str,
    run_number: int,
    app_category: str,
    model_flag: str,
    analysis_start_time: datetime,
    analysis_end_time: datetime,
    phase_timer: "PhaseTimer",
    primary_tracker: "UsageAccumulator",
    scanner_tracker: "UsageAccumulator",
    analysis_metrics: dict,
    quality_results,
    scanner_comparison_results,
    playstore_results,
    exploration_dir: str,
    run_dir: str,
    report_path: Optional[str],
    sweep_id: Optional[str] = None,
    sweep_label: Optional[str] = None,
) -> dict:
    """Assemble the schema-v1 data-bank record for this run.

    The record is the authoritative per-run artefact the Evaluation chapter
    will consume. Fields are populated defensively — optional blocks (scanner,
    playstore) are always present with a ``provided`` / ``fetched`` flag so
    pandas rollups can distinguish "didn't run" from "ran and found zero".

    Must pass ``app_judge.data_bank.validate`` or ``write_run`` will raise.
    """
    duration = (analysis_end_time - analysis_start_time).total_seconds()

    models_block = dict(analysis_metrics.get("models", {}))
    if scanner_comparison_results:
        # Prefer the effective judge model the scanner comparison actually
        # used (may differ from default JUDGE_MODEL if a caller overrode it).
        effective_judge = scanner_comparison_results.get("model_used")
        if effective_judge:
            models_block["scanner_judge"] = effective_judge

    programmatic_count = None
    llm_verified_count = None
    if isinstance(quality_results, dict):
        scanner_all = quality_results.get("scanner_all_issues") or []
        programmatic_count = len(scanner_all)
        llm_verified_count = sum(
            1 for i in scanner_all if isinstance(i, dict) and i.get("llm_verified")
        )

    counts_block = {
        "screens_analyzed": analysis_metrics.get("screens_analyzed"),
        "homepage_screen": analysis_metrics.get("homepage_screen"),
        "programmatic_issues_count": programmatic_count,
        "llm_verified_issues_count": llm_verified_count,
    }

    quality_block = None
    if isinstance(quality_results, dict):
        per_dim = {}
        for dim_name, dim_data in (quality_results.get("metrics") or {}).items():
            if isinstance(dim_data, dict) and dim_data.get("score") is not None:
                per_dim[dim_name] = dim_data.get("score")
        quality_block = {
            **per_dim,
            "overall_score": quality_results.get("overall_score"),
            "quality_band": quality_results.get("quality_band"),
            "dimension_weights": quality_results.get("llm_weights"),
        }

    # --- scanner block (conditional) ---
    if scanner_comparison_results and not scanner_comparison_results.get("error"):
        s = scanner_comparison_results.get("summary", {})
        scanner_block = {
            "provided": True,
            "precision": s.get("precision"),
            "recall": s.get("recall"),
            "f1": s.get("f1"),
            "precision_shared": s.get("precision_shared"),
            "recall_shared": s.get("recall_shared"),
            "f1_shared": s.get("f1_shared"),
            "true_positives": s.get("true_positives"),
            "false_positives": s.get("false_positives"),
            "false_negatives": s.get("false_negatives"),
            "total_aj_issues": s.get("total_aj_issues"),
            "total_scanner_issues": s.get("total_scanner_issues"),
            "shared_screens": s.get("shared_screens"),
            "aj_only_screens": s.get("aj_only_screens"),
            "scanner_only_screens": s.get("scanner_only_screens"),
            "aj_issues_on_unshared": s.get("aj_issues_on_unshared"),
            "scanner_issues_on_unshared": s.get("scanner_issues_on_unshared"),
            "aj_only_findings": s.get("aj_only_findings"),
            "scanner_only_findings": s.get("scanner_only_findings"),
            "per_check_counts": s.get("per_check_counts", {}),
        }
    else:
        scanner_block = {"provided": False}

    if playstore_results:
        md = playstore_results.get("metadata") or {}
        ra = playstore_results.get("review_analysis") or {}
        playstore_block = {
            "fetched": True,
            "package_name": md.get("package_name") or md.get("appId"),
            "rating": md.get("rating") or playstore_results.get("playstore_rating"),
            "review_count": md.get("review_count") or md.get("reviews"),
            "installs": md.get("installs"),
            "category": md.get("category") or md.get("genre"),
            "developer": md.get("developer"),
            "reviews_fetched": ra.get("total_reviews_analysed") or ra.get("total_classified"),
            "score_distribution": md.get("score_distribution") or md.get("histogram"),
            "matched_findings_count": ra.get("total_verified") or ra.get("total_classified"),
            "corroborated_categories": ra.get("corroborated_categories"),
            "aj_overall_score": playstore_results.get("aj_overall_score"),
        }
    else:
        playstore_block = {"fetched": False}

    return {
        "schema_version": SCHEMA_VERSION,
        "app": app_name,
        "run_number": run_number,
        "run_id": run_id,
        "sweep_id": sweep_id,
        "sweep_label": sweep_label,
        "app_category": app_category,
        "model_used": model_flag,
        "timestamp_start": analysis_start_time.isoformat(),
        "timestamp_end": analysis_end_time.isoformat(),
        "duration_seconds": duration,
        "models": models_block,
        "counts": counts_block,
        "quality_scores": quality_block,
        "scanner": scanner_block,
        "playstore": playstore_block,
        "usage_primary": primary_tracker.as_dict(),
        "usage_scanner": scanner_tracker.as_dict(),
        "timing_breakdown": phase_timer.as_dict(),
        "paths": {
            "exploration_dir": exploration_dir,
            "run_dir": run_dir,
            "report_html": report_path,
            "quality_metrics_json": os.path.join(run_dir, "quality_metrics.json"),
            "comparison_results_json": (
                os.path.join(run_dir, "comparison_results.json")
                if scanner_comparison_results else None
            ),
        },
    }


def _inject_classification_into_graph(
    graph, navigation_data, structure_str, result
):
    """Inject screen classification results into both the NetworkX graph and
    the navigation_data node list so downstream consumers see the data."""
    classification_payload = {
        "screen_type": result.get("screen_type"),
        "screen_label": result.get("screen_label"),
        "has_navigation": result.get("has_navigation"),
        "interactive_elements_count": result.get("interactive_elements_count"),
        "confidence": result.get("confidence"),
        "error": result.get("error"),
    }

    if graph and structure_str in graph:
        graph.nodes[structure_str]["screen_classification"] = classification_payload

    if navigation_data:
        for node_data in navigation_data.get("nodes", []):
            if node_data.get("structure_str") == structure_str:
                node_data["screen_classification"] = classification_payload


def _copy_report_resources(report_data, output_dir):
    """Copy CSS, JS and other resource files referenced by the HTML report."""
    if "resources" not in report_data:
        return

    resources = report_data["resources"]

    if "css" in resources:
        css_dir = os.path.join(output_dir, "css")
        os.makedirs(css_dir, exist_ok=True)
        for css_file, css_content in resources["css"].items():
            css_path = os.path.join(css_dir, css_file)
            try:
                with open(css_path, "w", encoding="utf-8") as f:
                    f.write(css_content)
            except Exception as e:
                logger.error(f"Error writing CSS file {css_file}: {e}")

    # Copy resource files from source paths (e.g. droidbot/resources/stylesheets/)
    if "files" in resources:
        for dest_rel_path, src_path in resources["files"].items():
            full_dest_path = os.path.join(output_dir, dest_rel_path)
            dest_dir = os.path.dirname(full_dest_path)
            os.makedirs(dest_dir, exist_ok=True)

            try:
                if os.path.exists(src_path):
                    shutil.copy2(src_path, full_dest_path)
                    logger.info(f"Copied {os.path.basename(src_path)} successfully")
                else:
                    logger.warning(f"Source file not found: {src_path}")
            except Exception as e:
                logger.error(f"Error copying {src_path}: {e}")
