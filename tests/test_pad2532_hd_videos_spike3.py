"""PAD-2532: "Sharper picture" for Spike 3 games.

The emulator's half is ``tools/spike3_emu/s3vidhost.py``: the game sends
packets, not a file and a time, and a frame sits in whichever slot was free, so
the copy's frames have to find both.  The app's half reads a card that is
locked, and one whose replaced clips are patches."""

import os
import shutil
import struct
import subprocess
import sys
import time

import pytest

from pinball_decryptor.core import hd_videos

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
EMU = os.path.join(ROOT, "tools", "spike3_emu")
if not os.path.isdir(EMU):
    pytest.skip("rig not present", allow_module_level=True)
sys.path.insert(0, EMU)

import s3vidhost as host  # noqa: E402

hdvideo = host.hdvideo
FFMPEG = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                            reason="needs ffmpeg")
W, H, N = 160, 90, 20


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    path = tmp_path / "store"
    monkeypatch.setenv("PAD_HD_VIDEOS", str(path))
    return path


@pytest.fixture
def mod():
    return hd_videos.rules(RIG)


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


# -- the block both sides share ---------------------------------------------
def test_sixteen_slots_fit_where_both_sides_look():
    assert host.P_SLOTS == 16
    assert "-DPADVID_SLOTS=16" in read("tools", "spike3_emu", "s3build.sh")
    lay = hdvideo.layout(host.P_SLOTS)
    cells = [lay.cell(t, c, k) for t in (lay.nat, lay.hd, lay.w, lay.h)
             for c in range(hdvideo.CHANNELS) for k in range(host.P_SLOTS)]
    assert len(set(cells)) == len(cells)
    assert min(cells) >= 16 and max(cells) + 4 <= hdvideo.HDR == lay.frame(0, 0)
    last = lay.frame(hdvideo.CHANNELS - 1, host.P_SLOTS - 1)
    assert last + hdvideo.SLOT_BYTES == lay.total


def test_spike_2_keeps_its_own_layout():
    lay = hdvideo.layout(hdvideo.SLOTS)
    assert lay.h == hdvideo.OFF_H and lay.hd == hdvideo.OFF_HD


# -- a stream of the game, with its copy ------------------------------------
def _video(path, w, h, n=N, src="testsrc", like=None):
    inp = (["-i", like, "-vf", "scale=%d:%d" % (w, h)] if like else
           ["-f", "lavfi", "-i", "%s=s=%dx%d:r=30" % (src, w, h)])
    subprocess.run(["ffmpeg", "-v", "error", "-y"] + inp + [
        "-frames:v", str(n), "-pix_fmt", "yuv420p", "-c:v", "libx264",
        "-bf", "0", "-g", "5", str(path)], check=True)
    return str(path)


def _decoded(path, w, h):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo",
                          "-pix_fmt", "yuv420p", "pipe:1"],
                         stdout=subprocess.PIPE, check=True).stdout
    size = w * h * 3 // 2
    return [raw[i:i + size] for i in range(0, len(raw), size)]


class Game:
    """The ring's side of the host: packets go in, and each frame lands in the
    slot *pick* names."""

    def __init__(self, tmp_path, monkeypatch, frames=N):
        monkeypatch.setattr(hdvideo, "SLOT_BYTES", W * 2 * H * 2 * 3 // 2)
        self.clip = _video(tmp_path / "clip.mp4", W, H)
        self.dir = str(tmp_path / "store")
        self.copy = os.path.join(self.dir, hdvideo.name(hdvideo.key(self.clip), 2160))
        os.makedirs(os.path.dirname(self.copy))
        _video(self.copy, W * 2, H * 2, frames, like=self.clip)
        self.want = _decoded(self.copy, W * 2, H * 2)
        self.said = []
        self.hd = host.Hd(str(tmp_path / "block"), 2160, self.dir, self.said.append)
        at, sizes, self.keys = host.qt_samples(self.clip)
        with open(self.clip, "rb") as f:
            f.seek(at)
            self.packets = [f.read(n) for n in sizes]

    def play(self, run, order, base=0, pick=lambda n: n * 7 % 16):
        """Send the packets *order*; ``{ring frame: the copy's frame}``."""
        lay, got = self.hd.lay, {}
        for i, p in enumerate(order):
            run.packet(self.packets[p], p % 5 == 0, 0)
        for i in range(len(order)):
            n, k = base + i, pick(base + i)
            run.filling(k)
            run.filled(n, k)
            end = time.time() + 8
            while time.time() < end and self.hd.get(lay.hd, 0, k) != run.id(n):
                if run.ident and not run.is_alive():
                    break
                time.sleep(0.002)
            if self.hd.get(lay.hd, 0, k) == run.id(n):
                off = lay.frame(0, k)
                got[n] = bytes(self.hd.m[off:off + len(self.want[0])])
        run.cancel()
        run.join(10)
        assert not run.is_alive()
        return got


@pytest.fixture
def game(tmp_path, monkeypatch):
    g = Game(tmp_path, monkeypatch)
    yield g
    g.hd.m.close()


@FFMPEG
def test_each_frame_finds_the_slot_the_ring_put_it_in(game):
    for _again in range(2):                 # the second time from the kept first frames
        got = game.play(game.hd.begin(0, game.clip, 0), range(N))
        assert sorted(got) == list(range(N))
        assert all(got[n] == game.want[n] for n in got)
    assert game.hd.head(game.copy)


@FFMPEG
def test_a_flush_starts_the_copy_where_the_game_jumped_to(game):
    got = game.play(game.hd.begin(0, game.clip, 31), range(10, N), base=31)
    assert sorted(got) == list(range(31, 41))
    assert all(got[n] == game.want[n - 21] for n in got)


@FFMPEG
def test_packets_out_of_the_clips_order_end_the_copy(game):
    """The game skipped ahead without a flush: its own frames from there on."""
    got = game.play(game.hd.begin(0, game.clip, 0), [0, 1, 2, 3, 10, 11, 12])
    assert sorted(got) == [0, 1, 2, 3]
    assert all(got[n] == game.want[n] for n in got)


@FFMPEG
def test_a_packet_the_clip_does_not_have_shows_no_copy(game):
    game.packets[0] = b"x" * len(game.packets[0])
    assert game.play(game.hd.begin(0, game.clip, 0), range(5)) == {}
    assert "cannot tell where" in game.said[-1]


@FFMPEG
@pytest.mark.parametrize("frames, shown", [(N - 1, N - 1), (N - 2, 0)])
def test_a_copy_may_be_one_frame_short(tmp_path, monkeypatch, frames, shown):
    g = Game(tmp_path, monkeypatch, frames)
    assert len(g.play(g.hd.begin(0, g.clip, 0), range(N))) == shown
    g.hd.m.close()


def test_a_clip_with_no_copy_or_no_name_says_nothing(tmp_path):
    said = []
    hd = host.Hd(str(tmp_path / "block"), 2160, str(tmp_path / "store"), said.append)
    (tmp_path / "clip").write_bytes(b"clip")
    for path in (str(tmp_path / "clip"), None):
        run = hd.begin(0, path, 0)
        run.packet(b"packet", True, 0)
        if run.ident:
            run.join(10)
        assert not run.is_alive() and not run.shown
    assert said == []
    hd.m.close()


# -- the sizes ---------------------------------------------------------------
def test_1080p_is_no_bigger_than_a_spike_3_screen(tmp_path):
    """One setting for all games: with 1080p saved a Spike 3 game is as with Off."""
    conf = tmp_path / "hdvideo.conf"

    def asked(size, fb):
        hdvideo.save(str(conf), size, str(tmp_path / "s"))
        out = subprocess.run([sys.executable, os.path.join(RIG, "hdvideo.py"),
                              "--fb", fb, "--conf", str(conf)],
                             stdout=subprocess.PIPE, check=True, text=True).stdout
        return float((out.split() + ["0"])[1])
    assert asked(2160, "1920x1080") == 2
    assert asked(1080, "1920x1080") == 1
    assert asked(1080, "1360x768") > 1
    # 1: nothing is drawn bigger and no copy is looked for
    assert "0:*|*:1|*:1.000000) ;;" in read("tools", "spike3_emu", "s3run.sh")


def test_copies_of_a_spike_3_card_are_twice_the_clip(mod):
    clip = hd_videos.Clip("/a", "", "a" * 32, 1920, 1080, 30, 30.0)
    small = clip._replace(where="/b", key="b" * 32, width=480, height=320)
    fb = hd_videos.FB_SPIKE3
    assert mod.target(1920, 1080, 2160, fb[0]) == (3840, 2160)
    assert mod.target(480, 320, 2160, fb[0]) == (960, 640)
    assert hd_videos.wanted(mod, [clip, small], 2160, fb) == [clip, small]
    assert hd_videos.wanted(mod, [clip, small], 1080, fb) == []


# -- the card ----------------------------------------------------------------
class Reader:
    """A card's games volume: ``{path: bytes}``."""

    def __init__(self, files):
        self.files = files

    def read_range(self, node, off, n):
        return self.files[node["path"]][off:off + n]


@pytest.fixture
def card(tmp_path, monkeypatch, mod):
    from pinball_decryptor.plugins.stern import engine
    path = tmp_path / "card.raw"
    path.write_bytes(b"card")
    monkeypatch.setattr(engine, "_spike3_card", lambda image: True)
    return str(path)


def test_a_locked_card_is_said_and_never_kept(card, mod, monkeypatch, store):
    from pinball_decryptor.plugins.stern import engine
    from pinball_decryptor.plugins.stern.spike3_keys import Spike3KeyError

    def locked(image):
        raise Spike3KeyError("no key")
    monkeypatch.setattr(engine, "open_card_reader", locked)
    with pytest.raises(hd_videos.Locked):
        hd_videos.clips(mod, card)
    assert not os.path.exists(os.path.join(store, hd_videos.INDEX))


def test_a_card_that_would_not_read_is_never_kept(card, mod, monkeypatch, store):
    from pinball_decryptor.plugins.stern import engine
    monkeypatch.setattr(engine, "open_card_reader",
                        lambda image: (open(image, "rb"), Reader({})))

    def broken(reader, cancel):
        raise OSError("bad block")
    monkeypatch.setattr(engine, "find_card_videos", broken)
    with pytest.raises(OSError):
        hd_videos.clips(mod, card)
    assert not os.path.exists(os.path.join(store, hd_videos.INDEX))


def test_a_spike_3_sets_files_are_read_from_its_list(tmp_path):
    (tmp_path / "patches").write_text(
        "games/a.asset|whole|0.bin\ngames/b.asset|ranges|1.bin\ngames/c|other|2.bin\n",
        encoding="utf-8")
    assert hd_videos._replaced_files(str(tmp_path)) == [
        ("/games/a.asset", os.path.join(str(tmp_path), "0.bin")),
        ("/games/b.asset", hd_videos.RANGES + os.path.join(str(tmp_path), "1.bin"))]


def test_changed_ranges_are_laid_over_the_cards_file(tmp_path):
    from pinball_decryptor.plugins.stern.spike3_write import RANGE_REC
    body = bytes(range(100))
    path = tmp_path / "r"
    path.write_bytes(struct.pack(RANGE_REC, 10, 5) + b"AAAAA"
                     + struct.pack(RANGE_REC, 98, 2) + b"ZZ")
    runs = hd_videos._runs(str(path))
    want = bytearray(body)
    want[10:15], want[98:] = b"AAAAA", b"ZZ"
    f = hd_videos._ChangedFile(*_node_of(body), runs)
    assert f.read() == bytes(want)
    for at, n in ((0, 12), (12, 2), (14, 40), (97, 9)):
        f.seek(at)
        assert f.read(n) == bytes(want[at:at + n])


def _node_of(body):
    node = {"path": "/x", "size": len(body)}
    return Reader({"/x": body}), node
