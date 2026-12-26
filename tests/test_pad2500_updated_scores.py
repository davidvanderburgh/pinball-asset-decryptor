"""PAD-2500: a game updated inside an American Pinball / Pinball Brothers multi-boot keeps its settings and scores.

The machine keeps them in a folder named after the version, so the new multi-boot says which older folder each updated
version takes them from (carry.txt; the launchers' own tests are codeselect/test/padselect_{ap,pb,spk}_test.sh)."""
import json
import os
import types

import pytest

from tests.test_mkapmulti import build, lov, pkg, sel, two, unzip  # noqa: F401  (fixtures)

import diffmulti                                                    # noqa: E402  (test_mkapmulti put it on the path)
import mkapmulti as m                                               # noqa: E402


def _p(*versions):
    return [types.SimpleNamespace(version=v) for v in versions]


def test_a_game_that_did_not_move_keeps_its_folder_whatever_the_others_do():
    before = diffmulti.slugs_of(_p("1.0", "2.0", "2.0"))
    assert before == ["2.0", "2.0-2"]
    was = {1: ["2.0"], 2: ["2.0-2"]}
    # the first of the two 2.0 games moves on: the second must not fall into its folder
    assert diffmulti.slugs_of(_p("1.0", "2.2", "2.0"), was) == ["2.2", "2.0-2"]
    assert diffmulti.slugs_of(_p("1.0", "2.0", "2.0"), was) == before


def test_a_new_game_never_takes_a_folder_that_holds_another_games_scores():
    # game 1 leaves 2.0 for 2.2 and a new game of version 2.0 joins: 2.0's scores are game 1's
    got = diffmulti.slugs_of(_p("1.0", "2.2", "2.0"), {1: ["2.0"]})
    assert got[0] == "2.2" and got[1] != "2.0"


def test_was_is_read_and_a_bad_one_refused():
    assert diffmulti.parse_was(["1=2.0", "3=2.2,2.0"]) == {1: ["2.0"], 3: ["2.2", "2.0"]}
    assert diffmulti.parse_was(None) == {}
    with pytest.raises(diffmulti.Refused):
        diffmulti.parse_was(["x=2.0"])


def _look(path, capsys):
    capsys.readouterr()
    assert m.main(["inspect", "--pkg", path, "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def _carry(path):
    z = unzip(path)
    hit = [n for n in z.namelist() if n.endswith("/" + diffmulti.CARRY)]
    return "\n".join(l for l in z.read(hit[0]).decode().splitlines() if not l.startswith("#")) if hit else None


def test_an_updated_version_names_its_older_folders_newest_first(two, sel, tmp_path, capsys):  # noqa: F811
    rc, first = build(two, sel, tmp_path)
    assert rc == 0 and _carry(first) is None
    was = _look(first, capsys)["images"][1]["was"]
    assert len(was) == 1

    def again(n, folder):
        d = tmp_path / folder
        d.mkdir()
        new = pkg(d, "lov-gamecode_26.%s-mod.pkg" % n, lov(n.encode(), new__file=b"n"), umlaut=True)
        return new, d

    new, d = again("09.01", "u1")
    rc, second = build((two[0], new), sel, d, "--was", "1=" + ",".join(was))
    assert rc == 0
    look = _look(second, capsys)["images"][1]["was"]
    assert look[1:] == was and look[0] != was[0]
    assert _carry(second).split() == look
    # updated once more: both older folders, so a machine that skipped the middle one still finds its scores
    new, d = again("10.01", "u2")
    rc, third = build((two[0], new), sel, d, "--was", "1=" + ",".join(look))
    assert rc == 0
    assert _carry(third).split()[1:] == look
    # built again without moving: the older folders stay named
    third_was = _look(third, capsys)["images"][1]["was"]
    os.makedirs(tmp_path / "same")
    rc, same = build((two[0], new), sel, tmp_path / "same", "--was", "1=" + ",".join(third_was))
    assert rc == 0 and _carry(same) == _carry(third)


def test_a_moment_without_memory_does_not_end_an_iso_update(tmp_path, monkeypatch):
    """WSL's bridge to a Windows drive answers ENOMEM for a moment on a busy computer: the copy waits and goes on in
    smaller pieces, any other error still ends it at once, and so does one that lasts."""
    import errno
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu"))
    import isoedit
    monkeypatch.setattr(isoedit.time, "sleep", lambda _s: None)

    class Busy:
        def __init__(self, code, times):
            self.code, self.times, self.took = code, times, b""

        def write(self, view):
            if self.times:
                self.times -= 1
                raise OSError(self.code, "no")
            self.took += bytes(view)
            return len(view)

    data = os.urandom(isoedit.SMALL * 3 + 5)
    f, view = Busy(errno.ENOMEM, 4), memoryview(data)
    first = isoedit.write_some(f, view)
    assert first == isoedit.SMALL
    view = view[first:]
    while view:
        view = view[isoedit.write_some(f, view):]
    assert f.took == data
    with pytest.raises(OSError):
        isoedit.write_some(Busy(errno.EIO, 1), memoryview(data))
    monkeypatch.setattr(isoedit, "NO_MEMORY_WAIT", -1.0)
    with pytest.raises(OSError):
        isoedit.write_some(Busy(errno.ENOMEM, 1), memoryview(data))
