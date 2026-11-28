"""Qt Designer layouts (.ui) and the code that loads them at runtime."""

from __future__ import annotations

from pathlib import Path

UI_DIR = Path(__file__).resolve().parent


def ui_path(name: str) -> Path:
    """Return the path of a bundled .ui file, e.g. ``ui_path("main_window")``."""
    return UI_DIR / f"{name}.ui"
