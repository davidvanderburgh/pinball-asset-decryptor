#!/usr/bin/env python3
"""s3menuwalk.py SLOT OUT.png PAGE ROW - walk a Spike 3 game's own service menu to a Machine Settings page, write its
picture, then wait for more pages off the SAME running game (s3menushot.sh's walk, PAD-2627; Spike 2's is menuwalk.py,
whose requests, answers and waiting these are).

It goes BY NAME: the running game leaves out rows and pages its program lists, so a count of presses would land beside
the row. The names are read from the menu itself. It is drawn with Nuklear, whose list of what to draw is plain in the
game's memory (the same layout in every title, so nothing here is an address of one build):

    u32 type, u32 -, u64 next       next = the offset of the next command from the list's start
    type 16, a text: at +16  u64 font, u32 bg, u32 fg, i16 x, i16 y, u16 w, u16 h, f32 height, u32 length; at +48 the
    text and a zero, the whole padded to 8 bytes

A page's title is its tallest text and its rows are the leftmost column under it. The picked row's colour pulses, and so
does the value in an open editor: a list left over in memory does not, which tells a menu on the screen from an old one.

Never pressed: SELECT on a setting's row (it opens the editor, where NEXT changes the setting), and BACK unless a menu
is seen (in attract it is a service credit).
"""
import glob
import os
import re
import shutil
import struct
import sys
import time

RIG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RIG)
sys.path.insert(1, os.path.join(RIG, "..", "spike2_emu"))

import menuwalk                                                      # noqa: E402

SELECT, NEXT, BACK = 0, 1, 3
PRESS_MS = 60
#: a press this soon after a page opened or the cursor moved is dropped (NEXT was at 0.03 s, never at 0.08 s)
OPEN_S, STEP_S = 0.12, 0.08
#: the first SELECT in attract brings a splash; the menu opens on the next one
SPLASH_S = 1.2
#: how long a pulse is looked for
PULSE_S = 0.6
TRIES = 3
MAIN, ADJUSTMENTS, MACHINE = "Stern Pinball Main Menu", "Adjustments", "Machine Settings"
TITLES = [MAIN, ADJUSTMENTS, MACHINE, "Service Menu", "Quick Adjustments"]
WHITE = 0xffffffff
TEXT = 16
TEXT_HEAD = 48
#: the draw list of a full page is some 20 KB
LIST_BYTES = 1 << 16
#: the list is in the game's heap, not in one of its big buffers (pictures, sound)
MAP_MAX = 64 << 20


class Lost(menuwalk.Lost):
    """Where the menu is, is not known: out, and in again."""


class NotShown(Exception):
    """The menu is there and the game does not list the name on it."""


def key(text):
    """A caption as compared: the machine and the program's records differ in case and signs ("Game Id" / "Game ID"), and
    the machine adds "(Optional)" to a row its record names without it."""
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("(optional)", ""))


def text_size(n):
    """The bytes of a text command of *n* characters."""
    return (TEXT_HEAD + 9 + n + 7) & ~7


def text_at(b, o):
    """``(x, y, colour, height, text)`` of the text command at *o* of *b*, or None."""
    if o < 0 or o + TEXT_HEAD + 1 > len(b) or struct.unpack_from("<I", b, o)[0] != TEXT:
        return None
    font, _bg, fg, x, y, _w, _h, height, n = struct.unpack_from("<QIIhhHHfI", b, o + 16)
    if not (0 < n < 400 and 8 < height < 200 and font and -50 < x < 4000 and -50 < y < 4000):
        return None
    raw = b[o + TEXT_HEAD:o + TEXT_HEAD + n]
    if len(raw) != n or b"\0" in raw:
        return None
    return x, y, fg, height, raw.decode("utf-8", "replace")


def texts(b):
    """The text commands of the draw list that starts at *b*, by its chain."""
    o, out = 0, []
    while o + 16 <= len(b):
        kind, nxt = struct.unpack_from("<I4xQ", b, o)
        got = text_at(b, o)
        if got:
            out.append(got)
        if not 0 < kind < 24 or nxt <= o:
            break
        o = nxt
    return out


class Page:
    """A drawn page: its title, the rows on show and the picked one (None while it is not told)."""

    def __init__(self, drawn):
        head = max(drawn, key=lambda c: c[3])
        self.drawn, self.title = drawn, head[4]
        body = [c for c in drawn if c[1] > head[1] + 20]
        left = min([c[0] for c in body] or [0])
        # by where they are: the list's order is not the page's
        column = sorted((c for c in body if c[0] == left), key=lambda c: c[1])
        self.rows = [c[4] for c in column]
        editor = any(c[4].startswith("Set new value") for c in body)
        # "[more]" is lit too while the cursor is by it, and is never a row to pick
        lit = [k for k, c in enumerate(column) if c[2] != WHITE and c[4][:1] != "["]
        self.picked = self.rows[lit[0]] if len(lit) == 1 and not editor else None

    def __repr__(self):
        return "%s, %s picked of %s" % (self.title, self.picked, ", ".join(self.rows))


class Game:
    """The running game on a slot: its buttons, its memory and its frame."""

    def __init__(self, slot):
        import s3press
        self.buttons, self.slot, self.pid = s3press, slot, self.find(slot)
        if self.pid is None:
            raise menuwalk.Gone("the game's process was not found")
        self.mem = open("/proc/%d/mem" % self.pid, "rb", 0)
        here = s3press.BASE % slot
        self.req, self.png = os.path.join(here, "glshot.req"), os.path.join(here, "glshot.png")

    @staticmethod
    def find(slot):
        for p in glob.glob("/proc/[0-9]*"):
            try:
                with open(p + "/maps") as f:
                    if not re.search(r"/game( \(deleted\))?$", f.read(), re.M):
                        continue
                with open(p + "/mountinfo") as f:
                    if "slot%s/" % slot in f.read() + os.readlink(p + "/root"):
                        return int(p[6:])
            except OSError:
                pass
        return None

    def alive(self):
        return os.path.exists("/proc/%d/maps" % self.pid)

    def speed(self, _k):
        """A Spike 3 walk is quick enough at the game's own speed."""

    sleep = staticmethod(time.sleep)
    now = staticmethod(time.monotonic)

    def press(self, bit):
        self.buttons.press(self.slot, bit, PRESS_MS)

    def read(self, at, n):
        try:
            self.mem.seek(at)
            return self.mem.read(n) or b""
        except (OSError, OverflowError, ValueError):
            return b""

    def heaps(self):
        """``(address, size)`` of the game's own writable memory."""
        try:
            with open("/proc/%d/maps" % self.pid) as f:
                lines = f.read().splitlines()
        except OSError:
            raise menuwalk.Gone("the run ended")
        for line in lines:
            f = line.split(None, 5)
            lo, hi = (int(x, 16) for x in f[0].split("-"))
            if "rw" in f[1] and hi - lo <= MAP_MAX and (len(f) < 6 or f[5].strip() == "[heap]"):
                yield lo, hi - lo

    def shot(self, png):
        if os.path.exists(self.png):
            os.remove(self.png)
        open(self.req, "w").close()
        end = self.now() + 15
        while os.path.exists(self.req) or not os.path.exists(self.png):
            if self.now() > end or not self.alive():
                raise menuwalk.Gone("the game's frame could not be read")
            self.sleep(0.01)
        shutil.copyfile(self.png, png + ".new")
        os.replace(png + ".new", png)


class Walker:
    none = False                # the last read: the game does not show it, and no other game would

    def __init__(self, game, say=lambda text: None):
        self.game, self.say = game, say
        self.base = None                    # where the menu's draw list starts
        self.known = list(TITLES)
        self.inside = False                 # presses were made since attract

    # -- what the menu shows ------------------------------------------------------------------------------------------
    def drawn(self):
        return texts(self.game.read(self.base, LIST_BYTES)) if self.base is not None else []

    def page(self):
        got = self.drawn()
        return Page(got) if len(got) > 2 else None

    def live(self):
        """Is a menu being drawn there?"""
        was, end = self.drawn(), self.game.now() + PULSE_S
        while was and self.game.now() < end:
            self.game.sleep(0.05)
            if self.drawn() != was:
                return True
        return False

    def locate(self, titles):
        """Find the draw list of a menu page on the screen with one of *titles*."""
        want = {key(t) for t in titles}
        for lo, size in list(self.game.heaps()):
            b = self.game.read(lo, size)
            for t in titles:
                raw = t.encode("utf-8")
                k = b.find(raw)
                while k >= 0:
                    o, k = k - TEXT_HEAD, b.find(raw, k + 1)
                    got = text_at(b, o)
                    if not got or key(got[4]) not in want:
                        continue
                    # where the next command is, from the list's start and from here
                    start = lo + o + text_size(len(got[4].encode("utf-8"))) - struct.unpack_from("<Q", b, o + 8)[0]
                    if not 0 <= lo + o - start < LIST_BYTES:
                        continue
                    self.base = start
                    for _look in range(6):
                        p = self.page()
                        if p and key(p.title) in want:
                            if self.live():
                                return True
                            break
                        self.game.sleep(0.01)
        self.base = None
        return False

    def wait(self, title, secs=8.0):
        """The page *title*, on the screen with a row picked."""
        end, look, p = self.game.now() + secs, self.game.now() + 0.6, None
        while self.game.now() < end:
            p = self.page()
            if p and key(p.title) == key(title):
                if p.picked is not None:
                    return p
            elif self.base is None or self.game.now() > look:
                self.locate([title])
            self.game.sleep(0.03)
        if not self.game.alive():
            raise menuwalk.Gone("the run ended")
        raise Lost("%s did not open (%s)" % (title, p or "no menu on the screen"))

    # -- the way there ------------------------------------------------------------------------------------------------
    def press(self, bit):
        self.inside = True
        self.game.press(bit)

    def pick(self, title, row):
        """Move the cursor of page *title* to *row*. The menu turns its own pages past [more]."""
        p = self.wait(title)
        first, seen, still = p.picked, [p.picked], 0
        while key(p.picked) != key(row):
            was = p.picked
            self.press(NEXT)
            end = self.game.now() + 1.0
            while self.game.now() < end:
                q = self.page()
                if q and key(q.title) == key(title) and q.picked not in (None, was):
                    p = q
                    break
                self.game.sleep(0.02)
            else:
                still += 1                  # dropped, or a page of one row
                if still < 3:
                    p = self.wait(title)
                    continue
                if len(seen) > 1:
                    raise Lost("the cursor stopped at %s on %s" % (was, title))
                raise NotShown(row)
            still = 0
            if p.picked == first:
                self.say("%s lists %s" % (title, ", ".join(seen)))
                raise NotShown(row)
            seen.append(p.picked)
            if len(seen) > 300:
                raise Lost("%s does not end" % title)
            self.game.sleep(STEP_S)
        return p

    def enter(self, title, row, child):
        """SELECT *row* of the menu page *title* and see *child* open. A press on a page that just opened is dropped, so
        it is made again, but only while *title* is still seen with *row* picked."""
        for _try in range(4):
            self.pick(title, row)
            self.game.sleep(OPEN_S)
            self.press(SELECT)
            end = self.game.now() + 1.0
            while self.game.now() < end:
                p = self.page()
                if not p or key(p.title) != key(title):
                    return self.wait(child)
                self.game.sleep(0.02)
        raise Lost("%s does not open from %s" % (row, title))

    def walk(self, page, row, again=False):
        self.press(SELECT)
        self.game.sleep(SPLASH_S)
        # after a walk that went wrong the splash may be up already, and that press opened the menu
        if not (again and self.locate([MAIN])):
            self.press(SELECT)
        self.enter(MAIN, ADJUSTMENTS, ADJUSTMENTS)
        self.enter(ADJUSTMENTS, MACHINE, MACHINE)
        self.enter(MACHINE, page, page)
        if row:
            self.pick(page, row)

    def out(self):
        """Back to attract. False when it is not seen to get there."""
        if not self.inside:
            return True
        for _back in range(12):
            if not self.live() and not self.locate(self.known):
                self.inside = False
                return True
            p = self.page()
            self.press(BACK)
            end = self.game.now() + 1.5
            while p and self.game.now() < end:
                q = self.page()
                if not q or q.title != p.title or not self.live():
                    break
        return False

    # -- a read -------------------------------------------------------------------------------------------------------
    def read(self, png, steps):
        """Walk to the page and row *steps* names and write the picture; "" or why not. The game is left in the menu:
        out() is the caller's."""
        page, row = steps
        self.none, why = False, ""
        if page not in self.known:
            self.known.append(page)
        for n in range(TRIES):
            if not self.out():
                return "the game's menu did not close"
            try:
                self.walk(page, row, again=n > 0)
                self.game.sleep(0.15)
                self.game.shot(png)
                p = self.page()
                if p and key(p.title) == key(page) and (not row or p.picked and key(p.picked) == key(row)):
                    return ""
                why = "the menu moved while its picture was taken"
            except NotShown as exc:
                self.none = True
                return "The game does not show \"%s\" right now." % exc
            except Lost as exc:
                why = str(exc)
            self.say("%s: out and in again" % why)
        return "the menu could not be walked (%s)" % why


def good_steps(steps):
    if len(steps) != 2 or not str(steps[0]).strip():
        raise ValueError("not a page and a row: %s" % (steps,))
    return [str(s) for s in steps]


def main(argv):
    if len(argv) != 5:
        sys.exit(__doc__)
    return menuwalk.run(lambda: Game(argv[1]), {"png": argv[2], "steps": argv[3:5]}, Walker, good_steps)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
