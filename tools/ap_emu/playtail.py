#!/usr/bin/env python3
"""Follow the sounds and clips a rig's game starts, for the app's Sound and video log (PAD-2754).

    playtail.py <ap|bof|cgc|cgcpf|dp|jjp|p2k|pb|pbio|pedretti|spike1|spooky>

A hook inside the game appends one JSON line per sound, song and clip to ``played.jsonl`` in the rig's folder (its
launcher makes the file when PAD_PLAYLOG=1; what a line holds: pinball_decryptor/core/play_log.py). This prints each
line on, with

    run   which run of the game it is from (the file's first line), so a reader that comes back knows its place
    n     its number in that run, from 1
    ago   how long ago the game wrote it, in seconds, in place of the game's own clock ``s``

and ``{"paused": true|false, "ago": 0}`` when the game is frozen and when it goes on. Ends when stdin does.
"""
import glob
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOOK_S = 0.1
NAME = "played.jsonl"

#: rig -> (its folders under /var/tmp, the variable that moves them)
ROOTS = {
    "ap": [("pad_ap", "AP_ROOT")], "bof": [("pad_bof", "BOF_ROOT")], "cgc": [("pad_cgc", "CGC_ROOT")],
    "cgcpf": [("pad_cgcpf", "CGCPF_ROOT")], "dp": [("pad_dp", "DP_ROOT")], "pb": [("pad_pb", "PB_ROOT")],
    "pbio": [("pad_pbio", "PBIO_ROOT")], "pedretti": [("pad_pedretti", "PED_ROOT")],
    "p2k": [("pad_p2k", "P2K_ROOT")],
    "spooky": [("pad_spooky", "SPK_ROOT"), ("pad_spkproc", "SPP_ROOT")],
}
#: The rig with one game and no slots: its work folder is in $S1_WORK (tools/spike1_emu/playtail.sh).
ONE = {"spike1": "S1_WORK"}
RIGS = {*ROOTS, *ONE, "jjp"}


def folders(rig, slot):
    """Where that rig's game may keep its file."""
    if rig in ONE:
        return [os.environ[ONE[rig]]] if os.environ.get(ONE[rig]) else []
    if rig == "jjp":                            # in the jail of that slot (tools/jjp_emu/padpath.sh)
        return ["/var/tmp/jjp_slot%d/run/tmp/padplay" % slot if slot
                else (os.environ.get("JJP_JAIL") or "/var/tmp/jjp_run") + "/tmp/padplay"]
    return [os.path.join(os.environ.get(var) or "/var/tmp/" + name, "rig%d" % slot) for name, var in ROOTS[rig]]


def newest(dirs):
    """The file of the run that started last, or None."""
    best, top = None, -1.0
    for d in dirs:
        for p in glob.glob(os.path.join(d, NAME)):
            try:
                t = os.stat(p).st_mtime
            except OSError:
                continue
            if t > top:
                best, top = p, t
    return best


def frozen(folder):
    """Is the game stopped (the rigs pause by SIGSTOP)? None when there is no game."""
    try:
        with open(os.path.join(folder, "game.pid")) as f:
            pid = f.read().split()[0]
        with open("/proc/%s/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "T"
    except (OSError, IndexError):
        return None


class Follow:
    """One file's lines, whichever run it is of."""

    def __init__(self, dirs, say, clock=time.time, named=None):
        self.named = named                      # a rig's own way to a file's name: (run, line) -> line
        self.dirs, self.say, self.clock = dirs, say, clock
        self.key, self.pos, self.part, self.n, self.run = None, 0, b"", 0, None
        self.paused, self._names = False, None

    def names(self, folder):
        """The names a launcher wrote for the places its game's log gives (played.map.json), read once for a run."""
        if self._names is None or self._names[0] != self.run:
            try:
                with open(os.path.join(folder, "played.map.json"), encoding="utf-8") as f:
                    got = json.load(f)
            except (OSError, ValueError):
                got = {}
            self._names = (self.run, got if isinstance(got, dict) else {})
        return self._names[1]

    def look(self):
        path = newest(self.dirs)
        if path is None:
            return
        try:
            with open(path, "rb") as f:
                st = os.fstat(f.fileno())
                key = (path, st.st_ino)
                if key != self.key or st.st_size < self.pos:
                    self.key, self.pos, self.part, self.n, self.run = key, 0, b"", 0, None
                    self.paused = False
                f.seek(self.pos)
                data = f.read()
                self.pos = f.tell()
        except OSError:
            return
        lines = (self.part + data).split(b"\n")
        self.part = lines.pop()
        now = self.clock()
        for ln in lines:
            try:
                ev = json.loads(ln.decode("utf-8", "replace"))
                s = float(ev.pop("s"))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if self.run is None:
                self.run = "%d.%.3f" % (self.key[1], s)
            self.n += 1
            name = self.names(os.path.dirname(path)).get(str(ev.get("at"))) if ev.get("f") == "image.bin" else None
            if name:
                ev["f"] = name
            if self.named:
                ev = self.named(self.run, ev)
            ago = now - s
            ev.update(run=self.run, n=self.n, ago=round(ago, 3) if 0 <= ago < 86400 else 0)
            self.say(ev)
        stopped = frozen(os.path.dirname(path))
        if self.run is not None and stopped is not None and stopped != self.paused:
            self.paused = stopped
            self.say({"paused": stopped, "ago": 0})


def jjp_names(slot):
    """Jersey Jack: a sound or clip played from memory is named by its bytes (tools/jjp_emu/jjpplays.py)."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "jjp_emu"))
    import jjpplays
    now = [None, None]

    def named(run, ev):
        if now[0] != run:
            now[:] = run, jjpplays.Plays(lambda: jjpplays.running_root(slot))
        return jjpplays.line(now[1], ev)
    return named


def main(argv):
    if len(argv) != 1 or argv[0] not in RIGS:
        sys.stderr.write(__doc__)
        return 2
    try:
        slot = int(os.environ.get("PAD_SLOT") or 0)
    except ValueError:
        slot = 0
    over = threading.Event()

    def end():
        while sys.stdin.buffer.read(4096):
            pass
        over.set()
    threading.Thread(target=end, daemon=True).start()

    def say(ev):
        sys.stdout.write(json.dumps(ev) + "\n")
        sys.stdout.flush()
    follow = Follow(folders(argv[0], slot), say, named=jjp_names(slot) if argv[0] == "jjp" else None)
    try:
        while not over.is_set():
            follow.look()
            over.wait(LOOK_S)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
