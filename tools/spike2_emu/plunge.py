#!/usr/bin/env python3
"""plunge.py [start|plunge|reset] - move a virtual ball the way the machine does.

There is no ball, so "plunging" means telling the game the switch story a real
plunge tells:

  the ball leaves the trough      one held trough switch OPENS   (66..71)
  it arrives in the shooter lane  Shooter Lane CLOSES            (62)
  the player plunges              Shooter Lane OPENS             (62)

  coin    drop a coin in the left chute (39). A machine with no credits
          IGNORES the Start button, silently - see do_coin().
  game    a dollar in coins, start, plunge, in the order that actually works. Use this.
  start   pulse the Start button (36). The game then fires the trough eject
          itself and ballfeed.py lands the ball in the shooter lane, so run
          `plunge` a moment later to launch it. On its own this does NOT start
          a game unless there are credits.
  plunge  launch the ball in the shooter lane, and ONLY that (PAD-134). With
          the lane empty it moves nothing and says why - it never takes a ball
          out of the trough, because a ball the game did not ask for leaves the
          machine a ball short. `serve` is the verb that ejects.
  serve   eject a ball, land it in the lane, launch it, always. What the
          TROUGH coil marker plays, because that marker IS the eject. The
          switch it OPENS is the one at the FAR end of the trough, not the
          eject end - ballmodel.py has the ramp rule, and what opening the
          wrong end did to the game (item 20).
  drain   a ball in play comes home: the lowest-numbered OPEN trough position
          closes. The other half of a plunge, and the only way a multiball
          can end, because nothing here simulates a playfield.
  take    one ball OUT of the trough and nowhere else - the trough half of a
          plunge with no shooter lane and no launch.

`drain` is the virtual playfield's Drain button, and `drain` and `take` are
what the six ball dots call on the fallback trough panel - the one drawn when
there is no key panel to hold the buttons. Pressing the trough SWITCH cannot do
this and never could: a press is momentary and a ball in a trough holds its
switch closed for as long as it sits there.
  reset   put six balls back in the trough and shut the coin door - the
          machine-at-rest set, same as swinit.py.

ballfeed.py NOW DOES THE FIRST OF THESE BY ITSELF when a run is up: it watches
the game's own trough eject coil and answers it, which is what makes multiball
possible. This script stays the hand-driven way to move a ball, and both go
through ballmodel.py so they cannot disagree about which switch moves.

TROUGH SWITCHES ARE LATCHED, NOT PULSED, which is the whole reason this is a
script and not three swpoke calls: a ball sitting in the trough holds its switch
closed for as long as it is there. swpoke.py pulses and would put the ball back.

The order matters and is not arbitrary: open the trough switch BEFORE closing
the shooter lane. A real ball cannot be in both places, and the game's ball
accounting notices.

WHY THERE IS A `take` CALL IN HERE. The trough is the one place the keyboard and
the scripts genuinely both hold state: padglhost latches all six balls on when
its window opens (B toggles them), and this script wants to take one out. The
guest merges the two arrays by LAST EDGE WINS, so writing a 0 into a script byte
that is already 0 would move nothing - `padsw.take` first copies the merged value
across, silently, so the write after it is a real edge. Before the arrays were
split this script "worked" by writing the keyboard's own array, and every key
press put the ball straight back in the trough.
"""
import os
import sys
import time

import ballmodel
import gameinfo
import padsw
import s3ballask

padsw.set_source('l')   # who the [sw] log says moved a switch;
                        # PAD_SW_SRC overrides. See padsw.h.

PATH = padsw.PATH
MAGIC = padsw.MAGIC
#: Reads answer "where is the ball as far as the GAME is concerned", so they
#: come from the merged array; writes go to the script array. Kept as
#: module-level names because coilact.py uses them.
OFF_GEN, OFF_HELD, OFF_MRG = padsw.OFF_SCR_GEN, padsw.OFF_SCR_HELD, padsw.OFF_MRG

#: GODZILLA PRO'S IDS, AND FOR A LONG TIME EVERY TITLE'S, WHICH IS WHY NO OTHER
#: TITLE COULD START A GAME. These ids are per title: Jaws's trough is 60..65
#: where Godzilla's is 66..71. Writing them down meant `reset` cheerfully
#: reported "six balls in the trough" while closing six switches Jaws does not
#: watch, and the game ball-searched for ever on LOCATING PINBALLS. They stay
#: here as the FALLBACK for a title whose switch list cannot be read at all.
_GZ = dict(start=36, shooter=62, jam=72, coin=39, door=33,
           trough=(71, 70, 69, 68, 67, 66))

#: What each one is CALLED. The name is the portable identifier - the id is not -
#: and swnames.py now fills these in even on a title whose own dump says `?`.
_WANT = dict(start="START BUTTON", shooter="SHOOTER LANE", jam="TROUGH JAM",
             coin="LEFT COIN", door="COIN DOOR POWER INTERLOCK")
#: Trough 1 is nearest the eject; see do_plunge() for why the END matters.
_TROUGH_NAMES = ["TROUGH %d" % n for n in range(1, 7)]


def _resolve():
    """Look the ids up in THIS title's switch list, falling back to Godzilla's.

    The fallback still runs a Godzilla checkout the way it always has - but it
    is LABELLED now, not silent (item 49). Silence was right when the compiled
    ids were the only source there was; once they became a fallback, a first
    run of any other title had this module closing six switches the title does
    not watch while its callers printed success. One stderr line, so a human
    reading the output knows the ids are a guess; stdout stays exactly as the
    playfield window's buttons expect it.
    """
    ids = dict(_GZ)
    try:
        path = gameinfo.table("switch_list.txt")
        by_name, by_wire = {}, {}
        for line in open(path):
            if line.startswith("#"):
                continue
            f = line.split(None, 4)
            if len(f) >= 5:
                by_name[f[4].strip().upper()] = int(f[0])
                by_wire[(int(f[2]), int(f[3]))] = int(f[0])
    except (OSError, TypeError, ValueError):
        print("plunge: no switch table for this title yet - using "
              "godzilla_pro's compiled ids, which on another title may drive "
              "the WRONG switches (it arrives a minute into a first run; "
              "rerun then)", file=sys.stderr)
        return ids
    for key, name in _WANT.items():
        if name in by_name:
            ids[key] = by_name[name]
    # a shooter lane read by an opto says so (Jurassic Park Pin: SHOOTER LANE OPTO)
    if "SHOOTER LANE" not in by_name and "SHOOTER LANE OPTO" in by_name:
        ids["shooter"] = by_name["SHOOTER LANE OPTO"]
    # The door resolves by WIRE (item 73): (0,23) is universal, the NAME is
    # not - this family says COIN DOOR INTERLOCK where godzilla says COIN
    # DOOR POWER INTERLOCK, so the _WANT row above misses exactly on the
    # titles whose door id differs.
    if (0, 23) in by_wire:
        ids["door"] = by_wire[(0, 23)]
    got = [by_name[n] for n in _TROUGH_NAMES if n in by_name]
    if len(got) == 6:
        ids["trough"] = tuple(got)
    # item 167: the van's balls are neither home nor in play, so a drain must not count them - nor any other
    # lock's (PAD-654: TMNT LE's glider, D&D LE's dragon)
    ids["locks"] = ballmodel.lock_ids(by_name)
    ids["extra"] = ballmodel.complement(by_name)     # PAD-1555: D&D LE's dragon balls are on top of the trough's six
    return ids


_IDS = _resolve()
START, SHOOTER, TROUGH_JAM = _IDS["start"], _IDS["shooter"], _IDS["jam"]
COIN = _IDS["coin"]                      # Left Coin, the "5" key in the legend
TROUGH = _IDS["trough"]                  # Trough 1..6; 1 is nearest the eject
REST = (_IDS["door"],) + TROUGH          # coin door shut, six balls loaded

#: Long enough for the game's own ball-search and switch debounce to see each
#: step as a separate event rather than one glitch.
STEP_S = 0.45
LANE_S = 1.2


def _open():
    return padsw.open_block()


def _set(m, sw, val):
    padsw.set_held(m, sw, val)


#: What a ball move is allowed to leave behind, PAD-186. Every verb here that
#: means "a ball is somewhere else now" writes through this instead of `_set`,
#: because the interesting failure is not a refusal - those print a reason -
#: but a write the game never saw, which used to print the success line anyway.
LOST = ("the game did not take that - the switch was written but the merge "
        "still shows it the other way")


def _move(m, sw, val, said):
    """One ball-move write, with the game's own answer. True if it took."""
    ok = padsw.set_confirmed(m, sw, val)
    if ok is False:
        print(LOST)
        return False
    print(said + ("" if ok else " (no game running to take it)"))
    return True


def _held(m, sw):
    """What the GAME sees for `sw` - the merge, not either input."""
    return padsw.merged(m, sw)


#: `game`'s coins: a dollar in quarters, so a title charging $1.00 a credit starts on its first try (PAD-1979)
GAME_COINS = 4


def do_coin(m, n=1):
    """Drop `n` coins in the left chute.

    THIS IS THE STEP THAT WAS MISSING, AND IT COST ITEM 6 FIVE RUNS. Pressing
    Start on a machine with no credits does exactly nothing, and it does it
    SILENTLY: the switch reaches the game (the shim logs `+36` and `-36` at the
    asked-for duration), the game simply declines to start. Every instrument
    the rig had said the press was delivered, so "the press worked" and "a game
    started" looked like the same claim - and a whole run of scripted switch
    pokes then lands on ATTRACT MODE, scoring nothing and reaching no scene,
    while the log fills with switch events that all look correct.

    Measured 2026-08-05: three Start presses over ten minutes left the game in
    attract (screenshot-confirmed, and only video channel 0 ever streamed).
    Coins in, and a game came up shortly after - 4 players, a real score, and
    the TV-inset scene fired three times in the next fifteen minutes after
    about twenty-five scripted attempts had produced one sighting in total.
    """
    padsw.take(m, (COIN,))
    for _ in range(n):
        _set(m, COIN, 1)
        padsw.game_sleep(m, 0.12)
        _set(m, COIN, 0)
        padsw.game_sleep(m, 0.7)
    print("%d coin(s) in the left chute" % n)


def do_start(m):
    padsw.take(m, (START,))
    _set(m, START, 1)
    padsw.game_sleep(m, 0.15)
    _set(m, START, 0)
    print("Start pressed")
    if not _held(m, COIN):
        # NAMES THE BUTTON, not only the command (PAD-128): the playfield
        # window now shows this line in its status bar, and "run `plunge.py
        # coin`" is advice a mouse-only user cannot act on. Both surfaces,
        # because both read it - see do_coin() for what the coin is worth.
        #
        # THE COMMAND GOES LAST, and that is measured rather than tidy: the
        # window's status bar is as wide as the ARTWORK (559 px on a 1440p
        # desk, less on a laptop), so this line is clipped on screen - and
        # whatever is at the end is what gets clipped. The button is the part
        # a reader needs.
        print("  NOTE: a game needs CREDITS - press Insert coin first, then"
              " Start (plunge.py coin).")


def _model():
    """This title's trough as ballmodel sees it - positions in trough order.

    WHICH END A BALL LEAVES FROM IS NOW STATED IN ONE PLACE, and it used to be
    stated here, in a comment, in a `reversed()`. That is the fact item 20 was
    a bug in, ballfeed.py needs the same answer forty times a second, and the
    rig's standing rule is that a fact with two homes drifts rather than
    breaks. ballmodel.Trough carries the ramp rule; the long form of WHY the
    far end is the one that opens is in its docstring.
    """
    return ballmodel.Trough([dict(pos=i + 1, id=s, name="TROUGH %d" % (i + 1))
                             for i, s in enumerate(TROUGH)])


def _mrg(m):
    return m[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]


def do_plunge(m):
    """Launch the ball in the shooter lane - and nothing else, ever.

    ★ LAUNCH-ONLY SINCE PAD-134's FOLLOW-UP. David, 2026-09-13: "does 'plunge'
    feed a ball from the trough too? i can see that being confusing because it
    does alot of things", then "yes make plunge launch-only". It had grown
    three behaviours keyed on state nobody at the window could see: launch
    the ball in the lane; refuse when a ball was already out; and, with every
    ball home, eject one from the trough, land it in the lane and launch it.

    That third one was the 2026-08-11 ask - "at ball start, plunge should:
    eject a ball into the shooter lane closing the shooter lane switch, then
    moments later it opens the shooter lane switch" - and it was right for its
    day: no run had a ball feeder, so nothing else ever put a ball in the lane.
    ballfeed.py is on by default now and answers the game's OWN trough eject,
    so at ball start the ball is already waiting and this only has to launch
    it. What serving from a full trough did instead was hand the game a ball
    it never asked for: press Plunge in attract, or after a Start that did not
    take for want of credits, and the machine is a ball short for ever -
    LOCATING PINBALLS on the next Start. That is the fault the TODO records
    against `plunge.py game`, and the PAD-134 report reached it from the
    ball-save side (the refusal that bridged the two is folded in below).

    So a real plunger's rule: it launches the ball that is there. With the lane
    empty it moves nothing and says why, and names what does put a ball there.
    `serve` keeps the whole eject-arrive-launch story for a run with
    PAD_BALL_FEED=0; the TROUGH coil marker on the artwork runs it.
    """
    if _held(m, SHOOTER):
        padsw.take(m, (SHOOTER,))
        for sw, val in ballmodel.plan_launch(SHOOTER, True).switches():
            _set(m, sw, val)
        print("shooter lane opened (ball launched)")
        return 0
    # SHORT FIRST LINE, and that is measured rather than tidy: the playfield
    # window joins both lines into a status bar as wide as the ARTWORK (559 px
    # on David's desk) and whatever is at the end is what gets clipped
    # (PAD-128). So what happened leads, and why follows.
    print("nothing in the shooter lane to launch")
    tr = _model()
    mrg = _mrg(m)
    if tr.positions and not tr.full(mrg):
        print("  trough %d/%d - a ball is in play; Drain ends it"
              % (tr.count(mrg), len(tr.positions)))
    else:
        print("  the game puts one there when a ball starts (Insert coin,"
              " Start); the TROUGH coil marker serves one by hand")
    return 1


#: ★ PAD-654: HOW LONG A GAME MAY TAKE TO SERVE BALL 1 after its Start, in game seconds. Five was enough on 50 of
#: the 53 newest builds, and never on the three with a lock: D&D LE fills its dragon with four balls first (~10 s),
#: TMNT LE runs its turtle select and serves late, so `game` found the lane empty, the job pressed coin and Start
#: again into the game, and a sweep counted the build as no game. PAD_START_SERVE_S overrides it.
SERVE_S = float(os.environ.get("PAD_START_SERVE_S") or 90)
#: A ball that sits this long in the lane is the PLAYER's: the game's own launches - an attract show, a lock being
#: loaded (D&D LE's dragon, TMNT LE's van) - fire the auto plunger within ~0.5 s of the ball arriving, and a hand
#: launch of one of those takes it from the lock it was meant for.
SERVED_S = 1.5
#: ...and a Start that only made the game load its lock is not a game: D&D LE's first Start fills the dragon and
#: then serves nothing for minutes - a SECOND Start serves ball 1 within two seconds (measured 2026-10-20). So once
#: the game's own launches have stopped this long with no ball 1, the wait is over and the caller presses Start again.
QUIET_S = 12.0


def _locked(m):
    """Balls in a lock (the van, its glider, D&D LE's dragon) as the game sees them."""
    mrg = _mrg(m)
    return sum(1 for i in _IDS.get("locks", ()) if mrg[i])


def wait_serve(m, budget=None):
    """Wait for the game to serve ball 1. "lane" once a ball has sat SERVED_S in the shooter lane (its launch is the
    caller's, do_plunge); "self" when the game launched its own ball and QUIET_S later that ball is neither home
    nor in a lock - ball 1, launched by the game itself (Godzilla LE 1.16 did, 0.6 s after serving it, on one run of
    PAD-654's sweep); None at the end of `budget` game seconds (SERVE_S), or QUIET_S after the game's own launches
    stopped with every one of them home or locked (a Start that only loaded a lock)."""
    budget = SERVE_S if budget is None else budget
    clock = padsw.GameClock(m)
    t0 = clock.now()
    since = last = None
    gone = None                 # (trough, locked) just after the game's last own launch
    while clock.now() - t0 < budget:
        now = clock.now()
        if _held(m, SHOOTER):
            since = now if since is None else since
            last = now
            if now - since >= SERVED_S:
                return "lane"
        else:
            if since is not None:
                gone = (_model().count(_mrg(m)), _locked(m))
            since = None
            if last is not None and now - last >= QUIET_S:
                # PAD-713: and ONE ball off home - the trough at most one short. D&D LE's attract loading and
                # kicking its dragon emptied the trough onto the playfield (0/6), and that read as ball 1
                n = _model().count(_mrg(m))
                if gone and n <= gone[0] and _locked(m) <= gone[1] and n >= len(TROUGH) - 1:
                    return "self"
                print("  the game launched its own balls and then served none - Start again")
                return None
        padsw.game_sleep(m, 0.1)
    return None


def do_serve(m):
    """The whole story a plunge used to tell: eject, arrive, launch.

    This is what `plunge` was before 2026-08-11, kept under its own name
    because a run with the feeder OFF (PAD_BALL_FEED=0) still needs one thing
    that can put a ball into play from nothing. It is also what the TROUGH
    coil marker on the virtual playfield plays, which is the honest mapping:
    that marker IS the trough eject, and a trough eject puts a ball in the
    shooter lane.
    """
    padsw.take(m, TROUGH + (SHOOTER,))
    plan = ballmodel.plan_eject(_model(), _mrg(m), SHOOTER, _held(m, SHOOTER),
                                STEP_S)
    if plan.refused:
        print(plan.refused)
        if "empty" in plan.refused:
            print("  Reset balls (plunge.py reset) puts six balls back")
        else:
            print("  Plunge (plunge.py plunge) launches the one already"
                  " there")
        return 1
    for step in plan.steps:
        if step[0] == "wait":
            padsw.game_sleep(m, step[1])
            continue
        _set(m, step[1], step[2])
        print(step[3])
    padsw.game_sleep(m, LANE_S)
    _set(m, SHOOTER, 0)
    print("shooter lane opened (ball launched)")
    return 0


def do_take(m):
    """One ball out of the trough and nowhere else. The panel click's verb.

    NOT `plunge`: that is the whole story a plunge tells - trough, shooter
    lane, launch - and it takes about two seconds. This is the trough half
    alone, because the six dots on the trough panel mean "where the balls
    are" and clicking one is a statement about the trough, not a request to
    play a ball. Where the ball then IS, is up to whoever clicked; the game
    is told only what a real machine's switches would tell it.
    """
    padsw.take(m, TROUGH)
    plan = ballmodel.plan_eject(_model(), _mrg(m), None)
    if plan.refused:
        print(plan.refused)
        return 1
    for step in plan.steps:
        if not _move(m, step[1], step[2], step[3]):
            return 1
    return 0


def do_drain(m):
    """A ball in play drains home. The other half of a plunge, and new.

    NOTHING SIMULATES THE PLAYFIELD, so a ball that has left the shooter lane
    is in play until something says otherwise - and until this existed nothing
    could say otherwise, so a multiball could start and never end and the
    game's ball counter would walk away from the trough's. The switch that
    closes is the LOWEST-numbered OPEN position: a returning ball rolls to the
    back of the stack, which is the same ramp rule as the eject read the other
    way round.

    NOT WHILE THE ONLY BALL OUT IS IN THE SHOOTER LANE (PAD-153): that ball
    has not been launched, and draining it home leaves the lane holding one
    more ball than the machine has. ballmodel.plan_drain has the story.

    AND THE CLOSURE IS READ BACK OFF THE MERGE BEFORE THIS SAYS IT HAPPENED
    (PAD-186): take() plus the write after it can collapse into nothing, and
    this verb is the one place a player notices - the click is accepted, the
    line prints, and the game goes on believing a ball is in play.
    """
    padsw.take(m, TROUGH)
    plan = ballmodel.plan_drain(_model(), _mrg(m), SHOOTER, _held(m, SHOOTER),
                                sum(1 for i in _IDS.get("locks", ()) if _mrg(m)[i]), _IDS.get("extra", 0))
    if plan.refused:
        print(plan.refused)
        return 1
    for step in plan.steps:
        if step[0] == "wait":              # the roll down the ramp (PAD-186)
            padsw.game_sleep(m, step[1])
            continue
        if not _move(m, step[1], step[2], step[3]):
            return 1
    return 0


def do_reset(m):
    """The machine at rest, stated from the script side.

    This clears the SCRIPT array only. It cannot clear what the keyboard holds,
    and must not try: padglhost owns that half, and the merge would hand the
    keyboard's value straight back on its next publish. What it can do - and
    does - is assert the rest set as a genuine edge on every id in it, which is
    what makes the merge adopt it.

    ONE bump, after the whole array is staged. Clearing everything and then
    setting the rest set, with a publish between, would show the guest an empty
    trough for however long its next poll took - and its poll is sub-millisecond,
    so it would land there sooner or later and report a ball drain nobody caused.
    """
    padsw.take(m, REST)
    for s in range(1, padsw.MAX_ID):
        m[OFF_HELD + s] = 1 if s in REST else 0
    padsw.bump(m)
    print("six balls in the trough, coin door shut")


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "plunge"
    if what in s3ballask.S3_VERBS:          # PAD-1181: a Spike 3 slot's bridge makes them
        d = s3ballask.spike3_dir()
        if d:
            return s3ballask.spike3_ask(d, what)
    m = _open()
    if m is None:
        return 1
    rc = 0
    if what == "start":
        do_start(m)
    elif what == "coin":
        do_coin(m, int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    elif what == "game":
        # The whole "put a ball into play" story, in the order that works.
        # PLUNGE IS LAUNCH-ONLY (PAD-134): with the feeder on - the default -
        # the game's own eject has landed the ball in the lane by now and this
        # launches it; with PAD_BALL_FEED=0 nothing has, and it says so rather
        # than inventing a ball. So a Start that did not take no longer costs
        # the machine a ball, which was this verb's recorded fault.
        # PAD-1979: A DOLLAR, NOT A COIN. The left chute takes a quarter, and King Kong charges $1.00
        # a credit: one coin a try left 3/4 of a credit after three tries and Start was refused, so
        # the job passed only when an earlier run had left change in the NVRAM (10 of 27 failed).
        # Four coins buy a credit at any usual pricing; spare credits do no harm - only Start adds
        # players. The window's Insert coin button stays one coin a press.
        do_coin(m, GAME_COINS)
        padsw.game_sleep(m, 1.5)
        do_start(m)
        padsw.game_sleep(m, 5)
        if wait_serve(m) == "self":     # PAD-654: a late serve (a lock filled first, a turtle select)
            print("the game launched ball 1 itself (trough %d/%d - a ball in play)"
                  % (_model().count(_mrg(m)), len(TROUGH)))
            rc = 0
        else:
            rc = do_plunge(m)
    elif what == "reset":
        do_reset(m)
    elif what == "drain":
        rc = do_drain(m)
    elif what == "take":
        rc = do_take(m)
    elif what == "serve":
        rc = do_serve(m)
    else:
        rc = do_plunge(m)
    m.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
