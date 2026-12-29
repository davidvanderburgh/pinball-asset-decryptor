#!/usr/bin/env python3
"""room_follow.py <rig folder> - PAD-2616: tells the app what a game played in an emulator says about its moments.

Runs beside the game for as long as the app keeps its input open.  rig_room.sh says which log this rig's run writes and
where in it the run began; this prints, a line each:

    run            a run with PAD's code is known (again at each new start)
    none           no run with PAD's code is known
    old <words>    the game said so before this was looking
    now <words>    the game says so now

<words> are what follows "room: " in the log: ready, playing, multiball on, multiball off, jackpot, tilt, over."""

import os
import re
import select
import sys

STEP_S = 0.1
SAID = re.compile(rb"room: (ready|playing|multiball on|multiball off|jackpot|tilt|over)\s*$")


def mark_path(rig):
    folder = os.environ.get("PAD_ROOM_DIR") or "/var/tmp/pad_room"
    return os.path.join(folder, re.sub("/+", "_", rig.rstrip("/")))


def read_mark(path):
    """((what tells one start from the next), log, where the run begins, was it ready before that), or None."""
    try:
        st = os.stat(path)
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            lines = f.read().split("\n") + ["", ""]
        return (st.st_ino, st.st_mtime_ns), lines[0], int(lines[1] or 0), lines[2] == "ready"
    except (OSError, ValueError):
        return None


class Tail:
    """The whole lines a log gains from *at* on; a log that got shorter, or is another file now, is read from its top."""

    def __init__(self, path, at):
        self.path, self.at, self.ino, self.rest = path, at, None, b""

    def lines(self):
        try:
            with open(self.path, "rb") as f:
                st = os.fstat(f.fileno())
                if st.st_size < self.at or (self.ino is not None and st.st_ino != self.ino):
                    self.at, self.rest = 0, b""
                self.ino = st.st_ino
                f.seek(self.at)
                new = f.read(4 << 20)
        except OSError:
            return []
        self.at += len(new)
        *whole, self.rest = (self.rest + new).split(b"\n")
        return whole


def follow(rig, say, gone, step=STEP_S):
    """Until gone(step) is true."""
    path, seen, tail, first, told = mark_path(rig), None, None, True, None
    while True:
        mark = read_mark(path)
        if mark is None:
            if told != "none":
                say("none")
            told, seen, tail = "none", None, None
        elif mark[0] != seen:
            seen, tail, told = mark[0], Tail(mark[1], mark[2]), "run"
            say("run")
            if mark[3]:
                say("old ready")
        if tail is not None:
            while True:
                got = tail.lines()
                for line in got:
                    m = SAID.search(line)
                    if m:
                        say(("old " if first else "now ") + m.group(1).decode())
                if not got:
                    break
        first = False
        if gone(step):
            return


def main():
    def say(text):
        sys.stdout.write(text + "\n")
        sys.stdout.flush()

    def gone(step):
        if select.select([0], [], [], step)[0]:
            return not os.read(0, 4096)
        return False

    try:
        follow(sys.argv[1], say, gone)
    except (BrokenPipeError, KeyboardInterrupt):
        pass


if __name__ == "__main__":
    main()
