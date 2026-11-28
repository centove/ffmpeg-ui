"""Background job running.

Planned (step 1): run ffmpeg via QProcess with worker objects on QThreads,
parse ``-progress pipe:1`` output and report progress, speed, ETA, log lines,
completion and errors to the UI through Qt signals. Jobs can be cancelled.
"""
