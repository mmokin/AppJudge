from app_judge.views.playstore_view import render_playstore_comparison
from app_judge.views.scanner_comparison_view import render_scanner_comparison
from app_judge.views.quality_view import render_dimension_hero_card


def test_scanner_comparison_starts_with_testing_metrics_and_polished_labels():
    html = render_scanner_comparison({
        "summary": {
            "precision": 0.44,
            "recall": 0.47,
            "f1": 0.46,
            "true_positives": 29,
            "false_positives": 36,
            "false_negatives": 32,
            "total_aj_issues": 206,
            "total_scanner_issues": 73,
            "shared_screens": 5,
            "aj_only_screens": 16,
            "scanner_only_screens": 4,
            "per_check_counts": {
                "TextContrastCheck": {"aj": 47, "scanner": 3, "matched": 1},
            },
        },
        "executive_summary": (
            "Paragraph one.\n\n"
            "Paragraph two.\n\n"
            "The pattern described in the analysis suggests Scanner over-flags "
            "borderline or mis-sampled contrast, while App Judge tends to reserve "
            "this check for clearly low-contrast controls."
        ),
        "tool_strengths": {
            "scanner": ["Conservative baseline."],
            "app_judge": ["Broader discovery."],
        },
        "tool_weaknesses": {
            "scanner": ["Narrower coverage."],
            "app_judge": ["Can over-flag contrast."],
        },
        "per_check_recommendation": {"TextContrastCheck": "scanner"},
        "per_check_analysis": {
            "TextContrastCheck": {
                "total_discrepancies": 1,
                "pattern": (
                    "Scanner over-flags borderline or mis-sampled text contrast, "
                    "while App Judge only flags clearly low-contrast large-text controls "
                    "and buttons."
                ),
            },
        },
    })

    assert html.index("Scanner Baseline Metrics") < html.index("Scanner Baseline Interpretation")
    assert "Testing surface for RQ2" in html
    assert "App Judge may over-flag" in html
    assert "Scanner over-flags" not in html
    assert "Scanner — Strengths" in html
    assert "App Judge — Weaknesses" in html
    assert "Use Scanner" in html
    assert "app_judge —" not in html


def test_playstore_dimension_labels_preserve_ux_initialism():
    html = render_playstore_comparison({
        "metadata": {"app_name": "Demo", "category": "Education"},
        "review_analysis": {
            "total_reviews_analysed": 1,
            "categories": {
                "overall_ux": {
                    "review_count": 1,
                    "verified_count": 1,
                    "keyword_count": 0,
                    "reviews": [],
                },
            },
        },
        "aj_overall_score": 44,
        "playstore_rating": 4.3,
    })

    assert "Overall UX" in html
    assert "Overall Ux" not in html


def test_dimension_hero_clarifies_screen_reference_scope():
    html = render_dimension_hero_card({
        "score": 60,
        "llm_summary": "Summary.",
        "llm_observations": ["Screen 1 has a finding."],
        "llm_strengths": ["Screen 2 has a strength."],
    }, "Navigation Clarity")

    assert "App Judge's analysed screenshot order" in html
    assert "Scanner Comparison tab reports Scanner screen numbers separately" in html
