import pytest

from ffmpeg_ui.core.binaries import FFmpegInstall
from ffmpeg_ui.core.jobs import (
    ProgressParser,
    TranscodeJob,
    cancel_job,
    run_in_background,
    start_job,
)

PROGRESS_BLOCK = """frame=50
fps=25.00
stream_0_0_q=28.0
bitrate=N/A
total_size=48
out_time_us=2000000
out_time_ms=2000000
out_time=00:00:02.000000
dup_frames=0
drop_frames=0
speed=2.00x
progress=continue
"""


def test_progress_parser_blocks_and_partial_lines():
    parser = ProgressParser(duration=10)
    first, second = PROGRESS_BLOCK[:40], PROGRESS_BLOCK[40:]
    assert parser.feed(first) == []
    (info,) = parser.feed(second)
    assert info.frame == 50 and info.fps == 25.0 and info.speed == 2.0
    assert info.out_time == 2.0 and info.percent == 20
    assert info.eta == pytest.approx(4.0)
    assert info.bitrate == "" and info.total_size == 48

    (end,) = parser.feed("out_time_us=N/A\nprogress=end\n")
    assert end.done and end.percent == 100 and end.eta == 0
    assert end.out_time == 2.0  # N/A keeps the last known time


def test_progress_without_duration():
    (info,) = ProgressParser().feed(PROGRESS_BLOCK)
    assert info.percent is None and info.eta is None


def _run(qtbot, job, timeout=30000):
    results, progress = [], []
    job.progress.connect(progress.append)
    job.finished.connect(results.append)
    with qtbot.waitSignal(job.finished, timeout=timeout):
        start_job(job)
    return results[0], progress


def test_transcode_job_success(qtbot, system_install, sample_media, tmp_path):
    out = tmp_path / "out.mkv"
    job = TranscodeJob(
        system_install,
        ["-y", "-i", str(sample_media), "-c:v", "mpeg4", "-c:a", "copy", str(out)],
        duration=2.0,
    )
    result, progress = _run(qtbot, job)
    assert result.success, result.error
    assert result.exit_code == 0 and not result.cancelled
    assert out.is_file() and out.stat().st_size > 0
    assert progress and progress[-1].done and progress[-1].percent == 100


def test_transcode_job_failure_reports_error(qtbot, system_install, tmp_path):
    args = ["-i", str(tmp_path / "missing.mp4"), str(tmp_path / "o.mp4")]
    job = TranscodeJob(system_install, args)
    result, _ = _run(qtbot, job)
    assert not result.success and not result.cancelled
    assert result.exit_code != 0
    assert "missing.mp4" in result.error


def test_transcode_job_cancel(qtbot, system_install, tmp_path):
    job = TranscodeJob(
        system_install,
        ["-re", "-f", "lavfi", "-i", "testsrc2=d=60", "-f", "null", "-"],
        duration=60,
    )
    results = []
    job.finished.connect(results.append)
    with qtbot.waitSignal(job.progress, timeout=10000):
        start_job(job)
    with qtbot.waitSignal(job.finished, timeout=10000):
        cancel_job(job)
    assert results[0].cancelled and not results[0].success
    assert results[0].elapsed < 10


def test_transcode_job_missing_binary(qtbot, tmp_path):
    job = TranscodeJob(FFmpegInstall(tmp_path / "no-ffmpeg"), ["-version"])
    result, _ = _run(qtbot, job, timeout=5000)
    assert not result.success and "Could not start" in result.error


def test_run_in_background(qtbot):
    results, errors = [], []
    run_in_background(sum, [1, 2, 3], on_result=results.append)
    run_in_background(int, "x", on_error=errors.append)
    qtbot.waitUntil(lambda: bool(results and errors), timeout=5000)
    assert results == [6]
    assert isinstance(errors[0], ValueError)
