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
from ffmpeg_ui.ui import project_dialog as project_dialog_module
from ffmpeg_ui.ui.file_options_dialog import SAME_AS_SOURCE, FileOptionsDialog
from ffmpeg_ui.ui.main_window import PROJECT_PAGE, STATUS_COLUMN, WELCOME_PAGE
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
    assert dialog.name_edit.text() == "New Project"
    assert file_names(dialog) == ["a.mp4", "b.mkv", "extras/c.mov"]
    assert dialog.project_file_path() == tmp_path / "out" / "New Project.ffproj"
    assert ok_enabled(dialog)


def test_new_project_without_defaults_needs_input(qtbot, monkeypatch, installs):
    warnings = []
    monkeypatch.setattr(
        project_dialog_module.QMessageBox,
        "warning",
        staticmethod(lambda *a, **k: warnings.append(a[2]) or QMessageBox.Ok),
    )
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.name_edit.text() == "New Project" and file_names(dialog) == []
    # OK stays clickable and says what is missing instead of doing nothing.
    assert ok_enabled(dialog)
    dialog.buttons.button(QDialogButtonBox.Ok).click()
    assert not dialog.accepted and dialog.project_path is None
    assert "Source directory is empty." in warnings[0]
    assert "Destination directory is empty." in warnings[0]


def test_new_project_without_files_is_saved(qtbot, installs, defaults):
    defaults.scan_source_on_select = False
    defaults.save()
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert file_names(dialog) == [] and dialog.problems() == []
    dialog.buttons.button(QDialogButtonBox.Ok).click()
    assert dialog.accepted and Project.load(dialog.project_path).files == []


def test_same_source_and_destination_is_a_problem(qtbot, installs, defaults):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    dialog.destination_edit.setText(defaults.default_source_dir)
    assert any("must differ" in p for p in dialog.problems())
    assert "must differ" in dialog.validation_label.text()


def test_changing_source_rescans(qtbot, installs, defaults, media):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    dialog.source_edit.setText(str(media / "extras"))
    dialog.source_edit.editingFinished.emit()
    assert file_names(dialog) == ["c.mov"]
    assert dialog.name_edit.text() == "New Project"


def test_ok_saves_checked_files_only(qtbot, installs, defaults, tmp_path):
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    dialog.files_tree.topLevelItem(1).setCheckState(FILE_COLUMN, Qt.Unchecked)
    dialog.install_combo.setCurrentIndex(0)
    dialog.accept()
    assert dialog.accepted
    assert dialog.project_path == tmp_path / "out" / "New Project.ffproj"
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
    assert window.findChild(QLabel, "projectNameValue").text() == "New Project"
    assert window.findChild(QLabel, "installValue").text() == "Two"
    tree = window.projects.files_tree
    assert tree.topLevelItemCount() == 3
    assert tree.topLevelItem(0).text(1) == "Transcode whole file"
    assert AppSettings.load().recent_projects == [str(tmp_path / "out" / "New Project.ffproj")]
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
    recent = window2.projects.projects_list
    assert recent.count() == 1
    recent.itemClicked.emit(recent.item(0))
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


def test_file_options_dialog(qtbot, tmp_path):
    from ffmpeg_ui.core.project import SourceFile

    sources = [SourceFile(Path("a.avi")), SourceFile(Path("sub/b.mov"), output_extension=".webm")]
    dialog = FileOptionsDialog(
        sources, lambda s: tmp_path / s.path.with_suffix(s.output_extension or s.path.suffix)
    )
    qtbot.addWidget(dialog.dialog)
    assert dialog.extension_combo.currentText() == SAME_AS_SOURCE
    assert dialog.destination_label.text().startswith(str(tmp_path / "a.avi"))
    dialog.extension_combo.setEditText("MKV")
    assert dialog.destination_label.text().startswith(str(tmp_path / "a.mkv"))
    dialog.accept()
    assert [s.output_extension for s in sources] == [".mkv", ".mkv"]

    single = FileOptionsDialog([sources[1]], lambda s: Path(s.path))
    qtbot.addWidget(single.dialog)
    assert single.extension_combo.currentText() == ".mkv"
    single.extension_combo.setCurrentIndex(0)
    single.accept()
    assert sources[1].output_extension == ""


def test_new_project_output_options_apply_to_selection(qtbot, monkeypatch, installs, defaults):
    def choose_mkv(self):
        self.set_extension(".mkv")
        self.accept()

    monkeypatch.setattr(FileOptionsDialog, "exec", choose_mkv)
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

    monkeypatch.setattr(FileOptionsDialog, "exec", choose_webm)
    controller.files_tree.topLevelItem(1).setSelected(True)
    controller.options_button.click()
    assert destinations(controller.files_tree) == ["a.mp4", "extras/c.webm"]
    assert [f.output_extension for f in Project.load(path).files] == ["", ".webm"]


def test_source_is_not_scanned_by_default(qtbot, installs, defaults, media):
    defaults.scan_source_on_select = False
    defaults.save()
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.name_edit.text() == "New Project"
    assert file_names(dialog) == []

    dialog.source_edit.setText(str(media / "extras"))
    dialog.source_edit.editingFinished.emit()
    assert file_names(dialog) == []

    dialog.dialog.findChild(QPushButton, "rescanButton").click()
    assert file_names(dialog) == ["c.mov"]


def test_scan_preference_in_settings_window(qtbot):
    from ffmpeg_ui.ui.settings_dialog import SettingsDialog

    assert AppSettings().scan_source_on_select is False
    dialog = SettingsDialog()
    qtbot.addWidget(dialog.dialog)
    assert not dialog.scan_check.isChecked()
    dialog.scan_check.setChecked(True)
    dialog.accept()
    assert AppSettings.load().scan_source_on_select is True


def tree_text(tree) -> dict[str, list[str]]:
    """Top level rows of the details tree, each with its children as 'label: value'."""
    result = {}
    for i in range(tree.topLevelItemCount()):
        top = tree.topLevelItem(i)
        rows = []
        for j in range(top.childCount()):
            child = top.child(j)
            rows.append(f"{child.text(0)}: {child.text(1)}")
            rows += [
                f"  {child.child(k).text(0)}: {child.child(k).text(1)}"
                for k in range(child.childCount())
            ]
        result[top.text(0)] = rows
    return result


def test_file_options_analyzes_file(qtbot, system_install, multi_audio_media):
    from ffmpeg_ui.core.project import SourceFile

    source = SourceFile(Path(multi_audio_media.name))
    dialog = FileOptionsDialog(
        [source],
        lambda s: Path("/out") / s.path,
        install=system_install,
        absolute_path=lambda s: multi_audio_media.parent / s.path,
    )
    qtbot.addWidget(dialog.dialog)
    assert dialog.dialog.windowTitle() == "File options"
    qtbot.waitUntil(lambda: dialog.info is not None or bool(dialog.error), timeout=10000)
    assert not dialog.error

    assert "4 streams (1 video, 3 audio)" in dialog.summary_label.text()
    tree = tree_text(dialog.details_tree)
    assert "Streams (4)" in tree and "Metadata" in tree
    streams = tree["Streams (4)"]
    assert streams[0].startswith("#0 Video: h264 320x240 25 fps")
    assert "  Resolution: 320x240" in streams
    assert '#1 Audio (default): aac 44100 Hz mono [eng] "English"' in streams
    assert "  Title: Commentary" in streams
    assert any(row.startswith("  Language: fre") for row in streams)
    assert any(row.startswith("Duration: 0:02") for row in tree["Format"])
    assert any(row.lower().startswith("encoder:") for row in tree["Metadata"])


def test_file_options_reports_missing_file_and_ffprobe(qtbot, tmp_path):
    from ffmpeg_ui.core.project import SourceFile

    sources = [SourceFile(Path("gone.mp4")), SourceFile(Path("b.mp4"))]
    no_probe = FFmpegInstall(tmp_path / "ffmpeg")
    dialog = FileOptionsDialog(sources, lambda s: s.path, install=no_probe)
    qtbot.addWidget(dialog.dialog)
    assert "No ffprobe" in dialog.summary_label.text()
    assert "first of 2 files" in dialog.summary_label.text()

    with_probe = FFmpegInstall(tmp_path / "ffmpeg", tmp_path / "ffprobe")
    dialog = FileOptionsDialog(
        sources[:1], lambda s: s.path, install=with_probe, absolute_path=lambda s: tmp_path / s.path
    )
    qtbot.addWidget(dialog.dialog)
    assert "File not found" in dialog.summary_label.text()


def test_format_helpers():
    from ffmpeg_ui.core.probe import format_bit_rate, format_duration, format_size

    assert format_duration(3725.5) == "1:02:05.50"
    assert format_duration(65) == "1:05.00"
    assert format_duration(None) == ""
    assert format_size(500) == "500 bytes"
    assert format_size(1536) == "1.5 KiB"
    assert format_bit_rate(128000) == "128 kb/s"
    assert format_bit_rate(4_500_000) == "4.5 Mb/s"


def test_source_defaults_to_videos_folder(qtbot, monkeypatch, installs, tmp_path):
    videos = tmp_path / "Videos"
    videos.mkdir()
    monkeypatch.setattr(project_dialog_module, "videos_dir", lambda: str(videos))
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.source_edit.text() == str(videos)

    AppSettings(default_source_dir=str(tmp_path)).save()
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.source_edit.text() == str(tmp_path)


def test_videos_dir_follows_xdg_user_dirs(tmp_path, monkeypatch):
    import sys

    if not sys.platform.startswith("linux"):
        pytest.skip("xdg-user-dirs is Linux only")
    from ffmpeg_ui.core import settings as settings_module

    films = tmp_path / "home" / "Filme"
    films.mkdir(parents=True)
    (tmp_path / "user-dirs.dirs").write_text('XDG_VIDEOS_DIR="$HOME/Filme"\n')
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert settings_module.videos_dir() == str(films)


def test_choose_directory_has_new_folder_button(qtbot, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog, QToolButton

    from ffmpeg_ui.ui import choose_directory

    seen = {}

    def fake_exec(self):
        button = self.findChild(QToolButton, "newFolderButton")
        seen["text"] = button.text()
        seen["visible"] = not button.isHidden()
        seen["native"] = not self.testOption(QFileDialog.DontUseNativeDialog)
        self.selectFile(str(tmp_path))
        return QFileDialog.Accepted

    monkeypatch.setattr(QFileDialog, "exec", fake_exec)
    assert choose_directory(None, "Pick", str(tmp_path)) == str(tmp_path)
    assert seen == {"text": "New Folder", "visible": True, "native": False}
