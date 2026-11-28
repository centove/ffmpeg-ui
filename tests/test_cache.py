from ffmpeg_ui.core.binaries import FFmpegInstall
from ffmpeg_ui.core.cache import OutputCache, capabilities_for
from tests.conftest import requires_ffmpeg


class CountingInstall(FFmpegInstall):
    calls = 0

    def run_ffmpeg(self, args, timeout=30):
        type(self).calls += 1
        return "out:" + " ".join(args)


def test_cache_runs_each_command_once_and_persists(tmp_path):
    ffmpeg = tmp_path / "ffmpeg"
    ffmpeg.write_text("x")
    install = CountingInstall(ffmpeg)
    cache = OutputCache(install, tmp_path / "cache")
    assert cache.run(["-encoders"]) == "out:-encoders"
    assert cache.run(["-encoders"]) == "out:-encoders"
    assert CountingInstall.calls == 1

    # A new cache object for the same build reads from disk.
    assert OutputCache(install, tmp_path / "cache").run(["-encoders"]) == "out:-encoders"
    assert CountingInstall.calls == 1
    assert (cache.dir / "install.json").is_file()

    cache.clear()
    assert not cache.dir.exists()


def test_each_build_gets_its_own_cache(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("a")
    b.write_text("bb")
    root = tmp_path / "cache"
    assert OutputCache(FFmpegInstall(a), root).dir != OutputCache(FFmpegInstall(b), root).dir


@requires_ffmpeg
def test_capabilities_from_real_ffmpeg(system_install, tmp_path):
    caps = capabilities_for(system_install, tmp_path)
    assert any(e.name == "aac" for e in caps.encoders)
    assert caps.encoder_help("aac").options
    assert any(f.name == "scale" for f in caps.filters)
