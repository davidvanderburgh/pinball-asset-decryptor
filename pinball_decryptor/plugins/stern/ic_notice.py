"""PAD-2389: ``icnotice.cfg``, the power-up notice that Insider Connected is off (:mod:`...core.ic_notice` has the words;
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
    """What of a :class:`.mode_write.ModePlan` holds every game's scores back."""
    out = []
    if getattr(result, "mode_names", None):
        out.append(N.MODES)
    if getattr(result, "attract_file", "") and _attract_holds(result.attract_file):
        out.append(N.ATTRACT)
    if getattr(result, "records_file", ""):
        out.append(N.RECORDS)
    if dex:
        out.append(N.SPECIES)
    return out


def _attract_holds(path):
    """The runtime's attract_holds: a flipper code's set alone holds nothing back."""
    with open(path, encoding="utf-8", errors="replace") as f:
        return any(ln.startswith(("item ", "champions off", "hide ", "census on")) for ln in f)


def write(folder, why, coop, only):
    """``icnotice.cfg`` and its font set in *folder*: ``(cfg path, font set path)``."""
    from . import gfx_set
    os.makedirs(folder, exist_ok=True)
    font = gfx_set.ttf_font(None, FONT_PX, name="notice")      # Pillow's own face: nothing of the maker's, no desktop font
    adv = {g[0]: g[7] for g in font["glyphs"]}
    gfx = os.path.join(folder, GFX_NAME)
    gfx_set.write(gfx, [], [font])
    lines = ["# PAD-2389: the power-up notice that Insider Connected is off"]
    if only:
        lines.append("only")
    lines.append("gfx " + GFX_NAME)
    for when, rows in N.notices(why, coop).items():
        for kind, words in rows:
            k = SIZES[kind] / float(font["size"])
            for ln in N.wrap(words, WIDTH, lambda t: k * sum(adv.get(ord(c), 0) for c in t)):
                lines.append("%s %s %s" % (when, kind, ln))
    cfg = os.path.join(folder, CFG_NAME)
    with open(cfg, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return cfg, gfx


def into(result, scratch, offline=False, dex=False, only=False):
    """The notice for *result*'s card, when anything on it can keep scores off Insider Connected."""
    why, coop = reasons(result, dex), bool(getattr(result, "coop_file", ""))
    if not (why or coop or offline):
        return result
    result.icnotice_file, result.icnotice_gfx = write(os.path.join(scratch, "icnotice"), why, coop, only)
    result.lines.append("power-up notice: the machine says for 15 seconds that Insider Connected is %s, and why"
                        % ("offline" if offline else "off for co-op play" if coop and not why else "off"))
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
