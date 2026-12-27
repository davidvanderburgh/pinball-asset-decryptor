"""Signing in to Twitch, so the app can post in the streamer's chat (PAD-2555). Votes are read without it.

Twitch's device code sign-in: the app asks for a short code, the streamer types it at twitch.tv/activate, and the app
asks until that is done. It needs a client id and no secret. The id is one the streamer made for a "Public" app at
dev.twitch.tv; :data:`CLIENT_ID` is where one of PAD's own would go, and then nobody has to make one.

A refresh token works once, so the new one is kept (*keep*) before it is used. Nothing here writes a token to a log."""

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import net

CLIENT_ID = ""
SERVICE = "https://id.twitch.tv/oauth2"
SCOPES = "chat:read chat:edit"
WHERE = "https://www.twitch.tv/activate"
VALID_FOR = 3600                                            # Twitch asks for a check every hour
TOKEN = re.compile(r"[A-Za-z0-9_-]{10,200}")
CLIENT = re.compile(r"[a-z0-9]{20,40}")


class SignInError(Exception):
    """Why it did not work, in words for the page."""


class NoAnswer(SignInError):
    """Twitch could not be reached: the sign-in kept may still be good."""


NOT_REACHED = "Twitch did not answer. Check this computer's internet connection."
BAD_CLIENT = "Twitch does not know that client ID. Copy it again from dev.twitch.tv, and check the app there is of the type Public."
TOO_LATE = "The code ran out before it was typed in. Sign in again for a new one."
ODD = "Twitch gave an answer the app does not understand."


def _ask(url, form=None, headers=None, timeout=15):
    """``(status, doc)``."""
    data = urllib.parse.urlencode(form).encode("ascii") if form is not None else None
    req = urllib.request.Request(url, data, {"User-Agent": "PAD", **(headers or {})})
    try:
        with net.urlopen(req, timeout) as answer:
            status, body = answer.status, answer.read(65536)
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read(65536)
    except (OSError, ValueError) as e:
        raise NoAnswer(NOT_REACHED) from e
    try:
        doc = json.loads(body)
    except (ValueError, RecursionError):
        doc = {}
    if status >= 500:
        raise NoAnswer(NOT_REACHED)
    return status, doc if isinstance(doc, dict) else {}


def _tokens(doc):
    access, refresh = doc.get("access_token"), doc.get("refresh_token")
    if not all(isinstance(t, str) and TOKEN.fullmatch(t) for t in (access, refresh)):
        raise SignInError(ODD)
    return {"access": access, "refresh": refresh}


def ask_code(client, service=SERVICE):
    """A new code: ``{"code", "where", "device", "every", "until"}``."""
    status, doc = _ask(service + "/device", {"client_id": client, "scopes": SCOPES})
    if status != 200:
        raise SignInError(BAD_CLIENT)
    code, device, where = doc.get("user_code"), doc.get("device_code"), doc.get("verification_uri")
    if not (isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9-]{4,16}", code) and isinstance(device, str) and device):
        raise SignInError(ODD)
    if not (isinstance(where, str) and re.match(r"https://(www\.)?twitch\.tv/", where)):
        where = WHERE
    try:
        every, lasts = max(1, int(doc.get("interval", 5))), int(doc.get("expires_in", 1800))
    except (TypeError, ValueError):
        every, lasts = 5, 1800
    return {"code": code, "where": where, "device": device, "every": every, "until": time.monotonic() + lasts}


def wait_for(client, asked, stopped, service=SERVICE):
    """Ask until the code was typed in: the tokens, or None once *stopped* (an Event) is set."""
    while not stopped.wait(asked["every"]):
        if time.monotonic() > asked["until"]:
            raise SignInError(TOO_LATE)
        try:
            status, doc = _ask(service + "/token", {
                "client_id": client, "scopes": SCOPES, "device_code": asked["device"],
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        except NoAnswer:
            continue
        if status == 200:
            return _tokens(doc)
        why = str(doc.get("message") or "").lower()
        if "slow_down" in why:
            asked["every"] += 5
        elif "authorization_pending" not in why:
            raise SignInError(TOO_LATE)
    return None


class Account:
    """The streamer's sign-in. *kept* is ``{"access", "refresh", "login"}`` or {}; *keep(kept)* writes a new one."""

    def __init__(self, client, kept, keep, service=SERVICE):
        self.client, self.kept, self.keep, self.service = client, dict(kept or {}), keep, service
        self.lock = threading.Lock()
        self.checked = float("-inf")

    @property
    def login(self):
        return self.kept.get("login") or ""

    def take(self, tokens):
        """The tokens of a sign-in just made: whose they are is asked once."""
        with self.lock:
            self.kept = dict(tokens)
            self.keep(dict(self.kept))
            if not self._valid():
                raise SignInError(ODD)

    def _valid(self):
        status, doc = _ask(self.service + "/validate", headers={"Authorization": "OAuth " + self.kept["access"]})
        login = doc.get("login")
        if status != 200 or not isinstance(login, str) or not re.fullmatch(r"[a-z0-9_]{1,25}", login):
            return False
        self.checked = time.monotonic()
        if login != self.kept.get("login"):
            self.kept["login"] = login
            self.keep(dict(self.kept))
        return True

    def _refresh(self):
        status, doc = _ask(self.service + "/token", {
            "client_id": self.client, "grant_type": "refresh_token", "refresh_token": self.kept["refresh"]})
        if status != 200:
            return False
        self.kept.update(_tokens(doc))
        self.keep(dict(self.kept))                          # the old one is dead from here on
        return self._valid()

    def ready(self, afresh=False):
        """``(login, token)``, checked within the hour and renewed when it ran out; None when signed out. A sign-in Twitch
        no longer takes is forgotten. Raises :class:`NoAnswer` when Twitch cannot be asked."""
        with self.lock:
            if not self.kept.get("access"):
                return None
            if afresh or time.monotonic() - self.checked > VALID_FOR:
                if not (not afresh and self._valid()) and not self._refresh():
                    self.kept = {}
                    self.keep({})
                    return None
            return self.kept["login"], self.kept["access"]

    def forget(self):
        """Sign out, here and at Twitch."""
        with self.lock:
            token, self.kept = self.kept.get("access"), {}
            self.keep({})
        if token:
            try:
                _ask(self.service + "/revoke", {"client_id": self.client, "token": token})
            except NoAnswer:
                pass
