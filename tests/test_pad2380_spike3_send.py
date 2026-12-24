"""PAD-2380: Send to machine takes a Spike 3 card's menu and test card.  Their menu lives on the game partition, the
game a menu started hides that partition, and a test card keeps the whole game in a folder of its own."""
import os
import re

import pytest

from pinball_decryptor.core import remote_send as R
from tests.test_remote_send import STOCK_ROOT, FakeTarget, FullMachine

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIG = bytes(range(256)) * 8192                       # 2 MiB
OTHER = bytes(reversed(range(256))) * 8192
CONF = b"title=TEST CARD\n testcard = on\n"
MENU = b"title=A\nimage=0\n"

#: a one-game Spike 3 card: big files, a small one, the program
GAME = {
    "assets": ("dir",),
    "assets/video": ("dir",),
    "assets/video/one.pck": ("file", BIG),
    "assets/video/two.pck": ("file", OTHER),
    "assets/small.cfg": ("file", b"small"),
    "game": ("file", b"\x7fELF" + BIG, {"mode": 0o755}),
}


def in_folder(spec, folder, **more):
    """*spec* as a menu or test card has it: the game's tree in ``pad/<folder>``, the menu beside it."""
    out = {"pad": ("dir",), "pad/" + folder: ("dir",), "assets": ("link", "/games/pad/%s/assets" % folder), "game": ("file", b"#!/bin/sh\n# the menu\n", {"mode": 0o755})}
    out.update({"pad/%s/%s" % (folder, p): e for p, e in spec.items()})
    out.update(more)
    return out


TESTCARD = in_folder(GAME, "img0", **{"pad/images.conf": ("file", CONF)})
MENUCARD = in_folder(GAME, "img0", **{"pad/images.conf": ("file", MENU)})


def s3(games):
    return FakeTarget(games, STOCK_ROOT, platform="stern-spike3")


class Machine(FullMachine):
    """A Spike 3 machine: *games* is its game partition; *bound* the folder a menu's game has over /games."""

    def __init__(self, games, bound="", mountable=True):
        super().__init__(games=games, root=STOCK_ROOT)
        self.bound, self.mountable, self.hidden, self.uploads = bound, mountable, {}, []
        if bound:
            whole = {p: e for p, e in self.fs.items() if p.startswith("/games/")}
            for p in whole:
                del self.fs[p]
            self.hidden = whole
            pre = "/games/" + bound + "/"
            self.fs.update({"/games/" + p[len(pre):]: e for p, e in whole.items() if p.startswith(pre)})

    def mounts(self):
        return super().mounts() + ([("/dev/mmcblk0p3", "/games")] if self.bound else [])

    def mount_dev(self, dev, path):
        self.events.append(("mount", dev, path))
        if self.mountable:
            self.rw[path] = True
            self.fs.update({path + p[len("/games"):]: e for p, e in self.hidden.items()})
        return self.mountable

    def umount_part(self, path):
        self.events.append(("umount", path))
        self.whole = {"/games" + p[len(path):]: e for p, e in self.fs.items() if p.startswith(path + "/")}
        self.fs = {p: e for p, e in self.fs.items() if not p.startswith(path + "/")}

    def _w(self, path):
        at = R.TEMP_MOUNT + "/games"
        if not (path.startswith(at + "/") and self.rw.get(at)):
            super()._w(path)

    def upload(self, path, fileobj, size, mode, uid, gid, callback=None):
        self._w(path)                              # whole, not 3 bytes at a time as the base does: these are big
        self.uploads.append(path)
        self.fs[path] = ("file", fileobj.read(), mode)

    def sh(self, script, *a, **k):
        assert "/games/pad/images.conf" in script
        for conf in (R.TESTCARD_CONF, R.GAMES_MENU_CONF):
            if conf in self.fs:
                on = re.search(rb"(?m)^\s*testcard\s*=\s*on\s*$", self.fs[conf][1])
                return 0, "PAD_TESTCARD\n" if on else "PAD_MENU_CARD\n"
        return (0, "PAD_MENU_CARD\n") if self.bound else (1, "")


def games_of(fs):
    return {p: e[1] for p, e in fs.items() if p.startswith("/games/") and e[0] == "file"}


def wanted(spec):
    return {"/games/" + p: e[1] for p, e in spec.items() if e[0] == "file"}


# ------------------------------------------------------------------ what kind of card
@pytest.mark.parametrize("games, kind", [(GAME, "game"), (MENUCARD, "menu"), (TESTCARD, "testcard")])
def test_the_menu_on_the_game_partition_says_what_a_spike_3_card_is(games, kind):
    assert R._image_kind(s3(games)) == kind
    assert R.machine_card_kind(Machine(games)) == kind


def test_a_machine_playing_a_game_its_menu_started_is_a_multi_boot_card():
    m = Machine(MENUCARD, bound="pad/img0")
    assert R.GAMES_MENU_CONF not in m.fs
    assert R.machine_card_kind(m) == "menu"


# ------------------------------------------------------------------ the Send
@pytest.mark.parametrize("before, after", [(GAME, TESTCARD), (TESTCARD, GAME), (GAME, MENUCARD)])
def test_files_the_machine_has_in_another_folder_are_moved_not_sent(before, after):
    m, said = Machine(before), []
    R.sync(s3(after), m, log=lambda line, *_a: said.append(line))
    assert games_of(m.fs) == wanted(after)
    # the game's folders became links to the test card's copy of them, or the links folders again
    assert m.fs["/games/assets"][0] == {"link": "link", "dir": "dir"}[after["assets"][0]]
    assert not any(".pck" in p for p in m.uploads)
    assert any("moved, not sent again" in line for line in said)
    assert not any(p.startswith("/games/pad") for p in m.fs) or after is not GAME
    m.uploads = []
    R.sync(s3(after), m)
    assert m.uploads == []


def test_a_moved_file_that_differs_is_brought_up_to_date():
    new = dict(TESTCARD, **{"pad/img0/assets/video/one.pck": ("file", BIG[:-5] + b"other")})
    m = Machine(GAME)
    R.sync(s3(new), m)
    assert games_of(m.fs) == wanted(new)
    assert not any("one.pck" in p for p in m.uploads)


def test_a_file_with_a_second_name_or_a_changed_one_in_use_is_not_moved():
    new = dict(TESTCARD, **{"pad/img0/assets/video/two.pck": ("file", BIG[:-5] + b"other")})
    m = Machine(GAME)
    m.names = {"/games/assets/video/one.pck": 2}
    m.held = {"/games/assets/video/two.pck"}
    R.sync(s3(new), m)
    assert games_of(m.fs) == wanted(new)
    assert sum(".pck" in p for p in m.uploads) == 2


def test_a_small_changed_file_is_sent_and_a_small_same_one_moved():
    old = dict(GAME, **{"assets/a.txt": ("file", b"one"), "assets/b.txt": ("file", b"two")})
    new = dict(TESTCARD, **{"pad/img0/assets/a.txt": ("file", b"one"), "pad/img0/assets/b.txt": ("file", b"2nd")})
    m = Machine(old)
    R.sync(s3(new), m)
    assert games_of(m.fs) == wanted(new)
    sent = [p for p in m.uploads if ".txt" in p]
    assert len(sent) == 1 and "b.txt" in sent[0]


def test_a_card_without_stat_counts_names_with_ls():
    m = R.SshMachine.__new__(R.SshMachine)
    said = ("-rw-r--r--    1 root     root           512 Jan  1  1970 /games/a b\n"
            "-rw-r--r-- 2 root root 7 2026-01-01 00:00:00 /games/c\ndrwxr-xr-x 1 root root 7 Jan 1 1970 /games/d\n")
    m.sh = lambda script, **k: (0, said if script.startswith("ls ") else "")
    assert m.link_counts(["/games/a b", "/games/c", "/games/d", "/games/gone"]) == {"/games/a b": 1, "/games/c": 2}


def test_a_game_started_from_a_menu_has_the_whole_partition_opened_for_the_send():
    m = Machine(MENUCARD, bound="pad/img0")
    before = games_of(m.fs)
    R.sync(s3(TESTCARD), m)
    at = R.TEMP_MOUNT + "/games"
    assert ("mount", "/dev/mmcblk0p3", at) in m.events and ("umount", at) in m.events
    assert games_of(m.whole) == wanted(TESTCARD)
    assert games_of(m.fs) == before                # the chosen game's own folder was not mistaken for the partition


def test_nothing_changes_when_the_whole_partition_cannot_be_opened():
    m = Machine(MENUCARD, bound="pad/img0", mountable=False)
    before = dict(m.fs)
    with pytest.raises(R.SendError, match="Nothing was changed"):
        R.sync(s3(TESTCARD), m)
    assert m.fs == before


# ------------------------------------------------------------------ the question, the pause, the page
@pytest.mark.parametrize("new, now, says", [
    (TESTCARD, GAME, "Replace a one-game card"), (TESTCARD, MENUCARD, "Replace a PAD multi-boot card"),
    (GAME, MENUCARD, "Replace the multi-boot card"), (TESTCARD, TESTCARD, None), (MENUCARD, GAME, None)])
def test_a_spike_3_send_that_deletes_games_asks_first(monkeypatch, new, now, says):
    import contextlib
    monkeypatch.setattr(R, "open_target", lambda *_a, **_k: contextlib.nullcontext(s3(new)))
    q = R.replace_question("x.raw", Machine(now))
    assert (q is None) if says is None else (says in q and "artition 7" not in q)


def test_the_send_ends_the_spike_3_menu_program():
    a = R.PAUSE_SCRIPT.index("pids_named s3select")
    assert "kill -9 $s" in R.PAUSE_SCRIPT[a:a + 120]


def test_the_page_offers_the_send_for_a_spike_3_card():
    js = open(os.path.join(HERE, "pinball_decryptor", "webui", "static", "js", "tabs", "testcard.js"),
              encoding="utf-8").read()
    why = js[js.index("function sendWhy"):js.index("function growWhy")]
    assert "s.s3" not in why
