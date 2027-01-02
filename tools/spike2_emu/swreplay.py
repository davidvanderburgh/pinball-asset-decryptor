#!/usr/bin/env python3
"""swreplay.py - hand a recorded run's switches to a rig at the game times they happened (PAD-733, PAD-764, PAD-1786).

    swreplay.py <recording folder | log> [--from MS] [--to MS] [--skip-src LETTERS] [--align MS]
                [--film MS:N[,MS:N]] [--machine] [--speed K] [--ctl FILE] [--state FILE] [--dry]

A recording (runrec.py) is a folder holding the run's switches.log: every switch the game was handed, as the shim
logged it (`[sw] <ms> ms +<id><who> -<id><who> ...`), each spinner rip (`[swspin] <ms> ms id=<id> ... rip START/END`)
and the time the game spent frozen (`[pause] <ms> ms frozen <total> ms in all`). Any guest log (gzwatch.log, game.out)
reads the same way. replayrun.sh boots the recording's card on its NVRAM and runs this; it can also be pointed at a
run by hand (PAD_SW_FILE=<rig dump>/padsw).

EVERYTHING IS TIMED ON THE GAME'S OWN CLOCK. The stamps are the raw CLOCK_MONOTONIC from the boot's first switch
scan, which padsw.guest_ms() reads off the same counter here (qemu-user shares the host's clock) - so a rig that is
slower or faster to boot still lands each change at its game time. A Pause stops the game's clocks but not that one,
so the frozen time is taken off both sides: the session's from its [pause] lines, the rig's from the block's own
total. A paused session replays without pausing, and a replay can be paused. PAD-1786: the rig's clock here runs at
the game's speed (padspeed.py, padsw.speed): each look adds the real time since the last one, less what was frozen,
times the speed in effect - so a replay at 2x or 0.5x lands each change at its game time too.

WHO IS REPLAYED. Every edge, whoever made it - the keyboard (k), the playfield (f), the ball feeder (b), autoattract
(a), the window's own latch (w), the scripts, a machine's hardware (h) - except `m`, the shim's own motor end stops,
which the replay's game makes itself from its own coils. replayrun.sh turns the replay rig's ball feeder and
autoattract OFF so the edges they made are delivered once, from the record, at their times. --skip-src adds letters
(PAD-733's replay skipped only `a` with autoattract left on).

--align MS: the session's change at MS happens NOW on the rig's game clock, and every other one as long before or
after it as it was. --film MS:N: at the session's MS, N frames of the glass back to back (glshot.sh, into
$OUT/film_<MS>_NN.png). --dry: print the timeline and stop.

--machine (PAD-1786): the record is one game of a machine's input trace (the mode runtime's /dump/pad_input_trace,
machinereplay.py cuts it out of a Grab logs zip). Its stamps are the machine's own clock, so the first change is
aligned to now (unless --align says otherwise), and before it the rig's switches are set as the machine's were then:
the trace's [swstate] line (every switch closed as the game started) with the lead's edges taken back.

DRIVEN WHILE IT RUNS (PAD-1786, the Emulate tab's Replay a machine game): --ctl FILE (default swreplay.ctl beside the
switch block) is read for lines `speed K` (0.25 to 8), `pause`, `resume` and `jump MS` (on to the record's MS at
JUMP_SPEED, then back to the speed it had; a jump back is refused - the game cannot be unplayed) and `stop` (the
rest of the record is not fed; the replay ends as if done). --state FILE
(default swreplay.state) says where it is, as JSON, a few times a second: the record's ms now, its first and last,
the speed, paused, changes fed and not taken, done, and `shift`: the rig's game ms less the record's (PAD-1807).

THE MODE LOG AS IT GROWS (PAD-1807). When the state file is in a folder of its own (replayrun.sh's --out), the
rig's /dump/mode.log is copied there as mode.live.log while the record is fed: the new whole lines, a couple of
times a second. The Emulate tab reads it with `shift` to show the replay's mode log beside the machine's as the game
plays, not only when it is over. A log that starts again (the runtime moves a full one to mode.log.1) is copied from
its start.
"""
import json
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import padsw  # noqa: E402

SW = re.compile(r"\[sw\] (\d+) ms((?: [-+]\d+\S)+)")
SPIN = re.compile(r"\[swspin\] (\d+) ms id=(\d+) .*?rip (START|END)")
PAUSE = re.compile(r"\[pause\] (\d+) ms frozen (\d+) ms in all")
SWSTATE = re.compile(r"\[swstate\] (\d+) ms closed ?([\d,]*)")
#: the shim's own motor end stops: the replay's game drives its motors itself
SKIP_ALWAYS = "m"
#: how long one change may take to reach the merge before it is called missed
CONFIRM_S = 0.05
#: a jump's speed, and the speeds a control file may ask for
JUMP_SPEED = 4.0
SPEEDS = (0.25, 8.0)
#: how far before the first change a machine record's alignment puts it
MACHINE_LEAD_MS = 1000
#: --machine feeds the trace's lead-in only from this long before the game's start: the Start press and what came
#: with it. The rest is in the switches held from the start ([swstate]). A lead-in can hold service-button presses
#: (an operator, or a rig job walking Guided Setup), and fed into an attract that has no menu open they opened the
#: service menu in place of a game (PAD-1786's third replay)
MACHINE_KEEP_LEAD_MS = 2000
#: PAD-2763: what is fed of the lead before that, by the switch's name in the rig's own table. A start menu is opened by
#: a Start seconds before the press that starts the game, and a game not on free play has its coins before both
OPENS = re.compile(r"(?i)\bcoin\b(?! door)|\bstart button\b")
MENU = re.compile(r"(?i)\bflipper button\b|\baction button\b")
SERVICE = re.compile(r"(?i)\bservice\b")
BEFORE = re.compile(r"\[before\] (\d+) ms")
COIN = re.compile(r"(?i)\bcoin\b(?! door)")
#: a credit a machine had left from before is nowhere in its record: the quarters to one credit, as the games are set
#: from the factory, and how far apart they go in, ms
COINS_PER_CREDIT, COIN_EVERY_MS, COIN_DOWN_MS = 4, 500, 150
PLAYER = re.compile(r"\[trace\] \d+ ms (?:ball_end \d+ player (\d+)|game \d+ over).*? scores ([\d ]+)")


def source_file(path):
    if os.path.isdir(path):
        return os.path.join(path, "switches.log")
    return path


def read_events(path, skip=""):
    """[(game ms, kind, id, value)] in game-time order: kind 'sw' (value = closed) or 'spin' (value = ripping).
    Game ms = the raw stamp less the time frozen since the boot began."""
    skip = set(skip) | set(SKIP_ALWAYS)
    raw, pauses = [], []
    with open(path, "rb") as f:
        for line in f:
            text = line.decode("utf-8", "replace")
            for mm in SW.finditer(text):
                t = int(mm.group(1))
                for tok in mm.group(2).split():
                    if tok[-1] not in skip:
                        raw.append((t, "sw", int(tok[1:-1]), tok[0] == "+"))
            for mm in SPIN.finditer(text):
                raw.append((int(mm.group(1)), "spin", int(mm.group(2)), mm.group(3) == "START"))
            for mm in PAUSE.finditer(text):
                pauses.append((int(mm.group(1)), int(mm.group(2))))
    base = pauses[0][1] if pauses else 0
    pauses.sort()
    out = []
    for t, kind, sw, on in raw:
        frozen = 0
        for pt, total in pauses:           # the total as it stood when this change was logged
            if pt > t:
                break
            frozen = total - base
        out.append((t - frozen, kind, sw, on))
    out.sort(key=lambda e: e[0])           # stable: one line's changes keep their order
    return out


def switch_names(path, by_place=False):
    """{id: name} of a rig's switch_list.txt ("id num node bit name" lines); {} without one. *by_place*: {(node, bit):
    name}, for a record whose own numbers are not that list's (Spike 3's)."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.split(None, 4)
                if len(p) == 5 and p[0].isdigit():
                    out[(int(p[2]), int(p[3])) if by_place else int(p[0])] = p[4].strip()
    except (OSError, TypeError, ValueError):
        pass
    return out


def before_over(path):
    """When the game before this one ended, ms, where that was in its lead (machine_replay's own line), or None."""
    with open(path, "rb") as f:
        for line in f:
            mm = BEFORE.match(line.decode("utf-8", "replace"))
            if mm:
                return int(mm.group(1))
    return None


def players_of(path):
    """How many played a machine's game: its last ball's player, and the last player with a score."""
    n = 1
    with open(path, "rb") as f:
        for line in f:
            mm = PLAYER.search(line.decode("utf-8", "replace"))
            if mm:
                scored = [i for i, s in enumerate(mm.group(2).split(), 1) if int(s)]
                n = max([n, int(mm.group(1) or 1)] + scored)
    return min(n, 4)


def missing_coins(fed, names, players, start):
    """The coins to drop before *fed* ([(ms, id, closed)], in order) so the game has the credits it was started with:
    one by *start* (ms) and one for each of *players* in all, less the coins in the record. No more than that: with credit to spare, a
    press of Start the machine took no notice of would add a player. On free play they change nothing. In *fed*'s form."""
    used = [sw for _t, sw, on in fed if on and COIN.search(names.get(sw, ""))]
    early = sum(1 for t, sw, on in fed if on and t <= start and COIN.search(names.get(sw, "")))
    coins = sorted((sw for sw, name in names.items() if COIN.search(name)),
                   key=lambda sw: (not re.search(r"(?i)\bleft\b", names[sw]), sw))
    if not fed or not coins:
        return []
    sw = used[0] if used else coins[0]
    n = max(0, COINS_PER_CREDIT - early, players * COINS_PER_CREDIT - len(used))
    t0 = fed[0][0] - 2 * COIN_EVERY_MS - n * COIN_EVERY_MS
    return [(t0 + k * COIN_EVERY_MS + d, sw, on) for k in range(n) for d, on in ((0, True), (COIN_DOWN_MS, False))]


def early_lead(lead, names, over=None):
    """Which of *lead* (the changes too old to be fed as they are: [(ms, id, closed)], in order) go in all the same:
    the coins, Start and the buttons a start menu is worked with, from the first coin or Start on and at their own
    times. After a service button only: what came before it was an operator's. Until *over* (the game before ended) the coins
    only: its other presses were that game's. Their places in *lead*."""
    def name_of(i):
        ms, sw, _on = lead[i]
        name = names.get(sw, "")
        return name if over is None or ms > over or re.search(r"(?i)coin|service", name) else ""
    first = None
    for i, (_ms, _sw, on) in enumerate(lead):
        name = name_of(i)
        if SERVICE.search(name):
            first = None
        elif on and first is None and OPENS.search(name):
            first = i
    if first is None:
        return []
    return [i for i in range(first, len(lead)) if any(r.search(name_of(i)) for r in (OPENS, MENU))]


def read_swstate(path):
    """``(ms, {closed ids})`` of a machine record's first [swstate] line, or None."""
    with open(path, "rb") as f:
        for line in f:
            mm = SWSTATE.search(line.decode("utf-8", "replace"))
            if mm:
                return int(mm.group(1)), {int(x) for x in mm.group(2).split(",") if x}
    return None


def state_before(swstate, evs, first_ms):
    """Every switch closed just before *first_ms*: the [swstate] (taken at its ms) with the changes between the two
    taken back - or played on, when the state was taken before them."""
    at, closed = swstate
    closed = set(closed)
    for t, kind, sw, on in reversed([e for e in evs if e[1] == "sw" and first_ms <= e[0] < at]):
        if on:
            closed.discard(sw)
        else:
            closed.add(sw)
    for t, kind, sw, on in [e for e in evs if e[1] == "sw" and at <= e[0] < first_ms]:
        if on:
            closed.add(sw)
        else:
            closed.discard(sw)
    return closed


def rig_game_ms(m, frozen0):
    now = padsw.guest_ms(m)
    if now is None:
        return None
    return now - (struct.unpack_from("<I", m, padsw.OFF_PAUSED_MS)[0] - frozen0)


class RigClock:
    """The rig's game ms, advanced at each look by the real time since the last less the time frozen, times the
    speed in effect (padsw.speed). At 1x it is rig_game_ms itself."""

    def __init__(self, m, frozen0, clock=time.monotonic):
        self.m, self.clock = m, clock
        self.game = rig_game_ms(m, frozen0)
        self.real = clock()
        self.frozen = struct.unpack_from("<I", m, padsw.OFF_PAUSED_MS)[0]

    def now(self):
        r = self.clock()
        f = struct.unpack_from("<I", self.m, padsw.OFF_PAUSED_MS)[0]
        step = (r - self.real) * 1000.0 - ((f - self.frozen) & 0xFFFFFFFF)
        if step > 0:
            self.game += step * padsw.speed(self.m)
        self.real, self.frozen = r, f
        return self.game


class Control:
    """The control file's new lines (speed, pause, resume, jump, stop) and the state file the app reads."""

    def __init__(self, ctl, state):
        self.ctl, self.state, self.seen, self.wrote = ctl, state, 0, 0.0
        try:
            self.seen = os.path.getsize(ctl)   # what was there before this run is no one's
        except OSError:
            pass

    def commands(self):
        try:
            size = os.path.getsize(self.ctl)
        except OSError:
            return []
        if size < self.seen:
            self.seen = 0                      # the file was emptied: read it from the top
        if size == self.seen:
            return []
        with open(self.ctl, "rb") as f:
            f.seek(self.seen)
            data = f.read()
        self.seen += len(data)
        out = []
        for line in data.decode("utf-8", "replace").splitlines():
            a = line.split()
            if not a:
                continue
            try:
                if a[0] == "speed" and len(a) == 2:
                    out.append(("speed", min(SPEEDS[1], max(SPEEDS[0], float(a[1])))))
                elif a[0] in ("pause", "resume", "stop", "steady") and len(a) == 1:
                    out.append((a[0], None))
                elif a[0] == "jump" and len(a) == 2:
                    out.append(("jump", int(float(a[1]))))
            except ValueError:
                pass
        return out

    def write(self, info, force=False):
        if not self.state or (not force and time.monotonic() - self.wrote < 0.25):
            return
        self.wrote = time.monotonic()
        tmp = self.state + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(info, f)
            os.replace(tmp, self.state)
        except OSError:
            pass


class LogMirror:
    """Copies the whole lines a log has gained to *dest*, at most every *every* s (PAD-1807)."""

    def __init__(self, src, dest, every=0.5):
        self.src, self.dest, self.every, self.pos, self.ino, self.at = src, dest, every, 0, None, 0.0
        open(dest, "wb").close()

    def step(self, force=False):
        if not force and time.monotonic() - self.at < self.every:
            return
        self.at = time.monotonic()
        try:
            st = os.stat(self.src)
            if self.ino is not None and (st.st_ino != self.ino or st.st_size < self.pos):
                self.pos = 0                       # a new log: copy it from its start
                open(self.dest, "wb").close()
            self.ino = st.st_ino
            if st.st_size <= self.pos:
                return
            with open(self.src, "rb") as f:
                f.seek(self.pos)
                data = f.read(st.st_size - self.pos)
            data = data[:data.rfind(b"\n") + 1]     # whole lines only; the rest comes next time
            if data:
                with open(self.dest, "ab") as f:
                    f.write(data)
                self.pos += len(data)
        except OSError:
            pass


def main(argv):
    def opt(name, conv=int, default=None):
        return conv(argv[argv.index(name) + 1]) if name in argv else default
    lo = opt("--from", default=0)
    hi = opt("--to", default=1 << 40)
    skip = opt("--skip-src", str, "")
    align = opt("--align")
    machine = "--machine" in argv
    names = switch_names(opt("--names", str, ""))           # the rig's switch_list.txt
    starts = None                                           # a machine's record: when its game starts
    speed0 = opt("--speed", float)
    film = sorted((int(a), int(b)) for a, b in (x.split(":") for x in opt("--film", str, "").split(",") if x))
    path = source_file(argv[0])
    evs = [e for e in read_events(path, skip) if lo <= e[0] <= hi]
    if not evs:
        print("replay: no switch changes in %s" % path)
        return 1
    print("replay: %d switch changes, %d to %d ms of game time" % (len(evs), evs[0][0], evs[-1][0]), flush=True)
    start_state = None
    if machine:
        sws = read_swstate(path)
        if sws:
            starts = sws[0]
            kept = [e for e in evs if e[0] >= sws[0] - MACHINE_KEEP_LEAD_MS]
            old = [e for e in evs if e[0] < sws[0] - MACHINE_KEEP_LEAD_MS and e[1] == "sw"]
            early = [old[i] for i in early_lead([(t, sw, on) for t, _k, sw, on in old], names,
                                               before_over(path))]
            if kept and early:
                print("replay: %d coin and button changes before it go in too, from %d ms before the start" %
                      (len(early), sws[0] - early[0][0]), flush=True)
                kept = early + kept
            if kept and len(kept) < len(evs):
                print("replay: %d lead-in changes more than %d ms before the game's start not fed" %
                      (len(evs) - len(kept), MACHINE_KEEP_LEAD_MS), flush=True)
                evs = kept
            start_state = state_before(sws, evs, evs[0][0])
            coins = missing_coins([(t, sw, on) for t, kind, sw, on in evs if kind == "sw"], names, players_of(path),
                                  sws[0])
            if coins:
                print("replay: %d coins first, for credit the machine had left" % (len(coins) // 2), flush=True)
                evs = [(t, "sw", sw, on) for t, sw, on in coins] + evs
        if align is None:
            align = evs[0][0] - MACHINE_LEAD_MS
    if "--dry" in argv:
        if start_state is not None:
            print("closed at the start: %s" % ",".join(str(s) for s in sorted(start_state)))
        for t, kind, sw, on in evs:
            print("%d %s %s%d" % (t, kind, "+" if on else "-", sw))
        return 0
    padsw.set_source("r")
    m = padsw.open_block()
    if m is None:
        print("replay: no switch block at %s" % padsw.PATH)
        return 1
    here = os.path.dirname(os.path.abspath(padsw.PATH))
    ctl = Control(opt("--ctl", str, os.path.join(here, "swreplay.ctl")),
                  opt("--state", str, os.path.join(here, "swreplay.state")))
    mirror = None
    if ctl.state and os.path.dirname(os.path.abspath(ctl.state)) != here:
        try:
            mirror = LogMirror(os.path.join(here, "mode.log"),
                               os.path.join(os.path.dirname(os.path.abspath(ctl.state)), "mode.live.log"))
        except OSError:
            pass
    while padsw.guest_ms(m) is None:
        time.sleep(0.05)
    frozen0 = struct.unpack_from("<I", m, padsw.OFF_PAUSED_MS)[0]
    boot = struct.unpack_from("<I", m, padsw.OFF_GUEST_T0)[0]   # this boot's clock origin
    if start_state is not None:
        # the machine's switches as they stood: every one the trace knows of, closed or open, held so
        ids = sorted({e[2] for e in evs if e[1] == "sw"} | start_state)
        padsw.take(m, ids)
        for sw in ids:
            m[padsw.OFF_SCR_HELD + sw] = 1 if sw in start_state else 0
        padsw.bump(m)                    # one publish for them all
        print("replay: the machine's switches at the start: %s closed" %
              (",".join(str(s) for s in sorted(start_state)) or "none"), flush=True)
    if speed0:
        padsw.request_speed(m, min(SPEEDS[1], max(SPEEDS[0], speed0)))
    clock = RigClock(m, frozen0)
    shift = clock.now() - align if align is not None else 0
    if align is not None:
        print("replay: the session's %d ms is the rig's %d ms" % (align, align + shift), flush=True)
    late, missed, fed, jump, back = 0, 0, 0, None, None
    evs = evs + [(ft, "film", -1, n) for ft, n in film]
    evs.sort(key=lambda e: e[0])
    first, last = evs[0][0], evs[-1][0]

    def info(done=False):
        return dict(at=int(clock.now() - shift), first=first, last=last, start=starts, speed=padsw.speed(m),
                    paused=bool(struct.unpack_from("<I", m, padsw.OFF_PAUSED)[0]), fed=fed, missed=missed,
                    total=len(evs), jump=jump, done=done, shift=int(shift), mono=time.monotonic())

    def tell(*a, **kw):
        if mirror:
            mirror.step(bool(a and a[-1] is True))
        ctl.write(*a, **kw)

    for t0, kind, sw, on in evs:
        t = t0 + shift
        while True:
            for what, arg in ctl.commands():
                paused = bool(struct.unpack_from("<I", m, padsw.OFF_PAUSED)[0])
                if what == "speed":
                    if jump is not None:
                        back = arg             # taken up when the jump lands
                    else:
                        padsw.request_speed(m, arg)
                    print("replay: speed %gx" % arg, flush=True)
                elif what in ("pause", "resume") and paused != (what == "pause"):
                    padsw.request_pause(m)
                    print("replay: %s at %d ms" % ("paused" if what == "pause" else "resumed",
                                                   clock.now() - shift), flush=True)
                elif what == "stop":
                    if paused:
                        padsw.request_pause(m)
                    if jump is not None:
                        padsw.request_speed(m, back or 1.0)
                    print("replay: stopped at %d ms, %d of %d changes in" % (clock.now() - shift, fed, len(evs)),
                          flush=True)
                    tell(dict(info(True), stopped=True), True)
                    return 0
                elif what == "jump":
                    if arg <= clock.now() - shift:
                        print("replay: %d ms is behind; a replay only jumps on" % arg, flush=True)
                    else:
                        if jump is None:
                            back = padsw.speed(m)
                        jump = arg
                        padsw.request_speed(m, JUMP_SPEED)
                        if paused:
                            padsw.request_pause(m)
                        print("replay: on to %d ms at %gx" % (arg, JUMP_SPEED), flush=True)
            now = clock.now()
            if jump is not None and now - shift >= jump:
                padsw.request_speed(m, back or 1.0)
                print("replay: at %d ms; back to %gx" % (jump, back or 1.0), flush=True)
                jump = None
            if padsw.guest_ms(m) is None or struct.unpack_from("<I", m, padsw.OFF_GUEST_T0)[0] != boot:
                # the game went (Stop, a crash) or booted again: the rest of the record is no one's
                print("replay: the game is gone or booted again at %d ms; stopping" % t0, flush=True)
                tell(info(True), True)
                return 1
            tell(info())
            if now >= t:
                break
            time.sleep(min(0.1, max(0.001, (t - now) / 1000.0 / max(0.25, padsw.speed(m)))))
        lag = now - t
        late = max(late, lag)
        if kind == "film":               # frames in the background; the replay goes on
            out = os.environ.get("OUT", ".")
            subprocess.Popen(["bash", "-c", 'for i in $(seq -w 1 %d); do bash "%s/glshot.sh" "%s/film_%d_$i.png" '
                              '> /dev/null 2>&1; done' % (on, padsw.padpath.RIG, out, t0)])
            print("replay: %d ms - filming %d frames" % (t0, on), flush=True)
            continue
        if kind == "spin":
            padsw.set_spin(m, sw, on)
            print("replay: %d ms rip %s %d (%+d ms)" % (t0, "on" if on else "off", sw, lag), flush=True)
            continue
        padsw.take(m, [sw])              # the write below is an edge whatever the merge shows now
        ok = padsw.set_confirmed(m, sw, on, CONFIRM_S)
        fed += 1
        if ok is False:
            missed += 1
        print("replay: %d ms %s%d (%+d ms)%s" % (t0, "+" if on else "-", sw, lag,
                                             "" if ok is not False else " NOT TAKEN"), flush=True)
    if jump is not None:
        padsw.request_speed(m, back or 1.0)
    tell(info(True), True)
    print("replay: done, %d changes, latest %d ms after its time, %d not taken" % (len(evs), late, missed),
          flush=True)
    return 0 if not missed else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
