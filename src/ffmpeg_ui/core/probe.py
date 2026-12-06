"""Read media file information with ffprobe (JSON output)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from ffmpeg_ui.core.binaries import FFmpegError, FFmpegInstall

PROBE_ARGS = [
    "-v", "error",
    "-print_format", "json",
    "-show_format",
    "-show_streams",
    "-show_chapters",
]  # fmt: skip


class ProbeError(FFmpegError):
    """ffprobe could not read the file."""


def _float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _rate(value: str | None) -> float | None:
    """Parse a frame rate like ``30000/1001``; ``0/0`` means unknown."""
    if not value:
        return None
    try:
        rate = Fraction(value)
    except (ValueError, ZeroDivisionError):
        return None
    return float(rate) if rate > 0 else None


@dataclass
class StreamInfo:
    index: int
    codec_type: str  # "video", "audio", "subtitle", "data", "attachment"
    codec_name: str = ""
    codec_long_name: str = ""
    profile: str = ""
    bit_rate: int | None = None
    duration: float | None = None
    language: str = ""
    title: str = ""
    default: bool = False
    # video
    width: int | None = None
    height: int | None = None
    frame_rate: float | None = None
    pix_fmt: str = ""
    # audio
    sample_rate: int | None = None
    channels: int | None = None
    channel_layout: str = ""
    raw: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_json(cls, s: dict) -> StreamInfo:
        tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
        disposition = s.get("disposition") or {}
        return cls(
            index=s.get("index", 0),
            codec_type=s.get("codec_type", ""),
            codec_name=s.get("codec_name", ""),
            codec_long_name=s.get("codec_long_name", ""),
            profile=s.get("profile", ""),
            bit_rate=_int(s.get("bit_rate")),
            duration=_float(s.get("duration")),
            language=tags.get("language", ""),
            title=tags.get("title", ""),
            default=bool(disposition.get("default")),
            width=_int(s.get("width")),
            height=_int(s.get("height")),
            frame_rate=_rate(s.get("avg_frame_rate")) or _rate(s.get("r_frame_rate")),
            pix_fmt=s.get("pix_fmt", ""),
            sample_rate=_int(s.get("sample_rate")),
            channels=_int(s.get("channels")),
            channel_layout=s.get("channel_layout", ""),
            raw=s,
        )

    @property
    def summary(self) -> str:
        """A one-line description for the UI, e.g. ``h264 1920x1080 25 fps``."""
        parts = [self.codec_name or "unknown"]
        if self.codec_type == "video":
            if self.width and self.height:
                parts.append(f"{self.width}x{self.height}")
            if self.frame_rate:
                parts.append(f"{self.frame_rate:.3g} fps")
        elif self.codec_type == "audio":
            if self.sample_rate:
                parts.append(f"{self.sample_rate} Hz")
            if self.channel_layout or self.channels:
                parts.append(self.channel_layout or f"{self.channels} ch")
        if self.language:
            parts.append(f"[{self.language}]")
        return " ".join(parts)


@dataclass
class Chapter:
    start: float
    end: float
    title: str = ""


@dataclass
class MediaInfo:
    path: Path
    format_name: str = ""
    format_long_name: str = ""
    duration: float | None = None
    size: int | None = None
    bit_rate: int | None = None
    streams: list[StreamInfo] = field(default_factory=list)
    chapters: list[Chapter] = field(default_factory=list)
    tags: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_json(cls, path: Path, data: dict) -> MediaInfo:
        fmt = data.get("format") or {}
        streams = [StreamInfo.from_json(s) for s in data.get("streams", [])]
        duration = _float(fmt.get("duration"))
        if duration is None:
            durations = [s.duration for s in streams if s.duration]
            duration = max(durations) if durations else None
        return cls(
            path=Path(path),
            format_name=fmt.get("format_name", ""),
            format_long_name=fmt.get("format_long_name", ""),
            duration=duration,
            size=_int(fmt.get("size")),
            bit_rate=_int(fmt.get("bit_rate")),
            streams=streams,
            chapters=[
                Chapter(
                    _float(c.get("start_time")) or 0.0,
                    _float(c.get("end_time")) or 0.0,
                    (c.get("tags") or {}).get("title", ""),
                )
                for c in data.get("chapters", [])
            ],
            tags=fmt.get("tags") or {},
        )

    def streams_of(self, codec_type: str) -> list[StreamInfo]:
        return [s for s in self.streams if s.codec_type == codec_type]

    @property
    def video_streams(self) -> list[StreamInfo]:
        return self.streams_of("video")

    @property
    def audio_streams(self) -> list[StreamInfo]:
        return self.streams_of("audio")

    @property
    def subtitle_streams(self) -> list[StreamInfo]:
        return self.streams_of("subtitle")


def parse_probe_json(path: Path, text: str) -> MediaInfo:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProbeError(f"ffprobe returned invalid JSON for {path}") from exc
    if not data.get("format") and not data.get("streams"):
        raise ProbeError(f"No media information found in {path}")
    return MediaInfo.from_json(path, data)


def probe(install: FFmpegInstall, path: Path | str, timeout: float = 60) -> MediaInfo:
    """Probe a media file. Blocking; call it from a worker thread in the UI."""
    path = Path(path)
    if not path.is_file():
        raise ProbeError(f"File not found: {path}")
    try:
        out = install.run_ffprobe([*PROBE_ARGS, str(path)], timeout=timeout)
    except ProbeError:
        raise
    except FFmpegError as exc:
        raise ProbeError(str(exc)) from exc
    return parse_probe_json(path, out)


# --------------------------------------------------------------------------- #
# Formatting for display
# --------------------------------------------------------------------------- #


def format_duration(seconds: float | None) -> str:
    """``3725.5`` -> ``1:02:05.50``; ``65`` -> ``1:05.00``."""
    if seconds is None:
        return ""
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(int(minutes), 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:05.2f}"
    return f"{minutes}:{secs:05.2f}"


def format_size(size: int | None) -> str:
    """Bytes in binary units: ``1536`` -> ``1.5 KiB``."""
    if size is None:
        return ""
    value = float(size)
    for unit in ("bytes", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{int(value)} bytes" if unit == "bytes" else f"{value:.1f} {unit}"
        value /= 1024
    return ""  # not reached


def format_bit_rate(bit_rate: int | None) -> str:
    """``128000`` -> ``128 kb/s``; ``4500000`` -> ``4.5 Mb/s``."""
    if bit_rate is None:
        return ""
    if bit_rate >= 1_000_000:
        return f"{bit_rate / 1_000_000:.3g} Mb/s"
    return f"{bit_rate / 1000:.4g} kb/s"
