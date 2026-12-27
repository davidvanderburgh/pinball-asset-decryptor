"""PAD-2581: clicking Network after Play options stood still for seconds. Opening Play options worked out the same
things thousands of times (which card this is, which ports there are), refreshed itself twice, and worked out the Start
menu tab's pages for nobody. A refresh asks each question once now, and the next refresh asks again."""

import json
import os
import shutil
import threading

import pytest

from pinball_decryptor.core import one_look as OL
from pinball_decryptor.core import staged_changes as SC
from pinball_decryptor.plugins.stern import mode_project as MP
from tests.webui_harness import web_app


_PORTS = MP.PORTS_DIR


def _count(monkeypatch, obj, name):
    real, calls = getattr(obj, name), []

    def counted(*a, **k):
        calls.append(a)
        return real(*a, **k)
    monkeypatch.setattr(obj, name, counted)
    return calls


def test_a_look_works_each_thing_out_once_and_the_next_one_again():
    seen = []
    ask = lambda: OL.once("k", lambda: seen.append(1) or len(seen))     # noqa: E731
    assert (ask(), ask()) == (1, 2)                                     # no look: always worked out
    with OL.one_look():
        assert ask() == 3
        with OL.one_look():                                             # part of the outer one
            assert ask() == 3
        assert ask() == 3
        OL.look_again()
        assert ask() == 4
    assert ask() == 5


def test_a_look_ends_on_an_error_keeps_no_failure_and_is_its_threads_own():
    with pytest.raises(ValueError):
        with OL.one_look():
            OL.once("k", lambda: 1)
            raise ValueError
    assert OL.once("k", lambda: 2) == 2
    with OL.one_look():
        with pytest.raises(OSError):
            OL.once("bad", lambda: open(os.path.join("no", "such", "file")))
        assert OL.once("bad", lambda: "read now") == "read now"
        OL.once("k", lambda: "mine")
        got = []
        t = threading.Thread(target=lambda: got.append(OL.once("k", lambda: "theirs")))
        t.start()
        t.join()
        assert got == ["theirs"]


def test_the_ports_are_listed_once_a_look_and_a_new_one_is_seen_by_the_next(tmp_path, monkeypatch):
    names = ["godzilla_pro-1.16.port", "star_wars_le-1.31.port"]
    ports = tmp_path / "ports"
    ports.mkdir()
    shutil.copyfile(os.path.join(_PORTS, names[0]), ports / names[0])
    monkeypatch.setattr(MP, "PORTS_DIR", str(ports))
    monkeypatch.setattr(MP, "_is_listed", lambda p, listed: True)
    calls = _count(monkeypatch, MP, "_all_profiles")
    with OL.one_look():
        first = MP.profiles()
        first["mine"] = None                                            # the caller's own copy
        assert "mine" not in MP.profiles() and len(calls) == 1
        assert "star_wars_le_1_31" not in first
    shutil.copyfile(os.path.join(_PORTS, names[1]), ports / names[1])
    with OL.one_look():
        assert "star_wars_le_1_31" in MP.profiles()


def test_opening_a_play_options_page_refreshes_once_and_leaves_practice_to_its_own_tab(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        w.call("ui.select_tab", "card")
        w.drain()
        po = w.window.service("playopts")
        shown = _count(monkeypatch, po, "publish")
        practice = _count(monkeypatch, po, "_practice")
        w.call("playopts.open_sub", "insider")
        assert len(shown) == 1 and practice == []
        assert w.ctx.store.get("shell", "tab") == "playopts"
        w.call("playopts.open_sub", "")                                 # already open: the page still changes
        assert po.get("sub") == "" and len(shown) == 2


def test_a_part_of_the_refresh_never_holds_its_look_while_other_work_runs(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        w.drain()
        po = w.window.service("playopts")

        def walk():
            n = 0
            for _part in po.publish_parts():
                assert getattr(OL._HERE, "got", None) is None
                n += 1
            return n
        assert w.run(walk) > 5


def _copied(tmp_path, there):
    """A project copied from *there*, whose settings name two sound files kept in it."""
    here = tmp_path / "copy"
    own = SC.checksums.CUT_SONGS_DIR
    (here / own).mkdir(parents=True)
    (here / own / "a.wav").write_bytes(b"a")
    (here / own / "b.wav").write_bytes(b"b")
    (here / SC.SIDE_CAR).write_text(json.dumps(
        {"audio": {n: str(there / own / n) for n in ("a.wav", "b.wav")}}), encoding="utf-8")
    return here, own


def test_a_copied_projects_files_are_found_by_listing_each_folder_once(tmp_path, monkeypatch):
    there = tmp_path / "first"
    here, own = _copied(tmp_path, there)
    want = {n: str(here / own / n) for n in ("a.wav", "b.wav")}
    data = json.loads((here / SC.SIDE_CAR).read_text(encoding="utf-8"))
    got, left = SC._own_files(data, str(here))
    assert {k: os.path.normcase(v) for k, v in got["audio"].items()} == \
        {k: os.path.normcase(v) for k, v in want.items()} and not left
    # the first project still there: its files are the ones used, and nothing is asked file by file
    shutil.copytree(here / own, there / own)
    asked = _count(monkeypatch, SC.os.path, "isfile")
    got, left = SC._own_files(data, str(here))
    assert got == data and left and asked == []


def test_a_settings_copy_from_a_look_is_the_callers_own(tmp_path):
    there = tmp_path / "first"
    here, own = _copied(tmp_path, there)
    shutil.copytree(here / own, there / own)
    with OL.one_look():
        first = SC.load(str(here))
        assert first["audio"]
        first["audio"].clear()
        assert SC.load(str(here))["audio"]
