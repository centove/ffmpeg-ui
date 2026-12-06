import json

import pytest

from ffmpeg_ui.core.probe import ProbeError, parse_probe_json, probe


def test_parse_probe_json_minimal(tmp_path):
    data = {
        "format": {"format_name": "mov,mp4", "duration": "12.5", "size": "1000"},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "h264", "width": 1920,
             "height": 1080, "avg_frame_rate": "30000/1001"},
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "sample_rate": "48000",
             "channels": 2, "channel_layout": "stereo", "tags": {"language": "eng"}},
            {"index": 2, "codec_type": "video", "codec_name": "mjpeg", "avg_frame_rate": "0/0"},
        ],
    }  # fmt: skip
    info = parse_probe_json(tmp_path / "x.mp4", json.dumps(data))
    assert info.duration == 12.5 and info.size == 1000
    video = info.video_streams[0]
    assert round(video.frame_rate, 2) == 29.97
    assert video.summary == "h264 1920x1080 30 fps"
    assert info.audio_streams[0].summary == "aac 48000 Hz stereo [eng]"
    assert info.video_streams[1].frame_rate is None


def test_parse_probe_json_rejects_empty(tmp_path):
    with pytest.raises(ProbeError):
        parse_probe_json(tmp_path / "x", "{}")
    with pytest.raises(ProbeError):
        parse_probe_json(tmp_path / "x", "not json")


def test_probe_missing_file(system_install, tmp_path):
    with pytest.raises(ProbeError, match="not found"):
        probe(system_install, tmp_path / "missing.mp4")


def test_probe_not_media(system_install, tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_text("this is not a video")
    with pytest.raises(ProbeError):
        probe(system_install, bad)


def test_probe_real_file(system_install, sample_media):
    info = probe(system_install, sample_media)
    assert "mp4" in info.format_name
    assert info.duration == pytest.approx(2.0, abs=0.1)
    assert info.video_streams[0].codec_name == "h264"
    assert (info.video_streams[0].width, info.video_streams[0].height) == (320, 240)
    assert info.audio_streams[0].language == "eng"
