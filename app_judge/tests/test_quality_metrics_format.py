"""Tests for LLM result formatting invariants."""

from app_judge.models.quality_metrics import QualityMetricsAnalyzer


def test_format_llm_result_coerces_subscores_to_ints(tmp_path):
    analyzer = QualityMetricsAnalyzer(
        output_dir=str(tmp_path), app_category="default", skip_llm_verification=True
    )

    result = analyzer._format_llm_result(
        {
            "score": 7,
            "summary": "Readable summary.",
            "strengths": ["Strength one.", "Strength two."],
            "observations": ["Observation one.", "Observation two.", "Observation three."],
            "themes": [
                {
                    "name": "Theme",
                    "severity": "minor",
                    "what_we_saw": "Evidence.",
                    "why_it_matters": "Impact.",
                    "recommendation": "Fix.",
                }
            ],
            "color_harmony_score": 7.5,
            "typography_score": "6",
            "layout_score": 12.2,
            "palette_diversity": 0.4,
            "writing_score": "not numeric",
        },
        "visual_design",
        "evidence",
    )

    assert result["color_harmony_score"] == 8
    assert result["typography_score"] == 6
    assert result["layout_score"] == 10
    assert result["palette_diversity"] == 1
    assert "writing_score" not in result
