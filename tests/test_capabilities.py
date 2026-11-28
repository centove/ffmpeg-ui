import pytest

from ffmpeg_ui.core.capabilities import (
    Capabilities,
    UnknownComponentError,
    parse_codec_list,
    parse_component_help,
    parse_filter_list,
    parse_format_list,
    parse_hwaccels,
    parse_pix_fmts,
    parse_version,
)
from tests.conftest import FFMPEG_61, fixture_text


def test_version():
    v = parse_version(fixture_text("version.txt"))
    assert v.version == "6.1.1-3ubuntu5"
    assert v.enabled("libx264") and v.enabled("gpl")
    assert not v.enabled("nonfree")
    assert v.library_versions["libavcodec"] == "60.31.102"


def test_encoders():
    encoders = {e.name: e for e in parse_codec_list(fixture_text("encoders.txt"))}
    assert len(encoders) > 100
    x264 = encoders["libx264"]
    assert x264.media_type == "video" and x264.codec == "h264"
    assert x264.description.startswith("libx264 H.264")
    assert encoders["aac"].media_type == "audio" and encoders["aac"].codec == "aac"
    assert any(e.media_type == "subtitle" for e in encoders.values())
    # legend lines must not be parsed as entries
    assert "=" not in encoders


def test_decoders():
    decoders = parse_codec_list(fixture_text("decoders.txt"))
    assert any(d.name == "h264" for d in decoders)


def test_muxers_and_demuxers():
    muxers = {m.name: m for m in parse_format_list(fixture_text("muxers.txt"))}
    assert muxers["mp4"].can_mux and not muxers["mp4"].can_demux
    assert muxers["matroska"].description
    demuxers = parse_format_list(fixture_text("demuxers.txt"))
    mov = next(d for d in demuxers if "mp4" in d.names)
    assert mov.can_demux and mov.names[0] == "mov"


def test_filters():
    filters = {f.name: f for f in parse_filter_list(fixture_text("filters.txt"))}
    assert len(filters) > 300
    assert filters["scale"].media == "video" and filters["scale"].flags == "..C"
    assert filters["color"].is_source
    assert filters["nullsink"].is_sink
    assert filters["amix"].media == "dynamic"
    assert filters["volume"].media == "audio"


def test_hwaccels_and_pix_fmts():
    assert "vaapi" in parse_hwaccels(fixture_text("hwaccels.txt"))
    fmts = {p.name: p for p in parse_pix_fmts(fixture_text("pix_fmts.txt"))}
    assert fmts["yuv420p"].input and fmts["yuv420p"].output
    assert fmts["yuv420p"].bits_per_pixel == 12
    assert fmts["vaapi"].hardware


def test_encoder_help_libx264():
    h = parse_component_help(fixture_text("h_encoder_libx264.txt"))
    assert (h.kind, h.name) == ("encoder", "libx264")
    assert "yuv420p" in h.detail_list("Supported pixel formats")

    preset = h.option("preset")
    assert preset.type == "string" and preset.default == "medium"

    crf = h.option("crf")
    assert crf.type == "float" and crf.minimum == -1 and crf.maximum > 1e38
    assert crf.help == "Select the quality for constant quality mode"

    aq = h.option("aq-mode")
    assert aq.is_enum
    assert [(c.name, c.value) for c in aq.choices][:2] == [("none", "0"), ("variance", "1")]

    assert h.option("b-bias").minimum == -(2**31)
    assert h.option("psy").type == "boolean" and h.option("psy").default == "auto"
    assert "encoding" in crf.flag_names and "video" in crf.flag_names


def test_encoder_help_audio():
    aac = parse_component_help(fixture_text("h_encoder_aac.txt"))
    assert "48000" in aac.detail_list("Supported sample rates")
    coder = aac.option("aac_coder")
    assert coder.default == "twoloop" and coder.has_range
    assert [c.name for c in coder.choices] == ["anmr", "twoloop", "fast"]

    opus = parse_component_help(fixture_text("h_encoder_libopus.txt"))
    assert opus.option("frame_duration").minimum == 2.5


def test_muxer_help_flags_option():
    mp4 = parse_component_help(fixture_text("h_muxer_mp4.txt"))
    assert mp4.details["Default video codec"] == "h264"
    assert mp4.details["Common extensions"] == "mp4"
    movflags = mp4.option("movflags")
    assert movflags.is_flags and not movflags.is_enum
    faststart = next(c for c in movflags.choices if c.name == "faststart")
    assert faststart.value is None and "moov" in faststart.help


def test_filter_help():
    scale = parse_component_help(fixture_text("h_filter_scale.txt"))
    assert scale.kind == "filter"
    assert scale.description.startswith("Scale the input video")
    assert scale.details["Inputs"] == "default (video)"
    assert len(scale.groups) == 2  # scale options and SWScaler options
    assert scale.option("w").type == "string"
    assert scale.option("w").flags.startswith("..FV")

    amix = parse_component_help(fixture_text("h_filter_amix.txt"))
    assert amix.details["Inputs"].startswith("dynamic")
    assert amix.option("inputs").minimum == 1

    sink = parse_component_help(fixture_text("h_filter_nullsink.txt"))
    assert sink.details["Outputs"].startswith("none")


def test_demuxer_help_with_aliases():
    mov = parse_component_help(fixture_text("h_demuxer_mov.txt"))
    assert mov.name == "mov,mp4,m4a,3gp,3g2,mj2" and mov.long_name == "QuickTime / MOV"


def test_unknown_component():
    with pytest.raises(UnknownComponentError, match="nope"):
        parse_component_help(fixture_text("h_encoder_unknown.txt"))


def _fixture_runner(calls):
    files = {
        ("-version",): "version.txt",
        ("-encoders",): "encoders.txt",
        ("-muxers",): "muxers.txt",
        ("-filters",): "filters.txt",
        ("-h", "encoder=libx264"): "h_encoder_libx264.txt",
    }

    def run(args):
        calls.append(tuple(args))
        name = files.get(tuple(args))
        return (FFMPEG_61 / name).read_text() if name else "Unknown thing\n"

    return run


def test_capabilities_reads_lazily_and_once():
    calls = []
    caps = Capabilities(_fixture_runner(calls))
    assert calls == []
    assert caps.version.version.startswith("6.1")
    assert any(e.name == "libx264" for e in caps.encoders_for("video"))
    assert not any(e.name == "aac" for e in caps.encoders_for("video"))
    assert caps.encoder_help("libx264").option("crf")
    caps.encoder_help("libx264")
    _ = caps.encoders
    assert calls.count(("-h", "encoder=libx264")) == 1
    assert calls.count(("-encoders",)) == 1


def test_choice_names_with_spaces():
    h = parse_component_help(fixture_text("h_filter_afireqsrc.txt"))
    preset = h.option("preset")
    names = {c.name: c.value for c in preset.choices}
    assert names["deep bass"] == "6" and names["vocal booster"] == "17"
    assert names["r&b"] == "15"
    assert h.option("p") is not None  # the option after the choices is still parsed


@pytest.mark.parametrize(
    "line",
    [
        " T.C scale             V->V       Scale the input video.",  # 6.x style
        " T.C. scale             V->V       Scale the input video.",  # wider flag column
        " TSC  scale             V->V       Scale the input video.",
    ],
)
def test_filter_line_variants(line):
    legend = "Filters:\n  T.. = Timeline support\n  A = Audio input/output\n"
    (f,) = parse_filter_list(legend + line + "\n")
    assert f.name == "scale" and f.media == "video" and f.timeline and f.commands
