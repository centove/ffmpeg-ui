from pathlib import Path

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog, QToolBar

from ffmpeg_ui.app import load_main_window
from ffmpeg_ui.core.binaries import FFmpegInstall, InstallRegistry
from ffmpeg_ui.core.project import Project
from ffmpeg_ui.core.settings import AppSettings
from ffmpeg_ui.ui import project_dialog
from ffmpeg_ui.ui.main_window import PROJECT_PAGE
from ffmpeg_ui.ui.project_dialog import ProjectDialog


@pytest.fixture
def install(tmp_path: Path) -> FFmpegInstall:
    ffmpeg = tmp_path / "bin" / "ffmpeg"
    ffmpeg.parent.mkdir()
    ffmpeg.write_text("")
    reg = InstallRegistry()
    reg.add(FFmpegInstall(ffmpeg, label="Test"))
    reg.save()
    return reg.default


def make_project(tmp_path: Path, install: FFmpegInstall, name: str) -> Path:
    src = tmp_path / f"{name}-src"
    src.mkdir()
    (src / "a.mp4").write_text("")
    project = Project(name, src, tmp_path / f"{name}-out", install)
    project.add_file("a.mp4")
    return project.save(tmp_path / f"{name}.ffproj")


def list_texts(window) -> list[str]:
    lst = window.projects.projects_list
    return [lst.item(i).text() for i in range(lst.count())]


def bold_rows(window) -> list[str]:
    lst = window.projects.projects_list
    return [lst.item(i).text() for i in range(lst.count()) if lst.item(i).font().bold()]


def test_projects_list_switches_between_projects(qtbot, install, tmp_path):
    one = make_project(tmp_path, install, "One")
    two = make_project(tmp_path, install, "Two")
    window = load_main_window()
    qtbot.addWidget(window)
    controller = window.projects
    assert list_texts(window) == []

    first = controller.open_path(one)
    controller.open_path(two)
    assert list_texts(window) == ["Two", "One"]
    assert bold_rows(window) == ["Two"]

    controller.projects_list.itemClicked.emit(controller.projects_list.item(1))
    assert controller.project is first  # the open project is reused, not reloaded
    assert controller.stack.currentIndex() == PROJECT_PAGE
    assert bold_rows(window) == ["One"]
    assert list_texts(window) == ["One", "Two"]

    # A new window lists the same recent projects.
    window2 = load_main_window()
    qtbot.addWidget(window2)
    assert list_texts(window2) == ["One", "Two"] and bold_rows(window2) == []


def test_projects_list_marks_missing_and_can_remove(qtbot, install, tmp_path):
    one = make_project(tmp_path, install, "One")
    settings = AppSettings()
    settings.add_recent_project(tmp_path / "gone.ffproj")
    settings.add_recent_project(one)
    settings.save()
    window = load_main_window()
    qtbot.addWidget(window)
    assert list_texts(window) == ["One", "gone (missing)"]

    lst = window.projects.projects_list
    lst.setCurrentRow(1)
    window.projects.remove_action.trigger()
    assert list_texts(window) == ["One"]
    assert AppSettings.load().recent_projects == [str(one)]


def test_save_actions_on_toolbar_and_save_as(qtbot, monkeypatch, install, tmp_path):
    one = make_project(tmp_path, install, "One")
    window = load_main_window()
    qtbot.addWidget(window)
    toolbar = window.findChild(QToolBar, "mainToolBar")
    names = [a.objectName() for a in toolbar.actions()]
    for name in (
        "actionNewProject",
        "actionOpenProject",
        "actionSaveProject",
        "actionSaveProjectAs",
    ):
        assert name in names
    assert not window.findChild(QAction, "actionSaveProject").isEnabled()

    window.projects.open_path(one)
    assert window.findChild(QAction, "actionSaveProject").isEnabled()
    copy = tmp_path / "copies" / "Copy"
    copy.parent.mkdir()
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(copy), ""))
    )
    window.findChild(QAction, "actionSaveProjectAs").trigger()
    saved = copy.with_name("Copy.ffproj")
    assert window.projects.project_path == saved and Project.load(saved).name == "One"
    settings = AppSettings.load()
    assert settings.recent_projects[0] == str(saved)
    assert settings.last_dir("project") == str(copy.parent)


def test_new_project_remembers_folders(qtbot, monkeypatch, install, tmp_path):
    src, out, extra = tmp_path / "media", tmp_path / "encoded", tmp_path / "more"
    for d in (src, out, extra):
        d.mkdir()
    (src / "a.mp4").write_text("")
    (extra / "b.mkv").write_text("")
    starts = []

    def choose_dir(parent, title, start):
        starts.append(start)
        return str(src if "Source" in title else out)

    monkeypatch.setattr(project_dialog, "choose_directory", choose_dir)
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileNames",
        staticmethod(
            lambda parent, title, start: (starts.append(start) or [str(extra / "b.mkv")], "")
        ),
    )

    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.name_edit.text() == "New Project"
    assert dialog.source_edit.text() == "" and dialog.destination_edit.text() == ""
    assert dialog.problems()[:2] == [
        "Source directory is empty.",
        "Destination directory is empty.",
    ]
    dialog.dialog.findChild(type(dialog.remove_button), "browseSourceButton").click()
    dialog.dialog.findChild(type(dialog.remove_button), "browseDestinationButton").click()
    dialog.dialog.findChild(type(dialog.remove_button), "addFilesButton").click()
    assert dialog.project_file_path() == out / "New Project.ffproj"
    dialog.accept()
    assert dialog.accepted and dialog.project_path == out / "New Project.ffproj"

    settings = AppSettings.load()
    assert settings.last_dirs == {
        "source": str(src),
        "destination": str(out),
        "add_files": str(extra),
        "project": str(out),
    }

    # Next time the fields and file dialogs start from those folders.
    starts.clear()
    again = ProjectDialog()
    qtbot.addWidget(again.dialog)
    assert again.source_edit.text() == str(src)
    assert again.destination_edit.text() == str(out)
    again.source_edit.clear()
    again.dialog.findChild(type(again.remove_button), "browseSourceButton").click()
    again.dialog.findChild(type(again.remove_button), "addFilesButton").click()
    assert starts == [str(src), str(extra)]


def test_settings_defaults_win_over_remembered_folders(qtbot, install, tmp_path):
    settings = AppSettings(default_source_dir=str(tmp_path / "default"))
    settings.remember_dir("source", tmp_path / "last")
    settings.remember_dir("destination", tmp_path / "last-out")
    settings.save()
    dialog = ProjectDialog()
    qtbot.addWidget(dialog.dialog)
    assert dialog.source_edit.text() == str(tmp_path / "default")
    assert dialog.destination_edit.text() == str(tmp_path / "last-out")
