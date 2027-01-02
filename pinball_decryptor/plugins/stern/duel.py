"""PAD-2600: Duel. The DUEL row on a Stern Spike 2 card, this machine's name, and the mode runtime's ``duel.cfg``.

Two machines of one title on the same network, both with the row On, race each other: a game started on the second
while the first is still on ball 1 makes a duel, each screen shows who is ahead and by how much, and both name the
winner at the end. The machines find each other and talk by themselves (tools/spike2_emu/modes/sdk/duel.h); no computer
has to be on. Two machines with the same duel code find each other over the internet too, through a relay (PAD-2717:
sdk/duel_far.h on the machine; PAD's own relay is ``tools/duel_worker``, ``python -m pinball_decryptor.duel_relay`` is one to
run yourself). It only reads the scores and draws over the game's screen, as Race your best does
(:mod:`.race_best`, whose reading of the game program it shares).
"""
import os
import re
import secrets
import unicodedata

from . import race_best as RB

KEY = "duel"
MENU_NAMES = ("Off", "On")
MENU_VALUES = len(MENU_NAMES)
#: menu_settings counts a default from 1: 1 is Off
MENU_DEFAULT = 1
#: the help line on the machine (63 characters at most)
MENU_HELP = "Races another machine of this game, live."
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "duel.cfg"
#: the readout's letters, beside it
FONT_NAME = "duel.padgfx"
#: what a machine's name and the readout can say
CHARS = RB.CHARS
#: a machine's name on the other one's screen
NAME_MAX = 16
#: a duel code's letters: none that is taken for another (no I, L, O, 0, 1)
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LEN = 8
#: PAD's relay (tools/duel_worker), and the port of one somebody runs (duel_relay.PORT)
RELAY = os.environ.get("PAD_DUEL_RELAY", "pad-duel.davidvanderburgh.workers.dev:80")
OWN_PORT = 28527
#: the longest host name the runtime keeps (duel_far.h DF_HOST)
HOST_MAX = 63
#: the project sidecar's key: ``{"name": "GARAGE", "code": "GDZ7K2MN", "relay": "duel.example.com:28527"}``, each only when set. Whether the row is on the card is the Service menu tab's tick
STAGED_KEY = "duel"
#: the Service menu tab's words for the row
WHERE = ("Lets two machines of the same game race each other, over your network or the internet. Both screens show who is ahead during the "
         "game and name the winner at the end. Off by default: the operator turns it on in the menu.")


def offered(mfr):
    """Whether *mfr*'s current platform can duel."""
    # parity: Spike 2 first (PAD-2600). Another platform needs duel.h in its own runtime and a way to draw the lead, and
    # the duel in its live score posts for the race in the app (PAD-2806)
    return getattr(mfr, "key", "") == "stern" and getattr(mfr, "_era", "") == "spike2"


def clean_name(text):
    """*text* as a machine's name the screens can show: capitals, digits, spaces and dots, at most :data:`NAME_MAX`."""
    out = ""
    for c in unicodedata.normalize("NFKD", str(text or "")).upper():
        if c in CHARS and c != ",":
            out += c
        elif c.isspace() or c in "-_/&+":
            out += " "
    return " ".join(out.split())[:NAME_MAX].strip()


def new_code():
    """A duel code nobody guesses (8 letters of 31: 850 thousand million)."""
    return "".join(secrets.choice(CODE_CHARS) for _ in range(CODE_LEN))


def clean_code(text):
    """*text* as a duel code, "" for none; ValueError, in words for the page, when it cannot be one."""
    code = re.sub(r"[\s\-]", "", str(text or "")).upper()
    if code and (len(code) != CODE_LEN or set(code) - set(CODE_CHARS)):
        raise ValueError("That is not a duel code. A code has 8 letters and digits, and never I, L, O, 0 or 1.")
    return code


def clean_relay(text):
    """*text* as ``host:port``, "" for PAD's own relay; ValueError, in words for the page, when it cannot be one."""
    text = str(text or "").strip()
    if not text:
        return ""
    at = re.fullmatch(r"(?:(\w+)://)?([A-Za-z0-9.\-]+)(?::(\d{1,5}))?/?", text)
    scheme = (at.group(1) or "").lower() if at else ""
    if scheme in ("https", "wss"):
        raise ValueError("The machine cannot use an https address. Type the relay's plain address and port.")
    port = int(at.group(3) or (80 if scheme else OWN_PORT)) if at else 0
    host = at.group(2).lower().strip(".") if at else ""
    if scheme not in ("", "http", "ws") or not 0 < port < 65536 or not host or len(host) > HOST_MAX \
            or any(not 0 < len(part) < 64 for part in host.split(".")):
        raise ValueError("That is not a relay's address. Type it like duel.example.com:%d." % OWN_PORT)
    return "%s:%d" % (host, port)


def load(project):
    """``{"name", "code", "relay"}`` from the project's sidecar, each "" when it was not given or is no good."""
    from ...core import staged_changes
    raw = None
    if project:
        try:
            raw = staged_changes.load(project).get(STAGED_KEY)
        except Exception:                               # noqa: BLE001 - an unreadable sidecar: none
            raw = None
    out = {}
    for key, clean in (("name", clean_name), ("code", clean_code), ("relay", clean_relay)):
        try:
            out[key] = clean(raw.get(key)) if isinstance(raw, dict) else ""
        except ValueError:
            out[key] = ""
    return out


def save(project, **changes):
    """Change the name, the code or the relay and keep the others; what there was is returned. ValueError: as the
    clean_ functions say, and nothing is changed."""
    from ...core import staged_changes
    was = load(project)
    clean = {"name": clean_name, "code": clean_code, "relay": clean_relay}
    now = {**was, **{k: clean[k](v) for k, v in changes.items()}}
    data = staged_changes.load(project)
    data[STAGED_KEY] = {k: v for k, v in now.items() if v}
    if not data[STAGED_KEY]:
        del data[STAGED_KEY]
    staged_changes.save(project, data)
    return was


def load_name(project):
    """This machine's name from the project's sidecar, "" when none was given."""
    return load(project)["name"]


def save_name(project, name):
    """Keep this machine's name; the one there was is returned."""
    return save(project, name=name)["name"]


def facts(game_elf, prof):
    """``(title family, [duel.cfg's lines about this game program])``; ValueError, for the log, when it cannot duel.
    A Pro and a Premium/LE are one family: they may duel."""
    from . import mode_project as MP
    title, lines = RB.facts(game_elf, prof)
    return MP.title_family(title), lines


def cfg_text(row, family, lines, name="", only=False, code="", relay=""):
    """``duel.cfg``: *row* the menu row's address, *family* and *lines* from :func:`facts`, *name* this machine's,
    *code* the one it shares with a machine elsewhere and *relay* where they meet ("" PAD's own).
    *only*: nothing else of ours is on the card, so it keeps Insider Connected."""
    name, code = clean_name(name), clean_code(code)
    far = ["code " + code, "relay " + (clean_relay(relay) or RELAY).replace(":", " ")] if code else []
    return "\n".join(["# Duel (PAD-2600), read by the mode runtime", "row 0x%08x" % row, "gfx " + FONT_NAME,
                      "family " + family, *(["name " + name] if name else []), *far, *lines] + ["only"] * bool(only)) + "\n"


def write_font(path):
    """The readout's letters as the runtime's font set: the race's."""
    RB.write_font(path)
