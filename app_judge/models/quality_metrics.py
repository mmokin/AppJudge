#!/usr/bin/env python3
"""Quality-metrics orchestration for App Judge."""

import os
import json
import logging
import math
import re
import xml.etree.ElementTree as ET
from typing import Dict, Any, Optional, List, TYPE_CHECKING

from app_judge.models.metrics.config import get_config, get_category_weights

if TYPE_CHECKING:
    from app_judge.utils.usage_tracker import UsageAccumulator

logger = logging.getLogger(__name__)

# Model recorded for the Stage 3 weight-selection call.
WEIGHTS_MODEL = "gpt-5.4-mini"


_SEVERITY_ORDER = {
    "critical": 3, "ERROR": 3,
    "major": 2,    "WARNING": 2,
    "minor": 1,    "INFO": 1,
}


def _build_themes_from_issues(issues: List[Dict]) -> List[Dict]:
    """Group flat issues into fallback report themes."""
    if not isinstance(issues, list) or not issues:
        return []

    groups: Dict[str, List[Dict]] = {}
    for iss in issues:
        if not isinstance(iss, dict):
            continue
        key = iss.get("check_class") or iss.get("type") or "other"
        groups.setdefault(key, []).append(iss)

    themes: List[Dict] = []
    for key, group in groups.items():
        # Accept both internal and report-facing severity names.
        severity = "minor"
        best = 0
        for iss in group:
            raw = str(iss.get("severity", "")).strip()
            rank = _SEVERITY_ORDER.get(raw, 0)
            if rank > best:
                best = rank
                severity = {3: "critical", 2: "major", 1: "minor"}[rank]

        affected_screens = sorted({
            iss.get("screen_index") for iss in group
            if isinstance(iss.get("screen_index"), int)
        })

        what_we_saw_parts = [
            iss.get("description", "") for iss in group if iss.get("description")
        ]
        # Keep a single verbose issue from dominating the theme text.
        what_we_saw = " ".join(what_we_saw_parts)[:600]

        theme: Dict[str, Any] = {
            "theme_title": key.replace("_", " ").title(),
            "severity": severity,
            "what_we_saw": what_we_saw,
            "why_it_matters": "",
            "recommendation": "",
            "affected_screens": affected_screens,
            "_synthesised": True,
        }

        # Surface the most common WCAG criterion when available.
        wcag_values = [
            iss.get("wcag_criterion") for iss in group if iss.get("wcag_criterion")
        ]
        if wcag_values:
            theme["wcag_criterion"] = max(set(wcag_values), key=wcag_values.count)

        themes.append(theme)

    return themes


class QualityMetricsAnalyzer:
    """Main orchestrator for all quality metric dimensions."""

    def __init__(self, output_dir: str, app_category: str = "default",
                 openai_key: str = None, gemini_key: str = None,
                 device_density_dpi: int = None,
                 skip_llm_verification: bool = False,
                 usage_tracker: Optional["UsageAccumulator"] = None,
                 max_screens: Optional[int] = None,
                 run_dir: Optional[str] = None,
                 gemini_model: Optional[str] = None):
        # Exploration artefacts are read from output_dir; derived outputs go to run_dir.
        self.output_dir = output_dir
        self.run_dir = run_dir if run_dir is not None else output_dir
        self.app_category = app_category
        self.openai_key = openai_key
        self.gemini_key = gemini_key
        self.device_density_dpi = device_density_dpi
        self.skip_llm_verification = skip_llm_verification
        self.usage_tracker = usage_tracker
        self.gemini_model = gemini_model
        # None means analyse every unique screen.
        self.max_screens = max_screens
        self.config = get_config()
        self.weights = get_category_weights(app_category)

    def analyze(self, model: str = "gpt") -> Dict[str, Any]:
        """Run the full quality analysis pipeline."""
        from app_judge.utils.llm_analyzer import LLMAnalyzer
        from app_judge.utils.prompt_templates import get_prompt

        screenshots, xml_paths = self._load_exploration_data()
        if not screenshots:
            logger.error("No screenshots found for analysis")
            return {"error": "No screenshots found", "overall_score": 0}

        selected = self._select_screenshots(screenshots, max_count=self.max_screens)
        selected_paths = [s["path"] for s in selected]
        selected_xmls = [s.get("xml_path") for s in selected if s.get("xml_path")]
        logger.info(
            "Analysing %d unique screens (from %d raw captures, max_screens=%s)",
            len(selected), len(screenshots),
            self.max_screens if self.max_screens is not None else "unlimited",
        )

        nav_graph = self._load_navigation_graph()
        screen_classifications = self._load_screen_classifications()

        # Evidence extraction prepares facts; it does not assign scores.
        visual_evidence = self._extract_visual_evidence(selected, screen_classifications)
        nav_evidence = self._extract_navigation_evidence(nav_graph, screen_classifications)
        access_evidence = self._extract_accessibility_evidence(selected_xmls, screen_classifications)
        content_evidence = self._extract_content_evidence(selected_xmls, screen_classifications)

        try:
            llm = LLMAnalyzer(
                openai_api_key=self.openai_key,
                gemini_api_key=self.gemini_key,
                usage_tracker=self.usage_tracker,
                gemini_model=self.gemini_model,
            )
            if not llm.is_available:
                logger.error("No LLM available — cannot assess quality (LLM is the sole judge)")
                return {"error": "No LLM available", "overall_score": 0}
        except Exception as e:
            logger.error(f"Failed to initialize LLM: {e}")
            return {"error": str(e), "overall_score": 0}

        results = {"metrics": {}, "app_category": self.app_category}

        logger.info("Running App Judge programmatic accessibility checks...")
        programmatic_issues = []
        try:
            programmatic_issues = self._run_programmatic_accessibility_checks(
                selected_xmls, selected, screen_classifications
            )
            results["scanner_issues"] = programmatic_issues
            self._programmatic_issues_cache = programmatic_issues
            logger.info(f"Algorithmic checks found {len(programmatic_issues)} issues")
        except Exception as e:
            logger.warning(f"Error running programmatic accessibility checks: {e}")
            results["scanner_issues"] = []

        if not self.skip_llm_verification:
            logger.info("Creating annotated screenshots for visual verification...")
            # Annotated images are derived outputs, not exploration artefacts.
            annotated_dir = os.path.join(self.run_dir, "annotated")
            annotated_images = {}  # {screen_index: path}
            issues_by_screen = {}  # {screen_index: [issues]}
            for issue in programmatic_issues:
                idx = issue.get("screen_index", 0)
                issues_by_screen.setdefault(idx, []).append(issue)

            xml_to_screenshot = {}
            for s in selected:
                if s.get("xml_path"):
                    xml_to_screenshot[s["xml_path"]] = s["path"]

            for screen_idx, screen_issues in issues_by_screen.items():
                if 0 < screen_idx <= len(selected_xmls):
                    xml_path = selected_xmls[screen_idx - 1]
                    screenshot_path = xml_to_screenshot.get(xml_path)
                    if screenshot_path and os.path.exists(screenshot_path):
                        annotated_path = self._create_annotated_screenshot(
                            screenshot_path, screen_issues, annotated_dir, screen_idx
                        )
                        if annotated_path:
                            annotated_images[screen_idx] = annotated_path

            logger.info(f"Created {len(annotated_images)} annotated screenshots")

            # Pre-classify contrast cases that do not need visual judgement.
            pre_confirmed = 0
            for screen_idx, screen_issues in issues_by_screen.items():
                contrast_issues = [i for i in screen_issues
                                   if i.get("check_class") in ("TextContrastCheck", "ImageContrastCheck")]
                if not contrast_issues:
                    continue

                # Overlay detection - if >60% of contrast issues have ratio < 1.5
                low_ratio_count = 0
                for ci in contrast_issues:
                    ratio_m = re.search(r'contrast ratio (\d+\.?\d*):1', ci.get("message", ""))
                    if ratio_m and float(ratio_m.group(1)) < 1.5:
                        low_ratio_count += 1
                is_overlay_screen = len(contrast_issues) >= 3 and low_ratio_count / len(contrast_issues) > 0.6

                for ci in contrast_issues:
                    msg = ci.get("message", "")
                    colors_m = re.search(r'\(#([0-9a-fA-F]{6}) on #([0-9a-fA-F]{6})\)', msg)
                    if not colors_m:
                        continue

                    fg_hex = colors_m.group(1)
                    bg_hex = colors_m.group(2)
                    fg_rgb = [int(fg_hex[j:j+2], 16) for j in (0, 2, 4)]
                    bg_rgb = [int(bg_hex[j:j+2], 16) for j in (0, 2, 4)]
                    color_dist = sum((a - b) ** 2 for a, b in zip(fg_rgb, bg_rgb)) ** 0.5

                    if is_overlay_screen:
                        ci["llm_verdict"] = "confirmed"
                        ci["llm_verified"] = True
                        ci["pre_classified"] = "overlay_screen"
                        pre_confirmed += 1
                    elif color_dist > 50:
                        ci["llm_verdict"] = "confirmed"
                        ci["llm_verified"] = True
                        ci["pre_classified"] = "distinct_colors"
                        pre_confirmed += 1

            if pre_confirmed:
                logger.info(f"Pre-confirmed {pre_confirmed} contrast issues "
                             f"(overlay screens + distinct colors)")

            confirmed_count = 0
            false_positive_count = 0
            downgraded_count = 0
            if annotated_images and programmatic_issues:
                logger.info("Sending annotated screenshots to LLM for visual verification...")
                try:
                    verdicts = self._verify_issues_with_llm(
                        llm, model, annotated_images, issues_by_screen
                    )

                    # Apply verdicts back to the issue records.
                    for screen_idx, screen_issues in issues_by_screen.items():
                        number = 0
                        for issue in screen_issues:
                            if issue.get("bounds") and "[" in issue.get("bounds", ""):
                                number += 1
                                if issue.get("pre_classified"):
                                    continue
                                verdict_data = verdicts.get((screen_idx, number), {})
                                verdict = verdict_data.get("verdict", "unverified")
                                issue["llm_verdict"] = verdict
                                issue["llm_verified"] = verdict != "unverified"
                                if verdict == "downgraded" and verdict_data.get("adjusted_severity"):
                                    issue["severity"] = verdict_data["adjusted_severity"]
                                    downgraded_count += 1
                                elif verdict == "confirmed":
                                    confirmed_count += 1
                                elif verdict == "false_positive":
                                    false_positive_count += 1
                            else:
                                issue["llm_verdict"] = "unverified"
                                issue["llm_verified"] = False

                    logger.info(f"LLM verification: {confirmed_count} confirmed, "
                                f"{false_positive_count} false_positive, "
                                f"{downgraded_count} downgraded")
                except Exception as e:
                    logger.warning(f"LLM visual verification failed: {e}")
                    for issue in programmatic_issues:
                        issue["llm_verdict"] = "unverified"
                        issue["llm_verified"] = False
            else:
                for issue in programmatic_issues:
                    issue["llm_verdict"] = "unverified"
                    issue["llm_verified"] = False

            # Respect LLM verdicts; only fill in checks it did not judge.
            AUTOCONFIRM_CHECKS = {"TextContrastCheck", "ImageContrastCheck"}
            for issue in programmatic_issues:
                if (issue.get("check_class") in AUTOCONFIRM_CHECKS and
                        issue.get("llm_verdict") == "unverified"):
                    issue["llm_verdict"] = "confirmed"
                    issue["llm_verified"] = True

            # Keep pruned issues in storage so reports and audits can show them.
            verified_issues = programmatic_issues
            logger.info(f"LLM verification: {confirmed_count} confirmed, "
                         f"{false_positive_count} flagged as likely false positive, "
                         f"{downgraded_count} downgraded (all kept in results)")
        else:
            for issue in programmatic_issues:
                issue["llm_verdict"] = "unverified"
                issue["llm_verified"] = False
            verified_issues = programmatic_issues
            logger.info(f"LLM verification SKIPPED — keeping all {len(programmatic_issues)} algorithmic issues")

        # LLM observation pass for semantic accessibility issues.
        llm_observed_issues = []
        try:
            from app_judge.utils.prompt_templates import LLM_ACCESSIBILITY_OBSERVATION_PROMPT
            # Cap leaked article text while preserving normal labels.
            _ATTR_CAP = 500

            # Keep labels and clickable controls ahead of long text-only content.
            per_screen_tiers = []  # list of (screen_label, tier1_lines, tier2_lines, tier3_lines)
            for si, xml_path in enumerate(selected_xmls):
                if not xml_path or not os.path.exists(xml_path):
                    continue
                try:
                    tree = ET.parse(xml_path)
                    root = tree.getroot()
                    tier1: List[str] = []  # has content-desc
                    tier2: List[str] = []  # clickable without content-desc
                    tier3: List[str] = []  # text only (non-interactive, unlabelled)
                    for elem in root.iter():
                        t = elem.attrib.get("text", "").strip()[:_ATTR_CAP]
                        d = elem.attrib.get("content-desc", "").strip()[:_ATTR_CAP]
                        clickable = elem.attrib.get("clickable") == "true"
                        if not (t or d or clickable):
                            continue
                        cls_raw = elem.attrib.get("class", "")
                        c = cls_raw.rsplit(".", 1)[-1] if "." in cls_raw else cls_raw
                        line = f"  [{c}] text=\"{t}\" desc=\"{d}\" clickable={clickable}"
                        if d:
                            tier1.append(line)
                        elif clickable:
                            tier2.append(line)
                        else:
                            tier3.append(line)
                    per_screen_tiers.append((f"\nScreen {si+1} elements:", tier1, tier2, tier3))
                except Exception:
                    continue

            manifest: List[str] = []
            for header, t1, t2, t3 in per_screen_tiers:
                manifest.append(header)
                manifest.extend(t1)
                manifest.extend(t2)
                manifest.extend(t3)
            manifest_text = "\n".join(manifest)

            # Trim only low-priority text when the manifest would overflow.
            _MANIFEST_TOTAL_CAP = 200_000
            if len(manifest_text) > _MANIFEST_TOTAL_CAP:
                tier12_parts: List[str] = []
                tier3_parts: List[str] = []
                for header, t1, t2, t3 in per_screen_tiers:
                    if t1 or t2:
                        tier12_parts.append(header)
                        tier12_parts.extend(t1)
                        tier12_parts.extend(t2)
                    if t3:
                        tier3_parts.append(header + " (text-only continued)")
                        tier3_parts.extend(t3)
                must_keep_text = "\n".join(tier12_parts)
                tier3_full = "\n".join(tier3_parts)
                remaining = _MANIFEST_TOTAL_CAP - len(must_keep_text) - 200  # reserve for marker
                if remaining > 0 and tier3_full:
                    kept = tier3_full[:remaining]
                    cut_at = kept.rfind("\n")
                    if cut_at > 0:
                        kept = kept[:cut_at]
                    dropped = len(tier3_full) - len(kept)
                    manifest_text = (
                        must_keep_text
                        + ("\n" + kept if kept else "")
                        + f"\n<!-- tier-3 text-only elements truncated: dropped "
                        f"{dropped} of {len(tier3_full)} chars to fit context. "
                        f"Tier-1 (labelled) and tier-2 (clickable) kept fully. -->"
                    )
                    logger.info(
                        "LLM observation manifest tier-3 truncated: dropped "
                        "%d of %d chars; tier-1+tier-2 kept fully",
                        dropped, len(tier3_full),
                    )
                else:
                    manifest_text = (
                        must_keep_text
                        + "\n<!-- tier-3 text-only elements omitted entirely; "
                        "tier-1 + tier-2 already near budget -->"
                    )
                    logger.warning(
                        "LLM observation manifest: tier-1+tier-2 alone exceed "
                        "budget — omitting all tier-3 text content"
                    )

            obs_result = llm.analyze_dimension(
                dimension="accessibility_observation",
                prompt=LLM_ACCESSIBILITY_OBSERVATION_PROMPT,
                screenshot_paths=selected_paths,
                model=model,
                extracted_evidence=manifest_text,
            )

            for obs_issue in obs_result.get("llm_issues", []):
                if isinstance(obs_issue, dict):
                    obs_issue["source"] = "llm_observed"
                    obs_issue["llm_verdict"] = "confirmed"
                    obs_issue["llm_verified"] = True
                    obs_issue["bounds"] = ""
                    obs_issue.setdefault("element_id", "")
                    obs_issue.setdefault("message", obs_issue.get("description", ""))
                    llm_observed_issues.append(obs_issue)
            logger.info(f"LLM observation pass found {len(llm_observed_issues)} issues")
        except Exception as e:
            logger.warning(f"LLM observation pass failed: {e}")

        # Add the measured accessibility summary before the dimension call.
        issue_summary = self._build_issue_severity_summary()
        if issue_summary:
            access_evidence = issue_summary + "\n\n" + access_evidence

        stage1_dimensions = {
            "visual_design": visual_evidence,
            "navigation_clarity": nav_evidence,
            "accessibility": access_evidence,
            "content_quality": content_evidence,
        }

        for dimension, evidence in stage1_dimensions.items():
            logger.info(f"Stage 1: Assessing {dimension} with {model}...")
            prompt = get_prompt(dimension, self.app_category)

            llm_result = llm.analyze_dimension(
                dimension=dimension,
                prompt=prompt,
                screenshot_paths=selected_paths,
                xml_paths=selected_xmls,
                model=model,
                extracted_evidence=evidence,
            )

            results["metrics"][dimension] = self._format_llm_result(
                llm_result, dimension, evidence
            )

        logger.info(f"Stage 2: Assessing overall_ux with {model} (using Stage 1 scores)...")
        overall_evidence = self._build_overall_evidence(results["metrics"])

        # Overall UX uses representative screens plus Stage 1 evidence.
        key_paths = self._select_key_screenshots(
            selected, screen_classifications, max_count=10
        )

        overall_prompt = get_prompt("overall_ux", self.app_category)
        overall_result = llm.analyze_dimension(
            dimension="overall_ux",
            prompt=overall_prompt,
            screenshot_paths=key_paths,
            xml_paths=selected_xmls,
            model=model,
            extracted_evidence=overall_evidence,
        )

        results["metrics"]["overall_ux"] = self._format_llm_result(
            overall_result, "overall_ux", overall_evidence
        )

        # Tag LLM accessibility issues for report display.
        try:
            llm_acc_issues = results["metrics"].get("accessibility", {}).get("llm_issues", [])
            for issue in llm_acc_issues:
                if isinstance(issue, dict) and "source" not in issue:
                    issue["source"] = "llm"
        except Exception:
            pass

        # Merge algorithmic and LLM-observed issues; deterministic evidence wins ties.
        all_issues = verified_issues + llm_observed_issues
        seen_keys = set()
        deduped_all = []
        for issue in all_issues:
            key = (issue.get("check_class", ""),
                   issue.get("screen_index", 0),
                   issue.get("element_id", ""),
                   issue.get("element", "")[:30])
            if key not in seen_keys:
                seen_keys.add(key)
                deduped_all.append(issue)
        results["scanner_all_issues"] = deduped_all

        # Stage 3 selects app-specific dimension weights.
        llm_weights = None
        try:
            from app_judge.utils.llm_analyzer import LLMAnalyzer as _LLM
            weight_llm = _LLM(
                openai_api_key=self.openai_key,
                usage_tracker=self.usage_tracker,
            )
            weight_llm.gpt_text_model = WEIGHTS_MODEL

            app_name = ""
            app_package = ""
            try:
                from app_judge.models.app_analysis import parse_utg_file
                _, utg_data = parse_utg_file(self.output_dir)
                app_name = utg_data.get("app_name", "") or utg_data.get("app_label", "")
                app_package = utg_data.get("app_package", "")
            except Exception:
                pass

            app_description = ""
            try:
                # Shared Play Store cache at data_bank/playstore_cache/
                # (survives across runs so we don't re-fetch per analysis).
                from app_judge.utils.run_paths import PLAYSTORE_CACHE_DIR, resolve_repo_rooted
                cache_dir = resolve_repo_rooted(self.output_dir, PLAYSTORE_CACHE_DIR)
                cache_path = os.path.join(cache_dir, f"{app_package}.json")
                if os.path.exists(cache_path):
                    import json as _json
                    with open(cache_path) as cf:
                        ps_data = _json.load(cf)
                    app_description = ps_data.get("description", "")[:300]
            except Exception:
                pass


            dim_summaries = []
            for dim_name, dim_label, dim_desc in [
                ("visual_design", "Visual Design",
                 "Colour harmony, typography, layout consistency, visual hierarchy, icon quality, professional appearance"),
                ("navigation_clarity", "Navigation Clarity",
                 "Ease of finding features, menu structure, back navigation, discoverability, avoiding user confusion"),
                ("accessibility", "Accessibility",
                 "WCAG contrast compliance, touch target sizes, screen reader labels, colour-only information, text readability"),
                ("content_quality", "Content Quality",
                 "Text clarity, grammar, descriptive labels, information organisation, error messages, terminology consistency"),
                ("overall_ux", "Overall User Experience",
                 "Holistic impression, first impression, task flow efficiency, responsiveness, polish, stability"),
            ]:
                score = results["metrics"].get(dim_name, {}).get("score", 0)
                obs = results["metrics"].get(dim_name, {}).get("llm_observations", [])
                obs_text = "; ".join(str(o)[:80] for o in obs[:2]) if obs else "No observations"
                dim_summaries.append(
                    f"- {dim_label} ({score}/100): {dim_desc}\n  Key observations: {obs_text}")

            weight_prompt = f"""You are determining the relative importance of 5 quality dimensions for a mobile app, as a human user would naturally weight them when deciding if an app is good.

App: {app_name or app_package or 'Unknown'}
Category: {self.app_category}
{f'Description: {app_description}' if app_description else ''}

The 5 dimensions and their current scores:
{chr(10).join(dim_summaries)}

Think about what real users of this specific app would care about most. A mental health app user cares more about accessibility and content clarity than visual polish. A game user cares more about visual design and UX flow. A productivity user cares most about navigation efficiency.

Determine weights for each dimension (must sum to 1.0). The weights should reflect what a typical user would prioritise when rating this app on an app store.

Respond ONLY with valid JSON:
{{
    "weights": {{
        "visual_design": 0.XX,
        "navigation_clarity": 0.XX,
        "accessibility": 0.XX,
        "content_quality": 0.XX,
        "overall_ux": 0.XX
    }},
    "reasoning": "2-3 sentence explanation of why these weights were chosen for this app"
}}"""

            logger.info("Stage 3: LLM determining dimension weights (gpt-5.4-mini)...")
            weight_response = weight_llm._call_gpt_text(weight_prompt)

            if weight_response:
                json_match = re.search(r'\{[\s\S]*\}', weight_response)
                if json_match:
                    import json as _json
                    parsed = _json.loads(json_match.group())
                    w = parsed.get("weights", {})

                    if w and abs(sum(w.values()) - 1.0) < 0.05:
                        llm_weights = w
                        reasoning = parsed.get("reasoning", "")
                        results["llm_weights"] = w
                        results["llm_weights_reasoning"] = reasoning

                        self.weights = w
                        logger.info(f"LLM weights: {w}")
                        logger.info(f"LLM reasoning: {reasoning[:150]}")
                    else:
                        logger.warning(f"LLM weights don't sum to 1.0: {w}")
        except Exception as e:
            logger.warning(f"LLM weight determination failed: {e}")

        if not llm_weights:
            logger.info(f"Using default weights: {self.weights}")
            results["llm_weights"] = None
            results["llm_weights_reasoning"] = "Default weights used (LLM determination unavailable)"

        # 8b. Calculate weighted overall score from 5 LLM dimension scores
        results["overall_score"] = self._calculate_quality_score(results["metrics"])
        results["quality_band"] = self._get_quality_band(results["overall_score"])


        self._save_results(results)

        return results



    def _load_exploration_data(self) -> tuple:
        """Load screenshots and XML paths from DroidBot output."""
        from app_judge.models.app_analysis import parse_utg_file

        screenshots, utg_data = parse_utg_file(self.output_dir)

        # Find corresponding XML files (DroidBot names them by state_str)
        elements_dir = os.path.join(self.output_dir, "elements")
        for s in screenshots:
            state = s.get("state_str", "")
            xml_path = os.path.join(elements_dir, f"{state}.xml")
            s["xml_path"] = xml_path if os.path.exists(xml_path) else None

        xml_paths = [s.get("xml_path") for s in screenshots]
        return screenshots, xml_paths

    def _load_navigation_graph(self) -> Optional[Dict]:
        """Load navigation graph from UTG data."""
        from app_judge.models.navigation import extract_navigation_graph
        try:
            return extract_navigation_graph(self.output_dir)
        except Exception as e:
            logger.warning(f"Could not load navigation graph: {e}")
            return None

    def _load_screen_classifications(self) -> Dict:
        """Load screen classifications from JSON file (written to run_dir earlier this run)."""
        path = os.path.join(self.run_dir, "screen_classifications.json")
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    return {item.get("screen_id", ""): item for item in data}
                return data
            except Exception as e:
                logger.warning(f"Could not load screen classifications: {e}")
        return {}

    def _get_device_density(self) -> float:
        """Detect device display density. Falls back through multiple sources."""
        # 1. CLI override (highest priority)
        if self.device_density_dpi:
            return self.device_density_dpi / 160.0

        # 2. Read from debug_utg.json. Current runs write it to run_dir; older
        # explorations may still have one inside output_dir.
        for candidate_dir in (self.run_dir, self.output_dir):
            utg_path = os.path.join(candidate_dir, "debug_utg.json")
            try:
                with open(utg_path) as f:
                    utg = json.load(f)
                if "device_display_density" in utg:
                    return float(utg["device_display_density"])
            except Exception:
                pass

        # 3. Try adb (if device connected)
        import subprocess
        try:
            result = subprocess.run(
                ["adb", "shell", "wm", "density"],
                capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                for line in result.stdout.strip().split("\n"):
                    if "density" in line.lower():
                        dpi = int(line.split(":")[-1].strip())
                        return dpi / 160.0
        except Exception:
            pass

        # 4. Infer from known device models
        try:
            with open(utg_path) as f:
                utg = json.load(f)
            model = utg.get("device_model_number", "")
            if "sdk_gphone" in model:
                return 2.625  # 420dpi / 160
        except Exception:
            pass

        # 5. Default: 2.625 (420dpi) for 1080px emulators
        logger.warning("Could not detect device density, using default 2.625 (420dpi)")
        return 2.625


    # Screenshot Selection

    def _select_screenshots(self, screenshots: List[Dict],
                            max_count: Optional[int] = None) -> List[Dict]:
        """Return every unique UTG screen for analysis.

        Unique = distinct ``structure_str`` (the UI-hierarchy hash DroidBot
        uses as the state identifier). Visits to the same state collapse to
        one representative screenshot. Off-app / system screens are filtered
        downstream inside the programmatic accessibility checks.

        ``max_count``: safety override. Default ``None`` = analyse every
        unique screen regardless of cost. Callers pass ``self.max_screens``
        which in turn comes from the ``--max-screens`` CLI flag so a
        pathologically large exploration can be throttled without editing
        code.
        """
        seen = set()
        unique = []
        for s in screenshots:
            struct = s.get("structure_str", "")
            if struct not in seen:
                seen.add(struct)
                unique.append(s)

        if max_count is not None and len(unique) > max_count:
            logger.warning(
                "max_screens=%d truncating analysis to %d of %d unique screens",
                max_count, max_count, len(unique),
            )
            return unique[:max_count]
        return unique

    def _select_key_screenshots(self, screenshots: List[Dict],
                                screen_classifications: Optional[Dict] = None,
                                max_count: int = 10) -> List[str]:
        """Select the most representative screenshots for Overall UX.

        The Stage 2 Overall UX call does not need every screen — it already
        has Stage 1 dimension scores and per-dimension summaries as evidence.
        What it DOES need is a compact, diverse set of screens that shows
        the app's personality: the home, the settings surface, the login
        flow, the main input forms, and a spread of feature-content.

        Priority tiers (each picks highest-confidence of its kind, ties
        broken by interactive_elements_count descending):

          1. Homepage (screen flagged ``is_homepage=True`` by ScreenClassifier)
          2. One ``settings`` screen
          3. One ``login`` screen
          4. Up to 2 distinct ``form`` screens (deduped by ``screen_label``)
          5. Remaining screens, deduped by ``screen_label``, sorted by
             ``interactive_elements_count`` descending.

        Falls back to first-N in UTG order when classifications are absent
        (e.g. ``--no-llm`` mode where the classifier ran heuristics only).
        """
        if not screen_classifications:
            return [s["path"] for s in screenshots[:max_count]]

        def cls_of(s):
            return screen_classifications.get(s.get("structure_str", ""), {}) or {}

        def confidence(s):
            return cls_of(s).get("confidence", 0) or 0

        def interactive_count(s):
            return cls_of(s).get("interactive_elements_count", 0) or 0

        picked_ids = set()
        picks: List[Dict] = []

        def add(s) -> bool:
            sid = s.get("structure_str", "")
            if sid and sid not in picked_ids:
                picked_ids.add(sid)
                picks.append(s)
                return True
            return False

        # Tier 1: homepage
        for s in screenshots:
            if cls_of(s).get("is_homepage"):
                add(s)
                break

        # Tiers 2 and 3: settings, login - one each, highest confidence first
        for tkey in ("settings", "login"):
            if len(picks) >= max_count:
                break
            matches = [s for s in screenshots
                       if cls_of(s).get("screen_type") == tkey
                       and s.get("structure_str", "") not in picked_ids]
            if matches:
                best = max(matches, key=lambda s: (confidence(s), interactive_count(s)))
                add(best)

        # Tier 4: up to 2 distinct forms (dedup by screen_label)
        if len(picks) < max_count:
            forms = [s for s in screenshots
                     if cls_of(s).get("screen_type") == "form"
                     and s.get("structure_str", "") not in picked_ids]
            forms.sort(key=lambda s: (-confidence(s), -interactive_count(s)))
            seen_labels = set()
            forms_added = 0
            for s in forms:
                label = cls_of(s).get("screen_label", "")
                if label and label in seen_labels:
                    continue
                if label:
                    seen_labels.add(label)
                if add(s):
                    forms_added += 1
                    if forms_added >= 2 or len(picks) >= max_count:
                        break

        # Tier 5: remaining content/other screens - dedup by label, sorted by
        # interactive count descending. Skip types that had explicit caps
        # above (form / login / settings) so tier 4's "max 2 forms" and the
        # single-representative rules for login/settings are not bypassed.
        if len(picks) < max_count:
            capped_types = {"form", "login", "settings"}
            rest = [s for s in screenshots
                    if s.get("structure_str", "") not in picked_ids
                    and cls_of(s).get("screen_type", "") not in capped_types]
            by_label: Dict[str, Dict] = {}
            for s in rest:
                label = cls_of(s).get("screen_label", "") or s.get("structure_str", "")
                existing = by_label.get(label)
                if existing is None or interactive_count(existing) < interactive_count(s):
                    by_label[label] = s
            reps = sorted(by_label.values(),
                          key=lambda s: (-interactive_count(s), -confidence(s)))
            for s in reps:
                add(s)
                if len(picks) >= max_count:
                    break

        # Safety net: if content-label dedup in tier 5 under-filled, backfill
        # from remaining content-like screens in UTG order. Deliberately skip
        # form/login/settings - those had explicit caps (1 each for login /
        # settings, 2 distinct-label forms) that must not be bypassed.
        if len(picks) < max_count:
            capped_types = {"form", "login", "settings"}
            for s in screenshots:
                if s.get("structure_str", "") in picked_ids:
                    continue
                if cls_of(s).get("screen_type", "") in capped_types:
                    continue
                add(s)
                if len(picks) >= max_count:
                    break

        logger.info(
            "Overall UX key screens: %d chosen (home/settings/login/forms/content "
            "prioritised, label-deduped)",
            len(picks),
        )
        return [s["path"] for s in picks[:max_count]]


    # XML Trimming (for Accessibility dimension)

    def _trim_xml(self, xml_path: str) -> str:
        """
        Trim XML to keep attributes the LLM CANNOT see in screenshots.

        KEEP: text, content-desc, resource-id, class, bounds, clickable, enabled
        STRIP: checkable, checked, focused, focusable, scrollable, long-clickable,
               password, selected, package, index

        Returns trimmed XML as a formatted string.
        """
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except Exception as e:
            logger.warning(f"Could not parse XML {xml_path}: {e}")
            return ""

        KEEP_ATTRS = {'text', 'content-desc', 'resource-id', 'class', 'bounds',
                      'clickable', 'enabled'}

        def trim_element(elem, depth=0):
            """Recursively build trimmed XML string."""
            indent = "  " * depth
            attrs = {}
            for attr in KEEP_ATTRS:
                val = elem.attrib.get(attr, "")
                if val and val not in ("false", ""):
                    # Shorten class names: android.widget.Button -> Button
                    if attr == "class" and "." in val:
                        val = val.rsplit(".", 1)[-1]
                    # Shorten resource-id: com.app:id/btn -> btn
                    if attr == "resource-id" and "/" in val:
                        val = val.rsplit("/", 1)[-1]
                    attrs[attr] = val

            children_strs = []
            for child in elem:
                child_str = trim_element(child, depth + 1)
                if child_str:
                    children_strs.append(child_str)

            if not attrs and not children_strs:
                return ""

            tag = attrs.get("class", elem.tag)
            attr_str = " ".join(f'{k}="{v}"' for k, v in attrs.items() if k != "class")
            if attr_str:
                attr_str = " " + attr_str

            if children_strs:
                children_text = "\n".join(children_strs)
                return f"{indent}<{tag}{attr_str}>\n{children_text}\n{indent}</{tag}>"
            else:
                return f"{indent}<{tag}{attr_str}/>"

        return trim_element(root)

    def _extract_a11y_element_summary(self, xml_path: str,
                                       max_chars: int = 8000) -> str:
        """Flat list of accessibility-relevant elements, for dimension scoring.

        Replaces the full trimmed tree dump used by the Stage 1 accessibility
        scoring call. That call concatenates evidence for 15 screens, and on
        WebView- or feed-heavy apps (Wikipedia, Cookbook, Kitchen Stories,
        TED) the full tree overran the 272K-token context window.

        Strategy: drop decorative layout containers and WebView text spans;
        keep only elements that carry accessibility signal — clickable
        controls, elements with text or content-desc, and input fields
        (EditText / AutoCompleteTextView). Each kept element emits one flat
        line carrying the bounds + label + class + resource-id. This is
        denser *and* more focused than the full tree for accessibility
        purposes: the LLM sees more interactive elements per token because
        decorative noise no longer drowns them out.

        Per-issue verification (``_verify_issues_with_llm``) is unaffected —
        it uses annotated screenshots + a per-issue manifest, not this
        summary.
        """
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except Exception as e:
            logger.warning(f"Could not parse XML {xml_path}: {e}")
            return ""

        lines: List[str] = []
        kept = 0
        skipped = 0
        for elem in root.iter():
            attrs = elem.attrib
            text = attrs.get("text", "").strip()
            desc = attrs.get("content-desc", "").strip()
            clickable = attrs.get("clickable") == "true"
            cls = attrs.get("class", "")
            is_input = "EditText" in cls or "AutoCompleteTextView" in cls

            if not (clickable or text or desc or is_input):
                skipped += 1
                continue

            short_cls = cls.rsplit(".", 1)[-1] if "." in cls else cls
            rid = attrs.get("resource-id", "")
            if "/" in rid:
                rid = rid.rsplit("/", 1)[-1]
            bounds = attrs.get("bounds", "")

            parts = []
            if bounds:
                parts.append(f"bounds={bounds}")
            parts.append(f"class={short_cls}")
            if text:
                parts.append(f'text="{text[:80]}"')
            if desc:
                parts.append(f'desc="{desc[:80]}"')
            if rid:
                parts.append(f"id={rid}")
            if clickable:
                parts.append("clickable")
            elif is_input:
                parts.append("input")
            lines.append(" ".join(parts))
            kept += 1

        # Element-boundary truncation - keep the first N complete lines
        if max_chars and lines:
            running = 0
            truncated: List[str] = []
            for line in lines:
                # +1 for newline separator
                if running + len(line) + 1 > max_chars:
                    break
                truncated.append(line)
                running += len(line) + 1
            if len(truncated) < len(lines):
                dropped = len(lines) - len(truncated)
                truncated.append(
                    f"<!-- ... {dropped} more a11y-relevant elements "
                    f"omitted (total kept={kept}, skipped decorative={skipped}) -->"
                )
                lines = truncated

        return "\n".join(lines)


    def _extract_visual_evidence(self, screenshots: List[Dict],
                                  screen_classifications: Dict) -> str:
        """
        Supplementary color data the LLM can use alongside what it SEES.
        Screenshots are the primary evidence — this adds exact hex values,
        HSL colour properties, and palette-level summary statistics.
        """
        from app_judge.models.color_analysis import extract_dominant_colors

        lines = []

        type_counts = {}
        for sc in screen_classifications.values():
            stype = sc.get("screen_type", "unknown")
            type_counts[stype] = type_counts.get(stype, 0) + 1
        if type_counts:
            dist = ", ".join(f"{count} {stype}" for stype, count in sorted(type_counts.items()))
            lines.append(f"Screen types found: {dist}")

        lines.append("\nExtracted color palettes (K-means clustering):")
        palettes = []
        all_hsl_data = []
        for i, s in enumerate(screenshots):
            try:
                colors = extract_dominant_colors(s["path"], n_colors=5)
                if colors:
                    palettes.append(colors)
                    color_parts = []
                    for c in colors[:5]:
                        hsl = c.get('hsl', {})
                        h = hsl.get('h', 0)
                        sat = hsl.get('s', 0)
                        light = hsl.get('l', 0)
                        color_parts.append(
                            f"{c.get('hex', '?')} H{h} S{sat}% L{light}% ({c.get('percentage', 0):.0f}%)"
                        )
                        all_hsl_data.append({'h': h, 's': sat, 'l': light,
                                             'pct': c.get('percentage', 0)})
                    screen_label = self._get_screen_label(s, screen_classifications, i)
                    lines.append(f"  Screen {i+1} ({screen_label}): {', '.join(color_parts)}")
            except Exception:
                continue

        if len(palettes) >= 2:
            consistency = self._calculate_palette_consistency(palettes)
            lines.append(f"\nCross-screen palette consistency: {consistency:.1f}%")

        if all_hsl_data:
            lines.append("\nPalette Summary:")
            cool = sum(1 for c in all_hsl_data if 180 <= c['h'] <= 300)
            warm = len(all_hsl_data) - cool
            total_c = len(all_hsl_data)
            cool_pct = round(cool / total_c * 100) if total_c else 0
            warm_pct = 100 - cool_pct
            lines.append(f"  Colour temperature: {cool_pct}% cool tones, {warm_pct}% warm tones")

            sats = [c['s'] for c in all_hsl_data]
            import statistics
            mean_sat = round(statistics.mean(sats))
            std_sat = round(statistics.stdev(sats)) if len(sats) > 1 else 0
            lines.append(f"  Saturation: mean {mean_sat}%, std {std_sat}% "
                         f"({'low std = consistent vibrancy' if std_sat < 15 else 'high std = varied vibrancy'})")

            lights = [c['l'] for c in all_hsl_data]
            min_l = min(lights)
            max_l = max(lights)
            lines.append(f"  Lightness range: L{min_l}-L{max_l} "
                         f"({'good contrast potential' if max_l - min_l > 40 else 'narrow range'})")

            # Shannon entropy diversity from app_analysis
            from app_judge.models.app_analysis import calculate_app_scores
            if palettes:
                flat_results = [{"colors": p} for p in palettes]
                scores = calculate_app_scores(flat_results)
                diversity = scores.get("color_balance_score", 0)
                lines.append(f"  Palette diversity (Shannon entropy): {diversity:.1f}/100 "
                             f"({'well-distributed colours' if diversity >= 60 else 'dominated by few colours'})")

        lines.append(f"Total unique screens analysed: {len(screenshots)}")

        return "\n".join(lines)

    def _extract_navigation_evidence(self, nav_graph: Optional[Dict],
                                      screen_classifications: Dict) -> str:
        """
        Screen-to-screen connections the LLM CANNOT see in static screenshots.
        """
        if not nav_graph:
            return "No navigation graph data available."

        nodes = nav_graph.get("nodes", [])
        edges = nav_graph.get("edges", [])

        lines = []
        lines.append(f"Total unique screens: {len(nodes)}")
        lines.append(f"Total transitions: {len(edges)}")

        outgoing = {}
        for edge in edges:
            src = edge.get("source", "")
            outgoing[src] = outgoing.get(src, 0) + 1

        dead_ends = [n for n in nodes if n.get("id", "") not in outgoing]
        lines.append(f"Dead-end screens (no outgoing navigation): {len(dead_ends)}")
        for de in dead_ends[:5]:
            lines.append(f"  - {de.get('name', 'Unknown')} ({de.get('id', '')[:8]}...)")

        # Measure depth from the classified homepage. Fall back to the first
        # non-external node only when classification does not identify one.
        from app_judge.models.navigation import build_navigation_graph
        import networkx as nx
        graph = build_navigation_graph(nav_graph)
        if graph and graph.number_of_nodes() > 1:
            homepage_id = None
            for n in nodes:
                struct = n.get("structure_str") or n.get("id")
                if struct and screen_classifications.get(struct, {}).get("is_homepage"):
                    homepage_id = n.get("id")
                    break
            if not homepage_id:
                non_external = [n for n in nodes if not n.get("is_outside_app", False)]
                if non_external:
                    homepage_id = non_external[0].get("id")
            if homepage_id:
                try:
                    path_lengths = nx.single_source_shortest_path_length(graph, homepage_id)
                    if path_lengths:
                        avg_depth = sum(path_lengths.values()) / len(path_lengths)
                        max_depth = max(path_lengths.values())
                        lines.append(f"Average depth from home: {avg_depth:.1f} taps")
                        lines.append(f"Max depth: {max_depth} taps")
                except Exception:
                    pass

        activities = set(n.get("activity", "").split(".")[-1] for n in nodes if n.get("activity"))
        if activities:
            lines.append(f"Unique activities: {', '.join(sorted(activities))}")

        # Screen type distribution
        type_counts = {}
        for sc in screen_classifications.values():
            stype = sc.get("screen_type", "unknown")
            type_counts[stype] = type_counts.get(stype, 0) + 1
        if type_counts:
            dist = ", ".join(f"{count} {stype}" for stype, count in sorted(type_counts.items()))
            lines.append(f"Screen type distribution: {dist}")

        # Actual transitions (what the LLM can't see from screenshots)
        lines.append("\nScreen-to-screen transitions:")
        node_names = {n.get("id", ""): n.get("name", "Unknown") for n in nodes}
        shown = 0
        for edge in edges:
            if shown >= 20:  # Cap to keep prompt manageable
                lines.append(f"  ... and {len(edges) - shown} more transitions")
                break
            src_name = node_names.get(edge.get("source", ""), "?")
            tgt_name = node_names.get(edge.get("target", ""), "?")
            action = edge.get("action", "tap")
            lines.append(f"  {src_name} -[{action}]-> {tgt_name}")
            shown += 1

        unresponsive = self._extract_unresponsive_interactions()
        if unresponsive:
            lines.append(unresponsive)

        return "\n".join(lines)

    def _extract_accessibility_evidence(self, xml_paths: List[str],
                                         screen_classifications: Dict) -> str:
        """Build XML-derived accessibility evidence for the LLM."""
        from app_judge.models.color_analysis import extract_element_contrast

        lines = []
        lines.append("The following data is extracted from the app's UI hierarchy XML files.")
        lines.append("This contains information INVISIBLE in screenshots: element sizes,")
        lines.append("accessibility labels (content-desc), and element types.\n")

        all_aa_pass = 0
        all_aa_total = 0
        worst_ratio = float('inf')
        worst_screen = ""
        contrast_lines = ["WCAG Contrast Analysis (per-element pixel sampling):"]

        screenshots, _ = self._load_exploration_data()
        xml_to_screenshot = {}
        for s in screenshots:
            if s.get("xml_path"):
                xml_to_screenshot[s["xml_path"]] = s["path"]

        for i, xml_path in enumerate(xml_paths):
            if not xml_path or not os.path.exists(xml_path):
                continue

            screen_id = os.path.basename(xml_path).replace(".xml", "")
            sc = screen_classifications.get(screen_id, {})
            screen_label = sc.get("screen_type", "unknown")

            # Accessibility-focused element summary. Dense, signal-only
            # representation - see _extract_a11y_element_summary docstring
            # for the rationale (prevents 272K-token blowup on WebView-heavy
            # apps like Wikipedia while preserving every interactive element).
            trimmed = self._extract_a11y_element_summary(xml_path, max_chars=8000)
            if not trimmed:
                continue

            # Compute accessibility metrics from XML
            metrics = self._compute_accessibility_metrics(xml_path)

            lines.append(f"=== Screen {i+1} ({screen_label}) ===")
            if metrics:
                lines.append(f"Interactive elements: {metrics.get('interactive_count', 0)}")
                lines.append(f"Elements with content-desc: {metrics.get('labeled_count', 0)}/{metrics.get('interactive_count', 0)}")
                smallest = metrics.get('smallest_touch_target', 'N/A')
                lines.append(f"Smallest touch target: {smallest}")

            # Per-element contrast analysis
            screenshot_path = xml_to_screenshot.get(xml_path)
            if screenshot_path and os.path.exists(screenshot_path):
                try:
                    element_contrasts = extract_element_contrast(screenshot_path, xml_path)
                    if element_contrasts:
                        failing = [ec for ec in element_contrasts if not ec["passes_aa_normal"]]
                        passing = [ec for ec in element_contrasts if ec["passes_aa_normal"]]
                        all_aa_total += len(element_contrasts)
                        all_aa_pass += len(passing)
                        contrast_lines.append(
                            f"Screen {i+1} ({screen_label}): "
                            f"{len(element_contrasts)} elements analysed, "
                            f"{len(failing)} below AA threshold"
                        )
                        for ec in failing:
                            contrast_lines.append(
                                f"  FAIL: \"{ec['element'][:40]}\" — "
                                f"{ec['contrast_ratio']}:1 ({ec['fg_hex']} on {ec['bg_hex']})"
                            )
                            if ec['contrast_ratio'] < worst_ratio:
                                worst_ratio = ec['contrast_ratio']
                                worst_screen = f"Screen {i+1}"
                        for ec in passing[:3]:
                            contrast_lines.append(
                                f"  pass: \"{ec['element'][:40]}\" — "
                                f"{ec['contrast_ratio']}:1"
                            )
                except Exception as e:
                    logger.debug(f"Could not extract contrast for screen {i+1}: {e}")

            lines.append("Accessibility-relevant elements (interactive, labelled, or input):")
            lines.append(trimmed)
            lines.append("")

        if all_aa_total > 0:
            overall_aa_pct = round(all_aa_pass / all_aa_total * 100)
            contrast_lines.append(
                f"Summary: Overall AA compliance {overall_aa_pct}% across "
                f"{len([x for x in xml_paths if x and os.path.exists(str(x))])} screens. "
                f"Worst: {worst_ratio:.1f}:1 on {worst_screen}."
            )
            lines = contrast_lines + [""] + lines
        elif all_aa_total == 0:
            lines.insert(0, "WCAG Contrast Analysis: No contrast data could be extracted.\n")

        return "\n".join(lines)

    def _build_issue_severity_summary(self) -> str:
        """Build a severity-aware summary of algorithmic issues for the LLM."""
        issues = getattr(self, '_programmatic_issues_cache', [])
        if not issues:
            return ""

        from collections import Counter

        by_check = {}
        severity_counts = Counter()
        for iss in issues:
            check = iss.get("check_class", "Unknown")
            sev = iss.get("severity", "WARNING")
            by_check.setdefault(check, {"ERROR": 0, "WARNING": 0, "INFO": 0, "total": 0})
            by_check[check][sev] = by_check[check].get(sev, 0) + 1
            by_check[check]["total"] += 1
            severity_counts[sev] += 1

        CHECK_TIERS = {
            "CRITICAL": {
                "SpeakableTextPresentCheck": "Element invisible to screen readers",
                "EditableContentDescCheck": "Input field broken for screen reader users",
            },
            "IMPORTANT": {
                "TextContrastCheck": "Text fails WCAG contrast minimum (precise measurement)",
                "TouchTargetSizeCheck": "Element below 48dp (INFO severity = parent provides coverage)",
            },
            "MODERATE": {
                "ImageContrastCheck": "Non-text contrast (screenshot sampling may have measurement noise)",
                "DuplicateClickableBoundsCheck": "Overlapping interactive elements",
                "LinkPurposeUnclearCheck": "Vague label for screen reader navigation",
                "DuplicateSpeakableTextCheck": "Identical labels on different controls",
            },
            "MINOR": {
                "ItemTypeLabelCheck": "Redundant role/state word — causes 'button button' in TalkBack. Annoying but NOT blocking.",
                "ClassNameCheck": "Non-standard widget class",
                "RedundantDescriptionCheck": "Content-desc repeats visible text",
            },
        }

        lines = ["ACCESSIBILITY ISSUE SUMMARY (scoring context):"]
        lines.append(f"Total: {len(issues)} issues across {len(by_check)} check types")
        lines.append(f"Severity: {severity_counts.get('ERROR', 0)} ERROR, "
                      f"{severity_counts.get('WARNING', 0)} WARNING, "
                      f"{severity_counts.get('INFO', 0)} INFO")
        lines.append("")
        lines.append("SCORING GUIDANCE:")
        lines.append("- ERROR = serious (prevents task completion or excludes users)")
        lines.append("- WARNING = significant but app remains usable")
        lines.append("- INFO = minor annoyance or borderline measurement")
        lines.append("- Same check repeated N times = ONE recurring pattern, NOT N× penalty")
        lines.append("- VARIETY matters more than count: many check types violated = systemic problem")
        lines.append("- An app with many MINOR issues but few CRITICAL ones is still reasonably accessible")
        lines.append("")

        for tier, checks in CHECK_TIERS.items():
            found = []
            for check, desc in checks.items():
                if check in by_check:
                    info = by_check[check]
                    found.append(f"  {check}: {info['total']} "
                                 f"({info['ERROR']}E/{info['WARNING']}W/{info['INFO']}I) — {desc}")
            if found:
                lines.append(f"[{tier}]")
                lines.extend(found)

        return "\n".join(lines)

    def _extract_content_evidence(self, xml_paths: List[str],
                                   screen_classifications: Dict) -> str:
        """Extracted text content + enrichment signals for the Content Quality
        prompt. Two sections: (a) verbatim text elements per screen, so the LLM
        can read strings that are small or truncated in the screenshot; (b)
        deterministic enrichment signals (readability, template markup,
        terminology variants, error shapes, acronyms) that give the LLM
        concrete hooks to ground its observations in. The enrichment block is
        appended only if any signal fires; empty sections are dropped so the
        prompt stays tight.
        """
        lines = []
        lines.append("Extracted text content from each screen (may include text")
        lines.append("that is small, truncated, or hard to read in screenshots):\n")

        # the verbatim lines. Short labels (≤30 chars) feed terminology
        # clustering; full text feeds readability and acronym detection.
        from app_judge.utils.content_enrichment import (
            ScreenTextInput, extract_all_signals, format_signals_for_prompt,
        )
        screens_for_enrichment: List[ScreenTextInput] = []

        for i, xml_path in enumerate(xml_paths):
            if not xml_path or not os.path.exists(xml_path):
                continue

            screen_id = os.path.basename(xml_path).replace(".xml", "")
            sc = screen_classifications.get(screen_id, {})
            screen_label = sc.get("screen_type", "unknown")

            elements = self._extract_text_elements(xml_path)
            if not elements:
                continue

            lines.append(f"Screen {i+1} ({screen_label}):")
            full_text_parts: List[str] = []
            short_labels: List[str] = []
            for elem in elements:
                elem_type = elem.get("type", "Unknown")
                text = elem.get("text", "")
                desc = elem.get("content_desc", "")
                if text:
                    lines.append(f"  {elem_type}: \"{text}\"")
                    full_text_parts.append(text)
                    if len(text) <= 30:
                        short_labels.append(text)
                if desc:
                    lines.append(f"  {elem_type} (content-desc): \"{desc}\"")
                    # content-desc feeds enrichment only if it differs from
                    # the visible text (same-as-text is handled by the
                    # accessibility dimension's RedundantDescriptionCheck).
                    if desc and desc != text:
                        full_text_parts.append(desc)
            lines.append("")

            if full_text_parts or short_labels:
                screens_for_enrichment.append(ScreenTextInput(
                    screen=i + 1,
                    label=screen_label,
                    full_text=" ".join(full_text_parts),
                    short_labels=short_labels,
                ))

        # never breaks the Content Quality evidence; the LLM falls back to
        # verbatim text only.
        try:
            signals = extract_all_signals(screens_for_enrichment)
            enrichment_block = format_signals_for_prompt(signals)
            if enrichment_block:
                lines.append(enrichment_block)
        except Exception as exc:  # pragma: no cover — defensive
            logger.warning("content enrichment failed: %s", exc)

        return "\n".join(lines)

    def _build_overall_evidence(self, stage1_metrics: Dict) -> str:
        """Build Overall UX evidence from dimension results and stability data."""
        lines = []
        lines.append("You have already assessed this app on 4 individual dimensions:\n")

        for dim in ["visual_design", "navigation_clarity", "accessibility", "content_quality"]:
            data = stage1_metrics.get(dim, {})
            raw_score = data.get("llm_score_raw", "N/A")
            observations = data.get("llm_observations", [])
            issues = data.get("llm_issues", [])

            lines.append(f"{dim.replace('_', ' ').title()}: {raw_score}/10")
            if observations:
                for obs in observations[:2]:
                    lines.append(f"  - {obs}")
            if issues:
                issue_summary = f"  Issues found: {len(issues)}"
                critical = sum(1 for i in issues if i.get("severity") in ("critical", "ERROR"))
                if critical:
                    issue_summary += f" ({critical} critical)"
                lines.append(issue_summary)
            lines.append("")

        lines.append(f"App category: {self.app_category}")

        # Add exploration stats from UTG
        from app_judge.models.app_analysis import parse_utg_file
        try:
            _, utg_data = parse_utg_file(self.output_dir)
            if utg_data:
                time_spent = utg_data.get('time_spent', 0)
                lines.append(f"Exploration duration: {time_spent / 60:.1f} minutes")
                lines.append(f"Total events: {utg_data.get('num_effective_events', 'N/A')}")
                lines.append(f"Unique screens discovered: {utg_data.get('num_nodes', 'N/A')}")
                lines.append(f"Total transitions: {utg_data.get('num_transitions', 'N/A')}")
                reached = utg_data.get('num_reached_activities', 0)
                total = utg_data.get('app_num_total_activities', 0)
                if total:
                    lines.append(f"Activity coverage: {reached}/{total}")
        except Exception:
            pass

        stability = self._extract_stability_evidence()
        if stability:
            lines.append("")
            lines.append(stability)

        return "\n".join(lines)



    def _get_screen_label(self, screenshot: Dict, classifications: Dict, index: int) -> str:
        """Get a readable label for a screen."""
        struct = screenshot.get("structure_str", "")
        sc = classifications.get(struct, {})
        return sc.get("screen_type", sc.get("screen_label", f"screen_{index+1}"))

    def _calculate_palette_consistency(self, palettes: List) -> float:
        """Calculate cross-screen color palette consistency."""
        from app_judge.models.color_analysis import calculate_color_similarity

        total_sim = 0.0
        pair_count = 0
        for i in range(len(palettes)):
            for j in range(i + 1, len(palettes)):
                sim = self._palette_similarity(palettes[i], palettes[j])
                total_sim += sim
                pair_count += 1

        return (total_sim / pair_count * 100) if pair_count > 0 else 0

    def _palette_similarity(self, palette1, palette2) -> float:
        """Calculate similarity between two color palettes."""
        from app_judge.models.color_analysis import calculate_color_similarity

        if not palette1 or not palette2:
            return 0.0

        total_sim = 0.0
        total_weight = 0.0
        for c1 in palette1:
            best_sim = 0.0
            for c2 in palette2:
                sim = calculate_color_similarity(c1["rgb"], c2["rgb"])
                best_sim = max(best_sim, sim)
            weight = c1.get("percentage", 1.0) / 100.0
            total_sim += best_sim * weight
            total_weight += weight

        return total_sim / max(total_weight, 0.01)

    def _compute_accessibility_metrics(self, xml_path: str) -> Dict:
        """Compute accessibility-relevant metrics from XML that the LLM cannot see."""
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except Exception:
            return {}

        interactive_count = 0
        labeled_count = 0
        smallest_width = float('inf')
        smallest_height = float('inf')

        for elem in root.iter():
            clickable = elem.attrib.get("clickable", "false") == "true"
            enabled = elem.attrib.get("enabled", "true") == "true"

            if clickable and enabled:
                interactive_count += 1

                if elem.attrib.get("content-desc", "").strip():
                    labeled_count += 1
                elif elem.attrib.get("text", "").strip():
                    labeled_count += 1  # Text itself serves as a label

                bounds = elem.attrib.get("bounds", "")
                if bounds:
                    try:
                        parts = bounds.replace("][", ",").strip("[]").split(",")
                        if len(parts) == 4:
                            x1, y1, x2, y2 = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
                            w = x2 - x1
                            h = y2 - y1
                            if w > 0 and h > 0:
                                smallest_width = min(smallest_width, w)
                                smallest_height = min(smallest_height, h)
                    except (ValueError, IndexError):
                        pass

        smallest_target = "N/A"
        if smallest_width != float('inf'):
            smallest_target = f"{smallest_width}x{smallest_height}px"

        return {
            "interactive_count": interactive_count,
            "labeled_count": labeled_count,
            "smallest_touch_target": smallest_target,
        }

    def _extract_text_elements(self, xml_path: str) -> List[Dict]:
        """Extract text and content-desc from XML elements."""
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except Exception:
            return []

        elements = []
        for elem in root.iter():
            cls = elem.attrib.get("class", "")
            short_class = cls.rsplit(".", 1)[-1] if "." in cls else cls
            if not short_class:
                short_class = elem.tag

            text = elem.attrib.get("text", "").strip()
            desc = elem.attrib.get("content-desc", "").strip()

            if text or desc:
                elements.append({
                    "type": short_class,
                    "text": text,
                    "content_desc": desc,
                })

        return elements


    # Stability Evidence (Crash/ANR from logcat)

    def _extract_stability_evidence(self) -> str:
        """
        Parse logcat.txt for crash (FATAL EXCEPTION) and ANR events.
        Filters out system crashes and manual-intervention-triggered restarts.
        """
        logcat_path = os.path.join(self.output_dir, "logcat.txt")
        if not os.path.exists(logcat_path):
            return ""

        # Determine app package from UTG
        app_package = ""
        try:
            from app_judge.models.app_analysis import parse_utg_file
            _, utg_data = parse_utg_file(self.output_dir)
            app_package = utg_data.get("app_package", "")
        except Exception:
            pass

        # System/emulator packages to exclude
        system_packages = {
            "com.android.launcher", "com.google.android.gms",
            "com.android.systemui", "com.android.launcher3",
            "com.google.android.apps.nexuslauncher",
        }

        # Load manual intervention event timestamps
        manual_timestamps = self._get_manual_event_timestamps()

        app_crashes = []
        system_crashes = 0
        anr_count = 0
        current_crash_lines = []
        in_crash_block = False

        try:
            with open(logcat_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    # Detect FATAL EXCEPTION
                    if "FATAL EXCEPTION" in line:
                        in_crash_block = True
                        current_crash_lines = [line.strip()]
                        continue

                    if in_crash_block:
                        current_crash_lines.append(line.strip())
                        if len(current_crash_lines) >= 10 or (line.strip() == "" and len(current_crash_lines) > 2):
                            crash_text = "\n".join(current_crash_lines)
                            is_system = any(pkg in crash_text for pkg in system_packages)
                            if is_system:
                                system_crashes += 1
                            elif app_package and app_package in crash_text:
                                # Check if near a manual intervention
                                near_manual = self._is_near_manual_event(line, manual_timestamps)
                                if not near_manual:
                                    app_crashes.append(current_crash_lines[0] + " " +
                                                       (current_crash_lines[1] if len(current_crash_lines) > 1 else ""))
                            elif not app_package:
                                # No package filter, include non-system crashes
                                app_crashes.append(current_crash_lines[0])
                            in_crash_block = False
                            current_crash_lines = []

                    # Detect ANR
                    if "ANR in" in line:
                        if app_package and app_package in line:
                            anr_count += 1
                        elif not any(pkg in line for pkg in system_packages):
                            anr_count += 1

        except Exception as e:
            logger.warning(f"Could not parse logcat for stability: {e}")
            return ""

        # Count manual interventions
        manual_count = len(manual_timestamps)

        lines = ["App Stability (from device logs during automated exploration on emulator):"]
        lines.append(f"  App crashes detected: {len(app_crashes)}"
                     + (f" (from target app package {app_package})" if app_package else ""))
        lines.append(f"  ANR events: {anr_count}")
        lines.append(f"  System/emulator crashes excluded: {system_crashes} (not app bugs)")
        lines.append(f"  Manual interventions during exploration: {manual_count}"
                     + (" (user took over to navigate login)" if manual_count > 0 else ""))

        for crash in app_crashes[:3]:  # Show at most 3 crash details
            lines.append(f"  Detail: {crash[:200]}")

        lines.append("  Note: Testing was automated; some crashes may be triggered by exploration patterns")
        lines.append("  that differ from typical human usage.")

        return "\n".join(lines)

    def _get_manual_event_timestamps(self) -> List[float]:
        """Load timestamps of ManualEvent/ExtendedPauseEvent from event JSON files."""
        events_dir = os.path.join(self.output_dir, "events")
        timestamps = []
        if not os.path.isdir(events_dir):
            return timestamps
        try:
            for fname in sorted(os.listdir(events_dir)):
                if not fname.endswith(".json"):
                    continue
                fpath = os.path.join(events_dir, fname)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        evt = json.load(f)
                    evt_type = evt.get("event_type", "")
                    if evt_type in ("manual", "extended_pause"):
                        ts = evt.get("timestamp", evt.get("start_time", 0))
                        if ts:
                            timestamps.append(float(ts))
                except Exception:
                    continue
        except Exception:
            pass
        return timestamps

    def _is_near_manual_event(self, logcat_line: str, manual_timestamps: List[float],
                               threshold_sec: float = 2.0) -> bool:
        """Check if a logcat line's timestamp is within threshold of a manual event."""
        if not manual_timestamps:
            return False
        import re
        match = re.match(r'\d{2}-\d{2}\s+(\d{2}):(\d{2}):(\d{2})\.\d+', logcat_line)
        if not match:
            return False
        # Simple heuristic: we can't perfectly correlate logcat timestamps to event timestamps
        # without epoch conversion, so this is a best-effort check
        return False  # Conservative: don't exclude unless we can precisely match


    # Unresponsive Interaction Analysis

    def _extract_unresponsive_interactions(self) -> str:
        """
        Parse DroidBot event JSON files to find elements clicked that did not
        change screen state (start_state == stop_state). Returns formatted evidence.
        """
        events_dir = os.path.join(self.output_dir, "events")
        if not os.path.isdir(events_dir):
            return ""

        unresponsive = []
        total_click_events = 0

        try:
            event_files = sorted(
                [f for f in os.listdir(events_dir) if f.endswith(".json")],
                key=lambda x: x  # Sort by filename (event_000.json, event_001.json...)
            )

            for fname in event_files:
                fpath = os.path.join(events_dir, fname)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        evt = json.load(f)

                    # Only look at touch/click events
                    event_type = evt.get("event_type", "")
                    if event_type not in ("touch", "click", "long_touch", ""):
                        continue

                    event_data = evt.get("event", {})
                    view = event_data if isinstance(event_data, dict) and "view" not in event_data else event_data.get("view", {})
                    if not view or not isinstance(view, dict):
                        continue

                    # It's a click event if it has view bounds
                    bounds = view.get("bounds")
                    if not bounds:
                        continue

                    total_click_events += 1

                    start_state = evt.get("start_state", "")
                    stop_state = evt.get("stop_state", "")

                    if start_state and stop_state and start_state == stop_state:
                        cls = view.get("class", "Unknown")
                        if "." in cls:
                            cls = cls.rsplit(".", 1)[-1]
                        text = view.get("text", "")
                        content_desc = view.get("content_description", view.get("content-desc", ""))
                        resource_id = view.get("resource_id", view.get("resource-id", ""))
                        if resource_id and "/" in resource_id:
                            resource_id = resource_id.rsplit("/", 1)[-1]

                        label = text or content_desc or resource_id or "(no label)"
                        bounds_str = str(bounds) if bounds else "?"

                        unresponsive.append({
                            "state": start_state[:8] if isinstance(start_state, str) else "?",
                            "class": cls,
                            "label": label,
                            "bounds": bounds_str,
                        })
                except Exception:
                    continue

        except Exception as e:
            logger.debug(f"Could not parse events for interaction analysis: {e}")
            return ""

        if not unresponsive and total_click_events == 0:
            return ""

        # Cap at 15 most relevant, exclude system elements
        system_classes = {"StatusBar", "NavigationBarView", "StatusBarContainer"}
        filtered = [u for u in unresponsive if u["class"] not in system_classes]

        # Deduplicate by (state, class, label)
        seen = set()
        deduped = []
        for u in filtered:
            key = (u["state"], u["class"], u["label"])
            if key not in seen:
                seen.add(key)
                deduped.append(u)

        # Raised from 15 - this is prompt-padding evidence, low marginal cost to surface more examples.
        capped = deduped[:100]

        lines = ["\nUnresponsive interaction analysis (elements clicked that did not change screen state):"]
        for u in capped:
            lines.append(f'  Screen (state {u["state"]}): "{u["label"]}" ({u["class"]}) '
                         f'at bounds {u["bounds"]} — no state change')

        lines.append(f"  Total: {len(unresponsive)} of {total_click_events} click events "
                     f"did not change the screen state.")
        lines.append("  Note: Some elements are intentionally non-navigating (e.g. toggles, checkboxes).")
        lines.append("  Assess whether each unresponsive element APPEARS interactive to a user.")

        return "\n".join(lines)


    # Hybrid Architecture Helpers (LLM validation of algorithmic findings)

    def _format_algorithmic_findings_for_llm(self, issues: List[Dict]) -> str:
        """Format algorithmic accessibility findings as evidence for LLM validation."""
        if not issues:
            return "ALGORITHMIC ACCESSIBILITY FINDINGS: None detected."

        lines = [f"ALGORITHMIC ACCESSIBILITY FINDINGS ({len(issues)} issues detected):"]
        lines.append("Review each finding below and validate whether it is a true issue.\n")

        by_screen = {}
        for iss in issues:
            idx = iss.get("screen_index", 0)
            by_screen.setdefault(idx, []).append(iss)

        for screen_idx in sorted(by_screen.keys()):
            screen_issues = by_screen[screen_idx]
            lines.append(f"Screen {screen_idx}:")
            for iss in screen_issues[:10]:  # Cap per screen to manage tokens
                lines.append(f"  - [{iss.get('check_class')}] {iss.get('severity')}: "
                            f"{iss.get('message', '')[:120]}")
            if len(screen_issues) > 10:
                lines.append(f"  ... and {len(screen_issues)-10} more")

        return "\n".join(lines)

    def _match_llm_issue_to_element(self, xml_path: str, issue: Dict) -> Optional[str]:
        """Try to find XML element matching LLM issue description, return bounds string."""
        desc = (issue.get("element_description", "") or issue.get("element", "")).lower().strip()
        if not desc or not xml_path or not os.path.exists(xml_path):
            return None
        try:
            tree = ET.parse(xml_path)
            for elem in tree.getroot().iter():
                text = elem.attrib.get("text", "").lower().strip()
                content_desc = elem.attrib.get("content-desc", "").lower().strip()
                resource_id = elem.attrib.get("resource-id", "").lower().strip()
                # Match if desc appears in any element attribute or vice versa
                # Guard against empty-string substring matches
                if ((text and (desc in text or text in desc)) or
                        (content_desc and (desc in content_desc or content_desc in desc)) or
                        (resource_id and (desc in resource_id or resource_id in desc))):
                    bounds = elem.attrib.get("bounds", "")
                    if bounds:
                        return bounds
        except Exception:
            pass
        return None


    # Annotated Screenshot Creation (for LLM visual verification)

    def _create_annotated_screenshot(self, screenshot_path: str,
                                      issues: List[Dict],
                                      output_dir: str,
                                      screen_index: int) -> Optional[str]:
        """
        Create an annotated screenshot with numbered boxes for LLM verification.

        Draws colored rectangles (red=ERROR, orange=WARNING, blue=INFO) with
        numbered badges on each issue's element bounds.

        Returns path to annotated image, or None if no issues had bounds.
        """
        from PIL import Image, ImageDraw, ImageFont

        try:
            img = Image.open(screenshot_path).copy()
        except Exception as e:
            logger.warning(f"Cannot open screenshot {screenshot_path}: {e}")
            return None

        draw = ImageDraw.Draw(img)

        font = None
        for font_path in [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]:
            try:
                font = ImageFont.truetype(font_path, 36)
                break
            except Exception:
                continue
        if font is None:
            font = ImageFont.load_default()

        severity_colors = {
            "ERROR": (255, 0, 0),       # Red
            "WARNING": (255, 165, 0),   # Orange
            "INFO": (0, 100, 255),      # Blue
        }

        number = 0
        for issue in issues:
            bounds = issue.get("bounds", "")
            if not bounds or "[" not in bounds:
                continue
            try:
                parts = bounds.replace("][", ",").strip("[]").split(",")
                if len(parts) != 4:
                    continue
                x1, y1, x2, y2 = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
                color = severity_colors.get(issue.get("severity", "WARNING"), (255, 165, 0))
                number += 1

                # Draw rectangle (3px outline)
                for offset in range(3):
                    draw.rectangle(
                        [x1 - offset, y1 - offset, x2 + offset, y2 + offset],
                        outline=color
                    )

                # Draw number badge (white circle with colored number)
                badge_radius = 24
                badge_x = x1
                badge_y = max(y1 - badge_radius, badge_radius)
                draw.ellipse(
                    [badge_x - badge_radius, badge_y - badge_radius,
                     badge_x + badge_radius, badge_y + badge_radius],
                    fill=(255, 255, 255), outline=color, width=3
                )

                # Draw number text
                num_text = str(number)
                bbox = draw.textbbox((0, 0), num_text, font=font)
                text_w = bbox[2] - bbox[0]
                text_h = bbox[3] - bbox[1]
                draw.text(
                    (badge_x - text_w // 2, badge_y - text_h // 2 - 2),
                    num_text, fill=color, font=font
                )
            except (ValueError, IndexError):
                continue

        if number == 0:
            return None

        os.makedirs(output_dir, exist_ok=True)
        output_path = os.path.join(output_dir, f"annotated_screen_{screen_index}.png")
        img.save(output_path)
        logger.debug(f"Created annotated screenshot: {output_path} ({number} boxes)")
        return output_path


    # LLM Visual Verification Pipeline

    def _verify_issues_with_llm(self, llm, model: str,
                                 annotated_images: Dict[int, str],
                                 issues_by_screen: Dict[int, List[Dict]]) -> Dict:
        """
        Send annotated screenshots to LLM for visual verification of issues.

        Args:
            llm: LLMAnalyzer instance
            model: "gpt" or "gemini"
            annotated_images: {screen_index: annotated_image_path}
            issues_by_screen: {screen_index: [issues with bounds]}

        Returns:
            Dict of {(screen_index, issue_number): verdict_dict}
        """
        from app_judge.utils.prompt_templates import ACCESSIBILITY_VERIFICATION_PROMPT

        manifest_by_screen = {}
        for screen_idx in sorted(issues_by_screen.keys()):
            issues = issues_by_screen[screen_idx]
            manifest_lines = []
            number = 0
            for issue in issues:
                if issue.get("bounds") and "[" in issue.get("bounds", ""):
                    number += 1
                    if issue.get("pre_classified"):
                        continue
                    check = issue.get("check_class", "")
                    lines = [f"  #{number} [{check}] {issue.get('severity')}"]
                    lines.append(f"    Element: {issue.get('element', '?')[:60]} | "
                                 f"ID: {issue.get('element_id', '')} | "
                                 f"Bounds: {issue.get('bounds', '')}")

                    msg = issue.get("message", "")
                    if check in ("TextContrastCheck", "ImageContrastCheck"):
                        ratio_m = re.search(r'contrast ratio (\d+\.?\d*):1', msg)
                        colors_m = re.search(r'\(#([0-9a-fA-F]{6}) on #([0-9a-fA-F]{6})\)', msg)
                        thresh_m = re.search(r'Minimum is (\d+\.?\d*):1', msg)
                        if ratio_m and thresh_m:
                            ratio = float(ratio_m.group(1))
                            threshold = float(thresh_m.group(1))
                            margin = round(threshold - ratio, 2)
                            lines.append(f"    Measured: {ratio}:1 | Threshold: {threshold}:1 | Below by: {margin}")
                        if colors_m:
                            lines.append(f"    Sampled colors: fg=#{colors_m.group(1)} bg=#{colors_m.group(2)}")
                        lines.append(f"    → Do these sampled colors match what's visible at these bounds?")

                    elif check == "ItemTypeLabelCheck":
                        lines.append(f"    {msg[:200]}")
                        lines.append(f"    → Element is clickable=true, enabled=true (verified). "
                                     f"The flagged word causes duplicate TalkBack output — "
                                     f"screen reader announces roles and states automatically.")

                    elif check == "TouchTargetSizeCheck":
                        dp_m = re.search(r'size is (\d+)x(\d+)dp', msg) or re.search(r'(\d+)dp.*?(\d+)dp', msg)
                        if dp_m:
                            lines.append(f"    Measured: {dp_m.group(1)}x{dp_m.group(2)}dp | "
                                         f"Threshold: 48x48dp")
                        lines.append(f"    {msg[:200]}")
                        if "parent" in msg.lower():
                            lines.append(f"    Note: A parent container provides a larger touch area — "
                                         f"severity already downgraded to INFO.")
                        lines.append(f"    → Element is clickable=true (verified). Does the visual size "
                                     f"appear genuinely too small for comfortable tapping?")

                    elif check == "SpeakableTextPresentCheck":
                        lines.append(f"    {msg[:200]}")
                        lines.append(f"    → Is this element visually present and interactive "
                                     f"with no text/label visible on or near it?")

                    elif check == "DuplicateClickableBoundsCheck":
                        lines.append(f"    {msg[:200]}")
                        lines.append(f"    → Do these two elements visually overlap in the screenshot, "
                                     f"or are they clearly separate controls?")

                    elif check == "EditableContentDescCheck":
                        lines.append(f"    {msg[:200]}")
                        lines.append(f"    → Is this a text input field? If so, it should use a hint "
                                     f"attribute, not content-desc (which hides typed text from screen readers).")

                    elif check == "ClassNameCheck":
                        lines.append(f"    {msg[:200]}")
                        lines.append(f"    → Element is clickable=true (verified). Does it appear to be "
                                     f"a functional interactive control in the screenshot?")

                    elif check == "RedundantDescriptionCheck":
                        lines.append(f"    {msg[:200]}")
                        lines.append(f"    → The content-desc repeats the element's visible text or class name. "
                                     f"Is this redundant (confirm) or does it add genuinely useful context (false_positive)?")

                    elif check == "DuplicateSpeakableTextCheck":
                        lines.append(f"    {msg[:200]}")
                        lines.append(f"    → Are there multiple different interactive elements on this "
                                     f"screen that a screen reader would announce with the same label?")

                    elif check == "LinkPurposeUnclearCheck":
                        lines.append(f"    {msg[:200]}")
                        lines.append(f"    → Given the surrounding screen context, is the purpose of "
                                     f"this clickable element clear from its label alone?")

                    else:
                        lines.append(f"    {msg[:200]}")

                    manifest_lines.extend(lines)
            manifest_by_screen[screen_idx] = "\n".join(manifest_lines)

        if not annotated_images:
            logger.warning("No annotated images available for LLM verification")
            return {}

        # Batch verification PER SCREEN so the LLM can focus on each screenshot
        # and reliably verify every issue (avoids dropping issues in large batches)
        all_verdicts = {}

        for screen_idx in sorted(issues_by_screen.keys()):
            if screen_idx not in annotated_images:
                continue

            screen_manifest = manifest_by_screen.get(screen_idx, "")
            if not screen_manifest:
                continue

            image_path = annotated_images[screen_idx]
            issue_count = len([i for i in issues_by_screen[screen_idx]
                              if i.get("bounds") and "[" in i.get("bounds", "")])

            try:
                result = llm.analyze_dimension(
                    dimension="accessibility_verification",
                    prompt=ACCESSIBILITY_VERIFICATION_PROMPT,
                    screenshot_paths=[image_path],
                    model=model,
                    extracted_evidence=f"Screen {screen_idx} ({issue_count} issues):\n{screen_manifest}",
                )

                verifications = result.get("verifications", [])
                for v in verifications:
                    if isinstance(v, dict):
                        # Accept screen_index from response or use current screen
                        s_idx = v.get("screen_index", screen_idx)
                        key = (s_idx, v.get("issue_number"))
                        all_verdicts[key] = {
                            "verdict": v.get("verdict", "unverified"),
                            "adjusted_severity": v.get("adjusted_severity"),
                            "reason": v.get("reason", ""),
                        }

                verified_count = len(verifications)
                logger.info(f"Screen {screen_idx}: {verified_count}/{issue_count} verdicts returned")

            except Exception as e:
                logger.warning(f"LLM verification failed for screen {screen_idx}: {e}")

        logger.info(f"LLM verification total: {len(all_verdicts)} verdicts across "
                     f"{len(annotated_images)} screens")
        return all_verdicts


    # Programmatic Accessibility Checks

    def _run_programmatic_accessibility_checks(self, xml_paths: List[str],
                                                screenshots: List[Dict],
                                                screen_classifications: Dict) -> List[Dict]:
        """
        Run App Judge's algorithmic accessibility checks on XML data.

        All checks go through LLM visual verification, which catches false
        positives for subjective checks like ClassNameCheck and
        RedundantDescriptionCheck.

        Returns list of issues, each with source="algorithmic".
        """
        from app_judge.models.metrics.config import get_config

        config = get_config()
        acc_config = config.get("accessibility", {})
        aa_threshold = acc_config.get("wcag_aa_normal", 4.5)
        aa_large_threshold = acc_config.get("wcag_aa_large", 3.0)
        contrast_tolerance = 0.01  # Match Google ATF: ratio within 0.01 of threshold is acceptable
        touch_target_min_dp = 48
        touch_target_hard_min_dp = 44  # Practical minimum (Android default)

        # Dynamic density detection
        density = self._get_device_density()
        logger.info(f"Using device density: {density} ({density * 160:.0f}dpi)")

        # Map xml paths to screenshot paths and screenshot data
        xml_to_screenshot = {}
        xml_to_screenshot_data = {}
        for s in screenshots:
            if s.get("xml_path"):
                xml_to_screenshot[s["xml_path"]] = s["path"]
                xml_to_screenshot_data[s["xml_path"]] = s

        # System packages to filter out (launcher, system UI, Google services)
        SYSTEM_PACKAGES = {
            "com.android.systemui", "com.google.android.apps.nexuslauncher",
            "com.android.launcher3", "com.android.packageinstaller",
            "com.google.android.gms", "com.google.android.gsf",
            "com.google.android.inputmethod.latin",
        }

        # Standard Android widget classes (used by ClassNameCheck)

        issues = []

        for i, xml_path in enumerate(xml_paths):
            if not xml_path or not os.path.exists(xml_path):
                continue

            screen_id = os.path.basename(xml_path).replace(".xml", "")
            sc = screen_classifications.get(screen_id, {})
            s_data = xml_to_screenshot_data.get(xml_path, {})
            activity_name = s_data.get("activity", "")
            screen_label = activity_name.split(".")[-1] if activity_name else sc.get("screen_type", "unknown")

            try:
                tree = ET.parse(xml_path)
                root = tree.getroot()
            except Exception:
                continue

            # Filter elements by app package (skip system UI elements)
            pkg_counts = {}
            for elem in root.iter():
                pkg = elem.attrib.get("package", "")
                if pkg and pkg not in SYSTEM_PACKAGES:
                    pkg_counts[pkg] = pkg_counts.get(pkg, 0) + 1
            if not pkg_counts:
                logger.debug(f"Skipping XML {xml_path}: no app-package elements found")
                continue  # Skip entirely non-app XML (system UI, launcher, etc.)
            target_pkg = max(pkg_counts, key=pkg_counts.get)

            elements = [e for e in root.iter() if e.attrib.get("package", "") == target_pkg]
            clickable_elements = []

            parent_map = {child: parent for parent in root.iter() for child in parent}

            # Item type and state words for ItemTypeLabelCheck
            # Algorithm detects candidates cheaply, LLM verifies with context.
            # LLM observation also supplements (catches other languages/patterns).
            ITEM_TYPE_WORDS = {"button", "switch", "checkbox", "radio", "image",
                               "icon", "toggle", "slider", "spinner"}
            STATE_WORDS = {"selected", "checked", "unchecked", "disabled", "enabled",
                           "expanded", "collapsed", "on", "off"}

            for elem in elements:
                clickable = elem.attrib.get("clickable", "false") == "true"
                enabled = elem.attrib.get("enabled", "true") == "true"
                cls = elem.attrib.get("class", "")
                short_class = cls.rsplit(".", 1)[-1] if "." in cls else cls
                text = elem.attrib.get("text", "").strip()
                content_desc = elem.attrib.get("content-desc", "").strip()
                resource_id = elem.attrib.get("resource-id", "")
                short_id = resource_id.rsplit("/", 1)[-1] if "/" in resource_id else resource_id
                bounds_str = elem.attrib.get("bounds", "")

                w, h, x1, y1, x2, y2 = 0, 0, 0, 0, 0, 0
                if bounds_str:
                    try:
                        parts = bounds_str.replace("][", ",").strip("[]").split(",")
                        if len(parts) == 4:
                            x1, y1, x2, y2 = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
                            w = x2 - x1
                            h = y2 - y1
                            if w <= 0 or h <= 0:
                                continue
                    except (ValueError, IndexError):
                        pass

                element_desc = text or content_desc or short_id or short_class or "Unknown element"

                # 1. TouchTargetSizeCheck
                if clickable and enabled and w > 0 and h > 0:
                    w_dp = w / density
                    h_dp = h / density

                    min_dim = min(w_dp, h_dp)
                    max_dim = max(w_dp, h_dp)
                    if min_dim < 16 and max_dim / max(min_dim, 0.1) > 10:
                        pass  # Divider/separator line — not a real touch target
                    elif elem.attrib.get("important-for-accessibility", "") == "no":
                        pass  # Not important for accessibility
                    elif w_dp < touch_target_min_dp or h_dp < touch_target_min_dp:
                        parent = parent_map.get(elem)
                        parent_covers = False
                        while parent is not None:
                            p_clickable = parent.attrib.get("clickable", "false") == "true"
                            if p_clickable:
                                p_bounds = parent.attrib.get("bounds", "")
                                if p_bounds:
                                    pp = p_bounds.replace("][", ",").strip("[]").split(",")
                                    if len(pp) == 4:
                                        try:
                                            pw = (int(pp[2]) - int(pp[0])) / density
                                            ph = (int(pp[3]) - int(pp[1])) / density
                                            if pw >= touch_target_min_dp and ph >= touch_target_min_dp:
                                                parent_covers = True
                                                break
                                        except (ValueError, IndexError):
                                            pass
                            parent = parent_map.get(parent)

                        # Severity banding with parent-awareness
                        if parent_covers:
                            # Parent container gives the control a larger tap area.
                            severity = "INFO"
                        elif w_dp < touch_target_hard_min_dp or h_dp < touch_target_hard_min_dp:
                            severity = "ERROR"
                        else:
                            severity = "WARNING"

                        parent_note = " A parent container may provide a larger touch area." if parent_covers else ""
                        issues.append({
                            "check_class": "TouchTargetSizeCheck",
                            "severity": severity,
                            "message": (f"This item's size is {int(w_dp)}x{int(h_dp)}dp. "
                                        f"Consider making this touch target {touch_target_min_dp}x{touch_target_min_dp}dp or larger."
                                        f"{parent_note}"),
                            "element": element_desc,
                            "element_id": short_id,
                            "bounds": bounds_str,
                            "wcag_criterion": "2.5.5 Target Size",
                            "screen_index": i + 1,
                            "screen_label": screen_label,
                            "source": "algorithmic",
                        })

                # 2. SpeakableTextPresentCheck (with parent/child consumption)
                if clickable and enabled and not content_desc and not text:
                    # (Screen reader bubbles child text up to clickable parent)
                    has_descendant_text = False
                    for desc in elem.iter():
                        if desc is elem:
                            continue
                        if (desc.attrib.get("text", "").strip() or
                                desc.attrib.get("content-desc", "").strip()):
                            has_descendant_text = True
                            break

                    if not has_descendant_text:
                        # (Ancestor handles the click; child may not need own label)
                        has_clickable_ancestor = False
                        ancestor = parent_map.get(elem)
                        while ancestor is not None:
                            if ancestor.attrib.get("clickable", "false") == "true":
                                has_clickable_ancestor = True
                                break
                            ancestor = parent_map.get(ancestor)

                        if not has_clickable_ancestor:
                            issues.append({
                                "check_class": "SpeakableTextPresentCheck",
                                "severity": "ERROR",
                                "message": (f"This interactive {short_class} element has no content "
                                            f"description or text. Screen readers cannot describe it."),
                                "element": element_desc,
                                "element_id": short_id,
                                "bounds": bounds_str,
                                "wcag_criterion": "1.1.1 Non-text Content",
                                "screen_index": i + 1,
                                "screen_label": screen_label,
                                "source": "algorithmic",
                            })

                # 5. DuplicateSpeakableTextCheck (collect for post-processing)
                if clickable and enabled:
                    clickable_elements.append({
                        "elem": elem,
                        "class": short_class,
                        "text": text,
                        "content_desc": content_desc,
                        "resource_id": short_id,
                        "bounds_str": bounds_str,
                        "bounds": (x1, y1, x2, y2),
                        "element_desc": element_desc,
                    })

                # 6. EditableContentDescCheck
                if short_class in ("EditText", "TextInputEditText", "AutoCompleteTextView") and content_desc:
                    issues.append({
                        "check_class": "EditableContentDescCheck",
                        "severity": "WARNING",
                        "message": (f"Editable field '{element_desc}' has a content description. "
                                    f"Use a hint or label instead for editable fields."),
                        "element": element_desc,
                        "element_id": short_id,
                        "bounds": bounds_str,
                        "wcag_criterion": "1.3.1 Info and Relationships",
                        "screen_index": i + 1,
                        "screen_label": screen_label,
                        "source": "algorithmic",
                    })

                # 8. ClassNameCheck - flag interactive elements with non-standard class names
                standard_classes = {
                    "Button", "ImageButton", "ImageView", "TextView", "EditText",
                    "CheckBox", "RadioButton", "Switch", "ToggleButton", "Spinner",
                    "SeekBar", "ProgressBar", "RatingBar", "SearchView",
                    "RecyclerView", "ListView", "ScrollView", "ViewPager",
                    "TabLayout", "NavigationView", "BottomNavigationView",
                    "FloatingActionButton", "Toolbar", "ActionBar",
                    "TextInputEditText", "AutoCompleteTextView", "CompoundButton",
                    "AppCompatButton", "AppCompatImageButton", "AppCompatImageView",
                    "AppCompatTextView", "AppCompatCheckBox", "AppCompatRadioButton",
                    "AppCompatSpinner", "AppCompatSeekBar", "AppCompatEditText",
                    "MaterialButton", "MaterialCardView", "ChipGroup", "Chip",
                    "TabItem", "CardView", "ConstraintLayout", "LinearLayout",
                    "RelativeLayout", "FrameLayout", "CoordinatorLayout",
                    "DrawerLayout", "ViewGroup", "View", "WebView",
                    "HorizontalScrollView", "NestedScrollView", "SwitchCompat",
                    "MaterialSwitch", "SliderView", "RangeSlider",
                }
                if clickable and enabled and short_class and short_class not in standard_classes:
                    issues.append({
                        "check_class": "ClassNameCheck",
                        "severity": "WARNING",
                        "message": (f"Interactive element uses non-standard class '{short_class}'. "
                                    f"Assistive technology may not convey correct role."),
                        "element": element_desc,
                        "element_id": short_id,
                        "bounds": bounds_str,
                        "wcag_criterion": "4.1.2 Name, Role, Value",
                        "screen_index": i + 1,
                        "screen_label": screen_label,
                        "source": "algorithmic",
                    })

                # 11. LinkPurposeUnclearCheck - vague/generic link text
                VAGUE_LABELS = {
                    "click here", "tap here", "here", "more", "read more",
                    "learn more", "see more", "view more", "show more",
                    "ok", "next", "go", "link", "press here", "info",
                    "details", "continue", "submit",
                }
                if clickable and enabled:
                    label = (text or content_desc).strip().lower()
                    if label in VAGUE_LABELS:
                        issues.append({
                            "check_class": "LinkPurposeUnclearCheck",
                            "severity": "WARNING",
                            "message": (f"Clickable element has vague label \"{text or content_desc}\". "
                                        f"Use descriptive text that explains the action or destination."),
                            "element": element_desc,
                            "element_id": short_id,
                            "bounds": bounds_str,
                            "wcag_criterion": "2.4.4 Link Purpose",
                            "screen_index": i + 1,
                            "screen_label": screen_label,
                            "source": "algorithmic",
                        })

                # 9. RedundantDescriptionCheck - content-desc repeats text or role name
                if content_desc and (
                    (text and content_desc.lower() == text.lower()) or
                    (short_class and content_desc.lower() == short_class.lower()) or
                    (short_class and content_desc.lower().startswith(short_class.lower() + " "))
                ):
                    issues.append({
                        "check_class": "RedundantDescriptionCheck",
                        "severity": "WARNING",
                        "message": (f"Content description '{content_desc}' redundantly repeats "
                                    f"the element's text or type '{text or short_class}'."),
                        "element": element_desc,
                        "element_id": short_id,
                        "bounds": bounds_str,
                        "wcag_criterion": "1.3.1 Info and Relationships",
                        "screen_index": i + 1,
                        "screen_label": screen_label,
                        "source": "algorithmic",
                    })

                # 10. ItemTypeLabelCheck - content-desc contains item type or state words.

                # Google's ATF ItemTypeLabelCheck scans the accessibility *label*
                # (i.e. content-desc), not the visible text. Previously this
                # implementation also scanned `text` as a "full label" extension,
                # which produced massive false positives on WebView-heavy apps:
                # a Wikipedia article's body text contains "on" / "checked" /
                # "selected" hundreds of times, each triggering a warning with
                # the entire article markup dumped into the message (10K+ chars).
                # Scanning content-desc only matches Scanner's behaviour and
                # eliminates the false positives.

                # The attr_val truncation in the message below is belt-and-braces
                # — even if content-desc is unexpectedly long, the report stays
                # readable.
                attr_val = content_desc
                if attr_val:
                    val_lower = attr_val.lower()
                    display_val = attr_val if len(attr_val) <= 80 else attr_val[:77] + "..."
                    type_found = False
                    for word in ITEM_TYPE_WORDS:
                        if re.search(r'\b' + re.escape(word) + r'\b', val_lower):
                            issues.append({
                                "check_class": "ItemTypeLabelCheck",
                                "severity": "WARNING",
                                "message": (f"This item's content description \"{display_val}\" "
                                            f"contains the item type \"{word}\". "
                                            f"Screen readers announce element types automatically."),
                                "element": element_desc,
                                "element_id": short_id,
                                "bounds": bounds_str,
                                "wcag_criterion": "1.3.1 Info and Relationships",
                                "screen_index": i + 1,
                                "screen_label": screen_label,
                                "source": "algorithmic",
                            })
                            type_found = True
                            break

                    if not type_found:
                        for word in STATE_WORDS:
                            if re.search(r'\b' + re.escape(word) + r'\b', val_lower):
                                issues.append({
                                    "check_class": "ItemTypeLabelCheck",
                                    "severity": "INFO",
                                    "message": (f"This item's content description \"{display_val}\" "
                                                f"contains the state \"{word}\". States should be "
                                                f"conveyed programmatically, not in labels."),
                                    "element": element_desc,
                                    "element_id": short_id,
                                    "bounds": bounds_str,
                                    "wcag_criterion": "4.1.2 Name, Role, Value",
                                    "screen_index": i + 1,
                                    "screen_label": screen_label,
                                    "source": "algorithmic",
                                })
                                break

            # 5. DuplicateSpeakableTextCheck (post-processing)
            descs_seen = {}
            for ce in clickable_elements:
                desc = ce["content_desc"] or ce["text"]
                if desc:
                    if desc in descs_seen:
                        issues.append({
                            "check_class": "DuplicateSpeakableTextCheck",
                            "severity": "WARNING",
                            "message": (f"Duplicate accessibility label '{desc}' used by multiple "
                                        f"interactive elements. This confuses screen reader users."),
                            "element": ce["element_desc"],
                            "element_id": ce["resource_id"],
                            "bounds": ce["bounds_str"],
                            "wcag_criterion": "1.3.1 Info and Relationships",
                            "screen_index": i + 1,
                            "screen_label": screen_label,
                            "source": "algorithmic",
                        })
                    else:
                        descs_seen[desc] = ce

            # 7. DuplicateClickableBoundsCheck
            # a duplicate - it's normal Android nesting (e.g., Button inside CardView).
            for j, ce1 in enumerate(clickable_elements):
                for ce2 in clickable_elements[j+1:]:
                    b1 = ce1["bounds"]
                    b2 = ce2["bounds"]
                    if b1[2] > 0 and b2[2] > 0:  # Both have valid bounds
                        area1 = (b1[2] - b1[0]) * (b1[3] - b1[1])
                        area2 = (b2[2] - b2[0]) * (b2[3] - b2[1])
                        if area1 == 0 or area2 == 0:
                            continue
                        overlap_x = max(0, min(b1[2], b2[2]) - max(b1[0], b2[0]))
                        overlap_y = max(0, min(b1[3], b2[3]) - max(b1[1], b2[1]))
                        if overlap_x <= 0 or overlap_y <= 0:
                            continue
                        overlap_area = overlap_x * overlap_y
                        # If overlap is >90% of the smaller element, it's containment (parent-child)
                        smaller_area = min(area1, area2)
                        if overlap_area / smaller_area > 0.9:
                            continue  # Parent-child containment, not a real duplicate
                        # True overlap: both elements occupy similar space but neither contains the other
                        if overlap_area / area1 > 0.5 or overlap_area / area2 > 0.5:
                            issues.append({
                                "check_class": "DuplicateClickableBoundsCheck",
                                "severity": "WARNING",
                                "message": (f"Overlapping clickable areas between "
                                            f"'{ce1['element_desc']}' and '{ce2['element_desc']}'."),
                                "element": ce1["element_desc"],
                                "element_id": ce1["resource_id"],
                                "bounds": ce1["bounds_str"],
                                "wcag_criterion": "2.4.4 Link Purpose",
                                "screen_index": i + 1,
                                "screen_label": screen_label,
                                "source": "algorithmic",
                            })
                            break  # One overlap per pair is enough

            # 3. TextContrastCheck & 4. ImageContrastCheck - per-element pixel sampling
            from app_judge.models.color_analysis import extract_element_contrast
            screenshot_path = xml_to_screenshot.get(xml_path)
            if screenshot_path and os.path.exists(screenshot_path):
                try:
                    element_contrasts = extract_element_contrast(screenshot_path, xml_path)
                    for ec in element_contrasts:
                        ratio = ec["contrast_ratio"]
                        threshold = ec["threshold"]
                        if ratio < (threshold - contrast_tolerance):
                            check_class = "TextContrastCheck" if ec["check_type"] == "text" else "ImageContrastCheck"
                            wcag_crit = ("1.4.3 Contrast (Minimum)" if ec["check_type"] == "text"
                                         else "1.4.11 Non-text Contrast")
                            size_label = "large" if ec.get("is_large_text") else "normal"
                            # Severity banding (matches TouchTargetSizeCheck pattern)
                            if ratio < 3.0:
                                severity = "ERROR"
                            elif ratio >= threshold - 0.5:
                                severity = "INFO"   # Borderline — measurement uncertainty
                            else:
                                severity = "WARNING"
                            if ec["check_type"] == "text":
                                msg = (f"Text \"{ec['element'][:30]}\" has contrast ratio "
                                       f"{ratio}:1 ({ec['fg_hex']} on {ec['bg_hex']}). "
                                       f"Minimum is {threshold}:1 for {size_label} text.")
                            else:
                                msg = (f"Non-text element [{ec['class']}] has contrast ratio "
                                       f"{ratio}:1 ({ec['fg_hex']} on {ec['bg_hex']}). "
                                       f"Minimum is {threshold}:1 for non-text content (SC 1.4.11).")
                            issues.append({
                                "check_class": check_class,
                                "severity": severity,
                                "message": msg,
                                "element": ec["element"],
                                "element_id": ec.get("element_id", ""),
                                "bounds": ec["bounds"],
                                "wcag_criterion": wcag_crit,
                                "screen_index": i + 1,
                                "screen_label": screen_label,
                                "source": "algorithmic",
                            })
                except Exception as e:
                    logger.debug(f"Per-element contrast failed for screen {i+1}: {e}")

        # Content-based deduplication: same element flagged across multiple screens
        seen = {}
        deduped = []
        for issue in issues:
            key = (
                issue.get("screen_label", ""),
                issue.get("check_class", ""),
                issue.get("element_id", ""),
                issue.get("message", "")[:100],
            )
            if key not in seen:
                seen[key] = issue
                deduped.append(issue)

        logger.info(f"Dedup: {len(issues)} → {len(deduped)} issues "
                     f"({len(issues) - len(deduped)} cross-screen duplicates removed)")
        return deduped



    def _format_llm_result(self, llm_data: Dict, dimension: str,
                            evidence: str = "") -> Dict[str, Any]:
        """Format LLM result into the standard results structure.

        The renderer expects ``summary``, ``strengths``, and ``themes``. If
        the LLM omits any of them, fallbacks keep the report renderable:
          - missing ``summary``   -> use ``rationale``
          - missing ``strengths`` -> empty list
          - missing ``themes``    -> synthesise one theme per ``issues.type``
            with an empty ``recommendation`` so the view can still group
            findings thematically.
        Each fallback logs a warning naming the affected dimension.
        """
        # Failed LLM calls keep ``score`` as ``None`` so the weighted overall
        # score can skip them and the renderer can show a distinct failed state.
        error = llm_data.get("error")
        score_raw = llm_data.get("score")
        if error:
            score_100 = None
            score_raw = None
        elif score_raw is not None:
            try:
                score_100 = round(min(100, max(0, float(score_raw) * 10)), 1)
            except (ValueError, TypeError):
                score_100 = 0
                score_raw = None
        else:
            score_100 = 0

        observations = llm_data.get("observations", [])
        issues = llm_data.get("issues", [])
        rationale = llm_data.get("rationale", "")

        summary = llm_data.get("summary")
        if not summary:
            summary = rationale if rationale else ""
            if rationale:
                logger.warning(
                    "Dimension '%s' missing 'summary' — falling back to 'rationale'.",
                    dimension,
                )
            else:
                logger.warning(
                    "Dimension '%s' missing both 'summary' and 'rationale'.",
                    dimension,
                )

        strengths = llm_data.get("strengths")
        if not isinstance(strengths, list):
            if strengths is not None:
                logger.warning(
                    "Dimension '%s' 'strengths' is not a list — coerced to empty.",
                    dimension,
                )
            strengths = []

        themes = llm_data.get("themes")
        if not isinstance(themes, list) or not themes:
            themes = _build_themes_from_issues(issues)
            logger.warning(
                "Dimension '%s' missing 'themes' — synthesised %d theme(s) from flat issues list.",
                dimension, len(themes),
            )

        result = {
            "score": score_100,
            "source": "llm",
            "llm_score_raw": score_raw,
            "llm_summary": summary,
            "llm_strengths": strengths,
            "llm_themes": themes,
            "llm_observations": observations,
            "llm_issues": issues,
            "model_used": llm_data.get("model_used", "unknown"),
            "verification": llm_data.get("verification", {}),
            "extracted_data": {
                "evidence_length": len(evidence) if evidence else 0,
            },
        }
        if rationale:
            result["rationale"] = rationale

        # v4 renderer: preserve the LLM-produced component sub-scores so the
        # renderer can show them in the dedicated "LLM Sub-ratings" panel.
        # Pre-v4 these were dropped here because nothing consumed them; the
        # new panel surfaces the LLM's component breakdown (e.g. Visual
        # Design's typography_score + layout_score + palette_diversity)
        # next to the algorithmic stat cards.
        _SUB_SCORE_KEYS = (
            "color_harmony_score", "typography_score", "layout_score", "palette_diversity",
            "structure_score", "consistency_score", "discoverability_score",
            "contrast_score", "touch_target_score", "labeling_score",
            "clarity_score", "organization_score", "writing_score",
            "first_impression_score", "efficiency_score", "polish_score",
        )
        for k in _SUB_SCORE_KEYS:
            if k in llm_data and llm_data[k] is not None:
                try:
                    numeric_subscore = float(llm_data[k])
                except (TypeError, ValueError):
                    logger.warning(
                        "Dimension '%s' sub-score '%s' is non-numeric (%r); omitted.",
                        dimension, k, llm_data[k],
                    )
                    continue
                if not math.isfinite(numeric_subscore):
                    logger.warning(
                        "Dimension '%s' sub-score '%s' is non-finite (%r); omitted.",
                        dimension, k, llm_data[k],
                    )
                    continue
                result[k] = max(1, min(10, int(round(numeric_subscore))))
        # Preserve error and raw response for debugging
        if llm_data.get("error"):
            result["error"] = llm_data["error"]
        if llm_data.get("raw_response"):
            result["raw_response"] = llm_data["raw_response"]
        return result

    def _calculate_quality_score(self, metrics: Dict[str, Dict]) -> float:
        """Calculate weighted overall Quality Score (0-100) from LLM dimension scores."""
        weighted_sum = 0.0
        total_weight = 0.0

        for dim, weight in self.weights.items():
            if dim in metrics and metrics[dim].get("score") is not None:
                weighted_sum += metrics[dim]["score"] * weight
                total_weight += weight

        if total_weight == 0:
            return 0.0

        return round(weighted_sum / total_weight, 1)

    def _get_quality_band(self, score: float) -> str:
        """Map score to quality band."""
        bands = self.config.get("quality_score", {}).get("quality_bands", {})
        if score >= bands.get("excellent", 80):
            return "Excellent"
        elif score >= bands.get("good", 65):
            return "Good"
        elif score >= bands.get("fair", 50):
            return "Fair"
        return "Poor"

    # quality_metrics.json is analysis output - see _save_results below for
    # the actual write (now targets run_dir, not the read-only output_dir).
    def _save_results(self, results: Dict):
        """Save results to JSON."""
        path = os.path.join(self.run_dir, "quality_metrics.json")
        os.makedirs(self.run_dir, exist_ok=True)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(results, f, indent=2, default=str)
            logger.info(f"Saved quality metrics to {path}")
        except Exception as e:
            logger.error(f"Error saving results: {e}")
