"""PAD-2426: the Partitions tab on the makers beside Stern."""
import os
import threading
import time

import pytest

from tests import _backup_fake as fake
from tests import test_pad2426_backups as backups
from tests.webui_harness import web_app

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture(scope="module")
def ext4():
    return fake.mini_ext4()


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PAYLOAD_DIR", str(tmp_path / "cache" / "payloads"))
    monkeypatch.setenv("PAD_CARD_EDITS_FILE", str(tmp_path / "card_edits.json"))
    return tmp_path / "cache" / "partitions"


@pytest.fixture
def iso(tmp_path, ext4):
    return backups._pack(tmp_path, backups._backup_files(ext4, "split gz"), "iso")


def _state(w):
    return w.state("partitions")


def _until(w, cond, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond(_state(w)):
            return _state(w)
        time.sleep(0.02)
    raise AssertionError("never came true: %r" % _state(w))


def _names(s):
    return {r["name"] for r in s["rows"]}


def test_a_jjp_iso_opens_unpacks_and_shows_its_files(tmp_path, cache, iso):
    with web_app(tmp_path, mfr="jjp") as w:
        assert _state(w)["images"]["field"] == "Game File"
        assert w.call("partitions.open_image", iso) is True
        s = _until(w, lambda s: s["rows"] and not s["busy"])
        assert _names(s) >= {"game", "etc"}
        assert "backup" in s["read_only"] and s["unpack"] == ""
        assert [p["value"].split(" ")[0] for p in s["parts"]] == ["sda1", "sda3"]
        # a file from it can't be replaced, and the reason is what's said
        w.call("partitions.toggle", "/game")
        w.call("partitions.replace", "/game/big.bin")
        assert w.asked[-1]["title"] == "Files can't be replaced"
        assert "backup" in w.asked[-1]["message"]
        # another maker can't read it: the image and its unpacked copy go
        w.run(lambda: w.window.service("partitions").on_manufacturer(
            next(m for m in w.window.manufacturers if m.key == "pb")))
        s = _state(w)
        assert s["parts"] == [] and s["rows"] == [] and s["read_only"] == ""
    assert not list(cache.rglob("*.img"))


def test_a_big_partition_waits_for_the_button(tmp_path, monkeypatch, iso):
    from pinball_decryptor.webui.tabs import partitions
    monkeypatch.setattr(partitions, "AUTO_UNPACK", 1000)
    with web_app(tmp_path, mfr="spooky") as w:
        w.call("partitions.open_image", iso)
        s = _state(w)
        assert s["unpack"].startswith("Unpack sda3 (") and not s["rows"] and not s["busy"]
        # the button says the space it takes, not how big the partition is
        from pinball_decryptor.core.clonezilla_image import BackupImage
        from pinball_decryptor.webui.tabs.partitions import human
        with BackupImage(iso) as card:
            part = next(p for p in card.partitions() if p.device == "sda3")
            need = card.unpack_size(part.index)
        assert 0 < need < part.size
        assert s["unpack"] == "Unpack sda3 (%s)" % human(need)
        assert w.call("partitions.unpack") is True
        s = _until(w, lambda s: s["rows"] and not s["busy"])
        assert s["unpack"] == ""


def test_unpacking_can_be_canceled_and_tried_again(tmp_path, cache, monkeypatch, iso):
    from pinball_decryptor.core import clonezilla_image as ci
    held, real = threading.Event(), ci.BackupImage.prepare

    def slow(self, index, progress=None, cancelled=None):
        held.set()
        while not cancelled():
            time.sleep(0.01)
        return real(self, index, progress, cancelled)

    monkeypatch.setattr(ci.BackupImage, "prepare", slow)
    with web_app(tmp_path, mfr="jjp") as w:
        w.call("partitions.open_image", iso)
        assert held.wait(5) and _state(w)["busy"]["kind"] == "prepare"
        # nothing else opens meanwhile
        assert w.call("partitions.open_image", iso) is False
        assert w.asked[-1]["title"] == "Unpacking in progress"
        w.call("partitions.cancel_extract")
        s = _until(w, lambda s: not s["busy"])
        assert s["status"] == "Canceled." and s["unpack"].startswith("Unpack sda3")
        assert not list(cache.rglob("*.img*"))
        monkeypatch.setattr(ci.BackupImage, "prepare", real)
        w.call("partitions.unpack")
        _until(w, lambda s: s["rows"] and not s["busy"])


def test_a_file_from_the_extract_tab_opens_without_a_dialog(tmp_path):
    bad = tmp_path / "game.iso"
    bad.write_bytes(b"not an image" * 100)
    with web_app(tmp_path, mfr="jjp") as w:
        w.run(lambda: w.window.extract_input_var.set(str(bad)))
        asked = len(w.asked)
        w.run(lambda: w.window.service("partitions").on_show())
        assert len(w.asked) == asked
        assert _state(w)["status"] == "This file has no partitions."


def test_find_in_partition_explorer_stays_with_stern(tmp_path):
    with web_app(tmp_path) as w:
        ms = {m.key: m for m in w.window.manufacturers}
    assert ms["stern"].finds_partition_files()
    for key in ("jjp", "pb", "spooky", "dp", "bof"):
        assert ms[key].capabilities.partition_explorer, key
        assert not ms[key].finds_partition_files(), key
        assert ms[key].partition_images.extensions, key
    for key in ("ap", "pedretti"):
        assert not ms[key].capabilities.partition_explorer, key


def test_an_encrypted_bof_update_says_so(tmp_path):
    from pinball_decryptor.plugins.bof.explorer import ENCRYPTED, FunImage
    p = tmp_path / "dune.fun"
    p.write_bytes(os.urandom(8192))
    with pytest.raises(ValueError) as e:
        FunImage(str(p))
    assert str(e.value) == ENCRYPTED


def test_erofs_reads_through_a_ready_extent_map():
    """A saved extent map reads the same bytes, in any order of pieces."""
    from pinball_decryptor.plugins.bof.ddi_container import Erofs
    e = Erofs.__new__(Erofs)
    data = bytes(range(256)) * 64
    e._zstd = None
    e._read = lambda off, n: (bytes(4096) + data)[off:off + n]
    # (offset in the file, length, offset on disk, length there, packing)
    extents = [(i, 4096, 4096 + i, 4096, "plain") for i in range(0, len(data), 4096)]
    r = e.file_reader({"size": len(data), "layout": 1}, extents, keep=2)
    for off, n in ((9000, 5000), (0, 10), (16000, 384), (4095, 2)):
        assert r(off, n) == data[off:off + n]
    assert r(16000, 900) == data[16000:], "past the end it stops"
