#!/usr/bin/env python3
"""Assemble the App Judge HTML report."""

import os
import re
from datetime import datetime

from app_judge.views.dashboard_view import get_dashboard_layout, get_footer_script
from app_judge.views.color_view import render_color_assessment
from app_judge.views.navigation_view import render_navigation_assessment
from app_judge.views.quality_view import render_quality_metrics, render_scores_explanation
from app_judge.views.accessibility_view import render_accessibility_assessment
from app_judge.views.content_view import render_content_quality_assessment
from app_judge.views.scanner_comparison_view import render_scanner_comparison


def get_human_readable_node_name(node_id, navigation_data):
    """
    Convert node ID to human-readable name.

    Args:
        node_id: The node ID to convert
        navigation_data: Navigation data containing nodes

    Returns:
        str: Human-readable name for the node
    """
    if not navigation_data or 'nodes' not in navigation_data:
        return node_id[:8] + "..."


    for node in navigation_data['nodes']:
        if node.get('id') == node_id:
            screen_analysis = node.get('screen_analysis', {})


            if screen_analysis.get('final_label'):
                label = screen_analysis['final_label']
                if ':' in label:
                    parts = label.split(':', 1)
                    if len(parts) > 1:
                        return parts[1].strip()
                return label

            # For entry points, use homepage status
            if node.get('is_homepage'):
                return "Home Screen"


            activity = node.get('activity', '')
            if activity:

                activity_parts = activity.split('.')
                if activity_parts:
                    name = activity_parts[-1]
                    name = re.sub(r'([a-z])([A-Z])', r'\1 \2', name)
                    name = name.replace('Activity', '').strip()
                    if name and name != 'Main':
                        return name + " Screen"

            if screen_analysis.get('description'):
                desc = screen_analysis['description']
                # Truncate if too long
                if len(desc) > 30:
                    return desc[:27] + "..."
                return desc


    return f"Screen {node_id[:8]}..."


def generate_css():
    """Generate CSS content for the report. Returns CSS as string."""
    css_content = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

:root {
    /* Legacy aliases for older view modules. */
    --body-bg: #F8FAFC;                    /* slate 50 */
    --report-bg: #FFFFFF;
    --text-primary: #0F172A;               /* slate 900 */
    --text-secondary: #475569;             /* slate 600 */
    --text-subtle: #94A3B8;                /* slate 400 */
    --text-inverted: #FFFFFF;
    --border-color: #E2E8F0;               /* slate 200 */
    --header-bg-start: #0F172A;            /* slate 900 — was grey gradient */
    --header-bg-end: #1E293B;              /* slate 800 */
    --accent-bg-light: #DBEAFE;            /* blue 100 — was lavender */
    --accent-border-light: #BFDBFE;        /* blue 200 */
    --accent-text-medium: #2563EB;         /* blue 600 — was violet */
    --accent-text-dark: #1D4ED8;           /* blue 700 */
    --accent-bg-light-alt: #F1F5F9;        /* slate 100 */
    --accent-border-light-alt: #E2E8F0;
    --accent-text-medium-alt: #475569;
    --accent-text-dark-alt: #0F172A;
    --utg-bg: #F8FAFC;
    --utg-border: #E2E8F0;
    --utg-text-strong: #0F172A;
    --utg-arrow-primary: #475569;
    --utg-arrow-secondary: #94A3B8;
    --shadow-color: rgba(15, 23, 42, 0.08);

    /* Functional color mapping */
    --primary-color: var(--accent-text-medium);
    --primary-light: var(--accent-bg-light);
    --primary-dark: var(--accent-text-dark);
    --panel-bg: var(--body-bg);
    --shadow: 0 10px 20px var(--shadow-color);
    --card-radius: 12px;
    --spacing: 24px;
    --sidebar-width: 280px;
    --card-padding: 24px;
    --card-gap: 16px;

    /* Design tokens. */
    /* Palette — Slate + Enterprise Blue. */
    --color-primary:       #2563EB; /* blue 600 — tabs, links, focus */
    --color-primary-hover: #1D4ED8; /* blue 700 */
    --color-primary-tint:  #DBEAFE; /* blue 100 — selection backgrounds */
    --color-dark:          #0F172A; /* slate 900 — header/logo bg, display text */
    --color-text:          #0F172A;
    --color-text-muted:    #475569; /* slate 600 */
    --color-text-subtle:   #94A3B8; /* slate 400 */
    --color-border-new:    #E2E8F0; /* slate 200 — suffix avoids clash with legacy --border-color */
    --color-bg-new:        #F8FAFC; /* slate 50 */
    --color-surface:       #FFFFFF;
    --color-success:       #059669; /* green 600 */
    --color-warning:       #D97706; /* amber 600 */
    --color-danger:        #DC2626; /* red 600 */
    --color-info:          #2563EB;

    /* Typography — 8-step sans scale, fluid via clamp(). */
    --font-sans:    'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif;
    --font-display: 'Inter', system-ui, -apple-system, sans-serif;
    --font-mono:    ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    --fs-display: clamp(28px, 1.8vw + 12px, 40px); --lh-display: 1.25;
    --fs-h1:      clamp(22px, 1.2vw + 10px, 30px); --lh-h1:      1.3;
    --fs-h2:      clamp(18px, 0.8vw + 10px, 24px); --lh-h2:      1.35;
    --fs-h3:      clamp(15px, 0.4vw + 10px, 18px); --lh-h3:      1.5;
    --fs-body:    clamp(14px, 0.25vw + 10px, 16px); --lh-body:    1.55;
    --fs-small:   clamp(13px, 0.2vw + 10px, 15px); --lh-small:   1.5;
    --fs-caption: clamp(12px, 0.15vw + 10px, 14px); --lh-caption: 1.45;
    --fs-micro:   clamp(11px, 0.1vw + 10px, 13px); --lh-micro:   1.4;

    /* Spacing — 4px base, 8 steps */
    --sp-1: 4px;  --sp-2: 8px;  --sp-3: 12px; --sp-4: 16px;
    --sp-5: 24px; --sp-6: 32px; --sp-7: 48px; --sp-8: 64px;

    /* Radius */
    --radius-sm: 6px; --radius-md: 10px; --radius-lg: 14px; --radius-pill: 999px;

    /* Shadow — three levels, slate-tinted */
    --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.05);
    --shadow-md: 0 4px 12px rgba(15, 23, 42, 0.08);
    --shadow-lg: 0 12px 32px rgba(15, 23, 42, 0.12);

    /* Transition durations for interaction feedback and gauge animation. */
    --duration-fast: 0.15s;
    --duration-slow: 0.8s;
}

* {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
}

body {
    font-family: var(--font-sans);
    line-height: 1.6;
    color: var(--text-primary);
    background-color: var(--body-bg);
    padding: 0;
    margin: 0;
    min-height: 100vh;
}

.layout-container {
    display: flex;
    width: 100%;
    min-height: 100vh;
}

.sidebar {
    width: var(--sidebar-width);
    background: var(--report-bg);
    box-shadow: 0 0 20px var(--shadow-color);
    padding: 1.5rem 0;
    position: fixed;
    height: 100vh;
    left: 0;
    top: 0;
    z-index: 100;
    overflow-y: auto;
    border-right: 1px solid var(--border-color);
}

.sidebar-logo {
    padding: var(--sp-5);
    margin-bottom: var(--sp-4);
    border-bottom: 1px solid var(--border-color);
    display: flex;
    align-items: center;
    justify-content: center;
}

/* Logo slot — fluid width that tracks the sidebar. Uses ``object-fit:
   contain`` so any shape (wide banner, near-square icon+wordmark, portrait
   glyph) fits without distortion. The container scales between 140px and
   220px wide depending on sidebar width, up to 180px tall, so the logo
   feels proportionate on every viewport width from phone collapsed-sidebar
   through 2880×1800 desktops. If assets/logo.png exists, the <img> fills
   the container. If the file is missing the inline onerror removes the
   image and adds .no-logo to the parent; the <span class="logo-placeholder">
   text fallback then renders. Swapping a real asset requires only
   dropping the file into app_judge/views/assets/ and adding it to
   required_resources. */
.app-logo {
    position: relative;
    width: 100%;
    /* No max-width: let the logo fill the slot's content area so the only
       empty space around it comes from .sidebar-logo's padding — guarantees
       equal top / bottom / left / right gaps regardless of sidebar width. */
    display: block;
    line-height: 0;
}

.app-logo img {
    width: 100%;
    height: auto;
    object-fit: contain;
    display: block;
    margin: 0 auto;
}

/* Placeholder text: hidden by default; shown only when .no-logo is set
   (i.e. the real asset is absent and onerror fired). */
.logo-placeholder {
    display: none;
    width: 100%;
    height: 100%;
    align-items: center;
    justify-content: center;
    background: var(--color-dark);
    color: var(--text-inverted);
    border-radius: var(--radius-md);
    font-family: var(--font-display);
    font-weight: 700;
    font-size: var(--fs-h2);
    letter-spacing: 0.02em;
}

.app-logo.no-logo .logo-placeholder {
    display: flex;
}

.nav-menu {
    list-style: none;
    padding: 0;
}

.nav-menu-header {
    color: var(--text-subtle);
    font-size: 0.8rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 1px;
    padding: 1rem 1.5rem 0.5rem;
}

.nav-item {
    padding: 0.5rem 1.5rem;
    margin: 0.25rem 0;
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 10px;
    color: var(--text-secondary);
    transition: color var(--duration-fast) ease, background-color var(--duration-fast) ease;
    border-left: 3px solid transparent;
}

.nav-item:hover {
    background-color: var(--accent-bg-light);
    color: var(--accent-text-medium);
}

.nav-item.active {
    background-color: var(--accent-bg-light);
    color: var(--accent-text-medium);
    font-weight: 500;
    border-left-color: var(--accent-text-medium);
}

.nav-item svg {
    width: 20px;
    height: 20px;
}

.content-wrapper {
    flex: 1;
    margin-left: var(--sidebar-width);
    padding: 0;
    min-height: 100vh;
    display: flex;
    flex-direction: column;
}

.header {
    background: var(--report-bg);
    border-bottom: 1px solid var(--border-color);
    padding: 1.5rem 2rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    box-shadow: 0 2px 10px var(--shadow-color);
    margin-bottom: 1.5rem;
}

.header-title {
    font-family: var(--font-display);
    font-weight: 600;
    color: var(--color-text);
    font-size: var(--fs-h1);
    line-height: var(--lh-h1);
    letter-spacing: -0.01em;
}

.tab-content {
    flex: 1;
    padding: var(--sp-6);
    overflow-y: auto;
}

.dashboard-grid {
    display: grid;
    grid-template-columns: repeat(12, 1fr);
    gap: var(--card-gap);
    margin-bottom: 2rem;
}

.dashboard-card {
    background: var(--report-bg);
    border-radius: var(--card-radius);
    padding: var(--card-padding);
    box-shadow: var(--shadow);
    border: 1px solid var(--border-color);
    min-height: 0;
    display: flex;
    flex-direction: column;
}

.dashboard-card.span-4 { grid-column: span 4; }
.dashboard-card.span-6 { grid-column: span 6; }
.dashboard-card.span-8 { grid-column: span 8; }
.dashboard-card.span-12 { grid-column: span 12; }

.card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 1.5rem;
    flex-shrink: 0;
}

.card-title {
    font-size: 1.1rem;
    font-weight: 600;
    color: var(--accent-text-dark);
    font-family: var(--font-display);
    display: flex;
    align-items: center;
    gap: 8px;
}

.card-title svg {
    width: 20px;
    height: 20px;
    color: var(--accent-text-medium);
    flex-shrink: 0;
}

.infographic-card {
    text-align: center;
    background: var(--accent-bg-light);
    color: var(--accent-text-medium);
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    position: relative;
    overflow: hidden;
    min-height: 180px;
    border: 1px solid var(--accent-border-light);
}

.infographic-card::before {
    content: '';
    position: absolute;
    top: 0; left: 0; right: 0; bottom: 0;
    background:
        radial-gradient(circle at 30% 40%, rgba(94, 53, 177, 0.05) 0%, transparent 30%),
        radial-gradient(circle at 70% 60%, rgba(94, 53, 177, 0.05) 0%, transparent 30%);
}

.infographic-card.consistent { background: var(--accent-bg-light); color: var(--accent-text-medium); border-color: var(--accent-border-light); }
.infographic-card.stimulating { background: var(--accent-bg-light-alt); color: var(--accent-text-medium-alt); border-color: var(--accent-border-light-alt); }
.infographic-card.balanced { background: var(--utg-bg); color: var(--utg-text-strong); border-color: var(--utg-border); }

.metric-title {
    font-family: var(--font-display);
    font-weight: 600;
    font-size: 1.2rem;
    margin-bottom: 0.5rem;
    position: relative;
    z-index: 5;
    color: var(--accent-text-dark);
}

/* .metric-value is shared by infographic cards and exploration-metrics cells.
   The default is moderate; infographic cards override it for headline values. */
.metric-value {
    font-size: 1.5rem;
    font-weight: 700;
    color: var(--color-text);
    margin: 0.25rem 0;
    position: relative;
    z-index: 5;
}

.metric-subtitle {
    opacity: 0.9;
    margin-top: 0.5rem;
    font-size: 0.95rem;
    max-width: 80%;
    position: relative;
    z-index: 5;
}

/* Big headline value for infographic-cards (the colour-gauge tab-headers
   on Visual Design: 70% / 30% / 97%). Scoped to override the generic
   .metric-value default (which suits grid-cell use). */
.infographic-card .metric-value {
    font-size: 3.5rem;
    margin: 0.5rem 0;
}

/* Gauge styling */
.gauge-container { display: flex; justify-content: space-between; margin: 2rem 0 1rem; }
.gauge { width: 32%; text-align: center; position: relative; }
.gauge-title { font-size: 0.9rem; color: var(--text-secondary); margin-bottom: 5px; font-weight: 500; }
.gauge-value { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -40%); font-size: 1.5rem; font-weight: 700; color: var(--accent-text-dark); text-align: center; }
.gauge svg { width: 100%; height: auto; overflow: visible; }
.gauge-bg { fill: none; stroke: var(--border-color); stroke-width: 15; }
.gauge-fill { fill: none; stroke-width: 15; stroke-linecap: round; transform-origin: center center; transform: rotate(-90deg); transition: stroke-dasharray var(--duration-slow) ease; }

.app-info-table { width: 100%; border-collapse: collapse; margin-bottom: 0; background: var(--report-bg); }
.app-info-table td { padding: 10px; border-bottom: 1px solid var(--border-color); }
.app-info-table tr:last-child td { border-bottom: none; }
.app-info-table td:first-child { font-weight: 500; width: 40%; color: var(--text-secondary); }

.recommendation-card { padding: var(--card-padding); border-left: 4px solid var(--accent-text-medium); background: var(--accent-bg-light); border-radius: 8px; }
.recommendation-title { font-family: var(--font-display); margin-bottom: 1rem; color: var(--accent-text-dark); font-size: 1.1rem; }
.recommendation-content p { color: var(--text-primary); margin-bottom: 1rem; line-height: 1.6; }
.recommendation-list { margin-left: 1.5rem; margin-bottom: 1rem; line-height: 1.8; }
.recommendation-list li { margin-bottom: 0.75rem; color: var(--text-primary); }

.screenshot-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 1.5rem; margin-top: 1.5rem; }
.screenshot-card { background: var(--report-bg); border-radius: 12px; overflow: hidden; box-shadow: 0 4px 10px var(--shadow-color); transition: box-shadow var(--duration-fast) ease; border: 1px solid var(--border-color); }
.screenshot-card:hover { box-shadow: 0 12px 20px var(--shadow-color); }
.screenshot-img { height: 320px; overflow: hidden; display: flex; align-items: center; justify-content: center; background: var(--utg-bg); position: relative; }
.screenshot-img img { max-width: 100%; max-height: 100%; object-fit: contain; }
.colour-strip { height: 10px; display: flex; }
.colour-segment { height: 100%; }
.screenshot-info { padding: 15px; text-align: center; }
.screenshot-info h4 { margin-bottom: 8px; font-size: 0.95rem; white-space: normal; word-wrap: break-word; color: var(--accent-text-dark); font-family: var(--font-display); }

.tone-badge { display: inline-block; padding: 5px 12px; border-radius: 20px; font-size: 0.75rem; font-weight: 600; color: var(--text-inverted); letter-spacing: 0.3px; box-shadow: 0 2px 5px var(--shadow-color); }
.tone-badge.good-contrast { background-color: var(--accent-text-medium); color: var(--text-inverted); }
.tone-badge.stimulating { background-color: var(--accent-text-medium-alt); color: var(--text-inverted); }
.tone-badge.neutral { background-color: var(--text-subtle); color: var(--text-inverted); }
.tone-badge.mixed { background: linear-gradient(to right, var(--accent-text-medium), var(--text-subtle)); color: var(--text-inverted); }
/* ``screen-number`` is an identifier (e.g. "Screen 4"), not a status verdict.
   Render as plain black text with no background pill — the parent base
   `.tone-badge` rule would otherwise paint a coloured chip that reads as a
   quality tag. */
.tone-badge.screen-number { background: transparent; color: var(--text-primary); box-shadow: none; padding: 0; letter-spacing: 0; font-size: var(--fs-small); font-weight: 600; font-variant-numeric: tabular-nums; }

/* Palette Outliers panel — surfaces the 2-3 screens whose palettes diverge
   most from the cross-screen consensus, so readers can see where the
   consistency score is being dragged down. Each thumbnail is an <a> that
   opens the full-size screenshot in a new tab; hover adds a faint blue
   focus ring without changing card size. Grid uses fluid flex so a 2-
   outlier panel and a 3-outlier panel both look balanced. */
.palette-outliers-panel { margin-top: var(--sp-5); }
.palette-outliers-intro { font-size: var(--fs-small); color: var(--text-muted); margin: var(--sp-2) 0 var(--sp-2); line-height: 1.55; }
.palette-outliers-hint { font-size: var(--fs-caption); color: var(--text-muted); margin: 0 0 var(--sp-4); line-height: 1.4; }
.palette-outliers-grid { display: flex; gap: var(--sp-4); flex-wrap: wrap; align-items: flex-start; }
.palette-outliers-grid.outliers-2 .palette-outlier { flex: 1 1 140px; max-width: 200px; }
.palette-outliers-grid.outliers-3 .palette-outlier { flex: 1 1 110px; max-width: 170px; }
.palette-outlier {
    display: block;
    text-decoration: none;
    color: inherit;
    padding: var(--sp-2);
    border: 1px solid var(--color-border-new);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    transition: border-color var(--duration-fast) ease, box-shadow var(--duration-fast) ease;
}
.palette-outlier:hover, .palette-outlier:focus-visible {
    border-color: var(--color-primary);
    box-shadow: 0 0 0 4px rgba(37, 99, 235, 0.15);
    outline: none;
}
.palette-outlier-img-wrap {
    width: 100%;
    aspect-ratio: 9 / 16;
    overflow: hidden;
    border-radius: var(--radius-sm);
    background: var(--color-bg-new);
    border: 1px solid var(--color-border-new);
}
.palette-outlier-img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
}
.palette-outlier-caption {
    margin-top: var(--sp-2);
    font-size: var(--fs-small);
    font-weight: 600;
    color: var(--text-primary);
    text-align: center;
}
.palette-outlier-subcaption {
    font-size: var(--fs-caption);
    color: var(--text-muted);
    text-align: center;
    margin-top: 2px;
}

/* Palette Composition panel — four computed facts that complement the pie
   chart (distribution) by summarising palette shape (count, warm/cool,
   saturation band, lightness range). Sits in the right column below the
   pie, replacing the removed hardcoded "Palette Harmony: Harmonious" line
   with real computed data. */
.palette-composition-panel { margin-top: var(--sp-4); }
.palette-composition-list {
    list-style: none;
    padding: 0;
    margin: var(--sp-2) 0 0;
}
.palette-composition-list li {
    padding: var(--sp-3) 0;
    font-size: var(--fs-body);
    color: var(--text-primary);
    border-bottom: 1px solid var(--color-border-new);
    line-height: 1.55;
}
.palette-composition-list li:last-child { border-bottom: none; }
.palette-composition-list strong {
    color: var(--text-primary);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
}

/* App Information — same .metric-card / .metric-grid base as Exploration
   Phase / Analysis Phase, but overrides the grid to TWO equal columns so
   long string values (package paths, activity names, test date) read on
   one line each rather than wrapping across a cramped 150px-min cell.
   Collapses to a single column below 768px so phone viewports don't get
   a 2-up layout with unreadable cells. Values also render at a slightly
   smaller weight/size than the numeric metric cells above — bold 1.5rem
   reads as "headline number", which is right for "29.7 min" but wrong
   for metadata strings like a package name. */
.metric-card--app-info .metric-grid {
    grid-template-columns: repeat(2, 1fr);
}
@media (max-width: 768px) {
    .metric-card--app-info .metric-grid {
        grid-template-columns: 1fr;
    }
}
.metric-card--app-info .metric-value {
    font-size: 1.05rem;
    font-weight: 600;
}
.metric-item .metric-value {
    word-break: break-word;
}

/* Lightbox — dims the page and shows an enlarged screenshot centred on top.
   Hidden until ``.open`` is added. The backdrop is the outer .lightbox itself
   (clicking it triggers close via the inline handler); the image + caption
   sit inside .lightbox-figure so clicks on them don't bubble to the
   backdrop. Animation kept tasteful: fade on the backdrop + subtle
   scale-up on the figure so the open feels smooth without bouncing. */
.lightbox {
    position: fixed;
    inset: 0;
    background: rgba(15, 23, 42, 0.75);
    display: none;
    align-items: center;
    justify-content: center;
    z-index: 1000;
    padding: var(--sp-5);
    opacity: 0;
    transition: opacity var(--duration-fast, 0.15s) ease;
}
.lightbox.open {
    display: flex;
    opacity: 1;
}
.lightbox-figure {
    margin: 0;
    max-width: 90vw;
    max-height: 90vh;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-3);
    transform: scale(0.96);
    transition: transform var(--duration-fast, 0.15s) ease;
}
.lightbox.open .lightbox-figure { transform: scale(1); }
.lightbox-image {
    max-width: 100%;
    max-height: calc(90vh - 48px);
    display: block;
    border-radius: var(--radius-md);
    box-shadow: 0 20px 60px rgba(0, 0, 0, 0.45);
    background: var(--color-surface, #fff);
}
.lightbox-caption {
    color: var(--text-inverted, #fff);
    font-size: var(--fs-small);
    text-align: center;
    max-width: 80vw;
}
.lightbox-close {
    position: absolute;
    top: var(--sp-4);
    right: var(--sp-4);
    width: 40px;
    height: 40px;
    border-radius: 50%;
    border: none;
    background: rgba(255, 255, 255, 0.15);
    color: #fff;
    font-size: 28px;
    line-height: 1;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: background var(--duration-fast, 0.15s) ease;
}
.lightbox-close:hover, .lightbox-close:focus-visible {
    background: rgba(255, 255, 255, 0.28);
    outline: none;
}

.colour-distribution { display: flex; height: 6px; width: 100%; margin-bottom: 8px; border-radius: 3px; overflow: hidden; }
.colour-distribution .consistent, .colour-distribution .stimulating, .colour-distribution .neutral { height: 100%; }
.colour-distribution .consistent { background-color: var(--accent-text-medium); }
.colour-distribution .stimulating { background-color: var(--accent-text-medium-alt); }
.colour-distribution .neutral { background-color: var(--text-subtle); }

/* =====================================================================
   Dimension hero card — one top-of-tab block consolidating score,
   LLM summary, stat chips, observations and strengths. Replaces the
   previous layout of 4 separate "this dimension is poor" cards that
   all restated the same headline before any finding landed.
   ===================================================================== */
.dimension-hero {
    background: var(--color-surface);
    border: 1px solid var(--color-border-new);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-sm);
    padding: var(--sp-6);
}
.hero-score-row {
    display: flex;
    gap: var(--sp-6);
    align-items: flex-start;
    margin-bottom: var(--sp-5);
}
.hero-score-block {
    flex: 0 0 auto;
    min-width: 140px;
    padding-right: var(--sp-5);
    border-right: 1px solid var(--color-border-new);
}
.hero-score-value {
    font-family: var(--font-display);
    font-weight: 700;
    font-size: 56px;
    line-height: 1;
    color: var(--band-color, var(--color-primary));
    letter-spacing: -0.02em;
}
.hero-score-unit {
    font-size: var(--fs-h2);
    color: var(--color-text-muted);
    font-weight: 500;
    margin-left: 2px;
}
.hero-score-band {
    font-size: var(--fs-h3);
    font-weight: 600;
    color: var(--band-color, var(--color-text));
    margin-top: var(--sp-1);
}
.hero-score-dimension {
    font-size: var(--fs-small);
    color: var(--color-text-muted);
    margin-top: var(--sp-1);
    text-transform: uppercase;
    letter-spacing: 0.05em;
}
.hero-body {
    flex: 1 1 auto;
    min-width: 0;
}
.hero-summary {
    margin: 0 0 var(--sp-4);
    font-size: var(--fs-h3);
    line-height: var(--lh-h3);
    color: var(--color-text);
    max-width: 72ch;
}
.hero-chips {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2);
}
.hero-chip {
    display: inline-flex;
    align-items: center;
    padding: 4px var(--sp-3);
    font-size: var(--fs-caption);
    font-weight: 500;
    border-radius: var(--radius-pill);
    border: 1px solid var(--color-border-new);
    background: var(--color-bg-new);
    color: var(--color-text);
}
.hero-chip-primary { background: var(--color-primary-tint); border-color: var(--color-primary-tint); color: var(--color-primary-hover); }
.hero-chip-success { background: #ECFDF5; border-color: #A7F3D0; color: #065F46; }
.hero-chip-danger  { background: #FEF2F2; border-color: #FECACA; color: #991B1B; }
.hero-chip-warning { background: #FFFBEB; border-color: #FDE68A; color: #92400E; }

.hero-facts-row {
    display: grid;
    grid-template-columns: 2fr 1fr;
    gap: var(--sp-5);
    margin-top: var(--sp-4);
    padding-top: var(--sp-4);
    border-top: 1px solid var(--color-border-new);
}
.hero-observations, .hero-strengths {
    min-width: 0;
}
.hero-observations-label, .hero-strengths-label {
    font-size: var(--fs-micro);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--color-text-muted);
    margin-bottom: var(--sp-2);
}
.hero-observations ul, .hero-strengths ul {
    margin: 0;
    padding-left: var(--sp-4);
    font-size: var(--fs-small);
    line-height: var(--lh-small);
    color: var(--color-text);
}
.hero-observations li, .hero-strengths li {
    margin-bottom: var(--sp-1);
}
.hero-strengths {
    padding-left: var(--sp-4);
    border-left: 2px solid #A7F3D0;
}
.hero-screen-note {
    margin-top: var(--sp-3);
    color: var(--color-text-muted);
    font-size: var(--fs-caption);
    line-height: var(--lh-small);
}

@media (max-width: 900px) {
    .hero-score-row { flex-direction: column; }
    .hero-score-block { border-right: none; border-bottom: 1px solid var(--color-border-new); padding-bottom: var(--sp-4); padding-right: 0; }
    .hero-facts-row { grid-template-columns: 1fr; }
    .hero-strengths { border-left: none; padding-left: 0; padding-top: var(--sp-4); border-top: 1px solid var(--color-border-new); }
}

/* =====================================================================
   Structured issue cards for dimension themes.
   ===================================================================== */
.themes-card .issue-cards {
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
}
.issue-card {
    position: relative;
    background: var(--color-surface);
    border: 1px solid var(--color-border-new);
    border-left: 4px solid var(--sev-color, var(--color-info));
    border-radius: var(--radius-md);
    padding: var(--sp-4) var(--sp-5);
    box-shadow: var(--shadow-sm);
}
.issue-card-header {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    flex-wrap: wrap;
    margin-bottom: var(--sp-3);
}
.issue-card-header .issue-title {
    flex: 1 1 auto;
    margin: 0;
    font-size: var(--fs-h3);
    line-height: var(--lh-h3);
    color: var(--color-text);
    font-weight: 600;
}
.severity-pill {
    display: inline-flex;
    align-items: center;
    padding: 2px var(--sp-2);
    font-size: var(--fs-micro);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--sev-color);
    background: var(--sev-bg);
    border-radius: var(--radius-pill);
    border: 1px solid var(--sev-color);
}
.wcag-pill {
    display: inline-flex;
    align-items: center;
    padding: 2px var(--sp-2);
    font-size: var(--fs-micro);
    font-family: var(--font-mono);
    font-weight: 500;
    color: var(--color-primary);
    background: var(--color-primary-tint);
    border-radius: var(--radius-sm);
    text-decoration: none;
    border: 1px solid transparent;
}
.wcag-pill:hover {
    border-color: var(--color-primary);
    color: var(--color-primary-hover);
}
.synth-note {
    font-size: var(--fs-micro);
    color: var(--color-text-subtle);
    font-style: italic;
}
/* Theme card body. */
.issue-body {
    margin: 0 0 var(--sp-3);
    font-size: var(--fs-body);
    line-height: var(--lh-body);
    color: var(--color-text);
    max-width: 72ch;
}
.issue-fix {
    margin: 0;
    font-size: var(--fs-body);
    line-height: var(--lh-body);
    color: var(--color-text);
    padding-left: var(--sp-3);
    border-left: 2px solid var(--color-border-new);
}
.issue-fix-label {
    font-weight: 600;
    color: var(--color-text-muted);
}
.issue-screens {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    margin-top: var(--sp-3);
    padding-top: var(--sp-3);
    border-top: 1px solid var(--color-border-new);
}
.screen-chip {
    display: inline-flex;
    padding: 2px var(--sp-2);
    font-size: var(--fs-micro);
    color: var(--color-text-muted);
    background: var(--color-bg-new);
    border: 1px solid var(--color-border-new);
    border-radius: var(--radius-pill);
}

/* =====================================================================
   Scanner / comparison tables.
   Applies to any <table class="comparison-table">.
   ===================================================================== */
.comparison-table {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: var(--fs-small);
    background: var(--color-surface);
    border: 1px solid var(--color-border-new);
    border-radius: var(--radius-md);
    overflow: hidden;
}
.comparison-table thead {
    background: #F1F5F9;
}
.comparison-table th {
    padding: var(--sp-3) var(--sp-4);
    text-align: left;
    font-weight: 600;
    color: var(--color-text);
    border-bottom: 2px solid var(--color-border-new);
    font-size: var(--fs-caption);
    text-transform: uppercase;
    letter-spacing: 0.04em;
    white-space: nowrap;
    background: #F1F5F9;
}
.comparison-table td {
    padding: var(--sp-3) var(--sp-4);
    border-bottom: 1px solid var(--color-border-new);
    vertical-align: top;
    line-height: var(--lh-small);
    word-break: break-word;
    color: var(--color-text);
}
.comparison-table tbody tr:nth-child(even) {
    background: var(--color-bg-new);
}
.comparison-table tbody tr:hover {
    background: var(--color-primary-tint);
}
.comparison-table td:first-child {
    font-weight: 500;
}
.comparison-table tbody tr:last-child td { border-bottom: none; }

/* Legacy findings disclosure card shared by accessibility + content-quality */
.legacy-findings summary {
    cursor: pointer;
    list-style: none;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
}
.legacy-findings summary::after {
    content: "▸";
    color: var(--color-text-muted);
    font-size: var(--fs-body);
    margin-left: auto;
    transition: transform var(--duration-fast) ease;
}
.legacy-findings details[open] summary::after { transform: rotate(90deg); }
.legacy-findings-subtitle {
    font-size: var(--fs-small);
    font-weight: 600;
    color: var(--color-text-muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: var(--sp-2);
}

/* =====================================================================
   Play Store reviews-per-dimension mini-chart.
   ===================================================================== */
.playstore-chart {
    margin: var(--sp-4) 0 var(--sp-5);
    padding: var(--sp-4);
    background: var(--color-surface);
    border: 1px solid var(--color-border-new);
    border-radius: var(--radius-md);
}
.playstore-chart-title {
    font-size: var(--fs-small);
    font-weight: 600;
    color: var(--color-text-muted);
    text-transform: uppercase;
    letter-spacing: 0.04em;
    margin-bottom: var(--sp-3);
}
.playstore-chart-row {
    display: grid;
    grid-template-columns: 170px 1fr 40px;
    align-items: center;
    gap: var(--sp-3);
    margin-bottom: var(--sp-2);
}
.playstore-chart-label {
    font-size: var(--fs-small);
    color: var(--color-text);
}
.playstore-chart-track {
    height: 14px;
    display: flex;
    background: var(--color-bg-new);
    border-radius: var(--radius-sm);
    overflow: hidden;
}
.playstore-chart-verified { background: var(--color-primary); height: 100%; }
.playstore-chart-keyword  { background: var(--color-primary-tint); height: 100%; }
.playstore-chart-count {
    font-size: var(--fs-small);
    text-align: right;
    color: var(--color-text-muted);
    font-variant-numeric: tabular-nums;
}
.playstore-chart-legend {
    display: flex;
    align-items: center;
    gap: var(--sp-4);
    margin-top: var(--sp-3);
    font-size: var(--fs-caption);
    color: var(--color-text-muted);
}
.legend-swatch {
    display: inline-block;
    width: 12px;
    height: 12px;
    border-radius: var(--radius-sm);
    margin-right: var(--sp-1);
    vertical-align: middle;
}
.legend-verified { background: var(--color-primary); }
.legend-keyword  { background: var(--color-primary-tint); border: 1px solid var(--color-primary); }

/* Failed-dimension card for LLM call failures. */
.metric-card-failed .metric-score { margin-bottom: var(--sp-3); }
.metric-failed-reason {
    padding: var(--sp-3) var(--sp-4);
    background: var(--color-bg-new);
    border: 1px solid var(--color-border-new);
    border-radius: var(--radius-sm);
}
.metric-failed-label {
    font-size: var(--fs-micro);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--color-text-muted);
    margin-bottom: var(--sp-1);
}
.metric-failed-detail {
    font-family: var(--font-mono);
    font-size: var(--fs-small);
    color: var(--color-text);
    margin-bottom: var(--sp-2);
}
.metric-failed-hint {
    font-size: var(--fs-caption);
    color: var(--color-text-muted);
    line-height: var(--lh-caption);
}

/* Scanner-comparison empty-state copy. */
.scanner-empty-state { padding: var(--sp-6); }
.scanner-empty-text {
    font-size: var(--fs-h3);
    line-height: var(--lh-h3);
    color: var(--color-text);
    margin-bottom: var(--sp-4);
}
.scanner-empty-hint {
    font-size: var(--fs-body);
    line-height: var(--lh-body);
    color: var(--color-text-muted);
    margin-bottom: var(--sp-3);
}
.scanner-empty-hint code {
    font-family: var(--font-mono);
    font-size: var(--fs-small);
    background: var(--color-bg-new);
    padding: 1px 6px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--color-border-new);
    color: var(--color-text);
}

/* Statistical Analysis Styles */
.statistics-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1.5rem; margin-bottom: 2rem; }
.stat-card { background: var(--accent-bg-light); border-radius: 8px; padding: 1.5rem; text-align: center; border: 1px solid var(--accent-border-light); }
.stat-card h4 { color: var(--accent-text-dark); font-size: 0.9rem; font-weight: 600; margin-bottom: 0.5rem; text-transform: uppercase; letter-spacing: 0.5px; }
.stat-value { font-size: 2rem; font-weight: 700; color: var(--accent-text-medium); margin: 0.5rem 0; }
.stat-label { font-size: 0.85rem; color: var(--text-secondary); margin-bottom: 0.25rem; }
.stat-detail { font-size: 0.8rem; color: var(--text-subtle); }

/* LLM sub-ratings card — v4 renderer. Explicitly labelled panel showing
   the LLM's 1–10 component ratings per dimension, so readers can tell them
   apart from the algorithmic stat cards above. */
.llm-subscores-card {
    padding: var(--sp-5, 1.5rem);
}
.llm-subscores-card .card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3, 0.75rem);
    margin-bottom: var(--sp-4, 1rem);
}
.llm-subscores-tag {
    font-size: var(--fs-caption, 0.75rem);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    padding: 2px var(--sp-2, 0.5rem);
    border-radius: var(--radius-pill, 999px);
    background: var(--color-primary-tint, #DBEAFE);
    color: var(--color-primary, #2563EB);
}
.llm-subscores-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: var(--sp-3, 0.75rem);
    margin-bottom: var(--sp-3, 0.75rem);
}
.llm-subscore-tile {
    background: var(--color-bg, #F8FAFC);
    border: 1px solid var(--color-border, #E2E8F0);
    border-radius: var(--radius-md, 10px);
    padding: var(--sp-3, 0.75rem);
    text-align: center;
}
.llm-subscore-value {
    font-size: var(--fs-h1, 1.5rem);
    font-weight: 700;
    line-height: 1.1;
}
.llm-subscore-unit {
    font-size: 0.5em;
    font-weight: 500;
    color: var(--color-text-muted, #475569);
    margin-left: 2px;
}
.llm-subscore-label {
    font-size: var(--fs-caption, 0.75rem);
    color: var(--color-text-muted, #475569);
    margin-top: var(--sp-1, 0.25rem);
    text-transform: uppercase;
    letter-spacing: 0.3px;
}
.llm-subscores-note {
    font-size: var(--fs-small, 0.825rem);
    color: var(--color-text-muted, #475569);
    font-style: italic;
    line-height: 1.5;
}

.footer {
    text-align: left;
    padding: 2rem;
    padding-left: calc(var(--sidebar-width) / 2);
    color: var(--text-secondary);
    font-size: 0.9rem;
    background: var(--report-bg);
    border-top: 1px solid var(--border-color);
    margin-top: auto;
    flex-shrink: 0;
    width: 100%;
    box-sizing: border-box;
    position: relative;
    z-index: 10;
}

.footer p { margin: 0; text-align: center; max-width: none; }

.tooltip { position: relative; display: inline-block; cursor: help; }
.tooltip .tooltip-text { visibility: hidden; width: 220px; background-color: var(--accent-text-dark); color: var(--text-inverted); text-align: center; border-radius: 8px; padding: 10px; position: absolute; z-index: 100; bottom: 125%; left: 50%; margin-left: -110px; opacity: 0; transition: opacity var(--duration-fast); font-weight: normal; font-size: 0.8rem; line-height: 1.5; box-shadow: 0 10px 15px -3px var(--shadow-color); }
.tooltip:hover .tooltip-text { visibility: visible; opacity: 1; }

.inactive-tab { display: none; }

/* Interactive feedback uses the shared transition token. */

/* =====================================================================
   Responsive layout rules.

   The report was designed implicitly for ~1440px and fell apart at both
   ends: 2880×1800 displays got oversized cards with long line-lengths
   and text cropping in the navigation detail panel; 768px tablets had a
   fixed-height 700px navigation graph + a 300px detail panel that crushed
   the main graph into a narrow strip. This block:

   1. Caps ``.content-wrapper`` on ultra-wide displays so content stops
      stretching past readable widths past 1920px.
   2. Constrains reading-oriented text (summaries, theme bodies, scanner
      executive summary) to ~72ch for legibility at any width.
   3. Replaces the fixed-width navigation detail panel with a
      ``clamp()``-scaled width that shrinks from 380 → 240px and collapses
      below the graph at 900px.
   4. Fluid-fixes the navigation graph height so mobile doesn't get a
      150 %-of-viewport graph.
   5. Drops ``overflow-x: hidden`` on body in favour of fixing actual
      overflow at source (scanner table, navigation canvas). Horizontal
      scroll being hidden was masking real layout bugs.
   6. Fluid `.card-gap` and top-padding at ≥ 1600px so cards breathe.
   ===================================================================== */

/* Reading-comfort helper — applied to prose blocks (summary, theme body,
   executive summary) so line length stays below 72ch regardless of viewport. */
.reading-width { max-width: 72ch; }

@media (min-width: 1600px) {
    .tab-content { padding: var(--sp-7) var(--sp-7); }
    .dashboard-grid { gap: var(--sp-5); }
    /* Quality-score dimension cards: 3-col grid at large widths */
    .tab-panel#quality-score .dashboard-card.span-6 { grid-column: span 4; }
}

@media (min-width: 2200px) {
    /* Cap the content wrapper — above this width the report reads as
       tiny text floating in an ocean of whitespace. Centre it. */
    .content-wrapper { max-width: 2000px; margin-right: auto; }
}

@media (max-width: 1200px) {
    .dashboard-card.span-4, .dashboard-card.span-6 { grid-column: span 6; }
}

@media (max-width: 900px) {
    .dashboard-card.span-4, .dashboard-card.span-6, .dashboard-card.span-8 { grid-column: span 12; }
    .gauge-container { flex-direction: column; align-items: center; }
    .gauge { width: 80%; margin-bottom: 2rem; }
    /* Navigation detail panel drops below the graph rather than squeezing it */
    #navigation-container { flex-direction: column; height: auto; }
    #app-navigation-graph { height: 55vh; min-height: 420px; }
    #navigation-detail-panel { width: 100%; max-height: 40vh; border-left: none; border-top: 1px solid var(--border-color); }
}

@media (max-width: 768px) {
    .sidebar { display: none; }
    .content-wrapper { margin-left: 0; }
    .footer { padding: 1.5rem; padding-left: 1.5rem; text-align: center; }
    .footer p { text-align: center; }
    /* Compact tables so they stop horizontally scrolling off the viewport */
    .comparison-table { font-size: var(--fs-caption); }
    .comparison-table th, .comparison-table td { padding: var(--sp-2); }
    /* Hero card collapses to single column (no 1x-only layout). */
    .hero-score-row { flex-direction: column; }
}

/* Navigation Assessment specific styles */
.navigation-controls { display: flex; gap: 10px; }
.nav-control-btn { border: none; background: var(--accent-bg-light); color: var(--accent-text-medium); width: 40px; height: 40px; border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: pointer; transition: background-color var(--duration-fast), color var(--duration-fast); box-shadow: 0 2px 5px rgba(0, 0, 0, 0.1); }
.nav-control-btn:hover { background: var(--accent-border-light); }
.nav-control-btn svg { width: 20px; height: 20px; }

/* Navigation container with fluid height and detail-panel width.
   At 1280px viewport: graph ≈ 920px wide, panel ≈ 300px.
   At 2560px viewport: graph ≈ 2040px wide, panel caps at 380px.
   At 900px viewport: stacks vertically (see media query). */
#navigation-container { display: flex; width: 100%; height: clamp(480px, 55vh, 720px); margin-top: 1rem; border: 1px solid var(--border-color); border-radius: var(--card-radius); overflow: hidden; }
#app-navigation-graph { flex: 1 1 auto; height: 100%; min-width: 0; background-color: var(--body-bg); position: relative; }
#navigation-detail-panel { flex: 0 0 clamp(240px, 22%, 380px); border-left: 1px solid var(--border-color); background: var(--report-bg); overflow-y: auto; }

.detail-panel-content { padding: 1.5rem; }
.detail-panel-content h4 { margin-bottom: 1rem; color: var(--accent-text-dark); font-family: var(--font-display); }
.detail-instruction { color: var(--text-secondary); font-style: italic; }
.state-preview { margin: 1rem 0; text-align: center; display: flex; justify-content: center; align-items: center; padding: 1rem; }
.state-preview img { max-width: 100%; max-height: 300px; border: 1px solid var(--border-color); border-radius: 8px; box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1); }
.state-info { margin-top: 1rem; }
.state-info h5 { margin-bottom: 0.5rem; color: var(--accent-text-medium); }
.state-activity { font-size: 0.9rem; margin-bottom: 0.5rem; color: var(--text-secondary); }
.transition-states { display: flex; align-items: center; justify-content: space-between; margin: 1rem 0; }
.from-state, .to-state { text-align: center; flex: 0 0 auto; }
.from-state img, .to-state img { width: min(120px, 25vw); aspect-ratio: 2/3; object-fit: contain; background-color: var(--color-bg-new); border: 1px solid var(--border-color); border-radius: var(--radius-sm); margin-bottom: 0.5rem; box-shadow: var(--shadow-sm); }
.from-state span, .to-state span { display: block; font-size: 0.8rem; color: var(--text-secondary); }
.transition-arrow { color: var(--accent-text-medium); }
.transition-arrow svg { width: 40px; height: 40px; }
.action-info, .action-number { display: flex; margin-top: 1rem; padding-top: 1rem; border-top: 1px solid var(--border-color); font-size: 0.9rem; }
.action-label { font-weight: 600; color: var(--text-secondary); width: 80px; }
.action-description { flex: 1; color: var(--text-primary); }
.action-number-value { color: var(--accent-text-medium); font-weight: 600; }
.hidden { display: none; }

/* Overall Score Styles */
/* Quality Score hero card — larger central stats so the headline number
   reads at a glance on 1440×900 and above. The ``qs-card-provenance``
   line sits top-left, muted, same text-primary colour as the dimensions-
   passed line at the bottom so the card's corners match visually. */
.qs-overall-card { padding-top: var(--sp-3); }
.qs-card-provenance {
    font-size: var(--fs-small);
    font-weight: 500;
    color: var(--text-primary);
    /* No horizontal padding — the parent ``.dashboard-card`` already applies
       ``padding: var(--card-padding)`` so the provenance line aligns with
       where card-title text sits, matching the top-left position of other
       cards' titles (e.g. "Colour Analysis", "UI Screenshots Analysis"). */
    margin-bottom: var(--sp-3);
    letter-spacing: 0.02em;
}
.overall-score-section { text-align: center; padding: var(--sp-7) var(--sp-5); display: flex; flex-direction: column; align-items: center; gap: var(--sp-3); }
.overall-score-value { font-size: 6rem; font-weight: 700; font-family: var(--font-display); margin-bottom: var(--sp-2); line-height: 1; }
.overall-score-value.excellent { color: #10b981; }
.overall-score-value.good { color: #3b82f6; }
.overall-score-value.fair { color: #f59e0b; }
.overall-score-value.poor { color: #ef4444; }
.score-percent { font-size: 0.5em; font-weight: 500; }
.overall-score-label { font-size: 2rem; font-weight: 700; color: var(--text-primary); margin-bottom: 0.25rem; }
.overall-score-description { font-size: 1rem; color: var(--text-secondary); margin-bottom: 1rem; max-width: 600px; margin-left: auto; margin-right: auto; }
.overall-score-summary { font-size: 1.25rem; font-weight: 500; color: var(--text-primary); }

/* Metric cards. Per-band classes are emitted by render_dimension_card. */
.metric-card { position: relative; padding: 1.5rem; }
.metric-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem; }
.metric-icon { width: 48px; height: 48px; border-radius: 12px; display: flex; align-items: center; justify-content: center; background: var(--accent-bg-light); }
.metric-icon svg { width: 28px; height: 28px; fill: var(--accent-text-medium); }
.metric-status-icon { font-size: 1.5rem; font-weight: 700; }
.metric-name { font-size: 1.1rem; font-weight: 600; color: var(--text-primary); margin-bottom: 0.5rem; }
.metric-score { display: flex; align-items: baseline; gap: 1rem; margin-bottom: 0.75rem; }
.score-value { font-size: 2rem; font-weight: 700; color: var(--accent-text-dark); }
.score-threshold { font-size: 0.9rem; color: var(--text-secondary); }

.no-metrics-message { text-align: center; padding: 3rem; color: var(--text-secondary); }

/* Metrics Section Styles */
.metrics-section { margin-top: 40px; }
.metrics-container { display: flex; flex-direction: column; gap: 20px; }
.metric-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 16px; margin-bottom: 20px; }
.metric-item { display: flex; flex-direction: column; padding: 12px; background: var(--panel-bg); border-radius: 6px; }
.metric-highlight { background: var(--primary-light); border-left: 4px solid var(--primary-color); padding: 16px; margin: 20px 0; border-radius: 4px; font-size: 1.1rem; }
.highlight-value { font-weight: 700; color: var(--primary-dark); font-size: 1.3rem; }
.metric-summary { background: var(--primary-light); border: 2px solid var(--primary-color); }
.alert { padding: 16px; border-radius: 6px; margin-bottom: 20px; }
.alert-warning { background: #fff3cd; color: #856404; border: 1px solid #ffeaa7; }

/* Timeline Styles */
.intervention-timeline { margin-top: 24px; padding: 16px; background: var(--panel-bg); border-radius: 6px; }
.timeline-container { position: relative; margin: 20px 0; }
.timeline-bar { height: 40px; background: #e0e0e0; border-radius: 20px; position: relative; overflow: hidden; }
.intervention-marker { position: absolute; height: 100%; background: var(--primary-color); opacity: 0.8; transition: opacity var(--duration-fast); }
.intervention-marker:hover { opacity: 1; }
.timeline-labels { display: flex; justify-content: space-between; margin-top: 8px; font-size: 0.875rem; color: var(--text-secondary); }
.timeline-legend { display: flex; gap: 20px; margin-top: 16px; font-size: 0.875rem; }
.legend-item { display: flex; align-items: center; gap: 8px; }
.legend-automated, .legend-manual { width: 20px; height: 12px; border-radius: 2px; }
.legend-automated { background: #e0e0e0; }
.legend-manual { background: var(--primary-color); }
"""

    return css_content


def _render_metrics_section(exploration_metrics, analysis_metrics, app_info=None):
    """
    Render exploration and analysis metrics section.
    This is a simplified inline version to avoid importing metrics_view.

    Args:
        exploration_metrics: Optional dict of exploration metrics
        analysis_metrics: Optional dict of analysis metrics
        app_info: Optional dict of app metadata (package, main_activity,
            device_model, sdk_version, test_date, test_duration). When
            present, an "App Information" card is appended after the
            Analysis Phase card so this metadata sits with the run's
            other provenance facts rather than as a standalone Visual
            Design header block.

    Returns:
        str: HTML for the metrics section
    """
    html = """
    <div class="metrics-section">
        <h2>Exploration & Analysis Metrics</h2>
        <div class="metrics-container">
    """

    if exploration_metrics:
        exploration = exploration_metrics.get('exploration', {})
        coverage = exploration_metrics.get('coverage', {})
        manual = exploration_metrics.get('manual_intervention', {})

        activities_reached = coverage.get('activities_reached', 0)
        total_activities = coverage.get('total_activities', 0)
        activity_coverage = f"{activities_reached}/{total_activities}" if total_activities else str(activities_reached)

        html += f"""
        <div class="metric-card">
            <h3>Exploration Phase</h3>
            <div class="metric-grid">
                <div class="metric-item">
                    <span class="metric-label">Duration</span>
                    <span class="metric-value">{exploration.get('duration_minutes', 0)} min</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">States Visited</span>
                    <span class="metric-value">{coverage.get('screens_visited', 0)}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Events Performed</span>
                    <span class="metric-value">{coverage.get('events_performed', 0)}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Transitions</span>
                    <span class="metric-value">{coverage.get('num_transitions', 0)}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Screens/Minute</span>
                    <span class="metric-value">{coverage.get('screens_per_minute', 0)}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Activity Coverage</span>
                    <span class="metric-value">{activity_coverage}</span>
                </div>
            </div>
            <h4>Manual Intervention</h4>
            <div class="metric-grid">
                <div class="metric-item">
                    <span class="metric-label">Interventions</span>
                    <span class="metric-value">{manual.get('intervention_count', 0)}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Manual Time</span>
                    <span class="metric-value">{manual.get('total_manual_minutes', 0):.1f} min</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Automation Rate</span>
                    <span class="metric-value">{manual.get('automation_rate_percent', 0):.1f}%</span>
                </div>
            </div>
        </div>
        """
    else:
        html += """
        <div class="alert alert-warning">
            Exploration metrics not found. Run exploration before generating report.
        </div>
        """

    if analysis_metrics:
        duration_secs = analysis_metrics.get('analysis_duration_seconds') or 0
        screens_analyzed = analysis_metrics.get('screens_analyzed', 0)

        # Only render duration when the run record contains a real value.
        duration_html = ""
        if duration_secs > 0:
            duration_html = f"""
                <div class="metric-item">
                    <span class="metric-label">Duration</span>
                    <span class="metric-value">{duration_secs / 60:.1f} min</span>
                </div>"""

        html += f"""
        <div class="metric-card">
            <h3>Analysis Phase</h3>
            <div class="metric-grid">{duration_html}
                <div class="metric-item">
                    <span class="metric-label">Screens Analysed</span>
                    <span class="metric-value">{screens_analyzed}</span>
                </div>
            </div>
        </div>
        """

    if app_info:
        # Test Duration (``time_spent``) is deliberately omitted here —
        # it duplicates Exploration Phase → Duration, which already
        # renders the same number in minutes above.
        _pkg = app_info.get('package', 'Unknown')
        _main = app_info.get('main_activity', 'Unknown')
        _dev = app_info.get('device_model', 'Unknown')
        _sdk = app_info.get('sdk_version', 'Unknown')
        _date = app_info.get('test_date', 'Unknown')
        # Same metric-card / metric-grid / metric-item structure as the
        # Exploration Phase / Manual Intervention / Analysis Phase cards
        # above so the tab reads as one consistent surface. The grid's
        # auto-fit minmax(150px, 1fr) handles long values (package,
        # main_activity) without layout breakage.
        # App Info card. Uses the ``metric-card--app-info`` modifier so its
        # grid shows TWO columns instead of the default auto-fit-150px —
        # the string values (package / main activity / test date) read
        # better with more horizontal room per cell, 2-up, on a desktop
        # card width. Collapses to one column on narrow viewports.
        html += f"""
        <div class="metric-card metric-card--app-info">
            <h3>App Information</h3>
            <div class="metric-grid">
                <div class="metric-item">
                    <span class="metric-label">Package</span>
                    <span class="metric-value">{_pkg}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Main Activity</span>
                    <span class="metric-value">{_main}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Device Model</span>
                    <span class="metric-value">{_dev}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Android SDK</span>
                    <span class="metric-value">{_sdk}</span>
                </div>
                <div class="metric-item">
                    <span class="metric-label">Test Date</span>
                    <span class="metric-value">{_date}</span>
                </div>
            </div>
        </div>
        """

    html += """
        </div>
    </div>
    """

    return html


def generate_html_report(analysis_results, output_dir, utg_data, navigation_data=None,
                         quality_results=None, app_scores=None, app_name=None,
                         exploration_metrics=None, analysis_metrics=None,
                         scanner_comparison_results=None,
                         playstore_results=None):
    """
    Generate a complete HTML report with app quality assessment metrics.

    Args:
        analysis_results: List of screenshot analysis results
        output_dir: Directory to save the report
        utg_data: UI transition graph data
        navigation_data: Navigation analysis data
        quality_results: Quality metrics results
        app_scores: Pre-calculated app scores from the model layer
        app_name: Display name for the app
        exploration_metrics: Optional exploration phase metrics
        analysis_metrics: Optional analysis phase metrics
        scanner_comparison_results: Optional scanner comparison results dict

    Returns:
        dict: Contains 'html' (report content), 'resources' (files to copy), and 'filename'
    """
    import logging
    logger = logging.getLogger(__name__)

    css_content = generate_css()

    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # Define required resources (controller will handle copying)
    required_resources = {
        'css': {
            'style.css': css_content  # CSS content to write
        },
        'files': {
            # JavaScript and CSS files from droidbot resources
            'stylesheets/jquery.min.js': os.path.join(project_dir, "..", "droidbot", "resources", "stylesheets", "jquery.min.js"),
            'stylesheets/vis.min.js': os.path.join(project_dir, "..", "droidbot", "resources", "stylesheets", "vis.min.js"),
            'stylesheets/vis.min.css': os.path.join(project_dir, "..", "droidbot", "resources", "stylesheets", "vis.min.css"),
            'stylesheets/bootstrap.min.js': os.path.join(project_dir, "..", "droidbot", "resources", "stylesheets", "bootstrap.min.js"),
            'stylesheets/bootstrap.min.css': os.path.join(project_dir, "..", "droidbot", "resources", "stylesheets", "bootstrap.min.css"),
            'stylesheets/droidbotUI.js': os.path.join(project_dir, "..", "droidbot", "resources", "stylesheets", "droidbotUI.js"),
            'stylesheets/droidbotUI.css': os.path.join(project_dir, "..", "droidbot", "resources", "stylesheets", "droidbotUI.css"),
            # Brand logo - copied alongside the report so <img src="assets/logo.png">
            # in dashboard_view resolves locally. Swap the source file at
            # app_judge/views/assets/logo.png to rebrand.
            'assets/logo.png': os.path.join(project_dir, "views", "assets", "logo.png"),
        }
    }

    if app_scores is None:
        app_scores = {}

    if app_name is None:
        app_name = 'Unknown App'

    app_info = {
        'app_name': app_name,
        'package': utg_data.get('app_package', 'Unknown'),
        'main_activity': utg_data.get('app_main_activity', 'Unknown'),
        'device_model': utg_data.get('device_model_number', 'Unknown'),
        'sdk_version': utg_data.get('device_sdk_version', 'Unknown'),
        'test_date': utg_data.get('test_date', datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        'test_duration': f"{utg_data.get('time_spent', 0):.2f} seconds",
        'screens_analyzed': app_scores.get('screen_count', len(analysis_results)),
        'total_screens': utg_data.get('num_nodes', 0)
    }

    has_scanner = bool(scanner_comparison_results)
    layout = get_dashboard_layout(app_name, has_scanner_comparison=has_scanner)

    # Render the color/visual design assessment tab
    quality_rating = app_scores.get('quality_rating', app_scores.get('mental_health_rating', 'positive'))
    quality_description = app_scores.get('quality_description', app_scores.get('mental_health_description', 'The app uses colours that support visual quality.'))
    balance_rating = app_scores.get('balance_rating', 'Harmonious')
    balance_description = app_scores.get('balance_description', 'The colour palette shows good visual consistency.')

    color_assessment_html = render_color_assessment(
        app_info,
        app_scores,
        analysis_results,
        quality_rating,
        quality_description,
        balance_rating,
        balance_description
    )

    # Render the navigation assessment tab
    navigation_assessment_html = render_navigation_assessment(navigation_data)

    # are rendered outside quality_view.
    from app_judge.views.quality_view import (
        render_dimension_summary_and_themes,
        render_dimension_hero_card,
        render_llm_subscores_card,
    )
    if quality_results:
        _dims = quality_results.get("metrics", quality_results.get("dimensions", {}))
        vd_data = _dims.get("visual_design", {})
        vd_hero = render_dimension_hero_card(vd_data, "Visual Design")
        if vd_hero:
            color_assessment_html = vd_hero + color_assessment_html
        vd_subscores = render_llm_subscores_card(vd_data, "visual_design")
        if vd_subscores:
            color_assessment_html += vd_subscores
        vd_themes = render_dimension_summary_and_themes(vd_data, "Visual Design")
        if vd_themes:
            color_assessment_html += vd_themes

        nav_data = _dims.get("navigation_clarity", {})
        nav_hero = render_dimension_hero_card(nav_data, "Navigation Clarity")
        if nav_hero:
            navigation_assessment_html = nav_hero + navigation_assessment_html
        nav_subscores = render_llm_subscores_card(nav_data, "navigation_clarity")
        if nav_subscores:
            navigation_assessment_html += nav_subscores
        nav_themes = render_dimension_summary_and_themes(nav_data, "Navigation Clarity")
        if nav_themes:
            navigation_assessment_html += nav_themes

    # Render the quality metrics tab
    _primary_model = ((analysis_metrics or {}).get("models") or {}).get("primary_vision", "")
    quality_html = render_quality_metrics(quality_results, _primary_model) if quality_results else '<div class="no-metrics-message">Quality metrics analysis not available.</div>'

    # Render the exploration & analysis metrics section
    metrics_html = _render_metrics_section(exploration_metrics, analysis_metrics, app_info=app_info)

    # Render the scores explanation tab
    scores_explanation_html = render_scores_explanation()

    # Insert rendered tab content into the layout
    # Replace the quality score placeholder
    layout = layout.replace(
        '                <div id="quality-score" class="tab-panel">\n                    <!-- Content will be inserted here -->\n                </div>',
        f'                <div id="quality-score" class="tab-panel">\n{quality_html}\n                </div>'
    )

    # Replace the visual design placeholder
    layout = layout.replace(
        '                <div id="visual-design" class="tab-panel inactive-tab">\n                    <!-- Content will be inserted here -->\n                </div>',
        f'                <div id="visual-design" class="tab-panel inactive-tab">\n{color_assessment_html}\n                </div>'
    )

    # Replace the navigation assessment placeholder
    layout = layout.replace(
        '                <div id="navigation-assessment" class="tab-panel inactive-tab">\n                    <!-- Content will be inserted here -->\n                </div>',
        f'                <div id="navigation-assessment" class="tab-panel inactive-tab">\n{navigation_assessment_html}\n                </div>'
    )

    # Render real accessibility and content quality tabs, and append the
    # LLM sub-ratings card to each so every scored dimension tab shows its
    # component breakdown consistently.
    accessibility_html = render_accessibility_assessment(quality_results, analysis_results) if quality_results else '<div class="no-metrics-message">Accessibility analysis not available.</div>'
    content_quality_html = render_content_quality_assessment(quality_results, analysis_results) if quality_results else '<div class="no-metrics-message">Content quality analysis not available.</div>'
    if quality_results:
        a11y_data = _dims.get("accessibility", {})
        a11y_subscores = render_llm_subscores_card(a11y_data, "accessibility")
        if a11y_subscores:
            accessibility_html += a11y_subscores
        cq_data = _dims.get("content_quality", {})
        cq_subscores = render_llm_subscores_card(cq_data, "content_quality")
        if cq_subscores:
            content_quality_html += cq_subscores

    layout = layout.replace(
        '                <div id="accessibility" class="tab-panel inactive-tab">\n                    <!-- Content will be inserted here -->\n                </div>',
        f'                <div id="accessibility" class="tab-panel inactive-tab">\n{accessibility_html}\n                </div>'
    )

    layout = layout.replace(
        '                <div id="content-quality" class="tab-panel inactive-tab">\n                    <!-- Content will be inserted here -->\n                </div>',
        f'                <div id="content-quality" class="tab-panel inactive-tab">\n{content_quality_html}\n                </div>'
    )

    # Replace the exploration metrics placeholder
    layout = layout.replace(
        '                <div id="exploration-metrics" class="tab-panel inactive-tab">\n                    <!-- Content will be inserted here -->\n                </div>',
        f'                <div id="exploration-metrics" class="tab-panel inactive-tab">\n{metrics_html}\n                </div>'
    )

    # Replace the scanner comparison placeholder (if present)
    # Always render the Scanner Comparison tab. When scanner results are
    # missing, render_scanner_comparison emits an explicit empty state.
    scanner_html = render_scanner_comparison(scanner_comparison_results)
    if scanner_html:
        layout = layout.replace(
            '                <div id="scanner-comparison" class="tab-panel inactive-tab">\n                    <!-- Content will be inserted here -->\n                </div>',
            f'                <div id="scanner-comparison" class="tab-panel inactive-tab">\n{scanner_html}\n                </div>'
        )

    # Replace the Play Store comparison placeholder
    if playstore_results:
        from app_judge.views.playstore_view import render_playstore_comparison
        playstore_html = render_playstore_comparison(playstore_results)
    else:
        playstore_html = '<div style="padding:2rem;color:#6b7280;">Play Store data not available. Install google-play-scraper: pip install google-play-scraper</div>'
    layout = layout.replace(
        '                <div id="playstore-comparison" class="tab-panel inactive-tab">\n                    <!-- Content will be inserted here -->\n                </div>',
        f'                <div id="playstore-comparison" class="tab-panel inactive-tab">\n{playstore_html}\n                </div>'
    )

    # Replace the scores explanation placeholder
    layout = layout.replace(
        '                <div id="scores-explanation" class="tab-panel inactive-tab">\n                    <!-- Content will be inserted here -->\n                </div>',
        f'                <div id="scores-explanation" class="tab-panel inactive-tab">\n{scores_explanation_html}\n                </div>'
    )

    footer_script = get_footer_script()
    layout = layout.replace('    <!-- JavaScript will be inserted here -->', footer_script)

    return {
        'html': layout,
        'resources': required_resources,
        'filename': 'app_judge_report.html'
    }
