#!/usr/bin/env python3
"""Deterministic content-quality signals used as LLM evidence."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:
    import textstat as _textstat  # type: ignore
    _TEXTSTAT_AVAILABLE = True
except ImportError:  # pragma: no cover — graceful degrade
    _textstat = None
    _TEXTSTAT_AVAILABLE = False
    logger.warning(
        "textstat not installed; readability signals will be omitted. "
        "Install with: pip install textstat"
    )



# Regex patterns


# Template-markup patterns: flag raw-looking markup that should not appear
# in finished UI copy. Bounded length to avoid matching paragraphs.
_TEMPLATE_MARKUP_PATTERNS: List[Tuple[re.Pattern, str]] = [
    # {{Short description}}, {{Infobox|...}}, etc.
    (re.compile(r"\{\{[^{}\n]{1,80}\}\}"), "double-brace"),
    # [[File:...]], [[Article title]], etc.
    (re.compile(r"\[\[[^\[\]\n]{1,80}\]\]"), "double-bracket"),
    # Escaped HTML entities appearing in user-visible UI.
    (re.compile(r"&lt;[^&]{1,60}&gt;"), "html-entity-angle"),
    # <tag|pipe> or <key=value> structures - template-ish, not ordinary HTML.
    # Requires | or = inside the angle brackets to reduce false positives.
    (re.compile(r"<[A-Za-z_][^<>\n]{0,60}[|=][^<>\n]{0,60}>"), "angle-pipe"),
]

# Error-message shape patterns: strings that LOOK like error copy.
_ERROR_SHAPE_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"^error[:\s]", re.IGNORECASE), "error-prefix"),
    (re.compile(r"^failed to\b", re.IGNORECASE), "failed-to-prefix"),
    (re.compile(r"^invalid\b", re.IGNORECASE), "invalid-prefix"),
    (re.compile(r"^please try again\b", re.IGNORECASE), "please-try-again"),
    (re.compile(r"^(warning|caution)[:\s]", re.IGNORECASE), "warning-prefix"),
    (re.compile(r"^oops[!.]?", re.IGNORECASE), "oops-prefix"),
    # Exclamation at end that isn't just "Welcome!" or similar - require some
    # kind of error-ish verb earlier in the string.
    (re.compile(r"\b(cannot|can't|couldn't|won't|unable)\b.*!", re.IGNORECASE),
     "negative-plus-exclamation"),
]

# Acronym detection: 2-5 uppercase letters, optionally followed by 0-2 more
# uppercase or digit chars. Word-boundary gated.
_ACRONYM_PATTERN = re.compile(r"\b[A-Z]{2,5}[A-Z0-9]{0,2}\b")

# Acronyms that are common enough in consumer UI that they don't need a
# first-use expansion. Lowercased set for comparison.
_ACRONYM_WHITELIST = {
    "ok", "uk", "us", "usa", "eu", "url", "urls", "http", "https",
    "wifi", "wi-fi", "gps", "pdf", "png", "jpg", "jpeg", "gif", "svg",
    "id", "ids", "os", "app", "apps", "am", "pm", "no", "yes",
    "ui", "ux", "db", "faq", "faqs", "tv", "usb", "pc", "mac", "ios",
    "ad", "ads", "ai", "sms", "dm", "dms",
    "vs", "etc", "eg", "ie", "aka", "diy", "q&a", "tl;dr", "otp",
    "hd", "uhd", "4k", "8k", "3d", "2d",
}

# Heuristic: "nearby" means within 30 chars of the acronym occurrence.
# If we see the acronym followed by "(Expansion Here)" or preceded by
# "Expansion Here (ACRO)", we consider it explained.
_ACRONYM_EXPANSION_FOLLOW = re.compile(r"\b([A-Z]{2,5}[A-Z0-9]{0,2})\s*\(([^)]{4,40})\)")
_ACRONYM_EXPANSION_PRECEDE = re.compile(r"([A-Za-z][A-Za-z\s]{3,40})\s+\(([A-Z]{2,5}[A-Z0-9]{0,2})\)")



# Data containers


@dataclass
class ReadabilityScore:
    screen: int
    label: str
    words: int
    sentences: int
    flesch: Optional[float] = None
    fk_grade: Optional[float] = None
    smog: Optional[float] = None


@dataclass
class PatternHit:
    screen: int
    pattern_name: str
    match: str


@dataclass
class AcronymHit:
    screen: int
    acronym: str
    expansion_found: bool
    expansion_text: Optional[str] = None


@dataclass
class TerminologyCluster:
    normalised: str
    variants: List[Dict] = field(default_factory=list)  # [{"surface": str, "screen": int, "count": int}]


@dataclass
class EnrichmentSignals:
    readability: List[ReadabilityScore] = field(default_factory=list)
    template_markup: List[PatternHit] = field(default_factory=list)
    error_shapes: List[PatternHit] = field(default_factory=list)
    acronyms: List[AcronymHit] = field(default_factory=list)
    terminology_clusters: List[TerminologyCluster] = field(default_factory=list)



# Extractors


def extract_readability(text: str, screen: int, label: str) -> ReadabilityScore:
    """Compute readability metrics for one screen's text corpus.

    Falls back to word-count-only if textstat is not available. Returns a
    ReadabilityScore dataclass. Empty text yields zero counts and None
    grades.
    """
    text = (text or "").strip()
    if not text:
        return ReadabilityScore(screen=screen, label=label, words=0, sentences=0)

    # Count words and sentences independently so we always have these
    # even if textstat is unavailable.
    words = len([w for w in re.findall(r"\b\w+\b", text)])
    # Sentence count: periods, exclamations, question marks followed by
    # whitespace or end-of-string. Minimum of 1.
    sentences = max(1, len(re.findall(r"[.!?](?:\s|$)", text)))

    score = ReadabilityScore(screen=screen, label=label, words=words, sentences=sentences)
    if _TEXTSTAT_AVAILABLE and _textstat is not None and words >= 10:
        # Minimum 10 words for stable readability metrics. Below that,
        # textstat returns unreliable values.
        try:
            score.flesch = float(_textstat.flesch_reading_ease(text))
            score.fk_grade = float(_textstat.flesch_kincaid_grade(text))
            score.smog = float(_textstat.smog_index(text))
        except Exception as exc:  # pragma: no cover — defensive
            logger.debug("textstat error on screen %d: %s", screen, exc)
    return score


def detect_template_markup(text: str, screen: int) -> List[PatternHit]:
    """Find template-style raw-markup patterns in a text string."""
    hits: List[PatternHit] = []
    if not text:
        return hits
    for pattern, name in _TEMPLATE_MARKUP_PATTERNS:
        for m in pattern.finditer(text):
            hits.append(PatternHit(screen=screen, pattern_name=name, match=m.group(0)))
    return hits


def detect_error_shapes(text: str, screen: int) -> List[PatternHit]:
    """Find strings that LOOK like error-message copy.

    Input should be a single-line label or short body string. Returns one
    hit per pattern that matches the start of the string.
    """
    hits: List[PatternHit] = []
    if not text:
        return hits
    text_stripped = text.strip()
    for pattern, name in _ERROR_SHAPE_PATTERNS:
        if pattern.search(text_stripped):
            hits.append(PatternHit(screen=screen, pattern_name=name, match=text_stripped[:120]))
    return hits


def detect_acronyms(text: str, screen: int) -> List[AcronymHit]:
    """Find uppercase acronyms in text, tag whether an expansion is nearby.

    Whitelisted acronyms (OK, URL, PDF etc.) are dropped because consumer
    users recognise them without expansion. Expansion is considered found
    if the same text contains "ACRO (Expanded Form)" or
    "Expanded Form (ACRO)" anywhere.
    """
    hits: List[AcronymHit] = []
    if not text:
        return hits

    # First, scan for expansions so we can mark matches.
    expansion_for: Dict[str, str] = {}
    for m in _ACRONYM_EXPANSION_FOLLOW.finditer(text):
        expansion_for[m.group(1).lower()] = m.group(2).strip()
    for m in _ACRONYM_EXPANSION_PRECEDE.finditer(text):
        expansion_for[m.group(2).lower()] = m.group(1).strip()

    seen_in_this_text: set = set()
    for m in _ACRONYM_PATTERN.finditer(text):
        acro = m.group(0)
        if acro.lower() in _ACRONYM_WHITELIST:
            continue
        if acro.lower() in seen_in_this_text:
            # Only report first occurrence per text block.
            continue
        seen_in_this_text.add(acro.lower())
        exp = expansion_for.get(acro.lower())
        hits.append(AcronymHit(
            screen=screen,
            acronym=acro,
            expansion_found=bool(exp),
            expansion_text=exp,
        ))
    return hits



# Terminology clustering


# Tokens that are near-synonyms for the same action across apps. Used as
# normalisation buckets so "Log in" / "Login" / "Sign in" cluster
# together. Purely heuristic - the LLM still has to judge whether a cluster
# is a real consistency failure.
_NORMALISATION_BUCKETS: Dict[str, str] = {
    # login / signin / signup family
    "log in": "auth-in",
    "login": "auth-in",
    "sign in": "auth-in",
    "signin": "auth-in",
    "sign-in": "auth-in",
    "log out": "auth-out",
    "logout": "auth-out",
    "sign out": "auth-out",
    "signout": "auth-out",
    "sign up": "auth-up",
    "signup": "auth-up",
    "sign-up": "auth-up",
    "register": "auth-up",
    "create account": "auth-up",
    "save": "commit",
    "apply": "commit",
    "confirm": "commit",
    "submit": "commit",
    "done": "commit",
    # cancel / discard family
    "cancel": "cancel",
    "discard": "cancel",
    "back": "back",
    "close": "cancel",
    "dismiss": "cancel",
    # delete / remove family
    "delete": "delete",
    "remove": "delete",
    "trash": "delete",
    # help / info family
    "help": "help",
    "info": "help",
    "faq": "help",
    "?": "help",
}


def _normalise_label(label: str) -> Optional[str]:
    """Return the cluster bucket for a label, or None if not clusterable.

    Returns None for labels >30 chars (body text, not a UI label) or
    empty strings.
    """
    if not label:
        return None
    s = label.strip().lower()
    if len(s) > 30 or len(s) < 1:
        return None
    # Strip trailing punctuation.
    s = re.sub(r"[.!?…]+$", "", s).strip()
    return _NORMALISATION_BUCKETS.get(s)


def cluster_terminology_variants(labels_by_screen: List[Tuple[int, str]]) -> List[TerminologyCluster]:
    """Group short labels by normalisation bucket; flag clusters with >1 variant.

    labels_by_screen: list of (screen_index, label_text) tuples.

    Returns one TerminologyCluster per bucket that contains two or more
    distinct surface forms. Buckets with a single surface form are
    dropped (they are consistent).
    """
    by_bucket: Dict[str, Dict[str, Dict]] = defaultdict(lambda: defaultdict(lambda: {"screens": set(), "count": 0}))
    for screen, label in labels_by_screen:
        bucket = _normalise_label(label)
        if bucket is None:
            continue
        surface = label.strip()
        entry = by_bucket[bucket][surface]
        entry["screens"].add(screen)
        entry["count"] += 1

    out: List[TerminologyCluster] = []
    for bucket, variants_map in by_bucket.items():
        if len(variants_map) < 2:
            continue
        variants_list = []
        for surface, meta in variants_map.items():
            variants_list.append({
                "surface": surface,
                "screens": sorted(meta["screens"]),
                "count": meta["count"],
            })
        variants_list.sort(key=lambda v: (-v["count"], v["surface"]))
        out.append(TerminologyCluster(normalised=bucket, variants=variants_list))
    # Stable output order by bucket name.
    out.sort(key=lambda c: c.normalised)
    return out



# Aggregator


@dataclass
class ScreenTextInput:
    screen: int
    label: str
    # Full body text for readability. Concatenation of all text and content-desc.
    full_text: str
    # Short labels (typical button/nav labels) for terminology clustering.
    short_labels: List[str]


def extract_all_signals(screens: List[ScreenTextInput]) -> EnrichmentSignals:
    """Run every enrichment extractor over a list of screens' text.

    Returns an EnrichmentSignals dataclass holding all findings.
    """
    out = EnrichmentSignals()
    labels_for_clustering: List[Tuple[int, str]] = []

    for s in screens:
        # Readability on the full concatenated text.
        out.readability.append(extract_readability(s.full_text, s.screen, s.label))
        # Template markup hits in full text.
        out.template_markup.extend(detect_template_markup(s.full_text, s.screen))
        # Error-shape hits per short label (error copy usually short).
        for lbl in s.short_labels:
            out.error_shapes.extend(detect_error_shapes(lbl, s.screen))
        # Also scan full text for error shapes (some apps put error prose in body text).
        out.error_shapes.extend(detect_error_shapes(s.full_text, s.screen))
        # Acronym hits in full text.
        out.acronyms.extend(detect_acronyms(s.full_text, s.screen))
        for lbl in s.short_labels:
            labels_for_clustering.append((s.screen, lbl))

    out.terminology_clusters = cluster_terminology_variants(labels_for_clustering)
    return out



# Prompt formatter


def format_signals_for_prompt(signals: EnrichmentSignals, max_per_category: int = 10) -> str:
    """Render the enrichment signals as a text block for the Content Quality
    prompt. Capped per category to bound prompt size. Empty categories are
    omitted so the LLM's context is not padded with "nothing found" lines.
    """
    lines: List[str] = []
    lines.append("")
    lines.append("ENRICHMENT SIGNALS — candidate findings extracted algorithmically.")
    lines.append("These are HOOKS, not verdicts. Confirm each against screenshot")
    lines.append("context before citing in themes.what_we_saw.")
    lines.append("")

    # Readability section
    if signals.readability:
        lines.append("Readability by screen:")
        for r in signals.readability[:max_per_category]:
            if r.flesch is None:
                lines.append(
                    f"  Screen {r.screen} ({r.label}): {r.words} words, {r.sentences} sentences "
                    f"(readability metrics skipped — text below 10 words)"
                )
            else:
                label = _readability_band(r.flesch)
                lines.append(
                    f"  Screen {r.screen} ({r.label}): Flesch Reading Ease {r.flesch:.1f} "
                    f"({label}), F-K Grade {r.fk_grade:.1f}, SMOG {r.smog:.1f}; "
                    f"{r.words} words, {r.sentences} sentences"
                )
        if len(signals.readability) > max_per_category:
            lines.append(f"  ... ({len(signals.readability) - max_per_category} more screens)")
        lines.append("")

    # Template markup
    if signals.template_markup:
        lines.append("Template / raw-markup hits (candidate content-pipeline leaks):")
        for h in signals.template_markup[:max_per_category]:
            # Truncate long matches for readability.
            m = h.match if len(h.match) <= 80 else h.match[:77] + "..."
            lines.append(f"  Screen {h.screen}: [{h.pattern_name}] {m}")
        if len(signals.template_markup) > max_per_category:
            lines.append(f"  ... ({len(signals.template_markup) - max_per_category} more hits)")
        lines.append("")

    # Terminology clusters
    if signals.terminology_clusters:
        lines.append("Terminology variant clusters (candidate consistency issues):")
        for c in signals.terminology_clusters[:max_per_category]:
            variant_strs = []
            for v in c.variants[:5]:
                screens_str = ",".join(str(s) for s in v["screens"][:3])
                if len(v["screens"]) > 3:
                    screens_str += f"+{len(v['screens']) - 3}"
                variant_strs.append(f'"{v["surface"]}" (Screen {screens_str})')
            lines.append(f"  [{c.normalised}]: {' vs '.join(variant_strs)}")
        if len(signals.terminology_clusters) > max_per_category:
            lines.append(f"  ... ({len(signals.terminology_clusters) - max_per_category} more clusters)")
        lines.append("")

    # Error shapes
    if signals.error_shapes:
        lines.append("Error-message shape hits (candidate error-quality issues):")
        for h in signals.error_shapes[:max_per_category]:
            m = h.match if len(h.match) <= 120 else h.match[:117] + "..."
            lines.append(f"  Screen {h.screen}: [{h.pattern_name}] \"{m}\"")
        if len(signals.error_shapes) > max_per_category:
            lines.append(f"  ... ({len(signals.error_shapes) - max_per_category} more hits)")
        lines.append("")

    # Acronyms
    if signals.acronyms:
        unexplained = [a for a in signals.acronyms if not a.expansion_found]
        if unexplained:
            lines.append("Acronyms without nearby expansion (candidate jargon issues):")
            for a in unexplained[:max_per_category]:
                lines.append(f"  Screen {a.screen}: {a.acronym}")
            if len(unexplained) > max_per_category:
                lines.append(f"  ... ({len(unexplained) - max_per_category} more acronyms)")
            lines.append("")

    if len(lines) <= 5:
        # Only the 5 header lines were added - no signals at all.
        return ""
    return "\n".join(lines)


def _readability_band(flesch: float) -> str:
    """Convert Flesch Reading Ease to a plain-language band name."""
    if flesch >= 90:
        return "very easy, 5th grade"
    if flesch >= 80:
        return "easy, 6th grade"
    if flesch >= 70:
        return "fairly easy, 7th grade"
    if flesch >= 60:
        return "standard, 8-9th grade"
    if flesch >= 50:
        return "fairly difficult, 10-12th grade"
    if flesch >= 30:
        return "difficult, college"
    return "very difficult, college graduate"
