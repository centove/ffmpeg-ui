"""Application entry point."""

from __future__ import annotations

import sys

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMainWindow

from ffmpeg_ui import __version__
from ffmpeg_ui.ui import load_ui
from ffmpeg_ui.ui.main_window import ProjectController
from ffmpeg_ui.ui.settings_dialog import GENERAL_TAB, INSTALLS_TAB, SettingsDialog

# Named containers in main_window.ui that generated controls are inserted into.
PLACEHOLDERS = (
    "formatOptionsPlaceholder",
    "videoOptionsPlaceholder",
    "audioOptionsPlaceholder",
    "filterOptionsPlaceholder",
)


def load_main_window() -> QMainWindow:
    """Load the main window layout from its .ui file and connect its menu actions."""
    window = load_ui("main_window")
    window.setWindowTitle(f"ffmpeg-ui {__version__}")
    connect_actions(window)
    # Parented to the window, so it lives as long as the window does.
    window.projects = ProjectController(window)
    return window


def open_settings(window: QMainWindow, tab: str = GENERAL_TAB) -> SettingsDialog:
    """Open the Settings window on the given tab and wait for it to close."""
    dialog = SettingsDialog(window)
    dialog.show_tab(tab)
    dialog.exec()
    return dialog


def connect_actions(window: QMainWindow) -> None:
    def action(name: str) -> QAction:
        found = window.findChild(QAction, name)
        if found is None:
            raise RuntimeError(f"main_window.ui has no action named {name}")
        return found

    action("actionPreferences").triggered.connect(lambda: open_settings(window, GENERAL_TAB))
    action("actionFFmpegInstalls").triggered.connect(lambda: open_settings(window, INSTALLS_TAB))
    action("actionQuit").triggered.connect(window.close)


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("ffmpeg-ui")
    window = load_main_window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
