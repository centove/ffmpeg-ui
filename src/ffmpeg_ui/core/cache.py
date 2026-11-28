"""On-disk cache of ffmpeg help output, one directory per ffmpeg build.

Raw command output is cached rather than parsed objects, so improving the
parsers never needs a cache migration. The directory name is the install's
fingerprint (resolved path, size, mtime), so upgrading or rebuilding ffmpeg
in place starts a fresh cache automatically.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from pathlib import Path

from platformdirs import user_cache_dir

from ffmpeg_ui.core.binaries import APP_NAME, FFmpegInstall
from ffmpeg_ui.core.capabilities import Capabilities


def default_cache_root() -> Path:
    return Path(user_cache_dir(APP_NAME)) / "capabilities"


class OutputCache:
    """Runs ``ffmpeg -hide_banner <args>`` for one install, remembering the output."""

    def __init__(self, install: FFmpegInstall, root: Path | None = None):
        self.install = install
        self.dir = (Path(root) if root else default_cache_root()) / install.fingerprint()
        self._memory: dict[str, str] = {}
        self._lock = threading.Lock()

    def _file(self, key: str) -> Path:
        return self.dir / (hashlib.sha1(key.encode()).hexdigest() + ".txt")

    def run(self, args: list[str]) -> str:
        key = "\0".join(args)
        with self._lock:
            if key in self._memory:
                return self._memory[key]
        path = self._file(key)
        if path.is_file():
            out = path.read_text(encoding="utf-8")
        else:
            out = self.install.run_ffmpeg(args)
            self._write(path, out)
        with self._lock:
            self._memory[key] = out
        return out

    def _write(self, path: Path, text: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        meta = self.dir / "install.json"
        if not meta.exists():
            meta.write_text(json.dumps(self.install.to_dict(), indent=2), encoding="utf-8")
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def clear(self) -> None:
        with self._lock:
            self._memory.clear()
        shutil.rmtree(self.dir, ignore_errors=True)


def capabilities_for(install: FFmpegInstall, cache_root: Path | None = None) -> Capabilities:
    """Capabilities of an install, backed by the on-disk output cache."""
    return Capabilities(OutputCache(install, cache_root).run)
