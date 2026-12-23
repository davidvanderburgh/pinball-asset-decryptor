"""PAD-2280: a running Extract tells the tabs about its files, maker by maker."""
import hashlib
import os
import struct
import zipfile

import pytest

from pinball_decryptor.core.checksums import read_baseline_any
from pinball_decryptor.core.extract_feed import (MARKER, NO_FEED, ExtractFeed,
                                                 active_feed)


@pytest.fixture
def feed(tmp_path):
    f = ExtractFeed(str(tmp_path / "out"))
    f.begin()
    yield f
    f.finish(True)


def _landed(feed, kind):
    feed.settle()
    return {r.rel for r in feed.rows(kind) if not r.waiting}


@pytest.mark.parametrize("maker", ["ap", "spooky"])
def test_a_zip_lists_its_sounds_first_and_lands_each(tmp_path, feed, maker):
    import importlib
    formats = importlib.import_module(
        "pinball_decryptor.plugins.%s.formats" % maker)
    src = tmp_path / "game.zip"
    with zipfile.ZipFile(src, "w") as z:
        for name in ("a.wav", "b.wav", "c.ogv", "d.png"):
            z.writestr("assets/" + name, name)
    listed = []

    def progress(done, _total, _name):
        listed.append(len(feed.rows("audio")))

    formats.extract_zip(str(src), feed.folder, progress_cb=progress, feed=feed)
    assert listed[0] == 2                    # both known at the first file
    assert "audio" in feed.open_kinds() and "video" in feed.open_kinds()
    assert _landed(feed, "audio") == {"assets/a.wav", "assets/b.wav"}


def _sample(payload):
    """The smallest imported sound the converter reads (see its own tests)."""
    from tests.test_bof_source_converter import _build_audio_sample
    return _build_audio_sample(payload)


def test_jjp_baseline_keeps_the_landing_checksums(tmp_path, feed):
    """The decrypt worker's list and landing lines, then the baseline."""
    from pinball_decryptor.plugins.jjp.pipeline import StandaloneDecryptPipeline
    logs = []
    p = StandaloneDecryptPipeline("x.iso", feed.folder, None,
                                  lambda *a: logs.append(a), lambda *a: None,
                                  lambda *a: None, lambda *a: None)
    assert p.feed is NO_FEED
    p.set_feed(feed)
    with open(os.path.join(feed.folder, ".extract_plan.txt"), "w") as f:
        f.write("sound/a.wav\nsound/b.wav\ngraphics/c.png\n")
    p._read_plan(p._decrypt_feed())
    assert not os.path.exists(os.path.join(feed.folder, ".extract_plan.txt"))
    assert {r.rel for r in feed.rows("audio")} == {"sound/a.wav", "sound/b.wav"}
    assert feed.open_kinds() == ["audio"]
    os.makedirs(os.path.join(feed.folder, "sound"))
    with open(os.path.join(feed.folder, "sound", "a.wav"), "wb") as f:
        f.write(b"one")
    md5 = hashlib.md5(b"one").hexdigest()
    feed.landed("sound/a.wav", final=True, md5=md5)
    feed.settle()
    assert read_baseline_any(feed.folder) == {"sound/a.wav": md5}
    os.makedirs(os.path.join(feed.folder, ".orig.prev"))
    with open(os.path.join(feed.folder, ".orig.prev", "old.wav"), "w") as f:
        f.write("old")
    os.makedirs(os.path.join(feed.folder, "graphics"))
    with open(os.path.join(feed.folder, "graphics", "c.png"), "wb") as f:
        f.write(b"png")
    p._generate_checksums()
    text = open(os.path.join(feed.folder, ".checksums.md5")).read()
    assert set(text.splitlines()) == {
        "%s  ./sound/a.wav" % md5,
        "%s  ./graphics/c.png" % hashlib.md5(b"png").hexdigest()}
    assert not os.path.exists(os.path.join(feed.folder, ".checksums.md5.part"))
    assert {r.rel for r in feed.rows("audio")} == {"sound/a.wav"}  # b never came
    assert "images" in feed.open_kinds()


def test_jjp_with_the_whole_file_system_opens_at_the_end(tmp_path, feed):
    from pinball_decryptor.plugins.jjp.pipeline import StandaloneDecryptPipeline
    p = StandaloneDecryptPipeline("x.iso", feed.folder, None,
                                  *[lambda *a: None] * 4,
                                  full_dump=True)
    p.set_feed(feed)
    assert p._decrypt_feed() is NO_FEED


def test_jjp_worker_script_still_compiles():
    from pinball_decryptor.plugins.jjp import pipeline as J
    import re
    names = set(re.findall(r"(?<!\{)\{([a-z_]+)\}(?!\})", J._DECRYPT_SCRIPT))
    assert "tell_files" in names
    text = J._DECRYPT_SCRIPT.format(**{n: "()" for n in names})
    compile(text.replace("= ()", "= None"), "worker", "exec")


def test_bof_lists_sounds_before_converting_and_jumps_the_queue(tmp_path, feed):
    from pinball_decryptor.plugins.bof import qoa_codec, source_converter as sc
    pck = os.path.join(feed.folder, "pck")
    imported = os.path.join(pck, ".godot", "imported")
    os.makedirs(imported)
    qoa = qoa_codec.encode(struct.pack("<4410h", *range(4410)), 1, 44100)
    names = ["one", "two", "three"]
    for i, n in enumerate(names):
        with open(os.path.join(imported, "%s.wav-%s.sample" % (
                n, ("%x" % (i + 10)) * 32)), "wb") as f:
            f.write(_sample(qoa))
    rels = {}
    landed = []
    real = feed.landed

    def spy(rel, final=False, md5=None):
        landed.append(rel)
        real(rel, final, md5)

    feed.landed = spy
    real_expect = feed.expect

    def expect(kind, rows):
        real_expect(kind, rows)
        for rel, seconds, _b in rows:
            rels[os.path.basename(rel).split("-")[0]] = rel
            assert abs(seconds - 0.1) < 0.001
        assert feed.want(rels["three"])      # Play pressed on the last one

    feed.expect = expect
    sub = "pck/" + sc.EDITABLE_DIR_NAME
    stats = sc.convert_imported_tree(pck, os.path.join(feed.folder, sub),
                                     feed=feed, feed_sub=sub)
    assert stats["success"] == 3 and not stats["failed"]
    assert landed[0] == rels["three"] and set(landed) == set(rels.values())
    assert _landed(feed, "audio") == set(rels.values())
    assert not [f for _d, _s, fs in os.walk(feed.folder) for f in fs
                if f.endswith(".part")]


def test_spooky_games_with_converted_assets_open_at_the_end(tmp_path, feed):
    from types import SimpleNamespace
    from pinball_decryptor.plugins.spooky import pipeline as S
    from pinball_decryptor.plugins.spooky.games import UNITY_GAMES
    p = S.ExtractPipeline.__new__(S.ExtractPipeline)
    p.feed, p.videos_only, p.convert_vids = feed, False, False
    p.game_file = SimpleNamespace(game_name=sorted(UNITY_GAMES)[0])
    assert p._archive_feed() is NO_FEED
    p.game_file = SimpleNamespace(game_name="Some P-ROC game")
    assert p._archive_feed() is feed


def test_every_makers_extract_takes_a_feed():
    """The app gives a feed to whatever has ``set_feed``."""
    from pinball_decryptor.core.extract_feed import HasFeed
    from pinball_decryptor.core.pipeline_base import BasePipeline
    from pinball_decryptor.plugins.bof.pipeline import DecryptPipeline as Bof
    from pinball_decryptor.plugins.jjp.manufacturer import _ExtractWrapper
    from pinball_decryptor.plugins.spooky.pipeline import ExtractPipeline
    assert issubclass(Bof, HasFeed) and issubclass(_ExtractWrapper, HasFeed)
    assert issubclass(ExtractPipeline, BasePipeline)
    assert callable(BasePipeline.set_feed)


def test_the_marker_goes_with_a_finished_run(tmp_path):
    f = ExtractFeed(str(tmp_path / "o"))
    f.begin()
    assert active_feed(f.folder) is f
    with open(os.path.join(f.folder, ".checksums.md5"), "w") as out:
        out.write("")
    f.finish(True)
    assert active_feed(f.folder) is None
    assert not os.path.exists(os.path.join(f.folder, MARKER))
