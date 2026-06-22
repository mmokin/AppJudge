"""Canonical 30-app sweep manifest for evaluation runs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List


@dataclass(frozen=True)
class SweepApp:
    slug: str
    category: str
    scanner_folder: str

    @property
    def exploration_folder(self) -> str:
        return f"{self.slug}_exploration"


SWEEP_APPS: List[SweepApp] = [
    # Mental health
    SweepApp("calm", "mental_health", "Calm"),
    SweepApp("catchit", "mental_health", "Catch it"),
    SweepApp("meditopia", "mental_health", "Meditopia"),
    SweepApp("mindfulnesscoach", "mental_health", "Mindfulness Coach"),
    SweepApp("ptsdcoach", "mental_health", "PTSD Coach"),
    SweepApp("serenity", "mental_health", "Serenity"),
    # Fitness
    SweepApp("absworkout", "fitness", "Abs Workout"),
    SweepApp("gymday", "fitness", "Gym Day"),
    SweepApp("mapmyfitness", "fitness", "MapMyFitness"),
    SweepApp("gymwp", "fitness", "Gym WP"),
    SweepApp("niketraining", "fitness", "Nike Training"),
    SweepApp("stronglifts", "fitness", "StrongLifts"),
    # Cooking
    SweepApp("chefclub", "cooking", "Chefclub"),
    SweepApp("cookbook", "cooking", "Cookbook"),
    SweepApp("goodfood", "cooking", "Good Food"),
    SweepApp("kitchenstories", "cooking", "Kitchen Stories"),
    SweepApp("kptncook", "cooking", "KptnCook"),
    SweepApp("sidechef", "cooking", "SideChef"),
    # Education
    SweepApp("artly", "education", "Artly"),
    SweepApp("braintraining", "education", "Elevate"),
    SweepApp("neuronation", "education", "NeuroNation"),
    SweepApp("ted", "education", "TED"),
    SweepApp("ultimatefacts", "education", "Ultimate Facts"),
    SweepApp("wikipedia", "education", "Wikipedia"),
    # Productivity
    SweepApp("colornote", "productivity", "ColorNote"),
    SweepApp("drawnote", "productivity", "DrawNote"),
    SweepApp("HabitNow", "productivity", "HabitNow"),
    SweepApp("LoopHabitTracker", "productivity", "Habits"),
    SweepApp("tasks", "productivity", "Tasks"),
    SweepApp("ticktick", "productivity", "TickTick"),
]


def selected_apps(slugs: Iterable[str] | None = None) -> List[SweepApp]:
    if not slugs:
        return list(SWEEP_APPS)
    wanted = set(slugs)
    found = [app for app in SWEEP_APPS if app.slug in wanted]
    missing = sorted(wanted - {app.slug for app in found})
    if missing:
        raise ValueError(f"Unknown app slug(s): {', '.join(missing)}")
    return found


def validate_sweep_inputs(
    repo_root: Path | str,
    apps: Iterable[SweepApp] | None = None,
) -> List[str]:
    """Return validation errors for exploration and Scanner inputs."""
    repo_root = Path(repo_root)
    errors: List[str] = []
    for app in apps or SWEEP_APPS:
        exploration = repo_root / "output" / app.exploration_folder
        scanner = repo_root / "scanner_results" / app.scanner_folder
        if not (exploration / "utg.js").is_file():
            errors.append(f"{app.slug}: missing exploration UTG at {exploration / 'utg.js'}")
        if not scanner.is_dir():
            errors.append(f"{app.slug}: missing Scanner folder {scanner}")
        elif not list(scanner.glob("report*.txt")) or not list(scanner.glob("screen*.png")):
            errors.append(f"{app.slug}: Scanner folder lacks report*.txt or screen*.png files")
    return errors
