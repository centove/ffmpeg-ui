"""Creating, opening and showing projects in the main window."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFileDialog,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
)

from ffmpeg_ui import __version__
from ffmpeg_ui.core.project import Project, SourceFile
from ffmpeg_ui.core.settings import AppSettings
from ffmpeg_ui.ui.file_options_dialog import FileOptionsDialog
from ffmpeg_ui.ui.project_dialog import PROJECT_FILTER, ProjectDialog, remember_dirs

WELCOME_PAGE, PROJECT_PAGE = 0, 1
FILE_COLUMN, OPERATION_COLUMN, DESTINATION_COLUMN, DURATION_COLUMN, STATUS_COLUMN = range(5)


class ProjectController(QObject):
    """Owns the open project and keeps the main window in step with it."""

    def __init__(
        self,
        window: QMainWindow,
        registry_path: Path | None = None,
        settings_path: Path | None = None,
    ):
        super().__init__(window)
        self.window = window
        self.registry_path = registry_path
        self.settings_path = settings_path
        self.project: Project | None = None
        self.project_path: Path | None = None
        # Projects opened in this session, by resolved file path, so switching
        # back to one keeps it as it was.
        self.open_projects: dict[str, Project] = {}

        find = window.findChild
        self.stack: QStackedWidget = find(QStackedWidget, "mainStack")
        self.files_tree: QTreeWidget = find(QTreeWidget, "sourceFilesTree")
        self.projects_list: QListWidget = find(QListWidget, "projectsList")
        self.save_action: QAction = find(QAction, "actionSaveProject")
        self.save_as_action: QAction = find(QAction, "actionSaveProjectAs")
        self.remove_action: QAction = find(QAction, "actionRemoveFromList")
        self.settings_action: QAction = find(QAction, "actionProjectSettings")
        self.options_button: QPushButton = find(QPushButton, "fileOptionsButton")

        header = self.files_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(FILE_COLUMN, QHeaderView.Stretch)
        header.setSectionResizeMode(DESTINATION_COLUMN, QHeaderView.Stretch)
        for column in (OPERATION_COLUMN, DURATION_COLUMN, STATUS_COLUMN):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)

        find(QAction, "actionNewProject").triggered.connect(self.new_project)
        find(QAction, "actionOpenProject").triggered.connect(self.open_project_dialog)
        self.save_action.triggered.connect(self.save_project)
        self.save_as_action.triggered.connect(self.save_project_as)
        self.settings_action.triggered.connect(self.edit_project)
        find(QPushButton, "newProjectButton").clicked.connect(self.new_project)
        find(QPushButton, "openProjectButton").clicked.connect(self.open_project_dialog)
        self.options_button.clicked.connect(self.edit_file_options)
        self.files_tree.itemDoubleClicked.connect(lambda *_: self.edit_file_options())
        self.files_tree.itemSelectionChanged.connect(self._update_actions)
        self.projects_list.itemClicked.connect(self._project_clicked)
        self.projects_list.itemActivated.connect(self._project_clicked)
        self.projects_list.addAction(self.remove_action)
        self.remove_action.triggered.connect(self._remove_selected_from_list)

        self._update_actions()
        self.refresh_projects()

    # ------------------------------------------------------------ actions

    def new_project(self) -> Project | None:
        dialog = ProjectDialog(
            self.window, registry_path=self.registry_path, settings_path=self.settings_path
        )
        dialog.exec()
        if not dialog.accepted or dialog.project_path is None:
            return None
        self.show_project(dialog.project, dialog.project_path)
        self.window.statusBar().showMessage(f"Saved new project to {dialog.project_path}", 8000)
        return dialog.project

    def open_project_dialog(self) -> Project | None:
        path, _ = QFileDialog.getOpenFileName(
            self.window, "Open project", self._open_start_dir(), PROJECT_FILTER
        )
        if not path:
            return None
        remember_dirs(self.settings_path, {"project": Path(path).parent})
        return self.open_path(Path(path))

    def open_path(self, path: Path) -> Project | None:
        """Show the project saved at ``path``, reusing it if it is already open."""
        key = _key(path)
        if key in self.open_projects:
            self.show_project(self.open_projects[key], path)
            return self.open_projects[key]
        try:
            project = Project.load(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.window, "Open project", f"Could not open the project:\n{exc}")
            return None
        self.show_project(project, path)
        return project

    def save_project(self) -> bool:
        if self.project is None or self.project_path is None:
            return False
        try:
            self.project_path = self.project.save(self.project_path)
        except OSError as exc:
            QMessageBox.warning(self.window, "Save project", f"Could not save the project:\n{exc}")
            return False
        self.window.statusBar().showMessage(f"Saved {self.project_path}", 5000)
        return True

    def save_project_as(self) -> bool:
        if self.project is None:
            return False
        start = str(self.project_path) if self.project_path else self._open_start_dir()
        path, _ = QFileDialog.getSaveFileName(self.window, "Save project as", start, PROJECT_FILTER)
        if not path:
            return False
        try:
            saved = self.project.save(Path(path))
        except OSError as exc:
            QMessageBox.warning(self.window, "Save project", f"Could not save the project:\n{exc}")
            return False
        remember_dirs(self.settings_path, {"project": saved.parent})
        self.show_project(self.project, saved)
        self.window.statusBar().showMessage(f"Saved {saved}", 5000)
        return True

    def edit_project(self) -> bool:
        if self.project is None:
            return False
        dialog = ProjectDialog(
            self.window,
            project=self.project,
            registry_path=self.registry_path,
            settings_path=self.settings_path,
        )
        dialog.exec()
        if not dialog.accepted:
            return False
        self.show_project(self.project, self.project_path)
        return self.save_project()

    def edit_file_options(self) -> bool:
        """Edit the operation and output format of the selected files, then save."""
        if self.project is None:
            return False
        items = sorted(self.files_tree.selectedItems(), key=self.files_tree.indexOfTopLevelItem)
        sources = [item.data(FILE_COLUMN, Qt.UserRole) for item in items]
        if not sources:
            return False
        dialog = FileOptionsDialog(
            sources,
            self.project.output_path,
            self.window,
            install=self.project.install,
            absolute_path=self.project.absolute_path,
        )
        dialog.exec()
        if not dialog.accepted:
            return False
        for item in items:
            self._show_result(item)
        return self.save_project()

    # ------------------------------------------------------------- display

    def show_project(self, project: Project, path: Path | None) -> None:
        self.project = project
        self.project_path = Path(path) if path else None
        find = self.window.findChild
        find(QLabel, "projectNameValue").setText(project.name)
        find(QLabel, "sourceDirValue").setText(str(project.source_dir))
        find(QLabel, "destinationDirValue").setText(str(project.destination_dir))
        install_text = project.install.display_name
        if not project.install.exists():
            install_text += " (missing)"
        install_label = find(QLabel, "installValue")
        install_label.setText(install_text)
        install_label.setToolTip(str(project.install.ffmpeg))
        self._fill_files()
        self.stack.setCurrentIndex(PROJECT_PAGE)
        self.window.setWindowTitle(f"{project.name} - ffmpeg-ui {__version__}")
        self._update_actions()
        problems = [p for p in project.validate() if "Source directory" not in p]
        missing = project.missing_files()
        if missing:
            problems.append(f"{len(missing)} source file(s) not found.")
        if not project.source_dir.is_dir():
            problems.insert(0, f"Source directory not found: {project.source_dir}")
        if problems:
            self.window.statusBar().showMessage(" ".join(problems))
        else:
            self.window.statusBar().clearMessage()
        if self.project_path is not None:
            self.open_projects[_key(self.project_path)] = project
            self._remember(self.project_path)
        else:
            self.refresh_projects()

    def refresh_projects(self) -> None:
        """List recent projects, newest first, with the current one in bold."""
        self.projects_list.clear()
        current = _key(self.project_path) if self.project_path else None
        for path in AppSettings.load(self.settings_path).recent_projects:
            key = _key(path)
            project = self.open_projects.get(key)
            name = project.name if project else Path(path).stem
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            if key == current:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            if not Path(path).is_file():
                item.setText(f"{name} (missing)")
                item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
            self.projects_list.addItem(item)
            if key == current:
                self.projects_list.setCurrentItem(item)

    # ------------------------------------------------------------- private

    def _fill_files(self) -> None:
        self.files_tree.clear()
        for source in self.project.files:
            exists = self.project.absolute_path(source).is_file()
            item = QTreeWidgetItem([source.path.as_posix(), "", "", "", ""])
            item.setText(STATUS_COLUMN, "" if exists else "Missing")
            item.setData(FILE_COLUMN, Qt.UserRole, source)
            item.setToolTip(FILE_COLUMN, str(self.project.absolute_path(source)))
            self._show_result(item)
            self.files_tree.addTopLevelItem(item)

    def _show_result(self, item: QTreeWidgetItem) -> None:
        source: SourceFile = item.data(FILE_COLUMN, Qt.UserRole)
        output = self.project.output_path(source)
        try:
            shown = output.relative_to(self.project.destination_dir).as_posix()
        except ValueError:
            shown = str(output)
        item.setText(OPERATION_COLUMN, source.operation.label)
        item.setText(DESTINATION_COLUMN, shown)
        item.setToolTip(DESTINATION_COLUMN, str(output))

    def _update_actions(self) -> None:
        has_project = self.project is not None
        self.save_action.setEnabled(has_project)
        self.save_as_action.setEnabled(has_project)
        self.settings_action.setEnabled(has_project)
        self.options_button.setEnabled(has_project and bool(self.files_tree.selectedItems()))

    def _remember(self, path: Path) -> None:
        settings = AppSettings.load(self.settings_path)
        settings.add_recent_project(path.resolve())
        try:
            settings.save(self.settings_path)
        except OSError:
            pass
        self.refresh_projects()

    def _project_clicked(self, item: QListWidgetItem) -> None:
        path = Path(item.data(Qt.UserRole))
        if self.project_path is None or _key(path) != _key(self.project_path):
            self.open_path(path)

    def _remove_selected_from_list(self) -> None:
        item = self.projects_list.currentItem()
        if item is None:
            return
        path = item.data(Qt.UserRole)
        settings = AppSettings.load(self.settings_path)
        settings.remove_recent_project(path)
        try:
            settings.save(self.settings_path)
        except OSError:
            return
        self.refresh_projects()

    def _open_start_dir(self) -> str:
        settings = AppSettings.load(self.settings_path)
        fallback = (
            str(Path(settings.recent_projects[0]).parent)
            if settings.recent_projects
            else settings.default_destination_dir
        )
        return settings.last_dir("project", fallback)


def _key(path: Path | str) -> str:
    return str(Path(path).resolve())
