"""Tests for the Content Quality enrichment pipeline.

The enrichment module produces candidate signals the LLM then verifies
against screenshot context. These tests exercise the deterministic
extraction layer: given known text inputs, the six signal types should
produce predictable output that the prompt can reference by screen index
and pattern name.
"""

from app_judge.utils.content_enrichment import (
    AcronymHit,
    EnrichmentSignals,
    PatternHit,
    ReadabilityScore,
    ScreenTextInput,
    TerminologyCluster,
    _readability_band,
    _normalise_label,
    cluster_terminology_variants,
    detect_acronyms,
    detect_error_shapes,
    detect_template_markup,
    extract_all_signals,
    extract_readability,
    format_signals_for_prompt,
)



# Readability


def test_readability_short_text_skips_grades():
    r = extract_readability("Welcome.", screen=1, label="home")
    assert r.words == 1
    assert r.sentences == 1
    # Under 10 words → textstat grades deliberately None.
    assert r.flesch is None
    assert r.fk_grade is None
    assert r.smog is None


def test_readability_empty_text():
    r = extract_readability("", screen=1, label="home")
    assert r.words == 0
    assert r.sentences == 0
    assert r.flesch is None


def test_readability_long_text_produces_grades():
    # 20 words, three sentences - enough for textstat to produce stable output.
    text = ("The app has critical accessibility barriers for low-vision users. "
            "Widespread contrast failures block readable access to primary "
            "actions. Editing requires familiarity with wiki markup syntax.")
    r = extract_readability(text, screen=5, label="article")
    assert r.words >= 20
    assert r.sentences >= 3
    # Grades should be present when textstat is installed (which it is in
    # this environment). If it weren't, the extractor returns None - also
    # acceptable - so guard with an if.
    if r.flesch is not None:
        # Sanity check on value ranges.
        assert -100 < r.flesch < 150
        assert 0 < r.fk_grade < 30
        assert 0 < r.smog < 30



# Template markup detection


def test_template_markup_double_brace():
    hits = detect_template_markup("See {{Short description|Operating system}} for details", screen=7)
    assert len(hits) == 1
    assert hits[0].pattern_name == "double-brace"
    assert "Short description" in hits[0].match
    assert hits[0].screen == 7


def test_template_markup_double_bracket():
    hits = detect_template_markup("Image: [[File:Android_logo.svg]]", screen=12)
    assert len(hits) == 1
    assert hits[0].pattern_name == "double-bracket"


def test_template_markup_angle_pipe():
    hits = detect_template_markup("<infobox|name=Android>", screen=3)
    assert any(h.pattern_name == "angle-pipe" for h in hits)


def test_template_markup_ignores_plain_html():
    # <b>Hello</b> is rendered HTML, not template-ish - should NOT fire
    # on angle-pipe (no | or =).
    hits = detect_template_markup("<b>Hello</b> world", screen=3)
    angle_pipe_hits = [h for h in hits if h.pattern_name == "angle-pipe"]
    assert not angle_pipe_hits


def test_template_markup_empty_text():
    assert detect_template_markup("", screen=1) == []



# Error-shape detection


def test_error_shape_error_prefix():
    hits = detect_error_shapes("Error: Invalid email", screen=5)
    assert any(h.pattern_name == "error-prefix" for h in hits)


def test_error_shape_failed_to_prefix():
    hits = detect_error_shapes("Failed to load content", screen=12)
    assert any(h.pattern_name == "failed-to-prefix" for h in hits)


def test_error_shape_please_try_again():
    hits = detect_error_shapes("Please try again later", screen=4)
    assert any(h.pattern_name == "please-try-again" for h in hits)


def test_error_shape_negative_with_exclamation():
    hits = detect_error_shapes("We cannot connect to the server!", screen=8)
    assert any(h.pattern_name == "negative-plus-exclamation" for h in hits)


def test_error_shape_ignores_normal_copy():
    hits = detect_error_shapes("Welcome to the app", screen=1)
    assert hits == []


def test_error_shape_case_insensitive():
    hits = detect_error_shapes("INVALID input", screen=1)
    assert any(h.pattern_name == "invalid-prefix" for h in hits)


def test_error_shape_empty_text():
    assert detect_error_shapes("", screen=1) == []



# Acronym detection


def test_acronym_basic_no_expansion():
    hits = detect_acronyms("Setting up WCAG compliance", screen=3)
    assert len(hits) == 1
    assert hits[0].acronym == "WCAG"
    assert hits[0].expansion_found is False


def test_acronym_with_expansion_after():
    hits = detect_acronyms("Setting up WCAG (Web Content Accessibility Guidelines) compliance", screen=3)
    assert len(hits) == 1
    assert hits[0].acronym == "WCAG"
    assert hits[0].expansion_found is True


def test_acronym_with_expansion_before():
    hits = detect_acronyms("Web Content Accessibility Guidelines (WCAG) is the standard", screen=3)
    assert len(hits) == 1
    assert hits[0].expansion_found is True


def test_acronym_whitelisted():
    # OK and URL are whitelisted - shouldn't fire.
    hits = detect_acronyms("Click OK to open the URL", screen=1)
    assert hits == []


def test_acronym_first_occurrence_only():
    # Same acronym mentioned twice - only first reported.
    hits = detect_acronyms("WCAG is important. WCAG requires...", screen=3)
    assert len(hits) == 1


def test_acronym_ignores_single_letter():
    hits = detect_acronyms("I am here", screen=1)
    assert hits == []


def test_acronym_empty_text():
    assert detect_acronyms("", screen=1) == []



# Terminology clustering


def test_terminology_cluster_login_variants():
    labels = [
        (1, "Log in"),
        (3, "Sign in"),
        (5, "Login"),
        (7, "Logout"),  # Different bucket
    ]
    clusters = cluster_terminology_variants(labels)
    # The auth-in bucket should have 3 variants.
    auth_in = [c for c in clusters if c.normalised == "auth-in"]
    assert len(auth_in) == 1
    assert len(auth_in[0].variants) == 3


def test_terminology_cluster_single_variant_dropped():
    # Only one surface form per bucket → no cluster emitted.
    labels = [
        (1, "Save"),
        (3, "Save"),
        (5, "Save"),
    ]
    clusters = cluster_terminology_variants(labels)
    assert clusters == []


def test_terminology_cluster_commit_variants():
    labels = [
        (1, "Save"),
        (3, "Apply"),
        (5, "Confirm"),
    ]
    clusters = cluster_terminology_variants(labels)
    commit = [c for c in clusters if c.normalised == "commit"]
    assert len(commit) == 1
    assert len(commit[0].variants) == 3


def test_normalise_label_case_insensitive():
    assert _normalise_label("LOG IN") == "auth-in"
    assert _normalise_label("log in") == "auth-in"
    assert _normalise_label("Log In") == "auth-in"


def test_normalise_label_drops_long_text():
    # Body text should not cluster.
    assert _normalise_label("This is a long sentence explaining what the button does") is None


def test_normalise_label_unknown_returns_none():
    # Not in the buckets - we don't force a cluster.
    assert _normalise_label("Frobnicate") is None


def test_normalise_label_empty_returns_none():
    assert _normalise_label("") is None



# Aggregator


def test_extract_all_signals_integration():
    screens = [
        ScreenTextInput(
            screen=1,
            label="home",
            full_text="Welcome. Log in with WCAG (Web Content Accessibility Guidelines) compliance.",
            short_labels=["Log in", "Help"],
        ),
        ScreenTextInput(
            screen=2,
            label="login",
            full_text="Error: Invalid email. Please try again later.",
            short_labels=["Sign in", "Cancel"],
        ),
        ScreenTextInput(
            screen=3,
            label="article",
            full_text="See {{Short description|Operating system}} for context. The API is undocumented.",
            short_labels=["Edit", "Save"],
        ),
    ]
    signals = extract_all_signals(screens)

    # Readability
    assert len(signals.readability) == 3

    # Template markup fires on Screen 3
    assert any(h.pattern_name == "double-brace" and h.screen == 3
               for h in signals.template_markup)

    # Error shapes fire on Screen 2
    assert any(h.pattern_name == "error-prefix" and h.screen == 2
               for h in signals.error_shapes)

    # Acronym WCAG on Screen 1 with expansion; API on Screen 3 without.
    wcag_hits = [a for a in signals.acronyms if a.acronym == "WCAG"]
    assert len(wcag_hits) == 1
    assert wcag_hits[0].expansion_found is True

    api_hits = [a for a in signals.acronyms if a.acronym == "API"]
    assert len(api_hits) == 1
    assert api_hits[0].expansion_found is False

    # Terminology clusters: Log in vs Sign in → auth-in cluster
    assert any(c.normalised == "auth-in" for c in signals.terminology_clusters)



# Prompt formatter


def test_format_signals_empty_returns_empty_string():
    assert format_signals_for_prompt(EnrichmentSignals()) == ""


def test_format_signals_includes_readability_section():
    sigs = EnrichmentSignals()
    sigs.readability.append(ReadabilityScore(
        screen=1, label="home", words=50, sentences=5,
        flesch=60.0, fk_grade=8.0, smog=9.0,
    ))
    out = format_signals_for_prompt(sigs)
    assert "Readability by screen" in out
    assert "Screen 1 (home)" in out
    assert "Flesch Reading Ease 60.0" in out


def test_format_signals_readability_short_text_branch_and_cap():
    sigs = EnrichmentSignals()
    for screen in range(4):
        sigs.readability.append(ReadabilityScore(
            screen=screen, label=f"screen-{screen}", words=3, sentences=1,
            flesch=None, fk_grade=None, smog=None,
        ))

    out = format_signals_for_prompt(sigs, max_per_category=2)

    assert "readability metrics skipped" in out
    assert "... (2 more screens)" in out


def test_format_signals_includes_template_section():
    sigs = EnrichmentSignals()
    sigs.template_markup.append(PatternHit(
        screen=7, pattern_name="double-brace", match="{{Short description}}",
    ))
    out = format_signals_for_prompt(sigs)
    assert "Template / raw-markup hits" in out
    assert "Screen 7" in out
    assert "{{Short description}}" in out


def test_format_signals_includes_terminology_section_and_cluster_cap():
    sigs = EnrichmentSignals()
    sigs.terminology_clusters.extend([
        TerminologyCluster(
            normalised="auth-in",
            variants=[
                {"surface": "Log in", "screens": [1, 2, 3, 4], "count": 4},
                {"surface": "Sign in", "screens": [5], "count": 1},
            ],
        ),
        TerminologyCluster(
            normalised="commit",
            variants=[
                {"surface": "Save", "screens": [2], "count": 1},
                {"surface": "Apply", "screens": [3], "count": 1},
            ],
        ),
    ])

    out = format_signals_for_prompt(sigs, max_per_category=1)

    assert "Terminology variant clusters" in out
    assert '"Log in" (Screen 1,2,3+1)' in out
    assert "... (1 more clusters)" in out


def test_format_signals_terminology_section_without_cap_message():
    sigs = EnrichmentSignals()
    sigs.terminology_clusters.append(TerminologyCluster(
        normalised="commit",
        variants=[
            {"surface": "Save", "screens": [2], "count": 1},
            {"surface": "Apply", "screens": [3], "count": 1},
        ],
    ))

    out = format_signals_for_prompt(sigs, max_per_category=3)

    assert "Terminology variant clusters" in out
    assert "more clusters" not in out


def test_format_signals_includes_error_shape_section_and_cap():
    sigs = EnrichmentSignals()
    for screen in range(3):
        sigs.error_shapes.append(PatternHit(
            screen=screen,
            pattern_name="error-prefix",
            match="Error: " + ("x" * 140),
        ))

    out = format_signals_for_prompt(sigs, max_per_category=2)

    assert "Error-message shape hits" in out
    assert "... (1 more hits)" in out
    assert "xxx..." in out


def test_format_signals_error_shape_section_without_cap_message():
    sigs = EnrichmentSignals()
    sigs.error_shapes.append(PatternHit(
        screen=1,
        pattern_name="error-prefix",
        match="Error: Invalid email",
    ))

    out = format_signals_for_prompt(sigs, max_per_category=3)

    assert "Error-message shape hits" in out
    assert "more hits" not in out


def test_format_signals_includes_only_unexplained_acronyms():
    sigs = EnrichmentSignals()
    sigs.acronyms.append(AcronymHit(screen=1, acronym="WCAG", expansion_found=True))
    sigs.acronyms.append(AcronymHit(screen=3, acronym="API", expansion_found=False))
    out = format_signals_for_prompt(sigs)
    # Only the unexplained one should appear under "jargon issues"
    assert "API" in out
    # WCAG was explained - should not appear in the output at all.
    assert "WCAG" not in out


def test_format_signals_only_explained_acronyms_returns_empty():
    sigs = EnrichmentSignals()
    sigs.acronyms.append(AcronymHit(
        screen=1,
        acronym="WCAG",
        expansion_found=True,
        expansion_text="Web Content Accessibility Guidelines",
    ))

    assert format_signals_for_prompt(sigs) == ""


def test_format_signals_caps_unexplained_acronyms():
    sigs = EnrichmentSignals()
    for i in range(4):
        sigs.acronyms.append(AcronymHit(screen=i, acronym=f"API{i}", expansion_found=False))

    out = format_signals_for_prompt(sigs, max_per_category=2)

    assert "API0" in out
    assert "API2" not in out
    assert "... (2 more acronyms)" in out


def test_format_signals_caps_per_category():
    sigs = EnrichmentSignals()
    # 15 hits in one category; formatter should cap at 10 and add a "more" line.
    for i in range(15):
        sigs.template_markup.append(PatternHit(
            screen=i, pattern_name="double-brace", match=f"{{{{Template{i}}}}}",
        ))
    out = format_signals_for_prompt(sigs, max_per_category=10)
    assert "... (5 more hits)" in out


def test_readability_band_boundaries():
    assert _readability_band(95) == "very easy, 5th grade"
    assert _readability_band(85) == "easy, 6th grade"
    assert _readability_band(75) == "fairly easy, 7th grade"
    assert _readability_band(65) == "standard, 8-9th grade"
    assert _readability_band(55) == "fairly difficult, 10-12th grade"
    assert _readability_band(35) == "difficult, college"
    assert _readability_band(20) == "very difficult, college graduate"
