#!/usr/bin/env python3
"""boxtool.py - the small jobs of a boxed game's start, save and load (PAD-2523).

    lo                          bring this network namespace's loopback up
    links <cache> <folder>...   the files of the folders that are hard links
                                into the cache: "<path>\\t<path in the cache>"
    relink <list>               make those links again; exit 3 names what is gone
    unrepair <pid>...           take their TCP sockets out of repair mode
    alsa <fifo> <out>           an ALSA configuration that plays into the FIFO
"""
import ctypes
import fcntl
import os
import socket
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def lo():
    # SIOCSIFFLAGS lo UP|RUNNING|LOOPBACK (the runtime has no `ip`)
    with socket.socket() as s:
        fcntl.ioctl(s, 0x8914, struct.pack("16sh14x", b"lo", 0x49))


def files(top):
    for folder, dirs, names in os.walk(top):
        for n in names:
            p = os.path.join(folder, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if (st.st_mode & 0o170000) == 0o100000:
                yield p, st


def links(cache, tops):
    want = {}
    for top in tops:
        for p, st in files(top):
            if st.st_nlink > 1:
                want.setdefault((st.st_dev, st.st_ino), []).append(p)
    if not want:
        return []
    out = []
    for c, st in files(cache):
        for p in want.pop((st.st_dev, st.st_ino), ()) if st.st_nlink > 1 else ():
            out.append((p, c))
    return sorted(out)


def relink(path):
    pairs = []
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            p, _, c = line.rstrip("\n").partition("\t")
            pairs.append((p, c))
    for _p, c in pairs:                 # all of them there, before anything is made
        if not os.path.isfile(c):
            print(c)
            return 3
    for p, c in pairs:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.lexists(p):
            os.unlink(p)
        os.link(c, p)
    return 0


def unrepair(pids):
    """criu --leave-stopped hands a game back with its TCP sockets still in
    repair mode, where every read fails with EPERM (Hot Wheels' A/V program
    quit over it).  Switch it off, before the game goes on."""
    libc = ctypes.CDLL(None, use_errno=True)
    seen = set()
    for pid in map(int, pids):
        try:
            names = os.listdir("/proc/%d/fd" % pid)
            pidfd = libc.syscall(434, pid, 0)                   # pidfd_open
        except OSError:
            continue
        for n in names if pidfd >= 0 else ():
            try:
                what = os.readlink("/proc/%d/fd/%s" % (pid, n))
            except OSError:
                continue
            if not what.startswith("socket:") or what in seen:
                continue
            seen.add(what)
            fd = libc.syscall(438, pidfd, int(n), 0)            # pidfd_getfd
            if fd < 0:
                continue
            with socket.socket(fileno=fd) as s:
                if s.family in (socket.AF_INET, socket.AF_INET6) and s.type == socket.SOCK_STREAM:
                    try:
                        s.setsockopt(socket.IPPROTO_TCP, 19, 0)     # TCP_REPAIR off
                    except OSError:
                        pass            # a listening one was never in it
        if pidfd >= 0:
            os.close(pidfd)


def alsa(fifo, out):
    sys.path.insert(0, os.path.join(HERE, "..", "pbio_emu"))
    import pbioaudio
    with open(out, "w", encoding="utf-8") as f:
        # this file is all the configuration there is, so "null" needs saying too
        f.write(pbioaudio.asound_conf(fifo) + "pcm.null { type null }\n")


def main(argv):
    cmd, args = argv[0], argv[1:]
    if cmd == "lo":
        lo()
    elif cmd == "links":
        sys.stdout.reconfigure(errors="surrogateescape")
        for p, c in links(args[0], args[1:]):
            if "\n" not in p + c and "\t" not in p + c:
                print("%s\t%s" % (p, c))
    elif cmd == "relink":
        return relink(args[0])
    elif cmd == "unrepair":
        unrepair(args)
    elif cmd == "alsa":
        alsa(*args)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
