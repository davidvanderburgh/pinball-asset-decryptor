"""PAD-2364: a title's custom modes go along when its project moves to a newer version, and stay (said) when the app
does not know that version."""
import os

import pytest

from pinball_decryptor.core import staged_modes, version_modes as VM
from tests.test_pad2363_title_modes import CAPS, PC, pcs, storm        # noqa: F401 - pcs is a fixture


def _words(lines):
    return "\n".join(t for _lv, t in lines)


@pytest.fixture
def move(tmp_path, monkeypatch):
    """Two projects of one PC: the old version's and the new one's."""
    def make(cap, old, new, new_file=None):
        a = PC(tmp_path, monkeypatch, cap, "old", label=old)
        b = PC(tmp_path, monkeypatch, cap, "new", label=new)
        b.root = a.root
        return a, b
    return make


@pytest.mark.parametrize("a,b,same", [
    ("3.03", "v03.03", True), ("0.925", "00.925", True), ("1.10", "1.1", False), ("1.0", "1.0.0", True),
    ("2026.09.15", "2026.09.15.11", None), ("", "1.0", None), ("4.1", "4.1.2", False), ("1.7", "1.07", True)])
def test_versions_are_compared_by_their_numbers(a, b, same):
    assert VM._same_version(a, b) is same


def test_every_title_says_its_version():
    for cap in CAPS:
        mod = staged_modes.module(cap)
        for t in mod.titles():
            home = type("H", (), {"mod": mod, "label": t["label"]})
            v = VM._port_version(home)
            assert v == "" or any(c.isdigit() for c in v), t["label"]


def test_modes_move_to_the_new_version(move):
    a, b = move("jjp_modes", "Sonic-v00.925", "Sonic-v00.926")
    storm(a)
    a.put("scorefeed.cfg", "key = mine\n")
    b.put("own.mode", "name = My Own\nkind = timed\n")
    p = VM.plan(a.mfr, a.project, b.project, dst_version="00.926")
    assert p["state"] == "carry" and p["names"] == ["Fire Storm"], p
    res = VM.carry(p)
    assert res["moved"] == ["Fire Storm"], res
    assert {"Fire Storm", "My Own"} <= set(b.modes()) and "Fire Storm" in a.modes()
    assert b.read("scorefeed.cfg") == "key = mine\n" and b.read("boom.wav") == a.read("boom.wav")
    # again: nothing doubled
    VM.carry(VM.plan(a.mfr, a.project, b.project))
    assert sorted(b.modes()) == ["Fire Storm", "My Own"]


def test_a_mode_already_changed_there_stays(move):
    a, b = move("jjp_modes", "Sonic-v00.925", "Sonic-v00.926")
    storm(a)
    storm(b, a.read("fire_storm.mode").replace("30", "45"))
    res = VM.carry(VM.plan(a.mfr, a.project, b.project))
    assert res["moved"] == [] and "45" in b.read("fire_storm.mode") and "fire_storm.mode" in _words(res["lines"])


def test_an_unknown_version_leaves_them_behind_and_says_so(move):
    a, b = move("jjp_modes", "Sonic-v00.925", "Sonic-v00.926")
    storm(a)
    p = VM.plan(a.mfr, a.project, b.project, dst_version="00.950")
    assert p["state"] == "unknown" and "Fire Storm" in _words(p["lines"])
    assert VM.carry(p)["moved"] == [] and b.modes() == []


def test_one_port_for_two_versions_is_said(move):
    a, b = move("bof_modes", "dune-2026.11.10", "dune-2026.11.10")
    storm(a)
    assert VM.plan(a.mfr, a.project, b.project, dst_version="2026.11.10")["state"] == "same"
    p = VM.plan(a.mfr, a.project, b.project, dst_version="2026.12.20")
    assert p["state"] == "same" and p["lines"][0][0] == "warning" and "2026.12.20" in _words(p["lines"])


def test_no_modes_nothing_said(move):
    a, b = move("ap_modes", "houdini-21.10.25", "houdini-21.10.25")
    assert VM.plan(a.mfr, a.project, b.project)["lines"] == []
    assert not os.path.isdir(a.folder)
