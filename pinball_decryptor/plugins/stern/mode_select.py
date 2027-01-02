"""PRACTICE MODE (was MODE SELECT): start any of the game's own modes from the start menu, for testing a card on the machine (PAD-2004).

DoomWalrus666 asked to pick any game mode from the main start menu and have it start at once, as the Emulate tab's
Start a mode does (PAD-1988), to try replacement videos, sounds and other assets on the real machine; with a service
menu row to turn it on and off, and Insider Connected not active while it is on.

Ticked on the Service menu tab, the card gets a PRACTICE MODE row in the game's own service menu:

    0 Off   the start menu is the game's own
    1 On    the start menu's PRACTICE entry also steps through the game's own modes (the default)

PAD-2004 round 4: an Off / On row the way the game's own are (stored 0 and 1, shown Off and On). It was a numbered row
stored 1 and 2, so the machine showed a bare number and Off (1) still read as On.

The Write puts :data:`CFG_NAME` beside the mode runtime (:func:`cfg_text`): where the row keeps its value, ``only``
when the card has no modes and no co-op, and one ``mode`` line per mode the card's port can start
(:func:`.game_mode_start.modes`, the Emulate tab's list). Picked, the game plays a whole Standard game and the game's own
start of the mode is called as its ball starts. That game's scores, events and achievements stay on
the machine (the Insider gate); a Standard game's are sent.

Only the start menus that step one entry through any number of modes have room for the list (the frame menus:
Godzilla, Avengers: Infinity Quest, Foo Fighters); :func:`menu_fits` says whether a port's has. Every other game shows
the pick on its top line, "BALL 1", while a game's first ball waits in the shooter lane: PICK A MODE, then each mode as
the flippers step, the launch (or Action) taking the one shown (:func:`ball_line_fits`: the port has the game's
message table, where that line is; the cfg's ``left``, ``right`` and ``action`` switches).
"""

KEY = "mode_select"
#: Off / On, stored 0 / 1 (an Off/On row: ``onoff``)
MENU_NAMES = ("Off", "On")
MENU_VALUES = len(MENU_NAMES)
#: menu_settings counts a default from 1: 2 is On
MENU_DEFAULT = 2
#: the help line on the machine (63 characters at most)
MENU_HELP = "On: Practice on. Insider off only in Practice. Off: no Practice"
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "modeselect.cfg"
#: the Service menu tab's words for the row
WHERE = ("Adds Practice Mode: start any of the game's modes at once and play it, to practise it or to try "
         "new videos and sounds on the machine. On by default. On Godzilla, Avengers: Infinity Quest and Foo "
         "Fighters, pick the mode under PRACTICE on the start menu. On other games, the top line names a mode while "
         "the first ball waits in the shooter lane: step with the flippers, then launch the ball to start it. "
         "When the mode ends, the flippers go off and the ball drains. With more players, each one plays the mode "
         "once. After the last player's bonus, a full-screen menu offers the same mode again, a new mode, or the "
         "start menu. The flippers choose and Action selects. The same mode or a new one starts a new game: "
         "ball 1, score 0, nothing kept. City Select is never offered in a practice game. Going back to the start menu plays no match and no "
         "game over. Practice games send no scores to Insider Connected. Normal games still do. Off: the start "
         "menu has no Practice entry and the game plays as usual.")

#: PAD-2004 round 7 (DoomWalrus666: "an option to adjust the ball save time for practice mode ... a service menu row
#: called Practice Ball Save"): seconds added to the game's own BALL SAVE TIME at each practice ball. Off (0) by default.
#: PAD-2068 (DoomWalrus666: "The author in PAD should be able to determine which value is the maximum available in the
#: machine service menu"): the row steps by SAVE_STEP seconds from 0 up to the top the owner picks on the Service menu
#: tab (SAVE_MOSTS, 60 by default). The row stores the seconds themselves (menu_settings.STEPS), so the machine shows
#: them; before, it stored an index into 0, 5, 10, 15, 20, 30, 45, 60 and the operator saw 0 to 7. 120 is PAD's ball save
#: ceiling (pm_ball_save, block_modes.BALL_SAVE_MAX).
SAVE_KEY = "practice_save"
SAVE_STEP = 5
SAVE_MOSTS = (10, 15, 20, 30, 45, 60, 90, 120)
SAVE_MOST_DEFAULT = 60
SAVE_CEILING = max(SAVE_MOSTS)
SAVE_DEFAULT = 1
SAVE_HELP = "Seconds added to the ball save of each practice ball, 0 off"
#: the game's own ball save adjustment the seconds go on top of
SAVE_ADJ = "AD_BALL_SAVE_TIME"
SAVE_WHERE = ("Adds seconds to the ball save of each practice ball, on top of the game's own ball save time. Off by "
              "default. The first box is where the row starts on the machine. The second box is the most seconds "
              "the operator can pick, 60 by default and up to 120. The row goes up in steps of 5 seconds. It only "
              "works when Practice Mode is on the card too.")


def save_most(most):
    """PAD-2068: *most* (the owner's top, seconds) as one of :data:`SAVE_MOSTS`; anything else is the default."""
    try:
        most = int(most)
    except (TypeError, ValueError):
        return SAVE_MOST_DEFAULT
    return most if most in SAVE_MOSTS else SAVE_MOST_DEFAULT


def save_seconds(most=SAVE_MOST_DEFAULT):
    """PAD-2068: the seconds PRACTICE BALL SAVE's row offers with top *most*: 0 (Off), 5, 10 ... *most*."""
    return tuple(range(0, save_most(most) + 1, SAVE_STEP))


def save_names(most=SAVE_MOST_DEFAULT):
    """PAD-2068: the row's value names with top *most* (the Service menu tab's): Off, then the seconds."""
    return ("Off",) + tuple(str(n) for n in save_seconds(most)[1:])


SAVE_SECONDS = save_seconds()
SAVE_NAMES = save_names()
SAVE_VALUES = len(SAVE_SECONDS)

#: PAD-2069 (DoomWalrus666: "practice mode stops and resets to the start menu if the flippers have not been used for 15
#: seconds", and "Allow the author in pad to determine how many seconds"): PRACTICE AUTO QUIT, the seconds with no
#: flipper pressed after which a practice game ends to the start menu (the game's own reset, as START MENU on the
#: practice menu), on the practice menu too. Stored as the seconds, 0 (Off) to IDLE_MAX in steps of IDLE_STEP; the
#: Service menu tab picks where the row starts (15 s unless changed).
#: PAD-2069 round 2 (DoomWalrus666: "Can the author please define the maximum in PAD? The operator is offered the choice
#: in service menu up to the maximum set in PAD"): as PRACTICE BALL SAVE's (PAD-2068), the owner picks the row's top on
#: the Service menu tab (IDLE_MOSTS, 120 by default, so a card made before keeps its range).
IDLE_KEY = "practice_idle"
IDLE_STEP = 5
IDLE_MAX = 120
IDLE_VALUES = IDLE_MAX // IDLE_STEP + 1
IDLE_MOSTS = (10, 15, 20, 30, 45, 60, 90, 120)
IDLE_MOST_DEFAULT = IDLE_MAX
IDLE_DEFAULT = 15 // IDLE_STEP + 1                      # 1 the first value (0): 15 s
IDLE_HELP = "Seconds with no flipper before practice quits. 0 is off"
IDLE_WHERE = ("Ends a practice game and goes back to the start menu when nobody presses a flipper for this many "
              "seconds. It works on the practice menu too. The first box is where the row starts on the machine: "
              "15 seconds unless you change it. The second box is the most seconds the operator can pick, 120 by "
              "default. 0 turns it off. It only works when Practice Mode is on the card too.")


def idle_most(most):
    """PAD-2069 round 2: *most* (the owner's top, seconds) as one of :data:`IDLE_MOSTS`; anything else is the default."""
    try:
        most = int(most)
    except (TypeError, ValueError):
        return IDLE_MOST_DEFAULT
    return most if most in IDLE_MOSTS else IDLE_MOST_DEFAULT


def idle_values(most=IDLE_MOST_DEFAULT):
    """PAD-2069 round 2: how many values PRACTICE AUTO QUIT's row offers with top *most*: 0, 5, 10 ... *most*."""
    return idle_most(most) // IDLE_STEP + 1


def save_adj_of(game_elf):
    """PAD-2004 round 7: the id of the game's BALL SAVE TIME adjustment in program *game_elf* (bytes), or None."""
    try:
        from .adjustments import AdjustmentTable
        return AdjustmentTable(bytes(game_elf), wide_ok=True).by_name.get(SAVE_ADJ)   # PAD-2141: Spike 3's too
    except Exception:                                   # noqa: BLE001 - a program the reader cannot read: no id
        return None


def menu_fits(port_text):
    """The card's start menu can step through the game's modes (a frame menu, ``site challenge_menu_frame``). PAD-2844:
    not one that is there for the modes' own challenges only (``value challenge_menu_own_only 1``)."""
    words = [line.split() for line in (port_text or "").splitlines()]
    return (any(w[:2] == ["site", "challenge_menu_frame"] for w in words)
            and not any(w[:3] == ["value", "challenge_menu_own_only", "1"] for w in words))


def ball_line_fits(port_text):
    """The card's game can show the pick on its "BALL 1" line (the port places the game's message table)."""
    for line in (port_text or "").splitlines():
        w = line.split()
        if len(w) >= 3 and w[0] == "data" and w[1] == "message_table" and w[2].lower().startswith("0x"):
            return True
    return False


def ball_line_of(game_elf):
    """``(table, line)``: the game's message table and its "BALL %d" line read off *game_elf* (the program's bytes),
    for a port that places no table (older builds); None when not found."""
    try:
        from .portcoop import Elf
        from .portchallenge import message_table, message_text
        e = Elf(game_elf)
        table, count = message_table(e)
        if not table:
            return None
        ball = next((i for i in range(count) if message_text(e, table, i) == "BALL %d"), None)
    except Exception:                                   # a program the reader cannot read
        return None
    return None if ball is None else (table, ball)


def fits(port_text):
    """PRACTICE MODE can offer the game's modes on this card: its start menu, or its BALL line."""
    return menu_fits(port_text) or ball_line_fits(port_text)


def _word_pairs(edits):
    """``[(original, replacement)]`` from the project's text edits (``{path: [(original, replacement)]}``): each edited
    line, and each run of words a line's edit changed ("GODZILLA VS TITANOSAURUS" to "GODZILLA VS DESTOROYAH" also
    gives TITANOSAURUS to DESTOROYAH). Longest original first."""
    import difflib
    import re
    out = {}

    def keep(o, r):
        o, r = " ".join(o), " ".join(r)
        if len(o) >= 3 and r and o.lower() != r.lower() and re.search("[A-Za-z]", o):
            out.setdefault(o.lower(), r)

    for rows in (edits or {}).values():
        for o, r in rows or ():
            ow, rw = str(o or "").split(), str(r or "").split()
            keep(ow, rw)
            sm = difflib.SequenceMatcher(None, [w.lower() for w in ow], [w.lower() for w in rw], autojunk=False)
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if op == "replace":
                    keep(ow[i1:i2], rw[j1:j2])
    return sorted(out.items(), key=lambda kv: -len(kv[0]))


def follow_text(label, edits):
    """PAD-2004 round 5 (DoomWalrus666: "the mode names in the selection on the start menu do not match the text
    replacements of my project"): *label* (a port's name for a mode, "Battle vs Titanosaurus") with the project's
    text edits applied, whole words and case-blind: "Battle vs Destoroyah" once TITANOSAURUS reads DESTOROYAH. A
    replacement in capitals put in a word that was not keeps the label's own look."""
    import re
    pairs = _word_pairs(edits)
    if not pairs or not label:
        return label
    rep = dict(pairs)
    pat = re.compile(r"(?<![A-Za-z0-9])(%s)(?![A-Za-z0-9])" % "|".join(re.escape(o) for o, _ in pairs), re.I)

    def sub(m):
        r = rep[" ".join(m.group(1).split()).lower()]
        return r.title() if r.isupper() and not m.group(1).isupper() else r
    return pat.sub(sub, label)


GFX_NAME = "practice.padgfx"          # PAD-2004 round 6: the practice menu's font set, beside mode.so
GFX_FONT_PX = 96


def reset_of(game_elf):
    """PAD-2004 round 6: the address of the game's own reset (Start held with the left flipper: the game ends to its
    attract with no match, no high scores and no game over) in the Spike 2 program *game_elf* (bytes), or None. The
    framework's reset reads its mode word, leaves when bit 16 is set, and later stores 24 in it beside a
    ``mov r1, #512``::

        push {.., lr} ; movw/movt rB, <mode word> ; ldrh rT, [rB] ; and rT, rT, #16 ; ...
        mov r1, #512 ; mov rN, #24 ; strh rN, [rB]

    (Godzilla LE 1.16: 0x2a80b0). None unless exactly one function reads so."""
    from .portchallenge import Elf
    from .portcoop import _movw_movt, PUSH_LR_MASK, PUSH_LR
    try:
        e = Elf(bytes(game_elf))
        w, base = e.words, e.text_va
    except Exception:                                   # noqa: BLE001 - not a program this reader knows: no reset
        return None
    hits = []
    for k in range(len(w) - 44):
        if w[k] & PUSH_LR_MASK != PUSH_LR:
            continue
        pairs = _movw_movt(w, k + 1, k + 4)
        if not pairs:
            continue
        j, rb, _mask = pairs[0]
        x = w[j + 1]
        if x & 0xFFF00FFF != 0xE1D000B0 or ((x >> 16) & 0xF) != rb:      # ldrh rT, [rB]
            continue
        rt = (x >> 12) & 0xF
        if w[j + 2] != 0xE2000010 | rt << 16 | rt << 12:                  # and rT, rT, #16
            continue
        seg = list(w[j + 3:j + 40])
        for q in range(len(seg) - 1):
            if seg[q] & 0xFFFF0FFF == 0xE3A00018 \
                    and seg[q + 1] == 0xE1C000B0 | rb << 16 | ((seg[q] >> 12) & 0xF) << 12 \
                    and 0xE3A01C02 in seg[max(0, q - 3):q + 3]:          # mov rN, #24 ; strh rN, [rB] ; mov r1, #512
                hits.append(base + 4 * k)
                break
    return hits[0] if len(hits) == 1 else None


#: Simon (2026-12-14, of the List: "The top items clearly has a sub menu but I don't like the way you are suggesting it
#: with a ">" sign ... On the Back item can we have a back icon? When scrolling we will need to indicate the list is
#: scrollable"): the List's icons, white (the runtime tints them), each its own picture in the font set
LIST_ICONS = ("folder", "play", "hold", "back", "up", "down")


def list_icons(px=64):
    """``[(name, image)]``: the List's icons (:data:`LIST_ICONS`), *px* square, drawn four times larger and scaled down
    so their edges are smooth."""
    from PIL import Image, ImageDraw
    k = 4
    n = px * k
    out = []
    for name in LIST_ICONS:
        im = Image.new("RGBA", (n, n), (255, 255, 255, 0))
        d = ImageDraw.Draw(im)
        w = (255, 255, 255, 255)
        u = n / 64.0                                    # a 64-unit grid
        if name == "folder":                            # a folder: its tab, then its body
            d.rounded_rectangle((4 * u, 12 * u, 28 * u, 24 * u), radius=4 * u, fill=w)
            d.rounded_rectangle((4 * u, 18 * u, 60 * u, 54 * u), radius=6 * u, fill=w)
        elif name == "play":                            # a game to play: a triangle
            d.polygon([(18 * u, 10 * u), (54 * u, 32 * u), (18 * u, 54 * u)], fill=w)
        elif name == "hold":                            # not set up yet: a hollow ring
            d.ellipse((12 * u, 12 * u, 52 * u, 52 * u), outline=w, width=int(6 * u))
        elif name == "back":                            # back: an arrow that turns round to the left
            d.arc((14 * u, 14 * u, 58 * u, 54 * u), start=270, end=90, fill=w, width=int(8 * u))
            d.line((36 * u, 54 * u, 22 * u, 54 * u), fill=w, width=int(8 * u))
            d.line((36 * u, 14 * u, 20 * u, 14 * u), fill=w, width=int(8 * u))
            d.polygon([(4 * u, 14 * u), (24 * u, 0 * u), (24 * u, 28 * u)], fill=w)
        elif name == "up":                              # more above: a chevron
            d.line((8 * u, 46 * u, 32 * u, 20 * u, 56 * u, 46 * u), fill=w, width=int(9 * u), joint="curve")
        else:                                           # more below
            d.line((8 * u, 18 * u, 32 * u, 44 * u, 56 * u, 18 * u), fill=w, width=int(9 * u), joint="curve")
        out.append(("icon_" + name, im.resize((px, px), Image.LANCZOS)))
    return out


def write_font(path):
    """PAD-2004 round 6: the practice menu's font set (white letters) at *path*; True when written. A machine with
    none of the usual bold faces uses Pillow's own. Simon (2026-12-14): the List's icons go in it too."""
    from . import gfx_set
    from . import video_mode_build as VMB
    import os
    for face in [f for f in VMB.PROMPT_FACES if os.path.isfile(f)] + [None]:
        try:
            font = gfx_set.ttf_font(face, GFX_FONT_PX, name="practice")
        except Exception:                               # noqa: BLE001 - a face that does not load: the next
            continue
        gfx_set.write(path, list_icons(), fonts=[font])
        return True
    return False


def cfg_text(live, modes=(), only=False, buttons=(), ball_line=None, reset=None, gfx=None, save_row=None,
             save_adj=None, idle_row=None):
    """``modeselect.cfg``: the row's value word *live* (the game's address of the value, or the runtime's shared word
    on the MORE SETTINGS rows), ``only`` for a card of nothing else, the BALL line pick's *buttons* (the left and right
    flipper buttons' switch ids, then Action's or None) as ``left``, ``right`` and ``action``, the *ball_line*
    ``(table, line)`` of :func:`ball_line_of` as ``table`` and ``ball`` (a port with no table), then each of *modes*
    (:func:`.game_mode_start.modes`' dicts) as ``mode <route> <n> TAB <name>``. PAD-2004 round 6: *reset*, the game's
    own reset (:func:`reset_of`), as ``reset``, and *gfx*, the practice menu's font set's file name, as ``gfx``. Round 7:
    PRACTICE BALL SAVE's value word *save_row* as ``save_row``, the BALL SAVE TIME id *save_adj* as ``save_adj``.
    PAD-2069: PRACTICE AUTO QUIT's value word *idle_row* as ``idle_row``."""
    lines = ["row\t0x%08x" % (int(live) & 0xffffffff)]
    if only:
        lines.append("only")
    buttons = list(buttons or ())
    if len(buttons) >= 2 and buttons[0] and buttons[1]:
        lines.append("left %d" % int(buttons[0]))
        lines.append("right %d" % int(buttons[1]))
        if len(buttons) >= 3 and buttons[2]:
            lines.append("action %d" % int(buttons[2]))
    if ball_line:
        lines.append("table 0x%08x" % int(ball_line[0]))
        lines.append("ball %d" % int(ball_line[1]))
    if reset:
        lines.append("reset 0x%08x" % int(reset))
    if gfx:
        lines.append("gfx %s" % gfx)
    if save_row:
        lines.append("save_row 0x%08x" % (int(save_row) & 0xffffffff))
        if save_adj is not None:
            lines.append("save_adj %d" % int(save_adj))
    if idle_row:
        lines.append("idle_row 0x%08x" % (int(idle_row) & 0xffffffff))
    for m in modes:
        name = " ".join(str(m.get("label", "")).split())[:39]
        if name and m.get("route") and str(m.get("n", "")).isdigit():
            lines.append("mode\t%s %s\t%s" % (m["route"], m["n"], name))
    return "\n".join(lines) + "\n"
