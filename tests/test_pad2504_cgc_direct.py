"""PAD-2504: Chicago Gaming reads and writes the card in the reader itself.

Extract copies the game's folder off the card with no copy of the card made.
Write compares the card with the project, puts only what differs on it, and
reads that back.  The cards here are files that stand in for a device."""

import os
import random
import shutil
from contextlib import nullcontext

import pytest

from pinball_decryptor.core import rawdevice
from pinball_decryptor.plugins.cgc import mapped_edit as ME
from pinball_decryptor.plugins.cgc import pipeline as P
from pinball_decryptor.plugins.cgc import settings as S
from pinball_decryptor.plugins.cgc.manufacturer import CGCManufacturer
from tests.test_cgc_mac_portable import _HAVE, _build_installer
from tests.test_pad2220_cgc_direct_card import _build_direct_card
from tests.test_pad2332_cgc_update import _fill_holes
from tests.test_pad2386_cgc_card import card as fake_card

_RND = random.Random(2504)


def blob(n):
    return bytes(_RND.getrandbits(8) for _ in range(n))


GAME = {"emumm": b"\x7fELF" + blob(3000),
        "afmdata/one.bin": blob(20001),
        "afmdata/two.bin": blob(5000),
        "afmdata/fram.bin": b"\0" * 512}


@pytest.fixture(autouse=True)
def cards(monkeypatch):
    """A file called ``*.dev`` is the card in the reader."""
    for mod in (rawdevice, P, S):
        monkeypatch.setattr(mod, "is_device_path",
                            lambda p: str(p).endswith(".dev"))
    monkeypatch.setattr(rawdevice.RawDeviceFile, "size", property(
        lambda self: self._size or os.path.getsize(self.path)))
    monkeypatch.setattr(P, "system_disk_refusal", lambda d: None)
    monkeypatch.setattr(P, "_disk_offline_for_write",
                        lambda d, log: nullcontext())
    monkeypatch.setattr(P, "_locked_volumes", lambda d, log: nullcontext())


def reader_card(tmp_path, files=GAME, name="card.dev", **kw):
    return fake_card(tmp_path, name=name, files={
        "home/debian/emumm/" + rel: data for rel, data in files.items()},
        **kw)


def run(cls, *args, **kw):
    log, ended = [], []
    p = cls(*map(str, args), lambda t, l="info": log.append(t),
            lambda i: None, lambda *a: None,
            lambda ok, msg: ended.append((ok, msg)), **kw)
    p.run()
    assert len(ended) == 1, ended
    return ended[0] + ("\n".join(log),)


def extract(dev, out):
    ok, msg, _log = run(P.DirectExtractPipeline, dev, out)
    assert ok, msg
    return out


def files_of(folder):
    return {rel: (folder / rel).read_bytes() for rel in GAME}


@pytest.fixture
def project(tmp_path):
    dev = reader_card(tmp_path)
    return dev, extract(dev, tmp_path / "project")


@pytest.fixture
def edit(monkeypatch):
    """The Linux half stood in for: the changes are eight known bytes at the
    end of the card, and what was asked for is noted."""
    asked = {}

    def plan(self, f, size, work, info, game_key, changed, mod_plan):
        asked.clear()
        asked.update({rel: open(p, "rb").read() for rel, p in changed.items()})
        new = os.path.join(work, "new.bin")
        with open(new, "wb") as out:
            out.write(b"PAD-2504")
        return ME.Delta([(new, [(size - 512, 0, 8)])])
    monkeypatch.setattr(P.DirectWritePipeline, "_plan_delta", plan)
    monkeypatch.setattr(P.DirectWritePipeline, "_edit_folder",
                        lambda self, changed: _folder())
    return asked


def _folder():
    import tempfile
    d = tempfile.mkdtemp(prefix="pad2504_")
    return d, lambda: shutil.rmtree(d, ignore_errors=True)


def refused(dev, project, *words, **attrs):
    """Write says no with *words*, and the card keeps every byte."""
    before = open(dev, "rb").read()
    ok, msg, _log = run(P.DirectWritePipeline, dev, project)
    assert not ok
    for w in words:
        assert w in msg, msg
    assert open(dev, "rb").read() == before
    return msg


# --- Extract -----------------------------------------------------------------

@pytest.mark.parametrize("sparse", [False, True])
def test_the_game_comes_off_the_card_and_the_card_is_only_read(tmp_path,
                                                               sparse):
    dev = reader_card(tmp_path, sparse=sparse)
    before = open(dev, "rb").read()
    out = extract(dev, tmp_path / "project")
    assert files_of(out) == GAME
    assert set(P.read_checksums(str(out))) >= set(GAME)
    assert open(dev, "rb").read() == before


def test_a_file_already_in_the_project_is_kept(tmp_path):
    out = tmp_path / "project"
    (out / "afmdata").mkdir(parents=True)
    (out / "afmdata" / "two.bin").write_bytes(b"mine")
    extract(reader_card(tmp_path), out)
    assert (out / "afmdata" / "two.bin").read_bytes() == b"mine"
    assert not list(out.rglob("*.pad-part"))


def test_a_card_with_no_game_on_it_is_refused(tmp_path):
    dev = fake_card(tmp_path, name="card.dev", files={"etc/fstab": b"x"})
    ok, msg, _ = run(P.DirectExtractPipeline, dev, tmp_path / "o")
    assert not ok and "No Chicago Gaming game found on this card" in msg


def test_a_file_is_not_taken_for_a_card(tmp_path):
    img = reader_card(tmp_path, name="card.img")
    ok, msg, _ = run(P.DirectExtractPipeline, img, tmp_path / "o")
    assert not ok and "Pick the card in the reader, not a file" in msg


# --- Write: what goes on the card --------------------------------------------

def test_only_what_changed_goes_on_the_card(project, edit):
    dev, proj = project
    before = open(dev, "rb").read()
    (proj / "afmdata" / "two.bin").write_bytes(b"new sound")
    ok, msg, log = run(P.DirectWritePipeline, dev, proj)
    assert ok, msg
    assert edit == {"afmdata/two.bin": b"new sound"}
    after = open(dev, "rb").read()
    at = len(before) - 512
    assert after == before[:at] + b"PAD-2504" + before[at + 8:]
    assert "read back" in msg and "follow the installer" in msg
    assert "Every change reads back right" in log


def test_an_untouched_project_and_card_write_nothing(project, edit):
    dev, proj = project
    before = open(dev, "rb").read()
    ok, msg, _ = run(P.DirectWritePipeline, dev, proj)
    assert ok and "already matches your project" in msg
    assert not edit and open(dev, "rb").read() == before


def test_an_earlier_write_goes_back_and_a_change_there_already_is_skipped(
        tmp_path, edit):
    proj = extract(reader_card(tmp_path, name="stock.dev"), tmp_path / "p")
    dev = reader_card(tmp_path, {**GAME, "afmdata/one.bin": b"last week's",
                                 "afmdata/two.bin": b"new sound"})
    (proj / "afmdata" / "two.bin").write_bytes(b"new sound")
    ok, msg, log = run(P.DirectWritePipeline, dev, proj)
    assert ok, msg
    assert edit == {"afmdata/one.bin": GAME["afmdata/one.bin"]}
    assert "1 changed file(s) are on the card already" in log


def test_what_the_machine_saved_stays_unless_the_project_changed_it(
        tmp_path, edit):
    proj = extract(reader_card(tmp_path, name="stock.dev"), tmp_path / "p")
    dev = reader_card(tmp_path, {**GAME, "afmdata/fram.bin": b"\7" * 512})
    ok, msg, _ = run(P.DirectWritePipeline, dev, proj)
    assert ok and "already matches" in msg
    (proj / "afmdata" / "fram.bin").write_bytes(b"\1" * 512)
    assert run(P.DirectWritePipeline, dev, proj)[0]
    assert edit == {"afmdata/fram.bin": b"\1" * 512}


# --- Write: what it refuses ---------------------------------------------------

def test_another_version_of_the_game_is_refused(tmp_path, edit):
    proj = extract(reader_card(tmp_path, name="stock.dev"), tmp_path / "p")
    dev = reader_card(tmp_path, {**GAME, "emumm": b"\x7fELF" + blob(3000)})
    (proj / "afmdata" / "two.bin").write_bytes(b"new sound")
    refused(dev, proj, "different version", "Nothing was written",
            "Build card image")


def test_another_game_is_refused(project, tmp_path, edit):
    _dev, proj = project
    other = fake_card(tmp_path, name="other.dev")       # Cactus Canyon
    refused(other, proj, "Cactus Canyon", "another game",
            "Nothing was written")


def test_the_computers_own_disk_is_refused(project, edit, monkeypatch):
    dev, proj = project
    monkeypatch.setattr(P, "system_disk_refusal", lambda d: "That is Windows.")
    refused(dev, proj, "That is Windows.")


def test_a_swapped_card_is_refused(project, edit, monkeypatch):
    dev, proj = project
    (proj / "afmdata" / "two.bin").write_bytes(b"new sound")
    real = P.DirectWritePipeline._put_on_card
    monkeypatch.setattr(P.DirectWritePipeline, "_put_on_card",
                        lambda self, d, size, first:
                        real(self, d, size, b"\1" * 512))
    refused(dev, proj, "swapped", "Nothing was written")


def test_a_card_that_stops_taking_the_changes_says_so(project, edit,
                                                      monkeypatch):
    dev, proj = project
    (proj / "afmdata" / "two.bin").write_bytes(b"new sound")

    def gone(self, card, progress=None):
        raise OSError("the device is not ready")
    monkeypatch.setattr(ME.Delta, "put_on", gone)
    ok, msg, _ = run(P.DirectWritePipeline, dev, proj)
    assert not ok and "only part of them and may not start" in msg
    assert "Nothing was written" not in msg


def test_a_card_that_lies_about_a_write_is_caught(project, edit, monkeypatch):
    dev, proj = project
    (proj / "afmdata" / "two.bin").write_bytes(b"new sound")
    monkeypatch.setattr(ME.Delta, "put_on", lambda self, card, p=None: 8)
    ok, msg, _ = run(P.DirectWritePipeline, dev, proj)
    assert not ok and "don't read back as written" in msg


# --- the real thing, on a host with the Linux tools ---------------------------

@pytest.mark.skipif(not _HAVE, reason="needs e2fsprogs (mke2fs, debugfs) and "
                                      "xxd on a Linux or Mac host")
@pytest.mark.parametrize("build", [_build_installer, _build_direct_card],
                         ids=["installer", "direct"])
def test_a_card_is_changed_and_put_back(tmp_path, monkeypatch, build):
    monkeypatch.setattr(P.WritePipeline, "_MIN_PLAUSIBLE_EMMC", 1)
    img = build(tmp_path, GAME)
    if build is _build_installer:
        _fill_holes(tmp_path, img)
    dev = tmp_path / "card.dev"
    shutil.move(str(img), str(dev))
    proj = extract(dev, tmp_path / "project")
    assert files_of(proj) == GAME
    new = {**GAME, "afmdata/two.bin": blob(9123)}
    (proj / "afmdata" / "two.bin").write_bytes(new["afmdata/two.bin"])
    ok, msg, log = run(P.DirectWritePipeline, dev, proj)
    assert ok, msg + log
    assert files_of(extract(dev, tmp_path / "again")) == new
    (proj / "afmdata" / "two.bin").write_bytes(GAME["afmdata/two.bin"])
    ok, msg, log = run(P.DirectWritePipeline, dev, proj)
    assert ok, msg + log
    assert files_of(extract(dev, tmp_path / "back")) == GAME


@pytest.mark.skipif(not _HAVE, reason="needs e2fsprogs (mke2fs, debugfs) and "
                                      "xxd on a Linux or Mac host")
def test_a_card_with_no_room_for_the_change_is_left_alone(tmp_path,
                                                          monkeypatch):
    """Its emmc.img has holes where nothing was: a file that has to go there
    can't, and the card must not have been touched when that comes out."""
    monkeypatch.setattr(P.WritePipeline, "_MIN_PLAUSIBLE_EMMC", 1)
    dev = tmp_path / "card.dev"
    shutil.move(str(_build_installer(tmp_path, GAME)), str(dev))
    proj = extract(dev, tmp_path / "project")
    assert files_of(proj) == GAME
    (proj / "afmdata" / "two.bin").write_bytes(blob(3 << 20))
    refused(dev, proj, "can't be changed in place", "Nothing was written",
            "Build card image")


# --- the app -------------------------------------------------------------------

def test_the_app_offers_the_card():
    mfr = CGCManufacturer()
    assert mfr.capabilities.direct_ssd
    assert mfr.direct_ssd_default_settings and mfr.direct_ssd_decode_dmd
    assert "SD card" in mfr.direct_medium_noun
