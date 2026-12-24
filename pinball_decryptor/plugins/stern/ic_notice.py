"""PAD-2389: ``icnotice.cfg``, the power-up notice of what Insider Connected does not get (:mod:`...core.ic_notice` has the words;
``pad_mode_runtime.c`` "THE INSIDER NOTICE" shows it, on Spike 2 and Spike 3). The file carries every notice this card
may need; the runtime reads off its own score gate which one is true, so a card whose gate is not in shows none."""
import os

from ...core import ic_notice as N

CFG_NAME = "icnotice.cfg"
GFX_NAME = "icnotice.padgfx"
#: what the runtime draws each kind of line at (icn_draw's size[]), and the room inside its panel
SIZES = {N.TITLE: 56, N.TEXT: 36, N.WHY: 32}
WIDTH = 1080
FONT_PX = 56


def reasons(result, dex=False):
    """``(whole, some)``: what of a :class:`.mode_write.ModePlan` keeps every game's scores on the machine, and what only
    the games it takes part in (PAD-2422). Attract screens and custom high scores take part in none."""
    some = ([N.MODES] if getattr(result, "mode_names", None) else []) + ([N.COOP] if getattr(result, "coop_file", "")
                                                                         else [])
    return ([N.SPECIES] if dex else []), some


def write(folder, whole, some, only, award=""):
    """``icnotice.cfg`` and its font set in *folder*: ``(cfg path, font set path)``. *award*: ``award <address>``, the
    game's achievement award, which the runtime refuses in a game it keeps off Insider Connected (PAD-2422)."""
    from . import gfx_set
    os.makedirs(folder, exist_ok=True)
    font = gfx_set.ttf_font(None, FONT_PX, name="notice")      # Pillow's own face: nothing of the maker's, no desktop font
    adv = {g[0]: g[7] for g in font["glyphs"]}
    gfx = os.path.join(folder, GFX_NAME)
    gfx_set.write(gfx, [], [font])
    lines = ["# PAD-2389: the power-up notice that Insider Connected is off"]
    if only:
        lines.append("only")
    if award:
        lines.append(award)
    lines.append("gfx " + GFX_NAME)
    for when, rows in N.notices(whole, some).items():
        for kind, words in rows:
            k = SIZES[kind] / float(font["size"])
            for ln in N.wrap(words, WIDTH, lambda t: k * sum(adv.get(ord(c), 0) for c in t)):
                lines.append("%s %s %s" % (when, kind, ln))
    cfg = os.path.join(folder, CFG_NAME)
    with open(cfg, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return cfg, gfx


def into(result, scratch, offline=False, dex=False, only=False, game_elf=None):
    """The notice for *result*'s card, when anything on it can keep scores off Insider Connected."""
    whole, some = reasons(result, dex)
    if not (whole or some or offline):
        return result
    from .coop_play import award_line
    award = award_line(game_elf) if some and game_elf else ""
    result.icnotice_file, result.icnotice_gfx = write(os.path.join(scratch, "icnotice"), whole, some, only, award)
    result.lines.append("power-up notice: the machine says for 15 seconds that %s, and why"
                        % ("Insider Connected is offline" if offline else "Insider Connected is off" if whole
                           else "only standard games are sent to Insider Connected"))
    return result


def offline_prof(project, dest_is_device=False, ext4_available=None, spike3=False):
    """The title whose card gets the notice for Offline Insider, else None: the project does not ask for Offline
    Insider, or this build cannot add files to the card."""
    from ...core import offline_insider
    from . import mode_write as MW
    from . import wifi_qr as WQ
    if dest_is_device or not offline_insider.is_on(project):
        return None
    # parity: dispatch, each era has its own host check
    if (MW.spike3_host_refusal() if spike3 else MW.host_refusal()):
        return None
    if ext4_available is None:
        from ...core import ext4_grow
        ext4_available = ext4_grow.available
    if not ext4_available()[0]:
        return None
    return WQ.project_title(project, probe=True)
