"""The New Project dialog, also used to edit the settings of an open project."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from ffmpeg_ui.core.binaries import FFmpegInstall, InstallRegistry
from ffmpeg_ui.core.project import (
    PROJECT_SUFFIX,
    Project,
    SourceFile,
    scan_media_files,
)
from ffmpeg_ui.core.settings import AppSettings
from ffmpeg_ui.ui import exec_and_delete, load_ui
from ffmpeg_ui.ui.file_options_dialog import FileOptionsDialog

FILE_COLUMN, OPERATION_COLUMN, DESTINATION_COLUMN = 0, 1, 2
PROJECT_FILTER = f"ffmpeg-ui projects (*{PROJECT_SUFFIX})"


class ProjectDialog:
    """Loads new_project_dialog.ui and builds a :class:`Project` from it.

    With ``project=None`` it is the New Project dialog, prefilled from the
    Settings defaults (folders and default ffmpeg install). With a project it
    edits that project in place when OK is pressed.

    After OK, :attr:`project` holds the result and, for a new project,
    :attr:`project_path` the file it was saved to.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        project: Project | None = None,
        registry_path: Path | None = None,
        settings_path: Path | None = None,
    ):
        self.registry_path = registry_path
        self.settings_path = settings_path
        self.editing = project
        self.project: Project | None = project
        self.project_path: Path | None = None
        self.accepted = False  # True once OK has been pressed and the project is valid
        self._project_file_touched = False
        self._current_source: Path | None = None

        self.dialog: QDialog = load_ui("new_project_dialog", parent)
        find = self.dialog.findChild
        self.name_edit: QLineEdit = find(QLineEdit, "nameEdit")
        self.source_edit: QLineEdit = find(QLineEdit, "sourceDirEdit")
        self.destination_edit: QLineEdit = find(QLineEdit, "destinationDirEdit")
        self.install_combo: QComboBox = find(QComboBox, "installCombo")
        self.project_file_edit: QLineEdit = find(QLineEdit, "projectFileEdit")
        self.files_tree: QTreeWidget = find(QTreeWidget, "filesTree")
        self.count_label: QLabel = find(QLabel, "filesCountLabel")
        self.validation_label: QLabel = find(QLabel, "validationLabel")
        self.buttons: QDialogButtonBox = find(QDialogButtonBox, "buttonBox")
        self.remove_button: QPushButton = find(QPushButton, "removeFilesButton")
        self.options_button: QPushButton = find(QPushButton, "fileOptionsButton")

        header = self.files_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(FILE_COLUMN, QHeaderView.Stretch)
        header.setSectionResizeMode(OPERATION_COLUMN, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(DESTINATION_COLUMN, QHeaderView.Stretch)

        find(QPushButton, "browseSourceButton").clicked.connect(self._browse_source)
        find(QPushButton, "browseDestinationButton").clicked.connect(
            lambda: self._browse_dir(self.destination_edit, "Destination directory")
        )
        find(QPushButton, "browseProjectFileButton").clicked.connect(self._browse_project_file)
        find(QPushButton, "manageInstallsButton").clicked.connect(self._manage_installs)
        find(QPushButton, "addFilesButton").clicked.connect(self._add_files_dialog)
        find(QPushButton, "rescanButton").clicked.connect(self.scan_source)
        self.remove_button.clicked.connect(self.remove_selected)
        self.options_button.clicked.connect(self.edit_file_options)
        self.files_tree.itemDoubleClicked.connect(lambda *_: self.edit_file_options())
        self.files_tree.itemSelectionChanged.connect(self._update_buttons)
        self.app_settings = AppSettings.load(settings_path)
        self.files_tree.itemChanged.connect(lambda *_: self.revalidate())

        self.source_edit.editingFinished.connect(self._source_changed)
        self.project_file_edit.textEdited.connect(self._project_file_edited)
        for edit in (self.name_edit, self.source_edit, self.destination_edit):
            edit.textChanged.connect(self._fields_changed)
        self.install_combo.currentIndexChanged.connect(lambda *_: self.revalidate())

        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.dialog.reject)

        if project is None:
            self._prefill_new()
        else:
            self._prefill_from(project)
        self._update_buttons()
        self.revalidate()

    # ------------------------------------------------------------ public API

    def exec(self) -> int:
        """Show the dialog modally. It is deleted afterwards; read results from this object."""
        return exec_and_delete(self.dialog)

    def selected_install(self) -> FFmpegInstall | None:
        return self.install_combo.currentData(Qt.UserRole)

    def files(self) -> list[SourceFile]:
        """The checked files in the list, in list order."""
        result = []
        for i in range(self.files_tree.topLevelItemCount()):
            item = self.files_tree.topLevelItem(i)
            if item.checkState(FILE_COLUMN) != Qt.Checked:
                continue
            result.append(item.data(FILE_COLUMN, Qt.UserRole))
        return result

    def build_project(self) -> Project | None:
        install = self.selected_install()
        if install is None:
            return None
        return Project(
            name=self.name_edit.text().strip(),
            source_dir=Path(self.source_edit.text().strip()),
            destination_dir=Path(self.destination_edit.text().strip()),
            install=install,
            files=self.files(),
            settings=dict(self.editing.settings) if self.editing else {},
        )

    def problems(self) -> list[str]:
        project = self.build_project()
        if project is None:
            return ["Choose an ffmpeg install (use Manage… to add one)."]
        problems = project.validate()
        if not self.destination_edit.text().strip():
            problems = [p for p in problems if "must differ" not in p]
        if not project.files:
            problems.append("Add at least one source file.")
        return problems

    def revalidate(self) -> list[str]:
        problems = self.problems()
        self.validation_label.setText("\n".join(problems))
        self.validation_label.setVisible(bool(problems))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(not problems)
        self._update_count()
        return problems

    def accept(self) -> None:
        if self.revalidate():
            return
        project = self.build_project()
        if self.editing is not None:
            # Keep the caller's object so references to it stay valid.
            for name in ("name", "source_dir", "destination_dir", "install", "files"):
                setattr(self.editing, name, getattr(project, name))
            self.project = self.editing
            self.accepted = True
            self.dialog.accept()
            return
        path = self.project_file_path()
        if path.exists() and not self._confirm_overwrite(path):
            return
        try:
            self.project_path = project.save(path)
        except OSError as exc:
            QMessageBox.warning(self.dialog, "New project", f"Could not save the project:\n{exc}")
            return
        self.project = project
        self.accepted = True
        self.dialog.accept()

    def project_file_path(self) -> Path:
        text = self.project_file_edit.text().strip()
        if text:
            return Path(text)
        return self._default_project_file()

    # -------------------------------------------------------------- files list

    def add_file(self, source: SourceFile, checked: bool = True) -> QTreeWidgetItem | None:
        """Add a row for ``source`` unless one with the same path is already listed."""
        for i in range(self.files_tree.topLevelItemCount()):
            existing = self.files_tree.topLevelItem(i)
            if existing.data(FILE_COLUMN, Qt.UserRole).path == source.path:
                return None
        item = QTreeWidgetItem([source.path.as_posix(), "", ""])
        item.setData(FILE_COLUMN, Qt.UserRole, source)
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(FILE_COLUMN, Qt.Checked if checked else Qt.Unchecked)
        item.setToolTip(FILE_COLUMN, str(self._absolute(source.path)))
        self._show_result(item)
        self.files_tree.addTopLevelItem(item)
        return item

    def selected_files(self) -> list[SourceFile]:
        return [item.data(FILE_COLUMN, Qt.UserRole) for item in self._selected_items()]

    def edit_file_options(self) -> bool:
        """Open the File options dialog for the selected files."""
        sources = self.selected_files()
        if not sources:
            return False
        dialog = FileOptionsDialog(
            sources,
            self._output_path,
            self.dialog,
            install=self.selected_install(),
            absolute_path=lambda source: self._absolute(source.path),
        )
        dialog.exec()
        if dialog.accepted:
            self._refresh_results()
        return dialog.accepted

    def scan_source(self) -> int:
        """Add every media file of the source directory. Returns how many were added."""
        source_dir = Path(self.source_edit.text().strip())
        self._current_source = source_dir
        added = 0
        self.files_tree.blockSignals(True)
        try:
            for rel in scan_media_files(source_dir):
                if self.add_file(SourceFile(rel)) is not None:
                    added += 1
        finally:
            self.files_tree.blockSignals(False)
        self.revalidate()
        return added

    def remove_selected(self) -> None:
        for item in self.files_tree.selectedItems():
            self.files_tree.takeTopLevelItem(self.files_tree.indexOfTopLevelItem(item))
        self.revalidate()

    # ----------------------------------------------------------------- private

    def _prefill_new(self) -> None:
        self.source_edit.setText(self.app_settings.default_source_dir)
        self.destination_edit.setText(self.app_settings.default_destination_dir)
        self._fill_installs()
        source = self.source_edit.text().strip()
        if source:
            self._current_source = Path(source)
            self.name_edit.setText(Path(source).name)
            if self.app_settings.scan_source_on_select:
                self.scan_source()

    def _prefill_from(self, project: Project) -> None:
        self.dialog.setWindowTitle("Project settings")
        self.project_file_edit.hide()
        self.dialog.findChild(QPushButton, "browseProjectFileButton").hide()
        self.dialog.findChild(QLabel, "projectFileLabel").hide()
        self.name_edit.setText(project.name)
        self.source_edit.setText(str(project.source_dir))
        self.destination_edit.setText(str(project.destination_dir))
        self._current_source = project.source_dir
        self._fill_installs(project.install)
        for source in project.files:
            self.add_file(
                SourceFile(
                    source.path, source.operation, source.output_extension, dict(source.options)
                )
            )

    def _fill_installs(self, select: FFmpegInstall | None = None) -> None:
        registry = InstallRegistry.load(self.registry_path)
        if not registry.installs:
            registry.discover()
        installs = list(registry.installs)
        # A project made with an install that has since been removed keeps it.
        if select is not None and select not in installs:
            installs.append(select)
        select = select or self.selected_install() or registry.default
        self.install_combo.blockSignals(True)
        self.install_combo.clear()
        for install in installs:
            text = install.display_name
            if install == registry.default:
                text += "  (default)"
            if not install.exists():
                text += "  [missing]"
            self.install_combo.addItem(text, install)
            self.install_combo.setItemData(
                self.install_combo.count() - 1, str(install.ffmpeg), Qt.ToolTipRole
            )
        index = installs.index(select) if select in installs else 0
        self.install_combo.setCurrentIndex(index if installs else -1)
        self.install_combo.blockSignals(False)
        self.revalidate()

    def _selected_items(self) -> list[QTreeWidgetItem]:
        # Keep list order, whatever order the rows were selected in.
        items = self.files_tree.selectedItems()
        return sorted(items, key=self.files_tree.indexOfTopLevelItem)

    def _output_path(self, source: SourceFile) -> Path:
        project = Project(
            "",
            Path(self.source_edit.text().strip()),
            Path(self.destination_edit.text().strip()),
            FFmpegInstall(Path()),
        )
        return project.output_path(source)

    def _show_result(self, item: QTreeWidgetItem) -> None:
        """Fill the Operation and Destination columns of a row from its source file."""
        source: SourceFile = item.data(FILE_COLUMN, Qt.UserRole)
        output = self._output_path(source)
        destination = Path(self.destination_edit.text().strip())
        try:
            shown = output.relative_to(destination).as_posix()
        except ValueError:
            shown = str(output)
        item.setText(OPERATION_COLUMN, source.operation.label)
        item.setText(DESTINATION_COLUMN, shown)
        item.setToolTip(DESTINATION_COLUMN, str(output))

    def _refresh_results(self) -> None:
        self.files_tree.blockSignals(True)
        try:
            for i in range(self.files_tree.topLevelItemCount()):
                self._show_result(self.files_tree.topLevelItem(i))
        finally:
            self.files_tree.blockSignals(False)

    def _absolute(self, path: Path) -> Path:
        return path if path.is_absolute() else Path(self.source_edit.text().strip()) / path

    def _default_project_file(self) -> Path:
        name = self.name_edit.text().strip() or "project"
        base = self.destination_edit.text().strip() or self.source_edit.text().strip()
        return Path(base) / f"{name}{PROJECT_SUFFIX}"

    def _fields_changed(self) -> None:
        if not self._project_file_touched and self.editing is None:
            self.project_file_edit.setText(str(self._default_project_file()))
        self._refresh_results()
        self.revalidate()

    def _project_file_edited(self, text: str) -> None:
        self._project_file_touched = bool(text.strip())

    def _source_changed(self) -> None:
        text = self.source_edit.text().strip()
        if not text or Path(text) == self._current_source:
            return
        # Files listed relative to the old source directory no longer apply.
        rows = [self.files_tree.topLevelItem(i) for i in range(self.files_tree.topLevelItemCount())]
        for item in rows:
            if not item.data(FILE_COLUMN, Qt.UserRole).path.is_absolute():
                self.files_tree.takeTopLevelItem(self.files_tree.indexOfTopLevelItem(item))
        if not self.name_edit.text().strip() or (
            self._current_source is not None and self.name_edit.text() == self._current_source.name
        ):
            self.name_edit.setText(Path(text).name)
        self._current_source = Path(text)
        if self.app_settings.scan_source_on_select:
            self.scan_source()
        else:
            self.revalidate()

    def _browse_source(self) -> None:
        if self._browse_dir(self.source_edit, "Source directory"):
            self._source_changed()

    def _browse_dir(self, edit: QLineEdit, title: str) -> bool:
        path = QFileDialog.getExistingDirectory(self.dialog, title, edit.text())
        if path:
            edit.setText(path)
        return bool(path)

    def _browse_project_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self.dialog, "Save project as", str(self.project_file_path()), PROJECT_FILTER
        )
        if path:
            self.project_file_edit.setText(path)
            self._project_file_touched = True

    def _add_files_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self.dialog, "Add source files", self.source_edit.text().strip()
        )
        self._add_paths(paths)

    def _add_paths(self, paths: list[str]) -> None:
        source_dir = Path(self.source_edit.text().strip())
        for p in paths:
            path = Path(p)
            try:
                path = path.resolve().relative_to(source_dir.resolve())
            except (ValueError, OSError):
                pass
            self.add_file(SourceFile(path))
        self.revalidate()

    def _manage_installs(self) -> None:
        from ffmpeg_ui.ui.settings_dialog import INSTALLS_TAB, SettingsDialog

        settings = SettingsDialog(self.dialog, self.registry_path, self.settings_path)
        settings.show_tab(INSTALLS_TAB)
        settings.exec()
        self._fill_installs(self.selected_install())

    def _update_buttons(self) -> None:
        selected = bool(self.files_tree.selectedItems())
        self.remove_button.setEnabled(selected)
        self.options_button.setEnabled(selected)

    def _update_count(self) -> None:
        total = self.files_tree.topLevelItemCount()
        checked = len(
            [
                i
                for i in range(total)
                if self.files_tree.topLevelItem(i).checkState(FILE_COLUMN) == Qt.Checked
            ]
        )
        self.count_label.setText(f"{checked} of {total} files selected" if total else "No files")

    def _confirm_overwrite(self, path: Path) -> bool:
        answer = QMessageBox.question(
            self.dialog,
            "New project",
            f"{path} already exists. Replace it?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return answer == QMessageBox.Yes
