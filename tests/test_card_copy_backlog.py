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
