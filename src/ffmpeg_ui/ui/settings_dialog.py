"""The Settings window: general preferences and the list of ffmpeg installs."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QWidget,
)

from ffmpeg_ui.core.binaries import FFmpegError, FFmpegInstall, InstallRegistry
from ffmpeg_ui.core.settings import AppSettings, videos_dir
from ffmpeg_ui.ui import choose_directory, exec_and_delete, load_ui

GENERAL_TAB = "generalTab"
INSTALLS_TAB = "installsTab"


class SettingsDialog:
    """Loads settings_dialog.ui and keeps it in step with the settings files.

    Changes are made to in-memory copies and written only when OK is pressed,
    so Cancel discards them.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        registry_path: Path | None = None,
        settings_path: Path | None = None,
    ):
        self.registry_path = registry_path
        self.settings_path = settings_path
        self.registry = InstallRegistry.load(registry_path)
        self.settings = AppSettings.load(settings_path)

        self.dialog: QDialog = load_ui("settings_dialog", parent)
        find = self.dialog.findChild
        self.tabs: QTabWidget = find(QTabWidget, "settingsTabs")
        self.source_edit: QLineEdit = find(QLineEdit, "defaultSourceEdit")
        self.destination_edit: QLineEdit = find(QLineEdit, "defaultDestinationEdit")
        self.scan_check: QCheckBox = find(QCheckBox, "scanSourceCheck")
        self.installs_list: QListWidget = find(QListWidget, "installsList")
        self.details_label: QLabel = find(QLabel, "installDetailsLabel")
        self.remove_button: QPushButton = find(QPushButton, "removeInstallButton")
        self.default_button: QPushButton = find(QPushButton, "defaultInstallButton")

        find(QPushButton, "browseDefaultSourceButton").clicked.connect(
            lambda: self._browse_dir(self.source_edit, "Default source folder")
        )
        find(QPushButton, "browseDefaultDestinationButton").clicked.connect(
            lambda: self._browse_dir(self.destination_edit, "Default output folder")
        )
        find(QPushButton, "addInstallButton").clicked.connect(self._add_install)
        find(QPushButton, "detectInstallButton").clicked.connect(self._detect_installs)
        self.remove_button.clicked.connect(self._remove_install)
        self.default_button.clicked.connect(self._make_default)
        self.installs_list.currentRowChanged.connect(self._show_details)

        buttons = find(QDialogButtonBox, "buttonBox")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.dialog.reject)

        self.source_edit.setText(self.settings.default_source_dir)
        if videos_dir():
            self.source_edit.setPlaceholderText(f"Your Videos folder ({videos_dir()})")
        self.destination_edit.setText(self.settings.default_destination_dir)
        self.scan_check.setChecked(self.settings.scan_source_on_select)
        if not self.registry.installs:
            self.registry.discover()
        self._refresh_installs()

    # Public API

    def show_tab(self, name: str) -> None:
        tab = self.dialog.findChild(QWidget, name)
        if tab is not None:
            self.tabs.setCurrentWidget(tab)

    def exec(self) -> int:
        """Show the dialog modally. It is deleted afterwards; read results from this object."""
        return exec_and_delete(self.dialog)

    def accept(self) -> None:
        self.settings.default_source_dir = self.source_edit.text().strip()
        self.settings.default_destination_dir = self.destination_edit.text().strip()
        self.settings.scan_source_on_select = self.scan_check.isChecked()
        try:
            self.settings.save(self.settings_path)
            self.registry.save()
        except OSError as exc:
            QMessageBox.warning(self.dialog, "Settings", f"Could not save settings:\n{exc}")
            return
        self.dialog.accept()

    # Installs tab

    def _selected_install(self) -> FFmpegInstall | None:
        item = self.installs_list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _refresh_installs(self, select: FFmpegInstall | None = None) -> None:
        select = select or self._selected_install() or self.registry.default
        self.installs_list.clear()
        for install in self.registry.installs:
            text = install.display_name
            if install == self.registry.default:
                text += "  (default)"
            if not install.exists():
                text += "  [missing]"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, install)
            item.setToolTip(str(install.ffmpeg))
            self.installs_list.addItem(item)
            if install == select:
                self.installs_list.setCurrentItem(item)
        if self.installs_list.currentRow() < 0 and self.installs_list.count():
            self.installs_list.setCurrentRow(0)
        self._show_details()

    def _show_details(self, *_args) -> None:
        install = self._selected_install()
        self.remove_button.setEnabled(install is not None)
        self.default_button.setEnabled(install is not None and install != self.registry.default)
        if install is None:
            self.details_label.setText(
                "No ffmpeg installs registered. Use Add… to choose an ffmpeg binary, "
                "or Detect on PATH."
            )
            return
        lines = [f"ffmpeg: {install.ffmpeg}", f"ffprobe: {install.ffprobe or 'not found'}"]
        if install.exists():
            try:
                lines.append(f"Version: {install.version_info().version}")
            except FFmpegError as exc:
                lines.append(f"Could not run ffmpeg: {exc}")
        else:
            lines.append("These files no longer exist.")
        self.details_label.setText("\n".join(lines))

    def _add_install(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self.dialog, "Choose an ffmpeg binary")
        if not path:
            return
        install = FFmpegInstall.from_ffmpeg_path(path)
        try:
            install.version_info()
        except FFmpegError as exc:
            QMessageBox.warning(
                self.dialog, "Add ffmpeg", f"This does not look like ffmpeg:\n{exc}"
            )
            return
        self._refresh_installs(self.registry.add(install))

    def _detect_installs(self) -> None:
        added = self.registry.discover()
        if not added:
            QMessageBox.information(
                self.dialog, "Detect on PATH", "No new ffmpeg install was found on PATH."
            )
        self._refresh_installs(added[0] if added else None)

    def _remove_install(self) -> None:
        install = self._selected_install()
        if install is not None:
            self.registry.remove(install)
            self._refresh_installs(self.registry.default)

    def _make_default(self) -> None:
        install = self._selected_install()
        if install is not None:
            self.registry.default = install
            self._refresh_installs(install)

    # General tab

    def _browse_dir(self, edit: QLineEdit, title: str) -> None:
        path = choose_directory(self.dialog, title, edit.text())
        if path:
            edit.setText(path)
