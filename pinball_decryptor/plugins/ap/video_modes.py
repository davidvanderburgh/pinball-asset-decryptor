"""Video modes on American Pinball's games (PAD-1677, epic PAD-1654).

AP's games are Python 2.7 SkeletonGame (PyProcGameHD) programs, the game and its procgame in the ``.pkg``. PAD's
runtime for them is the same Python file as Dutch Pinball's (``tools/padvm/padvm_proc.py``), run in the game's own
interpreter by ``tools/padvm/padvm_py.so`` (``run_game.sh`` in the emulator): there its procgame side puts a mode of
ours above the game's (its buttons answer SwitchStop while a play runs), turns the flippers off with the game's own
``enable_flippers``, holds the launch coil off so the ball waits in the shooter lane, draws on the HD display's own
renderer just before it is presented, and pays a finished play into the player's score.

:func:`build` writes that folder: the files ``core/video_mode/host_files.py`` writes, the runtime and the engine
library, and these lines, by the games' own switch and coil names. A field of ``a|b|c`` is the first of them the
running game has, so one folder fits every title:

    buttons L R A    the flipper buttons, and Action: the cabinet's ACTION button where it has one, else its launch
                     button, its Magna-Grab or diverter button, else (Houdini: a manual plunger) its Start button
    hold <sw>        the shooter lane: the ball waits there; it leaving ends the play
    ends <sw...>     the tilt and slam tilt: going active ends the play
    block <coil...>  the launch coil: it fires nothing while a play runs
    start <ms>       both flipper buttons held this long with the ball in the lane, in a game, starts a play

Hot Wheels, Galactic Tank Force (and Barry-O's BBQ) draw through ``apiav``, AP's native A/V program, not the game's
own renderer: the play's picture does not reach their screen yet (docs/plans/video_mode_other_makers.md).
"""

from __future__ import annotations

import os
import shutil

MACHINE = "ap"
START_MS = 1000
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RUNTIME = os.path.join(_REPO, "tools", "padvm", "padvm_proc.py")
LIBRARY = os.path.join(_REPO, "pinball_decryptor", "core", "video_mode", "engine", "prebuilt", "libpadvm.so")
#: the games' own names, first found wins (tools/ap_emu/apswitches.py reads the same off each title)
NAMES = {"left": "flipperLwL|leftFlipper|flipperL", "right": "flipperLwR|rightFlipper|flipperR",
         "action": "ActionButton|actionButton|launchButton|magnaGrab|diverter|startButton",
         "hold": "shooter|shooterLane|shooterLaneOpto", "ends": ("tilt", "slamTilt|slam"),
         "block": ("autoFire|autoLaunch|autoPlunger|plunger",)}
#: the titles whose screen is the game's own renderer (the others draw through apiav)
DRAWN = ("houdini", "okto", "lov")


def buttons(title=""):
    return NAMES["left"], NAMES["right"], NAMES["action"], "ACTION"


def cfg_lines(title=""):
    return ["hold %s" % NAMES["hold"], "ends %s" % " ".join(NAMES["ends"]), "block %s" % " ".join(NAMES["block"]),
            "start %d" % START_MS]


def build(folder, doc, out_dir, slug, title="", log=None):
    """Write the video mode ``slug`` for an AP title into ``out_dir``, with the runtime and the engine library: what
    ``$PADVM_DIR`` holds. Returns :func:`host_files.write`'s summary."""
    from ...core.video_mode import host_files as H
    left, right, action, _word = buttons(title)
    r = H.write(folder, doc, out_dir, slug, MACHINE, (left, right, action), extra=cfg_lines(title), log=log)
    for src in (RUNTIME, LIBRARY):
        shutil.copyfile(src, os.path.join(out_dir, os.path.basename(src)))
        r["files"].append(os.path.basename(src))
    r["files"].sort()
    return r
