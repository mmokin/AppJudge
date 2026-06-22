#!/usr/bin/env python3
"""Navigation analysis helpers for DroidBot UI Transition Graph data."""

import os
import json
import logging
import networkx as nx
from collections import defaultdict

def extract_navigation_graph(output_dir, debug_dir=None):
    """
    Extract navigation graph data from the UTG file.

    Args:
        output_dir: Directory containing UTG data (read-only exploration folder).
        debug_dir: Optional directory to write a ``debug_utg.json`` copy of the
            parsed UTG payload. If ``None`` the debug dump is skipped entirely.
            Pass the per-run ``run_dir`` to keep exploration folders untouched.

    Returns:
        dict: Nodes and edges representing the app's navigation structure
    """
    import logging
    logger = logging.getLogger(__name__)
    
    utg_file_path = os.path.join(output_dir, "utg.js")
    logger.info(f"Looking for UTG file at: {utg_file_path}")
    
    if not os.path.exists(utg_file_path):
        logger.error(f"Error: UTG file not found at {utg_file_path}")
        
        index_path = os.path.join(output_dir, "index.html")
        if os.path.exists(index_path):
            logger.info(f"Found index.html - attempting to extract UTG data from there")
            
            try:
                with open(index_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                    
                if "var utg = " in content:
                    logger.info("Found UTG data in index.html")
                    utg_file_path = index_path
                else:
                    logger.warning("No UTG data found in index.html")
                    return None
            except Exception as e:
                logger.error(f"Error trying to check index.html: {e}")
                return None
        else:
            logger.warning("No alternative data sources found")
            return None
    
    # Read the UTG.js file
    try:
        with open(utg_file_path, 'r', encoding='utf-8') as f:
            utg_content = f.read()
            logger.info(f"Successfully read UTG file, {len(utg_content)} characters")
        
        # Extract the JSON part (after "var utg = ")
        json_marker = "var utg = "
        if json_marker in utg_content:
            json_start = utg_content.find(json_marker) + len(json_marker)
            json_content = utg_content[json_start:]
            
            # If it's the index.html, the content might be in a script tag
            if utg_file_path.endswith('index.html'):
                if '</script>' in json_content:
                    script_end = json_content.find('</script>')
                    json_content = json_content[:script_end].strip()
                    logger.info("Extracted JSON from script tag in index.html")
            
            # Trim any trailing semicolon if present
            if json_content.strip().endswith(';'):
                json_content = json_content.strip()[:-1]
                
            logger.info(f"Extracted JSON data, {len(json_content)} characters")
            
            # Test if it looks like valid JSON (starts with { or [)
            if not json_content.strip().startswith('{') and not json_content.strip().startswith('['):
                logger.warning(f"Extracted content doesn't look like JSON. First 100 chars: {json_content[:100]}")
                
            # Optional parsed-UTG copy for the analysis run directory. The
            # exploration folder remains unchanged.
            if debug_dir:
                try:
                    os.makedirs(debug_dir, exist_ok=True)
                    debug_json_path = os.path.join(debug_dir, "debug_utg.json")
                    with open(debug_json_path, 'w', encoding='utf-8') as f:
                        f.write(json_content)
                    logger.info(f"Wrote debug JSON to {debug_json_path}")
                except Exception as e:
                    logger.warning(f"Could not write debug JSON: {e}")
        else:
            logger.error(f"Could not find 'var utg = ' marker in the file")
            return None
            
        try:
            utg_data = json.loads(json_content)
            logger.info("Successfully parsed UTG JSON data")
        except Exception as e:
            logger.error(f"Error parsing UTG JSON data: {e}")
            return None
    except Exception as e:
        logger.error(f"Error reading UTG file: {e}")
        return None
    
    nodes = []
    edges = []
    
    # Activities to exclude (system activities not part of the app)
    excluded_activities = [
        "NexusLauncherActivity",
        "com.google.android.apps.nexuslauncher.NexusLauncherActivity",
        "com.android.launcher3.Launcher",
        "com.android.systemui"
    ]
    
    # Keep track of already processed structure_strs to avoid duplicates
    processed_structure_strs = set()
    structure_str_to_node = {}
    
    # Debug the UTG data to understand what's available
    logger.info(f"UTG data contains {len(utg_data.get('nodes', []))} nodes and {len(utg_data.get('edges', []))} edges")
    
    if utg_data.get('nodes'):
        first_node = utg_data['nodes'][0]
        logger.info(f"First UTG node keys: {list(first_node.keys())}")
        logger.info(f"First UTG node image path: {first_node.get('image')}")
        logger.info(f"First UTG node state_str: {first_node.get('state_str')}")
        logger.info(f"First UTG node structure_str: {first_node.get('structure_str')}")
        
    for node in utg_data.get('nodes', []):
        activity = node.get('activity', 'Unknown')
        package = node.get('package', 'Unknown')
        
        # Skip excluded system activities
        if any(excluded in activity for excluded in excluded_activities):
            logger.info(f"Skipping excluded activity: {activity}")
            continue
            
        image_path = node.get('image')
        state_str = node.get('state_str')
        structure_str = node.get('structure_str', '')
        
        if not all([image_path, state_str, structure_str]):
            logger.warning(f"Skipping node with missing required fields: image={image_path}, state_str={state_str}, structure_str={structure_str}")
            continue
            
        # Ensure the image path is processed for web - convert backslashes and ensure relative path
        if image_path and '\\' in image_path:
            image_path = image_path.replace('\\', '/')
        
        # If this structure has been seen before, skip this node
        # but remember the mapping for edge processing
        structure_str_to_node[state_str] = structure_str
        
        if structure_str in processed_structure_strs:
            logger.info(f"Skipping duplicate structure: {structure_str}")
            continue
            
        processed_structure_strs.add(structure_str)
            
        processed_node = {
            'id': structure_str,
            'name': activity.split('.')[-1] if '.' in activity else activity,
            'image': image_path,  # Make sure this is web-friendly
            'activity': activity,
            'package': package,
            'structure_str': structure_str,
            'state_str': state_str,  # Keep original state_str for reference
            'is_outside_app': node.get('is_outside_app', False),  # Preserve outside app flag
            'label': f"{activity.split('.')[-1] if '.' in activity else activity} ({structure_str[:6]}...)",  # More descriptive label
            'shape': 'box',  # Use box shape as fallback when image loading fails
            'color': {
                'background': '#ddd6fe',
                'border': '#6d28d9'
            }
        }
        
        nodes.append(processed_node)
        
    if not nodes:
        logger.error("WARNING: No nodes were extracted from the UTG data. This will result in an empty graph.")
        logger.error("This could be due to filtering or invalid data structure.")
        
    logger.info(f"Processed {len(nodes)} unique nodes after clustering and filtering")
    
    node_id_map = {node['structure_str']: i for i, node in enumerate(nodes)}
    
    edge_id = 0
    processed_edges = set()  # To avoid duplicate edges between the same nodes
    
    for edge in utg_data.get('edges', []):
        source_id = edge.get('from')
        target_id = edge.get('to')
        
        if source_id in structure_str_to_node:
            source_structure = structure_str_to_node[source_id]
        else:
            continue  # Skip if source not found
            
        if target_id in structure_str_to_node:
            target_structure = structure_str_to_node[target_id]
        else:
            continue  # Skip if target not found
        
        if source_structure not in node_id_map or target_structure not in node_id_map:
            continue
            
        if source_structure == target_structure:
            continue
            
        edge_key = f"{source_structure}|{target_structure}"
        if edge_key in processed_edges:
            continue
            
        processed_edges.add(edge_key)
        
        events = edge.get('events', [])
        
        if isinstance(events, list):
            for event_info in events:
                edge_id += 1
                
                event_type = event_info.get('event_type', 'Unknown')
                event_id = event_info.get('event_id', 0)
                
                event_str = event_info.get('event_str', '')
                action = event_str
                
                if 'TouchEvent' in event_str and 'view=' in event_str:
                    view_info = event_str.split('view=')[1] if len(event_str.split('view=')) > 1 else ''
                    class_match = 'class=' in view_info and view_info.split('class=')[1].split(';')[0]
                    text_match = 'text=' in view_info and view_info.split('text=')[1].split(';')[0]
                    
                    class_name = class_match.split('.')[-1] if class_match else ''
                    text = text_match if text_match else ''
                    
                    if text and text != '':
                        action = f"click: <{class_name}>{text}</{class_name}>"
                    elif class_name:
                        action = f"click: <{class_name}>"
                elif 'IntentEvent' in event_str:
                    action = "app launch"
                
                processed_edge = {
                    'id': f'e{edge_id}',
                    'source': source_structure,
                    'target': target_structure,
                    'action': action,
                    'sequence': event_id
                }
                
                edges.append(processed_edge)
                
        elif isinstance(events, dict):
            for event_key, event_info in events.items():
                edge_id += 1
                
                event_obj = event_info.get('event', {})
                event_type = event_obj.get('event_type', 'Unknown')
                
                if isinstance(event_obj, dict):
                    action = f"{event_type}"
                    
                    view = event_obj.get('view', {})
                    if view and isinstance(view, dict):
                        class_name = view.get('class', '').split('.')[-1]
                        text = view.get('text', '')
                        
                        if text:
                            action = f"{event_type}: <{class_name}>{text}</{class_name}>"
                        else:
                            action = f"{event_type}: <{class_name}>"
                else:
                    action = str(event_type)
                
                processed_edge = {
                    'id': f'e{edge_id}',
                    'source': source_structure,
                    'target': target_structure,
                    'action': action,
                    'sequence': event_info.get('id', 0)
                }
                
                edges.append(processed_edge)
    
    node_ids = [node['id'] for node in nodes]
    duplicates = set([x for x in node_ids if node_ids.count(x) > 1])
    if duplicates:
        logger.warning(f"WARNING: Found {len(duplicates)} duplicate node IDs in the processed data!")
        logger.warning(f"This will likely cause issues with the graph visualization")
        unique_nodes = []
        seen_ids = set()
        for node in nodes:
            if node['id'] not in seen_ids:
                unique_nodes.append(node)
                seen_ids.add(node['id'])
        nodes = unique_nodes
        logger.warning(f"Removed duplicates - now have {len(nodes)} unique nodes")
    
    # Log the results
    logger.info(f"Processed navigation data: {len(nodes)} nodes, {len(edges)} edges")
    
    # Log a small schema sample.
    if nodes:
        logger.info(f"Sample node ID: {nodes[0].get('id')}")
        logger.info(f"Sample node structure_str: {nodes[0].get('structure_str')}")
        logger.info(f"Sample node keys: {list(nodes[0].keys())}")
        logger.info(f"Node image paths format: {[node.get('image') for node in nodes[:2]]}")
    
    if edges:
        logger.info(f"Sample edge: source={edges[0].get('source')}, target={edges[0].get('target')}")
    
    # Fix all image paths to ensure proper web compatibility
    for node in nodes:
        if node.get('image') and isinstance(node.get('image'), str):
            # Always normalize to forward slashes for web
            node['image'] = node['image'].replace('\\', '/')
            
            # Make sure the path is relative for web use
            if node['image'].startswith('states/'):
                # It's already a relative path
                pass
            elif '/states/' in node['image']:
                node['image'] = node['image'][node['image'].find('/states/'):]
                
            logger.info(f"Fixed image path: {node['image']}")
    
    return {
        'nodes': nodes,
        'edges': edges
    }
        
def build_navigation_graph(navigation_data):
    """
    Build a NetworkX graph from navigation data for analysis.
    
    Args:
        navigation_data: Dict with nodes and edges
        
    Returns:
        NetworkX DiGraph object
    """
    if not navigation_data:
        return None
        
    graph = nx.DiGraph()
    
    for node in navigation_data.get('nodes', []):
        node_id = node.get('id')
        if node_id:
            graph.add_node(node_id, **node)
    
    for edge in navigation_data.get('edges', []):
        source = edge.get('source')
        target = edge.get('target')
        if source and target:
            graph.add_edge(source, target, **edge)
    
    return graph
    
def analyze_navigation_paths(graph, screen_analysis=None):
    """
    Analyze the navigation paths in the graph.
    
    Args:
        graph: NetworkX DiGraph representing navigation
        screen_analysis: Optional ScreenAnalysis object for crisis screen identification
        
    Returns:
        dict: Analysis results including shortest paths, etc.
    """
    if not graph:
        return {}
    
    results = {
        'num_screens': graph.number_of_nodes(),
        'num_transitions': graph.number_of_edges(),
        'connectivity': {},
        'centrality': {},
        'dead_ends': [],
        'critical_screens': [],
        'critical_screen_paths': {}
    }
    
    # Find nodes with no outgoing edges (dead ends)
    results['dead_ends'] = [node for node, out_degree in graph.out_degree() if out_degree == 0]
    
    for node in graph.nodes():
        reachable = nx.descendants(graph, node)
        results['connectivity'][node] = {
            'can_reach': len(reachable),
            'percentage': len(reachable) / (graph.number_of_nodes() - 1) * 100 if graph.number_of_nodes() > 1 else 0
        }
    
    results['centrality'] = {
        'degree': nx.degree_centrality(graph),
        'betweenness': nx.betweenness_centrality(graph)
    }
    
    if screen_analysis:
        classifications = screen_analysis.get_all_classifications()

        critical_nodes = []
        key_types = {'settings', 'login', 'content', 'form'}
        for node in graph.nodes():
            node_data = graph.nodes[node]
            structure_str = node_data.get('structure_str', node)
            screen_data = classifications.get(structure_str, {})

            if screen_data.get('screen_type') in key_types:
                critical_nodes.append(node)
                node_info = {
                    'node_id': node,
                    'structure_str': structure_str,
                    'screen_data': screen_data
                }
                results['critical_screens'].append(node_info)

        homepage_nodes = []
        homepage_id = screen_analysis.get_homepage()
        for node in graph.nodes():
            node_data = graph.nodes[node]
            structure_str = node_data.get('structure_str', node)
            screen_data = classifications.get(structure_str, {})

            if structure_str == homepage_id or screen_data.get('screen_type') == 'home':
                homepage_nodes.append(node)
        
        # If no homepages found, use entry points (nodes with no in-edges)
        if not homepage_nodes:
            for node, in_degree in graph.in_degree():
                if in_degree == 0:
                    homepage_nodes.append(node)
            
            # If still no homepage nodes, use nodes with lowest in-degree
            if not homepage_nodes and graph.number_of_nodes() > 0:
                min_in_degree = min(graph.in_degree(), key=lambda x: x[1])[1]
                homepage_nodes = [node for node, in_degree in graph.in_degree() if in_degree == min_in_degree]
        
        path_results = {}
        worst_case_paths = {}  # For each critical screen, store the path from the furthest homepage
        
        for homepage in homepage_nodes:
            for critical_node in critical_nodes:
                if homepage != critical_node:  # Skip self-paths
                    try:
                        shortest_path = nx.shortest_path(graph, source=homepage, target=critical_node)
                        path_length = len(shortest_path) - 1  # Number of edges in the path
                        
                        path_key = f"{homepage}_to_{critical_node}"
                        path_results[path_key] = {
                            'path': shortest_path,
                            'length': path_length,
                            'source': homepage,
                            'target': critical_node,
                            'source_is_homepage': True
                        }
                        
                        if critical_node not in worst_case_paths or path_length > worst_case_paths[critical_node]['length']:
                            worst_case_paths[critical_node] = {
                                'path': shortest_path,
                                'length': path_length,
                                'source': homepage,
                                'target': critical_node
                            }
                            
                    except nx.NetworkXNoPath:
                        # No path exists between these nodes
                        pass
        
        results['critical_screen_paths'] = path_results
        results['worst_case_paths'] = worst_case_paths
        
        if path_results:
            min_steps = min([path_info['length'] for path_info in path_results.values()])
            results['min_steps_to_critical'] = min_steps
            
            if worst_case_paths:
                worst_case_min_steps = max([path_info['length'] for path_info in worst_case_paths.values()])
                results['worst_case_min_steps'] = worst_case_min_steps
            else:
                results['worst_case_min_steps'] = None
        else:
            results['min_steps_to_critical'] = None
            results['worst_case_min_steps'] = None
    
    return results
