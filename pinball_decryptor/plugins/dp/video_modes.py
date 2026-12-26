"""Video modes on Dutch Pinball's The Big Lebowski (PAD-1677, epic PAD-1654).

The Big Lebowski is a frozen Python 2.7 program on Dutch Pinball's own `dp` framework. PAD's runtime for it is
Python, run inside the game's own interpreter: ``tools/padvm/padvm_py.so`` (preloaded by the multi-boot ``start``
script on the machine, by ``run_game.sh`` in the emulator) runs ``padvm_proc.py`` from ``$PADVM_DIR`` in both of the
game's processes - its header says how it reads and holds the buttons, turns the flippers off, holds the ball in the
shooter lane, draws over the screen and pays into the player's score. :func:`build` writes that folder: the files
``core/video_mode/host_files.py`` writes for every runtime, the runtime itself and the engine library
(``libpadvm.so``, the same code as every runtime's), and these lines, all by the game's own switch and coil names:

    buttons L R A    the flipper buttons and Action: flipperLwL flipperLwR launchButton
    hide <sw...>     the upper flipper button: no mode of the game's sees it pressed in a play
    hold <sw>        shooterLane: the ball waits there; it leaving ends the play
    ends <sw...>     tilt, slamTilt: going active ends the play
    block <coil...>  autoFire: the launch coil fires nothing while a play runs
    start <ms>       both flipper buttons held this long with the ball in the lane starts a play

Alice's Adventures in Wonderland takes none: Write reaches its program now (alice.py), but no video mode runtime is made
for it.
"""

from __future__ import annotations

import os
import shutil

MACHINE = "dp"
TITLES = ("tbl",)
START_MS = 1000
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RUNTIME = os.path.join(_REPO, "tools", "padvm", "padvm_proc.py")
LIBRARY = os.path.join(_REPO, "pinball_decryptor", "core", "video_mode", "engine", "prebuilt", "libpadvm.so")
#: The Big Lebowski's own names (its machine.yaml, read off the running game)
TBL = {"buttons": ("flipperLwL", "flipperLwR", "launchButton"), "hide": ("flipperUpR",), "hold": "shooterLane",
       "ends": ("tilt", "slamTilt"), "block": ("autoFire",)}


def buttons(title="tbl"):
    """``(left, right, action, word)``: the game's names for the play's three buttons, and what Action is."""
    return TBL["buttons"] + ("LAUNCH",)


def cfg_lines(title="tbl"):
    return ["hide %s" % " ".join(TBL["hide"]), "hold %s" % TBL["hold"], "ends %s" % " ".join(TBL["ends"]),
            "block %s" % " ".join(TBL["block"]), "start %d" % START_MS]


def build(folder, doc, out_dir, slug, title="tbl", log=None):
    """Write the video mode ``slug`` (its folder and loaded document) for The Big Lebowski into ``out_dir``, with the
    runtime and the engine library: what ``$PADVM_DIR`` holds. Returns :func:`host_files.write`'s summary."""
    from ...core.video_mode import host_files as H
    left, right, action, _word = buttons(title)
    r = H.write(folder, doc, out_dir, slug, MACHINE, (left, right, action), extra=cfg_lines(title), log=log)
    for src in (RUNTIME, LIBRARY):
        shutil.copyfile(src, os.path.join(out_dir, os.path.basename(src)))
        r["files"].append(os.path.basename(src))
    r["files"].sort()
    return r
