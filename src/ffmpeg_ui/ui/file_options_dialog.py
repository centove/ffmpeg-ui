"""The File options dialog.

Shows what is in a source file (format, streams, metadata, read with the
project's ffprobe) and sets the operation and output format (extension) for
one or more files.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from ffmpeg_ui.core.binaries import FFmpegInstall
from ffmpeg_ui.core.jobs import run_in_background
from ffmpeg_ui.core.probe import (
    MediaInfo,
    StreamInfo,
    format_bit_rate,
    format_duration,
    format_size,
    probe,
)
from ffmpeg_ui.core.project import (
    OUTPUT_EXTENSIONS,
    Operation,
    SourceFile,
    normalize_extension,
)
from ffmpeg_ui.ui import exec_and_delete, load_ui

SAME_AS_SOURCE = "Same as source"


class FileOptionsDialog:
    """Shows a source file's details and edits its operation and output extension.

    ``output_path`` maps a source file to where its result goes, so the
    dialog can show the destination as the options change. With several
    files the chosen options are applied to all of them on OK, and the
    details shown are those of the first file.

    When ``install`` (with an ffprobe) and ``absolute_path`` are given, the
    file is analyzed in the background as the dialog opens.
    """

    def __init__(
        self,
        sources: list[SourceFile],
        output_path: Callable[[SourceFile], Path],
        parent: QWidget | None = None,
        install: FFmpegInstall | None = None,
        absolute_path: Callable[[SourceFile], Path] | None = None,
    ):
        if not sources:
            raise ValueError("No source files to edit.")
        self.sources = sources
        self.output_path = output_path
        self.accepted = False
        self.info: MediaInfo | None = None
        self.error: str = ""
        self._note = ""

        self.dialog: QDialog = load_ui("file_options_dialog", parent)
        find = self.dialog.findChild
        self.operation_combo: QComboBox = find(QComboBox, "operationCombo")
        self.extension_combo: QComboBox = find(QComboBox, "extensionCombo")
        self.destination_label: QLabel = find(QLabel, "destinationValue")
        self.summary_label: QLabel = find(QLabel, "detailsSummary")
        self.details_tree: QTreeWidget = find(QTreeWidget, "detailsTree")
        self.details_tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)

        first = sources[0]
        if len(sources) == 1:
            find(QLabel, "filesValue").setText(first.path.as_posix())
        else:
            find(QLabel, "filesValue").setText(f"{len(sources)} files")
            self.dialog.setWindowTitle(f"File options for {len(sources)} files")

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
        self._start_analysis(install, absolute_path)

    def exec(self) -> int:
        """Show the dialog modally. It is deleted afterwards; read results from this object."""
        return exec_and_delete(self.dialog)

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

    # ----------------------------------------------------------- file details

    def _start_analysis(
        self,
        install: FFmpegInstall | None,
        absolute_path: Callable[[SourceFile], Path] | None,
    ) -> None:
        first = self.sources[0]
        path = absolute_path(first) if absolute_path else first.path
        note = ""
        if len(self.sources) > 1:
            note = f"Details of {first.path.as_posix()} (first of {len(self.sources)} files).\n"
        if install is None or install.ffprobe is None:
            self._show_message(
                note + "No ffprobe is set for this project, so the file can't be analyzed."
            )
            return
        if not path.is_file():
            self._show_message(note + f"File not found: {path}")
            return
        self._note = note
        self._show_message(note + "Analyzing…")
        run_in_background(probe, install, path, on_result=self.show_info, on_error=self._failed)

    def _show_message(self, text: str) -> None:
        self.summary_label.setText(text)

    def _failed(self, exc: Exception) -> None:
        self.error = str(exc)
        try:
            self._show_message(self._note + f"Could not analyze the file: {exc}")
        except RuntimeError:  # the dialog was closed and deleted
            pass

    def show_info(self, info: MediaInfo) -> None:
        """Fill the details section from a probe result."""
        self.info = info
        try:
            self._fill_details(info)
        except RuntimeError:  # the dialog was closed and deleted
            pass

    def _fill_details(self, info: MediaInfo) -> None:
        counts = {}
        for stream in info.streams:
            counts[stream.codec_type] = counts.get(stream.codec_type, 0) + 1
        kinds = ", ".join(f"{n} {kind}" for kind, n in counts.items())
        summary = [
            info.format_long_name or info.format_name,
            format_duration(info.duration),
            format_size(info.size),
            format_bit_rate(info.bit_rate),
        ]
        streams = f"{len(info.streams)} stream{'s' if len(info.streams) != 1 else ''}"
        if kinds:
            streams += f" ({kinds})"
        self._show_message(self._note + " · ".join(p for p in summary if p) + "\n" + streams)

        tree = self.details_tree
        tree.clear()
        fmt = _node(tree, "Format", info.format_long_name or info.format_name)
        for label, value in (
            ("Container", info.format_name),
            ("Duration", format_duration(info.duration)),
            ("Size", format_size(info.size)),
            ("Bit rate", format_bit_rate(info.bit_rate)),
        ):
            _row(fmt, label, value)

        streams_node = _node(tree, f"Streams ({len(info.streams)})", kinds)
        for stream in info.streams:
            value = stream.summary + (f' "{stream.title}"' if stream.title else "")
            node = _node(streams_node, _stream_title(stream), value)
            _stream_rows(node, stream)
            node.setExpanded(True)

        meta = _node(tree, "Metadata", "" if info.tags else "none")
        for key, value in info.tags.items():
            _row(meta, key, value)

        if info.chapters:
            chapters = _node(tree, f"Chapters ({len(info.chapters)})", "")
            for i, ch in enumerate(info.chapters, 1):
                span = f"{format_duration(ch.start)} - {format_duration(ch.end)}"
                _row(chapters, ch.title or f"Chapter {i}", span)

        fmt.setExpanded(True)
        streams_node.setExpanded(True)
        meta.setExpanded(True)


def _stream_title(stream: StreamInfo) -> str:
    title = f"#{stream.index} {stream.codec_type.capitalize()}"
    if stream.default:
        title += " (default)"
    return title


def _stream_rows(node: QTreeWidgetItem, s: StreamInfo) -> None:
    codec = s.codec_name + (f" ({s.codec_long_name})" if s.codec_long_name else "")
    rows = [
        ("Codec", codec),
        ("Profile", s.profile),
        ("Resolution", f"{s.width}x{s.height}" if s.width and s.height else ""),
        ("Frame rate", f"{s.frame_rate:.3f} fps".replace(".000", "") if s.frame_rate else ""),
        ("Pixel format", s.pix_fmt),
        ("Sample rate", f"{s.sample_rate} Hz" if s.sample_rate else ""),
        ("Channels", _channels(s)),
        ("Bit rate", format_bit_rate(s.bit_rate)),
        ("Duration", format_duration(s.duration)),
        ("Language", s.language),
        ("Title", s.title),
    ]
    for label, value in rows:
        _row(node, label, value)
    for key, value in (s.raw.get("tags") or {}).items():
        if key.lower() not in ("language", "title"):
            _row(node, key, value)


def _channels(s: StreamInfo) -> str:
    if s.channels and s.channel_layout:
        return f"{s.channels} ({s.channel_layout})"
    return str(s.channels or s.channel_layout or "")


def _node(parent, label: str, value: str) -> QTreeWidgetItem:
    item = QTreeWidgetItem([label, value])
    if isinstance(parent, QTreeWidget):
        parent.addTopLevelItem(item)
    else:
        parent.addChild(item)
    return item


def _row(parent: QTreeWidgetItem, label: str, value) -> None:
    if value not in ("", None):
        item = QTreeWidgetItem([label, str(value)])
        item.setToolTip(1, str(value))
        parent.addChild(item)
