#!/usr/bin/env python3
"""mkjjpmodes.py - a JJP install ISO in, the same ISO with custom modes out (PAD-1337).

The JJP mode SDK runs custom modes inside a retail JJP game from outside its
binary (jjpmodes.c, MODES.md).  On the rig run_game.sh preloads it.  On a real
machine nothing preloads anything, so this writes an install ISO whose root
carries the SDK and one guarded line in scripts/rungame.sh that loads it:

  /jjpe/gen1/padmodes/jjpmodes.so      the runtime (built by buildmods.sh)
  /jjpe/gen1/padmodes/modes/           title.cfg + *.mode + the modes' own sound,
                                       picture and video files, as given
  /jjpe/gen1/padmodes/build.json       what was written, with sha256s
  /jjpe/gen1/scripts/padmodes.sh       exports LD_PRELOAD + JJP_MODS_DIR
  /jjpe/gen1/scripts/rungame.sh        + MODES_HOOK_LINES after runonce.sh

and nothing else changes.  JJP's own installer restores sda3 into BOTH root
slots, so only the sda3 pieces are replaced: no installer or boot-config edit
(unlike mkjjpmulti.py, whose building blocks this reuses).  The installer only
gunzip-tests the pieces, so the ISO installs as a stock one does.  A multi-boot
ISO in gives a multi-boot ISO out with modes in root A; title.cfg's `game` key
keeps them out of image 1's game.

Turning the modes off on a machine without reinstalling: create
/jjpe/perm/padmodes.off (padmodes.sh checks for it).

    mkjjpmodes.py check --modes DIR [--port PORT.json]
    mkjjpmodes.py code --modes DIR [--all]     (the modes' own C++ -> <name>.so; needs g++, root installs it)
    mkjjpmodes.py build --iso IN.iso --modes DIR --out OUT.iso [--port P.json] [--so jjpmodes.so]   (root, WSL)
        (no --so: the runtime is built from jjpmodes.c against the ISO's own glibc)
    mkjjpmodes.py inspect --iso OUT.iso
"""
import argparse
import collections
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def _ties():
    """tools/mode_ties/ties.py (PAD-2493): each game's shots and their inserts, and the keys that use them."""
    spec = importlib.util.spec_from_file_location(
        "pad_mode_ties", os.path.join(os.path.dirname(HERE), "mode_ties", "ties.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TIES = _ties()
sys.path.insert(0, HERE)

TOOL = "mkjjpmodes"
VERSION = "1"
JJPEDIR = "/jjpe/gen1"
PADMODES_DIR = JJPEDIR + "/padmodes"
MODES_HOOK = JJPEDIR + "/scripts/padmodes.sh"
RUNGAME = JJPEDIR + "/scripts/rungame.sh"
RUNONCE_LINE = "$JJPEDIR/scripts/runonce.sh"
ISO_MODES_DIR = "/jjp/padmodes"
OFF_SWITCH = "/jjpe/perm/padmodes.off"
SO_DEFAULT = "/var/tmp/jjpmodes.so"
#: the image's glibc, where the runtime is linked against it (buildmods.sh JJP_MODS_LIBDIR)
ROOT_LIBDIR = "/lib/x86_64-linux-gnu"
MODES_HOOK_MARK = "# PAD custom modes:"
MODES_HOOK_LINES = [
    "",
    MODES_HOOK_MARK + " the JJP mode SDK and its modes (padmodes.sh)",
    "[ -r $JJPEDIR/scripts/padmodes.sh ] && . $JJPEDIR/scripts/padmodes.sh",
]

PADMODES_SH = """#!/bin/sh
# PAD custom modes (PAD-1337).  Sourced by rungame.sh after runonce.sh, so the
# exports below reach ./game.  Loads the JJP mode SDK runtime with the modes in
# $JJPEDIR/padmodes/modes.  To turn the modes off without reinstalling, create
# %(off)s.
# PAD-1997: the logs sit on /jjpe/temp, its own partition, so they outlive a
# power cycle.  Each game start caps them: a log over 2 MB moves to .1 (the
# older .1 goes), and padboot.log gets one line naming what is installed.
_pl=${PAD_LOG_DIR:-/jjpe/temp}
for _pf in game.log jjpmodes.log padkeyclient.log padmodes_install.log padboot.log; do
    if [ -f "$_pl/$_pf" ] && [ "$(wc -c < "$_pl/$_pf")" -gt 2097152 ]; then
        cp "$_pl/$_pf" "$_pl/$_pf.1" && : > "$_pl/$_pf"
    fi
done
_pv=$(head -n 1 $JJPEDIR/padmodes/version.txt 2>/dev/null)
[ -e %(off)s ] && _pv="$_pv (switched off)"
echo "$(date '+%%F %%T') game start: ${_pv:-no PAD custom modes}" >> "$_pl/padboot.log" 2>/dev/null
unset _pl _pf _pv
if [ -r $JJPEDIR/padmodes/jjpmodes.so ] && [ ! -e %(off)s ]; then
    export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }$JJPEDIR/padmodes/jjpmodes.so"
    export JJP_MODS_DIR=$JJPEDIR/padmodes/modes
    echo "PAD custom modes: $(ls $JJPEDIR/padmodes/modes | grep -c '\\.mode$') mode(s), $(ls $JJPEDIR/padmodes/modes | grep -c '\\.stock$') changed game mode(s) loaded"
fi
""" % {"off": OFF_SWITCH}


class Refused(Exception):
    pass


# ============================================================================= USB stick
# A mode stick (PAD-1349): modes onto a machine with no reinstall.  The game's
# service menu Update USB screen has a hot fix: on that screen Plus, Minus, Plus,
# Minus asks "Press ENTER to apply HOTFIX", two ENTERs run scripts/hotfix.sh,
# and that runs /mnt/usb/hotfix/runme.sh with /bin/dash (as the game, root)
# and reboots.  Nothing is verified, and nothing outside what runme.sh writes
# changes: scores and settings in /jjpe/perm stay as they are.  The same stick
# turns the modes off, on, or takes them out again.
STICK_ACTIONS = ("install", "off", "on", "remove")
STICK_DIR = "hotfix"
STICK_LOG = "padmodes_install.log"
RUNME_SH = r"""#!/bin/dash
# PAD custom modes stick (mkjjpmodes.py stick, PAD-1349), written @WRITTEN@.
# Run by the game's own scripts/hotfix.sh from the service menu's Update USB
# screen (Plus, Minus, Plus, Minus, then ENTER twice); the game reboots after.
# Scores and the game's own settings in /jjpe/perm are never touched (only @OFF@,
# and on remove the Custom Code rows' own values, the pad_* files in vf/adj).
ACTION=@ACTION@
GAME=@GAME@
SRC=$(dirname "$0")
STICK=$(dirname "$SRC")
J=${JJPEDIR:-/jjpe/gen1}
OFF=${PAD_STICK_OFF:-@OFF@}            # the two overrides are for tests only
LOG=${PAD_STICK_LOG:-/jjpe/temp/@LOG@}
MARK='@MARK@'
ANCHOR='@ANCHOR@'
say() {
    echo "$(date '+%F %T') $*" >> "$LOG"
    echo "$(date '+%F %T') $*" >> "$STICK/@LOG@" 2>/dev/null
}
fail() { say "FAILED: $*"; exit 1; }
say "PAD custom modes stick: $ACTION${GAME:+ for $GAME} on $J"
if [ -n "$GAME" ] && [ ! -e "$J/$GAME/game" ]; then
    fail "this stick is for $GAME, and this machine has no $J/$GAME/game - nothing changed"
fi
unhook() {
    # rungame.sh without the hook lines (mkjjpmodes.strip_modes_hook)
    awk -v m="$MARK" '
        index($0, m) == 1 { h = 0; s = 1; next }
        s { s = 0; next }
        { if (h) print ""; h = 0 }
        $0 == "" { h = 1; next }
        { print }
        END { if (h) print "" }' "$J/scripts/rungame.sh" > "$J/scripts/rungame.sh.pad" || return 1
    cat "$J/scripts/rungame.sh.pad" > "$J/scripts/rungame.sh" && rm -f "$J/scripts/rungame.sh.pad"
}
case "$ACTION" in
off)
    mkdir -p "$(dirname "$OFF")" && touch "$OFF" || fail "could not create $OFF"
    sync; say "modes OFF ($OFF created); a stick with 'on' turns them back on"
    ;;
on)
    rm -f "$OFF"; sync; say "modes ON ($OFF removed)"
    ;;
remove)
    say "removes: $(head -n 1 "$J/padmodes/version.txt" 2>/dev/null || echo 'no version file')"
    if grep -q "^$MARK" "$J/scripts/rungame.sh"; then unhook || fail "could not edit rungame.sh"; fi
    rm -rf "$J/padmodes" "$J/scripts/padmodes.sh"
    rm -f "$J"/${GAME:-*}/vf/adj/pad_*      # PAD-2019: the values of the Custom Code rows
    sync; say "modes REMOVED: $J/padmodes gone, Custom Code settings cleared, rungame.sh as shipped"
    ;;
install)
    [ -r "$SRC/padmodes/jjpmodes.so" ] || fail "no padmodes/jjpmodes.so on the stick"
    if [ -r "$J/padmodes/version.txt" ]; then say "replaces: $(head -n 1 "$J/padmodes/version.txt")"
    elif [ -d "$J/padmodes" ]; then say "replaces: custom modes from before version numbers"
    else say "replaces: nothing (first install)"; fi
    ( cd "$SRC" && sha256sum -c --quiet padmodes.sha256 ) >> "$LOG" 2>&1 \
        || fail "a file on the stick does not match what was written (copy it again)"
    if ! grep -q "^$MARK" "$J/scripts/rungame.sh"; then
        n=$(awk -v a="$ANCHOR" '{ t = $0; gsub(/^[ \t]+|[ \t]+$/, "", t) } t == a { n++ } END { print n + 0 }' "$J/scripts/rungame.sh")
        [ "$n" = 1 ] || fail "rungame.sh has $n '$ANCHOR' lines, not 1 - not edited, nothing changed"
    fi
    rm -rf "$J/padmodes.new" && mkdir -p "$J/padmodes.new" \
        && cp -r "$SRC/padmodes/." "$J/padmodes.new/" || fail "could not copy the modes"
    chown -R 0:0 "$J/padmodes.new"; chmod 0755 "$J/padmodes.new/jjpmodes.so"
    find "$J/padmodes.new/modes" -type f -exec chmod 0644 {} + 2>/dev/null
    chmod 0644 "$J/padmodes.new/build.json" "$J/padmodes.new/version.txt" 2>/dev/null
    rm -rf "$J/padmodes" && mv "$J/padmodes.new" "$J/padmodes" || fail "could not put the modes in place"
    cp "$SRC/padmodes.sh" "$J/scripts/padmodes.sh" && chmod 0755 "$J/scripts/padmodes.sh" \
        || fail "could not write scripts/padmodes.sh"
    if ! grep -q "^$MARK" "$J/scripts/rungame.sh"; then
        awk -v a="$ANCHOR" -v m='@HOOK1@' -v g='@HOOK2@' '
            { print; t = $0; gsub(/^[ \t]+|[ \t]+$/, "", t) }
            t == a { print ""; print m; print g }' "$J/scripts/rungame.sh" > "$J/scripts/rungame.sh.pad" \
            && cat "$J/scripts/rungame.sh.pad" > "$J/scripts/rungame.sh" && rm -f "$J/scripts/rungame.sh.pad" \
            || fail "could not hook rungame.sh"
    fi
    rm -f "$OFF"
    sync
    say "INSTALLED $(ls "$J/padmodes/modes" | grep -c '\.mode$') mode(s): @NAMES@"
    say "version: $(head -n 1 "$J/padmodes/version.txt" 2>/dev/null)"
    ;;
*)
    fail "unknown action $ACTION"
    ;;
esac
exit 0
"""

STICK_README = """PAD custom modes stick: %(what)s
Written %(written)s by mkjjpmodes.py %(version)s.

1. Copy the folder "hotfix" (and this file) to the top of a USB stick (FAT32).
2. Machine on, coin door open: open the service menu and go to its USB update
   screen (Software Update > USB Update), stick in. It says "No update data
   was found"; that is expected.
3. Hold the LEFT FLIPPER button and, still holding it, press
   Plus, Minus, Plus, Minus. It asks "Press ENTER to apply HOTFIX".
   Press ENTER, then ENTER again.
4. The game reboots. Take the stick out. What happened is written to
   %(log)s on the stick (and /jjpe/temp/%(log)s on the machine).

Scores, audits and settings are not touched. This stick only runs on
%(game)s.
"""


def stick(a):
    """A USB stick folder that installs the modes (or turns them off/on, or removes them) through
    the game's own Update USB hot fix.  No root, no ISO: plain files, any OS."""
    action = a.action
    written = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out = os.path.abspath(a.out)
    hot = os.path.join(out, STICK_DIR)
    if os.path.exists(hot) and not a.force:
        raise Refused("%s already exists (--force replaces it)" % hot)
    game = a.game or ""
    modes, names = [], ""
    if action == "install":
        if not a.modes:
            raise Refused("install needs --modes")
        so = a.so
        if not so and a.iso:
            so = runtime(argparse.Namespace(iso=a.iso, out=os.path.join(tempfile.mkdtemp(prefix="padmodes_rt_"), "jjpmodes.so"),
                                            workdir=None, cache_dir=None), quiet=True)
        so = os.path.abspath(so or SO_DEFAULT)
        if not os.path.isfile(so):
            raise Refused("%s does not exist - build it with buildmods.sh, or give --iso (the stock ISO) "
                          "and it is built against the game's own glibc" % so)
        with open(so, "rb") as f:
            if f.read(4) != b"\x7fELF":
                raise Refused("%s is not an ELF library" % so)
        port = json.load(open(a.port)) if a.port else None
        modes, problems = check_modes(a.modes, port)
        if port:
            write_shot_lamps(a.modes, modes, port)          # PAD-2493
        for p in problems:
            print("problem: " + p)
        if problems and not a.force:
            raise Refused("%d problem(s) in %s (--force writes it anyway)" % (len(problems), a.modes))
        if not modes and not os.path.isfile(os.path.join(a.modes, FEED_CFG)) \
                and not os.path.isfile(os.path.join(a.modes, BUTTONS_CFG)) \
                and not os.path.isfile(os.path.join(a.modes, SPEAKER_CFG)) \
                and not any(f.endswith(".stock") for f in os.listdir(a.modes)) \
                and not os.path.isfile(os.path.join(a.modes, CLIPS_CFG)) \
                and not os.path.isfile(os.path.join(a.modes, SOUNDS_CFG)) \
                and not os.path.isfile(os.path.join(a.modes, THEMES_CFG)) \
                and not os.path.isfile(os.path.join(a.modes, LIGHTS_FILE)) \
                and not os.path.isfile(os.path.join(a.modes, SEED_FILE)) \
                and not access_on(a.modes) \
                and not folder_play_alone(a.modes, port) \
                and not attract_items(a.modes):     # PAD-2138 accessibility, PAD-2135 clips, PAD-2139 light shows, PAD-2140 default settings, PAD-2136 attract items: alone too
            raise Refused("no .mode files or .stock files in %s" % a.modes)
        tc = os.path.join(a.modes, "title.cfg")
        if not game and os.path.isfile(tc):
            with open(tc, encoding="utf-8") as f:
                game = next((v for _n, k, v in parse_cfg(f.read()) if k == "game"), "")
        names = ", ".join(m.get("name") or m["file"] for m in modes) or (
            "the score feed" if os.path.isfile(os.path.join(a.modes, FEED_CFG)) else
            "remote buttons" if os.path.isfile(os.path.join(a.modes, BUTTONS_CFG)) else
            "the speaker" if os.path.isfile(os.path.join(a.modes, SPEAKER_CFG)) else
            "random clips" if os.path.isfile(os.path.join(a.modes, CLIPS_CFG)) else
            ", ".join(dict(PLAY_WORDS)[k] for k in folder_play_alone(a.modes, port)) or "no modes, only options")
        versions = content_version(a.modes, getattr(a, "pad_version", None))
    if not re.match(r"^[A-Za-z0-9_.-]*$", game):
        raise Refused("game %r: letters, digits, _ . - only" % game)
    if not game and not a.any_game:
        raise Refused("which game is this stick for? title.cfg's 'game' key or --game "
                      "(--any-game writes one that runs on any title)")
    if os.path.exists(hot):
        shutil.rmtree(hot)
    os.makedirs(hot)

    def write(rel, data, binary=False):
        p = os.path.join(hot, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data if binary else data.encode("utf-8"))
        return p

    sums = []
    if action == "install":
        def put(src, rel):
            with open(src, "rb") as f:
                data = f.read()
            write(rel, data, binary=True)
            sums.append((hashlib.sha256(data).hexdigest(), rel))
        put(so, "padmodes/jjpmodes.so")
        for fn, p in folder_files(a.modes):       # .mode, .stock, title.cfg and the modes' own media
            put(p, "padmodes/modes/" + fn)
        manifest = collections.OrderedDict([
            ("tool", TOOL), ("version", VERSION), ("written", written), ("via", "usb hot fix"),
            ("game", game),
            ("modes", [collections.OrderedDict((k, m_.get(k, "")) for k in ("file", "name", "start", "seconds", "points"))
                       for m_ in modes]),
            ("media", [fn for fn, _p in folder_files(a.modes) if media_kind(fn) and "/" not in fn]),
            ("so_sha256", sums[0][0]),
        ])
        manifest.update(versions)                 # PAD-1997: content_version, pad_version, version_line
        vt = (versions["version_line"] + "\n").encode()
        write("padmodes/version.txt", vt, binary=True)
        sums.append((hashlib.sha256(vt).hexdigest(), "padmodes/version.txt"))
        bj = (json.dumps(manifest, indent=1) + "\n").encode()
        write("padmodes/build.json", bj, binary=True)
        sums.append((hashlib.sha256(bj).hexdigest(), "padmodes/build.json"))
        write("padmodes.sh", PADMODES_SH)
        write("padmodes.sha256", "".join("%s  %s\n" % s for s in sums))
    runme = RUNME_SH
    for k, v in (("@WRITTEN@", written), ("@ACTION@", action), ("@GAME@", game), ("@OFF@", OFF_SWITCH),
                 ("@LOG@", STICK_LOG), ("@MARK@", MODES_HOOK_MARK), ("@ANCHOR@", RUNONCE_LINE),
                 ("@HOOK1@", MODES_HOOK_LINES[1]), ("@HOOK2@", MODES_HOOK_LINES[2]),
                 ("@NAMES@", names.replace("'", "").replace('"', "").replace("$", "").replace("`", ""))):
        runme = runme.replace(k, v)
    write("runme.sh", runme)
    what = {"install": "install %d mode(s): %s" % (len(modes), names), "off": "turn the custom modes OFF",
            "on": "turn the custom modes back ON", "remove": "take the custom modes out"}[action]
    with open(os.path.join(out, "PADMODES_README.txt"), "wb") as f:
        f.write((STICK_README % {"what": what, "written": written, "version": VERSION, "log": STICK_LOG,
                                 "game": game or "any JJP title"}).replace("\n", "\r\n").encode())
    print("wrote %s: %s%s" % (hot, what, " (%s only)" % game if game else ""))
    if action == "install":
        print("version: %s" % versions["version_line"])
    return 0


def pad_app_version():
    """PAD's own version (pinball_decryptor/__init__.py beside this tools folder), or ''."""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pinball_decryptor", "__init__.py")
    try:
        with open(p, encoding="utf-8") as f:
            m = re.search(r'^__version__\s*=\s*["\']([^"\']+)', f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def content_version(mode_dir, pad_version=None):
    """PAD-1997: what a build of *mode_dir* is called, for the machine and the logs.  The content
    version is title.cfg's 'version', else 'build ' and 8 hex of the folder's files (any change
    to a mode, a picture or a sound gives a new one).  The label is the modes' game_type (the
    start menu's name for them), else the folder's name.  -> {content_version, content_sha256,
    pad_version, version_line}; version_line is plain ASCII, the line the machine shows."""
    h = hashlib.sha256()
    for fn, p in folder_files(mode_dir):
        h.update(fn.encode("utf-8") + b"\0" + sha256_file(p).encode() + b"\n")
    digest = h.hexdigest()
    label, ver = "", ""
    tc = os.path.join(mode_dir, "title.cfg")
    if os.path.isfile(tc):
        with open(tc, encoding="utf-8", errors="replace") as f:
            ver = next((v for _n, k, v in parse_cfg(f.read()) if k == "version"), "")
    for fn, p in folder_files(mode_dir):
        if fn.endswith(".mode") and not label:
            with open(p, encoding="utf-8", errors="replace") as f:
                label = next((v for _n, k, v in parse_cfg(f.read()) if k == "game_type"), "")
    if not label:
        label = os.path.basename(os.path.normpath(mode_dir))
    small = ("a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to")
    label = " ".join((w.lower() if i and w.lower() in small else w.capitalize()) if w.isupper() else w
                     for i, w in enumerate(label.split()))
    cv = ver.strip() or "build " + digest[:8]
    pv = pad_version if pad_version is not None else pad_app_version()
    line = "%s %s%s" % (label, cv, " / PAD %s" % pv if pv else "")
    line = "".join(c for c in line if " " <= c <= "~")[:80]
    return collections.OrderedDict([("label", label), ("content_version", cv), ("content_sha256", digest),
                                    ("pad_version", pv), ("version_line", line)])


# ============================================================================= mode files
#: every key jjpmodes.c reads (apply_kv), and what its value is
KEYS = collections.OrderedDict([
    ("name", "text"), ("title", "text"), ("start", "switches"), ("start_count", "int"),
    ("shots", "switches"), ("points", "int"), ("seconds", "int"), ("complete", "int"),
    ("complete_points", "int"), ("sound_start", "sound_or_file"), ("sound_shot", "sound_or_file"),
    ("sound_end", "sound_or_file"), ("sound_complete", "sound_or_file"),
    ("sound_channel", ("fanfare", "fx", "speech", "music")), ("sound_like", "sound"), ("music_like", "sound"),
    ("music", "sound_or_file"), ("picture", "picture_file"), ("picture_at", "box"),
    ("video", "video_file"), ("video_at", "box"), ("video_loop", ("yes", "no")),
    # PAD-2492: a clip after the mode has ended, and other sounds in the operator's music modes 2 to 8
    ("video_end", "video_file"), ("video_end_at", "box"), ("sound_by_mode", "sound_by_mode"),
    ("lamps", "lamps"), ("lamp_color", "rgb"),
    ("lamp_blink", "int"), ("font_title", "font"), ("font_value", "font"), ("font_timer", "font"),
    ("title_color", "rgba"), ("value_color", "rgba"), ("timer_color", "rgba"), ("panel_color", "rgba"),
    ("game_modes", ("hold", "pause", "end", "ignore")),
    ("hold_multiballs", ("yes", "no")), ("allow_game_modes", "text"),
    ("panel", ("middle", "bottom", "top", "none")),
    # PAD-1515: the layout editor's places: the panel's box (% of the screen; it takes the panel word's
    # place) and its three lines' boxes (% of the panel), each line fitted into its box
    ("panel_at", "box"), ("title_at", "box"), ("value_at", "box"), ("timer_at", "box"),
    # PAD-1353: balls and coils
    ("multiball", "multiball"), ("multiball_on", "multiball_on"),
    # PAD-2010: one ball left ends a multiball mode (one_ball), or it plays on to the ball's end (last_ball)
    # PAD-2437: every ball of the multiball is launched from the shooter lane by itself
    ("auto_launch", ("yes", "no")),
    ("multiball_until", ("one_ball", "last_ball")), ("add_ball", "add_ball"), ("ball_save", "ball_save"),
    # PAD-1971: a clean choreography: the game's own sounds while it runs, its ball held from its start, and
    # where an earned start begins (the next ball on one of these switches)
    ("game_sounds", "game_sounds"), ("hold_ball", ("yes", "no")), ("start_at", "switches"),
    # PAD-1982: how far the music dips under a callout
    ("music_duck", "music_duck"),
    # PAD-1987: the game's own score bar over the stage (jm_hud)
    ("hud", ("yes", "no")),
    ("coil_start", "coil_pulse"), ("coil_shot", "coil_pulse"), ("coil_complete", "coil_pulse"),
    ("coil_hold", "coil_hold"), ("coil_hold_on", "hold_on"),
    # PAD-1354 start rules (jjpmodes.c "start rules")
    ("start_on", "events"), ("start_after", "after"), ("start_score", "int"),
    ("start_combo", "switches"), ("combo_seconds", "int"),
    ("start_count_reset", ("game", "ball")), ("start_once", ("no", "ball", "game")),
    # PAD-1384: its own C++ - <name>.cpp, built to <name>.so in the mode folder (modes/sdk/jjp_mode.h)
    ("code", "code"),
    # PAD-1674: a video mode (the app's Video modes editor; <slug>.vmpack / .vmcfg and its files beside it), and
    # where its ball is held: a ball holder's global (BallHolder: vuk_tv...), none, or empty (the start switch's)
    ("video_mode", "code"), ("video_hold", "code"),
    # PAD-1508: Spike 2's rules, carried over (MODES.md "Spike 2's rules")
    ("shot_points", "shot_points"), ("points_ladder", ("fixed", "rising")), ("end_shots", "switches"),
    ("penalty", "penalty"), ("start_max", "int"), ("cooldown", "int"), ("start_also", "start_also"),
    ("start_needs", "needs"), ("sound_at", "sound_at"), ("sound_files", "sound_files"), ("music_files", "sound_files"), ("sound_shot_every", "int"),
    ("lamp_pattern", ("solid", "blink", "pulse", "chase")),
    # PAD-1508 run 2: a mode in a game mode's place; a mode inside another (Spooky only)
    ("in_place_of", "in_place"), ("inside", "no_inside"),
    # PAD-1512: the game's modes played (a wizard mode's rule), its progress board, a game type
    ("start_all", "played"), ("start_all_count", "int"), ("progress", "progress"), ("progress_picture", "picture_file"), ("progress_at", "box"),
    ("progress_seconds", "int"), ("game_type", "game_type"),
    # PAD-1992: a challenge game (the game ends with its game type's mode) and its own score table
    ("game_over", ("yes", "no")), ("score_table", "int"), ("score_table_title", "text"),
    ("score_table_picture", "picture_file"), ("score_table_picture_at", "box"), ("score_table_at", "box"),
    ("score_table_panel_color", "rgba"), ("score_table_title_color", "rgba"), ("score_table_line_color", "rgba"),
    ("score_table_font_title", "font"), ("score_table_font_line", "font"),
    ("score_table_every", "int"), ("score_table_seconds", "int"),
    # PAD-2019: a row of its own under CUSTOM CODE in the game's SETTINGS menu, read with jm_setting
    ("setting", "setting"),
    # PAD-2130: no: the mode plays as written whatever the handicap and difficulty rows say
    ("use_handicap", ("yes", "no")),
    # PAD-2137: online co-op counts this mode adds to (MODES.md "Online co-op")
    ("online", "online"),
    # PAD-2493: picked from a list of modes, what ends it, and its scoring shots lit (tools/mode_ties/ties.py)
    ("starts_on", ("shot", "select")), ("select_title", "select_title"), ("ends_on", "ends_on"),
    ("light_shots", "light_shots"),
])
#: keys a mode file may give on several lines, and how many lines the runtime takes (PAD-1508)
REPEATABLE = {"shot_points": 8, "start_also": 3, "sound_at": 8, "progress": 32, "setting": 16, "online": 8,
              "sound_by_mode": 16}
#: title.cfg keys given on several lines (PAD-1515)
TITLE_REPEATABLE = ("screen_move", "screen_hide", "stock_setting", "attract_item", "practice_row", "shot_lamp")
#: start_on words -> the game's Hook<...>::list each one needs (jjpmodes.c EVENTS)
START_EVENTS = collections.OrderedDict([
    ("ball_start", "HookBallStart_"), ("first_ball", "HookFirstBall_"), ("last_ball", "HookLastBall_"),
    ("valid_playfield", "HookValidPlayfield_"), ("ball_saved", "HookBallSave_"),
    ("extra_ball", "HookExtraBallAwarded_"), ("multiball_end", "HookMultiballEnd_"),
])
#: keys that start a mode on their own
START_RULES = ("start", "start_on", "start_after", "start_score", "start_combo", "in_place_of", "start_all", "game_type")


def start_text(m):
    """What starts a mode, for a summary line: its start switches and any start rules."""
    parts = [m["start"]] if m.get("start") else []
    for k, label in (("start_on", "on"), ("start_after", "after"), ("start_score", "score"), ("start_combo", "combo"),
                     ("in_place_of", "in place of"), ("start_all", "after all of"), ("game_type", "game type")):
        if m.get(k):
            parts.append("%s %s" % (label, m[k]))
    return "; ".join(parts)
#: keys only title.cfg takes
TITLE_KEYS = collections.OrderedDict([
    ("shot_lamp", "shot_lamp"),                      # PAD-2493: a shot and the inserts that mark it, a line each
    ("game", "text"), ("ingame_state", "int"), ("background_modes", "modes"),
    # PAD-1997: what the owner calls this version of the folder: the stick and the build show it on the machine
    ("version", "text"),
    ("coil_holds", ("on", "off")),
    ("saved_progress", ("on", "off")),                             # PAD-2133: the SAVED PROGRESS row on or off
    ("input_trace", ("on", "off")),                                # PAD-1805: jjp_trace.c reads it
    ("game_type_normal", "text"), ("game_type_title", "text"),     # PAD-1512: the attract menu's lines
    # PAD-1512: the attract menu's look (MODES.md "The game type menu's look")
    ("game_type_hint", "text"), ("game_type_at", "box"),
    ("game_type_panel_color", "rgba"), ("game_type_bar_color", "rgba"), ("game_type_title_color", "rgba"),
    ("game_type_item_color", "rgba"), ("game_type_pick_color", "rgba"), ("game_type_pick_bar_color", "rgba"),
    ("game_type_hint_color", "rgba"),
    ("game_type_font_title", "font"), ("game_type_font_item", "font"), ("game_type_font_hint", "font"),
    ("game_type_picture", "picture_file"), ("game_type_picture_at", "box"),
    # PAD-1515: the menu's heading, its lines and its hint, each a box in % of the menu's box
    ("game_type_title_at", "box"), ("game_type_lines_at", "box"), ("game_type_hint_at", "box"),
    # PAD-1515: the game's own screen: a part it draws (a sprite, an animation, a movie, a font: the game's
    # object that holds it, by its exported name) moved, scaled or hidden (MODES.md "The game's own screen")
    ("screen_move", "screen_move"), ("screen_hide", "screen_hide"),
    # PAD-1987: where the game's score bar is: its top (% of the screen) and the part that marks it
    ("hud_bar", "hud_bar"),
    # PAD-2019: a stock CUSTOM CODE row's default, or "off the card" (the Service menu tab's ticks)
    ("stock_setting", "stock_setting"),
    # PAD-2130: a handicap row per player, a difficulty row for every player (MODES.md "Handicap and difficulty")
    ("handicap", "handicap"), ("difficulty", "difficulty"),
    # PAD-2137: a Co-op Play row: Off, Co-op, Teams (MODES.md "Co-op and teams")
    ("handicap_levels", "handicap_levels"), ("handicap_ball_save", "handicap_ball_save"),      # PAD-2496
    ("coop", "coop"),
    ("awards", "awards"), ("characters", "characters"),                                        # PAD-2496
]+[("character%d" % n, "character") for n in range(1, 9)]+[
    # PAD-2131: a Prolonged Competition row: Off / On, Off again at power on (MODES.md "Prolonged Competition")
    ("competition", "competition"),
    # PAD-2132: a player picks one mode on the attract menu and plays only it (MODES.md "Practice mode")
    ("practice", "practice"),
    # PAD-2372: that menu's lines, countdown and words (MODES.md "The practice menu's order")
    ("practice_row", "practice_row"), ("practice_count", "practice_count"),
    ("practice_title", "practice_text"), ("practice_normal", "practice_text"),
    # PAD-2164: an Inactivity Pauses Timers row: Off / On, On by default (MODES.md "Inactivity pauses timers")
    ("idle_pause", "idle_pause"),
    ("quiet_hours", "quiet_hours"),               # PAD-2488
    ("captions", "captions"),                     # PAD-2489
    # PAD-2138: colour-blind insert colours and spoken scores (MODES.md "Accessibility")
    ("colour_blind", "colour_blind"), ("spoken_scores", "spoken_scores"),
    ("lamp_colours", "lamp_colours"),             # PAD-2635
    # PAD-2136: the owner's photos, clips and text cards, a round of them in the game's attract
    # (MODES.md "Your photos, clips and text cards in attract")
    ("attract_item", "attract_item"), ("attract_every", "attract_every"), ("attract_champions", ("on", "off")),
])
#: how many screen_move + screen_hide lines the runtime takes (jjpmodes.c GS_MOVES)
MAX_SCREEN_LINES = 64
#: PAD-2136: attract items (jjp_attract.c AT_MAX, AT_TEXT_LINES, its text[][64] and file[160]); every
#: runtime takes the same
ATTRACT_MAX_ITEMS = 16
ATTRACT_TEXT_LINES = 6
ATTRACT_LINE_CHARS = 63
ATTRACT_FILE_CHARS = 159
ATTRACT_PICTURE_SECONDS = 6
ATTRACT_EVERY = (5, 3600, 60)            # least, most, default seconds between rounds
ATTRACT_MAX_SECONDS = 600
#: keys a .stock file takes (jjpmodes.c apply_stock_kv): one of the GAME's own modes, changed (PAD-1351)
STOCK_KEYS = collections.OrderedDict([
    ("mode", "stockmode"), ("seconds", "int"), ("points", "int"), ("points_x", "decimal"),
    ("shots_off", "shots"), ("shots_add", "shotadds"),
])
MAX_MODES, MAX_LIST, MAX_SHOT_SWITCHES, MAX_STOCK = 24, 24, 96, 32
MAX_ALL, MAX_GAME_TYPES = 32, 9     # jjpmodes.c: start_all names / progress lines; game types on the menu
MODE_FILES = (".mode", ".stock")
#: a mode's own files (PAD-1352): what the runtime's Allegro / FFmpeg read, by extension
MEDIA_EXTS = {
    "sound_file": ("wav", "ogg", "flac", "opus"),
    "picture_file": ("png", "jpg", "jpeg", "bmp", "tga"),
    "video_file": ("webm", "mkv", "mp4"),
}
_INT = re.compile(r"^-?[0-9][0-9,_]*$")
_BOX = re.compile(r"^\s*-?[0-9.]+%?([ ,\t]+-?[0-9.]+%?){3}\s*$")


def media_kind(fn):
    """'sound_file' / 'picture_file' / 'video_file' for a file name by its extension, or None."""
    ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
    for kind, exts in MEDIA_EXTS.items():
        if ext in exts:
            return kind
    return None


def _attract_sound(rest, table):
    """PAD-2836: the `sound=<file>` *rest* starts with -> (problem or None, its file or "", what follows it)."""
    if not rest.startswith("sound="):
        return None, "", rest
    word, _, after = rest[6:].partition(" ")
    if not table.get("sound_file"):
        return "this game's attract items have no sound of their own", "", after
    if not word:
        return "sound= needs a sound file of the mode folder", "", after
    if "/" in word or "\\" in word:
        return "%s: a file of the mode folder, by its name alone" % word, "", after
    if len(word) > ATTRACT_FILE_CHARS:
        return "the sound's file name is longer than %d letters" % ATTRACT_FILE_CHARS, "", after
    if "." not in word or word.rsplit(".", 1)[-1].lower() not in table["sound_file"]:
        return "%s is not a sound this game plays (%s)" % (word, ", ".join(table["sound_file"])), "", after
    return None, word, after.strip()


def parse_attract_item(v, exts=None):
    """title.cfg `attract_item = <picture or clip> [seconds] [sound=<file>]` or
    `text [seconds] [sound=<file>] <line>|<line>` ->
    (problem or None, {kind: picture|clip|text, file, seconds, lines, sound}). *exts* = {media kind: extensions}
    a runtime plays (MEDIA_EXTS by default; no sound_file in it = its items are silent). seconds 0 = a picture's 6,
    a clip to its end."""
    table = exts or MEDIA_EXTS
    w = (v or "").strip()
    if not w:
        return "needs a picture, a clip or text", None
    first, _, rest = w.partition(" ")
    rest = rest.strip()
    if first.lower() == "text":
        m = re.match(r"^(\d+)\s+(.*)$", rest)
        secs, words = (int(m.group(1)), m.group(2)) if m else (0, rest)
        bad, sound, words = _attract_sound(words, table)
        if bad:
            return bad, None
        lines = [x.strip() for x in words.split("|")]
        if not words.strip() or not any(lines):
            return "text needs words: text <seconds> <line>|<line>", None
        if len(lines) > ATTRACT_TEXT_LINES:
            return "text takes up to %d lines" % ATTRACT_TEXT_LINES, None
        if any(len(x) > ATTRACT_LINE_CHARS for x in lines):
            return "a text line takes up to %d letters" % ATTRACT_LINE_CHARS, None
        if secs > ATTRACT_MAX_SECONDS:
            return "seconds is 1 to %d" % ATTRACT_MAX_SECONDS, None
        return None, {"kind": "text", "file": "", "seconds": secs or ATTRACT_PICTURE_SECONDS, "lines": lines,
                      "sound": sound}
    if "/" in first or "\\" in first:
        return "%s: a file of the mode folder, by its name alone" % first, None
    if len(first) > ATTRACT_FILE_CHARS:
        return "the file name is longer than %d letters" % ATTRACT_FILE_CHARS, None
    ext = first.rsplit(".", 1)[-1].lower() if "." in first else ""
    kind = next((k for k in ("picture_file", "video_file") if ext in table.get(k, ())), None)
    if kind is None:
        return "%s is not a picture or clip this game plays (%s)" % (
            first, ", ".join(table.get("picture_file", ()) + table.get("video_file", ()))), None
    secs, sound = 0, ""
    at = re.search(r"(?:^|(?<=\s))sound=", rest)
    if at:
        bad, sound, after = _attract_sound(rest[at.start():], table)
        if bad or after:
            return bad or "nothing goes after the sound", None
        rest = rest[:at.start()].strip()
    if rest:
        if not re.match(r"^\d+$", rest):
            return "after the file, only its seconds%s" % (" and its sound" if table.get("sound_file") else ""), None
        secs = int(rest)
        if not 1 <= secs <= ATTRACT_MAX_SECONDS:
            return "seconds is 1 to %d" % ATTRACT_MAX_SECONDS, None
    if kind == "picture_file":
        return None, {"kind": "picture", "file": first, "seconds": secs or ATTRACT_PICTURE_SECONDS, "lines": [],
                      "sound": sound}
    return None, {"kind": "clip", "file": first, "seconds": secs, "lines": [], "sound": sound}


def is_sound_file(v):
    """A sound_* value naming a file of the mode's own (as jjpmodes.c's is_media_file reads it)."""
    return media_kind(v) == "sound_file"
_HEX = re.compile(r"^#?[0-9A-Fa-f]+$")
_DEC = re.compile(r"^[0-9]+(\.[0-9]+)?$")


SHOT_LAMPS_CFG = "shotlamps.cfg"      # PAD-2493: write_shot_lamps
MAX_CFG_LINE = 4096     # jjpmodes.c's MAX_CFG_LINE


def parse_cfg(text):
    """`key = value` lines -> [(lineno, key, value)] as jjpmodes.c reads them (# and ; comment
    lines, a trailing ' #' comment)."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s[0] in "#;" or "=" not in s:
            continue
        k, v = s.split("=", 1)
        v = v.strip()
        if " #" in v:
            v = v.split(" #", 1)[0].strip()
        out.append((n, k.strip(), v))
    return out


def _names(v):
    return [t for t in re.split(r"[ ,\t]+", v) if t]


def _coil_problem(name, want, port):
    """A coil a mode names, against the port's `coils` (jjpport.py coil_rules)."""
    if not name.startswith("coil_"):
        return "%s is not a coil name (coil_...)" % name
    coils = {c["symbol"]: c for c in (port or {}).get("coils", [])}
    if not coils:
        return None
    c = coils.get(name)
    if c is None:
        return "not in %s: %s" % (port.get("title", "this game"), name)
    if not c["pulse"]:
        return "%s is one of the game's own ball, flipper, power or motor coils: a mode may not fire it" % name
    if want == "hold" and not c["hold"]:
        return "%s is not built to stay on (a magnet, diverter, post, gate, shaker or light): a mode may only pulse it" % name
    return None


def _int_in(v, lo, hi, what):
    if not _INT.match(v):
        return "%s must be a whole number" % what
    return None if lo <= int(v.replace(",", "").replace("_", "")) <= hi else "%s must be %d-%d" % (what, lo, hi)


def progress_box(words):
    """A progress line's words -> (its words without a box, its box "x y w h" or None) (PAD-1515):
    four numbers after its pictures are the pane's own box, % of the screen."""
    if len(words) >= 6 and all(_NUMW.match(w) for w in words[-4:]):
        return words[:-4], " ".join(words[-4:])
    return words, None


_NUMW = re.compile(r"^-?[0-9.]+%?$")
_PART = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


HOLD_MAX_S = 60      # jjpmodes.c HOLD_MAX_S: a held ball goes on after this


SETTING_KEY = re.compile(r"^[a-z0-9_]{1,23}$")
SETTING_RANGE = re.compile(r"^(-?\d+)\s*-\s*(-?\d+)(?:\s+by\s+(\d+))?$")
SETTING_LABEL_MAX, SETTING_HELP_MAX, SETTING_VALUES_MAX = 32, 63, 64


def parse_setting(v):
    """PAD-2019 `setting = key | Label | values | default | help` -> (problem or None, row dict).
    The runtime (jjpmodes.c cc_declare) reads it the same way: values are names ("Off, On") or
    numbers ("3-8", "5-60 by 5"); the default is one of them (else the first)."""
    f = [x.strip() for x in v.split("|", 4)]
    if len(f) < 3 or not all(f[:3]):
        return "must be key | Label | values [| default | help]", None
    key, label, vals = f[0], f[1], f[2]
    default, help_ = (f[3] if len(f) > 3 else ""), (f[4] if len(f) > 4 else "")
    if not SETTING_KEY.match(key):
        return "key %s must be 1-23 of a-z, 0-9 and _" % key, None
    if len(label) > SETTING_LABEL_MAX:
        return "label is %d characters; the menu has room for %d" % (len(label), SETTING_LABEL_MAX), None
    if len(help_) > SETTING_HELP_MAX:
        return "help is %d characters; the menu's help line has room for %d" % (len(help_), SETTING_HELP_MAX), None
    m = SETTING_RANGE.match(vals)
    if m:
        a, z, st = int(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
        if st < 1 or z < a or (z - a) // st + 1 > SETTING_VALUES_MAX:
            return "values %s must be a range of 2 to %d numbers" % (vals, SETTING_VALUES_MAX), None
        names = [str(n) for n in range(a, z + 1, st)]
    else:
        names = [x.strip() for x in vals.split(",") if x.strip()]
    if not 2 <= len(names) <= SETTING_VALUES_MAX:
        return "values must be 2 to %d names (Off, On) or a range (3-8, 5-60 by 5)" % SETTING_VALUES_MAX, None
    if default and default.lower() not in [n.lower() for n in names]:
        return "default %s is not one of its values" % default, None
    d = [n.lower() for n in names].index(default.lower()) if default else 0
    return None, {"key": key, "label": label, "values": names, "default": d, "help": help_, "numeric": bool(m)}


#: PAD-2019: the rows the runtime adds to CUSTOM CODE for the stock game (jjpmodes.c cc_stock, word for
#: word): key, label, values, default, help (the runtime adds "<default> by default.")
STOCK_SETTINGS = (
    ("lanepause", "Pause Timers in Shooter Lane", "Off, On", "Off", "Timers and hurry-ups wait for the plunge."),
)
STOCK_OFF = "off the card"

# ---- PAD-2130: a handicap for each player and a difficulty for every player --------------------------------------
# The same rows and sums on every runtime (jjpmodes.c hc_*, the Spooky and PB runtimes): MODES.md "Handicap and
# difficulty". They change our modes only: a mode's seconds and ball saves are the level's share of what the file
# says, its shots to finish (complete) and starts needed (start_count above 1) the other way round.
#: handicap levels, the lowest the hardest; the time share of each (the count share is 200 - it)
HANDICAP_LEVELS = (-3, -2, -1, 0, 1, 2, 3)
HANDICAP_TIME = (70, 80, 90, 100, 110, 120, 130)
#: the players a row each
HANDICAP_PLAYERS = 4
#: Spike 2's GAME DIFFICULTY presets (plugins/stern/handicap.py DIFF_TIMER_PCT, Medium the file as written)
DIFFICULTY_NAMES = ("Very Easy", "Easy", "Medium", "Hard", "Extra Hard")
DIFFICULTY_KEYS = ("very_easy", "easy", "medium", "hard", "extra_hard")
DIFFICULTY_TIME = (125, 110, 100, 90, 75)
DIFFICULTY_MEDIUM = 2
#: the rows (jjpmodes.c hc_rows, word for word): key, label, help without its "<default> by default."
HANDICAP_ROW = ("hcap%d", "Player %d Handicap", "Player %d's custom modes: + easier, - harder.")
DIFFICULTY_ROW = ("difficulty", "Custom Mode Difficulty", "Makes custom modes easier or harder.")


def parse_handicap(v):
    """title.cfg `handicap = on | off | <p1> [p2 p3 p4]` -> (problem or None, (on, [four default levels]))."""
    w = (v or "").strip().lower()
    if w in ("", "off", "no"):
        return None, (False, [0] * HANDICAP_PLAYERS)
    if w in ("on", "yes"):
        return None, (True, [0] * HANDICAP_PLAYERS)
    got = [x for x in re.split(r"[\s,]+", w) if x]
    if len(got) > HANDICAP_PLAYERS or not all(re.match(r"^[-+]?\d+$", x) for x in got):
        return "must be on, off or up to %d levels, -3 to 3 (player 1 first)" % HANDICAP_PLAYERS, None
    lv = [int(x) for x in got]
    if any(x < -3 or x > 3 for x in lv):
        return "a level is -3 to 3", None
    return None, (True, lv + [0] * (HANDICAP_PLAYERS - len(lv)))


def parse_difficulty(v):
    """title.cfg `difficulty = on | off | very_easy ... extra_hard` -> (problem or None, (on, default index))."""
    w = (v or "").strip().lower()
    if w in ("", "off", "no"):
        return None, (False, DIFFICULTY_MEDIUM)
    if w in ("on", "yes"):
        return None, (True, DIFFICULTY_MEDIUM)
    for i, (k, n) in enumerate(zip(DIFFICULTY_KEYS, DIFFICULTY_NAMES)):
        if w in (k, n.lower()):
            return None, (True, i)
    return "must be on, off or one of %s" % ", ".join(DIFFICULTY_KEYS), None


# PAD-2496: the shares are the owner's to set, and a level can change the game's own ball save too
#: the time shares a level may have, percent
HANDICAP_SHARE = (25, 175)
#: the seconds a level may add to the game's own ball save (minus takes them off)
HANDICAP_SAVE = (-30, 60)


def _six(v, lo, hi, what):
    got = [x for x in re.split(r"[\s,]+", (v or "").strip()) if x]
    if len(got) != 6 or not all(re.match(r"^[-+]?\d+$", x) for x in got):
        return "must be six %s, for -3 -2 -1 +1 +2 +3" % what, None
    n = [int(x) for x in got]
    if any(x < lo or x > hi for x in n):
        return "each is %d to %d" % (lo, hi), None
    return None, n


def parse_handicap_levels(v):
    """title.cfg `handicap_levels = <-3> <-2> <-1> <+1> <+2> <+3>`, each level's time share in percent ->
    (problem or None, the seven shares, level 0 always 100); empty = HANDICAP_TIME."""
    if not (v or "").strip():
        return None, HANDICAP_TIME
    bad, n = _six(v, *HANDICAP_SHARE, "percentages")
    return (bad, None) if bad else (None, tuple(n[:3] + [100] + n[3:]))


def parse_handicap_ball_save(v):
    """title.cfg `handicap_ball_save = <-3> <-2> <-1> <+1> <+2> <+3>`, the seconds each level adds to the game's own
    ball save at each ball -> (problem or None, seven numbers, level 0 always 0); empty = the game's own."""
    if (v or "").strip().lower() in ("", "off", "no"):
        return None, (0,) * 7
    bad, n = _six(v, *HANDICAP_SAVE, "numbers of seconds")
    return (bad, None) if bad else (None, tuple(n[:3] + [0] + n[3:]))


def level_shares(title_cfg):
    """The seven time shares *title_cfg* (a dict) plays with: HANDICAP_TIME for a line the runtimes refuse."""
    return parse_handicap_levels(title_cfg.get("handicap_levels", ""))[1] or HANDICAP_TIME


def level_saves(title_cfg):
    """The seven ball save changes *title_cfg* plays with: none for a line the runtimes refuse."""
    return parse_handicap_ball_save(title_cfg.get("handicap_ball_save", ""))[1] or (0,) * 7


def level_scale(n, handicap=0, difficulty=DIFFICULTY_MEDIUM, count=False, shares=HANDICAP_TIME):
    """*n* (seconds, or a count of shots with *count*) at a handicap level and a difficulty, as every runtime
    works it out: integer shares, rounded, never below 1; 0 stays 0. *shares*: :func:`level_shares`."""
    if n <= 0:
        return n
    th = shares[handicap + 3]
    td = DIFFICULTY_TIME[difficulty]
    if count:
        th, td = 200 - th, 200 - td
    return max(1, (n * th * td + 5000) // 10000)


def level_rows(title_cfg):
    """[{key, label, values, default, help}] of the handicap and difficulty rows *title_cfg* (a dict) asks for,
    in the runtime's order; the default as the value's name (handicap: "-3" ... "3")."""
    rows = []
    bad, got = parse_handicap(title_cfg.get("handicap", ""))
    if not bad and got[0]:
        for p in range(1, HANDICAP_PLAYERS + 1):
            d = str(got[1][p - 1])
            rows.append({"key": HANDICAP_ROW[0] % p, "label": HANDICAP_ROW[1] % p,
                         "values": [str(x) for x in HANDICAP_LEVELS], "default": d,
                         "help": stock_help(HANDICAP_ROW[2] % p, d)})
    bad, got = parse_difficulty(title_cfg.get("difficulty", ""))
    if not bad and got[0]:
        d = DIFFICULTY_NAMES[got[1]]
        rows.append({"key": DIFFICULTY_ROW[0], "label": DIFFICULTY_ROW[1], "values": list(DIFFICULTY_NAMES),
                     "default": d, "help": stock_help(DIFFICULTY_ROW[2], d)})
    return rows


# ---- PAD-2137: co-op and teams on the game's own 2-4 player game -------------------------------------------------
# The same row and rules on every runtime (jjpmodes.c co_*, the Spooky and PB runtimes): MODES.md "Co-op and teams".
# Co-op: the players are one side; Teams: players 1 and 3 against 2 and 4 (with 3 players, 1 and 3 against 2). A side
# shares its custom modes (start_all, start_score on the side's scores added up, a start a teammate earned).
COOP_NAMES = ("Off", "Co-op", "Teams")
#: the row (jjpmodes.c co_rows, word for word): key, label, help without its "<default> by default."
COOP_ROW = ("coop", "Co-op Play", "Players share custom modes as 1 or 2 teams.")
COOP_HEADING = "CO-OP PLAY"
#: the most players a side's score and the records count (a JJP, Spooky or PB game takes up to 4)
COOP_PLAYERS = 4


def parse_coop(v):
    """title.cfg `coop = on | off | coop | teams` -> (problem or None, (on, default index into COOP_NAMES))."""
    w = (v or "").strip().lower()
    if w in ("", "off", "no"):
        return None, (False, 1)
    if w in ("on", "yes", "coop", "co-op"):
        return None, (True, 1)
    if w in ("teams", "team"):
        return None, (True, 2)
    return "must be on, off, coop or teams", None


def coop_team(style, p):
    """The side player *p* (1-4) plays for: *style* 1 co-op (all one), 2 teams (1 and 3 / 2 and 4), else *p*."""
    if p < 1:
        return 0
    return 1 if style == 1 else (p - 1) % 2 + 1 if style == 2 else p


def coop_rows(title_cfg):
    """[{key, label, values, default, help}]: the Co-op Play row when *title_cfg* (a dict) asks for it."""
    bad, got = parse_coop(title_cfg.get("coop", ""))
    if bad or not got[0]:
        return []
    d = COOP_NAMES[got[1]]
    return [{"key": COOP_ROW[0], "label": COOP_ROW[1], "values": list(COOP_NAMES), "default": d,
             "help": stock_help(COOP_ROW[2], d)}]


# ---- PAD-2496: the awards at the end of a co-op or teams game, and the characters its players pick -----------------
# The same words and sums on every runtime: MODES.md "Awards" and "Characters". Both need the Co-op Play row and a
# game of 2 or more players, and neither is there in a competition or a practice game.
#: an award: its key, its words, whether `awards = on` has it, what it counts
AWARDS = (("points", "MOST POINTS", True, "points scored on their balls"),
          ("mode_points", "MOST CUSTOM MODE POINTS", False, "points from custom modes"),
          ("modes_won", "MOST MODES WON", True, "custom modes finished"),
          ("modes_started", "MOST MODES STARTED", True, "custom modes started"),
          ("longest_ball", "LONGEST BALL (SEC)", True, "their longest ball, in seconds"))
AWARD_KEYS = tuple(a[0] for a in AWARDS)
AWARD_WORDS = 27                               # plugins/stern/coop_play.py MAX_WORDS
AWARD_SECONDS = 3.5                            # how long each award's card shows
#: what a character does, always on our modes and the ball save: its key, its name, what it does
ABILITIES = (("none", "No ability", "just a name"),
             ("more_time", "More time", "custom modes last 25% longer"),
             ("fewer_shots", "Fewer shots", "custom modes take 25% fewer shots"),
             ("double_points", "Double points", "custom modes score double"),
             ("mode_save", "Mode ball save", "10 s ball save as a custom mode starts"),
             ("ball_save", "Longer ball save", "10 s more ball save on each ball"))
ABILITY_KEYS = tuple(a[0] for a in ABILITIES)
ABILITY_TIME, ABILITY_COUNT, ABILITY_POINTS, ABILITY_SAVE = 125, 75, 2, 10
MAX_CHARACTERS, CHARACTER_NAME, CHARACTER_LINE = 8, 16, 22      # "PLAYER 2: " + the line is a list's 32
CHARACTER_SECONDS = 20                         # the pick waits this long, then takes the one shown
#: the characters `characters = on` has with no character lines of its own
CHARACTERS = (("THE CLOCK", "more_time", "Modes last longer"), ("THE ACE", "fewer_shots", "Modes need fewer shots"),
              ("THE STAR", "double_points", "Modes score double"), ("THE GUARD", "ball_save", "Longer ball save"))


def _plain(s, bad):
    return all(" " <= c <= "~" and c not in bad for c in s)


def parse_onoff(v):
    return parse_practice(v)


def parse_awards(v):
    """title.cfg `awards = on | off | <key>[: words], ...` -> (problem or None, [(key, words)]); [] is off."""
    w = " ".join((v or "").split())
    if w.lower() in ("", "off", "no"):
        return None, []
    if w.lower() in ("on", "yes"):
        return None, [(k, n) for k, n, on, _c in AWARDS if on]
    out = []
    for part in w.split(","):
        k, _c, words = part.partition(":")
        k, words = k.strip().lower(), words.strip().upper()
        if k not in AWARD_KEYS:
            return "%s is not an award: %s" % (k or "an empty name", ", ".join(AWARD_KEYS)), None
        if k in [a for a, _w in out]:
            return "%s is there twice" % k, None
        if len(words) > AWARD_WORDS:
            return "%s: %d characters at most" % (words, AWARD_WORDS), None
        if not _plain(words, "|#:"):
            return "%s: plain letters, digits and signs only, with no # and no |" % words, None
        out.append((k, words or dict((a[0], a[1]) for a in AWARDS)[k]))
    return None, out


def parse_character(v):
    """title.cfg `characterN = <name> | <ability> | <line>` -> (problem or None, (name, ability, line)); None for an
    empty one."""
    if not (v or "").strip():
        return None, None
    got = [" ".join(x.split()) for x in v.split("|")]
    if len(got) > 3:
        return "is a name, an ability and a line, with a | between them", None
    name, ability, line = (got + ["", ""])[:3]
    ability = ability.lower() or "none"
    if not name or len(name) > CHARACTER_NAME:
        return "a character's name is 1 to %d characters" % CHARACTER_NAME, None
    if ability not in ABILITY_KEYS:
        return "%s is not an ability: %s" % (ability, ", ".join(ABILITY_KEYS)), None
    if len(line) > CHARACTER_LINE:
        return "a character's line is %d characters at most" % CHARACTER_LINE, None
    if not _plain(name + line, "#"):
        return "plain letters, digits and signs only, with no #", None
    return None, (name.upper(), ability, line)


def characters_of(title_cfg):
    """[(name, ability, line)] the players of a co-op or teams game pick from; [] = off, or a title with no co-op."""
    if not parse_onoff(title_cfg.get("characters", ""))[1] or not parse_coop(title_cfg.get("coop", ""))[1][0]:
        return []
    got = [parse_character(title_cfg.get("character%d" % n, ""))[1] for n in range(1, MAX_CHARACTERS + 1)]
    return [c for c in got if c] or list(CHARACTERS)


def awards_of(title_cfg):
    """[(key, words)] of the awards a co-op or teams game ends with; [] = off, or a title with no co-op."""
    bad, got = parse_coop(title_cfg.get("coop", ""))
    return [] if bad or not got[0] else parse_awards(title_cfg.get("awards", ""))[1] or []


def award_won(counts):
    """(the words for who, the count) of an award from each player's *counts*, player 1 first; None when nobody has
    any. As every runtime says it: PLAYER 2, PLAYERS 1+3, ALL PLAYERS."""
    best = max(counts or [0])
    if best <= 0:
        return None
    who = [i + 1 for i, n in enumerate(counts) if n == best]
    return ("ALL PLAYERS" if len(who) == len(counts) else "PLAYER %d" % who[0] if len(who) == 1
            else "PLAYERS " + "+".join(map(str, who))), best


# ---- PAD-2132: practice mode (one mode played as a whole game) --------------------------------------------------
# The same rows on every runtime (jjpmodes.c pr_rows, the Spooky and PB settings pages): MODES.md "Practice mode".
# The numbers are pinball_decryptor/core/practice.py's (this file runs without the app; the tests pin them together).
PRACTICE_NAMES = ("Off", "On")
#: the rows (jjpmodes.c pr_rows, word for word): key, label, help without its "<default> by default."
PRACTICE_ROW = ("practice", "Practice Mode", "Lets a player pick one mode to play.")
PRACTICE_SAVE_ROW = ("prsave", "Practice Ball Save", "Ball save seconds for each practice ball.")
PRACTICE_QUIT_ROW = ("prquit", "Practice Auto Quit", "Seconds with no flipper before practice ends.")
PRACTICE_HEADING = "PRACTICE"
PRACTICE_SAVE_STEP, PRACTICE_SAVE_TOP = 5, 60
PRACTICE_QUIT_STEP, PRACTICE_QUIT_TOP, PRACTICE_QUIT_DEFAULT = 5, 120, 15


def parse_practice(v):
    """title.cfg `practice = on | off` -> (problem or None, on)."""
    w = (v or "").strip().lower()
    if w in ("", "off", "no"):
        return None, False
    if w in ("on", "yes"):
        return None, True
    return "must be on or off", None


#: PAD-2372: the practice menu's own lines, for every runtime (padlayout.h, PadModes.cs, pad_modes.gd, padmodes_proc.py;
#: pinball_decryptor/core/practice_layout.py is the reference they are tested against)
PRACTICE_ROWS_MAX, PRACTICE_DEPTH, PRACTICE_NAME = 128, 4, 31
PRACTICE_COUNT = (10, 120, 30)                 # seconds: least, most, default
PRACTICE_KINDS = ("folder", "mode", "type", "game", "games")


def parse_practice_text(v):
    """A name on the practice menu -> (problem or None, the name)."""
    s = (v or "").strip()
    if len(s) > PRACTICE_NAME:
        return "%s: a name on the menu is %d characters at most" % (s, PRACTICE_NAME), None
    if "#" in s or "|" in s or any(not " " <= c <= "~" for c in s):
        return "%s: plain letters, digits and signs only, with no # and no |" % s, None
    return None, s


def parse_practice_row(v):
    """title.cfg `practice_row = <depth> [hide] <folder|mode|type|game|games> [id] [| name]` ->
    (problem or None, {depth, kind, hide, id, name})."""
    left, _bar, name = (v or "").partition("|")
    w = left.split(None, 1)
    if not w or not re.match(r"^[0-9]$", w[0]) or int(w[0]) > PRACTICE_DEPTH:
        return "starts with how deep the line sits in folders, 0 to %d" % PRACTICE_DEPTH, None
    depth, rest = int(w[0]), (w[1:] or [""])[0].split(None, 1)
    hide = bool(rest) and rest[0].lower() == "hide"
    if hide:
        rest = (rest[1:] or [""])[0].split(None, 1)
    kind = rest[0].lower() if rest else ""
    if kind not in PRACTICE_KINDS:
        return "takes folder, mode, type, game or games after its depth", None
    rid = rest[1].strip() if len(rest) > 1 else ""
    bad, name = parse_practice_text(name)
    if bad:
        return bad, None
    if kind == "folder" and hide:
        return "a folder has no hide: take its line out", None
    if kind == "folder" and not name:
        return "a folder needs a name: 0 folder | MULTIBALLS", None
    if kind in ("folder", "games") and rid:
        return "%s takes no name before the |" % kind, None
    if kind not in ("folder", "games") and not rid:
        return "%s needs to say which one" % kind, None
    if len(rid) > 63:
        return "%s: 63 characters at most" % rid, None
    return None, {"depth": depth, "kind": kind, "hide": hide, "id": rid, "name": name}


def practice_count(v):
    """title.cfg `practice_count` -> the seconds with no button before the menu closes."""
    v = (v or "").strip()
    return min(max(int(v), PRACTICE_COUNT[0]), PRACTICE_COUNT[1]) if re.match(r"^[0-9]{1,4}$", v) else PRACTICE_COUNT[2]


def practice_seconds(step, top):
    """The row's value names: Off, then step ... top."""
    return ["Off"] + [str(x) for x in range(step, top + 1, step)]


def practice_rows(title_cfg):
    """[{key, label, values, default, help}]: the three practice rows when *title_cfg* (a dict) has practice = on."""
    bad, on = parse_practice(title_cfg.get("practice", ""))
    if bad or not on:
        return []
    rows = []
    for (key, label, help_), values, d in (
            (PRACTICE_ROW, list(PRACTICE_NAMES), "On"),
            (PRACTICE_SAVE_ROW, practice_seconds(PRACTICE_SAVE_STEP, PRACTICE_SAVE_TOP), "Off"),
            (PRACTICE_QUIT_ROW, practice_seconds(PRACTICE_QUIT_STEP, PRACTICE_QUIT_TOP), str(PRACTICE_QUIT_DEFAULT))):
        rows.append({"key": key, "label": label, "values": values, "default": d, "help": stock_help(help_, d)})
    return rows


# ---- PAD-2138: accessibility (colour-blind insert colours, spoken scores) ----------------------------------------
# The same rows on every runtime (jjpmodes.c acc_rows, the Spooky and PB settings pages): MODES.md "Accessibility".
# The presets, the remap and the words are pinball_decryptor/core/accessibility.py's (this file runs without the app;
# tests/test_pad2138_accessibility.py pins them together).
ACCESS_HEADING = "ACCESSIBILITY"
CVD_CHOICES = ("off", "red_green", "blue_yellow")
CVD_NAMES = ("Off", "Red-Green", "Blue-Yellow")
SPOKEN_NAMES = ("Off", "On")
#: the rows (jjpmodes.c acc_rows, word for word): key, label, help without its "<default> by default."
CVD_ROW = ("colorblind", "Color Blind", "Recolors inserts for color blindness.")
SPOKEN_ROW = ("spoken", "Spoken Scores", "Says each player's score at ball end.")
#: the number words a score is said in (core/accessibility.py WORDS), shipped as speak/speak_NN_<word>.wav
SPEAK_DIR = "speak"
SPEAK_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
               "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty",
               "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million",
               "billion", "player", "points")


def parse_colour_blind(v):
    """title.cfg `colour_blind = off | red_green | blue_yellow` -> (problem or None, 0..2)."""
    w = (v or "").strip().lower().replace("-", "_")
    if w in ("", "off", "no"):
        return None, 0
    if w in CVD_CHOICES:
        return None, CVD_CHOICES.index(w)
    return "must be off, red_green or blue_yellow", None


#: PAD-2635: the colours the game lights its inserts in (core/lamp_colours.py COLOURS, the same order and values)
LAMP_COLOURS = collections.OrderedDict([
    ("red", 0xff0000), ("orange", 0xff6000), ("yellow", 0xffd000), ("green", 0x00ff00), ("cyan", 0x00ffff),
    ("blue", 0x0000ff), ("purple", 0x8000ff), ("magenta", 0xff00ff), ("white", 0xffffff),
])


def parse_lamp_colours(v):
    """title.cfg `lamp_colours = red ff8800, blue 00ff40` -> (problem or None, on, {name: 0xRRGGBB}). `on` is a map
    with no colour changed yet; `off, red ff8800` keeps the colours of a map that is off."""
    on, got = False, {}
    items = [i.strip().lower() for i in (v or "").split(",")]
    for n, i in enumerate(items):
        if n == 0 and i in ("", "off", "no", "on", "yes"):
            on = i in ("on", "yes")
            continue
        m = re.match(r"^([a-z]+)\s+([0-9a-f]{6})$", i)
        if not m or m.group(1) not in LAMP_COLOURS:
            return ("must be off, or colors like red ff8800, blue 00ff40 (the game's colors are %s)"
                    % ", ".join(LAMP_COLOURS)), False, {}
        on = on or n == 0
        got[m.group(1)] = int(m.group(2), 16)
    return None, on, got


def lamp_colours_on(t):
    """The nine colours to show the game's in when title.cfg's keys *t* change any, else None."""
    bad, on, got = parse_lamp_colours(t.get("lamp_colours", ""))
    to = tuple(got.get(k, c) for k, c in LAMP_COLOURS.items())
    return to if on and not bad and to != tuple(LAMP_COLOURS.values()) else None


def parse_spoken(v):
    """title.cfg `spoken_scores = on | off` -> (problem or None, on)."""
    w = (v or "").strip().lower()
    if w in ("", "off", "no"):
        return None, False
    if w in ("on", "yes"):
        return None, True
    return "must be on or off", None


def speak_file(i):
    return "speak_%02d_%s.wav" % (i, SPEAK_WORDS[i])


def access_on(mode_dir):
    """Whether *mode_dir*'s title.cfg asks for the colour-blind colours, lamp colours, spoken scores, quiet hours or captions (so a
    build with no modes still goes)."""
    p = os.path.join(mode_dir, "title.cfg")
    if not os.path.isfile(p):
        return False
    with open(p, encoding="utf-8", errors="replace") as f:
        t = {k: v for _n, k, v in parse_cfg(f.read())}
    return bool(parse_colour_blind(t.get("colour_blind", ""))[1] or parse_spoken(t.get("spoken_scores", ""))[1]
                or lamp_colours_on(t)
                or quiet_on(t) or captions_on(t))


#: PAD-2745: the play options that do something with no mode of ours in the build, as a sentence names them
PLAY_WORDS = (("practice", "practice mode"), ("idle_pause", "inactivity pauses timers"), ("coop", "co-op play"),
              ("competition", "prolonged competition"), ("handicap", "handicap"))


def _holds_game_timers(port):
    """Whether title *port*'s runtime pauses the game's own timers; elsewhere only PAD's mode clocks wait."""
    # parity: of the JJP games only The Godfather's timers are held (jjpmodes.c cc_hook_timers knows its code alone)
    if port.get("engine") in ("mode", "proc") and "exported_symbols" in port:
        return port.get("game") == "Godfather"
    # parity: The Big Lebowski and Alice Cooper have no call that pauses their timers
    return port.get("maker") != "dp" and port.get("game_class") != "ACGame"


_PRACTICE_GAMES = []


def own_modes(port):
    """``[(id, NAME)]``: the game's own modes on the practice menu of title *port* on the Spooky, BoF, American Pinball
    and Dutch Pinball runtimes (PAD-2747, tools/spooky_emu/modes/practice_games.py)."""
    if not _PRACTICE_GAMES:
        import importlib.util
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "spooky_emu", "modes",
                         "practice_games.py")
        spec = importlib.util.spec_from_file_location("pad_practice_games", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PRACTICE_GAMES.append(mod)
    return _PRACTICE_GAMES[0].of(port)


def play_alone(title_cfg, port=None):
    """The play options (PLAY_WORDS' keys) *title_cfg* (a dict) turns on that change the game itself, so they go on
    title *port*'s machine with no mode of ours. No port: whatever is on. Difficulty is about our modes only."""
    port = port or {}
    engine = port.get("engine")
    if engine == "padrules" and port.get("practice") and parse_practice(title_cfg.get("practice", ""))[1]:
        return ["practice"]                                 # PAD-2745: Spike 1, the game's own modes its port lists
    if port.get("can_run_modes") is False or engine in ("padrules", "pinheck"):
        return []                                           # parity: the runtime there is built into our modes
    on = {k for k in ("practice", "idle_pause", "competition") if parse_practice(title_cfg.get(k, ""))[1]}
    # parity: dispatch, JJP's and PB's menus ask the game for its own modes; the others list theirs in practice_games.py
    if engine and engine not in ("mode", "freewpc") and not own_modes(port):
        on.discard("practice")
    if not _holds_game_timers(port):
        on.discard("idle_pause")
    if port.get("maker") == "bof":                          # parity: the game's own draws can't be seeded from outside
        on.discard("competition")
    bad, coop = parse_coop(title_cfg.get("coop", ""))
    if not bad and coop[0]:
        on.add("coop")
    bad, hc = parse_handicap(title_cfg.get("handicap", ""))
    if not bad and hc[0] and any(level_saves(title_cfg)):   # with no seconds set it changes our modes only
        on.add("handicap")
    return [k for k, _said in PLAY_WORDS if k in on]


def folder_play_alone(mode_dir, port=None):
    """:func:`play_alone` of *mode_dir*'s title.cfg."""
    p = os.path.join(mode_dir, "title.cfg")
    if not os.path.isfile(p):
        return []
    with open(p, encoding="utf-8", errors="replace") as f:
        return play_alone({k: v for _n, k, v in parse_cfg(f.read())}, port)


def access_rows(title_cfg):
    """[{key, label, values, default, help}]: the Color Blind row (starting on title.cfg's preset) and the Spoken
    Scores row (Off by default) when *title_cfg* (a dict) asks for them."""
    rows = []
    bad, cvd = parse_colour_blind(title_cfg.get("colour_blind", ""))
    if not bad and cvd:
        d = CVD_NAMES[cvd]
        rows.append({"key": CVD_ROW[0], "label": CVD_ROW[1], "values": list(CVD_NAMES), "default": d,
                     "help": stock_help(CVD_ROW[2], d)})
    bad, on = parse_spoken(title_cfg.get("spoken_scores", ""))
    if not bad and on:
        rows.append({"key": SPOKEN_ROW[0], "label": SPOKEN_ROW[1], "values": list(SPOKEN_NAMES), "default": "Off",
                     "help": stock_help(SPOKEN_ROW[2], "Off")})
    return rows


# ---- PAD-2133: saved progress (a blocks variable kept over games and power cycles) -------------------------------
# The row is on when a mode's code saves progress (it calls jm_saved_put: a blocks mode with a saved or saved_all
# variable) or title.cfg says saved_progress = on.  Clear empties the machine's store, then the row reads Keep again.
SAVED_NAMES = ("Keep", "Clear")
#: the row (jjpmodes.c sv_rows, word for word): key, label, help without its "<default> by default."
SAVED_ROW = ("saved", "Saved Progress", "Clear wipes saved mode progress.")
SAVED_HEADING = "SAVED PROGRESS"


def saved_on(title_cfg, uses_saved=False):
    """Whether the Saved Progress row shows: a mode saves progress (*uses_saved*), or title.cfg saved_progress."""
    v = (title_cfg.get("saved_progress", "") or "").strip().lower()
    if v:
        return v not in ("off", "no")
    return bool(uses_saved)


def saved_rows(title_cfg, uses_saved=False):
    """[{key, label, values, default, help}]: the Saved Progress row when it shows (Clear by default)."""
    if not saved_on(title_cfg, uses_saved):
        return []
    d = SAVED_NAMES[1]
    return [{"key": SAVED_ROW[0], "label": SAVED_ROW[1], "values": list(SAVED_NAMES), "default": d,
             "help": stock_help(SAVED_ROW[2], d)}]


# ---- PAD-2131: Prolonged Competition (Stern's COMPETITION / UNTIL POWERED OFF) ------------------------------------
# title.cfg `competition = on` adds the row. On, every game is a competition game until the machine is switched off:
# the game's own competition or tournament rules where it has them, no handicap, no co-op or teams, and the score
# feed reports "competition". At power on the row reads Off again.
COMP_NAMES = ("Off", "On")
#: the row (jjpmodes.c cp_rows, word for word): key, label, help without its "<default> by default."
COMP_ROW = ("comp", "Prolonged Competition", "Fair games for all until it is switched off.")
COMP_HEADING = "COMPETITION"


def comp_on(title_cfg):
    """Whether title.cfg asks for the Prolonged Competition row."""
    return (title_cfg.get("competition", "") or "").strip().lower() in ("on", "yes")


def comp_rows(title_cfg):
    """[{key, label, values, default, help}]: the Prolonged Competition row when title.cfg asks for it (Off by default)."""
    if not comp_on(title_cfg):
        return []
    d = COMP_NAMES[0]
    return [{"key": COMP_ROW[0], "label": COMP_ROW[1], "values": list(COMP_NAMES), "default": d,
             "help": stock_help(COMP_ROW[2], d)}]


# ---- PAD-2164: Inactivity pauses timers (Stern's ALLOW INACTIVITY TO PAUSE TIMERS) ---------------------------------
# title.cfg `idle_pause = on` adds the row. On, in single-ball play, when no playfield switch is hit for IDLE_SECONDS
# (the flippers and Start don't count), the game's own timers and hurry-ups wait, and PAD's mode clocks with them;
# the next playfield switch runs them on. The row is On by default and keeps its value.
IDLE_NAMES = ("Off", "On")
#: the row (jjpmodes.c, pad_modes.gd, padmodes_proc.py, PadModes.cs, pbmodes.h; word for word): key, label, help
#: without its "<default> by default."
IDLE_ROW = ("idle", "Inactivity Pauses Timers", "Timers wait after 6 seconds with no play.")
IDLE_HEADING = "TIMERS"
IDLE_SECONDS = 6


def idle_on(title_cfg):
    """Whether title.cfg asks for the Inactivity Pauses Timers row."""
    return (title_cfg.get("idle_pause", "") or "").strip().lower() in ("on", "yes")


def idle_rows(title_cfg):
    """[{key, label, values, default, help}]: the Inactivity Pauses Timers row when title.cfg asks for it (On by
    default)."""
    if not idle_on(title_cfg):
        return []
    d = IDLE_NAMES[1]
    return [{"key": IDLE_ROW[0], "label": IDLE_ROW[1], "values": list(IDLE_NAMES), "default": d,
             "help": stock_help(IDLE_ROW[2], d)}]


# ---- PAD-2645: the score feed asks the players for their initials -----------------------------------------------------
# scorefeed.cfg `initials` (jjp_feed.c) adds the row; Off, the scores go without asking.
#: jjp_initials.c ini_rows, word for word: key, label, help without its "<default> by default."
INITIALS_ROW = ("scoreini", "Score Feed Initials", "Asks before sending scores, then for initials.")
INITIALS_NAMES = ("Off", "On")


def initials_rows(cfg_text):
    """[{key, label, values, default, help}]: the Score Feed Initials row when *cfg_text* (scorefeed.cfg) posts
    somewhere, asks for initials and names no online co-op campaign (its games are sent without asking)."""
    lines = [ln.strip() for ln in (cfg_text or "").splitlines()]
    if "initials" not in lines or "off" in lines or not any(ln.startswith("feed ") for ln in lines) \
            or any(ln.startswith("online ") for ln in lines):
        return []
    d = INITIALS_NAMES[1]
    return [{"key": INITIALS_ROW[0], "label": INITIALS_ROW[1], "values": list(INITIALS_NAMES), "default": d,
             "help": stock_help(INITIALS_ROW[2], d)}]


# ---- PAD-2488: quiet hours (Spike 2's, PAD-2339) ------------------------------------------------------------------
# title.cfg `quiet_hours = on` or `<start> <end> [<volume>]` adds the row, Off by default. On, between the two times by
# the machine's own clock the game plays no louder than <volume> (counted as the game's own volume setting counts) and
# the knocker and shaker stay off. With no <volume> it is half of what the machine is set to. It needs no mode.
QUIET_NAMES = ("Off", "On")
#: the row (jjp_quiet.c, pad_modes.gd, padmodes_proc.py, PadModes.cs, pbmodes.h; word for word): key, label, help
#: without its "<default> by default."
QUIET_ROW = ("quiet", "Quiet Hours", "Lower volume at night, no knocker or shaker.")
QUIET_HEADING = "QUIET HOURS"
#: the hours `on` alone means (core/quiet_hours.py's too)
QUIET_START, QUIET_END = "22:00", "08:00"
QUIET_VOLUME_TOP = 100                               # no game's own volume setting counts higher
#: PAD-2545: (highest, stock) of a game whose own volume setting PAD cannot read. Its night volume is a percent of what
#: the machine is set to, turned down on the game's sound on its way out
QUIET_PERCENT = (100, 100)
#: game (the port's "game") -> the highest value of its own volume setting and what it ships at. A game that is not
#: here is not offered quiet hours
QUIET_VOLUME = {
    # American Pinball
    "bbq": (11, 5), "galactic_tank_force": (11, 5), "hot_wheels": (11, 5), "houdini": (11, 5),
    "legends_of_valhalla": (11, 5), "oktoberfest": (11, 5),
    # Stern Spike 1 (PAD-2545). Transformers The Pin is not here: its volume is a knob the program reads
    "GOT_LE": (63, 20), "KISS_LE": (63, 10), "WN": (63, 30), "WWE_LE": (63, 40), "can_crusher": (63, 30),
    "ghostbusters_le": (63, 16), "primus": (63, 5),
    # Chicago Gaming and Pedretti (PAD-2545)
    "AFM": QUIET_PERCENT, "CC": QUIET_PERCENT, "CC117": QUIET_PERCENT, "MB": QUIET_PERCENT, "MM": QUIET_PERCENT,
    "PF102": QUIET_PERCENT, "PF104": QUIET_PERCENT, "FH2": (100, 10), "TOTAN": QUIET_PERCENT,
    # Dutch Pinball
    "big_lebowski": (100, 15), "AAIW": QUIET_PERCENT,
    # Spooky
    "alice_cooper": (20, 5), "rick_and_morty": (20, 3),
    "beetlejuice": (11, 8), "evil_dead": (20, 10), "halloween_78": (20, 4), "legends_of_tera": (20, 10),
    "scooby_doo": (11, 7), "texas_chainsaw": (20, 10), "ultraman": (20, 4),
    # Barrels of Fun
    "bonjovi": (20, 7), "dune": (20, 4), "winchester": (20, 7), "labyrinth": (16, 8),
    # Pinball Brothers (tools/pb_modes/ports: "volume")
    "abba": (31, 15), "alien": (62, 30), "predator": (31, 15), "queen": (31, 16),
    # Jersey Jack (Master Volume; read live on Guns N' Roses 3.03, the same framework on every title)
    "DialedIn": (50, 26), "EltonJohn": (50, 26), "Godfather": (50, 26), "GunsNRoses": (50, 26), "Hobbit": (50, 26),
    "Pirates": (50, 26), "ToyStory": (50, 26), "WizardOfOz": (50, 26), "Wonka": (50, 26),
}


def _clock(text):
    m = re.match(r"^(\d{1,2}):(\d{2})$", text)
    return int(m.group(1)) * 60 + int(m.group(2)) if m and int(m.group(1)) < 24 and int(m.group(2)) < 60 else None


def parse_quiet(v):
    """title.cfg `quiet_hours = off | on | <start> <end> [<volume>]` -> (problem or None, None when off or (start, end,
    volume)). The times are minutes after midnight; the volume is None for half of what the machine is set to."""
    w = (v or "").strip().lower().split()
    if w in ([], ["off"], ["no"]):
        return None, None
    if w in (["on"], ["yes"]):
        return None, (_clock(QUIET_START), _clock(QUIET_END), None)
    if len(w) not in (2, 3) or _clock(w[0]) is None or _clock(w[1]) is None:
        return "must be on, off, or two times and a volume, like %s %s 5" % (QUIET_START, QUIET_END), None
    if len(w) == 3 and not (w[2].isdigit() and int(w[2]) <= QUIET_VOLUME_TOP):
        return "the volume must be a number from 0 to the game's own highest", None
    return None, (_clock(w[0]), _clock(w[1]), int(w[2]) if len(w) == 3 else None)


def quiet_on(title_cfg):
    """Whether title.cfg asks for the Quiet Hours row."""
    bad, got = parse_quiet(title_cfg.get("quiet_hours", ""))
    return not bad and got is not None


def quiet_rows(title_cfg):
    """[{key, label, values, default, help}]: the Quiet Hours row when title.cfg asks for it (Off by default)."""
    if not quiet_on(title_cfg):
        return []
    d = QUIET_NAMES[0]
    return [{"key": QUIET_ROW[0], "label": QUIET_ROW[1], "values": list(QUIET_NAMES), "default": d,
             "help": stock_help(QUIET_ROW[2], d)}]


def quiet_volume(port):
    """(highest, stock, night) of *port*'s game's own volume setting, or None for a game quiet hours are not on.
    *night*: what the app starts the night volume at, half of the stock one."""
    got = QUIET_VOLUME.get((port or {}).get("game") or "")
    # parity: JJP's Avatar, Harry Potter and Sonic run no code of ours yet
    if got is None or (port or {}).get("can_run_modes") is False:
        return None
    return got[0], got[1], max(1, got[1] // 2)


#: the games whose card has no time zone: their hours go on with the zone of the computer that makes the update
QUIET_ZONED = ("AAIW",)


def quiet_zoned(port):
    return (port or {}).get("game") in QUIET_ZONED


# ---- PAD-2489: captions (Spike 2's, PAD-2337 and PAD-2410) --------------------------------------------------------
# title.cfg `captions = on [<size>] [<place>] [<color>] [<background>]`, the words in any order, adds the Captions row,
# Off by default, and a row for each part of the look the runtime can draw, starting at the word given. The callouts'
# words are captions.cfg's, which the app writes from the project's transcripts. It needs no mode.
CAPTIONS_CFG = "captions.cfg"
CAPTIONS_NAMES = ("Off", "On")
#: the row (every runtime, word for word): key, label, help without its "<default> by default."
CAPTIONS_ROW = ("captions", "Captions", "Shows the words of each callout.")
#: the look: part -> the row's key, label and help, the values as the machine shows them, the words title.cfg has for
#: them, and which one a plain `on` means (core/accessibility.py CAPTION_LOOK: the same choices in the same order)
CAPTION_PARTS = collections.OrderedDict([
    ("words", ("capwords", "Caption Word by Word", "Off: the whole line at once.",      # PAD-2565, PAD-2578
               ("Off", "On"), ("whole", "by_word"), 1)),
    ("size", ("capsize", "Caption Size", "How big the words are.",
              ("Small", "Medium", "Large", "Extra Large"), ("small", "medium", "large", "extra_large"), 1)),
    ("place", ("capplace", "Caption Place", "Where the words show.",
               ("Bottom", "Top"), ("bottom", "top"), 0)),
    ("color", ("capcolor", "Caption Color", "The color of the words.",
               ("White", "Yellow", "Cyan", "Green"), ("white", "yellow", "cyan", "green"), 0)),
    ("back", ("capback", "Caption Background", "What is behind the words.",
              ("None", "See-through", "Solid"), ("outline", "see_through", "solid"), 1)),
])


def parse_captions(v):
    """title.cfg `captions = off | on [look words]` -> (problem or None, None when off or {part: its choice's number})."""
    w = (v or "").strip().lower().replace("-", "_").split()
    if not w or w in (["off"], ["no"]):
        return None, None
    bad = "must be off, or on and then whole or by_word, a size, place, color or background"
    if w[0] not in ("on", "yes"):
        return bad, None
    look = {}
    for x in w[1:]:
        part = next((p for p, row in CAPTION_PARTS.items() if x in row[4]), None)
        if part is None:
            return bad, None
        if part in look:
            return "names its %s twice" % {"back": "background"}.get(part, part), None
        look[part] = CAPTION_PARTS[part][4].index(x)
    return None, {p: look.get(p, row[5]) for p, row in CAPTION_PARTS.items()}


def captions_value(look):
    """The title.cfg value of *look* ({part: its choice's number}); a part at its default is left out."""
    return " ".join(["on"] + [row[4][look[p]] for p, row in CAPTION_PARTS.items() if look.get(p, row[5]) != row[5]])


def captions_on(title_cfg):
    """Whether title.cfg asks for the Captions row."""
    bad, look = parse_captions(title_cfg.get("captions", ""))
    return not bad and look is not None


def caption_rows(title_cfg, parts=tuple(CAPTION_PARTS)):
    """[{key, label, values, default, help}]: the Captions row (Off by default) and a row for each of *parts*, when
    title.cfg asks for them."""
    if not captions_on(title_cfg):
        return []
    look = parse_captions(title_cfg["captions"])[1]
    d = CAPTIONS_NAMES[0]
    rows = [{"key": CAPTIONS_ROW[0], "label": CAPTIONS_ROW[1], "values": list(CAPTIONS_NAMES), "default": d,
             "help": stock_help(CAPTIONS_ROW[2], d)}]
    for p, (key, label, help_, values, _words, _d) in CAPTION_PARTS.items():
        if p in parts:
            rows.append({"key": key, "label": label, "values": list(values), "default": values[look[p]],
                         "help": stock_help(help_, values[look[p]])})
    return rows


#: the one rules engine host that shows captions: the callouts' words go by on its dots, in one size and color
CAPTION_DOTS = ("words_built", "place")
#: Alice Cooper's screen program writes our words in its own font, with nothing behind them
CAPTION_TEXT = ("words", "place", "color")
#: one look, and word by word or not is settled when the modes are built: without it the build leaves the words' times out,
#: and the machine has no row for it
CAPTION_BUILT = ("words_built",)


def caption_parts(port):
    """The parts of the look *port*'s game can draw, () for a game that shows the words one way, or None for a game with
    no captions."""
    port = port or {}
    # parity: JJP's Avatar, Harry Potter and Sonic run no code of ours yet
    if port.get("can_run_modes") is False:
        return None
    eng = port.get("engine") or ""
    if eng == "padrules":
        if port.get("maker") == "s1m":
            # parity: Transformers has no dot display, so there is nothing to write the words on
            return None if port.get("no_page") else CAPTION_DOTS
        # parity: PAD's code draws nothing on a Chicago Gaming or Pedretti game's display
        return CAPTION_BUILT if port.get("host") == "aaiw" else None
    if eng == "pinheck":
        return CAPTION_BUILT
    if port.get("screen") == "unity_player":
        return CAPTION_TEXT
    return tuple(CAPTION_PARTS)


# ---- PAD-2137: online co-op counts (PAD-1479's mode-file lines) ----------------------------------------------------
ONLINE_WHEN = ("start", "shot", "won", "end")
ONLINE_COUNT_MAX = 23
_ONLINE_COUNT = re.compile(r"^[A-Za-z0-9_.\-]{1,%d}$" % ONLINE_COUNT_MAX)


def parse_online(v):
    """`online = <start|shot|won|end> <count> <n> [<switch>]` (a switch after shot only) -> (problem or None,
    (when, count, n, switch or ""))."""
    w = (v or "").split()
    if len(w) not in (3, 4) or w[0] not in ONLINE_WHEN:
        return "must be start, shot, won or end, then a count's name and a number", None
    if not _ONLINE_COUNT.match(w[1]):
        return "a count's name is letters, digits, _ - . (up to %d)" % ONLINE_COUNT_MAX, None
    if not re.match(r"^-?\d+$", w[2]) or int(w[2]) == 0:
        return "the number to add must be a whole number, not 0", None
    if len(w) == 4 and w[0] != "shot":
        return "only a shot line names a switch", None
    return None, (w[0], w[1], int(w[2]), w[3] if len(w) == 4 else "")


def stock_help(help_, default):
    """A stock row's help line as the machine shows it."""
    return "%s %s by default." % (help_, default)


def parse_stock_setting(v):
    """title.cfg `stock_setting = <key> | <default>` or `<key> | off the card` -> (problem or None,
    (key, default or None when off the card))."""
    f = [x.strip() for x in v.split("|")]
    if len(f) != 2 or not all(f):
        return "must be <key> | <default>, or <key> | %s" % STOCK_OFF, None
    row = next((r for r in STOCK_SETTINGS if r[0] == f[0]), None)
    if row is None:
        return "%s is not a stock row (%s)" % (f[0], ", ".join(r[0] for r in STOCK_SETTINGS)), None
    if f[1].lower() == STOCK_OFF:
        return None, (f[0], None)
    names = [x.strip() for x in row[2].split(",")]
    hit = [n for n in names if n.lower() == f[1].lower()]
    if not hit:
        return "default %s is not one of %s" % (f[1], row[2]), None
    return None, (f[0], hit[0])


def check_value(kind, v, port=None):
    """-> a problem string, or None."""
    words = _names(v)
    if kind in TIES.KINDS:                          # PAD-2493
        return TIES.check_value(kind, v, port)
    if kind == "attract_item":
        return parse_attract_item(v)[0]
    if kind == "attract_every":
        if not re.match(r"^\d+$", (v or "").strip()):
            return "must be seconds, %d to %d" % ATTRACT_EVERY[:2]
        n = int(v)
        return None if ATTRACT_EVERY[0] <= n <= ATTRACT_EVERY[1] else "must be %d to %d seconds" % ATTRACT_EVERY[:2]
    if kind == "handicap":
        return parse_handicap(v)[0]
    if kind == "handicap_levels":                 # PAD-2496
        return parse_handicap_levels(v)[0]
    if kind == "handicap_ball_save":
        return parse_handicap_ball_save(v)[0]
    if kind == "awards":
        return parse_awards(v)[0]
    if kind == "characters":
        return parse_onoff(v)[0]
    if kind == "character":
        return parse_character(v)[0]
    if kind == "difficulty":
        return parse_difficulty(v)[0]
    if kind == "coop":
        return parse_coop(v)[0]
    if kind == "competition":                     # PAD-2131
        return None if (v or "").strip().lower() in ("on", "off", "yes", "no", "") else "must be on or off"
    if kind == "practice":
        return parse_practice(v)[0]
    if kind == "practice_row":                    # PAD-2372
        return parse_practice_row(v)[0]
    if kind == "practice_text":
        return parse_practice_text(v)[0]
    if kind == "practice_count":
        ok = re.match(r"^[0-9]{1,4}$", (v or "").strip()) and PRACTICE_COUNT[0] <= int(v) <= PRACTICE_COUNT[1]
        return None if ok or not (v or "").strip() else "must be %d to %d seconds" % PRACTICE_COUNT[:2]
    if kind == "idle_pause":                      # PAD-2164
        return None if (v or "").strip().lower() in ("on", "off", "yes", "no", "") else "must be on or off"
    if kind == "quiet_hours":                     # PAD-2488
        return parse_quiet(v)[0]
    if kind == "captions":                        # PAD-2489
        return parse_captions(v)[0]
    if kind == "colour_blind":                      # PAD-2138
        return parse_colour_blind(v)[0]
    if kind == "lamp_colours":                      # PAD-2635
        return parse_lamp_colours(v)[0]
    if kind == "spoken_scores":
        return parse_spoken(v)[0]
    if kind == "online":
        return parse_online(v)[0]
    if kind == "stock_setting":
        return parse_stock_setting(v)[0]
    if kind == "setting":
        return parse_setting(v)[0]
    if kind == "hud_bar":         # PAD-1987: <top 50-99> <the game's part drawn only with the bar>
        if len(words) != 2:
            return "must be <top of the bar, % of the screen> <the part that marks it>"
        return _int_in(words[0], 50, 99, "top") or None
    if kind == "code":
        return None if CODE_NAME.match(v) else "must be a name of letters, digits and _ (its <name>.cpp)"
    if kind == "multiball":       # <balls in play 2-6> [ball save s 0-120]
        if not 1 <= len(words) <= 2:
            return "must be <balls in play> [ball save seconds]"
        return _int_in(words[0], 2, 6, "balls") or (len(words) > 1 and _int_in(words[1], 0, 120, "ball save")) or None
    if kind == "ball_save":
        return _int_in(v, 1, 120, "seconds")
    if kind == "multiball_on":    # <switches>, or code: its code serves the balls (jm_multiball) (PAD-1971)
        return None if v.strip() == "code" else check_value("switches", v, port)
    if kind == "game_sounds":     # all | none | the channels heard (PAD-1971)
        if v.strip() in ("all", "none"):
            return None
        bad = [w for w in words if w not in ("fx", "effects", "speech", "fanfare", "fanfares")]
        return ("must be all, none, or the channels heard: fx, speech, fanfare (not %s)" % " ".join(bad)) if bad or not words else None
    if kind == "music_duck":      # game | light | none | 0-100 (PAD-1982)
        if v.strip() in ("game", "light", "none"):
            return None
        return _int_in(v.strip().rstrip("%"), 0, 100, "percent of the music kept") if _INT.match(v.strip().rstrip("%")) else "must be game, light, none or 0-100"
    if kind == "add_ball":        # <switches> [times 1-6]
        if words and _INT.match(words[-1]):
            p = _int_in(words[-1], 1, 6, "times")
            if p:
                return p
            words = words[:-1]
        if not words:
            return "must name a switch"
        return check_value("switches", " ".join(words), port)
    if kind == "coil_pulse":      # <coil> [ms]
        if not 1 <= len(words) <= 2:
            return "must be <coil> [ms]"
        return (len(words) > 1 and _int_in(words[1], 1, 1000, "ms")) or _coil_problem(words[0], "pulse", port)
    if kind == "coil_hold":       # <coil> <ms> [power of 32]
        if not 2 <= len(words) <= 3:
            return "must be <coil> <ms> [power of 32]"
        return (_int_in(words[1], 100, 5000, "ms") or (len(words) > 2 and _int_in(words[2], 1, 16, "power"))
                or _coil_problem(words[0], "hold", port))
    if kind == "hold_on":
        return None if v in ("start", "shots") else check_value("switches", v, port)
    if kind in ("shot_points", "start_also"):   # <switches> <points> / <switches> [count 1-99] (PAD-1508)
        parts = v.split()                     # the last word by spaces: points may be written 3,000,000
        last = parts[-1] if parts else ""
        if kind == "shot_points":
            if len(parts) < 2 or not _INT.match(last):
                return "must be <switches> <points>"
            return check_value("switches", " ".join(parts[:-1]), port)
        if _INT.match(last):
            p = _int_in(last, 1, 99, "count")
            if p:
                return p
            parts = parts[:-1]
        return check_value("switches", " ".join(parts), port) if parts else "must name a switch"
    if kind == "needs":           # <a mode of ours> [ball|game]; the name is checked against the folder
        return None if v.strip() and v.strip() not in ("ball", "game") else "must name one of the folder's modes"
    if kind == "sound_at":        # <seconds left> <sound or file>
        parts = v.split(None, 1)
        if len(parts) < 2 or not _INT.match(parts[0]):
            return "must be <seconds left> <sound>"
        return _int_in(parts[0], 1, 600, "seconds left") or check_value("sound_or_file", parts[1].strip(), port)
    if kind == "in_place":        # the game's modes (globals or classes), as start_after without "any"
        if not words or "any" in words:
            return "must name the game's modes (any is start_after's)"
        return check_value("after", v, port)
    if kind == "played":          # PAD-1512 start_all: the game's modes / multiballs (globals or classes)
        if not words:
            return "must name the game's modes or multiballs"
        if len(words) > MAX_ALL:
            return "names %d; the runtime takes %d" % (len(words), MAX_ALL)
        pl = (port or {}).get("played")
        if port is None or pl is None:
            return None       # a report from before PAD-1512: the runtime says on the machine
        if not pl.get("can_watch"):
            return "cannot work on %s: it has no game start hook or player-up call to count plays by" % port.get("title", "this game")
        st = port.get("stock") or {}
        objects = set(st.get("objects") or ()) | set(port.get("game_modes") or ())
        known = set(pl.get("names") or ()) | objects
        # a mode global's name is known only from a live map (jjpstock.py live): without one, only
        # a class-like name (CamelCase) can be refused
        missing = [t for t in words if t not in known and (objects or t[:1].isupper())]
        return None if not missing else "not a game mode or multiball of %s: %s" % (port.get("title", "this game"), " ".join(missing))
    if kind == "progress":        # <game mode> <picture> [<unlit picture>] [x y w h]
        words, box = progress_box(words)
        if box is not None:
            p = check_value("box", box)
            if p:
                return "its box " + p
        if not 2 <= len(words) <= 3:
            return "must be <game mode> <picture> [<unlit picture>] [x y w h]"
        for w in words[1:]:
            p = check_value("picture_file", w, port)
            if p:
                return p
        return None
    if kind == "game_type":       # its line on the attract menu
        if not v.strip() or len(v) > 40:
            return "must be its line on the attract menu (1-40 characters)"
        gt = ((port or {}).get("played") or {}).get("game_type")
        if gt is not None and not gt.get("can"):
            return "cannot work on %s: it exports no flipper button calls (jjpe_is_left/right_flipper_pressed)" % port.get("title", "this game")
        return None
    if kind == "inside":          # one of the folder's modes, checked against the folder (Spooky)
        return None if v.strip() else "must name one of the folder's modes"
    if kind == "no_inside":
        return ("cannot work on JJP: our modes run one at a time there (game_modes), so one cannot run "
                "inside another")
    if kind == "penalty":
        return ("cannot work on JJP: the game's engine has no call that takes points away "
                "(it only adds them), so the runtime ignores it")
    if isinstance(kind, tuple):
        return None if v in kind else "must be one of %s" % ", ".join(kind)
    if kind == "int":
        return None if _INT.match(v) else "must be a whole number"
    if kind == "sound_by_mode":   # PAD-2492
        return by_mode_value_problem(v, lambda k, s: check_value(k, s, port))
    if kind == "sound_files":     # PAD-1948: sound files of the mode folder its code plays (jm_sound)
        if len(words) > 48:
            return "takes up to 48 files"
        bad = [w for w in words if not is_sound_file(w) or "/" in w or "\\" in w]
        return ("must be sound files in the mode folder (.%s): %s" % (", .".join(MEDIA_EXTS["sound_file"]), " ".join(bad))) if bad else None
    if kind == "sound_or_file":
        if is_sound_file(v):
            return None
        kind = "sound"
    if kind in MEDIA_EXTS:
        ok = media_kind(v) == kind and "/" not in v and "\\" not in v
        return None if ok else "must be a file in the mode folder ending .%s" % ", .".join(MEDIA_EXTS[kind])
    if kind in ("screen_move", "screen_hide"):   # PAD-1515: <name> [<dx> <dy> [<scale>]]
        w = v.split()
        if not w or not _PART.match(w[0]):
            return "must start with the name of a part the game draws (its object's name, e.g. sp_brat_charlie or font_score)"
        if kind == "screen_hide":
            return None if len(w) == 1 else "must be the part's name alone"
        if len(w) not in (3, 4, 6) or not all(_NUMW.match(t) for t in w[1:]):
            return "must be <name> <dx> <dy> [<scale> [<ax> <ay>]]: percent of the screen"
        dx, dy = float(w[1].rstrip("%")), float(w[2].rstrip("%"))
        if abs(dx) > 100 or abs(dy) > 100:
            return "moves it off the screen (dx and dy are percent of the screen, -100 to 100)"
        if len(w) == 4 and not 0.05 <= float(w[3].rstrip("%")) <= 10:
            return "scale must be between 0.05 and 10"
        fonts = (port or {}).get("fonts")
        if w[0].startswith("font_") and fonts and w[0] not in fonts:
            return "%s is not one of this game's fonts" % w[0]
        return None
    if kind == "box":
        if not _BOX.match(v):
            return "must be x y w h, percent of the screen"
        w, h = [float(t.rstrip("%")) for t in re.split(r"[ ,\t]+", v.strip())][2:]
        return None if w > 0 and h > 0 else "width and height must be above 0"
    if kind == "decimal":
        return None if _DEC.match(v) else "must be a number such as 2 or 1.5"
    if kind == "shotadds":
        bad = [t for t in _names(v) if t.count(":") != 1 or t.startswith(":") or t.endswith(":")]
        if bad:
            return "wants switch:shot pairs, not %s" % " ".join(bad)
        if port is None:
            return None
        p = check_value("switches", " ".join(t.split(":")[0] for t in _names(v)), port)
        return p or check_value("shots", " ".join(t.split(":")[1] for t in _names(v)), port)
    if kind == "shots":
        stock = (port or {}).get("stock") or {}
        known = set(s["name"] for s in stock.get("shots") or [])
        if not known:
            return None       # this title's shot names are read on the machine (jjpmodes.log)
        missing = [t for t in _names(v) if t not in known and not t.isdigit()]
        return None if not missing else "no shot called %s on this title" % " ".join(missing)
    if kind == "stockmode":
        stock = (port or {}).get("stock") or {}
        if port is None or not stock:
            return None
        known = set(stock.get("classes") or {}) | set(stock.get("objects") or {})
        return None if v in known else "is not one of this title's modes (its mode global or class)"
    if kind in ("rgb", "rgba"):
        h = v.lstrip("#")
        ok = _HEX.match(v) and len(h) in ((6,) if kind == "rgb" else (6, 8))
        return None if ok else "must be %s hex" % ("rrggbb" if kind == "rgb" else "rrggbb or rrggbbaa")
    if kind == "events":
        bad = [t for t in _names(v) if t not in START_EVENTS]
        if bad:
            return "%s: not a start event (%s)" % (" ".join(bad), ", ".join(START_EVENTS))
        hooks = (port or {}).get("hooks")
        if hooks:
            missing = [t for t in _names(v) if not hooks.get(START_EVENTS[t])]
            if missing:
                return "%s: %s has no %s hook" % (" ".join(missing), port.get("title", "this game"),
                                                  " ".join(START_EVENTS[t] for t in missing))
        return None
    if kind == "after":
        # the game's mode globals are known only from a live map (stock.objects, jjpstock.py
        # live); without one a name cannot be refused, as a global is not in the file
        names = [t for t in _names(v) if t != "any"]
        st = (port or {}).get("stock") or {}
        # PAD-1365: on the proc engine (no Mode class) a game mode is one of its mode procs
        objects = (set(st.get("objects") or ()) | set((port or {}).get("game_modes") or ())
                   | set((port or {}).get("proc_modes") or ()))
        if port is None or not objects:
            return None
        known = objects | set(st.get("classes") or ()) | set(port.get("mode_classes") or ())
        missing = [t for t in names if t not in known]
        return None if not missing else "not a game mode or Mode class of %s: %s" % (
            port.get("title", "this game"), " ".join(missing))
    if port is None:
        return None
    table = {"switches": "switches", "lamps": "lamps", "sound": "sounds", "font": "fonts",
             "modes": "game_modes"}.get(kind)
    if table is None:
        return None
    known = set(port.get(table, []))
    if table == "lamps":
        # a mode lights lamps (lp_*) or whole lamp groups (ls_*): MODES.md, jjpmodes.c find_lamps
        known |= set(port.get("lamp_groups", []))
    if table == "switches":
        known = set(s["symbol"] if isinstance(s, dict) else s for s in port.get("switches", []))
    if not known:
        return None
    missing = [t for t in (_names(v) if kind in ("switches", "lamps", "modes") else [v]) if t not in known]
    return None if not missing else "not in %s: %s" % (port.get("title", "this game"), " ".join(missing))


def _whole(v, default=0):
    v = (v or "").replace(",", "").replace("_", "").strip()
    return int(v) if _INT.match(v) else default


#: PAD-2492: the sounds a sound_by_mode line may change, and the highest music mode (1 is the plain keys' own)
BY_MODE_KEYS = ("sound_start", "sound_shot", "sound_complete", "sound_end", "music")
BY_MODE_MAX = 8


def parse_by_mode(v):
    """A sound_by_mode value, ``<music mode> <which sound> <file or game sound>`` -> (mode, key, sound), or None."""
    w = (v or "").split(None, 2)
    if len(w) < 3 or not _INT.match(w[0]) or not 2 <= int(w[0]) <= BY_MODE_MAX or w[1] not in BY_MODE_KEYS:
        return None
    return int(w[0]), w[1], w[2].strip()


def by_mode_lines(m):
    """[(music mode, key, sound)] of a mode's sound_by_mode lines (PAD-2492)."""
    return [r for r in (parse_by_mode(x) for x in (m.get("sound_by_mode") or "").split("\n")) if r]


def by_mode_value_problem(v, check):
    """What is wrong with a sound_by_mode value, or None. *check(kind, sound)* is the title's own sound check."""
    r = parse_by_mode(v)
    if r is None:
        return "must be <music mode, 2 to %d> <%s> <file or game sound>" % (BY_MODE_MAX, " or ".join(BY_MODE_KEYS))
    p = check("sound_file" if r[1] == "music" and not r[2].startswith("se_") else "sound_or_file", r[2])
    return "%s %s" % (r[1], p) if p else None


def by_mode_problems(fn, m, mode_dir=None):
    """PAD-2492: the same sound given twice for one music mode, and files that are not there."""
    out, seen = [], set()
    for mode, key, snd in by_mode_lines(m):
        if (mode, key) in seen:
            out.append("%s: sound_by_mode gives %s twice for music mode %d" % (fn, key, mode))
        seen.add((mode, key))
        if mode_dir and is_sound_file(snd) and "/" not in snd and not os.path.isfile(os.path.join(mode_dir, snd)):
            out.append("%s: sound_by_mode %d %s = %s, but there is no %s in the mode folder" % (fn, mode, key, snd, snd))
    return out


def spike2_rule_problems(fn, m, mode_dir=None):
    """PAD-1508: what Spike 2's rules need of the rest of a mode file."""
    out = by_mode_problems(fn, m, mode_dir)              # PAD-2492
    for line in (m.get("sound_at") or "").split("\n"):
        w = line.split(None, 1)
        if mode_dir and len(w) == 2 and is_sound_file(w[1].strip()) and not os.path.isfile(os.path.join(mode_dir, w[1].strip())):
            out.append("%s: sound_at = %s, but there is no %s in the mode folder" % (fn, line, w[1].strip()))
    if m.get("start_also") and not m.get("start"):
        out.append("%s: start_also adds to start, and there is no start line (it is ignored)" % fn)
    secs = _whole(m.get("seconds"), 20)
    for line in (m.get("sound_at") or "").split("\n"):
        w = line.split()
        if w and _INT.match(w[0]) and secs and _whole(w[0]) >= secs:
            out.append("%s: sound_at %s: the mode runs %d s, so it would never play (seconds left must be below that)"
                       % (fn, w[0], secs))
    return out


def played_problems(fn, m, mode_dir=None):
    """PAD-1512: what start_all, progress and game_type need of the rest of a mode file."""
    out = []
    names = _names(m.get("start_all", ""))
    if m.get("start_all_count") and not names:
        out.append("%s: start_all_count without a start_all line (it is ignored)" % fn)
    elif names and m.get("start_all_count") and _whole(m["start_all_count"]) > len(names):
        out.append("%s: start_all_count %s is more than the %d start_all names (every one is used)"
                   % (fn, m["start_all_count"], len(names)))
    for line in [l for l in (m.get("progress") or "").split("\n") if l.strip()]:
        w = line.split()
        if not names:
            out.append("%s: progress lines need a start_all line (a pane lights for each start_all mode played)" % fn)
            break
        if w and w[0] not in names:
            out.append("%s: progress %s: not one of its start_all modes (the line is skipped)" % (fn, w[0]))
        for pic in w[1:3]:
            if mode_dir and media_kind(pic) == "picture_file" and not os.path.isfile(os.path.join(mode_dir, pic)):
                out.append("%s: progress %s: there is no %s in the mode folder" % (fn, w[0], pic))
    if (m.get("progress_at") or m.get("progress_seconds") or m.get("progress_picture")) and not m.get("progress"):
        out.append("%s: progress_at / progress_seconds without a progress line (nothing to show)" % fn)
    return out


def game_type_problems(modes):
    """PAD-1512: the attract menu shows MAX_GAME_TYPES game types, each line once. A score table needs no
    game_type: without one it keeps the best runs in any game (PAD-2491, JJP: PAD-2536)."""
    out, seen = [], {}
    gts = [m for m in modes if (m.get("game_type") or "").strip()]
    if len(gts) > MAX_GAME_TYPES:
        out.append("%d modes have a game_type: the attract menu shows %d (%s left off)" % (
            len(gts), MAX_GAME_TYPES, ", ".join(m["file"] for m in gts[MAX_GAME_TYPES:])))
    for m in gts:
        k = m["game_type"].strip().lower()
        if k in seen:
            out.append("%s: game_type %s is %s's too (two menu lines would read the same)" % (m["file"], m["game_type"], seen[k]))
        seen.setdefault(k, m["file"])
    # PAD-1992: a challenge game belongs to a game type
    for m in modes:
        gt = (m.get("game_type") or "").strip()
        if not gt and (m.get("game_over") or "").strip().lower() == "yes":
            out.append("%s: game_over without a game_type (only a game started as its game type ends with it)" % m["file"])
        st = (m.get("score_table") or "").strip()
        if st:
            if st.isdigit() and not 0 <= int(st) <= 10:
                out.append("%s: score_table %s: the table keeps 1 to 10 places" % (m["file"], st))
    return out


def inside_problems(modes):
    """PAD-1508: an inside must name another mode of the folder, and no ring of them."""
    out = []
    by = {(m.get("name") or "").strip().lower(): m for m in modes}
    for m in modes:
        seen, cur = [], m
        while (cur.get("inside") or "").strip():
            nxt = by.get(cur["inside"].strip().lower())
            if nxt is None or nxt is cur:
                out.append("%s: inside %s: no other mode in the folder has that name (it would never start)"
                           % (cur["file"], cur["inside"].strip()))
                break
            if nxt is m or nxt in seen:
                out.append("%s: inside %s: the modes run inside each other in a ring (none could start)"
                           % (m["file"], m["inside"].strip()))
                break
            seen.append(nxt)
            cur = nxt
    return sorted(set(out))


def start_needs_problems(modes):
    """PAD-1508: a start_needs must name another mode of the folder."""
    out = []
    names = {(m.get("name") or "").strip().lower() for m in modes}
    for m in modes:
        need = (m.get("start_needs") or "").split()
        if need and need[-1] in ("ball", "game"):
            need = need[:-1]
        if need and " ".join(need).lower() not in names - {(m.get("name") or "").strip().lower()}:
            out.append("%s: start_needs %s: no other mode in the folder has that name (it would never start)"
                       % (m["file"], " ".join(need)))
    return out


def attract_items(mode_dir):
    """PAD-2136: the title.cfg's attract_item values, in order."""
    tc = os.path.join(mode_dir, "title.cfg")
    if not os.path.isfile(tc):
        return []
    with open(tc, encoding="utf-8", errors="replace") as f:
        return [v for _n, k, v in parse_cfg(f.read()) if k == "attract_item"]


def attract_file_problems(mode_dir, items, exts=None):
    """PAD-2136: each attract_item's picture or clip, and its sound (PAD-2836), must be in the mode folder (the
    build copies the folder's media). *items* = [(line, value)]."""
    out = []
    for n, v in items:
        p, it = parse_attract_item(v, exts)
        for f in (it["file"], it["sound"]) if p is None else ():
            if f and not os.path.isfile(os.path.join(mode_dir, f)):
                out.append("title.cfg:%d: attract_item %s, but there is no %s in the mode folder" % (n, it["file"] or "text", f))
    return out


def check_modes(mode_dir, port=None):
    """A mode folder checked the way jjpmodes.c will read it -> (modes, problems):
    modes = [{file, name, start, ...}], problems = ["file:line: ..."]."""
    problems, modes = [], []
    if not os.path.isdir(mode_dir):
        raise Refused("%s is not a folder" % mode_dir)
    title, screen, attract, stock_rows, menu_rows = {}, [], [], 0, 0
    tpath = os.path.join(mode_dir, "title.cfg")
    if os.path.isfile(tpath):
        with open(tpath, encoding="utf-8", errors="replace") as f:
            for n, k, v in parse_cfg(f.read()):
                kind = TITLE_KEYS.get(k) or KEYS.get(k)
                if kind is None:
                    problems.append("title.cfg:%d: unknown key %s" % (n, k))
                    continue
                p = check_value(kind, v, port)
                if p:
                    problems.append("title.cfg:%d: %s %s" % (n, k, p))
                if k == "stock_setting":                # PAD-2019: a line a stock row, checked above
                    stock_rows += 1
                    continue
                if k == "attract_item":                 # PAD-2136: a line an item, in order
                    attract.append((n, v))
                    if len(attract) == ATTRACT_MAX_ITEMS + 1:
                        problems.append("title.cfg:%d: more than %d attract_item lines; the runtime takes %d"
                                        % (n, ATTRACT_MAX_ITEMS, ATTRACT_MAX_ITEMS))
                    continue
                if k == "practice_row":                 # PAD-2372: a line a line of the menu
                    menu_rows += 1
                    if menu_rows == PRACTICE_ROWS_MAX + 1:
                        problems.append("title.cfg:%d: more than %d practice_row lines; the runtime takes %d"
                                        % (n, PRACTICE_ROWS_MAX, PRACTICE_ROWS_MAX))
                    continue
                if k == "shot_lamp":                    # PAD-2493: a line a shot
                    title[k] = title[k] + "\n" + v if title.get(k) else v
                    continue
                if k in TITLE_REPEATABLE:               # PAD-1515: a line each, up to the runtime's count
                    screen.append(v)
                    if len(screen) == MAX_SCREEN_LINES + 1:
                        problems.append("title.cfg:%d: more than %d screen_move / screen_hide lines; the runtime takes %d"
                                        % (n, MAX_SCREEN_LINES, MAX_SCREEN_LINES))
                    continue
                title[k] = v
    pic = title.get("game_type_picture", "")
    if pic and media_kind(pic) and "/" not in pic and not os.path.isfile(os.path.join(mode_dir, pic)):
        problems.append("title.cfg: game_type_picture = %s, but there is no %s in the mode folder" % (pic, pic))
    problems += attract_file_problems(mode_dir, attract)
    files = sorted(f for f in os.listdir(mode_dir) if f.endswith(".mode"))
    stocks = sorted(f for f in os.listdir(mode_dir) if f.endswith(".stock"))
    alone = (SEED_FILE, CLIPS_CFG, THEMES_CFG, SOUNDS_CFG, FEED_CFG, BUTTONS_CFG, SPEAKER_CFG, LIGHTS_FILE)       # PAD-2359: each goes without a mode too
    # ... and so do attract items, the access options and the stock game's own rows (PAD-2438)
    if not files and not stocks and not attract and not stock_rows and not access_on(mode_dir) \
            and not folder_play_alone(mode_dir, port) \
            and not any(os.path.isfile(os.path.join(mode_dir, n)) for n in alone):
        problems.append("no .mode or .stock files in %s" % mode_dir)
    if len(files) > MAX_MODES:
        problems.append("%d modes: the runtime takes %d, the rest are ignored" % (len(files), MAX_MODES))
    shot_switches = set()
    asked = modes_started_by_code(mode_dir)        # PAD-2240: another mode's code starts these
    for fn in files:
        with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
            text = f.read()
        rows = parse_cfg(text)
        for n, line in enumerate(text.splitlines(), 1):
            if len(line.encode("utf-8")) > MAX_CFG_LINE - 2:
                problems.append("%s:%d: the line is longer than %d characters; the runtime cuts it off there"
                                % (fn, n, MAX_CFG_LINE - 2))
        m = dict(title)
        for n, k, v in rows:
            if k in TITLE_KEYS:
                problems.append("%s:%d: %s belongs in title.cfg" % (fn, n, k))
                continue
            kind = KEYS.get(k)
            if kind is None:
                problems.append("%s:%d: unknown key %s" % (fn, n, k))
                continue
            # music is a file of ours, or one of the game's sounds by its se_ name (PAD-1948)
            p = check_value("sound_file" if k == "music" and not v.startswith("se_") else kind, v, port)
            if p:
                problems.append("%s:%d: %s %s" % (fn, n, k, p))
            if kind in ("switches", "lamps") and len(_names(v)) > MAX_LIST:
                problems.append("%s:%d: %s lists %d; the runtime takes %d" % (fn, n, k, len(_names(v)), MAX_LIST))
            if k in REPEATABLE and m.get(k):
                if m[k].count("\n") + 1 >= REPEATABLE[k]:
                    problems.append("%s:%d: more than %d %s lines; the runtime takes %d" % (fn, n, REPEATABLE[k], k, REPEATABLE[k]))
                m[k] = m[k] + "\n" + v   # every line, newline-joined (PAD-1508)
                continue
            m[k] = v
        for k in ("sound_start", "sound_shot", "sound_end", "sound_complete", "music", "picture", "video", "video_end",
                  "progress_picture"):
            v = m.get(k, "")
            if v and (k in ("music", "picture", "video", "video_end", "progress_picture") or is_sound_file(v)) and media_kind(v) \
                    and "/" not in v and not os.path.isfile(os.path.join(mode_dir, v)):
                problems.append("%s: %s = %s, but there is no %s in the mode folder" % (fn, k, v, v))
        for key in ("sound_files", "music_files"):     # PAD-2040: music_files, its code's other music (jm_music)
            for v in (m.get(key) or "").replace(",", " ").split():
                if is_sound_file(v) and "/" not in v and not os.path.isfile(os.path.join(mode_dir, v)):
                    problems.append("%s: %s names %s, but there is no %s in the mode folder" % (fn, key, v, v))
        code = m.get("code", "")
        if code and CODE_NAME.match(code):
            problems.extend(code_problems(mode_dir, fn, code, port, shot_switches))
        problems.extend(video_problems(mode_dir, fn, m))
        if not any(m.get(k) for k in START_RULES) and not (code and code_starts_itself(mode_dir, code)) \
                and fn[:-5] not in asked:
            problems.append("%s: no start rule (start, start_on, start_after, start_score, start_combo, start_all or "
                            "game_type%s): the mode would never start"
                            % (fn, ", or an idle() or game_mode() in its code that calls jm_start" if code else ""))
        if m.get("start_combo") and len(_names(m["start_combo"])) < 2:
            problems.append("%s: start_combo needs two switches or more" % fn)
        if m.get("start_score") and _INT.match(m["start_score"]) and int(m["start_score"].replace(",", "").replace("_", "")) <= 0:
            problems.append("%s: start_score must be above 0" % fn)
        complete = (m.get("complete") or "0").replace(",", "").replace("_", "")
        if not m.get("start") and not m.get("shots") and _INT.match(complete) and int(complete) > 0:
            problems.append("%s: complete = %s but no shots = (nothing can score it)" % (fn, m["complete"]))
        m["file"] = fn
        m.setdefault("name", fn[:-5])
        for k in ("start", "shots", "start_combo", "multiball_on", "add_ball", "coil_hold_on", "start_at"):
            shot_switches.update(t for t in _names(m.get(k, "")) if t.startswith(("switch_", "dswitch_")))
        if m.get("in_place_of") and port is not None and port.get("engine") == "proc":
            problems.append("%s: in_place_of: %s has no Mode class whose start could be held off, so a mode "
                            "cannot take a game mode's place there" % (fn, port.get("title", "this game")))
        if (code and CODE_NAME.match(code) and port is not None and port.get("engine") == "proc"
                and re.search(r"\.place\s*=", code_source(mode_dir, code) or "")):     # PAD-2042
            problems.append("%s: its code takes the place of the game's own modes, but %s has no Mode class whose "
                            "start could be held off" % (fn, port.get("title", "this game")))
        if (m.get("game_modes") or "").strip().lower() == "hold" and port is not None and port.get("engine") == "proc":
            problems.append("%s: game_modes = hold, but %s has no Mode class to hold off: use pause (hold "
                            "runs as pause there)" % (fn, port.get("title", "this game")))
        problems.extend(spike2_rule_problems(fn, m, mode_dir))
        problems.extend(TIES.problems(fn, m, port))    # PAD-2493
        problems.extend(played_problems(fn, m, mode_dir))
        if m.get("multiball_until") and not m.get("multiball"):
            problems.append("%s: multiball_until without a multiball line (it is ignored)" % fn)
        if m.get("auto_launch") and not m.get("multiball"):
            problems.append("%s: auto_launch without a multiball line (it is ignored)" % fn)
        if m.get("multiball_on") and not m.get("multiball"):
            problems.append("%s: multiball_on without a multiball line (it is ignored)" % fn)
        if (m.get("multiball_on") or "").strip() == "code" and not code:
            problems.append("%s: multiball_on = code, but it has no code to call jm_multiball: its balls never come" % fn)
        if (m.get("hold_ball") or "").strip() == "yes" and not code:
            problems.append("%s: hold_ball = yes, but it has no code to let go (jm_hold_ball(0)): the ball waits %d s"
                            % (fn, HOLD_MAX_S))
        if m.get("coil_hold") and title.get("coil_holds") != "on":
            problems.append("%s: coil_hold is off on this title until title.cfg says coil_holds = on "
                            "(after a check on the machine)" % fn)
        modes.append(m)
    problems.extend(start_needs_problems(modes))
    problems.extend(game_type_problems(modes))
    if stocks and port is not None and port.get("engine") == "proc":
        problems.append("%s: %s has no Mode class, so its own modes cannot be changed (.stock files are "
                        "ignored there)" % (" ".join(stocks), port.get("title", "this game")))
    if len(stocks) > MAX_STOCK:
        problems.append("%d .stock files: the runtime takes %d, the rest are ignored" % (len(stocks), MAX_STOCK))
    seen = {}
    for fn in stocks:
        with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
            rows = parse_cfg(f.read())
        m = {"file": fn, "stock": True}
        for n, k, v in rows:
            kind = STOCK_KEYS.get(k)
            if kind is None:
                problems.append("%s:%d: unknown key %s (a .stock file takes %s)" % (fn, n, k, ", ".join(STOCK_KEYS)))
                continue
            p = check_value(kind, v, port)
            if p:
                problems.append("%s:%d: %s %s" % (fn, n, k, p))
            if kind in ("shots", "shotadds") and len(_names(v)) > MAX_LIST:
                problems.append("%s:%d: %s lists %d; the runtime takes %d" % (fn, n, k, len(_names(v)), MAX_LIST))
            m[k] = v
        if not m.get("mode"):
            problems.append("%s: no mode = <the game's mode> (its global, e.g. cl_mode, or its class)" % fn)
        elif m["mode"] in seen:
            problems.append("%s: %s is already changed by %s (the runtime keeps the first)" % (fn, m["mode"], seen[m["mode"]]))
        else:
            seen[m["mode"]] = fn
        if m.get("points") and m.get("points_x"):
            problems.append("%s: points and points_x both set (points wins)" % fn)
        if not any(m.get(k) for k in ("seconds", "points", "points_x", "shots_off", "shots_add")):
            problems.append("%s: changes nothing (seconds, points, points_x, shots_off or shots_add)" % fn)
        shot_switches.update(t.split(":")[0] for t in _names(m.get("shots_add", "")))
        modes.append(m)
    if len(shot_switches) > MAX_SHOT_SWITCHES:
        problems.append("%d different shot switches; the runtime wraps %d" % (len(shot_switches), MAX_SHOT_SWITCHES))
    return modes, problems


# ============================================================================= a mode's own C++ (PAD-1384)
CODE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")
#: string literals in a mode's C++ that name the game's things, by prefix -> (what, port check)
_CODE_LITERAL = re.compile(r'"((?:switch|dswitch|coil|lp|ls|se)_[A-Za-z0-9_]+)"')
#: PAD-2691: the switches jm_drop looks at: checked as names, but a hit on one is not a shot of the mode's for that
_CODE_DROP = re.compile(r'(jm_drop\(\s*[^,;]+,\s*"[^"]*"\s*,\s*)"([^"]*)"')
#: a picture or video its code shows (jm_picture / jm_video / jm_layer, PAD-1948): a file of the mode folder
_CODE_MEDIA_NAME = re.compile(r'"([^"\/\s]+\.(?:webm|mp4|png|jpg|jpeg))"', re.I)
_CODE_MEDIA = re.compile(r'(?:jm_(?:picture|video)\(\s*|jm_layer\(\s*\w+\s*,\s*)"([^"]+)"')


def code_source(mode_dir, code):
    p = os.path.join(mode_dir, code + ".cpp")
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read()


def code_starts_itself(mode_dir, code):
    """A mode whose C++ registers idle(), game_mode() (PAD-1512) or place() (PAD-2042) starts itself (jm_start), so needs
    no start rule. With no source here (a built .so alone), it is taken at its word."""
    src = code_source(mode_dir, code)
    return src is None or re.search(r"\.(idle|game_mode|place)\s*=", src) is not None or (   # PAD-2040: or always()/ball() that start it
        re.search(r"\.(always|ball)\s*=", src) is not None and "jm_start(" in src)


def modes_started_by_code(mode_dir):
    """PAD-2240: the modes (file names without .mode) another mode's C++ starts with jm_start_mode("..."): a Start the
    mode block naming another mode. Such a mode needs no start rule of its own."""
    out = set()
    try:
        names = [n for n in os.listdir(mode_dir) if n.endswith(".cpp")]
    except OSError:
        return out
    for n in names:
        out.update(re.findall(r'jm_start_mode\(\s*"([^"\\]+)"', code_source(mode_dir, n[:-4]) or ""))
    return out


def code_names(src):
    return sorted(set(_CODE_LITERAL.findall(_CODE_DROP.sub(r'\1""', src or ""))))


def code_problems(mode_dir, fn, code, port, shot_switches):
    """A mode's code: built, and every game name its C++ writes is one the game has."""
    out = []
    so = os.path.join(mode_dir, code + ".so")
    src_path = os.path.join(mode_dir, code + ".cpp")
    src = code_source(mode_dir, code)
    if src is None and not os.path.isfile(so):
        return ["%s: code = %s, but there is no %s.cpp (or %s.so) in the mode folder" % (fn, code, code, code)]
    if not os.path.isfile(so):
        out.append("%s: %s.cpp is not built yet (Check builds it)" % (fn, code))
    elif src is not None and os.path.getmtime(src_path) > os.path.getmtime(so) + 1:
        out.append("%s: %s.cpp changed since it was built (Check builds it)" % (fn, code))
    for name in code_names(src):
        if name.startswith(("switch_", "dswitch_")):
            p = check_value("switches", name, port)
            shot_switches.add(name)
        elif name.startswith("coil_"):
            p = _coil_problem(name, "pulse", port) if port else None
        elif name.startswith(("lp_", "ls_")):
            p = check_value("lamps", name, port)
        else:
            p = check_value("sound", name, port)
        if p:
            out.append("%s: %s.cpp names %s: %s" % (fn, code, name, p))
    for name in sorted({n for m in _CODE_DROP.finditer(src or "") for n in m.group(2).split()}):
        p = check_value("switches", name, port)
        if p:
            out.append("%s: %s.cpp names %s: %s" % (fn, code, name, p))
    # ...and any file it names by a picture's or a video's ending, wherever its code keeps the name
    for name in sorted(set(_CODE_MEDIA.findall(src or "")) | set(_CODE_MEDIA_NAME.findall(src or ""))):
        if media_kind(name) not in ("picture_file", "video_file") or "/" in name or "\\" in name:
            out.append("%s: %s.cpp shows %s: must be a picture or video file in the mode folder" % (fn, code, name))
        elif not os.path.isfile(os.path.join(mode_dir, name)):
            out.append("%s: %s.cpp shows %s, but there is no %s in the mode folder" % (fn, code, name, name))
    return out


def build_code(mode_dir, code, cxx=None):
    """<code>.cpp -> <code>.so in the mode folder with modes/sdk/build_code.sh (g++ in this Linux)
    -> (ok, output)."""
    env = dict(os.environ)
    if cxx:
        env["CXX"] = cxx
    r = subprocess.run(["bash", os.path.join(HERE, "modes", "sdk", "build_code.sh"),
                        os.path.join(mode_dir, code + ".cpp"), os.path.join(mode_dir, code + ".so")],
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    return r.returncode == 0, r.stdout


def code_modes(mode_dir):
    """[(mode file, code name)] of the folder's modes that have code."""
    out = []
    for fn in sorted(f for f in os.listdir(mode_dir) if f.endswith(".mode")):
        with open(os.path.join(mode_dir, fn), encoding="utf-8", errors="replace") as f:
            for _n, k, v in parse_cfg(f.read()):
                if k == "code" and CODE_NAME.match(v):
                    out.append((fn, v))
    return out


def ensure_cxx():
    """g++ here, installed the first time (as root: the app's Linux), as the JJP pipeline does
    gcc -> None, or why there is none."""
    if shutil.which("g++"):
        return None
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("g++ is not in this Linux: installing it (once)...", flush=True)
        for cmd in ("DEBIAN_FRONTEND=noninteractive apt-get install -y g++",
                    "apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y g++",
                    "dnf install -y gcc-c++", "pacman -S --noconfirm gcc", "apk add --no-cache g++"):
            if subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0                     and shutil.which("g++"):
                return None
    return "no g++ in this Linux (install it: apt-get install g++)"


def build_codes(a):
    """`code`: build every mode's C++ in a folder (only those changed, or all with --all)."""
    bad = 0
    todo = [c for _f, c in code_modes(a.modes) if os.path.isfile(os.path.join(a.modes, c + ".cpp"))]
    why = ensure_cxx() if todo else None
    if why:
        print("refused: " + why)
        return 2
    for fn, code in code_modes(a.modes):
        src, so = os.path.join(a.modes, code + ".cpp"), os.path.join(a.modes, code + ".so")
        if not os.path.isfile(src):
            print("%s: no %s.cpp (keeping %s)" % (fn, code, "its .so" if os.path.isfile(so) else "nothing"))
            continue
        if not a.all and os.path.isfile(so) and os.path.getmtime(so) + 1 >= os.path.getmtime(src):
            print("%s: %s.so is up to date" % (fn, code))
            continue
        ok, out = build_code(a.modes, code)
        print("%s: %s" % (fn, out.strip() or ("built" if ok else "FAILED")))
        bad += not ok
    return 1 if bad else 0


# ============================================================================= rungame.sh
def has_modes_hook(text):
    return any(ln.startswith(MODES_HOOK_MARK) for ln in text.split("\n"))


def hook_rungame_modes(text):
    """rungame.sh with MODES_HOOK_LINES after the runonce.sh line (idempotent; refused when the
    anchor is not exactly one line - a rungame.sh this tool does not know is not edited blind)."""
    if has_modes_hook(text):
        return text
    lines = text.split("\n")
    at = [i for i, ln in enumerate(lines) if ln.strip() == RUNONCE_LINE]
    if len(at) != 1:
        raise Refused("rungame.sh: expected exactly one '%s' line to hook after, found %d" % (RUNONCE_LINE, len(at)))
    i = at[0] + 1
    return "\n".join(lines[:i] + MODES_HOOK_LINES + lines[i:])


def strip_modes_hook(text):
    lines = text.split("\n")
    out, i = [], 0
    while i < len(lines):
        if lines[i].startswith(MODES_HOOK_MARK):
            if out and out[-1] == "":
                out.pop()
            i += 2
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def video_problems(mode_dir, fn, m):
    """PAD-1674: a video mode's built files are there, and every file its .vmcfg names (jjp_vmode.c reads them)."""
    slug = m.get("video_mode", "")
    if not slug:
        return ["%s: video_hold without video_mode" % fn] if m.get("video_hold") else []
    if not CODE_NAME.match(slug):
        return []
    out = []
    cfg = os.path.join(mode_dir, slug + ".vmcfg")
    for ext in (".vmpack", ".vmcfg"):
        if not os.path.isfile(os.path.join(mode_dir, slug + ext)):
            out.append("%s: video_mode = %s, but %s%s is not in the mode folder (the app builds it from %s/video_mode.json)"
                       % (fn, slug, slug, ext, slug))
    if os.path.isfile(cfg):
        with open(cfg, encoding="utf-8", errors="replace") as f:
            for line in f:
                w = line.split()
                at = {"pic": 2, "clip": 2, "sound": 3, "quiet": 1}.get(w[0] if w else "")    # the file's word
                names = [w[at]] if at is not None and len(w) > at else []
                if w and w[0] == "clip" and len(w) > 3:
                    names.append(w[3])                                   # the clip's own sound
                for name in names:
                    if not os.path.isfile(os.path.join(mode_dir, name)):
                        out.append("%s: video mode %s names %s, which is not in the mode folder" % (fn, slug, name))
    if m.get("code"):
        pass                    # its code reads the play's outcome (jm_video_outcome): both may be on one mode
    return out


# ============================================================================= build
BUTTONS_CFG = "buttons.cfg"                  # PAD-2373: remote buttons, read by jjp_buttons.c
SPEAKER_CFG = "speaker.cfg"                  # PAD-2799: the machine as a speaker, read by jjp_speaker.c
FEED_CFG = "scorefeed.cfg"                   # PAD-2101: the score feed's address, read by jjp_feed.c
PATTERNS_DIR = "cab_rec"                     # PAD-2688: the light by light patterns those shows play
LIGHTS_FILE = "lights.show"                  # PAD-2139: the light shows, read by jjpmodes.c (pinball_decryptor/plugins/maker_lights.py)
CLIPS_CFG = "clips.cfg"                      # PAD-2135: random clips (padclips.h), their files in clips/
CLIPS_DIR = "clips"
SOUNDS_CFG = "sounds.cfg"                    # PAD-2134: music modes and sounds (padsounds.h), their files in sounds/
SOUNDS_DIR = "sounds"
THEMES_CFG = "themes.cfg"                    # PAD-2497: themes (plugins/mode_themes.py), their files in themes/
THEMES_DIR = "themes"
GAMEFILES_CFG = "gamefiles.cfg"              # PAD-2497: the game files those two stand in for, told by their bytes
SEED_FILE = "pad_defaults.seed"              # PAD-2140: default settings, written by jjpmodes.c on a fresh machine


def write_shot_lamps(mode_dir, modes, port):
    """PAD-2493: shotlamps.cfg beside the modes - for each one with light_shots, the inserts the runtime lights
    ("<file> <colour> <pattern> <lamp> ..."), and for each on the mode list the start switches a ball rests on
    ("<file> hold <switch> ...").  Made by every check that has the title's port; gone when none asks."""
    rows = []
    for m in modes:
        _p, color, pattern = TIES.parse_light_shots(m.get("light_shots"))
        lamps = TIES.lit(m, port)[0] if color else []
        if lamps:
            rows.append(" ".join([m["file"], color, pattern] + lamps))
        if TIES.is_select(m):       # the mode list holds the ball when it opens on a switch the ball rests on
            rests = [s for s in TIES.words(m.get("start")) if TIES.rests(s)]
            if rests:
                rows.append(" ".join([m["file"], "hold"] + rests))
    path = os.path.join(mode_dir, SHOT_LAMPS_CFG)
    text = "# written by PAD from light_shots and starts_on\n" + "\n".join(rows) + "\n" if rows else ""
    old = ""
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            old = f.read()
    if text and text != old:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    elif old and not text:
        os.unlink(path)


def folder_files(mode_dir):
    """The files a mode folder carries to the machine: title.cfg, every .mode and .stock, every
    sound, picture and video file (a mode's own media, PAD-1352), every mode's built code
    (<name>.so, PAD-1384; its .cpp and blocks stay home) and every video mode's built files (its
    <slug>.vmpack and .vmcfg beside its pictures, sounds and clips, PAD-1674; its document stays home)
    and the score feed's scorefeed.cfg (PAD-2101), the default settings' pad_defaults.seed (PAD-2140), random
    clips' clips.cfg with clips/<file> (PAD-2135), the title's light shows, lights.show (PAD-2139), and the spoken
    scores' words, speak/<word file> (PAD-2138)."""
    out = []
    for fn in sorted(os.listdir(mode_dir)):
        p = os.path.join(mode_dir, fn)
        if os.path.isfile(p) and (fn.endswith(MODE_FILES + (".so", ".vmpack", ".vmcfg")) or fn in ("title.cfg", FEED_CFG, BUTTONS_CFG, SEED_FILE, LIGHTS_FILE, SHOT_LAMPS_CFG, CAPTIONS_CFG) or media_kind(fn)
                               or (fn == CLIPS_CFG and os.path.isdir(os.path.join(mode_dir, CLIPS_DIR)))
                               or (fn == SOUNDS_CFG and os.path.isdir(os.path.join(mode_dir, SOUNDS_DIR)))):
            out.append((fn, p))
    d = os.path.join(mode_dir, CLIPS_DIR)              # PAD-2135: random clips' files, beside clips.cfg
    if os.path.isfile(os.path.join(mode_dir, CLIPS_CFG)) and os.path.isdir(d):
        out += [(CLIPS_DIR + "/" + fn, os.path.join(d, fn)) for fn in sorted(os.listdir(d))
                if os.path.isfile(os.path.join(d, fn))]
    d = os.path.join(mode_dir, SOUNDS_DIR)             # PAD-2134: music modes' and sounds' files, beside sounds.cfg
    if os.path.isfile(os.path.join(mode_dir, SOUNDS_CFG)) and os.path.isdir(d):
        out += [(SOUNDS_DIR + "/" + fn, os.path.join(d, fn)) for fn in sorted(os.listdir(d))
                if os.path.isfile(os.path.join(d, fn))]
    out += speaker_files(mode_dir)                     # PAD-2799: the speaker's setting and its programs
    out += theme_files(mode_dir)
    p = os.path.join(mode_dir, GAMEFILES_CFG)
    if os.path.isfile(p) and any(fn in (CLIPS_CFG, THEMES_CFG) for fn, _p in out):
        out.append((GAMEFILES_CFG, p))
    out += speak_files(mode_dir)                       # PAD-2138: the spoken scores' words
    out += light_files(mode_dir)                       # PAD-2688: the light shows' patterns
    return out


def speaker_files(mode_dir):
    """PAD-2799: ``[(path in the mode folder, file)]`` of the machine as a speaker, [] with no speaker.cfg: that file, and
    unless it says off the receivers and their script, which the app ships (pinball_decryptor/resources/speaker)."""
    cfg = os.path.join(mode_dir, SPEAKER_CFG)
    try:
        with open(cfg, encoding="utf-8", errors="replace") as f:
            words = [ln.split(" ", 1)[0].strip() for ln in f]
    except OSError:
        return []
    out = [(SPEAKER_CFG, cfg)]
    if "fifo" not in words:
        return out
    at = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "pinball_decryptor", "resources", "speaker")
    for fn in ("speaker.sh", "shairport-sync", "dlna-speaker") + (("bt-speaker",) if "bluetooth" in words else ()):
        p = os.path.normpath(os.path.join(at, fn) if fn.endswith(".sh") else os.path.join(at, "x86_64", fn))
        if not os.path.isfile(p):
            raise Refused("the app's speaker files are missing (%s)" % p)
        out.append((fn, p))
    return out


def theme_files(mode_dir):
    """PAD-2497: ``[(path in the mode folder, file)]`` of the themes, [] with none."""
    if not os.path.isfile(os.path.join(mode_dir, THEMES_CFG)):
        return []
    d = os.path.join(mode_dir, THEMES_DIR)
    return [(THEMES_CFG, os.path.join(mode_dir, THEMES_CFG))] + [
        (THEMES_DIR + "/" + fn, os.path.join(d, fn)) for fn in (sorted(os.listdir(d)) if os.path.isdir(d) else ())
        if os.path.isfile(os.path.join(d, fn))]


def light_files(mode_dir):
    """PAD-2688: ``[(path in the mode folder, file)]`` of the light by light patterns the light shows play: the files
    in cab_rec/ that lights.show names (``rec <i> <file>``). A pattern no show plays stays home."""
    try:
        with open(os.path.join(mode_dir, LIGHTS_FILE), encoding="utf-8", errors="replace") as f:
            names = [ln.rstrip("\r\n").split(" ", 2)[2] for ln in f if ln.startswith("rec ") and ln.count(" ") > 1]
    except OSError:
        return []
    out = [(PATTERNS_DIR + "/" + n, os.path.join(mode_dir, PATTERNS_DIR, n)) for n in dict.fromkeys(names)
           if n == os.path.basename(n.replace("\\", "/"))]
    return [(n, p) for n, p in out if os.path.isfile(p)]


def speak_files(mode_dir):
    """PAD-2138: ``[(path in the mode folder, file)]`` of the spoken scores' words (speak/speak_NN_<word>.wav, made by
    the app with the computer's voice: pinball_decryptor/plugins/mode_access.py), all 34 or none."""
    d = os.path.join(mode_dir, SPEAK_DIR)
    got = [(SPEAK_DIR + "/" + speak_file(i), os.path.join(d, speak_file(i))) for i in range(len(SPEAK_WORDS))]
    return got if all(os.path.isfile(p) for _n, p in got) else []


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def build_runtime(libdir, out):
    """jjpmodes.c built by buildmods.sh against the glibc in *libdir* (an image's own) -> out.
    Raises Refused with the build's last lines when it fails (no gcc, a glibc too new...)."""
    import subprocess
    env = dict(os.environ, JJP_MODS_LIBDIR=libdir, JJP_MODS_SO=out)
    r = subprocess.run(["bash", os.path.join(HERE, "buildmods.sh")], env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, errors="replace")
    if r.returncode != 0 or not os.path.isfile(out):
        tail = " | ".join([ln for ln in (r.stdout or "").splitlines() if ln.strip()][-4:])
        raise Refused("building the mode runtime failed (rc %d): %s" % (r.returncode, tail))
    print("runtime: built against the image's glibc (%d bytes)" % os.path.getsize(out), flush=True)
    return out


def stage_modes(mj, raw, so_path, mode_dir, manifest):
    """The SDK + modes into a root image (loop-mounted rw), rungame.sh hooked; e2fsck after.
    *so_path* None builds the runtime against this root's own glibc first (PAD-1350: the app
    builds with no runtime of its own lying about).  -> {path in the root: sha256}."""
    staged = collections.OrderedDict()

    def put(src, rel, mode):
        dest = mnt + rel
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if isinstance(src, bytes):
            with open(dest, "wb") as f:
                f.write(src)
        else:
            shutil.copyfile(src, dest)
        os.chmod(dest, mode)
        try:
            os.chown(dest, 0, 0)
        except (OSError, AttributeError):
            pass
        staged[rel] = sha256_file(dest)

    with mj.LoopRW(raw) as mnt:
        rg = mnt + RUNGAME
        if not os.path.isfile(rg):
            raise Refused("%s: no %s in this root - not a JJP game image" % (raw, RUNGAME))
        d = mnt + PADMODES_DIR
        if os.path.isdir(d):
            shutil.rmtree(d)
        if so_path is None:
            so_path = build_runtime(mnt + ROOT_LIBDIR, os.path.join(os.path.dirname(raw), "jjpmodes.so"))
        manifest["so_sha256"] = sha256_file(so_path)
        put(so_path, PADMODES_DIR + "/jjpmodes.so", 0o755)
        for fn, p in folder_files(mode_dir):
            put(p, PADMODES_DIR + "/modes/" + fn, 0o644)
        versions = content_version(mode_dir)      # PAD-1997: the machine shows it; Send says what it replaces
        manifest.update(versions)
        put((versions["version_line"] + "\n").encode(), PADMODES_DIR + "/version.txt", 0o644)
        put(PADMODES_SH.encode(), MODES_HOOK, 0o755)
        with open(rg, "r", encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
        hooked = hook_rungame_modes(text)
        if hooked != text:
            mode = os.stat(rg).st_mode & 0o7777
            with open(rg, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(hooked)
            os.chmod(rg, mode)
        staged[RUNGAME] = sha256_file(rg)
        manifest["staged"] = dict(staged)
        put((json.dumps(manifest, indent=1) + "\n").encode(), PADMODES_DIR + "/build.json", 0o644)
        mj.syncfs(mnt)
    rc = mj.e2fsck(raw)
    mj.say("staged %d file(s) into %s (e2fsck rc %d)" % (len(staged), os.path.basename(raw), rc))
    return staged


class _UnpackMeter:
    """PAD-1375: the first use of an ISO restores its game partition (2.5 to 8 GB compressed:
    about 25 to 95 s off a healthy drive, longer off a slow one, PAD-2599); a line every 2% so the app's status line moves."""

    def __init__(self, mj, info, iso):
        self.total = max(1, info.piece_bytes(mj.ROOT_PART))
        self.name = os.path.basename(iso)
        self.t0, self.last = time.time(), -1

    def sample(self, fed):
        pct = int(100 * fed / self.total)
        if pct // 2 != self.last // 2 and pct < 100:
            self.last = pct
            el = time.time() - self.t0
            left = el * (100 - pct) / pct if pct else 0
            print("unpacking %s's game partition (once per ISO): %d%%%s" % (
                self.name, pct, ", about %d min left" % max(1, round(left / 60)) if pct >= 4 else ""), flush=True)


def _stop_on_sigterm():
    """A SIGTERM (the app's Cancel) raises Refused, so the with-blocks unmount and the
    finally deletes the scratch, instead of dying with the ISO and the root still mounted."""
    import signal

    def stop(*_a):
        raise Refused("cancelled")
    try:
        signal.signal(signal.SIGTERM, stop)
    except (ValueError, OSError):                       # not the main thread
        pass


def new_manifest(mode_dir, modes, source, title, game_version):
    """build.json's first half: what was put in, and which game it was put into."""
    return collections.OrderedDict([
        ("tool", TOOL), ("version", VERSION), ("written", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        ("source_iso", source), ("title", title), ("game_version", game_version),
        ("modes", [collections.OrderedDict((k, m_.get(k, "")) for k in ("file", "name", "start", "seconds", "points"))
                   for m_ in modes if not m_.get("stock")]),
        ("stock", [collections.OrderedDict((k, m_.get(k, "")) for k in ("file",) + tuple(STOCK_KEYS))
                   for m_ in modes if m_.get("stock")]),
        ("media", [fn for fn, _p in folder_files(mode_dir) if media_kind(fn) and "/" not in fn]),
    ])


def stage(a):
    """PAD-2359: a mode folder into a root image that is already unpacked - what the Write tab runs on the image it
    is about to pack, so one Write carries the replaced files and the modes.  The same files as `build` puts there."""
    import mkjjpmulti as mj
    mj.require_root("stage")
    _stop_on_sigterm()
    mj.need_tools("gcc", "objdump", "nm", "e2fsck", "losetup", "mount", "umount")
    raw = os.path.abspath(a.raw)
    if not os.path.isfile(raw):
        raise Refused("%s does not exist" % raw)
    port = json.load(open(a.port)) if a.port else None
    modes, problems = check_modes(a.modes, port)
    if port:
        write_shot_lamps(a.modes, modes, port)          # PAD-2493
    for p in problems:
        print("problem: " + p)
    if problems:
        raise Refused("%d problem(s) in the modes" % len(problems))
    so = os.path.join(os.path.dirname(raw), "jjpmodes.so")
    try:
        staged = stage_modes(mj, raw, None, a.modes, new_manifest(a.modes, modes, a.source, a.title, a.game_version))
    finally:
        if os.path.isfile(so):
            os.unlink(so)
    for rel in list(staged) + [PADMODES_DIR + "/build.json"]:
        print("staged-file: " + rel)
    if modes:
        print("%d mode(s) staged" % len(modes))
    return 0


def build(a):
    import mkjjpmulti as mj
    mj.require_root("build")
    _stop_on_sigterm()
    mj.need_tools("partclone.ext4", "partclone.restore", "gunzip", "split", "e2fsck", "losetup", "mount",
                  "umount", "debugfs", "xorriso", "cp")
    iso = os.path.abspath(a.iso)
    if not os.path.isfile(iso):
        raise Refused("%s does not exist" % iso)
    so = None
    if a.so:
        so = os.path.abspath(a.so)
        if not os.path.isfile(so):
            raise Refused("%s does not exist - build it with buildmods.sh (or leave out --so)" % so)
        with open(so, "rb") as f:
            if f.read(4) != b"\x7fELF":
                raise Refused("%s is not an ELF library" % so)
    else:
        mj.need_tools("gcc", "objdump", "nm")
    port = json.load(open(a.port)) if a.port else None
    modes, problems = check_modes(a.modes, port)
    if port:
        write_shot_lamps(a.modes, modes, port)          # PAD-2493
    for p in problems:
        print("problem: " + p)
    if problems and not a.force:
        raise Refused("%d problem(s) in %s (--force writes it anyway)" % (len(problems), a.modes))
    out = os.path.abspath(mj.check_output_path(a.out, [iso], force=a.force or a.overwrite))
    work = os.path.abspath(a.workdir) if a.workdir else os.path.join(os.path.dirname(out), ".mkjjpmodes_" + os.path.basename(out))
    os.makedirs(work, exist_ok=True)
    t0 = time.time()
    try:
        with mj.IsoMount(iso, os.path.join(work, "iso")) as m:
            info = mj.iso_info(iso, m)
            info.check_stock_shape("the ISO")
            cache = mj.cached_root_raw(iso, a.cache_dir, m, info, _UnpackMeter(mj, info, iso))
            work_raw = os.path.join(work, "sda3.raw")
            mj.say("copying the cached root %s -> %s" % (cache, work_raw))
            mj.sparse_copy(cache, work_raw)
            # so_sha256: stage_modes records it - with no --so the runtime is built there,
            # against the root's own glibc (PAD-1350)
            manifest = new_manifest(a.modes, modes, os.path.basename(iso), info.title or info.name, info.game_version)
            staged = stage_modes(mj, work_raw, so, a.modes, manifest)
            chunks = mj.partclone_root(work_raw, os.path.join(work, "chunks"), info.split_size(), None, None)
            mj.say("root: %d piece(s), %s compressed" % (len(chunks), mj._gb(sum(os.path.getsize(c) for c in chunks))))
            iso_dir = os.path.join(work, "isofiles", "padmodes")
            if os.path.isdir(iso_dir):
                shutil.rmtree(iso_dir)
            os.makedirs(os.path.join(iso_dir, "modes"))
            for fn, p in folder_files(a.modes):
                os.makedirs(os.path.dirname(os.path.join(iso_dir, "modes", fn)), exist_ok=True)
                shutil.copyfile(p, os.path.join(iso_dir, "modes", fn))
            manifest["staged"] = dict(staged)
            with open(os.path.join(iso_dir, "build.json"), "w") as f:
                f.write(json.dumps(manifest, indent=1) + "\n")
            maps = [(c, mj.PARTIMAG + "/" + os.path.basename(c)) for c in chunks]
            maps.append((iso_dir, ISO_MODES_DIR))
            removes = [ISO_MODES_DIR] if os.path.isdir(os.path.join(m, ISO_MODES_DIR.lstrip("/"))) else []
            if os.path.exists(out):
                os.unlink(out)
            mj.xorriso_build(iso, out, removes, [(mj.PARTIMAG, mj.ROOT_PIECE + ".gz.*")], maps, [], None, None)
        size = os.path.getsize(out)
        mj.say("wrote %s: %s in %d s, %d mode(s)" % (out, mj._gb(size), int(time.time() - t0), len(modes)))
        print("iso-size %d written" % size)
        return 0
    finally:
        if not a.keep_work and os.path.isdir(work):
            shutil.rmtree(work, ignore_errors=True)


def runtime(a, quiet=False):
    """PAD-1375: jjpmodes.so built against the glibc in a stock ISO's own root, the same build
    ``build`` runs, without writing an ISO: what a stick installs.  The root comes from the
    rig-shaped root cache (restored once per ISO) and is mounted read-only.  -> the .so path."""
    import mkjjpmulti as mj
    mj.require_root("runtime")
    _stop_on_sigterm()
    mj.need_tools("partclone.restore", "gunzip", "losetup", "mount", "umount", "gcc", "objdump", "nm")
    iso = os.path.abspath(a.iso)
    if not os.path.isfile(iso):
        raise Refused("%s does not exist" % iso)
    out = os.path.abspath(a.out)
    work = os.path.abspath(a.workdir or "/var/tmp/pad_jjpmodes_runtime")
    os.makedirs(work, exist_ok=True)
    built = os.path.join(work, "jjpmodes.so")
    with mj.IsoMount(iso, os.path.join(work, "iso")) as m:
        info = mj.iso_info(iso, m)
        info.check_stock_shape("the ISO")
        raw = mj.cached_root_raw(iso, a.cache_dir, m, info, _UnpackMeter(mj, info, iso))
    with mj.LoopRW(raw, readonly=True) as mnt:
        if not os.path.isfile(mnt + RUNGAME):
            raise Refused("%s: no %s in its root - not a JJP game image" % (iso, RUNGAME))
        build_runtime(mnt + ROOT_LIBDIR, built)
    with open(built, "rb") as f:
        data = f.read()
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out + ".part", "wb") as f:
        f.write(data)
    os.replace(out + ".part", out)
    if not quiet:
        print("runtime %s: %d bytes, sha256 %s" % (out, len(data), hashlib.sha256(data).hexdigest()))
    return out


def inspect(a):
    """What a mode ISO carries (its /jjp/padmodes/build.json), read with xorriso: no root needed."""
    import subprocess
    import tempfile
    d = tempfile.mkdtemp(prefix="mkjjpmodes_")
    try:
        r = subprocess.run(["xorriso", "-osirrox", "on", "-indev", a.iso, "-extract", ISO_MODES_DIR + "/build.json",
                            os.path.join(d, "build.json")], capture_output=True, text=True)
        p = os.path.join(d, "build.json")
        if r.returncode != 0 or not os.path.isfile(p):
            print("no custom modes on %s" % a.iso)
            return 1
        man = json.load(open(p))
        print("%s %s: %d custom mode(s), written %s by %s %s" % (man.get("title"), man.get("game_version"),
              len(man.get("modes", [])), man.get("written"), man.get("tool"), man.get("version")))
        for m in man.get("modes", []):
            print("  %-24s start %-28s %s s, %s a shot" % (m.get("name"), start_text(m), m.get("seconds") or "20",
                                                           m.get("points") or "1000000"))
        for m in man.get("stock", []):
            print("  game mode %-14s %s" % (m.get("mode"), ", ".join("%s %s" % (k, m[k]) for k in STOCK_KEYS
                                                                      if k != "mode" and m.get(k))))
        return 0
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check", help="check a mode folder (and, with --port, its names against a title)")
    s.add_argument("--modes", required=True)
    s.add_argument("--port", help="the title's port JSON (jjpport.py) to check every name against")
    s = sub.add_parser("code", help="build the modes' own C++ (<name>.cpp -> <name>.so; needs g++)")
    s.add_argument("--modes", required=True)
    s.add_argument("--all", action="store_true", help="build them all, not only the changed ones")
    s = sub.add_parser("build", help="write the install ISO with the modes (root, WSL)")
    s.add_argument("--iso", required=True)
    s.add_argument("--modes", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--so", help="a runtime built already (buildmods.sh's %s); left out, it is built "
                              "against the ISO's own glibc" % SO_DEFAULT)
    s.add_argument("--port")
    s.add_argument("--cache-dir")
    s.add_argument("--workdir")
    s.add_argument("--keep-work", action="store_true")
    s.add_argument("--force", action="store_true", help="write it despite problems in the modes")
    s.add_argument("--overwrite", action="store_true", help="replace an earlier output")
    s = sub.add_parser("stage", help="put the modes into an unpacked game partition image (root, WSL)")
    s.add_argument("--raw", required=True)
    s.add_argument("--modes", required=True)
    s.add_argument("--port")
    s.add_argument("--source", default="", help="the install ISO's file name, for build.json")
    s.add_argument("--title", default="")
    s.add_argument("--game-version", default="")
    s = sub.add_parser("inspect", help="list the modes a mode ISO carries")
    s.add_argument("--iso", required=True)
    s = sub.add_parser("stick", help="write a USB stick folder: the Update USB hot fix installs the modes "
                                     "(or turns them off/on, or removes them), no reinstall")
    s.add_argument("--out", required=True, help="the stick (or a folder to copy to one)")
    s.add_argument("--action", choices=STICK_ACTIONS, default="install")
    s.add_argument("--modes", help="the mode folder (install)")
    s.add_argument("--so", help="the runtime (left out: built from --iso, else buildmods.sh's %s)" % SO_DEFAULT)
    s.add_argument("--iso", help="the stock install ISO: the runtime is built against its glibc (root, WSL)")
    s.add_argument("--port")
    s.add_argument("--game", help="the game directory it runs on (default: title.cfg's 'game')")
    s.add_argument("--any-game", action="store_true", help="no title check (off/on/remove)")
    s.add_argument("--pad-version", help="the PAD version the machine shows beside the modes' own "
                                         "(default: this checkout's)")
    s.add_argument("--force", action="store_true")
    s = sub.add_parser("runtime", help="build the mode runtime against a stock ISO's own glibc (root, WSL): "
                                       "what a stick installs")
    s.add_argument("--iso", required=True)
    s.add_argument("--out", required=True, help="where the jjpmodes.so goes")
    s.add_argument("--workdir")
    s.add_argument("--cache-dir")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            port = json.load(open(a.port)) if a.port else None
            modes, problems = check_modes(a.modes, port)
            for m in modes:
                if m.get("stock"):
                    print("game mode %-23s %s" % (m.get("mode", "?"), m["file"]))
                else:
                    print("mode %-28s start %s" % (m["name"], start_text(m)))
            for p in problems:
                print("problem: " + p)
            print("%d mode(s), %d problem(s)" % (len(modes), len(problems)))
            return 1 if problems else 0
        if a.cmd == "code":
            return build_codes(a)
        if a.cmd == "build":
            return build(a)
        if a.cmd == "stage":
            return stage(a)
        if a.cmd == "stick":
            return stick(a)
        if a.cmd == "runtime":
            runtime(a)
            return 0
        return inspect(a)
    except Refused as e:
        print("refused: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
