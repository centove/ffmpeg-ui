import subprocess
from pathlib import Path

from ffmpeg_ui.core.command import COPY, OutputPlan, StreamPlan, format_command
from ffmpeg_ui.core.probe import probe


def _plan(tmp_path: Path) -> OutputPlan:
    streams = [
        StreamPlan(0, "video"),
        StreamPlan(1, "audio"),
        StreamPlan(2, "audio"),
        StreamPlan(3, "audio"),
        StreamPlan(4, "subtitle"),
    ]
    return OutputPlan([tmp_path / "in.mkv"], tmp_path / "out.mkv", streams)


def test_copy_everything(tmp_path):
    args = _plan(tmp_path).to_args()
    maps = [args[i + 1] for i, a in enumerate(args) if a == "-map"]
    assert maps == ["0:0", "0:1", "0:2", "0:3", "0:4"]
    assert args[args.index("-c:a:2") + 1] == COPY
    assert args[0] == "-n" and args[-1].endswith("out.mkv")


def test_per_audio_stream_settings(tmp_path):
    plan = _plan(tmp_path)
    eng, fre, commentary = plan.audio
    fre.enabled = False
    plan.move(commentary, 1)  # commentary becomes the first audio stream
    commentary.codec = "libopus"
    commentary.options = {"b": "64k", "ac": "1"}
    commentary.title = "Director's commentary"
    plan.set_default(eng)

    args = plan.to_args()
    maps = [args[i + 1] for i, a in enumerate(args) if a == "-map"]
    assert maps == ["0:0", "0:3", "0:1", "0:4"]
    # output audio stream 0 is the commentary, 1 is English
    assert args[args.index("-c:a:0") + 1] == "libopus"
    assert args[args.index("-b:a:0") + 1] == "64k"
    assert args[args.index("-ac:a:0") + 1] == "1"
    assert args[args.index("-c:a:1") + 1] == COPY
    assert "-b:a:1" not in args
    assert args[args.index("-disposition:a:0") + 1] == "0"
    assert args[args.index("-disposition:a:1") + 1] == "default"
    assert "title=Director's commentary" in args
    assert "-c:a:2" not in args
    assert plan.validate() == []


def test_options_ignored_when_copying(tmp_path):
    plan = _plan(tmp_path)
    plan.audio[0].options = {"b": "128k"}
    assert "-b:a:0" not in plan.to_args()


def test_set_codec_for_type(tmp_path):
    plan = _plan(tmp_path)
    plan.set_codec_for_type("audio", "aac", b="160k")
    args = plan.to_args()
    for n in range(3):
        assert args[args.index(f"-c:a:{n}") + 1] == "aac"
        assert args[args.index(f"-b:a:{n}") + 1] == "160k"


def test_validate(tmp_path):
    plan = _plan(tmp_path)
    plan.audio[0].default = plan.audio[1].default = True
    assert any("default" in p for p in plan.validate())
    for s in plan.streams:
        s.enabled = False
    assert any("No streams" in p for p in plan.validate())


def test_format_command_quotes():
    cmd = format_command("ffmpeg", ["-i", "my file.mkv", "out.mp4"])
    assert "'my file.mkv'" in cmd or '"my file.mkv"' in cmd


def test_multi_audio_end_to_end(system_install, multi_audio_media, tmp_path):
    info = probe(system_install, multi_audio_media)
    assert [s.title for s in info.audio_streams] == ["English", "French", "Commentary"]
    assert [s.default for s in info.audio_streams] == [True, False, False]

    plan = OutputPlan.from_media(info, tmp_path / "out.mkv")
    eng, fre, commentary = plan.audio
    assert commentary.source.channels == 1
    fre.enabled = False
    plan.move(commentary, 1)
    commentary.codec, commentary.options = "libopus", {"b": "48k"}
    eng.language = "en"
    plan.set_default(commentary)

    subprocess.run(
        [str(system_install.ffmpeg), "-v", "error", *plan.to_args()], check=True
    )
    out = probe(system_install, tmp_path / "out.mkv")
    assert [s.codec_type for s in out.streams] == ["video", "audio", "audio"]
    assert [s.codec_name for s in out.audio_streams] == ["opus", "aac"]
    assert [s.title for s in out.audio_streams] == ["Commentary", "English"]
    assert [s.default for s in out.audio_streams] == [True, False]
    assert out.audio_streams[1].language in ("en", "eng")
