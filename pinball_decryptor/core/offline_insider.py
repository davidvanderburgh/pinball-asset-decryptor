"""PAD-2091 Offline Insider: Insider Connected answered on the machine itself, no Stern servers.

PokeyCat: keep Insider progression (D&D characters, Venom, John Wick...) and achievements without Stern's servers,
for when they shut down and for machines with no internet. On a Spike 2 machine the game does all of Insider itself
(logins, the Home Team, progression, achievement awards); Stern's ``conagent`` only relays its requests to the
servers. ``padagent`` (tools/spike2_emu/insider/padagent.c) speaks the same link and answers them from files kept on
the machine, so ticking the option puts it on the card's system partition and has ``conagent_monitor`` run it in
place of Stern's agent. Stern's agent stays on the card: unticking takes padagent and the hook away again.

On the card:

* ``/usr/local/padinsider/padagent`` - the agent (resources/insider/padagent, a static ARM build);
* ``/usr/local/padinsider/padinsider.cfg`` - the Home Team: ``user <uuid> <initials> <name>`` lines;
* a marked block in ``/etc/init.d/conagent_monitor`` that swaps the program it loops over for padagent.

Players' progress and saves live in ``/dump/pad_insider`` on the machine, so a rewrite of the card keeps them.
Achievements: the game awards them from a list Stern's server sends (which property, what progress, title and
points). That list is not on the card, so the build makes one from the game's own achievement counters and puts it
at ``/usr/local/padinsider/achievements.json``; padagent hands it to the game, keeps what the game reports
earned in session_update and hands those back at login. (The game's objective awards are never called, so the
list sticks to counters.) The game checks a counter for an award as it changes only when the counter is marked as an
achievement in the program's property table, so the build marks every one it lists (PAD-2839); the others would
all come at once at the player's next login. properties.txt keeps the table's own marks, which is how turning the
option off puts them back.

The pictures on the achievement pop-up are PAD's own (resources/insider/icons, one per tier), put in
``/usr/local/padinsider/icons``; padagent copies them to where the game asks for them.

Spike 3 (Pokemon and later) is the same game-side Insider over the same link: its system partition is the LUKS
root filesystem, opened and rewritten with the owner's own key the way remote access is (core/ssh_spike3.py), the
agent is the 64-bit ARM build (resources/insider/padagent64), and its ``conagent_monitor`` loops over
``$CONAGENT`` (set in ``/etc/init.d/shared``), so the hook sets that instead. The achievement list and model code
come from the game program on its games volume.

The project's choice is ``insider`` in ``.staged_changes.json``: ``{"on": bool, "team": [{"uuid", "initials",
"name"}]}``. Each Home Team player keeps the uuid made when they were added, so their progress follows them across
rewrites and a rename."""

import hashlib
import json
import os
import re
import shutil
import stat
import struct
import uuid as _uuid
from pathlib import Path

from . import ssh_card, staged_changes
from .card_extras import ExtrasError
from ..plugins.stern.ext4 import Ext4Reader, Ext4Error
from .executor import create_executor

STAGED_KEY = "insider"
RESOURCES = Path(__file__).resolve().parents[1] / "resources" / "insider"
AGENT = RESOURCES / "padagent"
#: the agent as the app ships it (tools/spike2_emu/insider/build.sh --release)
AGENT_SHA256 = "6d81d6d4ab78341e8793ceaface07a2c09ba53636d10b483cb2c9768a4b3d3b1"
#: Spike 3's (aarch64, static; build.sh with PAD_S3CC)
AGENT64 = RESOURCES / "padagent64"
AGENT64_SHA256 = "4ceaacb5fb6030a113bf5aa4bb82a1e743a5adbcb6b474da5beb37ee40e90432"
SPIKE2, SPIKE3 = "stern-spike2", "stern-spike3"

DIR = "/usr/local/padinsider"
BIN = DIR + "/padagent"
CFG = DIR + "/padinsider.cfg"
ACH = DIR + "/achievements.json"
PROPS = DIR + "/properties.txt"
ICON_DIR = DIR + "/icons"
#: PAD-2839: the achievement pop-up's pictures, one per tier (scripts/make_insider_icons.py draws them)
ICONS = tuple("pad_ach_%d.png" % n for n in (1, 2, 3, 4))
#: what the list gives as an icon's web address. padagent knows it by its folder; nothing else ever answers there
ICON_URL = "http://127.0.0.1:9/pad-icons/"
MONITOR = "/etc/init.d/conagent_monitor"
DIRS = ("/usr", "/usr/local", DIR)

HOOK_BEGIN = "# PAD-2091 Offline Insider: Insider Connected answered on this machine (Pinball Asset Decryptor)"
HOOK_END = "# PAD-2091 end"
HOOK = (HOOK_BEGIN + "\n"
        "if [ -x %s ]; then\n"
        "\tset -- %s\n"
        "fi\n" % (BIN, BIN) + HOOK_END + "\n")
#: Spike 3's script loops over $CONAGENT (from /etc/init.d/shared): the hook points that at padagent
HOOK3 = (HOOK_BEGIN + "\n"
         "if [ -x %s ]; then\n"
         "\tCONAGENT=%s\n"
         "fi\n" % (BIN, BIN) + HOOK_END + "\n")
#: the two forms of Stern's conagent_monitor: (the test the hook goes before, the line that runs the agent, hook)
FORMS = (("if [ -x $1 ]", "\t\t$1\n", HOOK), ("if [ -x $CONAGENT ]", "\t\t$CONAGENT\n", HOOK3))

#: the most Home Team players the card carries (Stern's roster shows four at a time and scrolls)
MAX_TEAM = 8  # the game's own Home Team holds 8
MAX_NAME = 16

NOT_SPIKE2 = "Offline Insider needs a Stern Spike 2 or Spike 3 card."
NO_KEY = "Unlock this Spike 3 card with your own key on the Extract tab before putting Offline Insider on it."
NOT_STOCK = "This card's Insider start-up script is not one this app knows, so Offline Insider cannot be put on it."

#: Play options > Offline Insider, the tick and its note (CLAUDE.md: effect first, plain)
TICK = "Offline Insider"
TICK_HELP = ("Keeps Insider Connected working with no internet and no Stern servers. Logins, Home Team players, "
             "their progress and achievements are saved on the machine itself. Off by default.")
TEAM_HELP = ("The players on the machine's Home Team, up to 8. The game's Home Team screen lists them, after a "
             "coin or Start: pick one and press Action to log in, no phone needed. The card turns the game's "
             "Home Team on, for free play and coins. A player who scans their own Insider code is kept on the machine too.")


# ------------------------------------------------------------------ the project's choice
def _clean_initials(text, name):
    s = re.sub(r"[^A-Z0-9]", "", (text or "").upper())[:3]
    if not s:
        s = re.sub(r"[^A-Z0-9]", "", (name or "").upper())[:3]
    return s or "PAD"


def _clean_name(text):
    s = re.sub(r"[^\x20-\x7e]", "", text or "").strip()
    return re.sub(r"\s+", " ", s)[:MAX_NAME]


def _is_v4(text):
    try:
        u = _uuid.UUID(str(text))
    except (ValueError, TypeError, AttributeError):
        return False
    return u.version == 4 and u.variant == _uuid.RFC_4122 and str(u) == str(text).lower()


def clean_team(team):
    """The Home Team as the card takes it: named players only, initials 1-3 letters or digits, at most
    :data:`MAX_TEAM`, each with a lasting v4 uuid (made here for a new player)."""
    out, seen = [], set()
    for p in team or []:
        if not isinstance(p, dict):
            continue
        name = _clean_name(p.get("name"))
        if not name:
            continue
        u = str(p.get("uuid") or "").lower()
        if not _is_v4(u) or u in seen:
            u = str(_uuid.uuid4())
        seen.add(u)
        out.append({"uuid": u, "initials": _clean_initials(p.get("initials"), name), "name": name})
        if len(out) >= MAX_TEAM:
            break
    return out


def load(project):
    """``{"on", "team"}`` for *project*; off with no team when it never set one."""
    raw = staged_changes.load(project).get(STAGED_KEY) if project else None
    if not isinstance(raw, dict):
        return {"on": False, "team": []}
    return {"on": raw.get("on") is True, "team": clean_team(raw.get("team"))}


def save(project, config):
    data = staged_changes.load(project)
    data[STAGED_KEY] = {"on": config.get("on") is True, "team": clean_team(config.get("team"))}
    staged_changes.save(project, data, strict=True)
    return data[STAGED_KEY]


def is_on(project):
    return load(project)["on"]


def set_on(project, on):
    c = load(project)
    c["on"] = bool(on)
    return save(project, c)


def set_team(project, team):
    """Set the Home Team; a player whose name was already on it keeps their uuid, and so their progress."""
    c = load(project)
    old = {p["name"].lower(): p["uuid"] for p in c["team"]}
    new = []
    for p in team or []:
        if isinstance(p, dict):
            if not p.get("uuid"):
                p = dict(p, uuid=old.get(_clean_name(p.get("name")).lower(), ""))
            new.append(p)
    c["team"] = new
    return save(project, c)


def model_codes(program, game_dir):
    """The game's own Insider model codes, read from its *program* bytes.  Each title keeps a short list
    (D&D ``X9 X8 X7``, Venom ``U3 U2 U1``, Godzilla ``T8``) in the block of fixed text just before its
    folder name *game_dir*, among its title names, build date and release-notes path: two capitals or
    digits, each padded to 4 bytes.  The game stays offline unless the status names one of them."""
    name = b"\0" + game_dir.encode("ascii", "replace") + b"\0"
    at = program.find(name)
    while at >= 0:
        block = program[max(0, at - 256):at + 1]
        codes = [c.decode("ascii") for c in re.findall(rb"(?<=\0)([0-9A-Z]{2})\0\0", block)]
        if codes:
            return codes
        at = program.find(name, at + 1)
    # Guardians, Aerosmith and Batman name their folder elsewhere: the same block then ends at the build
    # date ("July 29, 2022", "JUL. 5, 2019"), taken only when one dated block alone holds codes
    found = []
    for m in re.finditer(rb"(?:[A-Z][a-zA-Z]{2,8}\.? [0-9]{1,2}, [0-9]{4}|[A-Z][a-z]{2} [ 0-9][0-9] [0-9]{4})\0",
                         program):
        codes = re.findall(rb"(?<=\0)([0-9A-Z]{2})\0\0", program[max(0, m.start() - 200):m.start()])
        if codes:
            found.append([c.decode("ascii") for c in codes])
    return found[0] if len(found) == 1 else []


#: a code from the shared framework's own list, accepted by every title tried (Venom LE 1.07 on the rig,
#: whose own codes are U3 U2 U1): reported when a card's own codes can't be read (Avengers keeps none)
FALLBACK_MODEL = "0B"


def card_added_properties(text):
    """``[(name, flags)]`` from the ``prop <name> <flags>`` lines of a card's dex.cfg (PAD-2177): the player
    properties the mode runtime adds after the game's own, which padagent must know to keep."""
    rows = []
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "prop" and parts[2].isdigit():
            rows.append((parts[1], int(parts[2])))
    return rows


def title_code(program):
    """The game's own Insider title code (``POK``, ``VEN``), read from its *program* bytes, or "" when unsure.

    The game drops a reply about a player's progress that names another title, and it asks for that progress at
    start-up, before any report of its own has named the title to padagent (PAD-2839). Most programs keep it in the
    fixed text between the shared framework's own ``SYS`` and ``AD_INVALID``. Venom, Deadpool, Foo Fighters and Led
    Zeppelin don't: there it is what the names of the title's own objectives start with (``OB_VEN_...``). That
    comes second, as Rush (``RSH``) names its objectives ``OB_RUSH_...``."""
    found = set(re.findall(rb"\0SYS\0+([A-Z0-9]{2,5})\0+AD_INVALID\0", bytes(program)))
    if len(found) == 1:
        return found.pop().decode("ascii")
    seen = {}
    for m in re.finditer(rb"(?<=\0)OB_([A-Z0-9]{2,5})_[A-Z0-9_]+\0", bytes(program)):
        code = m.group(1).decode("ascii")
        if code != "SYS":
            seen[code] = seen.get(code, 0) + 1
    ranked = sorted(seen.items(), key=lambda kv: -kv[1])
    if ranked and (len(ranked) == 1 or ranked[0][1] >= 2 * ranked[1][1]):
        return ranked[0][0]
    return ""


def _spike3_program(path, key_source, added=None):
    """``(program bytes, its game folder)`` from the Spike 3 card's games volume, or (b"", ""). With a list
    *added*, the player properties the card's mode runtime adds (its dex.cfg) go into it."""
    from . import ssh_spike3
    from ..plugins.stern import spike3_modes
    from ..plugins.stern import mode_write as MW
    with ssh_spike3.open_volume(path, "games", key_source=key_source) as vol:
        reader = Ext4Reader(vol, 0, vol.size)
        _state, target = spike3_modes.card_state(reader)
        node = spike3_modes.game_program(reader, target) if target else None
        if node is None:
            return b"", ""
        dex = MW.lookup(reader, "pad/padmode/dex.cfg") if added is not None else None
        if dex is not None and (dex["mode"] & 0xF000) == 0x8000:
            added.extend(card_added_properties(bytes(reader.read_file_bytes(dex)).decode("utf-8", "replace")))
        rel = target[len("/games/"):] if target.startswith("/games/") else target.lstrip("/")
        return bytes(reader.read_file_bytes(node)), rel.split("/")[0]


def stock_flags(props):
    """``{name: flags}`` from a card's ``properties.txt``: the property table's flags as the game ships them."""
    out = {}
    for line in (props or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            out[parts[0]] = int(parts[1])
    return out


def card_game(path, platform=SPIKE2, key_source=None, stock=None):
    """What padagent needs to know of the game on the card at *path*, as ``{"model", "title", "achievements",
    "properties"}``: its own model code, else :data:`FALLBACK_MODEL`, its title code, its achievement list
    and its property table ("" when the program can't be read). *stock*: :func:`stock_flags` of a card that already
    has Offline Insider, whose program carries the marks an earlier build put in."""
    out = {"model": FALLBACK_MODEL, "title": "", "achievements": "", "properties": ""}
    added = []
    if platform == SPIKE3:
        try:
            program, game_dir = _spike3_program(path, key_source, added)
        except (ValueError, OSError, Ext4Error, ExtrasError):
            return out
        if not program:
            return out
        model = pick_model(model_codes(program, game_dir))
    else:
        try:
            from ..plugins.stern.explorer import CardImage
            with CardImage(path) as c:
                _table, part, game = c.adjustment_table()
                program = c.read_firmware(part, game)
        except (ValueError, FileNotFoundError, OSError):
            return out
        model = choose_model(model_codes(program, game.strip("/").split("/")[0]), accepted_models(program))
    out.update(model=model or FALLBACK_MODEL, title=title_code(program),
               achievements=achievements_json(program, added, stock), properties=properties_text(program, added, stock))
    return out


def card_model(path):
    """The model code to report for the game on the card at *path*: its own, else :data:`FALLBACK_MODEL`."""
    return card_game(path)["model"]


# ---------- achievements ----------
# The game awards Insider achievements itself, from a descriptor list Stern's server sends at start: each names one
# of the game's player properties and the value that earns it, and the game reports a player's completed ones in
# session_update (padagent keeps them and hands them back at login). That list is not on the card, so the build
# makes one from the program's own property table: 16-byte rows {name, flags, 0, 0} after an "invalid" row. Bit 0
# of the flags is flag_achievement, the lifetime counters Stern's achievements count (D&D's treasure chests,
# Godzilla's buildings); a game marking none (Venom, John Wick) gets its plain counters instead.
ACH_TIERS = ((1, 5), (10, 10), (100, 25), (1000, 50))   # (value reached, points)
NUMBERED = "Collection"                                  # the category of a numbered entry (a Pokedex one)
ACH_SKIP = re.compile(r"(_ms|_im|_internal|_wallet|_progress)$|^(prev|next|last|best|slot)_|_slot_|^invalid$")


#: the longest list, in bytes: the whole message to the game can hold 0x40000, with its own few fields
MAX_LIST = 0x40000 - 1024

RELA_RELATIVE = 0x403


def property_table(program):
    """The game's player properties as ``[(name, flags)]``, in table order ([] when not found)."""
    return [(name, flags) for name, flags, _at in property_rows(program)]


def property_rows(program):
    """:func:`property_table` with each row's file offset of its flags: ``[(name, flags, offset)]``, the offset
    None for a row whose flags can't be found.

    32-bit programs (Spike 2) keep 16-byte rows ``{name, flags, 0, 0}``; 64-bit ones (Spike 3) 24-byte rows
    ``{name, pointer, flags}``. Either way the table opens with an "invalid" row."""
    d = bytes(program)
    if d[:4] != b"\x7fELF" or d[4] not in (1, 2):
        return []
    wide = d[4] == 2
    if wide:
        phoff, = struct.unpack_from("<Q", d, 0x20)
        count, = struct.unpack_from("<H", d, 0x38)
    else:
        phoff, = struct.unpack_from("<I", d, 0x1c)
        count, = struct.unpack_from("<H", d, 0x2c)
    segs = []
    for i in range(count):
        if wide:
            kind, _fl, off, va, _pa, fsz = struct.unpack_from("<IIQQQQ", d, phoff + 56 * i)
        else:
            kind, off, va, _pa, fsz = struct.unpack_from("<5I", d, phoff + 32 * i)
        if kind == 1:
            segs.append((va, off, fsz))
    ptr_fmt, stride = ("<Q", 24) if wide else ("<I", 16)

    def name_at(addr):
        for va, off, fsz in segs:
            if va <= addr < va + fsz:
                o = off + addr - va
                z = d.find(b"\0", o, o + 80)
                t = d[o:z]
                return t.decode() if z > o and re.fullmatch(rb"[a-z][a-z0-9_]{2,70}", t) else None
        return None

    def row(k):
        if wide:
            addr, _p, flags = struct.unpack_from("<3Q", d, k)
            return addr, flags, flags <= 0xFFFF
        addr, flags, z1, z2 = struct.unpack_from("<4I", d, k)
        return addr, flags, not z1 and not z2 and flags <= 0xFFFF

    def rela_flags(k):
        # a position-independent program's table is filled in at load: what matched is its relocation list
        # {where, R_AARCH64_RELATIVE, name}, the name at k. The row's own u16 flags follow the name, 8 bytes past "where".
        where, = struct.unpack_from("<Q", d, k - 16)
        for va, off, fsz in segs:
            if va <= where + 8 < va + fsz - 1:
                at = off + where + 8 - va
                return struct.unpack_from("<H", d, at)[0], at
        return 0, None

    best, o = [], 0
    while True:
        o = d.find(b"invalid\0", o)
        if o < 0:
            return best
        va = next((v + o - off for v, off, fsz in segs if off <= o < off + fsz), None)
        if va is not None:
            ptr, q = struct.pack(ptr_fmt, va), 0
            while True:
                q = d.find(ptr, q)
                if q < 0:
                    break
                if q % 4 == 0 and q + 2 * stride <= len(d) and row(q)[2]:
                    rows, k = [], q + stride
                    while k + stride <= len(d):
                        addr, flags, ok = row(k)
                        nm = name_at(addr) if ok else None
                        if not nm:
                            break
                        at = k + (16 if wide else 4)
                        if wide and k >= 16 and struct.unpack_from("<Q", d, k - 8)[0] == RELA_RELATIVE:
                            flags, at = rela_flags(k)
                        rows.append((nm, flags, at))
                        k += stride
                    if len(rows) > len(best):
                        best = rows
                q += 1
        o += 1


def flagged_program(program, want):
    """*program* with flag_achievement (bit 0) of each property in ``{name: bool}`` *want* set or cleared, the
    same size. The game checks a counter against the achievement list as it changes only when it is set."""
    out = bytearray(program)
    for name, flags, at in property_rows(program):
        if at is not None and name in want and bool(flags & 1) != bool(want[name]):
            out[at] ^= 1
    return bytes(out)


def flagged_dex(text, want):
    """:func:`flagged_program` for the rows a card's mode runtime adds (its dex.cfg): only a number's last digit
    changes, even to odd or back, so the text keeps its size."""
    def fix(m):
        flags = int(m.group(3))
        new = (flags | 1) if want.get(m.group(2), flags & 1) else flags & ~1
        return "%s%s %d" % (m.group(1), m.group(2), new)
    return re.sub(r"(?m)^(prop )(\S+) (\d+)(?=\s*$)", fix, text)


def _rows(program, added=(), stock=None):
    """The property table with the mode runtime's *added* rows, each with its *stock* flags where known."""
    rows = property_table(program)
    rows = rows + list(added) if rows else rows
    return [(n, (stock or {}).get(n, flags)) for n, flags in rows]


def _prefix(names):
    """The leading words most of *names* share (``pok_pk``, ``dnd``), dropped from the titles."""
    words = [n.replace("prop_", "", 1).split("_") for n in names]
    best = []
    for depth in (1, 2):
        heads = ["_".join(w[:depth]) for w in words if len(w) > depth]
        if not heads:
            break
        top = max(set(heads), key=heads.count)
        if heads.count(top) * 3 < len(words) * 2 or len(top.split("_")[-1]) > 4:
            break
        best = top.split("_")
    return best


def _title(name, prefix):
    words = name.replace("prop_", "", 1).split("_")
    if prefix and words[:len(prefix)] == prefix and len(words) > len(prefix):
        words = words[len(prefix):]
    words = [w for w in words if w != "lifetime"] or words
    if len(words) == 1 and words[0].isdigit():
        return "No. " + words[0]
    return " ".join(w.capitalize() for w in words)


def achievement_list(program, added=(), stock=None):
    """The achievement descriptors for the game *program*: each counter at 1, 10, 100 and 1000; a numbered entry
    (Pokemon's Pokedex: pok_pk_0001 ...) once, when found. *added*: rows the card's mode runtime adds."""
    rows = _rows(program, added, stock)
    plain = [n for n, flags in rows if not flags & 1 and not ACH_SKIP.search(n)]
    picked = [n for n, flags in rows if flags & 1] or plain
    if bytes(program)[4:5] == b"\x02" and picked is not plain:
        picked += plain                          # Spike 3 lists every counter: the build marks them all
    prefix = _prefix(picked)
    out = []
    for name in picked:
        title = _title(name, prefix)
        numbered = title.startswith("No. ")
        for tier, (value, points) in enumerate(ACH_TIERS[:1] if numbered else ACH_TIERS, 1):
            label = "%s found" % title if numbered else "%s %d" % (title, value)
            out.append({"code": str(len(out) + 1), "key": "PAD_%s_%d" % (name.upper(), value),
                        "objective": "", "property": name, "achievement_title": label,
                        "category": NUMBERED if numbered else title, "description": label,
                        "points": points, "progress_min": 0, "progress_max": value, "difficulty": str(tier),
                        "icon": icon_entry(ICONS[tier - 1])})
    return out


def icon_bytes(name):
    return (RESOURCES / "icons" / name).read_bytes()


def icon_entry(name):
    """A descriptor's picture: the game asks the agent for *icon_url*, checks it and shows it on the pop-up."""
    return {"name": name.rsplit(".", 1)[0], "file_name": name, "icon_url": ICON_URL + name,
            "file_checksum": hashlib.sha256(icon_bytes(name)).hexdigest()}


def achievements_json(program, added=(), stock=None):
    """``achievements.json`` for padagent: the game's descriptor list, or "" when it has no counters."""
    items = achievement_list(program, added, stock)
    if not items:
        return ""

    def text(rows):
        return json.dumps({"descriptor_version": "1", "achievement_descriptors": rows}, separators=(",", ":"))

    size = len(text(items))
    # a card with hundreds of added Pokemon: the last of those go without a picture, then are left out. The ones before
    # keep their places, and with them the codes players have earned
    for item in reversed(items):
        if size <= MAX_LIST:
            break
        if item["category"] != NUMBERED:
            continue
        plain = {k: "" for k in item["icon"]}
        size -= len(json.dumps(item["icon"], separators=(",", ":"))) - len(json.dumps(plain, separators=(",", ":")))
        item["icon"] = plain
    while size > MAX_LIST:
        size -= len(json.dumps(items.pop(), separators=(",", ":"))) + 1
    return text(items)


def properties_text(program, added=(), stock=None):
    """``properties.txt`` for padagent: "<name> <flags>" per row of the game's property table ("" when none),
    then the *added* rows the card's mode runtime puts after them (PAD-2177).
    padagent saves progress under these names (the game reads back no other) and adds up the 0x80 counters."""
    rows = _rows(program, added, stock)
    return "".join("%s %d\n" % row for row in rows)


def pick_model(codes):
    """One code from :func:`model_codes`: of those sharing the letter of the one nearest the name (stray
    pairs of capitals can sit further up the block), the middle one, which is X8 on D&D, proven there."""
    if not codes:
        return ""
    family = [c for c in codes if c[0] == codes[-1][0]]
    return family[len(family) // 2]


def accepted_models(program):
    """The model codes a 32-bit (Spike 2) game takes in the machine status's ``game_model.number`` (PAD-2187).

    The game stays offline ("INVALID game_number") unless the code's first 4 bytes match one of a few
    strings it keeps behind pointers, compared one after another: ``movw/movt r3, <pointer>; ldr r1, [r3];
    ...; mov r2, #4; bl strncmp``. Godzilla Pro takes T5 05 08 and Godzilla LE T6 0B, not the T8 its title
    block names. Pointers filled in only at run time can't be read and are left out. [] when not found."""
    d = bytes(program)
    if d[:4] != b"\x7fELF" or d[4] != 1:
        return []
    phoff, = struct.unpack_from("<I", d, 0x1c)
    count, = struct.unpack_from("<H", d, 0x2c)
    segs = []
    for i in range(count):
        kind, off, va, _pa, fsz = struct.unpack_from("<5I", d, phoff + 32 * i)
        if kind == 1:
            segs.append((va, off, fsz))

    def word(addr):
        for va, off, fsz in segs:
            if va <= addr and addr + 4 <= va + fsz:
                return struct.unpack_from("<I", d, off + addr - va)[0]
        return None

    def code_at(addr):
        p = word(addr)
        if not p:
            return None                    # run-time pointer (bss) or none
        for va, off, fsz in segs:
            if va <= p and p + 4 <= va + fsz:
                s = d[off + p - va:off + p - va + 4]
                return s[:2].decode() if re.fullmatch(rb"[0-9A-Z]{2}\0\0", s) else ""
        return ""

    hits = []
    for m in re.finditer(re.escape(struct.pack("<I", 0xE5931000)), d):          # ldr r1, [r3]
        o = m.start()
        if o % 4 or o < 24:
            continue
        after = struct.unpack_from("<6I", d, o + 4)
        k = next((n for n, w in enumerate(after) if w == 0xE3A02004), None)     # mov r2, #4
        if k is None or k + 1 >= len(after) or (after[k + 1] & 0x0F000000) != 0x0B000000:   # then bl
            continue
        lo = hi = None
        for j in range(1, 6):
            w, = struct.unpack_from("<I", d, o - 4 * j)
            if (w & 0x0FF0F000) == 0x03003000 and lo is None:                    # movw r3
                lo = (w >> 4 & 0xF000) | (w & 0xFFF)
            if (w & 0x0FF0F000) == 0x03403000 and hi is None:                    # movt r3
                hi = (w >> 4 & 0xF000) | (w & 0xFFF)
        if lo is not None and hi is not None:
            hits.append((o, hi << 16 | lo))
    groups, cur = [], []
    def push_between(a, b):              # a function start (push {..., lr}) splits a run of compares
        return any((w & 0xFFFF4000) == 0xE92D4000 for w in struct.unpack_from("<%dI" % ((b - a) // 4), d, a))

    for o, p in hits:
        if cur and (o - cur[-1][0] > 0x40 or push_between(cur[-1][0], o)):
            groups.append(cur)
            cur = []
        cur.append((o, p))
    if cur:
        groups.append(cur)
    found = []
    for g in groups:
        if len(g) < 2:
            continue
        codes = [code_at(p) for _o, p in g]
        if "" in codes or not any(codes):
            continue
        codes = list(dict.fromkeys(c for c in codes if c))      # once each (Aerosmith compares I5 twice)
        if codes not in found:
            found.append(codes)
    return found[0] if len(found) == 1 else []


def choose_model(title_codes, accepted):
    """The code to report: :func:`pick_model` of the title block's codes when the game takes it (or when
    what it takes is unknown), else the taken code that shares a letter with the title's (T5 on Godzilla
    Pro, T6 on LE, whose title block says T8), else the first taken one."""
    pick = pick_model(title_codes)
    if not accepted or pick in accepted:
        return pick
    letters = {c[0] for c in title_codes}
    return next((c for c in accepted if c[0] in letters), accepted[0])


def cfg_text(team, model="", title=""):
    """``padinsider.cfg`` for *team* (already cleaned), naming the game's *model* and *title* codes when known."""
    lines = ["# Home Team for padagent (PAD-2091): user <uuid> <initials> <name>"]
    if model:
        lines.append("model %s" % model)
    if title:
        lines.append("title %s" % title)
    for p in clean_team(team):
        lines.append("user %s %s %s" % (p["uuid"], p["initials"], p["name"]))
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ the start-up script
def monitor_text(text, on):
    """Stern's ``conagent_monitor`` with the hook block on or off. ExtrasError when it is not a known form."""
    if HOOK_BEGIN in text:
        i = text.index(HOOK_BEGIN)
        j = text.find(HOOK_END, i)
        if j < 0:
            raise ExtrasError(NOT_STOCK)
        j = text.find("\n", j)
        j = j + 1 if j >= 0 else len(text)
        if text.startswith("\n", j):                        # the blank line put after the block
            j += 1
        text = text[:i] + text[j:]
    form = next((f for f in FORMS if f[0] in text and f[1] in text), None)
    if not text.startswith("#!/bin/sh") or form is None:
        raise ExtrasError(NOT_STOCK)
    if not on:
        return text
    i = text.index(form[0])
    return text[:i] + form[2] + "\n" + text[i:]


def _agent_sha(platform):
    return AGENT64_SHA256 if platform == SPIKE3 else AGENT_SHA256


def agent_bytes(platform=SPIKE2):
    data = (AGENT64 if platform == SPIKE3 else AGENT).read_bytes()
    if hashlib.sha256(data).hexdigest() != _agent_sha(platform):
        raise ExtrasError("The Offline Insider file that ships with the app is not the one it was built with.")
    return data


# ------------------------------------------------------------------ the card
def _read(reader, path, limit=64 << 10):
    try:
        return ssh_card._read(reader, path, limit)
    except ExtrasError:
        raise ExtrasError("An Offline Insider system file on the card has an unsafe type or size.") from None


def inspect_root(reader, platform=SPIKE2):
    """``{"enabled", "hooked", "file", "cfg", "ach", "props", "icons"}`` for a Spike 2 or Spike 3 system partition."""
    script = _read(reader, MONITOR)
    if not script:
        raise ExtrasError(NOT_STOCK)
    text = script.decode("utf-8", "replace")
    monitor_text(text, True)                                # refuses a script that is not a known form
    there = ssh_card._node(reader, BIN) is not None
    agent = _read(reader, BIN, 4 << 20) if there else b""
    cfg = _read(reader, CFG).decode("utf-8", "replace") if ssh_card._node(reader, CFG) is not None else ""
    ach = _read(reader, ACH, 4 << 20).decode("utf-8", "replace") if ssh_card._node(reader, ACH) is not None else ""
    props = _read(reader, PROPS).decode("utf-8", "replace") if ssh_card._node(reader, PROPS) is not None else ""
    icons = ssh_card._node(reader, ICON_DIR) is not None and all(
        ssh_card._node(reader, ICON_DIR + "/" + n) is not None
        and _read(reader, ICON_DIR + "/" + n) == icon_bytes(n) for n in ICONS)
    hooked = HOOK_BEGIN in text
    return {"enabled": bool(hooked and agent and hashlib.sha256(agent).hexdigest() == _agent_sha(platform)),
            "hooked": hooked, "file": there, "cfg": cfg, "ach": ach, "props": props, "icons": icons}


def inspect_image(path, *, allow_pending=False, key_source=None):
    """Never raises: ``{"supported", "reason", "enabled", "platform", ...}`` (and ``"partition"``) for the card at
    *path*. A Spike 3 card is looked into with the owner's key *key_source*."""
    platform = ""
    try:
        ssh_card._regular(path, allow_pending=allow_pending)
        with open(path, "rb") as f:
            parts = ssh_card._partitions(f)
            p2 = next((p for p in parts if p[0] == 2 and p[1] == 0x83), None)
            if p2 is None:
                raise ExtrasError(NOT_SPIKE2)
            f.seek(p2[2])
            luks = f.read(6) == b"LUKS\xba\xbe"
            if not luks:
                platform = SPIKE2
                info = inspect_root(Ext4Reader(f, p2[2], p2[3]), SPIKE2)
        if luks:
            platform = SPIKE3
            from . import ssh_spike3
            with ssh_spike3.open_rootfs(path, key_source=key_source) as vol:
                reader = Ext4Reader(vol, 0, vol.size)
                if b"Stern Pinball Spike 3" not in (_read(reader, "/etc/issue") or b""):
                    raise ExtrasError(NOT_SPIKE2)
                info = inspect_root(reader, SPIKE3)
        info.update(supported=True, reason="", partition=p2, platform=platform)
        return info
    except (OSError, ValueError, Ext4Error, struct.error, ExtrasError) as e:
        reason = str(e) or NOT_SPIKE2
        if "before configuring SSH" in reason:
            reason = NO_KEY
        return {"supported": False, "reason": reason, "enabled": False, "platform": platform}


def validate_request(original, project, key_source=None):
    """The project's choice when a build must apply it (on, or off with a card that may carry it), else None."""
    if not project or not os.path.isdir(project):
        return None
    raw = staged_changes.load(project).get(STAGED_KEY)
    if not isinstance(raw, dict):
        return None
    config = load(project)
    info = inspect_image(original, key_source=key_source)
    if not info["supported"]:
        if not config["on"]:
            return None
        raise ExtrasError(info["reason"])
    return config


def _stop(cancel):
    if cancel is not None and cancel():
        raise ExtrasError("The Offline Insider preparation was canceled.")


def _command(ex, program, *args):
    try:
        return ssh_card._command(ex, program, *args)
    except ExtrasError:
        raise ExtrasError("Offline Insider preparation failed running %s; no completed build was produced."
                          % program) from None


def prepare_rootfs(part, work, config, cancel=None, platform=SPIKE2):
    """Bring the scratch ext filesystem *part* to *config* (on with its Home Team, or off), checked after."""
    part, work = Path(part), Path(work)
    size = part.stat().st_size
    on = config["on"]
    cfg = cfg_text(config["team"], config.get("model", ""), config.get("title", ""))
    ach = config.get("achievements", "") if on else ""
    props = config.get("properties", "") if on else ""
    ex = create_executor()
    _stop(cancel)
    exec_part = ex.to_exec_path(str(part))
    _command(ex, "e2fsck", "-fn", exec_part)
    commands = []

    def stage(name, data):
        staged = work / name
        staged.write_bytes(data)
        src = ex.to_exec_path(str(staged))
        if any(c in src for c in ('"', "\n", "\r", "\\")):
            raise ExtrasError("The staging path contains unsupported filesystem-tool characters.")
        return src

    def put(reader, dest, src, mode):
        node = ssh_card._node(reader, dest)
        if node is not None:
            if stat.S_IFMT(node["mode"]) != stat.S_IFREG or node["links"] != 1:
                raise ExtrasError("An Offline Insider destination on the card is a link or hard-linked file.")
            commands.append("rm %s" % dest)
        commands.append('write "%s" %s' % (src, dest))
        for field, val in (("mode", "0100%o" % mode), ("uid", "0"), ("gid", "0")):
            commands.append("set_inode_field %s %s %s" % (dest, field, val))

    with part.open("rb") as f:
        r = Ext4Reader(f, 0, size)
        state = inspect_root(r, platform)
        script = _read(r, MONITOR).decode("utf-8")
        want_script = monitor_text(script, on)
        if on:
            for path in DIRS + (ICON_DIR,):
                node = ssh_card._node(r, path)
                if node is None:
                    commands.append("mkdir %s" % path)
                elif stat.S_IFMT(node["mode"]) != stat.S_IFDIR:
                    raise ExtrasError("An Offline Insider folder on the card is a link or special file.")
            if not state["enabled"] or not state["file"]:
                put(r, BIN, stage("padagent", agent_bytes(platform)), 0o755)
            if state["cfg"] != cfg:
                put(r, CFG, stage("padinsider.cfg", cfg.encode("utf-8")), 0o644)
            if state["ach"] != ach:
                if ach:
                    put(r, ACH, stage("achievements.json", ach.encode("utf-8")), 0o644)
                else:
                    commands.append("rm %s" % ACH)
            if state.get("props", "") != props:
                if props:
                    put(r, PROPS, stage("properties.txt", props.encode("utf-8")), 0o644)
                else:
                    commands.append("rm %s" % PROPS)
            if not state["icons"]:
                for name in ICONS:
                    put(r, ICON_DIR + "/" + name, stage(name, icon_bytes(name)), 0o644)
        else:
            for path in (BIN, CFG, ACH, PROPS) + tuple(ICON_DIR + "/" + n for n in ICONS):
                if ssh_card._node(r, path) is not None:
                    commands.append("rm %s" % path)
            if ssh_card._node(r, ICON_DIR) is not None:
                commands.append("rmdir %s" % ICON_DIR)
            if ssh_card._node(r, DIR) is not None:
                commands.append("rmdir %s" % DIR)
        monitor = ssh_card.script_dest(r, MONITOR, "Offline Insider")
        if want_script != script:
            put(r, monitor, stage("conagent_monitor", want_script.encode("utf-8")), 0o755)
    if commands:
        script_file = work / "debugfs.commands"
        script_file.write_text("\n".join(commands) + "\n")
        _command(ex, "debugfs", "-w", "-f", ex.to_exec_path(str(script_file)), exec_part)
    _command(ex, "e2fsck", "-fn", exec_part)
    with part.open("rb") as f:
        r = Ext4Reader(f, 0, size)
        after = inspect_root(r, platform)
        if (after["enabled"] != on or _read(r, MONITOR).decode("utf-8") != want_script
                or after["ach"] != ach or after["icons"] != on
                or (on and after["cfg"] != cfg) or (not on and (after["file"] or after["cfg"]))):
            raise ExtrasError("The Offline Insider files did not read back from the card as written.")


def note(config):
    if not config["on"]:
        return "Offline Insider: off, Insider Connected goes to Stern as it always has."
    n = len(config["team"])
    return ("Offline Insider: on, logins, progress and achievements are kept on the machine (%d Home Team "
            "player%s)." % (n, "" if n == 1 else "s"))


HOME_TEAM_SETTING = "AD_INSIDER_CONNECTED_HOME_TEAM_ACTIVE_MODE"
HOME_TEAM_ON = 2  # 0 off, 1 on free play only, 2 on with coins too; the game ships it at 0


def home_team_default(output, log=None, platform=SPIKE2, key_source=None):
    """Make ENABLE HOME TEAM default to on (free play and coins) on the built image, so the
    Home Team can log in at Start.  A game without the setting, or with it already on, is left
    alone.  Runs before the Default Settings preset is applied, so an owner's own choice wins.
    Returns True when the default was changed."""
    if platform == SPIKE3:                                  # through the encrypted games volume (PAD-1998)
        from ..plugins.stern import spike3_settings
        if not spike3_settings.bake(output, {HOME_TEAM_SETTING: HOME_TEAM_ON}, log=log, key_source=key_source):
            return False
        if log:
            log("Offline Insider: Home Team is on by default (free play and coin play).", "info")
        return True
    try:
        from ..plugins.stern.adjustments import resolve_overrides
        from ..plugins.stern.explorer import CardImage
        with CardImage(output) as c:
            table, part, path = c.adjustment_table()
            if HOME_TEAM_SETTING not in table.by_name:
                return False
            if table.get(HOME_TEAM_SETTING)["default"] == HOME_TEAM_ON:
                return False
            overrides, ranges = resolve_overrides(
                lambda n: table.get(n) if n in table.by_name else None, {HOME_TEAM_SETTING: HOME_TEAM_ON}, {})
            if not overrides:
                return False
            c.write_adjustment_defaults(part, path, table, overrides, log=log, ranges=ranges)
    except (ValueError, FileNotFoundError):  # no game program on the card, or one we can't read
        return False
    if log:
        log("Offline Insider: Home Team is on by default (free play and coin play).", "info")
    return True


def achievement_marks(achievements, properties, on):
    """``{property: marked}`` for the game program: with Offline Insider *on* every counter on the achievement list
    (the text *achievements*), off those same counters as the game ships them (*properties*, the card's
    properties.txt)."""
    try:
        listed = {i["property"] for i in json.loads(achievements or "{}").get("achievement_descriptors", [])}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}
    flags = stock_flags(properties)
    return {n: on or bool(flags[n] & 1) for n in listed if n in flags}


def mark_achievements(output, want, log=None, platform=SPIKE2, key_source=None):
    """Write :func:`achievement_marks` *want* into the game program of the built image *output*, so an award
    comes the moment it is earned. Returns True when the program changed."""
    if not want:
        return False
    if platform == SPIKE3:
        from ..plugins.stern import spike3_settings
        return bool(spike3_settings.mark_achievements(output, want, log=log, key_source=key_source))
    from ..plugins.stern.explorer import CardImage
    try:
        with CardImage(output) as c:
            _table, part, path = c.adjustment_table()
            raw = c.read_firmware(part, path)
            new = flagged_program(raw, want)
            if new == raw:
                return False
            c.replace_file_bytes(part, path, c._with_validator_off(new, log))
    except (ValueError, FileNotFoundError):  # no game program on the card, or one we can't read
        return False
    return True


def apply_to_build(original, output, config, log=None, cancel=None, key_source=None):
    """Put *config* on the built image *output* (never *original*), or raise. Returns the summary line."""
    if config is None:
        return ""
    ssh_card._regular(original)
    ssh_card._regular(output, allow_pending=True, writable=True)
    if os.path.samefile(original, output):
        raise ExtrasError("Offline Insider preparation must not write the original image.")
    on = config["on"]
    keys = None
    platform = inspect_image(original, key_source=key_source).get("platform")
    if platform == SPIKE3:
        from . import ssh_spike3
        try:
            keys = ssh_spike3.key_for(original, key_source)
        except ExtrasError:
            if not on:
                return ""
            raise ExtrasError(NO_KEY) from None
    dest = inspect_image(output, allow_pending=True, key_source=keys)
    if not dest["supported"]:
        if not on:
            return ""
        raise ExtrasError(dest["reason"])
    if on:
        config = dict(config, **card_game(output, platform, keys, stock_flags(dest.get("props", ""))))
        marks = achievement_marks(config["achievements"], config["properties"], True)
    else:
        marks = achievement_marks(dest.get("ach", ""), dest.get("props", ""), False)

    def program():
        mark_achievements(output, marks, log, platform, keys)
        if on:
            home_team_default(output, log, platform, keys)

    if dest["enabled"] == on and (not on and not (dest["hooked"] or dest["file"])
                                  or on and dest["cfg"] == cfg_text(config["team"], config["model"], config["title"])
                                  and dest["ach"] == config["achievements"] and dest["icons"]
                                  and dest.get("props", "") == config["properties"]):
        if on:
            program()
        if log and on:
            log(note(config), "info")
        return note(config) if on else ""
    _stop(cancel)

    def prepare(part, work):
        prepare_rootfs(part, work, config, cancel, platform)

    if platform == SPIKE3:
        from . import ssh_spike3
        ssh_spike3.rewrite_rootfs(output, prepare, keys, cancel=cancel, what="Offline Insider", stop=_stop)
    else:
        _, _, start, size = dest["partition"]
        if shutil.disk_usage(Path(output).parent).free < size + (48 << 20):
            raise ExtrasError("Not enough free space to prepare Offline Insider on the system partition.")
        ssh_card.rewrite_partition(output, start, size, prepare, cancel, what="Offline Insider", stop=_stop)
    if inspect_image(output, allow_pending=True, key_source=keys).get("enabled") != on:
        raise ExtrasError("The Offline Insider choice on the built image did not read back as written.")
    program()
    if log:
        log(note(config), "info")
    return note(config)
