"""Regression tests for scanner-comparison issue matching.

Focus on the cross-tool matching edge cases that showed up on the Wikipedia
verification run (SpeakableTextPresentCheck with empty Scanner bounds).
"""

from app_judge.accessibility.issue_comparator import (
    _bounds_overlap,
    _elements_similar,
    _match_score,
    _message_similarity,
    _normalize_element,
    compare_issues,
    llm_match_remaining,
)


def _issue(check, element_id="", bounds="", message="", wcag="",
           element="", severity="WARNING"):
    return {
        "check_class": check,
        "element_id": element_id,
        "bounds": bounds,
        "message": message,
        "wcag_criterion": wcag,
        "element": element,
        "severity": severity,
    }


def test_check_class_mismatch_is_zero_score():
    a = _issue("TouchTargetSizeCheck", bounds="[0,0][100,100]")
    b = _issue("TextContrastCheck", bounds="[0,0][100,100]")
    assert _match_score(a, b) == 0.0


def test_empty_check_classes_do_not_match():
    assert _match_score({}, {}) == 0.0


def test_normalize_element_strips_resource_prefix_and_role_words():
    assert _normalize_element("frag_home_txt_TRACK_PROGRESS_button") == "track progress"
    assert _normalize_element("") == ""


def test_element_id_match_alone_passes_threshold():
    """Regression: SpeakableText pairs should match on element_id even when
    Scanner emits empty bounds."""
    aj = _issue(
        "SpeakableTextPresentCheck",
        element_id="view_page_header_image",
        bounds="[0,231][1080,972]",
        message="This interactive ImageView element has no content description",
    )
    scanner = _issue(
        "SpeakableTextPresentCheck",
        element_id="view_page_header_image",
        bounds="",
        message="This item may not have a label readable by screen readers.",
    )
    score = _match_score(aj, scanner)
    # element_id match (0.55) + a little message overlap - well over 0.4
    assert score >= 0.55
    assert score >= 0.4


def test_element_id_plus_bounds_exact_scores_high():
    aj = _issue(
        "TouchTargetSizeCheck",
        element_id="btn_ok",
        bounds="[100,200][150,250]",
        wcag="2.5.5 Target Size",
    )
    scanner = _issue(
        "TouchTargetSizeCheck",
        element_id="btn_ok",
        bounds="[100,200][150,250]",
        wcag="2.5.5 Target Size",
    )
    score = _match_score(aj, scanner)
    # 0.55 element_id + 0.35 bounds + 0.15 WCAG
    assert score >= 0.9


def test_different_element_ids_falls_back_to_name_matching():
    aj = _issue(
        "TouchTargetSizeCheck",
        element_id="btn_submit",
        element="Submit button",
        bounds="[100,100][200,200]",
    )
    scanner = _issue(
        "TouchTargetSizeCheck",
        element_id="btn_cancel",
        element="Cancel button",
        bounds="[100,100][200,200]",
    )
    score = _match_score(aj, scanner)
    # element_ids differ → no 0.55 bonus. Fall-back name match isn't exact
    # ("submit" vs "cancel") so the name path adds little. Bounds still
    # provide 0.35. Below threshold → should not match.
    assert score < 0.4


def test_element_name_exact_match_adds_name_score():
    aj = _issue("TouchTargetSizeCheck", element="Submit button")
    scanner = _issue("TouchTargetSizeCheck", element="Submit tab")

    assert _match_score(aj, scanner) == 0.35


def test_element_name_substring_match_adds_partial_score():
    aj = _issue("TouchTargetSizeCheck", element="Track progress")
    scanner = _issue("TouchTargetSizeCheck", element="Progress")

    assert _match_score(aj, scanner) == 0.25


def test_element_name_word_overlap_adds_similarity_score():
    aj = _issue("TouchTargetSizeCheck", element="Save mood entry")
    scanner = _issue("TouchTargetSizeCheck", element="Save mood history")

    assert _match_score(aj, scanner) == 0.15


def test_element_id_can_match_scanner_element_text():
    aj = _issue("SpeakableTextPresentCheck", element_id="track_symptoms")
    scanner = _issue(
        "SpeakableTextPresentCheck",
        element="frag_home_txt_track_symptoms button",
    )

    assert _match_score(aj, scanner) == 0.25


def test_scanner_element_id_can_match_app_judge_element_text():
    aj = _issue("SpeakableTextPresentCheck", element="settings toggle")
    scanner = _issue("SpeakableTextPresentCheck", element_id="settings")

    assert _match_score(aj, scanner) == 0.25


def test_elements_similar_handles_empty_and_low_overlap():
    assert _elements_similar("", "save mood") is False
    assert _elements_similar("save mood", "delete account") is False
    assert _elements_similar("save mood entry", "save mood history") is True


def test_message_similarity_numeric_and_word_fallbacks():
    numeric = _message_similarity("ratio 3.0 target 4.5", "ratio 3.0 target 7.0")
    assert round(numeric, 4) == 0.3333

    word = _message_similarity("missing label for users", "missing label on button")
    assert word > 0

    assert _message_similarity("", "") == 0.0


def test_bounds_overlap_invalid_no_overlap_and_partial_overlap():
    assert _bounds_overlap("not bounds", "[0,0][10,10]") == 0.0
    assert _bounds_overlap("[a,b][c,d]", "[0,0][10,10]") == 0.0
    assert _bounds_overlap("[0,0][10,10]", "[20,20][30,30]") == 0.0
    assert round(_bounds_overlap("[0,0][10,10]", "[5,5][15,15]"), 4) == 0.1429


def test_compare_issues_matches_speakable_text_pair():
    """End-to-end: two SpeakableText issues with matching element_id
    but Scanner has empty bounds should be matched by compare_issues."""
    aj_issues = [
        _issue(
            "SpeakableTextPresentCheck",
            element_id="view_page_header_image",
            bounds="[0,231][1080,972]",
        ),
    ]
    scanner_issues = [
        _issue(
            "SpeakableTextPresentCheck",
            element_id="view_page_header_image",
            bounds="",
        ),
    ]
    result = compare_issues(aj_issues, scanner_issues)
    assert result["true_positives"] == 1
    assert result["false_positives"] == 0
    assert result["false_negatives"] == 0


def test_compare_issues_reports_unmatched_when_below_threshold():
    aj_issues = [_issue("TouchTargetSizeCheck", element="Submit")]
    scanner_issues = [_issue("TouchTargetSizeCheck", element="Cancel")]

    result = compare_issues(aj_issues, scanner_issues)

    assert result["true_positives"] == 0
    assert result["false_positives"] == 1
    assert result["false_negatives"] == 1
    assert result["precision"] == 0.0
    assert result["recall"] == 0.0
    assert result["f1_score"] == 0.0
    assert result["per_category"]["Other"]["false_positives"] == 1


def test_llm_match_remaining_returns_empty_for_empty_inputs():
    assert llm_match_remaining([], [_issue("TouchTargetSizeCheck")], analyzer=object()) == []
    assert llm_match_remaining([_issue("TouchTargetSizeCheck")], [], analyzer=object()) == []


def test_llm_match_remaining_returns_empty_without_common_check_class():
    aj = [_issue("TouchTargetSizeCheck")]
    scanner = [_issue("TextContrastCheck")]

    assert llm_match_remaining(aj, scanner, analyzer=object()) == []


class _FakeAnalyzer:
    def __init__(self, raw_response=None, exc=None):
        self.raw_response = raw_response
        self.exc = exc

    def analyze_dimension(self, **kwargs):
        if self.exc is not None:
            raise self.exc
        return {"raw_response": self.raw_response}


def test_llm_match_remaining_maps_confident_local_indices_to_original_indices():
    aj = [
        _issue("TouchTargetSizeCheck", element="cancel"),
        _issue("SpeakableTextPresentCheck", element="home image"),
    ]
    scanner = [
        _issue("TouchTargetSizeCheck", element="close"),
        _issue("SpeakableTextPresentCheck", element="header image"),
    ]
    analyzer = _FakeAnalyzer(
        '{"matches": [{"aj_index": 0, "scanner_index": 0, '
        '"confidence": 0.8, "reason": "same header"}]}'
    )

    result = llm_match_remaining(aj[1:], scanner[1:], analyzer=analyzer)

    assert result == [{
        "aj_index": 0,
        "scanner_index": 0,
        "confidence": 0.8,
        "reason": "same header",
    }]


def test_llm_match_remaining_ignores_low_confidence_and_out_of_range_matches():
    aj = [_issue("TouchTargetSizeCheck", element="cancel")]
    scanner = [_issue("TouchTargetSizeCheck", element="close")]
    analyzer = _FakeAnalyzer(
        '{"matches": ['
        '{"aj_index": 0, "scanner_index": 0, "confidence": 0.6},'
        '{"aj_index": 4, "scanner_index": 0, "confidence": 0.9}'
        ']}'
    )

    assert llm_match_remaining(aj, scanner, analyzer=analyzer) == []


def test_llm_match_remaining_ignores_responses_without_json():
    aj = [_issue("TouchTargetSizeCheck", element="cancel")]
    scanner = [_issue("TouchTargetSizeCheck", element="close")]

    assert llm_match_remaining(aj, scanner, analyzer=_FakeAnalyzer("no json")) == []


def test_llm_match_remaining_handles_analyzer_errors(caplog):
    aj = [_issue("TouchTargetSizeCheck", element="cancel")]
    scanner = [_issue("TouchTargetSizeCheck", element="close")]

    result = llm_match_remaining(
        aj,
        scanner,
        analyzer=_FakeAnalyzer(exc=RuntimeError("api down")),
    )

    assert result == []
    assert "LLM matching failed for TouchTargetSizeCheck" in caplog.text



# build_screen_map: aj_only must reflect issue-bearing screens only



def test_build_screen_map_aj_only_counts_issue_screens_not_all_states(tmp_path):
    """Regression: aj_only_screens must not include DroidBot states that had
    no issues. Previously the count was inflated to ~67 on Wikipedia when the
    true figure was 9."""
    from app_judge.models.scanner_comparison import build_screen_map

    # Fake DroidBot states/ with 20 PNGs - representing 20 captured states
    states_dir = tmp_path / "states"
    states_dir.mkdir()
    for i in range(20):
        (states_dir / f"screen_{i:03d}.png").write_bytes(b"\x89PNG\r\n\x1a\n")  # minimal

    # Fake Scanner results dir (empty; no screenshots needed for this test)
    scanner_dir = tmp_path / "scanner"
    scanner_dir.mkdir()

    # AJ produces issues on only 3 screens (indices 2, 5, 8), none shared with Scanner
    aj_issues = [
        _issue("TouchTargetSizeCheck", element_id="btn_a", bounds="[0,0][50,50]"),
        _issue("TouchTargetSizeCheck", element_id="btn_b", bounds="[0,0][50,50]"),
        _issue("TouchTargetSizeCheck", element_id="btn_c", bounds="[0,0][50,50]"),
    ]
    aj_issues[0]["screen_index"] = 2
    aj_issues[1]["screen_index"] = 5
    aj_issues[2]["screen_index"] = 8

    scanner_issues = [
        _issue("TouchTargetSizeCheck", element_id="btn_x", bounds="[0,0][50,50]"),
    ]
    scanner_issues[0]["screen_index"] = 1

    result = build_screen_map(aj_issues, scanner_issues, str(tmp_path), str(scanner_dir))
    # AJ has issues on 3 screens. None are shared. So aj_only should be 3 - NOT
    # 20 (states count) and NOT 17 (20 minus zero shared).
    assert len(result["aj_only_screens"]) == 3
    assert result["aj_only_screens"] == {2, 5, 8}


def test_build_screen_map_uses_utg_order_for_aj_screenshot_indices(tmp_path):
    """Regression: screen_index values in quality_metrics follow UTG order, not
    raw states/ filename order. Extra raw DroidBot captures must not shift the
    screenshot map used for Scanner comparison."""
    import json
    from PIL import Image, ImageDraw
    from app_judge.models.scanner_comparison import build_screen_map

    states_dir = tmp_path / "states"
    states_dir.mkdir()

    def patterned(path, kind):
        img = Image.new("RGB", (120, 120), "white")
        draw = ImageDraw.Draw(img)
        if kind == "target":
            draw.line((10, 10, 110, 110), fill="black", width=8)
            draw.rectangle((25, 70, 95, 95), outline="teal", width=5)
        elif kind == "other":
            draw.rectangle((15, 15, 105, 105), outline="black", width=8)
            draw.line((10, 110, 110, 10), fill="teal", width=5)
        else:
            draw.ellipse((25, 25, 95, 95), outline="gray", width=8)
        img.save(path)

    # This extra raw capture sorts first by filename but is not a UTG node.
    patterned(states_dir / "screen_000_extra.png", "extra")
    patterned(states_dir / "screen_100_target.png", "target")
    patterned(states_dir / "screen_200_other.png", "other")

    utg = {
        "nodes": [
            {
                "activity": ".MainActivity",
                "image": "states/screen_100_target.png",
                "structure_str": "struct_target",
                "state_str": "state_target",
                "is_outside_app": False,
            },
            {
                "activity": ".MainActivity",
                "image": "states/screen_200_other.png",
                "structure_str": "struct_other",
                "state_str": "state_other",
                "is_outside_app": False,
            },
        ]
    }
    (tmp_path / "utg.js").write_text("var utg = " + json.dumps(utg) + ";", encoding="utf-8")

    scanner_dir = tmp_path / "scanner"
    scanner_dir.mkdir()
    patterned(scanner_dir / "screen1.png", "target")

    aj_issue = _issue("TouchTargetSizeCheck", bounds="[0,0][40,40]")
    aj_issue["screen_index"] = 1
    scanner_issue = _issue("TouchTargetSizeCheck", bounds="[0,0][40,40]")
    scanner_issue["screen_index"] = 1

    result = build_screen_map([aj_issue], [scanner_issue], str(tmp_path), str(scanner_dir))
    assert result["screen_map"] == {1: 1}
