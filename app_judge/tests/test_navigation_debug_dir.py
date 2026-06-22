"""Regression tests for the ``debug_utg.json`` write location.

Every analysis write should land in ``analysis_runs/<run_id>/``, never inside
the read-only exploration folder. These tests lock in that ``debug_utg.json``
is written only when the caller passes ``debug_dir``.
"""

import json
import os

from app_judge.models.navigation import extract_navigation_graph


def _make_min_utg(tmp_path):
    utg_payload = {
        "nodes": [
            {
                "id": "a",
                "label": "A",
                "activity": ".Main",
                "package": "com.example",
                "state_str": "a",
                "structure_str": "s_a",
                "image": "states/a.png",
            }
        ],
        "edges": [],
    }
    utg_js = "var utg = " + json.dumps(utg_payload) + ";"
    (tmp_path / "utg.js").write_text(utg_js)
    return utg_payload


def test_default_call_does_not_write_debug_utg(tmp_path):
    _make_min_utg(tmp_path)
    result = extract_navigation_graph(str(tmp_path))
    assert result is not None
    # Contract: exploration folder must remain free of debug_utg.json
    assert not (tmp_path / "debug_utg.json").exists()


def test_debug_dir_controls_write_target(tmp_path):
    _make_min_utg(tmp_path)
    run_dir = tmp_path / "run"
    # debug_dir accepts a not-yet-existing directory and creates it
    result = extract_navigation_graph(str(tmp_path), debug_dir=str(run_dir))
    assert result is not None
    assert (run_dir / "debug_utg.json").is_file()
    # And the exploration folder is still untouched
    assert not (tmp_path / "debug_utg.json").exists()


def test_debug_utg_contains_extracted_json(tmp_path):
    payload = _make_min_utg(tmp_path)
    run_dir = tmp_path / "run"
    extract_navigation_graph(str(tmp_path), debug_dir=str(run_dir))
    loaded = json.loads((run_dir / "debug_utg.json").read_text())
    assert loaded == payload
