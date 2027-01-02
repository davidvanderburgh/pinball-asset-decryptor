"""Twitch chat votes on what happens in the game (PAD-2555).

Three parts, none of which knows the others:

* :class:`Chat` reads one channel's chat over Twitch's IRC server on a thread of its own. Reading needs no account
  (a ``justinfan`` guest). With a sign-in (core/twitch_account.py) the same connection can also post.
* :class:`Ballot` counts one vote: one vote for each viewer, their last one.
* :class:`Rounds` decides when a vote opens, with which choices, and what the machine is told. The machine's mode
  runtime (Stern's tools/spike2_emu/modes/sdk/pad_mode_runtime.c, "PAD-2555"; the other makers' tools/jjp_emu/pad_chat.h,
  tools/cgc_emu/cgc_chat.h and tools/spooky_emu/modes, PAD-2580) asks about once a second during a game:

  ``POST /chat``  ``{"game", "player", "ball", "in_play", "busy", "can": [["mode 0", "NAME"], ...]?, "done": {"id", "ok",
  "why"}?}``. ``can`` is what this machine can do, sent when it was asked for with ``"want": 1``. ``"zero": 1``
  is there while the player has no score to take from.

  The answer is ``{"id", "state", "left", "votes", "opts": [["NAME", votes], ...], "win", "do"?, "want"?}``. ``state`` is
  ``idle``, ``open``, ``won`` or ``none`` (nobody voted). ``do`` is what the machine does for this vote, once.

What a choice does is written ``<kind> <argument>``: ``mode <n>`` (a mode of ours on the card), ``stock <route> <n>`` (one of
the game's own), ``award <what>`` and ``handicap <what>``. The kinds here know no maker: a machine offers what it can do."""

import logging
import random
import re
import socket
import ssl
import threading
import time
from collections import OrderedDict, deque

from . import net

HOST, IRC_PORT = "irc.chat.twitch.tv", 6697
CHANNEL = re.compile(r"[a-z0-9_]{3,25}")
#: a vote: 1, !1, vote 1, !vote 1
VOTE = re.compile(r"!?(?:vote\s*)?([1-9])[\s.!]*", re.IGNORECASE)

#: what a machine can do besides modes, by the name it uses for it: the words on the machine's screen
EFFECTS = OrderedDict((
    ("award points", "10% MORE POINTS"), ("award save", "15 SECOND BALL SAVE"), ("award ball", "ADD A BALL"),
    ("award extra", "EXTRA BALL"),
    ("handicap points", "LOSE 10% OF THE SCORE"), ("handicap flippers", "CROSSED FLIPPERS"),
    ("handicap lights", "LIGHTS OUT")))
KINDS = ("mode", "stock", "award", "handicap")
#: ticked until the streamer says otherwise; the game's own modes and an extra ball are theirs to tick
OFF_AT_FIRST = ("stock", "award extra")
STOCK_ROUTES = ("wizard", "go", "rule", "block", "gmode")   # one mode on two routes takes the first
DO = re.compile(r"(?:mode \d{1,3}|stock (?:%s) \d{1,5}|%s)" % ("|".join(STOCK_ROUTES), "|".join(EFFECTS)))

SECONDS, GAPS, CHOICES = (15, 120), (30, 600), (2, 4)
MOST_CAN, NAME_CHARS = 96, 28
FIRST_AFTER = 15.0                                          # a game's first vote: the ball is on its way
SILENT = 10.0                                               # a machine this quiet is gone
SHOWN = 6.0                                                 # the result stays this long after the machine did it
DO_WITHIN = 45.0                                            # a machine that never says is not waited for
MOST_VOTERS = 200000

log = logging.getLogger(__name__)


def offered(mfr):
    """Whether *mfr*'s machines can take a vote (PAD-2580: every maker whose runtime sends the Score feed over the
    network). It asks where the scores go, so it needs a way back: the makers with remote access are those, and
    Pedretti (PAD-2736)."""
    # parity: a SAM machine's serial plug is wired to send only. Spike 1's return line carries names and handicaps, and
    # no vote yet
    from . import ssh_card                                  # the card tools: PAD in the tray does without (PAD-2776)
    return ssh_card.offered(mfr) or bool(getattr(getattr(mfr, "capabilities", None), "ped_feed", False))


#: what no game of a maker's can do (each runtime offers the rest by what its game has), left out of the page until a
#: game was played and the machine has said it itself
# parity: only a game's own runtime can cross the buttons (Stern, and some of Spooky's, AP's and DP's), and a Chicago
# Gaming or Pedretti remake's ROM has no call that serves a ball or gives an extra ball
LEFT_OUT = {"jjp": ("handicap flippers",), "pb": ("handicap flippers",), "bof": ("handicap flippers",),
            "cgc": ("award ball", "award extra", "handicap flippers"),
            "pedretti": ("award ball", "award extra", "handicap flippers")}


def effects(mfr):
    """``[(what, name)]``: the awards and handicaps *mfr*'s games may have."""
    out = LEFT_OUT.get(getattr(mfr, "key", ""), ())
    return [(do, name) for do, name in EFFECTS.items() if do not in out]


def channel_in(text):
    """The channel's name from what was typed: a name, ``@name`` or its page's address; '' when it is none."""
    text = (text or "").strip().lower()
    text = re.sub(r"^(?:https?://)?(?:www\.|m\.)?twitch\.tv/", "", text)
    text = re.split(r"[/?#]", text)[0].lstrip("@#")
    return text if CHANNEL.fullmatch(text) else ""


def screen_name(text):
    """*text* as the machine's screen writes a choice."""
    text = "".join(c if c.isprintable() else " " for c in str(text or ""))
    return " ".join(text.split()).upper()[:NAME_CHARS].strip()


def choices_in(can):
    """What a machine says it can do, checked: ``[(do, NAME)]``, each name once."""
    found = []
    for one in can[:MOST_CAN * 2] if isinstance(can, list) else ():
        if not isinstance(one, list) or not one or not isinstance(one[0], str) or not DO.fullmatch(one[0]):
            continue
        name = EFFECTS.get(one[0]) or screen_name(one[1] if len(one) > 1 and isinstance(one[1], str) else "")
        if name:
            found.append((one[0], name))

    def rank(one):
        kind, _, rest = one[0].partition(" ")
        return KINDS.index(kind), STOCK_ROUTES.index(rest.split()[0]) if kind == "stock" else 0
    out, names = [], set()
    for do, name in sorted(found, key=rank):
        key = re.sub(r"[^A-Z0-9]", "", name) or name
        if key not in names:
            names.add(key)
            out.append((do, name))
    return out[:MOST_CAN]


def on_at_first(do):
    return do.split()[0] not in OFF_AT_FIRST and do not in OFF_AT_FIRST


def key_of(do, name):
    """What a tick is kept under. A mode's number changes with the card, so it goes by its name."""
    kind = do.split()[0]
    return "%s:%s" % (kind, name) if kind in ("mode", "stock") else do


# ------------------------------------------------------------------------------------------------ Twitch's chat

def parse(line):
    """One IRC line: ``(tags, nick, command, params)``."""
    tags, nick = {}, ""
    if line.startswith("@"):
        head, _, line = line[1:].partition(" ")
        tags = dict(t.partition("=")[::2] for t in head.split(";"))
        line = line.lstrip(" ")
    if line.startswith(":"):
        head, _, line = line[1:].partition(" ")
        nick = head.partition("!")[0]
        line = line.lstrip(" ")
    line, colon, last = line.partition(" :")
    params = line.split()
    if colon:
        params.append(last)
    return tags, nick, params[0].upper() if params else "", params[1:]


def vote_in(text):
    """The choice a chat line votes for, 1-9, or 0."""
    # a chat app adds an invisible character to a line sent twice
    text = "".join(c for c in text if c.isprintable() and not 0xE0000 <= ord(c) <= 0xE0FFF and c != "\u034f")
    got = VOTE.fullmatch(text.strip())
    return int(got.group(1)) if got else 0


class Refused(Exception):
    """Twitch refused the sign-in."""


class Chat(threading.Thread):
    """Reads *channel* until :meth:`stop`. *on_vote(voter, choice)* and *on_state(state)* are called on this thread;
    *state* is ``connecting``, ``on``, ``missing`` (no such channel) or ``lost``. *account()* gives ``(login, token)`` to
    post with, or None; *on_refused()* is asked when Twitch refuses it: True when it was
    renewed, else the chat is read as a guest."""

    WAIT, QUIET, JOIN = 10.0, 330.0, 15.0
    FIRST_RETRY, LAST_RETRY = 2.0, 60.0
    PER_30_S = 18                                           # Twitch allows 20

    def __init__(self, channel, on_vote, on_state, account=None, on_refused=None, server=(HOST, IRC_PORT), tls=True):
        super().__init__(daemon=True, name="pad-twitch-chat")
        self.channel, self.on_vote, self.on_state = channel, on_vote, on_state
        self.account, self.on_refused = account or (lambda: None), on_refused or (lambda: False)
        self.server, self.tls = server, tls
        self.lines = 0                                      # chat lines read, for the page
        self.posting = False
        self._guest = False
        self._stop_now = threading.Event()
        self._sock, self._sent, self._to_say = None, [], deque(maxlen=8)

    def stop(self):
        self._stop_now.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def again(self):
        """Connect afresh: signed in or out."""
        self._guest = False
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def run(self):
        wait, refused = self.FIRST_RETRY, float("-inf")
        while not self._stop_now.is_set():
            self.on_state("connecting")
            joined, state = False, "lost"
            try:
                joined = self._read()
            except Refused:
                # renewed: once more with the new one, but never in a circle
                self._guest = not self.on_refused() or time.monotonic() - refused < self.LAST_RETRY
                refused = time.monotonic()
                continue
            except LookupError:
                state = "missing"
            except (OSError, ValueError) as e:
                log.info("Twitch chat: %s", type(e).__name__)
            finally:
                self.posting, sock, self._sock = False, self._sock, None
                if sock is not None:
                    sock.close()
            if self._stop_now.is_set():
                return
            wait = self.FIRST_RETRY if joined else wait
            self.on_state(state)
            self._stop_now.wait(self.LAST_RETRY if state == "missing" else wait)
            wait = min(wait * 2, self.LAST_RETRY)

    def _connect(self):
        sock = socket.create_connection(self.server, self.WAIT)
        if self.tls:
            try:
                sock = net.tls_context().wrap_socket(sock, server_hostname=self.server[0])
            except BaseException:
                sock.close()
                raise
        return sock

    def _read(self):
        """One connection, until it ends; whether the channel was joined."""
        who = None if self._guest else self.account()
        self._sock = sock = self._connect()
        if self._stop_now.is_set():
            return False
        nick, password = (who[0], "oauth:" + who[1]) if who else ("justinfan%d" % random.randint(10000, 99999), "SCHMOOPIIE")
        self._send("CAP REQ :twitch.tv/tags twitch.tv/commands\r\nPASS %s\r\nNICK %s\r\nJOIN #%s\r\n"
                   % (password, nick, self.channel))
        sock.settimeout(1.0)
        self._to_say.clear()
        begun = heard = time.monotonic()
        asked = joined = False
        held = b""
        while not self._stop_now.is_set():
            try:
                got = sock.recv(16384)
                if not got:
                    return joined
            except (socket.timeout, ssl.SSLWantReadError):
                got = b""
            now = time.monotonic()
            if got:
                heard, asked = now, False
            elif now - heard > self.QUIET + self.WAIT:
                return joined
            elif now - heard > self.QUIET and not asked:
                asked = True
                self._send("PING :pad\r\n")
            if not joined and now - begun > self.JOIN:
                raise LookupError(self.channel)
            self._post(now)
            held += got
            *lines, held = held.split(b"\r\n")
            if len(held) > 65536:
                raise ValueError("a line without an end")
            for raw in lines:
                tags, nick, command, params = parse(raw.decode("utf-8", "replace"))
                if command == "PING":
                    self._send("PONG :%s\r\n" % (params[-1] if params else "tmi.twitch.tv"))
                elif command == "RECONNECT":
                    return joined
                elif command == "NOTICE" and who and params and re.search(
                        r"login authentication failed|improperly formatted auth|login unsuccessful", params[-1], re.I):
                    raise Refused()
                elif command == "ROOMSTATE" and not joined:
                    joined, self.posting = True, bool(who)
                    self.on_state("on")
                elif command == "PRIVMSG" and len(params) >= 2:
                    self.lines += 1
                    choice = vote_in(params[-1])
                    if choice:
                        self.on_vote(tags.get("user-id") or nick, choice)
        return joined

    def _send(self, text):
        """Only ever on this thread: a TLS connection is not for two at once."""
        self._sock.settimeout(self.WAIT)
        self._sock.sendall(text.encode("utf-8"))
        self._sock.settimeout(1.0)

    def say(self, text):
        """Post *text* in the chat, within the second. Nothing without a sign-in."""
        if self.posting:
            self._to_say.append(" ".join(text.split())[:450])

    def _post(self, now):
        while self._to_say:
            self._sent = [t for t in self._sent if now - t < 30]
            if len(self._sent) >= self.PER_30_S:
                return
            self._sent.append(now)
            self._send("PRIVMSG #%s :%s\r\n" % (self.channel, self._to_say.popleft()))


# ------------------------------------------------------------------------------------------------ one vote

class Ballot:
    """One vote over *options*, ``[(do, NAME)]``."""

    def __init__(self, options):
        self.options, self.votes = list(options), {}

    def vote(self, voter, choice):
        if not 1 <= choice <= len(self.options) or (voter not in self.votes and len(self.votes) >= MOST_VOTERS):
            return False
        self.votes[voter] = choice - 1
        return True

    def counts(self):
        out = [0] * len(self.options)
        for one in list(self.votes.values()):
            out[one] += 1
        return out

    def leaders(self):
        """The choices with the most votes: more than one on a tie, none when nobody voted."""
        counts = self.counts()
        most = max(counts, default=0)
        return [i for i, n in enumerate(counts) if n == most] if most else []

    def winner(self, rng=random):
        """The choice with the most votes, one of the leaders at random on a tie, None when nobody voted."""
        first = self.leaders()
        return rng.choice(first) if first else None


# ------------------------------------------------------------------------------------------------ when, and what

class Rounds:
    """The votes of one game after another. Any thread may call it. *settings()* gives ``{"seconds", "gap", "choices",
    "ticks", "auto", "open"}``: *ticks* is ``{key_of(...): bool}``, without *auto* only the button opens a vote, and
    without *open* (nobody could vote: the chat is not connected) nothing does. *said(what, **facts)* is told ``open``, ``won`` and ``none``."""

    def __init__(self, settings, said=None, clock=time.monotonic, rng=random):
        self.settings, self.said = settings, said or (lambda what, **facts: None)
        self.clock, self.rng = clock, rng
        self.lock = threading.RLock()
        self.next_id = int(time.time()) % (1 << 30)         # the machine remembers the last one across a restart of the app
        self.source, self.heard = None, 0.0
        self.can, self.can_from, self.game = [], None, ""
        self.last_key, self.results = "", []
        self._idle()

    def _idle(self):
        self.state, self.ballot, self.id = "idle", None, 0
        self.until, self.win, self.win_do, self.done = 0.0, None, "", None
        self.opens, self.asked = None, False
        self.seconds, self.tied = 0, []                     # how long this vote is open; the choices (1 on) a draw decided between

    def _machine(self, source, now):
        """Whether *source* is the machine that is played: one at a time."""
        if self.source is not None and source != self.source and now - self.heard <= SILENT:
            return False
        if source != self.source:
            self._idle()
            self.source = source
        self.heard = now
        return True

    def tick(self):
        """Time passed: a machine that went quiet is let go. Whether something changed."""
        with self.lock:
            if self.source is not None and self.clock() - self.heard > SILENT:
                self.source = None
                self._idle()
                return True
            return False

    def stop(self):
        with self.lock:
            self.source = None
            self._idle()

    def playing(self):
        with self.lock:
            return self.source is not None

    def offered(self):
        """The ticked choices of the machine heard last."""
        ticks = self.settings().get("ticks") or {}
        return [(do, name) for do, name in self.can if ticks.get(key_of(do, name), on_at_first(do))]

    def _pick(self, most, zero=False):
        """*most* choices at random: at least one mode when there is one, and not the last winner if others do. With *zero*
        the player has no score yet, so none that takes some of it."""
        pool = [o for o in self.offered() if not (zero and o[0] == "handicap points")]
        fresh = [o for o in pool if key_of(*o) != self.last_key]
        pool = fresh if len(fresh) >= CHOICES[0] else pool
        if len(pool) < CHOICES[0]:
            return []
        out = self.rng.sample(pool, min(most, len(pool)))
        modes = [o for o in pool if o[0].split()[0] in ("mode", "stock")]
        if modes and not any(o in modes for o in out):
            out[0] = self.rng.choice(modes)
        return sorted(out, key=lambda o: KINDS.index(o[0].split()[0]))

    def start_now(self):
        """The streamer's button: '' when a vote opens at the machine's next word, else why not."""
        with self.lock:
            if self.source is None:
                return "game"
            if self.state != "idle":
                return "open"
            if self.can and len(self.offered()) < CHOICES[0]:
                return "choices"
            self.asked = True
            return ""

    def vote(self, voter, choice):
        with self.lock:
            return self.state == "open" and self.clock() < self.until and self.ballot.vote(voter, choice)

    def machine(self, source, doc):
        """What the machine at *source* says, and its answer; None when *doc* is not a machine's."""
        if not isinstance(doc, dict) or not isinstance(doc.get("game"), str):
            return None
        said = []
        with self.lock:
            now = self.clock()
            if not self._machine(source, now):
                return {"id": 0, "state": "idle"}
            if isinstance(doc.get("can"), list):
                self.can, self.can_from, self.game = choices_in(doc["can"]), source, screen_name(doc["game"])
            if not doc.get("in_play"):
                self._idle()
                if doc.get("over"):
                    self.source = None
                return {"id": 0, "state": "idle"}
            self._step(now, doc, said)
            out = self._answer(now)
            if self.can_from != source or screen_name(doc["game"]) != self.game:
                out["want"] = 1
        for what, facts in said:
            self.said(what, **facts)
        return out

    def _step(self, now, doc, said):
        kept = self.settings()
        done = doc.get("done")
        if self.state == "won" and self.done is None and isinstance(done, dict) and done.get("id") == self.id:
            self.done = bool(done.get("ok")), str(done.get("why") or "")[:120]
            self.until = now + SHOWN
            self.results[-1].update(ok=self.done[0], why=self.done[1])
            said.append(("done", dict(self.results[-1])))
        if self.state in ("won", "none") and now >= self.until:
            if self.state == "won" and self.done is None:
                self.results[-1].update(ok=False, why="")
                said.append(("done", dict(self.results[-1])))
            self._idle()
            self.opens = now + kept["gap"]
        if self.state == "idle":
            if self.opens is None:
                self.opens = now + FIRST_AFTER
            if self.can and not doc.get("busy") and kept.get("open", True) and (
                    self.asked or kept.get("auto", True) and now >= self.opens):
                options = self._pick(kept["choices"], bool(doc.get("zero")))
                if options:
                    self.asked = False
                    self.next_id += 1
                    self.id, self.state, self.ballot = self.next_id, "open", Ballot(options)
                    self.seconds, self.until = kept["seconds"], now + kept["seconds"]
                    said.append(("open", {"names": [name for _do, name in options], "seconds": kept["seconds"]}))
        elif self.state == "open" and now >= self.until:
            first = self.ballot.leaders()
            self.win = self.ballot.winner(self.rng)
            if self.win is None:
                self.state, self.until = "none", now + SHOWN
                said.append(("none", {}))
                self.results = (self.results + [dict(name="", votes=0, ok=None, why="", tied=[])])[-8:]
            else:
                self.win_do, name = self.ballot.options[self.win]
                self.state, self.until, self.last_key = "won", now + DO_WITHIN, key_of(self.win_do, name)
                votes = self.ballot.counts()[self.win]
                self.tied = [i + 1 for i in first] if len(first) > 1 else []
                self.results = (self.results + [dict(name=name, votes=votes, ok=None, why="", tied=[
                    self.ballot.options[i - 1][1] for i in self.tied if i != self.win + 1])])[-8:]
                said.append(("won", {"name": name, "votes": votes}))

    def _answer(self, now):
        out = {"id": self.id, "state": self.state}
        if self.ballot is not None:
            counts = self.ballot.counts()
            out.update(left=max(0, int(self.until - now + 0.999)) if self.state == "open" else 0, votes=sum(counts),
                       opts=[[name, n] for (_do, name), n in zip(self.ballot.options, counts)])
        if self.state == "won":
            out["win"] = self.win + 1
            if self.done is None:
                out["do"] = self.win_do
        return out

    def view(self):
        """What the app's page draws: the machine's answer (its keys are read by every machine's own code, so what only the
        page needs is added here) with the vote's length, the time left to the millisecond and how a tie was settled."""
        with self.lock:
            now = self.clock()
            out = dict(self._answer(now), game=self.game, playing=self.source is not None,
                       results=[dict(r) for r in reversed(self.results)], seconds=self.seconds, tied=list(self.tied),
                       left_ms=max(0, int(1000 * (self.until - now))) if self.state == "open" else 0)
            out["next"] = max(0, int(self.opens - now + 0.999)) if self.state == "idle" and self.source and self.opens else 0
            return out
