"""Background job running.

Two kinds of background work:

* :class:`TranscodeJob` runs one ffmpeg command. It lives on its own
  :class:`QThread`, drives ffmpeg through :class:`QProcess`, parses the
  ``-progress`` stream and reports progress, log lines and the result through
  Qt signals, which arrive on the UI thread. Start it with :func:`start_job`.
* :class:`FunctionWorker` runs any blocking Python callable (ffprobe, a
  capability scan) on the global :class:`QThreadPool` and reports its result
  or error through signals.

:class:`ProgressParser` holds the ``-progress`` parsing and maths and has no Qt
dependency, so it can be tested on its own.
"""

from __future__ import annotations

import time
import traceback
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import (
    QMetaObject,
    QObject,
    QProcess,
    QRunnable,
    Qt,
    QThread,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)

from ffmpeg_ui.core.binaries import FFmpegInstall

KILL_GRACE_MS = 5000  # how long to wait after asking ffmpeg to quit before killing it
LOG_TAIL_LINES = 40  # stderr lines kept for the error message


# --------------------------------------------------------------------------- #
# Progress parsing
# --------------------------------------------------------------------------- #


@dataclass
class ProgressInfo:
    out_time: float = 0.0  # seconds of output written so far
    duration: float | None = None  # total expected output seconds, if known
    frame: int | None = None
    fps: float | None = None
    speed: float | None = None  # 1.0 = realtime
    bitrate: str = ""
    total_size: int | None = None
    done: bool = False

    @property
    def fraction(self) -> float | None:
        """0..1 when the duration is known, else None."""
        if self.done:
            return 1.0
        if not self.duration or self.duration <= 0:
            return None
        return max(0.0, min(1.0, self.out_time / self.duration))

    @property
    def percent(self) -> int | None:
        f = self.fraction
        return None if f is None else int(f * 100)

    @property
    def eta(self) -> float | None:
        """Estimated seconds remaining, from the remaining output time and speed."""
        if self.done:
            return 0.0
        if not self.duration or not self.speed or self.speed <= 0:
            return None
        return max(0.0, (self.duration - self.out_time) / self.speed)


def _num(value: str, cast=float):
    try:
        return cast(value)
    except (TypeError, ValueError):
        return None


class ProgressParser:
    """Turns ffmpeg ``-progress`` key=value lines into :class:`ProgressInfo` updates."""

    def __init__(self, duration: float | None = None):
        self.info = ProgressInfo(duration=duration)
        self._buffer = ""

    def feed(self, chunk: str) -> list[ProgressInfo]:
        """Feed raw output; returns a snapshot for every completed progress block."""
        self._buffer += chunk
        *lines, self._buffer = self._buffer.split("\n")
        updates = []
        for line in lines:
            if self._line(line.strip()):
                updates.append(ProgressInfo(**vars(self.info)))
        return updates

    def _line(self, line: str) -> bool:
        key, sep, value = line.partition("=")
        if not sep:
            return False
        value = value.strip()
        info = self.info
        if key in ("out_time_us", "out_time_ms"):  # both are microseconds
            us = _num(value, int)
            if us is not None and us >= 0:
                info.out_time = us / 1_000_000
        elif key == "frame":
            info.frame = _num(value, int)
        elif key == "fps":
            info.fps = _num(value)
        elif key == "speed":
            info.speed = _num(value.rstrip("x"))
        elif key == "bitrate":
            info.bitrate = "" if value == "N/A" else value
        elif key == "total_size":
            info.total_size = _num(value, int)
        elif key == "progress":
            info.done = value == "end"
            return True
        return False


# --------------------------------------------------------------------------- #
# Transcode jobs
# --------------------------------------------------------------------------- #


@dataclass
class JobResult:
    success: bool
    cancelled: bool = False
    exit_code: int | None = None
    error: str = ""  # last lines of ffmpeg's stderr, or the reason it could not start
    elapsed: float = 0.0
    log_tail: list[str] = field(default_factory=list)


class TranscodeJob(QObject):
    """One ffmpeg run. Create it on the UI thread and start it with :func:`start_job`."""

    started = Signal()
    progress = Signal(object)  # ProgressInfo
    log_line = Signal(str)
    finished = Signal(object)  # JobResult

    def __init__(
        self,
        install: FFmpegInstall,
        args: list[str],
        duration: float | None = None,
        description: str = "",
    ):
        super().__init__()
        self.install = install
        self.args = list(args)
        self.duration = duration
        self.description = description
        self._process: QProcess | None = None
        self._parser = ProgressParser(duration)
        self._stderr_buffer = ""
        self._tail: deque[str] = deque(maxlen=LOG_TAIL_LINES)
        self._cancelled = False
        self._started_at = 0.0
        self._done = False

    @property
    def command(self) -> list[str]:
        """The full command line that will run."""
        return [
            str(self.install.ffmpeg),
            "-hide_banner",
            "-nostats",
            "-progress", "pipe:1",
            *self.args,
        ]  # fmt: skip

    @Slot()
    def start(self) -> None:
        """Start ffmpeg. Runs on the job's thread when started through :func:`start_job`."""
        self._started_at = time.monotonic()
        proc = QProcess(self)
        self._process = proc
        proc.readyReadStandardOutput.connect(self._on_stdout)
        proc.readyReadStandardError.connect(self._on_stderr)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        cmd = self.command
        self.started.emit()
        proc.start(cmd[0], cmd[1:])

    @Slot()
    def cancel(self) -> None:
        """Ask ffmpeg to stop cleanly ("q" on stdin), then kill it if it does not."""
        proc = self._process
        if proc is None or proc.state() == QProcess.NotRunning:
            return
        self._cancelled = True
        proc.write(b"q\n")
        QTimer.singleShot(KILL_GRACE_MS, self._kill_if_running)

    def _kill_if_running(self) -> None:
        if self._process is not None and self._process.state() != QProcess.NotRunning:
            self._process.kill()

    def _on_stdout(self) -> None:
        data = bytes(self._process.readAllStandardOutput()).decode("utf-8", "replace")
        for info in self._parser.feed(data):
            self.progress.emit(info)

    def _on_stderr(self) -> None:
        data = bytes(self._process.readAllStandardError()).decode("utf-8", "replace")
        self._stderr_buffer += data.replace("\r", "\n")
        *lines, self._stderr_buffer = self._stderr_buffer.split("\n")
        for line in lines:
            if line.strip():
                self._tail.append(line)
                self.log_line.emit(line)

    def _on_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.FailedToStart:
            reason = self._process.errorString()
            self._finish(JobResult(False, error=f"Could not start ffmpeg: {reason}"))

    def _on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        self._on_stdout()
        self._on_stderr()
        if self._stderr_buffer.strip():
            self._tail.append(self._stderr_buffer)
            self.log_line.emit(self._stderr_buffer)
        crashed = exit_status == QProcess.CrashExit
        success = not crashed and exit_code == 0 and not self._cancelled
        error = "" if success or self._cancelled else "\n".join(self._tail)
        self._finish(JobResult(success, self._cancelled, None if crashed else exit_code, error))

    def _finish(self, result: JobResult) -> None:
        if self._done:
            return
        self._done = True
        result.elapsed = time.monotonic() - self._started_at
        result.log_tail = list(self._tail)
        self.finished.emit(result)


def start_job(job: TranscodeJob) -> QThread:
    """Run a job on its own thread. The thread stops and is cleaned up when the job ends.

    Connect to the job's signals before calling this. Cancel with
    :func:`cancel_job`, which is safe to call from the UI thread.
    """
    thread = QThread()
    job.moveToThread(thread)
    thread.started.connect(job.start)
    job.finished.connect(thread.quit)
    thread.finished.connect(thread.deleteLater)
    job._thread = thread  # keep the thread alive as long as the job is referenced
    thread.start()
    return thread


def cancel_job(job: TranscodeJob) -> None:
    QMetaObject.invokeMethod(job, "cancel", Qt.QueuedConnection)


# --------------------------------------------------------------------------- #
# Generic blocking work
# --------------------------------------------------------------------------- #


class WorkerSignals(QObject):
    result = Signal(object)
    error = Signal(object)  # the exception
    finished = Signal()


class FunctionWorker(QRunnable):
    """Runs ``fn(*args, **kwargs)`` on the thread pool, reporting through ``signals``."""

    def __init__(self, fn: Callable, *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = WorkerSignals()

    def run(self) -> None:
        try:
            value = self.fn(*self.args, **self.kwargs)
        except Exception as exc:  # reported to the UI, not raised in the pool thread
            exc.traceback_text = traceback.format_exc()
            self.signals.error.emit(exc)
        else:
            self.signals.result.emit(value)
        finally:
            self.signals.finished.emit()


_active_workers: set[FunctionWorker] = set()


def run_in_background(
    fn: Callable,
    *args,
    on_result: Callable | None = None,
    on_error: Callable | None = None,
    **kwargs,
) -> FunctionWorker:
    """Run a blocking call on the global thread pool, e.g. ``probe(install, path)``."""
    worker = FunctionWorker(fn, *args, **kwargs)
    # The pool deletes the runnable when it finishes; keep the Python objects
    # (and so the signals) alive until the finished signal has been delivered.
    _active_workers.add(worker)
    worker.signals.finished.connect(lambda: _active_workers.discard(worker))
    if on_result:
        worker.signals.result.connect(on_result)
    if on_error:
        worker.signals.error.connect(on_error)
    QThreadPool.globalInstance().start(worker)
    return worker
