"""Cross-model-tuple comparison helpers."""

from typing import Any, Dict


def delta_between_tuples(
    rollup: Dict[str, Any],
    tuple_a: str,
    tuple_b: str,
) -> Dict[str, float]:
    """Return ``{field: mean(tuple_a) - mean(tuple_b)}`` for shared fields.

    ``tuple_a`` / ``tuple_b`` are the ``|``-delimited keys used in
    ``runs_by_model_tuple``. Missing fields on either side are skipped.
    """
    by_tuple = rollup.get("runs_by_model_tuple", {}) or {}
    a = by_tuple.get(tuple_a, {}).get("consistency_within_tuple", {}) or {}
    b = by_tuple.get(tuple_b, {}).get("consistency_within_tuple", {}) or {}
    deltas: Dict[str, float] = {}
    for key in sorted(set(a) & set(b)):
        mean_a = a[key].get("mean")
        mean_b = b[key].get("mean")
        if mean_a is not None and mean_b is not None:
            deltas[key] = round(mean_a - mean_b, 6)
    return deltas
