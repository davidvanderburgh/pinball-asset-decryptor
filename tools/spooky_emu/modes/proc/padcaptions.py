# -*- coding: utf-8 -*-
"""padcaptions.py - the words of a callout on the screen while it plays (PAD-2489), on the P-ROC games.

title.cfg `captions = on [<size>] [<place>] [<color>] [<background>]` adds the Captions row (Off by default) and the rows
of its look to the settings page (tools/jjp_emu/mkjjpmodes.py CAPTIONS_ROW, CAPTION_PARTS). captions.cfg, beside it, has
a line a recording: `<path>\\t<ms>\\t<words>`, UTF-8, the path lower case with forward slashes. The path is the END of the
file the game plays. This file finds the words, follows the sound and splits the words into pages; padmodes_proc.py and
padmodes_dp.py hook the games' sound code to it and draw what it says. Python 2.7 and 3."""
import io
import os
import time

CFG = "captions.cfg"
NAMES = ("Off", "On")
KEY, ROW = "captions", "Captions"
#: part, key, label, the values shown, title.cfg's words for them, the one a plain `on` means
PARTS = (("size", "capsize", "Caption Size", ("Small", "Medium", "Large", "Extra Large"),
          ("small", "medium", "large", "extra_large"), 1),
         ("place", "capplace", "Caption Place", ("Bottom", "Top"), ("bottom", "top"), 0),
         ("color", "capcolor", "Caption Color", ("White", "Yellow", "Cyan", "Green"),
          ("white", "yellow", "cyan", "green"), 0),
         ("back", "capback", "Caption Background", ("None", "See-through", "Solid"),
          ("outline", "see_through", "solid"), 1))
RGB = ((255, 255, 255), (255, 230, 46), (77, 232, 255), (102, 242, 102))
#: the letters' size and the step to the next line, for a screen 768 high (as Spike 2's)
SIZES = ((36, 43), (44, 52), (60, 71), (76, 90))
ALPHA = (0, 184, 255)                   # the box behind the words
WIDTH = 0.86                            # how much of the screen a line may take
QUIET = 0.15                            # the callout has stopped for this long: its words go
WAIT = 20.0                             # a callout the game queued may start this much later


def parse(v):
    """title.cfg's captions -> None when off or wrong, else {part: the number of its choice}."""
    w = (v or "").strip().lower().replace("-", "_").split()
    if not w or w[0] not in ("on", "yes"):
        return None
    look = {}
    for x in w[1:]:
        part = [p for p in PARTS if x in p[4]]
        if not part or part[0][0] in look:
            return None
        look[part[0][0]] = part[0][4].index(x)
    return dict((p[0], look.get(p[0], p[5])) for p in PARTS)


def read(path):
    """captions.cfg -> {path: (seconds, words)}; {} when there is none."""
    out = {}
    try:
        with io.open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                w = line.rstrip("\r\n").split(u"\t")
                if len(w) == 3 and w[0] and w[2].strip() and w[1].isdigit():
                    out[w[0]] = (int(w[1]) / 1000.0, u" ".join(w[2].split()))
    except (IOError, OSError):
        pass
    return out


def wrap(words, fits):
    """*words* as lines that *fits*; a single word too long for a line gets one of its own."""
    lines, cur = [], u""
    for w in words.split():
        t = cur + u" " + w if cur else w
        if cur and not fits(t):
            lines.append(cur)
            cur = w
        else:
            cur = t
    return lines + [cur] if cur else lines


def pages(lines, secs):
    """[(the one or two lines of a page, the second it is over)]: each page's time is its share of the letters."""
    pg = [lines[i:i + 2] for i in range(0, len(lines), 2)]
    total, done, out = float(sum(len(x) for x in lines) or 1), 0, []
    for p in pg:
        done += sum(len(x) for x in p)
        out.append((p, secs * done / total))
    return out


class Captions(object):
    def __init__(self):
        self.on, self.row, self.parts, self.look, self.lines = False, 0, (), {}, {}
        self.now = None                 # what shows: {words, secs, t0, live, seen, pages}
        self.waiting = []               # callouts played and not heard yet: [t, [(live, entry)]]

    # ------------------------------------------------------------------------------- the option and its rows
    def load(self, value, folder, parts=("size", "place", "color", "back")):
        """title.cfg's value and the folder's words. *parts*: the parts of the look this game can draw."""
        look = parse(value)
        self.lines = read(os.path.join(folder, CFG)) if look is not None else {}
        self.on = look is not None and bool(self.lines)
        self.look, self.parts, self.row = look or {}, tuple(parts), 0
        return self.on

    def saved(self, got):
        """The operator's choices ({row key: word} of pad_settings.cfg); a missing row is as title.cfg has it."""
        self.row = 1 if (got.get(KEY) or "").strip().lower() == "on" else 0
        for part, key, _l, _v, words, _d in PARTS:
            v = (got.get(key) or "").strip().lower()
            if part in self.parts and v in words:
                self.look[part] = words.index(v)

    def text(self):
        """The rows as pad_settings.cfg keeps them."""
        if not self.on:
            return ""
        return "%s = %s\n" % (KEY, "on" if self.row else "off") + "".join(
            "%s = %s\n" % (p[1], p[4][self.look[p[0]]]) for p in PARTS if p[0] in self.parts)

    def rows(self):
        """[(label, [values], index now, setter)] of the settings page."""
        if not self.on:
            return []

        def put_on(i):
            self.row = i
            if not i:
                self.now, self.waiting = None, []
        out = [(ROW, list(NAMES), self.row, put_on)]
        for p in PARTS:
            if p[0] in self.parts:
                def put(i, part=p[0]):
                    self.look[part] = i
                out.append((p[2], list(p[3]), self.look[p[0]], put))
        return out

    # ------------------------------------------------------------------------------- what plays
    def find(self, path):
        """(seconds, words) of the game's sound at *path*: the end of the path is a line's, or None."""
        if isinstance(path, bytes):
            path = path.decode("utf-8", "replace")
        path = path.replace(u"\\", u"/").lower()
        while path:
            if path in self.lines:
                return self.lines[path]
            _d, cut, path = path.partition(u"/")
            if not cut:
                break
        return None

    def say(self, entry, live=None, now=None):
        """A callout starts: its words take the last one's place. *live*: call it for whether it still plays."""
        if not (self.on and self.row and entry):
            return
        now = time.time() if now is None else now
        self.now = {"words": entry[1], "secs": entry[0], "t0": now, "live": live, "seen": now, "pages": None}

    def played(self, takes, now=None):
        """The game was asked for a sound of several recordings, or one it may queue: the words show when one of them is
        heard. *takes*: [(live, entry)]."""
        if self.on and self.row and takes:
            self.waiting = self.waiting[-15:] + [(time.time() if now is None else now, takes)]
            self.tick(now)

    def tick(self, now=None):
        """The callout whose words show now, or None."""
        now = time.time() if now is None else now
        keep = []
        for t, takes in self.waiting:
            hit = [(live, e) for live, e in takes if live()]
            if hit:
                self.say(hit[0][1], hit[0][0], now)
            elif now - t < WAIT:
                keep.append((t, takes))
        self.waiting = keep
        n = self.now
        if n is not None:
            if n["live"] is None or n["live"]():
                n["seen"] = now
            if now - n["seen"] > QUIET or now - n["t0"] > n["secs"] + QUIET or not self.row:
                self.now = None
        return self.now

    def page(self, n, fits, now=None):
        """The lines of the callout *n* that show now. *fits*(text): it goes on one line."""
        if n["pages"] is None:
            n["pages"] = pages(wrap(n["words"], fits), n["secs"])
        at = (time.time() if now is None else now) - n["t0"]
        for lines, end in n["pages"]:
            if at < end:
                return lines
        return n["pages"][-1][0]


C = Captions()
