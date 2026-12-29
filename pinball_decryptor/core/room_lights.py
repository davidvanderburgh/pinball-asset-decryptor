"""Smart lights in the room that follow the game (PAD-2465).

The owner picks lights on the Network tab and what each moment of a game does to them; the machine then tells the lights
itself over its own network, so no computer has to be on. Two kinds:

* ``wled``: a WLED light, spoken to directly (its JSON API, ``POST /json/state``);
* ``ha``: Home Assistant, through one webhook. The app writes the automation that listens to it, and every post carries
  what to do, so changing a look never means changing the automation.

This module is what every maker shares: the settings record, the looks as JSON, the lines the machine's runtime reads
(tools/spike2_emu/modes/sdk/room_lights.h) and Test / Try from the computer. A maker's adapter
(``plugins/<maker>/room_lights.py``) says which games it is offered on and how a jackpot is known there."""
import importlib.util
import json
import re
import secrets
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

#: the project sidecar's key. Private (a network address, and a webhook id that works like a password): it never goes
#: into a shared project (project_bundle.CONNECTION_RECORDS)
STAGED_KEY = "room_lights"
LABEL = "Room lights"
#: lights a machine may drive (room_lights.h RL_LIGHTS)
LIGHTS_MAX = 4
KINDS = ("wled", "ha")
HA_PORT = 8123
#: the longest line and address the runtime takes
PATH_MAX, LOOK_MAX = 159, 1200

NOTHING, DIM, COLOR, PULSE, FLASH = "nothing", "dim", "color", "pulse", "flash"
#: a moment of a game: its key, its name, the looks it may have, and what it starts with
MOMENTS = (
    ("playing", "While a game is played", (NOTHING, DIM, COLOR), {"look": DIM, "level": 25, "color": "#ffb060"}),
    ("multiball", "Multiball", (NOTHING, DIM, COLOR, PULSE), {"look": PULSE, "level": 70, "color": "#2050ff"}),
    ("jackpot", "Jackpot", (NOTHING, FLASH, COLOR), {"look": FLASH, "level": 100, "color": "#ffffff"}),
    ("tilt", "Tilt", (NOTHING, FLASH, COLOR), {"look": COLOR, "level": 40, "color": "#ff0000"}),
)
LOOK_NAMES = {NOTHING: "Nothing", DIM: "Dim", COLOR: "Color", PULSE: "Pulse", FLASH: "Bright flash"}
#: how long a flash, and a color shown for a moment, stay (ms). A flash is one bright moment, never a strobe: the
#: runtime also joins jackpots that come during one, so a light flashes at most twice a second.
FLASH_MS, HOLD_MS = 700, 2500
#: half of a pulse, for lights with no effect of their own (ms)
PULSE_MS = 1500
#: a WLED light that could not be read before the game gets this at its end
NORMAL = {"level": 60, "color": "#ffc58f"}

_IPV4 = re.compile(r"^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$")
_ENTITY = re.compile(r"^(light|group)\.[a-z0-9_]+$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_HOOK = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def offered(manufacturer):
    """Whether this maker's games can drive room lights: it has an adapter of its own."""
    key = getattr(manufacturer, "key", manufacturer)
    try:
        return importlib.util.find_spec("pinball_decryptor.plugins.%s.room_lights" % key) is not None
    except (ImportError, ValueError):
        return False


# ---- the settings record ---------------------------------------------------------------------------------------------
def default():
    return {"on": False, "lights": [], "looks": {k: dict(d) for k, _n, _l, d in MOMENTS}}


def ipv4(host):
    m = _IPV4.match(host or "")
    return bool(m) and all(int(g) <= 255 for g in m.groups())


def split_address(text, kind="wled"):
    """``(host, port)`` of what the owner typed: an address, with or without http:// , a port or a page after it."""
    t = (text or "").strip()
    if t.lower().startswith("https://"):
        raise ValueError("The machine cannot use an https:// address. Give the light's plain http:// address.")
    t = re.sub(r"^http://", "", t, flags=re.I)
    t = re.split(r"[/?#]", t, maxsplit=1)[0]
    host, colon, port = t.partition(":")
    if not host or not re.match(r"^[A-Za-z0-9._-]{1,95}$", host):
        raise ValueError("Type the light's address, like 192.168.1.50." if kind == "wled"
                         else "Type Home Assistant's address, like 192.168.1.10:8123.")
    if colon and not (port.isdigit() and 0 < int(port) < 65536):
        raise ValueError("The number after the colon is not a port.")
    if not ipv4(host) and re.match(r"^[0-9.]+$", host):
        raise ValueError("%s is not a full address. It has four numbers, like 192.168.1.50." % host)
    return host, int(port) if colon else (80 if kind == "wled" else HA_PORT)


def resolve(text, kind="wled"):
    """``ip:port`` for the machine, which looks no names up: a name is looked up here, now."""
    host, port = split_address(text, kind)
    if not ipv4(host):
        try:
            host = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
        except (OSError, IndexError):
            raise ValueError("Nothing on this network is called %s. Type its number address, like 192.168.1.50." % host)
    return host if port == 80 else "%s:%d" % (host, port)


def new_light(kind, address, name="", entities=()):
    light = {"kind": kind, "name": (name or "").strip()[:40], "address": resolve(address, kind)}
    if kind == "ha":
        light["hook"] = "pinball-" + secrets.token_hex(16)
        light["entities"] = entity_list(entities)
    return light


def entity_list(text):
    """The Home Assistant lights the owner typed, in order, once each."""
    parts = re.split(r"[\s,]+", text.strip()) if isinstance(text, str) else list(text or ())
    out = []
    for p in parts:
        p = str(p).strip().lower()
        if not p:
            continue
        if not _ENTITY.match(p):
            raise ValueError('"%s" is not a light in Home Assistant. Its id looks like light.living_room.' % p[:40])
        if p not in out:
            out.append(p)
    return out


def _level(v, was):
    try:
        return max(1, min(100, int(v)))
    except (TypeError, ValueError):
        return was


def clean(rec):
    """The record with only what this version knows, each value in range (a sidecar may be from another version)."""
    out = default()
    if not isinstance(rec, dict):
        return out
    out["on"] = bool(rec.get("on"))
    for l in rec["lights"] if isinstance(rec.get("lights"), list) else ():
        if not isinstance(l, dict) or l.get("kind") not in KINDS or len(out["lights"]) >= LIGHTS_MAX:
            continue
        try:
            host, port = split_address(l.get("address"), l["kind"])
        except ValueError:
            continue
        if not ipv4(host):
            continue
        keep = {"kind": l["kind"], "name": str(l.get("name") or "")[:40],
                "address": host if port == 80 else "%s:%d" % (host, port)}
        if l["kind"] == "ha":
            if not _HOOK.match(str(l.get("hook") or "")):
                continue
            keep["hook"] = l["hook"]
            keep["entities"] = [e for e in l.get("entities") or () if isinstance(e, str) and _ENTITY.match(e)]
        out["lights"].append(keep)
    looks = rec.get("looks") if isinstance(rec.get("looks"), dict) else {}
    for key, _name, allowed, d in MOMENTS:
        got = looks.get(key) if isinstance(looks.get(key), dict) else {}
        out["looks"][key] = {
            "look": got.get("look") if got.get("look") in allowed else d["look"],
            "level": _level(got.get("level"), d["level"]),
            "color": got["color"].lower() if isinstance(got.get("color"), str) and _COLOR.match(got["color"])
            else d["color"]}
    return out


def wanted(rec):
    """The machine drives a light: it is on, and there is one."""
    rec = clean(rec)
    return rec["on"] and bool(rec["lights"])


class RoomRun:
    """PAD-2616: what a game played in an emulator has said of its moments so far, for the app's drawn room:
    tools/spike2_emu/room_follow.py's lines. *shots* counts the jackpots and tilts, so that two alike are two."""

    def __init__(self):
        self.known, self.ready, self.playing, self.multiball = "", False, False, False
        self.shot, self.shots = "", 0

    def state(self):
        return {"known": self.known, "ready": self.ready, "playing": self.playing, "multiball": self.multiball,
                "shot": self.shot, "shots": self.shots}

    def hear(self, line):
        """One line of the follower; whether it changed anything."""
        before = self.state()
        when, _sp, what = str(line or "").strip().partition(" ")
        if when in ("run", "none"):
            self.known, self.ready = when, False
            self.playing = self.multiball = False
        elif when not in ("old", "now"):
            return False
        elif what == "ready":
            self.ready, self.playing, self.multiball = True, False, False
        elif what == "playing":
            self.playing = True
        elif what in ("multiball on", "multiball off"):
            self.multiball = what.endswith(" on")
        elif what == "over":
            self.playing = self.multiball = False
        elif what in ("jackpot", "tilt") and when == "now":     # one from before the page looked is not shown late
            self.shot, self.shots = what, self.shots + 1
        return self.state() != before


# ---- the looks, as each kind of light is told them -------------------------------------------------------------------
def _rgb(color):
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)]


def _bri(level):
    return max(1, min(255, round(level * 2.55)))


def _json(v):
    return json.dumps(v, separators=(",", ":"))


def _wled_all(bri, tt, color, fx=0):
    """Every segment of a WLED light in one color (its own way of having them kept: @each, @seg)."""
    fields = '"on":true,"frz":false,"bri":255,"fx":%d,"sx":128,"pal":0,"col":%s' % (
        fx, _json([_rgb(color), [0, 0, 0], [0, 0, 0]]))
    return '{"on":true,"bri":%d,"tt":%d,"seg":@each(%s)}' % (bri, tt, fields)


def wled_lines(looks):
    """``[(moment, ms, JSON)]`` for a WLED light (its API's times are tenths of a second)."""
    out = [("over", 0, '{"on":@on,"bri":@bri,"tt":15,"seg":@seg}'),
           ("normal", 0, _json({"on": True, "bri": _bri(NORMAL["level"]), "tt": 15, "seg": [
               {"id": 0, "on": True, "bri": 255, "fx": 0, "col": [_rgb(NORMAL["color"]), [0, 0, 0], [0, 0, 0]]}]}))]
    for key, _name, _allowed, _d in MOMENTS:
        k = looks[key]
        bri = _bri(k["level"])
        if k["look"] == DIM:
            out.append((key, 0, '{"on":true,"bri":%d,"tt":10,"seg":@seg}' % bri))
        elif k["look"] == COLOR:
            out.append((key, HOLD_MS, _wled_all(bri, 5, k["color"])))
        elif k["look"] == PULSE:
            out.append((key, 0, _wled_all(bri, 5, k["color"], fx=2)))
        elif k["look"] == FLASH:
            out.append((key, FLASH_MS, _wled_all(bri, 0, k["color"])))
    return out


HA_SCENE = "pinball_room_lights"


def _ha_scene(level):
    return "scene.%s_%d" % (HA_SCENE, level)


def ha_lines(looks):
    """``[(moment, ms, JSON)]`` for Home Assistant (its times are seconds)."""
    dims = sorted({looks[k]["level"] for k, _n, _l, _d in MOMENTS if looks[k]["look"] == DIM})

    def light(moment, level, color, transition):
        return _json({"moment": moment, "do": "light", "light": {
            "brightness_pct": level, "rgb_color": _rgb(color), "transition": transition}})

    out = [("save", 0, _json({"moment": "start", "do": "save", "dims": dims})),
           ("over", 0, _json({"moment": "over", "do": "scene", "scene": "scene." + HA_SCENE, "transition": 2,
                              "light": {"brightness_pct": NORMAL["level"]}}))]
    for key, _name, _allowed, _d in MOMENTS:
        k = looks[key]
        if k["look"] == DIM:
            out.append((key, 0, _json({"moment": key, "do": "scene", "scene": _ha_scene(k["level"]), "transition": 1,
                                       "light": {"brightness_pct": k["level"]}})))
        elif k["look"] == COLOR:
            out.append((key, HOLD_MS, light(key, k["level"], k["color"], 1)))
        elif k["look"] == PULSE:
            out.append((key, PULSE_MS, light(key, k["level"], k["color"], 1)))
            out.append((key, PULSE_MS, light(key, max(1, k["level"] // 4), k["color"], 1)))
        elif k["look"] == FLASH:
            out.append((key, FLASH_MS, light(key, k["level"], k["color"], 0)))
    return out


def lines(light, looks):
    return wled_lines(looks) if light["kind"] == "wled" else ha_lines(looks)


def light_url(light):
    return "http://%s%s" % (light["address"], "/json/state" if light["kind"] == "wled"
                            else "/api/webhook/" + light["hook"])


def cfg_lines(rec, moments=None):
    """The machine's lines (scorefeed.cfg), or [] when it drives none. moments: the ones this game can tell apart (None:
    all of them)."""
    rec = clean(rec)
    if not wanted(rec):
        return []
    out = []
    known = {k for k, _n, _l, _d in MOMENTS}
    for n, light in enumerate(rec["lights"], 1):
        out.append("light %d %s %s" % (n, "wled" if light["kind"] == "wled" else "post", light_url(light)))
        for moment, ms, body in lines(light, rec["looks"]):
            if moments is None or moment not in known or moment in moments:
                out.append("look %d %s %d %s" % (n, moment, ms, body))
    return out


def title(light, n=0):
    return light.get("name") or ("Home Assistant" if light["kind"] == "ha" else "WLED light%s" % (" %d" % n if n else ""))


# ---- Home Assistant's automation -------------------------------------------------------------------------------------
_AUTOMATION = """\
alias: %(alias)s
description: The pinball machine posts here what the lights should do.
mode: queued
max: 25
max_exceeded: silent
triggers:
  - trigger: webhook
    webhook_id: "%(hook)s"
    allowed_methods:
      - POST
    local_only: true
variables:
  room:
%(entities)s
  lights: "{{ expand(room) | map(attribute='entity_id') | select('match', 'light[.]') | list }}"
actions:
  - choose:
      - alias: Remember the lights before the game
        conditions: "{{ trigger.json.do == 'save' }}"
        sequence:
          - action: scene.create
            data:
              scene_id: %(scene)s
              snapshot_entities: "{{ lights }}"
          - repeat:
              for_each: "{{ trigger.json.dims }}"
              sequence:
                - action: scene.create
                  data:
                    scene_id: "%(scene)s_{{ repeat.item }}"
                    entities: >-
                      {%% set keep = ['color_mode', 'color_temp_kelvin', 'hs_color', 'rgb_color', 'rgbw_color',
                      'rgbww_color', 'xy_color'] %%}
                      {%% set ns = namespace(all={}) %%}
                      {%% for id in lights %%}
                      {%% set own = namespace(d={'state': 'on', 'brightness': (repeat.item * 2.55) | round | int}) %%}
                      {%% for k in keep if state_attr(id, k) is not none %%}
                      {%% set own.d = dict(own.d, **{k: state_attr(id, k)}) %%}
                      {%% endfor %%}
                      {%% set can = state_attr(id, 'supported_color_modes') or [] %%}
                      {%% if state_attr(id, 'color_mode') is none and 'color_temp' in can %%}
                      {%% set own.d = dict(own.d, color_mode='color_temp', color_temp_kelvin=2700) %%}
                      {%% elif state_attr(id, 'color_mode') is none and can | select('in', ['hs', 'rgb', 'rgbw', 'rgbww', 'xy']) | list %%}
                      {%% set own.d = dict(own.d, color_mode='hs', hs_color=[28, 55]) %%}
                      {%% endif %%}
                      {%% set ns.all = dict(ns.all, **{id: own.d}) %%}
                      {%% endfor %%}
                      {{ ns.all }}
      - alias: Back to the lights as they were remembered
        conditions: "{{ trigger.json.do == 'scene' and states[trigger.json.scene] is not none }}"
        sequence:
          - action: scene.turn_on
            target:
              entity_id: "{{ trigger.json.scene }}"
            data:
              transition: "{{ trigger.json.transition }}"
    default:
      - action: light.turn_on
        target:
          entity_id: "{{ lights }}"
        data: "{{ trigger.json.light }}"
"""


def ha_automation(light, game=""):
    """The automation for Home Assistant to run, as its editor takes it (Edit in YAML)."""
    ids = light.get("entities") or ["light.living_room"]
    alias = re.sub(r"[^\w /.&'-]", "", "Pinball room lights" + (" - " + game if game else "")).strip()
    return _AUTOMATION % {"alias": json.dumps(alias, ensure_ascii=False), "hook": light["hook"], "scene": HA_SCENE,
                          "entities": "\n".join("    - " + e for e in ids)}


# ---- from the computer: Test and Try ---------------------------------------------------------------------------------
class LightError(Exception):
    """A light that did not take what it was sent, in the owner's words."""


class Refused(LightError):
    """A web server is there, and says no."""


def _ask(url, body=None, timeout=4.0):
    req = urllib.request.Request(url, data=body.encode("utf-8") if body is not None else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "PAD-room-lights"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # a light is on this network
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.read(1 << 20)
    except urllib.error.HTTPError as e:
        raise Refused("It answered, but refused (HTTP %d)." % e.code)
    except (OSError, ValueError) as e:
        why = getattr(e, "reason", e)
        if isinstance(why, (socket.timeout, TimeoutError)):
            raise LightError("Nothing answers at that address.")
        if isinstance(why, ConnectionRefusedError):
            raise LightError("Something is at that address, but it does not take web requests there.")
        raise LightError("It could not be reached (%s)." % (getattr(why, "strerror", None) or why))


def wled_info(address):
    """``{"name", "leds", "version"}`` of the WLED light at an address, or LightError."""
    try:
        raw = _ask("http://%s/json/info" % address)
        d = json.loads(raw)
        if str(d.get("brand") or "WLED").upper() != "WLED" or not isinstance(d.get("leds"), dict):
            raise ValueError
    except (Refused, ValueError, AttributeError):
        raise LightError("Something answers at that address, but it is not a WLED light.")
    return {"name": str(d.get("name") or "WLED")[:40], "leds": int(d["leds"].get("count") or 0),
            "version": str(d.get("ver") or "")[:20]}


def ha_check(address):
    """Home Assistant answers at an address, or LightError. (It says 200 to any webhook id, known or not.)"""
    try:
        raw = _ask("http://%s/manifest.json" % address)
        if "home assistant" not in str(json.loads(raw).get("name", "")).lower():
            raise ValueError
    except (Refused, ValueError, AttributeError):
        raise LightError("Something answers at that address, but it is not Home Assistant.")


def check(light):
    """One line saying the light answers."""
    if light["kind"] == "ha":
        ha_check(light["address"])
        return "Home Assistant answers."
    i = wled_info(light["address"])
    return "%s answers: %d LEDs, WLED %s." % (i["name"], i["leds"], i["version"] or "version unknown")


_KEEP = ("id", "on", "frz", "bri", "col", "fx", "sx", "ix", "pal")


def fill(body, state):
    """A WLED look with the light's own state in it (room_lights.h rl_body)."""
    segs = [{k: s[k] for k in _KEEP if k in s} for s in state.get("seg") or () if isinstance(s, dict) and "id" in s]
    segs = segs or [{"id": 0}]

    def each(m):
        return "[%s]" % ",".join('{"id":%d,%s}' % (s["id"], m.group(1)) for s in segs)

    body = re.sub(r"@each\(([^()]*)\)", each, body)
    return (body.replace("@seg", _json(segs)).replace("@bri", str(int(state.get("bri") or 1)))
            .replace("@on", "true" if state.get("on") else "false"))


def try_look(light, looks, moment, sleep=time.sleep):
    """Show one light a moment's look for a few seconds, then put it back."""
    got = {}
    for m, ms, body in lines(light, looks):
        got.setdefault(m, []).append((ms, body))
    if moment not in got:
        raise LightError("That moment does nothing to the lights.")
    url = light_url(light)
    if light["kind"] == "wled":
        try:
            state = json.loads(_ask(url))
            if not isinstance(state, dict) or "bri" not in state:
                raise ValueError
        except ValueError:
            raise LightError("Something answers at that address, but it is not a WLED light.")
        def send(b): _ask(url, fill(b, state))
    else:
        def send(b): _ask(url, b)
        send(got["save"][0][1])
        sleep(0.3)
    flash = moment in ("jackpot", "tilt")
    try:
        if flash and "playing" in got:                  # a flash is seen from the look it comes out of
            send(got["playing"][0][1])
            sleep(1.5)
        if len(got[moment]) > 1:
            for ms, body in got[moment] * 2:
                send(body)
                sleep(ms / 1000.0)
        else:
            ms, body = got[moment][0]
            send(body)
            sleep(ms / 1000.0 if flash else 4.0)
        if flash and "playing" in got:
            send(got["playing"][0][1])
            sleep(1.5)
    finally:
        send(got["over"][0][1])
        if light["kind"] == "wled" and int(state.get("pl") or -1) > 0:
            _ask(url, _json({"ps": state["pl"]}))
