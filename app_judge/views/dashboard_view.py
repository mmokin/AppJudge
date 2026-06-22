#!/usr/bin/env python3
"""Shared dashboard layout for App Judge reports."""

def get_dashboard_layout(app_name, feedback_html=None, has_scanner_comparison=False):
    # Cache-bust CSS links when a report is regenerated under the same filename.
    import time
    _cb = f"?v={int(time.time())}"
    """
    Generate the main dashboard layout html.

    Args:
        app_name: Name of the app being analysed
        feedback_html: Pre-generated feedback HTML content (unused, kept for API compat)
        has_scanner_comparison: Whether scanner data exists for this run. The
            tab is always rendered; when ``False`` it displays an empty state.

    Returns:
        str: HTML for the dashboard layout
    """
    # Scanner Comparison nav item and tab panel are always rendered - see
    # the has_scanner_comparison docstring for rationale. The view handles
    # the empty-state when comparison_results is missing.
    scanner_nav_item = """
                <li class="nav-item" data-tab="scanner-comparison">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4" />
                    </svg>
                    Scanner Comparison
                </li>"""
    scanner_tab_panel = """
                <!-- Scanner Comparison Tab -->
                <div id="scanner-comparison" class="tab-panel inactive-tab">
                    <!-- Content will be inserted here -->
                </div>
"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>App Judge - Mobile App Quality Assessment Report</title>
    <link href="css/style.css{_cb}" rel="stylesheet" type="text/css" />
    <link href="css/dashboard.css{_cb}" rel="stylesheet" type="text/css" />
    <link href="css/navigation.css{_cb}" rel="stylesheet" type="text/css" />
    <link href="stylesheets/vis.min.css" rel="stylesheet" type="text/css" />
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.js"></script>
</head>
<body>
    <div class="layout-container">
        <!-- Sidebar -->
        <aside class="sidebar">
            <div class="sidebar-logo">
                <!--
                    Logo swap point: drop a real asset into
                    app_judge/views/assets/logo.svg (or .png) and add one
                    entry to required_resources['files'] in report_generator.py
                    mapping to 'assets/logo.svg'. No CSS edit needed — the
                    onerror fallback reveals the text placeholder if the
                    asset is missing.
                -->
                <div class="app-logo">
                    <img src="assets/logo.png" alt="App Judge"
                         onerror="this.remove(); this.parentElement.classList.add('no-logo');"/>
                    <span class="logo-placeholder">App Judge</span>
                </div>
            </div>

            <ul class="nav-menu">
                <li class="nav-item active" data-tab="quality-score">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    Quality Score
                </li>
                <li class="nav-item" data-tab="visual-design">
                    <!-- Heroicons v2 outline "paint-brush" — mirrors the solid paint-brush
                         used in the Quality Score mini-card so the same symbol reads in both places. -->
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9.53 16.122a3 3 0 00-5.78 1.128 2.25 2.25 0 01-2.4 2.245 4.5 4.5 0 008.4-2.245c0-.399-.078-.78-.22-1.128zm0 0a15.998 15.998 0 003.388-1.62m-5.043-.025a15.994 15.994 0 011.622-3.395m3.42 3.42a15.995 15.995 0 004.764-4.648l3.876-5.814a1.151 1.151 0 00-1.597-1.597L14.146 6.32a15.996 15.996 0 00-4.649 4.763m3.42 3.42a6.776 6.776 0 00-3.42-3.42" />
                    </svg>
                    Visual Design
                </li>
                <li class="nav-item" data-tab="navigation-assessment">
                    <!-- Heroicons v2 "map" — semantic fit for navigation / wayfinding -->
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 6.75V15m6-6v8.25m.503 3.498l4.875-2.437c.381-.19.622-.58.622-1.006V4.82c0-.836-.88-1.38-1.628-1.006l-4.869 2.434c-.317.159-.69.159-1.007 0L9.503 3.82a1.125 1.125 0 00-1.008 0L3.622 6.254a1.125 1.125 0 00-.622 1.006v10.257c0 .836.88 1.38 1.628 1.006l4.869-2.434a1.125 1.125 0 011.007 0l4.994 2.497c.317.158.69.158 1.007 0z" />
                    </svg>
                    Navigation
                </li>
                <li class="nav-item" data-tab="accessibility">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                    </svg>
                    Accessibility
                </li>
                <li class="nav-item" data-tab="content-quality">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                    </svg>
                    Content Quality
                </li>
                <li class="nav-item" data-tab="exploration-metrics">
                    <!-- Heroicons v2 outline "cursor-arrow-rays" — a
                         cursor with radiating tap lines. Represents
                         DroidBot's autonomous navigation + interaction
                         with the app, which is what this tab's metrics
                         describe. -->
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15.042 21.672L13.684 16.6m0 0l-2.51 2.225.569-9.47 5.227 7.917-3.286-.672zM12 2.25V4.5m5.834.166l-1.591 1.591M20.25 10.5H18M7.757 14.743l-1.59 1.59M6 10.5H3.75m4.007-4.243l-1.59-1.59" />
                    </svg>
                    Exploration Metrics
                </li>{scanner_nav_item}
                <li class="nav-item" data-tab="scores-explanation">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    What the Scores Mean
                </li>
                <li class="nav-item" data-tab="playstore-comparison">
                    <!-- Heroicons v2 "play" — a play triangle, on-brand with the
                         Google Play Store's iconic triangle-play glyph while
                         staying within the monochrome stroke style. -->
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5.25 5.653c0-.856.917-1.398 1.667-.986l11.54 6.347a1.125 1.125 0 010 1.972l-11.54 6.347a1.125 1.125 0 01-1.667-.986V5.653z" />
                    </svg>
                    Play Store
                </li>
            </ul>
        </aside>

        <!-- Main Content -->
        <main class="content-wrapper">
            <div class="header">
                <h1 class="header-title">{app_name} Assessment Dashboard</h1>
                <div class="header-actions">
                    <span class="tooltip">
                        <!-- Generation date will be inserted by JavaScript -->
                    </span>
                </div>
            </div>

            <!-- Tab Content -->
            <div class="tab-content">
                <!-- Quality Score Tab -->
                <div id="quality-score" class="tab-panel">
                    <!-- Content will be inserted here -->
                </div>

                <!-- Visual Design Tab -->
                <div id="visual-design" class="tab-panel inactive-tab">
                    <!-- Content will be inserted here -->
                </div>

                <!-- Navigation Assessment Tab -->
                <div id="navigation-assessment" class="tab-panel inactive-tab">
                    <!-- Content will be inserted here -->
                </div>

                <!-- Accessibility Tab -->
                <div id="accessibility" class="tab-panel inactive-tab">
                    <!-- Content will be inserted here -->
                </div>

                <!-- Content Quality Tab -->
                <div id="content-quality" class="tab-panel inactive-tab">
                    <!-- Content will be inserted here -->
                </div>

                <!-- Exploration Metrics Tab -->
                <div id="exploration-metrics" class="tab-panel inactive-tab">
                    <!-- Content will be inserted here -->
                </div>
{scanner_tab_panel}
                <!-- Play Store Comparison Tab -->
                <div id="playstore-comparison" class="tab-panel inactive-tab">
                    <!-- Content will be inserted here -->
                </div>

                <!-- What the Scores Mean Tab -->
                <div id="scores-explanation" class="tab-panel inactive-tab">
                    <!-- Content will be inserted here -->
                </div>
            </div>

            <footer class="footer">
                <p><strong>Disclaimer:</strong> This report is generated using automated analysis and research-backed principles but is not a substitute for professional UX evaluation.</p>
            </footer>
        </main>
    </div>

    <!-- Lightbox: dims the page and shows an enlarged screenshot when a
         thumbnail elsewhere (e.g. Palette Outliers) is clicked. Hidden by
         default; ``.open`` toggles visibility. Close via the × button,
         clicking the backdrop, or pressing Escape. -->
    <div id="app-judge-lightbox" class="lightbox" role="dialog" aria-modal="true"
         aria-hidden="true" aria-labelledby="app-judge-lightbox-caption"
         onclick="if (event.target === this) appJudgeCloseLightbox();">
        <button type="button" class="lightbox-close" aria-label="Close preview"
                onclick="appJudgeCloseLightbox();">&times;</button>
        <figure class="lightbox-figure">
            <img class="lightbox-image" alt=""/>
            <figcaption id="app-judge-lightbox-caption" class="lightbox-caption"></figcaption>
        </figure>
    </div>

    <!-- External Libraries -->
    <script src="stylesheets/jquery.min.js"></script>
    <script src="stylesheets/vis.min.js"></script>

    <!-- JavaScript will be inserted here -->
</body>
</html>"""

def get_footer_script():
    """Returns the JavaScript for the footer of the dashboard."""
    return """
<script>
document.addEventListener('DOMContentLoaded', function() {
    // Set generation date
    const today = new Date();
    const dateString = today.toLocaleDateString('en-GB', {
        day: 'numeric',
        month: 'long',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit'
    });

    document.querySelector('.tooltip').textContent = `Generated on ${dateString}`;

    // Tab switching — sidebar nav-item and horizontal tab-bar-item both fire
    // the same activation logic. Selector matches any element with data-tab so
    // adding more tab entry points later doesn't need another handler branch.
    const tabTriggers = document.querySelectorAll('[data-tab]');
    const tabPanels   = document.querySelectorAll('.tab-panel');

    function activateTab(tabId) {
        if (!tabId) return;
        // Mark every entry point matching this tabId as active, clear the rest
        tabTriggers.forEach(el => {
            if (el.getAttribute('data-tab') === tabId) {
                el.classList.add('active');
            } else {
                el.classList.remove('active');
            }
        });
        // Show only the target panel
        tabPanels.forEach(panel => panel.classList.add('inactive-tab'));
        const tabPanel = document.getElementById(tabId);
        if (tabPanel) tabPanel.classList.remove('inactive-tab');
    }

    tabTriggers.forEach(el => {
        el.addEventListener('click', function() {
            activateTab(this.getAttribute('data-tab'));
        });
    });

    // Close the lightbox when the user presses Escape. The backdrop-click
    // handler is wired inline in the HTML (onclick on the outer .lightbox
    // div) so it works even if this listener hasn't registered yet.
    document.addEventListener('keydown', function(ev) {
        if (ev.key === 'Escape') {
            appJudgeCloseLightbox();
        }
    });
});

// Lightbox helpers — exposed globally so inline onclick on the Palette
// Outliers buttons (and any future thumbnail elsewhere in the report) can
// trigger them without needing a bundler. Populates the image + caption on
// open and restores scroll + focus on close.
function appJudgeOpenLightbox(src, caption) {
    const el = document.getElementById('app-judge-lightbox');
    if (!el) return;
    const img = el.querySelector('.lightbox-image');
    const cap = el.querySelector('.lightbox-caption');
    if (img) { img.src = src; img.alt = caption || ''; }
    if (cap) cap.textContent = caption || '';
    el.classList.add('open');
    el.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    const closeBtn = el.querySelector('.lightbox-close');
    if (closeBtn) closeBtn.focus();
}
function appJudgeCloseLightbox() {
    const el = document.getElementById('app-judge-lightbox');
    if (!el || !el.classList.contains('open')) return;
    el.classList.remove('open');
    el.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
}
</script>"""
