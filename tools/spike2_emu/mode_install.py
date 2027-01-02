#!/usr/bin/env python3
"""mode_install.py - item 128: put a mode of our own on a card's p2, and take it
off again leaving the card stock.

    mode_install.py install <card.raw> --so <mode.so> --cfg <x.mode> [--cfg <y.mode> ...] [--port <game.port>]
                                       [--asset <slug>.assets ...]
    mode_install.py remove  <card.raw>
    mode_install.py inspect <card.raw>

Several --cfg (item 149): the first is mode.cfg, the rest mode1.cfg, mode2.cfg ...
--asset (a CODE mode's own assets, sdk/pad_mode_assets.h): <slug>.assets beside mode.so, one per
code mode, naming the carriers the build gave its music and calls. A card of code modes only needs no
--cfg: the object carries the modes and each .assets file names one.

WHAT GOES WHERE, and why it is split across two partitions (measured on a stock
Godzilla Pro 1.15 p2 with debugfs, no mount, no guest):

  p2  /usr/local/padmode/mode.so    0100755 root:root   the object
      /usr/local/padmode/mode.cfg   0100644 root:root   the mode, as data
      /usr/local/padmode/game.port  0100644 root:root   the SDK runtime's port for this
                                                        game (item 134) - the object
                                                        reads it beside its mode files
      /etc/init.d/game_monitor      hooked, see modehook.py

The port is optional here because item 128's own mode.c carried its addresses inside
the object; the SDK runtime (item 134) does not, and refuses to arm without a port.
The first hardware card (Godzilla Premium 1.16, 2026-09-16) had the port placed by a
copy of this sequence in a scratch script; this is that third file, done properly.

  p6  /dump/mode.log, /dump/mode.start, /dump/mode.stop   left to the object

p2 is mounted READ-ONLY on a machine (`/dev/root / auto ro,ro` in fstab; the init
script remounts rw only when it must write), which is fine for an object and a
config the game only reads, and impossible for a log. /dump is a partition of its
own (`/dev/mmcblk0p6`), so the log stays there - mode.c looks for its mode file at
the p2 path first and the /dump path second, so the rig's hot reload is unchanged.

THIS IS write_select_files WITH THREE DELIBERATE DIFFERENCES. That function is the
hardware-proven way to put small files on p2 - a debugfs -w script straight into
the card (rm, write, mode/uid/gid), e2fsck before AND after, a free-space refusal,
a full read-back compare, the p2 md5 sidecar rewritten - and its docstring says
why it beats extract/write-back: "a kill mid-script leaves at worst one small file
half written... the rootfs stays bootable". The differences:

  1. It REFUSES a card with no /usr/local/codeselect ("not a multi-boot card").
     A STOCK card is exactly what this targets, so an absent /usr/local/padmode
     means mkdir, never a refusal. (/usr/local itself already exists on a stock
     p2 - inode 1987, 040755 root:root, holding bin/ and spike/ - so there is no
     new parent to make.)
  2. It forces 0100644. mode.so needs 0100755.
  3. Removal restores /etc/init.d/game_monitor's atime/ctime/mtime. Item 129
     measured that two otherwise identical card builds differ in exactly 130
     bytes and every one of them is an ext4 clock, so a removal that leaves new
     timestamps is not "the card stock" in the only sense that can be checked.
"""
import argparse
import hashlib
import os
import shutil
import stat
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mkmulticard as mk            # noqa: E402  (imports clean, no side effects)
import modehook                     # noqa: E402

MODE_DIR = modehook.MODE_DIR
GAME_MONITOR = "/etc/init.d/game_monitor"

#: name on the card -> mode. The .so is executable; the mode file is data.
CARD_FILES = (("mode.so", 0o100755), ("mode.cfg", 0o100644))
#: the SDK runtime's port, placed when the install is given one
PORT_FILE = ("game.port", 0o100644)
#: item 149: a card holds up to 64 modes, the slots mode.so reads (sdk/mode_file.c
#: MODES_MAX, mode_project.MAX_MODES) - mode.cfg, then mode1.cfg .. mode63.cfg. These are
#: the ones after the first.
EXTRA_CFGS = tuple(("mode%d.cfg" % i, 0o100644) for i in range(1, 64))
#: item 160: the "counts as" table of the game's own rules (sdk/MODE_SDK.md "Counts as"), the
#: only other data file the runtime reads beside its mode files; placed when the install is
#: given one (--file), taken off when it is not. PAD-446: clips.cfg, the clips that play one of
# several at random (sdk/pad_mode_runtime.c "clip variants") - on its own it is a whole install.
#: PAD-494: sounds.cfg, the music modes (pad_mode_runtime.c "music modes") - a whole install too.
#: PAD-537: picture.cfg, the picture settings (pad_mode_runtime.c "picture settings") - and so
#: PAD-782: attract.cfg, the owner's attract items (pad_mode_runtime.c "attract items") - a whole install too.
#: PAD-1017: coop.cfg, co-op play (pad_mode_runtime.c "co-op play") - a whole install too.
#: PAD-1022: idle.cfg, inactivity pausing the game's timers (pad_mode_runtime.c) - a whole install too.
#: PAD-1894: wifiqr.cfg, phone Wi-Fi QR codes (pad_mode_runtime.c "phone Wi-Fi QR codes") - a whole install too.
#: PAD-1033: handicap.cfg, a handicap for each player (pad_mode_runtime.c) - a whole install too.
#: PAD-1040: cabshow.cfg, the card's expression light shows (pad_mode_runtime.c "SONG SHOWS") - a whole install too.
#: PAD-1041: comp.cfg, Prolonged Competition on the start menu (pad_mode_runtime.c) - a whole install too.
#: PAD-1280: records.cfg, the owner's records on the game's high scores (pad_mode_runtime.c "records of the
#: owner's own") - a whole install too.
#: PAD-1589: access.cfg, colour-blind insert colours and spoken scores (pad_mode_runtime.c "accessibility") - a whole
#: install too.
#: PAD-1204: scorefeed.cfg, each game's final scores posted to the owner's server (pad_mode_runtime.c "the score
#: feed") - a whole install too.
#: PAD-1382: settings.cfg, the settings sharing the MORE SETTINGS rows (pad_mode_runtime.c "more settings") - never
#: alone: it comes with the cfg of a setting that shares them. captions.cfg and captions.padgfx (PAD-2337, the callouts'
#: words and their letters) never come alone either: access.cfg names them.
EXTRA_FILES = (("stock.cfg", 0o100644), ("clips.cfg", 0o100644), ("sounds.cfg", 0o100644),
               ("picture.cfg", 0o100644), ("attract.cfg", 0o100644), ("coop.cfg", 0o100644),
               ("idle.cfg", 0o100644), ("wifiqr.cfg", 0o100644), ("handicap.cfg", 0o100644), ("access.cfg", 0o100644),
               ("captions.cfg", 0o100644), ("captions.padgfx", 0o100644), ("cabshow.cfg", 0o100644),
               ("addcab.cfg", 0o100644),
               *(("cabrec%d.bin" % _n, 0o100644) for _n in range(8)),
               ("comp.cfg", 0o100644), ("scorefeed.cfg", 0o100644),
               # PAD-2714: the machine as a speaker (pad_mode_runtime.c): a whole install too. The script and the
               # two receivers it runs (AirPlay; DLNA, PAD-2802) never come alone: speaker.cfg names what they use.
               ("speaker.cfg", 0o100644), ("speaker.sh", 0o100755), ("shairport-sync", 0o100755),
               ("dlna-speaker", 0o100755),
               # and its Bluetooth one, with the USB adapters' driver and firmware (core/speaker.py BT_NAMES)
               ("bt-speaker", 0o100755), ("btusb.ko", 0o100644),
               *(("rtl%s_%s.bin" % (_c, _p), 0o100644) for _c in ("8761bu", "8821c", "8822b", "8822cu", "8851bu")
                 for _p in ("fw", "config")),
               ("records.cfg", 0o100644), ("settings.cfg", 0o100644), ("scenes.cfg", 0o100644),
               ("saved.cfg", 0o100644), ("buttons.cfg", 0o100644), ("padmenu.cfg", 0o100644),
               ("videomodes.cfg", 0o100644), ("battleidle.cfg", 0o100644),
               *((_b, 0o100644) for _b in ("battlemenu.cfg", "battlerounds.cfg", "battletrounds.cfg", "battlecombo.cfg", "battlepower.cfg",
                                                  "battleallies.cfg", "battletourney.cfg",
                                                  "battlesimple.cfg", "battlehelper.cfg")),
               ("history.cfg", 0o100644), ("quiet.cfg", 0o100644), ("race.cfg", 0o100644), ("race.padgfx", 0o100644),
               ("duel.cfg", 0o100644), ("duel.padgfx", 0o100644), ("timedgame.cfg", 0o100644),   # PAD-2778
               ("playtimes.cfg", 0o100644), ("playtimes.padgfx", 0o100644),   # PAD-2470
               ("modeselect.cfg", 0o100644), ("practice.padgfx", 0o100644), ("makers", 0o100644),
               ("dex.cfg", 0o100644), ("flipper.padgfx", 0o100644), ("startmenu.cfg", 0o100644),
               # PAD-2389: the power-up notice that Insider Connected is off, and its font set; alone on a card
               # of Offline Insider and nothing else
               ("icnotice.cfg", 0o100644), ("icnotice.padgfx", 0o100644))
#: BOOT MENU FLIPPER (Simon, 2026-11-25): padmenu.cfg, where the row's value is - read by padmenu.so (the multi-boot
#: menu's object inside the game), not by the runtime; a whole install too (a row of its own needs nothing else).
#: PAD-1516: cabrec0-7.bin, recordings of a game's cabinet lights the shows play - never alone: they come with the
#: shows (cabshow.cfg) that play them.
#: PAD-1448: addcab.cfg, the cabinet lights the owner's cabinet adds (pad_mode_runtime.c addcab_arm) - never
#: alone: it comes with the shows (cabshow.cfg) that light them.
#: PAD-1403: buttons.cfg, the cabinet buttons as shots (pad_mode_runtime.c "the cabinet buttons as shots") - never
#: alone: it comes with the modes that use them.
#: PAD-1402: saved.cfg, the modes' saved progress (pad_mode_runtime.c "SAVED PROGRESS") - never alone: it comes with
#: the modes that keep it. The progress itself (/dump/pad_saved_progress) is the machine's and no install touches it.
#: PAD-1668: videomodes.cfg, where the service menu's VIDEO MODES row keeps its value (pad_mode_runtime.c "VIDEO
#: MODES") - never alone: it comes with the video modes that read it.
#: PAD-2167: battleidle.cfg, where the service menu's BATTLE AUTO QUIT row keeps its value (pad_mode_runtime.c
#: pm_cfg_setting, PAD-2078 round 6) - never alone: it comes with Kaiju Battle. PAD-2078 shipped it unlisted, so every
#: Godzilla Write with Kaiju Battle was refused here and its card carried no mode runtime at all.
#: PAD-2169: battlemenu.cfg, battlerounds.cfg, battlecombo.cfg and battlepower.cfg, the battle's other rows (SPLIT
#: FLIPPER BATTLE, BATTLE ROUNDS, BATTLE COMBO PHASE, BATTLE ABILITIES) - never alone: they come with Kaiju Battle.
#: PAD-2078 round 18: battleallies.cfg and battletourney.cfg (BATTLE ALLIES, BATTLE TOURNAMENT), the same way.
#: Round 20: battlesimple.cfg and battlehelper.cfg (BATTLE SIMPLE COLORS, BATTLE HELPER TEXT) too.
#: PAD-1790: history.cfg, where the service menu's GAME HISTORY row keeps its value (pad_mode_runtime.c "GAME
#: HISTORY"); a whole install too (a row of its own needs nothing else).
#: PAD-2339: quiet.cfg, the QUIET HOURS row with its times and volume (pad_mode_runtime.c "quiet hours"); a whole
#: install too. PAD-2470: playtimes.cfg, the PLAY TIMES row with its times and PIN, and its letters; the same.
#: PAD-2004: modeselect.cfg, the service menu's MODE SELECT row and the game's modes its start menu lists
#: (pad_mode_runtime.c "MODE SELECT"); a whole install too.
#: PAD-2059: practice.padgfx, the font set the practice menu is drawn with (mode_select.GFX_NAME, pm_gfx_load beside
#: mode.so) - never alone: it comes with modeselect.cfg. PAD-2004 shipped it unlisted, so every Write with PRACTICE
#: MODE was refused here and its card carried no mode runtime at all.
#: PAD-2167: makers, each mode's maker for the crash reports the machine shares (PAD-1794, pad-cloud.sh) - never
#: alone: it comes with the modes it names. PAD-1794 shipped it unlisted, so a Write of a maker's modes was refused.
#: Simon (2026-12-12): flipper.padgfx, FLIPPER TECHNIQUES' clip and font (flipper_techniques.GFX_NAME) - never alone:
#: it comes with modeselect.cfg.
#: Simon (2026-12-14): startmenu.cfg, the start menu's countdown and where its row keeps its value (pad_mode_runtime.c
#: "START MENU COUNTDOWN"); a whole install too (it needs nothing else).
#: the extra file that is enough for an install without a mode (PAD-446)
CLIPS_FILE = "clips.cfg"
#: the extra files that are each enough for an install without a mode (PAD-446, PAD-494, PAD-537)
STANDALONE_FILES = (CLIPS_FILE, "sounds.cfg", "picture.cfg", "attract.cfg", "coop.cfg", "idle.cfg", "wifiqr.cfg",
                    "handicap.cfg",
                    "access.cfg", "cabshow.cfg", "comp.cfg", "scorefeed.cfg", "speaker.cfg", "records.cfg", "scenes.cfg", "padmenu.cfg",
                    "history.cfg", "quiet.cfg", "playtimes.cfg", "race.cfg", "duel.cfg", "timedgame.cfg", "modeselect.cfg",
                    # Simon (2026-12-09): a fresh project's Write put its service menu (the Example layout's
                    # stand-in rows) on the card with "[error] Modes: the mode runtime could not be put on the
                    # card's system partition" - settings.cfg alone was refused, so the rows went on with no
                    # runtime to turn them (sub-pages, MORE SETTINGS)
                    "settings.cfg", "startmenu.cfg", "icnotice.cfg")
#: image sets: a scene's variant beside scenes.cfg (scene_variants.file_name), any number of them; one an earlier
#: install left and this one does not bring is removed too
SCENE_PREFIX, SCENE_SUFFIX = "scn_", ".radium"


def scene_name_ok(name):
    """``scn_<12 hex>_<set>.radium``: an image set's variant of a scene."""
    if not (name.startswith(SCENE_PREFIX) and name.endswith(SCENE_SUFFIX)):
        return False
    hexid, _u, n = name[len(SCENE_PREFIX):-len(SCENE_SUFFIX)].partition("_")
    return len(hexid) == 12 and all(c in "0123456789abcdef" for c in hexid) and n.isdigit()


def _extra_mode(name):
    """The mode bits of an extra file of the runtime's (EXTRA_FILES, or a scene's variant)."""
    return dict(EXTRA_FILES).get(name) or (0o100644 if scene_name_ok(name) else None)
#: PAD-432: the project's modes as the Modes tab saves them to a file (sources, pictures, clips and
#: sounds), so another project can load them straight from this card. The runtime never reads it;
#: placed when the install is given one (--bundle) and it fits, taken off when it is not
BUNDLE_FILE = ("pad_modes.zip", 0o100644)
#: everything an install can leave behind, for remove() and inspect(). Every slot is
#: listed, so a removal takes a leftover mode1.cfg too and the rmdir cannot fail on it.
ALL_FILES = CARD_FILES + (PORT_FILE,) + EXTRA_CFGS + EXTRA_FILES + (BUNDLE_FILE,)
#: a code mode's own assets file: <slug>.assets, the slug a card project folder name; and (PAD-1660) a video mode's
#: picture set beside it, <slug>.padgfx (pm_gfx_load reads it from beside mode.so)
ASSET_SUFFIX = ".assets"
ASSET_SUFFIXES = (".assets", ".padgfx")
ASSET_MODE = 0o100644


#: PAD-432: why the last :func:`install` left its bundle off, or ""
LEFT_OFF = ""


def asset_name_ok(name):
    suf = next((x for x in ASSET_SUFFIXES if name.endswith(x)), "")
    stem = name[:-len(suf)] if suf else ""
    return bool(stem) and all(c.isalnum() or c == "_" for c in stem) and stem == stem.lower()


def _ref(card):
    off, _len = mk.p2_range(card)
    return mk.fs_ref(card, off), off


def _restore_monitor_attrs(st, path=GAME_MONITOR):
    """The debugfs commands that put game_monitor's owner, mode and clocks back.

    THE FILE-TYPE BITS ARE THE TRAP. debugfs prints `Mode:  0755` - permission
    bits ONLY, no S_IFREG - and debugfs_stat parses exactly that, so writing the
    value straight back with `set_inode_field ... mode 0755` strips the type
    nibble. e2fsck then says

        Inode 21 (/etc/init.d/game_monitor) has invalid mode (0755).
        Entry 'game_monitor' in /etc/init.d has an incorrect filetype (was 1, should be 0).

    which is a corrupt rootfs, not a cosmetic difference. mkmulticard writes
    `statmod.S_IFREG | mode` for the same reason; this is that, in one place, so
    install and remove cannot drift apart.

    The clocks are restored for item 129's reason: two otherwise identical card
    builds differ in exactly 130 bytes and every one of them is an ext4
    timestamp, so a card whose game_monitor carries new clocks is not "stock" in
    the only sense that can actually be checked.
    """
    c = mk.dq(path)
    mode = st.get("mode", 0o755) & 0o7777          # keep permission bits only...
    cmds = ["set_inode_field %s mode 0%o" % (c, stat.S_IFREG | mode),   # ...then say it is a FILE
            "set_inode_field %s uid %d" % (c, st.get("uid", 0)),
            "set_inode_field %s gid %d" % (c, st.get("gid", 0))]
    for k in ("atime", "ctime", "mtime"):
        if k in st:
            cmds.append("set_inode_field %s %s @%d" % (c, k, st[k]))
    return cmds


def _clean(ref, card, when):
    rc, txt = mk.e2fsck(ref)
    if rc != 0:
        raise mk.Refused("p2 of %s is not clean %s (e2fsck rc=%d):\n%s"
                         % (card, when, rc, txt.strip()[-600:]))
    return txt


def _free_bytes(card, off, fsck_txt):
    used, total = mk.e2fsck_blocks(fsck_txt)
    bs = mk.ext_block_size(card, off)
    return (total - used) * bs, total * bs


def inspect(card):
    """-> {'installed': bool, 'hooked': bool, 'files': {name: size}}"""
    ref, _off = _ref(card)
    out = {"installed": False, "hooked": False, "files": {}}
    if mk.debugfs_exists(ref, MODE_DIR):
        out["installed"] = True
        for e in mk.debugfs_ls(ref, MODE_DIR):
            if e[4] not in (".", ".."):
                out["files"][e[4]] = e[5]
    mon = mk.debugfs_cat(ref, mk.p2_file(ref, GAME_MONITOR))
    out["hooked"] = modehook.has_hook(mon)
    return out


#: PAD-2274: the pieces a changed p2 goes back to the card in
_PIECE = 64 << 10


def _copy_part(card, off, length, dest):
    """Copy p2 of *card* to the file *dest* (its empty pieces left as holes); the digest of every piece."""
    marks, empty, at = [], bytes(_PIECE), 0
    with open(dest, "wb") as dst:
        dst.truncate(length)
        for big in mk.read_range(card, off, length):       # whole _PIECEs: read_range's are a multiple of them
            for i in range(0, len(big), _PIECE):
                b = big[i:i + _PIECE]
                if b != empty[:len(b)]:
                    dst.seek(at + i)
                    dst.write(b)
                marks.append(hashlib.blake2b(b, digest_size=16).digest())
            at += len(big)
    if at != length:
        raise OSError("the card ends inside p2")
    return marks


def _put_back(card, off, part, marks):
    """Write the pieces of *part* that no longer match *marks* over p2 of *card*; the md5 of the whole of *part*."""
    whole = hashlib.md5()
    with open(part, "rb") as src, open(card, "r+b") as dst:
        for n, mark in enumerate(marks):
            b = src.read(_PIECE)
            whole.update(b)
            if hashlib.blake2b(b, digest_size=16).digest() != mark:
                dst.seek(off + n * _PIECE)
                dst.write(b)
        dst.flush()
        os.fsync(dst.fileno())
    return whole.hexdigest()


def _on_local_copy(card, work):
    """Run ``work(image, offset)`` on a copy of the card's p2 on this Linux's own disk, put the pieces it changed
    back in the card, and record the md5 of p2 as the card then reads.

    PAD-2274: debugfs and e2fsck read and write a block or two at a time, and on Windows each one crossed the
    mount to the card's drive: two checks and 200 files read back took 115 of a build's 258 seconds. A failure
    in *work* leaves the card untouched. With no room for the copy, *work* runs on the card itself."""
    off, length = mk.p2_range(card)
    tmp = tempfile.mkdtemp(prefix="mode_p2.")
    try:
        part = os.path.join(tmp, "p2.img")
        marks = None
        if shutil.disk_usage(tmp).free > length + (512 << 20):       # and what is staged
            try:
                marks = _copy_part(card, off, length, part)
            except OSError:
                pass                                   # no copy: the card itself, as before
        if marks is None:
            done = work(card, off)
            mk.write_p2_sidecar(card)
            return done
        done = work(part, 0)
        want = _put_back(card, off, part, marks)
        if mk.write_p2_sidecar(card) != want:
            raise mk.Refused("p2 read back from %s differs from what was written" % card)
        return done
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install(card, so_path, cfg_path, port_path=None, workdir=None, extra_cfgs=(), assets=(),
            extras=(), bundle=None, rec=None):
    """Put mode.so + mode.cfg (+ game.port) on p2 and hook game_monitor. Idempotent.
    A port left on p2 by an earlier install is removed when this one brings none.

    ``extra_cfgs`` (item 149): the mode files for slots 1.. in order, placed as
    mode1.cfg, mode2.cfg ... A slot file an earlier install left and this one does not
    bring is removed, so the card holds exactly the modes asked for.

    ``assets``: the code modes' ``<slug>.assets`` files, placed under their own names; a card
    of code modes only has no ``cfg_path`` (None). An .assets file an earlier install left and
    this one does not bring is removed too.

    ``extras`` (item 160): the runtime's other data files by their own names, ``stock.cfg``
    and (PAD-446) ``clips.cfg`` (:data:`EXTRA_FILES`); one an earlier install left and this one
    does not bring is removed too. A ``clips.cfg`` is an install on its own: a card whose only
    change of ours is which clip plays needs no mode file; so is (PAD-494) a ``sounds.cfg``, the
    music modes, and (PAD-537) a ``picture.cfg``, the picture settings.

    ``bundle`` (PAD-432): the project's modes file (:data:`BUNDLE_FILE`), placed when p2 has room
    for it beside the rest; when it has not, the modes are installed without it and
    :data:`LEFT_OFF` says why (an install never fails for want of it).

    ``rec`` (PAD-1787): the flight recorder's file, placed as ``modehook.REC_SO``; the hooked
    game_monitor loads it first when it is there. An install without it leaves the card's own."""
    global LEFT_OFF
    LEFT_OFF = ""
    mk.need_tools("debugfs", "e2fsck")
    extra_cfgs = list(extra_cfgs or ())
    assets = list(assets or ())
    extras = list(extras or ())
    for x in extras:
        if _extra_mode(os.path.basename(x)) is None:
            raise mk.Refused("%s is not a file the mode runtime reads (%s) - nothing has been written"
                             % (os.path.basename(x), ", ".join(n for n, _m in EXTRA_FILES)))
    if len(extra_cfgs) > len(EXTRA_CFGS):
        raise mk.Refused("a card holds at most %d mode files - nothing has been written"
                         % (1 + len(EXTRA_CFGS)))
    if not cfg_path and not assets and not set(STANDALONE_FILES) & {os.path.basename(x) for x in extras}:
        raise mk.Refused("no mode file, no code mode's assets, no clips.cfg, no sounds.cfg, no "
                         "picture.cfg, no attract.cfg, no coop.cfg, no idle.cfg, no wifiqr.cfg, no handicap.cfg, no access.cfg, no comp.cfg, no "
                         "cabshow.cfg, no scorefeed.cfg, no speaker.cfg, no records.cfg and no settings.cfg - "
                         "nothing has been written")
    if extra_cfgs and not cfg_path:
        raise mk.Refused("slot files without a mode.cfg - nothing has been written")
    for a in assets:
        if not asset_name_ok(os.path.basename(a)):
            raise mk.Refused("%s is not a code mode's <slug>.assets or <slug>.padgfx - nothing has been written"
                             % os.path.basename(a))
    given = [so_path] + ([cfg_path] if cfg_path else []) + ([port_path] if port_path else [])
    if rec:
        given.append(rec)
    if bundle and not os.path.isfile(bundle):
        raise mk.Refused("%s is not a file - nothing has been written" % bundle)
    for p in given + extra_cfgs + assets + extras:
        if not os.path.isfile(p):
            raise mk.Refused("%s is not a file - nothing has been written" % p)
    files = ((CARD_FILES if cfg_path else CARD_FILES[:1]) + ((PORT_FILE,) if port_path else ())
             + EXTRA_CFGS[:len(extra_cfgs)] + tuple((os.path.basename(a), ASSET_MODE) for a in assets)
             + tuple((os.path.basename(x), _extra_mode(os.path.basename(x))) for x in extras))
    return _on_local_copy(card, lambda image, off: _install_on(
        image, off, card, files, so_path, cfg_path, port_path, workdir, extra_cfgs, assets, extras, bundle, rec))


def _install_on(image, off, card, files, so_path, cfg_path, port_path, workdir, extra_cfgs, assets, extras,
                bundle, rec):
    """:func:`install`'s work on the ext partition at *off* of *image* (the card, or a local copy of its p2);
    *card* is only named in messages."""
    global LEFT_OFF
    ref = mk.fs_ref(image, off)

    # The script we are about to edit, and the hook, BEFORE anything is written:
    # a refusal here must cost nothing.
    mon_path = mk.p2_file(ref, GAME_MONITOR)          # past a link (PAD-742)
    mon_before = mk.debugfs_cat(ref, mon_path)
    st = mk.debugfs_stat(ref, mon_path)
    mon_after = modehook.hook_game_monitor(mon_before).encode("utf-8")

    txt = _clean(ref, card, "before the write")
    free, _total = _free_bytes(image, off, txt)
    # PAD-2274: what an earlier install left is removed before this one is
    # written, so its room counts as free (whole blocks, as the files take them)
    if mk.debugfs_exists(ref, MODE_DIR):
        bs = mk.ext_block_size(image, off)
        free += sum(-(-e[5] // bs) * bs for e in mk.debugfs_ls(ref, MODE_DIR)
                    if e[4] in dict(ALL_FILES) or e[4].endswith(ASSET_SUFFIXES) or scene_name_ok(e[4]))
    payload = {"mode.so": open(so_path, "rb").read()}
    if cfg_path:
        payload["mode.cfg"] = open(cfg_path, "rb").read()
    for a in assets + extras:
        with open(a, "rb") as f:
            payload[os.path.basename(a)] = f.read()
    if port_path:
        payload[PORT_FILE[0]] = open(port_path, "rb").read()
    for (name, _mode), p in zip(EXTRA_CFGS, extra_cfgs):
        with open(p, "rb") as f:
            payload[name] = f.read()
    rec_data = open(rec, "rb").read() if rec else None
    need = sum(len(b) for b in payload.values()) + len(mon_after) + len(rec_data or b"")
    if bundle:
        size = os.path.getsize(bundle)
        if need + size > free - mk.P2_FREE_MARGIN:
            LEFT_OFF = ("%s (%d KB) left off: p2 has %d KB free" % (BUNDLE_FILE[0], size >> 10, free >> 10))
        else:
            with open(bundle, "rb") as f:
                payload[BUNDLE_FILE[0]] = f.read()
            files += (BUNDLE_FILE,)
            need += size
    if need > free - mk.P2_FREE_MARGIN:
        raise mk.Refused("p2 has %d KB free and the mode needs %d KB (margin %d KB)"
                         % (free >> 10, need >> 10, mk.P2_FREE_MARGIN >> 10))

    stage = tempfile.mkdtemp(prefix="mode_install.", dir=workdir)
    try:
        cmds = []
        if not mk.debugfs_exists(ref, MODE_DIR):
            cmds.append("mkdir " + mk.dq(MODE_DIR))
        present = {e[4] for e in mk.debugfs_ls(ref, MODE_DIR)} \
            if mk.debugfs_exists(ref, MODE_DIR) else set()
        staged = []
        for name, mode in files:
            p = os.path.join(stage, name)
            with open(p, "wb") as f:
                f.write(payload[name])
            staged.append((p, name, mode))
        p_mon = os.path.join(stage, "game_monitor")
        with open(p_mon, "wb") as f:
            f.write(mon_after)
        # rm only what is there (debugfs reports a missing rm as an error line),
        # then every write, then every attribute - the order write_select_files uses.
        # A file this install does not bring (a port from an earlier one) goes too:
        # the directory holds exactly what was asked for, so a stale port cannot
        # outlive the object it was measured for.
        cmds += ["rm " + mk.dq(MODE_DIR + "/" + n) for (n, _m) in ALL_FILES if n in present]
        cmds += ["rm " + mk.dq(MODE_DIR + "/" + n) for n in sorted(present)
                 if n.endswith(ASSET_SUFFIXES) and n not in dict(ALL_FILES)]   # PAD-2059: rm each name once
        cmds += ["rm " + mk.dq(MODE_DIR + "/" + n) for n in sorted(present) if scene_name_ok(n)]
        cmds.append("rm " + mk.dq(mon_path))
        cmds += ["write %s %s" % (mk.dq(p), mk.dq(MODE_DIR + "/" + n)) for (p, n, _m) in staged]
        cmds.append("write %s %s" % (mk.dq(p_mon), mk.dq(mon_path)))
        if rec_data is not None:
            rec_dir = os.path.dirname(modehook.REC_SO)
            p_rec = os.path.join(stage, "pad-rec.so")
            with open(p_rec, "wb") as f:
                f.write(rec_data)
            if not mk.debugfs_exists(ref, rec_dir):
                cmds.append("mkdir " + mk.dq(rec_dir))
            if mk.debugfs_exists(ref, modehook.REC_SO):
                cmds.append("rm " + mk.dq(modehook.REC_SO))
            cmds.append("write %s %s" % (mk.dq(p_rec), mk.dq(modehook.REC_SO)))
            cmds += ["set_inode_field %s mode 0100755" % mk.dq(modehook.REC_SO),
                     "set_inode_field %s uid 0" % mk.dq(modehook.REC_SO),
                     "set_inode_field %s gid 0" % mk.dq(modehook.REC_SO)]
        cmds += ["set_inode_field %s mode 040755" % mk.dq(MODE_DIR),
                 "set_inode_field %s uid 0" % mk.dq(MODE_DIR),
                 "set_inode_field %s gid 0" % mk.dq(MODE_DIR)]
        for _p, n, mode in staged:
            c = mk.dq(MODE_DIR + "/" + n)
            cmds += ["set_inode_field %s mode 0%o" % (c, mode),
                     "set_inode_field %s uid 0" % c, "set_inode_field %s gid 0" % c]
        cmds += _restore_monitor_attrs(st, mon_path)
        mk.debugfs_write_script(ref, cmds)
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    _clean(ref, card, "after the write")
    # Read back through a FRESH debugfs call, never a held handle: item 129 found a
    # copy reallocates blocks and a reader opened earlier reads stale extents.
    for name, _mode in files:
        if mk.debugfs_cat(ref, MODE_DIR + "/" + name) != payload[name]:
            raise mk.Refused("%s read back from p2 differs from what was written" % name)
    if mk.debugfs_cat(ref, mon_path) != mon_after:
        raise mk.Refused("%s read back from p2 differs from what was written" % mon_path)
    if rec_data is not None and mk.debugfs_cat(ref, modehook.REC_SO) != rec_data:
        raise mk.Refused("%s read back from p2 differs from what was written" % modehook.REC_SO)
    return sorted(payload)


def remove(card, workdir=None):
    """Take the mode off and restore game_monitor - the exact inverse of install.

    PAD-1787: except where the flight recorder has another owner on the card (remote access or the remote
    buttons): there the start-up block stays, so the recorder still loads. Every line of it is guarded by its
    file, so with the mode library gone the game starts as it would with the block of remote access alone."""
    mk.need_tools("debugfs", "e2fsck")
    return _on_local_copy(card, lambda image, off: _remove_on(image, off, card, workdir))


def _remove_on(image, off, card, workdir):
    """:func:`remove`'s work on the ext partition at *off* of *image*, as :func:`_install_on`."""
    ref = mk.fs_ref(image, off)
    mon_path = mk.p2_file(ref, GAME_MONITOR)          # past a link (PAD-742)
    mon_before = mk.debugfs_cat(ref, mon_path)
    st = mk.debugfs_stat(ref, mon_path)
    keep_block = mk.debugfs_exists(ref, modehook.REC_SO) and any(
        mk.debugfs_exists(ref, p) for p in (modehook.DROPBEAR, modehook.BUTTONS_SO))
    mon_after = mon_before if keep_block else modehook.strip_hook(mon_before).encode("utf-8")
    _clean(ref, card, "before the removal")

    present = {e[4] for e in mk.debugfs_ls(ref, MODE_DIR)} \
        if mk.debugfs_exists(ref, MODE_DIR) else set()
    stage = tempfile.mkdtemp(prefix="mode_remove.", dir=workdir)
    try:
        cmds = ["rm " + mk.dq(MODE_DIR + "/" + n) for (n, _m) in ALL_FILES if n in present]
        cmds += ["rm " + mk.dq(MODE_DIR + "/" + n) for n in sorted(present)
                 if n.endswith(ASSET_SUFFIXES) and n not in dict(ALL_FILES)]   # PAD-2059: rm each name once
        cmds += ["rm " + mk.dq(MODE_DIR + "/" + n) for n in sorted(present) if scene_name_ok(n)]
        if present or mk.debugfs_exists(ref, MODE_DIR):
            cmds.append("rmdir " + mk.dq(MODE_DIR))
        if mon_after != mon_before:
            p_mon = os.path.join(stage, "game_monitor")
            with open(p_mon, "wb") as f:
                f.write(mon_after)
            cmds.append("rm " + mk.dq(mon_path))
            cmds.append("write %s %s" % (mk.dq(p_mon), mk.dq(mon_path)))
            # The SAME helper install uses - owner, mode with the S_IFREG bits put
            # back, and the clocks. Two copies of this drifted apart once already:
            # install was fixed and remove was not, which would have corrupted the
            # inode on the way out while the install half looked healthy.
            cmds += _restore_monitor_attrs(st, mon_path)
        if not cmds:
            return []
        mk.debugfs_write_script(ref, cmds)
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    _clean(ref, card, "after the removal")
    if mk.debugfs_exists(ref, MODE_DIR):
        raise mk.Refused("%s is still on p2 after the removal" % MODE_DIR)
    back = mk.debugfs_cat(ref, mon_path)
    if modehook.has_hook(back) != keep_block:
        raise mk.Refused("%s %s the mode hook after the removal"
                         % (mon_path, "lost" if keep_block else "still carries"))
    return sorted(n for n in present if n in dict(ALL_FILES) or n.endswith(ASSET_SUFFIXES) or scene_name_ok(n))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("install")
    p.add_argument("card")
    p.add_argument("--so", required=True)
    p.add_argument("--cfg", action="append", default=[],
                   help="a mode file; repeat it for several modes (item 149): the first "
                        "goes on the card as mode.cfg, the next as mode1.cfg, and so on")
    p.add_argument("--asset", action="append", default=[],
                   help="a code mode's <slug>.assets (sdk/pad_mode_assets.h); repeat it for "
                        "several code modes. A card of code modes only needs no --cfg")
    p.add_argument("--file", action="append", default=[],
                   help="another data file the runtime reads beside its mode files, by its own "
                        "name: stock.cfg, the counts-as table of the game's own rules (item 160), "
                        "clips.cfg, the clips that play one of several at random (PAD-446), "
                        "sounds.cfg, the music modes (PAD-494), picture.cfg, the picture "
                        "settings (PAD-537), attract.cfg, the attract items (PAD-782), coop.cfg, "
                        "co-op play (PAD-1017), idle.cfg, inactivity pausing the timers (PAD-1022), "
                        "wifiqr.cfg, phone Wi-Fi QR codes (PAD-1894), "
                        "handicap.cfg, a handicap for each player (PAD-1033), access.cfg, colour-blind inserts and "
                        "spoken scores (PAD-1589), cabshow.cfg, the card's "
                        "expression light shows (PAD-1040), comp.cfg, Prolonged "
                        "Competition on the start menu (PAD-1041), scorefeed.cfg, each game's final "
                        "scores posted to the owner's server (PAD-1204), speaker.cfg, the machine as a speaker (PAD-2714), or records.cfg, the owner's "
                        "records on the game's high scores (PAD-1280)")
    p.add_argument("--port", help="the SDK runtime's port file for this game (item 134)")
    p.add_argument("--bundle", help="the project's modes file (PAD-432), for another project to "
                                    "load them from this card; left off when p2 has no room")
    p.add_argument("--rec", help="the flight recorder (PAD-1787), placed as " + modehook.REC_SO)
    p.add_argument("--workdir")
    p = sub.add_parser("remove")
    p.add_argument("card")
    p.add_argument("--workdir")
    p = sub.add_parser("inspect")
    p.add_argument("card")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "install":
            names = install(a.card, a.so, a.cfg[0] if a.cfg else None, a.port, a.workdir,
                            extra_cfgs=a.cfg[1:], assets=a.asset, extras=a.file, bundle=a.bundle,
                            rec=a.rec)
            print("[mode] installed %s into %s and hooked %s%s"
                  % (", ".join(names), MODE_DIR, GAME_MONITOR,
                     "; " + LEFT_OFF if LEFT_OFF else ""))
        elif a.cmd == "remove":
            names = remove(a.card, a.workdir)
            print("[mode] removed %s; %s restored"
                  % (", ".join(names) or "nothing", GAME_MONITOR))
        else:
            info = inspect(a.card)
            print("[mode] %s: %s, game_monitor %s"
                  % (MODE_DIR,
                     ("%d file(s): %s" % (len(info["files"]),
                                          ", ".join("%s %d B" % (k, v)
                                                    for k, v in sorted(info["files"].items()))))
                     if info["installed"] else "absent",
                     "hooked" if info["hooked"] else "stock"))
    except mk.Refused as e:
        print("[mode] refused: %s" % e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
