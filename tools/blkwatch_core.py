#!/usr/bin/env python3
"""blkwatch_core.py - the part of watching a Blocks mode run that every emulator shares (PAD-2338, PAD-2392).

A watched build's mode keeps one small file, ``blk_<slug>``, in a folder of its rig (tools/spike2_emu/modes/sdk/
blk_watch.h has the layout; every runtime writes the same one). A rig's own ``blkwatch.py`` says where that folder is
and how its game is frozen; :class:`Watcher` prints one JSON line when something changed (core/block_watch.py takes
them) and takes one command a line on stdin:

    pause          freeze the whole game
    step <slug>    let it go on to the next block of that mode, and freeze it there
    resume         let it go on
    live <slug> <number> <base64>     PAD-2746: that mode's changed program for the running game

A mode that stops at a block waits by itself for up to two seconds; by then the game is frozen. Its ``held`` stays set
for as long as the game is frozen, and is cleared as it is let go - by Step, by Resume, or by the game window's own
Pause.

FROZEN TIME. Spike 2's Pause hides the frozen time from every clock the game reads. The others stop the game's
processes and the clock runs on, so a :class:`SigRig` keeps word 14 of each file at the time the game has been frozen,
in ms, and the mode runtime takes that off its clock (when it watches: a machine's never does). It is kept while the
game stands still, whoever froze it, so it is right at the moment the game goes on.

A CHANGED MODE (PAD-2746). ``live`` writes ``live_<slug>.swap`` beside the watch files: the number on the first line,
then the program as that maker's runtime reads it. The runtime takes it when the mode is not running and says so in
``live_<slug>.done`` (``<number> ok``, ``wait`` or ``no <why>``), which is told as
``{"took": slug, "serial": number, "said": "ok"}``. The swap file stays, so a game started again in this run has it too.

When stdin ends (the app closed, or the run is over) nothing is left behind: no stop is asked for, and a game this
paused goes on.

Every read and write is a plain pread / pwrite: a mapping of a file that is made again would end this with SIGBUS.
"""
import base64
import binascii
import glob
import json
import re
import os
import select
import signal
import struct
import sys
import time

MAGIC = 0x424C4B57
CTL = 48                    # cmd, held
FROZEN = 56                 # word 14: ms the game has been frozen (0 where the emulator hides that time)
POLL_S = 0.03
FAST_S = 0.01               # while something asked for has not happened yet
PRESS_S = 1.5               # a press not served by then is made again
NONE = 0xFFFFFFFF


def _pread(path, n, at=0):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return b""
    try:
        return os.pread(fd, n, at)
    except OSError:
        return b""
    finally:
        os.close(fd)


def _pwrite(path, data, at):
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError:
        return False
    try:
        return os.pwrite(fd, data, at) == len(data)
    except OSError:
        return False
    finally:
        os.close(fd)


def parse(data):
    """A watch file as a dict, or None while it is half made."""
    if len(data) < 64:
        return None
    head = struct.unpack_from("<16I", data)
    magic, version, nb, nv, nt = head[:5]
    at = 64 + 4 * nb
    end = (at + 4 * nt + 7) & ~7
    if magic != MAGIC or version != 1 or len(data) < end + 8 * nv:
        return None
    return {"hits": struct.unpack_from("<%dI" % nb, data, 64),
            "timers": struct.unpack_from("<%di" % nt, data, at),
            "vars": struct.unpack_from("<%dq" % nv, data, end),
            "on": bool(head[5]), "secs": None if head[6] == NONE else head[6], "player": head[7],
            "held": head[13] - 1 if head[13] else None}


class Files:
    """The watch files of one folder."""

    def __init__(self, dump):
        self.dump = dump
        self.paths = {}
        self.looked = -9.0

    def files(self, now):
        if now - self.looked > 0.5:
            self.looked = now
            self.paths = {os.path.basename(p)[4:]: p for p in glob.glob(os.path.join(glob.escape(self.dump), "blk_*"))}
        return self.paths

    def read(self, slug):
        return parse(_pread(self.paths.get(slug, ""), 1 << 20))

    def put_live(self, slug, serial, data):
        """A changed program beside the watch files, whole or not at all."""
        at = os.path.join(self.dump, "live_" + slug)
        try:
            with open(at + ".new", "wb") as f:
                f.write(b"%d\n" % serial + data)
            os.chmod(at + ".new", 0o644)            # the game may be another user's
            os.replace(at + ".new", at + ".swap")
        except OSError as e:
            return e.strerror or str(e)
        return ""

    def said_live(self, slug):
        """``(number, what)`` of the last answer, None while there is none."""
        line = _pread(os.path.join(self.dump, "live_%s.done" % slug), 1024)
        if not line.endswith(b"\n"):
            return None
        words = line.decode("utf-8", "replace").strip().split(" ", 1)
        return (int(words[0]), words[1]) if len(words) == 2 and words[0].isdigit() else None

    def control(self, slug, cmd):
        _pwrite(self.paths.get(slug, ""), struct.pack("<II", cmd, 0), CTL)


class SigRig(Files):
    """A game that is frozen by stopping its processes. *pids*: a function giving them, the game itself first."""

    def __init__(self, dump, pids, clock=time.monotonic):
        Files.__init__(self, dump)
        self.pids, self.clock = pids, clock
        self.since = None           # when it was seen standing still
        self.had = {}               # slug -> the frozen ms it had by then

    @staticmethod
    def _stopped(pid):
        d = _pread("/proc/%d/stat" % pid, 512)
        return d[d.rfind(b")") + 2:][:1] in (b"T", b"t") if d else None

    def paused(self):
        pids = self.pids()
        now = self._stopped(pids[0]) if pids else None
        if now:
            self._count()
        elif now is False:
            self.since, self.had = None, {}
        return now

    def _count(self):
        """The time it has been frozen so far, told to every mode."""
        if self.since is None:
            self.since = self.clock()
        for slug, path in self.files(self.clock()).items():
            if slug not in self.had:
                d = _pread(path, 4, FROZEN)
                if len(d) != 4:
                    continue
                self.had[slug] = struct.unpack("<I", d)[0]
            ms = self.had[slug] + int((self.clock() - self.since) * 1000)
            _pwrite(path, struct.pack("<I", ms & 0xFFFFFFFF), FROZEN)

    def turn(self, on):
        if not on and self.since is not None:
            self._count()
        self.freeze(on)
        if on and self.since is None:
            self.since = self.clock()

    def freeze(self, on):
        """The stop itself; a rig with a Pause of its own asks that instead."""
        pids = self.pids()
        for pid in (pids if on else reversed(pids)):
            try:
                os.kill(pid, signal.SIGSTOP if on else signal.SIGCONT)
            except OSError:
                pass


class GroupRig(SigRig):
    """A game started by a script of its own (Jersey Jack's): the first process's whole group is stopped with it, as
    the window's own Pause does."""

    def freeze(self, on):
        for pid in self.pids()[:1]:
            try:
                os.killpg(os.getpgid(pid), signal.SIGSTOP if on else signal.SIGCONT)
            except OSError:
                pass


class Watcher:
    def __init__(self, rig, say):
        self.rig, self.say = rig, say
        self.said = {}              # slug -> what was last told of it
        self.paused = None
        self.want = None            # True / False: frozen or going, until the game is
        self.pressed = -9.0
        self.froze = set()          # the modes held in a game that is frozen
        self.armed = ""             # the mode that was told to stop at its next block
        self.mine = False           # the pause is this watcher's
        self.live = {}              # slug -> (the number of its change on the way in, what was last told of it)

    def ask(self, line):
        words = line.split()
        if not words:
            return
        slug = words[1] if len(words) > 1 else ""
        if words[0] == "step" and slug in self.rig.paths:
            self._let_go(slug)
            self.armed = slug
            self.want = False
        elif words[0] == "live" and len(words) in (3, 4) and re.match(r"[A-Za-z0-9_-]+$", slug) and words[2].isdigit():
            serial = int(words[2])
            try:
                why = self.rig.put_live(slug, serial, base64.b64decode(words[3] if words[3:] else ""))
            except binascii.Error:
                why = "the change did not arrive whole"
            if why:
                self.say({"took": slug, "serial": serial, "said": "fail " + why})
            else:
                self.live[slug] = (serial, None)
        elif words[0] in ("pause", "resume"):
            pause = words[0] == "pause"
            if not (pause and (self.froze or self.want)):        # stopped at a block already: it stays there
                self._let_go()
            self.want = pause

    def _let_go(self, step=""):
        for slug in self.rig.paths:
            self.rig.control(slug, 1 if slug == step else 0)
        self.froze.clear()
        self.armed = ""

    def _drive(self, now):
        if self.want is None or self.paused is None:
            return
        if self.paused == self.want:
            self.mine = self.want
            self.want = None
            self.pressed = -9.0
        elif now - self.pressed > PRESS_S:
            self.pressed = now
            self.rig.turn(self.want)

    def poll(self, now):
        paused = self.rig.paused()
        if paused is not None and paused != self.paused:
            self.paused = paused
            self.say({"paused": paused})
        self._drive(now)
        for slug, (serial, was) in list(self.live.items()):
            got = self.rig.said_live(slug)
            if got is None or got[0] != serial or got[1] == was:
                continue
            self.live[slug] = (serial, got[1])
            if got[1] != "wait":
                del self.live[slug]
            if got[1] == "ok":
                self.said.pop(slug, None)           # its new blocks are told from the start
            self.say({"took": slug, "serial": serial, "said": got[1]})
        paths = self.rig.files(now)
        for slug in [s for s in self.said if s not in paths]:
            del self.said[slug]
            self.froze.discard(slug)
            self.say({"gone": slug})
        for slug in paths:
            got = self.rig.read(slug)
            if got is None:
                continue
            if got["held"] is not None and self.want is not False:
                if self.paused:
                    self.froze.add(slug)
                elif slug in self.froze:         # the game window's own Pause key let the game go on
                    self.rig.control(slug, 0)
                    self.froze.discard(slug)
                    got["held"] = None
                elif self.want is None:
                    self.armed = ""
                    self.want = True
                    self._drive(now)
            self._tell(slug, got)

    def _tell(self, slug, got):
        was = self.said.get(slug)
        if was and any(a < b for a, b in zip(got["hits"], was["hits"])):     # the game booted again
            self.say({"gone": slug})
            was = None
        out = {}
        ran = {str(i): h for i, h in enumerate(got["hits"]) if h != (was["hits"][i] if was else 0)}
        if ran:
            out["hits"] = ran
        for key in ("vars", "on", "secs", "player", "held"):
            if was is None or got[key] != was[key]:
                out[key] = got[key]
        secs = [-1 if ms < 0 else (ms + 999) // 1000 for ms in got["timers"]]      # a second at a time
        if was is None or secs != was["shown"]:
            out["timers"] = got["timers"]
        got["shown"] = secs
        self.said[slug] = got
        if out:
            out["mode"] = slug
            self.say(out)

    def wait_s(self):
        return FAST_S if self.want is not None or self.armed else POLL_S

    def _until_so(self):
        """Waits until the game is as wanted."""
        t0 = time.monotonic()
        while self.want is not None and time.monotonic() - t0 < 4:
            p = self.rig.paused()
            self.paused = self.paused if p is None else p
            self._drive(time.monotonic())
            time.sleep(0.01)

    def leave(self):
        self._let_go()
        self._until_so()                         # a press on its way is seen through, or it would land afterwards
        if self.paused and self.mine:
            self.want = False
            self._until_so()


def serve(rig, alive=None, wait_s=1800.0):
    """The helper: one process for as long as the run is watched. *alive*: None, or a function that is True once the
    run it was started for is up, and False when it is not (yet, or any more): the helper waits for it, says
    ``{"live": true}``, and ends with it."""
    def say(d):
        sys.stdout.write(json.dumps(d, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    w = Watcher(rig, say)
    buf = b""
    t0 = time.monotonic()
    looked, live = -9.0, alive is None
    try:
        while True:
            now = time.monotonic()
            if alive is not None and now - looked > 0.5:
                looked = now
                up = alive()
                if live and not up:
                    break
                if up and not live:
                    live = True
                    say({"live": True})
                if not live and now - t0 > wait_s:
                    break
            if live:
                w.poll(now)
            if select.select([0], [], [], w.wait_s() if live else 0.25)[0]:
                got = os.read(0, 4096)
                if not got:
                    break
                buf += got
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    if live:
                        w.ask(line.decode("utf-8", "replace"))
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        if live:
            w.leave()
    return 0


def boxed_pid(pidfile, pid, known):
    """PAD-2579: a game that can save its state runs in a container (xbox_emu/box.sh), and the number in its pid file is
    the one it has in there. This helper is started before the container is, so it stands outside of it -> the game's
    number out here; None = there is no container, or this process is in it. *known* keeps the answer."""
    rig, name = os.path.split(os.path.dirname(os.path.abspath(pidfile)))
    if not name.startswith("rig"):
        return None
    try:
        outer = int(_pread(os.path.join(rig, "box" + name[3:], "game.pid"), 32))
        space = os.readlink("/proc/%d/ns/pid" % outer)
        if space == os.readlink("/proc/self/ns/pid"):
            return None
    except (OSError, ValueError):
        return None
    if known.get((space, pid)):
        return known[space, pid]
    for p in os.listdir("/proc"):
        try:
            if not p.isdigit() or os.readlink("/proc/%s/ns/pid" % p) != space:
                continue
            with open("/proc/%s/status" % p) as f:
                inside = next((ln.split()[-1] for ln in f if ln.startswith("NSpid:")), "")
        except OSError:
            continue
        if inside == str(pid):
            known[space, pid] = int(p)
            return int(p)
    raise OSError("the game is not up in its container")


def follow(args):
    """The helper of a rig whose game is one process: ``<watch files' folder> <pid file> <the run's id file> <id>``,
    and ``group`` when it is a group of them.
    Live from the moment the game that carries this id is up, until it is gone."""
    dump, pidfile, idfile, run_id = args[:4]

    inner = {}

    def pids():
        try:
            pid = int(_pread(pidfile, 32))
            pid = boxed_pid(pidfile, pid, inner) or pid
            os.kill(pid, 0)
            return [pid]
        except (OSError, ValueError):
            return []

    def alive():
        return _pread(idfile, 64).decode("ascii", "replace").strip() == run_id and bool(pids())

    return serve((GroupRig if args[4:] == ["group"] else SigRig)(dump, pids), alive=alive)


def run(main):
    try:
        sys.exit(main())
    except BrokenPipeError:
        os._exit(0)


if __name__ == "__main__":
    run(lambda: follow(sys.argv[1:6]))
