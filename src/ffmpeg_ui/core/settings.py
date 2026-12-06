"""Application wide preferences, saved as JSON in the user's config directory.

The list of ffmpeg installs lives in its own file (see ``binaries.InstallRegistry``);
this file holds everything else the Settings window edits.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from platformdirs import user_config_dir

from ffmpeg_ui.core.binaries import APP_NAME

MAX_RECENT_PROJECTS = 10


def videos_dir() -> str:
    """The user's Videos folder, or "" if it does not exist.

    On Linux Qt reads XDG_VIDEOS_DIR from user-dirs.dirs (xdg-user-dirs),
    falling back to ~/Videos; other systems use their own Movies/Videos folder.
    """
    from PySide6.QtCore import QStandardPaths

    path = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
    return path if path and Path(path).is_dir() else ""


def default_settings_path() -> Path:
    return Path(user_config_dir(APP_NAME)) / "settings.json"


@dataclass
class AppSettings:
    # Folders suggested when a new project is created. Empty means no suggestion.
    default_source_dir: str = ""
    default_destination_dir: str = ""
    # Fill a new project's file list from its source folder as soon as one is chosen.
    scan_source_on_select: bool = False
    # Project files opened or created most recently, newest first.
    recent_projects: list[str] = field(default_factory=list)
    # Folders last chosen in the app's dialogs, by purpose: "source",
    # "destination", "project" (where project files are saved and opened)
    # and "add_files". Dialogs start there next time.
    last_dirs: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None) -> AppSettings:
        path = Path(path) if path else default_settings_path()
        if not path.is_file():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def add_recent_project(self, path: Path | str) -> None:
        """Move ``path`` to the top of the recent projects list."""
        path = str(Path(path))
        self.recent_projects = [path] + [p for p in self.recent_projects if p != path]
        del self.recent_projects[MAX_RECENT_PROJECTS:]

    def remove_recent_project(self, path: Path | str) -> None:
        self.recent_projects = [p for p in self.recent_projects if p != str(Path(path))]

    def last_dir(self, purpose: str, fallback: str = "") -> str:
        """The folder last chosen for ``purpose``, or ``fallback`` if none was."""
        return self.last_dirs.get(purpose) or fallback

    def remember_dir(self, purpose: str, path: Path | str) -> None:
        self.last_dirs[purpose] = str(path)

    def save(self, path: Path | None = None) -> None:
        path = Path(path) if path else default_settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, path)
