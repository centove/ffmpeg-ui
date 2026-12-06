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

    def save(self, path: Path | None = None) -> None:
        path = Path(path) if path else default_settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, path)
