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


def exec_and_delete(dialog) -> int:
    """Run a modal dialog, then schedule it for deletion.

    Dialogs are created with the main window as parent, so without this every
    dialog ever opened stays alive (hidden) until the app quits. A pile of
    those, holding Python callbacks and item views, crashed PySide while it
    tore down the window at exit, which left the app running after its window
    was closed. Read results from the Python wrapper, not the dialog's
    widgets, after this returns.
    """
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()
