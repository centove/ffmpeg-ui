import os
import shutil
import subprocess
from pathlib import Path

import pytest

# Allow GUI tests to run without a display (CI, headless machines).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FIXTURES = Path(__file__).parent / "fixtures"
FFMPEG_61 = FIXTURES / "ffmpeg-6.1"

requires_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)


@pytest.fixture(autouse=True)
def config_dir(tmp_path_factory, monkeypatch):
    """Keep every test away from the real user config directory."""
    from ffmpeg_ui.core import binaries, settings

    path = tmp_path_factory.mktemp("config")
    monkeypatch.setattr(binaries, "default_registry_path", lambda: path / "installs.json")
    monkeypatch.setattr(settings, "default_settings_path", lambda: path / "settings.json")
    # Tests must not pick up the machine's own Videos folder.
    from ffmpeg_ui.ui import project_dialog

    monkeypatch.setattr(project_dialog, "videos_dir", lambda: "")
    return path


def fixture_text(name: str, build: Path = FFMPEG_61) -> str:
    return (build / name).read_text(encoding="utf-8")


@pytest.fixture
def system_install():
    from ffmpeg_ui.core.binaries import find_on_path

    install = find_on_path()
    if install is None or install.ffprobe is None:
        pytest.skip("ffmpeg/ffprobe not installed")
    return install


@pytest.fixture(scope="session")
def sample_media(tmp_path_factory) -> Path:
    """A 2 second 320x240 H.264 + AAC clip generated with ffmpeg."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    path = tmp_path_factory.mktemp("media") / "sample.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=d=2:s=320x240:r=25",
            "-f", "lavfi", "-i", "sine=d=2",
            "-c:v", "libx264", "-c:a", "aac", "-shortest",
            "-metadata:s:a:0", "language=eng",
            str(path),
        ],
        check=True,
    )  # fmt: skip
    return path


@pytest.fixture(scope="session")
def multi_audio_media(tmp_path_factory) -> Path:
    """A 2 second MKV with one video and three audio streams (eng, fre, commentary)."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    path = tmp_path_factory.mktemp("media") / "multi_audio.mkv"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=d=2:s=320x240:r=25",
            "-f", "lavfi", "-i", "sine=f=440:d=2",
            "-f", "lavfi", "-i", "sine=f=660:d=2",
            "-f", "lavfi", "-i", "sine=f=880:d=2",
            "-map", "0", "-map", "1", "-map", "2", "-map", "3",
            "-c:v", "libx264", "-c:a", "aac", "-ac:a:2", "1",
            "-metadata:s:a:0", "language=eng", "-metadata:s:a:0", "title=English",
            "-metadata:s:a:1", "language=fre", "-metadata:s:a:1", "title=French",
            "-metadata:s:a:2", "language=eng", "-metadata:s:a:2", "title=Commentary",
            "-disposition:a:0", "default", "-disposition:a:1", "0", "-disposition:a:2", "0",
            str(path),
        ],
        check=True,
    )  # fmt: skip
    return path
