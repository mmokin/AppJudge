#!/usr/bin/env python3
"""
App Judge - Issue Comparator

Compares App Judge accessibility findings vs Scanner findings.
Uses hybrid matching: algorithmic first, then LLM fallback for unmatched issues.
"""

import logging
import re
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)

# Words to strip from element names before comparison (role/type words)
_STRIP_WORDS = {"button", "switch", "tab", "image", "icon", "checkbox",
                "radio", "toggle", "selected", "unselected", "on", "off"}


def _normalize_element(name: str) -> str:
    """Normalize element name for comparison.

    Strips type/state words, resource-id prefixes, underscores, and lowercases.
    'Anxious button' → 'anxious'
    'frag_home_txt_track_symptoms' → 'track symptoms'
    'WORRIED/ANXIOUS' → 'worried anxious'
    """
    if not name:
        return ""
    # Strip resource-id prefixes (e.g., frag_home_txt_ → just meaningful part)
    name = re.sub(r'^[a-z_]+?((?:txt|img|btn|layout|tab|bg)_)', '', name)
    # Replace underscores and slashes with spaces
    name = name.replace("_", " ").replace("/", " ")

    name = name.lower().strip()
    words = [w for w in name.split() if w not in _STRIP_WORDS]
    return " ".join(words)


def compare_issues(llm_issues: List[Dict],
                   atf_issues: List[Dict],
                   match_threshold: float = 0.4) -> Dict[str, Any]:
    """
    Compare App Judge issues against Scanner issues.

    Uses check_class gate + element/bounds/message similarity scoring.
    """
    matches = []
    unmatched_llm = list(range(len(llm_issues)))
    unmatched_atf = list(range(len(atf_issues)))

    # Match issues by type + element similarity
    for i, llm in enumerate(llm_issues):
        best_match = None
        best_score = 0.0

        for j in unmatched_atf:
            atf = atf_issues[j]
            score = _match_score(llm, atf)
            if score > best_score and score >= match_threshold:
                best_score = score
                best_match = j

        if best_match is not None:
            matches.append((i, best_match, best_score))
            unmatched_llm.remove(i)
            unmatched_atf.remove(best_match)

    tp = len(matches)
    fp = len(unmatched_llm)
    fn = len(unmatched_atf)

    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    f1 = 2 * precision * recall / max(precision + recall, 1e-10)

    category_metrics = _per_category_metrics(
        llm_issues, atf_issues, matches, unmatched_llm, unmatched_atf
    )

    return {
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1_score": round(f1, 4),
        "total_llm_issues": len(llm_issues),
        "total_atf_issues": len(atf_issues),
        "matched_pairs": [
            {
                "llm_issue": llm_issues[m[0]],
                "atf_issue": atf_issues[m[1]],
                "match_score": round(m[2], 3)
            }
            for m in matches
        ],
        "false_positive_issues": [llm_issues[i] for i in unmatched_llm],
        "false_negative_issues": [atf_issues[i] for i in unmatched_atf],
        "per_category": category_metrics
    }


def _match_score(llm_issue: Dict, atf_issue: Dict) -> float:
    """
    Calculate match score between an App Judge issue and a Scanner issue.

    Gate: check_class must match exactly.
    Score components:
    - Element name similarity after normalization (0.35 weight)
    - Bounds IoU proximity (0.35 weight)
    - Message content similarity (0.15 weight)
    - WCAG criterion match (0.15 weight)
    """
    # Gate: check_class must match exactly
    llm_type = (llm_issue.get("type", "") or llm_issue.get("check_class", "")).lower()
    atf_type = (atf_issue.get("check_class", "") or atf_issue.get("type", "")).lower()
    if not llm_type or not atf_type or llm_type != atf_type:
        return 0.0

    score = 0.0

    # 1. Element matching (0.55 weight when element_id exact-match, else up to 0.35 by name)
    # element_id is a resource-id both tools read from the Android XML - the
    # strongest cross-tool signal. Weight it above the 0.4 match threshold so
    # a pair is accepted even when Scanner's bounds are empty (known to happen
    # recall collapses on that check).
    llm_eid = (llm_issue.get("element_id", "") or "").strip().lower()
    atf_eid = (atf_issue.get("element_id", "") or "").strip().lower()
    if llm_eid and atf_eid and llm_eid == atf_eid:
        score += 0.55  # element_id match is definitive; passes threshold alone
    else:
        # Fall back to element name matching
        llm_elem = _normalize_element(
            llm_issue.get("element", "") or llm_issue.get("element_description", ""))
        atf_elem = _normalize_element(
            atf_issue.get("element", "") or atf_issue.get("element_description", ""))

        if llm_elem and atf_elem:
            if llm_elem == atf_elem:
                score += 0.35
            elif llm_elem in atf_elem or atf_elem in llm_elem:
                score += 0.25
            elif _elements_similar(llm_elem, atf_elem):
                score += 0.15
        # Also check: does one issue's element_id match the other's element name?
        if score < 0.2:
            llm_elem_raw = (llm_issue.get("element", "") or "").lower()
            atf_elem_raw = (atf_issue.get("element", "") or "").lower()
            if llm_eid and llm_eid in atf_elem_raw:
                score = max(score, 0.25)
            elif atf_eid and atf_eid in llm_elem_raw:
                score = max(score, 0.25)

    # 2. Bounds proximity (0.35 weight)
    llm_bounds = llm_issue.get("bounds", "")
    atf_bounds = atf_issue.get("bounds", "")
    if llm_bounds and atf_bounds:
        bounds_sim = _bounds_overlap(llm_bounds, atf_bounds)
        score += 0.35 * bounds_sim

    # 3. Message similarity (0.15 weight) - compare measurements/values in messages
    llm_msg = llm_issue.get("message", "").lower()
    atf_msg = atf_issue.get("message", "").lower()
    if llm_msg and atf_msg:
        msg_sim = _message_similarity(llm_msg, atf_msg)
        score += 0.15 * msg_sim

    # 4. WCAG criterion (0.15 weight)
    llm_wcag = llm_issue.get("wcag_criterion", "").strip()
    atf_wcag = atf_issue.get("wcag_criterion", "").strip()
    if llm_wcag and atf_wcag and llm_wcag == atf_wcag:
        score += 0.15

    return score


def _elements_similar(elem1: str, elem2: str) -> bool:
    """Check if two normalized element descriptions likely refer to the same element."""
    words1 = set(elem1.split())
    words2 = set(elem2.split())
    if not words1 or not words2:
        return False
    overlap = words1 & words2
    union = words1 | words2
    return len(overlap) / len(union) >= 0.35


def _message_similarity(msg1: str, msg2: str) -> float:
    """Compare messages by extracting key measurements and checking overlap.

    Extracts numbers (contrast ratios, dp sizes) and key phrases.
    """
    nums1 = set(re.findall(r'\d+\.?\d*', msg1))
    nums2 = set(re.findall(r'\d+\.?\d*', msg2))

    if nums1 and nums2:
        overlap = nums1 & nums2
        union = nums1 | nums2
        if union:
            return len(overlap) / len(union)

    # Fallback: word overlap
    words1 = set(msg1.split()[:20])  # First 20 words
    words2 = set(msg2.split()[:20])
    if words1 and words2:
        overlap = words1 & words2
        union = words1 | words2
        return len(overlap) / len(union)

    return 0.0


def _bounds_overlap(bounds1: str, bounds2: str) -> float:
    """Calculate IoU (intersection over union) between two bounds strings."""
    def parse_bounds(b: str):
        try:
            parts = b.replace("][", ",").strip("[]").split(",")
            if len(parts) == 4:
                return [int(p) for p in parts]
        except (ValueError, IndexError):
            pass
        return None

    b1 = parse_bounds(bounds1)
    b2 = parse_bounds(bounds2)
    if not b1 or not b2:
        return 0.0

    ix1 = max(b1[0], b2[0])
    iy1 = max(b1[1], b2[1])
    ix2 = min(b1[2], b2[2])
    iy2 = min(b1[3], b2[3])

    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0

    intersection = (ix2 - ix1) * (iy2 - iy1)
    area1 = (b1[2] - b1[0]) * (b1[3] - b1[1])
    area2 = (b2[2] - b2[0]) * (b2[3] - b2[1])
    union = area1 + area2 - intersection

    if union <= 0:
        return 0.0
    return intersection / union


def llm_match_remaining(unmatched_aj: List[Dict], unmatched_scanner: List[Dict],
                        analyzer, model: str = "gpt") -> List[Dict]:
    """
    LLM fallback: match remaining unmatched issues that algorithmic matching missed.

    Groups unmatched issues by check_class, sends pairs to LLM for semantic matching.
    Returns list of {"aj_index": int, "scanner_index": int, "confidence": float}.
    """
    if not unmatched_aj or not unmatched_scanner:
        return []

    # Group by check_class
    from collections import defaultdict
    aj_by_check = defaultdict(list)
    sc_by_check = defaultdict(list)
    for i, issue in enumerate(unmatched_aj):
        aj_by_check[issue.get("check_class", "")].append((i, issue))
    for i, issue in enumerate(unmatched_scanner):
        sc_by_check[issue.get("check_class", "")].append((i, issue))

    # Only try matching within same check_class
    common_checks = set(aj_by_check.keys()) & set(sc_by_check.keys())
    if not common_checks:
        return []

    prompt = """You are matching accessibility issues from two different tools that may describe the same UI element differently.

Tool A (App Judge) uses element TEXT from XML (e.g., "WORRIED/ANXIOUS", "LEARN", "TRACK PROGRESS").
Tool B (Scanner) uses element RESOURCE IDs (e.g., "Anxious button", "home_txt_title", "frag_home_txt_track_symptoms").

For each check type below, determine which App Judge issues match which Scanner issues (same UI element, same defect).

Return ONLY valid JSON:
{
    "matches": [
        {"aj_index": <int>, "scanner_index": <int>, "confidence": <0.0-1.0>, "reason": "brief explanation"}
    ]
}

Only include matches you are confident about (confidence >= 0.7). If no matches exist, return {"matches": []}.
"""

    all_matches = []
    for check in common_checks:
        aj_items = aj_by_check[check]
        sc_items = sc_by_check[check]

        issue_text = f"\n## {check}\n\nApp Judge issues:\n"
        for idx, (orig_i, issue) in enumerate(aj_items):
            issue_text += f"  AJ[{idx}]: element=\"{issue.get('element', '')}\" bounds={issue.get('bounds', '')} msg=\"{issue.get('message', '')[:100]}\"\n"
        issue_text += "\nScanner issues:\n"
        for idx, (orig_i, issue) in enumerate(sc_items):
            issue_text += f"  SC[{idx}]: element=\"{issue.get('element', '')}\" bounds={issue.get('bounds', '')} msg=\"{issue.get('message', '')[:100]}\"\n"

        try:
            result = analyzer.analyze_dimension(
                dimension="issue_matching",
                prompt=prompt + issue_text,
                screenshot_paths=[],
                model=model,
            )

            raw = result.get("raw_response", "")
            import json as _json
            json_match = re.search(r'\{[\s\S]*\}', raw)
            if json_match:
                parsed = _json.loads(json_match.group())
                for m in parsed.get("matches", []):
                    if m.get("confidence", 0) >= 0.7:
                        aj_local = m["aj_index"]
                        sc_local = m["scanner_index"]
                        if aj_local < len(aj_items) and sc_local < len(sc_items):
                            all_matches.append({
                                "aj_index": aj_items[aj_local][0],
                                "scanner_index": sc_items[sc_local][0],
                                "confidence": m["confidence"],
                                "reason": m.get("reason", ""),
                            })
        except Exception as e:
            logger.warning(f"LLM matching failed for {check}: {e}")

    logger.info(f"LLM fallback matched {len(all_matches)} additional issue pairs")
    return all_matches


def _per_category_metrics(llm_issues, atf_issues, matches,
                          unmatched_llm, unmatched_atf) -> Dict:
    """Compute per-category precision, recall, F1."""
    categories = set()
    for issue in llm_issues + atf_issues:
        cat = issue.get("wcag_criterion", "Other") or "Other"
        categories.add(cat)

    results = {}
    for cat in categories:
        cat_tp = sum(1 for m in matches
                     if (atf_issues[m[1]].get("wcag_criterion", "") or "Other") == cat)
        cat_fp = sum(1 for i in unmatched_llm
                     if (llm_issues[i].get("wcag_criterion", "") or "Other") == cat)
        cat_fn = sum(1 for i in unmatched_atf
                     if (atf_issues[i].get("wcag_criterion", "") or "Other") == cat)

        p = cat_tp / max(cat_tp + cat_fp, 1)
        r = cat_tp / max(cat_tp + cat_fn, 1)
        f = 2 * p * r / max(p + r, 1e-10)

        results[cat] = {
            "true_positives": cat_tp,
            "false_positives": cat_fp,
            "false_negatives": cat_fn,
            "precision": round(p, 4),
            "recall": round(r, 4),
            "f1_score": round(f, 4)
        }

    return results
