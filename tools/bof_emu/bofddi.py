#!/usr/bin/env python3
"""bofddi.py - the game program out of a Bon Jovi update (PAD-2516).

    bofddi.py is <file.fun>              exit 0 when it is a disk image, not a GPG file
    bofddi.py unwrap <file.fun> <dir>    writes the game program there; "progress <0-100>" lines

Bon Jovi's .fun is a signed disk image (docs/plans/bonjovi.md).  The app's own reader knows how
to open it (plugins/bof/ddi_container.py, Python only, nothing mounted); this runs that reader over
several processes at once, as the program is 6 GB of small compressed blocks.  The .fun is only read.

The image holds more than one program.  The game is the biggest.

Exit: 0 ok, 2 bad args, 4 not readable, 5 no game program, 7 this computer lacks python3-zstandard.
"""
import importlib.util
import multiprocessing
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
READER = os.path.normpath(os.path.join(HERE, "..", "..", "pinball_decryptor", "plugins", "bof",
                                       "ddi_container.py"))
CHUNK = 32 << 20


def reader():
    spec = importlib.util.spec_from_file_location("ddi_container", READER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def biggest(programs):
    """The game among [(name, size)]: the image has a second, smaller program next to it."""
    return max(programs, key=lambda p: p[1])[0] if programs else None


_job = {}


def _open(fun, name, out):
    ddi = reader()
    f = open(fun, "rb")
    inner = ddi.open_root(f)
    ino = dict(ddi.game_programs(inner))[name]
    _job.update(read=inner.file_reader(ino), size=ino["size"], out=os.open(out, os.O_WRONLY), f=f)


def _copy(off):
    n = min(CHUNK, _job["size"] - off)
    data = _job["read"](off, n)
    if len(data) != n:
        raise EOFError("the update ends early at %d" % off)
    os.pwrite(_job["out"], data, off)
    return n


def unwrap(fun, folder, jobs=None):
    ddi = reader()
    with open(fun, "rb") as f:
        programs = [(name, ino["size"]) for name, ino in ddi.game_programs(ddi.open_root(f))]
    name = biggest(programs)
    if name is None:
        return None
    size = dict(programs)[name]
    out = os.path.join(folder, name)
    with open(out, "wb") as f:
        f.truncate(size)
    jobs = jobs or max(1, min(8, (os.cpu_count() or 2) - 2))
    done, last = 0, -1
    with multiprocessing.Pool(jobs, _open, (fun, name, out)) as pool:
        for n in pool.imap_unordered(_copy, range(0, size, CHUNK)):
            done += n
            pct = min(99, done * 100 // size)
            if pct != last:
                print("progress %d" % pct, flush=True)
                last = pct
    return out


def main(argv):
    if len(argv) >= 2 and argv[0] == "is":
        return 0 if reader().is_ddi(argv[1]) else 1
    if len(argv) != 3 or argv[0] != "unwrap":
        print(__doc__, file=sys.stderr)
        return 2
    try:
        import zstandard  # noqa: F401 - the image's compression
    except ImportError:
        print("bofddi.py: python3-zstandard is not installed", file=sys.stderr)
        return 7
    try:
        out = unwrap(argv[1], argv[2])
    except Exception as e:      # noqa: BLE001 - said in one line, watch.sh shows it
        print("bofddi.py: cannot read %s: %s" % (os.path.basename(argv[1]), e), file=sys.stderr)
        return 4
    if out is None:
        return 5
    print("program=%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
