"""A video of a recorded game: its screen, its playfield lights and the score, with its sound (PAD-2469).

:func:`cuts` offers the stretches of a recorded game worth keeping, the best ball first. A rig plays the record back and
keeps the picture, the sound and the lights of one stretch in a folder (``tools/spike2_emu/clipcap.py`` writes it, for
every maker's rig); :func:`compose` draws that folder into one .mp4. This module knows no maker.
"""
from __future__ import annotations

import bisect
import glob
import json
import os
import re
import shutil
import struct
import wave
from dataclasses import dataclass, field

from . import flight_record as FR, machine_replay as MR, pad_temp
from .video_paint import PaintError, font, write_mp4

WIDTH, HEIGHT, GAP = 1920, 1080, 24
#: the bar under the screen is never lower than this
BAR = 200
#: the shortest and the longest stretch a video is made of, seconds
SHORTEST, LONGEST = 3, 60 * 60
_BG, _PANEL, _INK, _MUTED, _ACCENT = (11, 12, 18), (22, 24, 34), (245, 245, 248), (150, 155, 172), (255, 138, 38)


class Cancelled(Exception):
    pass


class ClipError(Exception):
    """Why there is no video, in words for the user."""


# --------------------------------------------------------------------------------------------------- which stretch
@dataclass
class Cut:
    """A stretch of a recorded game. *kind*: best, game, ball or part; *points*: what the ball scored, None when the
    record does not say."""
    kind: str
    start_ms: int
    end_ms: int
    ball: int = 0
    player: int = 0
    points: int | None = None

    @property
    def key(self):
        return "%s%s" % (self.kind, "-%d-%d" % (self.player, self.ball) if self.kind == "ball" else "")

    @property
    def seconds(self):
        return max(0, self.end_ms - self.start_ms) / 1000.0


def balls(game):
    """Every ball of *game* (a :class:`.machine_replay.Game`) as a :class:`Cut`, in order. A ball number is the player's
    own count, so an extra ball is one more. A game that was cut short ends with the ball it was on, its points not
    known."""
    out, at, seen, before, last = [], game.start_ms, set(), {}, None
    for line in game.lines:
        m = MR.BALL.match(line)
        if not m:
            continue
        ms, number, player = int(m.group(1)), int(m.group(2)), int(m.group(3))
        scores = [int(s) for s in m.group(4).split()]
        # some records say each ball's end twice
        if ms < at or (number, player, tuple(scores)) in seen or not 1 <= player <= max(1, len(scores)):
            continue
        seen.add((number, player, tuple(scores)))
        score = scores[player - 1] if scores else 0
        out.append(Cut("ball", at, ms, 1 + sum(1 for c in out if c.player == player), player,
                       max(0, score - before.get(player, 0))))
        before[player], at, last = score, ms, player
    if not game.complete and game.end_ms - at >= SHORTEST * 1000:
        out.append(Cut("ball", at, game.end_ms, 1 + sum(1 for c in out if c.player == 1) if game.players == 1 else 0,
                       1 if game.players == 1 else 0, None))
    elif game.complete and last and last <= len(game.scores) and out:
        out[-1].points += max(0, game.scores[last - 1] - before[last])      # the last ball's bonus comes after it
    return out


def best_ball(all_balls):
    """The ball that scored the most, or None when none scored."""
    scored = [c for c in all_balls if c.points and c.seconds >= SHORTEST]
    return max(scored, key=lambda c: c.points) if scored else None


def cuts(game):
    """What to offer for *game*: the best ball first, then the whole game, then every ball."""
    each = balls(game)
    best = best_ball(each)
    out = [Cut("best", best.start_ms, best.end_ms, best.ball, best.player, best.points)] if best else []
    out.append(Cut("game", game.start_ms, game.end_ms))
    return out + [c for c in each if c.seconds >= SHORTEST]


def part(game, start_s, end_s):
    """The stretch from *start_s* to *end_s* seconds into *game*, held to the game. :class:`ClipError` when there is
    nothing to show in it."""
    a = game.start_ms + int(max(0, start_s) * 1000)
    b = min(game.end_ms, game.start_ms + int(end_s * 1000))
    if b - a < SHORTEST * 1000:
        raise ClipError("Pick a part of at least %d seconds that is inside the game." % SHORTEST)
    return Cut("part", a, b)


# --------------------------------------------------------------------------------------------------- the score
class Board:
    """Who is playing, which ball it is and what the score is at any moment, on the record's clock."""

    #: a ball stays up this long after its end: its bonus is still being counted
    HOLD_MS = 2500
    #: a ball's bonus is counted by this long after its end; a game may only note it at the next ball's first hit
    BONUS_MS = 6000

    def __init__(self, scores=(), ends=(), over=False):
        #: (ms, player, score) and (ms, player), in time order; *over*: the last end is the game's last
        self.scores, self.ends, self.over = sorted(scores), sorted(set(ends)), over
        self._times = [s[0] for s in self.scores]
        #: {player: the last ball the recorded game had}; past it there is no next ball, whatever the end was noted as
        self.most = {}
        #: False: its record has the score only as each ball ended
        self.live = True

    def at(self, ms):
        """(player, ball, score)"""
        i = bisect.bisect_right(self._times, ms)
        then = ms - self.HOLD_MS
        player = next((p for t, p in self.ends if t > then), None)
        if player is None:                              # the ball after the last end, or the time after the game
            player = (self.ends[-1][1] if self.over and self.ends else
                      self.scores[i - 1][1] if i else 1)
        done = sum(1 for t, p in self.ends if p == player and t <= then)
        if self.over and done and done == sum(1 for _t, p in self.ends if p == player):
            done -= 1
        ball = min(done + 1, max(self.most.get(player, done + 1), sum(1 for _t, p in self.ends if p == player)))
        return player, ball, next((s for _t, p, s in reversed(self.scores[:i]) if p == player), 0)

    @property
    def players(self):
        return len({p for _t, p, s in self.scores if s} | {p for _t, p in self.ends}) or 1


#: a line of switch changes, one change in it, and how many of the record's a replay may have left out
EDGES = re.compile(r"\[sw\] (\d+) ms((?: [-+]\d+\S?)+)")
EDGE = re.compile(r"[-+]\d+")
LOOK_ON = 8


def _edges(game):
    """Every switch change of *game* from its start on: (ms, "+14"), in the order they came."""
    out = []
    for line in game.lines:
        m = EDGES.match(line)
        if m and int(m.group(1)) >= game.start_ms:
            out += [(int(m.group(1)), e) for e in EDGE.findall(m.group(2))]
    return out


def record_clock(played, game):
    """A function from the ms of *played* (a replay of the recorded *game*) to the record's.

    Both start together, but the record waits when the replayed game is slow to serve a ball, so from then on the two
    are further apart: the switches, the same ones in both, say by how much."""
    pairs, theirs, at = [(played.start_ms, game.start_ms)], _edges(game), 0
    for ms, edge in _edges(played):
        k = next((i for i in range(at, min(at + LOOK_ON, len(theirs))) if theirs[i][1] == edge), None)
        if k is not None:
            pairs.append((ms, theirs[k][0]))
            at = k + 1

    def to_record(ms):
        i = bisect.bisect_right(pairs, (ms, float("inf")))
        here = pairs[max(0, i - 1)]
        out = here[1] + ms - here[0]
        return min(out, max(here[1], pairs[i][1])) if i < len(pairs) else out
    return to_record


def board_from_lines(game, clock=int):
    """The board from a game's own lines: the score moves at each ball's end, or as it changes where they say so.
    *clock* turns their ms into the record's."""
    scores, ends = [], []
    for line in game.lines:
        m = MR.SCORE.match(line)
        if m:                                       # a replay for a video says every change
            scores.append((clock(int(m.group(1))), int(m.group(2)), int(m.group(3))))
            continue
        m = MR.BALL.match(line) or MR.OVER.match(line)
        if m and m.re is MR.BALL:
            p = int(m.group(3))
            if p >= 1:
                ends.append((clock(int(m.group(1))), p))
        if m:
            scores += [(clock(int(m.group(1))), i + 1, int(s)) for i, s in enumerate(m.group(4).split()) if int(s)]
    # an end said twice is one end
    kept = []
    for t, p in sorted(ends):
        if not kept or kept[-1][1] != p or t - kept[-1][0] > 500:
            kept.append((t, p))
    board = Board(scores, kept, game.complete)
    board.live = any(MR.SCORE.match(line) for line in game.lines)
    return board


def board_from_flight(blobs, start_ms):
    """The board from a replay's own flight record (*blobs*: its files' bytes): every change of the score. *start_ms*:
    when the recorded game began, on the record's clock. None when no game was played in it."""
    try:
        sessions = FR.read_files(blobs)
    except (FR.FormatError, struct.error):
        return None
    for s in reversed(sessions):
        games = FR.games(s)
        if not games:
            continue
        g = games[0]
        return _flight_board(s, g, start_ms)
    return None


def _flight_board(s, g, start_ms):
    """The board of the game *g* (one of flight_record.games) of the session *s*."""
    shift, end = start_ms - g["start_ms"], g["end_ms"]
    scores = [(e.ms + shift, e.node, e.a | e.b << 32) for e in s.events
              if e.kind == FR.SCORE and e.ms >= g["start_ms"] - 100 and (end is None or e.ms <= end + 60000)]
    ends = []
    for b in g["balls"]:
        if b["player"] >= 1 and not (ends and ends[-1][1] == b["player"] and b["ms"] + shift - ends[-1][0] < 500):
            ends.append((b["ms"] + shift, b["player"]))
    return Board(_bonus_when_counted(scores, ends), ends, end is not None)


def _bonus_when_counted(scores, ends):
    """*scores* with each ball's bonus no later than :attr:`Board.BONUS_MS` after the ball's end."""
    out = sorted(scores)
    for t, p in ends:
        had = next((s for at, q, s in reversed(out) if q == p and at <= t + 100), 0)
        i = next((i for i, (at, q, s) in enumerate(out) if q == p and at > t + 100 and s > had), None)
        if i is not None and out[i][0] > t + Board.BONUS_MS:
            out[i] = (t + Board.BONUS_MS,) + out[i][1:]
    return sorted(out)


def recorded_board(path, game):
    """The board of the recorded *game* from the logs at *path* it was read from: every change of the score where the
    machine's flight record holds the game, else what the game's own lines say."""
    from . import game_timeline as GT
    try:
        sessions = GT.from_zip(path).sessions()
    except (GT.TimelineError, OSError):
        sessions = ()
    for s in sessions:
        for (_mark, _end, unix), g in zip(GT._flight_games(s), FR.games(s)):
            if abs(unix - game.started) <= 2:
                return _flight_board(s, g, game.start_ms)
    return board_from_lines(game)


#: PAD-2763, the line under Save a video: gains this close together are one, this many are shown at most, and none that
#: is less than this share of the game's best score
BIG_JOIN_MS, BIG_MOST, BIG_SHARE = 2000, 12, 0.03


def big_scores(board, start_ms):
    """The largest gains of *board* in time order: [[ms into the game, player, points], ...]. None where the record
    only says the score at each ball's end: that is a ball's total and not a moment."""
    ends = [t for t, _p in board.ends]
    had, last, gains = {}, {}, []
    for t, p, score in board.scores:
        points = score - had.get(p, 0)
        had[p] = max(score, had.get(p, 0))
        if points <= 0:
            continue
        g = last.get(p)
        if g is not None and t - g[0] <= BIG_JOIN_MS:
            g[2] += points
        else:
            last[p] = g = [t, p, points]
            gains.append(g)
    # around an end, to the last moment its bonus is put at, every record has a gain
    if not board.live or not any(all(not -1000 < g[0] - e <= Board.BONUS_MS for e in ends) for g in gains):
        return []
    least = BIG_SHARE * max(had.values(), default=0)
    most = sorted((g for g in gains if g[2] >= least), key=lambda g: -g[2])[:BIG_MOST]
    return [[max(0, t - start_ms), p, n] for t, p, n in sorted(most)]


def film_line(game, board=None):
    """What the line under Save a video shows of *game*: {"balls": [[from ms, to ms, ball, player, points or None]],
    "big": big_scores}, in ms from the game's start."""
    z = game.start_ms
    return {"balls": [[c.start_ms - z, c.end_ms - z, c.ball, c.player, c.points] for c in balls(game)],
            "big": big_scores(board if board is not None else board_from_lines(game), z)}


#: the names a rig's replay leaves its own switch record under
TRACES = ("clip_trace.txt", "pad_input_trace", "pad_input_trace.log")


def board_of(spool, game):
    """The score, the ball and the player of the video in the folder *spool*, for the recorded *game*."""
    board = _board_of(spool, game)
    for c in balls(game):
        board.most[c.player] = max(c.ball, board.most.get(c.player, 0))
    return board


def _board_of(spool, game):
    """The best board the folder *spool* holds: the replay's flight record, the replay's own trace, or the ball ends of
    the recorded *game* itself. :class:`ClipError` when the replay kept a record and no game was played in it."""
    files = sorted(p for ext in ("rec", "part", "cut") for p in glob.glob(os.path.join(spool, "*." + ext)))
    blobs = []
    for p in files:
        with open(p, "rb") as f:
            blobs.append(f.read())
    board = board_from_flight(blobs, game.start_ms) if blobs else None
    if board is not None and board.scores:
        return board
    trace = next((p for p in (os.path.join(spool, n) for n in TRACES) if os.path.exists(p)), "")
    if trace:
        with open(trace, encoding="utf-8", errors="replace") as f:
            played = MR.games_in(f.read())
        if played:
            return board_from_lines(played[0], record_clock(played[0], game))
    if board is None and (blobs or trace):
        raise ClipError("The game did not start in the emulator, so there is nothing to make a video of.")
    return board or board_from_lines(game)


def parted(folder, game, cut):
    """Where the replay in *folder* scored another way than *game* did, up to the end of *cut*: (ball, the machine's
    score, the replay's), or None when each ball ended on the machine's score."""
    board, each = board_of(folder, game), balls(game)
    for line in game.lines:
        m = MR.BALL.match(line)
        if not m:
            continue
        ms, player, scores = int(m.group(1)), int(m.group(3)), [int(s) for s in m.group(4).split()]
        if ms > cut.end_ms + 100 or not 1 <= player <= len(scores):
            continue
        near = {s for t, p, s in board.scores if p == player and abs(t - ms) <= 1500}
        near.add(next((s for t, p, s in reversed(board.scores) if p == player and t <= ms), 0))
        if scores[player - 1] not in near:
            own = next((c.ball for c in each if c.player == player and c.end_ms == ms), int(m.group(2)))
            return own, scores[player - 1], max(near)
    return None


# --------------------------------------------------------------------------------------------------- what was kept
@dataclass
class Spool:
    """A folder clipcap.py wrote."""
    folder: str
    fps: int
    size: tuple
    seconds: float
    marks: list
    screen: str
    sound: str = ""
    lamps: list = field(default_factory=list)          # (x, y) per light, in *base*'s pixels; [] without places
    times: list = field(default_factory=list)          # the second of each state in *states*
    states: object = None                              # numpy, ticks x lights x 5 (r, g, b, alpha, radius * 8)
    base: tuple = (0, 0)
    radius: float = 5.5
    glow: float = 11.0
    art: str = ""

    def game_ms(self, t):
        """The record's clock at second *t* of the picture."""
        ms = self.marks
        if not ms:
            return int(t * 1000)
        i = max(0, bisect.bisect_right([m[0] for m in ms], t) - 1)
        if i + 1 < len(ms) and ms[i + 1][0] > ms[i][0]:
            (t0, a0), (t1, a1) = ms[i][:2], ms[i + 1][:2]
            return int(a0 + (a1 - a0) * (t - t0) / (t1 - t0))
        return int(ms[i][1] + (t - ms[i][0]) * 1000)


def read_spool(folder):
    import numpy as np
    try:
        with open(os.path.join(folder, "clip.json"), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        raise ClipError("The replay ended before the part to record was played.")
    screen = os.path.join(folder, "clip_screen.mkv")
    if not info.get("ok") or not os.path.exists(screen):
        raise ClipError("The replay could not be recorded: %s." % (info.get("why") or "it kept no picture"))
    sp = Spool(folder, int(info["fps"]), (info["w"], info["h"]), float(info["secs"]), info.get("marks") or [], screen)
    wav = os.path.join(folder, "clip_sound.wav")
    sp.sound = wav if info.get("sound") and os.path.exists(wav) else ""
    try:
        with open(os.path.join(folder, "clip_lamps.json"), encoding="utf-8") as f:
            lay = json.load(f)
        with open(os.path.join(folder, "clip_lamps.bin"), "rb") as f:
            raw = f.read()
    except (OSError, ValueError):
        return sp
    n = len(lay.get("names") or lay.get("lamps") or ())
    row = 4 + 5 * n
    ticks = len(raw) // row if n else 0
    if ticks:
        a = np.frombuffer(raw[:ticks * row], np.uint8).reshape(ticks, row)
        sp.times = a[:, :4].copy().view("<f4").ravel().tolist()
        sp.states = a[:, 4:].reshape(ticks, n, 5)
        sp.lamps = [tuple(p) for p in lay.get("lamps") or ()]
        if not sp.lamps:                    # a board's every output: only the lights this stretch lit are worth a place
            lit = sp.states[:, :, 3].any(axis=0)
            sp.states = sp.states[:, lit] if lit.any() else None
        sp.base = tuple(lay.get("base") or (0, 0))
        sp.radius, sp.glow = float(lay.get("radius") or 5.5), float(lay.get("glow") or 11)
        art = os.path.join(folder, lay["art"]) if lay.get("art") else ""
        sp.art = art if art and os.path.exists(art) else ""
    return sp


# --------------------------------------------------------------------------------------------------- the picture
def layout(size, base):
    """Where things go for a screen of *size* and a playfield of *base* (w, h; 0 without one):
    (screen box, playfield box or None, bar box), each x, y, w, h."""
    pf = None
    room = WIDTH - 2 * GAP
    if base and base[0] and base[1]:
        ph = HEIGHT - 2 * GAP
        pw = min(int(ph * base[0] / base[1]), WIDTH // 2)
        ph = int(pw * base[1] / base[0])
        pf = (WIDTH - GAP - pw, (HEIGHT - ph) // 2, pw, ph)
        room -= pw + GAP
    k = min(room / size[0], (HEIGHT - 3 * GAP - BAR) / size[1])
    w, h = int(size[0] * k) // 2 * 2, int(size[1] * k) // 2 * 2
    top = GAP
    bar_y = top + h + GAP
    return (GAP + (room - w) // 4 * 2, top, w, h), pf, (GAP, bar_y, room, HEIGHT - GAP - bar_y)


def _sprite(radius):
    """How bright a light is at each pixel around it, 0 to 1: a core and the glow around it."""
    import numpy as np
    r = max(2, int(round(radius)))
    y, x = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
    d = np.sqrt(x * x + y * y) / r
    glow = np.interp(d, [0, 0.45, 1.0], [0.9, 0.45, 0.0])
    core = np.clip((0.36 - d) / 0.06, 0, 1)
    return np.maximum(glow, core).astype(np.float32)[..., None]


class LightPanel:
    """The playfield with its lights, or a row of lights when nothing says where they are."""

    def __init__(self, spool, box, places=None):
        import numpy as np
        from PIL import Image, ImageOps
        self.np, self.box, self.states = np, box, spool.states
        _x, _y, w, h = box
        self.back = np.empty((h, w, 3), np.float32)
        self.back[:] = _PANEL
        k = 1.0
        if places is None:
            k = w / spool.base[0]
            places = [(px * k, py * k) for px, py in spool.lamps]
            if spool.art:
                art = Image.open(spool.art).convert("RGB").resize((w, h), Image.LANCZOS)
                if np.asarray(art.convert("L")).mean() > 140:       # line art on white: light lines on dark
                    art = ImageOps.invert(art)
                self.back += np.asarray(art, np.float32) * 0.38
        self.places, self.k = places, k
        self.scale = spool.glow * 1.6 / max(0.1, spool.radius)
        self.sprites = {}
        self.last, self.lit, self.pic = None, {}, self.back.astype(np.uint8)

    def _light(self, i, row):
        """Light *i* as *row* has it: the box it is painted in, how much of what is under it stays and what it adds.
        None when it is off or outside the panel."""
        r, g, b, a, rad = (int(v) for v in row)
        if not a or i >= len(self.places):
            return None
        np, (h, w) = self.np, self.back.shape[:2]
        size = max(3, int(round(max(8, rad) / 8.0 * self.scale * self.k)))
        sp = self.sprites.get(size)
        if sp is None:
            sp = self.sprites[size] = _sprite(size)
        s = sp.shape[0] // 2
        cx, cy = int(round(self.places[i][0])), int(round(self.places[i][1]))
        x0, x1, y0, y1 = max(0, cx - s), min(w, cx + s + 1), max(0, cy - s), min(h, cy + s + 1)
        if x0 >= x1 or y0 >= y1:
            return None
        m = sp[y0 - cy + s:y1 - cy + s, x0 - cx + s:x1 - cx + s] * (a / 255.0)
        return (x0, y0, x1, y1), 1 - 0.6 * m, m * np.array((r, g, b), np.float32)

    def draw(self, tick):
        """The panel at *tick*, in :attr:`pic`: only the patches round the lights that changed are painted again, a
        handful of the panel's lights from one picture to the next. True when any of it changed."""
        np, row = self.np, self.states[tick]
        if self.last is None:
            changed = np.nonzero(row[:, 3])[0]
        else:
            changed = np.nonzero((row != self.last).any(axis=1))[0]
        if not len(changed):
            self.last = row
            return False
        patches = []
        for i in changed:
            was, self.lit[i] = self.lit.get(i), self._light(i, row[i])
            for light in (was, self.lit[i]):
                if light is not None:
                    patches = _joined(patches, light[0])
        self.last = row
        on = [self.lit[i] for i in np.nonzero(row[:, 3])[0] if self.lit.get(i) is not None]
        for x0, y0, x1, y1 in patches:
            pic = self.back[y0:y1, x0:x1].copy()
            for (lx0, ly0, lx1, ly1), stays, adds in on:
                ax, ay, bx, by = max(x0, lx0), max(y0, ly0), min(x1, lx1), min(y1, ly1)
                if ax < bx and ay < by:
                    part = pic[ay - y0:by - y0, ax - x0:bx - x0]
                    cut = slice(ay - ly0, by - ly0), slice(ax - lx0, bx - lx0)
                    part *= stays[cut]
                    part += adds[cut]
            self.pic[y0:y1, x0:x1] = np.minimum(pic, 255, out=pic)
        return bool(patches)


def _joined(patches, box):
    """*patches* with *box* in it, those it touches made one with it, so nothing is painted twice."""
    x0, y0, x1, y1 = box
    apart = []
    for p in patches:
        if p[0] < x1 and x0 < p[2] and p[1] < y1 and y0 < p[3]:
            x0, y0, x1, y1 = min(x0, p[0]), min(y0, p[1]), max(x1, p[2]), max(y1, p[3])
        else:
            apart.append(p)
    return apart + [(x0, y0, x1, y1)] if len(apart) == len(patches) else _joined(apart, (x0, y0, x1, y1))


def grid(count, w, h):
    """Places for *count* lights in rows that fill *w* x *h*, in the order the boards name them."""
    if not count:
        return []
    cols = max(1, min(count, int(round((count * w / max(1, h)) ** 0.5))))
    rows = -(-count // cols)
    return [((i % cols + 0.5) * w / cols, (i // cols + 0.5) * h / rows) for i in range(count)]


def _clock(s):
    return "%d:%02d" % divmod(max(0, int(s)), 60)


class Bar:
    """What is written under the screen: the game, the player and the ball, the score, the time into the game."""

    def __init__(self, box, title, words, players):
        self.box, self.title, self.words, self.players = box, title, words, players
        self.last, self.pic, self.fonts = None, None, {}

    def _font(self, size, text):
        key = (size, "" if text.isascii() else text)
        if key not in self.fonts:
            self.fonts[key] = font(size, "" if text.isascii() else text)
        return self.fonts[key]

    def _fit(self, d, text, size, width):
        while size > 18 and d.textlength(text, font=self._font(size, text)) > width:
            size -= 4
        return self._font(size, text)

    def draw(self, player, ball, score, secs):
        import numpy as np
        from PIL import Image, ImageDraw
        now = (player, ball, score, int(secs))
        if now == self.last:
            return self.pic
        self.last = now
        _x, _y, w, h = self.box
        im = Image.new("RGB", (w, h), _BG)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), 18, fill=_PANEL)
        d.rounded_rectangle((0, 0, 9, h - 1), 4, fill=_ACCENT)
        pad, half = 40, int(w * 0.46)
        top, low = int(h * 0.33), int(h * 0.72)
        d.text((pad, top), self.title, font=self._fit(d, self.title, 46, half - pad), fill=_INK, anchor="lm")
        who = "%s %d" % (self.words["ball"], ball)
        if self.players > 1:
            who = "%s %d  ·  %s" % (self.words["player"], player, who)
        f = self._fit(d, who, 36, half - pad - 130)
        d.text((pad, low), who, font=f, fill=_ACCENT, anchor="lm")
        d.text((pad + d.textlength(who, font=f) + 28, low), _clock(secs), font=self._font(36, ""), fill=_MUTED,
               anchor="lm")
        text = "{:,}".format(score)
        d.text((w - pad, h // 2), text, font=self._fit(d, text, 104, w - half - pad), fill=_INK, anchor="rm")
        self.pic = np.asarray(im)
        return self.pic


def _level(src, dst):
    """*src*'s sound at a loudness that suits a video, faded at both ends. False when it is silent."""
    import numpy as np
    with wave.open(src, "rb") as w:
        ch, rate = w.getnchannels(), w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32).reshape(-1, ch) / 32768.0
    peak = float(np.abs(x).max()) if len(x) else 0.0
    if peak < 0.001:
        return False
    x = x * min(0.89 / peak, 6.0)
    n = min(len(x) // 4, int(0.4 * rate))
    if n:
        ramp = np.linspace(0, 1, n, dtype=np.float32)[:, None]
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    with wave.open(dst, "wb") as w:
        w.setnchannels(ch), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return True


def _even(box):
    """The smallest box around *box* with even places and sizes, which is all a video's colours can be cut at."""
    x, y, w, h = box
    x0, y0 = x // 2 * 2, y // 2 * 2
    return x0, y0, (x + w + 1) // 2 * 2 - x0, (y + h + 1) // 2 * 2 - y0


class Drawing:
    """The parts of the video that are drawn here, the lights and the bar. ffmpeg puts them beside the game's screen
    (:attr:`under`): the screen itself never comes through here, which is most of the time a video took (PAD-2709)."""

    def __init__(self, sp, board, title, words, start_ms):
        self.sp, self.board, self.start_ms = sp, board, start_ms
        placed = bool(sp.lamps and sp.base[0] and sp.states is not None)
        screen, pf, bar_box = layout(sp.size, sp.base if placed else None)
        self.panel = None
        if placed:
            self.panel = LightPanel(sp, pf)
        elif sp.states is not None:
            x, y, w, h = bar_box                        # nothing says where the lights are: rows of them by the score
            gw = int(w * 0.34)
            bar_box, pf = (x, y, w - gw - GAP, h), (x + w - gw, y, gw, h)
            self.panel = LightPanel(sp, pf, grid(sp.states.shape[1], gw, h))
            self.panel.k = min(1.0, (gw * h / max(1, sp.states.shape[1])) ** 0.5 / 2
                               / (sp.radius * self.panel.scale) * 1.3)
        self.bar = Bar(bar_box, title, words, board.players)
        self.total = int(sp.seconds * sp.fps)
        # the parts, one above the other in one picture: (its place in the video, how far down it is here)
        self.parts, down = [], 0
        for box in [_even(bar_box)] + ([_even(pf)] if self.panel else []):
            self.parts.append((box, down))
            down += box[3]
        self.size = max(p[0][2] for p in self.parts), down
        x, y, w, h = screen
        # every frame at its own time, one that is missing filled with the one before, and the last held to the sound's end
        # (copy: pad hands its frames on shared, and a second overlay cannot draw on those)
        graph = ("[1:v]fps=%g:start_time=0,tpad=stop_mode=clone:stop_duration=%d,"
                 "scale=%d:%d:flags=lanczos:in_color_matrix=bt709:out_color_matrix=bt709:out_range=tv,format=yuv420p,"
                 "pad=%d:%d:%d:%d:0x%02x%02x%02x,copy[on0];"
                 "[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,split=%d%s"
                 % ((sp.fps, HOLD_LAST_S if self.total else 0, w, h, WIDTH, HEIGHT, x, y) + _BG
                    + (len(self.parts), "".join("[all%d]" % i for i in range(len(self.parts))))))
        for i, ((x, y, w, h), down) in enumerate(self.parts):
            graph += (";[all%d]crop=%d:%d:0:%d[part%d];[on%d][part%d]overlay=%d:%d:shortest=1%s"
                      % (i, w, h, down, i, i, i, x, y, "[on%d]" % (i + 1) if i + 1 < len(self.parts) else "[v]"))
        self.under = (sp.screen, graph)

    def pictures(self):
        """The parts at every frame of the video, until ffmpeg has all it wants when the length is not known."""
        import numpy as np
        sp, tick, n = self.sp, 0, 0
        canvas = np.empty((self.size[1], self.size[0], 3), np.uint8)
        canvas[:] = _BG
        spots = []
        for (box, down), (x, y, w, h) in zip(self.parts, [self.bar.box] + ([self.panel.box] if self.panel else [])):
            spots.append(canvas[down + y - box[1]:down + y - box[1] + h, x - box[0]:x - box[0] + w])
        if self.panel is not None:
            spots[1][:] = self.panel.pic
            self.panel.pic = spots[1]                   # it paints in the picture itself
        had = None
        while not self.total or n < self.total:
            t = n / sp.fps
            if self.panel is not None:
                while tick + 1 < len(sp.times) and sp.times[tick + 1] <= t:
                    tick += 1
                self.panel.draw(tick)
            ms = sp.game_ms(t)
            pic = self.bar.draw(*self.board.at(ms), (ms - self.start_ms) / 1000.0)
            if pic is not had:
                spots[0][:] = had = pic
            yield canvas
            n += 1


#: the picture's last frame is held this long at most when it ends before the sound
HOLD_LAST_S = 5
#: what the bar says; the app hands its own language's
WORDS = {"ball": "Ball", "player": "Player"}


def compose(folder, game, out, title, words=None, cancel=None, progress=None, preview=""):
    """Draw the folder *folder* clipcap.py kept of a replay of *game* into the .mp4 *out*. *out* is only replaced by a
    finished video. *preview*: a folder for small pictures of it as it is made (video_paint.write_mp4). Returns
    {"seconds", "sound", "lights"}."""
    say = progress or (lambda frac: None)
    sp = read_spool(folder)
    total = max(1, int(sp.seconds * sp.fps))

    def each(i):
        if cancel is not None and cancel():
            raise Cancelled()
        if i >= 0 and i % 15 == 0:
            say(min(1.0, i / total))

    work = pad_temp.mkdtemp(prefix="pad_clip_")
    try:
        wav = os.path.join(work, "sound.wav")
        wav = wav if sp.sound and _level(sp.sound, wav) else ""
        d = Drawing(sp, board_of(folder, game), title, dict(WORDS, **(words or {})), game.start_ms)
        write_mp4(out, d.size, sp.fps, d.pictures(), wav, crf=19, each=each, under=d.under,
                  preview=preview)
    except PaintError as e:
        raise ClipError(str(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say(1.0)
    return {"seconds": sp.seconds, "sound": bool(wav), "lights": sp.states is not None}
