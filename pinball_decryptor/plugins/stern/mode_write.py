"""WRITE SHIPS THE PROJECT'S MODES (item 149): the card path items 128-133 proved by hand.

A project's modes (:mod:`.mode_project`) reach a card through Write like every other tab's
edits. The recipe the Godzilla Premium 1.16 card was built with (``C:\\tmp\\kaiju_premium``,
hardware-tested 2026-09-16), as the build now does it:

1. the screens into the game's HUD scene and the clips into its video bank, built from the
   card's STOCK scenes every time (:func:`.mode_assets.build`), each clip a file the card
   never had;
2. the ``.sidx`` manifest rebuilt to match: the HUD and bank records refreshed, one record
   appended per new clip, the size total moved (:func:`compose_manifest`);
3. a mode's own END SOUND appended to ``image.bin`` and the time-up request's descriptors
   re-pointed at it - the engine's grow path, forced (``_stage_grown_image`` /
   ``_derive_grown`` / ``_repoint_descriptors``), so the sound engine's count patch and the
   validator bypass follow as they do for any grown bank; a mode's START SOUND, SHOT SOUND and
   MUSIC (item 150) the same way, each on a stock request the game never plays (a carrier,
   :mod:`.mode_sounds`), with the mode file naming the carrier (:func:`choose_own_sounds`);
4. the pinned runtime object, one mode file per mode and the title's port on the system
   partition (``tools/spike2_emu/mode_install.py``, run in the app's Linux).

This module is the planning half, testable without a card: the gates, the card check, the
asset build, which request the end sound rides on, the manifest, the p2 payload and what the
log and the change scan say. :mod:`.engine` runs it.

GATES. THE PREVIEW SWITCH comes first (:mod:`...core.preview`, :func:`preview_on`). The
mode maker shipped dark behind a signed code until PAD-763, and is in every copy since
(``preview.RELEASED``), so the switch is always on; the off path stays for a feature that
is a preview again. Off, a Write never reads the project's modes
at all - it says in one sentence that they are left out - and takes the path a build
without the family takes. ``PAD_STERN_MODES=0`` leaves modes out of every build. A mode build needs an image
file and a host that can write files into ext4 (a direct-SD write cannot add a file). A
mode's own end sound ships unless ``PAD_STERN_MODE_SOUND=0``; with it closed, or when a
second mode also has one, the mode ends with the game's own time-up call.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
from dataclasses import dataclass, field

from ...core import mode_groups as MG   # PAD-2264
from ...core import my_blocks as MY   # PAD-2711
from ...core import mode_notes as MN
from . import kept_staging
from . import live_sounds as LS
from . import mode_project as MP
from . import mode_runtime as MR
from . import sidx, sidx_append

GATE_ENV = "PAD_STERN_MODES"
SOUND_ENV = "PAD_STERN_MODE_SOUND"
#: where the runtime and its files live on the card's system partition
P2_DIR = "/usr/local/padmode"
#: the card path of a game tree's auto-loaded scenes, below the game dir
LCD = "assets/lcd/auto_loaded"


class ModeWriteError(RuntimeError):
    """A project's modes cannot be put on this card; the message says why."""


# ---- gates -------------------------------------------------------------------------------
#: The preview feature (core/preview.py) the whole mode editor family rides on.
PREVIEW_FEATURE = "modes"
#: Why a copy of the app with the switch off leaves a project's modes out. One clause,
#: for "... are left out of this build: <this>."
#: NEUTRAL ON PURPOSE: a copy without a code names no preview feature anywhere, and this
#: is what it says when it meets a tester's project.
PREVIEW_REFUSAL = ("a preview feature it needs is not switched on in this copy of the app "
                   "(Settings > Preview features)")


def preview_on():
    """Is the mode maker switched on in this run (a signed preview code, checked at
    start-up)? Everything the family adds to a Write asks this first."""
    from ...core import preview
    return preview.enabled(PREVIEW_FEATURE)


def held_modes(project):
    """``[slug]`` of every mode the project HOLDS (a mode file, or a code mode's source),
    found by name only - nothing is parsed, so a Write with the switch off can say what
    it leaves out without a broken mode stopping it."""
    root = MP.modes_dir(project) if project else ""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [slug for slug in names
            if os.path.isfile(os.path.join(root, slug, MP.MODE_FILE))
            or os.path.isfile(os.path.join(root, slug, slug + ".c"))]


def held_stock_mode_changes(project):
    """How many changes to the game's OWN modes (item 145) the project has staged, read
    from its record only; 0 when it has none or it cannot be read."""
    try:
        from . import stock_modes
        return int(stock_modes.pending_count(project) or 0)
    except Exception:                                    # noqa: BLE001
        return 0


def preview_held(project):
    """What a copy with the switch off says a tester's project holds, in NEUTRAL words
    (no feature is named without a code): ``"4 preview item(s) (a, b, c, d) and 3 preview
    change(s)"``, or ``""`` for a project that holds none."""
    if not project:
        return ""
    slugs = held_modes(project)
    n_stock = held_stock_mode_changes(project)
    what = []
    if slugs:
        what.append("%d preview item(s) (%s)" % (len(slugs), ", ".join(slugs)))
    if n_stock:
        what.append("%d preview change(s)" % n_stock)
    return " and ".join(what)


#: How the switch-off sentence starts (tests find it by this).
# parity: not a gate, wording of the left-out sentence
PREVIEW_LEFT_OUT = "Left out of this build:"


def preview_left_out(project):
    """The one sentence a Write with the switch OFF logs for a project that holds modes
    or changes to the game's own modes (a tester's project), or ``""``. Neutral: it names
    what the project holds by its own folder names, and no feature."""
    what = preview_held(project)
    if not what:
        return ""
    return "%s this project's %s: %s." % (PREVIEW_LEFT_OUT, what, PREVIEW_REFUSAL)


def enabled():
    return os.environ.get(GATE_ENV, "1") != "0"


def sound_enabled():
    return os.environ.get(SOUND_ENV, "1") != "0"


def code_modes(project):
    """``[slug]`` of the project's CODE modes - ``modes/<slug>/<slug>.c`` with no mode file
    (item 127's New code mode). Write carries them as it carries the form modes: compiled
    into the card's ``mode.so`` (:func:`code_plan`), each with its ``<slug>.assets`` and its
    own screen, clip and sounds through the same set. The change scan names them beside the
    form modes (:func:`pending_lines`); only a build that leaves every mode out says they
    are not put on the card (:func:`code_modes_note`)."""
    root = MP.modes_dir(project) if project else ""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    from . import video_mode_build as VMB
    return [slug for slug in names
            if (os.path.isfile(os.path.join(root, slug, slug + ".c")) or VMB.is_video(project, slug))
            and not os.path.isfile(os.path.join(root, slug, MP.MODE_FILE))]


def code_modes_note(slugs, why=None):
    """The change scan's one line for the code modes when THIS build leaves every mode out:
    a code mode goes on the card with the modes, so it stays off with them. *why* is the
    build's own reason when the caller has it (the gate's sentence, the Direct-SD refusal,
    the host refusal); without it the line names the three ways a build leaves modes out,
    because a project of code modes alone has no form-mode rows to point at."""
    if not why:
        why = ("the modes gate is off, a Direct-SD write cannot add files to the card, or "
               "this computer cannot put a mode's files on a card")
    return ("code mode(s) %s are not put on the card: this build leaves every mode out (%s), "
            "and a code mode goes on the card with the modes" % (", ".join(slugs), why))


def project_modes(project):
    """``[(slug, ModeSpec)]`` of a project, in slot order; ``[]`` for a folder with no modes.
    Raises :class:`ModeWriteError` naming a mode that does not load - a build never drops
    one quietly."""
    if not project or not os.path.isdir(MP.modes_dir(project)):
        return []
    found, broken = MP.list_modes(project)
    if broken:
        raise ModeWriteError("these modes could not be read: %s"
                             % ", ".join("%s (%s)" % b for b in broken))
    return found


def card_modes(project, modes):
    """*modes* (``[(slug, ModeSpec)]``) as the PROJECT'S CARD runs them (item 148,
    :func:`.mode_assets._modes_for_the_card`): each mode's shots matched by name to the port
    of the card the project was made from, so a project made from a Premium/LE 1.16 card
    whose modes were saved as Pro 1.15 builds for Premium. A project that names no card
    keeps each mode's own title. It may open the project's card image (a renamed card's
    index), so a build calls it, never the UI thread. Raises :class:`ModeWriteError`."""
    if not modes:
        return modes
    from . import mode_assets
    try:
        return mode_assets._modes_for_the_card(project, list(modes))
    except mode_assets.ModeAssetError as e:
        raise ModeWriteError(str(e)) from None


def card_refusal(project, probe=True, real_card=False):
    """Why the PROJECT'S CARD cannot carry any mode, or ``""``: the project names a card
    whose game build has no port (shipped, or derived on this machine), so neither a form
    mode nor a code mode can run on it. A Write then leaves the modes out with this reason
    and writes everything else, instead of refusing the whole build. ``probe=True`` may open
    the card image (a renamed card's index): a build calls it that way, never the UI
    thread.

    ``real_card=True`` (a Write to a card or an image, not Try it's set for the emulator): a
    port DERIVED on this machine that no Try it has run live yet (:func:`derived_not_run`)
    refuses too. Its every entry was worked out from the program alone, so it goes on a real
    card only after the emulator has run the game with it."""
    if not project:
        return ""
    try:
        card, prof = MP.project_profile(project, probe=probe)
    except (OSError, ValueError):
        return ""
    if card is None or not card.game_dir:
        return ""
    if prof is None:
        return MP.no_port_words(MP.title_label(card.game_dir, card.version))
    if not prof.insider_gate:                 # item 166: a mode's points must not reach Insider
        return MP.insider_gate_words(prof.label)
    if real_card and derived_not_run(prof):
        return try_it_first_words(prof.label)
    return ""


def derived_not_run(prof):
    """Is ``prof``'s port one derived on this machine that no Try it has run live yet?"""
    from . import port_derive
    path = MP.port_path(prof) if prof is not None else ""
    return bool(path) and port_derive.is_derived(path) and not port_derive.ran_live(path)


def try_it_first_words(label):
    """The sentence for modes left out of a Write because :func:`derived_not_run`."""
    return ("the app worked out how to run modes on %s by itself, and they have not run in the "
            "emulator on this PC yet. Press Try it once first (Modes tab), then Write again: "
            "until a Try it has run the game with them, a card gets no modes." % label)


def host_refusal(platform=None):
    """Why THIS host cannot carry Spike 2 modes at all, or ``""``. Always ``""`` since
    PAD-2173: a Mac's delivery (``ext4_grow.grow_files_pinned`` and ``mode_install.py``)
    runs with the app's own e2fsprogs and Python and the Mac's bash 3.2 and BSD tools,
    which it was made to run under (no ``declare -A``, no GNU ``stat -c``). Kept, and
    kept taking *platform*, for the callers and tests that ask it."""
    return ""


def spike3_host_refusal(platform=None):
    """Why THIS host cannot put files on a Spike 3 card, or ``""``. Always ``""`` since
    PAD-2175: where there is no dm-crypt (a Mac, a Linux desktop) the app opens the card's
    encrypted volume itself (``ext4_grow.run_on_luks_debugfs``). Kept, as
    :func:`host_refusal` is, for the callers and tests that ask it."""
    return ""


def mode_install_runner(platform=None, frozen=None, executable=None):
    """The words that start ``mode_install.py`` in the executor's shell, run from
    :func:`tools_dir`. Windows and Linux: ``python3 mode_install.py`` (WSL's or the
    system's Python). A Mac has no Python of its own to count on (``python3`` there may be
    the developer tools' installer stub), so the app's own runs it (PAD-2173): the frozen
    app with ``--mode-install`` (installer/pyinstaller_entry.py), a source run's
    interpreter with the script."""
    import shlex
    if (platform or sys.platform) != "darwin":
        return "python3 mode_install.py"
    exe = shlex.quote(executable or sys.executable)
    if getattr(sys, "frozen", False) if frozen is None else frozen:
        return exe + " --mode-install"
    return exe + " mode_install.py"


def gate(dest_is_device, ext4_available=None, platform=None):
    """``(ok, why)``: may this build carry modes at all? *ext4_available* is
    ``ext4_grow.available``-shaped and *platform* ``sys.platform``-shaped (injected for
    tests)."""
    if not preview_on():
        return False, PREVIEW_REFUSAL
    if not enabled():
        return False, "%s=0 leaves modes out of this build" % GATE_ENV
    if dest_is_device:
        return False, ("a direct-SD write cannot add files to the card, and a mode adds "
                       "several; build an image file to carry the project's modes")
    host = host_refusal(platform)
    if host:
        return False, host
    if ext4_available is None:
        from ...core import ext4_grow
        ext4_available = ext4_grow.available
    ok, why = ext4_available()
    if not ok:
        return False, "this system cannot write new files into the card image (%s)" % why
    return True, ""


def sound_gate():
    if not sound_enabled():
        return False, "%s=0" % SOUND_ENV
    return True, ""


# ---- the card ----------------------------------------------------------------------------
def scene_rels(prof):
    """``(hud, bank)`` card paths (manifest form, no leading slash) of a title's scenes,
    ``""`` for a part the title cannot do. :func:`.mode_assets.build` adds a screen only
    where ``prof.can("screen")`` and a clip only where ``prof.can("clip")``, so a build never
    reads the other; item 148's TMNT Pro and Deadpool ports name no HUD scene at all, and a
    lookup of ``turtles_pro/assets/lcd/auto_loaded//scene.radium`` refused every mode there."""
    def rel(scene, part, which):
        if not scene or not prof.can(part) or (part == "screen" and prof.drawn_screens):   # PAD-2152: drawn, no scene
            return ""
        return "%s/%s/scene.radium" % (prof.game_dir, prof.lcd(which))
    return rel(prof.hud_scene, "screen", "hud"), rel(prof.bank_scene, "clip", "bank")


def lookup(reader, card_rel):
    """The inode of *card_rel* on *reader*'s partition, or None."""
    node = reader.read_inode(2)
    for name in card_rel.strip("/").split("/"):
        if not name:
            continue
        if (node["mode"] & 0xF000) != 0x4000:
            return None
        child = next((c for n, c, _t in reader._iter_dir(node) if n == name), None)
        if child is None:
            return None
        node = reader.read_inode(child)
    return node


def _elf_segments(elf):
    """``[(vaddr, file offset, file size)]`` of the program's loaded segments. A Spike 2 game
    is a 32-bit ELF; PAD-1272: a Spike 3 game is a 64-bit one (aarch64, a PIE: a port's
    addresses are the program's own, so they are looked up in its segments the same way)."""
    if elf[:4] != b"\x7fELF" or elf[4] not in (1, 2):
        raise ModeWriteError("the card's game program is not an ELF")
    out = []
    if elf[4] == 2:
        phoff, = struct.unpack_from("<Q", elf, 0x20)
        phentsize, phnum = struct.unpack_from("<HH", elf, 0x36)
        for i in range(phnum):
            p_type, _fl, p_off, p_vaddr, _pa, p_filesz = struct.unpack_from(
                "<IIQQQQ", elf, phoff + i * phentsize)
            if p_type == 1:
                out.append((p_vaddr, p_off, p_filesz))
        return out
    phoff, = struct.unpack_from("<I", elf, 0x1C)
    phentsize, phnum = struct.unpack_from("<HH", elf, 0x2A)
    for i in range(phnum):
        p_type, p_off, p_vaddr, _pa, p_filesz, _ms, _fl, _al = struct.unpack_from(
            "<8I", elf, phoff + i * phentsize)
        if p_type == 1:
            out.append((p_vaddr, p_off, p_filesz))
    return out


_SITE = re.compile(r"^\s*site\s+(\S+)\s+(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+)")


def port_sites(port_path):
    """``[(name, address, w0, w1)]`` of a port's ``site`` lines."""
    out = []
    with open(port_path, "r", encoding="utf-8") as f:
        for line in f:
            m = _SITE.match(line)
            if m:
                out.append((m.group(1), int(m.group(2), 16), int(m.group(3), 16),
                            int(m.group(4), 16)))
    return out


def site_mismatches(port_path, elf):
    """The names of a port's sites whose first two instruction words are not the card's.
    Empty = the port was measured on this very program."""
    segs = _elf_segments(elf)
    bad = []
    for name, va, w0, w1 in port_sites(port_path):
        got = None
        for vaddr, off, size in segs:
            if vaddr <= va and va + 8 <= vaddr + size:
                got = struct.unpack_from("<II", elf, off + va - vaddr)
                break
        if got != (w0, w1):
            bad.append(name)
    return bad


def port_unproven(port_path):
    """True when a port's header says it has never run (:data:`.mode_project.UNPROVEN_MARK`:
    drafted by hand, or derived on this machine)."""
    try:
        with open(port_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                if not s.startswith("#"):
                    return False
                if MP.UNPROVEN_MARK in s:
                    return True
    except OSError:
        return True
    return False


def _same_file(a, b):
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def find_port(prof, elf):
    """The port for the card's game program: one for the title's game dir whose every site
    matches the ELF, shipped ones first, then those derived on this machine
    (:func:`.mode_runtime.port_dirs`). Raises :class:`ModeWriteError` saying what was tried.

    A port that has never run (:func:`port_unproven`; every port derived on this machine is
    one) is taken only when it IS the profile's own port: the person chose that build's title
    and was told it is unproven. Modes made for another build are never quietly written with
    one; they are refused, naming the build to make them for."""
    tried, unproven = [], []
    own = MP.port_path(prof)
    arch = MR.elf_arch(elf)
    for game_dir, version, path in MR.port_paths():
        if game_dir != prof.game_dir or MR.port_arch(path) != arch:   # PAD-1277: this machine's ports
            continue
        sites = port_sites(path)
        bad = site_mismatches(path, elf)
        if sites and not bad:
            if not port_unproven(path) or _same_file(path, own):
                return path
            unproven.append(version)
            continue
        tried.append("%s %s (%d of %d functions differ)" % (game_dir, version, len(bad), len(sites)))
    if unproven:
        label = MP.title_label(prof.game_dir, unproven[0])
        raise ModeWriteError(
            "this card is %s, and what the app knows of how to run modes on it has never run in "
            "the emulator, and these modes were made for %s; make them for %s to write them to "
            "this card" % (label, prof.label, label))
    raise ModeWriteError(
        "what the app knows of how to run modes on %s does not match this card's game "
        "program, so a mode could never start on it%s"
        % (prof.label, " (tried: " + "; ".join(tried) + ")" if tried else ""))


def with_framework(port, elf, scratch):
    """PAD-710: a port without the lines of the game's own mode framework (a shipped port of an older build, one
    derived before them) gets them from THIS card's program, in a copy beside the build (the port itself is left as
    it is): a mode in the place of one of the game's modes then counts as it on that build too. The port as it was
    when the card's program has none (a plain-C title) or it has them already."""
    from . import mode_framework as MF
    try:
        with open(port, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return port

    def read():
        lines = (MF.lines_for(elf, text) + MF.plain_lines_for(elf, text)   # C++ titles' framework; plain-C titles' books
                 + MF.challenge_place_lines(text))                          # challenges that are one of its modes
        return lines + MF.mystery_lines(elf, text + "\n" + "\n".join(lines))   # PAD-1715: a mystery award, as an event
    lines = kept_staging.program_answer("framework lines", elf, MF, (
        "lines_for", "plain_lines_for", "challenge_place_lines", "mystery_lines"), read, text)
    if not lines:
        return port
    os.makedirs(scratch, exist_ok=True)
    out = os.path.join(scratch, "game.framework.port")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.rstrip("\n") + "\n\n" + "\n".join(lines) + "\n")
    return out


def with_wifi_qr(port, elf, scratch):
    """PAD-1894: a port without the ``site wifi_qr_store`` line (a shipped port of an older build) gets it from THIS
    card's program (portwifi.py), in a copy beside the build (the port itself is left as it is). The port as it was
    when it has the line already or the card's program has no scan store the app can read."""
    from . import wifi_qr as WQ
    try:
        with open(port, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return port
    if WQ.text_has_site(text):
        return port
    from . import portwifi
    try:
        lines, _why = portwifi.lines(elf)
    except Exception:                                   # noqa: BLE001 - a program it cannot read: the port as it was
        return port
    if not lines:
        return port
    os.makedirs(scratch, exist_ok=True)
    out = os.path.join(scratch, "game.wifiqr.port")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.rstrip("\n") + "\n\n# ---- PAD-1894: phone Wi-Fi QR codes (portwifi.py) ----\n"
                + "\n".join(lines) + "\n")
    return out


def with_saver(port, elf, scratch):
    """PAD-2743: a port without the game's own ball save record and call gets them from THIS card's program
    (portsaver.py), in a copy beside the build. The port as it was when it has them, or the program cannot be read."""
    from . import portsaver
    try:
        with open(port, encoding="utf-8") as f:
            text = f.read()
        if not portsaver.lacks(text):
            return port
        with open(elf, "rb") as f:
            lines = portsaver.missing(text, portsaver.lines(f.read())[0])
    except Exception:                                   # noqa: BLE001 - a program it cannot read: the port as it was
        return port
    if not lines:
        return port
    os.makedirs(scratch, exist_ok=True)
    out = os.path.join(scratch, "game.saver.port")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.rstrip("\n") + "\n\n" + portsaver.HEAD + "\n" + "\n".join(lines) + "\n")
    return out


def with_pops(port, elf, scratch):
    """PAD-2682, PAD-2741: a port without the game's own controls for its pop bumpers or its slingshots (a port of an older
    build, or one made before these were read) gets them from THIS card's program (portpops.py), in a copy beside the
    build (the port itself is left as it is). The port as it was when it has them already, the game has none, or the
    program cannot be read."""
    from . import portpops
    try:
        with open(port, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return port
    kinds = [(names, rows, reader) for setter, table, names, rows, reader in (
        (portpops.SET, portpops.TABLE, portpops.NAMES, portpops.ROWS, portpops.lines),
        (portpops.SLING_SET, portpops.SLING_TABLE, portpops.SLING_NAMES, portpops.SLING_ROWS, portpops.sling_lines))
        if not re.search(r"^site %s\s|^data %s\s|^value %s 0\s*$" % (setter, table, rows), text, re.M)]
    if not kinds:
        return port
    new = []
    try:
        with open(elf, "rb") as f:
            program = portpops.parsed(f.read())
        for names, rows, reader in kinds:
            lines = reader(program)[0]
            if lines:
                text = re.sub(r"^(?:value %s|text %s)\b.*\n?" % (rows, names), "", text, flags=re.M)
                new += [line for line in lines if line not in new and line not in text]     # both may name the lock
    except Exception:                                   # noqa: BLE001 - a program it cannot read: the port as it was
        return port
    if not new:
        return port
    os.makedirs(scratch, exist_ok=True)
    out = os.path.join(scratch, "game.pops.port")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.rstrip("\n") + "\n\n# ---- PAD-2682: the pop bumpers and slingshots (portpops.py) ----\n" + "\n".join(new) + "\n")
    return out


def request_table(game_elf, image_head):
    """``(count, table offset)`` of the program's sound-request table, for :func:`request_sids`."""
    from .info import container_counts
    from .spike2 import sound_requests as SR
    counts = container_counts(image_head)
    fragments = counts[0] if isinstance(counts, tuple) else counts.get("fragments")
    return SR.locate_sound_requests(game_elf, fragments)


def request_sids(game_elf, image_head, request, at=None):
    """The sid chain the game's request table gives *request* (what ``callout N`` plays).  *at* is
    :func:`request_table`'s answer for this program: a caller with many requests asks for it once,
    since finding it again means hashing the whole program each time (PAD-2275)."""
    from .spike2 import sound_requests as SR
    from .spike2.elf import parse_elf
    count, table = at if at is not None else request_table(game_elf, image_head)
    if table is None:
        return []
    # A request the table does not have (a profile's number out of range, or an
    # unexpected program) names no sound: never read past the table.
    if count is None or not 0 <= int(request) < int(count) \
            or table + (int(request) + 1) * 20 > len(game_elf):
        return []
    segs, _r = parse_elf(game_elf)

    def va2off(va):
        for vaddr, foff, filesz, _m in segs:
            if vaddr <= va < vaddr + filesz:
                return foff + va - vaddr
        return None

    for w in struct.unpack_from("<5I", game_elf, table + request * 20):
        o = va2off(w) if w else None
        if o is None or o <= table:
            continue
        out = []
        for i in range(SR.LIST_MAX):
            if o + 4 * i + 4 > len(game_elf):
                break
            (s,) = struct.unpack_from("<I", game_elf, o + 4 * i)
            if s == 0:
                break
            out.append(s)
        if out:
            return out
    return []


def request_record(game_elf, image_head, params, sites, request, mask):
    """The stock record idx *request* plays: request -> sid chain -> each sid's descriptor
    keys under the build's key *mask* -> the record whose container key it is. Raises
    :class:`ModeWriteError` when the chain does not end at exactly one record."""
    from . import engine as E
    sids = request_sids(game_elf, image_head, request)
    if not sids:
        raise ModeWriteError("the game's request table has no sound for request %d" % request)
    by_key = {bytes(p["findkey"]): p for p in params if p.get("findkey")}
    found = set()
    for sid in sids:
        for s in sites:
            if s.sid == sid:
                p = by_key.get(E._play_key(s.payload, s.sid, mask))
                if p is not None:
                    found.add(p["idx"])
    if not found:
        # A params table cached before whole container keys were recorded carries
        # only their first word (``key0``) - the word the grow path's own
        # named-by-a-descriptor check matches on. The exact eight-byte match
        # happens once the staged bank is derived (_plan_descriptor_repoint).
        by_w1 = {}
        for p in params:
            k0 = p.get("key0")
            if k0 is None and p.get("findkey"):
                k0 = struct.unpack_from("<I", bytes(p["findkey"]))[0]
            if k0 is not None:
                by_w1.setdefault(k0, set()).add(p["idx"])
        for sid in sids:
            for s in sites:
                if s.sid == sid:
                    found |= by_w1.get(struct.unpack_from("<I", s.payload)[0], set())
    if len(found) != 1:
        raise ModeWriteError("request %d (sids %s) names %s, not one sound record"
                             % (request, sids, sorted(found) or "no record"))
    return found.pop()


def request_records_all(game_elf, image_head, params, sites, request, mask):
    """Every stock record idx *request* can play, in its sid list's order (item 163): a
    time-up call with variants ("Time's up." / "Your time is up!" ...) names one record per
    variant, and a mode's own end sound goes in place of each, so whichever the game picks
    plays it. Raises :class:`ModeWriteError` when a sid names no record or more than one."""
    from . import engine as E
    sids = request_sids(game_elf, image_head, request)
    if len(sids) <= 1:
        return [request_record(game_elf, image_head, params, sites, request, mask)]
    by_key = {bytes(p["findkey"]): p["idx"] for p in params if p.get("findkey")}
    out = []
    for sid in sids:
        found = {by_key[E._play_key(s.payload, s.sid, mask)] for s in sites
                 if s.sid == sid and E._play_key(s.payload, s.sid, mask) in by_key}
        if len(found) != 1:
            raise ModeWriteError("request %d's sid %d names %s, not one sound record"
                                 % (request, sid, sorted(found) or "no record"))
        idx = found.pop()
        if idx not in out:
            out.append(idx)
    return out


def sid_record(params, sites, sid, mask):
    """The stock record idx sound id *sid* names (a music bed's sid, item 150 follow-up): its
    descriptor keys under the build's key *mask* -> the record whose container key it is.
    Raises :class:`ModeWriteError` unless that is exactly one record."""
    from . import engine as E
    by_key = {bytes(p["findkey"]): p for p in params if p.get("findkey")}
    found = {by_key[E._play_key(s.payload, s.sid, mask)]["idx"] for s in sites
             if s.sid == sid and E._play_key(s.payload, s.sid, mask) in by_key}
    if len(found) != 1:
        raise ModeWriteError("sid %d names %s, not one sound record" % (sid, sorted(found) or "no record"))
    return found.pop()


# ---- the plan ------------------------------------------------------------------------------
@dataclass
class ModePlan:
    project: str
    profile: object
    port: str
    build: object                                   # mode_assets.ModeBuild
    replaced: list = field(default_factory=list)    # [(card_rel, staged source)]
    new: list = field(default_factory=list)         # [(card_rel, staged source)]
    mode_files: list = field(default_factory=list)  # [(name on p2, staged source)] slot order
    end_sound: dict = None                          # {"slug", "name", "wav", "request"}
    lines: list = field(default_factory=list)       # what the log says was added
    #: the start / shot sounds and music on carriers: [{"slug", "name", "key", "request", ...}]
    own_sounds: list = field(default_factory=list)
    #: the project's CODE modes ([(slug, CodeAssets)]), the object compiled from them ("" = the
    #: pinned one) and their <slug>.assets files [(name on p2, staged source)]
    code: list = field(default_factory=list)
    object: str = ""
    asset_files: list = field(default_factory=list)
    #: item 160: the "counts as" table for the game's own rules (``stock.cfg`` beside the mode
    #: files), or "" when the project has no rows
    stock_file: str = ""
    #: PAD-446: the clips that play one of several at random (:mod:`.clip_variants`): their build
    #: (None when the project has none) and ``clips.cfg`` beside the mode files ("" = none)
    variants: object = None
    clips_file: str = ""
    #: PAD-494: ``sounds.cfg`` beside the mode files, the music modes' descriptors ("" = none)
    sounds_file: str = ""
    #: PAD-537: ``picture.cfg`` beside the mode files, the picture settings ("" = none)
    picture_file: str = ""
    #: PAD-1382: ``settings.cfg`` beside the mode files, the settings sharing the MORE SETTINGS rows ("" = none)
    settings_file: str = ""
    #: BOOT MENU FLIPPER: ``padmenu.cfg`` beside the mode files, where padmenu.so reads the row ("" = none)
    flip_file: str = ""
    history_file: str = ""                     # PAD-1790: history.cfg, GAME HISTORY's value word for the runtime
    quiet_file: str = ""                       # PAD-2339: quiet.cfg, the QUIET HOURS row, its times and volume
    playtimes_file: str = ""                   # PAD-2470: playtimes.cfg, the PLAY TIMES row, its times and PIN
    playtimes_gfx: str = ""                    # and the PIN panel's letters
    race_file: str = ""                        # PAD-2461: race.cfg, the RACE YOUR BEST row; race.padgfx is beside it
    timed_file: str = ""                       # PAD-2778: timedgame.cfg, the TIMED GAME row
    duel_file: str = ""                        # PAD-2600: duel.cfg, the DUEL row; duel.padgfx is beside it
    startmenu_file: str = ""                   # Simon (2026-12-14): startmenu.cfg, the start menu's timing
    modeselect_file: str = ""                  # PAD-2004: modeselect.cfg, MODE SELECT's row and modes for the runtime
    #: image sets: ``scenes.cfg`` beside the mode files ("" = none) and the variants' own scene files with it
    scenes_file: str = ""
    scene_files: list = field(default_factory=list)
    #: PAD-782: ``attract.cfg`` beside the mode files, the owner's attract items ("" = none)
    attract_file: str = ""
    #: PAD-1017: ``coop.cfg`` beside the mode files, co-op play ("" = none)
    coop_file: str = ""
    #: PAD-1033: ``handicap.cfg`` beside the mode files, a handicap for each player ("" = none)
    handicap_file: str = ""
    #: PAD-2061: whether ``handicap_file`` carries the players' pick, and the game difficulty's presets
    handicap_pick: bool = False
    difficulty_on: bool = False
    #: PAD-1589: ``access.cfg`` beside the mode files, colour-blind insert colours and spoken scores ("" = none)
    access_file: str = ""
    #: PAD-1022: ``idle.cfg`` beside the mode files, inactivity pausing the timers ("" = none)
    idle_file: str = ""
    #: PAD-1894: ``wifiqr.cfg`` beside the mode files, phone Wi-Fi QR codes ("" = none)
    wifiqr_file: str = ""
    #: PAD-2389: ``icnotice.cfg`` and its font set, the power-up notice that Insider Connected is off ("" = none)
    icnotice_file: str = ""
    icnotice_gfx: str = ""
    #: PAD-2177: ``dex.cfg`` beside the mode files, the Pokemon species the card makes catchable ("" = none)
    dex_file: str = ""
    #: PAD-1040: ``cabshow.cfg`` beside the mode files, the card's expression light shows ("" = none)
    cabshow_file: str = ""
    #: PAD-1448: ``addcab.cfg`` beside it, the cabinet lights the owner's cabinet adds ("" = none)
    addcab_file: str = ""
    #: PAD-1516: the recordings of a game's cabinet lights its shows play (``cabrec<n>.bin``), beside it
    cabrec_files: list = field(default_factory=list)
    #: PAD-1041: ``comp.cfg`` beside the mode files, Prolonged Competition on the start menu ("" = none)
    comp_file: str = ""
    #: PAD-1204: ``scorefeed.cfg`` beside the mode files, each game's final scores posted to the owner's server ("" = none)
    scorefeed_file: str = ""
    #: PAD-2714: ``speaker.cfg``, the two receivers and their script: the machine as a speaker ([] = no)
    speaker_files: list = field(default_factory=list)
    #: PAD-1280: ``records.cfg`` beside the mode files, the owner's records on the high scores ("" = none)
    records_file: str = ""
    #: PAD-1402: ``saved.cfg`` beside the mode files, the modes' saved progress ("" = none)
    saved_file: str = ""
    #: PAD-1668: ``videomodes.cfg`` beside the mode files, the service menu's VIDEO MODES row ("" = none)
    videomodes_file: str = ""
    #: PAD-1403: ``buttons.cfg`` beside the mode files, the cabinet buttons as shots ("" = none)
    buttons_file: str = ""
    #: PAD-446: the names of the modes on the card ([] for a card of random clips only)
    mode_names: list = field(default_factory=list)

    @property
    def jobs(self):
        """Every whole-file copy the modes need on the games partition, stock files
        first, then the new ones."""
        return list(self.replaced) + list(self.new)


def choose_end_sound(project, modes, sound_ok, log=None):
    """``(end_sound or None, [log lines])``. ONE own end sound per card: the time-up request
    is re-pointed for the whole game, so a second mode's sound could never play."""
    log = log or (lambda *a, **k: None)
    with_sound = [(slug, spec) for slug, spec in modes if spec.end_sound]
    if not with_sound:
        return None
    ok, why = sound_ok
    if not ok:
        log("Modes: own end sounds are off for this build (%s); %s end with the game's own "
            "time-up call." % (why, ", ".join(s.name for _g, s in with_sound)), "info")
        return None
    slug, spec = with_sound[0]
    wav = os.path.join(MP.mode_folder(project, slug), spec.end_sound)
    prof = MP.profile(spec.title)
    if end_on_carrier(prof):
        return None         # item 164: each mode's end sound rides a carrier (choose_own_sounds)
    for _g, other in with_sound[1:]:
        log("Modes: %s has its own end sound too, but a card carries one (the time-up "
            "callout is re-pointed for the whole game); it ends with %s's." % (other.name, spec.name),
            "warning")
    return {"slug": slug, "name": spec.name, "wav": wav, "request": prof.callout_time_up}


#: A mode's own sounds that ride on CARRIERS (item 150): a stock request the game never
#: plays, its record grown to hold the sound. The END call is not one of them: it stays on the
#: title's time-up request (:func:`choose_end_sound`), the path the hardware card proved.
CARRIED_SOUNDS = ("sound_start", "sound_shot", "music")
SOUND_WORDS = {"sound_start": "start sound", "sound_shot": "shot sound", "music": "music",
               "sound_end": "end sound"}
#: the spec field each carried sound's WAV is in (the end sound's is ``end_sound``)
_SPEC_FIELD = {"sound_end": "end_sound"}


def end_on_carrier(prof):
    """item 164: a title whose time-up callout is not known carries a mode's END sound on a
    carrier too (mode_file.c ``sound_end``), one per mode, instead of re-pointing the time-up
    request - :func:`.mode_project.end_sound_carried`. A Spike 3 build always does (PAD-1296: its
    sounds are swapped in; nothing re-points a request of its program)."""
    # parity: Spike 3 swaps sounds in, nothing re-points a request of its program
    return not prof.callout_time_up or getattr(prof, "arch", "arm") == "a64"


def carried_keys(prof):
    """The sound keys a build puts on carriers for *prof*'s title."""
    return CARRIED_SOUNDS + (("sound_end",) if end_on_carrier(prof) else ())


def _wav_name(spec, key):
    base, m = MP.split_key(key)
    if m > 1:                                           # PAD-1637: its file for a music mode
        return ((getattr(spec, "sound_modes", None) or {}).get(base) or {}).get(str(m), "")
    return getattr(spec, _SPEC_FIELD.get(key, key), "")


def _call_ranks(entries):
    """``{id(entry): rank}``: each swapped CALL's place among its own mode's calls, longest WAV first,
    so the longest call starts at the title's longest carrier (hud-layers, shared carriers)."""
    from . import mode_sounds as MS
    by_slug = {}
    for e in entries:
        if not e.get("music"):
            by_slug.setdefault(e["slug"], []).append(e)
    ranks = {}
    for mine in by_slug.values():
        mine.sort(key=lambda e: -(MS.sound_ms(e["wav"]) or 0))
        for k, e in enumerate(mine):
            ranks[id(e)] = k
    return ranks


def _share_swapped(entries, c, taken):
    """Each SWAPPED entry (``swap``) gets ``candidates``: the title's carriers of its kind, less the
    requests re-pointed for good (*taken*), from its rank on; ``request`` is the first. The carriers
    are shared across modes; the engine keeps them distinct within one (hud-layers). An entry with
    no carrier at all is left out, and returned in the second list."""
    from . import mode_sounds as MS
    ranks = _call_ranks([e for e in entries if e.get("swap")])
    kept, dropped = [], []
    for e in entries:
        if not e.get("swap"):
            kept.append(e)
            continue
        key = "music" if e.get("music") else "call"
        cands = MS.swap_candidates(c, key, taken, ranks.get(id(e), 0))
        if not cands:
            dropped.append(e)
            continue
        e["request"], e["candidates"] = cands[0], cands
        kept.append(e)
    return kept, dropped


def choose_own_sounds(project, modes, sound_ok, end_sound=None, log=None, carriers=None):
    """The start sounds, shot sounds and music a card built from *modes* carries:
    ``[{"slug", "name", "key", "request", "wav", "music"}]`` in slot order, each on its own
    carrier (:func:`.mode_sounds.assign`, one sound at a time with every carrier already
    chosen - the end sound's request too - taken, so no carrier gets two sounds). A sound
    that cannot be carried is left out and logged: the gate closed, a title with no measured
    carriers, or the carriers run out (Godzilla has ONE music carrier, so a second mode's
    music). Nothing is built here. *carriers* stands in for the title's measured ones
    (:func:`.spike3_modes.any_call`)."""
    log = log or (lambda *a, **k: None)
    if not modes:
        return []
    prof = MP.profile(modes[0][1].title)
    wanted = [(slug, spec, key) for slug, spec in modes for key in carried_keys(prof)
              if _wav_name(spec, key)]
    alts = [(slug, spec, MP.alt_key(key, m)) for slug, spec in modes for key, m, _f in MP.own_mode_files(spec)
            if key in carried_keys(prof)]
    if alts and _music_mode_off(project):              # PAD-1637: MUSIC MODE unticked: their files stay off
        log("Modes: MUSIC MODE is not ticked on the Service menu tab, so the modes' sounds for the other music modes "
            "are left out: each plays its own. Tick its row there to put them on the card.", "info")
        alts = []
    wanted += alts
    if not wanted:
        return []
    ok, why = sound_ok
    if not ok:
        log("Modes: own sounds are off for this build (%s); the start sound, shot sound and "
            "music of %s are not put on the card." % (why, _names(wanted)), "info")
        return []
    from . import mode_sounds as MS
    game, version = MS.title_version(prof.key)
    c = carriers or MS.profile_carriers(prof.key)
    if c is None:
        log("Modes: the start sound, shot sound and music of %s are not put on this card: no "
            "stock requests to carry them have been measured for %s yet."
            % (_names(wanted), prof.label), "warning")
        return []
    taken = [int(end_sound["request"])] if end_sound and end_sound.get("request") else []
    taken_beds = []
    out = []
    for slug, spec, key in wanted:
        base = MP.split_key(key)[0]                     # PAD-1637: a music mode's file rides its sound's kind
        if MS.swapped(c, base):
            # hud-layers: a carrier shared with the other modes; the engine picks which
            out.append({"slug": slug, "name": spec.name, "key": key, "request": 0,
                        "wav": os.path.join(MP.mode_folder(project, slug), _wav_name(spec, key)),
                        "music": base == "music", "swap": True})
            continue
        try:
            got = MS.assign(game, version, [(base,)], taken=taken, taken_beds=taken_beds)[0]
        except MS.ModeSoundError as e:
            log("Modes: %s's %s is not put on this card: %s." % (spec.name, sound_words(key), e),
                "warning")
            continue
        request = got[base]
        taken.append(request)
        entry = {"slug": slug, "name": spec.name, "key": key, "request": int(request),
                 "wav": os.path.join(MP.mode_folder(project, slug), _wav_name(spec, key)),
                 "music": base == "music"}
        if base == "music" and got.get("music_sid"):
            # item 150 follow-up: the mode's own bed, on the one music carrier, long enough that the
            # mode never reaches the record's own loop
            entry["sid"] = int(got["music_sid"])
            entry["seconds"] = int(getattr(spec, "seconds", 0) or 0)
            taken_beds.append(entry["sid"])
        if c.swap:
            entry["swap"] = True        # item 163: swapped in at run time, no stock sound id changes
        out.append(entry)
    out, dropped = _share_swapped(out, c, taken)
    for e in dropped:
        log("Modes: %s's %s is not put on this card: %s %s has no %s carrier." % (
            e["name"], sound_words(e["key"]), game, version, "music" if e["music"] else "call"), "warning")
    return out


def _music_mode_off(project):
    """PAD-1637: whether MUSIC MODE is left off the card (unticked on the Service menu tab)."""
    from . import service_menu as SvM
    try:
        return "music_mode" in SvM.off_keys(project)
    except Exception:                                   # noqa: BLE001 - unreadable: as unticked
        return True


def _names(wanted):
    seen = []
    for _slug, spec, _key in wanted:
        if spec.name not in seen:
            seen.append(spec.name)
    return ", ".join(seen)


def own_cfg_args(project, slug, spec, own_sounds):
    """``(own_sounds, own_sound_ms)`` for :func:`.mode_project.runtime_cfg` from the build's
    carried sounds (the engine's ``used`` list, each with ``request`` and ``ms``), or
    ``(None, None)`` when this mode carries none."""
    mine = [u for u in own_sounds or () if u.get("slug") == slug]
    if not mine:
        return None, None
    requests = {u["key"]: int(u["request"]) for u in mine}
    for u in mine:
        base = MP.split_key(u["key"])[0]                # PAD-1637: a music mode's own (music@2) as its sound's
        sid_key = "music_sid" if u["key"] == "music" else u["key"] + "_sid"
        if base == "music" and u.get("bank_sid"):
            # PAD-595: its bed in a sound bank of its own, played by that bank's sound id
            requests[sid_key] = int(u["bank_sid"])
        elif base == "music" and u.get("sid"):
            requests[sid_key] = int(u["sid"])         # item 150 follow-up: the mode's own bed
        if u.get("bank_sid") and base != "music":
            # PAD-595: a call in a sound bank: its carrier is pointed at the bank's sound id
            requests.setdefault("sids", []).append((int(u["request"]), int(u["bank_sid"])))
        elif u.get("stock_key") and u.get("our_key"):
            # item 163: the mode swaps its own record in on this carrier
            requests.setdefault("swaps", []).append((int(u["request"]), u["stock_key"], u["our_key"]))
    ms = {u["key"]: int(u["ms"]) for u in mine if u.get("ms") and MP.split_key(u["key"])[0] != "music"}
    return requests, ms or None


def mode_file_text(project, slug, spec, own_sounds):
    """The runtime mode file a build writes for the mode *slug*: :func:`.mode_project.runtime_cfg`
    naming the carriers of its own sounds in *own_sounds* (the build's carried list), or as
    :func:`.mode_assets.build` writes it for a mode that carries none. What :func:`plan` writes,
    and what a settings-only Try it writes again (:func:`tryit_settings_only`)."""
    requests, ms = own_cfg_args(project, slug, spec, own_sounds)
    try:
        if not requests:
            return MP.runtime_cfg(spec, slug)
        return MP.runtime_cfg(spec, slug, own_sounds=requests, own_sound_ms=ms)
    except MP.ModeProjectError as e:
        raise ModeWriteError("%s: %s" % (spec.name, e)) from None


def plan(project, stock_hud, stock_bank, game_elf, scratch, ffmpeg=None, sound_ok=(True, ""),
         log=None, end_sound="choose", own_sounds=None, progress=None, stock_font=b"", hud_font=b"", stock_select=b"",
         modes_on=True, variants=False, variants_prof=None, cancel=None, sound_modes="",
         sound_modes_prof=None, picture="", picture_prof=None, read_card=None, scan_card=None,
         attract=False, attract_prof=None, find_scene=None, coop=False, coop_prof=None, coop_setting=0, coop_rows=None, idle=False,
         idle_prof=None, wifi_qr=False, wifi_qr_prof=None,
         handicap=False, handicap_prof=None, handicap_setting=0, difficulty_setting=0, cabs=None, cabs_prof=None,
         cabs_sids=None, comp=False, comp_prof=None, screen_times=None, screen_prof=None, score_feed="",
         score_feed_prof=None, room_lights=None, speaker="", speaker_prof=None, online_setting=0, records=None, records_prof=None, code_ok=True, arch="arm", scenes=None,
         scenes_prof=None, saved=False, saved_setting=0, access=None, access_prof=None, menu_prof=None,
         video_setting=0, comp_setting=0, battle_idle_setting=0,
         battle_row_settings=None, dex="", dex_prof=None, offline=False, offline_prof=None):
    """Build a project's modes against this card's STOCK scenes into *scratch* and say what
    goes where. ``None`` when the project has no modes. Raises :class:`ModeWriteError`.
    *end_sound* is the build's own decision when it has already made one (the engine
    settles it before the sound bank is staged); ``"choose"`` asks
    :func:`choose_end_sound`. *own_sounds* is the engine's list of the start sounds, shot
    sounds and music that went into the bank (each with its carrier ``request``): their
    modes' files name the carriers. *progress* ``(done, total, words)`` follows the clips.

    PAD-446: *variants* adds the project's clips that play one of several at random
    (:mod:`.clip_variants`) to the same bank, and ``clips.cfg`` beside the mode files. A
    project with variants and no modes (or *modes_on* False: the build carries none) is a plan
    of its own, for *variants_prof*, the title of the card being written. PAD-723: *read_card*
    ``(card path) -> bytes or None`` reads the other bank scenes a random clip may be in, and
    *scan_card* ``(names) -> {name: scenes naming it}`` counts them across the card.

    PAD-494: *sound_modes* is the music modes' ``sounds.cfg`` the engine wrote (the bank already
    holds their files), put beside the mode files; with no mode and no random clip it is a plan of
    its own, for *sound_modes_prof*.

    PAD-537: *picture* is the picture settings' ``picture.cfg`` the engine wrote, put beside the
    mode files; with nothing else it is a plan of its own, for *picture_prof*.

    PAD-782: *attract* adds the project's attract items (:mod:`.attract_items`) to the same bank, and
    ``attract.cfg`` beside the mode files; with nothing else it is a plan of its own, for
    *attract_prof*.

    PAD-1017: *coop* puts co-op play's ``coop.cfg`` beside the mode files (the right flipper button read off
    *game_elf*); with nothing else it is a plan of its own, for *coop_prof*. *coop_setting* (round 2) is the live
    value of the service menu's CO-OP PLAY row the engine added, when the menu switches co-op.

    PAD-1022: *idle* puts ``idle.cfg`` beside the mode files (inactivity pauses the game's timers); with nothing
    else it is a plan of its own, for *idle_prof*, and the file says the card has no modes.

    PAD-1894: *wifi_qr* puts ``wifiqr.cfg`` beside the mode files (the game's Wi-Fi QR scan also takes a phone's share
    code); with nothing else it is a plan of its own, for *wifi_qr_prof*, and the file says the card has no modes.

    PAD-1033: *handicap* puts ``handicap.cfg`` beside the mode files (a handicap for each player, its levels worked out
    of *game_elf*); with nothing else it is a plan of its own, for *handicap_prof*. *handicap_setting* is the live value
    of the service menu's HANDICAP row the engine added (0: none, always on). PAD-2061: *difficulty_setting* is the
    GAME DIFFICULTY row's (0: none, no presets on the card).

    PAD-1040: *cabs* (the project's expression light shows) puts ``cabshow.cfg`` beside the mode files, each show
    with the sound ids that start its song on this card (*cabs_sids*, ``{slot: [sid, ...]}``); with nothing else it is
    a plan of its own, for *cabs_prof*, and the file says the card has no modes.


    PAD-1041: *comp* puts ``comp.cfg`` beside the mode files (Prolonged Competition on the start menu, its flag and
    captions read off *game_elf*); with nothing else it is a plan of its own, for *comp_prof*.

    PAD-1115: *screen_times* (``clips.cfg``'s ``stime`` lines, :func:`.screen_time.cfg_lines`) make the game's
    screens that show a replaced clip last as long as it; with nothing else they are a plan of their own, for
    *screen_prof*.

    PAD-1204: *score_feed* (an address) puts ``scorefeed.cfg`` beside the mode files: each game's final scores posted
    there (the logins' tables read off *game_elf*); with nothing else it is a plan of its own, for *score_feed_prof*,
    and the file says the card has no modes.

    PAD-1280: *records* (:func:`.mode_records.load`'s) put ``records.cfg`` beside the mode files: the owner's records
    on the game's high scores, each game's mode named by its object read off *game_elf*; with nothing else it is a
    plan of its own, for *records_prof* (a whole install, as co-op play: the score gate holds Insider's reports
    back).

    Image sets: *scenes* ``(scenes.cfg, [variant files])`` the engine staged (:mod:`.scene_variants`) go beside the
    mode files; with nothing else they are a plan of their own, for *scenes_prof*.

    PAD-1589: *access* (``{"cvd": preset, "cvd_setting": row, "spoken": bool, "spoken_setting": row}``) puts
    ``access.cfg`` beside the mode files (colour-blind insert colours, spoken scores: :mod:`.accessibility`); with
    nothing else it is a plan of its own, for *access_prof*, and the file says the card has no modes (they change no
    score, so the card stays on Insider Connected).

    PAD-1668: *video_setting* is the live value of the service menu's VIDEO MODES row the engine added (0: none, the
    video modes play as made); with a video mode among the code modes it puts ``videomodes.cfg`` beside the mode
    files."""
    from . import mode_assets
    log = log or (lambda *a, **k: None)
    modes = card_modes(project, project_modes(project)) if modes_on else []
    # the code modes' own assets travel too (code_ok False leaves them out; PAD-1295: a Spike 3
    # card takes them, compiled for its 64-bit ARM: arch="a64")
    code = code_mode_list(project) if modes_on and code_ok else []
    if not modes and not code:
        result = None
        if variants:
            result = variants_plan(project, stock_bank, game_elf, scratch, variants_prof, log=log,
                                   progress=progress, cancel=cancel, read_card=read_card,
                                   scan_card=scan_card)
            if result is not None:
                result.sounds_file = sound_modes or ""
                result.picture_file = picture or ""
        if result is None and sound_modes:
            result = sound_modes_plan(project, game_elf, sound_modes_prof or variants_prof,
                                      sound_modes)
            result.picture_file = picture or ""
        if result is None and picture:
            result = picture_plan(project, game_elf, picture_prof or variants_prof, picture)
        if attract:                                  # PAD-782: the attract items, alone or with the above
            if result is None:
                result = attract_plan(project, game_elf,
                                      attract_prof or variants_prof or sound_modes_prof or picture_prof)
            attract_into(project, result, stock_bank, os.path.join(scratch, "tree"), log=log,
                         progress=progress, cancel=cancel, read_card=read_card, find_scene=find_scene,
                         game_elf=game_elf)
        if coop:                                     # PAD-1017: co-op play, alone or with the above
            if result is None:
                result = coop_plan(project, game_elf, coop_prof or attract_prof or variants_prof
                                   or sound_modes_prof or picture_prof)
            coop_into(result, game_elf, scratch, coop_setting, only=True, stock_hud=stock_hud, stock_font=stock_font,
                      stock_bank=stock_bank, ffmpeg=ffmpeg, progress=progress, read_card=read_card, rows=coop_rows)
        if idle:                                     # PAD-1022: inactivity pausing the timers, alone or with the above
            if result is None:
                result = idle_plan(project, game_elf, idle_prof or coop_prof or attract_prof or variants_prof
                                   or sound_modes_prof or picture_prof)
            idle_into(result, scratch, only=True)
        if wifi_qr:                                  # PAD-1894: phone Wi-Fi QR codes, alone or with the above
            if result is None:
                result = wifi_qr_plan(project, game_elf, wifi_qr_prof or idle_prof or coop_prof or attract_prof
                                      or variants_prof or sound_modes_prof or picture_prof, scratch)
            wifi_qr_into(result, game_elf, scratch, only=True)
        if handicap:                                 # PAD-1033: the players' handicaps, alone or with the above
            if result is None:
                result = handicap_plan(project, game_elf, handicap_prof or idle_prof or coop_prof or attract_prof
                                       or variants_prof or sound_modes_prof or picture_prof)
            handicap_into(result, game_elf, scratch, handicap_setting, only=True,
                          difficulty=difficulty_setting)
        if cabs:                                     # PAD-1040: the expression light shows, alone or with the above
            if result is None:
                result = cabs_plan(project, game_elf, cabs_prof or handicap_prof or idle_prof or coop_prof
                                   or attract_prof or variants_prof or sound_modes_prof or picture_prof)
            cabs_into(result, scratch, cabs, cabs_sids or {}, only=True, log=log, game_elf=game_elf)
        if comp:                                     # PAD-1041: Prolonged Competition, alone or with the above
            if result is None:
                result = comp_plan(project, game_elf, comp_prof or handicap_prof or idle_prof or coop_prof
                                   or attract_prof or variants_prof or sound_modes_prof or picture_prof)
            comp_into(result, game_elf, scratch, only=True, setting=comp_setting)
        if screen_times:                             # PAD-1115: screen times, alone or with the above
            if result is None:
                result = screen_plan(project, game_elf, screen_prof or comp_prof or handicap_prof or idle_prof
                                     or coop_prof or attract_prof or variants_prof or sound_modes_prof
                                     or picture_prof)
            screen_into(result, os.path.join(scratch, "screens"), screen_times, only=True)
        if score_feed or room_lights:                # PAD-1204: the score feed, alone or with the above; PAD-2465
            if result is None:
                result = feed_plan(project, game_elf, score_feed_prof or screen_prof or comp_prof or handicap_prof
                                   or idle_prof or coop_prof or attract_prof or variants_prof or sound_modes_prof
                                   or picture_prof)
            feed_into(result, game_elf, scratch, score_feed, only=True, online_setting=online_setting,
                      lights=room_lights)
        if speaker:                                  # PAD-2714: the machine as a speaker, alone or with the above
            if result is None:
                result = speaker_plan(project, game_elf, speaker_prof)
            speaker_into(result, game_elf, scratch, speaker, only=True)
        if records:                                  # PAD-1280: the owner's records, alone or with the above
            if result is None:
                result = records_plan(project, game_elf, records_prof or score_feed_prof or screen_prof or comp_prof
                                      or handicap_prof or idle_prof or coop_prof or attract_prof or variants_prof
                                      or sound_modes_prof or picture_prof)
            records_into(result, game_elf, scratch, records)
        if scenes and scenes[0]:                     # image sets, alone or with the above
            if result is None:
                result = scenes_plan(project, game_elf, scenes_prof or records_prof or score_feed_prof or screen_prof
                                     or comp_prof or handicap_prof or idle_prof or coop_prof or attract_prof
                                     or variants_prof or sound_modes_prof or picture_prof)
            result.scenes_file, result.scene_files = scenes[0], list(scenes[1])
        if access:                                   # PAD-1589: accessibility, alone or with the above
            if result is None:
                result = access_plan(project, game_elf, access_prof or scenes_prof or records_prof or score_feed_prof
                                     or screen_prof or comp_prof or handicap_prof or idle_prof or coop_prof
                                     or attract_prof or variants_prof or sound_modes_prof or picture_prof)
            access_into(result, game_elf, scratch, access, only=True)
        if dex:                                      # PAD-2177: Pokemon's added species, alone or with the above
            if result is None:
                result = dex_plan(project, game_elf, dex_prof or access_prof or scenes_prof or records_prof
                                  or score_feed_prof or screen_prof or comp_prof or handicap_prof or idle_prof
                                  or coop_prof or attract_prof or variants_prof or sound_modes_prof or picture_prof)
            dex_into(result, scratch, dex)
        if result is None and menu_prof is not None:  # BOOT MENU FLIPPER (or shared rows) and nothing else
            result = menu_plan(project, game_elf, menu_prof)
        if result is None and offline and offline_prof is not None:   # PAD-2389: Offline Insider and nothing else
            result = menu_plan(project, game_elf, offline_prof)
        if result is not None:
            from . import ic_notice as ICN
            ICN.into(result, scratch, offline=offline, dex=bool(dex), only=not dex, game_elf=game_elf)
        return result
    titles = {spec.title for _s, spec in modes}
    if len(titles) > 1:
        raise ModeWriteError("every mode on a card must be for the same game")
    try:
        if titles:
            prof = MP.profile(titles.pop())
        else:
            from . import code_modes as CM
            prof = CM.profile_for(project, code)
            if prof is None:
                raise ModeWriteError(CM.NO_TITLE)
    except MP.ModeProjectError as e:
        raise ModeWriteError(str(e)) from None
    port = with_framework(find_port(prof, game_elf), game_elf, scratch)
    port = with_saver(port, game_elf, scratch)       # PAD-2743: an older build's ball save
    port = with_pops(port, game_elf, scratch)        # PAD-2682: an older build's pop bumpers and slingshots
    if wifi_qr:                                      # PAD-1894: an older build's port gets its scan store
        port = with_wifi_qr(port, game_elf, scratch)
    if (any(spec.clip != "none" for _s, spec in modes) or any(c.clip_list() for _s, c in code)) and not ffmpeg:
        from ...core.audio import find_ffmpeg
        ffmpeg = find_ffmpeg()
    tree = os.path.join(scratch, "tree")
    try:
        kw = {"code": code, "prof": prof} if code else {}     # a form-mode build is called as before
        if stock_font:
            kw["stock_font"] = stock_font
        if hud_font:
            kw["hud_font"] = hud_font
        if stock_select:
            kw["stock_select"] = stock_select     # PAD-707: the new monsters' screen
        if progress is not None:
            kw["progress"] = progress
        build = mode_assets.build(project, stock_hud, stock_bank, tree, ffmpeg=ffmpeg, **kw)
    except (mode_assets.ModeAssetError, MP.ModeProjectError) as e:
        raise ModeWriteError(str(e)) from None
    result = ModePlan(project=project, profile=prof, port=port, build=build)
    for rel in build.files:
        src = os.path.join(tree, *rel.split("/"))
        card = "%s/%s" % (prof.game_dir, rel)
        (result.new if rel in build.new_files else result.replaced).append((card, src))
    for name in build.mode_files:
        result.mode_files.append((name, os.path.join(tree, "padmode", name)))
    result.asset_files.extend(build.assets)          # PAD-2152: the drawn screens (Spike 3)
    result.own_sounds = list(own_sounds or ())
    if result.own_sounds:
        # the modes whose own sounds went into the bank name their carriers (item 150's keys)
        from .mode_assets import mode_file_name
        for slot, (slug, spec) in enumerate(modes):
            if not own_cfg_args(project, slug, spec, result.own_sounds)[0]:
                continue
            path = os.path.join(tree, "padmode", mode_file_name(slot))
            text = mode_file_text(project, slug, spec, result.own_sounds)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
    result.end_sound = (choose_end_sound(project, modes, sound_ok, log)
                        if end_sound == "choose" else end_sound)
    result.lines = describe(modes, result, prof=prof)
    if not getattr(prof, "proven", True):
        # find_port takes a port that never ran only as the profile's own: say so in the log
        from . import port_derive
        try:
            live = port_derive.ran_live(MP.port_path(prof))
        except Exception:                           # noqa: BLE001 - the plainer sentence then
            live = False
        if live:
            result.lines.append("what the app worked out of how to run modes on %s has run in the "
                                "emulator on this PC (a Try it), not yet on a machine" % prof.label)
        else:
            result.lines.append("what the app knows of how to run modes on %s has never run in the "
                                "emulator, so they may not start on this card" % prof.label)
    if code:
        code_plan(project, result, code, tree, prof, log=log, arch=arch)
        result.lines += describe_code(code, result, prof=prof, project=project)
    stock_plan(project, result, tree)
    result.mode_names = [spec.name for _s, spec in modes] + [c.name for _s, c in code]
    # PAD-1403: the cabinet buttons as shots; PAD-1673: on Spike 3 (no button shots there) the buttons as levels alone,
    # for a code mode's pm_input and a video mode's screen game
    # parity: dispatch, Spike 3 has no button shots, so buttons go in as levels
    if getattr(prof, "button_shots", ()) or (arch == "a64" and code):
        buttons_into(result, game_elf, scratch, prof, modes, code)
    if variants:
        variants_into(project, result, stock_bank, tree, only=False, log=log, progress=progress,
                      cancel=cancel, read_card=read_card, scan_card=scan_card)
    if attract:                                      # PAD-782: onto the bank as the modes left it
        attract_into(project, result, stock_bank, tree, log=log, progress=progress, cancel=cancel,
                     read_card=read_card, find_scene=find_scene, game_elf=game_elf)
    result.sounds_file = sound_modes or ""
    result.picture_file = picture or ""
    if scenes and scenes[0]:                         # image sets
        result.scenes_file, result.scene_files = scenes[0], list(scenes[1])
    if coop:                                         # PAD-1017
        coop_into(result, game_elf, scratch, coop_setting,   # PAD-1031: the pick's screens went in with the modes' build
                  stock_bank=stock_bank, ffmpeg=ffmpeg, progress=progress, read_card=read_card, rows=coop_rows)
    if idle:                                         # PAD-1022
        idle_into(result, scratch, only=False)
    if wifi_qr:                                      # PAD-1894
        wifi_qr_into(result, game_elf, scratch, only=False)
    if handicap:                                     # PAD-1033
        handicap_into(result, game_elf, scratch, handicap_setting, only=False,
                      difficulty=difficulty_setting)
    if access:                                       # PAD-1589
        access_into(result, game_elf, scratch, access, only=False)
    if dex:                                          # PAD-2177
        dex_into(result, scratch, dex)
    if cabs:                                         # PAD-1040
        cabs_into(result, scratch, cabs, cabs_sids or {}, only=False, log=log, game_elf=game_elf)
    if comp:                                         # PAD-1041
        comp_into(result, game_elf, scratch, only=False, setting=comp_setting)
    if screen_times:                                 # PAD-1115
        screen_into(result, os.path.join(scratch, "screens"), screen_times, only=False)
    if score_feed or room_lights:                    # PAD-1204, PAD-2465
        feed_into(result, game_elf, scratch, score_feed, only=False, online_setting=online_setting,
                  lights=room_lights)
    if speaker:                                      # PAD-2714
        speaker_into(result, game_elf, scratch, speaker, only=False)
    from . import mode_boards as MBS                 # PAD-2293: the boards this project's modes are on
    MBS.into_plan(result, game_elf, scratch)
    if records:                                      # PAD-1280
        records_into(result, game_elf, scratch, records)
    if saved:                                        # PAD-1402
        saved_into(result, game_elf, scratch, saved_setting)
    else:                                            # PAD-2341: who is playing, for Play statistics
        logins_into(result, game_elf, scratch)
    if video_setting and code:                       # PAD-1668: VIDEO MODES, when a video mode is on the card
        from . import video_modes_setting as VMS
        if VMS.wanted(project, code):
            video_modes_into(result, scratch, video_setting)
    if battle_idle_setting:                          # PAD-2078 round 6: BATTLE AUTO QUIT, with the battle
        battle_idle_into(result, scratch, battle_idle_setting)
    if battle_row_settings:                          # PAD-2169: the battle's other rows, with the battle
        battle_rows_into(result, scratch, battle_row_settings)
    from . import ic_notice as ICN                   # PAD-2389: last, it reads what the card carries
    return ICN.into(result, scratch, offline=offline, dex=bool(dex), game_elf=game_elf)


# ---- PAD-1403: the cabinet buttons as shots ---------------------------------------------------------------------
def _named_in(name, modes, code):
    """True when a mode (*modes*: ``[(slug, spec)]``) or a code mode (*code*) names the shot *name*."""
    import json
    from dataclasses import asdict, is_dataclass
    want = json.dumps(name)
    for _s, spec in modes or ():
        try:
            text = json.dumps(asdict(spec) if is_dataclass(spec) else spec.__dict__, default=str)
        except (TypeError, ValueError):
            text = repr(spec)
        if want in text or repr(name) in text:
            return True
    for _s, c in code or ():
        if want in repr(getattr(c, "__dict__", c)) or name in str(getattr(c, "source", "") or ""):
            return True
    return False


def buttons_into(result, game_elf, scratch, prof, modes=(), code=()):
    """``buttons.cfg`` for *result*'s card (:mod:`.cabinet_buttons`): each of the title's button shots, on the switch
    ids the card's own game program names. Raises :class:`ModeWriteError` when a mode uses a button shot whose
    button the program does not name."""
    from . import cabinet_buttons as CB
    names = set(getattr(prof, "button_shots", ()) or ())
    shots = [(n, m) for n, m in prof.shots if n in names]
    ids = kept_staging.program_answer("button ids", game_elf, CB, ("switch_ids",), lambda: CB.switch_ids(game_elf))
    lines, missing = CB.cfg_lines(shots, ids)
    used = [n for n, _m in shots if _named_in(n, modes, code)]
    for name in missing:
        if name in used:
            raise ModeWriteError(CB.NO_BUTTON % (prof.label, " and ".join(
                "the %s button" % b for b in CB.buttons_of(name) if b not in ids), name))
    if not lines and not CB.input_lines(ids):      # PAD-1656: the buttons as levels need the file too
        return result
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, CB.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(CB.cfg_text(shots, ids))
    result.buttons_file = path
    result.lines.append("cabinet buttons: %d button shots on switches %s%s" % (
        len(lines), ", ".join("%s %d" % (b, ids[b]) for b in ("action", "left", "right", "start") if b in ids),
        ("; the modes use " + ", ".join(used)) if used else ""))
    return result


# ---- PAD-1402: saved progress ------------------------------------------------------------------------------------
def _login_tables(game_elf):
    """Where *game_elf* keeps its players' Insider logins (coop_play.insider_users), or None."""
    from . import coop_play as CP
    try:
        return kept_staging.program_answer("insider users", game_elf, CP, ("insider_users",),
                                           lambda: CP.insider_users(game_elf))
    except Exception:                                   # noqa: BLE001 - then nobody is named by a login
        return None


def logins_into(result, game_elf, scratch):
    """PAD-2341: ``saved.cfg`` with the login tables alone (saved progress stays off), so the flight recorder can say
    which Insider player played. No file when the program's logins are not found."""
    from . import saved_progress as SP
    users = _login_tables(game_elf)
    if not users:
        return
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, SP.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(SP.logins_text(users))
    result.saved_file = path


def saved_into(result, game_elf, scratch, setting=0):
    """``saved.cfg`` for *result*'s card: the store on, the service menu's SAVED PROGRESS value *setting* (0: none),
    and where *game_elf* keeps its players' Insider logins (a logged-in player's progress is their own)."""
    from . import saved_progress as SP
    users = _login_tables(game_elf)                     # None: then each player's is their slot's
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, SP.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(SP.cfg_text(setting, users, getattr(getattr(result, "profile", None), "game_dir", "") or ""))
    result.saved_file = path
    result.lines.append("saved progress: %s" % SP.HOW)
    result.lines.append("saved progress: %s" % ("cleared by the service menu's SAVED PROGRESS (Clear) and by a factory "
                                                "reset" if setting else "no SAVED PROGRESS row in the service menu: "
                                                "nothing on the machine clears it"))
    if not users:
        result.lines.append("saved progress: this game program's Insider logins were not found - each player's "
                            "progress is their player number's")
    return result


# ---- PAD-1668: VIDEO MODES ------------------------------------------------------------------------------------------
def video_modes_into(result, scratch, setting):
    """``videomodes.cfg`` for *result*'s card: where the service menu's VIDEO MODES row keeps its value *setting* (an
    address, or the runtime's word on the shared MORE SETTINGS rows), for ``pm_video_modes()``."""
    from . import video_modes_setting as VMS
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, VMS.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(VMS.cfg_text(setting))
    result.videomodes_file = path
    result.lines.append("video modes: %s" % VMS.HOW)
    return result


def battle_idle_into(result, scratch, setting):
    """PAD-2078 round 6: ``battleidle.cfg`` for *result*'s card: where the service menu's BATTLE AUTO QUIT row keeps its
    value *setting*, for the battle's ``pm_cfg_setting``."""
    from . import split_battle as SB
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, SB.IDLE_CFG)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(SB.idle_cfg_text(setting))
    result.battleidle_file = path
    result.lines.append("battle: the service menu's BATTLE AUTO QUIT (seconds, 0 Off) reaches the battle")
    return result


def battle_rows_into(result, scratch, settings):
    """PAD-2169: a cfg file for each of the battle's other rows in *settings* ({key: where it keeps its value}):
    SPLIT FLIPPER BATTLE (``battlemenu.cfg``), BATTLE ROUNDS, BATTLE COMBO PHASE and BATTLE ABILITIES, for the
    battle's ``pm_cfg_setting``."""
    from . import split_battle as SB
    os.makedirs(scratch, exist_ok=True)
    files = list(getattr(result, "battlerow_files", None) or [])
    for key in SB.ROW_KEYS:
        if not settings.get(key):
            continue
        path = os.path.join(scratch, SB.ROWS[key][2])
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(SB.row_cfg_text(key, settings[key]))
        files.append(path)
        result.lines.append("battle: the service menu's %s reaches the battle" % SB.ROWS[key][0])
    result.battlerow_files = files
    return result


# ---- PAD-1280: the owner's records on the game's high scores ---------------------------------------
def records_plan(project, game_elf, prof):
    """A plan carrying only the owner's records: no mode, no scene; the runtime and the title's port on p2 with
    ``records.cfg`` (:func:`records_into`)."""
    from . import mode_records as MRec
    why = MRec.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to file high scores on"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def records_into(result, game_elf, scratch, records):
    """``records.cfg`` for *result*'s card: *records*, each game's mode they count in named by its object read off
    *game_elf* (:func:`.mode_records.game_modes`); a record whose mode the program has not is left out, said in
    the plan's lines."""
    from . import mode_project as MP
    from . import mode_records as MRec
    why = MRec.title_refusal(result.profile)
    if why:
        raise ModeWriteError(why)
    try:
        port = MP.read_port(MP.port_path(result.profile))
    except (OSError, MP.ModeProjectError):
        raise ModeWriteError(MRec.NO_PORT % result.profile.label) from None
    modes = MRec.game_modes(game_elf, port)
    try:
        text = MRec.cfg_text(records, modes)
    except MRec.RecordError as e:
        raise ModeWriteError(str(e)) from None
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, MRec.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.records_file = path
    names = {"game:%d" % i: n for i, n, _o in modes}
    for line in text.splitlines():
        if line.startswith("# ") and " left out: " in line:
            result.lines.append("records: " + line[2:])
    for r in records[:MRec.MAX_RECORDS]:
        if not r["mode"].startswith("game:") or r["mode"] in names:
            result.lines.append("records: %s - %s" % (r["name"], MRec.describe(r, names)))


# ---- PAD-1204: the score feed --------------------------------------------------------------------
def speaker_plan(project, game_elf, prof):
    """PAD-2714: a plan carrying only the speaker: the runtime and the title's port, with :func:`speaker_into`'s files."""
    from . import machine_speaker as MSP
    why = MSP.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to see a game on"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def speaker_into(result, game_elf, scratch, name, only):
    """PAD-2714: the speaker's files for *result*'s card, which phones list as *name*; *only* when the card carries no
    modes (the runtime then arms this and what else the card asked for, and nothing more)."""
    from . import machine_speaker as MSP
    why = MSP.title_refusal(result.profile)
    if why:
        raise ModeWriteError(why)
    try:
        result.speaker_files = MSP.write_files(os.path.join(scratch, "speaker"), name, game_elf, only,
                                               MSP.core.options(result.project))
    except MSP.SpeakerError as e:
        raise ModeWriteError(str(e)) from None
    result.lines.append("speaker: %s" % MSP.how(name, result.project))


def feed_plan(project, game_elf, prof):
    """A plan carrying only the score feed: no mode, no scene; the runtime and the title's port on p2 with
    ``scorefeed.cfg`` (:func:`feed_into`)."""
    from . import score_feed as SF
    why = SF.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to see a game's end on"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def feed_into(result, game_elf, scratch, url, only, online_setting=0, lights=None):
    """``scorefeed.cfg`` for *result*'s card: *url*, the game's name, the logins' tables read off *game_elf*; *only*
    when the card carries no modes (the runtime then arms this alone); *online_setting* the ONLINE CO-OP row's live
    value (Simon, 2026-11-27; 0: no such row)."""
    from . import score_feed as SF
    why = SF.title_refusal(result.profile)
    if why:
        raise ModeWriteError(why)
    try:
        live = bool(url and getattr(result, "project", "")) and SF.live_wanted(result.project)     # PAD-1575
        text = SF.cfg_text(url, getattr(result.profile, "label", ""), game_elf, only, live=live,
                           player=SF.port_player(result.profile) if live else 0)
        if lights or live:                          # PAD-2465: how a jackpot is known, and the lights it goes to
            from . import room_lights as RL
            text += "".join(l + "\n" for l in RL.card_lines(lights, game_elf, port=getattr(result, "port", None)))
    except SF.ScoreFeedError as e:
        raise ModeWriteError(str(e)) from None
    from . import online_coop as OC                 # PAD-1479: the campaign this card plays in
    oc = OC.wanted(getattr(result, "project", "")) if getattr(result, "project", "") else None
    if oc and url and oc["url"].strip() == url.strip():
        text += "".join(l + "\n" for l in OC.cfg_lines(oc))
        if online_setting:                          # Simon: the ONLINE CO-OP row switches it
            text += "online_row 0x%08x\n" % online_setting
        result.lines.append("online co-op: %s" % (OC.HOW % (oc["campaign"], oc["team"], url)))
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, SF.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.scorefeed_file = path
    if lights:
        result.lines.append("room lights: %s" % RL.how(lights))
        if not url:
            return result
    result.lines.append("score feed: %s%s" % (SF.HOW % url, "" if "\nusers " in text
                                              else " (this game's Insider logins are not known: the reports name none)"))
    if live:                                        # PAD-1575
        result.lines.append("score feed: and while a game is played, its events (balls, players, scores, modes)")
        _names_font(result, scratch)
    return result


# ---- PAD-1041: Prolonged Competition on the start menu -------------------------------------------
def comp_plan(project, game_elf, prof):
    """A plan carrying only Prolonged Competition: no mode, no scene; the runtime and the title's port on p2 with
    ``comp.cfg`` (:func:`comp_into`)."""
    from . import prolonged_comp as PCo
    why = PCo.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows the start menu of"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def comp_into(result, game_elf, scratch, only, setting=0):
    """``comp.cfg`` for *result*'s card: the Competition flag and the menu's captions read off *game_elf*; *only* when
    the card carries no modes (the runtime then arms this alone); *setting* PROLONGED COMPETITION's row (Simon,
    2026-12-03)."""
    from . import prolonged_comp as PCo
    why = PCo.title_refusal(result.profile)
    if why:
        raise ModeWriteError(why)
    try:
        text = PCo.cfg_text(game_elf, only, setting=setting)
    except PCo.CompError as e:
        raise ModeWriteError(str(e)) from None
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, PCo.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.comp_file = path
    result.lines.append("prolonged competition: %s" % PCo.HOW)
    return result


# ---- PAD-1022: inactivity pauses the game's timers -----------------------------------------------
def idle_plan(project, game_elf, prof):
    """A plan carrying only inactivity pausing the timers: no mode, no scene; the runtime and the title's port on p2
    with ``idle.cfg`` (:func:`idle_into`)."""
    from . import idle_pause as IP
    why = IP.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to pause the timers of"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def idle_into(result, scratch, only):
    """``idle.cfg`` for *result*'s card; *only* when the card carries no modes (the runtime then arms this alone)."""
    from . import idle_pause as IP
    why = IP.title_refusal(result.profile)
    if why:
        raise ModeWriteError(why)
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, IP.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(IP.cfg_text(only))
    result.idle_file = path
    result.lines.append("inactivity pauses timers: %s" % IP.HOW)
    return result


# ---- PAD-1894: phone Wi-Fi QR codes ---------------------------------------------------------------------------
def wifi_qr_plan(project, game_elf, prof, scratch):
    """A plan carrying only phone Wi-Fi QR codes: no mode, no scene; the runtime and the title's port on p2 with
    ``wifiqr.cfg`` (:func:`wifi_qr_into`). An older build's port gets its scan store from the card's own program
    (:func:`with_wifi_qr`)."""
    from . import wifi_qr as WQ
    why = WQ.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = with_wifi_qr(find_port(prof, game_elf), game_elf, scratch)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to read phone Wi-Fi QR codes "
                             "on" % prof.label) from None
    if not WQ.port_file_has_site(port):
        raise ModeWriteError(WQ.NO_SCAN)
    return ModePlan(project=project, profile=prof, port=port, build=None)


def wifi_qr_into(result, game_elf, scratch, only):
    """``wifiqr.cfg`` for *result*'s card; *only* when the card carries no modes (the runtime then arms this alone).
    A port without the scan store gets it from the card's own program (:func:`with_wifi_qr`)."""
    from . import wifi_qr as WQ
    why = WQ.title_refusal(result.profile)
    if why:
        raise ModeWriteError(why)
    if result.port:
        result.port = with_wifi_qr(result.port, game_elf, scratch)
    if not WQ.port_file_has_site(result.port):
        raise ModeWriteError(WQ.NO_SCAN)
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, WQ.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(WQ.cfg_text(only))
    result.wifiqr_file = path
    result.lines.append("phone wi-fi qr codes: %s" % WQ.HOW)
    return result


# ---- PAD-1115: a game screen that shows a replaced clip lasts as long as the clip ----------------
def screen_plan(project, game_elf, prof):
    """A plan carrying only the screen times (:mod:`.screen_time`): no mode, no scene; the runtime and the
    title's port on p2 with ``stime`` lines in ``clips.cfg`` (:func:`screen_into`)."""
    if prof is None:
        raise ModeWriteError("the app cannot tell which game this project is for")
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to time the screens of"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def screen_into(result, scratch, lines, only):
    """Put the screen times' ``stime`` *lines* in *result*'s ``clips.cfg``: after the random clips' lines when the
    build has them, else in a file of their own (``only`` first when the card carries no modes)."""
    from . import clip_variants as CV
    if not lines:
        return result
    path = getattr(result, "clips_file", "")
    if path and os.path.isfile(path):
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write("# PAD-1115: screens that last as long as their clip\n" + "\n".join(lines) + "\n")
    else:
        os.makedirs(scratch, exist_ok=True)
        path = os.path.join(scratch, CV.CFG_NAME)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("# PAD-1115: screens that last as long as their clip (pad_mode_runtime.c)\n"
                    + ("only\n" if only else "") + "\n".join(lines) + "\n")
        result.clips_file = path
    for line in lines:
        cols = line.split("\t")
        result.lines.append("screen times: the %s screen lasts as long as its clip, %.2f s"
                            % (cols[5], int(cols[4]) / 1000.0))
    return result


# ---- PAD-1040: the cabinet's expression light shows ----------------------------------------------
def cabs_plan(project, game_elf, prof):
    """A plan carrying only the expression light shows: no mode, no scene; the runtime and the title's port on p2
    with ``cabshow.cfg`` (:func:`cabs_into`)."""
    from . import cab_shows as CS
    why = CS.title_refusal(prof, CS.load_added(project))
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows the cabinet lights of"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def cabs_into(result, scratch, shows, sids_of, only, log=None, game_elf=None):
    """``cabshow.cfg`` for *result*'s card; *only* when the card carries no modes (the runtime then arms the shows
    alone, before the score gate: the card stays on Insider Connected). PAD-1063: a show with a step of the game's own
    show needs *game_elf*'s show table (:func:`.cab_stock.read`); without it that show is left out."""
    from . import cab_shows as CS
    added = CS.load_added(getattr(result, "project", "") or "")
    why = CS.title_refusal(result.profile, added)
    if why:
        raise ModeWriteError(why)
    stock = None
    if game_elf and any(CS.uses_game(s) for s in shows):
        from . import cab_stock
        try:
            stock = cab_stock.read(game_elf)
        except Exception as e:                          # noqa: BLE001 - those shows are left out, said below
            if log:
                log("Expression lights: the game's own shows could not be read (%s)." % e, "warning")
    recs = _cab_recs(result, scratch, shows, added, log)          # PAD-1516
    sounds = ""                                         # PAD-2637: the added songs, as this card plays them
    if getattr(result, "sounds_file", "") and any(s.get("ver") for s in shows):
        with open(result.sounds_file, encoding="utf-8") as f:
            sounds = f.read()
    text, skipped = CS.cfg_text(shows, sids_of, only, stock=stock, recs=recs, sounds=sounds,
                                files=CS.song_files(getattr(result, "project", "") or ""))
    added_songs = {s["name"] for s in shows if s.get("ver")}
    for name in skipped:
        if log and name in added_songs:
            log("Expression lights: the show \"%s\" is left out: it has no steps, or the song you added for it is not "
                "on this card. The song's own show plays, if it has one." % name, "warning")
        elif log:
            log("Expression lights: the show \"%s\" is left out: it has nothing to play with that this game has, no steps, or a "
                "step of the game's own show this card's program does not have." % name, "warning")
    if len(skipped) == len(shows):
        return result
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, CS.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.cabshow_file = path
    result.lines.append("expression lights: %d show(s): %s" % (
        len(shows) - len(skipped), CS.played_words([s for s in shows if s["name"] not in skipped])))
    addcab_into(result, scratch, added)
    return result


def _cab_recs(result, scratch, shows, added, log=None):
    """PAD-1516: the recordings *shows* play, copied into *scratch* as ``cabrec<n>.bin`` (result.cabrec_files), each
    with the map of THIS cabinet's lights (the port's ``cablamp`` order, or the lights the owner adds) onto its own:
    ``{name: {file, period, frames, lights, map}}`` for :func:`.cab_shows.cfg_text`."""
    from . import cab_rec as CR
    from . import cab_shows as CS
    from . import mode_project as MP
    names = sorted({r for s in shows for r in CS.recs_of(s)})
    if not names:
        return {}
    project = getattr(result, "project", "") or ""
    try:
        port = MP.read_port(MP.port_path(result.profile))
    except (OSError, MP.ModeProjectError):
        return {}
    lights = CS.added_layout(port, added) if added and added.get("on") else CS.layout_from_port(port)
    out, total = {}, 0
    os.makedirs(scratch, exist_ok=True)
    for name in names:
        r = CR.find(project, name)
        if r is None:
            if log:
                log("Expression lights: the pattern or recording \"%s\" is not in this project any "
                    "more." % name, "warning")
            continue
        if len(out) >= CS.REC_FILES_MAX:
            if log:
                log("Expression lights: a card carries %d patterns and recordings at most; \"%s\" is left out."
                    % (CS.REC_FILES_MAX, name), "warning")
            continue
        if os.path.getsize(r["file"]) > CR.BYTES_MAX:
            if log:
                log("Expression lights: the pattern or recording \"%s\" is too long for the card." % name, "warning")
            continue
        total += os.path.getsize(r["file"])
        if total > CR.CARD_BYTES_MAX:
            total -= os.path.getsize(r["file"])
            if log:
                log("Expression lights: a card carries %d MB of patterns and recordings at most; \"%s\" is left out."
                    % (CR.CARD_BYTES_MAX >> 20, name), "warning")
            continue
        fn = "cabrec%d.bin" % len(out)
        dst = os.path.join(scratch, fn)
        shutil.copyfile(r["file"], dst)
        result.cabrec_files.append(dst)
        out[name] = {"file": fn, "period": r["period"], "frames": r["frames"], "lights": r["lights"],
                     "map": CR.source_map(r["places"], lights)}
    return out


def addcab_into(result, scratch, added):
    """PAD-1448: ``addcab.cfg`` beside ``cabshow.cfg`` when the owner's cabinet adds lights the game has none of
    (cab_shows.norm_added): the runtime adds them to the game's own lights before it starts."""
    from . import cab_shows as CS
    from . import mode_project as MP
    if not added or not added.get("on"):
        return result
    try:
        port = MP.read_port(MP.port_path(result.profile))
    except (OSError, MP.ModeProjectError):
        return result
    text = CS.added_cfg_text(port, added)
    if not text:
        return result
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, CS.ADD_CFG)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.addcab_file = path
    result.lines.append("added cabinet lights: %d speaker light(s), %d blade pixel(s) a side, on the Cabinet Lights "
                        "board" % (added["speakers"], added["blades"]))
    return result


# ---- PAD-1589: colour-blind insert colours and spoken scores ------------------------------------
def dex_plan(project, game_elf, prof):
    """PAD-2177: a plan carrying only the Pokemon species the card makes catchable: no mode, no scene; the 64-bit
    runtime and the title's port with ``dex.cfg`` (:func:`dex_into`)."""
    if prof is None:
        raise ModeWriteError("the app cannot tell which game this project is for")
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows" % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def dex_into(result, scratch, text):
    """PAD-2177: ``dex.cfg`` (*text*, :meth:`.pokemon_dex.Dex.dex_cfg`) for *result*'s card."""
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, "dex.cfg")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.dex_file = path
    n = sum(1 for ln in text.splitlines() if ln.startswith("slot "))
    result.lines.append("species: %d Pokemon the game can't catch become catchable, each kept in a player "
                        "property of its own." % n)
    return result


def access_plan(project, game_elf, prof):
    """A plan carrying only the accessibility options: no mode, no scene; the runtime and the title's port on p2 with
    ``access.cfg`` (:func:`access_into`)."""
    from . import accessibility as AC
    why = (AC.title_refusal(prof, "cvd") and AC.title_refusal(prof, "spoken")
           and AC.title_refusal(prof, "captions"))
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows" % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def access_into(result, game_elf, scratch, access, only=False):
    """``access.cfg`` for *result*'s card: *access* (:func:`plan`'s), the flipper buttons read off *game_elf*, *only*
    when the card carries no modes."""
    from . import accessibility as AC
    from . import sound_modes as SMo
    access = dict(access or {})
    preset = access.get("cvd") or ""
    if preset and AC.title_refusal(result.profile, "cvd"):
        result.lines.append("color-blind inserts: left out - %s" % AC.title_refusal(result.profile, "cvd"))
        preset = ""
    colors = dict(access.get("colors") or {})           # PAD-2609: the project's own lamp colours
    if colors and AC.title_refusal(result.profile, "colors"):
        result.lines.append("lamp colors: left out - %s" % AC.title_refusal(result.profile, "colors"))
        colors = {}
    spoken = bool(access.get("spoken"))
    flippers = ((SMo.flipper_buttons(game_elf) + [0, 0])[:2] if spoken and AC.flipper_hold_ok(result.profile)
                else (0, 0))                        # PAD-1607: no flipper hold where the runtime cannot see the edges
    captions = dict(access.get("captions") or {})       # PAD-2337: {key: (ms, words)}
    if captions and AC.title_refusal(result.profile, "captions"):
        result.lines.append("captions: left out - %s" % AC.title_refusal(result.profile, "captions"))
        captions = {}
    os.makedirs(scratch, exist_ok=True)
    if captions:
        captions = _captions_into(result, scratch, captions, access.get("captions_setting") or 0)
    if not preset and not colors and not spoken and not captions:
        return result
    text = AC.cfg_text(preset, access.get("cvd_setting") or 0, spoken, access.get("spoken_setting") or 0, flippers,
                       only=only, captions=bool(captions), captions_setting=access.get("captions_setting") or 0,
                       look=access.get("caption_look"), look_settings=access.get("look_settings"), colors=colors)
    path = os.path.join(scratch, AC.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.access_file = path
    if colors:
        result.lines.append("lamp colors: %d of the game's colors changed on its RGB inserts%s" % (
            len(colors), " while COLOR BLIND is Off" if preset else ""))
    if preset:
        result.lines.append("color-blind inserts: %s colors on the game's RGB inserts, %s" % (
            AC.PRESETS[preset][1].lower(), "switched in the service menu (COLOR BLIND)" if access.get("cvd_setting")
            else "always (no COLOR BLIND row in the service menu)"))
    if spoken:
        result.lines.append("spoken scores: player and score at each ball's end%s, %s" % (
            " and on the left flipper button held in attract" if flippers[0] else "",
            "switched in the service menu (SPOKEN SCORES), Off to start with" if access.get("spoken_setting")
            else "always on (no SPOKEN SCORES row in the service menu)"))
    return result


def _names_font(result, scratch):
    """PAD-2467: the letters the players' names are shown in at each turn (the captions' own), beside the runtime;
    without them the names are only spoken."""
    from . import captions as CAP
    files = list(getattr(result, "asset_files", None) or ())
    if any(n == CAP.FONT_NAME for n, _ in files):
        return
    font = os.path.join(scratch, CAP.FONT_NAME)
    try:
        CAP.write_font(font)
    except Exception as e:                              # noqa: BLE001 - never fails a build
        result.lines.append("player names: spoken only - %s" % str(e).rstrip("."))
        return
    result.asset_files = files + [(CAP.FONT_NAME, font)]
    result.lines.append("player names: typed on the phone, shown and spoken at each turn")


def _captions_into(result, scratch, rows, setting):
    """PAD-2337: ``captions.cfg`` and its letters beside the runtime; the rows, or ``{}`` when they could not be made
    (the card is written without captions, and a line says so)."""
    from . import captions as CAP
    cfg, font = os.path.join(scratch, CAP.CFG_NAME), os.path.join(scratch, CAP.FONT_NAME)
    text = CAP.cfg_text(rows)
    try:
        CAP.write_font(font)
        with open(cfg, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except Exception as e:                              # noqa: BLE001 - never fails a build
        result.lines.append("captions: left out - %s" % str(e).rstrip("."))
        return {}
    result.asset_files = [f for f in getattr(result, "asset_files", None) or () if f[0] != CAP.FONT_NAME] + [
        (CAP.CFG_NAME, cfg), (CAP.FONT_NAME, font)]
    result.lines.append("captions: the words of %d recordings, %s" % (
        text.count("\n"), "switched in the service menu (CAPTIONS), Off by default" if setting
        else "always on (no CAPTIONS row in the service menu)"))
    return rows


# ---- PAD-1033: a handicap for each player ------------------------------------------------------
def menu_plan(project, game_elf, prof):
    """A plan carrying only service menu settings (BOOT MENU FLIPPER's ``padmenu.cfg``, the shared rows'
    ``settings.cfg``): no mode, no scene; the runtime and the title's port on p2 beside them. Simon (2026-11-25): the
    first Write of the row alone stopped with "none of the project's random clips can go on this card"."""
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to add service menu settings "
                             "to" % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def handicap_plan(project, game_elf, prof):
    """A plan carrying only the players' handicaps: no mode, no scene; the runtime and the title's port on p2 with
    ``handicap.cfg`` (:func:`handicap_into`)."""
    from . import handicap as HC
    why = HC.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to give handicaps to"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def handicap_into(result, game_elf, scratch, setting=0, only=False, difficulty=0):
    """``handicap.cfg`` for *result*'s card: the flipper buttons and each level's changes read off *game_elf*, the
    service menu's HANDICAP value *setting* when it switches them, *only* when the card carries no modes. PAD-2061:
    *difficulty* is the GAME DIFFICULTY row's value (0: none), its presets' changes after the levels; a project that
    ticked the game difficulty alone has no pick."""
    from . import handicap as HC
    from . import sound_modes as SMo
    why = HC.title_refusal(result.profile)
    if why:
        raise ModeWriteError(why)
    key = SMo.title_key(result.profile)
    try:
        port = MP.read_port(result.port) if result.port and os.path.isfile(result.port) else None
        project = getattr(result, "project", "")
        custom = HC.load_custom(project)               # the owner's levels (the Levels dialog)
        pick = HC.load(project) or not HC.load_difficulty(project)   # PAD-2061: no pick with the difficulty alone
        diff_custom = HC.load_diff_custom(project)     # the owner's presets (the Presets dialog)
        if not pick and not difficulty:
            raise ModeWriteError("the game difficulty needs its GAME DIFFICULTY row in the service menu, and this "
                                 "card has no spare row left for it")
        text = HC.cfg_text(game_elf, key, setting=setting, only=only, port=port, custom=custom, pick=pick,
                           difficulty=difficulty, diff_custom=diff_custom)
        said = HC.describe(game_elf, key, custom) if pick else []
        presets = (HC.describe_presets(HC.presets_from(HC.facts(game_elf, key), diff_custom)) if difficulty else [])
    except (HC.HandicapError, MP.ModeProjectError, OSError, ValueError) as e:
        raise ModeWriteError(str(e)) from None
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, HC.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.handicap_file = path
    result.handicap_pick, result.difficulty_on = bool(pick), bool(difficulty)
    if pick:
        result.lines.append("handicaps: %s" % HC.HOW)
        result.lines.append("handicaps: %s" % ("switched in the service menu (HANDICAP), Off by default" if setting
                                               else "always on (no HANDICAP row in the service menu)"))
        for lv, words in said:
            result.lines.append("handicap %+d: %s" % (lv, "; ".join(words)))
    if difficulty:
        result.lines.append("game difficulty: %s" % HC.DIFF_HOW)
        for name, words in presets:
            result.lines.append("game difficulty %s: %s" % (name, "; ".join(words) or "the game's own settings"))
    return result


# ---- PAD-1017: co-op play ----------------------------------------------------------------------
def coop_plan(project, game_elf, prof):
    """A plan carrying only co-op play: no mode, no scene; the runtime and the title's port on p2 with
    ``coop.cfg`` (:func:`coop_into`)."""
    from . import coop_play as CP
    why = CP.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to add co-op play to"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


#: PAD-1079: the bank crop the characters' videos play at (the identity: the clip on the glass as made)
CLIP_CROP = "Normal"
_IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)


def coop_clips_into(result, stock_bank, scratch, ffmpeg=None, progress=None):
    """PAD-1079: each co-op character's video, made into a clip of the bank's size with the picture where its card's
    window is (coop_play.window_clip), added to the bank scene the build has so far (the modes' and attract items'
    own, or the stock one). Returns ``[(character number, clip name)]`` for coop.cfg's ``char_clip`` lines ([] when no
    character has one, or the title has no backdrop to play them in). They play at the bank's ``Normal`` crop (the
    surface 1:1 on the glass, so the window lands where the card's is; Godzilla's backdrop_crop, ScoreFrame, scales it
    1.065 and moves it -43,-98): a bank without one gets no videos."""
    from . import clip_variants as CV
    from . import coop_play as CP
    from . import video_bank as VB
    project = getattr(result, "project", "")
    prof = result.profile
    got = CP.clip_entries(project)
    if not got or not CP.wants_screens(project, prof):
        return []
    if not CP.can_video(prof):
        result.lines.append("co-op characters: their videos are left out - %s cannot play a clip behind its "
                            "screens yet, so their pictures show" % prof.label)
        return []
    if not stock_bank:
        raise ModeWriteError("the co-op characters' videos: the card's video bank was not read")
    if not ffmpeg:
        from ...core.audio import find_ffmpeg
        ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ModeWriteError("the co-op characters' videos need ffmpeg, and none was found")
    bank_card = CV.bank_scene(prof)
    bank_src = dict(result.replaced).get(bank_card, "")
    if bank_src:
        with open(bank_src, "rb") as f:
            bank = f.read()
    else:
        bank = stock_bank
    if VB.crop_transform(stock_bank, CLIP_CROP) != _IDENTITY:
        result.lines.append("co-op characters: their videos are left out - %s's video bank has no %s crop that plays "
                            "a clip 1:1 on the glass, so their pictures show" % (prof.label, CLIP_CROP))
        return []
    w, h = VB.clip_frame(stock_bank)
    assets = bank_card[:-len("scene.radium")] + "scene.assets/"
    folder = os.path.join(scratch, "coop_clips")
    os.makedirs(folder, exist_ok=True)
    out, put = [], []
    for k, (i, name, src) in enumerate(got):
        if progress is not None:
            progress(k, len(got), "Making the co-op characters' videos (%d of %d)..." % (k + 1, len(got)))
        made = os.path.join(folder, "%s.mp4" % name)
        try:
            _coop_kept(project, made, [src], ("window", w, h, ffmpeg),
                       lambda: CP.window_clip(src, made, w, h, ffmpeg))
        except CP.CoopError as e:
            raise ModeWriteError(str(e)) from None
        put.append((name, made))
        out.append((i + 1, name))
    bank = _coop_clips_put(result, bank, put, assets, "the co-op characters' videos")
    if not bank_src:
        bank_src = os.path.join(scratch, "coop_tree", *bank_card.split("/"))
        os.makedirs(os.path.dirname(bank_src), exist_ok=True)
        result.replaced.append((bank_card, bank_src))
    with open(bank_src, "wb") as f:
        f.write(bank)
    names = {i: c["name"] for i, c in enumerate(CP.load_characters(project)["list"])}
    result.lines.append("co-op characters: a video in the picture's place for %s"
                        % ", ".join(names.get(n - 1, str(n)) for n, _name in out))
    return out



def _coop_clips_put(result, bank, clips, assets, what):
    """PAD-2277: every ``(name, made)`` of ``clips`` put as :func:`_coop_clip_put` puts one, the bank read once for
    all of them. ``what`` starts the message of a clip that cannot go in."""
    from . import video_bank as VB
    name = clips[0][0] if clips else ""
    try:
        edit = VB.BankEdit(bank)
        for name, made in clips:
            _coop_clip_put(result, edit, name, made, assets)
        return edit.done()
    except VB.VideoBankError as e:
        raise ModeWriteError("%s: %s could not be added to the video bank (%s)" % (what, name, e)) from None


def _coop_clip_put(result, edit, name, made, assets):
    """PAD-1552: the co-op clip ``name`` (the file ``made``) into the bank scene ``edit`` (a video_bank.BankEdit).
    A card an earlier build gave co-op clips (Heisei V2.3 written over by another project with co-op characters)
    already has clips of our names: the bank has no way to take one out, and adding one again was refused ("the
    bank already has a clip called 'PadCoopIntro'"), so the build stopped. Such a clip's entry and file take this
    one instead, as a random clip's does (PAD-862, clip_variants): the bank keeps its size and the card one file.
    ``assets``: the bank's ``scene.assets/`` folder on the card."""
    size = os.path.getsize(made)
    if name in edit:
        result.replaced.append((assets + edit.set_size(name, size), made))
    else:
        result.new.append((assets + edit.add(name, size)["path"], made))


def coop_intro_into(result, stock_bank, scratch, ffmpeg=None, progress=None):
    """PAD-1114: the co-op and team games' intro video, made into a full-screen clip of the bank's size
    (coop_play.intro_clip, the whole picture fitted in) and added to the bank scene the build has so far (the modes',
    the characters' videos' or the stock one). Returns ``(clip name, ms)`` for coop.cfg's ``intro`` line, or None when
    the project has no intro. Its sound is the sound build's (sound_modes "the co-op intro")."""
    from . import clip_variants as CV
    from . import coop_play as CP
    from . import video_bank as VB
    from ...core.video import detect_video_info
    project = getattr(result, "project", "")
    src = CP.intro_path(project) if project else ""
    if not src:
        return None
    if not stock_bank:
        raise ModeWriteError("the co-op intro video: the card's video bank was not read")
    if not ffmpeg:
        from ...core.audio import find_ffmpeg
        ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ModeWriteError("the co-op intro video needs ffmpeg, and none was found")
    if progress is not None:
        progress(0, 1, "Making the co-op intro video...")
    bank_card = CV.bank_scene(result.profile)
    bank_src = dict(result.replaced).get(bank_card, "")
    if bank_src:
        with open(bank_src, "rb") as f:
            bank = f.read()
    else:
        bank = stock_bank
    w, h = VB.clip_frame(stock_bank)
    folder = os.path.join(scratch, "coop_clips")
    os.makedirs(folder, exist_ok=True)
    made = os.path.join(folder, "%s.mp4" % CP.INTRO_CLIP)
    try:
        _coop_kept(project, made, [src], ("intro", w, h, ffmpeg), lambda: CP.intro_clip(src, made, w, h, ffmpeg))
    except CP.CoopError as e:
        raise ModeWriteError(str(e)) from None
    info = detect_video_info(made)
    ms = int(round(float(getattr(info, "duration", 0) or 0) * 1000)) if info else 0
    bank = _coop_clips_put(result, bank, [(CP.INTRO_CLIP, made)], bank_card[:-len("scene.radium")] + "scene.assets/",
                           "the co-op intro video")
    if not bank_src:
        bank_src = os.path.join(scratch, "coop_tree", *bank_card.split("/"))
        os.makedirs(os.path.dirname(bank_src), exist_ok=True)
        result.replaced.append((bank_card, bank_src))
    with open(bank_src, "wb") as f:
        f.write(bank)
    result.lines.append("co-op intro: %s (%.1f s) opens each co-op and team game; both flipper buttons skip it"
                        % (os.path.basename(src), ms / 1000.0))
    return CP.INTRO_CLIP, ms


def coop_ceremony_into(result, stock_bank, scratch, ffmpeg=None, progress=None):
    """PAD-1219: what plays behind the co-op award cards, filling the glass with the game's HUD off it. The owner's
    awards ceremony video (coop_play.ceremony_path), made into a silent full-screen clip of the bank's size
    (coop_play.intro_clip) and added to the bank scene the build has so far, at the bank's "Normal" crop; else the
    game's own End of Ball Bonus loop at the crop the game plays it at. Returns ``(clip name, crop)`` for coop.cfg's
    ``ceremony`` line, or None when there is neither (the runtime keeps the city under the cards, HUD off)."""
    from . import coop_play as CP
    from . import video_bank as VB
    from ...core.video import detect_video_info
    project = getattr(result, "project", "")
    src = CP.ceremony_path(project) if project else ""
    if not src:
        loop = CP.bonus_loop(stock_bank) if stock_bank else None
        if loop is None:
            result.lines.append("co-op awards: the cards show over the main play, the HUD off it - %s's video bank "
                                "has no End of Ball Bonus loop the app knows" % result.profile.label)
            return None
        result.lines.append("co-op awards: the cards show over the game's End of Ball Bonus loop (%s)" % loop[0])
        return loop
    bank_card, bank, bank_src = _coop_bank(result, stock_bank, "the co-op awards ceremony video")
    ffmpeg = _ffmpeg_for(ffmpeg, "the co-op awards ceremony video")
    if progress is not None:
        progress(0, 1, "Making the co-op awards ceremony video...")
    w, h = VB.clip_frame(stock_bank)
    folder = os.path.join(scratch, "coop_clips")
    os.makedirs(folder, exist_ok=True)
    made = os.path.join(folder, "%s.mp4" % CP.CEREMONY_CLIP)
    try:
        _coop_kept(project, made, [src], ("intro", w, h, ffmpeg), lambda: CP.intro_clip(src, made, w, h, ffmpeg))
    except CP.CoopError as e:
        raise ModeWriteError(str(e)) from None
    info = detect_video_info(made)
    bank = _coop_clips_put(result, bank, [(CP.CEREMONY_CLIP, made)],
                           bank_card[:-len("scene.radium")] + "scene.assets/", "the co-op awards ceremony video")
    _coop_bank_put(result, scratch, bank_card, bank, bank_src)
    result.lines.append("co-op awards: %s (%.1f s, looped) plays behind the award cards"
                        % (os.path.basename(src), float(getattr(info, "duration", 0) or 0) if info else 0.0))
    return CP.CEREMONY_CLIP, "Normal"


#: PAD-1939: where each co-op clip a build made is kept, in the project, so a build with nothing new for it takes the
#: one made before instead of running ffmpeg again (DoomWalrus666: a build with one changed video took as long as ever)
COOP_KEPT_DIR = (".write_cache", "coop_clips")


def _coop_kept(project, made, inputs, params, make):
    """PAD-1939: *make()* writes the clip *made*, unless the project keeps one made from the same *inputs* (files,
    by their bytes), *params* and clip-making code, which is copied to *made* instead. What *make* writes is then kept
    for the next build. Without a project, or with ``PAD_STERN_AUDIO_CACHE=0``, it just makes it."""
    import hashlib
    import json
    import shutil
    if not project or os.environ.get("PAD_STERN_AUDIO_CACHE", "").strip() == "0":
        make()
        return made
    from . import coop_play as CP
    # PAD-2277: the clips' own code, not all of two modules (an edit anywhere in them made every clip again) and
    # not their .py files, which an installed Mac or Linux app does not have (it kept nothing)
    h = hashlib.md5(b"coop-kept 2 ")
    h.update(kept_staging.code_reached(CP, ("window_clip", "intro_clip", "picked_clip", "bonus_clip")).encode())
    h.update(repr(params).encode("utf-8", "replace"))
    for path in inputs:
        h.update(b"\0")
        if path and os.path.isfile(path):
            fh = hashlib.md5()
            with open(path, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    fh.update(block)
            h.update(fh.digest())
    key = h.hexdigest()
    folder = os.path.join(project, *COOP_KEPT_DIR)
    name = os.path.basename(made)
    kept, note = os.path.join(folder, name), os.path.join(folder, name + ".json")
    try:
        with open(note, encoding="utf-8") as f:
            if json.load(f).get("key") == key and os.path.isfile(kept):
                shutil.copyfile(kept, made)
                return made
    except (OSError, ValueError, AttributeError):
        pass
    make()
    try:
        os.makedirs(folder, exist_ok=True)
        shutil.copyfile(made, kept)
        with open(note, "w", encoding="utf-8") as f:
            json.dump({"key": key}, f)
    except OSError:
        pass
    return made


def _coop_bank(result, stock_bank, what):
    """``(bank card path, the bank scene as the build has it so far, its scratch file or "")``."""
    from . import clip_variants as CV
    if not stock_bank:
        raise ModeWriteError("%s: the card's video bank was not read" % what)
    bank_card = CV.bank_scene(result.profile)
    bank_src = dict(result.replaced).get(bank_card, "")
    if bank_src:
        with open(bank_src, "rb") as f:
            return bank_card, f.read(), bank_src
    return bank_card, stock_bank, ""


def _coop_bank_put(result, scratch, bank_card, bank, bank_src):
    if not bank_src:
        bank_src = os.path.join(scratch, "coop_tree", *bank_card.split("/"))
        os.makedirs(os.path.dirname(bank_src), exist_ok=True)
        result.replaced.append((bank_card, bank_src))
    with open(bank_src, "wb") as f:
        f.write(bank)


def _ffmpeg_for(ffmpeg, what):
    if not ffmpeg:
        from ...core.audio import find_ffmpeg
        ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ModeWriteError("%s needs ffmpeg, and none was found" % what)
    return ffmpeg


def coop_picked_into(result, stock_bank, scratch, ffmpeg=None, progress=None):
    """PAD-1123: each co-op character's picked clip (a video, or a picture shown as long as its sound, at least
    coop_play.PICKED_STILL_SECONDS), made full-screen at the bank's size (coop_play.picked_clip) and added to the bank
    scene the build has so far. Returns ``[(character number, clip name, ms)]`` for coop.cfg's ``char_picked`` lines.
    Its sound is the sound build's (sound_modes "the co-op intro", one pseudo mode a character)."""
    from . import coop_play as CP
    from . import video_bank as VB
    from ...core.video import detect_video_info
    project = getattr(result, "project", "")
    got = CP.picked_entries(project) if project and CP.load_characters(project)["pick"] else []
    if not got:
        return []
    ffmpeg = _ffmpeg_for(ffmpeg, "the co-op characters' picked clips")
    bank_card, bank, bank_src = _coop_bank(result, stock_bank, "the co-op characters' picked clips")
    w, h = VB.clip_frame(stock_bank)
    assets = bank_card[:-len("scene.radium")] + "scene.assets/"
    folder = os.path.join(scratch, "coop_clips")
    os.makedirs(folder, exist_ok=True)
    chars = CP.load_characters(project)["list"]
    out, put = [], []
    for k, (i, name, src) in enumerate(got):
        if progress is not None:
            progress(k, len(got), "Making the co-op characters' picked clips (%d of %d)..." % (k + 1, len(got)))
        made = os.path.join(folder, "%s.mp4" % name)
        secs = None
        if CP.is_still(src):                            # a picture: as long as its sound, if it has a longer one
            snd = CP.picked_sound_source(project, chars[i])
            secs = max(CP.PICKED_STILL_SECONDS, min(CP.media_seconds(snd, ffmpeg) if snd else 0.0,
                                                    CP.PICKED_MAX_SECONDS))
        try:
            _coop_kept(project, made, [src], ("picked", w, h, ffmpeg, secs),
                       lambda: CP.picked_clip(src, made, w, h, ffmpeg, seconds=secs))
        except CP.CoopError as e:
            raise ModeWriteError(str(e)) from None
        info = detect_video_info(made)
        ms = int(round(float(getattr(info, "duration", 0) or 0) * 1000)) if info else 0
        put.append((name, made))
        out.append((i + 1, name, ms))
    bank = _coop_clips_put(result, bank, put, assets, "the co-op characters' picked clips")
    _coop_bank_put(result, scratch, bank_card, bank, bank_src)
    result.lines.append("co-op characters: a clip once picked for %s"
                        % ", ".join(chars[n - 1]["name"] for n, _name, _ms in out))
    return out


def coop_bonus_into(result, stock_bank, scratch, read_card=None, ffmpeg=None, progress=None):
    """PAD-1123: the game's End of Ball Bonus loop made again for each co-op character with its picture (or video) and
    name on a strip at the foot of the screen (coop_play.bonus_clip), added to the bank scene the build has so far. The
    loop is the project's own file of it (the stock one extracted, or the owner's replacement) or else the card's. Returns
    ``(the game's loop name, [(character number, clip name)])`` for coop.cfg's ``bonus_loop`` / ``char_bonus`` lines,
    or None when the characters' bonus is off, or the bank has no bonus loop (one line says so)."""
    from . import clip_variants as CV
    from . import coop_play as CP
    from . import video_bank as VB
    project = getattr(result, "project", "")
    got = CP.bonus_entries(project) if project and CP.load_characters(project)["pick"] else []
    if not got:
        return None
    if CV.route_of(result.profile) != "clip_play":
        result.lines.append("co-op characters: not on the End of Ball Bonus - %s asks for its clips in a way the "
                            "runtime cannot swap one of them per teammate yet" % result.profile.label)
        return None
    bank_card, bank, bank_src = _coop_bank(result, stock_bank, "the co-op characters on the bonus")
    stock = VB.parse(stock_bank)
    loop = CP.bonus_loop(stock_bank, stock)
    if loop is None:
        result.lines.append("co-op characters: not on the End of Ball Bonus - %s's video bank has no bonus loop the "
                            "app knows" % result.profile.label)
        return None
    loop_name, crop = loop
    entry = next(c for c in stock.library.entries if c.name == loop_name)
    assets = bank_card[:-len("scene.radium")] + "scene.assets/"
    card_path = assets + entry.path
    src = ""
    for rel, path in CV.manifest(project).items():          # the project's own: an owner's replacement goes on too
        if path == card_path and os.path.isfile(os.path.join(project, *rel.split("/"))):
            src = os.path.join(project, *rel.split("/"))
            break
    folder = os.path.join(scratch, "coop_clips")
    os.makedirs(folder, exist_ok=True)
    if not src:
        blob = read_card(card_path) if read_card is not None else None
        if not blob:
            result.lines.append("co-op characters: not on the End of Ball Bonus - its loop (%s) could not be read off "
                                "the card" % loop_name)
            return None
        src = os.path.join(folder, "bonus_loop_stock.mp4")
        with open(src, "wb") as f:
            f.write(blob)
    ffmpeg = _ffmpeg_for(ffmpeg, "the co-op characters on the bonus")
    w, h = VB.clip_frame(stock_bank, stock)
    transform = VB.crop_transform(stock_bank, crop, stock)
    chars = CP.load_characters(project)
    theme = CP.theme_of(chars.get("theme"))
    seconds = CP.media_seconds(src, ffmpeg) or None
    out, put = [], []
    for k, (i, name, pic, vid) in enumerate(got):
        if progress is not None:
            progress(k, len(got), "Putting the co-op characters on the bonus (%d of %d)..." % (k + 1, len(got)))
        made = os.path.join(folder, "%s.mp4" % name)
        who = chars["list"][i]["name"]
        box = CP.bonus_box(transform, w, h, CP.bonus_strip(who))     # round 4: portrait bottom-right, name on its foot
        try:
            colour = chars["list"][i].get("colour") or theme["accent"]
            _coop_kept(project, made, [src, pic, vid, CP.backdrop_path(project, chars.get("theme"))],
                       ("bonus", box, ffmpeg, w, h, seconds, colour, who, repr(chars.get("theme"))),
                       lambda: CP.bonus_clip(src, made, box, ffmpeg, picture=pic, video=vid, size=(w, h),
                                             seconds=seconds, colour=colour, name=who, theme=chars.get("theme"),
                                             project=project))
        except CP.CoopError as e:
            raise ModeWriteError(str(e)) from None
        put.append((name, made))
        out.append((i + 1, name))
    bank = _coop_clips_put(result, bank, put, assets, "the co-op characters on the bonus")
    _coop_bank_put(result, scratch, bank_card, bank, bank_src)
    result.lines.append("co-op characters: on their teammate's End of Ball Bonus (%s, its portrait bottom-right, its name across the picture's foot) "
                        "for %s" % (loop_name, ", ".join(chars["list"][n - 1]["name"] for n, _name in out)))
    return loop_name, out


def _shrunk(rgba, factor):
    """PAD-2015: an RGBA picture (array) *factor* times its size, for a picture set that would not fit otherwise."""
    import numpy as np
    from PIL import Image
    h, w = int(rgba.shape[0]), int(rgba.shape[1])
    pic = Image.fromarray(np.asarray(rgba, dtype=np.uint8), "RGBA")
    return np.asarray(pic.resize((max(1, round(w * factor)), max(1, round(h * factor))), Image.LANCZOS))


def coop_drawn_into(result, project, scratch, ffmpeg=None, progress=None):
    """PAD-2015: a Spike 3 card's co-op cards. Spike 3 draws its display through Godot, so the pick, view, style and
    award cards cannot go into the HUD scene as on Spike 2: their pictures (the same :func:`.coop_play.pick_screens` /
    :func:`.coop_play.award_screens` draw for Spike 2, with no Classic patches) go into one picture set beside mode.so
    (:data:`.coop_play.DRAWN_SET`, with a font for their words), which the runtime draws over the game's display with
    the picture layer. A character with a video gets its card's window and a FILM FILE beside mode.so
    (:func:`.coop_play.film_file`), and the owner's awards ceremony video a film behind the award cards.
    Returns coop.cfg's lines for them ("" when the characters have no pick)."""
    from . import coop_play as CP
    from . import gfx_set
    from . import video_mode_build as VMB
    import numpy as np
    from PIL import Image
    chars = CP.load_characters(project)
    clips = CP.clip_entries(project, chars) if chars.get("pick") else []
    screens = (CP.pick_screens(project, words_for=CP.words_for(project), classic=False, videos=bool(clips))
               + CP.award_screens(project))
    if not screens:
        return ""
    # PAD-2142: each character's card on its teammate's End of Ball Bonus (bottom right), its picture in the portrait,
    # or the portrait left clear for its video under it; kept at twice its size and drawn at half
    bonus = CP.bonus_entries(project, chars) if chars.get("pick") else []
    theme = chars.get("theme")
    bx, by, _bw, _bh = CP.bonus_strip()
    for i, _clip, pic, vid in bonus:
        c = chars["list"][i]
        try:
            card = CP.bonus_card(c["name"], c.get("colour") or CP.theme_of(theme)["accent"], theme,
                                 picture="" if vid else pic, project=project, out_scale=2)
        except (OSError, ValueError) as e:
            raise ModeWriteError("character %d's bonus card: %s" % (i + 1, e)) from None
        screens.append({"name": CP.DRAWN_BONUS % (i + 1), "art_rgba": np.asarray(card.convert("RGBA")),
                        "x": bx, "y": by, "scale": 0.5})
    font = None
    for face in [f for f in VMB.PROMPT_FACES if os.path.isfile(f)] + [None]:
        try:
            font = gfx_set.ttf_font(face, CP.DRAWN_FONT_PX, name="coop")
            break
        except Exception:                                    # noqa: BLE001 - a face that does not load: the next
            continue
    cer_src = CP.ceremony_path(project) if project else ""
    if clips or cer_src:
        ffmpeg = _ffmpeg_for(ffmpeg, "the co-op videos")
    box = CP.film_window()
    cfw = int(round(box[2] * CP.DRAWN_FILM_SCALE / 2.0)) * 2
    cfh = int(round(box[3] * CP.DRAWN_FILM_SCALE / 2.0)) * 2
    # the set's room (the runtime's GFX_FILE_MAX) is the cards' alone: PAD-2142's films are files of their own
    room = CP.DRAWN_SET_MAX - CP.DRAWN_SET_ROOM
    cards = sum(int(s["art_rgba"].shape[0]) * int(s["art_rgba"].shape[1]) * 4 for s in screens)
    if cards > room:                                         # many characters: their cards kept smaller in the set
        store = max(0.25, (room / float(cards)) ** 0.5)
        screens = [dict(s, art_rgba=_shrunk(s["art_rgba"], store), store=store) for s in screens]
        result.lines.append("co-op characters: %d cards kept at %d%% of their size in the picture set, to fit its "
                            "%d MB (drawn back up to their size)" % (len(screens), round(store * 100),
                                                                     CP.DRAWN_SET_MAX >> 20))
    pics = [(s["name"], Image.fromarray(np.asarray(s["art_rgba"], dtype=np.uint8), "RGBA")) for s in screens]
    os.makedirs(scratch, exist_ok=True)
    films, extra = [], ""

    def film(src, file, w, h, fit):
        path = os.path.join(scratch, file)
        try:
            n = CP.film_file(src, path, w, h, ffmpeg, fit=fit)
        except CP.CoopError as e:
            raise ModeWriteError(str(e)) from None
        result.asset_files.append((file, path))
        return n, os.path.getsize(path)

    if clips:                                                # a character's video, in its card's window
        for k, (i, _clip, src) in enumerate(clips):
            if progress is not None:
                progress(k, len(clips) + 1, "Making the co-op characters' videos...")
            name, file = CP.DRAWN_FILM % (i + 1), CP.FILM_FILE % (i + 1)
            n, size = film(src, file, cfw, cfh, False)
            films.append(CP.film_line(name, box, file))
            extra += "char_clip %d @%s\n" % (i + 1, name)
            result.lines.append("co-op characters: character %d's video plays in its card's window (%.1f s at %dx%d, "
                                "%.1f MB)" % (i + 1, n / float(CP.DRAWN_FILM_FPS), cfw, cfh, size / 1e6))
    made = {i for i, _clip, _src in clips}
    for i, _clip, _pic, vid in bonus:                        # PAD-2142: the bonus card's portrait plays the video
        file = CP.FILM_FILE % (i + 1)
        if vid and i not in made:
            film(vid, file, cfw, cfh, False)
        line = "bonus_card %d %s %s" % (i + 1, CP.DRAWN_BONUS % (i + 1), "@" + CP.DRAWN_BONUS_FILM % (i + 1) if vid else "-")
        if vid:
            films.append(CP.film_line(CP.DRAWN_BONUS_FILM % (i + 1), CP.bonus_film_window(), file))
        extra += line + "\n"
    if bonus:
        result.lines.append("co-op characters: %d character(s) show on their teammate's End of Ball Bonus, in the "
                            "bottom-right corner" % len(bonus))
    if cer_src:                                              # PAD-1219's ceremony video, behind the award cards
        if progress is not None:
            progress(len(clips), len(clips) + 1, "Making the co-op awards ceremony video...")
        fw, fh = CP.DRAWN_CER_FRAME
        n, size = film(cer_src, CP.CER_FILM_FILE, fw, fh, True)
        films.append(CP.film_line(CP.DRAWN_CER_FILM, (0.0, 0.0) + tuple(float(v) for v in CP.GLASS), CP.CER_FILM_FILE))
        extra += "ceremony @%s -\n" % CP.DRAWN_CER_FILM
        result.lines.append("co-op awards: %s plays behind the award cards (%.1f s at %dx%d, %.1f MB)"
                            % (os.path.basename(cer_src), n / float(CP.DRAWN_FILM_FPS), fw, fh, size / 1e6))
    path = os.path.join(scratch, CP.DRAWN_SET)
    try:
        size = gfx_set.write(path, pics, fonts=[font] if font else (), max_side=CP.DRAWN_SHEET_SIDE)
    except (ValueError, OSError) as e:
        raise ModeWriteError("the co-op cards' pictures: %s" % e) from None
    result.asset_files.append((CP.DRAWN_SET, path))
    result.lines.append("co-op characters: their pick and award cards are drawn over the game's display (%d pictures, "
                        "%.1f MB beside mode.so)" % (len(pics), size / 1e6))
    return ("screens @%s\n" % CP.DRAWN_SET + "".join(line + "\n" for line in CP.drawn_lines(screens) + films)
            + "award_cards on\n" + extra)


def coop_into(result, game_elf, scratch, setting=0, only=False, stock_hud=b"", stock_font=b"", stock_bank=b"",
              ffmpeg=None, progress=None, read_card=None, rows=None):
    """``coop.cfg`` for *result*'s card: co-op on, the right flipper button read off *game_elf*, and (round 2) the
    service menu's CO-OP PLAY value *setting* when it switches co-op. PAD-1031: the pick's screens go into the HUD
    scene - with the modes' own when *result* built them (mode_assets.build), else here from *stock_hud* - and
    coop.cfg names the scene. PAD-1079: the characters' videos go into the video bank (:func:`coop_clips_into`, from
    *stock_bank*) and coop.cfg names each character's clip."""
    from . import coop_play as CP
    from . import scene_write as SW
    why = CP.title_refusal(result.profile)
    if why:
        raise ModeWriteError(why)
    project = getattr(result, "project", "")
    # parity: dispatch, Spike 3 cards are drawn by the runtime
    a64 = getattr(result.profile, "arch", "arm") == "a64"     # PAD-1326 / PAD-2015: Spike 3's cards are drawn
    screens = not a64 and CP.wants_screens(project, result.profile)
    if screens and result.build is None:
        if not stock_hud:
            screens = False
        else:
            try:
                hud = SW.add_screens(stock_hud, CP.pick_screens(project, words_for=CP.words_for(project))
                                     + CP.award_screens(project),             # PAD-1028 round 2
                                     font_source=stock_font or None)[0]
            except SW.SceneWriteError as e:
                raise ModeWriteError("the co-op pick's screens: %s" % e) from None
            rel = "%s/scene.radium" % result.profile.lcd("hud")
            src = os.path.join(scratch, "coop_tree", *rel.split("/"))
            os.makedirs(os.path.dirname(src), exist_ok=True)
            with open(src, "wb") as f:
                f.write(hud)
            result.replaced.append(("%s/%s" % (result.profile.game_dir, rel), src))
    try:
        made_of = (CP.load_awards(project), CP.load_characters(project),     # PAD-1028/1031
                   CP.port_sites(result.profile), CP.port_values(result.profile), setting, only,
                   # parity: dispatch, a64 (Spike 3) co-op cfg takes its own port tables
                   CP.port_of(result.profile) if a64 else None)
        text = kept_staging.program_answer("coop.cfg", game_elf, CP, ("cfg_text",),
                                           lambda: CP.cfg_text(game_elf, *made_of), *made_of)
        if CP.load_characters(project).get("pick"):          # PAD-1449 round 2: the start menu's ENHANCED line
            text += "team_words %s\n" % CP.team_words(project).upper()
        text += CP.style_line(project)                       # PAD-1558: the style when none is chosen
        # parity: dispatch, the co-op & teams grid line is Spike 2 only, Spike 3 has its own row
        if not a64:
            text += CP.grid_line(project)                    # Nathan Hestley (2026-12-01): the Co-op & Teams grid
        if setting:
            text += CP.place_line(project, game_elf)         # PR #53 review: the row picks the style
        if rows:                                             # PAD-2141: Spike 3's too
            text += CP.rows_text(rows)                       # Simon (2026-12-02): the three rows, each on its own
            text += CP.extra_lines(rows)                     # Simon (2026-12-03): CO-OP AWARDS, PICK TIME, ON BONUS
        # parity: dispatch, Spike 2 has the three co-op rows, Spike 3 one
        if a64:
            text += coop_drawn_into(result, project, scratch, ffmpeg=ffmpeg, progress=progress)   # PAD-2015
        if screens:
            text += "screens %s\n" % result.profile.hud_scene
            text += "award_cards on\n"            # PAD-1028 round 2: the awards on the winners' cards
            ceremony = coop_ceremony_into(result, stock_bank, scratch, ffmpeg=ffmpeg, progress=progress)
            if ceremony:
                text += "ceremony %s %s\n" % ceremony               # PAD-1219: behind the cards, the HUD off
            clips = coop_clips_into(result, stock_bank, scratch, ffmpeg=ffmpeg, progress=progress)
            for n, name in clips:
                text += "char_clip %d %s\n" % (n, name)             # PAD-1079: its video, behind its card
            if clips:
                text += "clip_crop %s\n" % CLIP_CROP
        intro = coop_intro_into(result, stock_bank, scratch, ffmpeg=ffmpeg, progress=progress)   # PAD-1114
        if intro:
            text += "intro %s %d\n" % intro
        for n, name, ms in coop_picked_into(result, stock_bank, scratch, ffmpeg=ffmpeg,   # PAD-2015: Spike 3 too
                                            progress=progress):
            text += "char_picked %d %s %d\n" % (n, name, ms)           # PAD-1123: full screen once picked
        # parity: dispatch, Spike 2 has the three co-op rows, Spike 3 one
        bonus = None if a64 else coop_bonus_into(result, stock_bank, scratch, read_card=read_card, ffmpeg=ffmpeg,
                                                 progress=progress)
        if bonus:
            text += "bonus_loop %s\n" % bonus[0]                        # PAD-1123: the teammate's on their bonus
            for n, name in bonus[1]:
                text += "char_bonus %d %s\n" % (n, name)
    except CP.CoopError as e:
        raise ModeWriteError(str(e)) from None
    os.makedirs(scratch, exist_ok=True)
    path = os.path.join(scratch, CP.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    result.coop_file = path
    # parity: dispatch, Spike 3 co-op is drawn into its own screens
    if a64:                                           # PAD-1326: a Spike 3 card's co-op
        result.lines.append("co-op play: %s" % CP.HOW_A64)
        if setting:
            result.lines.append("co-op play: switched in the service menu (CO-OP PLAY: 0 Off, 1 On); "
                                "standard games go to Insider Connected either way")
        got = [line.split(" ", 3)[3] for line in text.splitlines() if line.startswith("award ")]
        result.lines.append("co-op awards after each co-op game: %s" % (", ".join(got) if got else "none"))
        got = [line.split(" ", 2)[2].split("|")[0] for line in text.splitlines() if line.startswith("character ")]
        if got:                                       # PAD-2002: picked on the game's own message line
            result.lines.append("co-op characters, each teammate picks one at their first ball: %s" % ", ".join(got))
        result.lines.append("co-op play: %s" % CP.A64_LEFT_OUT)
        return result
    result.lines.append("co-op play: %s" % CP.HOW)
    if CP.load_grid(project) != CP.GRID_STOCK:           # Nathan Hestley (2026-12-01): the Co-op & Teams grid
        result.lines.append("co-op play: the styles each game offers (the Co-op & Teams grid): %s"
                            % CP.grid_words(CP.load_grid(project)))
    # parity: dispatch, Spike 3 co-op is drawn into its own screens
    place = CP.load_place(project) if setting and not a64 else "start"
    if rows:                                             # Simon (2026-12-02, with Nathan Hestley)
        words = {"alt_avail": "MODES AVAILABLE: 0 Standard only, 1 Co-op only, 2 Teams only, 3 All.",
                 "alt_style": "DEFAULT STYLE: 0 Normal, 1 Characters, 2 Enhanced.",
                 "alt_pick": "STYLE SELECTION: 0 Default style only, 1 Player choice."}
        result.lines.append("co-op play: the operator narrows it in the service menu, within the Co-op & Teams grid. %s"
                            % " ".join(words[k] for k in CP.ALT_KEYS if rows.get(k)))
    if place != "start":                                 # PR #53 review: the row picks the style
        result.lines.append("co-op play: the style is picked in the service menu by CO-OP PLAY (Off, Normal, "
                            "Characters or Enhanced; %s by default). %s" % (
                                CP.STYLE_LABELS[CP.load_style(project)],
                                "the start menu has no style step" if place == "service"
                                else "the start menu's style step starts on it"))
    elif setting:
        # Simon (2026-11-27): the row is Off / On (coop.cfg `switch`); On is the card with no row, as HOW says
        result.lines.append("co-op play: switched in the service menu by CO-OP PLAY, On by default. Off: no co-op or "
                            "team games. Standard games go to Insider Connected either way.")
    got = [line.split(" ", 3)[3] for line in text.splitlines() if line.startswith("award ")]
    result.lines.append("co-op awards after each co-op game: %s" % (", ".join(got) if got else "none"))
    got = [line.split(" ", 2)[2].split("|")[0] for line in text.splitlines() if line.startswith("character ")]
    if got:
        result.lines.append("co-op characters, each teammate picks one at their first ball: %s" % ", ".join(got))
    return result


# ---- PAD-782: the owner's attract items -----------------------------------------------------------
def attract_plan(project, game_elf, prof):
    """A plan carrying only the attract items: the runtime, the title's port and ``attract.cfg`` on p2,
    the items' clips in the bank (:func:`attract_into`)."""
    from . import attract_items as AI
    why = AI.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to add to the "
                             "attract mode of" % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


def attract_into(project, result, stock_bank, tree, log=None, progress=None, cancel=None, read_card=None,
                 find_scene=None, game_elf=None):
    """Add the project's attract items to *result*: each a new clip in the bank scene the build has so
    far (the modes' and random clips' own, or the stock one), the bank a rewritten file, ``attract.cfg``
    for p2. PAD-1746: *game_elf* names the flipper and Action buttons for the flipper code's set."""
    from . import attract_items as AI
    from . import cabinet_buttons as CB
    from . import clip_variants as CV
    prof = result.profile
    keys = {}
    if game_elf:
        keys = CB.switch_ids(game_elf)
        if (str(getattr(prof, "game_dir", "") or "").lower() in CB.NO_ACTION or CB.program_lacks_action(game_elf)):
            keys.pop("action", None)
    bank_card = CV.bank_scene(prof)
    bank_src = ""
    for card, src in result.replaced:
        if card == bank_card:
            bank_src = src
    if bank_src:
        with open(bank_src, "rb") as f:
            bank = f.read()
    else:
        bank = stock_bank
    if not bank:
        raise ModeWriteError("the card's video bank (%s) was not read" % bank_card)
    srcs = dict(result.replaced)

    def read_scene(sc):
        """a scene as the build has it so far: rewritten already, or the card's own"""
        if sc in srcs:
            with open(srcs[sc], "rb") as f:
                return f.read()
        return read_card(sc) if read_card is not None else None
    try:
        ab = AI.build(project, prof, bank, os.path.join(tree, "attract"), log=log, progress=progress,
                      cancel=cancel, read_card=read_scene, find_scene=find_scene, keys=keys,
                      only=result.build is None)
    except AI.AttractError as e:
        raise ModeWriteError("attract items: %s" % e) from None
    if ab is None:
        return result
    scene = ab.scene or bank_card
    if scene != bank_card:                       # clip v2: the attract video element's own scene
        bank_src = srcs.get(scene, "")
        bank = None
    if ab.bank != bank:
        if not bank_src:
            bank_src = os.path.join(tree, "attract", *scene.split("/"))
            os.makedirs(os.path.dirname(bank_src), exist_ok=True)
            result.replaced.append((scene, bank_src))
        with open(bank_src, "wb") as f:
            f.write(ab.bank)
    result.new.extend(ab.new)
    result.replaced.extend(getattr(ab, "reused", ()))     # a card an earlier build gave them
    result.attract_file = ab.cfg
    result.lines += ["attract items: %s" % line for line in ab.lines]
    if ab.items or not AI.load(project).round_empty():     # PAD-1746: a flipper code's set says so itself
        result.lines.append("attract items: %s" % AI.INSIDER_WORDS.rstrip("."))
    return result


# ---- PAD-494: music modes ---------------------------------------------------------------------
def sound_modes_plan(project, game_elf, prof, cfg):
    """A plan carrying only the project's music modes (:mod:`.sound_modes`): no mode, no scene;
    the runtime and the title's port on p2 with the engine's ``sounds.cfg`` (which says
    ``only``)."""
    from . import sound_modes as SMo
    if prof is None:
        raise ModeWriteError(SMo.NO_TITLE)
    # PAD-565: a card of sounds in turn only has no MUSIC MODE setting line; PAD-645: one of the
    # flipper buttons' sounds in attract alone has neither, and its own gate (the engine left out
    # whatever else the title cannot play)
    try:
        with open(cfg, encoding="utf-8") as f:
            kinds = {line.split("\t", 1)[0] for line in f}
    except OSError:
        kinds = {"setting"}
    turns = "setting" not in kinds
    if turns and not kinds & {"turn", "tsid"} and "attract" in kinds:
        why = SMo.attract_refusal(prof)
    else:
        why = SMo.title_refusal(prof, turns=turns)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to play "
                             "%s on" % (prof.label, "sounds in turn" if turns else "music modes")
                             ) from None
    result = ModePlan(project=project, profile=prof, port=port, build=None)
    result.sounds_file = cfg
    return result


# ---- PAD-537: the picture settings ---------------------------------------------------------------
def picture_plan(project, game_elf, prof, cfg):
    """A plan carrying only the picture settings (:mod:`.picture_settings`): no mode, no scene;
    the runtime and the title's port on p2 with the engine's ``picture.cfg`` (which says
    ``only``)."""
    from . import picture_settings as PS
    why = PS.title_refusal(prof)
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to change "
                             "the picture on" % prof.label) from None
    result = ModePlan(project=project, profile=prof, port=port, build=None)
    result.picture_file = cfg
    return result


# ---- image sets: a scene's variants by IMAGE SET ---------------------------------------------------
def scenes_plan(project, game_elf, prof):
    """A plan carrying only the image sets (:mod:`.scene_variants`): the runtime and the title's port on p2 with
    the engine's ``scenes.cfg`` (which says ``only``) and the variants' files."""
    if prof is None:
        raise ModeWriteError("The app cannot tell which game this project is for, so it cannot give it image sets.")
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        raise ModeWriteError("this card's game program is not the %s the app knows how to swap screens on"
                             % prof.label) from None
    return ModePlan(project=project, profile=prof, port=port, build=None)


# ---- PAD-446: clips that play one of several at random -----------------------------------------
def CV_scene_counts(reader, game_dir, names):
    """PAD-723: :func:`.clip_variants.scene_counts`, for the engine."""
    from . import clip_variants as CV
    return CV.scene_counts(reader, game_dir, names)


def variants_plan(project, stock_bank, game_elf, scratch, prof, log=None, progress=None, cancel=None,
                  read_card=None, scan_card=None):
    """A plan carrying only the project's random clips (:mod:`.clip_variants`): no mode; the
    runtime and the title's port on p2 with a ``clips.cfg`` that says ``only``. ``None`` when
    the project has none that can go on *prof*'s card."""
    from . import clip_variants as CV
    from . import jukebox as JB
    if prof is None:
        raise ModeWriteError(CV.NO_TITLE)
    # PAD-685: a project whose only clips are its jukebox's intro videos needs a jukebox title
    why = (CV.title_refusal(prof) if CV.load(project) or CV.theme_clips(project)   # Simon (2026-12-16): themes' clips
           else JB.title_refusal(prof))
    if why:
        raise ModeWriteError(why)
    try:
        port = find_port(prof, game_elf)
    except ModeWriteError:
        # neutral words: a copy with the mode maker switched off says this too
        raise ModeWriteError("this card's game program is not the %s the app knows how to swap "
                             "clips on" % prof.label) from None
    result = ModePlan(project=project, profile=prof, port=port, build=None)
    tree = os.path.join(scratch, "tree")
    os.makedirs(tree, exist_ok=True)
    variants_into(project, result, stock_bank, tree, only=True, log=log, progress=progress,
                  cancel=cancel, read_card=read_card, scan_card=scan_card)
    return result if result.variants is not None else None


def variants_into(project, result, stock_bank, tree, only, log=None, progress=None, cancel=None,
                  read_card=None, scan_card=None):
    """Add the project's random clips to *result*: onto the bank scene the modes were built
    into (or the stock one), each added clip a new file, the bank a rewritten one, ``clips.cfg``
    for p2. *only*: the card carries no mode. PAD-723: a clip in another of the title's bank
    scenes goes into that one, read with *read_card*, and it is rewritten too."""
    from . import clip_variants as CV
    prof = result.profile
    bank_card = CV.bank_scene(prof)
    bank_src = ""
    for card, src in result.replaced:
        if card == bank_card:
            bank_src = src
    if bank_src:
        with open(bank_src, "rb") as f:
            bank = f.read()
    else:
        bank = stock_bank
    if not bank:
        raise ModeWriteError("the card's video bank (%s) was not read" % bank_card)
    try:
        vb = CV.build(project, prof, bank, os.path.join(tree, "variants"), only, log=log,
                      progress=progress, cancel=cancel, read_card=read_card, scan_card=scan_card)
    except CV.VariantError as e:
        raise ModeWriteError("random clips: %s" % e) from None
    if vb is None:
        return result
    if vb.bank != bank:
        if not bank_src:
            bank_src = os.path.join(tree, "variants", *bank_card.split("/"))
            os.makedirs(os.path.dirname(bank_src), exist_ok=True)
            result.replaced.append((bank_card, bank_src))
        with open(bank_src, "wb") as f:
            f.write(vb.bank)
    for card, data in sorted(vb.others.items()):     # PAD-723: the title's other bank scenes
        src = os.path.join(tree, "variants", *card.split("/"))
        os.makedirs(os.path.dirname(src), exist_ok=True)
        with open(src, "wb") as f:
            f.write(data)
        result.replaced.append((card, src))
    result.new.extend(vb.new)
    result.replaced.extend(vb.reused)            # PAD-862: files the card has, rewritten
    result.variants = vb
    result.clips_file = vb.cfg
    result.lines += ["random clips: %s" % line for line in vb.lines]
    return result


def describe(modes, result=None, prof=None):
    """One sentence per mode saying what it adds to the card - the log's and the change
    scan's wording. Without a *result* it is what the project would add. *prof* is the
    CARD'S title profile when the caller knows it; without one each mode is read against
    the title its own file names. A part the title cannot do is never promised: TMNT,
    Deadpool and Jaws build no screen and TMNT and Deadpool no clip, whatever the mode
    asks for (item 148, and :func:`.mode_assets.build` does the same)."""
    lines = []
    chosen_sound = None if result is None else (result.end_sound or None)
    for slot, (slug, spec) in enumerate(modes):
        p = prof or _title_profile(spec)
        can_screen = p is None or p.can("screen")
        can_clip = p is None or p.can("clip")
        parts = []
        if spec.screen and can_screen:
            parts.append("its own screen in the game's HUD scene")
        elif spec.screen:
            parts.append("not its own screen (%s cannot add one)" % p.label)
        if spec.clip != "none" and not can_clip:
            parts.append("not its own clip (%s cannot add one)" % p.label)
        elif spec.clip == "title":
            parts.append("a %.0f s title-card clip (a new file)" % float(spec.clip_seconds))
        elif spec.clip == "file":
            parts.append("its own clip %s (a new file)" % spec.clip_file)
        if spec.end_sound and p is not None and end_on_carrier(p):
            # item 164: no time-up callout known - the end sound rides a carrier of its own
            mine = [u for u in (getattr(result, "own_sounds", None) or ())
                    if u.get("slug") == slug and u.get("key") == "sound_end"]
            if result is None:
                parts.append("its own end sound %s" % spec.end_sound)
            elif mine:
                parts.append("its own end sound %s (request %d)" % (spec.end_sound, mine[0]["request"]))
            else:
                parts.append("not its own end sound (this card cannot carry it; the log says why)")
        elif spec.end_sound:
            chosen = None if result is None else (result.end_sound or {}).get("slug")
            if result is None or chosen == slug:
                parts.append("its own end sound %s" % spec.end_sound)
                if chosen == slug:
                    parts.append("which the game's own time-up call now plays too")
            elif chosen is None:
                parts.append("the game's own time-up call (its own end sound is not on "
                             "this card)")
            else:
                parts.append("another mode's end sound (a card carries one): %s's"
                             % chosen_sound.get("name", "?"))
        elif chosen_sound:
            # every mode ends on the time-up request, which is re-pointed for the whole game
            parts.append("%s's end sound when it ends (the time-up call is re-pointed for "
                         "the whole game)" % chosen_sound.get("name", "?"))
        parts += _own_sound_parts(slug, spec, result)
        from .mode_assets import mode_file_name
        parts.append("mode file %s on the system partition" % mode_file_name(slot))
        lines.append("%s: %s" % (spec.name, ", ".join(parts)))
    return lines


def _title_profile(spec):
    """The profile :func:`describe` writes a mode's line against: the title the mode is on
    NOW, which for a build is the CARD'S (:func:`card_modes` retargets each mode to it,
    item 148), so a line never promises a part that title cannot add. ``None`` when the
    title has no port, and then nothing is left out."""
    try:
        return MP.profile(spec.title)
    except MP.ModeProjectError:
        return None


def _own_sound_parts(slug, spec, result):
    """:func:`describe`'s words for a mode's start sound, shot sound and music: on which
    carrier each goes, or that the card will not carry it."""
    parts = []
    carried = {u["key"]: u for u in (getattr(result, "own_sounds", None) or ())
               if u.get("slug") == slug}
    for key in CARRIED_SOUNDS:
        name = getattr(spec, key, "")
        if not name:
            continue
        if result is None:
            parts.append("its own %s %s" % (SOUND_WORDS[key], name))
        elif key in carried and carried[key].get("sid"):
            # item 150 follow-up: the music carrier plays this mode's own bed while it runs
            parts.append("its own %s %s (request %d, its own bed: sound id %d)"
                         % (SOUND_WORDS[key], name, carried[key]["request"], carried[key]["sid"]))
        elif key in carried:
            parts.append("its own %s %s (request %d)"
                         % (SOUND_WORDS[key], name, carried[key]["request"]))
        else:
            parts.append("not its own %s (this card cannot carry it; the log says why)"
                         % SOUND_WORDS[key])
    for key, m, name in MP.own_mode_files(spec):         # PAD-1637: its files for the other music modes
        alt = carried.get(MP.alt_key(key, m))
        if result is not None and key in CARRIED_SOUNDS:
            parts.append("its own %s %s (request %d)" % (sound_words(MP.alt_key(key, m)), name, alt["request"])
                         if alt else "not its own %s (the log says why)" % sound_words(MP.alt_key(key, m)))
    return parts


@dataclass
class _EndSoundOnly:
    """What :func:`describe` reads of a plan: the build's end-sound decision."""
    end_sound: dict = None
    own_sounds: list = field(default_factory=list)


def _has_code_modes(project):
    from . import code_modes as CM
    return bool(CM.code_slugs(project)) or bool(code_modes(project))   # PAD-1660: a video mode not built yet


def describe_code(code, result=None, prof=None, project=None):
    """The log's and change scan's line for each CODE mode (:func:`.code_modes.describe`); with
    *project*, a code mode that rewrites one of the game's own rules (item 161,
    :mod:`.stock_rewrite`) says which."""
    from . import code_modes as CM
    from . import stock_rewrite as SW
    carried = None if result is None else list(getattr(result, "own_sounds", None) or ())
    port = MP.port_path(prof) if project and prof is not None and getattr(prof, "port", None) else None
    return [CM.describe(slug, spec, carried, prof) + (SW.describe_suffix(project, slug, port) if project else "")
            for slug, spec in code or ()]


def pending_lines(project, modes=None):
    """The Write change scan's wording for a project's modes: :func:`describe` with the
    decision a build would make about end sounds (ONE per card, none with
    ``PAD_STERN_MODE_SOUND=0``) and about the start sounds, shot sounds and music (a carrier
    each, while the title's carriers last), so a scan never promises a sound the card will
    not carry. The screen and the clip follow the PROJECT'S CARD where its title is
    recorded, so the scan does not promise a screen or a clip to a card whose game cannot
    take one either. Nothing is built and nothing is logged, and the card image is never
    opened: this runs on the UI thread."""
    if modes is None:
        modes = project_modes(project)
    if not modes and not _has_code_modes(project):
        return stock_lines(project, carried=False)
    try:
        _card, prof = MP.project_profile(project)          # probe=False: no image is opened
    except Exception:
        prof = None
    refused = card_refusal(project, probe=False, real_card=True)
    if refused:
        # the project's card has no port (or one no Try it has run yet): a Write leaves every
        # mode out and writes the rest (the engine's own decision), so the scan promises none
        refused = refused[:1].upper() + refused[1:]
        try:
            code = code_mode_list(project)
        except ModeWriteError:
            code = []
        return (["%s: not put on the card. %s" % (spec.name, refused) for _s, spec in modes]
                + ["%s (%s): not put on the card. %s" % (c.name, _code_kind(c), refused)
                   for _s, c in code])
    chosen = choose_end_sound(project, modes, sound_gate())
    own = choose_own_sounds(project, modes, sound_gate(), end_sound=chosen)
    lines = describe(modes, _EndSoundOnly(chosen, own), prof=prof)
    try:
        code = code_mode_list(project)
    except ModeWriteError:
        code = []
    if code:
        # the code modes' own sounds as the build would carry them (no image opened: the title
        # is the project card's, else the one the code names)
        cprof = prof or (_title_profile(modes[0][1]) if modes else None) or _code_title(code)
        if cprof is None:
            from . import code_modes as CM
            return lines + ["%s (%s): not put on the card. %s" % (c.name, CM.kind_word(c), CM.NO_TITLE)
                            for _s, c in code]
        req, beds = own_sounds_taken(own)
        if chosen and chosen.get("request"):
            req.append(int(chosen["request"]))
        carried = choose_code_sounds(project, code, sound_gate(), cprof, taken=req, taken_beds=beds)
        lines += describe_code(code, _EndSoundOnly(chosen, list(own) + carried), prof=cprof, project=project)
    lines += stock_lines(project, carried=True, prof=prof)
    return lines


def _code_kind(spec):
    from . import code_modes as CM
    return CM.kind_word(spec)


def _code_title(code):
    """The title the first code mode names (its assets' ``title``), or None: what
    :func:`.code_modes.profile_for` falls back to, without opening a card image."""
    for _slug, spec in code or ():
        key = (getattr(spec, "extra", None) or {}).get("title")
        if key:
            try:
                return MP.profile(key)
            except MP.ModeProjectError:
                return None
    return None


#: The change scan's and the Write log's words for a counts-as table with no mode to ride with.
COUNTS_AS_NEEDS_A_MODE = ("Counts as: the %d row(s) in modes/stock.json are NOT written: the table rides "
                          "with the modes' runtime, which a build puts on the card only with at least one "
                          "mode (add a mode, or a rewrite in C, and Write again)")


def stock_lines(project, carried, prof=None):
    """Item 160: the change scan's line for the project's counts-as rows (``modes/stock.json``):
    what the table adds when a mode carries it (:func:`.stock_remap.describe`), or that it is NOT
    written when nothing carries it (``carried=False``: the project has no mode and no code mode,
    so no runtime goes on the card and :func:`stock_plan` is never reached). Nothing is opened but
    the project's files and the port; never raises."""
    try:
        from . import stock_remap as SR
        rows = SR.load(project)
    except Exception:                                    # noqa: BLE001
        rows = []
    if not rows:
        return []
    if not carried:
        return [COUNTS_AS_NEEDS_A_MODE % len(rows)]
    if prof is None:
        try:
            _card, prof = MP.project_profile(project)    # probe=False: no image is opened
        except Exception:                                # noqa: BLE001
            prof = None
    port = MP.port_path(prof) if prof is not None and getattr(prof, "port", "") else ""
    if not port or not os.path.isfile(port):
        return ["Counts as: %d row(s) (stock.cfg) for the card's port" % len(rows)]
    try:
        return [SR.describe(rows, SR.port_rules(port), SR.port_shots(port))]
    except Exception:                                    # noqa: BLE001
        return ["Counts as: %d row(s) (stock.cfg) for the card's port" % len(rows)]


def conflicts(result, touched_rels=(), audio_idx=(), sound_idx=None):
    """Why this build cannot carry the modes alongside the project's other edits: another
    edit rewrites the HUD or bank scene the modes are built into, or replaces the sound the
    end sound goes in place of. Empty = none.

    PAD-469: only a scene this build copies whole (``result.replaced``) counts. Random clips
    alone, or modes with no screen, leave the HUD as the card has it, so the project's own
    HUD edits go on beside them. PAD-1035: a scene the build DOES rewrite is built from the
    card's bytes with the project's in-place edits on, and its growing edits are applied over
    it (engine), so *touched_rels* only names what could not be carried."""
    out = []
    hud, bank = scene_rels(result.profile)
    touched = {r.lstrip("/") for r in touched_rels}
    rewritten = {r.lstrip("/") for r, _s in result.replaced}
    for rel, what in ((hud, "HUD scene"), (bank, "video bank scene")):
        if rel and rel in touched and rel in rewritten:
            out.append("another edit in this project changes the %s (%s) the modes' screens "
                       "and clips are built into" % (what, rel))
    if sound_idx is not None and sound_idx in set(audio_idx):
        out.append("sound idx %d is replaced in this project and is also the time-up call a "
                   "mode's own end sound goes in place of" % sound_idx)
    return out


# ---- the manifest ---------------------------------------------------------------------------
def _set_size_total(man, fmt):
    """Store the sum of every record's size where the format keeps it (FI64 ``SZ64``, FINF
    header 0x34), recomputed rather than adjusted, so every refresh before it counts."""
    si = man.find(b"STRS")
    strs_len = struct.unpack_from("<I", man, si + 4)[0]
    pos, tag, total = si + 8 + strs_len, fmt.encode("latin1"), 0
    while pos + 8 <= len(man) and man[pos:pos + 4] == tag:
        rl = struct.unpack_from("<I", man, pos + 4)[0]
        total += sidx_append._record_size(bytes(man[pos + 8:pos + 8 + rl]), fmt)
        pos += 8 + rl
    sz = man.find(b"SZ64")
    if sz >= 0:
        struct.pack_into("<Q", man, sz + 8, total)
    else:
        if total > 0xFFFFFFFF:
            raise ModeWriteError("the manifest's 32-bit size total cannot hold %d" % total)
        struct.pack_into("<I", man, 0x34, total)


def compose_manifest(stock, inplace=(), refreshed=(), new=(), expect_paths=()):
    """The card's manifest with the modes in it, as bytes.

    *inplace* ``[(file_off, bytes)]`` are the other edits' record refreshes, at stock
    offsets (the build folds them in and drops them from its in-place writes, since the
    manifest is now copied whole); *refreshed* ``[(card_rel, source)]`` get their size,
    HMAC and MD5 from the source; the size total is recomputed; *new* ``[(card_rel,
    source)]`` are appended in order. Refuses - nothing is written - unless
    :func:`.sidx_append.verify` passes with every path in *expect_paths* and *new*."""
    man = bytearray(stock)
    for off, b in inplace:
        if off < 0 or off + len(b) > len(man):
            raise ModeWriteError("an edit writes past the end of the manifest (0x%x)" % off)
        man[off:off + len(b)] = b
    recs, _crc, fmt = sidx.parse_records(bytes(man))
    if not recs:
        raise ModeWriteError("the card's .sidx manifest is not one this app can read")
    refreshed, new = list(refreshed), list(new)
    sidx.digests_ahead([src for _rel, src in refreshed + new])
    for rel, src in refreshed:
        if rel not in recs:
            raise ModeWriteError("the manifest has no record for %s" % rel)
        hm, md = sidx.digests_file(src)
        for off, b in sidx.record_field_writes(recs[rel], hm, md, fmt, size=os.path.getsize(src)):
            man[off:off + len(b)] = b
    _set_size_total(man, fmt)
    out = bytes(man)
    for rel, src in new:
        try:
            out = sidx_append.append_file_record(out, rel, src)
        except sidx_append.SidxAppendError as e:
            raise ModeWriteError(str(e)) from None
    want = list(expect_paths) + [r for r, _s in refreshed] + [r for r, _s in new]
    bad = sidx_append.verify(out, expect_paths=want)
    if bad:
        raise ModeWriteError("the rebuilt manifest would not be valid (%s); nothing was written"
                             % "; ".join(bad))
    return out


def fold_writes(writes, extents):
    """Split a build's in-place ``[(disk_offset, bytes)]`` into the ones that land in a
    file whose ``extents`` (``[(disk_offset, length)]`` in file order) are given - returned
    as ``[(file_offset, bytes)]`` - and the rest, untouched. A write that straddles the
    file's edge is refused: it would half-land either way."""
    runs, f_off = [], 0
    for disk, n in extents:
        runs.append((int(disk), int(disk) + int(n), f_off))
        f_off += int(n)
    folded, rest = [], []
    for disk, buf in writes:
        end = disk + len(buf)
        hit = None
        for lo, hi, base in runs:
            if disk < hi and end > lo:
                if disk < lo or end > hi:
                    raise ModeWriteError("an edit at disk offset 0x%x straddles the edge of "
                                         "the manifest's blocks" % disk)
                hit = base + disk - lo
                break
        if hit is None:
            rest.append((disk, buf))
        else:
            folded.append((hit, bytes(buf)))
    return folded, rest


def epoch_at(disk_f, part_offset):
    """:func:`.ext4_grow.partition_epoch` from an open card stream."""
    disk_f.seek(int(part_offset) + 1024)
    sb = disk_f.read(1024)
    if len(sb) < 1024 or sb[0x38:0x3A] != b"\x53\xef":
        raise ModeWriteError("no ext4 superblock at offset %d" % part_offset)
    mtime, wtime = struct.unpack_from("<II", sb, 0x2C)
    return max(mtime, wtime, struct.unpack_from("<I", sb, 0x40)[0])


def p2_offset(disk_f):
    """The system partition's offset: the MBR's second entry, as mode_install finds it."""
    disk_f.seek(0)
    mbr = disk_f.read(512)
    if len(mbr) < 512 or mbr[510:512] != b"\x55\xaa":
        raise ModeWriteError("the card image has no MBR")
    start, _count = struct.unpack_from("<II", mbr, 0x1BE + 16 + 8)
    return start * 512


#: Simon (2026-12-22): room on the system partition kept back from the themes' scene files for the rest of what goes
#: there (the runtime, the modes' pictures and sounds)
P2_REST = 32 << 20
#: what the installer leaves free (tools/spike2_emu/mkmulticard.P2_FREE_MARGIN)
P2_FREE_MARGIN = 8 << 20


def p2_free(disk_f):
    """Bytes free on the system partition of an open card stream (its superblock's count, as mode_install's)."""
    off = p2_offset(disk_f)
    disk_f.seek(off + 1024)
    sb = disk_f.read(1024)
    if len(sb) < 1024 or sb[0x38:0x3A] != b"\x53\xef":
        raise ModeWriteError("the card's system partition could not be read")
    free = struct.unpack_from("<I", sb, 0x0C)[0]
    if struct.unpack_from("<I", sb, 0x60)[0] & 0x80:            # INCOMPAT_64BIT
        free |= struct.unpack_from("<I", sb, 0x158)[0] << 32
    return free * (1024 << struct.unpack_from("<I", sb, 0x18)[0])


def scenes_p2_room(disk_f):
    """The bytes the themes' scene files may take on the system partition; past it they go on the games partition."""
    return max(0, p2_free(disk_f) - P2_FREE_MARGIN - P2_REST)


def check_p2_room(disk_f, payload):
    """Simon (2026-12-22): a payload the system partition cannot hold is refused before the card is written (it was
    found by the installer, with everything else already on the card). What an earlier build of the card holds there
    is replaced, so it counts as free; the project's copy (``bundle``) is left off when it does not fit."""
    from .ext4 import Ext4Reader
    need = sum(os.path.getsize(p) for p in [payload["so"], payload["port"]] + list(payload.get("cfgs") or ())
               + list(payload.get("assets") or ()) + list(payload.get("extras") or ()) if p)
    try:
        free = p2_free(disk_f)
    except ModeWriteError:
        return                      # nothing to judge by here: the installer checks the room again
    reader = Ext4Reader(disk_f, p2_offset(disk_f), 0)
    folder = lookup(reader, "usr/local/padmode")
    if folder is not None:
        for name, ino, _t in reader._iter_dir(folder):
            node = reader.read_inode(ino) if name not in (".", "..") else None
            if node is not None and (node["mode"] & 0xF000) == 0x8000:
                free += node["size"]
    if need > free - P2_FREE_MARGIN:
        raise ModeWriteError("the card's system partition has room for %d MB and this project puts %d MB there"
                             % (max(0, free - P2_FREE_MARGIN) >> 20, -(-need >> 20)))


# ---- the system partition ---------------------------------------------------------------------
def _mode_slugs(project):
    """PAD-1794: the folder names of the project's form and code modes."""
    from . import code_modes as CM
    try:
        slugs = [s for s, _ in MP.list_modes(project)[0]]
    except (MP.ModeProjectError, OSError):
        slugs = []
    return slugs + [s for s in CM.code_slugs(project) if s not in slugs]


def p2_payload(result, out_dir, project=None, arch="arm"):
    """Stage what goes in ``/usr/local/padmode``: the pinned object as ``mode.so``, the mode
    files in slot order, the port as ``game.port``. Returns ``{"so", "cfgs", "port"}``.
    PAD-432: with ``project``, its modes as Save to a file saves them too (``"bundle"``,
    :func:`card_bundle`), for another project to load them from the card.
    PAD-1272: ``arch="a64"`` stages the Spike 3 runtime (``mode64.so``) as ``mode.so``, for the
    games partition's ``pad/padmode`` (:mod:`.spike3_modes`)."""
    os.makedirs(out_dir, exist_ok=True)
    so = os.path.join(out_dir, "mode.so")
    # A missing file here is a broken install or staging, never "nothing to write":
    # say so as this module's error, so the build stops with the reason.
    try:
        # a project with code modes carries the object compiled from them (code_plan, for
        # the card's machine: PAD-1295 compiles a Spike 3 card's for 64-bit ARM); else the pinned one
        obj = getattr(result, "object", "")
        shutil.copyfile(obj or (MR.prebuilt_object(arch) if arch != "arm" else MR.prebuilt_object()), so)
        cfgs = []
        for name, src in result.mode_files:
            dst = os.path.join(out_dir, name)
            shutil.copyfile(src, dst)
            cfgs.append(dst)
        port = os.path.join(out_dir, "game.port")
        shutil.copyfile(result.port, port)
        assets = []
        for name, src in getattr(result, "asset_files", None) or ():
            dst = os.path.join(out_dir, name)
            shutil.copyfile(src, dst)
            assets.append(dst)
        extras = []                                  # item 160: stock.cfg, the counts-as table
        if getattr(result, "stock_file", ""):
            from . import stock_remap as SR
            dst = os.path.join(out_dir, SR.FILE_NAME)
            shutil.copyfile(result.stock_file, dst)
            extras.append(dst)
        if getattr(result, "clips_file", ""):          # PAD-446: clips.cfg, the random clips
            from . import clip_variants as CV
            dst = os.path.join(out_dir, CV.CFG_NAME)
            shutil.copyfile(result.clips_file, dst)
            extras.append(dst)
        if getattr(result, "sounds_file", ""):         # PAD-494: sounds.cfg, the music modes
            from . import sound_modes as SMo
            dst = os.path.join(out_dir, SMo.CFG_NAME)
            shutil.copyfile(result.sounds_file, dst)
            extras.append(dst)
        if getattr(result, "picture_file", ""):        # PAD-537: picture.cfg, the picture settings
            from . import picture_settings as PS
            dst = os.path.join(out_dir, PS.CFG_NAME)
            shutil.copyfile(result.picture_file, dst)
            extras.append(dst)
        if getattr(result, "settings_file", ""):       # PAD-1382: settings.cfg, the shared MORE SETTINGS rows
            from . import menu_settings as MSet
            dst = os.path.join(out_dir, MSet.SHARED_CFG)
            shutil.copyfile(result.settings_file, dst)
            extras.append(dst)
        if getattr(result, "flip_file", ""):           # BOOT MENU FLIPPER: padmenu.cfg, for padmenu.so
            from . import boot_flip as BF
            dst = os.path.join(out_dir, BF.CFG_NAME)
            shutil.copyfile(result.flip_file, dst)
            extras.append(dst)
        if getattr(result, "history_file", ""):        # PAD-1790: history.cfg, GAME HISTORY for the runtime
            from . import game_history as GH
            dst = os.path.join(out_dir, GH.CFG_NAME)
            shutil.copyfile(result.history_file, dst)
            extras.append(dst)
        if getattr(result, "quiet_file", ""):          # PAD-2339: quiet.cfg, the quiet hours for the runtime
            from . import quiet_hours as QH
            dst = os.path.join(out_dir, QH.CFG_NAME)
            shutil.copyfile(result.quiet_file, dst)
            extras.append(dst)
        if getattr(result, "race_file", ""):           # PAD-2461: race.cfg and its letters, the race for the runtime
            from . import race_best as RB
            for name in (RB.CFG_NAME, RB.FONT_NAME):
                dst = os.path.join(out_dir, name)
                shutil.copyfile(os.path.join(os.path.dirname(result.race_file), name), dst)
                extras.append(dst)
        if getattr(result, "duel_file", ""):           # PAD-2600: duel.cfg and its letters, the duel for the runtime
            from . import duel as DU
            for name in (DU.CFG_NAME, DU.FONT_NAME):
                dst = os.path.join(out_dir, name)
                shutil.copyfile(os.path.join(os.path.dirname(result.duel_file), name), dst)
                extras.append(dst)
        if getattr(result, "timed_file", ""):          # PAD-2778: timedgame.cfg, the timed game for the runtime
            from . import timed_game as TG
            dst = os.path.join(out_dir, TG.CFG_NAME)
            shutil.copyfile(result.timed_file, dst)
            extras.append(dst)
        if getattr(result, "startmenu_file", ""):      # Simon (2026-12-14): startmenu.cfg, the start menu's timing
            from . import start_menu as SMn
            dst = os.path.join(out_dir, SMn.CFG_NAME)
            shutil.copyfile(result.startmenu_file, dst)
            extras.append(dst)
        if getattr(result, "modeselect_file", ""):     # PAD-2004: modeselect.cfg, MODE SELECT for the runtime
            from . import mode_select as MSel
            dst = os.path.join(out_dir, MSel.CFG_NAME)
            shutil.copyfile(result.modeselect_file, dst)
            extras.append(dst)
            gfx = os.path.join(os.path.dirname(result.modeselect_file), MSel.GFX_NAME)
            if os.path.isfile(gfx):                    # round 6: the practice menu's font set
                dst = os.path.join(out_dir, MSel.GFX_NAME)
                shutil.copyfile(gfx, dst)
                extras.append(dst)
            from . import flipper_techniques as FT
            ftq = os.path.join(os.path.dirname(result.modeselect_file), FT.GFX_NAME)
            if os.path.isfile(ftq) and "ftq_gfx" in open(result.modeselect_file, encoding="utf-8").read():
                dst = os.path.join(out_dir, FT.GFX_NAME)     # Simon (2026-12-12): Flipper Techniques' clip and font
                shutil.copyfile(ftq, dst)
                extras.append(dst)
        if getattr(result, "scenes_file", ""):         # image sets: scenes.cfg and the variants' scene files
            from . import scene_variants as SV
            dst = os.path.join(out_dir, SV.CFG_NAME)
            shutil.copyfile(result.scenes_file, dst)
            extras.append(dst)
            for src in getattr(result, "scene_files", None) or ():
                dst = os.path.join(out_dir, os.path.basename(src))
                shutil.copyfile(src, dst)
                extras.append(dst)
        if getattr(result, "attract_file", ""):        # PAD-782: attract.cfg, the attract items
            from . import attract_items as AI
            dst = os.path.join(out_dir, AI.CFG_NAME)
            shutil.copyfile(result.attract_file, dst)
            extras.append(dst)
        if getattr(result, "coop_file", ""):           # PAD-1017: coop.cfg, co-op play
            from . import coop_play as CP
            dst = os.path.join(out_dir, CP.CFG_NAME)
            shutil.copyfile(result.coop_file, dst)
            extras.append(dst)
        if getattr(result, "idle_file", ""):           # PAD-1022: idle.cfg, inactivity pausing the timers
            from . import idle_pause as IP
            dst = os.path.join(out_dir, IP.CFG_NAME)
            shutil.copyfile(result.idle_file, dst)
            extras.append(dst)
        if getattr(result, "dex_file", ""):            # PAD-2177: dex.cfg, Pokemon's added species
            dst = os.path.join(out_dir, "dex.cfg")
            shutil.copyfile(result.dex_file, dst)
            extras.append(dst)
        for src in (getattr(result, "icnotice_file", ""), getattr(result, "icnotice_gfx", ""),
                    getattr(result, "playtimes_file", ""), getattr(result, "playtimes_gfx", "")):
            if src:                                    # PAD-2389: icnotice.cfg and its font set; PAD-2470: playtimes.cfg
                dst = os.path.join(out_dir, os.path.basename(src))
                shutil.copyfile(src, dst)
                extras.append(dst)
        if getattr(result, "wifiqr_file", ""):         # PAD-1894: wifiqr.cfg, phone Wi-Fi QR codes
            from . import wifi_qr as WQ
            dst = os.path.join(out_dir, WQ.CFG_NAME)
            shutil.copyfile(result.wifiqr_file, dst)
            extras.append(dst)
        if getattr(result, "handicap_file", ""):       # PAD-1033: handicap.cfg, a handicap for each player
            from . import handicap as HC
            dst = os.path.join(out_dir, HC.CFG_NAME)
            shutil.copyfile(result.handicap_file, dst)
            extras.append(dst)
        if getattr(result, "access_file", ""):         # PAD-1589: access.cfg, colour-blind inserts, spoken scores
            from . import accessibility as AC
            dst = os.path.join(out_dir, AC.CFG_NAME)
            shutil.copyfile(result.access_file, dst)
            extras.append(dst)
        if getattr(result, "cabshow_file", ""):        # PAD-1040: cabshow.cfg, the card's expression light shows
            from . import cab_shows as CS
            dst = os.path.join(out_dir, CS.CFG_NAME)
            shutil.copyfile(result.cabshow_file, dst)
            extras.append(dst)
        if getattr(result, "addcab_file", ""):         # PAD-1448: addcab.cfg, the cabinet lights the owner adds
            from . import cab_shows as CS
            dst = os.path.join(out_dir, CS.ADD_CFG)
            shutil.copyfile(result.addcab_file, dst)
            extras.append(dst)
        for src in getattr(result, "cabrec_files", None) or ():   # PAD-1516: the recordings the shows play
            dst = os.path.join(out_dir, os.path.basename(src))
            shutil.copyfile(src, dst)
            extras.append(dst)
        if getattr(result, "comp_file", ""):           # PAD-1041: comp.cfg, Prolonged Competition
            from . import prolonged_comp as PCo
            dst = os.path.join(out_dir, PCo.CFG_NAME)
            shutil.copyfile(result.comp_file, dst)
            extras.append(dst)
        if getattr(result, "scorefeed_file", ""):      # PAD-1204: scorefeed.cfg, the score feed
            from . import score_feed as SF
            dst = os.path.join(out_dir, SF.CFG_NAME)
            shutil.copyfile(result.scorefeed_file, dst)
            extras.append(dst)
        if getattr(result, "speaker_files", None):     # PAD-2714: speaker.cfg, speaker.sh and the receivers
            for src in result.speaker_files:
                dst = os.path.join(out_dir, os.path.basename(src))
                shutil.copyfile(src, dst)
                extras.append(dst)
        if getattr(result, "records_file", ""):        # PAD-1280: records.cfg, the owner's records
            from . import mode_records as MRec
            dst = os.path.join(out_dir, MRec.CFG_NAME)
            shutil.copyfile(result.records_file, dst)
            extras.append(dst)
        if getattr(result, "saved_file", ""):          # PAD-1402: saved.cfg, the modes' saved progress
            from . import saved_progress as SP
            dst = os.path.join(out_dir, SP.CFG_NAME)
            shutil.copyfile(result.saved_file, dst)
            extras.append(dst)
        if getattr(result, "videomodes_file", ""):     # PAD-1668: videomodes.cfg, the VIDEO MODES row
            from . import video_modes_setting as VMS
            dst = os.path.join(out_dir, VMS.CFG_NAME)
            shutil.copyfile(result.videomodes_file, dst)
            extras.append(dst)
        if getattr(result, "battleidle_file", ""):     # PAD-2078 round 6: battleidle.cfg, BATTLE AUTO QUIT
            from . import split_battle as SB
            dst = os.path.join(out_dir, SB.IDLE_CFG)
            shutil.copyfile(result.battleidle_file, dst)
            extras.append(dst)
        for src in getattr(result, "battlerow_files", None) or ():   # PAD-2169: the battle's other rows
            dst = os.path.join(out_dir, os.path.basename(src))
            shutil.copyfile(src, dst)
            extras.append(dst)
        if getattr(result, "buttons_file", ""):        # PAD-1403: buttons.cfg, the cabinet buttons as shots
            from . import cabinet_buttons as CB
            dst = os.path.join(out_dir, CB.CFG_NAME)
            shutil.copyfile(result.buttons_file, dst)
            extras.append(dst)
        if project:                                    # PAD-1794: makers, each mode's maker for shared crashes
            from ...core import machine_cloud as MC
            text = MC.makers_text({s: MP.mode_folder(project, s) for s in _mode_slugs(project)})
            if text:
                dst = os.path.join(out_dir, MC.MAKERS)
                with open(dst, "w", encoding="ascii", newline="\n") as f:
                    f.write(text)
                extras.append(dst)
    except OSError as e:
        raise ModeWriteError("the modes' system-partition files could not be staged (%s)"
                             % e) from None
    # Simon (2026-12-04): "every single image brought in - needs to be checked if it has personal EXIF data" - the
    # Write's last check: every picture, clip and sound staged for the system partition goes without hidden data, a
    # project made before the check came in included (these are PAD's staged copies; core/hidden_data)
    from ...core.hidden_data import tidy
    for root, _dirs, files in os.walk(out_dir):
        for n in files:
            tidy(os.path.join(root, n))
    out = {"so": so, "cfgs": cfgs, "port": port, "assets": assets, "extras": extras}
    if project:
        out["bundle"] = card_bundle(project, os.path.join(out_dir, MP.CARD_BUNDLE))
    return out


#: PAD-432: the most of the modes' pictures, clips and sounds the card's copy of them carries. The
#: system partition's free space is shared with a multi-boot card's selector media, and the
#: emulator pulls the whole folder out of the card on every boot, so the settings and sources
#: always go and the media only while they stay this small (a film-cut set runs to 80 MB and more)
CARD_BUNDLE_MEDIA = 8 << 20


def card_bundle(project, path):
    """PAD-432: every mode of ``project`` (form and code: settings, sources, and the pictures,
    clips and sounds that fit :data:`CARD_BUNDLE_MEDIA`) in the file Save to a file writes, at
    ``path``, naming the card they were made for; the Write puts it beside ``mode.so`` so Load
    from a card image brings them into another project. "" when it cannot be made: the card is
    written without it (it only matters to a later load)."""
    try:
        MP.export_modes(project, path, about=MP.card_about(project), media_budget=CARD_BUNDLE_MEDIA)
    except (MP.ModeProjectError, OSError):
        return ""
    return path


def stock_plan(project, result, tree):
    """Item 160: render the project's counts-as rows (``modes/stock.json``) for the card's port
    into ``<tree>/padmode/stock.cfg`` and name it in *result*; nothing when there are none.
    A row the port cannot take stops the build with the reason."""
    from . import stock_remap as SR
    rows = SR.load(project)
    if not rows:
        return result
    padmode = os.path.join(tree, "padmode")
    os.makedirs(padmode, exist_ok=True)
    path = os.path.join(padmode, SR.FILE_NAME)
    try:
        n = SR.write_file(project, result.port, path)
    except SR.StockRemapError as e:
        raise ModeWriteError("the game's own rules' counts-as table: %s" % e) from None
    if n:
        result.stock_file = path
        result.lines.append(SR.describe(rows, SR.port_rules(result.port), SR.port_shots(result.port)))
    return result


def tools_dir():
    """``tools/spike2_emu`` (where mode_install.py lives), beside the SDK."""
    return os.path.dirname(os.path.dirname(MR.sdk_dir()))


def rec_file():
    """PAD-1787: the flight recorder the app ships, for a mode card to carry, or None when the
    app's copy is missing or not the one it was built with (the modes go on without it)."""
    from ...core import remote_buttons
    try:
        remote_buttons.rec_bytes()
    except Exception:
        return None
    return str(remote_buttons.REC)


def install_command(ex, image_path, payload, epoch):
    """The bash command that installs *payload* on *image_path*'s system partition with
    ``mode_install.py`` in the executor's Linux, clock pinned to *epoch*."""
    import shlex
    q = shlex.quote
    # absolute paths: the command changes directory before it runs
    ab = os.path.abspath
    args = ["install", ex.to_exec_path(ab(image_path)), "--so", ex.to_exec_path(ab(payload["so"]))]
    for c in payload["cfgs"]:
        args += ["--cfg", ex.to_exec_path(ab(c))]
    for a in payload.get("assets") or ():
        args += ["--asset", ex.to_exec_path(ab(a))]      # a code mode's <slug>.assets
    for a in payload.get("extras") or ():
        args += ["--file", ex.to_exec_path(ab(a))]       # item 160: stock.cfg
    args += ["--port", ex.to_exec_path(ab(payload["port"]))]
    if payload.get("bundle"):
        args += ["--bundle", ex.to_exec_path(ab(payload["bundle"]))]    # PAD-432
    rec = rec_file()
    if rec:
        args += ["--rec", ex.to_exec_path(ab(rec))]                      # PAD-1787
    # PAD-314: run as a plain Linux user, debugfs and e2fsck sit in /sbin, off the PATH
    return ("cd %s && PATH=\"$PATH:/sbin:/usr/sbin\" E2FSPROGS_FAKE_TIME=%d %s %s"
            % (q(ex.to_exec_path(tools_dir())), int(epoch), mode_install_runner(),
               " ".join(q(a) for a in args)))


def install_p2(image_path, payload, epoch, log=None, executor=None, timeout=900, modes=True,
               who=None):
    """Put the payload on the card's system partition (mode_install.py: debugfs, e2fsck
    before and after, a fresh read-back, game_monitor hooked). Returns its report line.
    *modes* False (PAD-446): the card carries random clips and no mode, so the runtime keeps
    no score off Insider Connected and the log does not talk about it."""
    log = log or (lambda *a, **k: None)
    if executor is None:
        from ...core.executor import create_executor
        executor = create_executor()
    out = executor.run(install_command(executor, image_path, payload, epoch), timeout=timeout)
    line = next((l for l in out.splitlines() if l.startswith("[mode]")), out.strip())
    log("%s: %s" % ("Modes" if modes else who or "Random clips", line), "info")
    if modes:
        log("Modes: %s" % MP.INSIDER_NOTE, "info")
    return line


# ---- Try it: the emulator's set, built by Write's code ----------------------------------------
#
# ONE BUILDER. What a person tries in the emulator must be what Write puts on the card, so
# Try it's override set is the Emulate tab's set (``engine.write_overrides``): the same
# ``_compute_patches`` a card build runs - the screens and clips built from the card's stock
# scenes, the port whose sites match the card's own game program, the manifest composed with
# the modes in it, and a mode's own END SOUND in a grown ``image.bin`` with the sound engine's
# count patch and the validator bypass in the game program. Only the delivery differs: files
# in a folder the rig binds over the card, and the runtime, the port and the mode files BESIDE
# it (``<set>-modes``: ``pad_mode.so``, ``game.port``, ``mode.cfg``, ``mode1.cfg`` ...), the
# stage item 127's ``tools/spike2_emu/modes/tryit.sh install`` takes as it is.
#
# The price of that fidelity is time: a set with an own end sound stages and re-encodes the
# sound bank (about half a minute on Godzilla Pro 1.17; a sound changed while the game runs
# goes straight into it instead, live_sounds); without one it is the scenes, the clips and the manifest.

#: Inside Try it's work folder, the set (the stage is beside it, ``set-modes``).
TRYIT_SET = "set"


@dataclass
class TryItSet:
    """A Try it set built by :func:`build_tryit_set` - the fields item 127's tab reads of its
    own ``TrySet`` (set_dir, stage_dir, slots ...), plus what the card build would carry."""
    set_dir: str
    stage_dir: str
    game_dir: str
    version: str
    reused: bool = False                             # handed back unbuilt (the sidecar test)
    files: list = field(default_factory=list)       # games-partition paths in the set
    new_files: list = field(default_factory=list)   # of those, the ones a stock card lacks
    mode_files: list = field(default_factory=list)  # mode.cfg, mode1.cfg ... in slot order
    slots: list = field(default_factory=list)       # [(slot, slug, name)]
    port: str = ""                                   # the stage's game.port
    end_sound: dict = None                           # {"name", "request", "idx"} or None
    counts: tuple = ()
    #: slug -> {"requests": {key: carrier request}, "ms": {key: length}}: the start / shot
    #: sounds and music the set carries (item 150's own sounds, see choose_own_sounds)
    own_sounds: dict = field(default_factory=dict)
    #: the project's CODE modes the set carries, and whether its object was compiled from them
    #: (then the stage's pad_mode.so already holds them: Try it does not compile them again)
    codes: list = field(default_factory=list)
    code_object: bool = False


def _port_version(port_path):
    try:
        with open(port_path, "r", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "version":
                    return parts[1]
    except OSError:
        pass
    return ""


#: Beside the set, never inside it (``run_game.sh`` binds every file in a set): what the
#: last Try it was built from, so the next one can hand the set back unbuilt.
TRYIT_SIDECAR = "set.tryit.json"
TRYIT_SIDECAR_VERSION = 1
#: The log's one line for a set handed back as it is.
TRYIT_REUSED = ("nothing of the modes, the edits or the cards changed since the last Try it, "
                "so the set is used as it is")


def _card_identity(path):
    """``{path, size, mtime}`` for a card image (the identity the engine's manifest and the
    rig's own card cache key on), or None when it cannot be read."""
    try:
        st = os.stat(path)
    except (OSError, TypeError):
        return None
    return {"path": os.path.abspath(str(path)), "size": st.st_size, "mtime": int(st.st_mtime)}


def modes_fingerprint(project):
    """Every file under ``<project>/modes`` as ``[relpath, mtime_ns, size]``, sorted: what a
    mode edit, a new WAV beside one or a deleted mode changes. A walk of a few small files,
    no hashing. Pure, and the same idea as the Write tab's own modes fingerprint
    (``main_window._modes_write_fingerprint``), reimplemented here so no plugin imports the
    window; posix relpaths, so a sidecar written on Windows still reads on Linux."""
    out = []
    root = MP.modes_dir(project) if project else ""
    if not root or not os.path.isdir(root):
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            if MN.is_notes_file(name) or MG.is_groups_file(name) or MY.is_library_file(name):   # PAD-2221, PAD-2264: not part of the build
                continue
            p = os.path.join(dirpath, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out.append([os.path.relpath(p, root).replace("\\", "/"), st.st_mtime_ns, st.st_size])
    return sorted(out)


def assets_fingerprint(assets_dir):
    """``"<files> <newest-mtime>"`` for everything under *assets_dir*: the Emulate tab's own
    "have the edits moved?" question (``emulate_tab.assets_fingerprint``), reimplemented
    here because that one lives in a Tk module. A stat walk, no hashing, because a project
    is a whole extract; compared for EQUALITY, because a build writes its hash cache back
    into the folder, so the value kept is the one taken AFTER the build, and a file put
    back from an older copy moves it too."""
    return _assets_fingerprints(assets_dir)[0]


def _assets_fingerprints(assets_dir, apart=None):
    """``(whole, rest)``: :func:`assets_fingerprint` of *assets_dir*, and the same of it without
    the folder *apart* (``None``: ``rest`` is ``None``), in one walk.  What the app keeps
    in the folder for itself (its log, which every logged line moves, the caches, the
    build output) is not walked: none of it is an edit (PAD-509)."""
    from ...core.checksums import FINGERPRINT_SKIP_DIRS, FINGERPRINT_SKIP_FILES
    apart = os.path.normcase(os.path.abspath(apart)) if apart else None
    newest, count = 0, 0
    r_newest, r_count = 0, 0
    for root, dirs, files in os.walk(assets_dir):
        if root == assets_dir:
            dirs[:] = [d for d in dirs if d not in FINGERPRINT_SKIP_DIRS]
            files = [f for f in files if f not in FINGERPRINT_SKIP_FILES]
        inside = apart is not None and (
            os.path.normcase(os.path.abspath(root)) + os.sep).startswith(apart + os.sep)
        for name in files:
            if (MG.is_groups_file(name) or MY.is_library_file(name)) and root == os.path.join(assets_dir, MP.MODES_DIRNAME):
                # PAD-2264: the list's folders never reach a card
                continue
            count += 1
            if not inside:
                r_count += 1
            try:
                m = os.stat(os.path.join(root, name)).st_mtime
            except OSError:
                continue
            if m > newest:
                newest = m
            if not inside and m > r_newest:
                r_newest = m
    return ("%d %.6f" % (count, newest),
            "%d %.6f" % (r_count, r_newest) if apart is not None else None)


def tryit_sidecar(base):
    return os.path.join(base, TRYIT_SIDECAR)


def _build_env():
    """Every ``PAD_STERN_*`` variable of the build's environment, sorted: the app mirrors its
    build options into them (the text grow, the blip-free callouts, the audio grow ...), and
    a set built under another option is not the set this build would make. The engine's own
    caches key on the same variables (``_audio_cache_base_key``)."""
    return sorted([k, v] for k, v in os.environ.items() if k.startswith("PAD_STERN_"))


def _tryit_record(base_card, card, project, sound_ok):
    """What the reuse test compares: the two cards' identities, the project, the gates, the
    build's options and the app's version, and the two fingerprints. Everything in it is
    JSON, so a read-back compares equal."""
    from ... import __version__
    modes = modes_fingerprint(project)
    whole, rest = _assets_fingerprints(project, apart=MP.modes_dir(project))
    return {
        "version": TRYIT_SIDECAR_VERSION,
        "base_card": _card_identity(base_card),
        "run_card": _card_identity(card),
        "assets": os.path.normcase(os.path.abspath(project)),
        "sound_ok": sound_ok,
        "preview": bool(preview_on()),
        "gates": [bool(enabled()), bool(sound_enabled())],
        "env": _build_env(),
        "app": __version__,
        "modes": modes,
        "assets_fingerprint": whole,
        # for the settings-only test (tryit_settings_only): each mode file as it reads, the
        # rest of the modes' folders, and the project without its modes
        "mode_json": _mode_json_dicts(project),
        "modes_other": [e for e in modes if e[0].rsplit("/", 1)[-1] != MP.MODE_FILE],
        "assets_other": rest,
    }


def read_tryit_sidecar(base):
    try:
        with open(tryit_sidecar(base), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_tryit_sidecar(base, record):
    with open(tryit_sidecar(base), "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)


def tryit_reuse_reason(base, set_dir, base_card, card, project, sound_ok, engine=None):
    """Why the set in *set_dir* cannot be handed back as it is, or ``""`` when it can: the
    sidecar beside it names the same base card, run card, project, gates and fingerprints
    as now, and the set's manifest is a finished one whose files are still exactly as the
    build left them (the engine's own all-or-nothing test). A sentence, as the Emulate
    tab's reuse test gives one, because "rebuilding" with no reason is what a four-minute
    wait looks like when nothing changed."""
    E = engine
    if E is None:
        from . import engine as E
    kept = read_tryit_sidecar(base)
    if not kept:
        return "there is no record of the last Try it"
    now = _tryit_record(base_card, card, project, sound_ok)
    if not now["base_card"] or not now["run_card"]:
        return "a card image could not be read"
    if kept.get("version") != now["version"]:
        return "the last Try it was recorded by another version of the app"
    for key, words in (("base_card", "it was prepared from a different card image"),
                       ("run_card", "it was prepared to run on a different card"),
                       ("assets", "it was built from a different project"),
                       ("sound_ok", "the own-sound choice changed"),
                       ("preview", "a preview feature was switched since it was built"),
                       ("gates", "a build gate changed since it was built"),
                       ("env", "a build option changed since it was built"),
                       ("app", "the app was updated since it was built"),
                       ("modes", "the modes changed since it was built"),
                       ("assets_fingerprint", "the project's edits changed since it was built")):
        if kept.get(key) != now[key]:
            return words
    return _set_intact_reason(set_dir, base_card, E)


def _set_intact_reason(set_dir, base_card, E):
    """Why the set in *set_dir* is not a finished set whose files and stage are as its build
    left them, or ``""`` when it is (the engine's own all-or-nothing test)."""
    manifest = E.read_override_manifest(set_dir) or {}
    if not manifest or manifest.get("building") or not manifest.get("generation"):
        return "the set was never finished"
    carried = manifest.get("modes")
    if not carried:
        return "the set carries no modes"
    # The stage the install reads (the object, the port, the mode files) sits BESIDE the
    # set and is not in its manifest's file list: a temp clean that took it leaves a set
    # the install would refuse ("no stage folder") with nothing to make it build again.
    stage = carried.get("dir") or (set_dir.rstrip("\\/") + E.OVERRIDE_MODES_SUFFIX)
    for name in (E.OVERRIDE_MODES_OBJECT, "game.port"):
        if not os.path.isfile(os.path.join(stage, name)):
            return "the modes' runtime folder is gone"
    check = getattr(E, "_override_reuse", None)
    if check is not None and check(set_dir, manifest, base_card) is None:
        return "the set's files are not as the build left them"
    return ""


# ---- a settings-only edit: the set stays, the mode files are written again ---------------
#: The ``mode.json`` fields that reach nothing but the mode's own runtime file
#: (:func:`.mode_project.runtime_cfg`): no screen, clip, sound, scene or game-program byte
#: of a build reads them. A Try it whose only change since the last one is to these keeps
#: the set as it is and writes the mode files again (:func:`tryit_settings_only`), in
#: milliseconds where the build took most of a minute. A field not named here (a new one
#: included) always builds the set again.
SETTINGS_ONLY_FIELDS = frozenset((
    "start_shot", "start_or", "start_count", "seconds", "scoring_shots", "countdown", "lights",
    "light_color", "light_on_raw", "light_off_raw", "stack", "award_ladder", "shot_award",
    "end_shot", "callout_at", "restore_after", "starts_on", "ends_on", "starts", "cooldown",
    "priority", "light_shots", "light_shots_pattern", "start_also", "after", "after_when",
    "start_sequence", "sequence_reset_any"))                                        # PAD-314
#: ...except these, for a mode with music of its own: its bed is cut to the mode's length.
_SETTINGS_ONLY_UNLESS_MUSIC = frozenset(("seconds",))


def _mode_json_dicts(project):
    """``{slug: the mode.json's fields}`` of every form mode, as read (``None`` for one that
    does not read as JSON)."""
    out = {}
    root = MP.modes_dir(project) if project else ""
    try:
        names = sorted(os.listdir(root)) if root else []
    except OSError:
        return out
    for slug in names:
        path = os.path.join(root, slug, MP.MODE_FILE)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = None
        out[slug] = data if isinstance(data, dict) else None
    return out


def _settings_only_reason(kept, now):
    """Why the change from the record *kept* to *now* is not a settings-only one, or ``""``
    when every difference is a :data:`SETTINGS_ONLY_FIELDS` field of a form mode."""
    if not kept or kept.get("version") != now["version"]:
        return "there is no record of the last Try it"
    for key in ("base_card", "run_card", "assets", "sound_ok", "preview", "gates", "env", "app"):
        if kept.get(key) != now[key]:
            return "not only the modes changed"
    if kept.get("assets_other") is None or kept.get("assets_other") != now["assets_other"]:
        return "the project's other edits changed"
    if kept.get("modes_other") != now["modes_other"]:
        return "a mode's own files changed, or a mode was added or taken out"
    old, new = kept.get("mode_json") or {}, now["mode_json"] or {}
    if sorted(old) != sorted(new):
        return "a mode was added or taken out"
    changed = 0
    for slug in new:
        a, b = old.get(slug), new.get(slug)
        if not isinstance(a, dict) or not isinstance(b, dict):
            return "a mode's file does not read"
        diff = {k for k in set(a) | set(b) if a.get(k) != b.get(k)}
        if not a.get("screen_layout") and not b.get("screen_layout"):
            diff.discard("screen_layout")     # PAD-323: a file saved before it had none = {}
        if diff - SETTINGS_ONLY_FIELDS:
            return "a mode's screen, clip, sound or name changed"
        if diff & _SETTINGS_ONLY_UNLESS_MUSIC and (a.get("music") or b.get("music")):
            return "a mode with music of its own changed its length"
        changed += bool(diff)
    if not changed:
        return "nothing of the modes' settings changed"
    return ""


def tryit_settings_only(project, base, set_dir, base_card, card, sound_ok, engine=None,
                        log=None):
    """A Try it after an edit to the modes' SETTINGS only (:data:`SETTINGS_ONLY_FIELDS`: the
    timer, the shots, the lights, the scoring ...): the set is the last build's, byte for
    byte, and only the mode files in its stage change. Writes them again, exactly as the
    build writes them (:func:`mode_file_text`, with the carried own sounds the set's
    manifest names), records the press, and returns ``(listed manifest, [mode files
    rewritten])``; ``(None, why)`` when this is not such a change, and nothing is touched."""
    E = engine
    if E is None:
        from . import engine as E
    from .mode_assets import mode_file_name
    kept = read_tryit_sidecar(base)
    now = _tryit_record(base_card, card, project, sound_ok)
    if not now["base_card"] or not now["run_card"]:
        return None, "a card image could not be read"
    why = _settings_only_reason(kept, now) or _set_intact_reason(set_dir, base_card, E)
    if why:
        return None, why
    listed = E.read_override_manifest(set_dir) or {}
    carried = listed.get("modes") or {}
    stage = carried.get("dir") or (set_dir.rstrip("\\/") + E.OVERRIDE_MODES_SUFFIX)
    modes = card_modes(project, project_modes(project))
    names = [mode_file_name(slot) for slot in range(len(modes))]
    if names != [n for n in carried.get("files") or () if n.endswith(".cfg")]:
        return None, "the set's mode files are not the project's modes"
    rewritten = []
    for slot, (slug, spec) in enumerate(modes):
        text = mode_file_text(project, slug, spec, carried.get("own_sounds") or ())
        path = os.path.join(stage, names[slot])
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                same = f.read() == text
        except OSError:
            same = False
        if not same:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            rewritten.append(names[slot])
    write_tryit_sidecar(base, now)
    if log:
        log("only the modes' settings changed since the last Try it, so its set is used as it "
            "is and the mode files are written again (%s)" % ", ".join(rewritten or ["none"]))
    return listed, rewritten


def build_tryit_set(project, card, base, log=None, progress=None, cancel=None, label=None,
                    sound_ok=None):
    """Build Try it's set for *project* against the card image *card* in ``<base>/set``, with
    the object, the port and the mode files in ``<base>/set-modes``, through
    ``engine.write_overrides`` - Write's own code. Returns a :class:`TryItSet`, or ``None``
    when *cancel* stopped it. Raises :class:`ModeWriteError` with a sentence for the person.

    *card* is the image the run BOOTS. The set is PREPARED FROM the card the project was
    extracted from when that is another copy of the same build (:func:`.cards.override_base_card`,
    PAD-161: every offset in the project was measured on that card), and *card* goes along
    as ``run_card`` so the set's game program keeps what that card's own build changed in it
    (PAD-172) - exactly as the Emulate tab's own "apply my edits" path prepares its set.

    A SET THAT IS STILL CURRENT IS HANDED BACK UNBUILT. The sidecar :data:`TRYIT_SIDECAR`
    beside the set records what the last build was made from (both cards, the project, the
    gates, the build options and the app's version, a fingerprint of the modes and one of
    the project's edits); when all of it is as it was, the set's manifest is a finished one
    and the stage the install reads is still there, the :class:`TryItSet` is read back from
    that manifest with ``reused=True`` and one log line, and the engine is never called. A
    second press with nothing changed used to cost the whole build again (four minutes with
    one own sound), because ``write_overrides``' own patch-in-place path still stages and
    re-encodes the sound bank.

    *progress* ``(done, total, text)`` and *cancel* reach the engine's checkpoints. *sound_ok*
    is the own-sound gate for this build (None = the environment gate, as a Write reads it;
    False = a mode's own sounds left out), handed to the engine as it is. *log* may take
    ``(message)`` or ``(message, level)``. The set carries every edit of the project, as
    Write would: a card with the modes and without the rest does not exist."""
    from . import cards
    from . import engine as E
    say = log or (lambda *a, **k: None)

    def elog(msg, level="info", *a, **k):
        try:
            say(msg, level)
        except TypeError:
            say(msg)

    if not preview_on():
        raise ModeWriteError("Try it needs the mode maker, a preview feature that is not "
                             "switched on in this copy of the app (Settings > Preview features).")
    if not project or not os.path.isdir(project):
        raise ModeWriteError(MP.NO_PROJECT_HELP)
    modes = card_modes(project, project_modes(project))
    code = code_mode_list(project)          # code modes with their own assets go through Write too
    if not modes and not code:
        raise ModeWriteError("There are no modes in this project to try.")
    if not card or not os.path.isfile(card):
        raise ModeWriteError("Pick the card image to try the modes on first.")
    set_dir = os.path.join(base, TRYIT_SET)
    os.makedirs(base, exist_ok=True)

    # PAD-161: prepared from the card the extract measured, run over the one picked.
    base_card, note = cards.override_base_card(card, project, E.card_title_index)
    if note:
        elog(note, "info")

    # The reuse test, before any build: the same cards, the same project, the same gates
    # and nothing of the modes or the edits moved means the set already there is the one
    # this build would make.
    why = tryit_reuse_reason(base, set_dir, base_card, card, project, sound_ok, engine=E)
    if not why:
        listed = E.read_override_manifest(set_dir) or {}
        kept = listed.get("counts") or {}
        counts = tuple(kept.get(k, 0) for k in ("audio", "video", "image", "text"))
        elog(TRYIT_REUSED, "info")
        return _tryit_set_from_manifest(project, modes, code, set_dir, listed, counts, E,
                                        reused=True)
    # Only the modes' settings moved (the timer, the shots, the lights ...): the set is the
    # last build's byte for byte, so only the mode files beside it are written again.
    listed, _rewritten = tryit_settings_only(project, base, set_dir, base_card, card,
                                             sound_ok, engine=E,
                                             log=lambda m: elog(m, "info"))
    if listed is not None:
        kept = listed.get("counts") or {}
        counts = tuple(kept.get(k, 0) for k in ("audio", "video", "image", "text"))
        return _tryit_set_from_manifest(project, modes, code, set_dir, listed, counts, E,
                                        reused=False)
    elog("preparing the modes (%s)" % why, "info")

    try:
        # pressed again and again on one card: keep its firmware + sound bank between builds
        with E.keep_card_extracts(), LS.recording(set_dir):
            got = E.write_overrides(base_card, project, set_dir, log=elog, progress=progress,
                                    cancel=cancel, label=label, run_card=card,
                                    sound_ok=sound_ok)
    except (RuntimeError, OSError, ValueError) as e:
        raise ModeWriteError(str(e)) from None
    counts = got[0]
    if counts is None:
        return None
    listed = E.read_override_manifest(set_dir) or {}
    # reused=False: the engine ran, so the set is THIS build's (patched in place or made
    # from scratch - the manifest's ``parent`` tells those apart, and neither is a set
    # handed back as it was, which is what the tab says of reused=True).
    result = _tryit_set_from_manifest(project, modes, code, set_dir, listed, tuple(counts), E,
                                      reused=False)
    # Taken AFTER the build: the engine writes its hash cache back into the project, and the
    # fingerprint kept has to be the one the next press will measure.
    try:
        write_tryit_sidecar(base, _tryit_record(base_card, card, project, sound_ok))
    except OSError as e:
        elog("the record of this Try it could not be kept (%s); the next one builds again"
             % e, "warning")
    return result


def no_modes_in_set_words(why=""):
    """Try it's sentence for a set built without the project's modes (PAD-306): the reason
    the build gave when the set's manifest kept it, so it is not left to a long log."""
    why = str(why or "").strip().rstrip(".")
    if why:
        return ("the project's modes were left out of the set: %s. So there is nothing of "
                "them to try" % why)
    return ("the set was built without the project's modes (the warning that starts "
            "\"Modes:\" in the log says why), so there is nothing of them to try")


def _tryit_set_from_manifest(project, modes, code, set_dir, listed, counts, E, reused=False):
    """The :class:`TryItSet` a set's manifest describes - read the same way after a build and
    for a set handed back unbuilt, so the tab sees one shape either way."""
    carried = listed.get("modes") or {}
    if not carried:
        raise ModeWriteError(no_modes_in_set_words(listed.get("modes_left_out")))
    stage = carried.get("dir") or (set_dir.rstrip("\\/") + E.OVERRIDE_MODES_SUFFIX)
    port = os.path.join(stage, "game.port")
    if modes:
        prof = MP.profile(modes[0][1].title)
    else:
        from . import code_modes as CM
        prof = CM.profile_for(project, code)
        if prof is None:
            raise ModeWriteError(CM.NO_TITLE)
    from .mode_assets import mode_file_name
    result = TryItSet(
        set_dir=set_dir, stage_dir=stage, game_dir=prof.game_dir, version=_port_version(port),
        reused=reused,
        files=[r.get("path", "").lstrip("/") for r in listed.get("files") or ()],
        new_files=[str(r).strip("/") for r in carried.get("added") or ()],
        # the mode files alone: stock.cfg, clips.cfg and sounds.cfg sit beside them (PAD-533: a
        # code mode's long calls bring sounds.cfg to a set of no form mode)
        mode_files=[n for n in carried.get("files") or () if re.fullmatch(r"mode\d*\.cfg", n)],
        slots=[(slot, slug, spec.name) for slot, (slug, spec) in enumerate(modes)],
        port=port, end_sound=carried.get("end_sound"), counts=tuple(counts),
        own_sounds=own_sounds_by_slug(carried.get("own_sounds")),
        codes=[slug for slug, _c in code],
        code_object=bool(carried.get("code_object")))
    if [mode_file_name(s) for s, _g, _n in result.slots] != result.mode_files:
        raise ModeWriteError("the set's mode files %s do not match the project's %d mode(s)"
                             % (result.mode_files, len(result.slots)))
    return result


def own_sounds_by_slug(used):
    """A build record's ``own_sounds`` list (``[{"slug", "key", "request", "ms", ...}]``) as
    ``{slug: {"requests": {key: request}, "ms": {key: ms}}}`` - what ``runtime_cfg`` takes, by
    the build's own :func:`own_cfg_args`: a push into the running game has to name the swaps and
    the music beds too, or the mode goes back to the game's own calls (PAD-2597)."""
    used = [u for u in used or () if u.get("slug") and u.get("key")]
    out = {}
    for slug in dict.fromkeys(u["slug"] for u in used):
        requests, ms = own_cfg_args(None, slug, None, used)
        out[slug] = {"requests": requests, "ms": ms or {}}
    return out


def tryit_env(set_dir, guest_object="/lib/pad_mode.so"):
    """What a Try it run adds to the Emulate tab's launch (item 127's ``try_env``): the set
    bound over the card, and the runtime ``tryit.sh install`` put in the guest's /lib."""
    p = (set_dir or "").replace("\\", "/")
    if len(p) > 1 and p[1] == ":":
        p = "/mnt/" + p[0].lower() + p[2:]
    return ["PAD_OVERRIDE_DIR=%s" % p, "PAD_MODE_SO=%s" % guest_object]


# ---- CODE modes carry their own assets (the intricate modes' own audio and video) ----------------
#
# A code mode (modes/<slug>/<slug>.c, :mod:`.code_modes`) used to reach Try it only. Write now
# carries it the way it carries a form mode: its screen and clip into the HUD scene and bank (the
# same :func:`.mode_assets.build` pass), its music on a bed and each call on a carrier (shared across modes)
# (the same :func:`choose_own_sounds` allocator and the engine's grow), and on the system partition
# the object COMPILED from the project's code modes with the mode-file interpreter (instead of the
# pinned one) and one ``<slug>.assets`` per code mode naming what the build carried.

def code_mode_list(project):
    """``[(slug, CodeAssets)]`` of the project's code modes. Raises :class:`ModeWriteError`
    naming a code mode whose assets.json does not load (never dropped quietly)."""
    from . import block_modes as BM
    from . import code_modes as CM
    from . import video_mode_build as VMB
    if not project:
        return []
    BM.refresh(project)                     # PAD-457: blocks modes built from what their blocks make now
    try:
        VMB.refresh(project)                # PAD-1660: each video mode built into its code mode where it changed
        _battle_refresh(project)            # PAD-2078: the split flipper battle's code mode
        _question_refresh(project)          # PAD-2829: after the modes it asks for
        from . import saved_question as SQ
        return CM.list_code(project) + SQ.build_entry(project)
    except CM.CodeModeError as e:
        raise ModeWriteError(str(e)) from None


def sound_words(key):
    """The log's words for an own-sound key: a form mode's (``SOUND_WORDS``) or a code mode's call
    (``call:<cue>`` -> "<cue> call")."""
    if str(key).startswith("call:"):
        return "%s call" % str(key)[5:]
    if str(key).startswith("music:"):                   # PAD-658: a further music bed
        return "%s music bed" % str(key)[6:]
    base, m = MP.split_key(key)
    if m > 1:                                           # PAD-1637: a music mode's own
        return "%s in music mode %d" % (SOUND_WORDS.get(base, base), m)
    return SOUND_WORDS.get(key, key)


def choose_code_sounds(project, code, sound_ok, prof, taken=(), taken_beds=(), log=None):
    """The music and calls a card built from the project's CODE modes carries, each on a carrier
    of its own from the same allocator as the form modes' (:func:`.mode_sounds.assign`, with every
    carrier and bed already chosen passed as taken): ``[{"slug", "name", "key", "request", "wav",
    "music", ["sid", "seconds"]}]``. A sound that cannot be carried is left out and logged; the
    mode then plays the game's own call for it (``pa_call`` returns 0)."""
    from . import code_modes as CM
    from . import mode_sounds as MS
    log = log or (lambda *a, **k: None)
    wants = CM.sound_wants(project, code)
    if not wants:
        return []
    ok, why = sound_ok
    if not ok:
        log("Modes: own sounds are off for this build (%s); the music and calls of the code mode(s) "
            "%s are not put on the card." % (why, ", ".join(sorted({w["name"] for w in wants}))), "info")
        return []
    game, version = MS.title_version(prof.key)
    # PAD-1295: the profile's own machine (a Spike 3 build's ``_spike3`` key has its own carriers)
    c = MS.profile_carriers(prof.key)
    if c is None:
        log("Modes: the music and calls of the code mode(s) are not put on this card: no stock "
            "requests to carry them have been measured for %s yet." % prof.label, "warning")
        return []
    taken, taken_beds, out = [int(t) for t in taken], [int(b) for b in taken_beds], []
    for w in wants:
        kind = "music" if w["music"] else "sound_start"
        if MS.swapped(c, "music" if w["music"] else "call"):
            # hud-layers: a carrier shared with the other modes; the engine picks which
            entry = dict(w, request=0, swap=True)
            entry.pop("priority", None)
            out.append(entry)
            continue
        try:
            got = MS.assign(game, version, [(kind,)], taken=taken, taken_beds=taken_beds)[0]
        except MS.ModeSoundError as e:
            if w["music"] and c.swap_calls:
                # PAD-658: the title's spare bed sids are all taken (Godzilla LE 1.16 has 12): the bed rides the
                # music carrier SWAPPED in at run time, as a Pro's music and this title's calls do - no ceiling
                entry = dict(w, request=0, swap=True)
                entry.pop("priority", None)
                out.append(entry)
                log("Modes: %s's %s plays through the music carrier swapped in at run time (%s)."
                    % (w["name"], sound_words(w["key"]), e), "info")
                continue
            log("Modes: %s's %s is not put on this card: %s." % (w["name"], sound_words(w["key"]), e), "warning")
            continue
        entry = dict(w, request=int(got[kind]))
        if w["music"] and got.get("music_sid"):
            entry["sid"] = int(got["music_sid"])
            taken_beds.append(entry["sid"])
        else:                           # PAD-658: a bed shares the music carrier (its own sid): not taken
            taken.append(entry["request"])
        if c.swap:
            entry["swap"] = True        # item 163: swapped in at run time
        entry.pop("priority", None)
        out.append(entry)
    out, dropped = _share_swapped(out, c, taken)
    for e in dropped:
        log("Modes: %s's %s is not put on this card: %s %s has no %s carrier." % (
            e["name"], sound_words(e["key"]), game, version, "music" if e["music"] else "call"), "warning")
    return out


def own_sounds_taken(own):
    """``(requests, beds)`` already carrying a sound in *own* (the engine's list). A SWAPPED sound's
    carrier is not taken: it is shared across modes (hud-layers)."""
    return ([int(u["request"]) for u in own or () if u.get("request") and not u.get("sid") and not u.get("swap")],
            [int(u["sid"]) for u in own or () if u.get("sid")])


#: The compiler lives in the app's Linux (the PAD-Runtime distro on Windows), as for Try it.
BUILD_MODE = "build_mode.sh"


def compile_command(ex, out, sources, arch="arm", keep=None):
    """The bash command that builds *sources* (the code modes' .c files) with the mode-file
    interpreter into *out*, through ``sdk/build_mode.sh`` in the executor's Linux.
    PAD-1295: ``arch="a64"`` builds for a Spike 3 card's 64-bit ARM (``build_mode.sh -a a64``)
    with the pinned aarch64 gcc :func:`.mode_runtime.xgcc_script` unpacks (once, about 41 MB);
    Spike 2's command is the one it always was.
    PAD-2277: *keep* is the folder each file's own compiled object is kept in
    (:func:`kept_files_dir`), so an edited code mode compiles that mode only."""
    import shlex
    q = shlex.quote
    ab = os.path.abspath
    sdk = MR.sdk_dir()
    args = [ex.to_exec_path(ab(os.path.join(sdk, BUILD_MODE)))]
    # parity: dispatch, Spike 3 code modes build with the 64-bit compiler
    if arch == "a64":
        args += ["-a", "a64"]
    args += ["-o", ex.to_exec_path(ab(out))]
    if keep:
        args += ["-k", ex.to_exec_path(ab(keep))]
    args += [ex.to_exec_path(ab(s)) for s in sources]
    args.append(ex.to_exec_path(ab(os.path.join(sdk, "mode_file.c"))))
    return "bash " + " ".join(q(a) for a in args)


#: ``PAD_CODE_CACHE=0``: the code modes are compiled on every build, never taken from an
#: earlier build of the same sources.
CODE_CACHE_ENV = "PAD_CODE_CACHE"
#: Objects kept at most; the least recently used go first.
CODE_CACHE_KEEP = 20
_PENDING = {}                    # object key -> threading.Event of a compile started early
_PENDING_LOCK = threading.Lock()
_PREFETCHED = set()              # keys this process compiled early (for the log's words)


def code_cache_dir():
    """Where compiled objects are kept: the temp dir, under a ``spike2_`` name like the other
    build scratch."""
    return os.path.join(tempfile.gettempdir(), "spike2_code_cache")


#: The kept objects of single files: their bytes at most (a mode's is about 0.1 MB).
KEPT_FILES_BYTES = 256 << 20


def kept_files_dir():
    """PAD-2277: where ``build_mode.sh -k`` keeps the object of each file it compiles, or ``None``
    with :data:`CODE_CACHE_ENV` off. The card's whole object is kept by all of its sources
    (:func:`code_object_key`); these are what is left to use when one of them was edited."""
    if os.environ.get(CODE_CACHE_ENV) == "0":
        return None
    return os.path.join(code_cache_dir(), "files")


def prune_kept_files():
    """Drop the single files' objects used longest ago, past :data:`KEPT_FILES_BYTES`."""
    from . import dds
    dds._prune_kept(os.path.join(code_cache_dir(), "files"), KEPT_FILES_BYTES)


#: What sits beside a code mode's C that a compile never reads: its pictures, clips, sounds
#: and assets.json. Leaving them out keeps the kept object across an asset edit.
_NOT_COMPILED = frozenset((".wav", ".mp3", ".ogg", ".flac", ".mp4", ".mov", ".mkv", ".webm",
                           ".avi", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".json"))
#: Past this size a file beside a mode is keyed by its size and time, not its bytes.
_KEY_BYTES_MAX = 4 << 20


def _mode_folder_files(folder):
    """Every file under *folder* (recursively, sorted) a compile could include: gcc finds a
    quoted include beside the source or in any folder under it, whatever its extension."""
    got = []
    for root, dirs, names in os.walk(folder):
        dirs.sort()
        for n in sorted(names):
            # PAD-2221: a mode's notes are not part of the build
            if os.path.splitext(n)[1].lower() not in _NOT_COMPILED and not MN.is_notes_file(n):
                got.append(os.path.join(root, n))
    return got


def code_object_key(sources, arch="arm"):
    """The digest an object is kept under: the bytes of every code mode's C file and of every
    other file under its folder a compile could include (:func:`_mode_folder_files`), and of
    everything of the SDK ``build_mode.sh`` compiles in (the runtime, the mode-file interpreter,
    the headers, the script itself). The same key is the same object: gcc is pinned in the
    app's Linux."""
    sdk = MR.sdk_dir()
    files = [(n, os.path.join(sdk, n)) for n in (BUILD_MODE, "pad_mode_runtime.c", "mode_file.c")]
    files += sorted((n, os.path.join(sdk, n)) for n in os.listdir(sdk) if n.endswith(".h"))
    for src in sources:
        folder = os.path.dirname(os.path.abspath(src))
        files.append((os.path.basename(src), src))
        files += [(os.path.relpath(p, folder).replace(os.sep, "/"), p)
                  for p in _mode_folder_files(folder)
                  if os.path.normcase(os.path.abspath(p)) != os.path.normcase(os.path.abspath(src))]
    # parity: dispatch, the 64-bit object also hashes its pinned compiler
    if arch == "a64":            # PAD-1295: the pinned compiler that makes the 64-bit object
        files.append(("xgcc.pins", os.path.join(os.path.dirname(MR.xgcc_script()), "xgcc.pins")))
    # parity: dispatch, the 64-bit object has its own hash seed
    h = hashlib.sha256(b"pad code object 2\0" + (b"a64\0" if arch == "a64" else b""))
    for name, p in files:
        h.update(name.encode("utf-8") + b"\0")
        st = os.stat(p)
        if st.st_size > _KEY_BYTES_MAX:
            h.update(b"big %d %d\0" % (st.st_size, st.st_mtime_ns))
            continue
        with open(p, "rb") as f:
            data = f.read()
        h.update(b"%d\0" % len(data))
        h.update(data)
    return h.hexdigest()


def _cached_object(key, wait=600):
    """The kept object for *key*, or ``None``; waits for a compile of the same key started early
    (:func:`prefetch_code_object`)."""
    with _PENDING_LOCK:
        ev = _PENDING.get(key)
    if ev is not None:
        ev.wait(wait)
    path = os.path.join(code_cache_dir(), key + ".so")
    return path if os.path.isfile(path) and os.path.getsize(path) > 0 else None


def _keep_object(key, built):
    folder = code_cache_dir()
    try:
        os.makedirs(folder, exist_ok=True)
        tmp = os.path.join(folder, "%s.%d.%d.tmp" % (key, os.getpid(), threading.get_ident()))
        shutil.copyfile(built, tmp)
        os.replace(tmp, os.path.join(folder, key + ".so"))
        kept = sorted((n for n in os.listdir(folder) if n.endswith(".so")),
                      key=lambda n: os.path.getmtime(os.path.join(folder, n)))
        for n in kept[:-CODE_CACHE_KEEP] if len(kept) > CODE_CACHE_KEEP else ():
            os.remove(os.path.join(folder, n))
    except OSError:
        pass


def _shared_object(sources, key):
    """PAD-1408: the compiled object a loaded shared game brought the project of *sources*
    (``modes/<slug>/<slug>.c``) for *key*, or None (:func:`.game_file.shared_object`)."""
    if not sources:
        return None
    from ...core import game_file
    project = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(sources[0]))))
    return game_file.shared_object(project, key)


def compile_code_object(sources, out, log=None, executor=None, timeout=600, arch="arm"):
    """Build the object a card with code modes carries: the runtime, every code mode and the
    mode-file interpreter (so the project's form modes run beside them). Returns *out*. Raises
    :class:`ModeWriteError` with the compiler's words when it fails.

    With the app's own executor (*executor* None) the object is kept by
    :func:`code_object_key`, and a build of the same sources takes the kept one instead of
    compiling (1.5 s, and 10-15 s on a busy PC); a compile of them already started by
    :func:`prefetch_code_object` is waited for. A caller's own executor always compiles."""
    from . import code_modes as CM
    say = log or (lambda *a, **k: None)
    names = ", ".join(os.path.splitext(os.path.basename(s))[0] for s in sources)
    try:
        CM.refresh_kits(sources, log=say)          # PAD-390: an example's kit copy up to the app's
    except OSError as e:
        say("Modes: could not bring a code mode's kit up to date (%s) - built with it as it is." % e)
    key = None
    if executor is None and os.environ.get(CODE_CACHE_ENV) != "0":
        try:
            key = code_object_key(sources, arch)
        except OSError:
            key = None
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    if key:
        shared = _shared_object(sources, key)
        if shared:
            # PAD-1408: the very object the maker of a shared game built from these sources
            shutil.copyfile(shared, out)
            say("Modes: the code mode(s) %s are as the shared game's maker built them, so the "
                "maker's own mode.so is used (%d bytes)." % (names, os.path.getsize(out)), "info")
            return out
        kept = _cached_object(key, wait=timeout)
        if kept:
            shutil.copyfile(kept, out)
            try:
                os.utime(kept, None)
            except OSError:
                pass
            if key in _PREFETCHED:
                say("Modes: built the code mode(s) %s into the card's mode.so with the "
                    "mode-file interpreter beside the rest of the build (%d bytes)."
                    % (names, os.path.getsize(out)), "info")
            else:
                say("Modes: the code mode(s) %s are as they were for an earlier build, so its "
                    "mode.so is used (%d bytes; PAD_CODE_CACHE=0 compiles every time)."
                    % (names, os.path.getsize(out)), "info")
            return out
    keep = None
    if executor is None:
        from ...core.executor import create_executor
        executor = create_executor()
        keep = kept_files_dir()
    try:
        said = executor.run(compile_command(executor, out, sources, arch, keep), timeout=timeout)
    except Exception as e:                   # the executor's CommandError, a missing WSL
        raise ModeWriteError("the code modes did not build: %s" % str(e)[-600:]) from None
    if not os.path.isfile(out):
        raise ModeWriteError("the code modes did not build (no object was written): %s"
                             % (said or "").strip()[-400:])
    if key:
        _keep_object(key, out)
        prune_kept_files()
    say("Modes: built the code mode(s) %s into the card's mode.so with the mode-file interpreter (%d bytes%s)."
        # parity: dispatch, log wording names the arch
        % (names, os.path.getsize(out), ", for Spike 3's 64-bit ARM" if arch == "a64" else ""), "info")
    return out


_compile_code_object = compile_code_object


def prefetch_code_object(sources, timeout=600, arch="arm"):
    """Start compiling *sources* in the background now, into the kept objects, so the build's
    own :func:`compile_code_object` of them later finds the object ready (or waits for the rest
    of this compile) instead of compiling at the end of the build. Returns the started thread,
    or ``None`` when there is nothing to start: an object already kept or already being made,
    caching off, a source that cannot be read, or a stand-in compile (a test's), which is never
    run early. A compile that fails here is simply not kept: the build's own compile then runs
    and says why."""
    if compile_code_object is not _compile_code_object or not sources:
        return None
    if os.environ.get(CODE_CACHE_ENV) == "0":
        return None
    try:
        key = code_object_key(sources, arch)
    except OSError:
        return None
    if _shared_object(sources, key):           # PAD-1408: the maker's object, nothing to compile
        return None
    with _PENDING_LOCK:
        if key in _PENDING or os.path.isfile(os.path.join(code_cache_dir(), key + ".so")):
            return None
        ev = _PENDING[key] = threading.Event()

    def run():
        out = os.path.join(tempfile.gettempdir(), "spike2_code_prefetch_%s_%d.so"
                           % (key[:16], threading.get_ident()))
        try:
            from ...core.executor import create_executor
            ex = create_executor()
            ex.run(compile_command(ex, out, sources, arch, kept_files_dir()), timeout=timeout)
            if os.path.isfile(out):
                _keep_object(key, out)
                prune_kept_files()
                with _PENDING_LOCK:
                    _PREFETCHED.add(key)
        except Exception:                                   # noqa: BLE001
            pass
        finally:
            try:
                os.remove(out)
            except OSError:
                pass
            with _PENDING_LOCK:
                _PENDING.pop(key, None)
            ev.set()
    t = threading.Thread(target=run, name="pad-code-prefetch", daemon=True)
    t.start()
    return t


def code_plan(project, result, code, tree, prof, log=None, arch="arm"):
    """Fill *result* (a :class:`ModePlan`) with the CODE modes: the compiled object and one
    ``<slug>.assets`` per code mode naming its screen, its clip and the own sounds the engine
    carried (``result.own_sounds``). Code modes' screens and clips are already in ``result.build``."""
    from . import code_modes as CM
    from . import video_mode_build as VMB
    if not code:
        return result
    # PAD-1672: a video mode goes on a card only where it can play: refused with the title's reason, as a code mode that
    # would not load is (the Modes tab shows the same sentence on the video mode's row)
    videos = [slug for slug, _spec in code if VMB.is_video(project, slug)]
    if videos and not prof.can("video"):
        raise ModeWriteError("video mode%s %s cannot go on this card: %s Leave %s out of the project (or move %s to "
                             "another) to write the rest." % (
                                 "s" if len(videos) > 1 else "", ", ".join(videos), prof.why_not("video"),
                                 "them" if len(videos) > 1 else "it", "them" if len(videos) > 1 else "it"))
    padmode = os.path.join(tree, "padmode")
    os.makedirs(padmode, exist_ok=True)
    for slug, spec in code:
        text = CM.runtime_text(slug, spec, prof, own_sounds=result.own_sounds,
                               screen=bool(spec.screen and prof.can("screen")),
                               clip=bool(spec.clip_list() and prof.can("clip")))
        path = os.path.join(padmode, slug + CM.RUNTIME_SUFFIX)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        result.asset_files.append((slug + CM.RUNTIME_SUFFIX, path))
        result.asset_files.extend(VMB.set_files(project, slug, arch))   # PAD-1660: its pictures; PAD-1673: sharper
    result.code = list(code)
    result.object = compile_code_object([CM.source_path(project, s) for s, _c in code],
                                        os.path.join(tree, "padmode_obj", "mode.so"), log=log,
                                        **({"arch": arch} if arch != "arm" else {}))
    return result


def _battle_refresh(project):
    """PAD-2078: the split flipper battle built into its code mode (:func:`.battle_build.refresh`), or the sentence why
    not as this module's error."""
    from . import battle_build as BB
    from . import split_battle as SB
    try:
        BB.refresh(project)
    except SB.BattleError as e:
        raise ModeWriteError("Split Flipper Battle: %s" % e) from None


def _question_refresh(project):
    """PAD-2829: the saved progress question's code mode (:func:`.saved_question.refresh`), or the sentence why not as
    this module's error."""
    from . import saved_question as SQ
    try:
        SQ.refresh(project)
    except SQ.SavedQuestionError as e:
        raise ModeWriteError(str(e)) from None
