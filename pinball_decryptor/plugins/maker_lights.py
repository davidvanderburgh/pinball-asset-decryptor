"""PAD-2139: light shows of your own for the cabinet lights of JJP, Spooky, Pinball Brothers and
Barrels of Fun games.

The Stern Expression Lights tab (PAD-1040, :mod:`.stern.cab_shows`) on the other makers: the same shows (a name, a
song, loop, two lanes of steps, each step a pattern of :data:`.stern.cab_shows.FX` the runtimes paint with the same
arithmetic as Stern's ``pad_mode_runtime.c`` "CAB FX"), the same page. What differs:

* the lights are the title's own lamps, read off its port (``port["lamps"]``): rows of numbered lamps whose names say
  they are on the cabinet (lane 0, "Cabinet": ``lp_cab``, the rails) or the backbox (lane 1, "Backbox": the back
  panel, backboard, marquee, topper). :func:`layout` places them as the page draws them; the order is the lights'
  number ``k`` the patterns use, the same on the page and in the runtime.
* a song is a name, not a Stern sound slot: the stem of the file the game plays (``BG_Main.ogg`` -> ``bg_main``), a
  JJP ``se_`` sound by its name without ``se_`` (``se_BG_Main`` -> ``bg_main``: its file). :func:`song_key`.
* the shows live in the title's mode folder (the Modes tab's), in one file, ``lights.show``
  (:data:`FILE`), which the Modes build copies to the card with the modes, and which the title's runtime reads.

``lights.show`` (text, one record a line; names last, as they may hold spaces)::

    # PAD-2139 light shows
    light <lane 0|1> <side -1|0|1> <u 0..999> <lamp name>
    show <loop 0|1> <name>
    song <song key>                       (or no line: the show has no song yet and never plays)
    <blades|speakers> <fx> <ms> <rrggbb> <rrggbb> <rate> <blend>

``blades`` is lane 0 (the cabinet's lights), ``speakers`` lane 1 (the backbox's): Stern's lane words, kept so a show
copies between makers whole.
"""

import os
import re
import zlib

from .stern import cab_shows as CS

FILE = "lights.show"
#: the most shows a maker's player reads (tools/jjp_emu/lightshow.h LS_SHOWS); a Stern card takes more
SHOWS_MAX = 32
#: the most lights a title's shows paint (Elton John: 920)
LIGHTS_MAX = 1024
#: a row needs at least this many lamps to be a strip of cabinet lights (the single spots and flashers are not)
ROW_MIN = 4
#: the patterns a maker's runtime paints (Stern's own two, "game" and "rec", read Stern's program and recordings)
FX_KEYS = tuple(k for k in CS.FX if k not in (CS.GAME, CS.REC))

#: words of a lamp row's name that put it on the cabinet (lane 0) or the backbox (lane 1)
CAB_WORDS = frozenset(("cab", "cabinet", "rail", "rails", "hotrail", "hotrails", "blade", "blades"))
BOX_WORDS = frozenset(("backbox", "backpanel", "backboard", "marquee", "topper", "speaker", "speakers"))
#: words that put a row elsewhere whatever else it says (Elton John's playfield marquee letters)
NOT_WORDS = frozenset(("pf", "playfield", "unused", "spare"))
LEFT_WORDS = frozenset(("l", "left", "lh"))
RIGHT_WORDS = frozenset(("r", "right", "rh"))

#: maker key -> (its Modes capability, its custom_modes module's import path)
MAKERS = {
    "jjp": ("jjp_modes", "pinball_decryptor.plugins.jjp.custom_modes"),
    "spooky": ("spooky_modes", "pinball_decryptor.plugins.spooky.custom_modes"),
    "pb": ("pb_modes", "pinball_decryptor.plugins.pb.custom_modes"),
    # parity: AP's games and DP's The Big Lebowski have no strips of cabinet or backbox lights
    "bof": ("bof_modes", "pinball_decryptor.plugins.bof.custom_modes"),
}
MAKER_NAMES = {"jjp": "JJP", "spooky": "Spooky", "pb": "Pinball Brothers", "bof": "Barrels of Fun"}
#: PAD-2139: what the maker calls these lights, the page's name on its games (Stern's "Expression lights" is
#: Stern's own; JJP calls its cabinet strips "Hot Rails")
PAGE_NAMES = {"jjp": "Hot rails"}
PAGE_NAME = "Expression lights"


def page_name(maker):
    """The page's name on *maker*'s games."""
    return PAGE_NAMES.get(maker or "", PAGE_NAME)


#: the lane words on the page, per maker
LANE_WORDS = ("Cabinet", "Backbox")

NO_CARD = "Pick the game's card on Select card first: the shows are kept with that game's modes."
NO_PORT = "The app does not know %s's lamps yet, so it cannot make light shows for it."
NO_LIGHTS = ("%s has no strips of cabinet or backbox lights the app can find: its lamps are all on the playfield or "
             "single lights, so there is nothing for a light show to paint.")
NO_RUN = "%s cannot run the app's modes, and its light shows ride the same runtime."


def maker_module(maker):
    """The custom_modes module of *maker* (``jjp``, ``spooky``, ``pb``), or None."""
    import importlib
    got = MAKERS.get(maker)
    return importlib.import_module(got[1]) if got else None


def maker_of(mfr):
    """The maker key of a manufacturer whose Modes this page rides (its capability), or ""."""
    caps = getattr(mfr, "capabilities", None)
    for key, (cap, _mod) in MAKERS.items():
        if caps is not None and getattr(caps, cap, False):
            return key
    return ""


# ---- the lights --------------------------------------------------------------------------------------------------
def words(name):
    """A lamp name's words, lower case: ``lp_l_rail`` -> l rail, ``BackboardLED`` -> backboard led."""
    n = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    n = re.sub(r"([A-Za-z])(\d)|(\d)([A-Za-z])", lambda m: " ".join(g for g in m.groups() if g), n)
    return [w.lower() for w in re.split(r"[^A-Za-z0-9]+", n) if w]


def _split(name):
    """``(row, number)`` of a numbered lamp (``lp_cab_012`` -> (``lp_cab``, 12)), or (name, None)."""
    m = re.match(r"^(.*?[A-Za-z0-9])[ _-](\d+)$", name) or re.match(r"^(.*?[A-Za-z])(\d+)$", name)
    return (m.group(1), int(m.group(2))) if m else (name, None)


def rows(lamps):
    """The title's strips of cabinet and backbox lights: ``[{row, lane, side, lamps: [name...]}]`` in a fixed order
    (lane 0 first, then by side and name), each row's lamps by their number."""
    got = {}
    for n in lamps or ():
        if not isinstance(n, str):
            continue
        row, num = _split(n)
        if num is None:
            continue
        got.setdefault(row, []).append((num, n))
    out = []
    for row, items in got.items():
        if len(items) < ROW_MIN:
            continue
        w = set(words(row))
        if w & NOT_WORDS:
            continue
        lane = 0 if w & CAB_WORDS else 1 if w & BOX_WORDS else None
        if lane is None:
            continue
        side = -1 if w & LEFT_WORDS else 1 if w & RIGHT_WORDS else 0
        out.append({"row": row, "lane": lane, "side": side, "lamps": [n for _num, n in sorted(items)]})
    out.sort(key=lambda r: (r["lane"], r["side"], _natural(r["row"])))
    return out


def _natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def layout(lamps):
    """The page's drawing of the title's cabinet and backbox lights, in the order the runtime numbers them:
    ``[{name, lane, side, u, x, y, row, r}]`` (``u`` 0..999 along its strip, from the bottom of a cabinet strip and
    the left of a backbox one; ``side`` -1 left, 1 right, 0 middle; ``r`` the dot's radius in the drawing). A cabinet
    strip with no side (JJP's ``lp_cab``, one strip round the cabinet) is half on each side: its first half the left,
    from the front up, its second the right."""
    cols = {-1: [], 1: []}                # lane 0: the cabinet's columns of lights, each [(name, side, u)]
    box = []                              # lane 1: the backbox's rows
    for r in rows(lamps):
        names = r["lamps"]
        if r["lane"] == 0:
            if r["side"]:
                cols[r["side"]].append([(n, r["side"], _u(i, len(names))) for i, n in enumerate(names)])
            else:
                h = (len(names) + 1) // 2
                left, right = names[:h], names[h:]
                cols[-1].append([(n, -1, _u(i, len(left))) for i, n in enumerate(left)])
                if right:
                    cols[1].append([(n, 1, _u(i, len(right))) for i, n in enumerate(right)])
        else:
            box.append(r)
    out = []
    for side in (-1, 1):
        for j, col in enumerate(cols[side]):
            x = 46 + 12 * j if side < 0 else 254 - 12 * j
            for name, s, u in col:
                out.append({"name": name, "lane": 0, "side": s, "u": u, "x": x, "y": round(600 - u * 440 / 999, 1),
                            "row": 0})
    nb = len(box)
    for i, r in enumerate(box):
        names = r["lamps"]
        y = 14 + (i + 0.5) * 116 / nb
        x0, x1 = (50, 145) if r["side"] < 0 else (155, 250) if r["side"] > 0 else (50, 250)
        gap = (x1 - x0) / max(1, len(names))
        rad = round(max(1.2, min(5.5, gap / 2 - 0.3, 116 / nb / 2 - 0.3)), 1)
        for k, n in enumerate(names):
            u = _u(k, len(names))
            out.append({"name": n, "lane": 1, "side": r["side"], "u": u, "x": round(x0 + (k + 0.5) * gap, 1),
                        "y": round(y, 1), "row": 1, "r": rad})
    return out[:LIGHTS_MAX]


def _u(i, n):
    return 0 if n < 2 else round(i * 999 / (n - 1))


# ---- songs -------------------------------------------------------------------------------------------------------
def song_key(name):
    """The name a show's song goes by, as every runtime compares it: the file's stem, lower case, a JJP sound's
    ``se_`` taken off (``sound/music/BG_Main.ogg``, ``se_BG_Main`` -> ``bg_main``)."""
    s = os.path.basename(str(name or "").replace("\\", "/")).strip()
    s = re.sub(r"\.(ogg|wav|flac|opus|mp3|m4a|aiff?)$", "", s, flags=re.I)
    s = s.lower()
    return s[3:] if s.startswith("se_") and len(s) > 3 else s


def song_slot(key):
    """The page's number for a song (its slot: an int, as Stern's are)."""
    return zlib.crc32(song_key(key).encode("utf-8")) & 0x7fffffff


MUSIC_WORDS = frozenset(("bg", "bgm", "music", "song", "theme", "mus", "track"))


def port_songs(maker, port):
    """The music the title's port names: ``[{key, name}]`` (no files: the song list's names when the project has no
    audio of the game's). JJP: its ``se_BG_`` sounds; Spooky: its ``music``; PB: sounds whose name says music."""
    port = port or {}
    names = []
    if maker == "bof":          # PAD-2358: its port names no music, and a sound there goes by another name than its file
        return names
    if maker == "spooky":
        names = [n for n in port.get("music") or () if isinstance(n, str)]
    else:
        for n in port.get("sounds") or ():
            if not isinstance(n, str):
                continue
            w = set(words(n[3:] if n.lower().startswith("se_") else n))
            if (maker == "jjp" and n.lower().startswith("se_bg_")) or (maker != "jjp" and w & MUSIC_WORDS):
                names.append(n)
    seen, out = set(), []
    for n in names:
        k = song_key(n)
        if k and k not in seen:
            seen.add(k)
            out.append({"key": k, "name": n[3:] if n.lower().startswith("se_") else n})
    return out


# ---- the file ----------------------------------------------------------------------------------------------------
def _hex6(c):
    return str(c or "#000000").lstrip("#").lower()[:6] or "000000"


def text(lights, shows):
    """``lights.show`` for *lights* (:func:`layout`'s) and *shows* (cab_shows' shows, each with ``song``: a
    :func:`song_key` or "")."""
    out = ["# PAD-2139 light shows: the cabinet lights a show paints, then the shows (pad-triage's Expression lights "
           "tab writes this file; the title's mode runtime reads it)"]
    for l in lights[:LIGHTS_MAX]:
        out.append("light %d %d %d %s" % (l["lane"], l["side"], l["u"], l["name"]))
    for s in shows[:SHOWS_MAX]:
        out.append("show %d %s" % (1 if s.get("loop") else 0, s["name"]))
        if s.get("song"):
            out.append("song %s" % s["song"])
        for lane in CS.LANES:
            if CS.RIGHT[lane] in CS.lanes_of(s):         # PAD-2675: its right side plays the _r steps
                out.append("split %s" % lane)
        for lane in CS.lanes_of(s):
            for st in s.get(lane) or ():
                if st["fx"] not in FX_KEYS:
                    continue
                out.append("%s %s %d %s %s %d %d" % (lane, st["fx"], st["ms"], _hex6(st["a"]), _hex6(st["b"]),
                                                     st.get("rate", 0), st.get("blend", 0)))
    return "\n".join(out) + "\n"


def parse(raw):
    """``(lights, shows)`` read back from ``lights.show`` text (cab_shows' normalized shows, each with ``song`` and
    the page's ``slot``); a line it does not know is skipped."""
    lights, shows = [], []
    cur = None
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        head, _, rest = line.partition(" ")
        if head == "light":
            p = rest.split(" ", 3)
            if len(p) == 4:
                try:
                    lights.append({"lane": int(p[0]), "side": int(p[1]), "u": int(p[2]), "name": p[3]})
                except ValueError:
                    pass
        elif head == "show":
            loop, _, name = rest.partition(" ")
            cur = {"name": name.strip()[:CS.NAME_MAX] or "Show", "loop": loop == "1", "slot": None, "song": "",
                   "blades": [], "speakers": []}
            shows.append(cur)
        elif head == "song" and cur is not None:
            cur["song"] = song_key(rest)
            cur["slot"] = song_slot(cur["song"]) if cur["song"] else None
        elif head == "split" and rest.strip() in CS.LANES and cur is not None:
            cur.setdefault(CS.RIGHT[rest.strip()], [])
        elif cur is not None and head in CS.lanes_of(cur):
            p = rest.split()
            if len(p) == 6 and p[0] in FX_KEYS:
                try:
                    cur[head].append(CS.norm_step({"fx": p[0], "ms": int(p[1]), "a": "#" + p[2], "b": "#" + p[3],
                                                   "rate": int(p[4]), "blend": int(p[5])}))
                except ValueError:
                    pass
    out = []
    for s in shows:
        song = s["song"]
        n = CS.norm_show(s)
        n["song"], n["slot"] = song, (song_slot(song) if song else None)
        out.append(n)
    return lights, out


def path(folder):
    return os.path.join(folder, FILE)


def load(folder):
    """The shows in *folder*'s ``lights.show`` (``[]`` when it has none)."""
    try:
        with open(path(folder), encoding="utf-8") as f:
            return parse(f.read())[1]
    except OSError:
        return []


def save(folder, lights, shows):
    """Write *folder*'s ``lights.show`` (taken away when there are no shows)."""
    p = path(folder)
    if not shows:
        try:
            os.remove(p)
        except OSError:
            pass
        return
    os.makedirs(folder, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text(lights, shows))
    os.replace(tmp, p)


def norm_show(show, songs_by_slot):
    """A show from the page, normalized, its ``song`` from its slot (*songs_by_slot*: ``{slot: key}``); the steps
    only of the patterns these runtimes paint."""
    s = CS.norm_show(show)
    CS.join_tiers(s)                                    # PAD-2677: only Spike 3's speaker panel has a top and a bottom
    for lane in CS.lanes_of(s):
        s[lane] = [st for st in s[lane] if st["fx"] in FX_KEYS]
    s["song"] = songs_by_slot.get(s["slot"], show.get("song") or "") if s["slot"] is not None else ""
    if s["song"] and s["slot"] is None:
        s["slot"] = song_slot(s["song"])
    return s


# ---- a title -----------------------------------------------------------------------------------------------------
def title_refusal(maker, label, port, can_run=True):
    """Why *label* takes no light shows, in words ("" when it does)."""
    name = MAKER_NAMES.get(maker, maker)
    if not label:
        return NO_CARD
    if not port:
        return NO_PORT % (label or "this %s game" % name)
    if not can_run:
        return NO_RUN % label
    if not layout(port.get("lamps")):
        return NO_LIGHTS % label
    return ""
