"""Data-bank record schema (v1).

Intentionally permissive: most blocks (scanner, playstore) are
conditional, so ``validate`` checks shape — not value ranges or
business invariants. Value-range checks belong to the pipeline that
fills the record, not to the writer.
"""

from typing import Any, Dict, List

SCHEMA_VERSION = 1

REQUIRED_TOP_LEVEL_KEYS = [
    "schema_version",
    "app",
    "run_number",
    "run_id",
    "timestamp_start",
    "timestamp_end",
    "duration_seconds",
    "models",
    "counts",
]

REQUIRED_MODELS_KEYS = ["primary_vision", "primary_text"]


def validate(record: Dict[str, Any]) -> List[str]:
    """Return a list of schema-violation messages, or ``[]`` if valid."""
    errors: List[str] = []
    for key in REQUIRED_TOP_LEVEL_KEYS:
        if key not in record:
            errors.append(f"missing required key: {key}")
    if record.get("schema_version") != SCHEMA_VERSION:
        errors.append(
            f"schema_version must be {SCHEMA_VERSION}, got {record.get('schema_version')!r}"
        )
    models = record.get("models")
    if not isinstance(models, dict):
        errors.append("models must be a dict")
    else:
        for k in REQUIRED_MODELS_KEYS:
            if k not in models:
                errors.append(f"models.{k} missing")
    scanner = record.get("scanner")
    if scanner is not None and "provided" not in scanner:
        errors.append("scanner.provided missing when scanner block present")
    playstore = record.get("playstore")
    if playstore is not None and "fetched" not in playstore:
        errors.append("playstore.fetched missing when playstore block present")
    return errors
