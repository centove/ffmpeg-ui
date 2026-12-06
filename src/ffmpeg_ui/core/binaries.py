"""Discovery and management of ffmpeg/ffprobe installations.

A user can register several installs (the one on PATH, static builds, custom
builds) and each project picks the one it is built for. The list of installs
is stored as JSON in the user's config directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from platformdirs import user_config_dir

from ffmpeg_ui.core.capabilities import VersionInfo, parse_version

APP_NAME = "ffmpeg-ui"
EXE_SUFFIX = ".exe" if sys.platform == "win32" else ""
DEFAULT_TIMEOUT = 30  # seconds, for short informational commands


class FFmpegError(RuntimeError):
    """An ffmpeg/ffprobe command could not be run or failed."""


@dataclass(frozen=True)
class FFmpegInstall:
    """A pair of ffmpeg/ffprobe binaries that are used together."""

    ffmpeg: Path
    ffprobe: Path | None = None
    label: str = field(default="", compare=False)

    @property
    def display_name(self) -> str:
        return self.label or str(self.ffmpeg)

    def exists(self) -> bool:
        return self.ffmpeg.is_file() and (self.ffprobe is None or self.ffprobe.is_file())

    def run_ffmpeg(self, args: list[str], timeout: float = DEFAULT_TIMEOUT) -> str:
        """Run ``ffmpeg -hide_banner <args>`` and return stdout and stderr combined.

        ffmpeg prints help to stdout and some messages (like unknown component
        errors) to stderr, so both are returned.
        """
        return _run([str(self.ffmpeg), "-hide_banner", *args], timeout)

    def run_ffprobe(self, args: list[str], timeout: float = DEFAULT_TIMEOUT) -> str:
        if self.ffprobe is None:
            raise FFmpegError("No ffprobe binary is configured for this install.")
        return _run([str(self.ffprobe), "-hide_banner", *args], timeout, merge_stderr=False)

    def version_info(self) -> VersionInfo:
        return parse_version(self.run_ffmpeg(["-version"]))

    def fingerprint(self) -> str:
        """A key that changes whenever the ffmpeg binary changes.

        Built from the resolved path, file size and modification time, so a
        rebuilt or upgraded binary at the same path gets a fresh cache.
        """
        path = self.ffmpeg.resolve()
        stat = path.stat()
        raw = f"{path}|{stat.st_size}|{stat.st_mtime_ns}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def to_dict(self) -> dict:
        return {
            "ffmpeg": str(self.ffmpeg),
            "ffprobe": str(self.ffprobe) if self.ffprobe else None,
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, data: dict) -> FFmpegInstall:
        return cls(
            Path(data["ffmpeg"]),
            Path(data["ffprobe"]) if data.get("ffprobe") else None,
            data.get("label", ""),
        )

    @classmethod
    def from_ffmpeg_path(cls, ffmpeg: Path | str, label: str = "") -> FFmpegInstall:
        """Build an install from an ffmpeg path, looking for ffprobe next to it."""
        ffmpeg = Path(ffmpeg)
        probe = ffmpeg.with_name("ffprobe" + EXE_SUFFIX)
        return cls(ffmpeg, probe if probe.is_file() else None, label)


def _run(cmd: list[str], timeout: float, merge_stderr: bool = True) -> str:
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE,
            timeout=timeout,
            check=False,
            **_no_window(),
        )
    except FileNotFoundError as exc:
        raise FFmpegError(f"Not found: {cmd[0]}") from exc
    except PermissionError as exc:
        raise FFmpegError(f"Not executable: {cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(f"Timed out after {timeout}s: {' '.join(cmd)}") from exc
    out = proc.stdout.decode("utf-8", errors="replace")
    if proc.returncode != 0 and not merge_stderr:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise FFmpegError(err or f"{cmd[0]} exited with code {proc.returncode}")
    return out


def _no_window() -> dict:
    """Stop Windows from flashing a console window for each subprocess."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}  # type: ignore[attr-defined]
    return {}


def find_on_path() -> FFmpegInstall | None:
    """Return the ffmpeg/ffprobe found on PATH, or None if ffmpeg is missing."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return None
    ffprobe = shutil.which("ffprobe")
    return FFmpegInstall(Path(ffmpeg), Path(ffprobe) if ffprobe else None, "System (PATH)")


def default_registry_path() -> Path:
    return Path(user_config_dir(APP_NAME)) / "installs.json"


class InstallRegistry:
    """The user's list of known ffmpeg installs, persisted as JSON."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else default_registry_path()
        self.installs: list[FFmpegInstall] = []
        self.default: FFmpegInstall | None = None

    @classmethod
    def load(cls, path: Path | None = None) -> InstallRegistry:
        reg = cls(path)
        if reg.path.is_file():
            data = json.loads(reg.path.read_text(encoding="utf-8"))
            reg.installs = [FFmpegInstall.from_dict(d) for d in data.get("installs", [])]
            default = data.get("default")
            reg.default = next((i for i in reg.installs if str(i.ffmpeg) == default), None)
        return reg

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "installs": [i.to_dict() for i in self.installs],
            "default": str(self.default.ffmpeg) if self.default else None,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def find(self, ffmpeg: Path | str) -> FFmpegInstall | None:
        return next((i for i in self.installs if i.ffmpeg == Path(ffmpeg)), None)

    def add(self, install: FFmpegInstall, make_default: bool = False) -> FFmpegInstall:
        """Add an install, replacing any entry with the same ffmpeg path."""
        existing = self.find(install.ffmpeg)
        if existing is not None:
            self.installs[self.installs.index(existing)] = install
        else:
            self.installs.append(install)
        if make_default or self.default is None or self.default == install:
            self.default = install
        return install

    def remove(self, install: FFmpegInstall) -> None:
        self.installs = [i for i in self.installs if i != install]
        if self.default == install:
            self.default = self.installs[0] if self.installs else None

    def discover(self) -> list[FFmpegInstall]:
        """Add the install found on PATH if it is not registered yet. Returns new installs."""
        added = []
        found = find_on_path()
        if found is not None and self.find(found.ffmpeg) is None:
            added.append(self.add(found))
        return added
