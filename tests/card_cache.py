"""One copy per test RUN of what the real-card tests extract from a card.

PAD-1707: the Spike 2 audio tests extracted a card's ``game_real`` and its
sound ``image.bin`` (Godzilla LE 1.16: 1.5 GB) into their worker's own temp
folder, so a parallel run made one copy per xdist worker that drew such a
test (four of Godzilla, seen), and nothing ever removed them: 16-22 GB per
kept run in ``%TEMP%\\pytest-of-<user>``.

Now every worker of a run shares one folder, ``<run>/shared`` (set by
conftest), the first worker to need a card extracts it under a file lock
and the others wait for it, and the run's controller removes the folder
when the run ends, passed or failed."""
import contextlib
import os
import shutil
import sys
import tempfile

ENV = "PAD_TEST_SHARED"


def shared_dir():
    """The run's shared folder (conftest sets it; a bare import falls back to
    the session's temp folder, which conftest also removes)."""
    d = os.environ.get(ENV) or os.path.join(tempfile.gettempdir(), "pad_test_shared")
    os.makedirs(d, exist_ok=True)
    return d


@contextlib.contextmanager
def _locked(path):
    """An OS lock on *path*: held by one process at a time, and let go by the
    system if that process dies (so a killed worker cannot wedge the run)."""
    with open(path, "a+b") as f:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)                                     # lock byte 0, not the end
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # retries ~10 s
                    break
                except OSError:
                    continue
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


def stern_inputs(key, card):
    """``(game_real, image.bin)`` of *card*, extracted once per run into the
    shared folder under *key*."""
    from pinball_decryptor.plugins.stern import engine as E
    work = os.path.join(shared_dir(), key)
    gr, img, done = (os.path.join(work, n) for n in ("game_real", "image.bin", ".done"))
    with _locked(work + ".lock"):
        if not os.path.exists(done):
            # a worker killed mid-extract leaves a half folder: start clean
            shutil.rmtree(work, ignore_errors=True)
            os.makedirs(work)
            with open(card, "rb") as disk_f:
                E._extract_inputs(disk_f, E._linux_partitions(card), work,
                                  lambda *a, **k: None)
            open(done, "w").close()
    return gr, img
