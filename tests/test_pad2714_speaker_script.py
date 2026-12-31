"""PAD-2714: speaker.sh, which runs the machine's AirPlay receiver only while the game says it may."""
import os
import shutil
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "pinball_decryptor", "resources", "speaker", "speaker.sh")


def test_line_ends():
    with open(SCRIPT, "rb") as f:
        assert b"\r" not in f.read()


def test_waits_are_whole_seconds():
    """The card's BusyBox sleep refuses 0.5 and returns at once: the loop then ran out before the game had said a word."""
    import re
    with open(SCRIPT, encoding="utf-8") as f:
        waits = re.findall(r"^[^#\n]*?\bsleep (\S+?);?(?:\s|$)", f.read(), re.M)
    assert len(waits) == 2 and all(w.isdigit() for w in waits), waits


pytestmark_linux = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not shutil.which("ip"), reason="runs the machine's shell script")


class Rig:
    def __init__(self, tmp, name="Godzilla LE's speaker"):
        self.d = str(tmp)
        self.fifo, self.state = os.path.join(self.d, "pcm"), os.path.join(self.d, "state")
        self.log = os.path.join(self.d, "log")
        shutil.copy(SCRIPT, self.path("speaker.sh"))
        with open(self.path("speaker.cfg"), "w") as f:
            f.write("fifo %s\nstate %s\nname %s\nstart 5\nonly\n" % (self.fifo, self.state, name))
        with open(self.path("shairport-sync"), "w") as f:
            f.write('#!/bin/sh\nfor a; do printf "[%%s]" "$a" >> %s; done\necho " up $$" >> %s\n'
                    "trap 'echo down $$ >> %s; exit 0' TERM\nwhile :; do sleep 0.1; done\n" % ((self.log,) * 3))
        os.chmod(self.path("shairport-sync"), 0o755)
        self.n = 0
        self.say(0)
        self.p = self.start()

    def path(self, n):
        return os.path.join(self.d, n)

    def start(self):
        return subprocess.Popen(["/bin/sh", self.path("speaker.sh")])

    def say(self, on):
        self.n += 1
        with open(self.state + ".new", "w") as f:
            f.write("%d %d\n" % (on, self.n))
        os.rename(self.state + ".new", self.state)

    def lines(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def until(self, what, secs, on):
        """Keep the game's word fresh until *what* holds; the seconds it took."""
        t0 = time.time()
        while time.time() - t0 < secs:
            self.say(on)
            if what():
                return time.time() - t0
            time.sleep(0.1)
        raise AssertionError("not within %ss: %r" % (secs, self.lines()))


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    if r.p.poll() is None:
        r.p.terminate()
        r.p.wait(10)


@pytestmark_linux
def test_offered_only_while_no_game_is_on(rig):
    time.sleep(1.2)
    rig.say(0)
    assert rig.lines() == []
    rig.until(lambda: len(rig.lines()) == 1, 5, 1)
    line = rig.lines()[0]
    assert line.startswith("[-a][Godzilla LE's speaker][-o][pipe][--][%s] up " % rig.fifo)
    assert os.stat(rig.fifo).st_mode & 0o777 == 0o666
    assert rig.until(lambda: len(rig.lines()) == 2, 5, 0) < 3
    assert rig.lines()[1].startswith("down")
    rig.until(lambda: len(rig.lines()) == 3, 6, 1)


@pytestmark_linux
def test_started_again_when_it_dies(rig):
    rig.until(lambda: len(rig.lines()) == 1, 5, 1)
    os.kill(int(rig.lines()[0].split()[-1]), 9)
    rig.until(lambda: len(rig.lines()) == 2, 6, 1)
    assert " up " in rig.lines()[1]


@pytestmark_linux
def test_goes_with_the_game_and_a_new_one_takes_over(rig):
    rig.until(lambda: len(rig.lines()) == 1, 5, 1)
    second = rig.start()
    try:
        rig.until(lambda: rig.p.poll() is not None, 5, 1)       # one at a time
        rig.until(lambda: len(rig.lines()) >= 3, 6, 1)
        assert sorted(l.split()[-2] for l in rig.lines()) == ["down", "up", "up"] or \
            [("down" in l) for l in rig.lines()].count(True) == 1
        t0 = time.time()                                          # the game is gone: nobody writes the state
        second.wait(20)
        assert time.time() - t0 < 16
        assert rig.lines()[-1].startswith("down")
    finally:
        if second.poll() is None:
            second.kill()
