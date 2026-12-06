import json
from pathlib import Path

import pytest

from ffmpeg_ui.core.binaries import FFmpegInstall
from ffmpeg_ui.core.project import (
    Operation,
    Project,
    SourceFile,
    normalize_extension,
    scan_media_files,
)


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


def test_files_round_trip_with_operation(project: Project, tmp_path: Path):
    (project.source_dir / "a.mkv").write_text("")
    project.add_file(project.source_dir / "a.mkv")
    project.add_file("sub/b.mp4")
    saved = project.save(tmp_path / "demo.ffproj")
    loaded = Project.load(saved)
    assert [f.path for f in loaded.files] == [Path("a.mkv"), Path("sub/b.mp4")]
    assert all(f.operation is Operation.TRANSCODE for f in loaded.files)
    assert json.loads(saved.read_text())["files"][1] == {
        "path": "sub/b.mp4",
        "operation": "transcode",
        "output_extension": "",
        "options": {},
    }


def test_add_file_skips_duplicates_and_keeps_outside_paths(project: Project, tmp_path: Path):
    first = project.add_file(project.source_dir / "a.mkv")
    assert project.add_file("a.mkv") is first
    outside = tmp_path / "elsewhere" / "c.mov"
    project.add_file(outside)
    assert [f.path for f in project.files] == [Path("a.mkv"), outside]
    assert project.absolute_path(project.files[1]) == outside
    assert project.output_path(project.files[1]) == project.destination_dir / "c.mov"


def test_output_path_mirrors_source_layout(project: Project):
    source = SourceFile(Path("season 1/ep01.mkv"))
    assert project.output_path(source) == project.destination_dir / "season 1" / "ep01.mkv"


def test_missing_files(project: Project):
    (project.source_dir / "here.mp4").write_text("")
    project.add_file("here.mp4")
    project.add_file("gone.mp4")
    assert [f.path.name for f in project.missing_files()] == ["gone.mp4"]


def test_version_1_project_loads_without_files(project: Project):
    data = project.to_dict()
    del data["files"]
    data["format_version"] = 1
    assert Project.from_dict(data).files == []


def test_load_rejects_garbage(tmp_path: Path):
    bad = tmp_path / "bad.ffproj"
    bad.write_text("{}")
    with pytest.raises(ValueError):
        Project.load(bad)


def test_scan_media_files(tmp_path: Path):
    for name in ("b.MKV", "a.mp3", "notes.txt", "sub/c.mp4", ".hidden/d.mp4", ".e.mp4"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    assert scan_media_files(tmp_path) == [Path("a.mp3"), Path("b.MKV"), Path("sub/c.mp4")]
    assert scan_media_files(tmp_path, recursive=False) == [Path("a.mp3"), Path("b.MKV")]
    assert scan_media_files(tmp_path / "missing") == []


def test_output_extension_changes_output_path(project: Project, tmp_path: Path):
    source = project.add_file("season 1/ep01.avi")
    source.output_extension = ".mkv"
    assert project.output_path(source) == project.destination_dir / "season 1" / "ep01.mkv"
    saved = Project.load(project.save(tmp_path / "p"))
    assert saved.files[0].output_extension == ".mkv"


@pytest.mark.parametrize(("text", "expected"), [("MP4", ".mp4"), (" .mkv ", ".mkv"), ("", "")])
def test_normalize_extension(text, expected):
    assert normalize_extension(text) == expected
    assert SourceFile(Path("a"), output_extension=text).output_extension == expected
