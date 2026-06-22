"""Run-directory allocation, app-name derivation, and phase timing for App Judge.

``analyze_app`` calls :func:`allocate_run_dir` to create a fresh per-run
directory under ``analysis_runs/``. Naming: the first run for an app uses
the bare app name (``ptsdcoach/``); later runs append ``_2``, ``_3``, etc.
``MANIFEST.json`` inside each run is the authoritative ``(app, run_number)``
record in case the directory is later moved or renamed.

:class:`PhaseTimer` is a lightweight context manager that accumulates
wall-clock time per named phase, feeding ``timing_breakdown`` in the
data-bank record.
"""

import json
import os
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Dict, Iterator, Optional, Tuple


EXPLORATION_SUFFIX = "_exploration"
MANIFEST_NAME = "MANIFEST.json"

# Shared data-bank paths. Kept at repo root as siblings of output/ and
# scanner_results/ per the approved roadmap (not nested inside data/).
ANALYSIS_RUNS_DIR = "analysis_runs"
DATA_BANK_DIR = "data_bank"
PLAYSTORE_CACHE_DIR = os.path.join(DATA_BANK_DIR, "playstore_cache")
DATA_BANK_RUNS_DIR = os.path.join(DATA_BANK_DIR, "runs")
DATA_BANK_APPS_DIR = os.path.join(DATA_BANK_DIR, "apps")
DATA_BANK_RQ3_DIR = os.path.join(DATA_BANK_DIR, "rq3")


def resolve_repo_rooted(exploration_dir: str, subdir: str) -> str:
    """Return ``<repo_root>/<subdir>`` given a DroidBot exploration folder path.

    Assumes the conventional layout ``<repo_root>/output/<app>_exploration/``
    — the exploration folder's grandparent is the repo root. Falls back to
    the bare ``subdir`` (resolved relative to CWD) when the exploration dir
    is not inside a folder named ``output``, which keeps tests working with
    ``tmp_path`` fixtures that don't mirror the real layout.
    """
    parent = os.path.dirname(os.path.abspath(exploration_dir))
    if os.path.basename(parent) == "output":
        return os.path.join(os.path.dirname(parent), subdir)
    return subdir


def derive_app_name(exploration_dir: str) -> str:
    """Strip the ``_exploration`` suffix from a DroidBot output folder name.

    Handles trailing slashes, path-like inputs, and names without the suffix.
    """
    base = os.path.basename(os.path.normpath(exploration_dir))
    if base.endswith(EXPLORATION_SUFFIX):
        return base[: -len(EXPLORATION_SUFFIX)]
    return base


def _candidate_name(app: str, run_number: int) -> str:
    if run_number < 1:
        raise ValueError(f"run_number must be >= 1, got {run_number}")
    if run_number == 1:
        return app
    return f"{app}_{run_number}"


def _scan_existing(app: str, base_dir: str) -> int:
    """Return the highest existing run_number for ``app`` under ``base_dir``.

    Returns 0 if no runs for this app exist. ``app_1`` is deliberately not
    recognised (run_number=1 is the bare ``app`` name); any literal ``app_1``
    directory on disk is ignored.
    """
    if not os.path.isdir(base_dir):
        return 0
    highest = 0
    for entry in os.listdir(base_dir):
        full = os.path.join(base_dir, entry)
        if not os.path.isdir(full):
            continue
        if entry == app:
            highest = max(highest, 1)
            continue
        if entry.startswith(f"{app}_"):
            suffix = entry[len(app) + 1:]
            if suffix.isdigit():
                n = int(suffix)
                if n >= 2:
                    highest = max(highest, n)
    return highest


def allocate_run_dir(
    app: str,
    base_dir: str = "analysis_runs",
    *,
    model_primary: Optional[str] = None,
    max_attempts: int = 50,
) -> Tuple[str, int, str]:
    """Atomically allocate a new run directory for ``app``.

    Returns ``(run_id, run_number, run_dir_path)``. Writes ``MANIFEST.json``
    inside the new directory.

    Uses ``os.makedirs(exist_ok=False)`` inside a bump-and-retry loop so
    concurrent allocations cannot collide — the OS rejects the duplicate
    create atomically and we try the next integer.
    """
    os.makedirs(base_dir, exist_ok=True)
    proposed_n = _scan_existing(app, base_dir) + 1
    for _ in range(max_attempts):
        run_id = _candidate_name(app, proposed_n)
        run_dir = os.path.join(base_dir, run_id)
        try:
            os.makedirs(run_dir, exist_ok=False)
        except FileExistsError:
            proposed_n += 1
            continue
        manifest = {
            "app": app,
            "run_id": run_id,
            "run_number": proposed_n,
            "created_at": datetime.now().isoformat(),
            "model_primary": model_primary,
        }
        with open(os.path.join(run_dir, MANIFEST_NAME), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        return run_id, proposed_n, run_dir
    raise RuntimeError(
        f"Could not allocate run dir for {app!r} under {base_dir!r} after {max_attempts} attempts"
    )


class PhaseTimer:
    """Accumulate wall-clock time per named phase.

    Two APIs for the same underlying totals dict:
      - ``with timer.phase('foo'):`` — context manager, recommended for
        short blocks or whenever indentation is fine.
      - ``timer.start('foo')`` / ``timer.stop('foo')`` — flat API for
        long blocks where adding a ``with`` would re-indent too much
        existing code. ``stop`` silently ignores unmatched calls.

    Repeated enters of the same phase add to its cumulative total.
    """

    def __init__(self) -> None:
        self._totals: Dict[str, float] = {}
        self._running: Dict[str, float] = {}

    @contextmanager
    def phase(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            self._totals[name] = self._totals.get(name, 0.0) + (time.perf_counter() - start)

    def start(self, name: str) -> None:
        self._running[name] = time.perf_counter()

    def stop(self, name: str) -> None:
        if name not in self._running:
            return
        began = self._running.pop(name)
        self._totals[name] = self._totals.get(name, 0.0) + (time.perf_counter() - began)

    def as_dict(self) -> Dict[str, float]:
        return {k: round(v, 4) for k, v in self._totals.items()}
