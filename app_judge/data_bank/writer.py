"""Data-bank writer and rollup rebuilder.

``write_run`` writes an immutable per-run JSON record atomically
(``tempfile`` + ``os.replace``) then calls ``build_index_and_rollups``
to regenerate ``data_bank/index.json`` and every ``data_bank/apps/<app>.json``
by globbing ``data_bank/runs/*.json``.

Rollups group runs by full ``(primary_vision, primary_text, scanner_judge,
weights)`` tuple so statistics computed across runs never mix runs from
different model configurations.
"""

import glob
import json
import logging
import math
import os
import statistics
import tempfile
from typing import Any, Dict, List, Tuple

from app_judge.data_bank.schema import SCHEMA_VERSION, validate

logger = logging.getLogger(__name__)


def _atomic_write_json(path: str, obj: Any) -> None:
    target_dir = os.path.dirname(path) or "."
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", dir=target_dir, suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _safe_model_slug(model: str) -> str:
    return model.replace("/", "_").replace(" ", "_")


def _run_filename(app: str, run_number: int, model_primary: str) -> str:
    return f"{app}__run{run_number}__{_safe_model_slug(model_primary)}.json"


def write_run(record: Dict[str, Any], base_dir: str = "data_bank") -> str:
    """Validate and write a per-run record, then rebuild index + rollups.

    Returns the path of the written file.
    """
    errors = validate(record)
    if errors:
        raise ValueError(f"record failed schema validation: {errors}")

    app = record["app"]
    run_number = record["run_number"]
    model_primary = record["models"].get("primary_vision", "unknown")
    filename = _run_filename(app, run_number, model_primary)
    path = os.path.join(base_dir, "runs", filename)

    if os.path.exists(path):
        logger.warning("Overwriting existing data-bank record: %s", path)

    _atomic_write_json(path, record)
    build_index_and_rollups(base_dir)
    return path


def _load_all_runs(base_dir: str) -> List[Dict[str, Any]]:
    runs_dir = os.path.join(base_dir, "runs")
    if not os.path.isdir(runs_dir):
        return []
    records: List[Dict[str, Any]] = []
    for p in sorted(glob.glob(os.path.join(runs_dir, "*.json"))):
        try:
            with open(p, "r", encoding="utf-8") as f:
                records.append(json.load(f))
        except Exception as e:
            logger.warning("Skipping unreadable run record %s: %s", p, e)
    return records


def _flatten_numeric(obj: Dict[str, Any], prefix: str = "") -> Dict[str, float]:
    """Flatten nested dicts into dotted keys; keep only finite numeric values."""
    out: Dict[str, float] = {}
    for k, v in obj.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(_flatten_numeric(v, key))
        elif isinstance(v, bool):
            continue
        elif isinstance(v, (int, float)) and math.isfinite(v):
            out[key] = float(v)
    return out


def _model_tuple(record: Dict[str, Any]) -> Tuple[str, str, str, str]:
    m = record.get("models", {}) or {}
    return (
        m.get("primary_vision", "?"),
        m.get("primary_text", "?"),
        m.get("scanner_judge", "?"),
        m.get("weights", "?"),
    )


def _stats(values: List[float]) -> Dict[str, Any]:
    n = len(values)
    if n == 0:
        return {}
    mean = statistics.fmean(values)
    std = statistics.stdev(values) if n > 1 else 0.0
    cv = (std / mean) if mean not in (0.0, 0) else None
    return {
        "n": n,
        "mean": round(mean, 6),
        "std": round(std, 6),
        "min": min(values),
        "max": max(values),
        "cv": round(cv, 6) if cv is not None else None,
    }


def _consistency_across(records: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Compute ``{flat_field: stats}`` for numeric fields present in every record."""
    if not records:
        return {}
    flat = [_flatten_numeric(r) for r in records]
    common = set(flat[0].keys())
    for f in flat[1:]:
        common &= set(f.keys())
    return {k: _stats([f[k] for f in flat]) for k in sorted(common)}


def _rollup_by_model_tuple(records: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    by_tuple: Dict[str, List[Dict[str, Any]]] = {}
    for r in records:
        by_tuple.setdefault("|".join(_model_tuple(r)), []).append(r)
    return {
        key: {
            "run_ids": [r.get("run_id") for r in group],
            "model_tuple": {
                "primary_vision": key.split("|")[0],
                "primary_text": key.split("|")[1],
                "scanner_judge": key.split("|")[2],
                "weights": key.split("|")[3],
            },
            "consistency_within_tuple": _consistency_across(group),
        }
        for key, group in by_tuple.items()
    }


def build_index_and_rollups(base_dir: str = "data_bank") -> None:
    """Rebuild ``index.json`` and every ``apps/<app>.json`` from the runs dir."""
    records = _load_all_runs(base_dir)

    index = {
        "schema_version": SCHEMA_VERSION,
        "runs": [
            {
                "app": r.get("app"),
                "run_number": r.get("run_number"),
                "run_id": r.get("run_id"),
                "sweep_id": r.get("sweep_id"),
                "sweep_label": r.get("sweep_label"),
                "model_primary": r.get("models", {}).get("primary_vision"),
                "timestamp_start": r.get("timestamp_start"),
                "path": os.path.join(
                    "runs",
                    _run_filename(
                        r.get("app", "unknown"),
                        r.get("run_number", 0),
                        r.get("models", {}).get("primary_vision", "unknown"),
                    ),
                ),
            }
            for r in records
        ],
    }
    _atomic_write_json(os.path.join(base_dir, "index.json"), index)

    by_app: Dict[str, List[Dict[str, Any]]] = {}
    for r in records:
        by_app.setdefault(r.get("app"), []).append(r)

    for app, rs in by_app.items():
        if app is None:
            continue
        by_sweep: Dict[str, List[Dict[str, Any]]] = {}
        for r in rs:
            by_sweep.setdefault(r.get("sweep_id") or "untagged", []).append(r)

        rollup = {
            "app": app,
            "run_count_total": len(rs),
            "runs_by_model_tuple": _rollup_by_model_tuple(rs),
            "runs_by_sweep": {
                sweep: {
                    "run_ids": [r.get("run_id") for r in group],
                    "run_count": len(group),
                    "runs_by_model_tuple": _rollup_by_model_tuple(group),
                }
                for sweep, group in by_sweep.items()
            },
        }
        _atomic_write_json(os.path.join(base_dir, "apps", f"{app}.json"), rollup)
