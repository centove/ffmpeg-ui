import os
import stat
import sys

import pytest

from ffmpeg_ui.core.binaries import FFmpegError, FFmpegInstall, InstallRegistry, find_on_path
from tests.conftest import requires_ffmpeg


def _fake_binary(path):
    path.write_text("#!/bin/sh\necho fake\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_registry_round_trip(tmp_path):
    a = FFmpegInstall(tmp_path / "a" / "ffmpeg", tmp_path / "a" / "ffprobe", "Build A")
    b = FFmpegInstall(tmp_path / "b" / "ffmpeg", None, "Build B")
    reg = InstallRegistry(tmp_path / "installs.json")
    reg.add(a)
    reg.add(b, make_default=True)
    reg.save()

    loaded = InstallRegistry.load(tmp_path / "installs.json")
    assert loaded.installs == [a, b]
    assert loaded.default == b
    assert loaded.installs[0].label == "Build A"


def test_registry_add_replaces_same_path_and_remove_moves_default(tmp_path):
    reg = InstallRegistry(tmp_path / "installs.json")
    a = reg.add(FFmpegInstall(tmp_path / "ffmpeg", label="old"))
    reg.add(FFmpegInstall(tmp_path / "ffmpeg", label="new"))
    assert len(reg.installs) == 1 and reg.installs[0].label == "new"
    b = reg.add(FFmpegInstall(tmp_path / "other"))
    assert reg.default == a
    reg.remove(a)
    assert reg.default == b


def test_load_missing_registry_is_empty(tmp_path):
    reg = InstallRegistry.load(tmp_path / "nope.json")
    assert reg.installs == [] and reg.default is None


def test_from_ffmpeg_path_finds_sibling_ffprobe(tmp_path):
    suffix = ".exe" if sys.platform == "win32" else ""
    ffmpeg = _fake_binary(tmp_path / f"ffmpeg{suffix}")
    _fake_binary(tmp_path / f"ffprobe{suffix}")
    install = FFmpegInstall.from_ffmpeg_path(ffmpeg)
    assert install.ffprobe == tmp_path / f"ffprobe{suffix}"
    assert install.exists()


def test_fingerprint_changes_when_binary_changes(tmp_path):
    ffmpeg = _fake_binary(tmp_path / "ffmpeg")
    install = FFmpegInstall(ffmpeg)
    before = install.fingerprint()
    assert before == FFmpegInstall(ffmpeg).fingerprint()
    ffmpeg.write_text("#!/bin/sh\necho rebuilt build\n")
    os.utime(ffmpeg, ns=(1, 1))
    assert install.fingerprint() != before


def test_missing_binary_raises(tmp_path):
    with pytest.raises(FFmpegError, match="Not found"):
        FFmpegInstall(tmp_path / "missing").run_ffmpeg(["-version"])


def test_no_ffprobe_raises(tmp_path):
    with pytest.raises(FFmpegError, match="ffprobe"):
        FFmpegInstall(tmp_path / "ffmpeg").run_ffprobe(["-version"])


@requires_ffmpeg
def test_system_install_version():
    install = find_on_path()
    assert install.version_info().version
    assert install.version_info().configuration
