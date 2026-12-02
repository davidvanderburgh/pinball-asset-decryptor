#!/usr/bin/env python3
"""spkreplay.py - play one game of a Spooky machine's input trace on a rig (PAD-1806).

    spkreplay.py <recording folder | switches.log> [--slot N] [--ctl FILE] [--state FILE] [--dry]

The record is one game of the trace PAD's Spooky mode runtimes write (pad_input_trace: `[trace]`, `[swstate]`,
`[sw] <ms> ms +<n>h` lines, the Warden board's switch numbers), cut out of the machine's logs by
core/machine_replay.py. spkreplayrun.sh boots the game on the rig and runs this once it is in attract.

It puts the rig's board (spkwarden.py) in replay mode - every switch from the record, none made by the board
itself (trough, shooter lane, flipper strokes) and none held the 120 ms a hand press is - sets every switch as the
machine had it just before the first change it feeds (the [swstate] with the lead's changes taken back), then
feeds each change at its time: the first one second from now, every other as long after it as it was on the
machine. The lead-in is fed from 2 s before the game's start only, as swreplay.py does for Stern.

A Spooky game runs at its own speed (no game clock to slow or speed up), so the control file (--ctl, default
spkreplay.ctl in the rig folder) takes `pause`, `resume` and `stop` (the board's pause: the game is frozen, and so
is the record's clock); `speed` and `jump` are answered with a line saying they cannot be done. --state (default
spkreplay.state) says where it is, as JSON, a few times a second, as swreplay.py's does.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "spike2_emu"))
import spkctl  # noqa: E402
import swreplay  # noqa: E402  (its reading of a record and its control file; padsw is not used here)

LEAD_MS = swreplay.MACHINE_LEAD_MS
KEEP_LEAD_MS = swreplay.MACHINE_KEEP_LEAD_MS


def plan(path):
    """(changes, closed at the first) of a record: [(ms, 'sw', n, on)] from the game's lead-in on."""
    evs = [e for e in swreplay.read_events(path) if e[1] == "sw"]
    sws = swreplay.read_swstate(path)
    if not evs:
        return [], set()
    if sws:
        kept = [e for e in evs if e[0] >= sws[0] - KEEP_LEAD_MS]
        if kept and len(kept) < len(evs):
            print("replay: %d lead-in changes more than %d ms before the game's start not fed" %
                  (len(evs) - len(kept), KEEP_LEAD_MS), flush=True)
            evs = kept
        return evs, swreplay.state_before(sws, evs, evs[0][0])
    return evs, set()


class Rig:
    """The board's control socket, one connection."""

    def __init__(self, slot):
        self.s = spkctl.connect(slot)

    def ask(self, line):
        return spkctl.ask(self.s, line)


def main(argv):
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default
    slot = opt("--slot", os.environ.get("PAD_SLOT", "0"))
    path = swreplay.source_file(argv[0])
    evs, closed = plan(path)
    if not evs:
        print("replay: no switch changes in %s" % path)
        return 1
    print("replay: %d switch changes, %d to %d ms of game time" % (len(evs), evs[0][0], evs[-1][0]), flush=True)
    known = sorted({e[2] for e in evs} | closed)
    if "--dry" in argv:
        print("closed at the start: %s" % ",".join(str(s) for s in sorted(closed)))
        for t, kind, sw, on in evs:
            print("%d %s %s%d" % (t, kind, "+" if on else "-", sw))
        return 0
    root = os.environ.get("SPK_ROOT", "/var/tmp/pad_spooky")
    here = os.path.join(root, "rig%s" % slot)
    ctl = swreplay.Control(opt("--ctl", os.path.join(here, "spkreplay.ctl")),
                           opt("--state", os.path.join(here, "spkreplay.state")))
    try:
        rig = Rig(slot)
        print("replay: board %s" % rig.ask("replay 1"), flush=True)
        rig.ask("rstate %s %s" % (",".join(str(s) for s in sorted(closed)) or "-",
                                  ",".join(str(s) for s in known)))
    except OSError as e:
        print("replay: no rig board on slot %s (%s)" % (slot, e), flush=True)
        return 1
    print("replay: the machine's switches at the start: %s closed" %
          (",".join(str(s) for s in sorted(closed)) or "none"), flush=True)
    first, last = evs[0][0], evs[-1][0]
    frozen, paused_at = 0.0, None

    def now_ms():
        t = time.monotonic() if paused_at is None else paused_at
        return (t - frozen) * 1000.0
    shift = now_ms() + LEAD_MS - first
    late, missed, fed = 0, 0, 0

    def info(done=False):
        return dict(at=int(now_ms() - shift), first=first, last=last, speed=1.0, paused=paused_at is not None,
                    fed=fed, missed=missed, total=len(evs), jump=None, done=done)
    for t0, kind, sw, on in evs:
        t = t0 + shift
        while True:
            for what, arg in ctl.commands():
                if what in ("pause", "resume") and (paused_at is not None) != (what == "pause"):
                    try:
                        rig.ask("pause %d" % (what == "pause"))
                    except OSError:
                        pass
                    if what == "pause":
                        paused_at = time.monotonic()
                    else:
                        frozen += time.monotonic() - paused_at
                        paused_at = None
                    print("replay: %s at %d ms" % ("paused" if what == "pause" else "resumed", now_ms() - shift),
                          flush=True)
                elif what == "stop":
                    if paused_at is not None:
                        try:
                            rig.ask("pause 0")
                        except OSError:
                            pass
                    print("replay: stopped at %d ms, %d of %d changes in" % (now_ms() - shift, fed, len(evs)),
                          flush=True)
                    ctl.write(dict(info(True), stopped=True), True)
                    return 0
                elif what in ("speed", "jump"):
                    print("replay: a Spooky game runs at its own speed; %s is not done" % what, flush=True)
            ctl.write(info())
            now = now_ms()
            if paused_at is None and now >= t:
                break
            time.sleep(0.1 if paused_at is not None else min(0.1, max(0.001, (t - now) / 1000.0)))
        lag = now - t
        late = max(late, lag)
        try:
            reply = rig.ask("rsw %d %d" % (sw, 1 if on else 0))
        except OSError:
            print("replay: the rig's board went at %d ms; stopping" % t0, flush=True)
            ctl.write(info(True), True)
            return 1
        fed += 1
        ok = '"ok"' in reply
        if not ok:
            missed += 1
        print("replay: %d ms %s%d (%+d ms)%s" % (t0, "+" if on else "-", sw, lag, "" if ok else " NOT TAKEN"),
              flush=True)
    ctl.write(info(True), True)
    print("replay: done, %d changes, latest %d ms after its time, %d not taken" % (len(evs), late, missed),
          flush=True)
    return 0 if not missed else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
