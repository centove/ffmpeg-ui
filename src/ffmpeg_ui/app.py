"""Application entry point."""

from __future__ import annotations

import sys

from PySide6.QtCore import QFile
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import QApplication, QMainWindow

from ffmpeg_ui import __version__
from ffmpeg_ui.ui import ui_path

# Named containers in main_window.ui that generated controls are inserted into.
PLACEHOLDERS = (
    "formatOptionsPlaceholder",
    "videoOptionsPlaceholder",
    "audioOptionsPlaceholder",
    "filterOptionsPlaceholder",
)


def load_main_window() -> QMainWindow:
    """Load the static main window layout from its .ui file."""
    file = QFile(str(ui_path("main_window")))
    if not file.open(QFile.ReadOnly):
        raise RuntimeError(f"Cannot open {file.fileName()}: {file.errorString()}")
    try:
        window = QUiLoader().load(file)
    finally:
        file.close()
    if window is None:
        raise RuntimeError("Failed to load main_window.ui")
    window.setWindowTitle(f"ffmpeg-ui {__version__}")
    return window


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("ffmpeg-ui")
    window = load_main_window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
