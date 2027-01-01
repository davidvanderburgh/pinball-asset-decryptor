"""Two programs that must always agree, for the rewind test (test_pad2735_rewind_group.py).

    rewind_pair.py DIR

The "game" counts. Each count goes to the "board" over TCP, a unix socket, a serial line (a pty) and a pipe, and comes
back; either side that gets a number it did not expect writes it to DIR/wrong. DIR/count (appended, so a rewind does
not take it back) is what the game has counted to. Threads come and go, files open and close, memory is mapped and let go.
"""
import mmap
import os
import pty
import select
import socket
import sys
import threading
import time
import tty

D = sys.argv[1]


def wrong(s):
    with open(D + "/wrong", "a") as f:
        f.write(s + "\n")


def line(fd, buf):
    while b"\n" not in buf[0]:
        b = os.read(fd, 65536)
        if not b:
            raise SystemExit
        buf[0] += b
    x, buf[0] = buf[0].split(b"\n", 1)
    return int(x)


def board(tcp, ux, slave, pipe_r):
    n = None
    bufs = [[b""] for _ in range(4)]
    while True:
        got = [line(fd, b) for fd, b in zip((tcp.fileno(), ux.fileno(), slave, pipe_r), bufs)]
        if len(set(got)) != 1 or (n is not None and got[0] != n + 1):
            wrong("board: had %s, got %s" % (n, got))
        n = got[0]
        tcp.sendall(b"%d\n" % n)
        os.write(slave, b"%d\n" % n)


def game(tcp, ux, master, pipe_w):
    log = open(D + "/count", "a", buffering=1)
    n, a, b = 0, [b""], [b""]
    share = mmap.mmap(-1, 4096 * 64)
    state = {}
    cond = threading.Condition()

    def waits():
        while True:
            with cond:
                cond.wait(0.05)

    for _ in range(6):
        threading.Thread(target=waits, daemon=True).start()
    ep = select.epoll()
    while True:
        n += 1
        m = b"%d\n" % n
        tcp.sendall(m); ux.sendall(m); os.write(master, m); os.write(pipe_w, m)
        x, y = line(tcp.fileno(), a), line(master, b)
        if (x, y) != (n, n):
            wrong("game: at %d, got %d %d" % (n, x, y))
        if n > 1 and (state.get("n") != n - 1 or int(share[:16] or b"0") != n - 1):
            wrong("game: memory at %d says %s %s" % (n, state.get("n"), share[:16]))
        state["n"] = n
        share[:16] = b"%016d" % n
        if n % 50 == 0:
            state["big"] = bytearray(3 << 20)
            state["file"] = open(__file__, "rb")
            state["file"].read(n % 1000)
            state["pos"] = state["file"].tell()
            state["pair"] = socket.socketpair()
            t = threading.Thread(target=time.sleep, args=(0.7,), daemon=True)
            t.start()
        elif "pos" in state and (state["file"].tell() != state["pos"] or os.lseek(state["file"].fileno(), 0, 1) < state["pos"]):
            wrong("game: file at %d" % n)
        if "pair" in state:
            state["pair"][0].send(b"x")
            if state["pair"][1].recv(9) != b"x":
                wrong("game: pair at %d" % n)
        if n % 40 == 0:                             # a command it waits for: it must still be there after a rewind
            pid = os.spawnv(os.P_NOWAIT, "/bin/sleep", ["sleep", "0.25"])
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                wrong("game: the command of %d was gone" % n)
        ep.poll(0.001)
        log.write("%d %.3f\n" % (n, time.monotonic()))


srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen(1)
c = socket.create_connection(srv.getsockname())
t, _ = srv.accept()
srv.close()
u0, u1 = socket.socketpair()
master, slave = pty.openpty()
tty.setraw(slave)
r, w = os.pipe()
if os.fork() == 0:
    for x in (c, u0):
        x.close()
    os.close(master), os.close(w)
    board(t, u1, slave, r)
else:
    for x in (t, u1):
        x.close()
    os.close(slave), os.close(r)
    game(c, u0, master, w)
