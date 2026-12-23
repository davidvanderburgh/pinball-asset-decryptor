"""PAD-2329: a multi-boot build copies only what the images' filesystems use, and its check
still catches a damaged card.  Real little ext4 cards, so Linux with e2fsprogs only; the
in-place move to a new release needs a loop mount and is `mkmulticard.py selftest`'s part 11."""
import importlib.util
import os
import re
import shutil
import sys

import pytest

RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
pytestmark = pytest.mark.skipif(
    os.name == "nt" or not all(shutil.which(t) for t in ("mke2fs", "debugfs", "e2fsck", "sfdisk", "fdisk"))
    or not os.path.isfile(os.path.join(RIG, "mkmulticard.py")), reason="needs Linux with e2fsprogs")


@pytest.fixture(scope="module")
def mk():
    sys.path.insert(0, RIG)
    try:
        spec = importlib.util.spec_from_file_location("mkmulticard_used", os.path.join(RIG, "mkmulticard.py"))
        m = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = m
        spec.loader.exec_module(m)
        yield m
    finally:
        sys.path.remove(RIG)


@pytest.fixture(scope="module")
def made(mk, tmp_path_factory):
    """(dir, A, B, selector dir, the built parts card)."""
    d = str(tmp_path_factory.mktemp("used"))
    a, b, sel = os.path.join(d, "A.img"), os.path.join(d, "B.img"), os.path.join(d, "sel")
    mk.make_synthetic_card(a, "A", 11, with_fs=True, title="A_title", version="1_00_0")
    mk.make_synthetic_card(b, "B", 12, with_fs=True, title="B_title", version="1_00_0")
    os.makedirs(sel)
    with open(os.path.join(sel, "codeselect"), "wb") as f:
        f.write(b"#!/bin/sh\n# codeselect 3.0 (stand-in)\necho '[select] chose 0'\n")
    with open(os.path.join(sel, "select.sh"), "w", newline="\n") as f:
        f.write("#!/bin/sh\nexit 0\n")
    out = os.path.join(d, "card.img")
    assert build(mk, a, b, sel, out) == 0
    return d, a, b, sel, out


def build(mk, a, b, sel, out):
    return mk.main(["build", "--primary", a, "--extra", b, "--out", out, "--layout", "parts", "--force",
                    "--selector-dir", sel, "--allow-version-mismatch"])


def copy_of(card, name):
    """The card and its sidecars under another name."""
    d, base = os.path.split(card)
    out = os.path.join(d, name)
    held = os.listdir(d)
    for f in held:
        if f.startswith(name):
            os.unlink(os.path.join(d, f))
    for f in held:
        if f.startswith(base):
            shutil.copy2(os.path.join(d, f), os.path.join(d, name + f[len(base):]))
    return out


def verify(mk, made, card, mode="full"):
    _d, a, b, sel, _out = made
    return mk.verify_card(card, mk.verify_plan(card, [a, b]), sel, mode=mode)


def flip(card, offset):
    with open(card, "r+b") as f:
        f.seek(offset)
        c = f.read(1)
        f.seek(offset)
        f.write(bytes([c[0] ^ 0xFF]))


def test_a_build_records_the_used_pieces_and_verifies(mk, made):
    card = made[4]
    for n in (3, 7):
        assert mk.read_used_sidecar(card, n)
        assert not os.path.exists(mk.sidecar_path(card, n))
    assert verify(mk, made, card)


def test_the_games_partition_is_the_sources_wherever_its_filesystem_uses_it(mk, made):
    _d, a, b, _sel, card = made
    for src, n in ((a, 3), (b, 7)):
        soff, length = mk.part_range(src, 3)
        off, _n = mk.part_range(card, n)
        ranges = mk.used_ranges(src, soff // 512, length)
        assert ranges and sum(m for _o, m in ranges) < length
        with open(src, "rb") as f, open(card, "rb") as g:
            for o, m in ranges:
                f.seek(soff + o)
                g.seek(off + o)
                assert f.read(m) == g.read(m)


@pytest.mark.parametrize("where", ["file", "metadata"])
@pytest.mark.parametrize("n", [3, 7])
def test_one_flipped_byte_fails_the_check(mk, made, where, n):
    card = copy_of(made[4], "flipped.img")
    off, length = mk.part_range(card, n)
    if where == "metadata":
        at = 1024 + 0x78                          # the superblock's volume name
    else:
        with open(card, "rb") as f:
            f.seek(off)
            at = f.read(length).index(b"\x7fELF") + 40
    flip(card, off + at)
    assert not verify(mk, made, card)


def test_the_check_reads_no_file_a_second_time(mk, made, monkeypatch):
    """The files are hashed while the partition is read back, and those hashes are the ones used."""
    ts = mk._treesync()
    asked = []
    real = ts.hash_inodes
    monkeypatch.setattr(ts, "hash_inodes", lambda r, nodes, *a: asked.append(len(nodes)) or real(r, nodes, *a))
    assert verify(mk, made, made[4])
    assert asked and not any(asked)


def test_a_card_from_an_older_version_still_verifies(mk, made):
    """Whole-partition md5 sidecars and no used ones, as every card built before has."""
    card = copy_of(made[4], "older.img")
    for n in (3, 7):
        os.unlink(mk.used_sidecar_path(card, n))
        mk.write_part_sidecar(card, n)
    assert verify(mk, made, card)
    off, length = mk.part_range(card, 7)
    with open(card, "rb") as f:
        f.seek(off)
        at = f.read(length).index(b"\x7fELF") + 40
    flip(card, off + at)
    assert not verify(mk, made, card)


def test_a_filesystem_not_cleanly_unmounted_is_copied_whole(mk, made):
    d, a, _b, _sel, _card = made
    src = copy_of(a, "unclean.img")
    off, length = mk.part_range(src, 3)
    assert mk.used_ranges(src, off // 512, length) is not None
    with open(src, "r+b") as f:
        f.seek(off + 1024 + 0x3A)                 # s_state: not clean
        f.write(b"\x00\x00")
    assert mk.used_ranges(src, off // 512, length) is None


def test_the_record_from_the_copy_is_the_one_a_separate_reading_gives(mk, made):
    ts = mk._treesync()
    _d, a, b, _sel, card = made
    rec = mk.read_trees(card)
    for i, src in enumerate((a, b)):
        off, _length = mk.part_range(src, 3)
        man = mk.source_tree(src)[0]
        assert rec.images[i].tree == man.tree
        assert ts.stamps_equal(rec.images[i].stamp, ts.source_stamp(src))


def test_the_tool_says_which_release_a_card_updated_in_place_runs(mk, made):
    """A parts card's titles and versions come from the new list's images, not the card's."""
    import copy
    _d, a, b, _sel, card = made
    plan = copy.copy(mk.plan_from_card(card))
    plan.primary, plan.extras = a, [b]
    assert [r["title"] for r in mk.plan_identities(plan, progress=None)] == ["A_title", "B_title"]
