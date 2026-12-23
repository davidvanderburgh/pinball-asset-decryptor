"""PAD-2276: an unchanged build takes its kept sound banks in seconds, with no firmware
run; anything a bank is made of that did change still gets the full check or encode.

The checksums that settle it, and the copies, are made side by side."""
import os
import threading

import pytest

from pinball_decryptor.plugins.stern import bank_reuse as BR
from pinball_decryptor.plugins.stern import engine as E
from tests.test_pad1765_bank_reuse import _build, _jobs, _write, fakes  # noqa: F401

ALL = [1, 2, 3, 4]


def _kept_dir(tmp_path):
    return tmp_path / "proj" / ".write_cache" / "banks"


def _data(jobs):
    return [open(j.path, "rb").read() for j in jobs]


def test_an_unchanged_build_runs_no_firmware(tmp_path, fakes):  # noqa: F811
    jobs, img = _jobs(tmp_path)
    first = _build(tmp_path, jobs, img)
    made = _data(jobs)
    for _ in range(3):
        jobs, img = _jobs(tmp_path)
        assert _build(tmp_path, jobs, img) == first
        assert _data(jobs) == made
    assert fakes.runs == [ALL] and fakes.checks == []


def test_an_image_changed_in_one_byte_is_checked_in_full(tmp_path, fakes):  # noqa: F811
    jobs, img = _jobs(tmp_path, image=b"image.bin 0")
    _build(tmp_path, jobs, img)
    # as long as before: only its bytes tell
    jobs, img = _jobs(tmp_path, image=b"image.bin 1")
    _build(tmp_path, jobs, img)
    assert fakes.runs == [ALL] and fakes.checks == [ALL]


def test_a_changed_staged_bank_is_encoded(tmp_path, fakes):  # noqa: F811
    jobs, img = _jobs(tmp_path)
    _build(tmp_path, jobs, img)
    jobs, img = _jobs(tmp_path)
    _write(jobs[1].path, b"staged X")
    _build(tmp_path, jobs, img)
    assert fakes.runs == [ALL, [2]] and fakes.checks == []


def test_a_damaged_kept_bank_is_never_used(tmp_path, fakes):  # noqa: F811
    jobs, img = _jobs(tmp_path)
    _build(tmp_path, jobs, img)
    made = _data(jobs)
    files = sorted(p for p in _kept_dir(tmp_path).iterdir() if p.suffix == ".file")
    hurt = files[0].read_bytes()
    files[0].write_bytes(b"?" + hurt[1:])
    jobs, img = _jobs(tmp_path)
    _build(tmp_path, jobs, img)
    # that one bank is encoded from its staged file, the rest are taken as they are
    assert fakes.runs == [ALL, [made.index(hurt) + 1]] and fakes.checks == []
    assert _data(jobs) == made
    assert not [n for n in os.listdir(str(tmp_path)) if n.endswith((".kept", ".tmp"))]


def test_a_file_that_cannot_be_read_ahead_fails_nothing(tmp_path, fakes):  # noqa: F811
    jobs, img = _jobs(tmp_path)
    os.remove(str(tmp_path / "song3.wav"))
    out = _build(tmp_path, jobs, img)
    assert len(out) == 4 and fakes.runs == [ALL]


def test_banks_kept_under_one_key_all_come_out(tmp_path):
    cache = E._ChainResultCache(str(tmp_path), "base", "banks")
    src = tmp_path / "bank"
    src.write_bytes(b"one bank")
    jobs = [type("J", (), {"path": str(tmp_path / ("out%d" % i))})() for i in range(12)]
    # an entry an earlier release kept: the first to ask renames it to today's key
    cache.put("old", "rows", file_from=str(src))
    own = [E._CacheKey("new") for _ in jobs]
    for k in own:
        k.carried_all = ("old",)
    got = BR._kept_files(cache, own, jobs, range(12))
    assert got == {i: "rows" for i in range(12)}
    assert all(d == b"one bank" for d in _data(jobs))


def test_the_files_are_read_side_by_side():
    # each waits for the other: one after another they would never both arrive
    meet = threading.Barrier(2, timeout=20)
    assert BR._side_by_side(lambda n: (meet.wait(), n)[1], [1, 2]) == [1, 2]
    assert BR._side_by_side(lambda n: n, []) == []
    with pytest.raises(ZeroDivisionError):
        BR._side_by_side(lambda n: 1 // n, [1, 0])
