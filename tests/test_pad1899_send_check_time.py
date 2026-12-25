"""PAD-1899: a big Send ended, every time, in "The machine stopped answering; check it and Send again." after its
upload.  The check that every new file arrived whole hashed them all on the machine in ONE command with the 10
minutes a quick command gets; a retheme's gigabytes of video at a Godzilla's ~20 MB/s take longer than that, so the
Send gave up on a machine that was busy, not gone (switching its Wi-Fi changed nothing).

The machine's clock and its hashing are simulated here; the command loop (SshMachine.sh) is the real one."""

import hashlib

import pytest

from pinball_decryptor.core import remote_send as R
from pinball_decryptor.core import send_arrivals as A
from tests.test_remote_send import BUILD_RANGES, STOCK_GAMES, FakeMachine, as_machine, build_games, make_plan

HASH_RATE = 20 << 20          # bytes a second a Godzilla hashes (docs/plans/pad-1465-raw-send.md)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += max(s, 1.0)       # a simulated second a poll keeps the test quick


class HashingChannel:
    """A command on the machine: sha1sum over the files named on its stdin, taking their size / HASH_RATE."""

    def __init__(self, link):
        self.link, self.stdin, self.out = link, b"", None

    def settimeout(self, s):
        pass

    def exec_command(self, cmd):
        self.cmd = cmd

    def sendall(self, data):
        self.stdin += data

    def shutdown_write(self):
        paths = [p for p in self.stdin.decode().split("\n") if p]
        self.link.commands.append(paths)
        self.ends = self.link.clock.now + sum(self.link.sizes[p] for p in paths) / HASH_RATE
        self.answer = "".join("F %s\n" % hashlib.sha1(p.encode()).hexdigest() for p in paths).encode()

    def _done(self):
        return self.link.clock.now >= self.ends

    def recv_ready(self):
        return self._done() and self.out is None

    def recv(self, n):
        self.out = self.answer
        return self.answer

    def recv_stderr_ready(self):
        return False

    def exit_status_ready(self):
        return self._done()

    def recv_exit_status(self):
        return 0

    def close(self):
        pass


class Link:
    def __init__(self, clock, sizes):
        self.clock, self.sizes, self.commands = clock, sizes, []

    def is_active(self):
        return True

    def open_session(self):
        return HashingChannel(self)


@pytest.fixture
def machine(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(R.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(R.time, "sleep", clock.sleep)
    m = object.__new__(R.SshMachine)
    m._lanes = []
    m.t = Link(clock, {})
    return m


def test_a_retheme_sized_upload_is_checked_without_running_out_of_time(machine):
    # 15 GB of new video: 750 s of hashing on the machine, past the 10 minutes the check used to get
    files = ["/games/godzilla/video/clip%03d.mp4.pad-send" % i for i in range(60)]
    machine.t.sizes = dict.fromkeys(files, 256 << 20)
    got = machine.state(files)
    assert got == {p: ("file", hashlib.sha1(p.encode()).hexdigest()) for p in files}


def test_a_step_that_runs_past_its_time_says_so_plainly(machine):
    machine.t.sizes = {"/games/big": 10 ** 12}        # a step that would never end in time
    with pytest.raises(R.SendError) as e:
        machine.sh("sha1sum /games/big", stdin=b"/games/big\n", timeout=600)
    assert str(e.value) == ("The machine took longer than 10 minutes over one step, so the Send stopped. Check the "
                            "machine and Send again.")
    with pytest.raises(R.SendError, match="longer than 20 seconds over one step"):
        machine.sh("x", stdin=b"/games/big\n", timeout=20)
    assert R._span(7200) == "2 hours" and R._span(60) == "1 minute" and R._span(90) == "2 minutes"


def test_the_files_that_arrived_are_checked_a_batch_at_a_time_with_the_bar_moving(monkeypatch):
    monkeypatch.setattr(A, "CHECK_SPAN", 20)          # the build's two new files: one batch each
    m = FakeMachine()
    calls, seen = [], []
    real = m.state
    m.state = lambda paths: calls.append(list(paths)) or real(paths)
    R.send(make_plan(STOCK_GAMES, build_games(), BUILD_RANGES), m,
           progress=lambda done, total, what="": seen.append((done, total, what)))
    batches = [c for c in calls if all(p.endswith(R.TMP_TAG) for p in c)]
    assert len(batches) == 2 and all(len(b) == 1 for b in batches)
    checking = [(d, t) for d, t, w in seen if w == "Checking the files that arrived"]
    assert checking[0][0] == 0 and checking[-1][0] == checking[-1][1] and len(checking) == 3
    assert m.view() == as_machine(build_games())        # the Send finished


def test_a_file_damaged_in_a_later_batch_is_still_caught(monkeypatch):
    monkeypatch.setattr(A, "CHECK_SPAN", 20)
    m = FakeMachine(corrupt={"mode.so"})
    with pytest.raises(R.SendError, match="mode.so didn't arrive whole"):
        R.send(make_plan(STOCK_GAMES, build_games(), BUILD_RANGES), m)
    assert m.view()["/games/kingkong/video.mp4"] == ("file", b"video stock")
    assert not any(p.endswith(R.TMP_TAG) for p in m.fs)


def test_checking_shows_as_the_finish_step_and_on_the_machine_screen():
    assert dict(R._PHASE_OF)["Checking"] == R.SEND_PHASES.index("Finish")
    m = object.__new__(R.SshMachine)
    m._paused = True
    m._screen = {"pct": 0, "what": "", "done": 0, "total": 0}
    m.screen_progress(1, 2, "Checking the files that arrived")
    assert m._screen["what"] == "CHECKING"
