"""PAD-2274: a build that carries modes updates the last build in place.

The engine's half over the fake card of ``test_stern_build_update`` (the ext4
driver and the installer are stubs that record what they are asked for), and
the taking-off half of ``ext4_grow``'s pinned delivery over a real ext4 image
(needs e2fsprogs, so it runs under WSL and on Linux).
"""
import copy
import hashlib
import os
import shutil
import subprocess

import pytest

from pinball_decryptor.core import ext4_grow, sparse_card
from pinball_decryptor.plugins.stern import engine
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import mode_write as MW
from tests.test_ext4_grow_pinned import (EPOCH, OFF, _card, _jobs, _stat,
                                         needs_e2fs)
from tests.test_stern_build_update import (CARD_TREE, IMAGE, PART, V1, _build,
                                           _disk, _Reader, _record, card)  # noqa: F401

LCD = "turtles_pro/assets/lcd"
CLIP = LCD + "/scene.assets/900.asset"
SIDX = "spk/index/turtles_pro.sidx"




class _Built(_Reader):
    """The fake built card: stock layout plus files added after it was laid out."""

    def __init__(self, added=()):
        super().__init__(CARD_TREE)
        for rel in added:
            self.add(rel, b"ADDED")

    def add(self, rel, data):
        ino, parts = 2, rel.split("/")
        for name in parts[:-1]:
            kids = self._inodes[ino]["_children"]
            if name not in kids:
                kids[name] = self._next
                self._inodes[self._next] = {"mode": 0x4000, "size": 1024,
                                            "i_block": b"\0" * 60, "_children": {}}
                self._next += 1
            ino = kids[name]
        self._inodes[ino]["_children"][parts[-1]] = self._next
        self._inodes[self._next] = {"mode": 0x8000, "size": len(data), "_data": data,
                                    "i_block": b"\0" * 60, "_disk_off": self._data_cursor}
        self._next += 1
        self._data_cursor += 1024


@pytest.fixture()
def modes(card, monkeypatch):  # noqa: F811
    """The card fixture with a project whose Write carries a mode: a clip of
    its own and the manifest naming it."""
    st = card.state
    st["pinned"], st["installs"], st["install_ok"] = [], [], True
    (card.clips / "mode.mp4").write_bytes(b"MODE-CLIP" + b"m" * 50)
    (card.clips / "sidx").write_bytes(b"FINF" + b"n" * 60)

    def pinned(image, off, jobs, epoch, log=None, cancel=None, timeout=3600,
               remove=(), rmdirs=()):
        st["pinned"].append((off, epoch, [r for r, _s in jobs],
                             list(remove), list(rmdirs)))
        if st.get("pinned_fails"):
            raise ext4_grow.Ext4GrowError("the driver said no", grown=0)
        return len(jobs)

    def install(output_path, info, landed, planned, log):
        st["installs"].append((landed, planned))
        return ({"names": info["names"]} if landed >= planned and st["install_ok"]
                else None), landed >= planned and st["install_ok"]

    monkeypatch.setattr(ext4_grow, "grow_files_pinned", pinned)
    monkeypatch.setattr(ext4_grow, "available", lambda: (True, "ok"))
    monkeypatch.setattr(engine, "_install_modes", install)
    monkeypatch.setattr(engine, "_mode_family_on", lambda: True)
    monkeypatch.setattr(MW, "epoch_at", lambda f, off: 77)

    def plan(clip=True, on=True, extra=()):
        jobs = [(SIDX, str(card.clips / "sidx"))] + list(extra)
        if clip:
            jobs.insert(0, (CLIP, str(card.clips / "mode.mp4")))
        g = {"offset": PART[0], "jobs": jobs, "n_video": 0, "audio_job": None,
             "cleanup": None, "boot": None}
        if on:
            g.update(epoch=EPOCH, modes={"names": ["KAIJU RUSH"]})
        return g
    card.plan = plan
    st["grow"] = plan()
    st["writes"] = [(_disk(card.reader, IMAGE, 17), b"NEW-BODY")]
    _build(card)
    assert _record(card)["complete"] is True
    st["build_reader"] = _Built([CLIP])
    st["pinned"].clear()
    st["installs"].clear()
    st["copies"].clear()
    return card


def _no_copy(monkeypatch):
    monkeypatch.setattr(sparse_card, "sparse_copy",
                        lambda *a, **k: pytest.fail("the card was copied"))


def test_a_changed_sound_updates_a_build_with_modes(modes, monkeypatch):
    _no_copy(monkeypatch)
    st = modes.state
    st["writes"] = [(_disk(modes.reader, IMAGE, 40), b"OTHER")]
    _build(modes)
    assert st["pinned"] == [] and st["copies"] == []     # nothing to copy
    assert st["installs"] == [(2, 2)]                    # the runtime goes on again
    data, stock = modes.out.read_bytes(), modes.stock.read_bytes()
    a, b = _disk(modes.reader, IMAGE, 17), _disk(modes.reader, IMAGE, 40)
    assert data[a:a + 8] == stock[a:a + 8] and data[b:b + 5] == b"OTHER"
    rec = _record(modes)
    assert rec["complete"] is True and rec["modes"] == {"names": ["KAIJU RUSH"]}
    assert set(rec["whole"]) == {"0:/" + CLIP, "0:/" + SIDX}


def test_a_build_with_modes_is_updated_under_a_new_name(modes, monkeypatch):
    """PAD-2008's "update a copy, keep the old file" for a build with modes."""
    old, old_rec = modes.out.read_bytes(), _record(modes)
    new = modes.out.with_name("turtles_pro-v2.raw")
    engine.copy_build(str(modes.out), str(new))
    _no_copy(monkeypatch)
    (modes.clips / "mode.mp4").write_bytes(b"ANOTHER" + b"q" * 70)
    engine.write_image(str(modes.stock), str(modes.project), str(new), update=True)
    assert modes.state["pinned"] == [(0, EPOCH, [CLIP], [], [])]
    rec = engine.read_build_manifest(str(new))
    assert rec["complete"] is True and rec["modes"] == {"names": ["KAIJU RUSH"]}
    assert modes.out.read_bytes() == old and _record(modes) == old_rec


def test_a_changed_clip_is_copied_with_the_builds_own_clock(modes, monkeypatch):
    _no_copy(monkeypatch)
    (modes.clips / "mode.mp4").write_bytes(b"ANOTHER" + b"q" * 70)
    _build(modes)
    assert modes.state["pinned"] == [(0, EPOCH, [CLIP], [], [])]


def test_a_clip_taken_out_comes_off_with_the_folder_made_for_it(modes, monkeypatch):
    _no_copy(monkeypatch)
    modes.state["grow"] = modes.plan(clip=False)
    _build(modes)
    assert modes.state["pinned"] == [(0, EPOCH, [], [CLIP], [LCD + "/scene.assets"])]
    rec = _record(modes)
    assert set(rec["whole"]) == {"0:/" + SIDX} and rec["complete"] is True


def test_a_folder_with_something_else_in_it_stays(modes, monkeypatch):
    _no_copy(monkeypatch)
    modes.state["build_reader"] = _Built([CLIP, LCD + "/scene.assets/other"])
    modes.state["grow"] = modes.plan(clip=False)
    _build(modes)
    assert modes.state["pinned"] == [(0, EPOCH, [], [CLIP], [])]


def test_a_file_that_would_not_come_off_leaves_the_record_incomplete(modes):
    modes.state["grow"] = modes.plan(clip=False)
    modes.state["pinned_fails"] = True
    lines = []
    with pytest.raises(RuntimeError, match="Do not use this card"):      # Simon, 2026-12-22: never called finished
        engine.write_image(str(modes.stock), str(modes.project), str(modes.out), update=True,
                           log=lambda m, l="info": lines.append((m, l)))
    assert any("could not be taken off the card" in m for m, _l in lines)
    assert _record(modes)["complete"] is False
    assert modes.state["installs"] == [(0, 1)]           # so the runtime stays off


def test_an_install_that_fails_leaves_the_record_incomplete(modes):
    modes.state["install_ok"] = False
    with pytest.raises(RuntimeError, match="Do not use this card"):
        _build(modes)
    assert _record(modes)["complete"] is False


def test_an_empty_stock_file_is_never_taken_for_an_added_one(modes):
    """An empty file has no blocks, so the plan's file list does not show it."""
    modes.reader._inodes[modes.reader._next] = {
        "mode": 0x8000, "size": 0, "_data": b"", "i_block": b"\0" * 60}
    node = 2
    for name in LCD.split("/"):
        node = modes.reader._inodes[node]["_children"][name]
    modes.reader._inodes[node]["_children"]["empty.asset"] = modes.reader._next
    modes.reader._next += 1
    assert engine._CardIndex([(0, modes.reader)], [PART]).entry("0:/" + LCD + "/empty.asset")
    rec = _record(modes)
    rec["whole"]["0:/" + LCD + "/empty.asset"] = {"digest": "x", "size": 3}
    import json
    with open(engine.build_manifest_path(modes.out), "w") as f:
        json.dump(rec, f)
    _, lines = _build(modes)
    assert any("empty.asset can't be put back" in m for m, _l in lines)
    assert all(not p[3] for p in modes.state["pinned"])


def test_no_driver_to_take_a_file_off_means_a_whole_build(modes, monkeypatch):
    monkeypatch.setattr(ext4_grow, "available", lambda: (False, "WSL is missing"))
    modes.state["grow"] = modes.plan(clip=False)
    _, lines = _build(modes)
    assert any("can't update the last one in place" in m and "WSL is missing" in m
               for m, _l in lines)
    assert all(not p[3] for p in modes.state["pinned"])


def test_the_last_mode_taken_out_is_built_whole(modes):
    modes.state["grow"] = {"offset": 0, "jobs": [(V1, str(modes.clips / "one.mp4"))],
                           "n_video": 1, "audio_job": None, "cleanup": None, "boot": None}
    _, lines = _build(modes)
    assert any("can't update the last one in place" in m for m, _l in lines)
    assert "modes" not in _record(modes) or not _record(modes)["modes"]


def test_nothing_left_to_write_gives_the_original_back(modes, monkeypatch):
    def nothing(*a, **k):
        raise engine.NothingToWrite("Nothing to write")
    monkeypatch.setattr(engine, "_compute_patches", nothing)
    _build(modes)
    assert modes.out.read_bytes() == modes.stock.read_bytes()


def test_a_preview_build_is_not_updated_with_the_switch_off(modes, monkeypatch):
    monkeypatch.setattr(engine, "_mode_family_on", lambda: False)
    prev = _record(modes)
    assert engine.build_update_reason(prev, modes.stock, modes.out, str(modes.project)) == \
        "the last build here carried preview content"


def test_modes_that_cannot_be_read_are_not_updated(modes, monkeypatch):
    def broken(_d):
        raise ValueError("bad")
    prev = _record(modes)
    assert engine.build_update_reason(prev, modes.stock, modes.out, str(modes.project)) is None
    monkeypatch.setattr(MW, "enabled", lambda: True)
    monkeypatch.setattr(MW, "project_modes", broken)
    assert engine.build_update_reason(prev, modes.stock, modes.out, str(modes.project)) == \
        "the project's modes could not be read"


# ---- the real ext4 ---------------------------------------------------------------------------
def _ref(c):
    return "%s?offset=%d" % (c, OFF)


def _clean(c):
    r = subprocess.run(["e2fsck", "-fn", _ref(c)], capture_output=True, text=True)
    return r.returncode == 0, r.stdout


def _there(c, path):
    return "Inode:" in _stat(_ref(c), path)


def _free(c):
    txt = subprocess.run(["dumpe2fs", "-h", _ref(c)], capture_output=True, text=True).stdout
    return {k: int(v) for k, v in (ln.split(":") for ln in txt.splitlines()
                                   if ln.startswith(("Free blocks", "Free inodes")))}


@needs_e2fs
def test_files_come_off_a_real_card_and_give_their_room_back(tmp_path):
    c = _card(tmp_path)
    jobs = _jobs(tmp_path)
    before = _free(c)
    clip = ("g/bank/scene.assets/9.asset", jobs[2][1])
    assert ext4_grow.grow_files_pinned(str(c), OFF, [clip], EPOCH) == 1
    assert _there(c, "/" + clip[0])
    assert ext4_grow.grow_files_pinned(
        str(c), OFF, [], EPOCH, remove=["/" + clip[0]],
        rmdirs=["g/bank/scene.assets"]) == 0
    assert not _there(c, "/g/bank/scene.assets")
    assert _clean(c)[0], _clean(c)[1]
    assert _free(c) == before


@needs_e2fs
def test_one_goes_off_as_another_goes_on(tmp_path):
    c = _card(tmp_path)
    jobs = _jobs(tmp_path)
    ext4_grow.grow_files_pinned(str(c), OFF, [jobs[2]], EPOCH)
    assert ext4_grow.grow_files_pinned(str(c), OFF, [jobs[0]], EPOCH,
                                       remove=[jobs[2][0]]) == 1
    assert not _there(c, "/" + jobs[2][0])
    got = subprocess.run(["debugfs", "-R", "cat /g/game", _ref(c)], capture_output=True).stdout
    with open(jobs[0][1], "rb") as f:
        assert got == f.read()
    assert _clean(c)[0], _clean(c)[1]


@needs_e2fs
def test_a_file_already_gone_is_no_failure(tmp_path):
    c = _card(tmp_path)
    assert ext4_grow.grow_files_pinned(str(c), OFF, [], EPOCH, remove=["g/none.asset"]) == 0
    assert _clean(c)[0]


@needs_e2fs
def test_a_folder_that_is_not_empty_stops_it(tmp_path):
    c = _card(tmp_path)
    with pytest.raises(ext4_grow.Ext4GrowError):
        ext4_grow.grow_files_pinned(str(c), OFF, [], EPOCH, remove=["g/none"], rmdirs=["g/bank"])
    assert _there(c, "/g/bank/scene.radium") and _clean(c)[0]


@needs_e2fs
def test_the_room_a_clip_leaves_is_there_for_the_next(tmp_path):
    """A card with room for one such clip takes the new one as the old goes."""
    c = _card(tmp_path)
    big, big2 = tmp_path / "big", tmp_path / "big2"
    big.write_bytes(os.urandom(30 << 20))
    big2.write_bytes(os.urandom(30 << 20))
    ext4_grow.grow_files_pinned(str(c), OFF, [("g/bank/1.asset", str(big))], EPOCH)
    with pytest.raises(ext4_grow.Ext4GrowNoSpace):
        ext4_grow.grow_files_pinned(str(c), OFF, [("g/bank/2.asset", str(big2))], EPOCH)
    assert ext4_grow.grow_files_pinned(str(c), OFF, [("g/bank/2.asset", str(big2))], EPOCH,
                                       remove=["g/bank/1.asset"]) == 1
    assert _clean(c)[0], _clean(c)[1]


@needs_e2fs
def test_the_local_copy_takes_files_off_as_the_card_itself_does(tmp_path):
    """The local metadata copy (PAD-1798) lands the same card with files going
    off as the script run on the card."""
    from tests.test_pad1798_local_copy import _LocalEx, _jobs as _jobs2, _masked
    from tests.test_pad1798_local_copy import _card as _card2
    base = _card2(tmp_path)
    jobs = _jobs2(tmp_path)
    clip = ("g/bank/scene.assets/9.asset", jobs[2][1])
    ext4_grow.grow_files_pinned(str(base), OFF, [clip], EPOCH)
    a, b = tmp_path / "a.raw", tmp_path / "b.raw"
    for some in (jobs, []):
        shutil.copyfile(base, a)
        shutil.copyfile(base, b)
        off = {"remove": [clip[0]], "rmdirs": ["g/bank/scene.assets"]}
        r = subprocess.run(["bash", "-c", ext4_grow._pinned_script(
            OFF, some, str(a), EPOCH, **off)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        out = ext4_grow._pinned_local(_LocalEx(), str(b), OFF, some, EPOCH, (),
                                      [os.path.getsize(s) for _r, s in some],
                                      lambda *a, **k: None, 600, **off)
        assert out is not None
        assert _masked(a) == _masked(b)
        assert not _there(b, "/g/bank/scene.assets") and _clean(b)[0]


# ---- the project the card carries -------------------------------------------------------------
@needs_e2fs
def test_the_projects_pieces_already_on_the_card_stay(tmp_path, monkeypatch):
    from pinball_decryptor.core import project_bundle as PB
    from pinball_decryptor.plugins.stern import project_on_card as POC
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    c = _card(tmp_path)
    size = os.path.getsize(c) - OFF
    monkeypatch.setattr(POC, "is_spike3", lambda image: False)
    monkeypatch.setattr(POC, "_p3_offset", lambda: OFF)
    monkeypatch.setattr(POC, "_reader", lambda f: Ext4Reader(f, OFF, size))

    def bundle(name, pieces):
        d = tmp_path / name
        d.mkdir()
        for data in pieces:
            (d / hashlib.sha256(data).hexdigest()).write_bytes(data)
        (d / PB.MANIFEST).write_text(name)
        return str(d)

    def names():
        with open(c, "rb") as f:
            return {n for n, _node in POC._bundle_files(POC._reader(f))}
    before = _free(c)
    one, two, three = b"a" * 9000, b"b" * 9000, b"c" * 20000
    POC._write(str(c), bundle("first", [one, two]), None)
    put = []
    real = ext4_grow.grow_files_pinned
    monkeypatch.setattr(ext4_grow, "grow_files_pinned", lambda card, off, jobs, *a, **k: (
        put.extend(os.path.basename(j[0]) for j in jobs), real(card, off, jobs, *a, **k))[1])
    second = bundle("second", [two, three])
    POC._write(str(c), second, None)
    assert put == [hashlib.sha256(three).hexdigest(), PB.MANIFEST]
    assert names() == set(os.listdir(second))
    man = subprocess.run(["debugfs", "-R", "cat %s/%s" % (PB.CARD_DIR, PB.MANIFEST), _ref(c)],
                         capture_output=True).stdout
    assert man == b"second"
    assert _clean(c)[0], _clean(c)[1]
    POC._take_off(str(c), names(), None)
    assert not _there(c, "/" + PB.CARD_DIR.strip("/"))
    assert _clean(c)[0], _clean(c)[1]
    assert _free(c) == before


def test_no_room_left_on_the_last_build_means_a_whole_one(monkeypatch):
    from types import SimpleNamespace
    from pinball_decryptor.plugins.stern import card_size
    monkeypatch.setattr(card_size, "read_space",
                        lambda image, off: SimpleNamespace(free=100 * 256, block_size=4096))     # 100 MB
    engine._check_update_room("card.raw", {PART: 60 << 20})
    engine._check_update_room("card.raw", {PART: -(500 << 20)})
    with pytest.raises(engine._CannotUpdate, match="100 MB free"):
        engine._check_update_room("card.raw", {PART: 90 << 20})
