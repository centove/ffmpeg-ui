"""Discovery and management of ffmpeg/ffprobe installations.

Planned (step 1): find installs on PATH, allow user-chosen paths, read
``ffmpeg -version`` (version string and build configuration) and let the
user switch the active install from settings.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FFmpegInstall:
    """A pair of ffmpeg/ffprobe binaries that are used together."""

    ffmpeg: Path
    ffprobe: Path | None = None


def find_on_path() -> FFmpegInstall | None:
    """Return the ffmpeg/ffprobe found on PATH, or None if ffmpeg is missing."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return None
    ffprobe = shutil.which("ffprobe")
    return FFmpegInstall(Path(ffmpeg), Path(ffprobe) if ffprobe else None)
