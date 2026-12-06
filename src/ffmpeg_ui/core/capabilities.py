"""Parse ``ffmpeg -h`` style output into a structured option model.

The parsers in this module are pure functions over the text ffmpeg prints, so
they can be tested against saved output without running ffmpeg. The
:class:`Capabilities` class ties them to a specific install: it runs ffmpeg
(through a :class:`~ffmpeg_ui.core.cache.OutputCache` so each command only runs
once per build) and exposes the parsed lists and per-component help.

Lists (encoders, muxers, filters, ...) are read eagerly because they are cheap.
Per-component option help (``-h encoder=libx264``) is read on demand and
cached, since a full build has close to a thousand components.
:meth:`Capabilities.prefetch_all` warms the cache for every component, which
is meant to run in a background thread.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property

# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

# Position of each flag letter in the AVOption flag column, e.g. "E..V.......".
# The column has grown over ffmpeg versions, so flags are matched by letter,
# not position.
OPTION_FLAG_NAMES = {
    "E": "encoding",
    "D": "decoding",
    "F": "filtering",
    "V": "video",
    "A": "audio",
    "S": "subtitle",
    "X": "export",
    "R": "readonly",
    "B": "bsf",
    "T": "runtime",
    "P": "deprecated",
}


@dataclass
class OptionChoice:
    """A named value an option accepts, e.g. ``veryfast`` or ``faststart``."""

    name: str
    value: str | None = None
    help: str = ""


@dataclass
class OptionSpec:
    """One AVOption as reported by ``ffmpeg -h``."""

    name: str
    type: str
    flags: str
    help: str = ""
    minimum: float | None = None
    maximum: float | None = None
    default: str | None = None
    choices: list[OptionChoice] = field(default_factory=list)

    @property
    def flag_names(self) -> set[str]:
        return {OPTION_FLAG_NAMES[c] for c in self.flags if c in OPTION_FLAG_NAMES}

    @property
    def deprecated(self) -> bool:
        return "deprecated" in self.flag_names

    @property
    def is_flags(self) -> bool:
        """True for ``<flags>`` options, where several choices can be combined with ``+``."""
        return self.type == "flags"

    @property
    def is_enum(self) -> bool:
        """True when the option should be offered as a pick list."""
        return bool(self.choices) and not self.is_flags

    @property
    def has_range(self) -> bool:
        return self.minimum is not None and self.maximum is not None


@dataclass
class OptionGroup:
    """A block of options, e.g. ``libx264 AVOptions:``."""

    title: str
    options: list[OptionSpec] = field(default_factory=list)


@dataclass
class ComponentHelp:
    """Parsed output of ``ffmpeg -h <kind>=<name>``."""

    kind: str  # "encoder", "decoder", "muxer", "demuxer", "filter", "bsf"
    name: str
    long_name: str = ""
    description: str = ""
    details: dict[str, str] = field(default_factory=dict)
    groups: list[OptionGroup] = field(default_factory=list)

    @property
    def options(self) -> list[OptionSpec]:
        return [opt for group in self.groups for opt in group.options]

    def option(self, name: str) -> OptionSpec | None:
        return next((o for o in self.options if o.name == name), None)

    def detail_list(self, key: str) -> list[str]:
        """Split a space separated detail, e.g. ``Supported pixel formats``."""
        return self.details.get(key, "").split()


@dataclass
class CodecEntry:
    """A line from ``ffmpeg -encoders`` or ``-decoders``."""

    name: str
    media_type: str  # "video", "audio", "subtitle", "data", "attachment"
    flags: str
    description: str
    codec: str  # underlying codec id, e.g. "h264" for libx264

    @property
    def experimental(self) -> bool:
        return len(self.flags) > 3 and self.flags[3] == "X"


@dataclass
class FormatEntry:
    """A line from ``ffmpeg -muxers``, ``-demuxers`` or ``-formats``."""

    name: str  # may be a comma separated alias list, e.g. "mov,mp4,m4a"
    description: str
    can_demux: bool
    can_mux: bool
    is_device: bool = False

    @property
    def names(self) -> list[str]:
        return self.name.split(",")


@dataclass
class FilterEntry:
    """A line from ``ffmpeg -filters``."""

    name: str
    flags: str
    inputs: str  # e.g. "V", "AA", "N", "|"
    outputs: str
    description: str

    @property
    def timeline(self) -> bool:
        return "T" in self.flags

    @property
    def slice_threading(self) -> bool:
        return "S" in self.flags

    @property
    def commands(self) -> bool:
        return "C" in self.flags

    @property
    def is_source(self) -> bool:
        return self.inputs == "|"

    @property
    def is_sink(self) -> bool:
        return self.outputs == "|"

    @property
    def media(self) -> str:
        """ "video", "audio", "mixed" or "dynamic", based on the pads."""
        pads = (self.inputs + self.outputs).replace("|", "")
        if not pads or "N" in pads:
            return "dynamic"
        kinds = set(pads)
        if kinds == {"V"}:
            return "video"
        if kinds == {"A"}:
            return "audio"
        return "mixed"


@dataclass
class PixelFormat:
    name: str
    flags: str
    components: int
    bits_per_pixel: int

    @property
    def input(self) -> bool:
        return self.flags[:1] == "I"

    @property
    def output(self) -> bool:
        return self.flags[1:2] == "O"

    @property
    def hardware(self) -> bool:
        return self.flags[2:3] == "H"


@dataclass
class VersionInfo:
    version: str
    configuration: list[str]
    library_versions: dict[str, str] = field(default_factory=dict)
    raw: str = ""

    def enabled(self, feature: str) -> bool:
        """True if the build was configured with ``--enable-<feature>``."""
        return f"--enable-{feature}" in self.configuration


class UnknownComponentError(LookupError):
    """ffmpeg does not know the requested encoder, muxer, filter, ..."""


# --------------------------------------------------------------------------- #
# Parsers
# --------------------------------------------------------------------------- #

_MEDIA_TYPES = {"V": "video", "A": "audio", "S": "subtitle", "D": "data", "T": "attachment"}

_LIMIT_CONSTANTS = {
    "INT_MAX": 2**31 - 1,
    "INT_MIN": -(2**31),
    "UINT32_MAX": 2**32 - 1,
    "I64_MAX": 2**63 - 1,
    "I64_MIN": -(2**63),
    "UINT64_MAX": 2**64 - 1,
    "FLT_MAX": 3.4028234663852886e38,
    "FLT_MIN": 1.1754943508222875e-38,
    "DBL_MAX": 1.7976931348623157e308,
    "DBL_MIN": 2.2250738585072014e-308,
}


def _parse_limit(text: str) -> float | None:
    text = text.strip()
    negative = text.startswith("-")
    key = text.lstrip("-")
    if key in _LIMIT_CONSTANTS:
        value = float(_LIMIT_CONSTANTS[key])
        return -value if negative else value
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _body_after_legend(text: str) -> Iterable[str]:
    """Yield the lines after the ``---`` / ``--`` separator of a listing."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if re.fullmatch(r"\s*-{2,}\s*", line):
            yield from lines[i + 1 :]
            return
    yield from lines


def parse_version(text: str) -> VersionInfo:
    """Parse ``ffmpeg -version``."""
    version = ""
    configuration: list[str] = []
    libs: dict[str, str] = {}
    for line in text.splitlines():
        if m := re.match(r"\s*(?:ffmpeg|ffprobe) version (\S+)", line):
            version = m.group(1)
        elif line.startswith("configuration:"):
            configuration = line.split(":", 1)[1].split()
        elif m := re.match(r"\s*(lib\w+)\s+(\d+\.\s*\d+\.\s*\d+)", line):
            libs[m.group(1)] = m.group(2).replace(" ", "")
    return VersionInfo(version, configuration, libs, text)


_CODEC_LINE = re.compile(r"^\s([VASDT])([A-Z.]{5})\s+(\S+)\s+(.*)$")


def parse_codec_list(text: str) -> list[CodecEntry]:
    """Parse ``ffmpeg -encoders`` or ``ffmpeg -decoders``."""
    entries = []
    for line in _body_after_legend(text):
        m = _CODEC_LINE.match(line)
        if not m:
            continue
        kind, flags, name, desc = m.groups()
        codec = name
        if cm := re.search(r"\(codec (\S+)\)\s*$", desc):
            codec = cm.group(1)
            desc = desc[: cm.start()].rstrip()
        entries.append(CodecEntry(name, _MEDIA_TYPES[kind], kind + flags, desc.strip(), codec))
    return entries


_FORMAT_LINE = re.compile(r"^\s([D ])([E ])([d ]?)\s+(\S+)\s+(.*)$")


def parse_format_list(text: str) -> list[FormatEntry]:
    """Parse ``ffmpeg -muxers``, ``-demuxers``, ``-formats`` or ``-devices``."""
    entries = []
    for line in _body_after_legend(text):
        m = _FORMAT_LINE.match(line)
        if not m:
            continue
        d, e, dev, name, desc = m.groups()
        if d == " " and e == " ":
            continue
        entries.append(FormatEntry(name, desc.strip(), d == "D", e == "E", dev == "d"))
    return entries


# The flag column has grown over versions (e.g. "T.C" in 6.x), so it is matched
# loosely and flags are looked up by letter.
_FILTER_LINE = re.compile(r"^\s*([A-Z.]{2,6})\s+(\S+)\s+([AVN|]+)->([AVN|]+)\s+(.*)$")


def parse_filter_list(text: str) -> list[FilterEntry]:
    """Parse ``ffmpeg -filters``."""
    entries = []
    for line in text.splitlines():
        if m := _FILTER_LINE.match(line):
            flags, name, ins, outs, desc = m.groups()
            entries.append(FilterEntry(name, flags, ins, outs, desc.strip()))
    return entries


def parse_hwaccels(text: str) -> list[str]:
    """Parse ``ffmpeg -hwaccels``."""
    names = []
    started = False
    for line in text.splitlines():
        if line.strip().endswith(":"):
            started = True
            continue
        if started and line.strip():
            names.append(line.strip())
    return names


_PIXFMT_LINE = re.compile(r"^([I.][O.][H.][P.][B.])\s+(\S+)\s+(\d+)\s+(\d+)")


def parse_pix_fmts(text: str) -> list[PixelFormat]:
    """Parse ``ffmpeg -pix_fmts``."""
    fmts = []
    for line in _body_after_legend(text):
        if m := _PIXFMT_LINE.match(line):
            flags, name, comps, bpp = m.groups()
            fmts.append(PixelFormat(name, flags, int(comps), int(bpp)))
    return fmts


_HELP_HEADER = re.compile(
    r"^(Encoder|Decoder|Muxer|Demuxer|Filter|Bit stream filter)\s+(\S+?)(?:\s+\[(.*)\])?:?\s*$"
)
_HELP_KINDS = {
    "Encoder": "encoder",
    "Decoder": "decoder",
    "Muxer": "muxer",
    "Demuxer": "demuxer",
    "Filter": "filter",
    "Bit stream filter": "bsf",
}
_OPTION_LINE = re.compile(r"^\s+-?(\S+)\s+<([\w-]+)>\s+([A-Z.]{6,})(?:\s(.*))?$")
# Choice names can contain single spaces ("deep bass"); columns are 2+ spaces apart.
_CHOICE_LINE = re.compile(r"^\s+(\S.*?)(?:\s{2,}(\S+))?\s+([A-Z.]{6,})(?:\s(.*))?$")
_PAD_WORDS = ("dynamic", "none")
_DEFAULT_TAIL = re.compile(r"\s*\(default (.*)\)\s*$")
_RANGE_TAIL = re.compile(r"\s*\(from (\S+) to (\S+)\)\s*$")


def _split_option_help(text: str) -> tuple[str, float | None, float | None, str | None]:
    text = (text or "").strip()
    default = minimum = maximum = None
    if m := _DEFAULT_TAIL.search(text):
        default = m.group(1).strip()
        if len(default) >= 2 and default[0] == default[-1] == '"':
            default = default[1:-1]
        text = text[: m.start()]
    if m := _RANGE_TAIL.search(text):
        minimum, maximum = _parse_limit(m.group(1)), _parse_limit(m.group(2))
        text = text[: m.start()]
    return text.strip(), minimum, maximum, default


def parse_component_help(text: str) -> ComponentHelp:
    """Parse ``ffmpeg -h encoder=X`` (or decoder, muxer, demuxer, filter, bsf).

    Raises :class:`UnknownComponentError` when ffmpeg did not recognise the name.
    """
    lines = text.splitlines()
    header_index = next((i for i, ln in enumerate(lines) if _HELP_HEADER.match(ln)), None)
    if header_index is None:
        message = next((ln.strip() for ln in lines if ln.strip()), "empty output")
        raise UnknownComponentError(message)

    kind_word, name, long_name = _HELP_HEADER.match(lines[header_index]).groups()
    help_ = ComponentHelp(_HELP_KINDS[kind_word], name, long_name or "")

    group: OptionGroup | None = None
    option: OptionSpec | None = None
    description: list[str] = []
    last_key = ""
    for line in lines[header_index + 1 :]:
        if not line.strip():
            continue
        if line.rstrip().endswith("AVOptions:"):
            group = OptionGroup(line.strip()[: -len(":")])
            help_.groups.append(group)
            option = None
            continue
        if group is not None:
            if m := _OPTION_LINE.match(line):
                opt_name, opt_type, flags, rest = m.groups()
                text, lo, hi, default = _split_option_help(rest)
                option = OptionSpec(opt_name, opt_type, flags, text, lo, hi, default)
                group.options.append(option)
                continue
            if option is not None and (m := _CHOICE_LINE.match(line)):
                choice_name, value, _flags, choice_help = m.groups()
                option.choices.append(OptionChoice(choice_name, value, (choice_help or "").strip()))
                continue
            # Anything else ends the option block (e.g. a filter's trailing notes).
            group = None
            option = None
        m = re.match(r"^\s+#\d+:\s*(.*)$", line)
        if last_key in ("Inputs", "Outputs") and (m or line.strip().startswith(_PAD_WORDS)):
            pad = m.group(1).strip() if m else line.strip()
            help_.details[last_key] = "; ".join(filter(None, [help_.details[last_key], pad]))
            continue
        if m := re.match(r"^\s+([A-Z][\w /-]*?):\s*(.*?)\.?\s*$", line):
            last_key, value = m.groups()
            help_.details[last_key] = value
        elif not help_.groups:
            description.append(line.strip())
        else:
            help_.details.setdefault("Notes", "")
            help_.details["Notes"] = (help_.details["Notes"] + " " + line.strip()).strip()
    help_.description = " ".join(description)
    return help_


# --------------------------------------------------------------------------- #
# Capabilities of one install
# --------------------------------------------------------------------------- #

Runner = Callable[[list[str]], str]
"""Runs ``ffmpeg -hide_banner <args>`` for one install and returns its output."""


class Capabilities:
    """Everything one ffmpeg build supports, parsed from its own help output."""

    def __init__(self, run: Runner):
        self._run = run
        self._help: dict[tuple[str, str], ComponentHelp] = {}

    @cached_property
    def version(self) -> VersionInfo:
        return parse_version(self._run(["-version"]))

    @cached_property
    def encoders(self) -> list[CodecEntry]:
        return parse_codec_list(self._run(["-encoders"]))

    @cached_property
    def decoders(self) -> list[CodecEntry]:
        return parse_codec_list(self._run(["-decoders"]))

    @cached_property
    def muxers(self) -> list[FormatEntry]:
        return parse_format_list(self._run(["-muxers"]))

    @cached_property
    def demuxers(self) -> list[FormatEntry]:
        return parse_format_list(self._run(["-demuxers"]))

    @cached_property
    def filters(self) -> list[FilterEntry]:
        return parse_filter_list(self._run(["-filters"]))

    @cached_property
    def hwaccels(self) -> list[str]:
        return parse_hwaccels(self._run(["-hwaccels"]))

    @cached_property
    def pix_fmts(self) -> list[PixelFormat]:
        return parse_pix_fmts(self._run(["-pix_fmts"]))

    def encoders_for(self, media_type: str) -> list[CodecEntry]:
        return [e for e in self.encoders if e.media_type == media_type]

    def help(self, kind: str, name: str) -> ComponentHelp:
        """Option help for one component, e.g. ``help("encoder", "libx264")``."""
        key = (kind, name)
        if key not in self._help:
            self._help[key] = parse_component_help(self._run(["-h", f"{kind}={name}"]))
        return self._help[key]

    def encoder_help(self, name: str) -> ComponentHelp:
        return self.help("encoder", name)

    def muxer_help(self, name: str) -> ComponentHelp:
        return self.help("muxer", name)

    def filter_help(self, name: str) -> ComponentHelp:
        return self.help("filter", name)

    def prefetch_all(self, progress: Callable[[int, int], None] | None = None) -> None:
        """Read the help of every encoder, muxer and filter so later lookups are instant.

        Slow (hundreds of ffmpeg runs); call it from a background thread.
        Components ffmpeg refuses to describe are skipped.
        """
        todo = (
            [("encoder", e.name) for e in self.encoders]
            + [("muxer", m.names[0]) for m in self.muxers]
            + [("filter", f.name) for f in self.filters]
        )
        for i, (kind, name) in enumerate(todo, 1):
            try:
                self.help(kind, name)
            except UnknownComponentError:
                pass
            if progress:
                progress(i, len(todo))
