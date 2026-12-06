from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDialogButtonBox, QFileDialog, QLabel, QMessageBox, QPushButton

from ffmpeg_ui.app import load_main_window
from ffmpeg_ui.core.binaries import FFmpegInstall, InstallRegistry
from ffmpeg_ui.core.project import Operation, Project
from ffmpeg_ui.core.settings import AppSettings
from ffmpeg_ui.ui import main_window as main_window_module
from ffmpeg_ui.ui.main_window import PROJECT_PAGE, STATUS_COLUMN, WELCOME_PAGE
from ffmpeg_ui.ui.output_options_dialog import SAME_AS_SOURCE, OutputOptionsDialog
from ffmpeg_ui.ui.project_dialog import DESTINATION_COLUMN, FILE_COLUMN, ProjectDialog


@pytest.fixture
def media(tmp_path: Path) -> Path:
    src = tmp_path / "Holiday"
    for name in ("b.mkv", "a.mp4", "notes.txt", "extras/c.mov"):
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_text("")
    return src


@pytest.fixture
def installs(tmp_path: Path) -> tuple[FFmpegInstall, FFmpegInstall]:
    """Two registered installs; the second is the default."""
    installs = []
    for name in ("one", "two"):
        ffmpeg = tmp_path / name / "ffmpeg"
        ffmpeg.parent.mkdir()
        ffmpeg.write_text("")
        installs.append(FFmpegInstall(ffmpeg, label=name.capitalize()))
    reg = InstallRegistry()
    reg.add(installs[0])
    reg.add(installs[1], make_default=True)
    reg.save()
    return installs[0], installs[1]


@pytest.fixture
def defaults(media: Path, tmp_path: Path) -> AppSettings:
    """Settings defaults, with scanning the source folder on selection turned on."""
    settings = AppSettings(
        default_source_dir=str(media),
        default_destination_dir=str(tmp_path / "out"),
        scan_source_on_select=True,
    )
    settings.save()
    return settings


def ok_enabled(dialog: ProjectDialog) -> bool:
    return dialog.buttons.button(QDialogButtonBox.Ok).isEnabled()


def file_names(dialog: ProjectDialog) -> list[str]:
    tree = dialog.files_tree
    return [tree.topLevelItem(i).text(FILE_COLUMN) for i in range(tree.topLevelItemCount())]


def test_new_project_is_prefilled_from_settings(qtbot, installs, defaults, tmp_path):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.source_edit.text() == defaults.default_source_dir
    assert dialog.destination_edit.text() == defaults.default_destination_dir
    assert dialog.selected_install() == installs[1]
    assert dialog.name_edit.text() == "Holiday"
    assert file_names(dialog) == ["a.mp4", "b.mkv", "extras/c.mov"]
    assert dialog.project_file_path() == tmp_path / "out" / "Holiday.ffproj"
    assert ok_enabled(dialog)


def test_new_project_without_defaults_needs_input(qtbot, installs):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.name_edit.text() == "" and file_names(dialog) == []
    assert not ok_enabled(dialog)
    assert "Add at least one source file." in dialog.problems()


def test_same_source_and_destination_disables_ok(qtbot, installs, defaults):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    dialog.destination_edit.setText(defaults.default_source_dir)
    assert not ok_enabled(dialog)
    assert "must differ" in dialog.validation_label.text()


def test_changing_source_rescans(qtbot, installs, defaults, media):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    dialog.source_edit.setText(str(media / "extras"))
    dialog.source_edit.editingFinished.emit()
    assert file_names(dialog) == ["c.mov"]
    assert dialog.name_edit.text() == "extras"


def test_ok_saves_checked_files_only(qtbot, installs, defaults, tmp_path):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    dialog.files_tree.topLevelItem(1).setCheckState(FILE_COLUMN, Qt.Unchecked)
    dialog.install_combo.setCurrentIndex(0)
    dialog.accept()
    assert dialog.accepted
    assert dialog.project_path == tmp_path / "out" / "Holiday.ffproj"
    saved = Project.load(dialog.project_path)
    assert [f.path.as_posix() for f in saved.files] == ["a.mp4", "extras/c.mov"]
    assert all(f.operation is Operation.TRANSCODE for f in saved.files)
    assert saved.install == installs[0]
    assert saved.destination_dir == tmp_path / "out"


def test_new_project_opens_in_main_window(qtbot, monkeypatch, installs, defaults, tmp_path):
    monkeypatch.setattr(ProjectDialog, "exec", lambda self: self.accept())
    window = load_main_window()
    qtbot.addWidget(window)
    assert window.projects.stack.currentIndex() == WELCOME_PAGE
    window.findChild(QAction, "actionNewProject").trigger()

    assert window.projects.stack.currentIndex() == PROJECT_PAGE
    assert window.findChild(QLabel, "projectNameValue").text() == "Holiday"
    assert window.findChild(QLabel, "installValue").text() == "Two"
    tree = window.projects.files_tree
    assert tree.topLevelItemCount() == 3
    assert tree.topLevelItem(0).text(1) == "Transcode whole file"
    assert AppSettings.load().recent_projects == [str(tmp_path / "out" / "Holiday.ffproj")]
    assert window.findChild(QAction, "actionSaveProject").isEnabled()


def test_open_project_from_menu_and_recent_list(qtbot, monkeypatch, installs, media, tmp_path):
    project = Project("Trip", media, tmp_path / "out", installs[0])
    project.add_file("a.mp4")
    project.add_file("gone.mp4")
    path = project.save(tmp_path / "trip.ffproj")
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(path), ""))
    )

    window = load_main_window()
    qtbot.addWidget(window)
    window.findChild(QAction, "actionOpenProject").trigger()
    controller = window.projects
    assert controller.project == project and controller.project_path == path
    tree = controller.files_tree
    assert [tree.topLevelItem(i).text(STATUS_COLUMN) for i in range(2)] == ["", "Missing"]
    assert "1 source file(s) not found." in window.statusBar().currentMessage()

    # A fresh window lists it under recent projects and opens it from there.
    window2 = load_main_window()
    qtbot.addWidget(window2)
    recent = window2.projects.recent_list
    assert recent.count() == 1
    recent.itemActivated.emit(recent.item(0))
    assert window2.projects.project == project


def test_open_invalid_project_warns(qtbot, monkeypatch, tmp_path):
    warnings = []
    monkeypatch.setattr(
        main_window_module.QMessageBox,
        "warning",
        staticmethod(lambda *a, **k: warnings.append(a[2]) or QMessageBox.Ok),
    )
    bad = tmp_path / "bad.ffproj"
    bad.write_text("not json")
    window = load_main_window()
    qtbot.addWidget(window)
    assert window.projects.open_path(bad) is None
    assert warnings and "Could not open" in warnings[0]
    assert window.projects.stack.currentIndex() == WELCOME_PAGE


def test_project_settings_edits_and_saves(qtbot, monkeypatch, installs, media, tmp_path):
    project = Project("Trip", media, tmp_path / "out", installs[0])
    project.add_file("a.mp4")
    path = project.save(tmp_path / "trip.ffproj")
    window = load_main_window()
    qtbot.addWidget(window)
    window.projects.open_path(path)

    def edit(self):
        assert self.name_edit.text() == "Trip"
        assert self.selected_install() == installs[0]
        assert file_names(self) == ["a.mp4"]
        self.name_edit.setText("Renamed")
        self.scan_source()
        self.accept()

    monkeypatch.setattr(ProjectDialog, "exec", edit)
    window.findChild(QAction, "actionProjectSettings").trigger()
    saved = Project.load(path)
    assert saved.name == "Renamed"
    assert [f.path.as_posix() for f in saved.files] == ["a.mp4", "b.mkv", "extras/c.mov"]
    assert window.findChild(QLabel, "projectNameValue").text() == "Renamed"


def destinations(tree) -> list[str]:
    return [tree.topLevelItem(i).text(2) for i in range(tree.topLevelItemCount())]


def test_file_list_shows_destination(qtbot, installs, defaults, tmp_path):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert destinations(dialog.files_tree) == ["a.mp4", "b.mkv", "extras/c.mov"]
    item = dialog.files_tree.topLevelItem(2)
    assert item.toolTip(DESTINATION_COLUMN) == str(tmp_path / "out" / "extras" / "c.mov")
    dialog.destination_edit.setText(str(tmp_path / "elsewhere"))
    assert item.toolTip(DESTINATION_COLUMN) == str(tmp_path / "elsewhere" / "extras" / "c.mov")


def test_output_options_dialog(qtbot, tmp_path):
    from ffmpeg_ui.core.project import SourceFile

    sources = [SourceFile(Path("a.avi")), SourceFile(Path("sub/b.mov"), output_extension=".webm")]
    dialog = OutputOptionsDialog(
        sources, lambda s: tmp_path / s.path.with_suffix(s.output_extension or s.path.suffix)
    )
    qtbot.addWidget(dialog.dialog)
    assert dialog.extension_combo.currentText() == SAME_AS_SOURCE
    assert dialog.destination_label.text().startswith(str(tmp_path / "a.avi"))
    dialog.extension_combo.setEditText("MKV")
    assert dialog.destination_label.text().startswith(str(tmp_path / "a.mkv"))
    dialog.accept()
    assert [s.output_extension for s in sources] == [".mkv", ".mkv"]

    single = OutputOptionsDialog([sources[1]], lambda s: Path(s.path))
    qtbot.addWidget(single.dialog)
    assert single.extension_combo.currentText() == ".mkv"
    single.extension_combo.setCurrentIndex(0)
    single.accept()
    assert sources[1].output_extension == ""


def test_new_project_output_options_apply_to_selection(qtbot, monkeypatch, installs, defaults):
    def choose_mkv(self):
        self.set_extension(".mkv")
        self.accept()

    monkeypatch.setattr(OutputOptionsDialog, "exec", choose_mkv)
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert not dialog.options_button.isEnabled()
    dialog.files_tree.topLevelItem(0).setSelected(True)
    dialog.files_tree.topLevelItem(2).setSelected(True)
    assert dialog.options_button.isEnabled()
    dialog.options_button.click()
    assert destinations(dialog.files_tree) == ["a.mkv", "b.mkv", "extras/c.mkv"]
    dialog.accept()
    saved = Project.load(dialog.project_path)
    assert [f.output_extension for f in saved.files] == [".mkv", "", ".mkv"]


def test_main_window_output_options_saves(qtbot, monkeypatch, installs, media, tmp_path):
    project = Project("Trip", media, tmp_path / "out", installs[0])
    project.add_file("a.mp4")
    project.add_file("extras/c.mov")
    path = project.save(tmp_path / "trip.ffproj")
    window = load_main_window()
    qtbot.addWidget(window)
    controller = window.projects
    controller.open_path(path)
    assert destinations(controller.files_tree) == ["a.mp4", "extras/c.mov"]
    assert not controller.options_button.isEnabled()

    def choose_webm(self):
        self.set_extension("webm")
        self.accept()

    monkeypatch.setattr(OutputOptionsDialog, "exec", choose_webm)
    controller.files_tree.topLevelItem(1).setSelected(True)
    controller.options_button.click()
    assert destinations(controller.files_tree) == ["a.mp4", "extras/c.webm"]
    assert [f.output_extension for f in Project.load(path).files] == ["", ".webm"]


def test_source_is_not_scanned_by_default(qtbot, installs, defaults, media):
    defaults.scan_source_on_select = False
    defaults.save()
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.name_edit.text() == "Holiday"
    assert file_names(dialog) == []
    assert not ok_enabled(dialog)

    dialog.source_edit.setText(str(media / "extras"))
    dialog.source_edit.editingFinished.emit()
    assert file_names(dialog) == [] and dialog.name_edit.text() == "extras"

    dialog.dialog.findChild(QPushButton, "rescanButton").click()
    assert file_names(dialog) == ["c.mov"]
    assert ok_enabled(dialog)


def test_scan_preference_in_settings_window(qtbot):
    from ffmpeg_ui.ui.settings_dialog import SettingsDialog

    assert AppSettings().scan_source_on_select is False
    dialog = SettingsDialog()
    qtbot.addWidget(dialog.dialog)
    assert not dialog.scan_check.isChecked()
    dialog.scan_check.setChecked(True)
    dialog.accept()
    assert AppSettings.load().scan_source_on_select is True
