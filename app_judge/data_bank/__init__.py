"""App Judge data bank.

Per-run JSON records live under ``data_bank/runs/`` as immutable files,
one per analysis run. ``data_bank/apps/<app>.json`` rollups and the
flat ``data_bank/index.json`` are rebuilt from the runs directory at
the end of every run; they are never mutated in place.

Public API:
    write_run(record, base_dir='data_bank') -> str
    build_index_and_rollups(base_dir='data_bank') -> None
    validate(record) -> List[str]
    SCHEMA_VERSION -> int
"""

from app_judge.data_bank.schema import SCHEMA_VERSION, validate
from app_judge.data_bank.writer import build_index_and_rollups, write_run

__all__ = ["write_run", "build_index_and_rollups", "SCHEMA_VERSION", "validate"]
