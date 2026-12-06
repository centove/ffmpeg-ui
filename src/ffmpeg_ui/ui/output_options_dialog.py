"""Per file output options: the operation and the output format (extension)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QLabel, QWidget

from ffmpeg_ui.core.project import (
    OUTPUT_EXTENSIONS,
    Operation,
    SourceFile,
    normalize_extension,
)
from ffmpeg_ui.ui import load_ui

SAME_AS_SOURCE = "Same as source"


class OutputOptionsDialog:
    """Edits the operation and output extension of one or more source files.

    ``output_path`` maps a source file to where its result goes, so the
    dialog can show the destination as the options change. With several
    files the chosen options are applied to all of them on OK.
    """

    def __init__(
        self,
        sources: list[SourceFile],
        output_path: Callable[[SourceFile], Path],
        parent: QWidget | None = None,
    ):
        if not sources:
            raise ValueError("No source files to edit.")
        self.sources = sources
        self.output_path = output_path
        self.accepted = False

        self.dialog: QDialog = load_ui("output_options_dialog", parent)
        find = self.dialog.findChild
        self.operation_combo: QComboBox = find(QComboBox, "operationCombo")
        self.extension_combo: QComboBox = find(QComboBox, "extensionCombo")
        self.destination_label: QLabel = find(QLabel, "destinationValue")

        first = sources[0]
        if len(sources) == 1:
            find(QLabel, "filesValue").setText(first.path.as_posix())
        else:
            find(QLabel, "filesValue").setText(f"{len(sources)} files")
            self.dialog.setWindowTitle(f"Output options for {len(sources)} files")

        for op in Operation:
            self.operation_combo.addItem(op.label, op.value)
        self.operation_combo.setCurrentIndex(self.operation_combo.findData(first.operation.value))

        self.extension_combo.addItem(SAME_AS_SOURCE, "")
        for ext in OUTPUT_EXTENSIONS:
            self.extension_combo.addItem(ext, ext)
        self.set_extension(first.output_extension)

        self.operation_combo.currentIndexChanged.connect(lambda *_: self._update_destination())
        self.extension_combo.currentTextChanged.connect(lambda *_: self._update_destination())
        buttons = find(QDialogButtonBox, "buttonBox")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.dialog.reject)
        self._update_destination()

    def exec(self) -> int:
        return self.dialog.exec()

    def operation(self) -> Operation:
        return Operation(self.operation_combo.currentData())

    def extension(self) -> str:
        text = self.extension_combo.currentText()
        return "" if text.strip() == SAME_AS_SOURCE else normalize_extension(text)

    def set_extension(self, ext: str) -> None:
        index = self.extension_combo.findData(normalize_extension(ext))
        if index >= 0:
            self.extension_combo.setCurrentIndex(index)
        else:
            self.extension_combo.setEditText(normalize_extension(ext))

    def accept(self) -> None:
        for source in self.sources:
            source.operation = self.operation()
            source.output_extension = self.extension()
        self.accepted = True
        self.dialog.accept()

    def _update_destination(self) -> None:
        first = self.sources[0]
        preview = SourceFile(first.path, self.operation(), self.extension())
        text = str(self.output_path(preview))
        if len(self.sources) > 1:
            text += f"\nand {len(self.sources) - 1} more"
        self.destination_label.setText(text)
