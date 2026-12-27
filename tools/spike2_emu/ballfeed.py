#!/usr/bin/env python3
"""ballfeed.py - answer the game's trough eject with a ball. REMAINING item 21b.

    ballfeed.py            run until the game goes away  (watch.sh starts this)
    ballfeed.py --status   what it resolved and what the trough says, then exit
    ballfeed.py --dry-run  decide and log, write no switches
    ballfeed.py --once     answer one eject, then exit

THE LOOP THIS CLOSES. The game fires the trough eject coil and waits for a
trough switch to change. Nothing in this rig ever answered, so `plunge.py
start` left the trough reading 6 of 6 and the only thing that ever moved a ball
was a human running `plunge.py plunge` - which means every ball the rig has
"played" was moved by a script pretending, and multiball, which is the game
firing that coil again and again, had nobody to talk to.

WHY IT RUNS INSIDE WSL. Every host-side switch action is a ~80 ms wsl.exe spawn
(measured, item 24), and item 26 worked out what that caps a host-side pulse
loop at: about six actions a second while saturating the click queue. Here the
padled block is a local file and padsw is a local mmap, so a poll is a couple
of microseconds and the answer to an eject is a memory write. It also means the
feeder keeps working with no playfield window open, which matters because the
window is a Windows process and optional.

WHY IT POLLS A COUNTER AND NOT A LEVEL. `coil_publish()` in hwshim.c bumps a
per-(node, index) byte for every fire frame it decodes. A coil is addressed for
tens of milliseconds, so a level would be missed about half the time at any
sane poll rate; a counter cannot be missed, only coalesced.

THE RIG NEVER REMEMBERS A REQUEST, AND THAT IS DELIBERATE. Every eject is
answered or refused on the spot and refusals are logged. The game's own retry
is the queue: a machine that has not seen its trough change re-pulses the coil,
so a request that could not be served now comes back by itself. Holding one
instead would have made a retry burst indistinguishable from a multiball feed,
and would have fed the queued ball at some later moment nobody asked for.

THE ONE GUESSED NUMBER IS THE MINIMUM GAP. A retry burst and a multiball feed
are the same coil at different spacings, and only a measured multiball can say
where the line is. PAD_BALL_MIN_GAP_MS (default 600) refuses a second ball
inside that window and LOGS that it did, so the number is visible and tunable
rather than silently deciding how many balls a multiball gets.
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ballmodel
import coilmap
import gameinfo
import padpath
import padsw
import trough

padsw.set_source('b')   # who the [sw] log says moved a switch; see padsw.h.

#: PAD_LED_FILE is the twin of padsw.py's PAD_SW_FILE - it points this at a
#: block that is not a running game's, which is the only way to test the whole
#: feeder without an emulator. The rig never sets either.
LED_PATH = os.environ.get("PAD_LED_FILE",
                          os.path.join(padpath.dump() or "", "padled"))
#: PAD-775: present while a Visual Pinball table's own trough owns the balls
#: (vpx/padcontroller.py writes it on Run, removes it on Stop).
OFF_PATH = os.path.join(os.path.dirname(LED_PATH), "ballfeed.off")


def _num(name, default):
    try:
        return type(default)(os.environ[name])
    except (KeyError, ValueError):
        return default


HZ = _num("PAD_BALL_HZ", 50.0)
FLIGHT_S = _num("PAD_BALL_LANE_MS", 350) / 1000.0
MIN_GAP_S = _num("PAD_BALL_MIN_GAP_MS", 600) / 1000.0

#: ANSWER THE AUTO PLUNGER? ON - and the launched ball COMES HOME (below),
#: which is the piece whose absence broke this knob in BOTH positions.
#:
#: MEASURED 2026-08-27 on dungeons_and_dragons_le, which auto-plunges where
#: godzilla waits for a hand plunge, in two acts:
#:
#: ON without a way home (the original behaviour): the game ejects, this
#: feeder lands the ball in the lane, the game fires the AUTO PLUNGER,
#: answering it opened the lane - and the ball left for a playfield that does
#: not exist and simply vanished. The game asked again ~7 s later and the loop
#: emptied the whole trough inside a minute; a machine with no balls refuses
#: Start entirely.
#:
#: OFF (the first fix, same day): the ball stays in the lane, and the game
#: fires the plunger again and again at a switch that never moves - until it
#: declares **Device Malfunction: Auto Plunger** (visible under Diagnostics >
#: Technician Alerts), stops firing the plunger at all, falls into a
#: trough+diverter search pulse every ~8 s, and REFUSES START in attract for
#: ever. The one observed "STANDARD GAME MODE" success was this race caught
#: before the malfunction latched; it did not reproduce.
#:
#: So the launch must be answered - the game is watching the lane switch to
#: confirm its coil works - and the ball must then come home unless a human
#: is actually playing it. PAD_BALL_AUTOPLUNGE=0 restores the dead-plunger
#: behaviour for measurement.
AUTO_PLUNGE = _num("PAD_BALL_AUTOPLUNGE", 1)

#: THE WAY HOME. A real machine's launched ball rolls the playfield and, with
#: nobody at the flippers, drains to the trough a few seconds later. This rig
#: has no playfield, so that return is an action here: PAD_BALL_HOME_MS
#: (default 5000) after an answered launch, the ball drains home - UNLESS
#: somebody is PLAYING it (`_claim` below) or is still at the machine at all
#: (`HUMAN_S` below, PAD-186). Attract/ball-search cycles have
#: nobody at the controls, so their balls always come home - which is exactly
#: what the game's search is waiting to see, and what clears (and never
#: re-raises) the malfunction above. 0 disables the way home.
HOME_S = _num("PAD_BALL_HOME_MS", 5000) / 1000.0

#: HOW LONG SOMEBODY IS STILL AT THE MACHINE AFTER THEIR LAST INPUT.
#:
#: ★ PAD-186, DRAGONRR: "in battle mode clicking to drain the ball does not
#: end the game. This is if the timer isn't actively ticking when you drain
#: it. It works if it is." Both halves of that sentence are THIS timer, and
#: the mode clock on the LCD is only how he could see it: Stern pauses a mode
#: timer after a few seconds with no playfield switch (adjustment 166 ALLOW
#: INACTIVITY TO PAUSE TIMERS, on by default), so "the timer is frozen" and
#: "this player has not clicked anything for a few seconds" are the same
#: state - and that was exactly the state in which the way home took his ball.
#:
#: PAD-134 made a human's touch cancel the way home, but only for the balls
#: ALREADY pending when they touched it: `pending` is cleared and the next
#: launch starts a fresh timer from the CURRENT claim. So every ball launched
#: after somebody's last click was fair game again five seconds later, and a
#: battle is the worst place for that - the battles carry a 16-45 s ball save
#: (AD_BATTLE_VS_KING_GHIDORAH_BALL_SAVE_TIMER and friends default to 30),
#: so the game answers each stolen ball by re-serving and auto-plunging it,
#: this feeder owns that launch too, and five seconds later it takes it back.
#: Round and round, with the player's own Drain click landing on a trough the
#: feeder had already filled ("the trough is already full - no ball is in
#: play") and the game never reaching the end of the ball.
#:
#: So "nobody is playing" is now a question about the ROOM and not about one
#: ball: a person who moved anything in the last PAD_BALL_HUMAN_MS is still
#: here, and watching a mode intro is not an empty room. A WINDOW rather than
#: a latch because the way home has a job to do when the room really does
#: empty - the balls a ball search is waiting for - so an abandoned window
#: goes back to the old behaviour a minute later instead of never. 0 turns
#: the window off and restores the PAD-134 behaviour exactly.
HUMAN_S = _num("PAD_BALL_HUMAN_MS", 60000) / 1000.0

#: ★ PAD-1715: A BALL THE GAME LAUNCHES AFTER IT IS OVER IS NOBODY'S. A video
#: mode played as a challenge keeps its ball in the shooter lane, and as the
#: mode's end ends the ball the game plunges that ball to drain it; on a real
#: machine, flippers off, it is home in a few seconds and the bonus follows.
#: Here HUMAN_S kept it "in play" - David had pressed buttons in the mode - and
#: the game sat ~50 s on a blank screen before its bonus. The mode runtime
#: leaves dump/pad_ball_over as it ends the ball (rig only); a launch at or
#: after that, with no trough feed since, rolls home DEAD_HOME_S later whoever
#: is at the controls. A feed since means a new ball (the next player's turn):
#: that one is theirs again.
OVER_PATH = os.path.join(os.path.dirname(LED_PATH), "pad_ball_over")
DEAD_HOME_S = _num("PAD_BALL_DEAD_HOME_MS", 2500) / 1000.0
DEAD_WINDOW_S = 60.0


def dead_launch(t0, over_at, last_feed, window=DEAD_WINDOW_S):
    """Was a ball launched at `t0` the one the game plunges after ending the
    ball at `over_at` (all on the feeder's clock)? Pure, for the tests."""
    return (over_at is not None and over_at - 1.0 <= t0 < over_at + window
            and not (last_feed is not None and last_feed > over_at))

#: WHO COUNTS AS SOMEBODY PLAYING, on the SCRIPT side of the block - the
#: source letters padsw.h lists, of the writers that are a person moving a
#: switch rather than the rig moving one by itself.
#:
#: ★ PAD-134, AND IT IS THE HALF PAD-128 LEFT BEHIND. The test used to be the
#: KEYBOARD generation alone, which reads as "a human is playing" only if a
#: human has a keyboard in this: the virtual playfield window drives every
#: switch through these helpers (`PAD_SW_SRC=f`, playfield.wsl_run), and
#: padglhost's array never moves for a mouse. So a MOUSE-ONLY session - the
#: thing PAD-128's Insert coin button made possible end to end - had the
#: feeder decide nobody was playing and drain the live ball back to the trough
#: 5 s after the game auto-launched it. With BALL SAVE on that is every ball:
#: the game re-serves and fires its own AUTO PLUNGER (measured on godzilla_pro,
#: item 21b's live run), so each drain started an eject/launch/drain cycle
#: behind the player's back, and their own drain click then landed on a trough
#: the feeder had already filled ("the trough is already full").
#:
#: The rig's OWN automation is deliberately not in here - `a` autoattract,
#: `x` swexercise, `g` longplay, `i` swinit, `r` swreplay, `b` this feeder -
#: because those run with nobody watching and their balls are exactly the ones
#: that must come home.
#:
#: The keyboard is not in here because it has its own generation and any move
#: of it still counts, exactly as it did before.
HUMAN_TAGS = "flhpc"

#: How long the padled block may stay unreadable before this decides the run is
#: over. watch.sh's teardown removes dump/padled precisely so a reader can tell
#: (the same signal the playfield window uses), but a rebuild or a slow
#: teardown can make one read fail, so it takes a few in a row.
GONE_S = 3.0

#: How long to wait for a first run's switch table before concluding this
#: title genuinely has nothing to feed (item 49). mktables derives the table
#: from the run's own [sw] dump about a minute in; watch.sh's own budget for
#: that wait is PAD_PF_WAIT (default 120 s), so this sits comfortably above
#: it rather than racing it.
TABLE_WAIT_S = _num("PAD_BALL_TABLE_WAIT_S", 300.0)


#: THE WINDOW'S COPY OF WHAT THIS SAYS (PAD-134). The virtual playfield is a
#: Windows process and ~/padball.log is a file inside WSL it never opens, so
#: every sentence below reached the run log and nobody at the window. David,
#: comparing with the JJP window: its BALLS section shows the keeper's count
#: and its newest three messages right under Plunge and Drain, and ours showed
#: six dots. So the feeder publishes the same two things into dump/ - `fed N`
#: then its newest lines, oldest first - by tmp+rename, the padbinds rule, so
#: a reader over \\wsl.localhost never parses half a file. watch.sh clears it
#: at start so a window never shows the LAST run's lines. PAD_BALL_FILE points
#: it somewhere else, which ballfeedtest.py does so it touches nothing real.
STATUS_PATH = (os.environ.get("PAD_BALL_FILE")
               or os.path.join(padpath.dump() or "", "padball"))
STATUS_LINES = 3
_recent = []
_fed = 0


def publish(fed=None):
    """Rewrite the status file. Best-effort: a failed write costs the window
    one stale line, never the feeder its loop."""
    global _fed
    if fed is not None:
        _fed = fed
    tmp = STATUS_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf8", newline="\n") as f:
            f.write("fed %d\n" % _fed)
            for line in _recent:
                f.write(line + "\n")
        os.replace(tmp, STATUS_PATH)
    except OSError:
        pass


def say(msg):
    """One line, flushed. watch.sh folds this into the run log, and the
    playfield window shows the newest few (publish).

    STAMPED WITH THE WALL CLOCK on the log line (PAD-186): reading a multiball
    that went wrong meant lining this log up against the shim's [sw] edges and
    the app's own timestamps, and with no time on these lines the 14 auto
    plunger pulses the feeder refused could not be placed anywhere in the
    game. The window's copy stays bare - it shows three lines in a narrow box.
    """
    sys.stdout.write("[ball] %s %s\n" % (time.strftime("%H:%M:%S"), msg))
    sys.stdout.flush()
    _recent.append(msg)
    del _recent[:-STATUS_LINES]
    publish()


def read_led():
    """The padled block's bytes, or None when there is no run."""
    try:
        with open(LED_PATH, "rb") as f:
            d = f.read(coilmap.PADLED_READ)
    except OSError:
        return None
    return d if coilmap.has_magic(d) else None


def list_stamp(game):
    """The switch list's mtime, or None - what tells the feeder the list was replaced."""
    path = gameinfo.table("switch_list.txt", game)
    try:
        return os.path.getmtime(path) if path else None
    except OSError:
        return None


class Feeder:
    """Resolution, decisions and the writes - kept apart on purpose.

    The DECISIONS are all in ballmodel and are tested offline against arrays
    written by hand; what is left here is the plumbing that cannot be: which
    switches and coils this title has, when a fire happened, and putting a
    plan's steps into the block.
    """

    def __init__(self, game=None, dry=False):
        self.dry = dry
        self.game = gameinfo.active(game)
        self.list_stamp = list_stamp(self.game)
        rows = trough.load_list(gameinfo.table("switch_list.txt", self.game)
                                or "")
        positions, how = trough.find(rows)
        self.trough = ballmodel.Trough(positions)
        self.how = how
        self.lane = next((i for i in (self._switch(rows, n) for n in ballmodel.LANE_NAMES)
                          if i is not None), None)
        coils = coilmap.load(gameinfo.table("device_xy.txt", self.game) or "")
        self.eject_coil = coilmap.eject_address(coils)
        self.plunge_coil = coilmap.address(coils, coilmap.AUTO_PLUNGER)
        # item 167: a title with a van (TMNT LE/Premium) - see ballmodel.VAN_STACK
        by_name = {(r.get("name") or "").upper().strip(): r["id"] for r in rows}
        self.van = ballmodel.Van.from_names(by_name)
        self.van_lower = coilmap.address(coils, ballmodel.VAN_COIL_LOWER) if self.van else None
        self.van_upper = coilmap.address(coils, ballmodel.VAN_COIL_UPPER) if self.van else None
        if self.van_lower is None or self.van_upper is None:
            self.van = None
        # PAD-248: drop target banks (ballmodel.DROP_BANKS); PAD_DROP_TARGET=0 off
        self.drops = [] if _num("PAD_DROP_TARGET", 1) == 0 else ballmodel.DropBank.from_names(
            by_name, lambda n: coilmap.address(coils, n))
        # PAD-654: a lock the game fills through a diverter (D&D LE's dragon) - see ballmodel.HOLDS
        self.hold = ballmodel.Hold.from_names(by_name, lambda n: coilmap.address(coils, n))
        #: when the hold's feed coil (the diverter) last fired
        self.feed_at = None
        #: how many of the van's balls went in during attract: those roll home when the van lets them
        #: out, whoever has walked up since
        self.van_attract = 0
        #: a game is on (the game's ball waited in the lane for its plunge - ballmodel.VAN_GAME_LANE_S)
        self.van_game = False
        #: when the last eject was answered, whether the trough was full before it, when a ball last came home
        self.eject_at = None
        self.eject_from_full = False
        self.home_at = 0.0
        self.home_count = None
        #: the van's resting balls have been put in (once, at start-up - ballmodel.VAN_STOCK)
        self.van_stocked = False
        #: balls queued on the ramp BEHIND the trough's last switch (PAD_BALL_EXTRA): an eject from a
        #: full trough takes one of these and the trough still reads full; a ball home to a full
        #: trough joins them
        self.extra_max = _num("PAD_BALL_EXTRA", self.hold.balls if self.hold else 0)
        self.extra = self.extra_max
        #: balls like that, let out and on their way home (release times)
        self.homebound = []
        self.seen = {}
        self.last_feed = 0.0
        self.said = {}
        self.shape = None
        self.fed = 0
        #: (launch time, claim at launch) per feeder-answered launch that is
        #: still out with nobody playing it. Only launches THIS feeder answered
        #: are candidates for the way home - plunge.py and the playfield window
        #: manage their own balls.
        #:
        #: ★ A LIST, NOT ONE SLOT (PAD-134). It was a single slot, so the
        #: second launch overwrote the first and that ball could never come
        #: home: the game goes on believing it is in play, which is a START
        #: that refuses and a LOCATING BALLS search that never ends. A
        #: multiball is the game doing this on purpose - three ejects, three
        #: auto plunges - and a ball-save re-serve does it by accident the
        #: moment two launches overlap.
        self.pending = []
        #: The script generation as WE last left it, so another writer's bump
        #: is distinguishable from our own. Seeded on the first look.
        self.my_gen = None
        #: How many times somebody who is not this feeder's own automation has
        #: moved a switch. A counter and not a flag because it has to survive
        #: our own writes in between - see _claim().
        self.hands = 0
        #: The claim as the last poll left it, and when it last MOVED - which
        #: is the only reading this rig has of "somebody is in the room"
        #: (PAD-186). Seeded on the first look, like `my_gen` and `fired()`:
        #: coming up beside a session that has been going for a while must not
        #: read its whole history as one click.
        self.last_claim = None
        self.human_at = None
        #: PAD-1715: when (feeder clock) the game last ended a ball, and the
        #: marker's stamp as last seen - seeded on the first look, so a marker
        #: left by an earlier run is not a ball ending now.
        self.over_at = None
        self.over_stamp = ()
        #: Whether the way home is currently being held for a person, so the
        #: line saying so is said once per hold rather than every poll.
        self.holding = False

    @staticmethod
    def _switch(rows, name):
        want = name.upper().strip()
        for r in rows:
            if (r.get("name") or "").upper().strip() == want:
                return r["id"]
        return None

    def describe(self):
        """What was resolved, in the words a run log should carry.

        EVERY LINE OF THIS IS A THING THAT HAS BEEN WRONG ONCE. The trough ids
        are per title and a hard-coded set made every non-Godzilla title
        ball-search for ever (item 27); the coil node is per title too
        (godzilla_pro group 6 -> node 8, jaws_le group 7 -> node 9); and the
        `assumed` fallback is a shape, not a reading, so a run must be able to
        see which of the two it got.
        """
        out = ["title %s" % (self.game or "(unknown)")]
        if self.trough.positions:
            out.append("trough %s (%s) = %s"
                       % (",".join(str(P["pos"]) for P in self.trough.positions),
                          self.how,
                          ",".join(str(i) for i in self.trough.ids)))
        else:
            out.append("NO TROUGH SWITCHES - nothing can be fed")
        out.append("shooter lane %s"
                   % (self.lane if self.lane is not None else "NOT FOUND"))
        out.append("eject coil %s"
                   % ("node %d index %d" % self.eject_coil if self.eject_coil
                      else "NOT IN THE DEVICE TABLE - ejects cannot be seen"))
        out.append("auto plunger %s"
                   % ("node %d index %d" % self.plunge_coil if self.plunge_coil
                      else "not in the device table"))
        if self.van:
            out.append("van: locks %s, enter %d, LOWER LOCK node %d index %d, UPPER LOCK node %d index %d"
                       % ((",".join(str(i) for i in self.van.stack), self.van.enter)
                          + self.van_lower + self.van_upper))
        if self.hold:
            out.append("hold: %s, release node %d index %d, feed node %d index %d"
                       % ((", ".join("%s=%d" % (n, i) for n, i in zip(self.hold.names, self.hold.stack)),)
                          + self.hold.release + self.hold.feed))
        for t in self.drops:
            out.append("drop bank: %s (made when %s), %sRESET node %d index %d"
                       % (", ".join("%s=%d" % (n, i) for n, i in zip(t.names, t.switches)),
                          "down" if t.down_level else "up",
                          "TRIP node %d index %d, " % t.trip if t.trip else "", t.reset[0], t.reset[1]))
        return out

    def usable(self):
        return bool(self.trough.positions) and self.eject_coil is not None

    def fired(self, d, coil):
        """Has `coil` been addressed since the last look?

        The first sight of a counter SEEDS it and reports nothing. Coming up
        beside a run that has been going for a while would otherwise read the
        whole run's fire count as one fire and feed a ball nobody asked for.
        """
        if coil is None:
            return False
        c = coilmap.counter(d, coil[0], coil[1])
        if c is None:
            return False
        was = self.seen.get(coil)
        self.seen[coil] = c
        if coil in self.went_back:
            # PAD-2547: the first look after a rewind. The count kept with the
            # snapshot may be a hair NEWER than the snapshot itself, so only a
            # count that is ahead of it is a fire still to be answered.
            self.went_back.discard(coil)
            return was is not None and c > was
        return was is not None and c != was

    #: Coils not looked at since a rewind; a fresh set each time (go_back).
    went_back = frozenset()

    #: What the game going back takes back here too (PAD-2547) ...
    REMEMBERED = ("van_attract", "van_game", "eject_from_full", "home_count",
                  "van_stocked", "extra", "shape")
    #: ... and the moments among it, all on the feeder's own clock.
    MOMENTS = ("feed_at", "eject_at", "home_at", "last_feed", "over_at")

    def remember(self, now):
        """This feeder's memory, to be kept beside a snapshot of the game."""
        kept = {k: getattr(self, k) for k in self.REMEMBERED + self.MOMENTS}
        kept.update(now=now, seen=dict(self.seen), homebound=list(self.homebound))
        return kept

    def go_back(self, kept, now):
        """The game was rewound: be the feeder that stood beside that snapshot.
        `kept` is remember()'s answer from then, or None when this feeder had
        not started yet. The feeder's clock never runs backwards, so the moments
        move up to it. Whoever asked for the rewind is at the machine, so every
        ball in play is theirs: none of them rolls home by itself."""
        self.my_gen = self.last_claim = None    # the switch block went back too
        self.human_at, self.pending, self.holding = now, [], False
        self.over_stamp = ()
        self.went_back = set()
        if kept is None:
            self.seen, self.homebound = {}, []
            self.feed_at = self.eject_at = self.over_at = None
            return
        for k in self.REMEMBERED:
            setattr(self, k, kept[k])
        on = now - kept["now"]
        for k in self.MOMENTS:
            setattr(self, k, None if kept[k] is None else kept[k] + on)
        self.seen = dict(kept["seen"])
        self.went_back = set(self.seen)
        self.homebound = [t + on for t in kept["homebound"]]

    def run_plan(self, m, plan, what):
        if plan.refused:
            # Deduplicated PER MESSAGE, not against one last-said slot. An
            # empty trough refuses on every ball-search pulse the game makes,
            # and the auto plunger refuses in between - with a single slot the
            # two take turns and each one prints again every cycle, which is
            # the flood the dedup was there to stop. Caught by ballfeedtest.py.
            if self.said.get(what) != plan.refused:
                self.said[what] = plan.refused
                say("%s %s" % (what, plan.text()))
            return False
        self.said.pop(what, None)
        padsw.take(m, [sw for sw, _ in plan.switches()])
        for step in plan.steps:
            if step[0] == "wait":
                if not self.dry:
                    padsw.game_sleep(m, step[1])   # a ball rolling: game time (PAD-484)
                continue
            # THE GAME'S OWN ANSWER, not ours (PAD-186). take() and the write
            # after it are `1 -> 0 -> 1` in scr_held and the shim only looks
            # between passes, so the pair can collapse and the ball never
            # moves - which on an EJECT is a game that waits for a ball it was
            # never handed. set_confirmed re-asserts and says whether it took.
            ok = True
            if not self.dry:
                ok = padsw.set_confirmed(m, step[1], step[2]) is not False
            say("%s%s%s" % ("would: " if self.dry else "", step[3],
                            "" if ok else " - THE GAME DID NOT TAKE THAT"))
        # OUR OWN BUMP IS NOT A PAIR OF HANDS. take() and set_held() both move
        # the script generation, so _claim() would read the feeder answering an
        # eject as somebody playing and cancel the way home of every ball it
        # had already launched - the stranded-ball fault this file just fixed,
        # from the other end. Recorded here because this is the one place the
        # feeder writes.
        self.my_gen = self._u32(m, padsw.OFF_SCR_GEN)
        return True

    def poll(self, m, d, now):
        """One look at the wire. Returns True if a ball was fed."""
        claim = self._claim(m)
        lane_made = (self.lane is not None
                     and bool(padsw.merged(m, self.lane)))
        mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]

        shape = self.trough.anomaly(mrg)
        if shape != self.shape:
            self.shape = shape
            if shape:
                say(shape)

        fed = False
        # read every poll so the counter stays seeded
        if self.hold and self.fired(d, self.hold.feed):
            self.feed_at = now
        if self.fired(d, self.eject_coil):
            if now - self.last_feed < MIN_GAP_S:
                say("eject %.0f ms after the last one - refused as a retry "
                    "(PAD_BALL_MIN_GAP_MS=%d)"
                    % ((now - self.last_feed) * 1000, MIN_GAP_S * 1000))
            else:
                plan = ballmodel.plan_eject(self.trough, mrg, self.lane,
                                            lane_made, FLIGHT_S)
                full_before = self.trough.full(mrg)
                if full_before and self.extra and not plan.refused:
                    # the stack rolls down one and a ball from behind the trough takes the last place
                    out = plan.steps[0][1]
                    plan.steps[1:1] = [("wait", ballmodel.ROLL_S, "the stack rolls down"),
                                       ("set", out, 1, "trough switch %d closed (a ball from behind the "
                                                       "trough rolled in, %d left there)" % (out, self.extra - 1))]
                    self.extra -= 1
                if self.run_plan(m, plan, "eject:"):
                    self.eject_at, self.eject_from_full = now, full_before
                    self.last_feed = now
                    self.fed += 1
                    publish(self.fed)
                    fed = True
                    mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
                    say("trough %d/%d after the feed"
                        % (self.trough.count(mrg), len(self.trough.positions)))
        if self.fired(d, self.plunge_coil) and AUTO_PLUNGE:
            lane_made = (self.lane is not None
                         and bool(padsw.merged(m, self.lane)))
            if self.run_plan(m, ballmodel.plan_launch(self.lane, lane_made),
                             "auto plunger:"):
                # ★ ITEM 167: IN ATTRACT, ON A VAN TITLE, THE AUTO PLUNGER SHOOTS INTO THE VAN; in a
                # game onto the playfield (ballmodel.VAN_STACK has the measurements). A person at the
                # controls is NOT the test - three rules built on it broke Start or the game's count.
                if self.van and self.van_game and self.eject_from_full \
                        and now - self.home_at >= ballmodel.VAN_ATTRACT_QUIET_S:
                    self.van_game = False
                    say("van: an auto plunge from a full, quiet trough - attract again")
                mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
                # PAD-654: the diverter fired with this ball's eject - it is the hold's, in attract or a game
                hplan = (self.hold.plan_load(mrg)
                         if self.hold and self.feed_at is not None
                         and now - self.feed_at <= ballmodel.HOLD_FEED_S else None)
                vplan = (self.van.plan_load(mrg) if self.van and not self.van_game
                         and ballmodel.VAN_LOAD_ON else None)
                if hplan and self.run_plan(m, hplan, "hold:"):
                    say("the launched ball went into the hold (%d there now)"
                        % self.hold.count(m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]))
                elif vplan and self.run_plan(m, vplan, "van:"):
                    self.van_attract += 1
                    say("the launched ball went into the van (%d there now)"
                        % self.van.count(m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]))
                else:
                    # The claim from the TOP of this poll, not a fresh read: our own
                    # launch write has moved the script generation by now, and
                    # _claim() has already adopted it.
                    self.pending.append((now, claim))
        if self.van and not self.van_stocked:
            mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
            if self.trough.full(mrg):
                self.van_stocked = True
                if self.run_plan(m, self.van.plan_stock(mrg), "van stock:"):
                    say("the van holds its %d resting ball(s): %d installed, %d in the trough"
                        % (self.van.count(m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]),
                           len(self.trough.positions) + ballmodel.VAN_STOCK, len(self.trough.positions)))
        if self.hold and self.fired(d, self.hold.release):
            if self.run_plan(m, self.hold.plan_release(m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]),
                             "hold release:"):
                # a ball on the playfield like any launched one: a person drains it, the way home takes it
                # back when nobody is playing (the ball search a short trough brings on is the release)
                self.pending.append((now, claim))
        if self.van:
            mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
            n = self.trough.count(mrg)
            if self.home_count is not None and n > self.home_count:
                self.home_at = now
            self.home_count = n
            lane_now = self.lane is not None and bool(padsw.merged(m, self.lane))
            if not self.van_game and lane_now and self.eject_at is not None \
                    and now - self.eject_at >= ballmodel.VAN_GAME_LANE_S:
                self.van_game = True
                say("van: the ball waits in the lane for its plunge - a game is on, launches go "
                    "onto the playfield")
            if self.fired(d, self.van_lower) and self.run_plan(m, self.van.plan_release(mrg), "van LOWER LOCK:"):
                if self.van_attract:
                    # an attract ball: nobody plays a ball in attract, so it rolls home even if
                    # somebody pressed Start while it was in the van
                    self.van_attract -= 1
                    cplan = self.van.plan_catch(m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID])
                    if not (cplan and self.run_plan(m, cplan, "van, the glider:")):
                        self.homebound.append(now)
                else:
                    # a game's ball: an ordinary launched ball from here on (a person drains it,
                    # the way home takes it if the room empties)
                    self.pending.append((now, claim))
            mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
            if self.fired(d, self.van_upper):
                self.run_plan(m, self.van.plan_drop(mrg), "van UPPER LOCK:")
        for t in self.drops:
            # Both coils are read every poll so each counter stays seeded; 100 ms apart on the wire and
            # a poll every 20 ms, so the two never land in one look.
            for coil, fired in (("reset", self.fired(d, t.reset)), ("trip", self.fired(d, t.trip))):
                if fired:
                    plan = t.plan_fire(coil, m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID])
                    if plan:
                        self.run_plan(m, plan, "drop bank:")
        self._van_home(m, now)
        self._way_home(m, now, claim)
        return fed

    def held(self, mrg):
        """Balls a lock holds (the van, a hold): neither home nor in play."""
        van = (self.van.count(mrg) + (1 if self.van.catch is not None and mrg[self.van.catch] else 0)
               if self.van else 0)
        return van + (self.hold.count(mrg) if self.hold else 0)

    @staticmethod
    def _u32(m, off):
        return struct.unpack_from("<I", m, off)[0]

    def _claim(self, m):
        """Is anybody PLAYING? Returned as one tuple that only moves forward.

        Three counters, because the rig has three ways for a person to move a
        switch and the feeder used to be able to see only one of them:

          * `gen`      padglhost's KEYBOARD array - real key events, flippers
                       included. Any move of it counts, as it always has.
          * `hands`    this feeder's own count of SCRIPT writes that were not
                       its own automation. The playfield window runs every
                       helper with `PAD_SW_SRC=f` (playfield.wsl_run), so a
                       mouse click on the artwork, the plunger, a trough dot or
                       an action button lands here - which is the whole of
                       PAD-134. `HUMAN_TAGS` says which letters count.
          * `spin_gen` swspin.py's rip array (item 26), which a right-hold on a
                       spinner writes and which touches neither of the others.
                       DragonRR's report is a Mechagodzilla spinner being
                       clicked, so leaving this out would miss the very input
                       the mail describes.

        A COUNTER RATHER THAN A FLAG for the script half, and that is the
        non-obvious part: the feeder writes the same generation itself, so
        "has it moved since the launch" is only answerable by adopting our own
        bumps as they happen (run_plan) and counting everybody else's. A
        comparison against a remembered generation would be erased by the next
        eject the feeder answered.

        Called ONCE per poll, before the feeder writes anything, because it
        mutates `my_gen`/`hands`.
        """
        g = self._u32(m, padsw.OFF_SCR_GEN)
        if self.my_gen is None:
            self.my_gen = g                  # first look seeds, like fired()
        elif g != self.my_gen:
            self.my_gen = g
            tag = chr(self._u32(m, padsw.OFF_SCR_SRC) & 0xFF)
            if tag in HUMAN_TAGS:
                self.hands += 1
        return (self._u32(m, padsw.OFF_GEN), self._u32(m, padsw.OFF_SPIN_GEN),
                self.hands)

    def _van_home(self, m, now):
        """An attract ball the van let out drains home HOME_S later, claims or not (item 167)."""
        if not self.homebound or now - self.homebound[0] < (HOME_S or 5.0):
            return
        mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
        lane_made = self.lane is not None and bool(padsw.merged(m, self.lane))
        dplan = ballmodel.plan_drain(self.trough, mrg, self.lane, lane_made, self.held(mrg), self.extra_max)
        if dplan.refused and self.trough.full(mrg) and self.extra < self.extra_max:
            self.extra += 1
            self.homebound.pop(0)
            say("the attract ball stopped behind the full trough (%d there)" % self.extra)
        elif self.run_plan(m, dplan, "van check, home:"):
            self.homebound.pop(0)
            say("the attract ball the van let out rolled home (%d more to come)" % len(self.homebound))
        # else: a ball waiting in the lane holds it up - it comes home on a later poll (dropping it lost a ball)

    def _way_home(self, m, now, claim):
        """A launched ball nobody is playing drains back to the trough.

        See the HOME_S comment at the top for why this exists and `_claim` for
        what counts as somebody playing. Cancelling is one-way on purpose: once
        a person has touched the machine the balls are theirs, even if they then
        go quiet - the playfield window's drain click is how they end.

        THE CLAIM IS ALSO READ HERE FOR ITS TIME, before anything else, and
        that has to happen on every poll rather than only when a ball is
        pending (PAD-186): the click that matters most is the one made just
        BEFORE the game re-serves - a Drain, a plunge, a shot - and by the
        time that ball's timer matures the claim has long stopped moving.

        ONE BALL PER POLL, deliberately. `plan_drain` is derived from the
        MERGED array, which the guest republishes after our write, so two
        drains in one pass could both read the same hole and put two balls in
        one trough position. At 50 Hz the next one is 20 ms later and the
        timers they are waiting on are a second apart anyway.
        """
        if self.last_claim is not None and claim != self.last_claim:
            self.human_at = now
        self.last_claim = claim
        self._ball_over(now)
        if self.pending and dead_launch(self.pending[0][0], self.over_at, self.last_feed):
            if now - self.pending[0][0] >= DEAD_HOME_S:
                t0, _ = self.pending.pop(0)
                self._home(m, now, t0, "the game's ball is over (flippers off) - the ball it launched rolled "
                                       "home (%.1f s)")
            return
        if not self.pending or not HOME_S:
            return
        if any(c != claim for _, c in self.pending):
            n = len(self.pending)
            self.pending = []
            self.holding = False
            say("somebody is playing - %d launched ball(s) stay in play "
                "until Drain" % n)
            return
        if now - self.pending[0][0] < HOME_S:
            return
        if HUMAN_S and self.human_at is not None \
                and now - self.human_at < HUMAN_S:
            if not self.holding:
                self.holding = True
                say("somebody was at the controls %.0f s ago - %d launched "
                    "ball(s) stay in play" % (now - self.human_at,
                                              len(self.pending)))
            return
        self.holding = False
        t0, _ = self.pending.pop(0)
        self._home(m, now, t0, "launched ball came home untouched (%.1f s, nobody at the controls)")

    def _ball_over(self, now):
        """PAD-1715: note the mode runtime's dump/pad_ball_over as it changes."""
        try:
            st = os.stat(OVER_PATH).st_mtime_ns
        except OSError:
            st = None
        if self.over_stamp == ():
            self.over_stamp = st
            return
        if st is not None and st != self.over_stamp:
            self.over_at = now
            say("the game ended the ball - the next ball it launches without a new serve is nobody's to play")
        self.over_stamp = st

    def _home(self, m, now, t0, said):
        """Drain one launched ball (popped by the caller) back to the trough."""
        mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
        lane_made = (self.lane is not None
                     and bool(padsw.merged(m, self.lane)))
        dplan = ballmodel.plan_drain(self.trough, mrg, self.lane, lane_made,
                                     self.held(mrg), self.extra_max)
        if dplan.refused and self.trough.full(mrg) and self.extra < self.extra_max:
            self.extra += 1                         # home, behind the trough's last switch
            say("way home: the ball stopped behind the full trough (%d there)" % self.extra)
        elif self.run_plan(m, dplan, "way home:"):
            say((said % (now - t0))
                + (", %d still out" % len(self.pending) if self.pending else ""))


def main():
    args = sys.argv[1:]
    dry = "--dry-run" in args
    once = "--once" in args
    f = Feeder(dry=dry)
    for line in f.describe():
        say(line)

    if "--status" in args:
        d = read_led()
        m = padsw.open_block()
        if m is None:
            return 2
        mrg = m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
        b = trough.Balls()
        b.update(f.trough.flags(mrg))
        say(b.text())
        say("padled %s" % ("readable" if d else "NOT readable - no run?"))
        if d and f.eject_coil:
            say("eject coil counter now %d"
                % coilmap.counter(d, f.eject_coil[0], f.eject_coil[1]))
        say(f.trough.anomaly(mrg) or "trough is a contiguous stack")
        m.close()
        return 0

    if not f.usable():
        # ★ ITEM 49: WAIT FOR THE TABLE, THE WAY THIS FILE ALREADY WAITS FOR
        # dump/padled BELOW. On a title's FIRST run the switch list does not
        # exist when watch.sh starts this - mktables derives it from the
        # run's own [sw] dump about a minute in - and exiting here meant the
        # whole first run went feederless after one log line: the game fired
        # its trough eject, nothing answered, and multiball died silently.
        # "Not yet" and "never" are different things, same as the padled
        # lesson at the bottom of this file. Bounded rather than forever:
        # the table has no teardown-removal signal the way padled does, so
        # a title that genuinely has no trough must not idle for the whole
        # run - past the deadline the old exit is the right answer.
        deadline = time.monotonic() + TABLE_WAIT_S
        said_wait = False
        while not f.usable() and time.monotonic() < deadline:
            if not said_wait:
                said_wait = True
                say("switch table not here yet - waiting up to %.0f s for "
                    "mktables to derive it from this run's own dump"
                    % TABLE_WAIT_S)
            time.sleep(2.0)
            f = Feeder(dry=dry)
        if f.usable():
            say("switch table arrived - resolved:")
            for line in f.describe():
                say(line)
        else:
            say("nothing to do on this title - exiting rather than idling")
            return 1
    m = padsw.open_block()
    if m is None:
        return 2
    say("watching for the game's trough eject (%.0f Hz, flight %.0f ms, "
        "min gap %.0f ms)%s"
        % (HZ, FLIGHT_S * 1000, MIN_GAP_S * 1000, ", DRY RUN" if dry else ""))

    period, gone_since, ever = 1.0 / max(1.0, HZ), None, False
    looked = time.monotonic()
    off_said = False
    # PAD-484: THE GAME'S CLOCK, not the wall's. Every time this models - the
    # lane flight, the retry gap, the way home, the room's minute - is a time
    # on the machine, so with the game running k times the wall's they all
    # run k times as fast. The look at the wire comes up to 4 times as often
    # too: the coil is a COUNTER, so no pulse is missed either way - it only
    # answers the eject sooner in the game's time.
    gclock = padsw.GameClock(m)
    # PAD-2547: a rewind takes the coil counters and the switches back; the
    # memory of what was fed has to go with them, or the ball that is in play
    # again is one this thinks it already sent home.
    rewind = padsw.RewindWatch(
        m, lambda: f.remember(gclock.now()),
        lambda kept, _id: f.go_back(kept, gclock.now()))
    while True:
        if rewind.step():
            say("the game went back - the feeder with it")
        d = read_led()
        if d is None:
            # NOT YET AND GONE ARE DIFFERENT THINGS, and reading them as one
            # made this exit before it had ever done anything - caught on the
            # first live run, which the offline harness could not have caught
            # because it writes the block before it starts anything. The shim
            # creates dump/padled LAZILY, on the first LED frame it decodes,
            # so a feeder started by watch.sh comes up a minute or so ahead of
            # it. Waiting is right until the block has been seen once; after
            # that, it going away is watch.sh's teardown and means the run is
            # over (removing it is deliberate, so readers can tell).
            if ever:
                gone_since = gone_since or time.monotonic()
                if time.monotonic() - gone_since > GONE_S:
                    say("no padled block for %.0f s - the run is over, "
                        "%d ball(s) fed" % (GONE_S, f.fed))
                    break
            time.sleep(0.5)
            continue
        if not ever:
            ever = True
            say("padled block is up - watching")
        gone_since = None
        # PAD-775: A TABLE OWNS THE BALLS. While a Visual Pinball table is
        # attached (vpx/padcontroller.py) its own trough answers the eject,
        # and two feeders on one trough is a ball served twice. The
        # controller puts dump/ballfeed.off beside padled for as long as it
        # runs and removes it on Stop; this feeder stands aside, polling, and
        # carries on when it is gone.
        if os.path.exists(OFF_PATH):
            if not off_said:
                off_said = True
                say("standing aside: %s says a table's trough owns the balls" % OFF_PATH)
            time.sleep(0.5)
            continue
        if off_said:
            off_said = False
            say("%s gone - answering the trough again" % OFF_PATH)
        # PAD-619: A LIST READ OUT OF THE BINARY IS REPLACED BY THE RUN'S OWN DUMP a minute in (mktables), and on a
        # build whose static numbering is not the game's (Aerosmith 1.16: 93 of 93 ids moved) the feeder had latched
        # the binary's trough ids at boot - "the trough is empty", no ball ever served on the title's first run
        if time.monotonic() - looked > 2.0:
            looked = time.monotonic()
            if list_stamp(f.game) != f.list_stamp:
                fed, f = f.fed, Feeder(dry=dry)
                f.fed = fed
                say("switch list replaced - resolved again:")
                for line in f.describe():
                    say(line)
        if f.poll(m, d, gclock.now()) and once:
            break
        time.sleep(period / min(4.0, max(1.0, padsw.speed(m))))
    m.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
