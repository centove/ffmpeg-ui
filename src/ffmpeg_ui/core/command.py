"""Turn a description of the wanted output into ffmpeg arguments.

An :class:`OutputPlan` lists every stream that goes into the output file, in
output order, each with its own settings. This is how files with several
audio (or subtitle) streams are handled: each audio track can be kept or
dropped, reordered, encoded with its own codec and options or copied as is,
and given its own language, title and default flag.

Per-stream settings are written with ffmpeg's output stream specifiers, so
``-c:a:1 aac -b:a:1 128k`` only affects the second audio stream of the output.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ffmpeg_ui.core.probe import MediaInfo, StreamInfo

COPY = "copy"

# Output stream specifier letter for each codec type.
TYPE_LETTERS = {"video": "v", "audio": "a", "subtitle": "s", "data": "d", "attachment": "t"}


@dataclass
class StreamPlan:
    """What to do with one input stream."""

    stream_index: int  # absolute index of the stream in its input file
    codec_type: str  # "video", "audio", "subtitle", ...
    input_index: int = 0
    enabled: bool = True
    codec: str = COPY  # an encoder name, or "copy" to keep the stream as is
    options: dict[str, str] = field(default_factory=dict)  # e.g. {"b": "192k", "ac": "2"}
    language: str | None = None  # None leaves the input's tag unchanged
    title: str | None = None
    default: bool | None = None  # None leaves the input's disposition unchanged
    source: StreamInfo | None = field(default=None, repr=False, compare=False)

    @property
    def label(self) -> str:
        """A short name for the UI, e.g. ``Audio #2: aac 48000 Hz stereo [eng]``."""
        summary = self.source.summary if self.source else ""
        return f"{self.codec_type.capitalize()} #{self.stream_index}: {summary}".rstrip(": ")

    @classmethod
    def from_stream(cls, stream: StreamInfo, input_index: int = 0) -> StreamPlan:
        return cls(stream.index, stream.codec_type, input_index, source=stream)


@dataclass
class OutputPlan:
    inputs: list[Path]
    output: Path
    streams: list[StreamPlan] = field(default_factory=list)
    muxer: str | None = None  # -f; None lets ffmpeg pick from the output extension
    muxer_options: dict[str, str] = field(default_factory=dict)
    input_options: list[str] = field(default_factory=list)  # e.g. ["-ss", "10"]
    extra_output_args: list[str] = field(default_factory=list)
    keep_metadata: bool = True
    keep_chapters: bool = True
    overwrite: bool = False

    @classmethod
    def from_media(cls, info: MediaInfo, output: Path | str) -> OutputPlan:
        """A plan that copies every stream of a probed file, in its original order."""
        return cls([info.path], Path(output), [StreamPlan.from_stream(s) for s in info.streams])

    # ----------------------------------------------------------------- queries

    def streams_of(self, codec_type: str, enabled_only: bool = False) -> list[StreamPlan]:
        return [
            s
            for s in self.streams
            if s.codec_type == codec_type and (s.enabled or not enabled_only)
        ]

    @property
    def audio(self) -> list[StreamPlan]:
        return self.streams_of("audio")

    @property
    def enabled_streams(self) -> list[StreamPlan]:
        return [s for s in self.streams if s.enabled]

    # ----------------------------------------------------------------- editing

    def move(self, stream: StreamPlan, new_position: int) -> None:
        """Move a stream to a new position in the output order."""
        self.streams.remove(stream)
        self.streams.insert(max(0, min(new_position, len(self.streams))), stream)

    def set_default(self, stream: StreamPlan) -> None:
        """Make one stream the default of its type and clear the flag on the others."""
        for s in self.streams_of(stream.codec_type):
            s.default = s is stream

    def set_codec_for_type(self, codec_type: str, codec: str, **options: str) -> None:
        """Apply one codec and options to every stream of a type, e.g. all audio to AAC."""
        for s in self.streams_of(codec_type):
            s.codec = codec
            s.options = {k: str(v) for k, v in options.items()}

    # ----------------------------------------------------------------- output

    def validate(self) -> list[str]:
        problems = []
        if not self.enabled_streams:
            problems.append("No streams are selected for the output.")
        if self.output in self.inputs:
            problems.append("The output file must be different from the input file.")
        for t in TYPE_LETTERS:
            defaults = [s for s in self.streams_of(t, enabled_only=True) if s.default]
            if len(defaults) > 1:
                problems.append(f"More than one {t} stream is marked as default.")
        return problems

    def to_args(self) -> list[str]:
        """The ffmpeg arguments (without the ffmpeg binary itself)."""
        args: list[str] = ["-y" if self.overwrite else "-n"]
        for path in self.inputs:
            args += [*self.input_options, "-i", str(path)]

        counters: dict[str, int] = {}
        for s in self.enabled_streams:
            args += ["-map", f"{s.input_index}:{s.stream_index}"]
        for s in self.enabled_streams:
            letter = TYPE_LETTERS.get(s.codec_type, "d")
            n = counters.get(letter, 0)
            counters[letter] = n + 1
            spec = f"{letter}:{n}"
            args += [f"-c:{spec}", s.codec]
            if s.codec != COPY:
                for key, value in s.options.items():
                    args += [f"-{key}:{spec}", str(value)]
            if s.language is not None:
                args += [f"-metadata:s:{spec}", f"language={s.language}"]
            if s.title is not None:
                args += [f"-metadata:s:{spec}", f"title={s.title}"]
            if s.default is not None:
                args += [f"-disposition:{spec}", "default" if s.default else "0"]

        if not self.keep_metadata:
            args += ["-map_metadata", "-1"]
        if not self.keep_chapters:
            args += ["-map_chapters", "-1"]
        if self.muxer:
            args += ["-f", self.muxer]
        for key, value in self.muxer_options.items():
            args += [f"-{key}", str(value)]
        args += [*self.extra_output_args, str(self.output)]
        return args


def format_command(program: Path | str, args: list[str]) -> str:
    """A copy-pasteable command line for the current platform."""
    cmd = [str(program), *args]
    if sys.platform == "win32":
        return subprocess.list2cmdline(cmd)
    return shlex.join(cmd)
