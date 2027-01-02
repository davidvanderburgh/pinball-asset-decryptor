"""Custom modes on a Stern **Spike 3** card (PAD-1272).

A Spike 2 card carries its modes on the system partition (``/usr/local/padmode``, with
``/etc/init.d/game_monitor`` hooked: :mod:`tools/spike2_emu/modehook`). A Spike 3 card's
rootfs is LUKS2 like every other partition but it is the signed image's, and a Write
changes only the games partition (p6, ``/games``), so the modes go there:

    /games/pad/padmode/mode.so        the 64-bit runtime (prebuilt/mode64.so), 0755
    /games/pad/padmode/pad-rec.so     the flight recorder (PAD-1796: resources/remote/pad-rec64.so), 0755
    /games/pad/padmode/game.port      the port, mode.cfg, mode1.cfg ..., stock.cfg
    /games/pad/padmode/padmode.sh     the hook, 0755
    /games/pad/padmode/game.target    where /games/game pointed on the stock card
    /games/game                       -> pad/padmode/padmode.sh

``/etc/init.d/S95game`` -> ``game_monitor`` runs ``/games/game`` in a restart loop and reads
its exit code (MULTIBOOT.md, "How a Spike 3 machine starts its game"). The hook preloads the
runtime into THE GAME - conagent has a monitor of its own and never sees it - and becomes
the game with ``exec``, so game_monitor reads the game's own code, exactly as Spike 3
multi-boot's ``padselect.sh`` does from the same link. The runtime reads its files from
``PM_CARD_DIR`` (pad_mode.h: ``/games/pad/padmode/`` on aarch64) and logs to /dump.

What a Spike 3 build carries: the modes made in the form, with their own start, shot and end
sounds and music where the title's carriers are known (PAD-1296, :func:`own_sounds`: each sound
a record appended to the card's ``image.bin``, swapped in on a carrier while the mode plays it).
PAD-1295: code modes too, compiled for the card's 64-bit ARM with the pinned aarch64 gcc
(``tools/spike3_emu/xgcc.pins``) into the card's ``mode.so``, their music and calls carried as
the form modes' sounds are. The Spike 2 parts of a build stay Spike 2's: the rest of the family
(co-op, handicap, attract items ...), which the engine leaves out on a Spike 3 volume, each with
its reason (PAD-1297's census, docs/plans/spike3_modes.md). The score feed is the one that goes
on as files alone (:func:`feed_wanted`): with the modes, or by itself.

The build itself is :func:`.mode_write.plan` - the same port lookup (64-bit programs
read too), the same mode files, and the screens and clips built into the title's own
scenes, which a Spike 3 card carries as Spike 2's asset tree does - so a title's port
(PAD-1271) is all a Spike 3 card needs to take the modes the tab makes.
"""
import os
import shlex
import shutil
import struct

from . import mode_project as MP
from . import mode_write as MW
from . import saved_progress as SP
from . import sound_modes as SMo
from ...core import speaker as SPK

#: on the games partition (relative to /games)
MODE_DIR = "pad/padmode"
HOOK_NAME = "padmode.sh"
TARGET_NAME = "game.target"
#: PAD-1796: the flight recorder's name in pad/padmode
REC_NAME = "pad-rec.so"
#: what /games/game points at on a card with modes
HOOK_LINK = MODE_DIR + "/" + HOOK_NAME
#: a Spike 3 multi-boot card's link (mks3multi.py): its images are whole games trees
MULTIBOOT_LINK = "pad/padselect.sh"

#: the hook. Plain POSIX sh (the card's busybox ash). Never a dead machine: with no
#: game.target, or one that is not a program, the card's first game program runs stock.
HOOK_SCRIPT = """#!/bin/sh
# padmode.sh - custom modes on this Stern Spike 3 card (PAD-1272). game_monitor runs
# /games/game in its restart loop; on a card with modes that is this script. It preloads
# the mode runtime into the game (conagent has its own monitor and never sees it) and
# becomes the game with exec, so game_monitor reads the game's own exit code.
# game.target beside it is where /games/game pointed on the stock card.
D=/games/pad/padmode
T=$(cat "$D/game.target" 2>/dev/null)
case "$T" in
    /*) G=$T ;;
    *)  G=/games/$T ;;
esac
if [ -z "$T" ] || [ ! -x "$G" ]; then
    for G in /games/*/game; do
        [ -x "$G" ] && exec "$G" "$@"
    done
    exit 4
fi
# PAD-1324: the game program with the modes' rows in its operator menu (MUSIC MODE), when the
# build made one: the card's own program stays as it shipped
if [ -x "$D/game.pad" ]; then
    G=$D/game.pad
fi
if [ -f "$D/mode.so" ]; then
    LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD:}$D/mode.so"
    export LD_PRELOAD
fi
# PAD-1796: the flight recorder goes FIRST, so it sees the bridge and the cabinet buttons'
# SPI reads before anything else wraps them
if [ -f "$D/pad-rec.so" ]; then
    LD_PRELOAD="$D/pad-rec.so${LD_PRELOAD:+:$LD_PRELOAD}"
    export LD_PRELOAD
fi
exec "$G" "$@"
"""

#: why a multi-boot Spike 3 card takes no modes
MULTIBOOT_WORDS = ("this is a multi-boot card; modes go on a card of the one game they were "
                   "made for")


#: PAD-2799: the files beside the runtime that are run, not read: the speaker's receivers and their script
PROGRAMS = (SPK.SCRIPT_NAME, SPK.BT_RECEIVER) + SPK.RECEIVER_NAMES

#: PAD-1297: why each part of the mode family a project can ask for is left out of a Spike 3
#: build that passed its own checks (a title the part's gate refuses has said why already), in
#: the engine's words for it. The census behind them is docs/plans/spike3_modes.md, "The family
#: on Spike 3". The score feed is not here: it goes on (:func:`feed_wanted`), and so do the random clips
#: (:func:`variants_wanted`) and the screen times (:func:`screen_times_wanted`, PAD-1323), the music
#: modes (:mod:`.spike3_music`, PAD-1324), EDITION (:mod:`.spike3_menu`, PAD-1325), and co-op play
#: and the handicaps (:func:`coop_wanted`, :func:`hand_wanted`, PAD-1326), and
#: Prolonged Competition (:func:`comp_wanted`, PAD-1327: on a title whose Spike 3 port knows its
#: start menu; the engine's `_comp_for_build` says why another is left out), and the expression
#: light shows (:func:`cabs_wanted`, PAD-1379: on a title whose port names its cabinet's lights), and the
#: image sets (PAD-2144: mode64.so swaps the scene files the game opens, IMAGE SET picks the set).
# parity: picture settings are switched off on every card (picture_settings.OFFERED is False)
FAMILY_LEFT_OUT = {
    "picture settings": "they are switched off in this version, on every game",
}


def family_left_out_lines(asked):
    """The log's sentences for the family parts *asked* (names in :data:`FAMILY_LEFT_OUT`) a
    Spike 3 build leaves out: one each, with its reason."""
    return ["%s: left out of this build: %s." % (w[0].upper() + w[1:], FAMILY_LEFT_OUT[w])
            for w in asked if w in FAMILY_LEFT_OUT]


def card_state(reader):
    """``(state, target)`` of the games volume *reader* (an Ext4Reader over it):
    ``"stock"`` (``/games/game`` is the title's own link, *target* it), ``"modes"`` (a card
    this module wrote: *target* the stock link kept in ``game.target``), ``"multiboot"``
    (mks3multi's boot menu), or ``"unknown"`` (no link: *target* "")."""
    node = MW.lookup(reader, "game")
    if node is None or (node["mode"] & 0xF000) != 0xA000:
        return "unknown", ""
    link = reader.read_symlink(node).strip()
    if link in (MULTIBOOT_LINK, "/games/" + MULTIBOOT_LINK):
        return "multiboot", link
    if link in (HOOK_LINK, "/games/" + HOOK_LINK):
        tnode = MW.lookup(reader, MODE_DIR + "/" + TARGET_NAME)
        target = (bytes(reader.read_file_bytes(tnode)).decode("utf-8", "replace").strip()
                  if tnode is not None else "")
        return "modes", target
    return "stock", link


def game_program(reader, target):
    """The inode of the game program the stock link *target* names, or None."""
    rel = target[len("/games/"):] if target.startswith("/games/") else target.lstrip("/")
    node = MW.lookup(reader, rel)
    if node is None or (node["mode"] & 0xF000) != 0x8000:
        return None
    return node


class Spike3ModePlan:
    """What a Spike 3 Write puts on the card for the project's modes."""

    def __init__(self, result, payload, names, lines, sound_adds=None, program="", target=""):
        self.result = result            # mode_write.ModePlan
        self.payload = payload          # mode_write.p2_payload's dict, mode.so the 64-bit one
        self.names = names              # the modes' names
        self.lines = lines              # what the build says of them
        #: PAD-1296: ``{container card path: [spike3_write.NewRecord]}`` - the modes' own sounds,
        #: appended to the game's image.bin (spike3_write.plan_sounds ``adds``)
        self.sound_adds = sound_adds or {}
        #: PAD-1324: the game program with MUSIC MODE in its menu (spike3_music.PROGRAM_NAME), or ""
        self.program = program
        #: where /games/game pointed on the stock card (the program game.pad stands in for)
        self.target = target
        # the title's scenes the modes' screens and clips rewrite, and any new file: whole
        self.jobs = [(rel.lstrip("/"), src) for rel, src in
                     list(result.replaced) + list(result.new)]

    @property
    def dex_file(self):
        """PAD-2177: the dex.cfg the runtime reads (Pokemon's added species), or "" when the card carries none.
        The program patch keeps the added species in the pools only when this is set."""
        return getattr(self.result, "dex_file", "") or ""

    def files(self):
        """``[(name on the card, host path, mode)]`` in ``pad/padmode``."""
        p = self.payload
        out = [("mode.so", p["so"], 0o755)]
        # PAD-1796: the flight recorder rides with the modes (Spike 2 has it with remote access)
        from ...core.remote_buttons import rec64_path
        out.append((REC_NAME, rec64_path(), 0o755))
        if self.program:
            from .spike3_music import PROGRAM_NAME
            out.append((PROGRAM_NAME, self.program, 0o755))
        for path in (list(p["cfgs"]) + list(p.get("assets") or ()) + list(p.get("extras") or ())
                     + [p["port"]] + ([p["bundle"]] if p.get("bundle") else [])):
            name = os.path.basename(path)
            out.append((name, path, 0o755 if name in PROGRAMS else 0o644))
        return out


class _NodeFile:
    """A read-only file over the volume file *node* (what :func:`.spike3_requests.sound_parts`
    reads: the header, the descriptor block and the directory, never the bodies)."""

    def __init__(self, reader, node):
        self.reader, self.node, self.pos = reader, node, 0

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.node["size"] + off if whence == 2 else self.pos + off)
        return self.pos

    def read(self, n):
        n = max(0, min(n, self.node["size"] - self.pos))
        b = bytes(self.reader.read_range(self.node, self.pos, n)) if n else b""
        self.pos += len(b)
        return b


def _wav_ms(path, channels):
    from . import mode_sounds as MS
    ms = MS.sound_ms(path)
    if ms:
        return ms
    from . import spike3_write
    import math

    class _R:
        pass
    r = _R()
    r.channels = channels
    n = len(spike3_write._pcm(path, r, spike3_write._np()))
    return int(math.ceil(n * 1000.0 / 44100)) if n else 0


#: PAD-2289: in a project made for one run in the emulator, this file says any call of the game may carry its sound
ANY_CALL = ".pad_any_call"
#: 1/3 dB steps under full level: a call quieter than this would hide the sound under the music
NEAR_FULL = 12


def any_call(project, reader, game_raw, prof):
    """PAD-2289: carriers for a title that has none measured, when *project* is a throwaway one
    (:data:`ANY_CALL`), else None. The swap is made as the mode calls the sound and nothing stock is changed, so a
    request the game does play serves for one run: recordings only one request plays, those near full level first
    (:data:`NEAR_FULL`), then mono ones, then the longest."""
    from . import mode_sounds as MS
    if MS.profile_carriers(prof.key) is not None or not os.path.isfile(os.path.join(project, ANY_CALL)):
        return None
    try:
        _path, img, _stock, lists, parts, levels = _carrier_tables(reader, game_raw)
    except ValueError:
        return None                                     # own_sounds says it, with the reason
    heard = {}                                          # record -> how many requests play it
    for sids in lists:
        for idx in {i for s in sids for i in (parts.get(s) or ())}:
            heard[idx] = heard.get(idx, 0) + 1
    calls = []
    for req, sids in enumerate(lists):
        got = list(parts.get(sids[0]) or ()) if req and len(sids) == 1 else []
        if len(got) == 1 and heard[got[0]] == 1 and got[0] < img.count:
            rec = img.records[got[0]]
            calls.append((levels.get(sids[0], 255) > NEAR_FULL, rec.channels != 1, -rec.frames, req))
    return MS.Carriers(key_mask=0, calls=tuple(c[-1] for c in sorted(calls)[:8]), music=(), swap=True)


def carrier_view(reader, game_raw):
    """``(container card path, its ImageSound view, stock_record)`` of the game's sound container: *stock_record*
    (request) is the record a carrier request's first sound id names, or None. Raises ValueError saying why not."""
    return _carrier_tables(reader, game_raw)[:3]


def _carrier_tables(reader, game_raw):
    """:func:`carrier_view`'s, and the tables behind it: each request's sound ids, each sound id's
    records, and each sound id's level."""
    from . import spike3_requests as Q
    from . import spike3_write as W
    from .info import container_counts
    conts = W.project_sound_dirs(reader)
    if not conts:
        raise ValueError("it has no sound container")
    card_path, node = conts[0][0], conts[0][1]
    _hdr, img = W.read_container(reader, node)
    f = _NodeFile(reader, node)
    fragments, _count = container_counts(f.read(0x100))
    try:
        lists = Q.request_table(Q.Program(bytes(game_raw)), fragments)
    except ValueError:
        lists = []
    levels = {}
    parts = Q.sound_parts(f, levels) if lists else {}
    if not lists or not parts:
        raise ValueError("its sound requests could not be read off the game program and %s" % card_path)

    def stock_record(request):
        sids = lists[request] if 0 < request < len(lists) else []
        idx = (parts.get(sids[0]) or [None])[0] if sids else None
        return img.records[idx] if idx is not None and idx < img.count else None
    return card_path, img, stock_record, lists, parts, levels


def own_sounds(project, modes, reader, game_raw, prof, log=None, code=()):
    """PAD-1296: a Spike 3 card's own sounds for *modes*: ``(used, adds)``.

    The sounds :func:`.mode_write.choose_own_sounds` picks (start, shot and music, and the end
    sound: a Spike 3 build always carries it, :func:`.mode_write.end_on_carrier`) each go on the
    card as a record of their own appended to the game's ``image.bin``, keyed beside its carrier's
    record (:func:`.spike3_write.free_key`), and the mode swaps the carrier's key for it while it
    plays (``swap <request> <stock key> <our key>``, the item 163 route; pad_mode_runtime.c's
    lookup hook takes the 64-bit find's key). A carrier is a request of the build the game never
    plays (:data:`.mode_sounds.TITLES_A64`); its stock key is the record its first sound id's
    descriptor names. *used* is the engine's carried list for :func:`.mode_write.plan`
    (``slug``, ``key``, ``request``, ``ms``, ``stock_key``, ``our_key``); *adds* is
    ``{container card path: [NewRecord]}`` for :func:`.spike3_write.plan_sounds`. A sound that
    cannot be carried is left out with its reason in the log; the mode plays the game's own.
    PAD-1295: *code* (``[(slug, spec)]``) adds the code modes' music and calls
    (:func:`.mode_write.choose_code_sounds`, ``call:<cue>`` / ``music:<bed>`` keys), each a
    record of its own on a carrier the same way."""
    log = log or (lambda *a, **k: None)
    from . import spike3_write as W
    wanted = MW.choose_own_sounds(project, modes, (True, ""), end_sound=None, log=log,
                                  carriers=any_call(project, reader, game_raw, prof))
    if code:
        req, beds = MW.own_sounds_taken(wanted)
        wanted = list(wanted) + MW.choose_code_sounds(project, code, (True, ""), prof, taken=req,
                                                      taken_beds=beds, log=log)
    if not wanted:
        return [], {}
    try:
        card_path, img, stock_record = carrier_view(reader, game_raw)
    except ValueError as e:
        log("Modes: the modes' own sounds are not put on this card: %s." % e, "warning")
        return [], {}

    from . import mode_sounds as MS
    seconds = {slug: getattr(spec, "seconds", 0) for slug, spec in modes}
    used, adds, taken, p2s = [], [], [], []
    mine = {}                           # slug -> carriers this mode already took (distinct within one)
    for e in wanted:
        cands = list(e.get("candidates") or [e["request"]])
        cands = [r for r in cands if r not in mine.get(e["slug"], ())] or cands
        rec, req = None, 0
        for r in cands:
            rec = stock_record(int(r))
            if rec is not None:
                req = int(r)
                break
        if rec is None:
            log("Modes: %s's %s is not put on this card: none of %s's carriers (%s) names a "
                "recording of %s." % (e["name"], MW.sound_words(e["key"]), prof.label,
                                      ", ".join(str(r) for r in cands), card_path), "warning")
            continue
        flags, param = W.free_key(img.records, rec.flags_lo, rec.param, taken)
        taken.append((flags, param))
        p2 = W.free_param2(img.records, ("%s|%s|%d" % (e["slug"], e["key"], req)).encode(), p2s)
        p2s.append(p2)
        loop = MS.bed_min_frames(seconds.get(e["slug"], 0), rec.frames) if e.get("music") else 0
        nr = W.NewRecord(e["wav"], rec.channels, flags, param, p2, loop, rec.frames)
        adds.append(nr)
        mine.setdefault(e["slug"], []).append(req)
        u = {"slug": e["slug"], "name": e["name"], "key": e["key"], "request": req,
             "wav": e["wav"], "music": bool(e.get("music")),
             "stock_key": struct.pack("<II", rec.flags_lo, rec.param).hex(),
             "our_key": nr.key.hex(), "idx": img.count + len(adds) - 1}
        if not e.get("music"):
            u["ms"] = _wav_ms(e["wav"], rec.channels)
        used.append(u)
    for u in used:
        log("Modes: %s's own %s rides request %d (its record %d, appended to %s)."
            % (u["name"], MW.sound_words(u["key"]), u["request"], u["idx"], card_path), "info")
    return used, ({card_path: adds} if adds else {})


#: Try it's image.bin patches, in its mode files folder (s3run.sh applies them in the rig slot)
GAMES_PATCH = "games.patch"


def stage_try_it_sounds(reader, mplan, files_dir):
    """PAD-1296: the modes' own sounds of *mplan* for Try it on the Spike 3 rig: each container
    they go into as a patch of the card's own file (:func:`.spike3_write.stage_tail`) in
    ``<files_dir>/games.patch``, with its ``patches`` list (``<path in /games>|<cut>|<head>|<tail>``)
    that s3run.sh builds the slot's file from. Returns the number of containers (0: nothing)."""
    from . import spike3_write as W
    if not mplan.sound_adds:
        return 0
    out = os.path.join(files_dir, GAMES_PATCH)
    os.makedirs(out, exist_ok=True)
    nodes = {p: n for p, n, _f, _s in W.project_sound_dirs(reader)}
    lines = []
    for k, (card_path, adds) in enumerate(sorted(mplan.sound_adds.items())):
        node = nodes.get(card_path)
        if node is None:
            raise MW.ModeWriteError("the card has no %s for the modes' own sounds" % card_path)
        cut, head, tail = W.stage_tail(reader, node, adds, out, "c%d" % k)
        lines.append("%s|%d|%s|%s" % (card_path.lstrip("/"), cut, os.path.basename(head),
                                      os.path.basename(tail)))
    with open(os.path.join(out, "patches"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return len(lines)


def stage_try_it_scenes(mplan, files_dir):
    """PAD-1284: the title's scenes the modes' screens and clips rewrote, and their new files (a
    mode's clip), for Try it on the Spike 3 rig: each staged whole in ``<files_dir>/games.patch``
    and named in its ``patches`` list as ``<path in /games>|whole|<file>|`` (after any sound
    container :func:`stage_try_it_sounds` wrote there), which s3run.sh puts in the slot's /games.
    Returns the number of files (0: nothing). PAD-1324: the game program with MUSIC MODE in its
    menu (:attr:`Spike3ModePlan.program`) goes the same way, over the stock program the card's
    /games/game names (on a card the hook runs it from pad/padmode instead)."""
    jobs = list(mplan.jobs)
    prog = getattr(mplan, "program", "")
    tgt = getattr(mplan, "target", "")
    if prog and tgt:
        rel = tgt[len("/games/"):] if tgt.startswith("/games/") else tgt.lstrip("/")
        jobs.append((rel, prog))
    if not jobs:
        return 0
    out = os.path.join(files_dir, GAMES_PATCH)
    os.makedirs(out, exist_ok=True)
    lines = []
    for k, (rel, src) in enumerate(jobs):
        name = "w%d" % k
        shutil.copyfile(src, os.path.join(out, name))
        if prog and src == prog:
            # PAD-2204: the program runs, and s3run.sh's cp keeps the mode it has here; copyfile gives it none
            # on a Linux disk (a Windows folder shows every file as executable, so it went unseen there)
            os.chmod(os.path.join(out, name), 0o755)
        lines.append("%s|whole|%s|" % (rel.lstrip("/"), name))
    with open(os.path.join(out, "patches"), "a", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return len(lines)


def feed_wanted(project, real_card=True):
    """PAD-1297: ``(address, profile)`` of the score feed (:mod:`.score_feed`) this Spike 3 build
    carries, else ``("", None)``. The feed is the one part of the family a Spike 3 card takes as
    files alone (``scorefeed.cfg`` beside the 64-bit runtime: the tick, the event bus and the
    64-bit scores are all it reads, docs/plans/spike3_modes.md "The family on Spike 3"). Quiet:
    the engine's Write (``_feed_for_build``) has already said why one is left out."""
    from . import score_feed as SF
    url = SF.wanted(project)
    prof = _feed_prof(project, real_card) if url else None
    return (url, prof) if prof is not None else ("", None)


def lights_wanted(project, real_card=True):
    """PAD-2529: ``(settings, profile)`` of the room lights (:mod:`.room_lights`) this Spike 3 build carries, else
    ``(None, None)``: the same file and the same runtime as the score feed, with it or without it."""
    from . import room_lights as RL
    lights = RL.wanted(project)
    prof = _feed_prof(project, real_card) if lights else None
    return (lights, prof) if prof is not None else (None, None)


def speaker_wanted(project, real_card=True):
    """PAD-2799: ``(the name phones list, profile)`` when this Spike 3 card makes the machine a speaker
    (:mod:`.machine_speaker`), else ``("", None)``. Not on Try it's build, as on Spike 2. Quiet: the engine's Write
    (``_speaker_for_build``) has already said why one is left out."""
    from ...core import speaker as SK
    from . import machine_speaker as MSP
    on, name = SK.load(project)
    prof = _feed_prof(project, True) if on and real_card and not SK.name_problem(name) else None
    return (MSP.card_name(project, prof), prof) if prof is not None and not MSP.title_refusal(prof) else ("", None)


def _feed_prof(project, real_card):
    from . import score_feed as SF
    if MW.spike3_host_refusal():
        return None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return None
    prof = SF.project_title(project, probe=True)
    return None if SF.title_refusal(prof) else prof


def coop_wanted(project, real_card=True):
    """PAD-1326: the profile co-op play (:mod:`.coop_play`) goes on in this Spike 3 build, else None: the 64-bit
    runtime follows the game's players through the port's player change, add player and player bytes (a title whose
    port has them: title_refusal), a teammate joining with the right flipper button held. Quiet: the engine's Write
    (``_coop_for_build``) has already said why it is left out."""
    from . import coop_play as CP
    if not CP.load(project) or not MW.preview_on() or MW.spike3_host_refusal():
        return None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return None
    prof = CP.project_title(project, probe=True)
    if prof is None or CP.title_refusal(prof):
        return None
    return prof


def hand_wanted(project, real_card=True):
    """PAD-1326: the profile the handicaps (:mod:`.handicap`) go on in this Spike 3 build, else None: the 64-bit runtime
    answers the game's adjustment getter with the player's level while they are up, each player picking theirs with
    the flippers at their first ball. Quiet: the engine's Write (``_handicap_for_build``) has already said why not."""
    from . import handicap as HC
    if not (HC.load(project) or HC.load_difficulty(project)) or MW.spike3_host_refusal():   # PAD-2061: or the difficulty
        return None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return None
    prof = HC.project_title(project, probe=True)
    if prof is None or HC.title_refusal(prof):
        return None
    return prof                 # PAD-2003: beside co-op too (ELG on the rig: a co-op game of two, each teammate's own pick)


def comp_wanted(project, real_card=True):
    """PAD-1327: the profile of the title Prolonged Competition (:mod:`.prolonged_comp`) goes on in this Spike 3 build,
    else None. ``comp.cfg`` beside the 64-bit runtime: the start menu's sites in the title's Spike 3 port (the entry
    appended by hook_full, the pick played as Standard), the event bus and the game's flags. Quiet: the engine's
    Write (``_comp_for_build``) has already said why it is left out."""
    from . import prolonged_comp as PCo
    if not PCo.load(project) or MW.spike3_host_refusal():
        return None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return None
    prof = PCo.project_title(project, probe=True)
    if PCo.title_refusal(prof):
        return None
    return prof


def wifi_wanted(project, real_card=True):
    """PAD-2143: the profile phone Wi-Fi QR codes (:mod:`.wifi_qr`) go on in this Spike 3 build, else None:
    ``wifiqr.cfg`` beside the 64-bit runtime, which wraps the game's store of a scanned text (``site wifi_qr_store``,
    read off the card's own program by portwifi.lines_a64 when the title's port lacks it). Quiet: the engine's Write
    (``_wifi_qr_for_build``) has already said why it is left out."""
    from . import wifi_qr as WQ
    if not WQ.load(project) or MW.spike3_host_refusal():
        return None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return None
    prof = WQ.project_title(project, probe=True)
    if prof is None or WQ.title_refusal(prof):
        return None
    return prof


def dex_wanted(project, real_card=True):
    """PAD-2177: the profile Pokemon's added species (:mod:`.pokemon_dex`) go on in this Spike 3 build, else None: the
    project's encounters meet a species the game can't catch, and ``dex.cfg`` beside the 64-bit runtime gives it a
    player property of its own (the file is read off the card's own program once it is open). Quiet: the
    Encounters page has already said which species these are."""
    from . import pokemon_dex as PD
    if PD.load(project) is None or MW.spike3_host_refusal():
        return None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return None
    from .clip_variants import project_title
    prof = project_title(project, probe=True)
    if prof is None or getattr(prof, "game_dir", "") not in PD.TITLES:
        return None
    return prof


def records_wanted(project, real_card=True):
    """PAD-1327: ``(records, profile)`` of the owner's records (:mod:`.mode_records`) this Spike 3 build carries, else
    ``([], None)``: ``records.cfg`` beside the 64-bit runtime, filed through the game's own end-of-game high scores
    (the port's challenge_scores, challenge_score_entry, challenge_scores_table and the record's 64-bit layout).
    Quiet: the engine's Write (``_records_for_build``) has already said why they are left out."""
    from . import mode_records as MRec
    recs = MRec.load(project)
    if not recs or not MW.preview_on() or MW.spike3_host_refusal():
        return [], None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return [], None
    prof = MRec.project_title(project, probe=True)
    if prof is None or MRec.title_refusal(prof):
        return [], None
    return recs, prof


def cabs_wanted(project, real_card=True):
    """PAD-1379: ``(shows, profile)`` of the expression light shows (:mod:`.cab_shows`) this Spike 3 build carries,
    else ``([], None)``: ``cabshow.cfg`` beside the 64-bit runtime, each show started by the sound ids that start its
    song (:func:`cab_sids`), over the cabinet lights of the title's port (its ``cablamp`` lines). Quiet: the engine's
    Write (``_cabs_for_build``) has already said why they are left out."""
    from . import cab_shows as CS
    shows = CS.load(project)
    if not shows or MW.spike3_host_refusal():
        return [], None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return [], None
    prof = CS.project_title(project, probe=True)
    if prof is None or CS.title_refusal(prof):
        return [], None
    return shows, prof


def cab_sids(reader, game_dir, game_raw, shows, log=None):
    """PAD-1379: ``{slot: [sid, ...]}`` - the sound ids of this card's game that START each show's song: an idx
    song's by ``image.bin``'s own descriptors, a music bank's song (``music_catNN_NNNN``) by its bank's
    (:func:`.spike3_requests.song_plays`), only the ids the game's request lists name. Read off the games volume
    *reader* (headers, descriptors and directories: never the sound bodies)."""
    from . import cab_shows as CS, sound_modes as SMo, spike3_requests as S3R
    slots = sorted({s["slot"] for s in shows if s.get("slot") is not None})
    if not slots:
        return {}

    def node(name):
        return MW.lookup(reader, "%s/%s" % (game_dir, name) if game_dir else name)
    try:
        img = node("image.bin")
        banks = {}
        for slot in slots:
            if slot < 0:
                nn = (-slot - 1) >> 16
                bn = node("image-sc%02d.bin" % nn)
                if bn is not None:
                    banks[nn] = _NodeFile(reader, bn)
        plays = S3R.song_plays(_NodeFile(reader, img) if img is not None else None, banks)
        from .info import container_counts
        named = set()
        if img is not None:
            fragments = container_counts(_NodeFile(reader, img).read(0x100))[0]
            for sids in S3R.request_table(S3R.Program(game_raw), fragments) or ():
                named.update(sids)
    except Exception as e:                              # noqa: BLE001 - no show starts with its song; said
        if log:
            log("Expression lights: the game's sound tables could not be read (%s): no show starts with its song."
                % e, "warning")
        return {}
    if named:
        plays = {sid: p for sid, p in plays.items() if sid in named}
    keys = {}                                           # PAD-2637: each song's own record key, for its added files
    try:
        from . import spike3_write as W
        views = {}
        for slot in slots:
            nn, rec = SMo.bank_of_key(slot) or (None, slot)
            if nn not in views:
                cont = img if nn is None else node("image-sc%02d.bin" % nn)
                views[nn] = {r["idx"]: r["findkey"] for r in W.record_keys(W.read_container(reader, cont)[1].records)} \
                    if cont is not None else {}
            if rec in views[nn]:
                keys[slot] = {views[nn][rec]}
    except Exception as e:                              # noqa: BLE001 - those shows are left out; said by the plan
        if log:
            log("Expression lights: the songs' records could not be read (%s): a song you added plays its original's "
                "show." % e, "warning")
    return CS.SongIds({slot: CS.sids_for_slot(plays, slot) for slot in slots}, keys)


def attract_wanted(project, real_card=True):
    """PAD-1328: the profile of the title the owner's attract items (:mod:`.attract_items`) go on in this Spike 3
    build, else None: their clips in the title's video bank, ``attract.cfg`` beside the 64-bit runtime (the port's
    attract table, read off the 64-bit sequencer, and a clip route). Quiet: the engine's Write
    (``_attract_for_build``) has already said why they are left out."""
    from . import attract_items as AI, clip_variants as CV
    if AI.load(project).empty() or MW.spike3_host_refusal():
        return None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return None
    prof = CV.project_title(project, probe=True)
    if prof is None or AI.title_refusal(prof):
        return None
    return prof


def access_wanted(project, real_card=True):
    """PAD-1607: ``({"cvd": preset or "", "spoken": bool, "captions": bool,
    "colors": {name: color} or None}, profile)`` of the accessibility options
    (:mod:`.accessibility`) this Spike 3 build carries, else None. The 64-bit runtime recolors the game's RGB inserts
    (the port's ``lamp`` lines), says the scores on a carrier (:func:`spoken_words`) and shows each callout's words
    (PAD-2399). Quiet: the engine's Write
    (``_access_for_build``) has already said why not."""
    from . import accessibility as AC
    from . import handicap as HC
    preset, spoken = AC.load_cvd(project), AC.load_spoken(project)
    captions = AC.load_captions(project)
    colors = AC.load_lamp_colours(project)              # PAD-2635: the project's own lamp colors
    if (not preset and not spoken and not captions and not colors) or MW.spike3_host_refusal():
        return None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return None
    prof = HC.project_title(project, probe=True)
    if prof is None:
        return None
    if preset and AC.title_refusal(prof, "cvd"):
        preset = ""
    if spoken and AC.title_refusal(prof, "spoken"):
        spoken = False
    if captions and AC.title_refusal(prof, "captions"):
        captions = False
    if colors and AC.title_refusal(prof, "colors"):
        colors = {}
    return _access_left({"cvd": preset, "spoken": spoken, "captions": captions, "colors": colors}, prof)


def _access_left(opts, *prof, **off):
    """The accessibility options *opts* with *off* taken out (``spoken=False``), None when none is left; with *prof*
    ``(opts, prof)``."""
    opts = dict(opts, **off)
    if not any(opts.values()):
        return None
    return (opts,) + prof if prof else opts


def caption_rows(project, reader, log, progress=None, cancel=None):
    """PAD-2399: ``{key: (ms, words, when each word is said)}`` of the callouts of this card with words, by the keys the card's own
    ``image.bin`` gives its sounds, so a project extracted before Extract kept them has captions too. ``{}`` with a
    line saying why. A mode's own sound is a record of its own here, so no callout is taken over."""
    from ...core.checksums import read_checksums
    from . import engine, spike3_write as W
    try:
        keys = W.game_sound_keys(reader)
        edits = W._changed_wavs(project, W.GAME_SOUNDS, read_checksums(project))
    except Exception as e:                              # noqa: BLE001 - never fails a build
        log("Captions: left out of this build: the card's sounds could not be read (%s)." % e, "warning")
        return {}
    return engine._captions_rows(project, edits, keys, (), log, card_keys=True, progress=progress, cancel=cancel)


def spoken_words(project, reader, game_raw, prof, log=None, taken_requests=(), adds=None):
    """PAD-1607: the spoken scores' words on a Spike 3 card: ``(speak, adds)``, *speak* the ``sword`` lines' entries
    (:func:`.sound_modes.cfg_text` *speak*: ``{"request", "key", "words": [(word, its record's key, ms)]}``) and
    *adds* ``{container card path: [NewRecord]}`` (after the build's other new records, *adds*), or ``(None, {})``
    with the reason in the log (the card then says no scores). Each word (made in this computer's voice, as on
    Spike 2) is a record of its own appended to the game's ``image.bin``, keyed beside the carrier's record: a
    request of the game's it never plays (:func:`.accessibility.carrier_calls`), not one the modes' own sounds
    took (*taken_requests*). The runtime plays the carrier once per word and its lookup takes the word's record."""
    from . import accessibility as AC
    from . import engine
    from . import spike3_write as W
    log = log or (lambda *a, **k: None)
    wavs = engine._spoken_wavs(project, log)
    if not wavs:
        return None, {}
    try:
        card_path, img, stock_record = carrier_view(reader, game_raw)
    except ValueError as e:
        log("Spoken scores: left out of this build: %s." % e, "warning")
        return None, {}
    taken_r = {int(r) for r in taken_requests}
    req, rec = 0, None
    for r in AC.carrier_calls(prof):
        if r in taken_r:
            continue
        rec = stock_record(r)
        if rec is not None:
            req = r
            break
    if rec is None:
        log("Spoken scores: left out of this build: every sound of %s's the game never plays is taken by a mode's "
            "own sound, or names no recording of %s." % (prof.label, card_path), "warning")
        return None, {}
    before = list((adds or {}).get(card_path) or ())
    taken = [(r.flags_lo, r.param) for r in before]
    p2s = [r.param2 for r in before]
    news, words = [], []
    for k, wav in wavs:
        flags, param = W.free_key(img.records, rec.flags_lo, rec.param, taken)
        taken.append((flags, param))
        p2 = W.free_param2(img.records, ("speak|%d|%s" % (k, AC.WORDS[k])).encode(), p2s)
        p2s.append(p2)
        nr = W.NewRecord(wav, rec.channels, flags, param, p2)
        news.append(nr)
        words.append((int(k), nr.key, int(_wav_ms(wav, rec.channels))))
    first = img.count + len(before)
    log("Spoken scores: %d spoken numbers ride request %d (a sound the game never plays), records %d-%d appended "
        "to %s." % (len(words), req, first, first + len(news) - 1, card_path), "info")
    return ({"request": req, "key": struct.pack("<II", rec.flags_lo, rec.param), "words": words},
            {card_path: news})


def _turns_and_attract(project, music, prof, reader, game_raw, log, adds, mus, taken_requests, only):
    """PAD-2145: ``(sounds.cfg text, adds)`` of the project's sounds in turn, attract flipper sounds and sounds on shots (PAD-2379) on this Spike 3
    card (:mod:`.spike3_sounds`; ``""`` when none goes on, said in the log), *adds* grown by their records."""
    from . import spike3_sounds as S3S
    tl, rnd, used, att, shot = [], [], [], None, None
    adds = dict(adds)
    n_turn = sum(map(len, music.turns.values())) + sum(len(f) for by in music.mode_turns.values()
                                                       for f in by.values())
    if n_turn:
        why = SMo.NO_TITLE if prof is None else SMo.title_refusal(prof, turns=True)
        if why:
            log("Sounds in turn: %d file(s) the game would play in turn are left out of this build: %s."
                % (n_turn, why.rstrip(".")), "warning")
        else:
            if music.mode_turns and mus is None:
                log("Sounds in turn: the music modes' own files in turn are left out of this build: the music modes "
                    "are not on it.", "warning")
                music.mode_turns = {}
            tl, rnd, used, news = S3S.turns(project, music, reader, log, adds=adds,
                                            mswaps=getattr(mus, "mswaps", ()) if mus is not None else ())
            for cp, nw in news.items():
                adds[cp] = list(adds.get(cp) or ()) + list(nw)
            if tl:
                log("Sounds in turn: %d file(s) appended to the game's sounds, each played in its sound's turn (or "
                    "picked at random, where its sound plays them at random)." % len(tl), "info")
    if music.attract:
        why = SMo.NO_TITLE_ATTRACT if prof is None else ""
        if why:
            log("Attract flipper sounds: %d file(s) for the flipper buttons in attract mode are left out of this "
                "build: %s." % (len(music.attract), why.rstrip(".")), "warning")
        else:
            att, a_used, news = S3S.attract(project, music, prof, reader, game_raw, log,
                                            taken_requests=taken_requests, adds=adds)
            used += a_used
            for cp, nw in news.items():
                adds[cp] = list(adds.get(cp) or ()) + list(nw)
    if music.shots:
        why = SMo.NO_TITLE_SHOTS if prof is None else ""
        if why:
            log("Sounds on shots: %d sound(s) on the shots of the game's modes are left out of this build: %s."
                % (len(music.shots), why.rstrip(".")), "warning")
        else:
            shot, s_used, news = S3S.shots(project, music, prof, reader, game_raw, log,
                                           taken_requests=list(taken_requests)
                                           + ([att["request"]] if att is not None else []), adds=adds)
            used += s_used
            for cp, nw in news.items():
                adds[cp] = list(adds.get(cp) or ()) + list(nw)
    if not tl and att is None and shot is None:
        return "", adds
    return S3S.cfg_lines(music, tl, rnd, att, used, only, shots=shot), adds


def variants_wanted(project, real_card=True):
    """PAD-1323: ``(slots, profile)`` of the random clips (:mod:`.clip_variants`) this Spike 3 build carries,
    else ``({}, None)``. The 64-bit runtime hooks the game's ask on the video bank's surface (clip v2: a port
    with surface_find / surface_set_video, and no string_new: it builds the name itself). Quiet: the engine's
    Write (``_variants_for_build``) has already said why they are left out."""
    from . import clip_variants as CV
    slots = CV.load(project) or {rel: [] for rel in CV.theme_clips(project)}    # PAD-2377: the themes' own clips
    if not slots or not CV.enabled() or MW.spike3_host_refusal():
        return {}, None
    if real_card:
        from ...core import ext4_grow
        if not ext4_grow.available()[0]:
            return {}, None
    prof = CV.project_title(project, probe=True)
    if CV.title_refusal(prof):
        return {}, None
    return slots, prof


def _changed_videos(project):
    from . import engine as E
    from ...core.checksums import read_checksums
    return E._changed_videos(project, read_checksums(project))


def screen_times_wanted(project, game_raw, log, real_card=True):
    """PAD-1323: ``(stime lines, profile)`` - the screens of the card's game program *game_raw* (64-bit:
    :func:`.screen_time.screens_a64`) that show one of the project's replaced clips for a fixed time, made to
    last as long as the clip; ``([], None)`` when none. The engine's own reckoning (``_screen_times_from``),
    with its log lines: on Spike 3 the engine leaves the screen times to this build."""
    from . import engine as E
    from . import screen_time as ST
    if not ST.enabled():
        return [], None
    edits = _changed_videos(project)
    if not edits:
        return [], None
    return E._screen_times_from(game_raw, project, edits, False, log,
                                ext4_available=None if real_card else (lambda: (True, "")))


def _menu_prof(project, history_setting, shared_cfg="", boot_cfg="", practice=None, quiet_setting=0, smenu=False, play_setting=0,
               race_setting=0):
    """PAD-2141: the title a plan carrying only service menu rows names (GAME HISTORY, QUIET HOURS, PLAY TIMES,
    RACE YOUR BEST, the shared MORE SETTINGS rows or the BOOT MENU rows alone), else None."""
    if not (history_setting or shared_cfg or boot_cfg or practice or quiet_setting or play_setting or race_setting or smenu):
        return None
    from .clip_variants import project_title
    return project_title(project, probe=True)


class _Placed:
    """PAD-2371: an operator menu row spike3_menu placed, as the engine's menu jobs look to :func:`_start_menu_files`."""

    ok, placeholder = True, False

    def __init__(self, key, live, log):
        self.KEY, self.log = key, log
        self.setting = type("_Row", (), {"live": live})()


def _start_menu_due(project, port_text, practice, start_rows, coop, log):
    """PAD-2371: whether the card carries a start menu of the project's: PRACTICE MODE, the map, the countdown or their
    rows, as far as the card's port can carry them. The rest is said in the log."""
    from . import engine as E
    from . import start_menu as SMn
    for line in SMn.left_out(project, port_text):
        log("Start menu: " + line, "warning")
    can, want = SMn.port_can(port_text), SMn.asked(project)
    return bool(practice or start_rows or (can["countdown"] and want["countdown"])
                or (can["menu"] and (want["menu"] or (coop and E._map_has_coop_games(project)))))


def _start_menu_files(project, work, practice, start_rows, port, game_raw, only, coop, log):
    """PAD-2371: ``(modeselect.cfg, startmenu.cfg)`` in *work*, by the engine's own Spike 2 builders (the map, the
    names, Flipper Techniques, the co-op games and the countdown), each "" when there is nothing for it. *practice*
    and *start_rows* hold the placed rows' live values by key, *only* says the card has no modes and no co-op."""
    from . import engine as E
    from . import menu_settings as MS
    from . import mode_select as MSel
    from . import start_menu as SMn
    try:
        with open(port, encoding="utf-8", errors="replace") as f:
            can = SMn.port_can(f.read())
    except (OSError, TypeError):
        can = SMn.port_can("")
    os.makedirs(work, exist_ok=True)
    menu = None
    if practice and can["modes"]:
        menu = _Placed(MSel.KEY, practice[MS.MODE_SELECT], log)
    elif can["menu"] and ((coop and E._map_has_coop_games(project)) or E._own_menu_changed(project)):
        menu = E._NoPracticeMenu(log)
    msel = ""
    if menu is not None:
        save, idle = (_Placed(k, practice[k], log) if practice.get(k) else None
                      for k in (MS.PRACTICE_SAVE, MS.PRACTICE_IDLE))
        msel = E._mode_select_cfg(menu, work, port, only=only, game_elf=game_raw,
                                  text_edits=E._changed_radium_text(project), save_menu=save, idle_menu=idle,
                                  project=project)
    start = E._start_menu_cfg(project, [_Placed(k, v, log) for k, v in (start_rows or {}).items()], work, only=only)
    return msel, start


def _history_cfg(work, setting):
    from . import game_history as GH
    os.makedirs(work, exist_ok=True)
    path = os.path.join(work, GH.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(GH.cfg_text(setting))
    return path


def _quiet_cfg(work, setting, project, program, only):
    """PAD-2415: ``quiet.cfg`` in *work* for the QUIET HOURS value at *setting*, its addresses from *program*, the game
    program the machine runs; *only*: the card has no mode, so it keeps Insider Connected (as on Spike 2)."""
    from ...core import quiet_hours as Q
    from . import quiet_hours as QH
    text = QH.cfg_text_wide(setting, Q.load(project), QH.facts_wide(program))
    os.makedirs(work, exist_ok=True)
    path = os.path.join(work, QH.CFG_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + ("only\n" if only else ""))
    return path


def plan(project, reader, scratch, log=None, real_card=True, sound_ok=(True, ""), coop_setting=0, coop_ok=True,
         hand_setting=0, saved_setting=0, cvd_setting=0, spk_setting=0, diff_setting=0, coop_rows=None,
         comp_setting=0, video_setting=0, history_setting=0, shared_cfg="", boot_cfg="", practice=None,
         online_setting=0, scene_sets=None, image_setting=0, theme_setting=0, scene_helps=(), battle_rows=None, cap_setting=0,
         look_settings=None, quiet_setting=0, start_rows=None, play_setting=0, race_setting=0,
         progress=None, cancel=None):
    """The project's modes for the Spike 3 games volume *reader*, built into *scratch*, or
    None when it has none this card can carry (each reason said in the log, as a Spike 2
    Write leaves modes out: the rest of the project is still written). Raises
    :class:`.mode_write.ModeWriteError` for a mode that cannot be built (the Write stops,
    as on Spike 2). *real_card* False is Try it's build for the emulator: nothing is
    written into a card, and a port derived on this PC that never ran may run there.
    PAD-1297: the project's score feed (:func:`feed_wanted`) goes with them, or alone on a
    card with no modes (the runtime then arms it and nothing else: ``only`` in its file).
    PAD-1323: so do the random clips (:func:`variants_wanted`: their clips into the video bank,
    ``clips.cfg`` beside the runtime) and the screen times (:func:`screen_times_wanted`: ``stime``
    lines in it). PAD-1324: so do the music modes (:mod:`.spike3_music`: their files appended to
    image.bin, ``sounds.cfg`` beside the runtime, and ``game.pad``, the program with MUSIC MODE in
    its operator menu, which the hook runs in the stock one's place).
    PAD-1326: so does co-op play (:func:`coop_wanted`: ``coop.cfg``), *coop_setting* the CO-OP
    PLAY row's live value at the program's own address (spike3_menu placed it; 0: always on), *coop_ok* False
    when the project asked for the row and the card could not take it (then no co-op, as on Spike 2). So do the
    handicaps (:func:`hand_wanted`: ``handicap.cfg``), *hand_setting* the HANDICAP row's live value (0: always on).
    With the music modes the machine runs their program, so both values are read off it.
    PAD-1327: and Prolonged Competition (:func:`comp_wanted`: ``comp.cfg``, its flag
    and captions read off the card's own program).
    PAD-1607: and the accessibility options (:func:`access_wanted`: ``access.cfg``; the spoken scores' words appended
    to image.bin, their ``sword`` lines in ``sounds.cfg``: :func:`spoken_words`), *cvd_setting* / *spk_setting* the
    COLOR BLIND and SPOKEN SCORES rows' live values (spike3_menu placed them; 0: no row).
    PAD-2144: and the image sets (*scene_sets*, the engine's :func:`.engine.spike3_scene_sets`: each theme's scene
    files; ``scenes.cfg`` and the files beside the runtime, :func:`.scene_variants.stage`), *image_setting* the
    IMAGE SET row's live value. PAD-2377: *theme_setting* the THEMES row's: with it a theme's video look, music mode and own
    clips go on too. On a card image with neither row they stay off it (nothing could pick a theme)."""
    log = log or (lambda *a, **k: None)
    from . import spike3_music as S3MU
    music, music_prof = S3MU.wanted(project, real_card=real_card)
    for _line in S3MU.left_out_lines(project):
        log(_line, "warning")
    feed, feed_prof = feed_wanted(project, real_card=real_card)
    lights, lights_prof = lights_wanted(project, real_card=real_card)      # PAD-2529
    speaker, speaker_prof = speaker_wanted(project, real_card=real_card)    # PAD-2799
    feed_prof = feed_prof or lights_prof
    coop_prof = coop_wanted(project, real_card=real_card) if coop_ok else None
    hand_prof = hand_wanted(project, real_card=real_card)
    slots, var_prof = variants_wanted(project, real_card=real_card)
    comp_prof = comp_wanted(project, real_card=real_card)
    wqr_prof = wifi_wanted(project, real_card=real_card)                   # PAD-2143
    from . import ic_notice as ICN
    icn_prof = ICN.offline_prof(project, ext4_available=None if real_card else lambda: (True, ""),
                                spike3=True)                               # PAD-2389
    dex_prof = dex_wanted(project, real_card=real_card)                    # PAD-2177
    if dex_prof is None:
        from . import pokemon_dex as PD
        _pools = PD.load(project)
        if _pools and not PD.fits(_pools):
            log("Encounters: more rows than the game's own %d, and this card can't carry the mode software that "
                "holds them, so the game keeps its own encounters." % PD.TOTAL_ROWS, "warning")
    recs, recs_prof = records_wanted(project, real_card=real_card)       # PAD-1327
    att_prof = attract_wanted(project, real_card=real_card)              # PAD-1328
    cabs, cabs_prof = cabs_wanted(project, real_card=real_card)          # PAD-1379
    from . import accessibility as AC
    acc_opts, acc_prof = access_wanted(project, real_card=real_card) or (None, None)   # PAD-1607
    if acc_opts is not None and acc_opts["spoken"] and real_card and not spk_setting:
        # never on without the operator's say, as on Spike 2: no SPOKEN SCORES row (spike3_menu said why), no scores
        acc_opts = _access_left(acc_opts, spoken=False)
    cap_rows = {}                                                          # PAD-2399
    if acc_opts is not None and acc_opts.get("captions"):
        if not real_card or cap_setting:                                   # no CAPTIONS row, no captions
            cap_rows = caption_rows(project, reader, log, cancel=cancel, progress=progress and (
                lambda n, of: progress(97, 100, "Timing the captions' words (%d of %d)..." % (n, of))))
        if not cap_rows:
            cap_rows, acc_opts = {}, _access_left(acc_opts, captions=False)
    # PAD-2144; PAD-2377: a theme may hold only a video look, music or clips
    scn = scene_sets if scene_sets and any(scene_sets.get(k) for k in ("scenes", "video", "music", "clips")) else None
    if scn is not None and real_card and not image_setting and not theme_setting:
        scn = None                                  # neither row: spike3_menu has said why
        log("Themes: neither THEMES nor IMAGE SET is in the operator menu, so the themes are left out of this card.",
            "warning")
    from . import screen_time as ST
    stime_maybe = ST.enabled() and bool(_changed_videos(project))
    from . import engine as E, start_menu as SMn
    # PAD-2371: the start menu as the project lays it out; what the card's port can carry is settled once it is read
    _ask = SMn.asked(project)
    smenu = bool(practice or start_rows or _ask["menu"] or _ask["countdown"]
                 or (coop_prof is not None and E._map_has_coop_games(project)))
    modes, code = [], []
    if not MW.preview_on():
        off = MW.preview_left_out(project)
        if off:
            log(off, "warning")
    else:
        modes = MW.project_modes(project)
        code = MW.code_mode_list(project)        # PAD-1295: compiled for the card's 64-bit ARM
    if (not modes and not code and not feed and not speaker and not lights and not slots and not stime_maybe and music is None and coop_prof is None
            and hand_prof is None and comp_prof is None and not recs and att_prof is None
            and not cabs and acc_opts is None and not history_setting and not shared_cfg and not boot_cfg and not practice
            and not quiet_setting and not play_setting and not race_setting and not smenu
            and wqr_prof is None and dex_prof is None and scn is None and icn_prof is None):    # PAD-2141: GAME HISTORY alone too
        return None

    def left(why):
        log("Modes: the project's %d mode(s) are left out of this build: %s."
            % (len(modes) + len(code), why.rstrip(".")), "warning")
        return [], []
    if (modes or code) and real_card:
        ok, why = MW.gate(dest_is_device=False)
        if not ok:
            modes, code = left(why)
    if modes or code:
        why = MW.card_refusal(project, real_card=real_card)
        if why:
            modes, code = left(why)
    if (not modes and not code and not feed and not speaker and not lights and not slots and not stime_maybe and music is None and coop_prof is None
            and hand_prof is None and comp_prof is None and not recs and att_prof is None
            and not cabs and acc_opts is None and not history_setting and not shared_cfg and not boot_cfg and not practice
            and not quiet_setting and not play_setting and not race_setting and not smenu
            and wqr_prof is None and dex_prof is None and scn is None and icn_prof is None):    # PAD-2141: GAME HISTORY alone too
        return None
    state, target = card_state(reader)
    if state == "multiboot":
        if modes or code:
            left(MULTIBOOT_WORDS)
        if feed:
            log("Score feed: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the score feed goes on").replace("they were", "it was"), "warning")
        if speaker:
            log("Speaker: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the speaker goes on").replace("they were", "it was"), "warning")
        if lights:
            log("Room lights: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the room lights go on"), "warning")
        if slots:
            log("Random clips: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "random clips go on"), "warning")
        if music is not None:
            log("Music modes: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "music modes go on"), "warning")
        if coop_prof is not None:                   # PAD-1326
            log("Co-op play: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "co-op play goes on").replace("they were", "it was"), "warning")
        if hand_prof is not None:
            log("Handicaps: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the handicaps go on"), "warning")
        if comp_prof is not None:
            log("Prolonged Competition: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "Prolonged Competition goes on").replace("they were", "it was"), "warning")
        if recs:
            log("Records on the high scores: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "records go on"), "warning")
        if att_prof is not None:                    # PAD-1328
            log("Attract items: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "attract items go on"), "warning")
        if cabs:                                    # PAD-1379
            log("Expression lights: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the light shows go on"), "warning")
        if acc_opts is not None:                    # PAD-1607
            log("Accessibility: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the accessibility options go on"), "warning")
        if dex_prof is not None:                    # PAD-2177
            log("Pokemon species: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the added species go on"), "warning")
        if wqr_prof is not None:                    # PAD-2143
            log("Phone Wi-Fi QR codes: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "phone Wi-Fi QR codes go on"), "warning")
        if icn_prof is not None:                    # PAD-2389
            log("Offline Insider's power-up notice: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the notice goes on").replace("they were", "it was"), "warning")
        if smenu:                                   # PAD-2371
            log("Start menu: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the start menu goes on").replace("they were", "it was"), "warning")
        if scn is not None:                         # PAD-2144
            log("Image sets: left out of this build: %s." % MULTIBOOT_WORDS.replace(
                "modes go on", "the themes go on"), "warning")
        return None
    fw = game_program(reader, target) if target else None
    if fw is None:
        raise MW.ModeWriteError("the card's game program was not found (/games/game names %s)"
                                % (target or "nothing"))
    game_raw = bytes(reader.read_file_bytes(fw))
    if smenu:
        from . import spike3_menu
        smenu = _start_menu_due(project, spike3_menu._port_text(project, game_raw), practice, start_rows,
                                coop_prof is not None, log)
    stime, stime_prof = (screen_times_wanted(project, game_raw, log, real_card=real_card) if stime_maybe
                         else ([], None))
    if (not modes and not code and not feed and not speaker and not lights and not slots and not stime and music is None and coop_prof is None
            and hand_prof is None and comp_prof is None and not recs and att_prof is None
            and not cabs and acc_opts is None and not history_setting and not shared_cfg and not boot_cfg and not practice
            and not quiet_setting and not play_setting and not race_setting and not smenu
            and wqr_prof is None and dex_prof is None and scn is None and icn_prof is None):
        return None
    dex_text = ""
    if dex_prof is not None:                        # PAD-2177: read off the card's own program
        from . import pokemon_dex as PD
        try:
            dd = PD.Dex(game_raw)
            dd.add_species(PD.load_new(project))      # phase 3: the species the card adds
            dex_text = dd.dex_cfg(PD.current(project, dd))
        except PD.DexError as e:
            log("Pokemon species: left out of this build: %s." % e, "warning")
        if not dex_text:
            dex_prof = None
    used, adds = [], {}
    hud, bank = b"", b""
    if modes or code:
        log("Found %d mode(s) to write: %s." % (len(modes) + len(code), ", ".join(
            [s.name for _g, s in modes] + ["%s (code mode)" % c.name for _s, c in code])), "info")
        _card, prof = MP.project_profile(project, probe=True)
        if prof is None and code:
            from . import code_modes as CM
            prof = CM.profile_for(project, code)
        hud_rel, bank_rel = MW.scene_rels(prof) if prof is not None else ("", "")

        def scene(rel):
            node = MW.lookup(reader, rel) if rel else None
            return bytes(reader.read_file_bytes(node)) if node is not None else b""
        hud, bank = scene(hud_rel), scene(bank_rel)
        if prof is not None and sound_ok[0]:
            used, adds = own_sounds(project, modes, reader, game_raw, prof, log, code=code)
        elif prof is not None:
            MW.choose_own_sounds(project, modes, sound_ok, log=log)   # says they are left out, and why
            if code:
                MW.choose_code_sounds(project, code, sound_ok, prof, log=log)
    if (slots or att_prof is not None) and not bank:
        # PAD-1323: the random clips go into the title's video bank (the modes' bank when it has them); PAD-1328:
        # so do the attract items' clips
        _vbank = MW.scene_rels(var_prof or att_prof)[1]
        node = MW.lookup(reader, _vbank) if _vbank else None
        bank = bytes(reader.read_file_bytes(node)) if node is not None else b""

    speak = None                                    # PAD-1607: the spoken scores' words, after the modes' own sounds
    if acc_opts is not None and acc_opts["spoken"]:
        speak, w_adds = spoken_words(project, reader, game_raw, acc_prof, log,
                                     taken_requests=[u["request"] for u in used], adds=adds)
        if speak is None:
            acc_opts = _access_left(acc_opts, spoken=False)
        else:
            adds = dict(adds)
            for cp, news in w_adds.items():
                adds[cp] = list(adds.get(cp) or ()) + list(news)

    mus, mus_cfg, mus_prog = None, "", ""
    if music is not None and music.swaps:               # PAD-2145: turns or attract alone take no menu row
        try:
            mus = S3MU.plan(project, music, music_prof, reader, game_raw, log, only=not (modes or code),
                            adds=adds)
        except S3MU.Spike3MusicError as e:
            log("Music modes: left out of this build: %s." % str(e).rstrip("."), "warning")
        if mus is not None:
            mdir = os.path.join(scratch, "music")
            os.makedirs(mdir, exist_ok=True)
            mus_cfg = os.path.join(mdir, "sounds.cfg")
            with open(mus_cfg, "w", encoding="utf-8", newline="\n") as f:
                f.write(mus.cfg)
            mus_prog = os.path.join(mdir, S3MU.PROGRAM_NAME)
            with open(mus_prog, "wb") as f:
                f.write(mus.program)
            if (coop_prof is not None or hand_prof is not None or saved_setting or cvd_setting
                    or spk_setting or cap_setting or coop_rows or comp_setting or video_setting or history_setting
                    or shared_cfg or boot_cfg or practice or start_rows or online_setting or scn is not None
                    or battle_rows or quiet_setting or play_setting or race_setting):                                   # PAD-2141, PAD-2251, PAD-2415
                # PAD-1326: the machine runs the music modes' program, MUSIC MODE grown first and then the rows
                # of spike3_menu.rows_wanted: CO-OP PLAY's and HANDICAP's live values are read off that same grow
                # (PAD-1607: and COLOR BLIND's and SPOKEN SCORES')
                from . import menu_settings as MS, spike3_menu
                _g, _placed, _r = spike3_menu.grow(game_raw, [(MS.MUSIC_MODE, music.count, music.menu_names())]
                                                   + [r for r in spike3_menu.rows_wanted(project, game_raw)
                                                      if r[0] not in (MS.IMAGE_SET, MS.THEMES) or scn is not None]
                                                   + S3MU.gain_rows(project, music))     # PAD-1909
                live = {st.key: st.live for st in _placed}
                if coop_prof is not None and coop_setting:
                    coop_setting = live.get(MS.COOP_PLAY, 0)
                    if not coop_setting:
                        log("Co-op play: left out of this build: the game's operator menu has no room for CO-OP PLAY "
                            "beside MUSIC MODE.", "warning")
                        coop_prof = None
                if hand_prof is not None and hand_setting:
                    hand_setting = live.get(MS.HANDICAP, 0)    # none: the handicaps always on, as on Spike 2
                if hand_prof is not None and diff_setting:
                    diff_setting = live.get(MS.DIFFICULTY, 0)  # PAD-2061: none, no presets
                if saved_setting:
                    saved_setting = live.get(MS.SAVED_PROGRESS, 0)   # PAD-1402: the same grow's row
                if cvd_setting:
                    cvd_setting = live.get(MS.COLOUR_BLIND, 0)       # none: the preset always on, as on Spike 2
                if coop_rows:                                  # PAD-2141: the co-op rows, the same grow's
                    coop_rows = {k: live[k] for k in coop_rows if live.get(k)}
                if comp_setting:
                    comp_setting = live.get(MS.PROLONGED_COMP, 0)
                if video_setting:
                    video_setting = live.get(MS.VIDEO_MODES, 0)
                if history_setting:
                    history_setting = live.get(MS.GAME_HISTORY, 0)
                if quiet_setting:                              # PAD-2415
                    quiet_setting = live.get(MS.QUIET_HOURS, 0)
                if play_setting:                               # PAD-2470
                    play_setting = live.get(MS.PLAY_TIMES, 0)
                if race_setting:                               # PAD-2531
                    race_setting = live.get(MS.RACE_BEST, 0)
                if shared_cfg:                                 # PAD-2141: the shared rows of the program that runs
                    shared_cfg = MS.shared_cfg_text(_placed)
                if boot_cfg:
                    boot_cfg = spike3_menu.boot_cfg_text(_placed)
                if battle_rows:                                # PAD-2251: the battle's rows, the same grow's
                    battle_rows = {k: live[k] for k in battle_rows if live.get(k)}
                if practice:                                   # PAD-2141: PRACTICE MODE's rows, the same grow's
                    practice = {k: live[k] for k in practice if live.get(k)}
                    if not practice.get(MS.MODE_SELECT):
                        practice = {}
                if start_rows:                                 # PAD-2371: the same grow's
                    start_rows = {k: live[k] for k in start_rows if live.get(k)}
                if scn is not None and (image_setting or theme_setting):    # PAD-2144, PAD-2377: the same grow's
                    image_setting = live.get(MS.IMAGE_SET, 0)
                    theme_setting = live.get(MS.THEMES, 0)
                    scene_helps = _placed                   # PAD-2846: that grow's help lines too
                    if not image_setting and not theme_setting:
                        log("Themes: left out of this build: the game's operator menu has no room for THEMES or IMAGE "
                            "SET beside MUSIC MODE.", "warning")
                        scn = None
                if online_setting:
                    online_setting = live.get(MS.ONLINE_COOP, 0)     # PAD-2142: none, online co-op with no switch
                if spk_setting:
                    spk_setting = live.get(MS.SPOKEN_SCORES, 0)
                    if not spk_setting and speak is not None:
                        log("Spoken scores: left out of this build: the game's operator menu has no room for SPOKEN "
                            "SCORES beside MUSIC MODE.", "warning")
                        speak = None
                        acc_opts = _access_left(acc_opts, spoken=False)
                if cap_setting:                                # PAD-2399
                    cap_setting = live.get(MS.CAPTIONS, 0)
                    if not cap_setting and cap_rows:
                        log("Captions: left out of this build: the game's operator menu has no room for CAPTIONS "
                            "beside MUSIC MODE.", "warning")
                        cap_rows, acc_opts = {}, _access_left(acc_opts, captions=False)
                    had = look_settings or {}                  # PAD-2410: one with no row keeps the project's choice
                    look_settings = spike3_menu.look_live(live.get)
                    if cap_rows:
                        spike3_menu.looks_left([AC.CAPTION_LOOK[k]["key"] for k in had if k not in look_settings], log)
            adds = dict(adds)
            for cp, news in mus.news.items():
                adds[cp] = list(adds.get(cp) or ()) + list(news)
    extra_cfg = ""                                  # PAD-2145: sounds in turn and the attract flipper sounds
    if music is not None and (music.turns or music.mode_turns or music.attract or music.shots):
        extra_cfg, adds = _turns_and_attract(project, music, music_prof, reader, game_raw, log, adds, mus,
                                             [u["request"] for u in used]
                                             + ([speak["request"]] if speak is not None else []),
                                             only=not (modes or code) and mus is None)
    scenes_staged, scenes_prof = ("", []), None
    if scn is not None:                             # PAD-2144: each theme's scene files and scenes.cfg
        from . import picture_settings as PS
        from . import scene_variants as SV
        scenes_prof = PS.project_title(project, probe=True)
        scenes_staged = SV.stage(
            project, scn, game_raw,
            lambda rel: (lambda n: bytes(reader.read_file_bytes(n)) if n is not None else None)(MW.lookup(reader, rel)),
            os.path.join(scratch, "scenes"), live=image_setting, theme=theme_setting,
            only=not (modes or code), log=log, arch="a64", helps=scene_helps)
    if (not modes and not code and not feed and not speaker and not lights and not slots and not stime and mus is None and coop_prof is None
            and hand_prof is None and comp_prof is None and not recs and att_prof is None
            and not cabs and acc_opts is None and not history_setting and not shared_cfg and not boot_cfg and not practice
            and not quiet_setting and not play_setting and not race_setting and not smenu
            and wqr_prof is None and dex_prof is None and icn_prof is None and not extra_cfg and not scenes_staged[0]):
        # PAD-1326: co-op or handicaps alone; PAD-1327: or Competition; PAD-2141; PAD-2145: or turns/attract;
        # PAD-2144: or the image sets
        return None
    if extra_cfg and mus is not None:               # PAD-2145: after the music modes' own lines
        with open(mus_cfg, "a", encoding="utf-8", newline="\n") as f:
            f.write("".join(l + "\n" for l in extra_cfg.rstrip("\n").split("\n")[1:] if l != "only"))
    elif extra_cfg:
        sdir = os.path.join(scratch, "sounds")
        os.makedirs(sdir, exist_ok=True)
        mus_cfg = os.path.join(sdir, SMo.CFG_NAME)
        if speak is not None:                       # the spoken scores' words in the same file
            extra_cfg += SMo.cfg_text(0, 0, [], False, speak=speak).split("\n", 1)[1]
        with open(mus_cfg, "w", encoding="utf-8", newline="\n") as f:
            f.write(extra_cfg)

    words_cfg = ""
    if speak is not None and extra_cfg and mus is None:
        pass                                        # PAD-2145: already in the sounds in turn's file
    elif speak is not None:                         # PAD-1607: the words' sword lines, in the music modes' file or own
        if mus is not None:
            with open(mus_cfg, "a", encoding="utf-8", newline="\n") as f:
                f.write(SMo.cfg_text(0, 0, [], False, speak=speak).split("\n", 1)[1])
        else:
            adir = os.path.join(scratch, "access")
            os.makedirs(adir, exist_ok=True)
            words_cfg = os.path.join(adir, SMo.CFG_NAME)
            with open(words_cfg, "w", encoding="utf-8", newline="\n") as f:
                f.write(SMo.cfg_text(0, 0, [], not (modes or code), speak=speak))
    access = ({"cvd": acc_opts["cvd"], "cvd_setting": cvd_setting if acc_opts["cvd"] else 0,
               "colors": acc_opts.get("colors") or {},                                                # PAD-2635
               "spoken": bool(acc_opts["spoken"]), "spoken_setting": spk_setting if acc_opts["spoken"] else 0,
               "captions": cap_rows, "captions_setting": cap_setting if cap_rows else 0,      # PAD-2399
               "caption_look": AC.caption_look(project) if cap_rows else None,                  # PAD-2410
               "look_settings": look_settings if cap_rows else None}
              if acc_opts is not None else None)

    def read_card(rel):
        node = MW.lookup(reader, rel)
        return bytes(reader.read_file_bytes(node)) if node is not None else None

    def scan_card(names):
        return MW.CV_scene_counts(reader, var_prof.game_dir, names) if var_prof is not None else {}
    from . import split_battle as SB                # PAD-2251: the battle's rows' cfg files
    result = MW.plan(project, hud, bank, game_raw,
                     os.path.join(scratch, "modes"), sound_ok=(False, "a Spike 3 card"), log=log,
                     end_sound=None, own_sounds=used, code_ok=True, arch="a64",
                     modes_on=bool(modes or code), score_feed=feed, score_feed_prof=feed_prof, room_lights=lights,
                     speaker=speaker, speaker_prof=speaker_prof,                      # PAD-2799
                     online_setting=online_setting,                                   # PAD-2142
                     variants=bool(slots), variants_prof=var_prof,
                     screen_times=stime, screen_prof=stime_prof,
                     sound_modes=mus_cfg, sound_modes_prof=music_prof if mus is not None or extra_cfg else None,
                     coop=coop_prof is not None, coop_prof=coop_prof, coop_setting=coop_setting,   # PAD-1326
                     handicap=hand_prof is not None, handicap_prof=hand_prof, handicap_setting=hand_setting,
                     difficulty_setting=diff_setting,                                 # PAD-2061
                     comp=comp_prof is not None, comp_prof=comp_prof,
                     records=recs or None, records_prof=recs_prof,                   # PAD-1327
                     saved=bool(SP.wanted(project, list(modes) + list(code))), saved_setting=saved_setting,   # PAD-1402
                     attract=att_prof is not None, attract_prof=att_prof,             # PAD-1328
                     cabs=cabs or None, cabs_prof=cabs_prof,                          # PAD-1379
                     cabs_sids=cab_sids(reader, os.path.dirname(target), game_raw, cabs, log) if cabs else None,
                     access=access, access_prof=acc_prof,                            # PAD-1607
                     coop_rows=coop_rows or None, comp_setting=comp_setting,          # PAD-2141
                     video_setting=video_setting,
                     menu_prof=_menu_prof(project, history_setting, shared_cfg, boot_cfg, practice, quiet_setting, smenu,
                                          play_setting, race_setting),
                     wifi_qr=wqr_prof is not None, wifi_qr_prof=wqr_prof,             # PAD-2143
                     offline=icn_prof is not None, offline_prof=icn_prof,             # PAD-2389
                     dex=dex_text, dex_prof=dex_prof,                                 # PAD-2177
                     battle_idle_setting=(battle_rows or {}).get(SB.IDLE_KEY, 0),      # PAD-2251
                     battle_row_settings={k: v for k, v in (battle_rows or {}).items() if k in SB.ROW_KEYS},
                     scenes=scenes_staged if scenes_staged[0] else None, scenes_prof=scenes_prof,   # PAD-2144
                     read_card=read_card, scan_card=scan_card)
    if result is None:
        return None
    if history_setting:                             # PAD-2141: history.cfg, GAME HISTORY for the runtime
        result.history_file = _history_cfg(os.path.join(scratch, "history"), history_setting)
        result.lines.append("game history: the service menu's GAME HISTORY (Off, On, Clear) reaches the game recorder")
    if quiet_setting:                               # PAD-2415: quiet.cfg, QUIET HOURS for the runtime
        from ...core import quiet_hours as Q
        result.quiet_file = _quiet_cfg(os.path.join(scratch, "quiet"), quiet_setting, project,
                                       mus.program if mus is not None else game_raw, not (modes or code))
        result.lines.append("quiet hours: %(start)s to %(end)s, volume %(volume)d of 63 or lower, when the service "
                            "menu's QUIET HOURS is On" % Q.load(project))
    if play_setting:                                # PAD-2470: playtimes.cfg, PLAY TIMES for the runtime
        from ...core import play_times as P
        from . import play_times as PT
        spec = P.load(project)
        result.playtimes_file, result.playtimes_gfx = PT.write(
            os.path.join(scratch, "playtimes"), play_setting, spec,
            PT.facts(mus.program if mus is not None else game_raw), only=not (modes or code))
        result.lines.append("play times: %s to %s%s, a game outside them needs the PIN, when the service menu's PLAY "
                            "TIMES is On" % (spec["open"], spec["close"],
                                             ", %d minutes a day" % spec["minutes"] if spec["minutes"] else ""))
    if race_setting:                                # PAD-2531: race.cfg, RACE YOUR BEST for the runtime
        from . import race_best as RB, score_feed as SF
        try:
            result.race_file = RB.write(os.path.join(scratch, "race"), race_setting,
                                        *RB.facts(game_raw, SF.project_title(project, probe=True)),
                                        only=not (modes or code))
            result.lines.append("race your best: each game is compared with the machine's best one, when the service "
                                "menu's RACE YOUR BEST is On")
        except (RuntimeError, ValueError) as e:
            result.lines.append("race your best: left out, so the RACE YOUR BEST row does nothing on this card (%s)" % e)
    if smenu:                                       # PAD-2141, PAD-2371: modeselect.cfg and startmenu.cfg
        result.modeselect_file, result.startmenu_file = _start_menu_files(
            project, os.path.join(scratch, "startmenu"), practice, start_rows, result.port, game_raw,
            not (modes or code) and coop_prof is None, coop_prof is not None, log)
        if result.modeselect_file and practice:
            result.lines.append("practice mode: the start menu can begin the game's own modes")
        if result.modeselect_file or result.startmenu_file:
            result.lines.append("start menu: the card carries the Start Menu tab's menu"
                                if result.modeselect_file else "start menu: the card carries the Start Menu tab's "
                                "settings")
    if shared_cfg:                                  # PAD-2141: settings.cfg, the shared MORE SETTINGS rows
        from . import menu_settings as MS
        sdir = os.path.join(scratch, "settings")
        os.makedirs(sdir, exist_ok=True)
        result.settings_file = os.path.join(sdir, MS.SHARED_CFG)
        with open(result.settings_file, "w", encoding="utf-8", newline="\n") as f:
            f.write(shared_cfg)
        result.lines.append("more settings: the service menu's MORE SETTINGS row picks what the row under it sets")
    if boot_cfg:                                    # PAD-2141: padmenu.cfg, BOOT MENU / BOOT MENU TIMER for padmenu.so
        from . import boot_flip as BF
        bdir = os.path.join(scratch, "bootmenu")
        os.makedirs(bdir, exist_ok=True)
        result.flip_file = os.path.join(bdir, BF.CFG_NAME)
        with open(result.flip_file, "w", encoding="utf-8", newline="\n") as f:
            f.write(boot_cfg)
        result.lines.append("boot menu: a multi-boot card's BOOT MENU rows set its boot menu (the card's menu_rows=on)")
    if words_cfg:                                   # PAD-1607: the words alone (no music modes): their sounds.cfg
        result.sounds_file = words_cfg
    payload = MW.p2_payload(result, os.path.join(scratch, "modes", "padmode"), project=project,
                            arch="a64")
    names = (list(getattr(result, "mode_names", None) or [s.name for _g, s in modes])
             if modes or code else [])
    # describe() names Spike 2's place for the mode files; this card's is the games partition
    lines = [l.replace("on the system partition", "in /games/" + MODE_DIR)
             for l in result.lines]
    lines = [l for l in lines if not l.startswith("speaker: ")]     # PAD-2799: _speaker_for_build has said it
    lines = [("Score feed: " + l[len("score feed: "):]) if l.startswith("score feed: ") else l
             for l in lines]
    # PAD-1323: and so do the random clips' and the screen times'
    for low, cap in (("room lights: ", "Room lights: "),                                # PAD-2529
                     ("random clips: ", "Random clips: "), ("screen times: ", "Screen times: "),
                     ("prolonged competition: ", "Prolonged Competition: "),   # PAD-1327
                     ("records: ", "Records on the high scores: "),
                     ("attract items: ", "Attract items: "),                            # PAD-1328
                     ("expression lights: ", "Expression lights: "),                    # PAD-1379
                     ("color-blind inserts: ", "Color-blind inserts: "),                # PAD-1607
                     ("spoken scores: ", "Spoken scores: "),
                     ("captions: ", "Captions: "),                                      # PAD-2399
                     ("video modes: ", "Video modes: "), ("game history: ", "Game history: "),   # PAD-2141
                     ("practice mode: ", "Practice mode: "), ("start menu: ", "Start menu: "), ("quiet hours: ", "Quiet hours: "),
                     ("play times: ", "Play times: "), ("race your best: ", "Race your best: "),
                     ("phone wi-fi qr codes: ", "Phone Wi-Fi QR codes: "),              # PAD-2143
                     ("species: ", "Pokemon species: ")):                               # PAD-2177
        lines = [(cap + l[len(low):]) if l.startswith(low) else l for l in lines]
    if mus is not None and getattr(mus, "profile", None) is not None:      # PAD-1908
        lines.append("Audio profiles: AUDIO PROFILE (%s) goes on the operator menu's %s."
                     % (", ".join(music.profile_names), mus.profile.where.split(" > ")[-1]))
    if mus is not None and mus.setting is not None:                       # PAD-1324
        lines.append("Music modes: MUSIC MODE (%d modes: %s) goes on the operator menu's %s; %d file(s) "
                     "appended to the game's sounds, played in their mode in place of the game's own."
                     % (mus.count, ", ".join(music.menu_names()), mus.setting.where.split(" > ")[-1],
                        mus.n_files))
    out = Spike3ModePlan(result, payload, names, lines, sound_adds=adds, program=mus_prog, target=target)
    out.own_db = dict(getattr(mus, "own_db", None) or {})          # PAD-1909: MODE 1 LOUDNESS's, for plan_sounds
    return out


def install_body(files, to_exec):
    """The shell lines (over the mounted games volume ``"$MP"``) that put *files* -
    ``[(name, host path, mode)]`` - in ``pad/padmode`` and point ``/games/game`` at the hook.
    Idempotent: a card already carrying modes keeps its stock target and gets the new set."""
    q = shlex.quote
    d = '"$MP"/' + MODE_DIR
    lines = [
        'G="$MP"/game',
        '[ -L "$G" ] || { echo "PAD_MODE_REFUSED /games/game is not a link" >&2; exit 6; }',
        'T=$(readlink "$G")',
        'case "$T" in',
        '    %s|/games/%s) echo "PAD_MODE_REFUSED multi-boot card" >&2; exit 6 ;;'
        % (MULTIBOOT_LINK, MULTIBOOT_LINK),
        '    %s|/games/%s) T=$(cat %s/%s) ;;' % (HOOK_LINK, HOOK_LINK, d, TARGET_NAME),
        'esac',
        '[ -n "$T" ] || { echo "PAD_MODE_REFUSED no stock game link" >&2; exit 6; }',
        'rm -rf %s' % d,
        'mkdir -p %s' % d,
        'chown 0:0 "$MP"/pad %s; chmod 755 "$MP"/pad %s' % (d, d),
    ]
    for name, src, mode in files:
        tgt = "%s/%s" % (d, q(name))
        lines.append("cp %s %s && chown 0:0 %s && chmod %o %s"
                     % (q(to_exec(src)), tgt, tgt, mode, tgt))
        lines.append('echo "PAD_MODE_FILE %s"' % q(name))
    hook = "%s/%s" % (d, HOOK_NAME)
    lines += [
        "cat > %s <<'PAD_MODE_HOOK_EOF'\n%sPAD_MODE_HOOK_EOF" % (hook, HOOK_SCRIPT),
        'chown 0:0 %s; chmod 755 %s' % (hook, hook),
        'printf "%%s\\n" "$T" > %s/%s; chmod 644 %s/%s' % (d, TARGET_NAME, d, TARGET_NAME),
        'ln -sfn %s "$G"' % HOOK_LINK,
        'sync -f "$MP"',
        'echo "PAD_MODE_OK $T"',
    ]
    return lines


def remove_body(_to_exec=None):
    """The shell lines that take the modes off: ``/games/game`` back to its stock target,
    ``pad/padmode`` gone (and ``pad`` when nothing else is in it)."""
    d = '"$MP"/' + MODE_DIR
    return [
        'G="$MP"/game',
        'T=$(cat %s/%s 2>/dev/null)' % (d, TARGET_NAME),
        '[ -n "$T" ] || { echo "PAD_MODE_REFUSED no stock game link kept" >&2; exit 6; }',
        'ln -sfn "$T" "$G"',
        'rm -rf %s' % d,
        'rmdir "$MP"/pad 2>/dev/null || true',
        'sync -f "$MP"',
        'echo "PAD_MODE_OK $T"',
    ]


# PAD-2175: the same two changes as debugfs commands, for a host without dm-crypt
# (a Mac, a Linux desktop): ext4_grow.run_on_luks_debugfs runs them on a decrypted
# copy of the volume's metadata and encrypts what they wrote back onto the card.

def _dq(path):
    if '"' in path or "\n" in path or "\\" in path:
        raise MW.ModeWriteError("a mode file name the card can't take: %r" % path)
    return '"%s"' % path


def _owned(path, mode):
    return ['sif %s mode 0%o' % (_dq(path), mode), 'sif %s uid 0' % _dq(path),
            'sif %s gid 0' % _dq(path)]


def _rm_tree(reader, rel):
    """debugfs commands taking *rel* (and all in it) off, deepest first."""
    node = MW.lookup(reader, rel)
    if node is None:
        return []
    if (node["mode"] & 0xF000) != 0x4000:
        return ['rm %s' % _dq(rel)]
    cmds = []
    for name, _ino, _t in reader._iter_dir(node):
        if name not in (".", ".."):
            cmds += _rm_tree(reader, rel + "/" + name)
    return cmds + ['rmdir %s' % _dq(rel)]


def _relink(target):
    return ['rm "game"', 'symlink "game" %s' % _dq(target)] + [
        'sif "game" uid 0', 'sif "game" gid 0']


def _refuse(why):
    from ...core import ext4_grow
    raise ext4_grow.Ext4GrowError("PAD_MODE_REFUSED %s" % why)


def install_plan(files):
    """:func:`install_body` as a debugfs plan (``ext4_grow.run_on_luks_debugfs``)."""
    def plan(reader, to_exec, z):
        state, target = card_state(reader)
        if state == "unknown":
            _refuse("/games/game is not a link")
        if state == "multiboot":
            _refuse("multi-boot card")
        if not target:
            _refuse("no stock game link")
        d = MODE_DIR                     # debugfs's paths: from the volume's root
        cmds = _rm_tree(reader, MODE_DIR)
        if MW.lookup(reader, "pad") is None:
            cmds += ['mkdir "pad"']
        cmds += _owned("pad", 0o40755) + ['mkdir %s' % _dq(d)] + _owned(d, 0o40755)
        said = []
        hook = os.path.join(z, HOOK_NAME)
        with open(hook, "w", encoding="utf-8", newline="\n") as f:
            f.write(HOOK_SCRIPT)
        tfile = os.path.join(z, TARGET_NAME)
        with open(tfile, "w", encoding="utf-8", newline="\n") as f:
            f.write(target + "\n")
        for name, src, mode in list(files) + [(HOOK_NAME, hook, 0o755), (TARGET_NAME, tfile, 0o644)]:
            tgt = "%s/%s" % (d, name)
            cmds += ['write %s %s' % (_dq(to_exec(os.path.abspath(src))), _dq(tgt))]
            cmds += _owned(tgt, 0o100000 | mode)
            if name not in (HOOK_NAME, TARGET_NAME):
                said.append("PAD_MODE_FILE %s" % name)
        cmds += _relink(HOOK_LINK)
        return cmds, said + ["PAD_MODE_OK %s" % target]
    return plan


def remove_plan(reader, _to_exec, _z):
    """:func:`remove_body` as a debugfs plan."""
    state, target = card_state(reader)
    if state != "modes" or not target:
        _refuse("no stock game link kept")
    cmds = _relink(target) + _rm_tree(reader, MODE_DIR)
    pad = MW.lookup(reader, "pad")
    if pad is not None and (pad["mode"] & 0xF000) == 0x4000 and not any(
            n not in (".", "..", "padmode") for n, _i, _t in reader._iter_dir(pad)):
        cmds += ['rmdir "pad"']
    return cmds, ["PAD_MODE_OK %s" % target]


def _luks_run(card_path, vol, body, log, what, plan=None):
    """Run *body* (shell lines over the mounted volume) through dm-crypt, or, where the
    app changes the encrypted volume itself (``ext4_grow.luks_userspace``), *plan*."""
    from ...core import ext4_grow
    luks = {"key": vol["key"], "offset": vol["offset"], "sector_size": vol["sector_size"],
            "cipher": vol["cipher"]}
    try:
        if plan is not None and ext4_grow.luks_userspace():
            out = ext4_grow.run_on_luks_debugfs(card_path, vol["part_offset"], plan, luks,
                                                vol["part_size"], log=log)
        else:
            out = ext4_grow.run_on_luks(card_path, vol["part_offset"], body, luks,
                                        vol["part_size"])
    except ext4_grow.Ext4GrowUnavailable as e:
        raise MW.ModeWriteError("the modes could not be %s: %s" % (what, e)) from None
    except ext4_grow.Ext4GrowError as e:
        text = str(e)
        why = next((l.split("PAD_MODE_REFUSED ", 1)[1] for l in text.splitlines()
                    if "PAD_MODE_REFUSED " in l), "")
        raise MW.ModeWriteError("the modes could not be %s%s" % (
            what, ": " + why if why else " (%s)" % text.strip()[-400:])) from None
    if "PAD_MODE_OK" not in out:
        raise MW.ModeWriteError("the modes could not be %s (%s)" % (what, out.strip()[-400:]))
    return out


def install(card_path, vol, mplan, log=None):
    """Put *mplan* (:func:`plan`) on the Spike 3 card *card_path*'s games partition. *vol*:
    the volume's ``{key, offset, sector_size, cipher, part_offset, part_size}``. Returns
    the number of files placed."""
    log = log or (lambda *a, **k: None)
    files = mplan.files()
    out = _luks_run(card_path, vol, lambda to_exec: install_body(files, to_exec), log,
                    "put on the card", plan=install_plan(files))
    n = out.count("PAD_MODE_FILE ")
    log("Modes: put %s on the card's games partition (/games/%s: %d file(s)); the game starts "
        "through %s." % (", ".join(mplan.names), MODE_DIR, n, HOOK_LINK), "info")
    log("Modes: %s" % MP.INSIDER_NOTE, "info")
    return n


def remove(card_path, vol, log=None):
    """Take a card's modes off (it was built with modes; this build carries none)."""
    log = log or (lambda *a, **k: None)
    _luks_run(card_path, vol, remove_body, log, "taken off the card", plan=remove_plan)
    log("Modes: took the earlier build's modes off the card; /games/game is the game's own "
        "again.", "info")
