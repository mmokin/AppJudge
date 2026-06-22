#!/usr/bin/env python3
"""Navigation-clarity scoring from UTG graph structure and optional LLM output."""

import logging
from typing import Dict, Any, Optional

import networkx as nx

from app_judge.models.metrics.config import get_config

logger = logging.getLogger(__name__)


def analyze_navigation_clarity(graph: nx.DiGraph,
                               llm_result: Dict = None) -> Dict[str, Any]:
    """
    Analyze navigation clarity from UTG graph + optional LLM assessment.

    Args:
        graph: NetworkX DiGraph from navigation.py
        llm_result: Optional LLM assessment for navigation dimension

    Returns:
        Dict with score (0-100) and detailed sub-scores
    """
    config = get_config().get("navigation_clarity", {})

    if graph is None or graph.number_of_nodes() == 0:
        return {"score": 0, "detail": "No navigation graph available"}

    structure = _analyze_structure(graph, config)
    depth = _analyze_depth(graph, config)
    dead_ends = _analyze_dead_ends(graph, config)
    connectivity = _analyze_connectivity(graph)

    weights = config.get("weights", {"structure": 0.4, "depth": 0.3, "llm_assessment": 0.3})

    algo_score = (
        structure["score"] * 0.35 +
        depth["score"] * 0.30 +
        (100 - dead_ends["penalty"]) * 0.15 +
        connectivity["score"] * 0.20
    )

    if llm_result and llm_result.get("score") is not None:
        try:
            llm_score = float(llm_result["score"]) * 10
            llm_w = weights.get("llm_assessment", 0.3)
            algo_w = 1.0 - llm_w
            final_score = algo_score * algo_w + llm_score * llm_w
        except (ValueError, TypeError):
            final_score = algo_score
    else:
        final_score = algo_score

    return {
        "score": round(min(100, max(0, final_score)), 1),
        "structure": structure,
        "depth": depth,
        "dead_ends": dead_ends,
        "connectivity": connectivity,
        "algorithmic_score": round(algo_score, 1),
        "llm_score": llm_result.get("score") if llm_result else None,
    }


def _analyze_structure(graph, config) -> Dict[str, Any]:
    """Analyze graph structure quality."""
    n = graph.number_of_nodes()
    e = graph.number_of_edges()

    if n <= 1:
        return {"score": 30, "detail": "Only 1 screen found"}

    # Edge density is a rough navigability signal.
    ratio = e / n
    if ratio >= 2.0:
        score = 90  # Well-connected
    elif ratio >= 1.5:
        score = 75
    elif ratio >= 1.0:
        score = 60
    else:
        score = 40  # Sparse navigation

    return {"score": score, "nodes": n, "edges": e, "ratio": round(ratio, 2)}


def _analyze_depth(graph, config) -> Dict[str, Any]:
    """Analyze navigation depth."""
    max_ok = config.get("max_ok_path_depth", 20)
    perfect_thresh = config.get("depth_perfect_threshold", 10)
    penalty_rate = config.get("depth_penalty_rate", 5)

    entry_nodes = [n for n, d in graph.in_degree() if d == 0]
    if not entry_nodes:
        entry_nodes = list(graph.nodes())[:1]

    max_depth = 0
    for entry in entry_nodes:
        lengths = nx.single_source_shortest_path_length(graph, entry)
        if lengths:
            max_depth = max(max_depth, max(lengths.values()))

    if max_depth <= perfect_thresh:
        score = 100
    else:
        score = max(0, 100 - penalty_rate * (max_depth - perfect_thresh))

    return {
        "score": round(score, 1),
        "max_depth": max_depth,
        "threshold": max_ok,
    }


def _analyze_dead_ends(graph, config) -> Dict[str, Any]:
    """Count and penalize dead ends."""
    dead_ends = [n for n, d in graph.out_degree() if d == 0]
    n = graph.number_of_nodes()
    penalty_per = config.get("dead_end_penalty_per_node", 5)
    max_penalty = config.get("max_dead_end_penalty", 30)

    penalty = min(max_penalty, len(dead_ends) * penalty_per)

    return {
        "count": len(dead_ends),
        "ratio": round(len(dead_ends) / max(n, 1) * 100, 1),
        "penalty": penalty,
    }


def _analyze_connectivity(graph) -> Dict[str, Any]:
    """Analyze how well-connected the navigation graph is."""
    n = graph.number_of_nodes()
    if n <= 1:
        return {"score": 50, "strongly_connected": False}

    is_strongly = nx.is_strongly_connected(graph)
    if is_strongly:
        return {"score": 100, "strongly_connected": True}

    is_weakly = nx.is_weakly_connected(graph)

    scc = list(nx.strongly_connected_components(graph))
    largest_scc = max(len(c) for c in scc) if scc else 0
    coverage = largest_scc / n

    score = coverage * 100 * (0.9 if is_weakly else 0.7)

    return {
        "score": round(min(100, score), 1),
        "strongly_connected": is_strongly,
        "weakly_connected": is_weakly,
        "scc_count": len(scc),
        "largest_scc_coverage": round(coverage * 100, 1),
    }
