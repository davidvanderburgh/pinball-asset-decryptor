#!/usr/bin/env python3
"""fh2_rig.py - boot Pedretti's Funhouse 2.0 program with a stand-in board, hidden and silent (PAD-2516).

Run as root on Linux (the userland needs gcc), in namespaces of its own, over a throwaway 32-bit ARM userland (the
userland, the program and its assets are never written to):

  unshare --mount --pid --net --ipc --fork python3 fh2_rig.py <userland> <assets> <pinterface> <out dir> <step> ...

The board is the FAST controller as the program talks to it: "ID:" is answered, "SA:" is answered with the switches,
"TL:<coil>,01" is one pulse of a coil, "DL:<coil>,01,..." a kicker that moves a ball, and "L1:<lamp>,<0|1>" a light (all
numbers in hex).  The sound box is a socket on port 2222.  Steps, in order:

  wait:<seconds>             log:<regex>[:<seconds>]    pulse:<switch>[:<ms>]    close:<switch>    open:<switch>
  shot:<name>                launch                     drain
  until:<switch>:<regex>     presses it until the rules' log says so

``balls:<trough switches>:<outhole>:<eject coil>:<lane switch>:<launch coil>`` before them keeps balls in the trough.
"""
import glob
import os
import pty
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import tty


class Board:
    def __init__(self, out):
        self.master, slave = pty.openpty()
        tty.setraw(slave)
        self.path, self.slave = os.ttyname(slave), slave
        self.closed, self.on_coil, self.t0 = set(), None, time.time()
        self.log = open(os.path.join(out, "board.txt"), "w", buffering=1)
        self.lamps, self.polls = {}, 0
        threading.Thread(target=self.run, daemon=True).start()

    def say(self, line):
        self.log.write("%8.3f %s\n" % (time.time() - self.t0, line))

    def switch(self, n, on):
        (self.closed.add if on else self.closed.discard)(n)
        self.say("switch %d %s" % (n, "closed" if on else "open"))

    def fire(self, line):
        self.say(line)
        if self.on_coil:
            self.on_coil(int(line[3:].split(",")[0], 16))

    def run(self):
        buf, seen = b"", set()
        while True:
            try:
                got = os.read(self.master, 4096)
            except OSError:
                time.sleep(0.05)
                continue
            buf += got
            *lines, buf = re.split(rb"[\r\n]", buf)
            for line in lines:
                line = line.decode("latin1")
                if line.startswith("SA:"):
                    self.polls += 1
                    bits = bytearray(13)
                    for n in list(self.closed):
                        bits[(n - 1) >> 3] |= 1 << ((n - 1) & 7)        # numbered from 1 in the game
                    os.write(self.master, b"SA:0E," + bits.hex().upper().encode() + b"\n")
                elif line.startswith("ID:"):
                    os.write(self.master, b"ID:FP-CPU-2000 01.00\n")
                    self.say(line)
                elif line.startswith("L1:"):
                    n, v = line[3:].split(",")[:2]
                    if self.lamps.get(n) != v:
                        self.lamps[n] = v
                        self.say("lamp %s %s" % (n, v))
                elif line.startswith("TL:"):
                    self.fire(line)
                elif line.startswith("DL:") and line[5:9] == ",01,":      # the ball kickers: 01 runs the coil's own rule
                    self.fire(line)
                elif line and line not in seen:                    # each other line once
                    seen.add(line)
                    self.say("first " + line)


class Balls:
    """Balls in the trough: the eject coil puts one in the lane, the launch coil in play, the outhole takes it back."""

    def __init__(self, board, spec):
        trough, self.outhole, self.eject, self.lane, self.launch = spec.split(":")
        self.trough = [int(n) for n in trough.split(",")]
        self.board, self.n, self.waiting = board, len(self.trough), False
        self.show()
        board.on_coil = lambda c: threading.Thread(target=self.coil, args=(c,), daemon=True).start()

    def show(self):
        for i, n in enumerate(self.trough):
            if (i < self.n) != (n in self.board.closed):
                self.board.switch(n, i < self.n)

    def coil(self, c):
        if c == int(self.eject) and self.n and not self.waiting:
            self.waiting = True
            time.sleep(0.2)
            self.n -= 1
            self.show()
            time.sleep(0.2)
            if self.lane:
                self.board.switch(int(self.lane), True)
        elif self.launch and c == int(self.launch):
            self.go()
        elif c == 0 and int(self.outhole or 0) in self.board.closed:         # the outhole's kicker
            time.sleep(0.1)
            self.board.switch(int(self.outhole), False)
            time.sleep(0.4)
            self.n = min(self.n + 1, len(self.trough))
            self.show()

    def go(self):
        if self.waiting:
            time.sleep(0.1)
            if self.lane:
                self.board.switch(int(self.lane), False)
            self.waiting = False

    def drain(self):
        self.board.switch(int(self.outhole), True)


def sound_box(out):
    log = open(os.path.join(out, "sound.txt"), "w", buffering=1)
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 2222))
    s.listen(4)

    def one(c):
        c.sendall(b"#TOK " + b"0" * 32 + b"\n")
        while True:
            got = c.recv(4096)
            if not got:
                return
            log.write("%.3f %r\n" % (time.time(), got))
            if b"GETVERSION" in got:
                c.sendall(b"1.0.0\n")

    def run():
        while True:
            c, _ = s.accept()
            threading.Thread(target=one, args=(c,), daemon=True).start()
    threading.Thread(target=run, daemon=True).start()


def sh(*cmd):
    subprocess.run(cmd, check=True)


def main():
    root, assets, program, out, *steps = sys.argv[1:]
    os.makedirs(out, exist_ok=True)
    sh("mount", "--make-rprivate", "/")
    sh("ip", "link", "set", "lo", "up")
    m = "/tmp"
    sh("mount", "-t", "tmpfs", "none", m)
    r = m + "/r"
    for d in "uwr":
        os.mkdir("%s/%s" % (m, d))
    sh("mount", "-t", "overlay", "overlay", "-o", "lowerdir=%s,upperdir=%s/u,workdir=%s/w" % (root, m, m), r)
    board = Board(out)
    sound_box(out)
    for d in ("proc", "tmp", "dev", "pinball/assets"):
        os.makedirs("%s/%s" % (r, d), exist_ok=True)
    sh("mount", "--bind", "-o", "ro", assets, r + "/pinball/assets")
    sh("mount", "-t", "proc", "proc", r + "/proc")
    sh("mount", "-t", "tmpfs", "none", r + "/tmp")
    sh("mount", "-t", "tmpfs", "none", r + "/dev")
    for name, minor in (("null", 3), ("zero", 5), ("random", 8), ("urandom", 9)):
        sh("mknod", "-m666", "%s/dev/%s" % (r, name), "c", "1", str(minor))
    for d in ("dev/shm", "dev/pts", "tmp/pinsound"):
        os.makedirs("%s/%s" % (r, d))
    open(r + "/dev/ttyACM0", "w").close()
    sh("mount", "--bind", board.path, r + "/dev/ttyACM0")
    sh("cp", program, r + "/pinball/pinterface")
    os.chmod(r + "/pinball/pinterface", 0o755)
    if steps and steps[0].startswith("balls:"):
        balls = Balls(board, steps.pop(0)[6:])
    sh("cp", os.path.join(os.path.dirname(os.path.abspath(__file__)), "fh2_preload.c"), r + "/tmp")
    sh("chroot", r, "/usr/bin/gcc", "-O2", "-shared", "-fPIC", "-o", "/tmp/fh2.so", "/tmp/fh2_preload.c", "-ldl")
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/tmp", "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"}
    game = subprocess.Popen(["chroot", r, "/bin/sh", "-c", "cd /pinball && LD_PRELOAD=/tmp/fh2.so exec ./pinterface"], env=env,
                            stdin=subprocess.DEVNULL, stdout=open(os.path.join(out, "game.txt"), "wb"),
                            stderr=subprocess.STDOUT)
    rules, read = r + "/tmp/pad_vm/rules.log", 0

    def lines():
        try:
            with open(rules, encoding="latin1") as f:
                return f.read()
        except OSError:
            return ""

    ok = True
    for step in steps:
        what, _, rest = step.partition(":")
        board.say("step " + step)
        if game.poll() is not None:
            print("the game ended (%s) before %s" % (game.returncode, step))
            ok = False
            break
        if what == "wait":
            time.sleep(float(rest))
        elif what == "log":
            m2 = re.fullmatch(r"(.*?)(?::(\d+))?", rest)
            end = time.time() + int(m2.group(2) or 60)
            while time.time() < end and game.poll() is None:
                text = lines()
                hit = re.search(m2.group(1), text[read:])
                if hit:
                    read += hit.end()
                    print("%7.1f found %s" % (time.time() - board.t0, m2.group(1)))
                    break
                time.sleep(0.05)
            else:
                print("%7.1f NOT FOUND %s" % (time.time() - board.t0, m2.group(1)))
                ok = False
                break
        elif what == "pulse":
            n, _, ms = rest.partition(":")
            board.switch(int(n), True)
            time.sleep(int(ms or 120) / 1000)
            board.switch(int(n), False)
            time.sleep(0.15)
        elif what == "until":                    # a press the game may be too busy to take
            n, _, want = rest.partition(":")
            for _ in range(12):
                board.switch(int(n), True)
                time.sleep(0.12)
                board.switch(int(n), False)
                time.sleep(1.4)
                hit = re.search(want, lines()[read:])
                if hit:
                    read += hit.end()
                    print("%7.1f found %s" % (time.time() - board.t0, want))
                    break
            else:
                print("%7.1f NOT FOUND %s" % (time.time() - board.t0, want))
                ok = False
                break
        elif what in ("close", "open"):
            board.switch(int(rest), what == "close")
        elif what == "shot":
            open(r + "/tmp/shot", "w").close()
            end = time.time() + 20
            while os.path.exists(r + "/tmp/shot") and time.time() < end:
                time.sleep(0.05)
            for f in glob.glob(r + "/tmp/shot_*.raw"):
                shutil.move(f, os.path.join(out, "%s_%s" % (rest or "shot", os.path.basename(f)[5:])))
        elif what == "launch":
            balls.go()
        elif what == "drain":
            balls.drain()
    if game.poll() is None:
        print("the game was still running at the end, %d switch polls" % board.polls)
        game.send_signal(signal.SIGKILL)
    game.wait()
    with open(os.path.join(out, "rules.txt"), "w") as f:
        f.write(lines())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
