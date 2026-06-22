#!/usr/bin/env python3
"""Google Play metadata and review helpers."""

import os
import re
import json
import logging
from typing import Dict, Optional, List

logger = logging.getLogger(__name__)


def _compile_category_patterns(categories: Dict) -> Dict:
    """Compile one phrase regex + one single-word regex per review category.

    Phrases are matched as literal substrings (case-insensitive). Multi-word
    phrases are self-disambiguating so no word boundaries are needed at the
    edges. Single words get ``\\b…\\b`` boundaries so "bug" doesn't match
    "debug", "crash" doesn't match "crash course", etc.

    Attaches ``_phrase_pattern`` and ``_word_pattern`` to each category's info
    dict. Either may be ``None`` when that category has no entries of that
    kind. Called once per analysis run (inside ``match_reviews_to_findings``)
    because the CATEGORIES dict lives locally in that function.
    """
    for cat, info in categories.items():
        phrases = info.get("phrases", [])
        words = info.get("words", [])
        phrase_parts = [re.escape(p) for p in phrases]
        word_parts = [rf'\b{re.escape(w)}\b' for w in words]
        info['_phrase_pattern'] = (
            re.compile('|'.join(phrase_parts), re.IGNORECASE)
            if phrase_parts else None
        )
        info['_word_pattern'] = (
            re.compile('|'.join(word_parts), re.IGNORECASE)
            if word_parts else None
        )
    return categories


def scrape_app_metadata(package_name: str, cache_dir: str = None,
                        min_reviews: int = 100) -> Optional[Dict]:
    """
    Scrape metadata for an app from Google Play Store.

    Args:
        package_name: App package name (e.g., com.example.app)
        cache_dir: Directory to cache results
        min_reviews: Minimum number of reviews required

    Returns:
        Dict with app metadata or None on failure
    """
    if cache_dir:
        cached = _load_cached(package_name, cache_dir)
        if cached:
            return cached

    try:
        from google_play_scraper import app as gps_app

        result = gps_app(package_name, lang='en', country='us')

        metadata = {
            "package_name": package_name,
            "app_name": result.get("title", ""),
            "rating": result.get("score"),
            "rating_count": result.get("ratings"),
            "review_count": result.get("reviews"),
            "installs": result.get("installs", ""),
            "category": result.get("genre", ""),
            "developer": result.get("developer", ""),
            "description": result.get("description", "")[:500],
            "icon_url": result.get("icon", ""),
            "content_rating": result.get("contentRating", ""),
            "updated": result.get("updated", ""),
            "version": result.get("version", ""),
            "min_android": result.get("androidVersion", ""),
        }

        review_count = metadata.get("review_count") or 0
        if review_count < min_reviews:
            metadata["insufficient_reviews"] = True
            logger.warning(
                f"{package_name}: only {review_count} reviews "
                f"(minimum required: {min_reviews})"
            )

        if cache_dir:
            _save_cached(package_name, metadata, cache_dir)

        return metadata

    except ImportError:
        logger.error("google-play-scraper not installed. Run: pip install google-play-scraper")
        return None
    except Exception as e:
        logger.error(f"Error scraping {package_name}: {e}")
        return None


def scrape_multiple(package_names: List[str], cache_dir: str = None,
                    min_reviews: int = 100) -> List[Dict]:
    """Scrape metadata for multiple apps."""
    results = []
    for pkg in package_names:
        meta = scrape_app_metadata(pkg, cache_dir, min_reviews=min_reviews)
        if meta:
            results.append(meta)
        else:
            results.append({"package_name": pkg, "error": "Scraping failed"})
    return results


def _load_cached(package_name: str, cache_dir: str) -> Optional[Dict]:
    """Load cached metadata."""
    path = os.path.join(cache_dir, f"{package_name}.json")
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return None


def _save_cached(package_name: str, metadata: Dict, cache_dir: str):
    """Save metadata to cache."""
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, f"{package_name}.json")
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(metadata, f, indent=2)
    except Exception as e:
        logger.warning(f"Error caching metadata: {e}")


def scrape_reviews(package_name: str, count: int = 200,
                   cache_dir: str = None) -> List[Dict]:
    """
    Scrape user reviews from Google Play Store.

    Args:
        package_name: App package name
        count: Number of reviews to fetch (default 200)
        cache_dir: Directory to cache results

    Returns:
        List of review dicts with 'content', 'score', 'thumbsUpCount', etc.
    """
    if cache_dir:
        cache_path = os.path.join(cache_dir, f"{package_name}_reviews.json")
        if os.path.exists(cache_path):
            try:
                with open(cache_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                pass

    try:
        from google_play_scraper import reviews as gps_reviews, Sort

        result, _ = gps_reviews(
            package_name, lang='en', country='us',
            sort=Sort.MOST_RELEVANT, count=count
        )

        review_list = []
        for r in result:
            review_list.append({
                "content": r.get("content", ""),
                "score": r.get("score"),
                "thumbsUpCount": r.get("thumbsUpCount", 0),
                "at": str(r.get("at", "")),
                "userName": r.get("userName", ""),
            })

        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
            try:
                with open(cache_path, 'w', encoding='utf-8') as f:
                    json.dump(review_list, f, indent=2, ensure_ascii=False)
            except Exception:
                pass

        logger.info(f"Scraped {len(review_list)} reviews for {package_name}")
        return review_list

    except ImportError:
        logger.error("google-play-scraper not installed. Run: pip install google-play-scraper")
        return []
    except Exception as e:
        logger.error(f"Error scraping reviews for {package_name}: {e}")
        return []


def match_reviews_to_findings(quality_results: Dict, reviews: List[Dict],
                              llm_analyzer=None, exploration_data: Dict = None) -> Dict:
    """
    Keyword pre-filter + LLM verification for Play Store review matching.

    Categories align with App Judge's 5 quality dimensions + crashes.
    Stage 1: Keywords find candidates per dimension
    Stage 2: LLM verifies each candidate — max 3 per dimension
    Stage 2b: Backfill unverified keyword matches to reach 3 per dimension
    Stage 3: Cross-references with App Judge data for corroboration
    """
    # Category order matters because keyword matches are first-match-wins.
    CATEGORIES = _compile_category_patterns({
        "crashes": {
            "phrases": [
                "keeps crashing", "always crashes", "crashes every time",
                "crashes constantly", "crashes a lot", "crashes on me",
                "crashed on me", "app crashed", "app crashes",
                "crash all the time", "keeps closing", "closes itself",
                "closes on its own", "force close", "force closes",
                "force-closes", "keeps stopping", "keeps freezing",
                "freezes all the time", "freezes on", "freezes up",
                "won't open", "wont open", "does not open", "doesn't open",
                "won't load", "wont load", "doesn't load", "does not load",
                "fails to load", "stuck on", "stuck at", "stuck loading",
                "hangs on", "hangs up", "not responding", "app is frozen",
                "app is stuck", "stopped working", "stops working",
                "not working", "an error occurred", "something went wrong",
                "black screen", "blank screen",
            ],
            "words": [
                "crash", "crashes", "crashed", "crashing", "freeze",
                "freezes", "frozen", "freezing", "hang", "hangs", "hung",
                "ANR", "bug",  # LLM rejects figurative / casual use
            ],
            "aj_definition": "Users reporting that the app crashes, closes unexpectedly, freezes, stops working, or shows an error / blank screen. REJECT reviews where 'bug' or 'crash' is used casually or figuratively without describing an actual malfunction.",
            "aj_check_classes": [],
        },
        "accessibility": {
            "phrases": [
                # Readability / contrast
                "hard to read", "can't read", "cannot read", "difficult to read",
                "impossible to read", "low contrast", "poor contrast",
                "bad contrast", "contrast ratio", "hard to see", "difficult to see",
                "can barely see", "cannot see", "strain my eyes", "eye strain",
                "hurts my eyes", "eye fatigue",
                # Brightness / dark mode
                "too dark", "too light", "too dim", "too bright",
                "too washed out", "dim text", "light text", "faded text",
                "washed out", "dark mode", "night mode", "light mode",
                "needs dark mode",
                # Text size
                "tiny text", "text too small", "text is too small",
                "font too small", "font is too small", "bigger text",
                "larger text", "bigger font", "larger font",
                "increase font size", "increase text size", "text size",
                "font size",
                # Touch targets
                "small buttons", "tiny buttons", "buttons are too small",
                "button too small", "button is too small", "can't tap",
                "hard to tap", "miss the button", "hit targets",
                "tap targets", "touch targets",
                # Assistive tech
                "screen reader", "voice over",
                # Colour blindness / visual impairment
                "color blind", "colour blind", "for the blind",
                "for the visually impaired", "visually impaired",
                "vision impaired", "low vision",
                # Captions / zoom
                "closed caption", "captions", "pinch to zoom", "can't zoom",
                "zoom in", "text scaling", "display size",
            ],
            "words": [
                "talkback", "voiceover", "colorblind", "colourblind",
                "accessibility", "readable", "unreadable", "legible",
                "illegible", "contrast",
            ],
            "aj_definition": "Users describing READABILITY or physical interaction problems: text too hard to read (contrast, size, brightness), buttons too small to tap, screen reader issues, dark mode needs, visual impairment barriers, caption/subtitle needs. This is about whether users can physically SEE and INTERACT with the interface. REJECT reviews where 'accessible' just means 'easy to use'. REJECT reviews where 'bright' describes the app positively (e.g. 'bright future').",
            "aj_check_classes": ["TextContrastCheck", "ImageContrastCheck",
                                 "TouchTargetSizeCheck", "SpeakableTextPresentCheck",
                                 "ItemTypeLabelCheck", "EditableContentDescCheck",
                                 "ClassNameCheck"],
        },
        "content_quality": {
            "phrases": [
                "wrong information", "incorrect information", "misinformation",
                "wrong answer", "wrong answers", "inaccurate information",
                "accurate information", "outdated information", "out of date",
                "out-of-date", "missing information", "not helpful",
                "unhelpful", "very helpful", "very informative",
                "helpful information", "useful information", "useless information",
                "poorly written", "well written", "well-written",
                "bad grammar", "grammar errors", "grammatical errors",
                "grammar issue", "full of typos", "so many typos", "typo in",
                "typos in", "spelling error", "spelling errors", "misspelled",
                "misspelt", "spelling mistake", "spelling mistakes",
                "bad spelling", "confusing text", "confusing instructions",
                "clear instructions", "unclear instructions", "clear directions",
                "unclear directions", "step-by-step", "step by step",
                "too much jargon", "technical jargon", "plain language",
                "plain english", "simple english", "error message",
                "error messages", "cryptic error", "doesn't make sense",
                "makes no sense", "well explained", "poorly explained",
            ],
            "words": ["jargon", "typo", "typos", "misleading"],
            "aj_definition": "Users commenting on the QUALITY and USEFULNESS of the app's content and information: whether text is helpful, accurate, well-written, and clear. Includes complaints about unhelpful content, wrong information, confusing instructions, and poor writing. NOT about visual appearance or navigation structure.",
            "aj_check_classes": [],
        },
        "visual_design": {
            "phrases": [
                "looks great", "looks nice", "looks good", "looks beautiful",
                "looks stunning", "looks modern", "looks fresh", "looks clean",
                "looks sleek", "looks polished", "looks ugly", "looks terrible",
                "looks awful", "looks dated", "looks outdated", "looks old",
                "looks cheap", "looks amateurish", "looks unpolished",
                "beautiful design", "great design", "nice design",
                "clean design", "modern design", "slick design", "sleek design",
                "ugly design", "bad design", "outdated design", "dated design",
                "old design", "terrible design", "awful design",
                "needs a redesign", "needs updating", "needs a refresh",
                "redesign the", "ui needs", "UI is ugly", "UI is beautiful",
                "UI looks", "visually appealing", "visually pleasing",
                "visually stunning", "aesthetically pleasing",
                "colour scheme", "color scheme", "colour palette", "color palette",
                "clashing colours", "clashing colors", "ugly colours",
                "ugly colors", "typography is", "bad typography",
                "good typography", "nice typography", "icon design",
                "iconography", "nice icons", "ugly icons",
                "too cluttered", "too busy", "visually cluttered",
                "looks cluttered", "eye candy", "eyesore",
                "interface design", "interface looks", "UI design",
            ],
            "words": [
                "ugly", "beautiful", "hideous", "gorgeous", "stunning",
                "bland", "aesthetic",
            ],
            "aj_definition": "Users commenting on the app's visual appearance: whether it looks modern or outdated, colour choices, typography, icons, layout aesthetics. NOT about functionality or usability — only about how the app LOOKS.",
            "aj_check_classes": [],
        },
        "navigation_clarity": {
            "phrases": [
                "hard to navigate", "difficult to navigate", "easy to navigate",
                "can't navigate", "hard to find", "can't find", "cannot find",
                "couldn't find", "difficult to find", "where is the",
                "where do I find", "how do I find", "how do I get to",
                "no way to get back", "no back button", "can't go back",
                "cannot go back", "no way to", "getting lost",
                "get lost in the app", "lost in the app",
                "confusing menu", "confusing navigation", "unclear menu",
                "too many menus", "too many screens", "too many taps",
                "too many steps", "buried in menus", "buried in the menu",
                "buried in settings", "hidden menu", "hidden in",
                "hidden behind", "unintuitive menu", "intuitive navigation",
                "intuitive menu", "not intuitive", "easy to find",
                "simple navigation", "simple menu", "menu structure",
                "app structure",
            ],
            "words": [
                # Kept (user call): these single-word cues read as nav-specific
                # in the context of mobile-app review vocabulary.
                "confusing", "menu", "cluttered", "unintuitive", "buried",
                "complicated", "wayfinding",
            ],
            "aj_definition": "Users describing difficulty FINDING things in the app: confusing structure, too many menus, getting lost between screens, features hard to discover. This is about app structure and wayfinding, NOT about visual appearance or content quality.",
            "aj_check_classes": ["LinkPurposeUnclearCheck", "DuplicateClickableBoundsCheck"],
        },
        "overall_ux": {
            "phrases": [
                "easy to use", "hard to use", "difficult to use",
                "simple to use", "user friendly", "user-friendly",
                "not user friendly", "great app", "terrible app",
                "awful app", "love this app", "hate this app",
                "amazing app", "horrible app", "worst app", "best app",
                "favourite app", "favorite app", "love it", "hate it",
                "love using", "hate using", "waste of time", "waste of space",
                "waste of money", "highly recommend", "would not recommend",
                "do not recommend", "don't recommend", "worth using",
                "not worth it", "worth a try", "smooth experience",
                "seamless experience", "great experience", "bad experience",
                "terrible experience", "awful experience",
                "pleasant experience", "frustrating experience",
                "pleasure to use", "joy to use", "painful to use",
                "nightmare to use", "makes my life easier",
                "makes things easier", "saves me time",
                "lags", "laggy", "slow app", "app is slow", "runs slowly",
                "fast app", "runs smoothly", "runs fast", "runs well",
                "battery drain", "drains battery", "battery hog",
                "clunky experience", "clunky ui", "clunky interface",
                "five stars", "5 stars", "one star", "1 star",
            ],
            "words": ["clunky", "seamless", "addictive", "unusable"],
            "aj_definition": "Users describing their OVERALL EXPERIENCE with the app: general satisfaction, ease of use, frustration, recommendations. These are holistic reviews about the whole app, not specific to one aspect. REJECT reviews that are clearly about just one specific issue (crashes, navigation, etc.) — those belong in their specific dimension.",
            "aj_check_classes": [],
        },
    })

    aj_issues = quality_results.get("scanner_all_issues", [])
    aj_check_classes = set(i.get("check_class", "") for i in aj_issues)
    crash_data = exploration_data.get("crashes", []) if exploration_data else []

    # Stage 1: Two-pass keyword pre-filter - find candidates per dimension.
    # Each review is assigned to AT MOST one category (first match wins,
    # enforced via ``used_review_texts`` dedup) so reviews are never double
    # counted. Two-pass semantics: phrase patterns match ACROSS categories
    # before single-word patterns, so a phrase hit in a lower-priority
    # category beats a single-word hit in a higher-priority category
    # ("clashing colours" → visual_design beats "confusing" → navigation).
    candidates = {cat: [] for cat in CATEGORIES}
    used_review_texts = set()

    def _first_match(content: str, attr: str):
        """Iterate CATEGORIES in dict order and return (cat, match) on the
        first non-None pattern hit for ``attr`` ('_phrase_pattern' or
        '_word_pattern'). Returns None when no category matches."""
        for cat, info in CATEGORIES.items():
            pat = info.get(attr)
            if pat is None:
                continue
            m = pat.search(content)
            if m:
                return cat, m
        return None

    for rev in reviews:
        content = rev.get("content") or ""
        if len(content) < 20:
            continue
        full = _truncate_review(content)
        if full in used_review_texts:
            continue
        # Pass 1: phrases (multi-word, higher precision)
        match = _first_match(content, '_phrase_pattern')
        # Pass 2: single words (only if no phrase matched anywhere)
        if match is None:
            match = _first_match(content, '_word_pattern')
        if match is None:
            continue
        cat, m = match
        used_review_texts.add(full)
        candidates[cat].append({
            "content": full,
            "score": rev.get("score"),
            "thumbsUpCount": rev.get("thumbsUpCount", 0),
            "keyword": m.group(0).lower(),
        })

    # Stage 2: LLM verifies up to 3 per category
    verified = {cat: [] for cat in CATEGORIES}
    if llm_analyzer:
        for cat, info in CATEGORIES.items():
            for candidate in candidates.get(cat, []):
                if len(verified[cat]) >= 3:
                    break
                is_genuine = _llm_verify_single_review(
                    candidate, cat, info["aj_definition"], llm_analyzer)
                if is_genuine:
                    candidate["llm_verified"] = True
                    verified[cat].append(candidate)
            logger.info(f"Reviews [{cat}]: {len(verified[cat])}/{len(candidates.get(cat, []))} verified")
    else:
        # No LLM - take top 3 keyword matches per category as-is
        for cat in CATEGORIES:
            for c in candidates[cat][:3]:
                c["llm_verified"] = False
            verified[cat] = candidates[cat][:3]

    # Stage 2b: Backfill unverified keyword matches to reach 3 per category
    for cat in CATEGORIES:
        if len(verified[cat]) >= 3:
            continue
        verified_contents = {r["content"] for r in verified[cat]}
        for candidate in candidates.get(cat, []):
            if len(verified[cat]) >= 3:
                break
            if candidate["content"] in verified_contents:
                continue
            if candidate.get("llm_verified") is not None:
                continue  # Already processed by LLM (and rejected)
            candidate["llm_verified"] = False
            verified[cat].append(candidate)
        # If still < 3, include LLM-rejected ones (keyword still matched)
        if len(verified[cat]) < 3:
            for candidate in candidates.get(cat, []):
                if len(verified[cat]) >= 3:
                    break
                if candidate["content"] in verified_contents:
                    continue
                if candidate.get("llm_verified") is False:
                    continue  # Already added above
                candidate["llm_verified"] = False
                verified[cat].append(candidate)

    # Stage 3: Data corroboration
    matches = {}
    total_corroborated = 0

    for category, cat_info in CATEGORIES.items():
        cat_reviews = verified.get(category, [])
        aj_found = bool(set(cat_info["aj_check_classes"]) & aj_check_classes)
        crash_corroborated = (category == "crashes" and len(crash_data) > 0)

        evidence = []
        if aj_found:
            matching = [i for i in aj_issues if i.get("check_class") in cat_info["aj_check_classes"]]
            evidence.append(f"App Judge found {len(matching)} related issues algorithmically")
        if crash_corroborated:
            evidence.append(f"DroidBot recorded {len(crash_data)} crash/ANR events in logcat")

        verified_count = sum(1 for r in cat_reviews if r.get("llm_verified"))
        keyword_count = len(cat_reviews) - verified_count
        is_corroborated = verified_count > 0 and (aj_found or crash_corroborated)
        if is_corroborated:
            total_corroborated += 1

        matches[category] = {
            "review_count": len(cat_reviews),
            "verified_count": verified_count,
            "keyword_count": keyword_count,
            # Pre-cap volume: how many of the 400 scraped reviews matched
            # this category's keyword/phrase patterns BEFORE the Stage-2
            # display cap of 3. Used by the Play Store tab's chart to show
            # real per-dimension review volume rather than capped display
            # counts. Survives all three stages because candidates is not
            # mutated downstream.
            "keyword_candidate_count": len(candidates.get(category, [])),
            "reviews": cat_reviews,
            "aj_also_flagged": aj_found,
            "aj_check_classes": list(set(cat_info["aj_check_classes"]) & aj_check_classes),
            "crash_data_confirms": crash_corroborated,
            "corroborated": is_corroborated,
            "evidence": evidence,
        }

    return {
        "categories": matches,
        "total_reviews_analysed": len(reviews),
        "total_keyword_candidates": sum(len(c) for c in candidates.values()),
        "total_verified": sum(
            sum(1 for r in v if r.get("llm_verified")) for v in verified.values()),
        "total_keyword_shown": sum(
            sum(1 for r in v if not r.get("llm_verified")) for v in verified.values()),
        "corroborated_categories": total_corroborated,
        "methodology": "keyword_prefilter + llm_verification + data_corroboration"
                        if llm_analyzer else "keyword_prefilter + data_corroboration",
    }


def _truncate_review(content: str, max_len: int = 500) -> str:
    """Truncate at last complete sentence before max_len."""
    if len(content) <= max_len:
        return content
    for end in [".", "!", "?"]:
        last = content[:max_len].rfind(end)
        if last > 200:
            return content[:last + 1]
    return content[:max_len] + "..."


def _llm_verify_single_review(candidate: Dict, category: str,
                                aj_definition: str, llm_analyzer) -> bool:
    """LLM verifies a single review genuinely describes the category issue."""
    import re as _re
    import json as _json

    cat_display = category.replace("_", " ")
    prompt = f"""Does this Play Store review describe a "{cat_display}" problem?

What counts as "{cat_display}":
{aj_definition}

Review ({candidate.get('score', '?')}★, keyword: "{candidate.get('keyword', '')}"):
"{candidate['content'][:400]}"

IMPORTANT disambiguation:
- "Accessible"/"easily accessible" usually means easy to use → overall_ux, NOT accessibility
- "Hard to navigate"/"confusing menus" = navigation_clarity (finding things in the app)
- "Hard to read"/"too small" = accessibility (readability/contrast/text size)
- "Confusing text"/"not helpful" = content_quality (information clarity/usefulness)
- "Looks old"/"ugly" = visual_design (appearance)

Does this review describe a {cat_display} problem as defined above?
Respond ONLY with JSON: {{"genuine": true, "reason": "brief"}} or {{"genuine": false, "reason": "brief"}}"""

    try:
        result = llm_analyzer._call_gpt_text(prompt)
        if not result:
            return False
        json_match = _re.search(r'\{[^}]+\}', result)
        if json_match:
            parsed = _json.loads(json_match.group())
            is_genuine = parsed.get("genuine", False)
            reason = parsed.get("reason", "")
            if is_genuine:
                candidate["llm_reason"] = reason
            else:
                logger.info(f"LLM rejected [{category}]: {reason} — \"{candidate['content'][:80]}...\"")
            return bool(is_genuine)
    except Exception as e:
        logger.debug(f"LLM review verification failed: {e}")
    return False
