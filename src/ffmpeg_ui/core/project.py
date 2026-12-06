"""Projects: the unit of work in ffmpeg-ui.

A project ties together a source directory (media to process), a destination
directory (where outputs go), the ffmpeg/ffprobe install the project is built
for, so its options always match that build, and the list of source files to
process, each with the operation to run on it. Projects are saved as JSON
files with the ``.ffproj`` extension.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from ffmpeg_ui.core.binaries import FFmpegInstall

PROJECT_SUFFIX = ".ffproj"
FORMAT_VERSION = 2

# Extensions offered when scanning a source directory. Files can still be
# added by hand whatever their extension.
MEDIA_EXTENSIONS = frozenset(
    {
        # video
        ".3gp", ".asf", ".avi", ".divx", ".flv", ".m2ts", ".m4v", ".mkv", ".mov",
        ".mp4", ".mpeg", ".mpg", ".mts", ".mxf", ".ogv", ".ts", ".vob", ".webm",
        ".wmv",
        # audio
        ".aac", ".ac3", ".aif", ".aiff", ".alac", ".ape", ".dts", ".eac3", ".flac",
        ".m4a", ".mka", ".mp2", ".mp3", ".oga", ".ogg", ".opus", ".wav", ".wma",
    }
)  # fmt: skip


# Offered in the output options dialog; any other extension can be typed in.
OUTPUT_EXTENSIONS = (
    ".mp4", ".mkv", ".mov", ".webm", ".avi", ".ts", ".m4v",
    ".mp3", ".m4a", ".aac", ".flac", ".opus", ".ogg", ".wav",
)  # fmt: skip


def normalize_extension(text: str) -> str:
    """``"MP4"``, ``".mp4"`` and ``" mp4 "`` all become ``".mp4"``. Empty stays empty."""
    text = text.strip().lower().lstrip(".")
    return f".{text}" if text else ""


class Operation(str, Enum):
    """What to do with a source file. More operations (trim, extract audio, ...) come later."""

    TRANSCODE = "transcode"

    @property
    def label(self) -> str:
        return OPERATION_LABELS[self]


OPERATION_LABELS = {Operation.TRANSCODE: "Transcode whole file"}


@dataclass
class SourceFile:
    """One file of the project and the operation to run on it.

    ``path`` is relative to the project's source directory when the file is
    inside it, so a project keeps working when its folders are moved together.
    """

    path: Path
    operation: Operation = Operation.TRANSCODE
    # Extension of the result, e.g. ".mkv". Empty keeps the source file's extension.
    output_extension: str = ""
    # Per file settings for the operation. Filled in by later steps.
    options: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.output_extension = normalize_extension(self.output_extension)

    def to_dict(self) -> dict:
        return {
            "path": self.path.as_posix(),
            "operation": self.operation.value,
            "output_extension": self.output_extension,
            "options": self.options,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SourceFile:
        return cls(
            Path(data["path"]),
            Operation(data.get("operation", Operation.TRANSCODE.value)),
            data.get("output_extension", ""),
            data.get("options", {}),
        )


def scan_media_files(directory: Path, recursive: bool = True) -> list[Path]:
    """Media files in ``directory`` (by extension), relative to it and sorted."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    pattern = "**/*" if recursive else "*"
    found = [
        p.relative_to(directory)
        for p in directory.glob(pattern)
        if p.suffix.lower() in MEDIA_EXTENSIONS and p.is_file() and not _hidden(p, directory)
    ]
    return sorted(found, key=lambda p: [part.lower() for part in p.parts])


def _hidden(path: Path, root: Path) -> bool:
    return any(part.startswith(".") for part in path.relative_to(root).parts)


@dataclass
class Project:
    name: str
    source_dir: Path
    destination_dir: Path
    install: FFmpegInstall
    files: list[SourceFile] = field(default_factory=list)
    # Reserved for later steps: selected preset, queue state.
    settings: dict = field(default_factory=dict)

    # ------------------------------------------------------------- files

    def absolute_path(self, source: SourceFile) -> Path:
        return source.path if source.path.is_absolute() else self.source_dir / source.path

    def output_path(self, source: SourceFile) -> Path:
        """Where the result for ``source`` goes.

        The same relative path under the destination, with the file's output
        extension if one is set.
        """
        rel = source.path if not source.path.is_absolute() else Path(source.path.name)
        if source.output_extension:
            rel = rel.with_name(rel.stem + source.output_extension)
        return self.destination_dir / rel

    def relative_to_source(self, path: Path | str) -> Path:
        """``path`` relative to the source directory, or unchanged if it is outside it."""
        path = Path(path)
        try:
            return path.resolve().relative_to(self.source_dir.resolve())
        except ValueError:
            return path

    def add_file(self, path: Path | str, operation: Operation = Operation.TRANSCODE) -> SourceFile:
        """Add a file (absolute, or relative to the source directory). Duplicates are skipped."""
        path = Path(path)
        rel = self.relative_to_source(path) if path.is_absolute() else path
        for existing in self.files:
            if existing.path == rel:
                return existing
        source = SourceFile(rel, operation)
        self.files.append(source)
        return source

    # ---------------------------------------------------------- checking

    def validate(self) -> list[str]:
        """Return a list of human readable problems, empty if the project is usable."""
        problems = []
        if not self.name.strip():
            problems.append("Project name is empty.")
        if not self.source_dir.is_dir():
            problems.append(f"Source directory does not exist: {self.source_dir}")
        if not str(self.destination_dir).strip() or self.destination_dir == Path():
            problems.append("Destination directory is empty.")
        elif self.destination_dir.resolve() == self.source_dir.resolve():
            problems.append("Destination directory must differ from the source directory.")
        if not self.install.ffmpeg.is_file():
            problems.append(f"ffmpeg not found: {self.install.ffmpeg}")
        if self.install.ffprobe is not None and not self.install.ffprobe.is_file():
            problems.append(f"ffprobe not found: {self.install.ffprobe}")
        return problems

    def missing_files(self) -> list[SourceFile]:
        return [f for f in self.files if not self.absolute_path(f).is_file()]

    # ------------------------------------------------------- saving

    def to_dict(self) -> dict:
        return {
            "format_version": FORMAT_VERSION,
            "name": self.name,
            "source_dir": str(self.source_dir),
            "destination_dir": str(self.destination_dir),
            "install": self.install.to_dict(),
            "files": [f.to_dict() for f in self.files],
            "settings": self.settings,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Project:
        version = data.get("format_version", 1)
        if version > FORMAT_VERSION:
            raise ValueError(f"Project file format {version} is newer than this app supports.")
        return cls(
            name=data["name"],
            source_dir=Path(data["source_dir"]),
            destination_dir=Path(data["destination_dir"]),
            install=FFmpegInstall.from_dict(data["install"]),
            files=[SourceFile.from_dict(f) for f in data.get("files", [])],
            settings=data.get("settings", {}),
        )

    def save(self, path: Path) -> Path:
        path = Path(path)
        if path.suffix != PROJECT_SUFFIX:
            path = path.with_name(path.name + PROJECT_SUFFIX)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return path

    @classmethod
    def load(cls, path: Path) -> Project:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            return cls.from_dict(data)
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Not a valid project file: {path}") from exc
