"""Qt Designer layouts (.ui) and the code that loads them at runtime."""

from __future__ import annotations

from pathlib import Path

UI_DIR = Path(__file__).resolve().parent


def ui_path(name: str) -> Path:
    """Return the path of a bundled .ui file, e.g. ``ui_path("main_window")``."""
    return UI_DIR / f"{name}.ui"


def load_ui(name: str, parent=None):
    """Load a bundled .ui file and return its top level widget."""
    from PySide6.QtCore import QFile
    from PySide6.QtUiTools import QUiLoader

    file = QFile(str(ui_path(name)))
    if not file.open(QFile.ReadOnly):
        raise RuntimeError(f"Cannot open {file.fileName()}: {file.errorString()}")
    try:
        widget = QUiLoader().load(file, parent)
    finally:
        file.close()
    if widget is None:
        raise RuntimeError(f"Failed to load {name}.ui")
    return widget
