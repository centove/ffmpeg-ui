from pathlib import Path

import pytest

from ffmpeg_ui.core.binaries import FFmpegInstall
from ffmpeg_ui.core.project import Project


@pytest.fixture
def project(tmp_path: Path) -> Project:
    src = tmp_path / "src"
    src.mkdir()
    ffmpeg = tmp_path / "ffmpeg"
    ffmpeg.write_text("")
    return Project("Demo", src, tmp_path / "out", FFmpegInstall(ffmpeg))


def test_round_trip(project: Project, tmp_path: Path):
    saved = project.save(tmp_path / "demo")
    assert saved.suffix == ".ffproj"
    assert Project.load(saved) == project


def test_valid_project_has_no_problems(project: Project):
    assert project.validate() == []


def test_same_source_and_destination_is_rejected(project: Project):
    project.destination_dir = project.source_dir
    assert any("must differ" in p for p in project.validate())


def test_newer_format_is_rejected(project: Project):
    data = project.to_dict() | {"format_version": 99}
    with pytest.raises(ValueError):
        Project.from_dict(data)
