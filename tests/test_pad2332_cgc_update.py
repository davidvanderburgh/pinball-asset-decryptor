"""PAD-2332: a Chicago Gaming build writes the original plus the bytes that
change, and a second build onto it writes only what changed since.

The whole claim is "the same card, byte for byte, as a build from scratch", so
nearly every test here builds a miniature card both ways and compares them.
They need real e2fsprogs, so on Windows run them under WSL."""

import hashlib
import os
import random
import shutil
import subprocess

import pytest

import tests.test_cgc_mac_portable as MP
import tests.test_pad2220_cgc_direct_card as DC
from pinball_decryptor.core import build_record
from pinball_decryptor.core.executor import CommandError, run_code
from pinball_decryptor.plugins.cgc import mapped_edit as ME
from pinball_decryptor.plugins.cgc import pipeline as P

real = pytest.mark.skipif(not MP._HAVE, reason="needs e2fsprogs (mke2fs, "
                          "debugfs) and xxd on a Linux or Mac host")

RND = random.Random(2332)
ASSETS = {
    "afmdata/sound one.wav": RND.randbytes(70001),
    "afmdata/music.bin": RND.randbytes(300000),
    "afmdata/live.bin": RND.randbytes(40000),
    "afmdata/sub/deep.dat": b"deep" * 333,
    "emumm.cfg": b"cfg=1\n",
}


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


class Card:
    """A miniature card, its extracted project, and builds of it."""

    def __init__(self, tmp, img):
        self.tmp, self.img, self.project = tmp, img, tmp / "project"
        self.n = 0
        self.log = []
        MP._extract(img, self.project)

    def put(self, rel, data):
        (self.project / rel).write_bytes(data)

    def pipe(self, out, **kw):
        self.log = []
        return P.WritePipeline(str(self.img), str(self.project), str(out),
                               lambda m, *_a: self.log.append(str(m)),
                               lambda *a: None, lambda *a, **k: None, None,
                               **kw)

    def build(self, out, **kw):
        MP._run(self.pipe(out, **kw))
        return out

    def scratch(self):
        """The same edits, from the original, into a file of its own."""
        self.n += 1
        return self.build(self.tmp / ("scratch%d.img" % self.n), update=False)

    def said(self, text):
        return any(text in line for line in self.log)

    def files(self, img):
        """Every file in *img*'s game partition: contents, mode, owner."""
        layout = P._card_layout(str(img), "afm_remake")
        got = {}
        with open(img, "rb") as f:
            part = layout["part"]
            view = ME.whole(f, os.path.getsize(img)).part(
                part["start_bytes"], part["size_bytes"])
            if layout["kind"] != "direct":
                emmc = self.tmp / "look_emmc.img"
                p3 = self.tmp / "look_p3.img"
                p3.write_bytes(view.read_at(0, view.size))
                subprocess.run([MP._tool("debugfs"), "-R",
                                f"dump /emmc.img {emmc}", str(p3)],
                               check=True, capture_output=True)
                data = emmc.read_bytes()[2055 * 512:(2055 + 16387) * 512]
            else:
                data = view.read_at(0, view.size)
        inner = self.tmp / "look_inner.img"
        inner.write_bytes(data)
        fsck = subprocess.run([MP._tool("e2fsck"), "-fn", str(inner)],
                              capture_output=True, text=True)
        assert fsck.returncode == 0, fsck.stdout
        dump = self.tmp / "look"
        shutil.rmtree(dump, ignore_errors=True)
        dump.mkdir()
        subprocess.run([MP._tool("debugfs"), "-R", f"rdump / {dump}",
                        str(inner)], check=True, capture_output=True)
        for d, _s, names in os.walk(dump):
            for n in names:
                p = os.path.join(d, n)
                st = os.lstat(p)
                got[os.path.relpath(p, dump)] = (
                    open(p, "rb").read(), st.st_mode, st.st_uid, st.st_gid)
        return got


def _fill_holes(tmp, img):
    """mke2fs leaves a file's zero blocks out, but on Chicago Gaming's cards
    every block of emmc.img has a place.  Lay out a file whose blocks say
    their own number, and put emmc.img's blocks where those landed."""
    root = tmp / "p3_root"
    emmc = (root / "emmc.img").read_bytes()
    count = -(-len(emmc) // 1024)
    tag = b"PAD-2332 block %08d."
    (root / "emmc.img").write_bytes(
        b"".join((tag % i).ljust(1024, b"\1") for i in range(count))
        [:len(emmc)])
    MP._ext4(tmp / "p3.raw", 26627 * 512, root)
    fs = bytearray((tmp / "p3.raw").read_bytes())
    seen = 0
    for at in range(0, len(fs), 1024):
        if fs[at:at + 15] == tag[:15]:
            i = int(fs[at + 15:at + 23])
            block = emmc[i * 1024:(i + 1) * 1024]
            fs[at:at + len(block)] = block
            seen += 1
    assert seen == count
    with open(img, "r+b") as f:
        f.seek(4099 * 512)
        f.write(fs)


@pytest.fixture
def installer(tmp_path, monkeypatch):
    monkeypatch.setattr(P.WritePipeline, "_MIN_PLAUSIBLE_EMMC", 1)
    img = MP._build_installer(tmp_path, ASSETS)
    _fill_holes(tmp_path, img)
    return Card(tmp_path, img)


@pytest.fixture
def direct(tmp_path):
    return Card(tmp_path, DC._build_direct_card(tmp_path, ASSETS))


@pytest.fixture(params=["installer", "direct"])
def card(request):
    return request.getfixturevalue(request.param)


SOUND = "afmdata/sound one.wav"
DEEP = "afmdata/sub/deep.dat"


@real
def test_an_update_is_the_same_card_as_a_build_from_scratch(card):
    out = card.tmp / "out.img"
    card.put(SOUND, RND.randbytes(91234))
    card.build(out)
    assert not card.said("the long way"), card.log
    first = _sha(out)
    assert first == _sha(card.scratch())        # any two builds are the same

    # another file changes, the first one changes again, smaller
    card.put(DEEP, RND.randbytes(50000))
    card.put(SOUND, RND.randbytes(1000))
    ino = os.stat(out).st_ino
    card.build(out)
    assert card.said("Updating the last build")
    assert os.stat(out).st_ino == ino
    assert _sha(out) != first
    assert _sha(out) == _sha(card.scratch())
    assert not card.said("Updating the last build")

    # one goes back to stock: its bytes come back from the original
    card.put(SOUND, ASSETS[SOUND])
    card.build(out)
    assert card.said("Updating the last build")
    assert _sha(out) == _sha(card.scratch())

    # and with nothing changed the card is the original again
    card.put(DEEP, ASSETS[DEEP])
    card.build(out)
    assert card.said("Updating the last build")
    assert _sha(out) == _sha(card.img)


@real
def test_the_mapped_card_holds_what_the_long_way_builds(card, monkeypatch):
    card.put(SOUND, RND.randbytes(91234))
    card.put(DEEP, RND.randbytes(7000))
    mapped = card.build(card.tmp / "mapped.img")

    def refuse(self, *a):
        raise ME.Unsupported("this test wants the long way")
    monkeypatch.setattr(P.WritePipeline, "_run_mapped", refuse)
    long_way = card.build(card.tmp / "long.img")
    assert card.said("the long way: ") or card.said("the long way, ")
    assert not build_record.read(str(long_way))
    a, b = card.files(mapped), card.files(long_way)
    assert sorted(a) == sorted(b)
    assert [k for k in a if a[k] != b[k]] == []


@real
def test_a_build_under_a_new_name_starts_from_the_last_one(card):
    first = card.tmp / "first.img"
    card.put(SOUND, RND.randbytes(5000))
    card.build(first)
    was = _sha(first)
    card.put(SOUND, RND.randbytes(80000))
    second = card.build(card.tmp / "second.img", update_from=str(first))
    assert card.said("Updating the last build")
    assert _sha(first) == was
    assert _sha(second) == _sha(card.scratch())


def _edit_game_fs(card, commands):
    """Run debugfs *commands* on the game partition of a direct card."""
    raw = bytearray(card.read_bytes())
    fs = card.parent / "game.fs"
    fs.write_bytes(raw[4001 * 512:(4001 + 16387) * 512])
    for c in commands:
        subprocess.run([MP._tool("debugfs"), "-w", "-R", c, str(fs)],
                       check=True, capture_output=True)
    raw[4001 * 512:(4001 + 16387) * 512] = fs.read_bytes()
    card.write_bytes(raw)
    return fs


@real
def test_a_live_file_the_repair_touches_keeps_its_contents(tmp_path):
    """Medieval Madness: e2fsck corrects inodes of files the build never
    reads.  Their data is not on the stage, so it must not be taken from it."""
    img = DC._build_direct_card(tmp_path, ASSETS)
    live = "/home/debian/emumm/afmdata/live.bin"
    fs = _edit_game_fs(img, [f'sif "{live}" links_count 5'])
    assert subprocess.run([MP._tool("e2fsck"), "-fn", str(fs)],
                          capture_output=True).returncode == 4
    card = Card(tmp_path, img)
    card.put(SOUND, RND.randbytes(91234))
    out = card.build(tmp_path / "out.img")
    assert card.said("tidying it with e2fsck")
    assert card.files(out)[live[1:]][0] == ASSETS["afmdata/live.bin"]
    card.put(SOUND, RND.randbytes(200))
    card.build(out)
    assert card.said("Updating the last build")
    assert _sha(out) == _sha(card.scratch())


@real
def test_the_other_name_of_a_hard_linked_file_keeps_its_contents(tmp_path):
    """Writing one name leaves the other on the old inode, whose link count
    drops: that inode changed, its data did not."""
    img = DC._build_direct_card(tmp_path, ASSETS)
    base = "/home/debian/emumm/afmdata"
    _edit_game_fs(img, [f'ln "{base}/live.bin" "{base}/twin.bin"',
                        f'sif "{base}/live.bin" links_count 2'])
    card = Card(tmp_path, img)
    new = RND.randbytes(40000)
    card.put("afmdata/live.bin", new)
    out = card.build(tmp_path / "out.img")
    got = card.files(out)
    assert got[base[1:] + "/live.bin"][0] == new
    assert got[base[1:] + "/twin.bin"][0] == ASSETS["afmdata/live.bin"]


@real
def test_a_build_that_was_touched_or_not_finished_starts_from_the_original(
        direct):
    card, out = direct, direct.tmp / "out.img"
    card.put(SOUND, RND.randbytes(9000))
    card.build(out)
    good = _sha(out)

    with open(out, "r+b") as f:                 # somebody wrote to the card
        f.seek(5000 * 512)
        f.write(b"touched")
    os.utime(out, ns=(1, 1))
    card.build(out)
    assert card.said("the file has changed since it was built")
    assert _sha(out) == good

    build_record.mark_building(str(out))        # a build that never finished
    card.build(out)
    assert card.said("did not finish") and _sha(out) == good

    os.utime(card.img, ns=(1, 1))               # a different original
    card.build(out)
    assert card.said("a different original") and _sha(out) == good

    rec = build_record.read(str(out))           # another maker's build
    rec["maker"] = "someone"
    build_record.write(str(out), rec)
    card.build(out)
    assert card.said("not a build of this game") and _sha(out) == good


@real
def test_a_refused_or_cancelled_build_leaves_the_last_one(direct,
                                                          monkeypatch):
    card, out = direct, direct.tmp / "out.img"
    card.put(SOUND, RND.randbytes(9000))
    card.build(out)
    good = _sha(out)
    card.put(SOUND, RND.randbytes(30 << 20))    # does not fit on the card
    done = {}
    pipe = card.pipe(out)
    pipe._done = lambda ok, msg: done.update(ok=ok, msg=msg)
    pipe.run()
    assert done["ok"] is False and "did not fit" in done["msg"]
    assert _sha(out) == good
    assert P.build_update_reason(str(card.img), str(card.project),
                                 str(out)) is None

    card.put(SOUND, RND.randbytes(4000))
    pipe = card.pipe(out)
    pipe._done = lambda ok, msg: done.update(ok=ok, msg=msg)
    edit = pipe._edit_game_partition

    def then_cancel(*a, **k):
        edit(*a, **k)
        pipe.cancel()
    pipe._edit_game_partition = then_cancel
    done.clear()
    pipe.run()
    assert done["ok"] is False
    assert _sha(out) == good
    card.build(out)
    assert card.said("Updating the last build")


@real
def test_an_update_that_dies_half_way_is_not_left_looking_finished(
        direct, monkeypatch):
    card, out = direct, direct.tmp / "out.img"
    card.put(SOUND, RND.randbytes(9000))
    card.build(out)
    card.put(SOUND, RND.randbytes(9000))

    def dies(self, original, output, last=(), progress=None):
        with open(output, "r+b") as f:
            f.seek(5000 * 512)
            f.write(b"half")
        raise OSError("the disk went away")
    with monkeypatch.context() as m:
        m.setattr(ME.Delta, "apply", dies)
        done = {}
        pipe = card.pipe(out)
        pipe._done = lambda ok, msg: done.update(ok=ok, msg=msg)
        try:
            pipe.run()
        except OSError:
            pass
        assert done.get("ok") is not True
    assert not out.exists()
    assert not build_record.read(str(out))
    card.build(out)
    assert _sha(out) == _sha(card.scratch())


# --- the pieces, on any host -------------------------------------------------

class _Ex:
    def __init__(self, rc):
        self.rc = rc

    def run(self, cmd, timeout=120):
        if self.rc:
            raise CommandError(cmd, self.rc, "said this")
        return "fine\n"


def test_an_exit_code_is_the_commands_own():
    assert run_code(_Ex(0), "x") == (0, "fine")
    assert run_code(_Ex(4), "x") == (4, "said this")
    with pytest.raises(CommandError):
        run_code(_Ex(-1), "x")                  # a timeout is not an exit code


def test_no_command_reads_its_exit_code_through_the_outer_shell():
    """``wsl.exe -- bash -c 'cmd; echo $?'`` always says 0: the shell wsl.exe
    puts around the line expands it first, so a damaged card passed."""
    root = os.path.dirname(os.path.abspath(P.__file__))
    for name in os.listdir(root):
        if name.endswith(".py"):
            text = open(os.path.join(root, name), encoding="utf-8").read()
            assert "echo __RC__$?" not in text, name


def test_a_delta_puts_the_originals_bytes_back(tmp_path):
    stock = RND.randbytes(100000)
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(stock)
    b.write_bytes(stock)
    with open(b, "r+b") as f:
        f.seek(5000)
        f.write(b"\1" * 3000)
    ME.Delta().apply(str(a), str(b), [[5000, 3000, "x"]], lambda *_: None)
    assert b.read_bytes() == stock


def test_another_makers_record_is_not_updated(tmp_path):
    out = tmp_path / "out.img"
    assert P.build_update_reason("o", "p", str(out)) == (
        "there is no record of a build here")
