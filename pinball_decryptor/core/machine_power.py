"""Power for a machine on a smart plug (PAD-2601): read a plug, switch it, and keep which machine is on which plug.

Three kinds of plug, none of them the maker's cloud:

* ``ha``: a switch in Home Assistant, over its REST API with a long-lived token (Room lights' webhook can't say whether
  a switch took it, or which way it stands)
* ``shelly``: a Shelly plug on this network, old (``/relay``) or new (``/rpc``)
* ``tasmota``: a plug running Tasmota (``/cm``)

A *plug* here is a dict: ``kind``, ``address``, and ``entity`` + ``token`` for Home Assistant, or ``password`` and
``outlet`` (1 up, on a strip) for the other two. Everything that asks one blocks, so callers use a worker.
Nothing in here logs or raises an address with a password in it: Tasmota takes its password in the address.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from . import config, net

KINDS = ("ha", "shelly", "tasmota")
HA_PORT = 8123
#: what of Home Assistant's can be on or off for a machine
HA_DOMAINS = ("switch", "input_boolean")
TIMEOUT = 4.0
#: how long a plug may take to do what it was told (Home Assistant's plugs can be on slow radio)
FOLLOW = 5.0
MOST_BODY = 32 << 20                                    # a big home's list of everything it has
MOST_RULES = 7


def offered(_mfr):
    """Every maker's machines: the plug does it, not the machine."""
    return True


class PowerError(Exception):
    """A plug that did not answer, or did not do it, in the owner's words."""


# ------------------------------------------------------------------------------------------------ asking
class _Stay(urllib.request.HTTPRedirectHandler):
    """No redirects: what is asked holds the token or the password, and stays with the address the owner typed."""

    def redirect_request(self, *args, **kw):
        return None


def base(address, kind):
    """``http://host:port`` of what the owner typed, or ValueError."""
    text = (address or "").strip()
    got = re.match(r"^(?:(https?)://)?([^/?#]*)", text, re.I)
    scheme, rest = (got.group(1) or "http").lower(), got.group(2)
    host, colon, port = rest.partition(":")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,253}", host):
        raise ValueError("Type Home Assistant's address, like 192.168.1.10:8123." if kind == "ha"
                         else "Type the plug's address, like 192.168.1.50.")
    if re.fullmatch(r"[0-9.]+", host):
        four = host.split(".")
        if len(four) != 4 or not all(n.isdigit() and int(n) < 256 for n in four):
            raise ValueError("%s is not a full address. It has four numbers, like 192.168.1.50." % host)
    if colon and not (re.fullmatch(r"[0-9]{1,5}", port) and 0 < int(port) < 65536):
        raise ValueError("The number after the colon is not a port.")
    if not colon:
        port = (443 if scheme == "https" else HA_PORT) if kind == "ha" else (443 if scheme == "https" else 80)
    return "%s://%s:%d" % (scheme, host, int(port))


def _request(url, headers=None, body=None, timeout=TIMEOUT):
    """``(status, headers, bytes)``. An answer of any status is one; only no answer raises."""
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode("utf-8"),
                                 headers=dict({"User-Agent": "PAD", "Content-Type": "application/json"}, **(headers or {})))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay(),
                                         urllib.request.HTTPSHandler(context=net.tls_context()))
    try:
        try:
            with opener.open(req, timeout=timeout) as r:
                return r.status, r.headers, r.read(MOST_BODY)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers, e.read(1 << 16)
    except Exception as e:                              # noqa: BLE001 - whatever it was, its text may hold the address
        why = getattr(e, "reason", e)
        if isinstance(why, ssl.SSLError):
            words = "Its https:// certificate can't be checked. Use its http:// address on your network."
        elif isinstance(why, ConnectionRefusedError):
            words = "Something is at that address, but it does not take web requests there."
        elif isinstance(why, socket.gaierror):
            words = "No device by that name was found on your network."
        else:
            words = "Nothing answers at that address. Is it plugged in and on your network?"
    raise PowerError(words)


def _json(raw):
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return None


def _checked(status, what):
    """Raise for a *status* that is a no."""
    if status in (401, 403):
        raise PowerError("Home Assistant refused the token." if what == "ha" else "The plug refused the password.")
    if 300 <= status < 400:
        raise PowerError("That address sends PAD on to another one. Type the address it ends up at.")
    if status == 429:
        raise PowerError("The plug is busy. Try again in a moment.")


# ---- Home Assistant
def _ha(plug, path, body=None):
    if not plug.get("token"):
        raise PowerError("Home Assistant needs a token.")
    status, _h, raw = _request(base(plug.get("address"), "ha") + path,
                               {"Authorization": "Bearer " + plug["token"]}, body)
    _checked(status, "ha")
    return status, _json(raw)


def _entity(plug):
    entity = plug.get("entity") or ""
    if not re.fullmatch(r"(?:%s)\.[a-z0-9_]{1,200}" % "|".join(HA_DOMAINS), entity):
        raise PowerError("Pick the Home Assistant switch the machine is on.")
    return entity


def _ha_read(plug):
    entity = _entity(plug)
    status, got = _ha(plug, "/api/states/" + entity)
    if status == 404:
        raise PowerError("Home Assistant has no switch called %s." % entity)
    if status != 200 or not isinstance(got, dict) or "state" not in got:
        raise PowerError("Something answers at that address, but it is not Home Assistant.")
    return {"on": True, "off": False}.get(got["state"])


def _ha_switch(plug, on):
    entity = _entity(plug)
    status, _got = _ha(plug, "/api/services/%s/turn_%s" % (entity.split(".")[0], "on" if on else "off"),
                       {"entity_id": entity})
    if status != 200:
        raise PowerError("Home Assistant did not switch it (HTTP %d)." % status)


def ha_switches(plug):
    """What Home Assistant can switch: ``[{"entity", "name"}]`` by name."""
    status, got = _ha(plug, "/api/states")
    if status != 200 or not isinstance(got, list):
        raise PowerError("Something answers at that address, but it is not Home Assistant.")
    out = []
    for one in got:
        entity = one.get("entity_id") if isinstance(one, dict) else None
        if isinstance(entity, str) and entity.split(".")[0] in HA_DOMAINS:
            name = (one.get("attributes") or {}).get("friendly_name")
            out.append({"entity": entity, "name": str(name or entity)[:80]})
    return sorted(out, key=lambda s: s["name"].lower())


# ---- Shelly
def digest(challenge, method, uri, user, password, cnonce=None):
    """The ``Authorization`` header that answers a Digest *challenge* (RFC 7616), or None for one PAD can't answer."""
    if not (challenge or "").lower().startswith("digest "):
        return None
    ask = {k.lower(): a or b for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^\s,]+))', challenge[7:])}
    name = ask.get("algorithm", "MD5")
    make = {"MD5": hashlib.md5, "SHA-256": hashlib.sha256}.get(name.upper())
    if make is None or "nonce" not in ask or "auth" not in re.split(r"[\s,]+", ask.get("qop", "auth")):
        return None

    def h(text):
        return make(text.encode("utf-8")).hexdigest()
    cnonce, nc, realm = cnonce or secrets.token_hex(16), "00000001", ask.get("realm", "")
    answer = h(":".join((h("%s:%s:%s" % (user, realm, password)), ask["nonce"], nc, cnonce, "auth",
                         h("%s:%s" % (method, uri)))))
    out = ('Digest username="%s", realm="%s", nonce="%s", uri="%s", algorithm=%s, qop=auth, nc=%s, cnonce="%s", '
           'response="%s"' % (user, realm, ask["nonce"], uri, name, nc, cnonce, answer))
    return out + (', opaque="%s"' % ask["opaque"] if "opaque" in ask else "")


def _shelly(plug, path):
    """The JSON a Shelly answers *path* with; the password only goes out when it is asked for."""
    at, password = base(plug.get("address"), "shelly"), plug.get("password") or ""
    status, headers, raw = _request(at + path)
    if status == 401 and password:
        ask = headers.get("WWW-Authenticate") or ""
        say = (digest(ask, "GET", path, "admin", password) if ask.lower().startswith("digest") else
               "Basic " + base64.b64encode(("admin:" + password).encode("utf-8")).decode("ascii"))
        if say:
            status, headers, raw = _request(at + path, {"Authorization": say})
    if status == 401 and not password:
        raise PowerError("The plug wants its password.")
    _checked(status, "shelly")
    got = _json(raw)
    return got if status == 200 and isinstance(got, dict) else None


def _shelly_new(plug):
    """Whether it is one of the newer ones (Plus, Pro, Gen 2 and up)."""
    got = _shelly(plug, "/shelly")
    if got is None or not ("type" in got or "gen" in got):
        raise PowerError("Something answers at that address, but it is not a Shelly plug.")
    return "gen" in got


def _outlet(plug):
    n = plug.get("outlet") or 1
    return n if isinstance(n, int) and 1 <= n <= 32 else 1


def _shelly_read(plug):
    n = _outlet(plug) - 1
    if _shelly_new(plug):
        got = (_shelly(plug, "/rpc/Switch.GetStatus?id=%d" % n) or {}).get("output")
    else:
        got = (_shelly(plug, "/relay/%d" % n) or {}).get("ison")
    if not isinstance(got, bool):
        raise PowerError("This Shelly has no outlet %d that can be switched." % (n + 1))
    return got


def _shelly_switch(plug, on):
    n = _outlet(plug) - 1
    if _shelly_new(plug):
        got = _shelly(plug, "/rpc/Switch.Set?id=%d&on=%s" % (n, "true" if on else "false"))
    else:
        got = _shelly(plug, "/relay/%d?turn=%s" % (n, "on" if on else "off"))
    if got is None:
        raise PowerError("The plug did not take it.")


# ---- Tasmota
def _tasmota(plug, value=""):
    n = _outlet(plug)
    password = plug.get("password") or ""
    status, _h, raw = _request("%s/cm?%scmnd=%s" % (
        base(plug.get("address"), "tasmota"),
        "user=admin&password=%s&" % quote(password, safe="") if password else "",
        quote(("Power%s %s" % (n if n > 1 else "", value)).strip())))
    got = _json(raw)
    got = {str(k).upper(): v for k, v in got.items()} if isinstance(got, dict) else {}
    if status == 401 or "WARNING" in got:
        raise PowerError("The plug refused the password." if password else "The plug wants its password.")
    _checked(status, "tasmota")
    state = got.get("POWER%d" % n, got.get("POWER") if n == 1 else None)
    if status != 200 or not isinstance(state, str) or state.upper() not in ("ON", "OFF"):
        if "COMMAND" in got or "POWER1" in got:
            raise PowerError("This plug has no outlet %d that can be switched." % n)
        raise PowerError("Something answers at that address, but it is not a Tasmota plug.")
    return state.upper() == "ON"


_READ = {"ha": _ha_read, "shelly": _shelly_read, "tasmota": _tasmota}
_SWITCH = {"ha": _ha_switch, "shelly": _shelly_switch,
           "tasmota": lambda plug, on: _tasmota(plug, "On" if on else "Off")}


def _kind(plug):
    kind = (plug or {}).get("kind")
    if kind not in KINDS:
        raise PowerError("Pick what kind of plug it is.")
    return kind


def read(plug):
    """True on, False off, None when Home Assistant itself can't say (its plug is out of reach)."""
    kind = _kind(plug)
    try:
        return _READ[kind](plug)
    except ValueError as e:                             # the address
        raise PowerError(str(e)) from None


def switch(plug, on, follow=FOLLOW, sleep=time.sleep, clock=time.monotonic):
    """Switch it, and see that it did: PowerError when it did not follow within *follow* seconds."""
    kind = _kind(plug)
    try:
        _SWITCH[kind](plug, bool(on))
    except ValueError as e:
        raise PowerError(str(e)) from None
    end = clock() + follow
    while True:
        if read(plug) is bool(on):
            return
        if clock() >= end:
            raise PowerError("The plug took it but did not switch %s." % ("on" if on else "off"))
        sleep(0.3)


# ------------------------------------------------------------------------------------------------ what is kept
def path():
    """A file of its own, not settings.json: it holds passwords, and a problem report sends the settings along."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "power.json")


def clean_rules(rules):
    """The schedule as it is kept; ValueError with why when the owner has to change something."""
    out = []
    for rule in rules or []:
        days = sorted({d for d in rule.get("days") or [] if type(d) is int and 0 <= d <= 6})
        on, off = (str(rule.get(k) or "").strip() for k in ("on", "off"))
        for at in (on, off):
            if at and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at):
                raise ValueError("%s is not a time. Type it like 18:30." % at)
        if not on and not off:
            raise ValueError("Give each line of the schedule a time to go on, a time to go off, or both.")
        if not days:
            raise ValueError("Pick at least one day for each line of the schedule.")
        if on == off:
            raise ValueError("A machine can't go on and off at the same time (%s)." % on)
        out.append({"days": days, "on": on, "off": off})
    if len(out) > MOST_RULES:
        raise ValueError("A schedule has at most %d lines." % MOST_RULES)
    return out


def clean_plug(plug):
    """Only what its kind uses."""
    kind = _kind(plug)
    if kind == "ha":
        return {"kind": kind, "entity": _entity(plug)}
    try:
        at = base(plug.get("address"), kind)
    except ValueError as e:
        raise PowerError(str(e)) from None
    return {"kind": kind, "address": re.sub(r"^http://|:80$", "", at) if at.startswith("http://") else at,
            "password": str(plug.get("password") or "")[:200], "outlet": _outlet(plug)}


class Store:
    """``{"ha": {"address", "token"}, "machines": {key: {"name", "plug", "rules", "done", "who"}}, "awake": bool}``.
    A key is a My machines id, ``net:<address>`` for a machine only found on the network, or ``own:<id>`` for one added
    by name. *done* is when the last scheduled time was dealt with; *who* a found machine's identity, so it is known
    again at another address."""

    def __init__(self, file=None):
        self.file = file or path()
        self._lock = threading.RLock()
        try:
            with open(self.file, encoding="utf-8") as f:
                got = json.load(f)
        except (OSError, ValueError):
            got = {}
        got = got if isinstance(got, dict) else {}
        ha = got.get("ha") if isinstance(got.get("ha"), dict) else {}
        self.ha = {k: ha[k] if isinstance(ha.get(k), str) else "" for k in ("address", "token")}
        self.awake = got.get("awake") is not False
        self.machines = {}
        for key, one in (got.get("machines") if isinstance(got.get("machines"), dict) else {}).items():
            if not isinstance(one, dict):
                continue
            plug = one.get("plug") if isinstance(one.get("plug"), dict) and one["plug"].get("kind") in KINDS else None
            try:
                rules = clean_rules(one.get("rules"))
            except (ValueError, AttributeError, TypeError):
                rules = []
            done = one.get("done")
            self.machines[key] = {"name": str(one.get("name") or ""), "plug": plug, "rules": rules, "who": one.get("who"),
                                  "done": done if isinstance(done, (int, float)) else 0}

    def save(self):
        from .atomic_file import write_json_atomic
        with self._lock:
            os.makedirs(os.path.dirname(self.file), exist_ok=True)
            write_json_atomic(self.file, {"ha": self.ha, "machines": self.machines, "awake": self.awake})
            if os.name == "posix":
                os.chmod(self.file, 0o600)

    def plug(self, key):
        """A machine's plug with everything needed to reach it, or None."""
        plug = (self.machines.get(key) or {}).get("plug")
        if plug is None:
            return None
        return dict(plug, **self.ha) if plug["kind"] == "ha" else dict(plug)

    def rekey(self, old, new):
        """The machine has another key now. One already there stays: it is the one the owner set up on that row."""
        one = self.machines.pop(old, None)
        if one is None:
            return False
        self.machines.setdefault(new, one)
        return True

    def drop(self, key):
        return self.machines.pop(key, None) is not None
