"""Projects: the unit of work in ffmpeg-ui.

A project ties together a source directory (media to process), a destination
directory (where outputs go) and the ffmpeg/ffprobe install the project is
built for, so its options always match that build. Projects are saved as
JSON files with the ``.ffproj`` extension.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ffmpeg_ui.core.binaries import FFmpegInstall

PROJECT_SUFFIX = ".ffproj"
FORMAT_VERSION = 1


@dataclass
class Project:
    name: str
    source_dir: Path
    destination_dir: Path
    install: FFmpegInstall
    # Reserved for later steps: selected preset, per-file settings, queue state.
    settings: dict = field(default_factory=dict)

    def validate(self) -> list[str]:
        """Return a list of human readable problems, empty if the project is usable."""
        problems = []
        if not self.name.strip():
            problems.append("Project name is empty.")
        if not self.source_dir.is_dir():
            problems.append(f"Source directory does not exist: {self.source_dir}")
        if self.destination_dir.resolve() == self.source_dir.resolve():
            problems.append("Destination directory must differ from the source directory.")
        if not self.install.ffmpeg.is_file():
            problems.append(f"ffmpeg not found: {self.install.ffmpeg}")
        if self.install.ffprobe is not None and not self.install.ffprobe.is_file():
            problems.append(f"ffprobe not found: {self.install.ffprobe}")
        return problems

    def to_dict(self) -> dict:
        return {
            "format_version": FORMAT_VERSION,
            "name": self.name,
            "source_dir": str(self.source_dir),
            "destination_dir": str(self.destination_dir),
            "install": {
                "ffmpeg": str(self.install.ffmpeg),
                "ffprobe": str(self.install.ffprobe) if self.install.ffprobe else None,
            },
            "settings": self.settings,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Project:
        version = data.get("format_version", 1)
        if version > FORMAT_VERSION:
            raise ValueError(f"Project file format {version} is newer than this app supports.")
        install = data["install"]
        return cls(
            name=data["name"],
            source_dir=Path(data["source_dir"]),
            destination_dir=Path(data["destination_dir"]),
            install=FFmpegInstall(
                Path(install["ffmpeg"]),
                Path(install["ffprobe"]) if install.get("ffprobe") else None,
            ),
            settings=data.get("settings", {}),
        )

    def save(self, path: Path) -> Path:
        path = Path(path)
        if path.suffix != PROJECT_SUFFIX:
            path = path.with_suffix(PROJECT_SUFFIX)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path) -> Project:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
