"""PAD-2455: a SAM extract decodes its sounds across processes.  The files are
the ones a single process writes, whatever happens to the processes."""
import os

import pytest

from pinball_decryptor.plugins.pinmame_classic import sam_sound
from pinball_decryptor.plugins.stern import sam_audio as A

PARTS = {"r%d" % i: [(2, 300 + i, bytes((i * 7 + k) & 255 for k in range(200))),
                     (0, 4, b"\1\2\3\4\5\6\7\x08")] for i in range(40)}


def _want():
    return {rel: b"".join(sam_sound.decode_adpcm(raw, n).tobytes() if kind else raw
                          for kind, n, raw in some) for rel, some in PARTS.items()}


def _never():
    return False


@pytest.mark.parametrize("workers", [1, 2])
def test_every_sound_comes_out_once(workers):
    got = list(A._decoded(PARTS, PARTS.get, workers, _never))
    assert len(got) == len(PARTS) and dict(got) == _want()


def _dies(parts):
    os._exit(3)


def test_processes_that_die_leave_the_rest_to_this_one(monkeypatch):
    import concurrent.futures as CF

    class Pool(CF.ProcessPoolExecutor):
        def submit(self, fn, *a):
            return super().submit(_dies, *a)
    monkeypatch.setattr(CF, "ProcessPoolExecutor", Pool)
    got = list(A._decoded(PARTS, PARTS.get, 2, _never))
    assert len(got) == len(PARTS) and dict(got) == _want()


def test_processes_that_cannot_start(monkeypatch):
    import concurrent.futures as CF

    class Pool(CF.ProcessPoolExecutor):
        def submit(self, fn, *a):
            raise OSError("no more processes")
    monkeypatch.setattr(CF, "ProcessPoolExecutor", Pool)
    got = list(A._decoded(PARTS, PARTS.get, 2, _never))
    assert len(got) == len(PARTS) and dict(got) == _want()


@pytest.mark.parametrize("workers", [1, 2])
def test_cancel_stops_it(workers):
    seen = []
    with pytest.raises(A.SamAudioCancelled):
        for one in A._decoded(PARTS, PARTS.get, workers, lambda: len(seen) >= 3):
            seen.append(one)
    assert 3 <= len(seen) < len(PARTS)


def test_the_names_are_read_only_a_little_ahead():
    """A sound somebody asks for while it runs still goes before the rest."""
    read = []

    def names():
        for rel in PARTS:
            read.append(rel)
            yield rel
    run = A._decoded(names(), PARTS.get, 2, _never)
    next(run)
    assert len(read) <= 5
    run.close()


def test_a_small_game_file_starts_none(monkeypatch):
    from pinball_decryptor.plugins.stern.spike2 import parallel as P
    monkeypatch.setattr(P, "decode_cores", lambda: 14)
    monkeypatch.setattr(P, "commit_room", lambda: None)
    assert A._decoders(A.WORTH_SHARING - 1) == 1
    assert A._decoders(A.WORTH_SHARING) == A.DECODERS
    monkeypatch.setattr(P, "decode_cores", lambda: 2)
    assert A._decoders(1e6) == 2
    monkeypatch.setattr(P, "commit_room", lambda: P.COMMIT_RESERVE)
    assert A._decoders(1e6) == 1
