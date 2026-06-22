#!/usr/bin/env python3
"""
App Judge - programmatic accessibility findings view.

Renders App Judge's accessibility issue evidence with orange boxes for
algorithmic issues and blue boxes for LLM-assisted issues.

Components:
- Settings declaration card (thresholds used)
- Screenshot carousel (only screens with issues)
- Rectangle overlays on screenshots (CSS-based)
- Numbered suggestion cards with orange/blue borders
- View by screen / View by category toggle
- Legend explaining orange = algorithmic, blue = LLM-assisted
"""

import os
from typing import Dict, List, Any, Optional

from app_judge.accessibility.atf_parser import ATF_TO_WCAG
from app_judge.views.utils import esc as _esc


def render_scanner_clone(scanner_issues: List[Dict],
                         screenshots: List[Dict],
                         xml_paths: List[str],
                         quality_results: Optional[Dict] = None) -> str:
    """
    Render the full App Judge programmatic accessibility section.

    Args:
        scanner_issues: List of accessibility issues, each with a 'source' field
            ('algorithmic' or 'llm') and standard issue fields.
        screenshots: List of screenshot dicts with 'path' and index info.
        xml_paths: List of XML file paths for element bounds.
        quality_results: Full quality results for additional context.

    Returns:
        HTML string for the programmatic accessibility section.
    """
    if not scanner_issues:
        return ""

    # Group issues by screen_index
    issues_by_screen = {}
    for issue in scanner_issues:
        idx = issue.get("screen_index", 0)
        if idx not in issues_by_screen:
            issues_by_screen[idx] = []
        issues_by_screen[idx].append(issue)

    # Group issues by check_class for category view
    issues_by_category = {}
    for issue in scanner_issues:
        cat = issue.get("check_class", issue.get("type", "Other"))
        if cat not in issues_by_category:
            issues_by_category[cat] = []
        issues_by_category[cat].append(issue)

    # Only include screens that have issues
    screen_indices = sorted(issues_by_screen.keys())

    # Count by verification verdict
    verified_count = sum(1 for i in scanner_issues
                         if i.get("llm_verdict") == "confirmed" and i.get("source") != "llm_observed")
    unverified_count = sum(1 for i in scanner_issues if i.get("llm_verdict", "unverified") == "unverified")
    downgraded_count = sum(1 for i in scanner_issues if i.get("llm_verdict") == "downgraded")
    llm_observed_count = sum(1 for i in scanner_issues if i.get("source") == "llm_observed")

    html = _render_settings_card()
    html += _render_summary_bar(verified_count, unverified_count, downgraded_count,
                                len(scanner_issues), len(screen_indices),
                                llm_observed_count=llm_observed_count)
    html += _render_legend()

    # View toggle buttons
    html += """
    <div class="dashboard-card span-12" style="padding: 0;">
        <div style="display: flex; border-bottom: 1px solid var(--border-color);">
            <button id="scanner-view-screen" class="scanner-toggle-btn active"
                    onclick="toggleScannerView('screen')">
                View by Screen
            </button>
            <button id="scanner-view-category" class="scanner-toggle-btn"
                    onclick="toggleScannerView('category')">
                View by Category
            </button>
        </div>
    """

    # Screen view
    html += '<div id="scanner-screen-view">'
    html += _render_screen_carousel(screen_indices, screenshots, issues_by_screen)
    html += '</div>'

    # Category view (hidden by default)
    html += '<div id="scanner-category-view" style="display: none; padding: 1.5rem;">'
    html += _render_category_view(issues_by_category)
    html += '</div>'

    html += '</div>'  # Close dashboard-card

    # JavaScript for interactivity
    html += _render_scanner_script(screen_indices)

    return html


def _render_settings_card() -> str:
    """Render the settings declaration card at the top."""
    return """
    <div class="dashboard-card span-12" style="background: #f8f9fa; border-left: 4px solid #6c757d;">
        <div class="card-header" style="margin-bottom: 0.75rem;">
            <h3 class="card-title" style="font-size: 1rem; color: var(--text-primary);">
                Declared Thresholds
            </h3>
        </div>
        <div style="display: flex; gap: 2rem; flex-wrap: wrap; font-size: 0.9rem;">
            <div>
                <strong>Text contrast ratio:</strong> 4.5:1 normal text, 3.0:1 large text
                <span style="color: var(--text-subtle);">(WCAG AA — large = &ge;18pt or &ge;14pt bold)</span>
            </div>
            <div>
                <strong>Image contrast ratio:</strong> 3.0:1
                <span style="color: var(--text-subtle);">(WCAG AA non-text, SC 1.4.11)</span>
            </div>
            <div>
                <strong>Touch target size:</strong> 48&times;48dp
                <span style="color: var(--text-subtle);">(Android recommended minimum)</span>
            </div>
        </div>
        <p style="font-size: 0.8rem; color: var(--text-subtle); margin-top: 0.5rem; margin-bottom: 0;">
            Contrast tolerance: &plusmn;0.01 (matching Google ATF behaviour).
        </p>
        <p style="font-size: 0.8rem; color: var(--text-subtle); margin-top: 0.5rem; margin-bottom: 0;">
            Touch target measurements here are Android dp bounds. WCAG 2.2 SC 2.5.8 uses a
            24 CSS px minimum; App Judge's programmatic check uses the stricter Android/Scanner-style
            48dp guidance where native Android controls are measured.
        </p>
        <p style="font-size: 0.8rem; color: var(--text-subtle); margin-top: 0.5rem; margin-bottom: 0;">
            These settings match Google Accessibility Scanner defaults for Android-view checks.
            To reproduce: open Google Scanner's Settings and adjust the thresholds to match before running a comparison scan.
            Results may differ with different threshold settings.
        </p>
    </div>
    """


def _render_summary_bar(verified_count: int, unverified_count: int,
                        downgraded_count: int, total: int,
                        screens_with_issues: int,
                        llm_observed_count: int = 0) -> str:
    """Render the summary statistics bar."""
    llm_observed_card = ""
    if llm_observed_count > 0:
        llm_observed_card = f"""
            <div class="stat-card" style="background: #e3f2fd; border-color: #90caf9;">
                <h4 style="color: #1565c0;">LLM Observed</h4>
                <div class="stat-value" style="color: #1565c0;">{llm_observed_count}</div>
                <div class="stat-label">beyond Scanner</div>
            </div>"""

    return f"""
    <div class="dashboard-card span-12">
        <div class="statistics-grid" style="margin-bottom: 0;">
            <div class="stat-card">
                <h4>Total Issues</h4>
                <div class="stat-value">{total}</div>
                <div class="stat-label">across {screens_with_issues} screens</div>
            </div>
            <div class="stat-card" style="background: #e8f5e9; border-color: #a5d6a7;">
                <h4 style="color: #2e7d32;">Verified</h4>
                <div class="stat-value" style="color: #2e7d32;">{verified_count}</div>
                <div class="stat-label">LLM-confirmed issues</div>
            </div>
            <div class="stat-card" style="background: #fff3e0; border-color: #ffcc80;">
                <h4 style="color: #e65100;">Unverified</h4>
                <div class="stat-value" style="color: #e65100;">{unverified_count}</div>
                <div class="stat-label">algorithmic only</div>
            </div>
            <div class="stat-card" style="background: #fff8e1; border-color: #ffe082;">
                <h4 style="color: #f57f17;">Downgraded</h4>
                <div class="stat-value" style="color: #f57f17;">{downgraded_count}</div>
                <div class="stat-label">reduced severity</div>
            </div>{llm_observed_card}
        </div>
    </div>
    """


def _render_legend() -> str:
    """Render the verification status legend."""
    return """
    <div class="dashboard-card span-12" style="padding: 0.75rem 1.5rem;">
        <div style="display: flex; gap: 2rem; align-items: center; font-size: 0.85rem; flex-wrap: wrap;">
            <span style="font-weight: 600; color: var(--text-secondary);">Legend:</span>
            <span style="display: flex; align-items: center; gap: 6px;">
                <span style="display: inline-block; width: 16px; height: 16px; border: 3px solid #2e7d32;
                    border-radius: 3px; background: #e8f5e9;"></span>
                <strong style="color: #2e7d32;">Green</strong> = Verified (LLM confirmed)
            </span>
            <span style="display: flex; align-items: center; gap: 6px;">
                <span style="display: inline-block; width: 16px; height: 16px; border: 3px solid #e65100;
                    border-radius: 3px; background: #fff3e0;"></span>
                <strong style="color: #e65100;">Orange</strong> = Unverified (algorithmic only)
            </span>
            <span style="display: flex; align-items: center; gap: 6px;">
                <span style="display: inline-block; width: 16px; height: 16px; border: 3px solid #f57f17;
                    border-radius: 3px; background: #fff8e1;"></span>
                <strong style="color: #f57f17;">Amber</strong> = Downgraded (reduced severity)
            </span>
            <span style="display: flex; align-items: center; gap: 6px;">
                <span style="display: inline-block; width: 16px; height: 16px; border: 3px solid #1565c0;
                    border-radius: 3px; background: #e3f2fd;"></span>
                <strong style="color: #1565c0;">Blue</strong> = LLM Observed (beyond Scanner)
            </span>
        </div>
    </div>
    """


def _render_screen_carousel(screen_indices: List[int],
                             screenshots: List[Dict],
                             issues_by_screen: Dict[int, List[Dict]]) -> str:
    """Render the screenshot carousel with issue overlays."""
    if not screen_indices:
        return ""

    # Thumbnail row
    html = '<div style="padding: 1rem; border-bottom: 1px solid var(--border-color); overflow-x: auto;">'
    html += '<div style="display: flex; gap: 8px; min-width: max-content;">'

    for idx in screen_indices:
        screenshot_path = ""
        if 0 < idx <= len(screenshots):
            s = screenshots[idx - 1]
            screenshot_path = s.get("path", "")

        issue_count = len(issues_by_screen.get(idx, []))
        active_class = "scanner-thumb-active" if idx == screen_indices[0] else ""
        fname = os.path.basename(screenshot_path) if screenshot_path else f"Screen {idx}"

        html += f"""
        <div class="scanner-thumb {active_class}" onclick="selectScannerScreen({idx})"
             data-screen="{idx}" title="Screen {idx}: {issue_count} issues">
            <div style="position: relative; width: 60px; height: 100px; background: #f0f0f0;
                border-radius: 4px; overflow: hidden; border: 2px solid transparent;"
                class="scanner-thumb-border" data-screen="{idx}">
                <img src="{_esc(screenshot_path.replace(chr(92), '/')) if screenshot_path else ''}" style="width: 100%; height: 100%; object-fit: cover;"
                     onerror="this.style.display='none'" alt="Screen {idx}">
                <span style="position: absolute; top: 2px; right: 2px; background: #e65100;
                    color: white; border-radius: 50%; width: 20px; height: 20px;
                    display: flex; align-items: center; justify-content: center;
                    font-size: 0.7rem; font-weight: 700;">{issue_count}</span>
            </div>
            <div style="font-size: 0.7rem; text-align: center; color: var(--text-secondary);
                margin-top: 4px;">Screen {idx}</div>
        </div>
        """

    html += '</div></div>'

    # Main screenshot + overlay panels (one per screen, hidden except first)
    for idx in screen_indices:
        screenshot_path = ""
        if 0 < idx <= len(screenshots):
            s = screenshots[idx - 1]
            screenshot_path = s.get("path", "")

        fname = os.path.basename(screenshot_path) if screenshot_path else ""
        display = "block" if idx == screen_indices[0] else "none"
        issues = issues_by_screen.get(idx, [])

        html += f'<div class="scanner-screen-panel" data-screen="{idx}" style="display: {display}; padding: 1.5rem;">'

        # Screenshot with overlays
        html += f"""
        <div style="display: flex; gap: 2rem; flex-wrap: wrap;">
            <div style="position: relative; flex: 0 0 auto; width: 270px; height: 480px;
                background: #f0f0f0; border-radius: 8px; overflow: hidden;
                border: 1px solid var(--border-color);">
                <img src="{_esc(screenshot_path.replace(chr(92), '/')) if screenshot_path else ''}" style="width: 100%; height: 100%; object-fit: contain;"
                     onerror="this.style.display='none'" alt="Screen {idx}">
        """

        screen_w, screen_h = 1080, 2400  # Modern Android default
        if screenshot_path and os.path.exists(screenshot_path):
            try:
                from PIL import Image
                img = Image.open(screenshot_path)
                screen_w, screen_h = img.size
            except Exception:
                pass

        container_w, container_h = 270, 480
        image_aspect = screen_w / max(screen_h, 1)
        container_aspect = container_w / container_h

        if image_aspect > container_aspect:
            rendered_w = container_w
            rendered_h = container_w / image_aspect
            offset_left = 0
            offset_top = (container_h - rendered_h) / 2
        else:
            rendered_h = container_h
            rendered_w = container_h * image_aspect
            offset_left = (container_w - rendered_w) / 2
            offset_top = 0

        # Inner overlay container positioned exactly over the rendered image area
        html += f"""
                <div style="position: absolute; left: {offset_left:.1f}px; top: {offset_top:.1f}px;
                    width: {rendered_w:.1f}px; height: {rendered_h:.1f}px; pointer-events: none;">
        """

        # Add rectangle overlays for issues with bounds - INTERACTABLE like Google Scanner
        for j, issue in enumerate(issues):
            bounds = issue.get("bounds", "")
            if bounds and "[" in bounds:
                # Color based on source and LLM verification verdict
                source = issue.get("source", "algorithmic")
                verdict = issue.get("llm_verdict", "unverified")
                if source == "llm_observed":
                    color = "#1565c0"   # Blue — LLM-observed
                elif verdict == "confirmed":
                    color = "#2e7d32"   # Green — verified
                elif verdict == "downgraded":
                    color = "#f57f17"   # Amber — downgraded
                else:
                    color = "#e65100"   # Orange — unverified
                overlay_id = f"scanner-overlay-{idx}-{j}"
                card_id = f"scanner-card-{idx}-{j}"
                try:
                    parts = bounds.replace("][", ",").strip("[]").split(",")
                    if len(parts) == 4:
                        x1, y1, x2, y2 = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
                        left_pct = (x1 / screen_w) * 100
                        top_pct = (y1 / screen_h) * 100
                        width_pct = ((x2 - x1) / screen_w) * 100
                        height_pct = ((y2 - y1) / screen_h) * 100
                        html += f"""
                    <div id="{overlay_id}" class="scanner-overlay"
                        data-card="{card_id}" data-screen="{idx}" data-issue="{j}"
                        onclick="scannerHighlightIssue({idx}, {j})"
                        style="position: absolute; left: {left_pct:.1f}%; top: {top_pct:.1f}%;
                        width: {width_pct:.1f}%; height: {height_pct:.1f}%;
                        border: 2px solid {color}; border-radius: 3px;
                        cursor: pointer; z-index: 10; pointer-events: auto;
                        transition: box-shadow 0.2s, border-width 0.2s;">
                        <span style="position: absolute; top: -10px; left: -10px;
                            background: {color}; color: white; border-radius: 50%;
                            width: 18px; height: 18px; display: flex; align-items: center;
                            justify-content: center; font-size: 0.65rem; font-weight: 700;">
                            {j + 1}
                        </span>
                    </div>
                        """
                except (ValueError, IndexError):
                    pass

        html += '</div>'  # Close inner overlay container
        html += '</div>'  # Close screenshot container

        # Issue suggestion cards - with IDs for bidirectional highlight
        html += '<div style="flex: 1; min-width: 300px; max-height: 480px; overflow-y: auto;">'
        for j, issue in enumerate(issues):
            card_id = f"scanner-card-{idx}-{j}"
            overlay_id = f"scanner-overlay-{idx}-{j}"
            html += _render_suggestion_card(issue, j + 1, card_id=card_id,
                                            overlay_id=overlay_id, screen_idx=idx, issue_idx=j)
        html += '</div>'

        html += '</div>'  # Close flex container
        html += '</div>'  # Close scanner-screen-panel

    return html


def _get_check_icon(check_class: str) -> str:
    """Return an SVG icon for a given check class, mimicking Google Scanner category icons."""
    icons = {
        "TouchTargetSizeCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M9 11.24V7.5a2.5 2.5 0 015 0v3.74c1.21-.81 2-2.18 2-3.74C16 4.46 13.54 2 10.5 2S5 4.46 5 7.5c0 1.56.79 2.93 2 3.74zM18.84 15.87l-4.54-2.26a.99.99 0 00-.45-.11H13v-6a1.5 1.5 0 00-3 0v10.74l-3.43-.72a.992.992 0 00-.84.24l-.74.74 4.2 4.2c.28.28.65.44 1.04.44h6.79c.75 0 1.33-.55 1.44-1.28l.75-5.27c.01-.07.02-.14.02-.2 0-.62-.38-1.16-.92-1.38z"/></svg>',
        "SpeakableTextPresentCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm0 14H6l-2 2V4h16v12z"/></svg>',
        "TextContrastCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M12 2C6.49 2 2 6.49 2 12s4.49 10 10 10 10-4.49 10-10S17.51 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8zm-2-3.5l6-4.5-6-4.5v9z"/></svg>',
        "ImageContrastCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M21 19V5c0-1.1-.9-2-2-2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2zM8.5 13.5l2.5 3.01L14.5 12l4.5 6H5l3.5-4.5z"/></svg>',
        "DuplicateSpeakableTextCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M16 1H4c-1.1 0-2 .9-2 2v14h2V3h12V1zm3 4H8c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h11c1.1 0 2-.9 2-2V7c0-1.1-.9-2-2-2zm0 16H8V7h11v14z"/></svg>',
        "EditableContentDescCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zM20.71 7.04a1.003 1.003 0 000-1.42l-2.34-2.34a1.003 1.003 0 00-1.42 0l-1.83 1.83 3.75 3.75 1.84-1.82z"/></svg>',
        "DuplicateClickableBoundsCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M3 5h2V3c-1.1 0-2 .9-2 2zm0 8h2v-2H3v2zm4 8h2v-2H7v2zM3 9h2V7H3v2zm10-6h-2v2h2V3zm6 0v2h2c0-1.1-.9-2-2-2zM5 21v-2H3c0 1.1.9 2 2 2zm-2-4h2v-2H3v2zM9 3H7v2h2V3zm2 18h2v-2h-2v2zm8-8h2v-2h-2v2zm0 8c1.1 0 2-.9 2-2h-2v2zm0-12h2V7h-2v2zm0 8h2v-2h-2v2zm-4 4h2v-2h-2v2zm0-16h2V3h-2v2z"/></svg>',
        "ClassNameCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M9.4 16.6L4.8 12l4.6-4.6L8 6l-6 6 6 6 1.4-1.4zm5.2 0l4.6-4.6-4.6-4.6L16 6l6 6-6 6-1.4-1.4z"/></svg>',
        "RedundantDescriptionCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/></svg>',
        "TextSizeCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M9 4v3h5v12h3V7h5V4H9zm-6 8h3v7h3v-7h3V9H3v3z"/></svg>',
        "LinkPurposeUnclearCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M3.9 12c0-1.71 1.39-3.1 3.1-3.1h4V7H7c-2.76 0-5 2.24-5 5s2.24 5 5 5h4v-1.9H7c-1.71 0-3.1-1.39-3.1-3.1zM8 13h8v-2H8v2zm9-6h-4v1.9h4c1.71 0 3.1 1.39 3.1 3.1s-1.39 3.1-3.1 3.1h-4V17h4c2.76 0 5-2.24 5-5s-2.24-5-5-5z"/></svg>',
        "TraversalOrderCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M12 5.83L15.17 9l1.41-1.41L12 3 7.41 7.59 8.83 9 12 5.83zm0 12.34L8.83 15l-1.41 1.41L12 21l4.59-4.59L15.17 15 12 18.17z"/></svg>',
        "UnexposedTextCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M12 7c2.76 0 5 2.24 5 5 0 .65-.13 1.26-.36 1.83l2.92 2.92c1.51-1.26 2.7-2.89 3.43-4.75-1.73-4.39-6-7.5-11-7.5-1.4 0-2.74.25-3.98.7l2.16 2.16C10.74 7.13 11.35 7 12 7zM2 4.27l2.28 2.28.46.46A11.804 11.804 0 001 12c1.73 4.39 6 7.5 11 7.5 1.55 0 3.03-.3 4.38-.84l.42.42L19.73 22 21 20.73 3.27 3 2 4.27zM7.53 9.8l1.55 1.55c-.05.21-.08.43-.08.65 0 1.66 1.34 3 3 3 .22 0 .44-.03.65-.08l1.55 1.55c-.67.33-1.41.53-2.2.53-2.76 0-5-2.24-5-5 0-.79.2-1.53.53-2.2zm4.31-.78l3.15 3.15.02-.16c0-1.66-1.34-3-3-3l-.17.01z"/></svg>',
        "ClickableSpanCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M17 7h-4v2h4c1.65 0 3 1.35 3 3s-1.35 3-3 3h-4v2h4c2.76 0 5-2.24 5-5s-2.24-5-5-5zm-6 8H7c-1.65 0-3-1.35-3-3s1.35-3 3-3h4V7H7c-2.76 0-5 2.24-5 5s2.24 5 5 5h4v-2zm-3-4h8v2H8z"/></svg>',
        "ItemTypeLabelCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M21.41 11.58l-9-9C12.05 2.22 11.55 2 11 2H4c-1.1 0-2 .9-2 2v7c0 .55.22 1.05.59 1.42l9 9c.36.36.86.58 1.41.58.55 0 1.05-.22 1.41-.59l7-7c.37-.36.59-.86.59-1.41 0-.55-.23-1.06-.59-1.42zM5.5 7C4.67 7 4 6.33 4 5.5S4.67 4 5.5 4 7 4.67 7 5.5 6.33 7 5.5 7z"/></svg>',
        "TextTruncationCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M4 9h16v2H4V9zm0 4h10v2H4v-2z"/></svg>',
        "ColorOnlyInfoCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M12 3c-4.97 0-9 4.03-9 9s4.03 9 9 9c.83 0 1.5-.67 1.5-1.5 0-.39-.15-.74-.39-1.01-.23-.26-.38-.61-.38-.99 0-.83.67-1.5 1.5-1.5H16c2.76 0 5-2.24 5-5 0-4.42-4.03-8-9-8zm-5.5 9c-.83 0-1.5-.67-1.5-1.5S5.67 9 6.5 9 8 9.67 8 10.5 7.33 12 6.5 12zm3-4C8.67 8 8 7.33 8 6.5S8.67 5 9.5 5s1.5.67 1.5 1.5S10.33 8 9.5 8zm5 0c-.83 0-1.5-.67-1.5-1.5S13.67 5 14.5 5s1.5.67 1.5 1.5S15.33 8 14.5 8zm3 4c-.83 0-1.5-.67-1.5-1.5S16.67 9 17.5 9s1.5.67 1.5 1.5-.67 1.5-1.5 1.5z"/></svg>',
        "LabelQualityCheck": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/></svg>',
    }
    return icons.get(check_class, '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" style="width:18px;height:18px;flex-shrink:0;"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z"/></svg>')


def _get_fix_suggestion(check_class: str, issue: Dict) -> str:
    """Return a fix suggestion string for a given check class."""
    suggestions = {
        "TouchTargetSizeCheck": (
            "Increase the touch target size to at least 48x48dp. You can use padding "
            "or android:minWidth/android:minHeight attributes to enlarge the clickable "
            "area without changing the visual size of the element."
        ),
        "SpeakableTextPresentCheck": (
            "Add a content description (android:contentDescription) to this element "
            "so screen readers like TalkBack can announce it. For decorative elements, "
            "set android:importantForAccessibility=\"no\"."
        ),
        "TextContrastCheck": (
            "Increase the contrast ratio between text and background to at least 4.5:1 "
            "for normal text or 3.0:1 for large text (18sp+). Consider darkening the "
            "text colour or lightening the background."
        ),
        "ImageContrastCheck": (
            "Increase the contrast ratio for this non-text element to at least 3.0:1 "
            "against its adjacent colour. This applies to UI components and graphical "
            "objects per WCAG 1.4.11."
        ),
        "DuplicateSpeakableTextCheck": (
            "Ensure each interactive element has a unique content description. "
            "Duplicate labels confuse screen reader users who navigate by element list. "
            "Add context to distinguish elements (e.g. 'Play music' vs 'Play video')."
        ),
        "EditableContentDescCheck": (
            "Remove the content description from this editable field and use a visible "
            "label or android:hint instead. Content descriptions on EditText fields "
            "override the user-entered text for screen readers."
        ),
        "DuplicateClickableBoundsCheck": (
            "Separate the overlapping clickable areas so each has its own distinct "
            "touch target. Overlapping targets can cause users to tap the wrong element."
        ),
        "ClassNameCheck": (
            "Use standard Android widget classes (e.g. Button, ImageButton, CheckBox) "
            "instead of custom views for interactive elements, or set "
            "android:accessibilityClassName to a standard class name."
        ),
        "RedundantDescriptionCheck": (
            "Replace the content description with one that describes the element's "
            "purpose rather than repeating its type or text. For example, use "
            "'Submit form' instead of 'Button' for a submit button."
        ),
        "TextSizeCheck": (
            "Ensure text is at least 12sp for body text and 14sp for interactive labels. "
            "Use sp units (not dp or px) so text respects the user's font size preference."
        ),
        "LinkPurposeUnclearCheck": (
            "Replace generic link text like 'Click here' or 'Learn more' with descriptive "
            "text that explains where the link goes, e.g. 'View privacy policy'."
        ),
        "TraversalOrderCheck": (
            "Set android:accessibilityTraversalBefore/After attributes to ensure a logical "
            "focus order, or restructure the layout so the visual order matches the DOM order."
        ),
        "UnexposedTextCheck": (
            "Ensure all visible text is included in the accessibility tree. If text is "
            "rendered via custom drawing or image, provide an equivalent content description."
        ),
        "ClickableSpanCheck": (
            "Ensure ClickableSpans are accessible by also making them focusable and providing "
            "a URLSpan or ensuring keyboard/switch users can activate them."
        ),
        "ItemTypeLabelCheck": (
            "Remove the item type word (e.g., 'button', 'tab') from the content description. "
            "Screen readers like TalkBack automatically announce the element's role, so including "
            "it in the label causes redundant announcements (e.g., 'Submit button, button')."
        ),
        "TextTruncationCheck": (
            "Ensure text containers can grow to accommodate the full text content. "
            "Use wrap_content or flexible layouts to prevent truncation."
        ),
        "ColorOnlyInfoCheck": (
            "Add a non-colour indicator (icon, text label, pattern) alongside colour to convey "
            "the information. Users with colour vision deficiency may not perceive the distinction."
        ),
        "LabelQualityCheck": (
            "Replace the meaningless content description with one that describes the element's "
            "purpose for screen reader users. Avoid filenames, class names, or UUIDs."
        ),
    }
    return suggestions.get(check_class, "Review this element for accessibility compliance.")


def _render_suggestion_card(issue: Dict, number: int, card_id: str = "",
                            overlay_id: str = "", screen_idx: int = 0,
                            issue_idx: int = 0) -> str:
    """Render a single suggestion card (orange or blue border) with expandable fix detail.

    When card_id/overlay_id are provided, the card is clickable and bidirectionally
    linked to the rectangle overlay on the screenshot (like Google Scanner).
    """
    source = issue.get("source", "algorithmic")
    verdict = issue.get("llm_verdict", "unverified")

    if source == "llm_observed":
        border_color = "#1565c0"   # Blue — LLM-observed
        bg_color = "#e3f2fd"
        badge_text = "LLM Observed"
        badge_bg = "#1565c0"
    elif verdict == "confirmed":
        border_color = "#2e7d32"   # Green — verified
        bg_color = "#e8f5e9"
        badge_text = "Verified"
        badge_bg = "#2e7d32"
    elif verdict == "downgraded":
        border_color = "#f57f17"   # Amber — downgraded
        bg_color = "#fff8e1"
        badge_text = "Downgraded"
        badge_bg = "#f57f17"
    else:
        border_color = "#e65100"   # Orange — unverified
        bg_color = "#fff3e0"
        badge_text = "Unverified"
        badge_bg = "#e65100"

    severity = issue.get("severity", "WARNING")
    sev_color = {"ERROR": "#d32f2f", "WARNING": "#f57c00", "INFO": "#1976d2"}.get(severity, "#757575")
    # "ERROR" reads as a software crash; these are failing accessibility checks.
    sev_label = {"ERROR": "FAIL"}.get(severity, severity)

    check_class = issue.get("check_class", issue.get("type", ""))
    wcag = issue.get("wcag_criterion", ATF_TO_WCAG.get(check_class, ""))
    element = issue.get("element", issue.get("element_description", ""))
    message = issue.get("message", issue.get("description", ""))

    # Human-readable check title
    check_titles = {
        "TouchTargetSizeCheck": "Touch Target Size",
        "SpeakableTextPresentCheck": "Missing Content Description",
        "TextContrastCheck": "Text Contrast",
        "ImageContrastCheck": "Image Contrast",
        "DuplicateSpeakableTextCheck": "Duplicate Accessibility Label",
        "EditableContentDescCheck": "Editable Field Content Description",
        "DuplicateClickableBoundsCheck": "Overlapping Clickable Areas",
        "ClassNameCheck": "Non-Standard Class Name",
        "RedundantDescriptionCheck": "Redundant Description",
        "TextSizeCheck": "Text Size",
        "LinkPurposeUnclearCheck": "Link Purpose Unclear",
        "TraversalOrderCheck": "Focus/Traversal Order",
        "UnexposedTextCheck": "Unexposed Text",
        "ClickableSpanCheck": "Clickable Span Accessibility",
        "ItemTypeLabelCheck": "Item Type Label",
        "LinkPurposeUnclearCheck": "Link Purpose Unclear",
        "TextTruncationCheck": "Text Truncation",
        "ColorOnlyInfoCheck": "Color-Only Information",
        "UnexposedTextCheck": "Unexposed Text",
        "TraversalOrderCheck": "Focus/Traversal Order",
        "LabelQualityCheck": "Label Quality",
    }
    title = check_titles.get(check_class, check_class or "Accessibility Issue")
    icon = _get_check_icon(check_class)
    fix = _get_fix_suggestion(check_class, issue)

    # Interactive attributes for bidirectional highlight
    id_attr = f'id="{card_id}"' if card_id else ""
    click_attr = (f'onclick="scannerHighlightIssue({screen_idx}, {issue_idx})"'
                  if card_id else "")
    cursor = "cursor: pointer;" if card_id else ""
    data_attrs = (f'data-overlay="{overlay_id}" data-screen="{screen_idx}" '
                  f'data-issue="{issue_idx}" class="scanner-card"') if card_id else ""

    return f"""
    <div {id_attr} {data_attrs} style="border-left: 4px solid {border_color}; background: {bg_color};
        border-radius: 0 8px 8px 0; padding: 1rem; margin-bottom: 0.75rem;
        font-size: 0.9rem; {cursor} transition: box-shadow 0.2s;"
        {click_attr}>
        <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 0.5rem;">
            <span style="background: {border_color}; color: white; border-radius: 50%;
                width: 22px; height: 22px; display: flex; align-items: center;
                justify-content: center; font-size: 0.75rem; font-weight: 700;
                flex-shrink: 0;">{number}</span>
            <span style="color: {border_color};">{icon}</span>
            <strong style="color: var(--text-primary);">{_esc(title)}</strong>
            <span style="display: inline-block; padding: 1px 8px; border-radius: 4px;
                font-size: 0.7rem; font-weight: 600; color: white;
                background: {badge_bg}; margin-left: auto;">{badge_text}</span>
            <span style="display: inline-block; padding: 1px 8px; border-radius: 4px;
                font-size: 0.7rem; font-weight: 600; color: white;
                background: {sev_color};">{_esc(sev_label)}</span>
        </div>
        <div style="color: var(--text-secondary); margin-bottom: 0.4rem;">
            <strong>Element:</strong> {_esc(str(element)[:100])}
        </div>
        <div style="color: var(--text-primary);">
            {_esc(str(message)[:300])}
        </div>
        {f'<div style="color: var(--text-subtle); font-size: 0.8rem; margin-top: 0.4rem;">WCAG: {_esc(wcag)}</div>' if wcag else ''}
        <details style="margin-top: 0.5rem;" onclick="event.stopPropagation();">
            <summary style="cursor: pointer; font-size: 0.8rem; color: {border_color};
                font-weight: 600; user-select: none;">
                Show fix suggestion
            </summary>
            <div style="margin-top: 0.4rem; padding: 0.6rem; background: rgba(255,255,255,0.6);
                border-radius: 6px; font-size: 0.85rem; color: var(--text-primary); line-height: 1.5;">
                {_esc(fix)}
            </div>
        </details>
    </div>
    """


def _render_category_view(issues_by_category: Dict[str, List[Dict]]) -> str:
    """Render the 'View by Category' panel."""
    # Reuse the same check_titles from _render_suggestion_card
    check_titles = {
        "TouchTargetSizeCheck": "Touch Target Size",
        "SpeakableTextPresentCheck": "Missing Content Description",
        "TextContrastCheck": "Text Contrast",
        "ImageContrastCheck": "Image Contrast",
        "DuplicateSpeakableTextCheck": "Duplicate Accessibility Label",
        "EditableContentDescCheck": "Editable Field Content Description",
        "DuplicateClickableBoundsCheck": "Overlapping Clickable Areas",
        "ClassNameCheck": "Non-Standard Class Name",
        "RedundantDescriptionCheck": "Redundant Description",
        "TextSizeCheck": "Text Size",
        "LinkPurposeUnclearCheck": "Link Purpose Unclear",
        "TraversalOrderCheck": "Focus/Traversal Order",
        "UnexposedTextCheck": "Unexposed Text",
        "ClickableSpanCheck": "Clickable Span Accessibility",
    }

    html = ""
    for cat, issues in sorted(issues_by_category.items(), key=lambda x: -len(x[1])):
        cat_title = check_titles.get(cat, cat)
        verified = sum(1 for i in issues if i.get("llm_verdict") == "confirmed")
        unverified = sum(1 for i in issues if i.get("llm_verdict", "unverified") == "unverified")
        downgraded = sum(1 for i in issues if i.get("llm_verdict") == "downgraded")
        wcag = issues[0].get("wcag_criterion", ATF_TO_WCAG.get(cat, "")) if issues else ""
        icon = _get_check_icon(cat)

        # Category header badge colours
        verified_badge = (f'<span style="display:inline-block;padding:1px 6px;border-radius:4px;'
                          f'font-size:0.7rem;font-weight:600;color:white;background:#2e7d32;">'
                          f'{verified} verified</span>') if verified else ""
        unverified_badge = (f'<span style="display:inline-block;padding:1px 6px;border-radius:4px;'
                            f'font-size:0.7rem;font-weight:600;color:white;background:#e65100;">'
                            f'{unverified} unverified</span>') if unverified else ""
        downgraded_badge = (f'<span style="display:inline-block;padding:1px 6px;border-radius:4px;'
                            f'font-size:0.7rem;font-weight:600;color:white;background:#f57f17;">'
                            f'{downgraded} downgraded</span>') if downgraded else ""

        html += f"""
        <div style="margin-bottom: 1.5rem;">
            <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 0.75rem; flex-wrap: wrap;">
                <span style="color: var(--accent-text-medium);">{icon}</span>
                <h4 style="margin: 0; color: var(--accent-text-dark);">{_esc(cat_title)}</h4>
                <span style="background: var(--border-color); padding: 1px 8px;
                    border-radius: 12px; font-size: 0.8rem; font-weight: 600;">
                    {len(issues)} issue{'s' if len(issues) != 1 else ''}
                </span>
                {verified_badge} {unverified_badge} {downgraded_badge}
                {f'<span style="font-size: 0.8rem; color: var(--text-subtle);">WCAG: {_esc(wcag)}</span>' if wcag else ''}
            </div>
        """

        for j, issue in enumerate(issues):
            html += _render_suggestion_card(issue, j + 1)

        html += '</div>'

    return html


def _render_scanner_script(screen_indices: List[int]) -> str:
    """Render JavaScript for carousel and view toggle interactivity."""
    first_screen = screen_indices[0] if screen_indices else 0

    return f"""
    <style>
        .scanner-toggle-btn {{
            flex: 1;
            padding: 0.75rem;
            border: none;
            background: var(--report-bg);
            color: var(--text-secondary);
            font-weight: 500;
            cursor: pointer;
            transition: all 0.2s;
            font-size: 0.9rem;
        }}
        .scanner-toggle-btn:hover {{
            background: var(--accent-bg-light);
        }}
        .scanner-toggle-btn.active {{
            color: var(--accent-text-medium);
            border-bottom: 3px solid var(--accent-text-medium);
            font-weight: 600;
        }}
        .scanner-thumb {{
            cursor: pointer;
            /* Border colour provides the hover cue. */
            transition: border-color var(--duration-fast);
        }}
        .scanner-thumb-active .scanner-thumb-border,
        .scanner-thumb:hover .scanner-thumb-border {{
            border-color: var(--accent-text-medium) !important;
        }}
        /* Overlay rectangle hover/active states — like Google Scanner */
        .scanner-overlay {{
            transition: box-shadow var(--duration-fast), border-width var(--duration-fast);
        }}
        .scanner-overlay:hover {{
            box-shadow: 0 0 0 3px rgba(0,0,0,0.15);
            border-width: 3px;
        }}
        .scanner-overlay.scanner-highlight {{
            box-shadow: 0 0 0 4px rgba(0,0,0,0.25);
            border-width: 3px;
            animation: scannerPulse 0.6s ease-out;
        }}
        /* Card highlight state */
        .scanner-card.scanner-highlight {{
            box-shadow: 0 0 0 3px rgba(0,0,0,0.15);
            animation: scannerPulse 0.6s ease-out;
        }}
        @keyframes scannerPulse {{
            0% {{ box-shadow: 0 0 0 6px rgba(0,0,0,0.3); }}
            100% {{ box-shadow: 0 0 0 3px rgba(0,0,0,0.15); }}
        }}
    </style>
    <script>
        function selectScannerScreen(idx) {{
            // Hide all panels
            document.querySelectorAll('.scanner-screen-panel').forEach(function(p) {{
                p.style.display = 'none';
            }});
            // Show selected
            var panel = document.querySelector('.scanner-screen-panel[data-screen="' + idx + '"]');
            if (panel) panel.style.display = 'block';

            // Update thumbnail active state
            document.querySelectorAll('.scanner-thumb').forEach(function(t) {{
                t.classList.remove('scanner-thumb-active');
            }});
            document.querySelectorAll('.scanner-thumb-border').forEach(function(b) {{
                b.style.borderColor = 'transparent';
            }});
            var thumb = document.querySelector('.scanner-thumb[data-screen="' + idx + '"]');
            if (thumb) {{
                thumb.classList.add('scanner-thumb-active');
                var border = thumb.querySelector('.scanner-thumb-border');
                if (border) border.style.borderColor = 'var(--accent-text-medium)';
            }}
        }}

        /**
         * Bidirectional highlight: clicking a rectangle overlay highlights the
         * corresponding suggestion card (scrolls it into view), and clicking
         * a suggestion card highlights the corresponding rectangle overlay.
         * Mirrors Google Accessibility Scanner's interactive behaviour.
         */
        function scannerHighlightIssue(screenIdx, issueIdx) {{
            // Clear all existing highlights
            document.querySelectorAll('.scanner-highlight').forEach(function(el) {{
                el.classList.remove('scanner-highlight');
            }});

            // Highlight the overlay rectangle
            var overlay = document.getElementById('scanner-overlay-' + screenIdx + '-' + issueIdx);
            if (overlay) {{
                overlay.classList.add('scanner-highlight');
            }}

            // Highlight the suggestion card and scroll it into view
            var card = document.getElementById('scanner-card-' + screenIdx + '-' + issueIdx);
            if (card) {{
                card.classList.add('scanner-highlight');
                card.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});
            }}

            // Auto-clear highlight after 3 seconds
            setTimeout(function() {{
                if (overlay) overlay.classList.remove('scanner-highlight');
                if (card) card.classList.remove('scanner-highlight');
            }}, 3000);
        }}

        function toggleScannerView(view) {{
            var screenView = document.getElementById('scanner-screen-view');
            var categoryView = document.getElementById('scanner-category-view');
            var screenBtn = document.getElementById('scanner-view-screen');
            var categoryBtn = document.getElementById('scanner-view-category');

            if (view === 'screen') {{
                screenView.style.display = 'block';
                categoryView.style.display = 'none';
                screenBtn.classList.add('active');
                categoryBtn.classList.remove('active');
            }} else {{
                screenView.style.display = 'none';
                categoryView.style.display = 'block';
                screenBtn.classList.remove('active');
                categoryBtn.classList.add('active');
            }}
        }}

        // Initialize first screen
        document.addEventListener('DOMContentLoaded', function() {{
            selectScannerScreen({first_screen});
        }});
    </script>
    """
