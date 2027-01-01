#!/usr/bin/env python3
"""s3replay.py - hand a Spike 3 rig the switches of a game played on the machine, at the times they happened (PAD-1804).

    s3replay.py <recording folder | trace> --slot N [--go FILE] [--hands FILE] [--speed K] [--ctl FILE] [--state FILE]
                [--dry]

The record is one game of a machine's input trace (the mode runtime's /dump/pad_input_trace, machine_replay.py cuts
it out of a Grab logs zip): `[sw] <ms> ms +<id>h` lines, the switches closed as the game started (`[swstate]`) and,
on Spike 3, where each switch comes in (`[swmap] <ms> ms <id>:<board>.<bit>,...`, off the game's own switch record).
The rig's switches are set by board and bit (s3bridge.py's nodesw, 8 bytes a node board, 1 = closed; the CPU
board's are spi.in, active low, its bit = the switch's index less 8 - s3press.py's rule), so the map is what lets
the replay close the very input the machine's game saw.

THE SWITCHES AS THEY STOOD. Every switch the record knows of is set as it was just before the first change (the
[swstate] with the lead's edges taken back - swreplay.py's state_before) and held so, written again every half
second, until --go FILE exists (not while --hands FILE does: s3replay.sh is pressing Start through a first-boot
screen): s3replay.sh lets the game boot, settle in attract and only then says go. The balls
resting in the trough are in that state, so the bridge's ball model stays off (PAD_S3_BALLS=0): every edge the
balls made on the machine is in the record.

THE CLOCK. The first change goes in MACHINE_LEAD_MS of the game's time after go, each later one as long after it as
on the machine - on the GAME's clock. PAD-2151: s3speed.so runs the game's clock K times the wall's (s3speed.py, the
slot's control block), so the feeder's clock is swreplay.py's RigClock: each look adds the real time since the last,
times the speed in effect, and nothing while the replay is paused. A `pause` HOLDS the game's clock (the block's
speed 0: the game runs on, its clock and timers stand still) and `resume` lets it go at the speed it had, so the game
does not see the pause at all. Never SIGSTOP: the kernel runs the game's watchdog timer on through a stop, and the
game ends itself (exit 5, DISPATCH TIMEOUT) the moment it is let go after more than a few seconds. A run without the
block (a rig built before s3speed.so) has one speed and the old freeze: `speed` and `jump` are refused there.

--ctl FILE / --state FILE (default s3replay.ctl / s3replay.state in the slot) work as swreplay.py's: `speed K`
(0.25 to 8), `pause`, `resume`, `jump MS` (on to the record's MS at JUMP_SPEED, then back to the speed it had; a
jump back is refused - the game cannot be unplayed) and `stop`. The state JSON has the same keys (at, first, last,
speed, paused, fed, missed, total, jump, done).
"""
import json
import os
import re
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "spike2_emu"))
sys.path.insert(0, HERE)

BASE = "/var/tmp/pad-s3/slot%s"
SWMAP = re.compile(r"\[swmap\] \d+ ms ([\d:.,]*)")
SW = re.compile(r"\[sw\] (\d+) ms((?: [-+]\d+\S)+)")
SWSTATE = re.compile(r"\[swstate\] (\d+) ms closed ?([\d,]*)")
#: how far after go the first change goes in, and how much of the lead before the game's start is fed (the Start
#: press and what came with it: the rest is in the held state) - swreplay.py's machine values
MACHINE_LEAD_MS = 1000
#: a jump's speed, and the speeds a control file may ask for (swreplay.py's)
JUMP_SPEED = 4.0
SPEEDS = (0.25, 8.0)
MACHINE_KEEP_LEAD_MS = 2000
HOLD_EVERY_S = 0.5


def source_file(path):
    return os.path.join(path, "switches.log") if os.path.isdir(path) else path


def read_trace(path):
    """``(edges, swstate, swmap)``: edges [(ms, id, closed)] in time order (one line's in their order), the first
    [swstate] as ``(ms, {closed ids})`` or None, and {id: (board, bit)} from every [swmap] line."""
    edges, swstate, swmap = [], None, {}
    with open(path, "rb") as f:
        for raw in f:
            line = raw.decode("utf-8", "replace")
            mm = SW.search(line)
            if mm:
                t = int(mm.group(1))
                for tok in mm.group(2).split():
                    if tok[-1] != "m":                       # the shim's motor end stops: never a machine's
                        edges.append((t, int(tok[1:-1]), tok[0] == "+"))
                continue
            mm = SWSTATE.search(line)
            if mm and swstate is None:
                swstate = (int(mm.group(1)), {int(x) for x in mm.group(2).split(",") if x})
                continue
            mm = SWMAP.search(line)
            if mm:
                for item in mm.group(1).split(","):
                    try:
                        sid, where = item.split(":")
                        board, bit = where.split(".")
                        swmap[int(sid)] = (int(board), int(bit))
                    except ValueError:
                        pass
    edges.sort(key=lambda e: e[0])
    return edges, swstate, swmap


def state_before(swstate, edges, first_ms):
    """Every switch closed just before *first_ms* (swreplay.py's rule, on this module's edge tuples)."""
    at, closed = swstate
    closed = set(closed)
    for t, sw, on in reversed([e for e in edges if first_ms <= e[0] < at]):
        (closed.discard if on else closed.add)(sw)
    for t, sw, on in [e for e in edges if at <= e[0] < first_ms]:
        (closed.add if on else closed.discard)(sw)
    return closed


def plan(path, names=None):
    """``(edges, start_state, swmap, dropped)``: the edges to feed (the lead cut to MACHINE_KEEP_LEAD_MS before the
    game's start, and the older coins and menu buttons swreplay.early_lead names by *names*, {(board, bit): name}: the
    record's own numbers are the game's, not the rig table's), the switches
    closed before the first of them, the map, and how many lead edges were dropped."""
    edges, swstate, swmap = read_trace(path)
    dropped = 0
    start = set()
    if swstate:
        kept = [e for e in edges if e[0] >= swstate[0] - MACHINE_KEEP_LEAD_MS]
        if names and kept:
            import swreplay
            old = [e for e in edges if e[0] < swstate[0] - MACHINE_KEEP_LEAD_MS]
            by_id = {sw: names[place] for sw, place in swmap.items() if place in names}
            kept = [old[i] for i in swreplay.early_lead(old, by_id, swreplay.before_over(path))] + kept
        dropped = len(edges) - len(kept)
        edges = kept
        start = state_before(swstate, edges, edges[0][0]) if edges else set(swstate[1])
        if names and kept:
            edges = swreplay.missing_coins(edges, by_id, swreplay.players_of(path), swstate[0]) + edges
    return edges, start, swmap, dropped


class Inputs:
    """The slot's switch inputs, by board and bit: nodesw for the node boards (logical), spi.in for the CPU board
    (active low, bit = index - 8). Both are mapped by the bridge / s3spid: written in place, never replaced."""

    def __init__(self, slot):
        self.d = BASE % slot

    def ready(self):
        return os.path.exists(os.path.join(self.d, "nodesw")) and os.path.exists(os.path.join(self.d, "spi.in"))

    def set(self, board, bit, closed):
        if board == 0:
            p, bit, closed = os.path.join(self.d, "spi.in"), bit - 8, not closed
            if bit < 0:
                return False
        else:
            p, bit = os.path.join(self.d, "nodesw"), 8 * board * 8 + bit
        off = bit // 8
        try:
            with open(p, "r+b") as f:
                f.seek(off)
                b = f.read(1)
                if not b:
                    return False
                v = b[0]
                v = (v | (1 << (bit % 8))) if closed else (v & ~(1 << (bit % 8)) & 0xFF)
                f.seek(off)
                f.write(bytes([v]))
                f.flush()
            return True
        except OSError:
            return False


def GameClock(*a, **kw):
    """The feeder's clock is every rig's (replayclock.py, PAD-2376)."""
    import s3speed
    return s3speed.GameClock(*a, **kw)


def game_pids(slot):
    try:
        import s3keys
        return s3keys.game_pids(slot)
    except Exception:
        return []


def main(argv):
    def opt(name, conv=int, default=None):
        return conv(argv[argv.index(name) + 1]) if name in argv else default
    path = source_file(argv[0])
    import swreplay                                          # the switch names, the control file and the state file
    slot = opt("--slot", str)
    table = opt("--names", str)
    edges, start, swmap, dropped = plan(path, swreplay.switch_names(table, by_place=True))
    swstate = read_trace(path)[1]
    if not edges:
        print("replay: no switch changes in %s" % path)
        return 1
    unmapped = sorted({e[1] for e in edges} - set(swmap))
    print("replay: %d switch changes, %d to %d ms of the machine's clock; %d switches mapped to board.bit" %
          (len(edges), edges[0][0], edges[-1][0], len(swmap)), flush=True)
    if dropped:
        print("replay: %d lead-in changes more than %d ms before the game's start not fed" %
              (dropped, MACHINE_KEEP_LEAD_MS), flush=True)
    if unmapped:
        print("replay: no board.bit for switch%s %s (the record has no [swmap] of them): not fed" %
              ("" if len(unmapped) == 1 else "es", ",".join(map(str, unmapped))), flush=True)
    if "--dry" in argv:
        print("closed at the start: %s" % ",".join(str(s) for s in sorted(start)))
        for t, sw, on in edges:
            print("%d %s%d %s" % (t, "+" if on else "-", sw, "%d.%d" % swmap[sw] if sw in swmap else "?"))
        return 0
    if not slot:
        print("replay: --slot N")
        return 2
    sd = BASE % slot
    ctl = swreplay.Control(opt("--ctl", str, os.path.join(sd, "s3replay.ctl")),
                           opt("--state", str, os.path.join(sd, "s3replay.state")))
    import s3speed
    blk = s3speed.Block(slot)
    speed0 = opt("--speed", float)
    go = opt("--go", str)
    hands = opt("--hands", str)       # while this file is there someone else is pressing switches: hold nothing
    io = Inputs(slot)
    known = sorted((set(e[1] for e in edges) | start) & set(swmap))

    def hold():
        if hands and os.path.exists(hands):
            return
        for sw in known:
            io.set(swmap[sw][0], swmap[sw][1], sw in start)

    while not io.ready():
        time.sleep(0.2)
    hold()
    print("replay: the machine's switches at the start: %s closed" %
          (",".join(str(s) for s in sorted(start)) or "none"), flush=True)
    while go and not os.path.exists(go):
        if any(w == "stop" for w, _ in ctl.commands()):
            ctl.write(dict(at=edges[0][0], first=edges[0][0], last=edges[-1][0], speed=1.0, paused=False, fed=0,
                           missed=0, total=len(edges), jump=None, done=True, stopped=True), True)
            print("replay: stopped before it began")
            return 0
        time.sleep(HOLD_EVERY_S)
        hold()                                               # the bridge may have made nodesw again at its start
    if not table:
        # only now: the slot's table is written as its game comes up, and until then it is the last game's
        names = swreplay.switch_names(os.path.join(sd, "tables/game/switch_list.txt"), by_place=True)
        n = len(edges)
        edges, start, swmap, dropped = plan(path, names)
        if len(edges) > n:
            print("replay: %d coin and button changes go in before it, from %d ms before the start" %
                  (len(edges) - n, swstate[0] - edges[0][0]), flush=True)
            known = sorted((set(e[1] for e in edges) | start) & set(swmap))
            hold()

    first, last = edges[0][0], edges[-1][0]
    speedy = blk.ok()                                        # PAD-2151: this run's game has s3speed.so
    if not speedy:
        print("replay: this rig has no game-speed control (no s3speed.so): one speed, no jump", flush=True)
    else:
        # always asked, 1x too: it puts every wait the game makes from here on the warp's clock, so a pause can hold it
        print("replay: speed %gx" % blk.request(min(SPEEDS[1], max(SPEEDS[0], speed0 or 1.0))), flush=True)
    clock = GameClock(blk.speed if speedy else (lambda: 1.0))
    t0 = first - MACHINE_LEAD_MS                             # the record's ms at go; the record's ms = t0 + clock
    print("replay: the record's %d ms is %d ms of the game's time from now" % (first, MACHINE_LEAD_MS), flush=True)
    paused_at, frozen, fed, skipped, late = None, [], 0, 0, 0
    jump, back = None, None
    resume_k = 1.0                                           # the speed a held game goes on at
    last_alive = time.monotonic()

    def now_rec():
        return int(t0 + clock.now())

    def info(done=False):
        # paused, the game's clock is held (0x): the speed shown is the one it goes on at
        speed = (resume_k if paused_at is not None else blk.speed()) if speedy else 1.0
        return dict(at=now_rec(), first=first, last=last, start=swstate[0] if swstate else None, speed=speed,
                    paused=paused_at is not None, fed=fed, missed=0, total=len(edges), jump=jump, done=done,
                    mono=time.monotonic())

    def freeze():
        nonlocal paused_at, resume_k
        if speedy:
            resume_k = blk.asked()
            blk.hold()
        else:
            frozen[:] = game_pids(slot)
        for pid in frozen:
            try:
                os.kill(pid, signal.SIGSTOP)
            except OSError:
                pass
        clock.hold(True)
        paused_at = time.monotonic()

    def thaw():
        nonlocal paused_at
        if paused_at is not None and speedy:
            blk.request(resume_k)
        if paused_at is not None:
            clock.hold(False)
        paused_at = None
        for pid in frozen:
            try:
                os.kill(pid, signal.SIGCONT)
            except OSError:
                pass
        del frozen[:]

    try:
        for t, sw, on in edges:
            while True:
                for what, arg in ctl.commands():
                    if what == "pause" and paused_at is None:
                        freeze()
                        print("replay: paused at %d ms" % now_rec(), flush=True)
                    elif what == "resume" and paused_at is not None:
                        thaw()
                        print("replay: resumed at %d ms" % now_rec(), flush=True)
                    elif what == "stop":
                        thaw()
                        if jump is not None:
                            blk.request(back or 1.0)
                        print("replay: stopped at %d ms, %d of %d changes in" % (now_rec(), fed, len(edges)),
                              flush=True)
                        ctl.write(dict(info(True), stopped=True), True)
                        return 0
                    elif what in ("speed", "jump") and not speedy:
                        print("replay: this rig runs the game at its own speed only (%s refused)" % what,
                              flush=True)
                    elif what == "speed":
                        if jump is not None:
                            back = arg                       # taken up when the jump lands
                        elif paused_at is not None:
                            resume_k = arg                   # taken up on resume
                        else:
                            blk.request(arg)
                        print("replay: speed %gx" % arg, flush=True)
                    elif what == "jump":
                        if arg <= now_rec():
                            print("replay: %d ms is behind; a replay only jumps on" % arg, flush=True)
                        else:
                            if jump is None:
                                back = resume_k if paused_at is not None else blk.asked()
                            jump = arg
                            resume_k = JUMP_SPEED
                            blk.request(JUMP_SPEED)
                            thaw()
                            print("replay: on to %d ms at %gx" % (arg, JUMP_SPEED), flush=True)
                if jump is not None and now_rec() >= jump:
                    blk.request(back or 1.0)
                    print("replay: at %d ms; back to %gx" % (jump, back or 1.0), flush=True)
                    jump = None
                if paused_at is None and time.monotonic() - last_alive > 2.0:
                    last_alive = time.monotonic()
                    if not game_pids(slot):
                        print("replay: the game is gone at %d ms; stopping" % now_rec(), flush=True)
                        ctl.write(info(True), True)
                        return 1
                ctl.write(info())
                now = now_rec()
                if paused_at is None and now >= t:
                    break
                time.sleep(0.1 if paused_at is not None else
                           min(0.1, max(0.001, (t - now) / 1000.0 / max(0.25, info()["speed"]))))
            lag = now_rec() - t
            late = max(late, lag)
            if sw not in swmap:
                skipped += 1
                continue
            board, bit = swmap[sw]
            io.set(board, bit, on)
            fed += 1
            print("replay: %d ms %s%d (%d.%d, %+d ms)" % (t, "+" if on else "-", sw, board, bit, lag), flush=True)
    finally:
        thaw()
    if jump is not None:
        blk.request(back or 1.0)
        jump = None
    ctl.write(info(True), True)
    print("replay: done, %d changes, latest %d ms after its time, %d with no board.bit" % (fed, late, skipped),
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
