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


def test_main_window_has_project_pages(qtbot):
    from PySide6.QtWidgets import QStackedWidget

    window = load_main_window()
    qtbot.addWidget(window)
    stack = window.findChild(QStackedWidget, "mainStack")
    assert stack is not None and stack.count() == 2
    assert window.findChild(QWidget, "sourceFilesTree") is not None


def test_new_project_dialog_loads(qtbot):
    from PySide6.QtCore import QFile
    from PySide6.QtUiTools import QUiLoader

    from ffmpeg_ui.ui import ui_path

    f = QFile(str(ui_path("new_project_dialog")))
    assert f.open(QFile.ReadOnly)
    dialog = QUiLoader().load(f)
    f.close()
    qtbot.addWidget(dialog)
    for name in ("nameEdit", "sourceDirEdit", "destinationDirEdit", "installCombo"):
        assert dialog.findChild(QWidget, name) is not None, name
