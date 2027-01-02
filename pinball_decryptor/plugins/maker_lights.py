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
    added <ver> <the owner's file name>   (PAD-2639: only with that file, added to the song in the Audio tab)
    play <music mode> <file in sounds/>   (the same file as the machine has it; mode 0: any)
    <blades|speakers> <fx> <ms> <rrggbb> <rrggbb> <rate> <blend>
    rec <i> <file in cab_rec/>            (PAD-2688, before the shows: light by light pattern i)
    recmap <i> <first k> <src> <src> ...  (which of its lights the title's lights from k on play, -1 none; none: its own)
    <blades|speakers> rec <ms> <i> <again> <from ms> <blend>    (i and again in hex, six digits, as a color)

``blades`` is lane 0 (the cabinet's lights), ``speakers`` lane 1 (the backbox's): Stern's lane words, kept so a show
copies between makers whole.

PAD-2639: a show with ``added`` is for one of the files the owner added to its song (*ver* is
:func:`.stern.sound_modes.eq_key`: ``2`` music mode 2's file, ``t3`` the song's file 3 in turn, ``m2t3`` mode 2's file 3
in turn). The machine knows that file as ``sounds/sNNN.ext``, a number the Write gives out, so the Write notes in
``sounds.cfg`` which is which (:func:`placed_line`) and ``play`` says it to the player. A show with ``added`` and no
``play`` never plays: its file is not on the machine. A song's plain show plays with the game's own recording and with
every added file that has no show of its own.

PAD-2688: a light by light pattern (:mod:`.stern.cab_rec`, the same files) is in ``cab_rec/`` of the title's mode folder,
beside lights.show. Only the ones a show plays go on the machine (tools/jjp_emu/mkjjpmodes.py ``light_files``).
"""

import os
import re
import zlib

from .stern import cab_shows as CS

FILE = "lights.show"
#: the most shows a maker's player reads (tools/jjp_emu/lightshow.h LS_SHOWS), as many as a Stern card takes
SHOWS_MAX = 128
#: the most lights a title's shows paint (Elton John: 920)
LIGHTS_MAX = 1024
#: a row needs at least this many lamps to be a strip of cabinet lights (the single spots and flashers are not)
ROW_MIN = 4
#: the patterns a maker's runtime paints
# parity: "game" reads the frames of a game's own shows out of a Stern program; these makers' games start theirs from code
FX_KEYS = tuple(k for k in CS.FX if k != CS.GAME)
#: a recmap line's numbers (the C player reads lines of 511 characters)
_MAP_LINE = 64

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
#: Stern's own; JJP calls its cabinet strips "Hot Rails"). The other three have no brand name for them (PAD-2639), so
#: theirs is what the games' own lamp names and the makers' sites say: BACKBOARD and backpanel lamps on Spooky,
#: SPEAKER_LEFT / SPEAKER_RIGHT on Barrels of Fun ("Light-up speakers"), BACKBOX on Pinball Brothers
PAGE_NAMES = {"jjp": "Hot rails", "spooky": "Backboard lights", "bof": "Speaker lights", "pb": "Backbox lights"}
PAGE_NAME = "Expression lights"


def page_name(maker):
    """The page's name on *maker*'s games."""
    return PAGE_NAMES.get(maker or "", PAGE_NAME)


#: the lane words on the page; :func:`lane_words` has a maker's own
LANE_WORDS = ("Cabinet", "Backbox")
_UPPER_LANE = {"spooky": "Backboard", "bof": "Speakers"}
#: where those lights are, for the page's intro and the lane's tooltip
_WHERE = {"spooky": "on the game's backboard", "bof": "around the game's speakers"}


def lane_words(maker):
    """The page's two lane names on *maker*'s games."""
    return (LANE_WORDS[0], _UPPER_LANE.get(maker, LANE_WORDS[1]))


def lane_lights(maker, lane):
    """The lights of *lane* in a sentence: "backboard lights"."""
    return "%s lights" % (lane_words(maker)[lane].lower() if lane == 0 or maker != "bof" else "speaker")


def where(maker, lights):
    """Where the lights above the playfield are: "around the game's speakers and on its topper"."""
    topper = any("topper" in words(l["name"]) for l in lights or [])
    return _WHERE.get(maker, "on the game's backbox") + (" and on its topper" if topper else "")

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


#: what a row of lights is part of, by a word of its name: its label in the light by light editor, and its key for an AI
_PARTS = (("topper", "topper"), ("marquee", "marquee"), ("backboard", "backboard"), ("backpanel", "back panel"),
          ("speaker", "speaker"), ("speakers", "speaker"))
_RAILS = frozenset(("rail", "rails", "hotrail", "hotrails"))


def _name_rows(lights, of):
    """PAD-2688: each of *lights* told which row it is in: ``strip`` its key (``backbox_marquee_3``), ``strip_name`` its
    label ("Marquee, row 3") and ``v`` its height among the lane's rows of its side (0..999). *of*: each light's
    ``(lane, side, n, the port's row)``, the rows of a lane numbered from the outside in, or from the top down."""
    rows_, names = list(dict.fromkeys(of)), {}
    for lane, side, n, row in rows_:
        w = set(words(row))
        what = ("rail" if w & _RAILS else "") if lane == 0 else next((p for k, p in _PARTS if k in w), "")
        names[(lane, side, n, row)] = (lane, side, what)
    keys, labels, v = {}, {}, {}
    for r in rows_:
        lane, side, what = names[r]
        same = [x for x in rows_ if names[x] == names[r]]
        word = {-1: "left", 1: "right"}.get(side, "")
        nr = same.index(r) + 1 if len(same) > 1 else 0
        keys[r] = "_".join([("cabinet", "backbox")[lane], *([word] if word else []), *([what.replace(" ", "_")] if what else []),
                            *([str(nr)] if nr else [])])
        label = " ".join([*([word] if word else []), what or ("side" if lane == 0 else "backbox")])
        labels[r] = label[0].upper() + label[1:] + (", row %d" % nr if nr else "")
        mine = [x for x in rows_ if x[:2] == r[:2]]
        v[r] = _u(mine.index(r), len(mine))
    for light, r in zip(lights, of):
        light.update(strip=keys[r], strip_name=labels[r], v=v[r])


def layout(lamps):
    """The page's drawing of the title's cabinet and backbox lights, in the order the runtime numbers them:
    ``[{name, lane, side, u, x, y, row, r}]`` (``u`` 0..999 along its strip, from the bottom of a cabinet strip and
    the left of a backbox one; ``side`` -1 left, 1 right, 0 middle; ``r`` the dot's radius in the drawing), and the row
    it is in by name (:func:`_name_rows`). A cabinet
    strip with no side (JJP's ``lp_cab``, one strip round the cabinet) is half on each side: its first half the left,
    from the front up, its second the right."""
    of = []                               # each light's row, for _name_rows
    cols = {-1: [], 1: []}                # lane 0: the cabinet's columns of lights, each [(name, side, u)]
    box = []                              # lane 1: the backbox's rows
    for r in rows(lamps):
        names = r["lamps"]
        if r["lane"] == 0:
            if r["side"]:
                cols[r["side"]].append([(n, r["side"], _u(i, len(names)), r["row"]) for i, n in enumerate(names)])
            else:
                h = (len(names) + 1) // 2
                left, right = names[:h], names[h:]
                cols[-1].append([(n, -1, _u(i, len(left)), r["row"]) for i, n in enumerate(left)])
                if right:
                    cols[1].append([(n, 1, _u(i, len(right)), r["row"]) for i, n in enumerate(right)])
        else:
            box.append(r)
    out = []
    for side in (-1, 1):
        for j, col in enumerate(cols[side]):
            x = 46 + 12 * j if side < 0 else 254 - 12 * j
            for name, s, u, row in col:
                of.append((0, s, j, row))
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
            of.append((1, r["side"], i, r["row"]))
            out.append({"name": n, "lane": 1, "side": r["side"], "u": u, "x": round(x0 + (k + 0.5) * gap, 1),
                        "y": round(y, 1), "row": 1, "r": rad})
    _name_rows(out, of)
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


def _base(p):
    """A file's own name, on one line."""
    return re.sub(r"[\t\r\n]", " ", os.path.basename(str(p or "").replace("\\", "/")))


def song_files(project, at=None):
    """:func:`.stern.cab_shows.song_files` by these makers' song numbers (*at*: a project path -> the end of the game's
    own path, where they differ: mode_extras.game_path)."""
    def slot_of(rel):
        key = song_key(at(rel) if at else rel)
        return song_slot(key) if key else None
    return CS.song_files(project, slot_of)


#: what starts the lines of sounds.cfg that say which file each added song became (a comment to every player)
PLACED = "# added"


def placed_line(ver, path, name, src):
    """sounds.cfg's note that the file *src*, added as *ver* to the game's sound at *path*, is ``sounds/<name>``."""
    return "\t".join([PLACED, ver, path, name, _base(src)])


def placed(folder):
    """``{slot: {ver: (the owner's file name, its name in sounds/)}}`` of *folder*'s ``sounds.cfg``: what the last
    Write put on the machine."""
    from .mode_sounds import cfg_path
    out = {}
    try:
        with open(cfg_path(folder), encoding="utf-8") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if p[0] == PLACED and len(p) == 5 and song_key(p[2]):
                    out.setdefault(song_slot(song_key(p[2])), {})[p[1]] = (p[4], p[3])
    except (OSError, UnicodeDecodeError):
        pass
    return out


def _play(show, have):
    """``(music mode, file in sounds/)`` of an added song's *show*, or None when its file is not on the machine."""
    ver = CS.ver_now(show, {slot: {v: src for v, (src, _n) in by.items()} for slot, by in have.items()})
    if not ver:
        return None
    mode = ver.lstrip("m").partition("t")[0]
    return int(mode or 0), have[show["slot"]][ver][1]


def pattern_maps(folder, lights, shows):
    """PAD-2688: ``{name: which of its lights each of *lights* plays}`` for the light by light patterns *shows* play that
    are in *folder*."""
    from .stern import cab_rec as CR
    used = {n for s in shows for n in CS.recs_of(s)}
    return {r["name"]: CR.source_map(r["places"], lights) for r in (CR.listing(folder) if used else ()) if r["name"] in used}


def text(lights, shows, have=None, maps=None):
    """``lights.show`` for *lights* (:func:`layout`'s) and *shows* (cab_shows' shows, each with ``song``: a
    :func:`song_key` or ""). *have*: :func:`placed`. *maps*: :func:`pattern_maps`; a pattern whose file is gone is named
    all the same, so the show still has its step when the file is back."""
    out = ["# PAD-2139 light shows: the cabinet lights a show paints, then the shows (pad-triage's Expression lights "
           "tab writes this file; the title's mode runtime reads it)"]
    for l in lights[:LIGHTS_MAX]:
        out.append("light %d %d %d %s" % (l["lane"], l["side"], l["u"], l["name"]))
    recs = {n: i for i, n in enumerate(sorted({n for s in shows[:SHOWS_MAX] for n in CS.recs_of(s)}))}
    for n, i in recs.items():
        out.append("rec %d %s.bin" % (i, n))
        srcs = (maps or {}).get(n) or []
        if srcs != list(range(len(srcs))):
            out += ["recmap %d %d %s" % (i, k, " ".join(str(x) for x in srcs[k:k + _MAP_LINE]))
                    for k in range(0, len(srcs), _MAP_LINE)]
    for s in shows[:SHOWS_MAX]:
        out.append("show %d %s" % (1 if s.get("loop") else 0, s["name"]))
        if s.get("song"):
            out.append("song %s" % s["song"])
            if s.get("ver"):
                out.append(("added %s %s" % (s["ver"], _base(s.get("file")))).rstrip())
                at = _play(s, have or {})
                if at:
                    out.append("play %d %s" % at)
        for lane in CS.LANES:
            if CS.RIGHT[lane] in CS.lanes_of(s):         # PAD-2675: its right side plays the _r steps
                out.append("split %s" % lane)
        for lane in CS.lanes_of(s):
            for st in s.get(lane) or ():
                if st["fx"] not in FX_KEYS:
                    continue
                if st["fx"] == CS.REC:
                    if st.get("rec"):
                        out.append("%s rec %d %06x %06x %d %d" % (lane, st["ms"], recs[st["rec"]], bool(st.get("again")),
                                                                  st.get("from", 0), st.get("blend", 0)))
                    continue
                out.append("%s %s %d %s %s %d %d" % (lane, st["fx"], st["ms"], _hex6(st["a"]), _hex6(st["b"]),
                                                     st.get("rate", 0), st.get("blend", 0)))
    return "\n".join(out) + "\n"


def parse(raw):
    """``(lights, shows)`` read back from ``lights.show`` text (cab_shows' normalized shows, each with ``song`` and
    the page's ``slot``); a line it does not know is skipped."""
    lights, shows, recs = [], [], {}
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
        elif head == "rec":
            i, _, name = rest.partition(" ")
            recs[i] = re.sub(r"\.bin$", "", name.strip())
        elif head == "show":
            loop, _, name = rest.partition(" ")
            cur = {"name": name.strip()[:CS.NAME_MAX] or "Show", "loop": loop == "1", "slot": None, "song": "",
                   "blades": [], "speakers": []}
            shows.append(cur)
        elif head == "song" and cur is not None:
            cur["song"] = song_key(rest)
            cur["slot"] = song_slot(cur["song"]) if cur["song"] else None
        elif head == "added" and cur is not None:       # its ``play`` is worked out again from sounds.cfg
            cur["ver"], _, cur["file"] = rest.strip().partition(" ")
        elif head == "split" and rest.strip() in CS.LANES and cur is not None:
            cur.setdefault(CS.RIGHT[rest.strip()], [])
        elif cur is not None and head in CS.lanes_of(cur):
            p = rest.split()
            if len(p) == 6 and p[0] in FX_KEYS:
                try:
                    if p[0] == CS.REC:
                        cur[head].append(CS.norm_step({"fx": CS.REC, "ms": int(p[1]), "rec": recs.get(str(int(p[2], 16)), ""),
                                                       "again": int(p[3], 16) > 0, "from": int(p[4]), "blend": int(p[5])}))
                        continue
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
        f.write(text(lights, shows, placed(folder), pattern_maps(folder, lights, shows)))
    os.replace(tmp, p)


def resolve(folder, log=None):
    """After a Write put the project's sounds in *folder* (or took them out): each added song's show told which file
    its song is now. Does nothing to a folder without light shows."""
    try:
        with open(path(folder), encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return
    lights, shows = parse(raw)
    if not any(s.get("ver") for s in shows):
        return
    have = placed(folder)
    for s in shows:
        if s.get("ver") and not _play(s, have) and log:
            log("Light shows: \"%s\" stays off - its song%s is not one of the added songs going onto the machine"
                % (s["name"], " (%s)" % s["file"] if s.get("file") else ""), "warning")
    if text(lights, shows, have, pattern_maps(folder, lights, shows)) != raw:
        save(folder, lights, shows)


def norm_show(show, songs_by_slot):
    """A show from the page, normalized, its ``song`` from its slot (*songs_by_slot*: ``{slot: key}``); the steps
    only of the patterns these runtimes paint."""
    s = CS.norm_show(show)
    s.pop("when", None)                                 # parity: their players start a show from a song only (PAD-2835)
    CS.join_tiers(s)                                    # PAD-2677: only Spike 3's speaker panel has a top and a bottom
    for lane in CS.lanes_of(s):
        s[lane] = [st for st in s[lane] if st["fx"] in FX_KEYS]
    s["song"] = songs_by_slot.get(s["slot"], show.get("song") or "") if s["slot"] is not None else ""
    if s["song"] and s["slot"] is None:
        s["slot"] = song_slot(s["song"])
    if not s["song"]:                                   # no song by name: no file of it either
        s.pop("ver", None)
        s.pop("file", None)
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
