"""Twitch chat votes' side in the app (PAD-2555): on or off, the channel, what chat may pick, the optional sign-in, and
the chat reader itself. core/twitch_votes.py counts the votes and decides what the machine is told.

phone_host.py owns one of these: the machine asks the same server its scores go to. :meth:`asked` and :meth:`ticked` are
called on the server's threads, the chat reader and the sign-in have their own, everything else runs on the UI loop."""

import json
import logging
import os
import threading
import time

from ..core import config, desktop, twitch_account, twitch_votes
from ..core.atomic_file import write_json_atomic

NUMBERS = {"seconds": (twitch_votes.SECONDS, 30), "gap": (twitch_votes.GAPS, 90), "choices": (twitch_votes.CHOICES, 3)}
MOST_GAMES = 24

WHY_NOT = {"game": "Start a game on the machine first.",
           "open": "Chat is voting already.",
           "choices": "Tick two or more things chat can pick."}
SIGNED_OUT = "Twitch no longer takes this sign-in. Sign in again to post in your chat."

log = logging.getLogger(__name__)


def settings_path():
    """A file of its own, not settings.json: it holds the sign-in."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "twitch_votes.json")


def _number(kind, value):
    (low, high), usual = NUMBERS[kind]
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError, OverflowError):
        return usual


def _load():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError, RecursionError):
        got = {}
    got = got if isinstance(got, dict) else {}
    ticks, games, account, client = (got.get(k) for k in ("ticks", "games", "account", "client"))
    signed = isinstance(account, dict) and all(isinstance(account.get(k), str) for k in ("access", "refresh", "login"))
    channel = got.get("channel")
    return {"on": got.get("on") is True, "auto": got.get("auto") is not False,
            "channel": twitch_votes.channel_in(channel) if isinstance(channel, str) else "",
            **{k: _number(k, got.get(k)) for k in NUMBERS},
            "ticks": {k: v for k, v in ticks.items() if isinstance(v, bool)} if isinstance(ticks, dict) else {},
            "games": {g: [list(o) for o in twitch_votes.choices_in(can)] for g, can in list(games.items())[-MOST_GAMES:]}
            if isinstance(games, dict) else {},
            "client": client if isinstance(client, str) and twitch_account.CLIENT.fullmatch(client) else "",
            "account": {k: account[k] for k in ("access", "refresh", "login")} if signed else {}}


class TwitchHost:
    server, tls, service = (twitch_votes.HOST, twitch_votes.IRC_PORT), True, twitch_account.SERVICE     # the tests' own

    def __init__(self, net, phone):
        self.net, self.phone = net, phone
        self.kept = _load()
        self.rounds = twitch_votes.Rounds(self._settings, self._said)
        self.chat, self.chat_state = None, ""
        self.account = self._account()
        self._signing, self._code, self._sign_why = None, None, ""
        self._note, self._changed, self._checking = "", threading.Event(), False
        self._file = threading.Lock()
        if self.on:
            net.ctx.loop.after(1000, self._listen)          # it was on when the app closed

    @property
    def on(self):
        return self.kept["on"]

    def _account(self):
        return twitch_account.Account(self._client(), self.kept["account"], self._keep_account, self.service)

    def _client(self):
        return twitch_account.CLIENT_ID or self.kept["client"]

    def _settings(self):
        """Any thread: what :class:`twitch_votes.Rounds` goes by."""
        return dict(self.kept, open=self.chat_state == "on")

    def _save(self):
        if self.phone.gone:                                 # the files are another program's now (PAD-2776)
            return
        path = settings_path()
        with self._file:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                write_json_atomic(path, self.kept)
            except OSError as e:
                self.net.log("The Twitch chat settings could not be saved: %s" % e, "error")

    def _keep_account(self, account):
        """Any thread: a refresh token works once, so the new one is on the disk before anything uses it."""
        self._put(account=account)
        self._save()
        self._changed.set()

    # -------------------------------------------------------------------------------- the chat
    def _listen(self):
        """The reader for the channel as it is now, or none."""
        if self.chat is not None:
            self.chat.stop()
            self.chat = None
        self.chat_state = ""
        if self.phone.gone:
            return
        if self.on and self.kept["channel"]:
            chat = twitch_votes.Chat(self.kept["channel"], self.rounds.vote, lambda state: self._heard(chat, state),
                                     self._signed_in, self._refused, self.server, self.tls)
            self.chat, self.chat_state = chat, "connecting"
            chat.start()
        else:
            self.rounds.stop()

    def stop(self):
        """The pages go on in another program: its own reader takes the votes (PAD-2776)."""
        chat, self.chat = self.chat, None
        if chat is not None:
            chat.stop()

    def _heard(self, chat, state):
        if chat is self.chat:
            self.chat_state = state
            self._changed.set()

    def _signed_in(self):
        """On the reader's thread: who posts, or None to read as a guest."""
        try:
            return self.account.ready()
        except twitch_account.SignInError:
            return None

    def _refused(self):
        try:
            again = self.account.ready(afresh=True)
        except twitch_account.SignInError:
            again = None
        if not again:
            self._sign_why = SIGNED_OUT
        self._changed.set()
        return bool(again)

    def _said(self, what, **facts):
        """A vote opened or ended: post it, when there is a sign-in."""
        chat = self.chat
        if chat is not None and what == "open":
            chat.say("Vote now, %d seconds! %s. Type the number." % (
                facts["seconds"], ", ".join("%d %s" % (i + 1, n) for i, n in enumerate(facts["names"]))))
        elif chat is not None and what == "won":
            chat.say("Chat picked %s with %d vote%s." % (facts["name"], facts["votes"], "" if facts["votes"] == 1 else "s"))
        self._changed.set()

    # -------------------------------------------------------------------------------- the machine
    def asked(self, address, doc):
        told = self.rounds.machine(address, doc)
        if told is not None and isinstance(doc.get("can"), list):
            game, can = self.rounds.game, [list(o) for o in self.rounds.can]
            if game and self.kept["games"].get(game) != can:
                self.net.ctx.loop.post(self._keep_game, game, can)
        return told

    def _keep_game(self, game, can):
        games = {g: c for g, c in self.kept["games"].items() if g != game}
        games[game] = can
        self._put(games=dict(list(games.items())[-MOST_GAMES:]))
        self._save()
        self.publish()

    def ticked(self):
        if not self._checking and self.on and self.account.login and time.monotonic() - self.account.checked > twitch_account.VALID_FOR:
            self._checking = True
            threading.Thread(target=self._check, daemon=True, name="pad-twitch-check").start()

    def _check(self):
        """Once an hour, as Twitch asks: whether the sign-in still holds."""
        try:
            if self.account.ready() is None:
                self._sign_why = SIGNED_OUT
        except twitch_account.SignInError:
            self.account.checked = time.monotonic() - twitch_account.VALID_FOR + 60
        finally:
            self._checking = False
            self._changed.set()

    def tick(self):
        """Once a second on the UI loop, while the server runs."""
        if self.rounds.tick() or self._changed.is_set() or self.rounds.playing():
            self._changed.clear()
            self.publish()

    # -------------------------------------------------------------------------------- the page
    def publish(self):
        view = self.rounds.view()
        game = view["game"] or next(reversed(self.kept["games"]), "")
        can = self.rounds.can if view["game"] else self.kept["games"].get(game) or twitch_votes.effects(self.net.mfr)
        ticks = self.kept["ticks"]
        offers = [dict(key=k, kind=do.split()[0], name=name, do=do, on=ticks.get(k, twitch_votes.on_at_first(do)))
                  for do, name in can for k in (twitch_votes.key_of(do, name),)]
        code = self._code
        self.net.set(twitch=dict(
            {k: self.kept[k] for k in ("on", "auto", "channel", *NUMBERS)}, state=self.chat_state,
            lines=self.chat.lines if self.chat is not None else 0, vote=view, game=game, offers=offers, note=self._note,
            login=self.account.login, client=self.kept["client"], own_client=not twitch_account.CLIENT_ID,
            signing=self._signing is not None, code=dict(code=code["code"], where=code["where"]) if code else None,
            sign_why=self._sign_why, why=self.phone.trouble() if self.on else ""))

    def do(self, what, *args):
        if what not in DOES:
            return False
        self._note = ""
        done = DOES[what](self, *args) is not False
        self._save()
        self.publish()
        return done

    def _put(self, **kept):
        with self._file:
            self.kept = dict(self.kept, **kept)             # replaced whole: the server's threads read it

    def _turn(self, on):
        self._put(on=bool(on))
        self._listen()
        self.phone.on_or_off()
        if on:
            self.phone.shown()

    def _channel(self, text):
        channel = twitch_votes.channel_in(text)
        if text and str(text).strip() and not channel:
            self._note = "That is not a channel name. Type it as it is in the address of your Twitch page."
            return False
        if channel != self.kept["channel"]:
            self._put(channel=channel)
            self._listen()

    def _set(self, kind, value):
        if kind == "auto":
            self._put(auto=bool(value))
        elif kind in NUMBERS:
            self._put(**{kind: _number(kind, value)})
        else:
            return False

    def _tick_one(self, key, on):
        if not isinstance(key, str) or len(key) > 80:
            return False
        self._put(ticks=dict(self.kept["ticks"], **{key: bool(on)}))

    def _vote_now(self):
        why = self.rounds.start_now()
        self._note = WHY_NOT.get(why, "")
        return not why

    # ---- the sign-in
    def _set_client(self, text):
        text = (text or "").strip()
        if text and not twitch_account.CLIENT.fullmatch(text):
            self._sign_why = "That is not a client ID. It is about 30 small letters and digits."
            return False
        self._sign_why = ""
        if text != self.kept["client"]:
            self._sign_out()
            self._put(client=text)
            self.account = self._account()

    def _sign_in(self):
        client = self._client()
        if not client or self._signing is not None:
            return False
        self._sign_why, self._signing = "", threading.Event()
        threading.Thread(target=self._signs_in, args=(client, self._signing), daemon=True, name="pad-twitch-sign-in").start()

    def _signs_in(self, client, stopped):
        why, tokens = "", None
        try:
            code = twitch_account.ask_code(client, self.service)
            if not stopped.is_set():
                self.net.ctx.loop.post(self._show_code, code, stopped)
                tokens = twitch_account.wait_for(client, code, stopped, self.service)
            if tokens:
                self.account.take(tokens)
        except twitch_account.SignInError as e:
            why = str(e)
        self.net.ctx.loop.post(self._signed, stopped, why, bool(tokens and not why))

    def _show_code(self, code, stopped):
        if self._signing is stopped:
            self._code = code
            self.publish()

    def _signed(self, stopped, why, done):
        if self._signing is not stopped:
            return
        self._signing = self._code = None
        self._sign_why = why
        if done and self.chat is not None:
            self.chat.again()                               # the same channel, now as somebody who can post
        self.publish()

    def _cancel(self):
        if self._signing is not None:
            self._signing.set()
        self._signing = self._code = None

    def _open_twitch(self):
        if self._code:
            threading.Thread(target=desktop.open_url, args=(self._code["where"],), daemon=True).start()

    def _open_console(self):
        threading.Thread(target=desktop.open_url, args=("https://dev.twitch.tv/console/apps/create",), daemon=True).start()

    def _copy(self):
        if self._code:
            self.net.ctx.bus.publish("clipboard", text=self._code["code"])

    def _sign_out(self):
        self._cancel()
        self._sign_why = ""
        if self.account.login:
            account = self.account
            self._put(account={})
            self.account = self._account()
            threading.Thread(target=account.forget, daemon=True, name="pad-twitch-sign-out").start()
            if self.chat is not None:
                self.chat.again()


DOES = {"turn": TwitchHost._turn, "channel": TwitchHost._channel, "set": TwitchHost._set, "tick": TwitchHost._tick_one,
        "vote_now": TwitchHost._vote_now, "client": TwitchHost._set_client, "sign_in": TwitchHost._sign_in,
        "cancel": TwitchHost._cancel, "sign_out": TwitchHost._sign_out, "open_twitch": TwitchHost._open_twitch,
        "open_console": TwitchHost._open_console, "copy": TwitchHost._copy}
