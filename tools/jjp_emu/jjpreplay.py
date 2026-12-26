#!/usr/bin/env python3
"""PAD-1805: play a game recorded on a Jersey Jack machine again on the JJP rig.

    jjpreplay.py <switches.log> [--log jjpmodes.log] [--state state.json] [--ctl ctl]

*switches.log* is one game of a machine's input trace (jjp_trace.c, written out by
machine_replay.build_jjp_recording): the edges of its lead, the [trace] start line, the
[swmap] line (where each switch sits in the board's input frame), the [swstate] line (the
switches closed as it started), then its edges, ball ends and game over.

What it does, on a rig whose game is up (watch.sh; jjpreplayrun.sh runs both):

1. waits for the game's attract mode: the runtime's "input trace: attract is state" line
   in jjpmodes.log (the recorder in the rig's own runtime learnt it, as on the machine);
2. lays every switch of the map down as it was MACHINE_KEEP_LEAD_MS before the first edge
   it feeds (the start state with the later lead edges undone), and holds it 2 s;
3. drops coins when asked (--coins N: the machine's credits are not in the trace, and a
   coin dropped long before the start is not in the lead either);
4. feeds every edge at the time the machine saw it, the first one MACHINE_LEAD_MS in.

A press is never lost (PAD-1828). A stall of the feeder or the game (this PC is busy, and the
state and ctl files live on the Windows drive) could land a press and its release back to
back, so the game never read the switch closed: one Wonka standup, 10 points, then its GUM
award of 3,000 a ball later. So a switch's next edge waits until the game has read the frame
since its last one (READS_PER_EDGE reads, counted by the rig's driver) and the switch has
held its state as long as on the machine, at most HOLD_MAX_S. On time, that changes nothing.
The state and ctl files are written and read by a side thread, never between two edges.

SPEED, PAUSE AND JUMP (PAD-2376). ../replay/padspeed.c, preloaded into the game by run_game.sh's
JJP_SPEED=1, runs the game's clock K times the wall's; the feed, its holds and its waits go by that
clock (replayclock.Pace), so the game sees the machine's game at any speed. --ctl takes lines: speed K,
pause, resume, jump MS (the record's ms; on at 4x, never back), stop.  --state gets a JSON line of
where it is, twice a second.

Switch states are ELECTRICAL (the Switch object's live byte, the same sense as
SwitchShm.set_switch with no inverted set): what the machine's board read, fed back the
same way, inverted optos included.
"""
import argparse
import jjpslot  # noqa: E402  this rig slot's own files (PAD-2071)
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for _d in ("spike2_emu", "replay"):
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), _d))
sys.path.insert(0, HERE)

START = re.compile(r"^\[trace\] (\d+) ms game (\d+) start at (-?\d+) - (\S+) (\S+), switches \d+\.\.(\d+)")
EDGE = re.compile(r"^\[sw\] (\d+) ms ([+-])(\d+)\s*$")
SWSTATE = re.compile(r"^\[swstate\] (\d+) ms closed ?(.*)$")
SWMAP = re.compile(r"^\[swmap\] \d+ ms (.*)$")
OVER = re.compile(r"^\[trace\] (\d+) ms game \d+ over")
#: of the lead before the start, how much is fed (the rest is in the start state)
MACHINE_KEEP_LEAD_MS = 2000
#: the first fed edge comes this long after the feed starts
MACHINE_LEAD_MS = 1000
#: reads of the input frame the game must make between two edges of one switch: the rig's
#: driver counts the reads of every board (5 on Wonka), so two rounds of them at least
READS_PER_EDGE = 12
#: the longest a switch is kept in its state to match the machine's hold
HOLD_MAX_S = 0.25
#: an edge on time is not held back for the timer's own jitter
HOLD_SLACK_S = 0.01
#: past this a frozen read count no longer holds an edge back (a game that reads nothing)
READ_WAIT_MAX_S = 1.0
#: an edge this late is counted as late in the report
LATE_MS = 50
ATTRACT = "input trace: attract is state"
GAME_OVER = re.compile(r"input trace: game \d+ over")


class Trace:
    """One game of a JJP machine's input trace."""

    def __init__(self, text):
        self.start_ms = None
        self.swmap = {}            # idx -> (frame_byte, mask, inverted, name)
        self.closed = set()        # idx closed at the start
        self.edges = []            # (ms, idx, on), in order
        self.over_ms = None
        self.title = self.version = ""
        for raw in text.splitlines():
            line = raw.rstrip()
            m = EDGE.match(line)
            if m:
                self.edges.append((int(m.group(1)), int(m.group(3)), m.group(2) == "+"))
                continue
            m = START.match(line)
            if m:
                self.start_ms, self.title, self.version = int(m.group(1)), m.group(4), m.group(5)
                continue
            m = SWMAP.match(line)
            if m:
                for part in m.group(1).split(","):
                    m2 = re.match(r"^(\d+)=(\d+)\.(\d+)(i?)\.(.*)$", part)
                    if m2:
                        self.swmap[int(m2.group(1))] = (int(m2.group(2)), int(m2.group(3)), bool(m2.group(4)),
                                                        m2.group(5))
                continue
            m = SWSTATE.match(line)
            if m:
                self.closed = {int(x) for x in m.group(2).split(",") if x.strip().isdigit()}
                continue
            m = OVER.match(line)
            if m:
                self.over_ms = int(m.group(1))
        if self.start_ms is None:
            raise ValueError("no game start line in the trace")
        if not self.swmap:
            raise ValueError("no [swmap] line: not a Jersey Jack machine's trace")

    def first_fed_ms(self, keep_lead_ms=MACHINE_KEEP_LEAD_MS):
        """The time of the first edge fed: *keep_lead_ms* of the lead before the start at most."""
        lead = [ms for ms, _i, _o in self.edges if ms <= self.start_ms]
        first = max(lead[0], self.start_ms - keep_lead_ms) if lead else self.start_ms
        return first

    def state_before(self, first_ms):
        """The switches closed just before *first_ms*: the start state with the lead edges from *first_ms* on undone."""
        closed = set(self.closed)
        for ms, idx, on in reversed([e for e in self.edges if first_ms <= e[0] <= self.start_ms]):
            if on:
                closed.discard(idx)
            else:
                closed.add(idx)
        return closed

    def fed(self, first_ms):
        return [e for e in self.edges if e[0] >= first_ms]

    def start_presses(self):
        start = [i for i, v in self.swmap.items() if v[3] == "dswitch_start"]
        return sum(1 for _ms, i, on in self.edges if on and i in start) if start else 0

    def coin_switch(self):
        for name in ("dswitch_coin_1", "dswitch_coin_2"):
            for i, v in self.swmap.items():
                if v[3] == name:
                    return i
        return None


def wait_for(path, pattern, timeout, ctl=None):
    """Seconds waited until a line of *path* matches *pattern*; None at the timeout or a stop."""
    t0 = time.monotonic()
    rx = re.compile(pattern)
    while time.monotonic() - t0 < timeout:
        if ctl and read_ctl(ctl) == "stop":
            return None
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                if any(rx.search(line) for line in f):
                    return time.monotonic() - t0
        except OSError:
            pass
        time.sleep(0.5)
    return None


def read_ctl(path):
    try:
        with open(path, encoding="utf-8") as f:
            return (f.read().split() or [""])[-1]
    except OSError:
        return ""


class State:
    def __init__(self, path):
        self.path, self.last, self.info = path, 0.0, {}

    def put(self, force=False, **kw):
        self.info.update(kw)
        if not self.path or (not force and time.monotonic() - self.last < 0.5):
            return
        self.last = time.monotonic()
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.info, f)
        os.replace(tmp, self.path)


def set_sw(shm, trace, idx, on):
    v = trace.swmap.get(idx)
    if v:
        shm.set_switch(v[0], v[1], on)


class Side(threading.Thread):
    """The state file and the ctl file, off the feed loop: both are on the Windows drive, whose
    reads and writes can stall for half a second on a busy PC (PAD-1828). The ctl file's orders
    (speed K, pause, resume, jump MS, stop) wait in take() for the feed loop (PAD-2376)."""

    def __init__(self, st, ctl):
        super().__init__(daemon=True)
        self.st, self.ctl = st, ctl
        self.stop = threading.Event()
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.info = {}
        self.orders = []
        import swreplay
        self.control = swreplay.Control(ctl, None) if ctl else None

    def put(self, **kw):
        with self.lock:
            self.info.update(kw)

    def take(self):
        with self.lock:
            out, self.orders = self.orders, []
        return out

    def run(self):
        while not self.done.is_set():
            if self.control:
                got = self.control.commands()
                if any(what == "stop" for what, _arg in got) or read_ctl(self.ctl) == "stop":
                    self.stop.set()
                with self.lock:
                    self.orders += got
            with self.lock:
                info = dict(self.info)
            if info:
                self.st.put(**info)
            self.done.wait(0.2)

    def finish(self):
        self.done.set()
        self.join(2.0)


def reads(shm):
    """The game's reads of the input frame so far, or None on a rig that does not count them."""
    try:
        return shm.counters()[0]
    except Exception:
        return None


class Fed:
    """How the feed went: edges fed, the latest one, and the ones held for the game."""

    def __init__(self, total):
        self.total, self.fed, self.latest_ms, self.late, self.held = total, 0, 0, 0, 0

    def text(self):
        out = "fed %d of %d edges, latest %d ms after its time" % (self.fed, self.total, self.latest_ms)
        if self.late:
            out += ", %d more than %d ms late" % (self.late, LATE_MS)
        if self.held:
            out += "; %d held until the game had read the one before" % self.held
        return out


def paced(pace):
    """The feed's clock and sleep on the game's time (replayclock.Pace): seconds of it, and a wait of so many."""
    def sleep(s):
        time.sleep(0.05 if pace.paused else max(0.0005, s / max(0.25, pace.speed())))
    return (lambda: pace.now() / 1000.0), sleep


def obey(pace, side):
    """Do the orders come in since. True when told to stop."""
    for what, arg in side.take():
        if what != "stop":
            pace.order(what, arg)
    pace.step()
    side.put(**pace.info())
    return side.stop.is_set()


def wait_over(path, side, pace, timeout):
    """The game's seconds until its log says the game is over, or None at *timeout* s of them or a stop."""
    t0, looked, rx = pace.now(), 0.0, re.compile(GAME_OVER.pattern)
    while pace.now() - t0 < timeout * 1000.0:
        if obey(pace, side):
            return None
        if time.monotonic() - looked >= 0.5:
            looked = time.monotonic()
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if any(rx.search(line) for line in f):
                        return (pace.now() - t0) / 1000.0
            except OSError:
                pass
        time.sleep(0.1)
    return None


def feed(shm, trace, edges, first, side, clock=None, sleep=None, pace=None):
    """Feed *edges* in the machine's time (the game's own clock with *pace*). A switch's edge waits for the game to have read its
    last one (see the module's doc); the other switches' edges go on in their time meanwhile.
    The Fed report, or None when told to stop."""
    # looked up per call, not bound at import, so a clock put in place of the module's own reaches here
    clock = time.monotonic if clock is None else clock
    sleep = time.sleep if sleep is None else sleep
    if pace:
        clock, sleep = paced(pace)
    t0 = clock() + MACHINE_LEAD_MS / 1000.0
    if pace:
        pace.where = lambda: int(first + (clock() - t0) * 1000)
    out = Fed(len(edges))
    last = {}                       # idx -> (machine ms, fed at, reads then) of its last edge
    pending = list(range(len(edges)))
    held = set()                    # edges that waited, past their time, for the game
    while pending:
        if obey(pace, side) if pace else side.stop.is_set():
            return None
        now = clock()
        side.put(fed=out.fed, at_s=round(max(0.0, now - t0), 1),
                 at=int(first + (now - t0) * 1000), mono=time.monotonic(), first=first)      # for clipcap.py (PAD-2469)
        go = wait = None
        seen = set()
        for n in pending:
            ms, idx, _on = edges[n]
            if idx in seen:         # one switch's edges keep their order
                continue
            seen.add(idx)
            due = t0 + (ms - first) / 1000.0
            if now < due:
                wait = due - now if wait is None else min(wait, due - now)
                break               # the rest are later still
            prev = last.get(idx)
            if prev is not None:
                pms, at, rd = prev
                hold = min((ms - pms) / 1000.0, HOLD_MAX_S)
                ready = now - at >= hold - HOLD_SLACK_S
                if ready and rd is not None and now - at < READ_WAIT_MAX_S:
                    cur = reads(shm)
                    ready = cur is None or (cur - rd) & 0xFFFFFFFF >= READS_PER_EDGE
                if not ready:
                    held.add(n)
                    wait = 0.001 if wait is None else min(wait, 0.001)
                    continue
            go = n
            break
        if go is None:
            sleep(min(0.05, wait if wait is not None else 0.001))
            continue
        ms, idx, on = edges[go]
        due = t0 + (ms - first) / 1000.0
        set_sw(shm, trace, idx, on)
        at = clock()
        late = int((at - due) * 1000)
        out.latest_ms = max(out.latest_ms, late)
        out.late += late > LATE_MS
        out.held += go in held
        last[idx] = (ms, at, reads(shm))
        pending.remove(go)
        out.fed += 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("trace")
    ap.add_argument("--log", default=jjpslot.jail() + "/jjpe/temp/jjpmodes.log", help="the rig's jjpmodes.log")
    ap.add_argument("--state", default="")
    ap.add_argument("--ctl", default="")
    ap.add_argument("--coins", type=int, default=-1,
                    help="coins to drop before the game (default: two a Start press, at most 8)")
    ap.add_argument("--attract-timeout", type=float, default=600)
    ap.add_argument("--settle", type=float, default=30,
                    help="seconds in attract before the feed: Wonka takes no coins in its first ones")
    ap.add_argument("--speed-block", default="", help="the game's padspeed block (run_game.sh's JJP_SPEED=1)")
    ap.add_argument("--speed", type=float, default=1.0, help="the speed the feed starts at")
    ap.add_argument("--dry-run", action="store_true", help="read the trace and say what it would do")
    a = ap.parse_args(argv)
    with open(a.trace, encoding="utf-8") as f:
        trace = Trace(f.read())
    first = trace.first_fed_ms()
    edges = trace.fed(first)
    coins = a.coins if a.coins >= 0 else min(8, 2 * max(1, trace.start_presses()))
    span = ((trace.over_ms or (edges[-1][0] if edges else first)) - first) / 1000.0
    print("jjpreplay: %s %s, %d switches mapped, %d edges over %.1f s, %d coin(s)"
          % (trace.title, trace.version, len(trace.swmap), len(edges), span, coins), flush=True)
    if a.dry_run:
        return 0
    import jjpsw
    import replayclock
    shm = jjpsw.SwitchShm()
    shm.inverted = frozenset()              # the trace is electrical already
    st = State(a.state)
    st.put(True, phase="waiting", fed=0, edges=len(edges), at_s=0.0, of_s=round(span, 1), title=trace.title)
    if wait_for(a.log, re.escape(ATTRACT), a.attract_timeout, a.ctl) is None:
        st.put(True, phase="stopped" if read_ctl(a.ctl) == "stop" else "no attract")
        print("jjpreplay: the game never reached its attract mode", flush=True)
        return 4
    print("jjpreplay: attract; %d s for the game's start-up" % a.settle, flush=True)
    st.put(True, phase="settling")
    time.sleep(a.settle)
    closed = trace.state_before(first)
    for idx in trace.swmap:
        set_sw(shm, trace, idx, idx in closed)
    time.sleep(2.0)
    coin = trace.coin_switch()
    for _ in range(coins if coin is not None else 0):
        set_sw(shm, trace, coin, True)
        time.sleep(0.12)
        set_sw(shm, trace, coin, False)
        time.sleep(0.4)
    if coins:
        time.sleep(1.5)
    st.put(True, phase="feeding")
    side = Side(st, a.ctl)
    side.start()
    block = replayclock.Block(a.speed_block) if a.speed_block else None
    if block and not block.ok():
        block = None
    pace = replayclock.Pace(block, lambda: first, speed=a.speed, clock=time.monotonic,
                         say=lambda t: print("jjpreplay: " + t, flush=True))
    side.put(last=int(first + span * 1000), **pace.info())
    fed = feed(shm, trace, edges, first, side, pace=pace)
    if fed is None:
        pace.end()
        side.finish()
        st.put(True, phase="stopped")
        return 5
    print("jjpreplay: " + fed.text(), flush=True)
    side.put(phase="game over wait", fed=len(edges), at_s=round(span, 1))
    # the recorder writes the over once the game is back in attract: Wonka shows its
    # match and high scores first, 2 min on the rig
    got = wait_over(a.log, side, pace, 240)
    pace.end()
    side.finish()
    st.put(True, phase="done" if got is not None else "done (no game over)", fed=len(edges), at_s=round(span, 1),
           **pace.info())
    print("jjpreplay: fed %d edges; %s" % (len(edges), "game over" if got is not None else "no game over seen"),
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
