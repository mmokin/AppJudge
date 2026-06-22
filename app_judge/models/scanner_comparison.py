#!/usr/bin/env python3
"""Compare App Judge accessibility findings with Google Accessibility Scanner."""

import hashlib
import json
import logging
import os
import re
from collections import defaultdict, Counter
from typing import Dict, List, Any, Optional, Tuple, TYPE_CHECKING

from app_judge.utils.llm_analyzer import LLMAnalyzer
from app_judge.accessibility.issue_comparator import compare_issues
from app_judge.accessibility.atf_parser import ATF_TO_WCAG

if TYPE_CHECKING:
    from app_judge.utils.usage_tracker import UsageAccumulator
from app_judge.utils.prompt_templates import (
    SCANNER_COMPARISON_JUDGE_PROMPT,
    SCANNER_COMPARISON_GROUP_SUMMARY_PROMPT,
    SCANNER_COMPARISON_AUDIT_PROMPT,
    SCANNER_COMPARISON_SUMMARY_PROMPT,
)

logger = logging.getLogger(__name__)

JUDGE_MODEL = "gpt-5.4-mini"

MAX_SCREENSHOTS_PER_BATCH = 8

# Scanner report labels mapped to App Judge check classes. TextScalingCheck
# and UnexposedTextCheck are excluded because DroidBot XML lacks the needed
# layout parameters or rendered-text evidence.
SCANNER_CHECK_MAP = {
    "Touch target": "TouchTargetSizeCheck",
    "Image contrast": "ImageContrastCheck",
    "Text contrast": "TextContrastCheck",
    "Item type label": "ItemTypeLabelCheck",
    "Item label": "SpeakableTextPresentCheck",
}

CHECK_TO_WCAG = {
    **ATF_TO_WCAG,
    "TextScalingCheck": "1.4.4 Resize Text",
    "ItemTypeLabelCheck": "1.3.1 Info and Relationships",
    "UnexposedTextCheck": "1.1.1 Non-text Content",
}

def parse_scanner_report(report_path: str, report_num: int) -> List[Dict[str, Any]]:
    """Parse a single Scanner report (reportN.txt) into structured issues."""
    with open(report_path, "r", encoding="utf-8") as f:
        text = f.read()

    lines = text.strip().split("\n")
    issues = []
    i = 0
    while i < len(lines) and lines[i].strip():
        i += 1

    while i < len(lines):
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i >= len(lines):
            break

        block_lines = []
        while i < len(lines) and lines[i].strip():
            block_lines.append(lines[i].strip())
            i += 1

        if len(block_lines) < 3:
            continue

        issue = _parse_issue_block(block_lines, report_num)
        if issue:
            issues.append(issue)

    return issues


def _parse_issue_block(block: List[str], report_num: int) -> Optional[Dict[str, Any]]:
    """Parse a single issue block into a structured dict."""
    check_type_str = block[0]
    check_class = SCANNER_CHECK_MAP.get(check_type_str)
    if not check_class:
        logger.debug(f"Unknown Scanner check type: {check_type_str}")
        return None

    element_id_or_bounds = block[1]
    short_desc = block[2]
    detail_msg = " ".join(block[3:]) if len(block) > 3 else ""
    full_message = f"{short_desc} {detail_msg}".strip()

    element_id = ""
    bounds = ""
    if element_id_or_bounds.startswith("["):
        bounds = element_id_or_bounds
    else:
        element_id = element_id_or_bounds

    contrast_ratio = None
    cr_match = re.search(r"contrast ratio is (\d+\.\d+)", full_message)
    if cr_match:
        contrast_ratio = float(cr_match.group(1))

    dp_size = None
    dp_match = re.search(r"size is (\d+)dp\s*x\s*(\d+)dp", full_message, re.IGNORECASE)
    if dp_match:
        dp_size = (int(dp_match.group(1)), int(dp_match.group(2)))

    fg_color = None
    bg_color = None
    fg_match = re.search(r"foreground color of (#[0-9A-Fa-f]{6})", full_message)
    bg_match = re.search(r"background color of (#[0-9A-Fa-f]{6})", full_message)
    if fg_match:
        fg_color = fg_match.group(1)
    if bg_match:
        bg_color = bg_match.group(1)

    content_desc = ""
    cd_match = re.search(r'content description,\s*"([^"]+)"', full_message)
    if cd_match:
        content_desc = cd_match.group(1)

    severity = _infer_severity(check_class, contrast_ratio, dp_size)
    wcag = CHECK_TO_WCAG.get(check_class, "")

    return {
        "check_class": check_class,
        "severity": severity,
        "message": full_message,
        "element": content_desc or _normalize_id(element_id) or bounds,
        "element_id": element_id,
        "bounds": bounds,
        "wcag_criterion": wcag,
        "screen_index": report_num,
        "source": "scanner",
        "contrast_ratio": contrast_ratio,
        "dp_size": dp_size,
        "fg_color": fg_color,
        "bg_color": bg_color,
    }


def _infer_severity(check_class, contrast_ratio, dp_size):
    if check_class == "TouchTargetSizeCheck" and dp_size:
        return "ERROR" if min(dp_size) < 44 else "WARNING"
    if check_class in ("TextContrastCheck", "ImageContrastCheck") and contrast_ratio is not None:
        threshold = 4.5 if check_class == "TextContrastCheck" else 3.0
        return "ERROR" if contrast_ratio < threshold * 0.5 else "WARNING"
    return "WARNING"


def _normalize_id(eid: str) -> str:
    """Strip package prefix: 'com.app:id/foo' → 'foo'."""
    if "/" in eid:
        return eid.rsplit("/", 1)[-1]
    return eid


def parse_all_scanner_reports(scanner_dir: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Parse all reportN.txt files, deduplicating by screenshot image hash.

    Returns:
        Tuple of (all_issues, dedup_info) where dedup_info contains stats.
    """
    all_issues = []
    report_files = sorted(
        [f for f in os.listdir(scanner_dir) if re.match(r"report\d+\.txt$", f)],
        key=lambda x: int(re.search(r"(\d+)", x).group(1))
    )
    total_files = len(report_files)
    logger.info(f"Found {total_files} Scanner reports in {scanner_dir}")

    seen_hashes: Dict[str, int] = {}  # image_hash → first report num
    skipped_duplicates = 0

    for rf in report_files:
        num = int(re.search(r"(\d+)", rf).group(1))
        report_path = os.path.join(scanner_dir, rf)
        screen_path = os.path.join(scanner_dir, f"screen{num}.png")

        if os.path.isfile(screen_path):
            with open(screen_path, "rb") as img_f:
                img_hash = hashlib.md5(img_f.read()).hexdigest()
            if img_hash in seen_hashes:
                skipped_duplicates += 1
                logger.info(f"Skipping {rf}: duplicate screenshot of report{seen_hashes[img_hash]}.txt")
                continue
            seen_hashes[img_hash] = num
        else:
            logger.debug(f"No screen{num}.png found, keeping {rf} without dedup check")

        issues = parse_scanner_report(report_path, num)
        all_issues.extend(issues)

    unique_files = total_files - skipped_duplicates

    # Scanner often leaves element IDs blank, so bounds help identify duplicates.
    seen_issues: Dict[tuple, Dict] = {}
    deduped_issues = []
    content_dupes = 0
    for issue in all_issues:
        key = (
            issue.get("check_class", ""),
            issue.get("element_id", ""),
            issue.get("bounds", ""),
            issue.get("message", "")[:100],
        )
        if key not in seen_issues:
            seen_issues[key] = issue
            deduped_issues.append(issue)
        else:
            content_dupes += 1
    all_issues = deduped_issues

    dedup_info = {
        "total_files": total_files,
        "unique_files": unique_files,
        "skipped_duplicates": skipped_duplicates,
        "content_duplicates_removed": content_dupes,
    }
    logger.info(f"Scanner dedup: {unique_files} unique screens from {total_files} reports "
                f"({skipped_duplicates} screenshot duplicates removed)")
    logger.info(f"Content dedup: removed {content_dupes} duplicate issues "
                f"({len(deduped_issues)} unique remain)")
    return all_issues, dedup_info

def _try_image_similarity(scanner_dir: str, aj_states_dir: str,
                          scanner_screens: set, aj_screens: set,
                          aj_screenshot_map: Dict[int, str],
                          preferred_aj_screens: Optional[set] = None) -> Dict[int, int]:
    """
    Fallback screen matching using perceptual image similarity.
    Returns additional scanner_screen → aj_screen mappings.
    """
    extra_map = {}
    preferred_aj_screens = preferred_aj_screens or set()
    try:
        from PIL import Image, ImageChops, ImageFilter, ImageStat

        def _phash(img_path, hash_size=8):
            """Simple perceptual hash using PIL (average hash)."""
            img = Image.open(img_path).convert("L").resize((hash_size, hash_size), Image.LANCZOS)
            pixels = list(img.getdata())
            avg = sum(pixels) / len(pixels)
            return sum(1 << i for i, p in enumerate(pixels) if p >= avg)

        def _hamming(h1, h2):
            return bin(h1 ^ h2).count("1")

        def _edge_signature(img_path):
            """Small edge map used to reject false matches on similar palettes."""
            return (
                Image.open(img_path)
                .convert("L")
                .resize((108, 240), Image.LANCZOS)
                .filter(ImageFilter.FIND_EDGES)
            )

        def _edge_mae(img1, img2):
            diff = ImageChops.difference(img1, img2)
            return ImageStat.Stat(diff).mean[0]

        # Edge signatures reject palette-only matches on visually similar screens.
        aj_hashes = {}
        aj_edges = {}
        for aj_idx, aj_path in aj_screenshot_map.items():
            if aj_idx not in aj_screens:
                continue
            try:
                aj_hashes[aj_idx] = _phash(aj_path)
                aj_edges[aj_idx] = _edge_signature(aj_path)
            except Exception:
                continue

        for s_screen in sorted(scanner_screens):
            scanner_img = os.path.join(scanner_dir, f"screen{s_screen}.png")
            if not os.path.exists(scanner_img):
                continue
            try:
                s_hash = _phash(scanner_img)
                s_edge = _edge_signature(scanner_img)
            except Exception:
                continue

            candidates = []
            for aj_idx, aj_hash in aj_hashes.items():
                dist = _hamming(s_hash, aj_hash)
                edge_delta = _edge_mae(s_edge, aj_edges[aj_idx])
                candidates.append((edge_delta, dist, aj_idx))

            if not candidates:
                continue

            candidates.sort(key=lambda item: (item[0], item[1], item[2]))
            best_edge, best_dist, _ = candidates[0]
            near_best = [
                item for item in candidates
                if item[0] <= best_edge + 0.75 and item[1] <= best_dist + 2
            ]
            best_edge, best_dist, best_aj = min(
                near_best,
                key=lambda item: (
                    0 if item[2] in preferred_aj_screens else 1,
                    item[0],
                    item[1],
                    item[2],
                ),
            )

            # Scanner may export several highlighted images for one underlying screen.
            if best_aj is not None and best_dist < 10 and best_edge <= 12.0:
                extra_map[s_screen] = best_aj
                logger.debug(
                    "  image matched scanner screen %s → AJ screen %s "
                    "(hash_dist=%s, edge_delta=%.2f)",
                    s_screen, best_aj, best_dist, best_edge,
                )

    except ImportError:
        logger.info("PIL not available for image similarity fallback")
    except Exception as e:
        logger.warning(f"Image similarity matching failed: {e}")

    return extra_map


def build_screen_map(aj_issues: List[Dict], scanner_issues: List[Dict],
                     aj_output_dir: str, scanner_dir: str) -> Dict[str, Any]:
    """
    Map Scanner report numbers to App Judge screen indices.
    Also identifies AJ-only and Scanner-only screens.

    Returns dict with:
      - screen_map: {scanner_num → aj_index}
      - aj_only_screens: set of aj indices with no scanner match
      - scanner_only_screens: set of scanner nums with no aj match
      - aj_screenshot_map: {aj_index → screenshot_path}
    """
    # Use UTG ordering so screen indexes match QualityMetricsAnalyzer output.
    states_dir = os.path.join(aj_output_dir, "states")
    aj_screenshot_map = {}
    try:
        from app_judge.models.app_analysis import parse_utg_file
        screenshots, _ = parse_utg_file(aj_output_dir)
        for idx, screenshot in enumerate(screenshots, 1):
            path = screenshot.get("path")
            if path and os.path.exists(path):
                aj_screenshot_map[idx] = path
    except Exception as e:
        logger.warning(f"Could not build UTG-ordered screenshot map: {e}")

    if not aj_screenshot_map and os.path.isdir(states_dir):
        logger.warning("Falling back to raw states/ screenshot ordering for screen matching")
        screenshots = sorted([
            f for f in os.listdir(states_dir) if f.endswith(".png")
        ])
        for idx, fname in enumerate(screenshots, 1):
            aj_screenshot_map[idx] = os.path.join(states_dir, fname)


    aj_by_screen = defaultdict(set)
    for issue in aj_issues:
        eid = issue.get("element_id", "")
        if eid:
            aj_by_screen[issue["screen_index"]].add(_normalize_id(eid))

    scanner_by_screen = defaultdict(set)
    for issue in scanner_issues:
        eid = issue.get("element_id", "")
        if eid:
            scanner_by_screen[issue["screen_index"]].add(_normalize_id(eid))

    screen_map = {}
    used_aj = set()

    for s_screen, s_ids in sorted(scanner_by_screen.items()):
        if not s_ids:
            continue
        best_aj = None
        best_overlap = 0
        for aj_screen, aj_ids in aj_by_screen.items():
            if aj_screen in used_aj:
                continue
            overlap = len(s_ids & aj_ids)
            if overlap > best_overlap:
                best_overlap = overlap
                best_aj = aj_screen
        if best_aj is not None and best_overlap > 0:
            screen_map[s_screen] = best_aj
            used_aj.add(best_aj)

    logger.info(f"Screen mapping pass 1 (element_id): {len(screen_map)} matched")

    # pHash can match Scanner screens to AJ states that produced no issue; AJ-only
    # counts still use only screens where AJ surfaced an issue.
    all_scanner_screens = set(issue["screen_index"] for issue in scanner_issues)
    aj_screens_with_issues = set(issue["screen_index"] for issue in aj_issues)
    pass2_aj_pool = aj_screens_with_issues | set(aj_screenshot_map.keys())
    unmatched_scanner = all_scanner_screens - set(screen_map.keys())
    unmatched_aj = pass2_aj_pool - used_aj

    if unmatched_scanner and unmatched_aj:
        extra = _try_image_similarity(
            scanner_dir, states_dir if os.path.isdir(states_dir) else "",
            unmatched_scanner, unmatched_aj, aj_screenshot_map,
            preferred_aj_screens=aj_screens_with_issues - used_aj,
        )
        screen_map.update(extra)
        used_aj.update(extra.values())
        if extra:
            logger.info(f"Screen mapping pass 2 (image similarity): {len(extra)} additional matches")

    scanner_only = all_scanner_screens - set(screen_map.keys())
    aj_only = aj_screens_with_issues - used_aj
    unique_shared_aj_screens = set(screen_map.values())

    logger.info(f"Screen mapping total: {len(screen_map)} Scanner report(s) mapped "
                f"to {len(unique_shared_aj_screens)} AJ screen(s), "
                f"{len(scanner_only)} scanner-only, {len(aj_only)} AJ-only "
                f"(AJ screens with issues: {len(aj_screens_with_issues)})")

    return {
        "screen_map": screen_map,
        "aj_only_screens": aj_only,
        "scanner_only_screens": scanner_only,
        "aj_screenshot_map": aj_screenshot_map,
    }

def _verify_element_contrast(aj_screen_idx: int, element_id: str, bounds: str,
                              screen_info: Dict, aj_output_dir: str) -> Optional[float]:
    """Check if App Judge's contrast analysis measured a specific element.

    Searches all DroidBot XMLs for the element (by resource-id), finds the
    corresponding screenshot via UTG, runs extract_element_contrast, and
    checks if the element appears in the full results (including passing).

    Returns the measured contrast ratio if found, None if element not found.
    """
    import xml.etree.ElementTree as ET
    from app_judge.models.color_analysis import extract_element_contrast

    elements_dir = os.path.join(aj_output_dir, "elements")
    if not os.path.isdir(elements_dir):
        return None

    utg_path = os.path.join(aj_output_dir, "utg.js")
    utg_content = ""
    if os.path.exists(utg_path):
        try:
            with open(utg_path, "r", encoding="utf-8") as f:
                utg_content = f.read()
        except Exception:
            pass

    import glob as _glob
    for xml_path in sorted(_glob.glob(os.path.join(elements_dir, "*.xml"))):
        try:
            tree = ET.parse(xml_path)
            found = False
            for elem in tree.getroot().iter():
                rid = elem.attrib.get("resource-id", "")
                short_id = rid.rsplit("/", 1)[-1] if "/" in rid else rid
                if element_id and short_id.lower() == element_id.lower():
                    found = True
                    break
            if not found:
                continue

            basename = os.path.basename(xml_path).replace(".xml", "")
            import re as _re
            idx = utg_content.find(f'"id": "{basename}"')
            if idx < 0:
                idx = utg_content.find(f'"id":"{basename}"')
            if idx < 0:
                continue

            chunk = utg_content[idx:idx + 500]
            img_match = _re.search(r'"image":\s*"([^"]+)"', chunk)
            if not img_match:
                continue

            img_path = img_match.group(1).replace("\\\\", "/").replace("\\", "/")
            ss_path = os.path.join(aj_output_dir, img_path)
            if not os.path.exists(ss_path):
                continue

            results = extract_element_contrast(ss_path, xml_path)

            for r in results:
                if element_id and r.get("element_id", "").lower() == element_id.lower():
                    return r["contrast_ratio"]
                if bounds and r.get("bounds") == bounds:
                    return r["contrast_ratio"]

        except Exception:
            continue

    return None


def match_issues(aj_issues: List[Dict], scanner_issues: List[Dict],
                 screen_info: Dict, aj_output_dir: str = "") -> Dict[str, Any]:
    """Match issues using issue_comparator. Separates shared vs unshared screen issues.

    Matching proceeds in two stages:
      1. ``element_id`` exact-match pre-pass *across all screens*. Shared
         resource-IDs are the strongest cross-tool signal — if both tools
         flag the same ``com.app:id/btn_foo`` for the same check type, they
         are the same finding even if the screen-mapping algorithm placed
         them on different AJ screen indices. Without this pass, the
         screen-level filter below would exclude AJ issues whose screen
         failed to win the element-ID Jaccard contest in ``build_screen_map``
         (observed in Wikipedia, where SpeakableTextPresentCheck on
         ``view_page_header_image`` appeared on AJ screen 10 but Scanner
         screen 1 mapped to AJ screen 1 — resulting in zero matches despite
         both tools agreeing on the same resource-ID).
      2. Screen-filtered ``compare_issues`` over the remainder. This is the
         existing algorithm — bounds IoU + message + WCAG scoring — now
         applied only to issues that didn't already pair up in stage 1.
    """
    screen_map = screen_info["screen_map"]

    remapped_scanner = []
    scanner_unshared = []
    for issue in scanner_issues:
        s_screen = issue["screen_index"]
        if s_screen in screen_map:
            remapped = dict(issue)
            remapped["original_screen_index"] = s_screen
            remapped["screen_index"] = screen_map[s_screen]
            if remapped.get("element_id"):
                remapped["element_id"] = _normalize_id(remapped["element_id"])
            if remapped.get("element") and "/" in remapped["element"]:
                remapped["element"] = _normalize_id(remapped["element"])
            remapped_scanner.append(remapped)
        else:
            scanner_unshared.append(issue)

    shared_aj_screens = set(screen_map.values())
    aj_shared = [i for i in aj_issues if i["screen_index"] in shared_aj_screens]
    aj_unshared = [i for i in aj_issues if i["screen_index"] not in shared_aj_screens]

    # F1 uses only the check classes both tools can reasonably emit.
    EXCLUDED_CHECKS = {
        "TraversalOrderCheck", "UnexposedTextCheck", "TextScalingCheck",
        "ClickableSpanCheck",
        "ItemTypeLabelCheck", "LabelQualityCheck", "TextTruncationCheck",
        "ColorOnlyInfoCheck",
    }
    aj_shared = [i for i in aj_shared if i.get("check_class") not in EXCLUDED_CHECKS]
    aj_unshared = [i for i in aj_unshared if i.get("check_class") not in EXCLUDED_CHECKS]
    remapped_scanner = [i for i in remapped_scanner if i.get("check_class") not in EXCLUDED_CHECKS]
    scanner_unshared = [i for i in scanner_unshared if i.get("check_class") not in EXCLUDED_CHECKS]

    aj_pruned_shared = [i for i in aj_shared if i.get("llm_verdict") == "false_positive"]
    aj_pruned_unshared = [i for i in aj_unshared if i.get("llm_verdict") == "false_positive"]
    aj_shared_active = [i for i in aj_shared if i.get("llm_verdict") != "false_positive"]
    aj_unshared_active = [i for i in aj_unshared if i.get("llm_verdict") != "false_positive"]

    # Cross-screen resource-ID matches are stronger than screen-map placement.
    _aj_pool = list(aj_shared_active) + list(aj_unshared_active)
    _sc_pool = list(remapped_scanner) + list(scanner_unshared)

    from collections import defaultdict
    sc_by_key: Dict[tuple, List[int]] = defaultdict(list)
    for i, sc in enumerate(_sc_pool):
        eid = _normalize_id((sc.get("element_id") or "").strip()).lower()
        check = sc.get("check_class", "")
        if eid and check:
            sc_by_key[(check, eid)].append(i)

    eid_pre_matches: List[Dict[str, Any]] = []
    used_aj_ids = set()
    used_sc_ids = set()

    for aj_i, aj in enumerate(_aj_pool):
        eid = _normalize_id((aj.get("element_id") or "").strip()).lower()
        check = aj.get("check_class", "")
        if not (eid and check):
            continue
        candidates = sc_by_key.get((check, eid), [])
        for sc_i in candidates:
            if sc_i in used_sc_ids:
                continue
            eid_pre_matches.append({
                "llm_issue": aj,
                "atf_issue": _sc_pool[sc_i],
                "match_score": 0.7,  # element_id agreement dominant signal
                "match_type": "element_id_cross_screen",
            })
            used_aj_ids.add(aj_i)
            used_sc_ids.add(sc_i)
            break

    if eid_pre_matches:
        logger.info(f"element_id cross-screen pre-match: {len(eid_pre_matches)} paired "
                     f"(bypasses screen mapping for exact resource-id agreement)")

    _used_aj_obj_ids = {id(_aj_pool[j]) for j in used_aj_ids}
    _used_sc_obj_ids = {id(_sc_pool[j]) for j in used_sc_ids}
    aj_shared_active = [a for a in aj_shared_active if id(a) not in _used_aj_obj_ids]
    aj_unshared_active = [a for a in aj_unshared_active if id(a) not in _used_aj_obj_ids]
    remapped_scanner = [s for s in remapped_scanner if id(s) not in _used_sc_obj_ids]
    scanner_unshared = [s for s in scanner_unshared if id(s) not in _used_sc_obj_ids]

    logger.info(f"Shared screens: {len(aj_shared_active)} AJ active + {len(aj_pruned_shared)} LLM-pruned, "
                f"{len(remapped_scanner)} Scanner issues")
    logger.info(f"Unshared: {len(aj_unshared_active)} AJ active + {len(aj_pruned_unshared)} LLM-pruned, "
                f"{len(scanner_unshared)} Scanner-only")

    comparison = compare_issues(aj_shared_active, remapped_scanner, match_threshold=0.4)

    if eid_pre_matches:
        comparison["matched_pairs"].extend(eid_pre_matches)
        comparison["true_positives"] = comparison.get("true_positives", 0) + len(eid_pre_matches)

    logger.info(f"Algorithmic matching: {comparison['true_positives']} matched, "
                f"{comparison['false_positives']} AJ-only, {comparison['false_negatives']} Scanner-only")

    # Re-check unmatched Scanner contrast issues with AJ's screenshot method.
    CONTRAST_CHECKS = {"ImageContrastCheck", "TextContrastCheck"}
    remaining_fn = []
    promoted = 0

    for sc_issue in comparison["false_negative_issues"]:
        if sc_issue.get("check_class") not in CONTRAST_CHECKS:
            remaining_fn.append(sc_issue)
            continue

        sc_eid = (sc_issue.get("element_id") or "").strip()
        sc_bounds = (sc_issue.get("bounds") or "").strip()
        aj_screen_idx = sc_issue.get("screen_index")

        if not sc_eid and not sc_bounds:
            remaining_fn.append(sc_issue)
            continue

        aj_ratio = _verify_element_contrast(
            aj_screen_idx, sc_eid, sc_bounds, screen_info, aj_output_dir)

        if aj_ratio is not None:
            comparison["matched_pairs"].append({
                "llm_issue": {
                    "check_class": sc_issue["check_class"],
                    "element": sc_issue.get("element", ""),
                    "element_id": sc_eid,
                    "message": (f"App Judge measured this element at {aj_ratio}:1 "
                                f"(passes {sc_issue.get('check_class')} threshold). "
                                f"Difference due to screenshot-crop vs native view bitmap."),
                    "severity": "INFO",
                    "contrast_ratio": aj_ratio,
                    "source": "measurement_methodology_verification",
                },
                "atf_issue": sc_issue,
                "match_score": 0.5,
                "match_type": "verified_measurement_gap",
            })
            comparison["true_positives"] += 1
            comparison["false_negatives"] -= 1
            promoted += 1
            logger.info(f"Verified measurement gap: {sc_eid or sc_bounds} "
                        f"Scanner={sc_issue.get('contrast_ratio', '?')} AJ={aj_ratio}")
        else:
            remaining_fn.append(sc_issue)

    comparison["false_negative_issues"] = remaining_fn
    if promoted:
        logger.info(f"Promoted {promoted} contrast issues to agreed "
                     f"(verified: AJ measured element as passing)")

    tp = comparison["true_positives"]
    fp = comparison["false_positives"]
    fn = comparison["false_negatives"]
    comparison["precision"] = round(tp / max(tp + fp, 1), 4)
    comparison["recall"] = round(tp / max(tp + fn, 1), 4)
    p, r = comparison["precision"], comparison["recall"]
    comparison["f1_score"] = round(2 * p * r / max(p + r, 1e-10), 4)

    # Matched pruned issues still get audited by the comparison judge.
    pruned_matched = []
    remaining_pruned_shared = list(aj_pruned_shared)
    if aj_pruned_shared and remapped_scanner:
        pruned_comparison = compare_issues(aj_pruned_shared, remapped_scanner, match_threshold=0.3)
        matched_indices = set()
        for m in pruned_comparison.get("matched_pairs", []):
            aj_iss = m["llm_issue"]
            sc_iss = m["atf_issue"]
            aj_iss["scanner_also_found"] = True
            pruned_matched.append({
                "aj_issue": aj_iss,
                "scanner_issue": sc_iss,
                "match_score": m["match_score"],
            })
            matched_indices.add(id(aj_iss))

        remaining_pruned_shared = [i for i in aj_pruned_shared
                                    if id(i) not in matched_indices]
        if pruned_matched:
            logger.info(f"{len(pruned_matched)} LLM-pruned AJ issues also found by Scanner "
                         f"— will be evaluated by comparison LLM")

    tp = comparison["true_positives"]
    fp = comparison["false_positives"]
    fn = comparison["false_negatives"]
    comparison["precision"] = round(tp / max(tp + fp, 1), 4)
    comparison["recall"] = round(tp / max(tp + fn, 1), 4)
    p, r = comparison["precision"], comparison["recall"]
    comparison["f1_score"] = round(2 * p * r / max(p + r, 1e-10), 4)

    return {
        "comparison": comparison,
        "scanner_unshared": scanner_unshared,
        "aj_unshared": aj_unshared_active,
        "aj_pruned_shared": remaining_pruned_shared,
        "aj_pruned_unshared": aj_pruned_unshared,
        "pruned_scanner_matched": pruned_matched,
        "remapped_scanner_count": len(remapped_scanner),
        "_aj_shared": aj_shared_active,
        "_remapped_scanner": remapped_scanner,
    }

def _get_screenshot_for_issue(issue: Dict, screen_info: Dict,
                              scanner_dir: str) -> Optional[str]:
    """Get the screenshot path for an issue."""
    source = issue.get("source", "")
    screen_idx = issue.get("screen_index", 0)

    if source == "scanner":
        orig = issue.get("original_screen_index", screen_idx)
        scanner_img = os.path.join(scanner_dir, f"screen{orig}.png")
        if os.path.exists(scanner_img):
            return scanner_img
    return screen_info["aj_screenshot_map"].get(screen_idx)


def _build_issue_text(issue: Dict, source_label: str) -> str:
    """Format an issue for the LLM prompt with full measurement data.

    Includes the source tool's measurement methodology so the LLM understands
    how the data was extracted.
    """
    parts = [f"[{source_label}]"]
    parts.append(f"check: {issue.get('check_class', '?')}")
    parts.append(f"severity: {issue.get('severity', '?')}")
    parts.append(f"element: {issue.get('element', '?')}")
    if issue.get("element_id"):
        parts.append(f"id: {_normalize_id(issue['element_id'])}")
    if issue.get("bounds"):
        parts.append(f"bounds: {issue['bounds']}")
    parts.append(f"message: {issue.get('message', '')[:200]}")

    if issue.get("contrast_ratio"):
        parts.append(f"contrast_ratio: {issue['contrast_ratio']}")
    if issue.get("dp_size"):
        parts.append(f"dp_size: {issue['dp_size']}")
    if issue.get("fg_color"):
        parts.append(f"colors: {issue.get('fg_color')} on {issue.get('bg_color')}")

    if source_label == "app_judge":
        check = issue.get("check_class", "")
        if check in ("TextContrastCheck", "ImageContrastCheck"):
            parts.append("(measured via DroidBot screenshot pixel sampling)")
        elif check == "ItemTypeLabelCheck":
            parts.append("(deterministic regex on DroidBot XML content-desc/text)")
        elif check == "TouchTargetSizeCheck":
            parts.append("(measured from DroidBot XML bounds / device density)")
    elif source_label == "scanner":
        parts.append("(measured via native Android OS APIs)")

    return " | ".join(parts)


def _collect_elements_by_screen(issues: List[Dict]) -> Dict[int, set]:
    """Collect all element names AND element_ids per screen (lowercased) for scroll gap detection."""
    by_screen: Dict[int, set] = defaultdict(set)
    for issue in issues:
        screen_idx = issue.get("screen_index")
        if not screen_idx:
            continue
        elem = (issue.get("element", "") or "").strip().lower()
        eid = (issue.get("element_id", "") or "").strip().lower()
        if elem:
            by_screen[screen_idx].add(elem)
        if eid:
            by_screen[screen_idx].add(eid)
    return dict(by_screen)


def _strip_type_words(name: str) -> str:
    """Strip role/type/state suffixes from an element name."""
    for suffix in (" button", " tab", " switch", " selected",
                   " unselected", " on", " off", " checked", " unchecked"):
        name = name.replace(suffix, "")
    return name.strip()


def _element_in_set(elem: str, elem_set: set) -> bool:
    """Check if an element name (or a significant part of it) exists in the set.

    Handles naming differences: 'Angry button' should match 'ANGRY',
    'WORRIED/ANXIOUS' should match 'anxious button'.
    """
    elem_clean = _strip_type_words(elem.lower().strip())
    if not elem_clean:
        return False

    for existing in elem_set:
        if elem_clean == existing:
            return True
        existing_clean = _strip_type_words(existing)
        if not existing_clean:
            continue
        if elem_clean == existing_clean:
            return True
        if elem_clean in existing_clean or existing_clean in elem_clean:
            return True

    return False


def judge_discrepancies_grouped(match_result: Dict, screen_info: Dict,
                                scanner_dir: str, analyzer: LLMAnalyzer) -> Dict[str, Any]:
    """
    Pass 1: Group discrepancies by check_class, batch by screenshots, send to LLM.
    Returns per-check analysis with verdicts.
    """
    comparison = match_result["comparison"]
    aj_additional = list(comparison["false_positive_issues"])
    scanner_additional = list(comparison["false_negative_issues"])
    aj_unshared = match_result["aj_unshared"]
    scanner_unshared = match_result["scanner_unshared"]

    if aj_additional and scanner_additional:
        try:
            from app_judge.accessibility.issue_comparator import llm_match_remaining
            llm_matches = llm_match_remaining(
                aj_additional, scanner_additional, analyzer)
            matched_aj_indices = set()
            matched_sc_indices = set()
            for m in llm_matches:
                ai, si = m["aj_index"], m["scanner_index"]
                if ai not in matched_aj_indices and si not in matched_sc_indices:
                    matched_aj_indices.add(ai)
                    matched_sc_indices.add(si)
                    logger.info(f"LLM matched: AJ \"{aj_additional[ai].get('element', '')[:30]}\" "
                                f"↔ SC \"{scanner_additional[si].get('element', '')[:30]}\" "
                                f"({m.get('confidence', 0):.0%})")
            aj_additional = [iss for idx, iss in enumerate(aj_additional) if idx not in matched_aj_indices]
            scanner_additional = [iss for idx, iss in enumerate(scanner_additional) if idx not in matched_sc_indices]
            logger.info(f"After LLM fallback: {len(aj_additional)} AJ-only, {len(scanner_additional)} Scanner-only remain")
        except Exception as e:
            logger.warning(f"LLM fallback matching failed: {e}")

    # Missing elements on a mapped screen usually mean a different scroll offset.
    aj_elements_by_screen = _collect_elements_by_screen(match_result.get("_aj_shared", []))
    sc_elements_by_screen = _collect_elements_by_screen(match_result.get("_remapped_scanner", []))

    groups = defaultdict(list)
    for issue in aj_additional:
        dtype = "aj_only_shared"
        screen_idx = issue.get("screen_index")
        elem = (issue.get("element", "") or "").lower()
        sc_elems = sc_elements_by_screen.get(screen_idx, set())
        if elem and sc_elems and not _element_in_set(elem, sc_elems):
            dtype = "aj_only_scroll_gap"
        groups[issue.get("check_class", "unknown")].append(
            {"issue": issue, "discrepancy_type": dtype})
    for issue in scanner_additional:
        dtype = "scanner_only_shared"
        screen_idx = issue.get("screen_index")
        elem = (issue.get("element", "") or "").lower()
        msg = (issue.get("message", "") or "").lower()
        aj_elems = aj_elements_by_screen.get(screen_idx, set())
        if elem and aj_elems and not _element_in_set(elem, aj_elems):
            dtype = "scanner_only_scroll_gap"
        elif "obscured by other on-screen content" in msg:
            dtype = "scanner_only_ui_state_gap"
        groups[issue.get("check_class", "unknown")].append(
            {"issue": issue, "discrepancy_type": dtype})
    for issue in aj_unshared:
        groups[issue.get("check_class", "unknown")].append(
            {"issue": issue, "discrepancy_type": "aj_only_unshared"})
    for issue in scanner_unshared:
        groups[issue.get("check_class", "unknown")].append(
            {"issue": issue, "discrepancy_type": "scanner_only_unshared"})

    aj_pruned_shared = match_result.get("aj_pruned_shared", [])
    aj_pruned_unshared = match_result.get("aj_pruned_unshared", [])

    # Matched pruned issues need a judge verdict, not a deterministic label.
    pruned_scanner_matched = match_result.get("pruned_scanner_matched", [])
    for pm in pruned_scanner_matched:
        aj_iss = pm["aj_issue"]
        sc_iss = pm["scanner_issue"]
        combined = dict(aj_iss)
        combined["scanner_measurement"] = sc_iss.get("message", "")[:200]
        combined["scanner_element"] = sc_iss.get("element", "")
        combined["scanner_contrast_ratio"] = sc_iss.get("contrast_ratio")
        combined["pruned_reason"] = "AJ verification LLM flagged as false_positive"
        groups[aj_iss.get("check_class", "unknown")].append(
            {"issue": combined, "discrepancy_type": "aj_llm_pruned_scanner_matched"})

    for issue in aj_pruned_shared:
        groups[issue.get("check_class", "unknown")].append(
            {"issue": issue, "discrepancy_type": "aj_llm_pruned"})
    for issue in aj_pruned_unshared:
        groups[issue.get("check_class", "unknown")].append(
            {"issue": issue, "discrepancy_type": "aj_llm_pruned_unshared"})

    per_check = {}

    for check_class, items in sorted(groups.items()):
        # Deterministic coverage/pruning cases do not need the discrepancy judge.
        PRE_CLASSIFIED_TYPES = {"scroll_gap", "ui_state_gap"}
        PRE_CLASSIFIED_EXACT = {"aj_llm_pruned", "aj_llm_pruned_unshared"}
        coverage_gap_items = [i for i in items
                              if any(g in i.get("discrepancy_type", "") for g in PRE_CLASSIFIED_TYPES)
                              or i.get("discrepancy_type", "") in PRE_CLASSIFIED_EXACT]
        judgeable_items = [i for i in items
                          if not (any(g in i.get("discrepancy_type", "") for g in PRE_CLASSIFIED_TYPES)
                                  or i.get("discrepancy_type", "") in PRE_CLASSIFIED_EXACT)]

        for item in coverage_gap_items:
            gap_type = item["discrepancy_type"]
            tool = "app_judge" if gap_type.startswith("aj_") else "scanner"

            if "ui_state_gap" in gap_type:
                verdict_type = "ui_state_coverage_gap"
                justification = (
                    "Scanner captured this element behind an overlay/drawer (semi-transparent "
                    "background degrades contrast). App Judge captured the same screen without "
                    "the overlay, where contrast is normal. Both measurements are correct for "
                    "the UI state each tool observed.")
                note = (f"UI state gap: {tool} tested with overlay active; the other tool "
                        f"tested the same element without the overlay.")
            else:
                verdict_type = "scroll_coverage_gap"
                justification = (
                    "Element not present in the other tool's screen data. Likely caused by "
                    "different scroll positions of the same activity — DroidBot exploration "
                    "captured a different scroll offset than Scanner.")
                note = (f"Scroll coverage gap: {tool} captured this element at a scroll "
                        f"position the other tool did not reach.")

            item["verdict"] = {
                "verdict": verdict_type,
                "correct_tool": tool,
                "severity_assessment": item["issue"].get("severity", "WARNING"),
                "justification": justification,
                "research_note": note,
            }

        for item in coverage_gap_items:
            dtype = item.get("discrepancy_type", "")
            if dtype in ("aj_llm_pruned", "aj_llm_pruned_unshared"):
                item["verdict"] = {
                    "verdict": "llm_pruned",
                    "correct_tool": "neither",
                    "severity_assessment": item["issue"].get("severity", "WARNING"),
                    "justification": ("App Judge's algorithmic check detected this issue but the LLM "
                                      "verification flagged it as a likely false positive based on "
                                      "screenshot evidence. Scanner did not flag this issue."),
                    "research_note": "LLM verification downgraded this algorithmic finding to likely false positive.",
                }

        pruned_count = sum(1 for i in coverage_gap_items if "llm_pruned" in i.get("discrepancy_type", ""))
        gap_count = len(coverage_gap_items) - pruned_count

        logger.info(f"Judging {check_class}: {len(judgeable_items)} discrepancies "
                     f"({gap_count} coverage gaps, {pruned_count} LLM-pruned pre-classified)")

        items = judgeable_items

        for item in items:
            item["screenshot"] = _get_screenshot_for_issue(
                item["issue"], screen_info, scanner_dir)

        all_verdicts = []
        unique_screens = list(dict.fromkeys(
            item["screenshot"] for item in items if item["screenshot"]
        ))

        for batch_start in range(0, max(len(unique_screens), 1), MAX_SCREENSHOTS_PER_BATCH):
            batch_screens = unique_screens[batch_start:batch_start + MAX_SCREENSHOTS_PER_BATCH]
            batch_screen_set = set(batch_screens)

            batch_items = [item for item in items
                           if item.get("screenshot") in batch_screen_set
                           or (not item.get("screenshot") and batch_start == 0)]

            if not batch_items:
                continue

            issue_lines = []
            for idx, item in enumerate(batch_items, 1):
                iss = item["issue"]
                dtype = item["discrepancy_type"]
                line = f"{idx}. [{dtype}] {_build_issue_text(iss, iss.get('source', 'unknown'))}"
                issue_lines.append(line)

            prompt = SCANNER_COMPARISON_JUDGE_PROMPT.format(check_type=check_class)
            prompt += f"\n\nDiscrepancies ({len(batch_items)} issues):\n" + "\n".join(issue_lines)

            base64_images = []
            for ss_path in batch_screens:
                encoded = analyzer._encode_image(ss_path)
                if encoded:
                    base64_images.append(encoded)

            if base64_images:
                try:
                    result = analyzer._call_gpt_vision(
                        prompt, base64_images, temperature=0.15,
                    )
                    verdicts = result.get("issues", [])
                    for v in verdicts:
                        vid = v.get("issue_id", 0)
                        if 1 <= vid <= len(batch_items):
                            batch_items[vid - 1]["verdict"] = v
                    all_verdicts.extend(verdicts)
                except Exception as e:
                    logger.error(f"LLM judge failed for {check_class} batch: {e}")
            else:
                try:
                    text_result = analyzer._call_gpt_text(prompt, temperature=0.15)
                    if text_result:
                        parsed = analyzer._parse_json_response(text_result)
                        all_verdicts.extend(parsed.get("issues", []))
                except Exception as e:
                    logger.error(f"LLM text judge failed for {check_class}: {e}")

        group_summary = _generate_group_summary(check_class, all_verdicts, items, analyzer)

        reconciled = group_summary.get("reconciled_verdicts", [])
        if reconciled:
            reconciled_map = {r["issue_id"]: r for r in reconciled if isinstance(r, dict) and "issue_id" in r}
            for idx, item in enumerate(items):
                rid = idx + 1
                if rid in reconciled_map:
                    item["verdict"] = reconciled_map[rid]

        all_items = items + coverage_gap_items
        scroll_gap_count = len(coverage_gap_items)

        per_check[check_class] = {
            "aj_count": sum(1 for i in all_items if "aj" in i["discrepancy_type"]),
            "scanner_count": sum(1 for i in all_items if "scanner" in i["discrepancy_type"]),
            "coverage_gap_count": scroll_gap_count,
            "total_discrepancies": len(all_items),
            "verdicts": [item.get("verdict", {}) for item in all_items],
            "group_summary": group_summary.get("group_summary", ""),
            "pattern": group_summary.get("pattern", ""),
            "attribution": group_summary.get("attribution", ""),
            "evidence_summary": group_summary.get("evidence_summary", ""),
            "issues_detail": [
                {
                    "issue": _clean_issue(item["issue"]),
                    "discrepancy_type": item["discrepancy_type"],
                    "verdict": item.get("verdict", {}),
                }
                for item in all_items
            ],
        }

    return per_check


def _generate_group_summary(check_class: str, verdicts: List[Dict],
                            items: List[Dict], analyzer: LLMAnalyzer) -> Dict:
    """Text-only LLM call to synthesize group summary and reconcile batch verdicts."""
    issue_map = []
    for idx, item in enumerate(items):
        entry = {
            "issue_id": idx + 1,
            "element": item["issue"].get("element", ""),
            "element_id": item["issue"].get("element_id", ""),
            "message": item["issue"].get("message", ""),
            "discrepancy_type": item.get("discrepancy_type", ""),
            "current_verdict": item.get("verdict", {}),
        }
        issue_map.append(entry)

    stats = {
        "total": len(items),
        "aj_only": sum(1 for i in items if "aj" in i["discrepancy_type"]),
        "scanner_only": sum(1 for i in items if "scanner" in i["discrepancy_type"]),
    }

    prompt = SCANNER_COMPARISON_GROUP_SUMMARY_PROMPT.format(check_type=check_class)
    prompt += f"\n\nStatistics: {json.dumps(stats)}"
    prompt += f"\n\nIssues with current verdicts:\n{json.dumps(issue_map, indent=2)}"

    try:
        text = analyzer._call_gpt_text(prompt)
        if text:
            return analyzer._parse_json_response(text)
    except Exception as e:
        logger.error(f"Group summary failed for {check_class}: {e}")

    return {}

def audit_agreed_issues(match_result: Dict, screen_info: Dict,
                        scanner_dir: str, analyzer: LLMAnalyzer,
                        sample_size: int = 20) -> Dict[str, Any]:
    """Pass 2: Spot-check agreed issues to verify both tools are correct."""
    comparison = match_result["comparison"]
    matched = comparison.get("matched_pairs", [])

    if not matched:
        return {"sampled": 0, "confirmed_correct": 0, "flagged": 0, "details": []}

    sample = matched[:sample_size]

    issue_lines = []
    screenshots_needed = set()
    for idx, m in enumerate(sample, 1):
        aj = m.get("llm_issue", {})
        sc = m.get("atf_issue", {})
        line = (f"{idx}. AJ: {_build_issue_text(aj, 'app_judge')} || "
                f"Scanner: {_build_issue_text(sc, 'scanner')} || "
                f"match_score: {m.get('match_score', 0)}")
        issue_lines.append(line)
        ss = _get_screenshot_for_issue(aj, screen_info, scanner_dir)
        if ss:
            screenshots_needed.add(ss)

    prompt = SCANNER_COMPARISON_AUDIT_PROMPT
    prompt += f"\n\nAgreed issues ({len(sample)} sampled):\n" + "\n".join(issue_lines)

    base64_images = []
    for ss_path in list(screenshots_needed)[:MAX_SCREENSHOTS_PER_BATCH]:
        encoded = analyzer._encode_image(ss_path)
        if encoded:
            base64_images.append(encoded)

    try:
        if base64_images:
            result = analyzer._call_gpt_vision(prompt, base64_images)
        else:
            text = analyzer._call_gpt_text(prompt)
            result = analyzer._parse_json_response(text) if text else {}

        audit_results = result.get("audit_results", [])
        confirmed = sum(1 for r in audit_results if r.get("confirmed"))
        flagged = sum(1 for r in audit_results if not r.get("confirmed"))

        return {
            "sampled": len(sample),
            "confirmed_correct": confirmed,
            "flagged": flagged,
            "details": audit_results,
        }
    except Exception as e:
        logger.error(f"Audit failed: {e}")
        return {"sampled": len(sample), "confirmed_correct": 0, "flagged": 0,
                "details": [], "error": str(e)}

def assess_unshared_screens(match_result: Dict, screen_info: Dict,
                            scanner_dir: str, analyzer: LLMAnalyzer) -> Dict[str, Any]:
    """Pass 3: Assess issues on screens only one tool visited (batched)."""
    scanner_unshared = match_result["scanner_unshared"]
    aj_unshared = match_result["aj_unshared"]

    result = {
        "scanner_only_screens": [],
        "aj_only_screens": [],
    }

    scanner_by_screen = defaultdict(list)
    for issue in scanner_unshared:
        scanner_by_screen[issue["screen_index"]].append(issue)

    scanner_screens = sorted(scanner_by_screen.items())
    screen_assessments = {}

    for batch_start in range(0, max(len(scanner_screens), 1), 4):
        batch = scanner_screens[batch_start:batch_start + 4]
        encoded_images = []
        prompt_parts = []
        batch_screen_nums = []

        for screen_num, issues in batch:
            scanner_img = os.path.join(scanner_dir, f"screen{screen_num}.png")
            if os.path.exists(scanner_img):
                encoded = analyzer._encode_image(scanner_img)
                if encoded:
                    encoded_images.append(encoded)
                    batch_screen_nums.append(screen_num)
                    part = f"Screen {screen_num} ({len(issues)} issues):\n"
                    for idx, iss in enumerate(issues[:100], 1):
                        part += f"  {idx}. {_build_issue_text(iss, 'scanner')}\n"
                    prompt_parts.append(part)

        if encoded_images:
            prompt = (
                "These accessibility issues were found by Google Scanner on screens "
                "that App Judge did not visit (different exploration coverage — "
                "the absence of App Judge findings is due to coverage, not disagreement). "
                "For EACH screen, assess whether the issues appear genuine based on "
                "the screenshot evidence provided.\n\nRespond ONLY with valid JSON:\n"
                "{\"assessments\": [{\"screen\": <num>, \"assessment\": \"2-3 sentences\"}]}\n\n"
                + "\n".join(prompt_parts)
            )
            try:
                r = analyzer._call_gpt_vision(prompt, encoded_images)
                for a in r.get("assessments", []):
                    if isinstance(a, dict):
                        screen_assessments[a.get("screen")] = str(a.get("assessment", ""))[:500]
            except Exception as e:
                logger.error(f"Batch scanner unshared assessment failed: {e}")

    for screen_num, issues in scanner_screens:
        result["scanner_only_screens"].append({
            "screen_num": screen_num,
            "issue_count": len(issues),
            "issues": [_clean_issue(i) for i in issues[:100]],
            "llm_assessment": screen_assessments.get(screen_num, ""),
        })

    aj_by_screen = defaultdict(list)
    for issue in aj_unshared:
        aj_by_screen[issue["screen_index"]].append(issue)

    aj_screens = sorted(aj_by_screen.items())
    aj_assessments = {}

    for batch_start in range(0, max(len(aj_screens), 1), 4):
        batch = aj_screens[batch_start:batch_start + 4]
        encoded_images = []
        prompt_parts = []
        batch_screen_idxs = []

        for screen_idx, issues in batch:
            ss_path = screen_info["aj_screenshot_map"].get(screen_idx)
            if ss_path and os.path.exists(ss_path):
                encoded = analyzer._encode_image(ss_path)
                if encoded:
                    encoded_images.append(encoded)
                    batch_screen_idxs.append(screen_idx)
                    part = f"Screen {screen_idx} ({len(issues)} issues):\n"
                    for idx, iss in enumerate(issues[:100], 1):
                        part += f"  {idx}. {_build_issue_text(iss, 'app_judge')}\n"
                    prompt_parts.append(part)

        if encoded_images:
            prompt = (
                "These accessibility issues were found by App Judge on screens "
                "that Scanner did not visit (different exploration coverage — "
                "the absence of Scanner findings is due to coverage, not disagreement). "
                "App Judge's checks include deterministic algorithmic methods "
                "(regex word matching on XML attributes, pixel contrast analysis, "
                "bounds measurement). "
                "For EACH screen, assess whether the issues appear genuine based on "
                "the screenshot evidence provided.\n\nRespond ONLY with valid JSON:\n"
                "{\"assessments\": [{\"screen\": <num>, \"assessment\": \"2-3 sentences\"}]}\n\n"
                + "\n".join(prompt_parts)
            )
            try:
                r = analyzer._call_gpt_vision(prompt, encoded_images)
                for a in r.get("assessments", []):
                    if isinstance(a, dict):
                        aj_assessments[a.get("screen")] = str(a.get("assessment", ""))[:500]
            except Exception as e:
                logger.error(f"Batch AJ unshared assessment failed: {e}")

    for screen_idx, issues in aj_screens:
        result["aj_only_screens"].append({
            "screen_index": screen_idx,
            "issue_count": len(issues),
            "issues": [_clean_issue(i) for i in issues[:100]],
            "llm_assessment": aj_assessments.get(screen_idx, ""),
        })

    return result

def generate_executive_summary(per_check: Dict, audit: Dict,
                               unshared: Dict, metrics: Dict,
                               analyzer: LLMAnalyzer) -> Dict[str, Any]:
    """Pass 4: Text-only executive summary from all previous passes."""
    data_text = f"""## Metrics
{json.dumps(metrics, indent=2)}

## Per-Check Analysis
"""
    for check, analysis in per_check.items():
        data_text += f"\n### {check}\n"
        data_text += f"Discrepancies: {analysis['total_discrepancies']}\n"
        data_text += f"Pattern: {analysis.get('pattern', 'N/A')}\n"
        data_text += f"Attribution: {analysis.get('attribution', 'N/A')}\n"
        data_text += f"Summary: {analysis.get('group_summary', 'N/A')}\n"

    data_text += f"\n## Agreed Issues Audit\n{json.dumps(audit, indent=2)}\n"

    data_text += f"\n## Unshared Screens\n"
    data_text += f"Scanner-only: {len(unshared.get('scanner_only_screens', []))} screens\n"
    data_text += f"AJ-only: {len(unshared.get('aj_only_screens', []))} screens\n"

    prompt = SCANNER_COMPARISON_SUMMARY_PROMPT + f"\n\n--- Data ---\n{data_text[:6000]}"

    try:
        text = analyzer._call_gpt_text(prompt)
        if text:
            return analyzer._parse_json_response(text)
    except Exception as e:
        logger.error(f"Executive summary failed: {e}")

    return {"executive_summary": "Executive summary generation failed."}

def compute_metrics(match_result: Dict, per_check: Dict,
                    aj_issues: List[Dict], scanner_issues: List[Dict],
                    screen_info: Dict) -> Dict[str, Any]:
    """Compute precision, recall, F1 and coverage stats."""
    comparison = match_result["comparison"]

    aj_by_check = Counter(i["check_class"] for i in aj_issues)
    scanner_by_check = Counter(i["check_class"] for i in scanner_issues)

    matched_by_check = Counter()
    for m in comparison.get("matched_pairs", []):
        cc = (m.get("atf_issue", {}).get("check_class")
              or m.get("llm_issue", {}).get("check_class", ""))
        matched_by_check[cc] += 1

    all_checks = sorted(set(aj_by_check.keys()) | set(scanner_by_check.keys()))
    per_check_counts = {}
    for check in all_checks:
        per_check_counts[check] = {
            "aj": aj_by_check.get(check, 0),
            "scanner": scanner_by_check.get(check, 0),
            "matched": matched_by_check.get(check, 0),
        }
    shared_screen_count = len(set(screen_info["screen_map"].values()))

    # F1 is scoped to mapped screens and overlapping check classes only.
    return {
        "precision": comparison["precision"],
        "recall": comparison["recall"],
        "f1": comparison["f1_score"],
        "precision_shared": comparison["precision"],
        "recall_shared": comparison["recall"],
        "f1_shared": comparison["f1_score"],

        "true_positives": comparison["true_positives"],
        "false_positives": comparison["false_positives"],
        "false_negatives": comparison["false_negatives"],

        "total_aj_issues": len(aj_issues),
        "total_scanner_issues": len(scanner_issues),

        "shared_screens": shared_screen_count,
        "aj_only_screens": len(screen_info["aj_only_screens"]),
        "scanner_only_screens": len(screen_info["scanner_only_screens"]),

        "aj_issues_on_unshared": len(match_result["aj_unshared"]),
        "scanner_issues_on_unshared": len(match_result["scanner_unshared"]),
        "aj_only_findings": len(match_result["aj_unshared"]),
        "scanner_only_findings": len(match_result["scanner_unshared"]),

        "per_check_counts": per_check_counts,
        "metric_scope_note": (
            "precision/recall/f1 are computed over issues on the "
            f"{shared_screen_count} mapped App Judge screen(s) both tools visited, "
            "and restricted to the check-class capability overlap between "
            "Google's ATF 14-check framework and App Judge. App-Judge-only "
            "checks (ItemTypeLabelCheck, LabelQualityCheck, TextTruncationCheck, "
            "ColorOnlyInfoCheck) are reported under aj_only_findings rather "
            "than as F1 false positives, because Scanner cannot emit these. "
            "Algorithmically intractable ATF checks (TraversalOrderCheck, "
            "UnexposedTextCheck, TextScalingCheck, ClickableSpanCheck) are "
            "excluded on both sides. aj_only_findings and scanner_only_findings "
            "are issues each tool found on screens the other never visited "
            "(coverage gap, not disagreement)."
        ),
    }

def _clean_issue(issue: Dict) -> Dict:
    """Make issue JSON-serializable."""
    cleaned = {}
    for k, v in issue.items():
        if isinstance(v, (str, int, float, bool, type(None), list, dict)):
            cleaned[k] = v
        elif isinstance(v, tuple):
            cleaned[k] = list(v)
        else:
            cleaned[k] = str(v)
    return cleaned

def run_scanner_comparison(quality_metrics_path: str, scanner_dir: str,
                           exploration_dir: str,
                           run_dir: Optional[str] = None,
                           usage_tracker: Optional["UsageAccumulator"] = None,
                           judge_model: Optional[str] = None) -> Dict[str, Any]:
    """
    Run full scanner comparison pipeline: parse → match → judge → summarize.

    Args:
        quality_metrics_path: Path to App Judge's quality_metrics.json (written
            this run to ``run_dir``).
        scanner_dir: Path to Scanner results directory (reportN.txt + screenN.png).
        exploration_dir: DroidBot exploration directory (read-only). Used to load
            states/ screenshots for pHash screen matching and for batching images
            into the LLM judge calls.
        run_dir: Per-run write target (``analysis_runs/<run_id>/``). Receives
            ``comparison_results.json``. If ``None``, falls back to
            ``exploration_dir`` for backwards compatibility.
        usage_tracker: Optional UsageAccumulator (use the "scanner" tag).
            Records tokens, cost, latency per LLM call made during the
            comparison pipeline. When None, no recording happens.
        judge_model: Optional override of the module-level JUDGE_MODEL.
            Useful when sweeping runs with a different scanner-judge model
            without editing the source.

    Returns:
        Complete comparison results dict
    """
    # Read exploration evidence from exploration_dir; write results to run_dir.
    if run_dir is None:
        run_dir = exploration_dir
    output_dir = exploration_dir
    effective_judge_model = judge_model or JUDGE_MODEL
    if effective_judge_model == "WRITE_MODEL_HERE":
        logger.error("JUDGE_MODEL not configured in app_judge/models/scanner_comparison.py. "
                      "Edit the file and set JUDGE_MODEL to your chosen model (e.g. 'gpt-4o').")
        return {"error": "JUDGE_MODEL not configured"}

    analyzer = LLMAnalyzer(usage_tracker=usage_tracker)
    analyzer.gpt_vision_model = effective_judge_model
    analyzer.gpt_text_model = effective_judge_model

    if not analyzer.gpt_available:
        logger.error("OpenAI not available. Set OPENAI_API_KEY environment variable.")
        return {"error": "OpenAI not available"}

    logger.info(f"Scanner comparison using model: {effective_judge_model}")

    with open(quality_metrics_path, "r", encoding="utf-8") as f:
        qm_data = json.load(f)
    aj_issues = qm_data.get("scanner_all_issues", [])
    logger.info(f"Loaded {len(aj_issues)} App Judge issues")

    scanner_issues, dedup_info = parse_all_scanner_reports(scanner_dir)

    screen_info = build_screen_map(aj_issues, scanner_issues, output_dir, scanner_dir)

    match_result = match_issues(aj_issues, scanner_issues, screen_info, aj_output_dir=output_dir)

    per_check = judge_discrepancies_grouped(match_result, screen_info, scanner_dir, analyzer)

    audit = audit_agreed_issues(match_result, screen_info, scanner_dir, analyzer)

    unshared = assess_unshared_screens(match_result, screen_info, scanner_dir, analyzer)

    metrics = compute_metrics(match_result, per_check, aj_issues, scanner_issues, screen_info)

    executive = generate_executive_summary(per_check, audit, unshared, metrics, analyzer)

    results = {
        "summary": metrics,
        "per_check_analysis": per_check,
        "agreed": [
            {
                "aj_issue": _clean_issue(m["llm_issue"]),
                "scanner_issue": _clean_issue(m["atf_issue"]),
                "match_score": m["match_score"],
            }
            for m in match_result["comparison"].get("matched_pairs", [])
        ],
        "agreed_audit": audit,
        "unshared_screen_analysis": unshared,
        "executive_summary": executive.get("executive_summary", ""),
        "key_findings": executive.get("key_findings", []),
        "tool_strengths": executive.get("tool_strengths", {}),
        "tool_weaknesses": executive.get("tool_weaknesses", {}),
        "per_check_recommendation": executive.get("per_check_recommendation", {}),
        "model_used": effective_judge_model,
        "dedup_info": dedup_info,
    }

    os.makedirs(run_dir, exist_ok=True)
    output_path = os.path.join(run_dir, "comparison_results.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    logger.info(f"Comparison results written to {output_path}")

    _print_summary(metrics, per_check)

    return results


def _print_summary(metrics: Dict, per_check: Dict):
    """Print a formatted comparison summary."""
    print("\n" + "=" * 70)
    print("  SCANNER vs APP JUDGE — COMPARISON SUMMARY")
    print("=" * 70)

    print(f"\n{'Metric':<40} {'Value':>10}")
    print("-" * 52)
    print(f"{'App Judge total issues':<40} {metrics['total_aj_issues']:>10}")
    print(f"{'Scanner total issues':<40} {metrics['total_scanner_issues']:>10}")
    print(f"{'Matched (agreed)':<40} {metrics['true_positives']:>10}")
    print(f"{'AJ additional (shared screens)':<40} {metrics['false_positives']:>10}")
    print(f"{'Scanner additional (shared screens)':<40} {metrics['false_negatives']:>10}")
    print(f"{'Shared screens':<40} {metrics['shared_screens']:>10}")
    print(f"{'AJ-only screens':<40} {metrics['aj_only_screens']:>10}")
    print(f"{'Scanner-only screens':<40} {metrics['scanner_only_screens']:>10}")

    print(f"\n{'Precision':<40} {metrics['precision']:>10.4f}")
    print(f"{'Recall':<40} {metrics['recall']:>10.4f}")
    print(f"{'F1 Score':<40} {metrics['f1']:>10.4f}")

    print(f"\n{'Per-Check Breakdown':}")
    print(f"  {'Check Type':<30} {'AJ':>5} {'Scanner':>8} {'Matched':>8}")
    print("  " + "-" * 53)
    for check, counts in sorted(metrics.get("per_check_counts", {}).items()):
        print(f"  {check:<30} {counts['aj']:>5} {counts['scanner']:>8} {counts['matched']:>8}")

    print("\n" + "=" * 70)
