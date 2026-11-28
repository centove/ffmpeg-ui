from PySide6.QtWidgets import QWidget

from ffmpeg_ui import __version__
from ffmpeg_ui.app import PLACEHOLDERS, load_main_window
from ffmpeg_ui.core.binaries import find_on_path


def test_version():
    assert __version__


def test_main_window_loads_with_placeholders(qtbot):
    window = load_main_window()
    qtbot.addWidget(window)
    for name in PLACEHOLDERS:
        assert window.findChild(QWidget, name) is not None, name


def test_find_on_path_returns_install_or_none():
    install = find_on_path()
    assert install is None or install.ffmpeg.name.startswith("ffmpeg")
