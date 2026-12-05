"""PAD-1909 (DoomWalrus666): a loudness row for each music mode in the operator menu.

"MODE 1 LOUDNESS" .. "MODE 8 LOUDNESS" (:data:`.menu_settings.MUSIC_GAINS`), each -12..+12 dB, ticked on the Service
menu tab for the modes the owner wants. Mode 1's files are the Audio tab's own replacements on the slots the other
modes give files to (the game's own sounds there are left as they are). The value the owner picks there is the row's default, 0 when none is picked.

How a row works: the build gives mode m's files the row's default on top of each file's own loudness (the Audio tab's
per-file boost), so a card nobody touches sounds exactly as picked. The mode runtime reads the row live (sounds.cfg
``mgain <m> <live> <default>``, pad_mode_runtime.c "music mode loudness") and moves the voices playing mode m's files
by the difference, 3 volume steps a dB: lower than the default turns them down; higher brings them back up as far as
the voice's own level allows (a voice the game already plays at full cannot go louder than the file).

Room to turn up: the game plays its music near full volume, so a raise could only ever come from the file itself. Each
mode file with a row is therefore built louder still, by as much as its peaks allow without the limiter touching them
(its clean headroom, :data:`ROOM_MARGIN_DB` short of the ceiling, never past +12 in all, never more than the row can
use), and the runtime turns its voices down by that much again at the default (sounds.cfg ``mroom <m> <sid> <steps>``,
1/3 dB steps). At the default the file sounds exactly as without it; above it, the voices give that cut back.
"""
from __future__ import annotations

from . import menu_settings as MS

#: the row's values, -12..+12; the default counted from 1 (13: 0 dB)
VALUES = MS.GAIN_VALUES
ZERO = MS.GAIN_RANGE + 1
#: how far short of the ceiling a file's built-in room stops (the level fit's own rounding, a band's low-pass)
ROOM_MARGIN_DB = 0.5
#: the most room a file is given: the row's whole range above a -12 default
ROOM_MAX_STEPS = 3 * 24
#: the row's help line on the machine (cut to the row's room, 63 at most): what the row does, with the mode's name
HELP = "Makes %s louder (+) or quieter (-), in dB"
HELP_NAMELESS = "Makes music mode %d louder (+) or quieter (-), in dB"


def help_line(mode, name=None):
    """Mode *mode*'s row help: its name in it when it has one."""
    name = " ".join(str(name or "").split())
    return HELP % name if name else HELP_NAMELESS % int(mode)


def default_db(index):
    """The dB of a row's default counted from 1 (13: 0)."""
    return int(index) - ZERO


def rows(project, count, every=False):
    """``[(mode, default dB)]`` of the loudness rows the Service menu tab ticks for *project* whose mode is one of its
    *count* music modes, in mode order (*every*: each mode's, ticked or not - the tab's list)."""
    from . import service_menu as SM
    if int(count or 0) < 2 or not project and not every:
        return []
    mine = SM.load(project) if project else {"on": [], "values": {}}
    on = set(mine["on"])
    out = []
    for m in range(1, int(count) + 1):
        key = MS.gain_key(m)
        if every or key in on:
            v = mine["values"].get(key, ZERO)
            out.append((m, default_db(v if 1 <= v <= VALUES else ZERO)))
    return out


def bake_db(project, count):
    """``{mode: dB}``: what the build adds to mode m's files (each ticked row's default; 0 ones left out)."""
    return {m: db for m, db in rows(project, count) if db}


def cfg_lines(lines):
    """sounds.cfg's ``mgain`` lines for *lines* ``[(mode, live address, default dB)]``."""
    return "".join("mgain\t%d\t0x%08x\t%d\n" % (int(m), int(live), int(db)) for m, live, db in lines)


def room_steps(clean_db, total_db, default):
    """The room (1/3 dB steps) a mode file is built with: its *clean_db* of peak room less the margin, no further than
    +12 dB in all (*total_db*, what it is built at without it) nor than its row (default *default*) can turn it up."""
    db = min(float(clean_db) - ROOM_MARGIN_DB, MS.GAIN_RANGE - float(total_db), MS.GAIN_RANGE - int(default))
    return max(0, min(int(db * 3 + 1e-9), ROOM_MAX_STEPS))


def room_lines(rooms):
    """sounds.cfg's ``mroom`` lines for *rooms* ``{(mode, sound id): steps}`` (0 ones left out, but for mode 1's: its
    line is what names the sound mode 1's, since mode 1's files are the game's own records)."""
    return "".join("mroom\t%d\t%d\t%d\n" % (int(m), int(sid), int(n))
                   for (m, sid), n in sorted(rooms.items()) if n > 0 or int(m) == 1)
