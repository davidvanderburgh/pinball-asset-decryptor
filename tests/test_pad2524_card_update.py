"""PAD-2524: updating a finished multi-boot card where it is (Spike 1 and Chicago Gaming share tools/spike2_emu/
cardmulti.py).  The card here is a bare ext4 partition with a game folder in it, so the test needs root on Linux."""
import contextlib
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools", "spike2_emu"), ROOT]
import cardmulti as c                                               # noqa: E402
import packupdate as pu                                             # noqa: E402

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or os.geteuid() != 0
                                or not shutil.which("mkfs.ext4") or not os.path.exists("/dev/loop-control"),
                                reason="mounts a card: root on Linux")
KB = 1024


class Bare(c.CardMulti):
    key, tool, maker, ext = "bare", "bare", "Bare", ".img"
    conf_header = ["# a card"]

    def _reader(self, path):
        return c.Ext4Reader(open(path, "rb"), 0, os.path.getsize(path))

    def open_card(self, path):
        return self.card(path, "GAME", "Game", "1", self._reader(path), "GAME")

    def linkable(self, rel, entry):
        return entry.size > 100

    def read_card(self, path):
        return self._reader(path), self.boot, "GAME"

    @contextlib.contextmanager
    def games(self, path, need):
        with c.loop(path) as dev:
            c.fsck(dev, "card")
            with c.mounted(dev) as root:
                yield root
            c.fsck(dev, "card")

    def menu_files(self, pkgs, slugs):
        return {"first": b"GAME\n"}

    def lay_menu(self, root, pkgs, slugs):
        with open(os.path.join(root, "start"), "w") as f:
            f.write("menu")
        os.chmod(os.path.join(root, self.boot, "first"), 0o755)     # Chicago Gaming's start.sh is made to run here

    def is_hooked(self, reader, boot, first):
        return c.lookup(reader, "start") is not None


def card(path, files):
    """A partition of 64 MB, holding GAME/ with *files*"""
    src = str(path) + ".d"
    shutil.rmtree(src, ignore_errors=True)
    for rel, data in files.items():
        out = os.path.join(src, "GAME", rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as f:
            f.write(data)
    with open(path, "wb") as f:
        f.truncate(64 * c.MB)
    subprocess.run(["mkfs.ext4", "-q", "-F", "-d", src, str(path)], check=True)
    shutil.rmtree(src)
    return str(path)


def game(v, own=1):
    big = {"d/film%d" % i: hashlib.sha256(b"%d" % i).digest() * (64 * 32) for i in range(6)}
    return {"game": b"prog" + v, "x/art": v * (own * 300 * KB), "conf": b"c", **big}


@pytest.fixture
def cards(tmp_path):
    os.mkdir(tmp_path / "in")
    return [card(tmp_path / "in" / ("%s.img" % n), game(n.encode())) for n in ("a", "b", "c")]


def run(cmd, paths, out, *more, tool=Bare):
    args = [cmd, "--primary", paths[0]]
    for p in paths[1:]:
        args += ["--extra", p]
    a = tool().parser().parse_args(args + ["--out" if cmd == "build" else "--card", out] + list(more))
    m = tool()
    try:
        return getattr(m, a.cmd)(a)
    except c.Refused as e:
        print("error: %s" % e)
        return 2


def tree(path):
    """Everything on the card but when it was written"""
    r = c.Ext4Reader(open(path, "rb"), 0, os.path.getsize(path))
    files, dirs, links = c.walk(r, 2)
    out = {n: (r.read_file_bytes(i), stat.S_IMODE(i["mode"]), i["uid"]) for n, (_no, i) in files.items()
           if not n.endswith("build.json")}
    out.update({n + "/": stat.S_IMODE(i["mode"]) for n, i in dirs.items()})
    return dict(out, **links)


def build_json(path):
    r = c.Ext4Reader(open(path, "rb"), 0, os.path.getsize(path))
    return json.loads(r.read_file_bytes(r.read_inode(c.lookup(r, "pad_boot/build.json"))))


def inode(path, name):
    return c.lookup(c.Ext4Reader(open(path, "rb"), 0, os.path.getsize(path)), name)


def as_new(tmp_path, paths, out):
    new = str(tmp_path / "new.img")
    assert run("build", paths, new, "--force") == 0
    assert tree(out) == tree(new)
    strip = [{k: v for k, v in r.items()} for r in build_json(out)["images"]]
    assert strip == build_json(new)["images"]
    assert run("verify", paths, out) == 0


def test_only_the_changed_game_is_written(cards, tmp_path, capsys):
    out = str(tmp_path / "multi.img")
    assert run("build", cards, out) == 0
    kept, shared = inode(out, "pad_boot/b/x/art"), inode(out, "pad_boot/c/d/film1")
    card(cards[2], game(b"C"))
    os.rename(cards[1], cards[1] + ".away")
    before = open(out, "rb").read()
    capsys.readouterr()
    assert run("update", cards, out, "--dry-run") == 0
    text = capsys.readouterr().out
    assert "layout bare-in-place" in text and "update-source 1 img1 missing" in text and "img2 changed" in text
    assert "update-peak 0" in text and "update-files 2 img2 3 " in text and open(out, "rb").read() == before
    assert run("update", cards, out) == 0
    os.rename(cards[1] + ".away", cards[1])
    assert inode(out, "pad_boot/b/x/art") == kept and inode(out, "pad_boot/c/d/film1") == shared == inode(
        out, "GAME/d/film1")
    as_new(tmp_path, cards, out)


def test_added_moved_and_taken_out(cards, tmp_path):
    out = str(tmp_path / "multi.img")
    a, b, d = cards
    assert run("build", [a, b], out) == 0
    assert run("update", [a, d, b], out) == 0
    as_new(tmp_path, [a, d, b], out)
    assert run("update", [a, d], out) == 0
    as_new(tmp_path, [a, d], out)


def test_another_first_game_is_another_card(cards, tmp_path, capsys):
    """Built anew, and a game whose own card is gone comes out of the old one"""
    out = str(tmp_path / "multi.img")
    assert run("build", cards, out) == 0
    card(cards[0], game(b"A"))
    os.rename(cards[1], cards[1] + ".away")
    assert run("update", cards, out, "--dry-run") == 0
    assert "layout bare-whole" in capsys.readouterr().out
    assert run("update", cards, out) == 0
    os.rename(cards[1] + ".away", cards[1])
    as_new(tmp_path, cards, out)


def test_the_folder_it_drops_makes_room(cards, tmp_path, capsys):
    out = str(tmp_path / "multi.img")
    big = card(tmp_path / "in" / "c.img", game(b"c", own=40))       # 12 MB of its own: only one of them fits
    assert run("build", [cards[0], big], out) == 0
    card(tmp_path / "in" / "c.img", game(b"C", own=40))
    assert run("update", [cards[0], big], out) == 0
    as_new(tmp_path, [cards[0], big], out)
    card(tmp_path / "in" / "c.img", game(b"D", own=110))
    before = tree(out)
    capsys.readouterr()
    assert run("update", [cards[0], big], out) == 2
    assert "the other versions need" in capsys.readouterr().out and tree(out) == before


def test_one_that_was_cut_short_is_known_and_finished(cards, tmp_path, capsys):
    out = str(tmp_path / "multi.img")
    assert run("build", cards, out) == 0
    card(cards[2], game(b"C"))

    class Cut(Bare):
        def lay_version(self, pkg, dest, placed):
            os.mkdir(dest)
            raise c.Refused("the power went")
    assert run("update", cards, out, tool=Cut) == 2
    capsys.readouterr()
    assert run("verify", cards, out) == 1
    assert run("inject", cards, out, "--titles", "A;B;C") == 2
    assert capsys.readouterr().out.count(pu.UNFINISHED) == 2
    rep = Bare().inspect(out)
    assert pu.UNFINISHED in rep["warnings"] and rep["trees"]["recorded"] and rep["trees"]["dirty"] == [2]
    assert rep["trees"]["images"][2]["source_changed"] is True
    assert run("update", cards, out) == 0
    as_new(tmp_path, cards, out)
    assert not Bare().inspect(out)["trees"]["dirty"]


def test_words_alone(cards, tmp_path):
    out = str(tmp_path / "multi.img")
    assert run("build", cards, out) == 0
    was = tree(out)
    for p in cards:
        os.unlink(p)
    assert run("update", cards, out, "--titles", "X;Y;Z") == 0
    now = tree(out)
    assert {n for n in now if now[n] != was.get(n)} == {"pad_boot/images.conf"} and len(now) == len(was)


def test_a_run_that_ends_leaves_no_loop_device(cards):
    with c.loop(cards[0]) as dev:
        assert cards[0] in subprocess.run(["losetup", dev], capture_output=True, text=True).stdout
    assert cards[0] not in subprocess.run(["losetup", "-a"], capture_output=True, text=True).stdout
