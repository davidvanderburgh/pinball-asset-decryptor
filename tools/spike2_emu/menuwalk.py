#!/usr/bin/env python3
"""menuwalk.py <out png> <step>... - walk the game's own service menu to a page and write its picture (menushot.sh's
walk, PAD-1382), then wait for more pages off the SAME running game (PAD-2596).

A step is a switch pressed (25 select, 26 plus/down, 27 minus/up, 28 back) or `w<s>`, a wait of up to s game seconds
for the page to be there. Every walk starts at attract and the game is taken back there after its picture, so a walk
never starts from an unknown place: a SELECT or a PLUS pressed inside a setting's editor would CHANGE the setting.

Each press is looked at (a frame costs 0.07 s):
  - the frame is the very same: the press was lost, it is made again;
  - the press was held too long (a PC that stalled): the menu repeats a held button, so the place is not known - out to
    attract and in again (seen once: Godzilla LE's cursor went two rows);
  - a page an earlier walk saw after the same presses looks different: the same. A game's first read walks twice, so
    there is an earlier walk.
The way out ends when the frame is unlike every menu frame of the walk, never by a count: one BACK too many in attract
is a service credit (a lost walk risks that, to be sure it is out).

PAD_MENUWALK_WAIT=<seconds> keeps it waiting after the picture. A request is one json line on stdin,
{"png": path, "steps": [...]}; each answer is one line on stdout, `SHOT ok` or `SHOT fail <why>`. It ends when stdin
closes (the app is gone, or wants the rig), after that many idle seconds, or when the run ends; exit 0 if the FIRST
picture was written. While it waits the game runs at real time, so it costs what an attract costs.
"""
import json
import os
import queue
import shutil
import sys
import threading
import time

RIG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RIG)

BACK = 28
#: how fast the game's clock runs during a walk (padspeed.py), try by try - a slower clock leaves a press more room for a
#: busy PC - and while waiting
WALK_SPEEDS, WAIT_SPEED = (4.0, 4.0, 2.0, 2.0, 1.0), 1.0
#: a press, and the longest one that is still ONE step: the menu repeats from about 250 game ms (swpoke.py)
HOLD_S, HOLD_MAX_S = 0.08, 0.22
#: the time between presses: at least this after a cursor's step is seen (it shows within 0.3 s, and does not slide), and
#: this long before a press counts as lost, or for a page to open
STEP_S, GAP_S = 0.12, 0.6
#: a page that looks the same this long is there
LOOK_S, LOOKS = 0.3, 4
LOST_BACKS = 2
PLUS, MINUS = 26, 27
#: how long the shim may take to show the game a press
SEEN_S = 1.0
#: how much of the picture differs, as measured on Godzilla LE 1.17 and Aerosmith LE 1.16: a blinking row or caption
#: .010 or less, a cursor's step .0116 or more, another page .1 or more, attract .3 or more
STILL, STEP, OTHER_PAGE, NOT_MENU = 0.004, 0.014, 0.08, 0.3
#: the very same picture. The dot-matrix menu's next screen can differ by one digit (.0010), so a press did nothing only
#: when the picture comes back to exactly this
IDENTICAL = 0.0002
#: how tall a small change is, in shares of the picture: a blink is one line of text (.08), a step changes two or more
#: (the row left, the row reached, the help beside them: .15 and up)
ONE_LINE = 0.11


class Lost(Exception):
    """Where the menu is, is not known: out, and in again."""


class Gone(Exception):
    """The run has ended."""


class Frame(list):
    """A picture's sampled dots, line by line, *wide* a line."""
    wide = 1


def differs(a, b):
    """The share of the sampled dots that differ."""
    if len(a) != len(b):
        return 1.0
    return sum(1 for p, q in zip(a, b) if abs(p - q) > 90) / float(len(a) or 1)


def moved(a, b):
    """Is *b* more than *a* with something blinking? A step can change as little of the picture as a blink does."""
    share = differs(a, b)
    if share < STILL or share >= STEP:
        return share >= STEP
    lines = [i // b.wide for i, (p, q) in enumerate(zip(a, b)) if abs(p - q) > 90]
    return (lines[-1] - lines[0] + 1) * b.wide > ONE_LINE * len(b)


def sample(path):
    from menurow import read_png
    w, h, rows = read_png(path)
    frame = Frame(sum(rows[y][x:x + 3]) for y in range(0, h, 6) for x in range(0, w * 3, 18))
    frame.wide = len(range(0, w * 3, 18))
    return frame


class Game:
    """The running game: its switches, its clock and its frame."""

    def __init__(self, dump, pid=0):
        import padsw
        self.padsw, self.pid = padsw, pid
        self.req, self.png = os.path.join(dump, "glshot.req"), os.path.join(dump, "glshot.png")
        self.m = padsw.open_block()
        if self.m is None:
            raise Gone("the game's switches cannot be reached")

    def alive(self):
        try:
            os.kill(self.pid, 0)
        except OSError:
            return False
        return True

    def sleep(self, secs):
        self.padsw.game_sleep(self.m, secs)

    def speed(self, k):
        import padspeed
        try:
            sys.stdout, was = sys.stderr, sys.stdout        # its words are not answers
            padspeed.ask(self.m, k)
        finally:
            sys.stdout = was

    def press(self, switch):
        """The seconds of the game's time it was held, 0 when the game never saw it. Timed from the moment the shim shows
        the game the press to the moment it shows the release: a PC that is busy in between makes neither shorter."""
        sw = self.padsw
        # not padsw.set_confirmed: it makes the edge again after 12 ms, and the menu counts both
        sw.take(self.m, (switch,))
        sw.set_held(self.m, switch, 1)
        seen = sw._wait_adopted(self.m, switch, 1, SEEN_S)
        t = time.monotonic()
        self.sleep(HOLD_S)
        sw.set_held(self.m, switch, 0)
        sw._wait_adopted(self.m, switch, 0, SEEN_S)
        return (time.monotonic() - t) * sw.speed(self.m) if seen else 0.0

    def frame(self):
        """The frame on show, sampled; self.png is its picture."""
        if os.path.exists(self.png):
            os.remove(self.png)
        open(self.req, "w").close()
        end = time.monotonic() + 15
        while os.path.exists(self.req) or not os.path.exists(self.png):
            if time.monotonic() > end or not self.alive():
                raise Gone("the game's frame could not be read")
            time.sleep(0.01)
        return sample(self.png)


class Walker:
    def __init__(self, game, say=lambda text: None):
        self.game, self.say = game, say
        self.pages = {}             # (presses so far) -> the frame seen then, over every walk: what the menu looks like
        self.sure = {}              # the same, of the walks that got there
        self.inside = False         # presses were made since attract
        self.agreed = self.twice = False    # a walk got there; a second one saw the same
        self.lost = False           # and where they led is not known

    def step(self, switch, before, done=()):
        """One press, seen to have done something. The frame after it."""
        for _try in range(3):
            self.inside = True
            held = self.game.press(switch)
            now, same = self.settled(switch, before)
            if held > HOLD_MAX_S:
                known = self.sure.get(done)
                if known is not None and differs(known, now) < IDENTICAL:
                    return now              # long, and yet the one step it was the last time
                self.pages.setdefault(done + ("held",), now)        # the way out knows it as a menu frame
                raise Lost("the press of %d was held %.0f ms" % (switch, held * 1000))
            if held and not same:       # attract moves by itself: a change alone proves nothing
                return now
            self.say("after %s: the press of %d did nothing (held %.0f ms, %.4f of the picture changed): again"
                     % (" ".join(done[:-1]) or "attract", switch, held * 1000, differs(before, now)))
        # a list of one row, or a press that shows nothing: go on, as a walk by count would
        return now

    def rest(self, secs, now, early):
        """Wait *secs*, or with *early* until the page holds still. Not on the menu's first screen: it fills in slowly
        ("Press Select to continue" comes last)."""
        while secs > 0:
            nap = min(secs, LOOK_S) if early else secs
            self.game.sleep(nap)
            secs -= nap
            was, now = now, self.game.frame()
            if early and not moved(was, now):
                break
        return now

    def settled(self, switch, before):
        """The frame a press leads to - a cursor's step as soon as it is seen, a page after its time to open - and
        whether the menu is still exactly where it was. What blinks is where it was in one look or another."""
        self.game.sleep(STEP_S if switch in (PLUS, MINUS) else GAP_S)
        now = self.game.frame()
        for look in range(LOOKS):
            if moved(before, now):
                return now, False
            self.game.sleep(GAP_S / 3)
            now = self.game.frame()
            if look and differs(before, now) < IDENTICAL:       # the first looks may be too soon for a step to show
                return now, True
        return now, False

    def walk(self, steps):
        now, done, seen = self.game.frame(), (), {}
        for k, s in enumerate(steps):
            if s[:1] == "w":
                now = self.rest(float(s[1:]), now, len(done) > 1)
            else:
                done += (s,)
                now = self.step(int(s), now, done)
                if steps[k + 1:k + 2] and steps[k + 1][:1] == "w":
                    continue                # a page is looked at when it is there
            if not done:
                continue
            known = self.sure.get(done)
            if known is not None and self.another(known, now, done):
                self.game.sleep(1.0)        # it may still be coming in: look once more
                now = self.game.frame()
                if self.another(known, now, done):
                    self.pages[done + ("other",)] = now
                    raise Lost("another page than the last time after %s" % " ".join(done))
            self.pages[done] = seen[done] = now
        self.sure.update(seen)

    @staticmethod
    def another(known, now, done):
        """Not where the same presses led before? The menu's first screen fills in slowly, so its text may differ."""
        return moved(known, now) if len(done) > 1 else differs(known, now) >= OTHER_PAGE

    def in_menu(self, before):
        """False when the frame is unlike every menu frame, twice running (a fade in attract is black for a moment, and
        so is most of an old dot-matrix menu). True at once when a BACK from *before* shows the page above it."""
        clear = 0
        for _look in range(5):
            now = self.game.frame()
            if differs(before, now) >= OTHER_PAGE and any(not moved(p, now) for p in self.pages.values()):
                return True
            clear = clear + 1 if all(differs(p, now) >= NOT_MENU for p in self.pages.values()) else 0
            if clear == 2:
                return False
            self.game.sleep(0.3)
        return True

    def out(self):
        """Back to attract. False when it is not seen to get there."""
        if not self.inside:
            return True
        clear = 0
        for _back in range(12):
            before = self.game.frame()
            self.game.press(BACK)
            self.game.sleep(1.0)
            clear = 0 if self.in_menu(before) else clear + 1
            # after a lost walk the menu may be on a page never seen, which looks like attract: more BACKs to be sure
            # (each one too many is a service credit in this hidden game)
            if clear > (LOST_BACKS if self.lost else 0):
                self.inside = self.lost = False
                return True
        return False

    def shot(self, png):
        """The picture. The older dot-matrix menu blinks its caption (Aerosmith LE 1.16: blank in about half the
        frames), so the one of four frames with the most lit is kept."""
        self.game.sleep(1.5)
        best, new = -1, png + ".new"
        for k in range(4):
            if k:
                self.game.sleep(0.35)
            lit = sum(1 for v in self.game.frame() if v > 240)
            if lit > best:
                best = lit
                shutil.copyfile(self.game.png, new)
        os.replace(new, png)

    def read(self, png, steps):
        """Walk and write the picture; "" or why not. The game is left in the menu: out() is the caller's. The first
        read of a game walks twice, and the two must see the same: a press that went astray is noticed later by the
        pages known, and then there are none."""
        why, lost = "", 0
        while lost < len(WALK_SPEEDS):
            if not self.out():
                return "the game's menu did not close"
            self.game.speed(WALK_SPEEDS[lost])
            try:
                self.walk(steps)
                if not self.agreed:
                    self.agreed = True
                    continue
                self.twice = True
                self.shot(png)
                return ""
            except Lost as exc:
                why, self.lost, lost = str(exc), True, lost + 1
                if not self.twice:          # one walk against one: neither is known to be right
                    self.sure, self.agreed = {}, False
                self.say("%s: out and in again" % why)
        return "the menu could not be walked (%s)" % why


def good_steps(steps):
    out = [str(s) for s in steps]
    for s in out:
        if s[:1] == "w":
            float(s[1:])
        elif not s.isdigit():
            raise ValueError("not a step: %s" % s)
    return out


def serve(game, first, lines, idle, answer, say=lambda text: None, walker=Walker, check=good_steps):
    """The first read, then a read a line until *lines* (a queue; None = closed), *idle* seconds or the run's end.
    *walker* and *check*: how the menu is walked and what a request may ask (Spike 3 has its own, s3menuwalk.py)."""
    walker, rc, job = walker(game, say), 1, first
    try:
        while True:
            t = time.monotonic()
            try:
                why = walker.read(job["png"], check(job["steps"]))
            except (ValueError, OSError) as exc:
                why = str(exc) or type(exc).__name__
            # "none": the game was read and does not show it, so asking again, or another game, is no use
            answer("SHOT ok" if not why else "SHOT %s %s" % ("none" if getattr(walker, "none", False) else "fail", why))
            say("read in %.1f s%s" % (time.monotonic() - t, ": " + why if why else ""))
            if job is first and not why:
                rc = 0
            if idle <= 0:
                return rc
            if not walker.out():
                say("the menu did not close: this run is not used again")
                return rc
            game.speed(WAIT_SPEED)
            job, end = None, time.monotonic() + idle
            while job is None:
                try:
                    line = lines.get(timeout=0.5)
                except queue.Empty:
                    if not game.alive():
                        raise Gone("the run ended")
                    if time.monotonic() > end:
                        say("nothing asked for %d s: stopping" % idle)
                        return rc
                    continue
                if line is None:
                    return rc
                if line.strip():
                    job = json.loads(line)
    except Gone as exc:
        answer("SHOT fail %s" % exc)
        return rc


def run(make_game, first, walker=Walker, check=good_steps):
    """:func:`serve` on this process's stdin and stdout."""
    def answer(text):
        print(" ".join(text.split()), flush=True)

    def say(text):
        print("[menuwalk] " + text, file=sys.stderr, flush=True)
    lines = queue.Queue()

    def listen():
        try:
            for line in sys.stdin:
                lines.put(line)
        except (OSError, ValueError):
            pass
        lines.put(None)
    try:                                    # a press is 20 ms: a busy PC must not let go of it late
        os.sched_setscheduler(0, os.SCHED_RR, os.sched_param(1))
    except (AttributeError, OSError):
        pass                                # not root: the walk checks its presses anyway
    idle = float(os.environ.get("PAD_MENUWALK_WAIT") or 0)
    if idle > 0:
        threading.Thread(target=listen, daemon=True).start()
    try:
        game = make_game()
    except Gone as exc:
        answer("SHOT fail %s" % exc)
        return 1
    return serve(game, first, lines, idle, answer, say, walker, check)


def main(argv):
    return run(lambda: Game(os.path.join(os.environ["ROOT"], "dump"), int(os.environ.get("JOB_WPID") or 0)),
               {"png": argv[1], "steps": argv[2:]})


if __name__ == "__main__":
    sys.exit(main(sys.argv))
