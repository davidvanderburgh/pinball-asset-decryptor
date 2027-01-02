#!/usr/bin/env python3
"""The Spike 1 rig's invisible-ball keeper.

The emulator has no physical balls, so somebody has to answer the game's coil
fires with the switch changes a real ball would make.  This daemon does the
whole serve cycle:

  * holds a FULL TROUGH + a CLOSED COIN-DOOR INTERLOCK from boot (so the game
    counts its pinballs and enables the 48V coil circuits),
  * when the game fires the trough-eject / auto-plunger coils (node 1, coil
    idx 1/2 on GOT LE), moves the invisible ball trough -> shooter lane ->
    in play,
  * executes one-shot commands (coin, start button, arbitrary switch pulses,
    "drain" = put the ball back in the trough to end the current ball).

It watches the game's coil traffic by tailing the raw wire capture
(ttyS4.cap) with nodebus.WireParser — no debug log needed — and injects
switches through its OWN SwitchInput bitmap (s1auto.input), which the
responder merges with the viewer's s1sw.input (env S1_SW_AUTO), so clicking
cells in the switch window keeps working alongside the automation.

Usage (inside WSL, root — it writes the game chroot's CPU-SPI file):
  python3 s1ball.py daemon [--work /home/david/s1emu]
  python3 s1ball.py coin [N]           # pulse LEFT COIN N times (default 2)
  python3 s1ball.py start              # pulse the START button
  python3 s1ball.py plunge             # launch (serving a ball first if needed)
  python3 s1ball.py drain              # invisible ball rolls into the trough
  python3 s1ball.py ballin | ballout   # add / remove a trough ball
  python3 s1ball.py trough N|toggle    # set the trough count outright
  python3 s1ball.py svc select|plus|minus|back [SECS]   # service buttons
  python3 s1ball.py door [open|closed|toggle]           # coin door
  python3 s1ball.py press NODE:IDX [SECS]
  python3 s1ball.py tap NODE:IDX SECS         (as press, but never held longer than SECS)

The daemon publishes its state (trough count, ball position, door) as JSON in
s1ball.state for the switch window's ball/door widgets.

One-shots append to s1ball.cmd; the daemon consumes it.  Switch slots resolve
from the title's switch map (s1switches.json names + its "_trough_coils" meta
key); the built-in GOT LE constants are the fallback.  The map may show up
AFTER this daemon does — on an uncurated title the rig walks it out of the
running game — so the keeper watches for it and adopts it (:meth:`adopt_map`).
"""
import json
import os
import re
import struct
import sys
import time

from nodebus import WireParser
from s1early import EarlyParser

# ---- fallback map: GOT LE v1.37 empirical (handoff doc) --------------------
# The keeper prefers the run dir's s1switches.json (the per-title map start.sh
# installs, curated or walked live out of the game): trough/shooter/START/coin
# slots resolve from the switch NAMES, and the trough-fire coils from its
# "_trough_coils" meta key.  These constants only apply when that map is
# missing or unparseable.
TROUGH_SLOTS = [(8, 14), (8, 13), (8, 12), (8, 11), (8, 10), (8, 9)]  # #1..#6
SHOOTER = (9, 1)
START = (1, 11)
#: how long a coin or Start press is held (S1_PULSE_S): the older framework's titles (Whoa Nellie, can crusher,
#: Primus) run several times slower in the emulator and miss a 0.35 s press (PAD-1677)
PULSE_S = float(os.environ.get("S1_PULSE_S", "0.35"))
LEFT_COIN = (1, 16)
# Coils whose fire means "the game wants a ball moved out of the trough".
# For GOT LE, (9,2) is the trough eject proper (it RETRIES until the
# shooter-lane switch closes). (1,2), once listed here too, is the coin meter.
TROUGH_COILS = {(9, 2)}
#: s in the shooter lane before "plunging" (the player the rig stands in for). S1_LAUNCH_AFTER=0: never by itself -
#: the ball waits there for `s1ball.py plunge` or the game's own plunger coil (PAD-1677: a video mode holds it there)
LAUNCH_AFTER = float(os.environ.get("S1_LAUNCH_AFTER", "2.5"))
ASK_FIRES = 4                    # fires of one coil that make it the trough's
ASK_SPACING = 0.4                # s between fires that count as separate ones
ARM_WINDOW = 30.0                # s a start/drain arms the serve reaction

# CPU-SPI file bits (empirical, system-level — the same on GOT LE and
# Ghostbusters LE): 3 active-low bytes; the named bits below are the coin-door
# cluster.  Everything else in the file is DIP switches (left alone at 1).
SPI_BITS = {"select": 8, "plus": 9, "minus": 10, "back": 11, "interlock": 16}


#: A ball lock's optos used to be HELD closed here, because that was what made
#: Transformers The Pin serve.  That was an artifact of the switch polarity
#: being applied in the wrong index space (PAD-101): with the wire idle built
#: per physical position, LOCKUP 1-3 idle OPEN, which already means "no ball
#: locked".  Holding them now claims three locked balls and the game will not
#: serve.  Kept as an empty list so the shape of load_title_map is unchanged.
lock_optos = []
#: the switch a plunged ball trips on its way OUT of the shooter lane, where a
#: title has one ("SHOOTER LANE EXIT" on Transformers The Pin); without that
#: pulse the game kept prompting PLUNGE BALL after the launch.
lane_exit = [None]


def load_title_map(work):
    """Resolve the keeper's slots from the title's curated switch map.

    Returns (trough_slots #1..#N, shooter, start, coin, trough_coils,
    curated, mapped).  *curated* is True only when the map carries the
    "_trough_coils" meta key — the marker of a sweep-verified per-title map.
    *mapped* is True when the trough slots came from THIS title's map (named
    TROUGH switches) — holding those closed is safe even before the eject
    coils are known, so the keeper still pre-loads a full trough (the game
    would otherwise sit in "LOCATING PINBALLS"); only the coil-serve
    reactions stay off until curated.  On an UNKNOWN title the keeper keeps
    its hands off the playfield (holding another title's trough slots
    presses random switches); the GOT LE constants remain the fallback for
    the slot values themselves."""
    trough, shooter, start, coin = list(TROUGH_SLOTS), SHOOTER, START, LEFT_COIN
    coils = set(TROUGH_COILS)
    curated = False
    try:
        with open(os.path.join(work, "s1switches.json")) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return trough, shooter, start, coin, coils, curated, False
    by_digit = {}
    lock_optos.clear()
    lane_exit[0] = None
    for key, name in raw.items():
        if key == "_trough_coils":
            try:
                coils = {(int(n), int(i)) for n, i in name}
                curated = True
            except (TypeError, ValueError):
                pass
            continue
        try:
            node_s, idx_s = key.split(",")
            slot = (int(node_s), int(idx_s))
        except (ValueError, AttributeError):
            continue
        uname = str(name).upper()
        # "TROUGH JAM" (2015) and "TROUGH STUCK 2" (the 2012 home models) are
        # sensors, not ball positions - holding one closed jams the trough.
        if (uname.startswith("TROUGH") and "JAM" not in uname
                and "STUCK" not in uname):
            m = re.search(r"(\d+)", uname)
            if m:
                by_digit[int(m.group(1))] = slot
        elif "SHOOTER" in uname and "EXIT" in uname:
            lane_exit[0] = slot
        elif "SHOOTER" in uname:
            shooter = slot
        elif uname in ("START BUTTON", "START"):     # the early era says START
            start = slot
        elif "LEFT COIN" in uname:
            coin = slot
    if by_digit:
        trough = [by_digit[d] for d in sorted(by_digit)]     # #1 first
    return trough, shooter, start, coin, coils, curated, bool(by_digit)

# ---- SwitchInput bitmap (mirror of nodebus.read_injected_switches) ---------
_SW_MAGIC = 0x53315357
_SW_NBYTES = 128


def pack_input(slots, seq):
    bits = bytearray(_SW_NBYTES)
    for node, idx in slots:
        slot = node * 64 + idx
        bits[slot >> 3] |= 1 << (slot & 7)
    return struct.pack("<3I", _SW_MAGIC, 1, seq & 0xFFFFFFFF) + bytes(bits)


class Keeper:
    def __init__(self, work):
        self.work = work
        self.auto_path = os.path.join(work, "s1auto.input")
        self.cmd_path = os.path.join(work, "s1ball.cmd")
        self.cap_path = os.path.join(work, "ttyS4.cap")
        self.map_path = os.path.join(work, "s1switches.json")
        self.map_stamp = self._map_stamp()
        (self.trough_slots, self.shooter, self.start, self.coin,
         self.trough_coils, self.curated, self.mapped) = load_title_map(work)
        # A title-mapped trough is held full even before its eject coils are
        # sweep-verified; the coil reactions alone wait for the meta key
        # (GOT-fallback coil numbers mean OTHER coils on another title).
        self.nballs = (len(self.trough_slots)
                       if (self.curated or self.mapped) else 0)
        if not self.curated:
            self.trough_coils = set()
        self.lane_exit = lane_exit[0] if self.mapped else None
        self.seq = 0
        self.balls = self.nballs     # balls sitting in the trough
        self.in_shooter = False
        self.launch_at = None
        self.pulses = {}             # (node,idx) -> release monotonic time
        self.coin_queue = 0          # pending coin pulses (spaced serially)
        try:                          # only consume commands queued AFTER boot
            self.cmd_pos = os.path.getsize(self.cmd_path)
        except OSError:
            self.cmd_pos = 0
        self.spi_at = 0.0
        self.spi_last = None
        self.spi_pulses = {}         # svc name -> release monotonic time
        self.door_closed = True      # interlock made = 48V/coils enabled
        self.state_path = os.path.join(work, "s1ball.state")
        self.published = None
        self.armed_until = 0.0       # serve reactions enabled until this time
        self.log_pos = 0             # how far into the game's log the boot menu has been followed
        self.no_serve_until = 0.0    # grace after a launch (no double-serve)
        self.viewer_start = False    # START bit seen in the viewer's file
        self.map_serves = 0          # balls the map's own trough coil has served, see _asks_for_a_ball
        self.asking = {}             # (node,idx) -> [fires counted, last one's time], see _asks_for_a_ball
        self.write_state()
        self.publish()

    # -- the title map, which can arrive AFTER the keeper does ---------------
    # On a title with no curated map the rig walks the switch names out of the
    # running game (s1swmap.py), which cannot happen until the game has
    # registered its switches — minutes after this daemon starts.  A keeper
    # that read the map only at startup stayed passive for the whole session,
    # so the trough was never held and the machine sat on "LOCATING PINBALLS"
    # forever on exactly the titles the walk exists for (PAD-101).
    #
    # Adopted ONCE, and only from unmapped: a keeper that already has its slots
    # is holding game state, and swapping the trough under it would drop the
    # ball it is keeping.
    MAP_POLL_S = 2.0

    def _map_stamp(self):
        try:
            st = os.stat(self.map_path)
        except OSError:
            return None
        return (st.st_mtime, st.st_size)

    def adopt_map(self):
        """Take up a switch map that appeared since startup.  True if adopted."""
        if self.curated or self.mapped:
            return False            # already holding this title's slots
        stamp = self._map_stamp()
        if stamp is None or stamp == self.map_stamp:
            return False
        self.map_stamp = stamp
        (trough, shooter, start, coin, coils, curated,
         mapped) = load_title_map(self.work)
        if not (curated or mapped):
            return False
        self.trough_slots, self.shooter = trough, shooter
        self.start, self.coin = start, coin
        self.trough_coils = coils if curated else set()
        self.curated, self.mapped = curated, mapped
        self.lane_exit = lane_exit[0]
        self.nballs = len(self.trough_slots)
        self.balls = self.nballs          # fill the trough it can now name
        self.in_shooter = False
        self.write_state()
        self.publish()
        print("title map adopted: %d trough switches, %s"
              % (self.nballs, "curated eject coils" if curated
                 else "trough coil to be learned"), flush=True)
        return True

    # -- switch output -------------------------------------------------------
    def closed_slots(self):
        slots = list(self.trough_slots[:self.balls])
        if self.in_shooter:
            slots.append(self.shooter)
        slots.extend(self.pulses)
        return slots

    def write_state(self):
        self.seq += 1
        tmp = self.auto_path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(pack_input(self.closed_slots(), self.seq))
        os.replace(tmp, self.auto_path)

    def pulse(self, slot, secs=None):
        secs = max(secs or 0.35, PULSE_S)
        self.pulses[slot] = time.monotonic() + secs
        self.write_state()

    # -- CPU-SPI (coin-door cluster: interlock, service buttons) -------------
    def spi_bytes(self):
        """The 3 active-low CPU-SPI bytes for the current door + service
        state.  Door closed = interlock LOW (enables the game's 48V/coils);
        a held service pulse clears its bit."""
        val = 0xFFFFFF
        if self.door_closed:
            val &= ~(1 << SPI_BITS["interlock"])
        for name in self.spi_pulses:
            val &= ~(1 << SPI_BITS[name])
        return bytes([val & 0xFF, (val >> 8) & 0xFF, (val >> 16) & 0xFF])

    def write_spi(self, force=False):
        """Write the SPI file into the card's rootfs, which is the game's own /
        (emu_root.sh), and again every few seconds.  No helper program: a
        Rewind (rwgroup) would bring back a keeper waiting for a helper that
        is long gone (PAD-2735)."""
        now = time.monotonic()
        data = self.spi_bytes()
        if not force and data == self.spi_last and now - self.spi_at < 5.0:
            return
        self.spi_at = now
        self.spi_last = data
        try:
            with open(os.path.join(self.work, "rootfs", "data", "s1cpusw.input"), "wb") as f:
                f.write(data)
        except OSError:
            pass                     # no card yet; retry next round

    # -- published state (the switch window's trough panel reads this) -------
    def publish(self):
        state = {"balls": self.balls, "nballs": self.nballs,
                 "in_shooter": self.in_shooter,
                 "door_closed": self.door_closed, "curated": self.curated}
        if state == self.published:
            return
        self.published = state
        tmp = self.state_path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(state, f)
            os.replace(tmp, self.state_path)
        except OSError:
            pass

    # -- the wire, per era ---------------------------------------------------
    # The 2015 firmware fires a coil with cmd 0x40 [idx, power]; the early era
    # (S1_ERA=early, the 2012 home models — PAD-101) with cmd 0x40|idx and the
    # parameters behind it, on a checksum-less wire s1early.EarlyParser reads.
    @staticmethod
    def _early():
        return os.environ.get("S1_ERA") == "early"

    def _parser(self):
        return EarlyParser() if self._early() else WireParser()

    def _coil_event(self, ev):
        """(node, coil, power) for a coil-fire event, else (None, None, 0)."""
        if ev[0] != "frame":
            return None, None, 0
        if self._early():
            node, cmd, data = ev[1], ev[2], ev[3]
            if 0x40 <= cmd < 0x80 and data:
                return node, cmd & 0x3F, int(any(data))
            return None, None, 0
        if len(ev[2]) >= 3 and ev[2][0] == 0x40:
            return ev[1] & 0x7F, ev[2][1], ev[2][2]
        return None, None, 0

    # -- what the early game itself believes ---------------------------------
    def on_playfield(self):
        """Balls neither in the trough nor in the shooter lane."""
        return self.nballs - self.balls - (1 if self.in_shooter else 0)

    def balls_written_off(self):
        """How many balls the running game has given up for lost.

        BallSearch_Update, after three fruitless rounds, takes one off
        g_nBallsValid (the balls it believes the machine holds; never below
        1) and serves a replacement; it counts a ball back in only when it
        FINDS more than that.  A multiball eject leaves it alone, which is
        what tells the two apart.  Read out of guest memory, the way s1early
        reads the switch map; 0 when it cannot be read, which leaves the
        balls where they were."""
        try:
            from s1elf import _Elf
            from s1swmap import Guest, game_pid
            if getattr(self, "_valid_addr", None) is None:
                game = os.path.join(self.work, "game")
                try:
                    with open(os.path.join(game, ".game_exe")) as f:
                        exe = f.read().strip() or "game"
                except OSError:
                    exe = "game"
                with open(os.path.join(game, exe), "rb") as f:
                    self._valid_addr = _Elf(f.read()).syms["g_nBallsValid"]
            valid = Guest(game_pid(self.work)).u32(self._valid_addr)
        except Exception as exc:      # noqa: BLE001 - any failure = unknown
            print("ball count unreadable (%s)" % exc, flush=True)
            return 0
        return max(0, self.nballs - valid)

    # -- coil reactions ------------------------------------------------------
    def arm(self, why):
        self.armed_until = time.monotonic() + ARM_WINDOW
        self.asking.clear()
        print("armed (%s)" % why, flush=True)

    def _asks_for_a_ball(self, node, idx):
        """PAD-2684: is this coil, not known as the trough's, the one the game kicks its ball with?

        A game that wants a ball in the lane fires the trough coil again about
        once a second until the lane's switch closes.  So after a start (or a
        drain), with every ball home and the lane empty, the coil that fires
        ASK_FIRES times is the trough's, whatever the map says: Whoa Nellie,
        Can Crusher and Primus carry coil tables that name the wrong one.

        Not once the map's coil has served a ball: it is the right one, and what fires again and again between
        games is the coin meter or a show (KISS put a ball in the lane so, and Start was refused; PAD-2745)."""
        now = time.monotonic()
        if (self.map_serves > 0 or not self.nballs or self._early() or now >= self.armed_until or self.in_shooter
                or self.balls < self.nballs):
            return False
        seen = self.asking.setdefault((node, idx), [0, 0.0])
        if now - seen[1] >= ASK_SPACING:
            seen[0] += 1
            seen[1] = now
        if seen[0] < ASK_FIRES:
            return False
        self.trough_coils = {(node, idx)}
        self.map_serves = -1 << 30                   # this one is a guess: a later one may still replace it
        self.asking.clear()
        print("trough coil learned: %d,%d (fired %d times for a ball)" % (node, idx, ASK_FIRES), flush=True)
        return True

    def on_coil(self, node, idx, power):
        if not power or ((node, idx) not in self.trough_coils and not self._asks_for_a_ball(node, idx)):
            return
        now = time.monotonic()
        # The 2012 home models fire TROUGH EJECT for one reason only: to put a
        # ball in the shooter lane.  Their ball search never pulses it
        # (BallSearch_Update's coil list is slings, both pops and the drop
        # target reset), and after three fruitless rounds it gives the ball
        # up (g_nBallsValid-1, g_bBallSaved) and serves a replacement, which
        # it retries every few seconds until the shooter lane closes.  Gating
        # that on the arm window read the replacement as a search, put the
        # ball in play back in the trough INSTEAD of serving, and ignored
        # every retry after it: the eject fired for ever and the game sat on
        # the score with no ball (PAD-235).  So on this era a fire serves
        # whenever there is a ball to serve.
        if now >= self.armed_until and not self._early():
            # Disarmed trough fire = the game hunting for balls (boot audit,
            # attract ball search).  If our invisible ball is out, the search
            # "finds" it: put it back so the count heals to full.
            if self.balls < self.nballs and not self.in_shooter:
                self.balls += 1
                print("ball search: ball -> trough (%d)" % self.balls,
                      flush=True)
                self.write_state()
            return
        lost = (min(self.on_playfield(), self.balls_written_off())
                if self._early() else 0)
        if lost:
            # The replacement for a ball the search gave up on.  A real ball
            # nobody plays does not stay lost: the search's pops and slings
            # knock it loose and it rolls down to the trough, and the game,
            # finding more balls than it thought it had, counts it back in.
            # Without this every unplayed ball stayed "on the playfield" here,
            # g_nBallsValid ran down to 1 - where the game stops serving
            # replacements and searches for ever - and the trough ran dry.
            self.balls += lost
            print("ball search gave up: the lost ball rolls to the trough "
                  "(%d)" % self.balls, flush=True)
            self.write_state()
        if (not self.in_shooter and self.balls > 0
                and now >= self.no_serve_until):
            self.balls -= 1
            self.map_serves += 1
            self.in_shooter = True
            self.launch_at = now + LAUNCH_AFTER if LAUNCH_AFTER > 0 else None
            self.armed_until = now + ARM_WINDOW   # keep armed for the launch
            print("serve: ball -> shooter lane (%d left in trough)"
                  % self.balls, flush=True)
            self.write_state()

    # -- one-shot commands ---------------------------------------------------
    def run_cmd(self, line):
        parts = line.split()
        if not parts:
            return
        if parts[0] == "coin":
            n = int(parts[1]) if len(parts) > 1 else 2
            # the game counts coin EDGES, so queue separate pulses; the run
            # loop spaces them out
            self.coin_queue += n
        elif parts[0] == "start":
            self.arm("start command")
            self.pulse(self.start, 0.4)
        elif parts[0] == "arm":
            self.arm("arm command")
        elif parts[0] == "drain":
            if self.balls < self.nballs:
                self.balls += 1
                self.in_shooter = False
                self.arm("drain (next ball serve)")
                print("drain: ball -> trough (%d)" % self.balls, flush=True)
                self.write_state()
        elif parts[0] == "trough":
            if len(parts) > 1 and parts[1] == "toggle":
                self.balls = 0 if self.balls else self.nballs
            else:
                self.balls = max(0, min(self.nballs, int(parts[1])))
            self.write_state()
        elif parts[0] == "state" and len(parts) > 1:
            # Adopt a published-state JSON (item 87: a save-state slot carries
            # the keeper's state from the moment of the save, and the restore
            # feeds it back here — otherwise a mid-game load leaves the game
            # believing a ball is in play that a freshly-booted keeper does
            # not model, and drain/plunge silently no-op).
            try:
                st = json.loads(line.split(None, 1)[1])
                self.balls = max(0, min(self.nballs,
                                        int(st.get("balls", self.balls))))
                self.in_shooter = bool(st.get("in_shooter", self.in_shooter))
                self.door_closed = bool(st.get("door_closed",
                                               self.door_closed))
            except (ValueError, TypeError, AttributeError):
                print("state: bad JSON ignored", flush=True)
                return
            print("state adopted: trough=%d shooter=%s door=%s"
                  % (self.balls, self.in_shooter, self.door_closed),
                  flush=True)
            self.write_state()
            self.publish()
            self.write_spi(force=True)
        elif parts[0] == "plunge":
            # mirror of the Spike 2 plunge.py semantics: launch the ball in
            # the shooter lane; if the lane is empty, serve one first.
            if not self.in_shooter and self.balls > 0:
                self.balls -= 1
                self.in_shooter = True
                print("plunge: ball -> shooter lane (%d left)" % self.balls,
                      flush=True)
                self.write_state()
            if self.in_shooter:
                self.launch_at = time.monotonic() + 0.6
                self.arm("plunge")
        elif parts[0] == "ballin":
            if self.balls < self.nballs:
                self.balls += 1
                print("ball in: trough=%d" % self.balls, flush=True)
                self.write_state()
        elif parts[0] == "ballout":
            if self.balls > 0:
                self.balls -= 1
                print("ball out: trough=%d" % self.balls, flush=True)
                self.write_state()
        elif parts[0] == "svc" and len(parts) > 1 and parts[1] in SPI_BITS:
            secs = float(parts[2]) if len(parts) > 2 else 0.35
            self.spi_pulses[parts[1]] = time.monotonic() + secs
            self.write_spi(force=True)
        elif parts[0] == "door":
            arg = parts[1] if len(parts) > 1 else "toggle"
            if arg == "toggle":
                self.door_closed = not self.door_closed
            else:
                self.door_closed = arg in ("closed", "close", "1")
            print("coin door %s" % ("closed" if self.door_closed else "OPEN"),
                  flush=True)
            self.write_spi(force=True)
        elif parts[0] == "press" and len(parts) > 1:
            node, idx = parts[1].split(":")
            secs = float(parts[2]) if len(parts) > 2 else 0.35
            self.pulse((int(node), int(idx)), secs)
        elif parts[0] == "tap" and len(parts) > 2:       # held just that long, however slow the game (PAD-2645)
            node, idx = parts[1].split(":")
            self.pulses[(int(node), int(idx))] = time.monotonic() + float(parts[2])
            self.write_state()

    def poll_viewer_start(self):
        """Arm on a START press made in the switch window (the viewer's own
        s1sw.input file), so a game started by clicking cells still serves."""
        try:
            with open(os.path.join(self.work, "s1sw.input"), "rb") as f:
                buf = f.read()
        except OSError:
            return
        slot = self.start[0] * 64 + self.start[1]
        pressed = (len(buf) >= 12 + _SW_NBYTES
                   and bool(buf[12 + (slot >> 3)] & (1 << (slot & 7))))
        if pressed and not self.viewer_start:
            self.arm("viewer START press")
        self.viewer_start = pressed

    def poll_cmds(self):
        try:
            size = os.path.getsize(self.cmd_path)
        except OSError:
            return
        if size <= self.cmd_pos:
            return
        with open(self.cmd_path) as f:
            f.seek(self.cmd_pos)
            chunk = f.read()
            self.cmd_pos = f.tell()
        for line in chunk.splitlines():
            print("cmd:", line, flush=True)
            self.run_cmd(line)

    def poll_menu(self):
        """PAD-2794: on a multi-boot card, START in the boot menu picks a version, it starts no game. Left armed by it,
        the keeper served a ball to the coil test of the version that then booted, and that one came up a ball short:
        Game of Thrones said LOCATING PINBALLS and refused START. So when the menu hands over, every ball is home."""
        try:
            with open(os.path.join(self.work, "emu.log"), "rb") as f:
                if os.fstat(f.fileno()).st_size < self.log_pos:      # a new run's log
                    self.log_pos = 0
                f.seek(self.log_pos)
                new = f.read(1 << 20)
        except OSError:
            return
        new = new[:new.rfind(b"\n") + 1]                             # whole lines only
        self.log_pos += len(new)
        if b"pad_boot: starting " not in new:
            return
        self.armed_until = 0.0
        self.asking.clear()
        self.balls = self.nballs
        self.in_shooter = False
        self.launch_at = None
        print("the boot menu started a version: every ball in the trough", flush=True)
        self.write_state()

    # -- main loop -----------------------------------------------------------
    def run(self):
        parser = self._parser()
        cap = None
        cap_pos = 0
        serial_release = 0.0
        map_at = 0.0
        print("s1ball keeper up: %s, trough=%d, watching %s"
              % ("curated map" if self.curated
                 else ("title-mapped trough, coil to be learned" if self.mapped
                       else "NO curated map - passive (one-shot commands only)"),
                 self.balls, self.cap_path), flush=True)
        aside = False
        while True:
            now = time.monotonic()
            # PAD-943: a Visual Pinball table attached to this run owns the
            # balls (its own trough, on the switches the game reads), so the
            # keeper stands aside while <work>/s1ball.off is there: its own
            # trough switches let go once, nothing served, nothing pulsed.
            # Back to its trough when the file goes (the table closed).
            if os.path.exists(os.path.join(self.work, "s1ball.off")):
                if not aside:
                    aside = True
                    self.pulses.clear()
                    self.seq += 1
                    tmp = self.auto_path + ".tmp"
                    with open(tmp, "wb") as f:
                        f.write(pack_input(set(), self.seq))
                    os.replace(tmp, self.auto_path)
                    print("standing aside: s1ball.off (a table owns the balls)", flush=True)
                self.poll_cmds()
                self.publish()
                time.sleep(0.25)
                continue
            if aside:
                aside = False
                print("back: s1ball.off gone", flush=True)
                self.write_state()
            # (re)open the capture; start at EOF so old traffic is ignored
            if cap is None:
                try:
                    cap = open(self.cap_path, "rb")
                    cap.seek(0, 2)
                    cap_pos = cap.tell()
                    parser = self._parser()
                except OSError:
                    time.sleep(1.0)
                    continue
            try:
                size = os.path.getsize(self.cap_path)
            except OSError:
                size = cap_pos
            if size < cap_pos:           # rig restarted: fresh capture
                cap.close()
                cap = None
                continue
            data = cap.read(1 << 16)
            if data:
                cap_pos += len(data)
                for ev in parser.feed(data):
                    node, idx, power = self._coil_event(ev)
                    if idx is not None:
                        self.on_coil(node, idx, power)
            # timed work
            changed = False
            for slot, until in list(self.pulses.items()):
                if now >= until:
                    del self.pulses[slot]
                    changed = True
            if (self.coin_queue and now >= serial_release
                    and self.coin not in self.pulses):
                self.coin_queue -= 1
                self.pulses[self.coin] = now + PULSE_S
                serial_release = now + PULSE_S + 0.6
                changed = True
            if self.in_shooter and self.launch_at and now >= self.launch_at:
                self.in_shooter = False
                self.launch_at = None
                self.no_serve_until = now + 5.0
                if self.lane_exit:              # the ball leaves the lane
                    self.pulses[self.lane_exit] = now + 0.3
                print("launch: ball in play", flush=True)
                changed = True
            spi_changed = False
            for name, until in list(self.spi_pulses.items()):
                if now >= until:
                    del self.spi_pulses[name]
                    spi_changed = True
            if changed:
                self.write_state()
            self.write_spi(force=spi_changed)
            if not (self.curated or self.mapped) and now >= map_at:
                map_at = now + self.MAP_POLL_S
                self.adopt_map()
            self.poll_viewer_start()
            self.poll_cmds()
            self.poll_menu()
            self.publish()
            if not data:
                time.sleep(0.03)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    mode = sys.argv[1]
    work = "/home/david/s1emu"
    args = sys.argv[2:]
    if "--work" in args:
        i = args.index("--work")
        work = args[i + 1]
        del args[i:i + 2]
    if mode == "daemon":
        Keeper(work).run()
        return 0
    # one-shot: append to the command file for the daemon
    cmd_path = os.path.join(work, "s1ball.cmd")
    line = " ".join([mode] + args)
    with open(cmd_path, "a") as f:
        f.write(line + "\n")
    print("queued: %s" % line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
