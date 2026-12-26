#!/usr/bin/env python3
"""boardreplay.py - play one game of a machine's input trace on a rig whose board PAD plays (PAD-1806, PAD-2376).

The feeder every maker but Stern and Jersey Jack shares. Each rig has a thin script of its own that says how to talk
to its board (spooky_emu/spkreplay.py is one) and calls run().

    <that script> <recording folder | switches.log> [--slot N] [--ctl FILE] [--state FILE] [--game-trace FILE]
                  [--clock BLOCK] [--speed K] [--settle S] [--switches FILE] [--dry]

The record is one game of the trace PAD's mode runtimes write (pad_input_trace: `[trace]`, `[swstate]`,
`[sw] <ms> ms +<n>h` lines, the board's switch numbers), cut out of the machine's logs by core/machine_replay.py. The
rig's runner boots the game and runs this once it is in attract.

The board takes three requests: `replay 1` (every switch from the record, none made by the board itself - trough,
shooter lane, flipper strokes - and none held as long as a hand press is), `rstate <closed> <known>` (the switches as
the machine had them just before the first change: the [swstate] with the lead's changes taken back) and
`rsw <n> <0|1> ...` (the changes of one moment). Each change goes in at its time: the first one second from now, every
other as long after it as it was on the machine. The lead-in is fed from 2 s before the game's start only, as
swreplay.py does for Stern; the coins dropped before that go in first, so a game not on free play has the credit the
machine had.

Some changes the game made itself: on a ball save it fires the trough, and a trough switch opens a few ms after
its "game event ball_saved" line. Fed on the record's clock alone, such a change can come just before the
replayed game makes the same choice, and the game then plays on differently. So with --game-trace (the replayed
game's own trace, which the runtimes write a game event to at once) a change that came within CAUSE_MS of one of
the machine's game events waits for the replayed game to log that event too, at most WAIT_MS; the record's clock
waits with it, so the changes after it keep their spacing.

Every time here is the game's. With --clock (the control block of a game run on padspeed.so, see clock.sh) the control
file (--ctl) takes `speed K`, `jump MS`, `pause`, `resume` and `stop`; without it the game runs at its own speed, and
speed and jump are answered with a line saying so. --state says where it is, as JSON, a few times a second, as
swreplay.py's does.

With --game-trace and a --state outside the rig folder (the Emulate tab's card), the replayed game's mode lines
are copied as they come to mode.live.log beside the state, in mode.log's form, and the state's `shift` (the
replayed game's start less the machine's, both on their trace's clock) says how they line up: the card shows both
mode logs while the game plays (PAD-1807).
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "spike2_emu"))
import replayclock  # noqa: E402
import swreplay  # noqa: E402  (its reading of a record and its control file; padsw is not used here)

LEAD_MS = swreplay.MACHINE_LEAD_MS
KEEP_LEAD_MS = swreplay.MACHINE_KEEP_LEAD_MS
CAUSE_MS = 250          # a change this soon after a game event of the machine's: the game's own doing
READ_MS = 150           # a change read within this is in time: the ones after it do not move
WAIT_MS = 4000          # the longest a change waits for the replayed game to do the same
COIN_GAP_MS = 200       # the record's earlier coin changes go in this far apart, before the lead-in
COIN_SETTLE_MS = 3000   # and the last of them this long before it: Halloween takes no Start while a coin counts in
ANSWER_MS = 20         # a game event this soon after a change: the game answering that switch
ANSWER_BEFORE_MS = 2    # or this soon before it: the answer's line written ahead of the switch's own
ANSWERS = {"valid_playfield"}   # game events a switch always sets off: never the cause of a change
BALL_START = "ball_start"        # never an answer: the game puts the ball out, however close to it a switch came
GAME_EVENT = re.compile(r"^\[mode\] (\d+) ms game event (\S+)")
MODE = re.compile(r"^\[mode\] (\d+) ms (.*)$")
GAME_START = re.compile(r"^\[trace\] (\d+) ms game \d+ start ")
GAME_OVER = re.compile(r"^\[trace\] (\d+) ms game \d+ over\b")
EJECT_MS = 1500         # a ball reaches the shooter lane within this of leaving the trough
OVER_MS = 5000          # how much longer than the machine's the replayed game may take from the last change to its end


def game_events(path):
    """The machine's game events in a record: [(ms, name, n)], n counting that name's events from 1."""
    out, seen = [], {}
    try:
        with open(path, errors="replace") as f:
            for line in f:
                m = GAME_EVENT.match(line)
                if m:
                    seen[m.group(2)] = seen.get(m.group(2), 0) + 1
                    out.append((int(m.group(1)), m.group(2), seen[m.group(2)]))
    except OSError:
        pass
    return out


def causes(evs, events, cabinet=()):
    """For each change, the machine's game event it followed within CAUSE_MS - (name, n) - or None. A cabinet
    button is the player's alone (Halloween starts its game as Start is let go: that release came just after the
    record's game start, and waiting for the replayed game to start held Start down for good)."""
    import bisect
    times = [e[0] for e in evs]
    # an event a switch set off (valid_playfield as the ball first hits one) is the game's answer, not its doing.
    # The runtime can log the answer a ms or two before the switch's own line (Scooby-Doo: valid_playfield 1 ms
    # before +0); waiting on it held the switch back 4 s a ball, and the game could not answer until it came
    # valid_playfield is always one: Halloween's Unity game logs it up to a frame (16 ms) before the switch's line
    # A ball's start is always the game's own: Ultraman's trough opened in the same frame as Start was let go, and a
    # trough opened before the replayed game's start is a ball missing, which starts no game
    events = [v for v in events if v[1] == BALL_START or v[1] not in ANSWERS
              and bisect.bisect_right(times, v[0] + ANSWER_BEFORE_MS) == bisect.bisect_left(times, v[0] - ANSWER_MS)]
    out, i, last = [], 0, None
    for e in evs:
        while i < len(events) and events[i][0] <= e[0]:
            last = events[i]
            i += 1
        out.append((last[1], last[2]) if last and e[0] - last[0] <= CAUSE_MS and e[2] not in cabinet else None)
    return out


def ejects(evs, trough, shooter):
    """The times of the changes a trough eject makes: for each ball that reaches the shooter lane, the first trough
    switch to open in the EJECT_MS before it (the lane's own change when none did)."""
    out, since = set(), None
    for i, (t, _kind, sw, on) in enumerate(evs):
        if sw == shooter and on:
            opened = [e[0] for e in evs[:i] if e[2] in trough and not e[3] and e[0] >= t - EJECT_MS
                      and (since is None or e[0] > since)]
            out.add(opened[0] if opened else t)
            since = t
    return out


class Ejects:
    """The replayed game's trough ejects, as its board counts them. A Barrels of Fun game takes a ball in the shooter
    lane for a launched one only after its own eject: a trough that opened before it left the launch open for good,
    and no drain ended the ball any more. A board that does not count them answers no ``ejects``: nothing waits."""

    def __init__(self, rig, evs):
        self.rig, self.at, self.used, self.shooter = rig, set(), 0, None
        try:
            ok, n, trough, shooter = self.reply()
            if ok == "ok":
                self.used, self.shooter = int(n), int(shooter)
                self.at = ejects(evs, {int(s) for s in trough.split(",")}, self.shooter)
        except (OSError, ValueError, AttributeError):
            pass

    def reply(self):
        return self.rig.ask("ejects").replace('"', "").split()      # Spooky's board answers in JSON: a quoted line

    def count(self):
        try:
            return int(self.reply()[1])
        except (OSError, ValueError, IndexError):
            return self.used + 1            # the board went: the next order says so

    def due(self, group):
        """Whether *group* is an eject the replayed game has not made yet."""
        return group[0][0] in self.at and self.count() <= self.used

    def fed(self, group):
        if self.at and any(e[2] == self.shooter and e[3] for e in group):
            self.used = self.count()


class Reads:
    """Whether the replayed game has read the last change off its board. A game that falls behind (Rick and Morty as
    a ball starts at 4x) reads several at once: a trough opening and the shooter lane closing in one pass was no ball
    served, and its drain ended nothing. The next change waits for the read and keeps its spacing from it. A board
    that cannot tell answers no ``read``: nothing waits."""

    def __init__(self, rig):
        self.rig, self.since = rig, None
        self.known = self.done() is not None

    def done(self):
        try:
            return bool(json.loads(self.rig.ask("read"))["read"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def fed(self, now):
        if self.known:
            self.since, self.real = now, time.monotonic()

    def late(self, now):
        """None while the game still has to read the change; else how late it did, in the game's ms (0 = in time)."""
        if self.since is None:
            return 0
        waited = now - self.since
        if self.done() is False and not (waited >= WAIT_MS and time.monotonic() - self.real >= WAIT_MS / 1000.0):
            return None
        self.since = None
        return int(waited) if waited > READ_MS else 0


def batches(evs, why):
    """The changes in groups the board takes in one go: those of the same millisecond (a ball
    dropping into the trough closes several at once). Fed one by one, a game that counts its balls
    each frame can see them across two frames and decide otherwise (Scooby-Doo's multiball end).
    Of one millisecond's changes those that wait for the game go last: the game may be waiting for the others."""
    out = []
    for e, w in sorted(zip(evs, why), key=lambda x: (x[0][0], x[1] is not None)):
        if out and out[-1][0][0][0] == e[0] and out[-1][1] == w:
            out[-1][0].append(e)
        else:
            out.append(([e], w))
    return out


def game_over(path, after):
    """When the machine's game was over in a record: its first such line after *after* ms, or None (a game cut short)."""
    try:
        with open(path, errors="replace") as f:
            return next((int(m.group(1)) for m in map(GAME_OVER.match, f) if m and int(m.group(1)) >= after), None)
    except OSError:
        return None


class ModeMirror:
    """The replayed game's mode lines, from its trace to *dest* in mode.log's form (``ms [pad] text``), at most
    every *every* s; *start*: its first game's start on the trace's clock, None before it starts (PAD-1807).
    *late*: how long the replay has waited for the replayed game since its start; a line goes in that much earlier,
    so it sits on the machine's clock as its twin does."""

    def __init__(self, src, dest, every=0.5):
        self.src, self.dest, self.every, self.pos, self.at, self.start = src, dest, every, 0, 0.0, None
        self.late = 0
        open(dest, "wb").close()

    def step(self, force=False):
        if not force and time.monotonic() - self.at < self.every:
            return
        self.at = time.monotonic()
        try:
            size = os.path.getsize(self.src)
            if size < self.pos:                    # the runtime moved the full trace to .1: a new one
                self.pos = 0
            with open(self.src, "rb") as f:
                f.seek(self.pos)
                data = f.read(size - self.pos)
        except OSError:
            return
        data = data[:data.rfind(b"\n") + 1]        # whole lines only; the rest comes next time
        self.pos += len(data)
        out = []
        for line in data.decode("utf-8", "replace").splitlines():
            m = GAME_START.match(line)
            if m and self.start is None:
                self.start = int(m.group(1))
            m = MODE.match(line)
            if m:
                out.append("%8d [pad] %s\n" % (int(m.group(1)) - self.late, m.group(2)))
        if out:
            with open(self.dest, "a", encoding="utf-8", newline="\n") as f:
                f.writelines(out)


class GameTrace:
    """The replayed game's own trace, read as it grows: how many of each game event it has logged."""

    def __init__(self, path):
        self.path, self.at, self.seen, self.part, self.over = path, 0, {}, "", False

    def ended(self):
        """Whether the replayed game is over."""
        self.has("", 1)
        return self.over

    def has(self, name, n):
        try:
            with open(self.path, errors="replace") as f:
                f.seek(self.at)
                data = f.read()
                self.at = f.tell()
        except OSError:
            data = ""
        lines = (self.part + data).split("\n")
        self.part = lines.pop()
        for line in lines:
            m = GAME_EVENT.match(line)
            if m:
                self.seen[m.group(2)] = self.seen.get(m.group(2), 0) + 1
            elif GAME_OVER.match(line):
                self.over = True
        return self.seen.get(name, 0) >= n


def table_switches(table):
    """(coins, cabinet) - switch numbers from a rig's switches.json: the coin switches (by name: coinLeft,
    coin_1 ...) and every cabinet one (its group: Start, the launch button, the coins). None without one."""
    try:
        import json
        with open(table) as f:
            sws = json.load(f).get("switches") or []
        coins = {int(s["n"]) for s in sws if "coin" in str(s.get("name", "")).lower()}
        cabinet = {int(s["n"]) for s in sws if str(s.get("group", "")).lower() == "cabinet"}
        return coins, cabinet
    except (OSError, ValueError, TypeError, KeyError):
        return set(), set()


def plan(path, coins=()):
    """(changes, closed at the first) of a record: [(ms, 'sw', n, on)] from the game's lead-in on.

    Older lead-in is not fed, except the coins: a game not on free play would not start without the credit the
    machine had. They (every coin before the start) go in before the lead-in, in their order, COIN_GAP_MS apart,
    the last COIN_SETTLE_MS before it."""
    evs = [e for e in swreplay.read_events(path) if e[1] == "sw"]
    sws = swreplay.read_swstate(path)
    if not evs:
        return [], set()
    if sws:
        cut = sws[0] - KEEP_LEAD_MS
        # every coin before the start, so a press and its let-go move together
        early = [e for e in evs if e[0] < sws[0] and e[2] in coins]
        kept = [e for e in evs if e[0] >= cut and not (e[0] < sws[0] and e[2] in coins)]
        if kept and len(kept) + len(early) < len(evs):
            print("replay: %d lead-in changes more than %d ms before the game's start not fed" %
                  (len(evs) - len(kept) - len(early), KEEP_LEAD_MS), flush=True)
        if kept:
            if early:
                print("replay: the %d coin switch changes before it go in first" % len(early), flush=True)
                early = [(cut - COIN_SETTLE_MS - COIN_GAP_MS * (len(early) - 1 - i), kind, sw, on)
                         for i, (_t, kind, sw, on) in enumerate(early)]
            evs = early + kept
        return evs, swreplay.state_before(sws, evs, evs[0][0])
    return evs, set()


def run(argv, here, connect):
    """Replay *argv*'s record on the rig in the folder *here*. *connect*() gives its board: an object whose
    ask(line) returns the board's answer."""
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default
    path = swreplay.source_file(argv[0])
    coins, cabinet = table_switches(opt("--switches", os.path.join(here, "switches.json")))
    evs, closed = plan(path, coins)
    if not evs:
        print("replay: no switch changes in %s" % path)
        return 1
    print("replay: %d switch changes, %d to %d ms of game time" % (len(evs), evs[0][0], evs[-1][0]), flush=True)
    # only the switches the record moves are set as the machine had them: the rest stay as the rig has them.
    # A Unity game keeps its own idea of a switch nobody has touched since boot (Halloween's scoop optos read
    # closed in its trace, open on the board), and setting those fires a burst of scoop events: a ball search
    # instead of a game
    known = sorted({e[2] for e in evs})
    if "--dry" in argv:
        print("closed at the start: %s" % ",".join(str(s) for s in sorted(closed)))
        for t, kind, sw, on in evs:
            print("%d %s %s%d" % (t, kind, "+" if on else "-", sw))
        return 0
    ctl = swreplay.Control(opt("--ctl", os.path.join(here, "replay.ctl")),
                           opt("--state", os.path.join(here, "replay.state")))
    try:
        rig = connect()
        print("replay: board %s" % rig.ask("replay 1"), flush=True)
        rig.ask("rstate %s %s" % (",".join(str(s) for s in sorted(closed)) or "-",
                                  ",".join(str(s) for s in known)))
    except OSError as e:
        print("replay: no rig board in %s (%s)" % (here, e), flush=True)
        return 1
    print("replay: the machine's switches at the start: %s closed" %
          (",".join(str(s) for s in sorted(closed)) or "none"), flush=True)
    settle = float(opt("--settle", "0"))
    if settle > 0:
        # the game sees them now and has this long to settle (a ball home in each scoop and subway), as the
        # machine's game had them from its boot
        print("replay: the game settles %.0f s with them first" % settle, flush=True)
        time.sleep(settle)
    first, last = evs[0][0], evs[-1][0]
    mirror, rec_start = None, None
    state_dir = os.path.dirname(os.path.abspath(ctl.state)) if ctl.state else None
    if opt("--game-trace") and state_dir and state_dir != os.path.abspath(here):
        with open(path, errors="replace") as f:
            rec_start = next((int(m.group(1)) for m in map(GAME_START.match, f) if m), None)
        try:
            mirror = ModeMirror(opt("--game-trace"), os.path.join(state_dir, "mode.live.log"))
        except OSError:
            pass
    why = causes(evs, game_events(path), cabinet)
    game = GameTrace(opt("--game-trace")) if opt("--game-trace") and any(why) else None
    if game:
        print("replay: %d changes the machine's game made itself wait for the replayed game to do the same" %
              sum(1 for w in why if w), flush=True)

    kicks, reads = Ejects(rig, evs), Reads(rig)
    block = replayclock.Block(opt("--clock")) if opt("--clock") else None
    if block and not block.answered():
        print("replay: the game is not on the replay's clock; it keeps its own speed", flush=True)
        block = None

    def freeze(on):
        try:
            rig.ask("pause %d" % on)
        except OSError:
            pass
    pace = replayclock.Pace(block, lambda: pace.now() - shift, freeze, float(opt("--speed", "1")))
    shift = pace.now() + LEAD_MS - first
    late, missed, fed = 0, 0, 0

    def info(done=False):
        d = dict(pace.info(), at=int(pace.now() - shift), mono=time.monotonic(), first=first, last=last,
                 fed=fed, missed=missed, total=len(evs), done=done)
        if mirror is not None:
            mirror.step(done)
            if mirror.start is not None and rec_start is not None:
                d["shift"] = mirror.start - rec_start
        return d
    for group, cause in batches(evs, why):
        t0, _kind, sw, on = group[0]
        t = t0 + shift
        waited = since = None
        while True:
            for what, arg in ctl.commands():
                if pace.order(what, arg):
                    print("replay: stopped at %d ms, %d of %d changes in" % (pace.now() - shift, fed, len(evs)),
                          flush=True)
                    ctl.write(dict(info(True), stopped=True), True)
                    return 0
            pace.step()
            ctl.write(info())
            now = pace.now()
            behind = 0 if pace.paused else reads.late(now)
            if behind:
                shift, t = shift + behind, t + behind
                if mirror is not None and mirror.start is not None:
                    mirror.step(True)
                    mirror.late += behind
                print("replay: the game read the last change %d ms late; the rest wait with it" % behind, flush=True)
            if not pace.paused and behind is not None and now >= t:
                held = None
                if game is not None and cause is not None and not game.has(*cause):
                    held = "%s (%d)" % cause
                elif kicks.due(group):
                    held = "ball eject"
                if held is None:
                    break
                what_for = held
                if waited is None:
                    waited, since = now, time.monotonic()
                # both clocks: at 4x the game's 4 s are one real second, and a game loading may stand still longer
                if now - waited >= WAIT_MS and time.monotonic() - since >= WAIT_MS / 1000.0:
                    print("replay: %d ms %s%d: the replayed game did no %s in %d ms; fed anyway" %
                          (t0, "+" if on else "-", sw, held, now - waited), flush=True)
                    if game is not None and not os.path.exists(game.path):
                        game = None
                    break
            pace.wait(t - now if behind is not None else min(20, max(1, t - now)))
        if waited is not None:
            shift += now - waited        # the record's clock waited with it
            if mirror is not None and mirror.start is not None:
                mirror.step(True)        # the lines before it on the old reckoning, the rest that much earlier
                mirror.late += int(now - waited)
            print("replay: %d ms %s%d waited %d ms for the game's %s" %
                  (t0, "+" if on else "-", sw, now - waited, what_for), flush=True)
            t = now
        lag = now - t
        late = max(late, lag)
        try:
            reply = rig.ask("rsw " + " ".join("%d %d" % (e[2], 1 if e[3] else 0) for e in group))
        except OSError:
            print("replay: the rig's board went at %d ms; stopping" % t0, flush=True)
            pace.end()
            ctl.write(info(True), True)
            return 1
        fed += len(group)
        kicks.fed(group)
        reads.fed(pace.now())
        ok = "ok" in reply and "err" not in reply
        if not ok:
            missed += len(group)
        print("replay: %d ms %s (%+d ms)%s" % (t0, " ".join("%s%d" % ("+" if e[3] else "-", e[2]) for e in group),
                                              lag, "" if ok else " NOT TAKEN"), flush=True)
    # the ball is home, and the game still counts its bonus and says it is over: that belongs to the replay too
    over = game_over(path, last)
    if over is not None and opt("--game-trace"):
        game = game or GameTrace(opt("--game-trace"))
        while not game.ended() and pace.now() < over + shift + OVER_MS:
            if any([pace.order(what, arg) for what, arg in ctl.commands()]):
                break
            pace.step()
            ctl.write(info())
            pace.wait(200)
        print("replay: the game is over" if game.over else "replay: the game was not over when the machine's was",
              flush=True)
    pace.end()
    ctl.write(info(True), True)
    print("replay: done, %d changes, latest %d ms after its time, %d not taken" % (len(evs), late, missed),
          flush=True)
    return 0 if not missed else 3
