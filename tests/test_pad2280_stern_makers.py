"""PAD-2280: Spike 1, SAM and Spike 3 list a card's files before writing them."""
import os

import pytest

from pinball_decryptor.core.extract_feed import ExtractFeed
from pinball_decryptor.plugins.stern import spike1, spike3_extract, spike3_godot
from pinball_decryptor.plugins.stern import sam_audio, spike3_requests
from pinball_decryptor.plugins.stern.formats import spike1_linux_partitions
from tests import synthetic
from tests import test_pad1244_spike3_sound_names as S3N
from tests.test_spike3_sound import MAIN, _FakeReader, _files, _pipe
from tests.test_stern_sam_audio import sam_file  # noqa: F401  (a fixture)


class Seen(ExtractFeed):
    """A feed that notes the order things reach it, and takes one Play."""

    def __init__(self, folder, play=None):
        super().__init__(folder)
        self.log, self.play = [], play

    def expect(self, kind, rows):
        super().expect(kind, rows)
        self.log.append(("expect", kind, len(list(rows))))
        if self.play and self.row(self.play):
            self.want(self.play)

    def kind_done(self, kind):
        super().kind_done(kind)
        self.log.append(("done", kind))

    def landed(self, rel, final=False, md5=None):
        assert os.path.isfile(os.path.join(self.folder, *rel.split("/")))
        super().landed(rel, final, md5)
        self.log.append(("landed", rel))

    def order(self, kind="landed"):
        return [e[1] for e in self.log if e[0] == kind]


def _no_parts(folder):
    return not [f for _r, _d, fs in os.walk(folder) for f in fs
                if f.endswith(".part")]


def test_spike1_lists_sounds_then_draws_pictures_then_writes_sounds(tmp_path):
    card = str(tmp_path / "s.iso")
    synthetic.make_spike1_card(card)
    out = str(tmp_path / "out")
    os.makedirs(out)
    feed = Seen(out, play="audio/idx0001-t2.wav")
    phases = []
    res = spike1.extract_all(card, spike1_linux_partitions(card), out,
                             phase=phases.append, feed=feed)
    feed.finish(True)
    assert res["tracks"] == 3
    steps = [e for e in feed.log if e[0] != "landed"]
    assert steps == [("done", "text"), ("expect", "audio", 3),
                     ("done", "images")]
    sounds = [r for r in feed.order() if r.startswith("audio/")]
    assert sounds == ["audio/idx0001-t2.wav", "audio/idx0000.wav",
                      "audio/idx0001.wav"]              # the played one first
    assert phases[-2:] == [2, 3] and _no_parts(out)
    row = feed.row("audio/idx0000.wav")
    assert row.duration == pytest.approx(100 / 44100.0)


def test_sam_lists_its_sounds_before_the_first(sam_file, tmp_path):  # noqa: F811
    path, _data, _pcms = sam_file
    out = str(tmp_path / "sam")
    feed = Seen(out, play="audio/idx0007.wav")
    sam_audio.extract_all(path, out, feed=feed)
    feed.finish(True)
    assert feed.log[0][:2] == ("expect", "audio")
    assert feed.log[0][2] == len(feed.order()) >= 20
    assert feed.order()[0] == "audio/idx0007.wav"
    assert not any(r.waiting for r in feed.rows("audio"))


def _s3(tmp_path, files, play=None):
    out = tmp_path / "s3"
    out.mkdir()
    p, logs = _pipe(spike3_extract.Spike3ExtractPipeline, out,
                    {"video": False, "images": False, "scenes": False})
    feed = Seen(str(out), play=play)
    p.set_feed(feed)
    feed.begin()
    return p, feed, logs, _FakeReader(files), out


def test_spike3_lists_every_container_and_plays_on_demand(tmp_path):
    play = "audio_spike_menu/idx0001.wav"
    p, feed, _logs, reader, out = _s3(tmp_path, _files(tmp_path, bad=True), play)
    counts = p._extract_project(reader)
    feed.finish(True)
    assert feed.log[0] == ("expect", "audio", 4)
    assert feed.order()[0] == play and len(feed.order()) == 4
    assert counts["audio"] == 4 and _no_parts(str(out))


def test_spike3_sounds_are_listed_under_their_final_names(tmp_path, monkeypatch):
    img = S3N.build_image(str(tmp_path / "image.bin"))
    old = tmp_path / "s3" / "audio"
    p, feed, logs, reader, out = _s3(tmp_path, [(MAIN, img)])
    old.mkdir()
    (old / "idx0099 - OLD.wav").write_bytes(b"x")
    monkeypatch.setattr(spike3_extract, "_node_at", lambda r, path: {"p": path})
    reader.read_file_bytes = lambda node: S3N.build_game()
    p._extract_project(reader)
    feed.finish(True)
    names = {r.rel for r in feed.rows("audio")}
    assert {"audio/idx0000 - SE FX ALPHA.wav", "audio/idx0001.wav",
            "audio/idx0004 - SE VO BRAVO.wav"} <= names
    assert {"audio/" + f for f in os.listdir(old)} == names
    assert (out / "sound_requests.tsv").exists()
    assert any("Named 2 sounds" in m for _l, m in logs)
    # what the released way of doing it (write, then rename) gives
    from pinball_decryptor.plugins.stern import spike3_sound
    ref = tmp_path / "ref"
    spike3_sound.decode_container(img, str(ref / "audio"))
    spike3_requests.map_sounds(S3N.build_game(), img, str(ref),
                               audio_dir=str(ref / "audio"))
    for fn in os.listdir(ref / "audio"):
        assert (ref / "audio" / fn).read_bytes() == (old / fn).read_bytes()
    assert ((ref / "sound_requests.tsv").read_bytes()
            == (out / "sound_requests.tsv").read_bytes())


def test_godot_clips_are_listed_and_come_before_pictures(tmp_path, monkeypatch):
    class E:
        def __init__(self, path, data):
            self.path, self.offset, self.size = path, len(blob), len(data)
            blob.extend(data)

    blob = bytearray(b"GDPC")
    entries = [E("a/one.ogv", b"1" * 9), E("a/two.ogv", b"2" * 7)]
    pack = type("P", (), {"entries": entries,
                          "by_path": {e.path: e for e in entries}})
    G = spike3_godot.G
    monkeypatch.setattr(G, "is_pack", lambda b: True)
    monkeypatch.setattr(G, "parse", lambda read: pack)
    monkeypatch.setattr(G, "readable", lambda e: True)
    monkeypatch.setattr(G, "texture_sources", lambda p, r: {})
    packs = [("/g/x.pck", lambda off, n: bytes(blob[off:off + n]))]
    rows = spike3_godot.clip_rows(packs)
    assert rows == [("video/godot/a/one.ogv", 0.0, 9),
                    ("video/godot/a/two.ogv", 0.0, 7)]
    feed = Seen(str(tmp_path), play="video/godot/a/two.ogv")
    feed.begin()
    feed.expect("video", rows)
    assert spike3_godot.extract_packs(packs, str(tmp_path), feed=feed) == (0, 2)
    feed.finish(True)
    assert feed.order() == ["video/godot/a/two.ogv", "video/godot/a/one.ogv"]
    assert (tmp_path / "video/godot/a/two.ogv").read_bytes() == b"2" * 7
