"""PAD-2703: a Jersey Jack Write packs only the pieces of the game that changed.

tools/jjp_emu/jjppack.py packs the game and puts the changed pieces into the last ISO; the
pipeline goes the long way (partclone, gzip, split, a new ISO) whenever it cannot.
"""
import gzip
import json
import os
import random
import shutil
import sys

import pytest

from pinball_decryptor.plugins.jjp import pipeline as P
from pinball_decryptor.plugins.jjp.executor import CommandError
from pinball_decryptor.plugins.jjp.manufacturer import _WriteWrapper
from tests.test_isoedit import assert_sound, iso  # noqa: F401
from tests.test_rootpieces import disk, poke, posix, stream  # noqa: F401

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu"))
import isoedit  # noqa: E402
import jjppack  # noqa: E402
import rootpieces  # noqa: E402

PART = "sda3"
PRE = jjppack.FOLDER + "sda3.ext4-ptcl-img.gz."


# ============================================================================ the record
def test_gunzip_reads_past_the_record():
    rec = {"version": 1, "names": ["a"], "content": ["0" * 64] * 26}
    member = jjppack.record_member(rec)
    body = gzip.compress(b"first ") + member
    assert jjppack.split_record(body) == (rec, len(member))
    assert gzip.decompress(body + gzip.compress(b"second")) == b"first second"
    for other in (b"", gzip.compress(b"first "), body + b"\0", body[:-1]):
        assert jjppack.split_record(other) == (None, 0)


# ============================================================================ pack and swap
def put(path, items):
    with isoedit.IsoEdit(str(path)) as ed:
        ed.put(items)
        ed.commit()


def build(stock, out, work, extra=()):
    """What the pipeline has xorriso do on a first build."""
    shutil.copyfile(stock, out)
    put(out, [(jjppack.FOLDER + n, isoedit.file_source(os.path.join(work, n))) for n in sorted(os.listdir(work))]
        + list(extra))


@pytest.fixture
def game(disk, iso, tmp_path):  # noqa: F811
    """``(raw, used, layout, stock ISO, last build, work folder)`` after a first build."""
    raw, used, _total, lay = disk
    stock, out, work = str(tmp_path / "stock.iso"), str(tmp_path / "out.iso"), str(tmp_path / "work")
    shutil.copyfile(iso, stock)
    with isoedit.IsoEdit(stock) as ed:
        ed.remove(jjppack.FOLDER.rstrip("/"))
        # the rest of the installer: without it the ISO is mostly padding, and never has room
        ed.put([(PRE + "aa", gzip.compress(b"the stock game" * 9999)),
                ("/live.squashfs", random.Random(1).randbytes(2 << 20))])
        ed.commit()
    got = jjppack.pack(str(raw), stock, out, work, PART)
    assert got["reuse"] is False and len(got["written"]) == got["pieces"] and "no earlier" in got["why"]
    build(stock, out, work)
    return str(raw), used, lay, stock, out, work


def packed_game(path):
    with isoedit.IsoEdit(path, readonly=True) as ed:
        assert_sound(ed)
        return b"".join(ed.read(jjppack.FOLDER + n) for n in jjppack.game_pieces(ed, PART))


@posix
def test_a_second_build_writes_only_what_changed(game):
    raw, used, lay, stock, out, work = game
    assert gzip.decompress(packed_game(out)) == stream(raw, used, lay)
    poke(raw, used[len(used) // 2])
    got = jjppack.pack(raw, stock, out, work, PART)
    # the changed piece and the first, which carries the record
    assert got["reuse"] and len(got["written"]) == 2 and got["written"][0].endswith("aa")
    before = os.path.getsize(out)
    jjppack.swap(out, work, PART)
    assert gzip.decompress(packed_game(out)) == stream(raw, used, lay)
    assert os.path.getsize(out) < before * 1.3
    assert jjppack.check(out, PART) == {"pieces": got["pieces"]}


@posix
def test_many_builds_in_a_row_stay_right_and_do_not_grow(game):
    raw, used, lay, stock, out, work = game
    first, rnd = os.path.getsize(out), random.Random(2703)
    for i in range(12):
        for b in rnd.sample(used, 2):
            poke(raw, b, rnd.randbytes(300))
        got = jjppack.pack(raw, stock, out, work, PART)
        if got["reuse"]:
            jjppack.swap(out, work, PART)
        else:
            build(stock, out, work)
        assert gzip.decompress(packed_game(out)) == stream(raw, used, lay)
        assert os.path.getsize(out) < first * 1.35


@posix
def test_two_builds_are_never_taken_for_the_same_game(game):
    """The emulator keeps a game unpacked by jjpstore.identity(), which reads each piece's ends only."""
    raw, _used, lay, stock, out, work = game
    seen = [json.dumps(jjppack.jjpstore.identity(out))]
    runs = lay.runs(0, lay.total)
    poke(raw, runs[len(runs) // 2][0] // lay.block_size)
    jjppack.pack(raw, stock, out, work, PART)
    jjppack.swap(out, work, PART)
    seen.append(json.dumps(jjppack.jjpstore.identity(out)))
    assert len(set(seen)) == 2


@posix
def test_the_project_it_carries_is_replaced(game, tmp_path):
    raw, _used, _lay, stock, out, work = game
    for text, parts in ((b"one", ["pad_project.zip"]), (b"two", ["pad_project.zip.000", "pad_project.zip.001"]),
                        (b"", [])):
        f = tmp_path / "p.zip"
        f.write_bytes(text)
        got = jjppack.pack(raw, stock, out, work, PART)
        assert got["reuse"] and got["written"] == []             # the game is the same
        jjppack.swap(out, work, PART, [(str(f), n) for n in parts])
        with isoedit.IsoEdit(out, readonly=True) as ed:
            assert_sound(ed)
            assert [p for p in ed.files() if p.startswith("/pad_project")] == ["/" + n for n in parts]
            assert all(ed.read("/" + n) == text for n in parts)


@posix
def test_a_last_iso_that_does_not_fit_is_not_reused(game, tmp_path):
    raw, _used, _lay, stock, out, work = game

    def why():
        got = jjppack.pack(raw, stock, out, work, PART)
        assert got["reuse"] is False and len(got["written"]) == got["pieces"]
        return got["why"]
    good = open(out, "rb").read()
    # another game's stock ISO
    held = open(stock, "rb").read()
    put(stock, [(PRE + "aa", gzip.compress(b"a newer game" * 9999))])
    assert "another ISO" in why()
    open(stock, "wb").write(held)
    # a piece that is not the one it was built with
    put(out, [(PRE + "ac", b"x" * 5000)])
    assert "not the ones" in why()
    # a second name for the same file: writing into it would change both
    open(out, "wb").write(good)
    os.link(out, tmp_path / "other.iso")
    assert "shared" in why()
    os.unlink(tmp_path / "other.iso")
    # a stock ISO, a cut one, not an ISO
    shutil.copyfile(stock, out)
    assert "not packed this way" in why()
    open(out, "wb").write(good[:len(good) // 2])
    assert why()
    open(out, "wb").write(b"nothing")
    assert "not an ISO" in why()
    open(out, "wb").write(good)
    assert jjppack.pack(raw, stock, out, work, PART)["reuse"]


@posix
def test_an_iso_that_is_mounted_is_not_changed(game, tmp_path, monkeypatch):
    raw, _used, _lay, stock, out, work = game
    loop = tmp_path / "backing_file"
    monkeypatch.setattr(jjppack.glob, "glob", lambda p: [str(tmp_path / "gone"), str(loop)])
    loop.write_text("/somewhere/else.iso\n")
    assert jjppack.pack(raw, stock, out, work, PART)["reuse"]
    loop.write_text(os.path.realpath(out) + "\n")
    got = jjppack.pack(raw, stock, out, work, PART)
    assert got["reuse"] is False and "mounted" in got["why"]


@posix
def test_no_room_on_the_drive_packs_everything(game, monkeypatch):
    raw, used, _lay, stock, out, work = game
    poke(raw, used[700])
    monkeypatch.setattr(jjppack.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(1, 1, 1000))
    got = jjppack.pack(raw, stock, out, work, PART)
    assert got["reuse"] is False and len(got["written"]) == got["pieces"] == len(os.listdir(work))


@posix
@pytest.mark.parametrize("where", ["put", "hash_sources"])
def test_a_stop_leaves_the_last_iso_as_it_was(game, monkeypatch, where):
    raw, used, _lay, stock, out, work = game
    poke(raw, used[700])
    jjppack.pack(raw, stock, out, work, PART)
    was, size = packed_game(out), os.path.getsize(out)

    def stop(*a, **k):
        raise KeyboardInterrupt
    if where == "put":
        real = isoedit.IsoEdit.put

        def half(self, items, **k):
            real(self, items, **k)
            raise KeyboardInterrupt
        monkeypatch.setattr(isoedit.IsoEdit, "put", half)
    else:
        monkeypatch.setattr(isoedit, "hash_sources", stop)
    with pytest.raises(KeyboardInterrupt):
        jjppack.swap(out, work, PART)
    assert packed_game(out) == was and os.path.getsize(out) == size
    monkeypatch.undo()


@posix
def test_the_command_line(game, capsys):
    raw, used, _lay, stock, out, work = game
    poke(raw, used[-1])
    assert jjppack.main(["check", "--iso", stock]) == 1
    assert "Failed: it was not packed this way" in capsys.readouterr().out


# ============================================================================ the pipeline
class Ex:
    shares_host_tmp = False

    def __init__(self, answers):
        self.answers, self.cmds = answers, []

    def to_exec_path(self, p):
        return str(p).replace("\\", "/")

    def run(self, cmd, timeout=None):
        self.cmds.append(cmd)
        return ""

    def stream(self, cmd, timeout=None):
        self.cmds.append(cmd)
        verb = next((v for v in ("pack", "swap", "check") if " %s --part" % v in cmd), None)
        got = self.answers[verb]
        if got is None:
            raise CommandError(cmd, 127, "python3: command not found")
        yield "Completed: 50%"
        yield "Result: " + json.dumps(got)


def pipe(tmp_path, answers, cls=P.StandaloneModPipeline):
    p = object.__new__(cls)
    p.executor, p.assets_folder, p.image_path = Ex(answers), str(tmp_path), str(tmp_path / "gnr.iso")
    p.cancelled, p._iso_mount, p._raw_img_path, p._wsl_img = False, None, "/r.raw", "/r.raw"
    p.carry = None
    p.logs = []
    p.log = lambda m, lvl="info": p.logs.append(m)
    p.on_progress = lambda *a, **k: None
    p.long_way = []
    p._pack_in_one_stream = p.long_way.append
    p._verify_iso_joliet = lambda iso: None
    return p


SOME = {"reuse": True, "pieces": 25, "written": ["aa", "ab"], "bytes": 1 << 30, "why": ""}
ALL = {"reuse": False, "pieces": 25, "written": ["aa"] * 25, "bytes": 5 << 30, "why": ""}


def test_a_small_change_goes_into_the_last_iso(tmp_path):
    (tmp_path / "gnr_modified.iso").write_bytes(b"last")
    p = pipe(tmp_path, {"pack": SOME, "swap": {"bytes": 9, "spare": 0}, "check": {"pieces": 25}})
    p._pack_game("/r.raw")
    p._phase_build_iso()
    assert not p.long_way
    assert not [c for c in p.executor.cmds if "xorriso" in c or "rm -f" in c]
    assert p._output_iso_path == str(tmp_path / "gnr_modified.iso")
    assert any("2 of the game's 25 pieces" in m for m in p.logs)


def test_no_last_iso_means_none_is_named(tmp_path):
    p = pipe(tmp_path, {"pack": ALL})
    p._pack_game("/r.raw")
    assert "--last" not in p.executor.cmds[-1] and not p.long_way
    assert p._put_in_last_build() is False


def test_without_python_it_is_packed_the_long_way(tmp_path):
    p = pipe(tmp_path, {"pack": None})
    p._pack_game("/r.raw")
    assert p.long_way == ["/r.raw"] and p._packed is None


def test_an_iso_that_cannot_be_changed_is_built_new(tmp_path):
    (tmp_path / "gnr_modified.iso").write_bytes(b"last")
    p = pipe(tmp_path, {"pack": SOME, "swap": None})
    p._pack_game("/r.raw")
    p.executor.answers["pack"] = ALL
    assert p._put_in_last_build() is False
    assert "--last" not in [c for c in p.executor.cmds if " pack --part" in c][-1]
    assert p._packed == ALL and not p.long_way


def test_the_log_says_why_everything_was_packed_again(tmp_path):
    (tmp_path / "gnr_modified.iso").write_bytes(b"last")
    p = pipe(tmp_path, {"pack": dict(ALL, why="the earlier build is mounted")})
    p._pack_game("/r.raw")
    assert "Could not reuse the last build: the earlier build is mounted." in p.logs


def test_an_iso_without_its_pieces_is_an_error(tmp_path):
    p = pipe(tmp_path, {"check": None})
    with pytest.raises(P.PipelineError, match="do not install it"):
        p._verify_iso_pieces(str(tmp_path / "x.iso"))


def test_a_cancel_is_a_cancel(tmp_path):
    p = pipe(tmp_path, {"pack": ALL})
    p.executor.kill = lambda: setattr(p, "killed", True)
    p.cancelled = True
    with pytest.raises(P.PipelineError, match="Canceled"):
        p._run_jjppack("Convert", "pack")
    assert p.killed and not p.long_way


def test_the_last_build_is_the_one_in_the_folder_the_user_picked(tmp_path):
    target = tmp_path / "out" / "My GNR.iso"
    p = pipe(tmp_path, {}, _WriteWrapper)
    p._target_output_path = str(target)
    assert p._last_build() == str(tmp_path / "gnr_modified.iso")
    target.parent.mkdir()
    target.write_bytes(b"last")
    assert p._last_build() == str(target)


def test_files_get_a_date_that_does_not_change_between_builds(tmp_path):
    p = pipe(tmp_path, {})
    p.executor.run = lambda cmd, timeout=None: " 1700000000\n"
    p._date = p._read_image_date()
    assert "'set_current_time @1700000000' 'rm " in p._debugfs_script_cmd(['rm "/a"'], writable=True)
    assert "set_current_time" not in p._debugfs_script_cmd(['stat "/a"'])
    p.executor.run = lambda cmd, timeout=None: ""
    assert p._read_image_date() == 0
