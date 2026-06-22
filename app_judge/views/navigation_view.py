#!/usr/bin/env python3
"""Render the navigation assessment tab and graph metrics."""

import logging
from collections import deque

logger = logging.getLogger(__name__)


def _compute_navigation_depth(navigation_data):
    """
    Compute BFS shortest-path depth from homepage(s) to every other node.
    Also identify key screens (settings, help, login, profile, form).

    Mutates navigation_data in-place by adding:
      - depth_by_node: {node_id: int}
      - key_screen_paths: {node_id: {depth, screen_type}}
      - avg_navigation_depth: float

    Returns the augmented navigation_data.
    """
    if not navigation_data or not navigation_data.get("nodes"):
        return navigation_data

    nodes = navigation_data["nodes"]
    edges = navigation_data.get("edges", [])

    adj = {}
    for edge in edges:
        src = edge.get("source")
        tgt = edge.get("target")
        if src and tgt:
            adj.setdefault(src, []).append(tgt)

    homepage_ids = []
    for node in nodes:
        if "id" not in node:
            continue
        sa = node.get("screen_analysis", {})
        sc = node.get("screen_classification", {})
        if sa.get("is_homepage") or sc.get("screen_type") == "home":
            homepage_ids.append(node["id"])

    # Fallback: if no homepage detected, use the node with the most outgoing
    # edges (likely the root/entry point of the app).
    if not homepage_ids and nodes and edges:
        out_degree = {}
        for edge in edges:
            src = edge.get("source")
            if src:
                out_degree[src] = out_degree.get(src, 0) + 1
        if out_degree:
            best = max(out_degree, key=out_degree.get)
            homepage_ids = [best]
            logger.info(f"No homepage detected; using node {best} "
                        f"(highest out-degree: {out_degree[best]}) as BFS root")

    # BFS from all homepages simultaneously
    depth_by_node = {}
    if homepage_ids:
        queue = deque()
        for hp in homepage_ids:
            depth_by_node[hp] = 0
            queue.append(hp)

        while queue:
            current = queue.popleft()
            for neighbour in adj.get(current, []):
                if neighbour not in depth_by_node:
                    depth_by_node[neighbour] = depth_by_node[current] + 1
                    queue.append(neighbour)

    # Identify key screens and their depths
    key_types = {"settings", "help", "login", "profile", "form"}
    key_screen_paths = {}
    for node in nodes:
        sc = node.get("screen_classification", {})
        stype = (sc.get("screen_type") or "").lower()
        if stype in key_types:
            nid = node["id"]
            key_screen_paths[nid] = {
                "depth": depth_by_node.get(nid),
                "screen_type": stype,
            }

    key_depths = [v["depth"] for v in key_screen_paths.values()
                  if v["depth"] is not None]
    avg_depth = round(sum(key_depths) / len(key_depths), 1) if key_depths else None

    navigation_data["depth_by_node"] = depth_by_node
    navigation_data["key_screen_paths"] = key_screen_paths
    navigation_data["avg_navigation_depth"] = avg_depth

    return navigation_data


def render_navigation_assessment(navigation_data):
    """
    Renders the navigation assessment tab HTML.

    Args:
        navigation_data: Dictionary containing nodes and edges data

    Returns:
        str: HTML for the navigation assessment tab
    """
    import json
    import logging

    logger = logging.getLogger(__name__)

    if navigation_data:
        logger.info(
            f"Navigation data contains {len(navigation_data.get('nodes', []))} nodes "
            f"and {len(navigation_data.get('edges', []))} edges"
        )
    else:
        logger.warning("Navigation data is None!")

    class CustomEncoder(json.JSONEncoder):
        def default(self, obj):
            try:
                return super().default(obj)
            except TypeError:
                return str(obj)

    # Compute BFS depth from homepage and key screen paths
    if navigation_data and navigation_data.get("nodes"):
        _compute_navigation_depth(navigation_data)

    navigation_json = json.dumps(navigation_data, cls=CustomEncoder) if navigation_data else "{}"
    logger.info(f"Navigation JSON string length: {len(navigation_json)}")

    # Empty data guard
    if (not navigation_data or not navigation_data.get("nodes")
            or len(navigation_data.get("nodes", [])) == 0):
        return """
        <div class="dashboard-grid">
            <div class="dashboard-card span-12">
                <div class="card-header">
                    <h3 class="card-title">
                        <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                                  d="M4 5a1 1 0 011-1h14a1 1 0 011 1v2a1 1 0 01-1 1H5a1 1 0 01-1-1V5z
                                     M4 13a1 1 0 011-1h6a1 1 0 011 1v6a1 1 0 01-1 1H5a1 1 0 01-1-1v-6z
                                     M16 13a1 1 0 011-1h2a1 1 0 011 1v6a1 1 0 01-1 1h-2a1 1 0 01-1-1v-6z" />
                        </svg>
                        App Navigation Graph
                    </h3>
                </div>
                <div style="padding: 3rem; text-align: center; background-color: #f9fafb;
                            border-radius: 8px; margin: 1.5rem 0;">
                    <h3 style="margin-bottom: 1rem; color: #6b7280;">No Navigation Data Available</h3>
                    <p style="color: #6b7280;">Unable to generate navigation graph. This could be due to:</p>
                    <ul style="list-style-type: disc; display: inline-block; text-align: left;
                               margin-top: 1rem; color: #6b7280;">
                        <li>The app exploration process did not capture enough screens</li>
                        <li>The structure data is not available for analysis</li>
                        <li>Incompatible XML file format</li>
                    </ul>
                    <p style="margin-top: 1.5rem; color: #6b7280;">
                        You can try running the exploration again with a longer timeout period.
                    </p>
                </div>
            </div>
        </div>
        """


    # HTML structure

    html_content = f"""
<div class="dashboard-grid">
    <div class="dashboard-card span-12">
        <div class="card-header">
            <h3 class="card-title">
                <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                          d="M4 5a1 1 0 011-1h14a1 1 0 011 1v2a1 1 0 01-1 1H5a1 1 0 01-1-1V5z
                             M4 13a1 1 0 011-1h6a1 1 0 011 1v6a1 1 0 01-1 1H5a1 1 0 01-1-1v-6z
                             M16 13a1 1 0 011-1h2a1 1 0 011 1v6a1 1 0 01-1 1h-2a1 1 0 01-1-1v-6z" />
                </svg>
                App Navigation Graph
            </h3>
            <div class="navigation-controls">
                <button id="zoom-in" class="nav-control-btn" title="Zoom In">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                              d="M12 6v6m0 0v6m0-6h6m-6 0H6" />
                    </svg>
                </button>
                <button id="zoom-out" class="nav-control-btn" title="Zoom Out">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M18 12H6" />
                    </svg>
                </button>
                <button id="reset-view" class="nav-control-btn" title="Reset View">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                              d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003
                                 8.003 0 01-15.357-2m15.357 2H15" />
                    </svg>
                </button>
                <button id="toggle-fix" class="nav-control-btn" title="Fix Nodes (Currently: Nodes Float)">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                              d="M18.364 18.364A9 9 0 005.636 5.636m12.728 12.728A9 9 0
                                 015.636 5.636m12.728 12.728L5.636 5.636" />
                    </svg>
                </button>
                <button id="toggle-precise" class="nav-control-btn" title="Toggle Layout Mode">
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                              d="M4 8V4m0 0h4M4 4l5 5m11-1V4m0 0h-4m4 0l-5 5M4 16v4m0 0h4m-4
                                 0l5-5m11 5v-4m0 4h-4m4 0l-5-5" />
                    </svg>
                </button>
            </div>
        </div>
        <div id="navigation-container">
            <div id="app-navigation-graph"
                 style="width: 100%; height: 700px; border: 1px solid #ddd; background: #f9fafb;">
            </div>
            <div id="navigation-detail-panel">
                <div class="detail-panel-content">
                    <h4>Navigation Details</h4>
                    <p class="detail-instruction">
                        <div style="display: grid; grid-template-columns: auto 1fr; grid-gap: 5px;
                                    align-items: center; margin-bottom: 8px;">
                            <div style="display: flex; align-items: center;">
                                <span style="display: inline-block; width: 12px; height: 12px;
                                      background-color: #0ea5e9; border-radius: 2px; margin-right: 5px;"></span>
                                <span style="font-size: 0.85rem;">HomePage</span>
                            </div>
                            <div style="display: flex; align-items: center;">
                                <span style="display: inline-block; width: 12px; height: 12px;
                                      background-color: #10b981; border-radius: 2px; margin-right: 5px;"></span>
                                <span style="font-size: 0.85rem;">Key Screen</span>
                            </div>
                            <div style="display: flex; align-items: center;">
                                <span style="display: inline-block; width: 12px; height: 12px;
                                      background-color: #dc2626; border-radius: 2px; margin-right: 5px;"></span>
                                <span style="font-size: 0.85rem;">Login</span>
                            </div>
                            <div style="display: flex; align-items: center;">
                                <span style="display: inline-block; width: 12px; height: 12px;
                                      background-color: #8b5cf6; border-radius: 2px; margin-right: 5px;"></span>
                                <span style="font-size: 0.85rem;">Form</span>
                            </div>
                            <div style="display: flex; align-items: center;">
                                <span style="display: inline-block; width: 12px; height: 12px;
                                      background-color: #eab308; border-radius: 2px; margin-right: 5px;"></span>
                                <span style="font-size: 0.85rem;">General</span>
                            </div>
                        </div>
                        <span style="display: block; margin-top: 4px; font-size: 0.85rem;">
                            Click any screen or arrow for details
                        </span>
                    </p>

                    <div id="state-details" class="hidden">
                        <div class="state-preview">
                            <img id="state-image" src="" alt="State Screenshot">
                        </div>
                        <div class="state-info">
                            <h5 id="state-name">State Name</h5>
                            <div class="state-activity" id="state-activity">Activity: <span></span></div>
                            <!-- Screen Classification Section. Homepage
                                 state isn't shown here — the graph node's
                                 blue border + the "HomePage" legend entry
                                 already identify which screen is the hub. -->
                            <div id="screen-classification-panel" style="display:none; margin-top: 15px;">
                                <h5>Screen Classification</h5>
                                <div style="display: flex; margin-top: 10px; gap: 5px;
                                            align-items: center; flex-wrap: wrap;">
                                    <div id="screen-type-badge"
                                         style="font-weight: bold; padding: 4px 8px; border-radius: 4px;
                                                background-color: #f1f5f9; color: #64748b;">
                                        Type: unknown
                                    </div>
                                    <div id="screen-confidence-badge"
                                         style="font-weight: bold; padding: 4px 8px; border-radius: 4px;
                                                background-color: #f1f5f9; color: #64748b;">
                                        Confidence: LOW
                                    </div>
                                </div>
                                <div id="depth-info" style="margin-top: 10px; padding: 5px 0;">
                                    <span style="font-weight: bold;">Depth from Home: </span>
                                    <span id="depth-value">Unknown</span>
                                </div>
                            </div>
                        </div>
                    </div>

                    <div id="transition-details" class="hidden">
                        <h5>Transition Information</h5>
                        <div class="transition-states">
                            <div class="from-state">
                                <img id="from-state-img" src="" alt="From State">
                                <span>From</span>
                            </div>
                            <div class="transition-arrow">
                                <svg xmlns="http://www.w3.org/2000/svg" fill="none"
                                     viewBox="0 0 24 24" stroke="currentColor">
                                    <path stroke-linecap="round" stroke-linejoin="round"
                                          stroke-width="2" d="M14 5l7 7m0 0l-7 7m7-7H3" />
                                </svg>
                            </div>
                            <div class="to-state">
                                <img id="to-state-img" src="" alt="To State">
                                <span>To</span>
                            </div>
                        </div>
                        <div class="action-info">
                            <div class="action-label">Action:</div>
                            <div id="action-description" class="action-description">Tap on Button</div>
                        </div>
                        <div class="action-number">
                            <div class="action-label">Sequence:</div>
                            <div id="action-number-value" class="action-number-value">#3</div>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    </div>
</div>
"""


    # JavaScript: graph rendering + event handlers

    js_script = """
<script>
document.addEventListener('DOMContentLoaded', function() {
    let navigation;
    try {
        navigation = NAVIGATION_DATA_PLACEHOLDER;
    } catch (error) {
        console.error("Error parsing navigation data JSON:", error);
        navigation = { nodes: [], edges: [] };
    }
    let visNetwork = null;

    const KEY_SCREEN_TYPES = ['settings', 'help', 'profile'];
    // Login nodes use a distinct palette from general form screens.
    const LOGIN_TYPES = ['login'];
    const FORM_TYPES = ['form'];

    // Screen-type colour map
    function getScreenTypeStyle(screenType, isHomepage) {
        const st = (screenType || '').toLowerCase();

        if (isHomepage) {
            return {
                borderWidth: 4, borderColor: '#0ea5e9',
                color: { border: '#0ea5e9', background: '#e0f2fe',
                         highlight: { border: '#0284c7', background: '#bae6fd' } },
                font: { color: '#0369a1', bold: true }
            };
        }
        if (KEY_SCREEN_TYPES.includes(st)) {
            return {
                borderWidth: 4, borderColor: '#10b981',
                color: { border: '#10b981', background: '#d1fae5',
                         highlight: { border: '#059669', background: '#a7f3d0' } },
                font: { color: '#065f46', bold: true }
            };
        }
        if (LOGIN_TYPES.includes(st)) {
            return {
                borderWidth: 4, borderColor: '#dc2626',
                color: { border: '#dc2626', background: '#fee2e2',
                         highlight: { border: '#b91c1c', background: '#fecaca' } },
                font: { color: '#991b1b', bold: true }
            };
        }
        if (FORM_TYPES.includes(st)) {
            return {
                borderWidth: 3, borderColor: '#8b5cf6',
                color: { border: '#8b5cf6', background: '#ede9fe',
                         highlight: { border: '#7c3aed', background: '#ddd6fe' } },
                font: { color: '#5b21b6', bold: false }
            };
        }
        // Default / general
        return {
            borderWidth: 2, borderColor: '#eab308',
            color: { border: '#eab308', background: '#fef3c7',
                     highlight: { border: '#a16207', background: '#fde68a' } },
            font: { color: '#854d0e', bold: false }
        };
    }

    const container = document.getElementById('app-navigation-graph');

    function renderNavigationGraph(container, data) {
        if (!data || !data.nodes || !data.edges || data.nodes.length === 0) {
            container.innerHTML = '<div style="padding:2rem;text-align:center;">' +
                '<p>No navigation data available for this app.</p></div>';
            return null;
        }

        const nodes = data.nodes.map(function(node) {
            const sa = node.screen_analysis || {};
            const sc = node.screen_classification || {};
            const isHomepage = sa.is_homepage || false;
            const screenType = sc.screen_type || '';
            const finalLabel = sa.final_label || sc.screen_label || node.name;

            let cleanLabel = finalLabel.replace(/^(Critical: |HomePage: )/, '');

            let title = '<strong>' + (finalLabel || 'Unknown Screen') + '</strong><br>';
            title += 'Activity: ' + (node.activity || 'Unknown') + '<br>';
            title += 'Package: ' + (node.package || 'Unknown');
            if (screenType) title += '<br>Type: ' + screenType;
            if (sa.final_confidence) title += '<br>Confidence: ' + sa.final_confidence + '%';

            const style = getScreenTypeStyle(screenType, isHomepage);

            return {
                id: node.id,
                label: cleanLabel,
                image: node.image,
                shape: 'image',
                size: 80,
                title: title,
                activity: node.activity,
                'package': node['package'],
                isHomepage: isHomepage,
                screenType: screenType,
                finalLabel: finalLabel,
                finalConfidence: sa.final_confidence,
                screen_classification: sc,
                ...style
            };
        });

        const edges = data.edges.map(function(edge) {
            let actionText = edge.action || '';
            if (actionText.includes('click:')) {
                const match = actionText.match(/click:\\s*<([^>]+)>/);
                actionText = match ? 'clicked on ' + match[1].toLowerCase() : 'clicked';
            } else if (actionText.includes('scroll')) {
                actionText = actionText.toLowerCase().replace('_', ' ');
            } else if (actionText === 'back') {
                actionText = 'pressed back button';
            }
            return {
                id: edge.id, from: edge.source, to: edge.target,
                arrows: 'to', title: actionText,
                action: edge.action, sequence: edge.sequence
            };
        });

        try {
            const visData = {
                nodes: new vis.DataSet(nodes),
                edges: new vis.DataSet(edges)
            };

            const options = {
                nodes: {
                    borderWidth: 2, size: 50, mass: 2, margin: 12,
                    shadow: { enabled: true, color: 'rgba(0,0,0,0.2)', size: 5 },
                    shapeProperties: { useBorderWithImage: true, useImageSize: false },
                    font: { face: 'Arial', size: 14 },
                    scaling: { min: 30, max: 80 }
                },
                edges: {
                    color: { color: '#ca8a04', highlight: '#eab308', hover: '#fbbf24' },
                    width: 2, hoverWidth: 3, selectionWidth: 3,
                    smooth: { type: 'dynamic', forceDirection: 'horizontal', roundness: 0.5 }
                },
                physics: {
                    enabled: true,
                    stabilization: { enabled: true, iterations: 2000, updateInterval: 50, fit: true },
                    barnesHut: {
                        gravitationalConstant: -10000, centralGravity: 0.05,
                        springLength: 300, springConstant: 0.02,
                        damping: 0.09, avoidOverlap: 1.0
                    },
                    solver: 'barnesHut'
                },
                interaction: {
                    hover: true, navigationButtons: true, keyboard: true,
                    multiselect: false, zoomView: true, dragNodes: true, dragView: true,
                    selectable: true, selectConnectedEdges: false,
                    hoverConnectedEdges: false, tooltipDelay: 300
                },
                layout: {
                    improvedLayout: true,
                    hierarchical: {
                        enabled: true, direction: 'LR', sortMethod: 'directed',
                        nodeSpacing: 180, levelSeparation: 250, treeSpacing: 300
                    }
                }
            };

            const network = new vis.Network(container, visData, options);
            network.once('stabilizationIterationsDone', function() {
                network.fit({ animation: { duration: 1000, easingFunction: 'easeOutQuint' } });
            });
            return network;
        } catch (error) {
            console.error("Error creating navigation graph:", error);
            container.innerHTML = '<div style="padding:2rem;text-align:center;color:#ef4444;">' +
                '<p>Error rendering navigation graph: ' + error.message + '</p></div>';
            return null;
        }
    }

    // Render
    try {
        if (typeof vis === 'undefined') {
            container.innerHTML = '<div style="padding:2rem;text-align:center;color:#ef4444;">' +
                '<p>Error: vis.js library is not loaded</p></div>';
            return;
        }
        visNetwork = renderNavigationGraph(container, navigation);
    } catch (error) {
        console.error("Error rendering navigation graph:", error);
        container.innerHTML = '<div style="padding:2rem;text-align:center;color:#ef4444;">' +
            '<p>Error: ' + error.message + '</p></div>';
    }

    // Zoom controls
    document.getElementById('zoom-in').addEventListener('click', function() {
        if (visNetwork) visNetwork.moveTo({ scale: visNetwork.getScale() * 1.2 });
    });
    document.getElementById('zoom-out').addEventListener('click', function() {
        if (visNetwork) visNetwork.moveTo({ scale: visNetwork.getScale() * 0.8 });
    });
    document.getElementById('reset-view').addEventListener('click', function() {
        if (visNetwork) visNetwork.fit({ animation: { duration: 500, easingFunction: 'easeInOutQuad' } });
    });

    var physicsEnabled = true;
    document.getElementById('toggle-fix').addEventListener('click', function() {
        if (visNetwork) {
            physicsEnabled = !physicsEnabled;
            visNetwork.setOptions({ physics: { enabled: physicsEnabled } });
            this.title = physicsEnabled ?
                "Fix Nodes (Currently: Nodes Float)" :
                "Enable Physics (Currently: Nodes Fixed)";
        }
    });

    var preciseMode = true;
    document.getElementById('toggle-precise').addEventListener('click', function() {
        if (visNetwork) {
            preciseMode = !preciseMode;
            visNetwork.setOptions({
                layout: { hierarchical: {
                    enabled: preciseMode, direction: 'LR', sortMethod: 'directed',
                    nodeSpacing: 180, levelSeparation: 250, treeSpacing: 300
                }}
            });
            this.title = preciseMode ? "Disable Precise Positioning" : "Enable Free Positioning";
        }
        if (visNetwork) {
            setTimeout(function() {
                visNetwork.fit({ animation: { duration: 800, easingFunction: 'easeOutQuint' } });
            }, 500);
        }
    });

    // ------------------------------------------------------------------
    // Node / Edge selection handlers
    // ------------------------------------------------------------------
    if (visNetwork) {
        visNetwork.on("click", function(params) {
            if (params.nodes.length > 0) {
                visNetwork.selectNodes(params.nodes, false);
                visNetwork.emit("selectNode", params);
            } else if (params.edges.length > 0) {
                visNetwork.selectEdges(params.edges);
                visNetwork.emit("selectEdge", params);
            }
        });

        visNetwork.on("selectNode", function(params) {
            var nodeId = params.nodes[0];
            if (!nodeId) return;
            var selectedNode = navigation.nodes.find(function(n) { return n.id === nodeId; });
            if (!selectedNode) return;

            document.getElementById('state-details').classList.remove('hidden');
            document.getElementById('transition-details').classList.add('hidden');

            var sa = selectedNode.screen_analysis || {};
            var sc = selectedNode.screen_classification || {};

            document.getElementById('state-name').textContent =
                sa.final_label || sc.screen_label || selectedNode.name || 'Unknown State';
            document.getElementById('state-activity').querySelector('span').textContent =
                selectedNode.activity || 'N/A';

            // Screenshot
            var stateImage = document.getElementById('state-image');
            if (selectedNode.image) {
                stateImage.src = selectedNode.image;
                stateImage.style.display = 'block';
            } else {
                stateImage.style.display = 'none';
            }

            // Screen Classification panel
            var classPanel = document.getElementById('screen-classification-panel');
            classPanel.style.display = 'block';

            // Screen type badge
            var stBadge = document.getElementById('screen-type-badge');
            var screenType = sc.screen_type || 'unknown';
            stBadge.textContent = 'Type: ' + screenType;
            var typeColors = {
                'home': '#0ea5e9', 'settings': '#10b981', 'help': '#10b981',
                'profile': '#10b981', 'login': '#dc2626', 'form': '#8b5cf6',
                'content': '#6366f1', 'error': '#ef4444', 'navigation': '#f59e0b'
            };
            var tc = typeColors[screenType.toLowerCase()] || '#94a3b8';
            stBadge.style.backgroundColor = tc;
            stBadge.style.color = '#ffffff';

            // Screen confidence badge
            var scBadge = document.getElementById('screen-confidence-badge');
            var scConf = sc.confidence || 'LOW';
            // LLM classifier emits a numeric 0-100 confidence; heuristic
            // fallback emits the string 'LOW'/'MEDIUM'/'HIGH'. Only append
            // "%" for the numeric path so we don't render "LOW%".
            var scConfText = (typeof scConf === 'number') ? (scConf + '%') : scConf;
            scBadge.textContent = 'Confidence: ' + scConfText;
            var confColors = { 'HIGH': '#10b981', 'MEDIUM': '#f59e0b', 'LOW': '#ef4444' };
            scBadge.style.backgroundColor = confColors[scConf] || '#94a3b8';
            scBadge.style.color = '#ffffff';

            // Depth from Home
            var depthVal = document.getElementById('depth-value');
            var depthMap = navigation.depth_by_node || {};
            if (nodeId in depthMap) {
                var d = depthMap[nodeId];
                depthVal.textContent = d + ' step' + (d !== 1 ? 's' : '') + ' from homepage';
            } else if (sa.is_homepage) {
                depthVal.textContent = '0 (this is a homepage)';
            } else {
                depthVal.textContent = 'Unreachable from homepage';
            }
        });

        visNetwork.on("selectEdge", function(params) {
            var edgeId = params.edges[0];
            if (!edgeId) return;
            var selectedEdge = navigation.edges.find(function(e) { return e.id === edgeId; });
            if (!selectedEdge) return;
            var sourceNode = navigation.nodes.find(function(n) { return n.id === selectedEdge.source; });
            var targetNode = navigation.nodes.find(function(n) { return n.id === selectedEdge.target; });
            if (!sourceNode || !targetNode) return;

            document.getElementById('state-details').classList.add('hidden');
            document.getElementById('transition-details').classList.remove('hidden');

            var fromImg = document.getElementById('from-state-img');
            var toImg = document.getElementById('to-state-img');
            if (sourceNode.image) { fromImg.src = sourceNode.image; fromImg.style.display = 'block'; }
            else { fromImg.style.display = 'none'; }
            if (targetNode.image) { toImg.src = targetNode.image; toImg.style.display = 'block'; }
            else { toImg.style.display = 'none'; }

            document.getElementById('action-description').textContent = selectedEdge.action || 'Unknown Action';
            document.getElementById('action-number-value').textContent = '#' + (selectedEdge.sequence || '?');
        });
    }
});
</script>
"""

    # Substitute navigation data
    js_script = js_script.replace(
        "navigation = NAVIGATION_DATA_PLACEHOLDER;",
        f"navigation = {navigation_json};"
    )


    # Navigation efficiency metrics

    metrics_section = """
    <div class="dashboard-card span-12" style="margin-top: 2rem;">
        <div class="card-header">
            <h3 class="card-title">Navigation Efficiency Metrics</h3>
        </div>
        <div class="statistics-grid">
            <div class="stat-card">
                <h4>Unique Screens</h4>
                <div class="stat-value" id="total-screens">-</div>
                <div class="stat-label">Distinct app states</div>
            </div>
            <div class="stat-card">
                <h4>Navigation Transitions</h4>
                <div class="stat-value" id="total-transitions">-</div>
                <div class="stat-label">User Actions</div>
            </div>
            <div class="stat-card">
                <h4>Avg Nav Depth</h4>
                <div class="stat-value" id="avg-nav-depth">-</div>
                <div class="stat-label">Steps to Key Screens</div>
            </div>
            <div class="stat-card">
                <h4>Dead Ends</h4>
                <div class="stat-value" id="dead-ends">-</div>
                <div class="stat-label">Isolated Screens</div>
            </div>
        </div>
    </div>

    <script>
    document.addEventListener('DOMContentLoaded', function() {
        const nav = NAVIGATION_DATA_PLACEHOLDER;

        if (nav && nav.nodes && nav.edges) {
            document.getElementById('total-screens').textContent = nav.nodes.length;
            document.getElementById('total-transitions').textContent = nav.edges.length;

            // Avg navigation depth (computed in Python)
            var avgDepth = nav.avg_navigation_depth;
            document.getElementById('avg-nav-depth').textContent =
                avgDepth !== null && avgDepth !== undefined ? avgDepth : 'N/A';

            // Dead ends
            var nodesWithOutgoing = {};
            nav.edges.forEach(function(e) { nodesWithOutgoing[e.source] = true; });
            var deadEnds = nav.nodes.filter(function(n) { return !nodesWithOutgoing[n.id]; }).length;
            document.getElementById('dead-ends').textContent = deadEnds;
        }
    });
    </script>
    """

    metrics_section = metrics_section.replace(
        "const nav = NAVIGATION_DATA_PLACEHOLDER;",
        f"const nav = {navigation_json};"
    )

    return html_content + js_script + metrics_section
