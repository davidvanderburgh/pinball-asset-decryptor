"""PLAN-progress-bar.md PR 5: the background card copy keeps its unwritten backlog small.

Simon, 2026-12-08, on one Write taking 1 min 14 s and the next 2 min: "it isn't really
possible ... Something must be wrong".  Windows' counters showed the Write's card copy
leaving up to 6 GB unwritten in the cache (Windows' limit about 1 GB), and every other
write in the app waiting while it drained.  sparse_copy now flushes every FLUSH_EVERY bytes.
"""
import os

from pinball_decryptor.core import sparse_card as SC


def test_the_copy_is_flushed_every_so_often(tmp_path, monkeypatch):
    src, dst = tmp_path / "card.raw", tmp_path / "out.raw"
    with open(src, "wb") as f:           # every byte data: nothing is skipped
        f.write(os.urandom(8 << 20))
    monkeypatch.setattr(SC, "CHUNK", 1 << 20)
    monkeypatch.setattr(SC, "FLUSH_EVERY", 2 << 20)
    flushed = []
    real = SC._flush
    monkeypatch.setattr(SC, "_flush", lambda f: (flushed.append(f.tell()), real(f)))
    SC.sparse_copy(str(src), str(dst))
    # 8 MB in 1 MB reads, flushed after every 2 MB (and once more as the file closes)
    assert len(flushed) >= 4
    assert open(dst, "rb").read() == open(src, "rb").read()


def test_a_small_copy_is_not_flushed_on_the_way(tmp_path, monkeypatch):
    src, dst = tmp_path / "card.raw", tmp_path / "out.raw"
    with open(src, "wb") as f:
        f.write(os.urandom(1 << 20))
    flushed = []
    monkeypatch.setattr(SC, "_flush", lambda f: flushed.append(1))
    SC.sparse_copy(str(src), str(dst))
    assert flushed == []
    assert open(dst, "rb").read() == open(src, "rb").read()


def test_the_limit_is_well_under_windows_own():
    # Windows began holding every write back at about 1.1 GB unwritten on a 94 GB PC
    assert SC.FLUSH_EVERY <= 512 << 20


# PR #78 review: the other whole-card writers (the full-size copy, the import
# unpack and the in-place expand) keep the same limit.

import io

import pytest


def _counting(monkeypatch):
    monkeypatch.setattr(SC, "CHUNK", 1 << 20)
    monkeypatch.setattr(SC, "FLUSH_EVERY", 2 << 20)
    flushed = []
    real = SC._flush
    monkeypatch.setattr(SC, "_flush", lambda f: (flushed.append(1), real(f)))
    return flushed


def test_a_full_size_copy_is_flushed_every_so_often(tmp_path, monkeypatch):
    src, dst = tmp_path / "card.raw", tmp_path / "full.raw"
    src.write_bytes(os.urandom(8 << 20))
    flushed = _counting(monkeypatch)
    SC.expand_copy(str(src), str(dst))
    assert len(flushed) >= 4
    assert dst.read_bytes() == src.read_bytes()


@pytest.mark.parametrize("known_size", [True, False])
def test_an_imported_card_is_flushed_every_so_often(tmp_path, monkeypatch, known_size):
    data = os.urandom(8 << 20)
    part = tmp_path / "card.raw.part"
    flushed = _counting(monkeypatch)
    SC._unpack_sparse(io.BytesIO(data), str(part),
                      len(data) if known_size else None, None)
    assert len(flushed) >= 4
    assert part.read_bytes() == data


def test_an_in_place_expand_is_flushed_every_so_often(tmp_path, monkeypatch):
    path = tmp_path / "card.raw"
    path.write_bytes(b"x" + bytes((8 << 20) - 1))
    if not SC.compact_file(str(path)).sparse_ok:
        pytest.skip("this drive has no sparse files")
    flushed = _counting(monkeypatch)
    need = SC.expand_file(str(path))
    if need < (6 << 20):
        pytest.skip("this drive left no big hole to fill")
    assert len(flushed) >= 3
    assert path.read_bytes()[:1] == b"x"
    assert os.path.getsize(path) == 8 << 20
