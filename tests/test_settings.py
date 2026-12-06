from pathlib import Path

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDialog

from ffmpeg_ui.app import load_main_window
from ffmpeg_ui.core import binaries, settings
from ffmpeg_ui.core.binaries import FFmpegInstall, InstallRegistry
from ffmpeg_ui.core.settings import AppSettings
from ffmpeg_ui.ui.settings_dialog import GENERAL_TAB, INSTALLS_TAB, SettingsDialog


@pytest.fixture(autouse=True)
def config_dir(tmp_path, monkeypatch):
    """Keep every test away from the real user config directory."""
    monkeypatch.setattr(binaries, "default_registry_path", lambda: tmp_path / "installs.json")
    monkeypatch.setattr(settings, "default_settings_path", lambda: tmp_path / "settings.json")
    return tmp_path


def test_app_settings_round_trip(config_dir):
    AppSettings(default_source_dir="/a", default_destination_dir="/b").save()
    loaded = AppSettings.load()
    assert loaded.default_source_dir == "/a"
    assert loaded.default_destination_dir == "/b"


def test_app_settings_ignores_bad_or_unknown_data(config_dir):
    path = config_dir / "settings.json"
    path.write_text('{"default_source_dir": "/x", "removed_option": 1}')
    assert AppSettings.load().default_source_dir == "/x"
    path.write_text("not json")
    assert AppSettings.load() == AppSettings()


@pytest.mark.parametrize(
    ("action", "tab"),
    [("actionPreferences", GENERAL_TAB), ("actionFFmpegInstalls", INSTALLS_TAB)],
)
def test_settings_menu_opens_settings_window(qtbot, monkeypatch, action, tab):
    shown = []

    def fake_exec(self):
        shown.append(self.tabs.currentWidget().objectName())
        return QDialog.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    window = load_main_window()
    qtbot.addWidget(window)
    window.findChild(QAction, action).trigger()
    assert shown == [tab]


def test_ok_saves_and_cancel_discards(qtbot, config_dir):
    dialog = SettingsDialog()
    qtbot.addWidget(dialog.dialog)
    dialog.destination_edit.setText(str(config_dir / "out"))
    dialog.dialog.reject()
    assert AppSettings.load().default_destination_dir == ""

    dialog = SettingsDialog()
    qtbot.addWidget(dialog.dialog)
    dialog.source_edit.setText("  /media/in ")
    dialog.destination_edit.setText(str(config_dir / "out"))
    dialog.accept()
    assert dialog.dialog.result() == QDialog.Accepted
    saved = AppSettings.load()
    assert saved.default_source_dir == "/media/in"
    assert saved.default_destination_dir == str(config_dir / "out")


def test_installs_tab_lists_and_edits_installs(qtbot, config_dir):
    reg = InstallRegistry()
    a = reg.add(FFmpegInstall(Path("/nowhere/a/ffmpeg"), label="A"))
    b = reg.add(FFmpegInstall(Path("/nowhere/b/ffmpeg"), label="B"))
    reg.save()

    dialog = SettingsDialog()
    qtbot.addWidget(dialog.dialog)
    texts = [dialog.installs_list.item(i).text() for i in range(dialog.installs_list.count())]
    assert texts[0].startswith("A") and "(default)" in texts[0] and "[missing]" in texts[0]
    assert "(default)" not in texts[1]

    dialog.installs_list.setCurrentRow(1)
    dialog.default_button.click()
    assert dialog.registry.default == b
    dialog.remove_button.click()
    assert dialog.registry.installs == [a] and dialog.registry.default == a
    dialog.accept()

    reloaded = InstallRegistry.load()
    assert reloaded.installs == [a] and reloaded.default == a
