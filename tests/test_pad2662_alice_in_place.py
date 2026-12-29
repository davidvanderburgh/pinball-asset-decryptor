"""Alice's Extract reads the stick in place and converts clips side by side
(PAD-2662)."""
import io
import os
import subprocess
import threading
import time

import pytest

from pinball_decryptor.core import clonezilla_image
from pinball_decryptor.core.partclone import ReadAhead
from pinball_decryptor.plugins.dp import aaiw, cdmd
from tests import _backup_fake as fake
from tests.test_pad2426_backups import cache, ext4  # noqa: F401


# ---- the read-ahead -----------------------------------------------------------

def test_read_ahead_gives_the_same_bytes():
    data = os.urandom(100_003)
    with ReadAhead(io.BytesIO(data), piece=1000, ahead=3) as f:
        got = b""
        while part := f.read(777):
            got += part
        assert got == data and f.read(10) == b""


def test_read_ahead_hands_on_an_error_in_its_place():
    class Bad(io.RawIOBase):
        left = [b"one", b"two"]

        def read(self, n=-1):
            if self.left:
                return self.left.pop(0)
            raise OSError("drive gone")

    f = ReadAhead(Bad())
    assert f.read(3) + f.read(3) == b"onetwo"
    for _ in range(2):
        with pytest.raises(OSError, match="drive gone"):
            f.read(3)
    f.close()


def test_read_ahead_stops_when_closed_early():
    class Endless(io.RawIOBase):
        def read(self, n=-1):
            return b"x" * n

    f = ReadAhead(Endless(), piece=10, ahead=2)
    f.read(5)
    f.close()
    assert not f._thread.is_alive()


# ---- the extract --------------------------------------------------------------

class NoWsl:
    def check_available(self):
        return False, "no WSL"


@pytest.fixture
def stick(tmp_path, monkeypatch, ext4):  # noqa: F811
    """A stick whose backup holds the little test filesystem; /game stands in
    for the game's folder."""
    import zstandard
    z = zstandard.compress(fake.partclone(ext4))
    path = tmp_path / "AAIW_1.05_full_image.img"
    path.write_bytes(fake.mbr([(0x0C, 64, bytes(4096)), (0x83, 128, ext4)]))

    class Files:
        def __init__(self, *a):
            pass

        def names(self):
            return [("/pinball-image/sda2.ext4-ptcl-img.zst", len(z))]

        def session(self):
            return io.BytesIO(z), lambda name: io.BytesIO(z)

    monkeypatch.setattr(clonezilla_image, "_ExtFiles", Files)
    monkeypatch.setitem(aaiw.GAME_DB["aaiw"], "asset_subtree", "/game")
    monkeypatch.setattr(aaiw, "KEPT", ("game/text/readme.txt", "opt/none"))
    return str(path)


def test_files_come_out_without_wsl_or_scratch_left(tmp_path, stick, cache):  # noqa: F811
    out = tmp_path / "out"
    (out / "text").mkdir(parents=True)
    (out / "text" / "stale.mp4").write_bytes(b"old")
    (out / "mine.txt").write_bytes(b"keep")
    seen = []
    n = aaiw.extract(stick, str(out), NoWsl(),
                     progress_cb=lambda c, t, d="": seen.append((c, t)))
    with clonezilla_image.BackupImage(stick) as img:
        part = img.partitions()[2].index
        want = img.extract_tree(part, "/game", str(tmp_path / "want"), top_name=".")[0]
    for d, _s, fs in os.walk(tmp_path / "want"):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), tmp_path / "want")
            assert (out / rel).read_bytes() == (tmp_path / "want" / rel).read_bytes()
    assert (out / "game" / "text" / "readme.txt").exists(), "the kept files too"
    assert n == want + 2                        # + the kept file and mine.txt
    assert not (out / "text" / "stale.mp4").exists()
    assert (out / "mine.txt").read_bytes() == b"keep"
    assert [c for c, _t in seen] == sorted(c for c, _t in seen)
    assert seen[-1] == (100, 100)
    assert not list(cache.rglob("*.img"))


def test_a_cancel_never_falls_back_to_wsl(tmp_path, stick, monkeypatch):
    monkeypatch.setattr(aaiw, "_extract_via_wsl", lambda *a: pytest.fail("ran WSL"))
    with pytest.raises(RuntimeError, match="Canceled"):
        aaiw.extract(stick, str(tmp_path / "out"), NoWsl(), cancel_cb=lambda: True)


def test_an_unreadable_image_goes_to_wsl_if_there_is_one(tmp_path, monkeypatch):
    bad = tmp_path / "bad.img"
    bad.write_bytes(fake.mbr([(0x0C, 64, bytes(4096))]))
    with pytest.raises(RuntimeError, match="not an AAIW"):
        aaiw.extract(str(bad), str(tmp_path / "out"), NoWsl())

    class Wsl:
        def check_available(self):
            return True, ""

    monkeypatch.setattr(aaiw, "_extract_via_wsl", lambda *a: 7)
    assert aaiw.extract(str(bad), str(tmp_path / "out"), Wsl()) == 7


# ---- the clips ----------------------------------------------------------------

@pytest.fixture
def clips(tmp_path, monkeypatch):
    for i in range(8):
        (tmp_path / ("c%d.mov" % i)).write_bytes(b"mov")
    monkeypatch.setattr(cdmd, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(aaiw, "_convert_workers", lambda: 4)
    return tmp_path


def _ffmpeg(monkeypatch, before=lambda src: None):
    def run(cmd, **_k):
        src = cmd[cmd.index("-i") + 1]
        before(src)
        bad = src.endswith("c3.mov")
        if not bad:
            with open(cmd[-1], "wb") as f:
                f.write(b"mp4")
        return subprocess.CompletedProcess(cmd, int(bad))
    monkeypatch.setattr(aaiw.subprocess, "run", run)


def test_clips_convert_side_by_side(clips, monkeypatch):
    together = threading.Barrier(4)             # breaks unless 4 run at once
    _ffmpeg(monkeypatch, lambda src: together.wait(20))
    seen, said = [], []
    got = aaiw.convert_movs_to_mp4(
        str(clips), log_cb=lambda t, lvl: said.append(t),
        progress_cb=lambda c, t, d: seen.append((c, t)))
    assert got == (7, 1)
    assert seen == [(i + 1, 8) for i in range(8)]
    assert "  Failed to convert c3.mov" in said
    assert [f for f in os.listdir(clips) if f.endswith(".mov")] == ["c3.mov"]


def test_a_cancel_leaves_the_rest_of_the_clips(clips, monkeypatch):
    monkeypatch.setattr(aaiw, "_convert_workers", lambda: 1)
    _ffmpeg(monkeypatch, lambda src: time.sleep(0.05))
    ok, fail = aaiw.convert_movs_to_mp4(str(clips), cancel_cb=lambda: True)
    left = [f for f in os.listdir(clips) if f.endswith(".mov")]
    assert ok + fail < 8 and len(left) == 8 - ok
